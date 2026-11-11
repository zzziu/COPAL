"""Orchestrator Agent - 에이전트 워크플로우 조율 (DAG 병렬 실행 지원)"""
import asyncio
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, OllamaClient, get_lang_instruction


# === Input/Output Schemas ===

class OrchestratorInput(BaseModel):
    """Orchestrator 입력 스키마"""

    story_id: str = Field(..., description="실행할 Story ID")
    workflow: list[str] = Field(..., description="에이전트 워크플로우")
    workflow_details: list[dict[str, Any]] = Field(
        default_factory=list, description="워크플로우 상세 (depends_on 포함)"
    )
    query: str = Field(..., description="원본 사용자 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="추가 컨텍스트"
    )


class WorkflowStep(BaseModel):
    """워크플로우 단계"""

    step: int = Field(..., description="단계 번호")
    agent_name: str = Field(..., description="에이전트 이름")
    status: str = Field(..., description="실행 상태")
    result: Any = Field(None, description="실행 결과")
    execution_time: float = Field(0.0, description="실행 시간")


class OrchestratorOutput(BaseModel):
    """Orchestrator 출력 스키마"""

    story_id: str = Field(..., description="Story ID")
    total_steps: int = Field(..., description="전체 단계 수")
    completed_steps: int = Field(..., description="완료된 단계 수")
    status: str = Field(..., description="전체 실행 상태")
    steps: list[WorkflowStep] = Field(default_factory=list, description="단계별 결과")
    final_result: Any = Field(None, description="최종 결과")
    synthesis: str = Field("", description="전체 결과 종합 요약")
    execution_levels: list[list[str]] = Field(
        default_factory=list, description="실행 레벨 (병렬 그룹)"
    )


@ToolRegistry.register
class OrchestratorAgent(BaseAgent):
    """
    Story 워크플로우를 조율하는 시스템 에이전트 (DAG 병렬 실행)

    - depends_on 기반 DAG 분석
    - 독립 에이전트 병렬 실행 (asyncio.gather)
    - 에이전트 간 컨텍스트 전달
    - 실행 상태 모니터링 및 에러 처리
    """

    agent_name: ClassVar[str] = "Orchestrator"
    description: ClassVar[str] = "Story 워크플로우의 에이전트 실행을 조율합니다 (병렬 실행 지원)"
    version: ClassVar[str] = "2.0.0"
    category: ClassVar[str] = "system"
    tags: ClassVar[list[str]] = ["orchestration", "workflow", "coordination", "parallel"]

    # LLM 미사용 (워크플로우 조율만)
    llm_model_type: ClassVar[str | None] = None

    input_schema: ClassVar = OrchestratorInput
    output_schema: ClassVar = OrchestratorOutput

    def __init__(self):
        super().__init__()
        # 둘 다 전역 객체다 — 세션마다 달라지지 않으므로 인스턴스에 둬도 된다.
        # 세션 id 는 여기 두면 안 된다. ToolRegistry 가 에이전트를 하나만
        # 만들어 돌려쓰기 때문에(agents/base/registry.py 의 _instances),
        # 나중 세션이 앞 세션의 id 를 덮어써 A 의 이벤트가 B 에 기록된다.
        # 실제로 그랬다. 세션 id 는 항상 인자로 받은 것을 쓴다.
        self._state_manager = None

    def set_state_manager(self, state_manager):
        """State 매니저 설정 (폴링 이벤트 저장용).

        세션 id 는 받지 않는다 — 위 __init__ 주석 참고.
        """
        self._state_manager = state_manager

    # === DAG Level Computation ===

    @staticmethod
    def build_execution_levels(
        workflow: list[str],
        workflow_details: list[dict[str, Any]],
    ) -> list[list[str]]:
        """
        DAG에서 실행 레벨 계산 (위상 정렬)

        같은 레벨의 에이전트는 병렬 실행 가능.
        workflow_details가 없으면 순차 실행 (1 에이전트 = 1 레벨).

        Args:
            workflow: 에이전트 이름 리스트 (순서 보장)
            workflow_details: WorkflowStep.model_dump() 리스트 (depends_on 포함)

        Returns:
            실행 레벨 리스트 (각 레벨은 병렬 실행 가능한 에이전트 리스트)
        """
        if not workflow_details:
            # DAG 정보 없음: 순차 실행
            return [[agent] for agent in workflow]

        workflow_set = set(workflow)

        # Build dependency map (only for agents in the workflow)
        deps: dict[str, list[str]] = {}
        for step in workflow_details:
            agent = step["agent"]
            if agent in workflow_set:
                deps[agent] = [
                    d for d in step.get("depends_on", [])
                    if d in workflow_set
                ]

        # Add agents not in workflow_details (dynamically added)
        for agent in workflow:
            if agent not in deps:
                deps[agent] = []

        # Topological level sort
        levels: list[list[str]] = []
        assigned: set[str] = set()
        remaining = set(workflow)

        while remaining:
            # Find agents whose dependencies are all satisfied
            current_level = [
                agent for agent in workflow  # preserve original order
                if agent in remaining
                and all(d in assigned for d in deps.get(agent, []))
            ]

            if not current_level:
                # Circular dependency → force remaining into one level
                logger.warning(f"Circular dependency detected, forcing: {remaining}")
                current_level = [a for a in workflow if a in remaining]

            levels.append(current_level)
            assigned.update(current_level)
            remaining -= set(current_level)

        return levels

    # === Main Execution ===

    async def run(self, input: AgentInput) -> AgentOutput:
        """
        DAG 기반 워크플로우 실행

        1. depends_on에서 실행 레벨 계산
        2. 각 레벨 내 에이전트를 asyncio.gather로 병렬 실행
        3. 레벨 간에는 순차 실행 (이전 레벨 완료 후 다음 레벨)
        """
        # 파라미터 추출
        story_id = input.parameters.get("story_id", "unknown")
        workflow = input.parameters.get("workflow", [])
        workflow_details = input.parameters.get("workflow_details", [])
        session_id = input.session_id

        if not workflow:
            # 이전 결과에서 워크플로우 찾기
            for prev in input.previous_results:
                if prev.agent_name == "Story_Matcher" and prev.result:
                    best_match = prev.result.get("best_match")
                    if best_match:
                        story_id = best_match.get("story_id", story_id)
                        workflow = best_match.get("workflow", [])
                        workflow_details = best_match.get("workflow_details", [])
                        break

        if not workflow:
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr("워크플로우가 제공되지 않았습니다",
                                  "No workflow was provided"),
            )

        # DAG 레벨 계산
        levels = self.build_execution_levels(workflow, workflow_details)
        agent_step_map = {agent: idx + 1 for idx, agent in enumerate(workflow)}

        level_info = " | ".join(
            " + ".join(level) if len(level) > 1 else level[0]
            for level in levels
        )
        logger.info(f"Executing story {story_id}: [{level_info}]")

        # 레벨별 실행
        steps: list[WorkflowStep] = []
        previous_results: list[AgentOutput] = list(input.previous_results)
        current_context = dict(input.context)
        error_occurred = False

        for level_agents in levels:
            is_parallel = len(level_agents) > 1

            # 레벨의 모든 에이전트에 agent_start 브로드캐스트
            for agent_name in level_agents:
                await self._broadcast_start(
                    agent_name, agent_step_map[agent_name],
                    len(workflow), story_id, session_id,
                    parallel=is_parallel,
                )

            # 이 레벨의 컨텍스트 스냅샷 (병렬 에이전트는 같은 입력을 공유)
            level_prev = list(previous_results)
            level_ctx = dict(current_context)

            if not is_parallel:
                # 단일 에이전트: 직접 실행
                step, result = await self._execute_agent(
                    level_agents[0], agent_step_map[level_agents[0]],
                    input, level_prev, level_ctx, session_id,
                )
                steps.append(step)
                await self._broadcast_complete(
                    level_agents[0], step, result, story_id, session_id,
                )
                if result:
                    previous_results.append(result)
                    if result.result:
                        current_context[level_agents[0]] = result.result
                if step.status == "error":
                    error_occurred = True
            else:
                # 다중 에이전트: asyncio.gather로 병렬 실행
                logger.info(
                    f"Parallel execution: {' + '.join(level_agents)}"
                )
                tasks = [
                    self._execute_agent(
                        agent_name, agent_step_map[agent_name],
                        input, level_prev, level_ctx, session_id,
                    )
                    for agent_name in level_agents
                ]
                level_results = await asyncio.gather(
                    *tasks, return_exceptions=True
                )

                for i, res in enumerate(level_results):
                    agent_name = level_agents[i]
                    if isinstance(res, asyncio.CancelledError):
                        raise res  # outer task was cancelled — re-propagate
                    if isinstance(res, Exception):
                        logger.error(
                            f"Parallel agent error: {agent_name}, {res}"
                        )
                        err_step = WorkflowStep(
                            step=agent_step_map[agent_name],
                            agent_name=agent_name,
                            status="error",
                            result={"error": str(res)},
                        )
                        steps.append(err_step)
                        await self._broadcast_complete(
                            agent_name, err_step, None, story_id, session_id,
                        )
                        error_occurred = True
                    else:
                        step, result = res
                        steps.append(step)
                        await self._broadcast_complete(
                            agent_name, step, result, story_id, session_id,
                        )
                        if result:
                            previous_results.append(result)
                            if result.result:
                                current_context[agent_name] = result.result
                        if step.status == "error":
                            error_occurred = True

        # 최종 결과 생성
        completed_steps = sum(1 for s in steps if s.status == "success")
        final_status = (
            "completed" if completed_steps == len(workflow)
            else "partial" if completed_steps > 0
            else "failed"
        )

        # 마지막 성공한 에이전트의 결과를 최종 결과로
        final_result = None
        for step in reversed(steps):
            if step.status == "success" and step.result:
                final_result = step.result
                break

        # === 최종 종합 요약 (LLM Synthesis) ===
        synthesis = ""
        lang = input.parameters.get("lang", "ko")
        if completed_steps > 0:
            synthesis = await self._synthesize_results(
                input.query, steps, session_id, story_id, lang,
            )

        output_data = OrchestratorOutput(
            story_id=story_id,
            total_steps=len(workflow),
            completed_steps=completed_steps,
            status=final_status,
            steps=steps,
            final_result=final_result,
            synthesis=synthesis,
            execution_levels=[list(level) for level in levels],
        )

        return AgentOutput(
            agent_name=self.agent_name,
            status="success" if not error_occurred else "partial",
            result=output_data.model_dump(),
            reasoning=self.tr(f"Story {story_id} 실행 완료: {completed_steps}/{len(workflow)} 단계 성공",
                               f"Story {story_id} finished: {completed_steps}/{len(workflow)} steps succeeded"),
            metadata={
                "story_id": story_id,
                "workflow": workflow,
                "completed_steps": completed_steps,
                "execution_levels": [list(level) for level in levels],
            },
        )

    # === Final Synthesis ===

    async def _synthesize_results(
        self,
        query: str,
        steps: list[WorkflowStep],
        session_id: str | None,
        story_id: str,
        lang: str = "ko",
    ) -> str:
        """
        전체 워크플로우 결과를 LLM으로 종합 요약

        모든 에이전트의 reasoning과 핵심 결과를 수집하여,
        사용자의 연구 질문에 대한 통합 결론을 생성합니다.
        """
        # 성공한 에이전트의 결과 수집 (시스템 에이전트 제외)
        _SYS = {"Intent_Analyzer", "Story_Matcher", "Orchestrator"}
        findings = []
        for step in steps:
            if step.agent_name in _SYS or step.status != "success":
                continue
            summary = self._extract_step_summary(step)
            if summary:
                findings.append(f"[{step.agent_name}] {summary}")

        if not findings:
            return ""

        # Progress 브로드캐스트
        callback = self._make_progress_callback(session_id, story_id)
        await callback(
            self.agent_name,
            "Synthesizing all analysis results into final conclusions...",
            {"phase": "synthesis"},
        )

        lang_inst = get_lang_instruction(lang)
        findings_text = "\n".join(findings)
        prompt = f"""당신은 생명과학 연구 전문가입니다.
아래는 사용자의 연구 질문과, 여러 AI 에이전트가 분석한 결과입니다.

## 연구 질문
{query}

## 에이전트별 분석 결과
{findings_text}

## 요청
위 분석 결과를 종합하여, 연구 질문에 대한 **통합 결론**을 작성하세요.

다음 형식으로 작성하세요:
1. **핵심 결론** (2-3문장): 연구 질문에 대한 직접적인 답변
2. **주요 발견**: 분석에서 밝혀진 핵심 사실들 (bullet points)
3. **메커니즘 요약**: 관련 생물학적 메커니즘이나 경로 설명
4. **연구 제안**: 후속 연구 방향 (2-3가지)

{lang_inst}"""

        try:
            from config.settings import get_settings
            settings = get_settings()

            # Dynamic timeout: 90s base + 25s per successful agent, floored at
            # 120s and capped at 360s. Synthesis aggregates all agent outputs
            # through reasoning model (gemma3:27b) — heavier than individual
            # agents and more sensitive to Ollama queue contention. Generous
            # margin reduces synthesis cutoffs without affecting small flows.
            n_agent_steps = sum(
                1 for s in steps
                if s.status == "success" and s.agent_name not in _SYS
            )
            timeout = max(120, min(90 + n_agent_steps * 25, 360))

            # Pass timeout to OllamaClient so httpx request timeout matches
            # asyncio.wait_for budget — default ollama_timeout=120s would cut off
            # synthesis on long workflows (8+ agents) before the asyncio cap.
            llm = OllamaClient(model=settings.llm_model_reasoning, timeout=timeout)

            synthesis = await asyncio.wait_for(
                llm.generate(
                    prompt=prompt,
                    temperature=0.5,
                    max_tokens=2000,
                ),
                timeout=timeout,
            )
            await llm.close()

            await callback(
                self.agent_name,
                "Synthesis complete",
                {"phase": "synthesis_done"},
            )
            return synthesis.strip()

        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            logger.warning(f"Synthesis LLM timed out after {timeout}s")
            return ""
        except Exception as e:
            logger.warning(f"Synthesis LLM failed: {e}")
            return ""

    @staticmethod
    def _extract_step_summary(step: WorkflowStep) -> str:
        """워크플로우 단계에서 요약 텍스트 추출"""
        result = step.result
        if not isinstance(result, dict):
            return ""

        parts = []

        # 공통: reasoning이 있으면 사용
        reasoning = result.get("reasoning", "")

        # 에이전트별 핵심 데이터 추출
        name = step.agent_name

        if name == "Literature_Agent":
            total = result.get("total_count", 0)
            articles = result.get("articles", [])
            titles = [a.get("title", "") for a in articles[:3]]
            parts.append(f"문헌 {total}건 검색. 주요 논문: {'; '.join(titles)}")

        elif name == "Sequence_Agent":
            proteins = result.get("proteins", [])
            for p in proteins[:3]:
                pname = p.get("protein_name", "")
                func = p.get("function", "")
                if pname:
                    entry = pname
                    if func:
                        entry += f" - {func[:100]}"
                    parts.append(entry)

        elif name == "Knowledge_Agent":
            interactions = result.get("interactions", [])
            enrichment = result.get("enrichment", [])
            if interactions:
                top = interactions[:5]
                pairs = [f"{i['protein_a']}-{i['protein_b']}({i['combined_score']})" for i in top]
                parts.append(f"상호작용: {', '.join(pairs)}")
            if enrichment:
                terms = [e.get("description", "") for e in enrichment[:5]]
                parts.append(f"농축 분석: {', '.join(terms)}")

        elif name == "Hypothesis_Agent":
            primary = result.get("primary_hypothesis", {})
            if isinstance(primary, dict):
                stmt = primary.get("statement", "")
                if stmt:
                    parts.append(f"가설: {stmt[:200]}")

        elif name == "Inference_Agent":
            findings = result.get("key_findings", [])
            conclusions = result.get("conclusions", [])
            if isinstance(findings, list):
                for f in findings[:3]:
                    if isinstance(f, dict):
                        parts.append(f.get("finding", "")[:150])
                    elif isinstance(f, str):
                        parts.append(f[:150])
            if isinstance(conclusions, list):
                for c in conclusions[:2]:
                    if isinstance(c, str):
                        parts.append(f"결론: {c[:150]}")

        elif name == "Protocol_Agent":
            title = result.get("title", "")
            if title:
                parts.append(f"실험 프로토콜: {title}")

        elif name == "Recommendation_Agent":
            summary = result.get("summary", "")
            if summary:
                parts.append(summary[:300])

        else:
            # 도메인 에이전트 — step.result 는 내부 result dict 라 reasoning 키가 없다.
            # 본문 문자열 필드(백신의 항원 설계·면역원성 예측 등)를 앞에서부터 쓴다.
            for key, val in result.items():
                if isinstance(val, str) and len(val) >= 20:
                    parts.append(f"{key}: {val[:300]}")
                if len(parts) >= 3:
                    break

        if not parts and reasoning:
            parts.append(reasoning[:200])

        return " | ".join(parts)

    # === Progress Callback ===

    def _make_progress_callback(self, session_id: str | None, story_id: str):
        """에이전트 추론 과정 브로드캐스트 콜백 생성"""
        async def callback(agent_name: str, message: str, data: dict):
            event_data = {"story_id": story_id, "message": message, **data}

            if self._state_manager and session_id:
                await self._state_manager.add_event(
                    session_id,
                    "agent_reasoning",
                    agent_name=agent_name,
                    data=event_data,
                )
        return callback

    # === Agent Execution ===

    async def _execute_agent(
        self,
        agent_name: str,
        step_num: int,
        input: AgentInput,
        previous_results: list[AgentOutput],
        context: dict[str, Any],
        session_id: str | None,
    ) -> tuple[WorkflowStep, AgentOutput | None]:
        """단일 에이전트 실행 후 (WorkflowStep, AgentOutput) 반환"""
        logger.info(f"Step {step_num}: {agent_name}")

        agent = ToolRegistry.get_agent_instance(agent_name)
        if not agent:
            logger.warning(f"Agent not found: {agent_name}, skipping")
            return (
                WorkflowStep(
                    step=step_num,
                    agent_name=agent_name,
                    status="skipped",
                    result={"error": "Agent not found"},
                ),
                None,
            )

        # 추론 과정 콜백 주입
        story_id = input.parameters.get("story_id", "unknown")
        agent.set_progress_callback(
            self._make_progress_callback(session_id, story_id)
        )

        agent_input = AgentInput(
            query=input.query,
            context=context,
            previous_results=previous_results,
            session_id=session_id,
            parameters=input.parameters,
        )

        try:
            result = await agent._execute_with_timing(agent_input)
            step = WorkflowStep(
                step=step_num,
                agent_name=agent_name,
                status=result.status,
                result=result.result,
                execution_time=result.execution_time,
            )
            if result.status == "error":
                logger.error(f"Agent {agent_name} failed: {result.reasoning}")
            return step, result

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"Agent execution error: {agent_name}, {e}")
            return (
                WorkflowStep(
                    step=step_num,
                    agent_name=agent_name,
                    status="error",
                    result={"error": str(e)},
                ),
                None,
            )

    # === Event Broadcasting ===

    async def _broadcast_start(
        self,
        agent_name: str,
        step_num: int,
        total_steps: int,
        story_id: str,
        session_id: str | None,
        parallel: bool = False,
    ) -> None:
        """agent_start 이벤트 브로드캐스트"""
        data = {
            "story_id": story_id,
            "step": step_num,
            "total_steps": total_steps,
            "parallel": parallel,
        }

        if self._state_manager and session_id:
            await self._state_manager.update(
                session_id,
                current_step=step_num,
                current_agent=agent_name,
            )
            await self._state_manager.add_event(
                session_id,
                "agent_start",
                agent_name=agent_name,
                data=data,
            )

    async def _broadcast_complete(
        self,
        agent_name: str,
        step: WorkflowStep,
        result: AgentOutput | None,
        story_id: str,
        session_id: str | None,
    ) -> None:
        """agent_complete 이벤트 브로드캐스트"""
        data = {
            "story_id": story_id,
            "step": step.step,
            "status": step.status,
            "execution_time": step.execution_time,
        }

        if self._state_manager and session_id:
            await self._state_manager.add_event(
                session_id,
                "agent_complete",
                agent_name=agent_name,
                data=data,
            )
            if result:
                await self._state_manager.add_agent_result(
                    session_id,
                    agent_name,
                    result.model_dump(),
                )


# CLI 진입점
if __name__ == "__main__":
    OrchestratorAgent.cli_main()

"""Story Generator Agent - 매칭 실패 시 새로운 Story 워크플로우 생성"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, parse_json_response
from stories import StoryRegistry


# === Input/Output Schemas ===

class StoryGeneratorInput(BaseModel):
    """Story Generator 입력 스키마"""

    intent_data: dict[str, Any] = Field(
        ..., description="Intent Analyzer의 분석 결과"
    )
    existing_templates: list[dict[str, Any]] = Field(
        default_factory=list, description="기존 Story Template 목록"
    )


class StoryGeneratorOutput(BaseModel):
    """Story Generator 출력 스키마"""

    story_id: str = Field(..., description="생성된 Story ID")
    name: str = Field(..., description="Story 이름")
    description: str = Field("", description="Story 설명")
    workflow: list[str] = Field(default_factory=list, description="에이전트 워크플로우")
    reasoning: str = Field("", description="워크플로우 선택 근거")


# === Prompts ===

STORY_GENERATION_PROMPT = """당신은 생물학 연구 워크플로우 설계 전문가입니다.

사용자의 연구 질문에 맞는 최적의 에이전트 워크플로우를 설계하세요.

## 사용 가능한 에이전트

{available_agents}

## 사용자 질문 정보
- 질문: {query}
- 주요 의도: {primary_intent}
- 보조 의도: {secondary_intents}
- 추출된 엔티티: {entities}

## 기존 템플릿 (참조용)
{existing_templates}

## 설계 원칙
1. 데이터 수집 에이전트(Literature, Sequence, Structure, Knowledge)를 앞에 배치
2. 분석/추론 에이전트(Hypothesis, Inference)를 중간에 배치
3. 출력 에이전트(Protocol, Recommendation)를 마지막에 배치
4. 3~6개 에이전트로 구성 (너무 길지 않게)
5. 사용자 질문에 관련 없는 에이전트는 포함하지 마세요

JSON 형식으로 응답하세요:
{{
    "name": "워크플로우 이름 (한국어)",
    "description": "워크플로우 설명 (한국어)",
    "workflow": ["Agent_Name_1", "Agent_Name_2", ...],
    "reasoning": "이 워크플로우를 선택한 이유"
}}
"""


@ToolRegistry.register
class StoryGeneratorAgent(BaseAgent):
    """
    매칭 실패 시 기존 템플릿을 참조하여 새로운 Story 워크플로우를 생성하는 시스템 에이전트

    - 사용자 Intent 기반 워크플로우 설계
    - 기존 템플릿 패턴 참조
    - LLM을 활용한 창발적 조합
    """

    agent_name: ClassVar[str] = "Story_Generator"
    description: ClassVar[str] = "매칭 실패 시 기존 템플릿을 조합하여 새로운 워크플로우를 생성합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "system"
    tags: ClassVar[list[str]] = ["story", "generation", "workflow", "creative"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = StoryGeneratorInput
    output_schema: ClassVar = StoryGeneratorOutput

    # 워크플로우에 넣으면 안 되는 에이전트.
    # 시스템 에이전트는 워크플로우 바깥에서 돈다(Intent → Story_Matcher →
    # ... → Orchestrator). 여기에 섞이면 자기 자신을 부르는 워크플로우가
    # 나온다. Coding_Agent 는 COPAL Builder 전용 페이지에서 쓰인다.
    _EXCLUDED = frozenset({
        "Intent_Analyzer", "Story_Matcher", "Story_Generator", "Orchestrator",
        "Coding_Agent",
    })

    @classmethod
    def available_agents(cls) -> list[str]:
        """워크플로우에 쓸 수 있는 에이전트 이름.

        예전에는 공통 8개가 하드코딩돼 있었다. 그래서 "맞는 템플릿이 없다"는
        질문 — 대개 특이한 도메인 요구 — 에 대해 도메인 에이전트 전부를
        하나도 모르는 채로 워크플로우를 설계해야 했다. CAR_Design_Agent 가
        있는데도 문헌 검색과 가설 수립만 늘어놓는 식이다.

        레지스트리에서 직접 읽으면 에이전트를 추가할 때 이 목록을 따로
        고칠 필요가 없다.
        """
        from agents.base.registry import ToolRegistry

        names = [n for n in ToolRegistry.list_agents() if n not in cls._EXCLUDED]
        if not names:
            # 레지스트리가 비어 있는 경우(테스트에서 부분 import 등)의 하한선.
            return ["Literature_Agent", "Inference_Agent", "Recommendation_Agent"]
        return sorted(names)

    @classmethod
    def _agent_catalog(cls) -> str:
        """프롬프트에 넣을 '이름: 설명' 목록. 설명은 각 에이전트 클래스의
        description 을 그대로 쓴다 — 설명을 두 곳에 두면 반드시 어긋난다."""
        from agents.base.registry import ToolRegistry

        lines = []
        for name in cls.available_agents():
            klass = ToolRegistry.get_agent_class(name)
            desc = (getattr(klass, "description", "") or "").strip().split("\n")[0]
            lines.append(f"- {name}: {desc}" if desc else f"- {name}")
        return "\n".join(lines)

    async def run(self, input: AgentInput) -> AgentOutput:
        """새로운 Story 워크플로우 생성"""
        query = input.query
        logger.info(f"Generating story for: {query[:50]}...")

        # Intent 데이터 추출
        intent_data = self._extract_intent_data(input)

        try:
            # 기존 템플릿 참조
            existing_templates = self._get_existing_templates()

            # LLM으로 워크플로우 생성
            workflow_data = await self._generate_workflow(query, intent_data, existing_templates)

            # 워크플로우 검증 및 정리
            workflow = self._validate_workflow(workflow_data.get("workflow", []))

            if not workflow:
                # 폴백: Intent 기반 기본 워크플로우
                workflow = self._build_fallback_workflow(intent_data)

            story_id = f"GEN_{intent_data.get('primary_intent', 'general')[:3].upper()}"
            output_data = StoryGeneratorOutput(
                story_id=story_id,
                name=workflow_data.get("name", "자동 생성 워크플로우"),
                description=workflow_data.get("description", ""),
                workflow=workflow,
                reasoning=workflow_data.get("reasoning", ""),
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"생성된 워크플로우: {' → '.join(workflow)} ({len(workflow)}단계)",
                    f"Generated workflow: {' → '.join(workflow)} ({len(workflow)} steps)"),
                next_suggested_agents=["Orchestrator"],
                metadata={
                    "generated_workflow": workflow,
                    "intent": intent_data.get("primary_intent"),
                },
            )

        except Exception as e:
            logger.error(f"Story generation failed: {e}")
            # 폴백 워크플로우
            fallback = self._build_fallback_workflow(intent_data)
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=StoryGeneratorOutput(
                    story_id="GEN_FALLBACK",
                    name=self.tr("기본 연구 워크플로우", "Default research workflow"),
                    description=self.tr("LLM 생성 실패로 기본 워크플로우를 사용합니다",
                                "LLM generation failed; using the default workflow"),
                    workflow=fallback,
                    reasoning=self.tr(f"LLM 생성 실패 ({e}), 기본 워크플로우 사용",
                                  f"LLM generation failed ({e}); using the default workflow"),
                ).model_dump(),
                reasoning=self.tr(
                    f"LLM 기반 생성 실패, 폴백 워크플로우 사용: {' → '.join(fallback)}",
                    f"LLM generation failed; using the fallback workflow: {' → '.join(fallback)}"),
                next_suggested_agents=["Orchestrator"],
            )

    def _extract_intent_data(self, input: AgentInput) -> dict[str, Any]:
        """Input에서 Intent 데이터 추출"""
        intent_data = (
            input.parameters.get("intent_data")
            or input.context.get("intent_data")
            or {}
        )

        if not intent_data:
            for prev in input.previous_results:
                if prev.agent_name == "Intent_Analyzer" and prev.result:
                    intent_data = prev.result
                    break
                if prev.agent_name == "Intent_Analyzer" and prev.metadata:
                    intent_data = prev.metadata.get("intent_vector", {})
                    break

        return intent_data

    def _get_existing_templates(self) -> str:
        """기존 템플릿 요약"""
        try:
            templates = StoryRegistry.get_legacy_templates()
            if templates:
                lines = []
                for t in templates[:10]:
                    lines.append(f"- {t['id']}: {t['name']} → {' → '.join(t['workflow'])}")
                return "\n".join(lines)
        except Exception:
            pass
        return "(기존 템플릿 없음)"

    async def _generate_workflow(
        self, query: str, intent_data: dict, existing_templates: str
    ) -> dict[str, Any]:
        """LLM으로 워크플로우 생성"""
        prompt = STORY_GENERATION_PROMPT.format(
            available_agents=self._agent_catalog(),
            query=query,
            primary_intent=intent_data.get("primary_intent", "general_question"),
            secondary_intents=intent_data.get("secondary_intents", []),
            entities=intent_data.get("entities", {}),
            existing_templates=existing_templates,
        )

        llm_client = await self.get_llm_client()
        response = await llm_client.generate(prompt=prompt, temperature=0.5)

        return self._parse_json_response(response)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning(f"JSON parse failed, using fallback")
        return {}

    def _validate_workflow(self, workflow: list[str]) -> list[str]:
        """워크플로우 검증: 사용 가능한 에이전트만 포함"""
        validated = []
        for agent in workflow:
            if agent in self.available_agents():
                validated.append(agent)
            else:
                logger.warning(f"Unknown agent in generated workflow: {agent}")
        return validated

    def _build_fallback_workflow(self, intent_data: dict) -> list[str]:
        """Intent 기반 폴백 워크플로우 생성"""
        primary = intent_data.get("primary_intent", "general_question")

        fallback_map = {
            "literature_search": ["Literature_Agent", "Inference_Agent"],
            "sequence_analysis": ["Sequence_Agent", "Literature_Agent", "Inference_Agent"],
            "structure_prediction": ["Sequence_Agent", "Structure_Agent", "Inference_Agent"],
            "pathway_analysis": ["Knowledge_Agent", "Literature_Agent", "Inference_Agent"],
            "gene_expression": ["Knowledge_Agent", "Literature_Agent", "Inference_Agent"],
            "protein_function": ["Sequence_Agent", "Structure_Agent", "Literature_Agent", "Inference_Agent"],
            "drug_target": ["Literature_Agent", "Knowledge_Agent", "Structure_Agent", "Inference_Agent"],
            "disease_association": ["Literature_Agent", "Knowledge_Agent", "Inference_Agent"],
            "experimental_protocol": ["Literature_Agent", "Protocol_Agent"],
        }

        return fallback_map.get(primary, ["Literature_Agent", "Inference_Agent"])


# CLI 진입점
if __name__ == "__main__":
    StoryGeneratorAgent.cli_main()

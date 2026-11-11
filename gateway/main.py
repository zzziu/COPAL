"""FastAPI Gateway Application"""
import asyncio
import sys
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger
from pydantic import BaseModel

from config.settings import get_settings
from agents.base.llm_client import OllamaClient
from agents.base import ToolRegistry, AgentInput, AgentOutput
from .state import SessionStateManager
from .routers import tools_router
from .cluster_monitor import start_cluster_monitor, stop_cluster_monitor

# === Import agents to trigger registration ===
# System agents
from agents.system import IntentAnalyzerAgent, StoryMatcherAgent, OrchestratorAgent, StoryGeneratorAgent
# Core agents
from agents.core import (
    LiteratureAgent, SequenceAgent, StructureAgent, KnowledgeAgent,
    HypothesisAgent, InferenceAgent, ProtocolAgent, RecommendationAgent,
    CodingAgent,
)
# Domain agents - Molecular Biology
from agents.domain.molecular import (
    CloningAgent, ExpressionAgent, PurificationAgent, MolDataAgent,
)
# Domain agents - Immunology
from agents.domain.immunology import (
    ImmuneCellAgent, CARDesignAgent, CytokineAgent,
    CellTherapyAgent, FlowCytometryAgent,
)
# Domain agents - Omics
from agents.domain.omics import (
    NGSAgent, TranscriptomeAgent, SingleCellAgent,
    ProteomicsAgent, IntegrationAgent, BiomarkerAgent, SurvivalAgent,
)
# Domain agents - Aging
from agents.domain.aging import AgingAgent, MetabolismAgent, EpigeneticsAgent
# Domain agents - Microbiome
from agents.domain.microbiome import MicrobiomeAgent, TaxonomyAgent, MetabolomeAgent, HostInteractionAgent
# Domain agents - Synthetic Biology
from agents.domain.synbio import CircuitAgent, MetabolicEngAgent, PartsAgent, DBTLAgent
# Domain agents - Drug Discovery
from agents.domain.drug import TargetAgent, CompoundAgent, DockingAgent, ADMETAgent
# Domain agents - Drug Analytics (계산 분석 레이어)
from agents.domain.drug_analytics import DrugTargetScoreAgent, MolScreenAgent, ADMETCalcAgent  # noqa: F401  (MolDock: ver.1 제외)
# Domain agents - Infectious Disease
from agents.domain.infectious import PathogenAgent, VaccineAgent, DiagnosticsAgent


# === Request/Response Models ===

class QueryRequest(BaseModel):
    """질의 요청 모델"""
    query: str
    session_id: str | None = None
    parameters: dict[str, Any] = {}


class QueryResponse(BaseModel):
    """질의 응답 모델"""
    session_id: str
    status: str
    message: str


class HealthResponse(BaseModel):
    """헬스체크 응답 모델"""
    status: str
    services: dict[str, Any]


# === Global Resources ===

class AppState:
    """애플리케이션 상태"""
    llm_client: OllamaClient | None = None
    state_manager: SessionStateManager | None = None


app_state = AppState()



# session_id → asyncio.Task; populated at task-creation call sites via
# _try_register_session_task() (not self-registration inside the coroutine —
# that pattern let a second task overwrite the first's registry entry, and
# the first task's `finally` would then pop the *second* task's reference).
_session_tasks: dict[str, asyncio.Task] = {}
_session_tasks_lock = asyncio.Lock()


async def _try_register_session_task(session_id: str, coro) -> asyncio.Task | None:
    """coro를 스케줄링해 _session_tasks에 등록한다.

    동일 session_id에 이미 완료되지 않은 task가 있으면 새 task를 만들지 않고
    None을 반환한다 (중복 제출 방지). 체크와 등록을 하나의 lock 안에서 수행해
    두 요청이 동시에 들어와도 반드시 하나만 성공한다.
    """
    async with _session_tasks_lock:
        existing = _session_tasks.get(session_id)
        if existing and not existing.done():
            coro.close()
            return None
        task = asyncio.create_task(coro)
        _session_tasks[session_id] = task
        return task


async def _unregister_session_task(session_id: str) -> None:
    """자신이 등록한 task일 때만 registry에서 제거한다.

    finally에서 무조건 pop하면, 자신이 끝나기 전에 같은 session_id로 새 task가
    등록된 경우 그 새 task의 참조를 지워버린다. 현재 실행 중인 task가 registry의
    값과 동일한 객체일 때만 제거한다.
    """
    async with _session_tasks_lock:
        current = asyncio.current_task()
        if _session_tasks.get(session_id) is current:
            _session_tasks.pop(session_id, None)


# === Lifespan Context Manager ===

@asynccontextmanager
async def lifespan(app: FastAPI):
    """애플리케이션 라이프사이클 관리"""
    settings = get_settings()

    # loguru 는 설정하지 않으면 기본 싱크(stderr, DEBUG)를 그대로 쓴다.
    # 그래서 .env 의 LOG_LEVEL 이 읽히지 않고 DEBUG 가 로그 파일에 쌓였다
    # (세션 ID·질의 내용 포함). remove() 를 먼저 해야 한다 — 생략하면 기본
    # 싱크가 남아 새 싱크와 중복 출력된다.
    logger.remove()
    logger.add(sys.stderr, level=settings.log_level.upper())

    logger.info(f"Starting {settings.app_name} (log level: {settings.log_level.upper()})")

    # 리소스 초기화
    app_state.llm_client = OllamaClient()
    app_state.state_manager = SessionStateManager()
    # active_jobs 카운터 리셋 — 이전 크래시로 누적된 stale 값 방지
    await app_state.state_manager.reset_active_jobs()

    # 데이터 분석(local 전용): 화면과 나눌 토큰을 만들고, 재시작 전에 돌던 작업을 정리한다
    from config.settings import is_global_mode
    if not is_global_mode():
        from analysis import runner as analysis_runner
        from analysis import token as analysis_token
        from analysis import inputs as analysis_inputs
        analysis_token.ensure_token()
        await asyncio.to_thread(analysis_runner.get_runner().reconcile)
        await asyncio.to_thread(analysis_inputs.prune)

    # 클러스터 워커 GPU 폴링 시작 (cluster.conf 있을 때만; 단독 설치면 no-op)
    await start_cluster_monitor()

    # Insight 에 올린 표를 시작할 때와 한 시간마다 지운다(이용 약관의 "24시간 안에 삭제").
    from gateway.routers.insight import sweep_uploads_forever
    upload_sweeper = asyncio.create_task(sweep_uploads_forever())

    logger.info("Application resources initialized")

    yield

    # 리소스 정리
    logger.info("Shutting down...")

    upload_sweeper.cancel()

    # 클러스터 GPU 폴링 태스크 종료
    await stop_cluster_monitor()

    # 에이전트 인스턴스 정리 (httpx 클라이언트 등)
    await ToolRegistry.close_all()

    if app_state.state_manager:
        await app_state.state_manager.close()
    if app_state.llm_client:
        await app_state.llm_client.close()

    logger.info("Application shutdown complete")


# === FastAPI Application ===

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description="Multi-agent AI co-scientist for biology",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS 미들웨어
app.add_middleware(
    CORSMiddleware,
    # 브라우저가 이 API 를 직접 부르는 곳은 없다 — 화면(Streamlit)은 서버
    # 안에서 localhost:8000 으로 호출한다. 예전의 "*" + credentials 는 서버 PC
    # 에서 연 아무 웹페이지나 이 API 를 부를 수 있게 했다. 로컬 출처만 남긴다.
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)

# Tool 라우터 등록
app.include_router(tools_router)

# Insight 라우터 등록 (COPAL Insight — 분석 결과 → 영문 논문)
# 2026-08-12: global(외부 공개) 모드에서도 등록한다. 업로드는 분석 결과 테이블
# (CSV/Excel, 50MB 이하)로 한정되고 24시간 안에 자동 삭제되며(한 시간마다 훑음), 내부망 배포판과
# 동일한 제약이다. 임의 사용자 코드 실행(Builder 미리보기)만 계속 차단된다.
from gateway.routers.insight import router as insight_router
app.include_router(insight_router)

# 피드백 라우터 (2026-11-03) — 랜딩의 피드백 버튼. nginx 가 /api/feedback 한
# 경로만 이리로 넘긴다(deploy/config/nginx.conf.in). 저장은 data/feedback/,
# Notion 은 설정이 있을 때만 사본으로 넣는다.
from gateway.routers.feedback import router as feedback_router
app.include_router(feedback_router)

# 데이터 분석 라우터 — local 설치에서만 등록한다(global 은 원시 데이터 업로드·긴 연산을 받지 않는다).
# 라우터 안에서도 모드·토큰을 다시 확인한다(gateway/routers/analysis.py).
from config.settings import is_global_mode as _is_global_mode
if not _is_global_mode():
    from gateway.routers.analysis import router as analysis_router
    app.include_router(analysis_router)


# === API Endpoints ===

@app.get("/")
async def root() -> dict:
    """루트 엔드포인트"""
    return {
        "name": settings.app_name,
        "status": "running",
        "docs": "/docs",
        "tools_endpoint": "/tools",
        "registered_agents": len(ToolRegistry.list_agents()),
    }


@app.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """
    헬스체크 엔드포인트

    Ollama, Redis 상태 확인
    """
    services = {}

    # Ollama 상태
    if app_state.llm_client:
        services["ollama"] = await app_state.llm_client.health_check()
    else:
        services["ollama"] = {"status": "not_initialized"}

    # Redis 상태 (State Manager)
    if app_state.state_manager:
        services["redis_state"] = await app_state.state_manager.health_check()
    else:
        services["redis_state"] = {"status": "not_initialized"}


    # 전체 상태 결정
    all_healthy = all(
        s.get("status") == "healthy"
        for s in services.values()
        if isinstance(s, dict)
    )

    return HealthResponse(
        status="healthy" if all_healthy else "degraded",
        services=services,
    )


@app.get("/system/resources")
async def system_resources() -> dict:
    """Current system load — CPU / GPU / memory / thermal / active jobs.

    Consumed by the Streamlit top-bar resource monitor.
    """
    from gateway.system_monitor import get_system_resources

    res = get_system_resources()
    if app_state.state_manager:
        try:
            res["sessions"] = await app_state.state_manager.session_count()
        except Exception:
            res["sessions"] = 0
        try:
            res["active_jobs"] = await app_state.state_manager.get_active_jobs()
        except Exception:
            res["active_jobs"] = 0
    else:
        res["sessions"] = 0
        res["active_jobs"] = 0

    from gateway.cluster_monitor import get_cluster_gpu_snapshot
    cluster = get_cluster_gpu_snapshot()
    res["cluster_enabled"] = cluster["enabled"]
    res["cluster_nodes"] = cluster["nodes"]  # [] if not enabled
    return res


@app.get("/system/capacity")
async def system_capacity() -> dict:
    """Capacity classification (ok / warn / block) for pre-flight gating.

    Consumed by Streamlit BEFORE submitting a query so the system can refuse
    overload before another job hits the LLM queue.
    """
    from gateway.system_monitor import get_system_resources, classify_capacity

    res = get_system_resources()
    active_jobs = 0
    if app_state.state_manager:
        try:
            active_jobs = await app_state.state_manager.get_active_jobs()
        except Exception:
            active_jobs = 0
    out = classify_capacity(active_jobs, res)
    # 실행 중인 데이터 분석 작업 수 — update.sh·restart.sh 가 재시작 전에 확인한다
    try:
        from analysis.runner import running_count
        out["analysis_running"] = await asyncio.to_thread(running_count)
    except Exception as e:
        logger.warning(f"analysis_running unavailable: {e}")
        out["analysis_running"] = None
    return out


async def _run_plan_phase(session_id: str, query: str, parameters: dict) -> None:
    """
    플랜 단계: Intent Analyzer → Story Matcher → plan_ready 상태로 일시정지

    사용자가 approve 하면 _run_execution_phase()가 Orchestrator를 실행.

    active_jobs 카운터: entry에서 +1, finally에서 -1 (예외 시에도 누수 방지).
    """
    if app_state.state_manager:
        await app_state.state_manager.increment_active_jobs()
    try:
        logger.info(f"Plan phase for session {session_id}: {query[:50]}...")

        # 상태 업데이트: running
        await app_state.state_manager.update(session_id, status="running")
        await app_state.state_manager.add_event(session_id, "pipeline_start", data={"query": query})

        # 1. Intent Analyzer
        intent_agent = ToolRegistry.get_agent_instance("Intent_Analyzer")
        if not intent_agent:
            raise RuntimeError("Intent_Analyzer not found")

        await app_state.state_manager.update(session_id, current_agent="Intent_Analyzer")
        await app_state.state_manager.add_event(session_id, "agent_start", agent_name="Intent_Analyzer")
        await app_state.state_manager.add_event(
            session_id, "agent_reasoning", agent_name="Intent_Analyzer",
            data={"message": "Analyzing query intent..."},
        )

        intent_input = AgentInput(query=query, session_id=session_id, parameters=parameters)
        intent_result = await intent_agent._execute_with_timing(intent_input)

        # Intent 분석 결과 reasoning 이벤트
        if intent_result.status == "success" and intent_result.result:
            primary = intent_result.result.get("primary_intent", "")
            entities = intent_result.result.get("entities", {})
            entity_str = ", ".join(
                f"{k}: {v}" for k, v in entities.items() if v
            ) if entities else "none"
            await app_state.state_manager.add_event(
                session_id, "agent_reasoning", agent_name="Intent_Analyzer",
                data={"message": f"Intent: {primary} | Entities: {entity_str}"},
            )

        await app_state.state_manager.add_agent_result(session_id, "Intent_Analyzer", intent_result.model_dump())
        await app_state.state_manager.add_event(
            session_id, "agent_complete",
            agent_name="Intent_Analyzer",
            data={"status": intent_result.status}
        )

        # 언어 감지 결과 추출
        lang = "ko"  # default
        if intent_result.result and isinstance(intent_result.result, dict):
            lang = intent_result.result.get("lang", "ko")

        # 1.5 general_question 조기 분기 — Story_Matcher를 아예 호출하지 않는다.
        #     Story_Matcher에는 confidence 임계값이 없어서 "안녕?" 같은 잡담에도
        #     항상 뭔가를 자신 있게 매칭한다(실측: general_question으로 분류된
        #     "안녕?"에 IMM_01을 match_score 0.95로 반환). 따라서 best_match 유무로는
        #     잡담을 걸러낼 수 없고, Intent 단계에서 미리 분기해야 한다.
        intent_result_data_early = intent_result.result if intent_result.result else {}
        primary_intent_early = intent_result_data_early.get("primary_intent", "")

        if primary_intent_early == "general_question":
            logger.info(
                f"general_question detected — skipping Story_Matcher for session {session_id}"
            )
            best_match = None
            story_id = "general_question_shortcut"
            # 빈 워크플로우([])를 쓰지 않는 이유: Orchestrator가 빈 워크플로우를
            # status="error"로 즉시 반환하고(orchestrator.py:183-189) 이 경우
            # 세션이 result 없이 끝나 사용자에게 아무 응답도 못 준다.
            # 외부 API를 쓰지 않는 LLM 전용 에이전트 1개만 실행한다.
            workflow = ["Inference_Agent"]
            workflow_details = []
            all_matches = []
            await app_state.state_manager.add_event(
                session_id, "agent_reasoning", agent_name="Intent_Analyzer",
                data={"message": "General question — answering directly without literature search."},
            )
        else:
            # 2. Story Matcher
            matcher_agent = ToolRegistry.get_agent_instance("Story_Matcher")
            if not matcher_agent:
                raise RuntimeError("Story_Matcher not found")

            await app_state.state_manager.update(session_id, current_agent="Story_Matcher")
            await app_state.state_manager.add_event(session_id, "agent_start", agent_name="Story_Matcher")
            await app_state.state_manager.add_event(
                session_id, "agent_reasoning", agent_name="Story_Matcher",
                data={"message": "Matching Story Template..."},
            )

            matcher_input = AgentInput(
                query=query,
                session_id=session_id,
                previous_results=[intent_result],
                parameters=parameters,
            )
            matcher_result = await matcher_agent._execute_with_timing(matcher_input)

            # Story 매칭 결과 reasoning 이벤트
            if matcher_result.status == "success" and matcher_result.result:
                matches = matcher_result.result.get("matches", [])
                action = matcher_result.result.get("action", "")
                if matches:
                    best = matches[0]
                    await app_state.state_manager.add_event(
                        session_id, "agent_reasoning", agent_name="Story_Matcher",
                        data={"message": f"Match: {best.get('name_en') or best.get('name', '')} (score: {best.get('match_score', 0):.2f}) → {action}"},
                    )

            await app_state.state_manager.add_agent_result(session_id, "Story_Matcher", matcher_result.model_dump())
            await app_state.state_manager.add_event(
                session_id, "agent_complete",
                agent_name="Story_Matcher",
                data={"status": matcher_result.status}
            )

            # 맞는 템플릿이 없으면(action="generate") Story_Generator 가
            # 새 워크플로우를 설계한다. 이게 원고가 말하는 Creative Fallback
            # 이다. 예전에는 이 분기가 없어서 action 값이 만들어지기만 하고
            # 아무도 읽지 않았고, 45개 중 "가장 덜 안 맞는 것"을 그냥 제안했다.
            generated = None
            if matcher_result.status == "success" and matcher_result.result:
                if matcher_result.result.get("action") == "generate":
                    generated = await _generate_story(
                        query, session_id, intent_result, parameters
                    )

            # Story 정보 추출 (best_match 없으면 matches[0] 사용)
            best_match = None
            if generated:
                best_match = generated
            elif matcher_result.result:
                best_match = matcher_result.result.get("best_match")
                if not best_match:
                    matches = matcher_result.result.get("matches", [])
                    if matches:
                        best_match = matches[0]

            if best_match:
                story_id = best_match.get("story_id", "unknown")
                workflow = best_match.get("workflow", [])
                workflow_details = best_match.get("workflow_details", [])
            else:
                # Fallback: 기본 워크플로우 사용 (매칭 실패 시)
                logger.warning(f"No matching story found, using fallback workflow")
                story_id = "fallback_workflow"

                # Intent에 따른 기본 워크플로우 선택
                intent_result_data = intent_result.result if intent_result.result else {}
                primary_intent = intent_result_data.get("primary_intent", "general")
                suggested_agents = intent_result_data.get("suggested_agents", [])

                if suggested_agents:
                    workflow = suggested_agents
                elif primary_intent == "literature_search":
                    workflow = ["Literature_Agent"]
                elif primary_intent == "sequence_analysis":
                    workflow = ["Sequence_Agent"]
                elif primary_intent == "protein_function":
                    workflow = ["Sequence_Agent", "Literature_Agent"]
                elif primary_intent == "general_question":
                    # 이중 안전망 — 실제로는 위쪽 조기 분기(1.5)에서 이미 걸러지므로
                    # 이 elif에는 거의 도달하지 않는다. 도달 가능한 경로는
                    # Story_Matcher가 matches를 아예 반환하지 않고(best_match=None)
                    # Intent가 general_question인 경우뿐인데, 조기 분기가 그보다
                    # 먼저 실행되므로 사실상 없다. 조기 분기가 실수로 제거되거나
                    # intent 키 이름이 바뀌었을 때를 대비해 방어적으로 남겨둔다.
                    workflow = ["Inference_Agent"]
                else:
                    workflow = ["Literature_Agent"]

                workflow_details = []

                await app_state.state_manager.add_event(
                    session_id, "fallback_workflow",
                    data={"reason": "No matching story", "workflow": workflow}
                )

            all_matches = []
            if matcher_result.result:
                all_matches = matcher_result.result.get("matches", [])

        # 플랜 저장 및 plan_ready 상태로 전환 — Orchestrator 실행 전 일시정지
        plan = {
            "story_id": story_id,
            "story_name": best_match.get("name", "") if best_match else "",
            "story_name_en": best_match.get("name_en", "") if best_match else "",
            "workflow": workflow,
            "workflow_details": workflow_details,
            "match_score": best_match.get("match_score", 0) if best_match else 0,
            "matches": all_matches,
            "lang": lang,
        }

        await app_state.state_manager.update(
            session_id,
            status="plan_ready",
            plan=plan,
            current_story=story_id,
            total_steps=len(workflow),
            current_agent=None,
        )
        await app_state.state_manager.add_event(
            session_id, "plan_ready",
            data={"story_id": story_id, "story_name": plan["story_name"], "workflow": workflow},
        )

        logger.info(f"Plan ready for session {session_id}: {story_id} ({len(workflow)} steps)")

    except asyncio.CancelledError:
        logger.info(f"Plan phase cancelled for session {session_id}")
        if app_state.state_manager:
            await app_state.state_manager.update(session_id, status="cancelled", current_agent=None)
            await app_state.state_manager.add_event(session_id, "cancelled", data={})
        raise
    except Exception as e:
        logger.error(f"Plan phase error for session {session_id}: {e}")
        await app_state.state_manager.update(
            session_id,
            status="error",
            current_agent=None,
        )
        await app_state.state_manager.add_event(
            session_id, "error",
            data={"message": str(e)}
        )
    finally:
        await _unregister_session_task(session_id)
        if app_state.state_manager:
            await app_state.state_manager.decrement_active_jobs()


async def _run_execution_phase(session_id: str, story_id: str | None = None) -> None:
    """
    실행 단계: plan_ready 이후 Orchestrator 실행

    Args:
        session_id: 세션 ID
        story_id: 사용자가 대안으로 선택한 Story ID (없으면 plan의 기본 story 사용)

    active_jobs 카운터: entry +1, finally -1 — plan-phase의 동일 패턴.
    """
    if app_state.state_manager:
        await app_state.state_manager.increment_active_jobs()
    try:
        session = await app_state.state_manager.get(session_id)
        if not session:
            raise RuntimeError(f"Session not found: {session_id}")

        plan = session.plan
        query = session.user_query
        parameters = session.metadata or {}

        # 사용자가 다른 story를 선택한 경우: StoryRegistry에서 워크플로우 로드
        if story_id and story_id != plan.get("story_id"):
            from stories import StoryRegistry
            template = StoryRegistry.get(story_id)
            if template:
                legacy = template.to_legacy_dict()
                workflow = legacy.get("workflow", plan.get("workflow", []))
                # to_legacy_dict()가 내보내는 확장 필드는 밑줄 접두사가 붙는다
                # (stories/schemas.py:88). plan을 거쳐 오는 경로는 Story_Matcher가
                # 이미 밑줄 없는 이름으로 옮겨 담지만(story_matcher.py:351,409),
                # 여기는 템플릿에서 직접 읽으므로 원래 키를 써야 한다. 틀리면
                # 항상 []가 되어 DAG가 유실되고 전 단계가 순차 실행으로 강등된다.
                workflow_details = legacy.get("_workflow_details", [])
                plan_story_id = story_id
                logger.info(f"User selected alternative story: {story_id}")
            else:
                logger.warning(f"Alternative story {story_id} not found, using original plan")
                workflow = plan.get("workflow", [])
                workflow_details = plan.get("workflow_details", [])
                plan_story_id = plan.get("story_id", "unknown")
        else:
            workflow = plan.get("workflow", [])
            workflow_details = plan.get("workflow_details", [])
            plan_story_id = plan.get("story_id", "unknown")

        # 이전 에이전트 결과 복원 (Intent, Matcher)
        from agents.base import AgentOutput
        previous_results = []
        agent_results = session.agent_results or {}
        for agent_key in ("Intent_Analyzer", "Story_Matcher"):
            if agent_key in agent_results:
                try:
                    previous_results.append(AgentOutput.model_validate(agent_results[agent_key]))
                except Exception:
                    pass

        await app_state.state_manager.update(
            session_id,
            status="running",
            current_story=plan_story_id,
            total_steps=len(workflow),
        )

        # Orchestrator 실행
        orchestrator = ToolRegistry.get_agent_instance("Orchestrator")
        if not orchestrator:
            raise RuntimeError("Orchestrator not found")

        orchestrator.set_state_manager(app_state.state_manager)

        await app_state.state_manager.update(session_id, current_agent="Orchestrator")
        await app_state.state_manager.add_event(session_id, "agent_start", agent_name="Orchestrator")
        await app_state.state_manager.add_event(
            session_id, "agent_reasoning", agent_name="Orchestrator",
            data={"message": f"Workflow execution started: {' → '.join(workflow)}"},
        )

        lang = plan.get("lang", "ko")

        orchestrator_input = AgentInput(
            query=query,
            session_id=session_id,
            previous_results=previous_results,
            parameters={
                "story_id": plan_story_id,
                "workflow": workflow,
                "workflow_details": workflow_details,
                "lang": lang,
                **parameters,
            },
        )

        orchestrator_result = await orchestrator._execute_with_timing(orchestrator_input)

        await app_state.state_manager.add_agent_result(session_id, "Orchestrator", orchestrator_result.model_dump())
        await app_state.state_manager.add_event(
            session_id, "agent_complete",
            agent_name="Orchestrator",
            data={"status": orchestrator_result.status}
        )

        # 워크플로우 결과에서 에이전트별 결과 추출
        # _broadcast_complete()가 이미 전체 AgentOutput(metadata 포함)을 저장했으므로
        # 아직 저장되지 않은 에이전트(error/skip 케이스)만 WorkflowStep fallback으로 저장
        if orchestrator_result.result and "steps" in orchestrator_result.result:
            current_state = await app_state.state_manager.get(session_id)
            existing_results = current_state.agent_results if current_state else {}
            for step in orchestrator_result.result["steps"]:
                agent_name = step.get("agent_name")
                if agent_name and not existing_results.get(agent_name):
                    await app_state.state_manager.add_agent_result(session_id, agent_name, step)

        # 최종 상태 업데이트
        final_status = "completed" if orchestrator_result.status == "success" else "partial"
        await app_state.state_manager.update(
            session_id,
            status=final_status,
            current_step=len(workflow),
            current_agent=None,
        )
        await app_state.state_manager.add_event(
            session_id, "pipeline_complete",
            data={"status": final_status, "story_id": plan_story_id}
        )

        logger.info(f"Execution completed for session {session_id}: {final_status}")

    except asyncio.CancelledError:
        logger.info(f"Execution phase cancelled for session {session_id}")
        if app_state.state_manager:
            await app_state.state_manager.update(session_id, status="cancelled", current_agent=None)
            await app_state.state_manager.add_event(session_id, "cancelled", data={})
        raise
    except Exception as e:
        logger.error(f"Execution phase error for session {session_id}: {e}")
        await app_state.state_manager.update(
            session_id,
            status="error",
            current_agent=None,
        )
        await app_state.state_manager.add_event(
            session_id, "error",
            data={"message": str(e)}
        )
    finally:
        await _unregister_session_task(session_id)
        if app_state.state_manager:
            await app_state.state_manager.decrement_active_jobs()


async def _generate_story(
    query: str,
    session_id: str,
    intent_result: AgentOutput,
    parameters: dict | None,
) -> dict | None:
    """맞는 템플릿이 없을 때 Story_Generator 로 워크플로우를 새로 만든다.

    원고 §1.4 기여 2번의 "Creative Fallback" 이 이 경로다. 반환 형식을
    Story_Matcher 의 match dict 에 맞춰 두면 아래 플랜 생성 코드가 템플릿과
    생성물을 구분하지 않고 그대로 쓴다.

    실패하면 None 을 돌려준다 — 생성이 안 됐다고 파이프라인을 죽이면
    안 된다. 그 경우 기존대로 "가장 덜 안 맞는 템플릿" 으로 넘어간다.
    """
    gen = ToolRegistry.get_agent_instance("Story_Generator")
    if not gen:
        logger.warning("Story_Generator not registered — skipping generation")
        return None

    sm = app_state.state_manager
    if sm:
        await sm.update(session_id, current_agent="Story_Generator")
        await sm.add_event(session_id, "agent_start", agent_name="Story_Generator")
        await sm.add_event(
            session_id, "agent_reasoning", agent_name="Story_Generator",
            data={"message": "No template matched — designing a new workflow..."},
        )

    try:
        result = await gen._execute_with_timing(
            AgentInput(
                query=query,
                session_id=session_id,
                previous_results=[intent_result],
                parameters=parameters,
            )
        )
    except Exception as e:
        logger.error(f"Story generation failed for session {session_id}: {e}")
        if sm:
            await sm.add_event(
                session_id, "agent_complete", agent_name="Story_Generator",
                data={"status": "error"},
            )
        return None

    data = result.result or {}
    workflow = data.get("workflow") or []
    if sm:
        await sm.add_agent_result(session_id, "Story_Generator", result.model_dump())
        await sm.add_event(
            session_id, "agent_complete", agent_name="Story_Generator",
            data={"status": result.status},
        )

    if not workflow:
        logger.warning(f"Story_Generator returned no workflow (session {session_id})")
        return None

    logger.info(
        f"Generated workflow for session {session_id}: {' -> '.join(workflow)}"
    )
    # 생성물임을 story_id 와 is_generated 로 표시한다. 원고 §2.1 설계 원칙
    # (ii) 가 "synthesized 임을 반드시 표시" 라고 못박고 있고, 플랜 카드가
    # 이걸 읽어 사용자에게 알릴 수 있어야 한다.
    return {
        "story_id": data.get("story_id") or "GEN_AUTO",
        "name": data.get("name") or "자동 생성 워크플로우",
        "description": data.get("description", ""),
        "workflow": workflow,
        "workflow_details": [{"agent": a, "depends_on": []} for a in workflow],
        "match_score": 0.0,
        "is_generated": True,
        "generation_reasoning": data.get("reasoning", ""),
    }


@app.post("/query", response_model=QueryResponse)
async def submit_query(request: QueryRequest) -> QueryResponse:
    """
    질의 제출 엔드포인트

    세션을 생성하고 비동기 처리 시작
    """
    # 세션 ID 생성 또는 사용
    session_id = request.session_id or str(uuid.uuid4())

    if not app_state.state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    if request.session_id:
        existing_task = _session_tasks.get(session_id)
        if existing_task and not existing_task.done():
            raise HTTPException(
                status_code=409,
                detail=f"Session {session_id} already has an active task in progress",
            )
        if await app_state.state_manager.exists(session_id):
            raise HTTPException(
                status_code=409,
                detail=f"Session {session_id} already exists; use a new session_id or delete the old session first",
            )

    # 세션 상태 생성
    await app_state.state_manager.create(
        session_id=session_id,
        user_query=request.query,
        status="pending",
        metadata=request.parameters,
    )


    # 백그라운드에서 플랜 단계 시작 (Intent → Story Match → plan_ready)
    # asyncio.create_task로 직접 스케줄 — approve_plan과 동일한 방식으로 통일하고,
    # _session_tasks 등록을 task 생성과 원자적으로 수행해 중복 제출을 막는다.
    task = await _try_register_session_task(
        session_id, _run_plan_phase(session_id, request.query, request.parameters)
    )
    if task is None:
        raise HTTPException(
            status_code=409,
            detail=f"Session {session_id} already has an active task in progress",
        )

    return QueryResponse(
        session_id=session_id,
        status="pending",
        message="Query submitted. Processing started in background.",
    )


@app.post("/session/{session_id}/approve")
async def approve_plan(session_id: str, request: Request) -> dict:
    """
    플랜 승인 엔드포인트

    plan_ready 상태의 세션을 승인하여 Orchestrator 실행 시작.
    body에 story_id를 포함하면 대안 Story로 실행.
    """
    if not app_state.state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    body = {}
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            body = await request.json()
        except Exception:
            body = {}

    story_id = body.get("story_id")

    session = await app_state.state_manager.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # COPAL Insight 세션도 plan_ready 상태에 도달하므로(플랜 모드), 이 Apps 전용
    # 엔드포인트가 Insight 세션을 실수로 실행하지 않도록 명시적으로 거부한다.
    # Insight는 Story/DAG 대신 4-에이전트 고정 파이프라인이라 실행 경로가 다르다.
    if (session.metadata or {}).get("kind") == "insight":
        raise HTTPException(
            status_code=400,
            detail="This session belongs to COPAL Insight — "
                   "use POST /insight/{id}/approve_plan instead.",
        )

    if session.status != "plan_ready":
        raise HTTPException(status_code=400, detail=f"Session not in plan_ready state (current: {session.status})")

    task = await _try_register_session_task(
        session_id, _run_execution_phase(session_id, story_id)
    )
    if task is None:
        raise HTTPException(
            status_code=409,
            detail=f"Session {session_id} already has an active task in progress",
        )

    await app_state.state_manager.update(session_id, status="running")
    await app_state.state_manager.add_event(
        session_id, "plan_approved",
        data={"story_id": story_id or session.plan.get("story_id", "")},
    )

    return {"status": "approved", "session_id": session_id}


@app.get("/session/{session_id}")
async def get_session(session_id: str) -> dict:
    """세션 상태 조회"""
    if not app_state.state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    state = await app_state.state_manager.get(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    return state.model_dump()


@app.delete("/session/{session_id}")
async def delete_session(session_id: str) -> dict:
    """세션 삭제"""
    if not app_state.state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    deleted = await app_state.state_manager.delete(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")

    return {"status": "deleted", "session_id": session_id}


@app.post("/session/{session_id}/cancel")
async def cancel_session(session_id: str) -> dict:
    """세션 취소 — 진행 중인 Ollama 추론 포함 asyncio Task를 즉시 중단"""
    if not app_state.state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    task = _session_tasks.get(session_id)
    if task and not task.done():
        task.cancel()
        logger.info(f"Task cancelled for session {session_id}")
        cancelled = True
    else:
        cancelled = False

    # 세션 상태도 즉시 cancelled로 표시 (Task cancel 콜백이 업데이트하지만 non-blocking 보장)
    state = await app_state.state_manager.get(session_id)
    if state:
        await app_state.state_manager.update(session_id, status="cancelled", current_agent=None)
        await app_state.state_manager.add_event(session_id, "cancelled", data={"by": "user"})

    return {"status": "cancelled", "session_id": session_id, "task_cancelled": cancelled}


@app.get("/session/{session_id}/events")
async def get_session_events(
    session_id: str,
    since: float = Query(0, description="Unix timestamp - 이후 이벤트만 반환"),
) -> list[dict]:
    """
    세션 이벤트 목록 조회 (폴링용)

    HTTP 폴링을 통해 실시간 상태 업데이트 수신
    """
    if not app_state.state_manager:
        raise HTTPException(status_code=503, detail="State manager not initialized")

    events = await app_state.state_manager.get_events(session_id, since)
    return [event.model_dump(mode="json") for event in events]


# === Development Entry Point ===

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "gateway.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
    )

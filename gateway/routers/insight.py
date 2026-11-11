"""COPAL Insight Endpoints — 분석 결과 테이블 → 영문 논문 자동 작성 (Phase 4).

Phase 1~3에서 만든 순수 컴포넌트(table_analyzer)와 InsightOrchestrator를
게이트웨이에 노출한다. 기존 /query·/session/* 엔드포인트의 세션/태스크 인프라
(_try_register_session_task / _unregister_session_task / active_jobs 게이트 /
classify_capacity)를 그대로 재사용한다.

순환 import 방지: gateway.main은 이 모듈을 import해서 include_router 하므로,
이 모듈에서 gateway.main의 공유 인프라(app_state, 태스크 레지스트리 헬퍼)는
모듈 최상위가 아니라 요청 처리 시점에 지연 import 한다.
"""
import asyncio
import io
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from loguru import logger

from agents.base.llm_client import reset_response_lang, set_response_lang
from agents.insight import (
    load_and_analyze,
    TableAnalysisError,
    TableTooLargeError,
    InsightOrchestrator,
)

router = APIRouter(prefix="/insight", tags=["Insight"])

# 업로드된 실제 테이블(전체, head_str 미리보기가 아님)을 세션 동안 보관하는 위치.
# Results_Agent가 sandbox에서 실제 데이터를 분석하려면 원본 전체가 필요하다
# (df_summary만으로는 head 10행뿐이라 부족) — /upload 시점에 CSV로 영속화해두고
# session_id로 다시 찾는다. 세션 TTL(2시간)과 별개로 디스크에 남으므로 따로 지운다.
#
# 이용 약관은 "올린 표는 24시간 안에 삭제된다"고 적는다. 그 문장이 참이려면
#   - 업로드가 없어도 지워져야 한다 → API 가 시작할 때와 그 뒤 한 시간마다 훑는다
#     (예전에는 다음 업로드가 올 때만 지워서, 업로드가 끊기면 파일이 계속 남았다)
#   - 훑는 간격만큼 늦어질 수 있다 → 기준을 23시간으로 잡는다(23h + 1h = 24h)
# 두 값을 바꾸면 약관 문장과 tests/test_insight_upload_limits.py 도 함께 본다.
_INSIGHT_UPLOADS_DIR = Path(__file__).resolve().parents[2] / "data" / "insight_uploads"
UPLOAD_MAX_AGE_HOURS = 23
UPLOAD_SWEEP_SECONDS = 3600


def _cleanup_old_uploads(max_age_hours: int = UPLOAD_MAX_AGE_HOURS) -> int:
    """max_age_hours 보다 오래된 업로드 표를 지우고 지운 개수를 돌려준다.

    지우지 못한 파일은 경고로 남기고 나머지를 계속 지운다 — 다음 훑기에서 다시 시도된다.
    """
    import time as _time

    removed = 0
    try:
        if not _INSIGHT_UPLOADS_DIR.is_dir():
            return 0
        cutoff = _time.time() - max_age_hours * 3600
        for f in _INSIGHT_UPLOADS_DIR.glob("*.csv"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
                    removed += 1
            except OSError as e:
                logger.warning(f"Insight upload not removed ({f.name}): {e}")
    except Exception as e:
        logger.warning(f"Insight upload cleanup skipped: {e}")
    return removed


async def sweep_uploads_forever() -> None:
    """시작할 때 한 번, 그 뒤 UPLOAD_SWEEP_SECONDS 마다 오래된 업로드 표를 지운다."""
    while True:
        removed = await asyncio.to_thread(_cleanup_old_uploads)
        if removed:
            logger.info(f"Insight upload sweep: removed {removed} file(s)")
        await asyncio.sleep(UPLOAD_SWEEP_SECONDS)


# === Request Models ===

class InsightGenerateRequest(BaseModel):
    """구조화 입력 — 업로드된 세션(session_id)의 df_summary와 결합해 논문 생성.

    extra="allow": field/research_goal/... 외에 추가 컨텍스트 필드도 그대로
    structured_input에 흘려보낸다(ContextValidator/페르소나 프롬프트가 소비).
    """
    model_config = ConfigDict(extra="allow")

    session_id: str
    field: str | None = None
    research_goal: str | None = None
    hypothesis: str | None = None
    study_type: str | None = None
    group_column: str | None = None
    expected_groups: list[str] | None = None
    analysis_intent: str | None = None
    key_columns: list[str] | None = None


class InsightClarifyRequest(BaseModel):
    """clarifying_questions에 대한 사용자 답변.

    extra="allow": 사용자가 특정 필드(예: group_column)를 직접 정정해 보낼 수도
    있어 추가 키를 그대로 structured_input에 병합한다.
    """
    model_config = ConfigDict(extra="allow")

    answers: Any = None  # list[str] | dict | str — 자유 형식


class InsightApprovePlanRequest(BaseModel):
    """plan_ready 상태에서 사용자가 플랜에 응답한 내용.

    - `action="approve"`: 명시적 승인 버튼 (분류 없이 즉시 실행)
    - `message="<자유 텍스트>"`: 채팅형 응답 — fast-path 승인 토큰이면 즉시 실행,
      아니면 approve/revise/question/unclear로 분류
    둘 다 비어 있으면 400.
    """
    model_config = ConfigDict(extra="allow")

    action: str | None = None
    message: str | None = None


# === 공유 인프라 접근 (지연 import) ===

def _gw():
    """gateway.main 모듈 참조 (요청 시점 지연 import로 순환 import 회피)."""
    import gateway.main as gw_main
    return gw_main


def _require_state_manager():
    sm = _gw().app_state.state_manager
    if not sm:
        raise HTTPException(status_code=503, detail="State manager not initialized")
    return sm


def _structured_input_from_request(req: InsightGenerateRequest) -> dict:
    """요청 모델을 structured_input dict로 변환 (session_id 제외, None 드롭)."""
    data = req.model_dump(exclude_none=True)
    data.pop("session_id", None)
    return data


async def _set_meta(session_id: str, **kv) -> None:
    """세션 metadata를 clobber 없이 병합 갱신 (df_summary/structured_input 등 보존)."""
    sm = _require_state_manager()
    state = await sm.get(session_id)
    meta = dict(state.metadata) if state and state.metadata else {}
    meta.update(kv)
    await sm.update(session_id, metadata=meta)


def _make_progress_callback(session_id: str):
    """InsightOrchestrator 진행률 콜백 → StateManager 이벤트로 기록.

    콜백 시그니처는 (source, message, data) — BaseAgent.emit_progress /
    기존 Orchestrator._make_progress_callback과 동일해 페르소나 에이전트에도
    그대로 주입된다.
    """
    async def callback(source: str, message: str, data: dict) -> None:
        gw = _gw()
        event_data = {"message": message, **(data or {})}
        if gw.app_state.state_manager:
            try:
                await gw.app_state.state_manager.add_event(
                    session_id, "agent_reasoning",
                    agent_name=source, data=event_data,
                )
            except Exception as e:
                logger.warning(f"Insight progress event error: {e}")

    return callback


# === Worker coroutine ===

async def _run_insight_plan_phase(
    session_id: str,
    structured_input: dict,
    df_summary: dict,
) -> None:
    """플랜 단계 워커: 컨텍스트 검증 → plan_ready로 일시정지 (에이전트 실행 0건).

    검증이 실패하면 지금까지와 완전히 동일하게 needs_clarification으로 나간다.
    검증을 통과하면 plan_summary/context_schema를 세션에 저장하고 plan_ready로
    멈춘다 — 실제 4-에이전트 실행은 POST /insight/{id}/approve_plan 이후.

    active_jobs 카운터 entry +1 / finally -1, CancelledError 재전파는
    기존 _run_execution_phase / 옛 _run_insight_generation 패턴 그대로.
    """
    import asyncio

    gw = _gw()
    sm = gw.app_state.state_manager
    if sm:
        await sm.increment_active_jobs()
    try:
        logger.info(f"Insight plan phase for session {session_id}")
        await sm.update(session_id, status="running", current_agent="InsightOrchestrator")
        await sm.add_event(
            session_id, "pipeline_start", data={"kind": "insight", "phase": "plan"}
        )

        orchestrator = InsightOrchestrator(
            progress_callback=_make_progress_callback(session_id)
        )
        result = await orchestrator.prepare_plan(
            structured_input=structured_input,
            df_summary=df_summary,
        )

        status = result.get("status")

        if status == "needs_clarification":
            # 에러가 아님 — 사용자 확인 대기 상태로 일시정지
            await sm.add_agent_result(session_id, "InsightOrchestrator", result)
            await sm.update(session_id, status="needs_clarification", current_agent=None)
            await sm.add_event(
                session_id, "needs_clarification",
                data={
                    "clarifying_questions": result.get("clarifying_questions", []),
                    "blocking_errors": result.get("blocking_errors", []),
                },
            )
            logger.info(f"Insight session {session_id}: needs_clarification")
            return

        # 검증 통과 → 플랜 승인 대기
        plan_summary = result.get("plan_summary", "")
        context_schema = result.get("context_schema") or {}
        lang = result.get("lang", "ko")

        await _set_meta(
            session_id,
            plan_summary=plan_summary,
            context_schema=context_schema,
            plan_lang=lang,
        )
        # 이전 실행에서 남은 needs_clarification 결과를 여기서 덮어써 제거한다
        # (안 그러면 status=plan_ready인데 result에 옛 질문이 남아 UI가 헷갈린다).
        await sm.add_agent_result(session_id, "InsightOrchestrator", result)
        await sm.update(session_id, status="plan_ready", current_agent=None)
        await sm.add_event(
            session_id, "plan_ready",
            data={"kind": "insight", "plan_summary": plan_summary, "lang": lang},
        )
        logger.info(f"Insight plan ready for session {session_id}")

    except asyncio.CancelledError:
        logger.info(f"Insight plan phase cancelled for session {session_id}")
        if sm:
            await sm.update(session_id, status="cancelled", current_agent=None)
            await sm.add_event(session_id, "cancelled", data={})
        raise
    except Exception as e:
        logger.error(f"Insight plan phase error for session {session_id}: {e}")
        if sm:
            await sm.update(session_id, status="error", current_agent=None)
            await sm.add_event(session_id, "error", data={"message": str(e)})
    finally:
        await gw._unregister_session_task(session_id)
        if sm:
            await sm.decrement_active_jobs()


async def _run_insight_execute_phase(
    session_id: str,
    context_schema: dict,
    df_summary: dict,
    table_csv_path: str | None = None,
) -> None:
    """실행 단계 워커: 승인된 플랜으로 4개 페르소나 에이전트를 실행.

    옛 _run_insight_generation의 몸통(상태 업데이트/이벤트/에러 핸들링/finally)을
    그대로 유지하고, 오케스트레이터 호출만 execute_plan()으로 바꾼 것이다.
    context_schema는 plan 단계에서 확정된 값이라 재검증하지 않는다.
    """
    import asyncio

    gw = _gw()
    sm = gw.app_state.state_manager
    if sm:
        await sm.increment_active_jobs()
    try:
        logger.info(f"Insight execution for session {session_id}")
        await sm.update(session_id, status="running", current_agent="InsightOrchestrator")
        await sm.add_event(
            session_id, "pipeline_start", data={"kind": "insight", "phase": "execute"}
        )

        orchestrator = InsightOrchestrator(
            progress_callback=_make_progress_callback(session_id)
        )
        # 플랜 단계에서 정한 언어를 실행 단계로 넘긴다 (진행 문구·섹션 에이전트 문구)
        state = await sm.get(session_id)
        plan_lang = ((state.metadata or {}) if state else {}).get("plan_lang")
        result = await orchestrator.execute_plan(
            context_schema=context_schema,
            df_summary=df_summary,
            table_csv_path=table_csv_path,
            session_id=session_id,
            lang=plan_lang,
        )

        status = result.get("status")

        # 정상 완료 (success | partial)
        await sm.add_agent_result(session_id, "InsightOrchestrator", result)
        final_status = "completed" if status == "success" else "partial"
        await sm.update(session_id, status=final_status, current_agent=None)
        await sm.add_event(
            session_id, "pipeline_complete",
            data={"status": final_status, "kind": "insight"},
        )
        logger.info(f"Insight generation completed for session {session_id}: {final_status}")

    except asyncio.CancelledError:
        logger.info(f"Insight generation cancelled for session {session_id}")
        if sm:
            await sm.update(session_id, status="cancelled", current_agent=None)
            await sm.add_event(session_id, "cancelled", data={})
        raise
    except Exception as e:
        logger.error(f"Insight generation error for session {session_id}: {e}")
        if sm:
            await sm.update(session_id, status="error", current_agent=None)
            await sm.add_event(session_id, "error", data={"message": str(e)})
    finally:
        await gw._unregister_session_task(session_id)
        if sm:
            await sm.decrement_active_jobs()


async def _check_capacity_or_reject() -> None:
    """제출 전 캐패시티 게이트 — block이면 503으로 거부."""
    from gateway.system_monitor import get_system_resources, classify_capacity

    sm = _gw().app_state.state_manager
    active_jobs = 0
    if sm:
        try:
            active_jobs = await sm.get_active_jobs()
        except Exception:
            active_jobs = 0
    verdict = classify_capacity(active_jobs, get_system_resources())
    if verdict.get("status") == "block":
        raise HTTPException(
            status_code=503,
            detail=verdict.get("reason") or "System at capacity; try again shortly.",
        )


async def _launch_plan_phase(
    session_id: str, structured_input: dict, df_summary: dict,
) -> None:
    """캐패시티 확인 → 플랜 단계 태스크 원자적 등록. 중복이면 409, 여유 없으면 503.

    플랜 단계는 가볍지만 ContextValidator가 LLM(balanced)을 1회 호출할 수 있으므로
    캐패시티 게이트를 그대로 유지한다.
    """
    await _check_capacity_or_reject()
    task = await _gw()._try_register_session_task(
        session_id,
        _run_insight_plan_phase(session_id, structured_input, df_summary),
    )
    if task is None:
        raise HTTPException(
            status_code=409,
            detail=f"Session {session_id} already has an active task in progress",
        )


async def _launch_execute_phase(
    session_id: str, context_schema: dict, df_summary: dict,
    table_csv_path: str | None = None,
) -> None:
    """캐패시티 확인 → 실행 단계 태스크 원자적 등록. 중복 승인이면 409."""
    await _check_capacity_or_reject()
    task = await _gw()._try_register_session_task(
        session_id,
        _run_insight_execute_phase(
            session_id, context_schema, df_summary, table_csv_path
        ),
    )
    if task is None:
        raise HTTPException(
            status_code=409,
            detail=f"Session {session_id} already has an active task in progress",
        )


# === Endpoints ===

@router.post("/upload", summary="분석 결과 테이블 업로드 + 구조 요약")
async def upload_table(
    file: UploadFile = File(..., description="CSV 또는 Excel 파일 (≤50MB)"),
    group_column: str | None = Form(None, description="그룹 컬럼 (선택)"),
    lang: str = Form("ko", description="오류 문구 언어 (ko|en)"),
) -> dict:
    """CSV/Excel을 받아 구조/통계 요약(df_summary)을 만들고 세션에 임시 저장.

    Returns:
        {"session_id": str, "df_summary": {...}}
        df_summary는 columns/dtypes/n_rows/group_value_counts/head_str 등을 포함해
        사용자가 group_column을 고를 수 있게 한다.

    Errors:
        413 파일 50MB 초과, 400 파싱/구조 오류.
    """
    import asyncio

    sm = _require_state_manager()

    raw = await file.read()
    buffer = io.BytesIO(raw)
    # analyze_table의 file_type 인자는 확장자(또는 "excel"/"csv")를 기대함 —
    # 전체 파일명(예: "results.xlsx")을 그대로 넘기면 "xlsx"/"xls"/"excel"과
    # 매치되지 않아 CSV로 오판되어 Excel 바이너리를 read_csv()로 읽다 깨짐.
    file_ext = Path(file.filename).suffix if file.filename else None

    # 표 분석이 내는 오류 문구는 tr() 로 갈린다 — 컨텍스트에 언어를 넣어야 영문 모드에서 영어로 나온다.
    lang_token = set_response_lang(lang if lang in ("ko", "en") else "ko")
    try:
        # load_and_analyze는 blocking(pandas) — 이벤트 루프 밖 스레드에서 실행.
        # df_summary(요약)뿐 아니라 df(전체 실제 데이터)도 함께 받아 아래에서
        # 영속화한다 — Results_Agent가 sandbox에서 "진짜" 데이터를 분석하려면
        # head_str 10행 미리보기가 아니라 전체 테이블이 필요하기 때문.
        df, df_summary = await asyncio.to_thread(
            load_and_analyze, buffer,
            group_column,
            file_ext,
        )
    except TableTooLargeError as e:
        raise HTTPException(status_code=413, detail=str(e))
    except TableAnalysisError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        reset_response_lang(lang_token)

    session_id = str(uuid.uuid4())

    # 실제 전체 테이블을 CSV로 영속화 (Excel도 CSV로 정규화 — Results_Agent가
    # 항상 하나의 형식만 다루면 되도록). 실패해도 파이프라인은 계속 진행하고
    # (fallback: 나중에 Results_Agent가 실제 데이터 없이 처리) 경고만 남긴다.
    table_csv_path: str | None = None
    try:
        await asyncio.to_thread(_cleanup_old_uploads)
        _INSIGHT_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        csv_path = _INSIGHT_UPLOADS_DIR / f"{session_id}.csv"
        await asyncio.to_thread(df.to_csv, csv_path, index=False)
        table_csv_path = str(csv_path)
    except Exception as e:
        logger.warning(f"Failed to persist uploaded table for {session_id}: {e}")

    await sm.create(
        session_id=session_id,
        user_query="[COPAL Insight]",
        status="uploaded",
        metadata={
            "kind": "insight",
            "df_summary": df_summary,
            "filename": file.filename,
            "table_csv_path": table_csv_path,
        },
    )
    await sm.add_event(
        session_id, "insight_uploaded",
        data={"n_rows": df_summary["n_rows"], "n_cols": df_summary["n_cols"]},
    )

    return {"session_id": session_id, "df_summary": df_summary}


@router.post("/generate", summary="플랜 단계 시작 (검증 → 승인 대기)")
async def generate_paper(request: InsightGenerateRequest) -> dict:
    """업로드된 세션의 df_summary + 구조화 입력으로 **플랜 단계**를 백그라운드 실행.

    캐패시티 게이트 통과 → 원자적 중복 방지 등록 → 워커가 컨텍스트를 검증하고
    실행 계획을 만든 뒤 `plan_ready`로 일시정지한다. 실제 논문 생성은 사용자가
    POST /insight/{id}/approve_plan 으로 승인한 뒤에 시작된다.

    폴링(GET /insight/{id})으로 도달 가능한 상태:
        needs_clarification → 검증 실패, clarify로 되묻기
        plan_ready          → plan_summary 확인 후 approve_plan

    Returns:
        {"session_id": str, "status": "running"}
    """
    sm = _require_state_manager()
    session_id = request.session_id

    state = await sm.get(session_id)
    if not state:
        raise HTTPException(
            status_code=404,
            detail=f"Session {session_id} not found. Upload a table first (POST /insight/upload).",
        )

    meta = state.metadata or {}
    df_summary = meta.get("df_summary")
    if not df_summary:
        raise HTTPException(
            status_code=400,
            detail="No uploaded table for this session. Upload first (POST /insight/upload).",
        )

    structured_input = _structured_input_from_request(request)
    await _set_meta(session_id, structured_input=structured_input)

    await _launch_plan_phase(session_id, structured_input, df_summary)

    return {"session_id": session_id, "status": "running"}


@router.post("/{session_id}/clarify", summary="clarifying 답변 제출 후 재실행")
async def clarify(session_id: str, request: InsightClarifyRequest) -> dict:
    """needs_clarification 상태에서 사용자 답변을 병합해 논문 생성을 재실행.

    답변은 (a) structured_input["clarification_answers"]에 저장하고 (b) hypothesis
    텍스트에도 덧붙여 validator/페르소나 프롬프트가 참조하게 한다. 추가로 요청 body에
    직접 넣은 필드(예: group_column 정정)는 structured_input에 그대로 병합한다.

    Returns:
        {"session_id": str, "status": "running"}
    """
    sm = _require_state_manager()

    state = await sm.get(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    meta = state.metadata or {}
    df_summary = meta.get("df_summary")
    if not df_summary:
        raise HTTPException(
            status_code=400,
            detail="No uploaded table for this session. Upload first (POST /insight/upload).",
        )

    structured_input = dict(meta.get("structured_input") or {})

    # 사용자 답변 병합
    overrides = request.model_dump(exclude_none=True)
    answers = overrides.pop("answers", None)
    if answers is not None:
        structured_input["clarification_answers"] = answers
        answer_text = _stringify_answers(answers)
        if answer_text:
            existing = structured_input.get("hypothesis") or ""
            structured_input["hypothesis"] = (
                f"{existing}\n\n[사용자 추가 설명] {answer_text}".strip()
            )
    # body의 나머지 필드는 직접 정정으로 간주하고 그대로 덮어쓴다
    structured_input.update(overrides)

    await _set_meta(session_id, structured_input=structured_input)

    await _launch_plan_phase(session_id, structured_input, df_summary)

    return {"session_id": session_id, "status": "running"}


@router.post("/{session_id}/approve_plan", summary="플랜 승인 / 수정 / 질문")
async def approve_insight_plan(
    session_id: str, request: InsightApprovePlanRequest
) -> dict:
    """plan_ready 상태에서 사용자의 플랜 응답을 처리한다.

    Request body (둘 중 최소 하나 필요, 없으면 400):
        {"action": "approve"}          — 승인 버튼 (분류 없이 즉시 실행)
        {"message": "<자유 텍스트>"}    — 채팅형 응답 (fast-path 또는 LLM 분류)

    Responses:
        approve  → {"session_id", "action": "approve", "status": "running"}
                   (4-에이전트 실행 백그라운드 시작 — 이후 GET /insight/{id} 폴링)
        revise   → {"session_id", "action": "revise", "status": "plan_ready",
                    "plan_summary": "<새 플랜>", "context_schema": {...}}
        question → {"session_id", "action": "question", "status": "plan_ready",
                    "answer": "...", "plan_summary": "<현재 플랜 그대로>"}
        unclear  → {"session_id", "action": "unclear", "status": "plan_ready",
                    "message": "<안내 문구>", "plan_summary": "<현재 플랜 그대로>"}

    revise/question/unclear는 **동기 응답**이다 — 폴링 없이 즉시 새 플랜/답변을
    화면에 그릴 수 있다. approve만 백그라운드 태스크를 띄운다.

    Errors:
        400 body가 비었거나 세션이 plan_ready가 아님 / 플랜 컨텍스트 유실
        404 세션 없음, 409 이미 실행 중인 태스크 존재, 503 캐패시티 부족
    """
    from agents.insight.plan_classifier import (
        classify_plan_feedback,
        is_obvious_approval,
        question_reminder,
        revise_plan_summary,
        unclear_guidance,
    )

    sm = _require_state_manager()

    state = await sm.get(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    if state.status != "plan_ready":
        raise HTTPException(
            status_code=400,
            detail=f"Session not in plan_ready state (current: {state.status})",
        )

    action_in = (request.action or "").strip().lower()
    message = (request.message or "").strip()
    if not action_in and not message:
        raise HTTPException(
            status_code=400,
            detail='Provide either {"action": "approve"} or {"message": "<text>"}.',
        )
    if action_in and action_in != "approve" and not message:
        raise HTTPException(
            status_code=400,
            detail=f'Unsupported action "{action_in}". Use {{"action": "approve"}} '
                   'or send free-text in "message".',
        )

    meta = state.metadata or {}
    df_summary = meta.get("df_summary") or {}
    context_schema = meta.get("context_schema") or {}
    plan_summary = meta.get("plan_summary") or ""
    lang = meta.get("plan_lang") or "ko"

    if not context_schema:
        # plan_ready인데 컨텍스트가 없다면 세션 메타가 유실된 상태 — 조용히
        # 잘못된 논문을 만들지 않고 명확한 에러로 되돌린다(부분 실패 허용 원칙).
        raise HTTPException(
            status_code=400,
            detail="Plan context missing for this session. Re-submit via POST /insight/generate.",
        )

    # === 승인 판정: 명시적 action 또는 fast-path 토큰 ===
    verdict: dict = {}
    if action_in == "approve" or (message and is_obvious_approval(message)):
        resolved = "approve"
    elif message:
        verdict = await classify_plan_feedback(message, plan_summary, lang)
        resolved = verdict.get("action", "unclear")
    else:  # pragma: no cover — 위 400 가드로 도달 불가
        resolved = "unclear"

    if resolved == "approve":
        await _launch_execute_phase(
            session_id, context_schema, df_summary, meta.get("table_csv_path")
        )
        await sm.add_event(
            session_id, "plan_approved", data={"kind": "insight", "by": "user"}
        )
        return {"session_id": session_id, "action": "approve", "status": "running"}

    if resolved == "revise":
        feedback = verdict.get("feedback") or message
        new_summary, new_schema, notice = await revise_plan_summary(
            plan_summary, feedback, context_schema, df_summary, lang
        )
        await _set_meta(
            session_id, plan_summary=new_summary, context_schema=new_schema
        )
        await sm.add_agent_result(
            session_id, "InsightOrchestrator",
            {
                "status": "plan_ready",
                "plan_summary": new_summary,
                "context_schema": new_schema,
                "lang": lang,
            },
        )
        await sm.add_event(
            session_id, "plan_revised",
            data={
                "kind": "insight",
                "feedback": feedback,
                "plan_summary": new_summary,
                "notice": notice,
            },
        )
        # notice가 있으면 "요청 일부(또는 전부)를 반영하지 못했다"는 뜻 — 플랜 텍스트와
        # context_schema는 서로 일치한 상태로 유지되고, 반영 못 한 이유만 알린다.
        return {
            "session_id": session_id,
            "action": "revise",
            "status": "plan_ready",
            "plan_summary": new_summary,
            "context_schema": new_schema,
            "message": notice,
        }

    if resolved == "question":
        answer = (verdict.get("text") or "").strip() + question_reminder(lang)
        await sm.add_event(
            session_id, "plan_question",
            data={"kind": "insight", "question": message, "answer": answer},
        )
        return {
            "session_id": session_id,
            "action": "question",
            "status": "plan_ready",
            "answer": answer,
            "plan_summary": plan_summary,
        }

    # unclear — 상태 변경 없이 안내만
    return {
        "session_id": session_id,
        "action": "unclear",
        "status": "plan_ready",
        "message": unclear_guidance(lang),
        "plan_summary": plan_summary,
    }


@router.get("/{session_id}", summary="세션 상태/결과 조회")
async def get_insight_session(session_id: str) -> dict:
    """세션 상태 + (완료 시) 논문 결과 + (필요 시) clarifying_questions 반환.

    plan_ready 상태에서는 `plan_summary`/`context_schema`/`plan_lang`이 채워져
    프론트엔드가 폴링 한 번으로 플랜 화면을 그릴 수 있다(승인 전에는 `result`도
    `{"status": "plan_ready", ...}` 형태다).
    """
    sm = _require_state_manager()
    state = await sm.get(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    meta = state.metadata or {}
    result = (state.agent_results or {}).get("InsightOrchestrator")
    return {
        "session_id": session_id,
        "status": state.status,
        "df_summary": meta.get("df_summary"),
        "structured_input": meta.get("structured_input"),
        "plan_summary": meta.get("plan_summary"),
        "context_schema": meta.get("context_schema"),
        "plan_lang": meta.get("plan_lang"),
        "result": result,
    }


@router.get("/{session_id}/events", summary="세션 이벤트 조회 (폴링용)")
async def get_insight_events(session_id: str, since: float = 0) -> list[dict]:
    """진행률 이벤트 폴링 — 기존 SessionStateManager.get_events 재사용."""
    sm = _require_state_manager()
    events = await sm.get_events(session_id, since)
    return [e.model_dump(mode="json") for e in events]


@router.post("/{session_id}/cancel", summary="논문 생성 취소")
async def cancel_insight(session_id: str) -> dict:
    """진행 중인 asyncio Task(Ollama 추론 포함)를 즉시 중단하고 상태 마킹.

    기존 /session/{id}/cancel 패턴과 동일.
    """
    sm = _require_state_manager()
    gw = _gw()

    task = gw._session_tasks.get(session_id)
    if task and not task.done():
        task.cancel()
        logger.info(f"Insight task cancelled for session {session_id}")
        cancelled = True
    else:
        cancelled = False

    state = await sm.get(session_id)
    if state:
        await sm.update(session_id, status="cancelled", current_agent=None)
        await sm.add_event(session_id, "cancelled", data={"by": "user"})

    return {"status": "cancelled", "session_id": session_id, "task_cancelled": cancelled}


@router.get("/{session_id}/pdf", summary="논문 PDF 다운로드")
async def get_insight_pdf(session_id: str) -> Response:
    """완료된 논문 초안을 PDF로 렌더링해 반환한다."""
    from agents.insight.pdf_writer import generate_insight_pdf

    paper = await _completed_result_or_400(session_id)
    pdf_bytes = generate_insight_pdf(paper)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="insight_{session_id}.pdf"'},
    )


@router.get("/{session_id}/markdown", summary="논문 Markdown 다운로드")
async def get_insight_markdown(session_id: str) -> Response:
    """완료된 논문 초안을 Markdown 텍스트로 반환한다."""
    from agents.insight.pdf_writer import generate_insight_markdown

    paper = await _completed_result_or_400(session_id)
    md = generate_insight_markdown(paper)
    return Response(
        content=md,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="insight_{session_id}.md"'},
    )


@router.get("/{session_id}/docx", summary="논문 DOCX 다운로드")
async def get_insight_docx(session_id: str) -> Response:
    """완료된 논문 초안을 편집 가능한 Word(.docx) 문서로 반환한다."""
    from agents.insight.pdf_writer import generate_insight_docx

    paper = await _completed_result_or_400(session_id)
    docx_bytes = generate_insight_docx(paper)
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'inline; filename="insight_{session_id}.docx"'},
    )


# === 내부 헬퍼 ===

async def _completed_result_or_400(session_id: str) -> dict:
    sm = _require_state_manager()
    state = await sm.get(session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")
    result = (state.agent_results or {}).get("InsightOrchestrator")
    if not result or result.get("status") not in ("success", "partial"):
        raise HTTPException(
            status_code=400,
            detail=f"No completed paper for this session (status: {state.status}).",
        )
    return result


def _stringify_answers(answers: Any) -> str:
    """자유 형식 답변(list/dict/str)을 한 줄 텍스트로 정규화."""
    if isinstance(answers, str):
        return answers.strip()
    if isinstance(answers, list):
        return " ".join(str(a).strip() for a in answers if str(a).strip())
    if isinstance(answers, dict):
        return " ".join(f"{k}: {v}" for k, v in answers.items() if v)
    return ""

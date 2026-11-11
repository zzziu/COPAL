"""COPAL Insight — 진행 상황 + 결과 표시 컴포넌트.

4-persona 직렬 파이프라인(Introduction → Results → Methods → Discussion)의
진행 상황을 폴링 이벤트 기반으로 보여주고, 완료 시 4섹션 요약 + 차트 미리보기 +
PDF/Markdown 다운로드 버튼을 제공한다.

`web/components/status_panel.py`를 참고 모델로 삼되 Insight 전용으로 새로 작성했다
(기존 파일은 수정하지 않음). 모든 세션 키는 `insight_` 접두사.
"""
import base64
import html
import time

import streamlit as st
from loguru import logger

from web.api_client import get_api_client


# === i18n ===

_I18N = {
    "ko": {
        "progress_header": "논문 생성 진행 상황",
        "stage_intro": "서론 (Introduction)",
        "stage_results": "결과 (Results)",
        "stage_methods": "방법 (Methods)",
        "stage_discussion": "고찰 (Discussion)",
        "live_log": "실시간 진행 로그",
        "cancel_btn": "생성 중단",
        "waiting": "파이프라인 시작 대기 중…",
        "result_header": "생성된 논문 초안",
        "sec_intro": "Introduction",
        "sec_results": "Results",
        "sec_methods": "Methods",
        "sec_discussion": "Discussion",
        "limitations": "한계 (Limitations)",
        "references": "참고문헌",
        "ref_count": "{n}건",
        "chart_caption": "결과 차트 (sandbox 실행 산출물)",
        "chart_error": "결과 차트를 표시하지 못했습니다.",
        "download_pdf": "PDF 다운로드",
        "download_md": "Markdown 다운로드",
        "download_docx": "DOCX 다운로드",
        "new_analysis": "새 분석 시작",
        "watermark": "AI가 생성한 초안입니다 — 제출 전 반드시 검토하세요.",
        "partial_note": "일부 단계가 부분 완료되었습니다. 결과를 신중히 검토하세요.",
        "error_header": "논문 생성 중 오류가 발생했습니다",
        "cancelled_header": "논문 생성이 중단되었습니다",
        "restart": "처음으로",
        "no_sections": "생성된 섹션이 없습니다.",
        "preparing": "준비 중…",
        # plan_ready (승인 대기) 카드
        "plan_header": "실행 계획 확인",
        "plan_intro": (
            "아래 계획대로 4명의 에이전트가 논문 초안을 작성합니다. "
            "승인하거나, 수정 요청/질문을 남겨 주세요."
        ),
        "plan_label": "실행 계획",
        "plan_missing": "실행 계획을 불러올 수 없습니다. 처음부터 다시 시도하세요.",
        "plan_approve_btn": "승인하고 진행",
        "plan_feedback_label": "수정 요청 또는 질문",
        "plan_feedback_placeholder": "예: Methods에 통계 방법을 더 자세히 넣어주세요 / 그룹 값은 어떻게 쓰이나요?",
        "plan_feedback_submit": "전송",
        "plan_feedback_empty": "수정 요청이나 질문을 입력하세요.",
        "plan_sending": "플랜에 반영 중…",
        "plan_approving": "논문 생성을 시작합니다…",
        "plan_revised_note": "요청을 반영해 계획을 수정했습니다. 확인 후 승인해 주세요.",
        "plan_qa_header": "질문과 답변",
        "plan_qa_question": "질문",
        "plan_qa_answer": "답변",
        "plan_action_failed": "요청 처리 실패: {msg}",
        "plan_cap_block": "🔴 접속자가 많아 리소스가 부족합니다. {reason}",
        "plan_cap_warn": "🟠 현재 시스템이 바쁩니다. 응답이 평소보다 늦을 수 있습니다.",
        "plan_busy_503": "시스템이 현재 최대 부하 상태입니다. 잠시 후 다시 시도하세요.",
        "plan_dup_409": "이 세션은 이미 실행 중입니다.",
    },
    "en": {
        "progress_header": "Paper Generation Progress",
        "stage_intro": "Introduction",
        "stage_results": "Results",
        "stage_methods": "Methods",
        "stage_discussion": "Discussion",
        "live_log": "Live Progress Log",
        "cancel_btn": "Stop generation",
        "waiting": "Waiting for pipeline to start…",
        "result_header": "Generated Paper Draft",
        "sec_intro": "Introduction",
        "sec_results": "Results",
        "sec_methods": "Methods",
        "sec_discussion": "Discussion",
        "limitations": "Limitations",
        "references": "References",
        "ref_count": "{n}",
        "chart_caption": "Results chart (sandbox output)",
        "chart_error": "The results chart could not be displayed.",
        "download_pdf": "Download PDF",
        "download_md": "Download Markdown",
        "download_docx": "Download DOCX",
        "new_analysis": "Start new analysis",
        "watermark": "AI-generated draft — please review before submission.",
        "partial_note": "Some stages completed partially. Review results carefully.",
        "error_header": "An error occurred during paper generation",
        "cancelled_header": "Paper generation was cancelled",
        "restart": "Back to start",
        "no_sections": "No sections were generated.",
        "preparing": "Preparing…",
        # plan_ready (awaiting approval) card
        "plan_header": "Review the execution plan",
        "plan_intro": (
            "Four agents will draft the paper following the plan below. "
            "Approve it, or leave a revision request / question."
        ),
        "plan_label": "Execution plan",
        "plan_missing": "Could not load the execution plan. Please start over.",
        "plan_approve_btn": "Approve & proceed",
        "plan_feedback_label": "Revision request or question",
        "plan_feedback_placeholder": "e.g. Add more statistical detail to Methods / How are the group values used?",
        "plan_feedback_submit": "Send",
        "plan_feedback_empty": "Enter a revision request or a question.",
        "plan_sending": "Applying to the plan…",
        "plan_approving": "Starting paper generation…",
        "plan_revised_note": "The plan was revised per your request. Please review and approve.",
        "plan_qa_header": "Questions & answers",
        "plan_qa_question": "Question",
        "plan_qa_answer": "Answer",
        "plan_action_failed": "Request failed: {msg}",
        "plan_cap_block": "🔴 System is at capacity. {reason}",
        "plan_cap_warn": "🟠 System is busy; responses may be slower than usual.",
        "plan_busy_503": "System is at maximum load right now. Please try again shortly.",
        "plan_dup_409": "This session is already running.",
    },
}

# stage 진행 순서 (백엔드 orchestrator._emit의 data["stage"] 값과 일치)
_STAGES = ["results", "methods", "introduction", "discussion"]
_STAGE_LABEL = {
    "introduction": "stage_intro",
    "results": "stage_results",
    "methods": "stage_methods",
    "discussion": "stage_discussion",
}


def _t(key: str, **kwargs) -> str:
    lang = st.session_state.get("ui_lang", "ko")
    text = _I18N.get(lang, _I18N["ko"]).get(key, _I18N["ko"].get(key, key))
    return text.format(**kwargs) if kwargs else text


# Insight 한 번의 실행에 딸린 세션 상태 (데이터 분석에서 표를 넘길 때도 같은 목록으로 비운다)
INSIGHT_STATE_KEYS = (
    "insight_session_id", "insight_status", "insight_df_summary",
    "insight_result", "insight_reasoning_log", "insight_clarify_questions",
    "insight_last_poll", "insight_run_start",
    # plan_ready 카드 상태 (승인 전 화면) — 새 분석에 이월되면 안 된다
    "insight_plan_summary", "insight_plan_notice", "insight_plan_notice_kind",
    "insight_plan_qa", "insight_plan_feedback",
)


def _reset_insight() -> None:
    """Insight 전용 세션 상태만 초기화 (다른 페이지/공유 키는 보존)."""
    for k in INSIGHT_STATE_KEYS + ("insight_prefill",):
        if k in st.session_state:
            del st.session_state[k]
    st.rerun()


# === Running: poll + live tracker ===

def render_insight_progress() -> None:
    """running 상태 폴링 + 4단계 트래커 + 실시간 로그 + 취소 버튼.

    상태가 terminal(needs_clarification/completed/partial/error/cancelled)로
    바뀌면 insight_status를 갱신하고 rerun하여 페이지가 다른 분기로 라우팅되게 한다.

    실제 폴링/렌더링은 @st.fragment로 격리된 _poll_and_render_progress()에 위임한다
    — 폴링을 위해 반복적으로 rerun하는 대상을 이 프래그먼트로만 한정해, 사이드바/
    top_nav/footer 등 페이지의 나머지 부분이 매 폴링마다 함께 재실행되며 깜빡이는
    현상(전체 st.rerun() 시절의 버그)을 없앤다.
    """
    session_id = st.session_state.get("insight_session_id")
    if not session_id:
        st.session_state.insight_status = None
        st.rerun()
        return

    st.subheader(_t("progress_header"))
    _poll_and_render_progress()


@st.fragment(run_every=2.0)
def _poll_and_render_progress() -> None:
    """폴링 + 트래커/로그/취소버튼 렌더링. 2초마다 이 프래그먼트만 자동 재실행된다
    (run_every) — 페이지의 나머지 부분은 건드리지 않는다.

    상태가 terminal로 바뀌거나 취소 버튼을 누르면 기본 scope("app")로 st.rerun()해
    페이지 전체를 라우팅한다 (완료/에러 화면으로 전환하는 유일한 순간에만 전체 rerun).
    """
    client = get_api_client()
    session_id = st.session_state.get("insight_session_id")
    if not session_id:
        return

    # --- Poll ---
    session = client.get_insight_session(session_id)
    if isinstance(session, dict) and "error" not in session:
        events = client.get_insight_events(
            session_id, since=st.session_state.get("insight_last_poll", 0)
        )
        if events:
            st.session_state.insight_last_poll = time.time()
            for ev in events:
                if ev.get("event_type") == "agent_reasoning":
                    data = ev.get("data", {})
                    msg = data.get("message", "")
                    if msg:
                        st.session_state.insight_reasoning_log.append({
                            "agent": ev.get("agent_name", ""),
                            "message": msg,
                            "stage": data.get("stage", ""),
                            "timestamp": ev.get("timestamp", time.time()),
                        })

        status = session.get("status", "running")
        st.session_state.insight_status = status
        st.session_state.insight_result = session.get("result")

        if status == "needs_clarification":
            result = session.get("result") or {}
            st.session_state.insight_clarify_questions = result.get(
                "clarifying_questions", []
            )

        if status != "running":
            # terminal 상태로 전환 — 전체 페이지 라우팅 재실행 (기본 scope="app")
            st.rerun()
            return

    # --- Render tracker ---
    _render_stage_tracker()
    _render_reasoning_log()

    # --- Cancel button ---
    if st.button(_t("cancel_btn"), key="insight_cancel_btn"):
        try:
            client.cancel_insight(session_id)
        except Exception:
            pass
        st.session_state.insight_status = "cancelled"
        st.rerun()
        return


def _completed_stages() -> set[str]:
    """reasoning 로그의 stage 값에서 이미 진입한 단계를 추론."""
    seen = set()
    for entry in st.session_state.get("insight_reasoning_log", []):
        stg = entry.get("stage")
        if stg in _STAGE_LABEL:
            seen.add(stg)
    return seen


def _render_stage_tracker() -> None:
    """4단계 진행 트래커 (진입한 단계 = 완료 표시, 마지막 진입 = 진행 중)."""
    seen = _completed_stages()
    # 마지막으로 등장한 stage = 현재 진행 중
    current = None
    for entry in reversed(st.session_state.get("insight_reasoning_log", [])):
        if entry.get("stage") in _STAGE_LABEL:
            current = entry["stage"]
            break

    cols = st.columns(len(_STAGES))
    for idx, stage in enumerate(_STAGES):
        label = _t(_STAGE_LABEL[stage])
        if stage == current:
            icon, bg, fg, bd = "⏳", "#eee", "#333", "#999"
        elif stage in seen:
            icon, bg, fg, bd = "✅", "#f0f0f0", "#333", "#ccc"
        else:
            icon, bg, fg, bd = "○", "#fafafa", "#aaa", "#e5e5e5"
        with cols[idx]:
            st.markdown(
                f'<div style="text-align:center;padding:12px 6px;'
                f'background:{bg};border:1px solid {bd};border-radius:10px;">'
                f'<div style="font-size:22px;">{icon}</div>'
                f'<div style="font-size:14px;color:{fg};font-weight:700;'
                f'margin-top:4px;">{label}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )


def _render_reasoning_log() -> None:
    """실시간 진행 로그 — 다크 터미널 스타일."""
    log = st.session_state.get("insight_reasoning_log", [])
    st.markdown(
        f'<p style="font-size:14px;font-weight:700;color:#888;margin:16px 0 6px;'
        f'text-transform:uppercase;letter-spacing:1px;">{_t("live_log")}</p>',
        unsafe_allow_html=True,
    )
    if not log:
        st.caption(_t("waiting"))
        return

    rows = []
    for entry in log[-40:]:
        agent = entry.get("agent", "")
        msg = entry.get("message", "")
        rows.append(
            f'<div style="padding:3px 0;font-size:14px;color:#d4d4d4;'
            f'font-family:Menlo,Monaco,monospace;">'
            f'<span style="color:#569cd6;">[{agent}]</span> {msg}</div>'
        )
    st.markdown(
        '<div style="background:#1e1e1e;border-radius:10px;padding:12px 16px;'
        'max-height:280px;overflow-y:auto;">' + "".join(rows) + "</div>",
        unsafe_allow_html=True,
    )


# === plan_ready: 승인 대기 카드 ===

def render_insight_plan_card() -> None:
    """plan_ready 상태 — 실행 계획 카드 + 승인 / 수정요청·질문 / 처음으로.

    승인 전에는 에이전트가 하나도 실행되지 않는다. 사용자 액션을 기다리는 정적
    화면이므로 폴링(@st.fragment(run_every=…))을 쓰지 않는다 — 서버 응답을 기다리는
    동안의 로딩 표시는 st.spinner로 충분하다.

    revise/question/unclear 응답은 백엔드가 동기적으로 새 플랜/답변을 돌려주므로
    폴링 없이 그 자리에서 세션 상태에 반영한다. approve만 status="running"으로
    바뀌고, 그 뒤부터는 기존 render_insight_progress() 폴링 흐름이 이어받는다.
    """
    client = get_api_client()
    session_id = st.session_state.get("insight_session_id")

    plan_summary = st.session_state.get("insight_plan_summary")
    if not plan_summary and session_id:
        # 폴링 프래그먼트는 status만 갱신하므로 플랜 본문은 여기서 지연 로드한다
        # (render_insight_result()가 result를 지연 로드하는 것과 같은 패턴).
        session = client.get_insight_session(session_id)
        if isinstance(session, dict) and "error" not in session:
            plan_summary = session.get("plan_summary")
            if plan_summary:
                st.session_state.insight_plan_summary = plan_summary

    st.subheader(_t("plan_header"))
    st.caption(_t("plan_intro"))

    _render_plan_notice()

    if not plan_summary:
        st.warning(_t("plan_missing"))
        _render_restart_button()
        return

    _render_plan_body(plan_summary)
    _render_plan_qa()

    # --- 승인 / 처음으로 ---
    col_approve, col_reset = st.columns([1, 0.7])
    with col_approve:
        if st.button(
            _t("plan_approve_btn"),
            key="insight_plan_approve_btn",
            type="primary",
            use_container_width=True,
        ):
            _approve_insight_plan(client, session_id)
            return
    with col_reset:
        if st.button(
            _t("restart"),
            key="insight_plan_restart_btn",
            use_container_width=True,
        ):
            _reset_insight()
            return

    st.divider()

    # --- 수정 요청 / 질문 (자유 텍스트) ---
    feedback = st.text_area(
        _t("plan_feedback_label"),
        placeholder=_t("plan_feedback_placeholder"),
        height=90,
        key="insight_plan_feedback",
    )
    if st.button(_t("plan_feedback_submit"), key="insight_plan_send_btn"):
        if not (feedback or "").strip():
            st.warning(_t("plan_feedback_empty"))
            return
        _send_plan_feedback(client, session_id, feedback.strip())


def _render_plan_body(plan_summary: str) -> None:
    """플랜 본문 — plan_card.py의 카드 언어(점선 테두리 = 승인 대기)를 이어받되
    st.html 안의 iframe 고정 높이 문제를 피해 st.markdown 스타일 div로 그린다.

    줄바꿈은 escape 후 <br>로 치환한다 — 원문 개행을 그대로 두면 Streamlit의
    markdown 렌더러가 빈 줄을 블록 경계로 해석해 div가 끊길 수 있다.
    """
    body = html.escape(plan_summary).replace("\n", "<br>")
    st.markdown(
        f'<div style="border:2px dashed #999;border-radius:12px;'
        f'background:#fafafa;padding:18px 22px;margin:4px 0 14px;">'
        f'<div style="font-size:11px;font-weight:700;color:#888;'
        f'text-transform:uppercase;letter-spacing:1.5px;margin-bottom:10px;">'
        f'{html.escape(_t("plan_label"))}</div>'
        f'<div style="font-size:15px;line-height:1.8;color:#1a1a1a;">{body}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def _render_plan_notice() -> None:
    """수정 반영 / 안내 문구 (한 번의 액션 결과를 카드 상단에 표시)."""
    notice = st.session_state.get("insight_plan_notice")
    if not notice:
        return
    kind = st.session_state.get("insight_plan_notice_kind", "info")
    if kind == "success":
        st.success(notice)
    elif kind == "warning":
        st.warning(notice)
    else:
        st.info(notice)


def _render_plan_qa() -> None:
    """플랜에 대한 질문/답변 누적 표시 (플랜은 그대로 유지된 채 대화만 쌓인다)."""
    qa = st.session_state.get("insight_plan_qa") or []
    if not qa:
        return
    with st.expander(f'{_t("plan_qa_header")} ({len(qa)})', expanded=True):
        for item in qa:
            st.markdown(
                f'**{_t("plan_qa_question")}:** {item.get("question", "")}'
            )
            st.markdown(
                f'<div style="background:#fafafa;border:1px solid #eee;'
                f'border-radius:10px;padding:12px 16px;margin:4px 0 12px;'
                f'font-size:15px;line-height:1.7;color:#1a1a1a;">'
                f'{html.escape(str(item.get("answer", ""))).replace(chr(10), "<br>")}'
                f'</div>',
                unsafe_allow_html=True,
            )


def _plan_error_msg(res: dict) -> str:
    """approve_plan 오류를 상태코드별 사용자 메시지로 변환."""
    code = res.get("status_code")
    if code == 503:
        return _t("plan_busy_503")
    if code == 409:
        return _t("plan_dup_409")
    return str(res.get("error", ""))


def _apply_plan_running() -> None:
    """승인 직후 running 진입 준비 — insight_form.py의 clarify 제출 경로와 동일 패턴."""
    st.session_state.insight_status = "running"
    st.session_state.insight_reasoning_log = []
    st.session_state.insight_last_poll = 0
    st.session_state.insight_run_start = time.time()
    st.session_state.insight_plan_notice = None
    st.session_state.insight_plan_notice_kind = "info"


def _approve_insight_plan(client, session_id: str | None) -> None:
    """승인 버튼 — 사전 캐패시티 게이트 → approve → running 진입."""
    if not session_id:
        return

    # 승인이 곧 4-에이전트 파이프라인을 시작시키므로 제출 시점과 동일하게 사전 체크
    cap = client.check_capacity()
    cap_status = cap.get("status", "ok")
    if cap_status == "block":
        st.error(_t("plan_cap_block", reason=cap.get("reason", "")))
        return
    if cap_status == "warn":
        st.warning(_t("plan_cap_warn"))

    with st.spinner(_t("plan_approving")):
        res = client.approve_insight_plan(session_id, action="approve")

    if not isinstance(res, dict) or "error" in res:
        st.error(_t("plan_action_failed", msg=_plan_error_msg(res or {})))
        return

    _apply_plan_running()
    st.rerun()


def _send_plan_feedback(client, session_id: str | None, text: str) -> None:
    """자유 텍스트 전송 — 응답 action(approve/revise/question/unclear)에 따라 분기."""
    if not session_id:
        return

    with st.spinner(_t("plan_sending")):
        res = client.approve_insight_plan(session_id, message=text)

    if not isinstance(res, dict) or "error" in res:
        st.error(_t("plan_action_failed", msg=_plan_error_msg(res or {})))
        return

    action = res.get("action")

    # fast-path 승인("네" 등)도 approve로 돌아온다 — 승인 버튼과 동일 처리
    if action == "approve":
        _apply_plan_running()
        _clear_plan_feedback_box()
        st.rerun()
        return

    # 아래 3가지는 모두 동기 응답 — 폴링 없이 즉시 반영한다
    if res.get("plan_summary"):
        st.session_state.insight_plan_summary = res["plan_summary"]

    if action == "revise":
        # message가 있으면 "요청을 반영하지 못했다"는 안내다(예: 없는 컬럼 지정).
        # 이때 플랜은 바뀌지 않으므로 성공으로 표시하면 사용자가 오해한다.
        note = str(res.get("message") or "").strip()
        st.session_state.insight_plan_notice = note or _t("plan_revised_note")
        st.session_state.insight_plan_notice_kind = "warning" if note else "success"
    elif action == "question":
        qa = list(st.session_state.get("insight_plan_qa") or [])
        qa.append({"question": text, "answer": res.get("answer", "")})
        st.session_state.insight_plan_qa = qa
        st.session_state.insight_plan_notice = None
    else:  # unclear
        st.session_state.insight_plan_notice = res.get("message", "")
        st.session_state.insight_plan_notice_kind = "info"

    _clear_plan_feedback_box()
    st.rerun()


def _clear_plan_feedback_box() -> None:
    """전송 후 입력창 비우기 — 위젯 키를 지우면 다음 run에서 기본값("")으로 재생성된다
    (이미 인스턴스화된 위젯 키에 값을 직접 대입하지 않는 쪽이 안전하다)."""
    st.session_state.pop("insight_plan_feedback", None)


# === Completed / partial: result view ===

def render_insight_result() -> None:
    """완료(completed/partial) 시 4섹션 요약 + 차트 + 다운로드."""
    client = get_api_client()
    session_id = st.session_state.get("insight_session_id")
    result = st.session_state.get("insight_result")

    if not result and session_id:
        session = client.get_insight_session(session_id)
        if isinstance(session, dict):
            result = session.get("result")
            st.session_state.insight_result = result

    st.subheader(_t("result_header"))

    if not isinstance(result, dict):
        st.warning(_t("no_sections"))
        _render_restart_button()
        return

    render_insight_paper(result, st.session_state.get("insight_status"))

    st.divider()

    # --- Downloads ---
    col_pdf, col_md, col_docx, col_new = st.columns([1, 1, 1, 1])
    with col_pdf:
        pdf_bytes = client.get_insight_pdf(session_id) if session_id else None
        if pdf_bytes:
            st.download_button(
                _t("download_pdf"),
                data=pdf_bytes,
                file_name=f"copal_insight_{(session_id or 'paper')[:8]}.pdf",
                mime="application/pdf",
                use_container_width=True,
                key="insight_dl_pdf",
            )
    with col_md:
        md_text = client.get_insight_markdown(session_id) if session_id else None
        if md_text:
            st.download_button(
                _t("download_md"),
                data=md_text,
                file_name=f"copal_insight_{(session_id or 'paper')[:8]}.md",
                mime="text/markdown",
                use_container_width=True,
                key="insight_dl_md",
            )
    with col_docx:
        docx_bytes = client.get_insight_docx(session_id) if session_id else None
        if docx_bytes:
            st.download_button(
                _t("download_docx"),
                data=docx_bytes,
                file_name=f"copal_insight_{(session_id or 'paper')[:8]}.docx",
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                use_container_width=True,
                key="insight_dl_docx",
            )
    with col_new:
        if st.button(_t("new_analysis"), use_container_width=True, key="insight_new_after_result"):
            _reset_insight()


def render_insight_paper(result: dict, status: str | None = None) -> None:
    """초안 본문(4섹션·차트·한계·참고문헌)만 그린다.

    받은 result 만 쓴다 — 세션 상태를 읽거나 쓰지 않고 게이트웨이도 부르지 않는다.
    실행 화면(render_insight_result)과 도움말의 저장된 샘플이 함께 쓴다.
    """
    if status == "partial" or result.get("status") == "partial":
        st.info(_t("partial_note"))

    # Watermark
    st.caption("⚠️ " + _t("watermark"))

    # --- Sections ---
    _render_section(_t("sec_intro"), _sec_text(result, "introduction", "introduction_text"))

    results_block = result.get("results") or {}
    _render_section(_t("sec_results"), results_block.get("results_text")
                    if isinstance(results_block, dict) else None)

    # Chart preview (base64 PNG)
    chart_b64 = (results_block.get("chart_png_b64")
                 if isinstance(results_block, dict) else None)
    if chart_b64:
        try:
            st.image(base64.b64decode(chart_b64), caption=_t("chart_caption"))
        except Exception as e:  # 깨진 base64·이미지 — 초안의 나머지는 계속 보인다
            logger.warning(f"Insight chart could not be rendered: {e}")
            st.warning(_t("chart_error"))

    _render_section(_t("sec_methods"), _sec_text(result, "methods", "methods_text"))

    discussion = result.get("discussion") or {}
    _render_section(_t("sec_discussion"), discussion.get("discussion_text")
                    if isinstance(discussion, dict) else None)
    limitations = discussion.get("limitations") if isinstance(discussion, dict) else None
    if isinstance(limitations, list) and limitations:
        with st.expander(_t("limitations"), expanded=False):
            for lim in limitations:
                st.markdown(f"- {lim}")

    # --- References ---
    references = result.get("references") or []
    if isinstance(references, list) and references:
        with st.expander(
            f'{_t("references")} ({_t("ref_count", n=len(references))})', expanded=False
        ):
            for ref in references:
                if isinstance(ref, dict):
                    num = ref.get("number", "")
                    title = ref.get("title", "")
                    pmid = ref.get("pmid", "")
                    line = f"{num}. {title}".strip()
                    if pmid:
                        line += f" (PMID: {pmid})"
                    st.markdown(line)


def render_insight_terminal(status: str) -> None:
    """error / cancelled 상태 표시 + 재시작 버튼."""
    if status == "cancelled":
        st.warning(_t("cancelled_header"))
    else:
        st.error(_t("error_header"))
        result = st.session_state.get("insight_result")
        if isinstance(result, dict):
            errs = result.get("blocking_errors") or []
            for e in errs:
                st.caption(str(e))
    _render_restart_button()


def _render_restart_button() -> None:
    if st.button(_t("restart"), key="insight_restart"):
        _reset_insight()


# === helpers ===

def _sec_text(paper: dict, *keys) -> str | None:
    out = paper
    for k in keys:
        if not isinstance(out, dict):
            return None
        out = out.get(k)
    return out if isinstance(out, str) else None


def _render_section(title: str, text: str | None) -> None:
    if not text:
        return
    st.markdown(
        f'<h4 style="margin:14px 0 4px;color:#1a1a1a;">{title}</h4>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div style="background:#fafafa;border:1px solid #eee;border-radius:10px;'
        f'padding:14px 18px;font-size:16px;line-height:1.7;color:#1a1a1a;'
        f'white-space:pre-wrap;">{text}</div>',
        unsafe_allow_html=True,
    )

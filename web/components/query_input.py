"""Query Input Component - Grayscale Design"""
import streamlit as st

from web.config import EXAMPLE_QUERIES, UI_TEXTS


def render_query_input() -> tuple[str | None, bool]:
    """
    질의 입력 컴포넌트 렌더링

    Returns:
        (query, submitted) - 입력된 질의와 제출 여부
    """
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]

    # 예제 질의 버튼 — 세션 비활성 시에만 표시
    if not st.session_state.get("session_id"):
        st.markdown(
            f'<p style="font-size:12px;color:#888;margin-bottom:6px;'
            f'text-transform:uppercase;letter-spacing:1px;font-weight:600;">'
            f'{t["try_example"]}</p>',
            unsafe_allow_html=True,
        )

        lang = st.session_state.get("ui_lang", "ko")
        examples = EXAMPLE_QUERIES.get(lang, EXAMPLE_QUERIES["ko"])
        # 예제가 9개라 4열이면 마지막 줄에 한 개만 남아 어색하다. 3열이면
        # 3×3 으로 딱 떨어진다.
        row_size = 3
        for row_start in range(0, len(examples), row_size):
            row_items = examples[row_start:row_start + row_size]
            cols = st.columns(row_size)
            for idx, example in enumerate(row_items):
                with cols[idx]:
                    global_idx = row_start + idx
                    stream = example.get("stream", "")
                    btn_label = f"[{stream}] {example['label']}" if stream else example["label"]
                    if st.button(
                        btn_label,
                        key=f"example_{global_idx}",
                        use_container_width=True,
                    ):
                        st.session_state.query_input = example["query"]
                        st.rerun()

    # 질의 입력
    query = st.text_area(
        "Enter your research question",
        value=st.session_state.get("query_text", ""),
        height=100,
        placeholder="e.g. BRCA1 \ub2e8\ubc31\uc9c8\uc758 DNA \uc218\ub9ac \uba54\ucee4\ub2c8\uc998\uc5d0 \ub300\ud574 \ubd84\uc11d\ud574\uc8fc\uc138\uc694\u2026",
        key="query_input",
        label_visibility="collapsed",
    )

    # 제출 + 초기화 버튼
    col1, col2 = st.columns([3, 1])

    with col1:
        is_running = st.session_state.get("is_running", False)
        submitted = st.button(
            t["analyzing"] if is_running else t["start_analysis"],
            type="primary",
            disabled=not query.strip() or is_running,
            use_container_width=True,
        )

    with col2:
        if st.button(t["reset"], use_container_width=True):
            # Apps 페이지 전용 상태만 초기화. builder_*, _copal_pages,
            # ui_lang 등 다른 페이지/공유 키는 보존한다.
            _preserve_keys = {"ui_lang"}
            _apps_keys = [
                k for k in (
                    "session_id", "current_query", "is_running",
                    "session_state", "events", "last_poll_time",
                    "workflow", "workflow_details", "current_step",
                    "step_status", "reasoning_log", "run_start_time",
                    "plan", "plan_approved",
                ) if k not in _preserve_keys
            ]
            for _k in _apps_keys:
                if _k in st.session_state:
                    del st.session_state[_k]
            st.rerun()

    if submitted and query.strip():
        # Pre-flight capacity gate
        from web.api_client import get_api_client
        cap = get_api_client().check_capacity()
        status = cap.get("status", "ok")

        if status == "block":
            st.error(
                "🔴 **접속자가 많아 리소스가 부족합니다.**\n\n"
                f"{cap.get('reason', '잠시 후 다시 시도해주세요.')}\n\n"
                f"_현재 동시 작업 {cap.get('active_jobs', 0)}건, "
                f"GPU {cap.get('gpu_percent', 0)}%, "
                f"GPU 온도 {cap.get('gpu_temp_c', 0)}°C_"
            )
            return query.strip() if query else None, False

        if status == "warn":
            st.warning(
                "🟠 " + cap.get(
                    "reason",
                    "현재 시스템이 바쁩니다. 응답이 평소보다 늦을 수 있습니다."
                )
            )
            # Allow proceed

        return query.strip(), True

    return query.strip() if query else None, False


def render_query_status() -> None:
    """현재 질의 상태 표시"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    query = st.session_state.get("current_query", "")
    session_id = st.session_state.get("session_id", "")

    if query:
        st.markdown(
            f'<div style="'
            f'background:linear-gradient(135deg,#f5f5f5,#f0f0f0);'
            f'border:1px solid #ddd;'
            f'border-left:3px solid #999;'
            f'border-radius:12px;'
            f'padding:14px 18px;'
            f'margin:8px 0;'
            f'">'
            f'<span style="font-size:11px;font-weight:700;color:#888;'
            f'text-transform:uppercase;letter-spacing:1px;">'
            f'{t["current_query"]}</span>'
            f'<p style="font-size:14px;color:#1a1a1a;margin:6px 0 0;line-height:1.5;">{query}</p>'
            f'</div>',
            unsafe_allow_html=True,
        )

    if session_id:
        st.caption(f"Session: `{session_id[:8]}\u2026`")

"""Status Panel Component - Grayscale Design"""
import streamlit as st

from web.config import AGENT_ICONS, UI_TEXTS


def render_status_panel(session_state: dict | None = None) -> None:
    """실행 상태 패널 렌더링"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    st.subheader(t["exec_status"])

    if not session_state:
        st.html(
            '<div style="'
            'text-align:center;padding:32px 16px;'
            'background:#f5f5f5;border-radius:14px;'
            'border:1px dashed #ddd;'
            '">'
            '<div style="font-size:28px;opacity:0.4;margin-bottom:8px;">\u23f3</div>'
            '<div style="font-size:13px;color:#888;">Waiting for query\u2026</div>'
            '</div>'
        )
        return

    # 전체 상태
    status = session_state.get("status", "idle")
    story = session_state.get("current_story", "")

    # 상태별 색상 (Grayscale only)
    if status in ("completed", "success"):
        badge_bg, badge_color = "#f0f0f0", "#333"
    elif status == "running":
        badge_bg, badge_color = "#eee", "#555"
    elif status == "error":
        badge_bg, badge_color = "#f0f0f0", "#666"
    else:
        badge_bg, badge_color = "#f0f0f0", "#999"

    st.markdown(
        f'<div style="'
        f'display:flex;justify-content:space-between;align-items:center;'
        f'padding:10px 14px;background:#f5f5f5;border-radius:10px;'
        f'border:1px solid #ddd;margin-bottom:12px;'
        f'">'
        f'<span style="font-size:13px;font-weight:700;color:#1a1a1a;">Status</span>'
        f'<span style="font-size:11px;font-weight:700;'
        f'padding:3px 12px;border-radius:20px;'
        f'background:{badge_bg};color:{badge_color};'
        f'letter-spacing:0.5px;">{status.upper()}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if story:
        st.caption(f"Story: **{story}**")

    # 진행률 바
    current_step = session_state.get("current_step", 0)
    total_steps = session_state.get("total_steps", 0)

    if total_steps > 0:
        progress = min(current_step / total_steps, 1.0)
        st.progress(progress, text=f"Step {current_step}/{total_steps}")
    else:
        st.progress(0, text="Preparing\u2026")

    # 에이전트 결과 목록
    agent_results = session_state.get("agent_results", {})

    if agent_results:
        st.markdown(
            '<p style="font-size:11px;font-weight:700;color:#888;margin:14px 0 8px;'
            'text-transform:uppercase;letter-spacing:1px;">Agents</p>',
            unsafe_allow_html=True,
        )

        for agent_name, result in agent_results.items():
            icon = AGENT_ICONS.get(agent_name, ":robot_face:")
            agent_status = "success" if result is not None else "pending"

            if isinstance(result, dict):
                agent_status = result.get("status", agent_status)

            status_icon = _get_status_icon(agent_status)

            with st.expander(f"{icon} {agent_name} {status_icon}", expanded=False):
                if isinstance(result, dict):
                    if "execution_time" in result:
                        st.caption(f"Duration: {result['execution_time']:.2f}s")
                    if "reasoning" in result:
                        st.write(result["reasoning"])
                else:
                    st.write(str(result) if result else "No result")


def _get_status_icon(status: str) -> str:
    """상태별 아이콘 반환"""
    icons = {
        "pending": ":hourglass:",
        "running": ":arrows_counterclockwise:",
        "success": ":white_check_mark:",
        "completed": ":white_check_mark:",
        "error": ":x:",
        "partial": ":warning:",
        "skipped": ":fast_forward:",
    }
    return icons.get(status, ":question:")

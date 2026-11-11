"""Shared sidebar component — used by all 3 pages (Apps, Builder, About).

Renders: COPAL logo, service status, agent list grouped by category, and
(only on Apps page) the current session info. Pages call this once after
apply_sidebar_theme() so every page shows the same chrome.
"""
import streamlit as st

from web.api_client import get_api_client


def render_sidebar() -> None:
    """사이드바 렌더링 — 모든 페이지 공통."""
    client = get_api_client()

    with st.sidebar:
        st.markdown(
            '<div style="text-align:center;padding:8px 0 4px;">'
            '<p style="font-size:22px;font-weight:800;color:#e0e0e0;margin:0;'
            'letter-spacing:-0.02em;">'
            '\U0001f52c COPAL</p>'
            '<p style="font-size:11px;color:#888;margin:4px 0 0;'
            'text-transform:uppercase;letter-spacing:2px;">Multi-Agent Virtual Lab</p>'
            '</div>',
            unsafe_allow_html=True,
        )

        st.divider()

        # === 서비스 상태 ===
        st.markdown(
            '<p style="font-size:11px;font-weight:700;color:#888;margin-bottom:10px;'
            'text-transform:uppercase;letter-spacing:1.5px;">Service Status</p>',
            unsafe_allow_html=True,
        )

        if client.is_available():
            _sidebar_status_dot("API", True)
            health = client.health_check()
            if health and "services" in health:
                services = health["services"]
                ollama_ok = services.get("ollama", {}).get("status") == "healthy"
                redis_ok = services.get("redis_state", {}).get("status") == "healthy"
                _sidebar_status_dot("LLM", ollama_ok)
                _sidebar_status_dot("Redis", redis_ok)
        else:
            _sidebar_status_dot("API", False)
            st.caption("Start the server:")
            st.code("./scripts/start.sh", language="bash")

        st.divider()

        # === 등록된 에이전트 ===
        tools = client.list_tools()
        if tools and "error" not in tools:
            groups: dict[str, list[str]] = {}
            for tool in tools:
                if isinstance(tool, dict):
                    cat = tool.get("category", "other")
                    name = tool.get("name", "Unknown")
                    groups.setdefault(cat, []).append(name)

            total = sum(len(v) for v in groups.values())
            st.markdown(
                f'<p style="font-size:11px;font-weight:700;color:#888;margin-bottom:10px;'
                f'text-transform:uppercase;letter-spacing:1.5px;">'
                f'Agents ({total})</p>',
                unsafe_allow_html=True,
            )

            cat_labels = {
                "system": ("⚙️", "System"),
                "core": ("\U0001f9ea", "Core"),
                "domain": ("\U0001f310", "Domain"),
                # 헤더는 /tools 전체를 세는데 이 목록에 insight 가 빠져 있어서
                # 4개가 화면에서 통째로 사라졌다 (헤더 55, 그룹 합 51).
                "insight": ("\U0001f4c4", "Insight"),
            }
            for cat_key in ("system", "core", "domain", "insight"):
                if cat_key not in groups:
                    continue
                icon, label = cat_labels.get(cat_key, ("\U0001f916", cat_key))
                agents = groups[cat_key]
                with st.expander(f"{icon} {label} ({len(agents)})", expanded=False):
                    for name in agents:
                        st.markdown(
                            f'<div style="font-size:11px;color:#ccc;padding:2px 0;">'
                            f'• {name}</div>',
                            unsafe_allow_html=True,
                        )
        else:
            st.markdown(
                '<p style="font-size:11px;font-weight:700;color:#888;margin-bottom:10px;'
                'text-transform:uppercase;letter-spacing:1.5px;">Agents</p>',
                unsafe_allow_html=True,
            )
            st.caption("No agents available")

        # === 현재 세션 (Apps 페이지에서만 의미 있음) ===
        session_id = st.session_state.get("session_id")
        if session_id:
            st.divider()
            st.markdown(
                '<p style="font-size:11px;font-weight:700;color:#888;margin-bottom:8px;'
                'text-transform:uppercase;letter-spacing:1.5px;">Current Session</p>',
                unsafe_allow_html=True,
            )
            st.caption(f"ID: `{session_id[:8]}…`")

            session = st.session_state.get("session_state")
            if session:
                status = session.get("status", "unknown")
                is_ok = status in ("completed", "success")
                dot = "\U0001f7e2" if is_ok else "⚪" if status == "running" else "⚫"
                st.markdown(
                    f'<p style="font-size:12px;color:#ccc;">'
                    f'{dot} {status.upper()}</p>',
                    unsafe_allow_html=True,
                )

            if st.button("Reset Session", use_container_width=True, key="sidebar_reset"):
                if st.session_state.get("is_running"):
                    # 분석 중 — confirm dialog를 통해 취소 후 초기화
                    st.session_state["_pending_nav_target"] = "__reset__"
                    st.rerun()
                else:
                    # 분석 중이 아닐 때는 바로 초기화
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


def _sidebar_status_dot(label: str, ok: bool) -> None:
    """사이드바 상태 표시 (dot + label)"""
    color = "#27ae60" if ok else "#999"
    text = "Connected" if ok else "Disconnected"
    st.markdown(
        f'<div style="display:flex;align-items:center;gap:8px;padding:3px 0;">'
        f'<div style="width:6px;height:6px;border-radius:50%;background:{color};'
        f'box-shadow:0 0 6px {color}88;"></div>'
        f'<span style="font-size:12px;color:#ccc;font-weight:500;">{label}</span>'
        f'<span style="font-size:11px;color:#888;">{text}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

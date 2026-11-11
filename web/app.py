"""COPAL - Streamlit Web UI"""
import time

import streamlit as st

from web.config import get_web_settings, UI_TEXTS
from web.api_client import get_api_client
from web.components import (
    render_query_input,
    render_workflow_panel,
    render_status_panel,
    render_result_panel,
)
from web.components.query_input import render_query_status
from web.components.footer import apply_sidebar_theme
from web.components.page_header import render_page_header
from web.components.text_scramble import render_text_scramble
from web.components.terms import render_footer
from web.components.top_nav import render_top_nav


def init_session_state() -> None:
    """Streamlit 세션 상태 초기화"""
    defaults = {
        "session_id": None,
        "current_query": None,
        "is_running": False,
        "session_state": None,
        "events": [],
        "last_poll_time": 0,
        "workflow": None,
        "workflow_details": None,
        "current_step": 0,
        "step_status": {},
        "reasoning_log": [],  # 에이전트 추론 과정 실시간 로그
        "run_start_time": 0,  # 워크플로우 시작 시간 (적응형 폴링용)
        "plan": {},           # plan_ready 상태의 플랜 데이터
        "plan_approved": False,  # 사용자가 플랜을 승인했는지
        "ui_lang": "ko",      # UI 언어 (ko/en)
        "_pending_nav_target": None,  # top_nav에서 분석 중 클릭 시 임시 저장
    }

    for key, default in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = default


def _cancel_and_reset() -> None:
    """백엔드 Task 취소 + 프론트엔드 상태 초기화"""
    session_id = st.session_state.get("session_id")
    if session_id:
        try:
            get_api_client().cancel_session(session_id)
        except Exception:
            pass  # 이미 완료됐거나 서버 연결 불가 — UI 초기화는 계속 진행
    _preserve_keys = {"ui_lang", "_copal_pages"}
    _apps_keys = [
        k for k in (
            "session_id", "current_query", "is_running",
            "session_state", "events", "last_poll_time",
            "workflow", "workflow_details", "current_step",
            "step_status", "reasoning_log", "run_start_time",
            "plan", "plan_approved", "_pending_nav_target",
        ) if k not in _preserve_keys
    ]
    for _k in _apps_keys:
        if _k in st.session_state:
            del st.session_state[_k]
    init_session_state()


@st.dialog("분석을 중단하시겠습니까?")
def _confirm_cancel_dialog(nav_target: str | None = None) -> None:
    """분석 중단 확인 다이얼로그"""
    lang = st.session_state.get("ui_lang", "ko")
    if lang == "ko":
        st.write("진행 중인 분석과 Ollama LLM 추론을 즉시 중단합니다.")
        ok_label, no_label = "중단하기", "계속 분석"
    else:
        st.write("This will immediately stop the ongoing analysis and Ollama LLM inference.")
        ok_label, no_label = "Stop analysis", "Keep running"

    col1, col2 = st.columns(2)
    with col1:
        if st.button(ok_label, type="primary", use_container_width=True):
            _cancel_and_reset()
            st.session_state["_pending_nav_target"] = None
            if nav_target:
                st.switch_page(nav_target)
            else:
                st.rerun()
    with col2:
        if st.button(no_label, use_container_width=True):
            st.session_state["_pending_nav_target"] = None
            st.rerun()


def handle_query_submit(query: str) -> None:
    """질의 제출 처리"""
    client = get_api_client()

    result = client.submit_query(query)

    if "error" in result:
        st.error(f"Query submission failed: {result['error']}")
        return

    st.session_state.session_id = result.get("session_id")
    st.session_state.current_query = query
    st.session_state.is_running = True
    st.session_state.events = []
    st.session_state.last_poll_time = 0
    st.session_state.reasoning_log = []
    st.session_state.run_start_time = time.time()
    st.session_state.plan = {}
    st.session_state.plan_approved = False
    st.session_state.workflow = None
    st.session_state.workflow_details = None
    st.session_state.step_status = {}


def poll_session_status() -> dict | None:
    """세션 상태 폴링"""
    if not st.session_state.session_id:
        return None

    client = get_api_client()

    session = client.get_session(st.session_state.session_id)

    if "error" in session:
        st.session_state.is_running = False
        return None

    events = client.get_events(
        st.session_state.session_id,
        since=st.session_state.last_poll_time,
    )

    if events:
        st.session_state.events.extend(events)
        st.session_state.last_poll_time = time.time()

        for event in events:
            if event.get("event_type") == "agent_start":
                data = event.get("data", {})
                st.session_state.current_step = data.get("step", 0)
                st.session_state.step_status[event.get("agent_name", "")] = "running"

            elif event.get("event_type") == "agent_complete":
                agent_name = event.get("agent_name", "")
                data = event.get("data", {})
                st.session_state.step_status[agent_name] = data.get("status", "success")

            elif event.get("event_type") == "agent_reasoning":
                agent_name = event.get("agent_name", "")
                data = event.get("data", {})
                message = data.get("message", "")
                if message:
                    st.session_state.reasoning_log.append({
                        "agent": agent_name,
                        "message": message,
                        "timestamp": event.get("timestamp", time.time()),
                    })

    st.session_state.session_state = session

    # plan_ready 상태 감지 -- 폴링 중단 및 플랜 데이터 저장
    status = session.get("status", "")
    if status == "plan_ready":
        plan = session.get("plan", {})
        st.session_state.plan = plan
        st.session_state.is_running = False  # 폴링 애니메이션 중단
        # 워크플로우 미리보기용
        if plan and not st.session_state.workflow:
            st.session_state.workflow = plan.get("workflow", [])
            st.session_state.workflow_details = plan.get("workflow_details", [])
        return session

    agent_results = session.get("agent_results", {})
    if "Story_Matcher" in agent_results and not st.session_state.workflow:
        matcher_result = agent_results["Story_Matcher"]
        if isinstance(matcher_result, dict):
            result_data = matcher_result.get("result", {})
            best_match = result_data.get("best_match") or {}
            # best_match가 없으면 (select/generate 모드) matches[0]에서 가져옴
            if not best_match:
                matches = result_data.get("matches", [])
                if matches:
                    best_match = matches[0]
            st.session_state.workflow = best_match.get("workflow", [])
            st.session_state.workflow_details = best_match.get("workflow_details", [])

    if status in ("completed", "partial", "error", "failed"):
        st.session_state.is_running = False

    return session


def render_main_content() -> None:
    """
    메인 컨텐츠 영역 렌더링

    UI 상태별 표시 규칙:
      초기화면 (session_id 없음):  히어로 + 스크램블 + 예제버튼 + 질의입력 + footer
      plan_ready (승인 대기):     질의표시 + 플랜카드 + 워크플로우 미리보기
      실행 중 (is_running):       질의표시 + 워크플로우(실시간) + 결과(reasoning) + 상태
      완료 (completed/partial):   질의표시 + 워크플로우(완료) + 결과(탭) + 상태 + footer
    """
    _has_session = bool(st.session_state.session_id)

    # === 초기화면 ===
    # 사용자가 여기 온 목적은 질문을 넣고 시작하는 것 하나다. 예전에는
    # 히어로(270px) + 스크램블(140px)을 지나야 입력창이 나와서 1000px
    # 화면에서 [분석 시작]이 접힘에 걸렸다. 입력을 맨 위로 올리고,
    # 소개는 그 아래로 내렸다. 스크램블 밴드는 뺐다 — 같은 모티프가
    # 랜딩 워드마크에 이미 있고, 여기서는 140px 을 먹는 장식이었다.
    if not _has_session:
        # Builder / Insight 와 같은 다크 헤더 + 슬로건. 슬로건은 Apps 가
        # 원래 쓰던 순환 스크램블을 그대로 되살린다.
        render_page_header("\U0001f52c", "COPAL Apps", "Multi-Agent Virtual Lab")
        render_text_scramble()
        query, submitted = render_query_input()
        if submitted and query:
            handle_query_submit(query)
            st.rerun()
    else:
        query, submitted = None, False

    # === 세션 활성: 폴링 ===
    if st.session_state.is_running:
        poll_session_status()
    elif (_has_session
          and not st.session_state.get("plan")
          and not st.session_state.get("plan_approved")
          and st.session_state.session_state is None):
        poll_session_status()

    # === 현재 질의 표시 ===
    if st.session_state.current_query:
        render_query_status()

    # === 상태별 메인 영역 ===
    _plan = st.session_state.get("plan")
    _is_plan_pending = (
        _plan
        and not st.session_state.get("is_running")
        and not st.session_state.get("plan_approved")
    )
    _is_active = _has_session and (st.session_state.is_running or st.session_state.get("plan_approved"))

    if _is_plan_pending:
        # --- plan_ready: 플랜카드 + 워크플로우 미리보기 ---
        from web.components.plan_card import render_plan_card
        render_plan_card(_plan)
        render_workflow_panel(
            workflow=_plan.get("workflow"),
            step_status={},
            story_id=_plan.get("story_id"),
            workflow_details=_plan.get("workflow_details"),
        )

    elif _is_active:
        # --- 실행 중 또는 완료 ---
        _ss = st.session_state.session_state  # may be None or dict

        if st.session_state.workflow:
            render_workflow_panel(
                workflow=st.session_state.workflow,
                current_step=st.session_state.current_step,
                step_status=st.session_state.step_status,
                story_id=_ss.get("current_story") if _ss else None,
                workflow_details=st.session_state.workflow_details,
            )

        if st.session_state.is_running:
            t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
            if st.button(t["stop_analysis"]):
                st.session_state["_pending_nav_target"] = "__reset__"
                st.rerun()

        col1, col2 = st.columns([2.5, 1])
        with col1:
            render_result_panel(
                session_state=_ss,
                agent_results=_ss.get("agent_results") if _ss else None,
                reasoning_log=st.session_state.reasoning_log,
                is_running=st.session_state.is_running,
            )
        with col2:
            render_status_panel(_ss)

    # === 적응형 폴링 rerun ===
    if st.session_state.is_running:
        elapsed = time.time() - st.session_state.get("run_start_time", time.time())
        if elapsed < 30:
            interval = 0.5
        elif elapsed < 120:
            interval = 2.0
        else:
            interval = 5.0
        time.sleep(interval)
        st.rerun()


def _apps_page() -> None:
    """COPAL Apps 페이지 — 멀티에이전트 연구 보조."""
    apply_sidebar_theme()
    render_top_nav(current="app")
    init_session_state()
    # top_nav나 sidebar에서 분석 중 다른 페이지 이동 또는 Reset 시도 시
    # _pending_nav_target에 대상 경로("__reset__" = 이동 없이 초기화)가 저장된다.
    pending = st.session_state.get("_pending_nav_target")
    if pending and st.session_state.get("is_running"):
        nav_target = None if pending == "__reset__" else pending
        _confirm_cancel_dialog(nav_target=nav_target)
        return  # dialog가 닫힐 때까지 main content 렌더링 중단

    render_main_content()


# === Streamlit entry point ===
# We use st.navigation explicitly to bypass Streamlit 1.54's _mpa_v1 auto-
# discovery, which intermittently corrupts the pages-manager state at runtime
# and produces "Cannot infer page title for Callable" on session reconnect.
# Listing pages explicitly here eliminates that bug entirely.
_settings = get_web_settings()
st.set_page_config(
    page_title=_settings.page_title,
    page_icon=_settings.page_icon,
    layout=_settings.layout,
    initial_sidebar_state="expanded",
)

# Build st.Page objects ONCE and stash them in session_state so the shared
# top_nav buttons can call st.switch_page(<page_object>) — switch_page does
# not accept the entry script "app.py" in navigation mode, so we must pass
# the actual Page objects.
# url_path 를 명시한다. 지정하지 않으면 Streamlit 이 파일명에서 URL 을 만들어
# /COPAL_Builder 같은 주소가 나오는데, 랜딩 페이지에서 거는 링크가 파일명 변경에
# 묶여버린다. 여기서 고정하면 랜딩은 /app/builder 만 알면 된다.
# 주의: default=True 인 페이지는 url_path 가 라우팅에 쓰이지 않는다.
# Apps 는 /app/ 로만 열리고 /app/apps 는 'Page not found' 가 뜬다
# (Streamlit 1.61.1 에서 브라우저로 직접 확인). 랜딩은 /app/ 로 링크한다.
_apps_pg = st.Page(_apps_page, title="COPAL Apps", icon="\U0001f52c",
                   url_path="apps", default=True)
_builder_pg = st.Page("pages/1_\U0001f527_COPAL_Builder.py",
                      title="COPAL Builder", icon="\U0001f527", url_path="builder")
_insight_pg = st.Page("pages/3_\U0001f4c4_COPAL_Insight.py",
                     title="COPAL Insight", icon="\U0001f4c4", url_path="insight")
_about_pg = st.Page("pages/2_\U0001f4d6_About.py",
                    title="About", icon="\U0001f4d6", url_path="about")
st.session_state["_copal_pages"] = {
    "app": _apps_pg,
    "builder": _builder_pg,
    "insight": _insight_pg,
    "about": _about_pg,
}

# 랜딩 페이지는 정적이라 고른 언어를 /app/?lang=en 처럼 넘긴다
# (web/landing/index.html). 세션 첫 실행에서만 읽는다 — 그 뒤에는 KO/EN
# 버튼으로 고른 값을 지켜야 하므로, 주소에 ?lang= 이 남아 있어도 덮어쓰지 않는다.
# 페이지 함수보다 먼저 둬야 Builder·Insight·About 으로 바로 들어와도 적용된다.
if "ui_lang" not in st.session_state:
    _lang_param = st.query_params.get("lang")
    st.session_state.ui_lang = _lang_param if _lang_param in ("ko", "en") else "ko"

# position="top" — 사이드바 대신 상단 헤더. 직접 버튼으로 만들면
# st.switch_page 가 필요하고, 순수 링크로 하면 전체 새로고침이라 세션이
# 날아간다. 네이티브 상단 네비는 둘 다 피한다.
_pg = st.navigation([_apps_pg, _builder_pg, _insight_pg, _about_pg], position="top")
_pg.run()

# 모든 화면 아래의 한 줄 — 이용 약관 링크, 라이선스, 저작권.
render_footer()

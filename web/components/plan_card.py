"""Plan Card Component -- 분석 플랜 승인 UI"""
import streamlit as st

from web.config import AGENT_ICONS_UNICODE, UI_TEXTS


def render_plan_card(plan: dict) -> None:
    """
    플랜 카드 렌더링 -- 스토리 정보 + 워크플로우 미리보기 + 승인 버튼

    Args:
        plan: plan dict from session state
              {story_id, story_name, workflow, workflow_details, match_score, matches}
    """
    if not plan:
        return

    lang = st.session_state.get("ui_lang", "ko")
    t = UI_TEXTS[lang]
    story_name = plan.get("story_name", "")
    if lang == "en":
        story_name = plan.get("story_name_en", story_name) or story_name
    story_id = plan.get("story_id", "")
    workflow = plan.get("workflow", [])
    matches = plan.get("matches", [])

    # match_score 를 화면에 퍼센트로 쓰지 않는다.
    #
    # LLM 매칭 경로에서 이 값은 계산된 것이 아니라 모델이 JSON 의 confidence
    # 칸에 써 넣은 글자다(story_matcher.py 의 프롬프트 참고). 실측하면 질문
    # 내용과 무관하게 1위 0.95 / 2위 0.85 / 3위 0.75 가 거의 항상 나오고,
    # 순위가 바뀌면 숫자가 템플릿이 아니라 자리를 따라간다.
    #
    # 규칙 폴백 경로의 값은 5축 가중합이라 실제 계산이지만 범위가 달라
    # (실측 0.25~0.80) 같은 퍼센트로 보여주면 두 경로가 섞인다.
    #
    # 화면에 "95%" 를 띄우면 없는 정보를 있는 것처럼 보여주고, 1위가 틀렸을 때
    # 사용자가 더 맞는 2·3위를 고르기 어렵게 만든다. 순위는 실제 정보이므로
    # 아래 후보 목록에 순번으로 남긴다.

    # --- Workflow chain as HTML ---
    chain_parts = []
    for agent_name in workflow:
        icon = AGENT_ICONS_UNICODE.get(agent_name, "\U0001f916")
        short = agent_name.replace("_Agent", "").replace("_", " ")
        chain_parts.append(
            f'<span style="display:inline-flex;align-items:center;gap:4px;'
            f'background:#f0f0f0;border:1px solid #ddd;border-radius:6px;'
            f'padding:4px 10px;font-size:13px;font-weight:500;color:#333;">'
            f'{icon} {short}</span>'
        )
    chain_html = (
        ' <span style="color:#999;font-size:14px;margin:0 2px;">\u2192</span> '
        .join(chain_parts)
    )

    # --- Card rendered via st.html() with marching-border animation ---
    # CSS is built separately to avoid f-string {{ }} escaping issues
    css = _plan_card_css()
    st.html(
        f'<!DOCTYPE html><html><head><meta charset="utf-8">'
        f'<style>{css}</style></head><body>'
        f'<div class="plan-card">'
        f'<div class="plan-header">'
        f'<div>'
        f'<div class="plan-label">{t["plan_title"]}</div>'
        f'<div class="plan-title">{story_name or story_id}</div>'
        f'</div>'
        f'</div>'
        f'<div class="plan-wf-label">{t["plan_workflow"]}</div>'
        f'<div class="plan-wf-chain">{chain_html}</div>'
        f'</div>'
        f'</body></html>'
    )

    # --- Alternative story selector ---
    alternative_ids = []
    alternative_labels = {}
    if matches and len(matches) > 1:
        # 퍼센트 대신 순번을 붙인다. 매처가 매긴 순서는 실제 정보이지만
        # match_score 값 자체는 그렇지 않다(위 주석 참고).
        for rank, m in enumerate(matches, 1):
            sid = m.get("story_id", "")
            sname = m.get("name_en", m.get("name", sid)) if lang == "en" else m.get("name", sid)
            if sid:
                alternative_ids.append(sid)
                alternative_labels[sid] = f"{rank}. {sname}"

    # --- Buttons ---
    if alternative_ids and len(alternative_ids) > 1:
        col_btn, col_alt, col_reset = st.columns([1, 1.5, 0.7])
    else:
        col_btn, col_reset = st.columns([1, 0.7])
        col_alt = None

    with col_btn:
        if st.button(
            t["approve_plan"],
            key="approve_plan_btn",
            type="primary",
            use_container_width=True,
        ):
            # 대안 스토리를 고르면 아래 :116 에서 plan["story_id"] 가 갱신된다.
            # 서버의 plan 은 원본 top-1 그대로이므로 항상 현재 선택을 보내면
            # gateway/main.py:600 이 알아서 분기한다 — 고르지 않았으면 서버 값과
            # 같아 기존 동작 그대로다. None 을 보내면 서버가 top-1 을 실행하는데
            # 화면은 고른 스토리를 그려서, 실행 이벤트의 에이전트 이름이 그래프
            # 노드와 안 맞아 노드가 영원히 pending 에 남는다.
            _do_approve(story_id=plan.get("story_id"))

    if alternative_ids and len(alternative_ids) > 1 and col_alt is not None:
        with col_alt:
            selected = st.selectbox(
                t["alt_story"],
                options=alternative_ids,
                format_func=lambda sid: alternative_labels.get(sid, sid),
                key="alt_story_select",
                label_visibility="collapsed",
            )
            if selected and selected != story_id:
                if st.button(
                    f"{t['change_story']}  {alternative_labels.get(selected, selected)}",
                    key="switch_story_btn",
                    use_container_width=True,
                ):
                    # 플랜의 워크플로우를 선택한 스토리로 교체 (실행하지 않고 미리보기만)
                    for m in matches:
                        if m.get("story_id") == selected:
                            plan["story_id"] = selected
                            plan["story_name"] = m.get("name", selected)
                            plan["match_score"] = m.get("match_score", 0)
                            plan["workflow"] = m.get("workflow", [])
                            plan["workflow_details"] = m.get("workflow_details", [])
                            st.session_state.plan = plan
                            st.session_state.workflow = plan["workflow"]
                            st.session_state.workflow_details = plan["workflow_details"]
                            break
                    st.rerun()

    with col_reset:
        if st.button(
            t["retry_query"],
            key="reset_query_btn",
            use_container_width=True,
        ):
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


def _do_approve(story_id: str | None = None) -> None:
    """플랜 승인 처리 -- API 호출 후 세션 상태 업데이트 및 rerun"""
    from web.api_client import get_api_client
    import time

    client = get_api_client()
    session_id = st.session_state.get("session_id")
    if not session_id:
        return

    result = client.approve_plan(session_id, story_id=story_id)

    if "error" in result:
        st.error(f"Plan approval failed: {result['error']}")
        return

    # 승인된 플랜의 워크플로우를 세션에 설정
    plan = st.session_state.get("plan", {})
    selected = None
    if story_id:
        for m in plan.get("matches") or []:
            if m.get("story_id") == story_id:
                selected = m
                break
    if selected:
        st.session_state.workflow = selected.get("workflow", [])
        st.session_state.workflow_details = selected.get("workflow_details", [])
    elif plan:
        # matches 에서 못 찾으면(폴백 워크플로우 등 matches 가 비는 경로가 있다)
        # plan 값으로 떨어진다. 예전에는 여기서 아무것도 안 해서 직전 워크플로우가
        # 그대로 남아 그래프와 실행이 어긋났다.
        st.session_state.workflow = plan.get("workflow", [])
        st.session_state.workflow_details = plan.get("workflow_details", [])

    st.session_state.plan_approved = True
    st.session_state.plan = {}  # 플랜 카드 숨김 (빈 dict = falsy)
    st.session_state.is_running = True
    # Intent_Analyzer, Story_Matcher는 이미 완료 — 상태 보존
    st.session_state.step_status = {
        "Intent_Analyzer": "success",
        "Story_Matcher": "success",
    }
    st.session_state.run_start_time = time.time()
    st.session_state.reasoning_log = st.session_state.get("reasoning_log", [])
    st.rerun()


def _plan_card_css() -> str:
    """Plan card CSS — marching dashed border animation (same technique as workflow conn-flow)"""
    return """
* { margin:0; padding:0; box-sizing:border-box; }
body { background:transparent; overflow:hidden; }

.plan-card {
  position: relative;
  border-radius: 12px;
  padding: 20px 24px;
  background: #fafafa;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
  /* No CSS border — using background-image dashed border instead */
  background-image:
    repeating-linear-gradient(0deg,   #999, #999 8px, transparent 8px, transparent 16px),
    repeating-linear-gradient(90deg,  #999, #999 8px, transparent 8px, transparent 16px),
    repeating-linear-gradient(180deg, #999, #999 8px, transparent 8px, transparent 16px),
    repeating-linear-gradient(270deg, #999, #999 8px, transparent 8px, transparent 16px);
  background-size:
    2px 100%,
    100% 2px,
    2px 100%,
    100% 2px;
  background-position:
    0 0,
    0 0,
    100% 0,
    0 100%;
  background-repeat: no-repeat;
  animation: march 1s linear infinite;
}

@keyframes march {
  to {
    background-position:
      0 -16px,
      -16px 0,
      100% 16px,
      16px 100%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .plan-card {
    animation: none !important;
    border: 2px solid #999;
    background-image: none;
  }
}

.plan-header {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 14px;
}
.plan-label {
  font-size: 11px; font-weight: 700; color: #888;
  text-transform: uppercase; letter-spacing: 1.5px;
  margin-bottom: 4px;
}
.plan-title {
  font-size: 18px; font-weight: 700; color: #1a1a1a;
}
.plan-wf-label {
  font-size: 11px; font-weight: 600; color: #888;
  text-transform: uppercase; letter-spacing: 1px;
  margin-bottom: 8px;
}
.plan-wf-chain {
  display: flex; flex-wrap: wrap; align-items: center; gap: 4px;
}
"""

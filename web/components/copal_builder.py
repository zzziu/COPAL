"""COPAL Builder - Bioinformatics Code Generator UI (Timeline Layout)

Layout (VS Code 사이드바 스타일):
  - Header: Logo + slogan
  - Timeline: 위→아래로 대화/코드/실행결과가 시간순 쌓임
    - 사용자 메시지 버블
    - Builder 응답 버블
    - 코드 블록 (실행 / 다운로드 버튼 포함)
    - 미리보기 결과 (차트 + 콘솔)
  - 최하단: 고정 입력창 (st.chat_input)

All session keys prefixed with "builder_" to avoid collision.
"""
import asyncio

import streamlit as st


def _run_async(coro):
    """Streamlit 환경에서 안전하게 async 코루틴 실행.
    asyncio.run()은 한번 쓴 루프를 닫아버려 재호출 시 'Event loop is closed' 에러 발생.
    매번 새 이벤트 루프를 만들어 사용하고 명시적으로 닫음."""
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(None)

from agents.base import AgentInput
from agents.base.registry import ToolRegistry
# Import to trigger @ToolRegistry.register decorator
from agents.core.coding_agent import CodingAgent  # noqa: F401
from config.settings import is_global_mode
from gateway.code_executor import execute_code
from web.components.text_scramble import render_text_scramble_single


# === i18n ===

_I18N = {
    "ko": {
        "slogan": "코드를 만드세요. 사용하세요. 그리고 버리세요.",
        "subtitle": "Bioinformatics Code Generator",
        "empty_hint": "💬 아래 입력창에 질의를 입력하여 시작하세요 — 예: '폐암 DEG volcano plot R 코드'",
        "reset_btn": "🔄 대화 초기화",
        "chat_placeholder": "예: 폐암 DEG volcano plot R 코드 만들어줘",
        "paste_label_empty": "📋 데이터 구조 붙여넣기 (선택) — 헤더 + 샘플 5~10줄을 붙여넣으면 컬럼을 자동 인식합니다",
        "paste_label_filled": "📋 데이터 구조 붙여넣기 ✓ ({n}줄 첨부됨)",
        "paste_caption": "붙여넣으면 Builder가 추가 질문 없이 바로 코드를 생성합니다. 비워두면 필요 시 질문으로 진행합니다.",
        "paste_clear_btn": "지우기",
        "edit_btn": "✏️ 편집",
        "view_btn": "👁 보기",
        "run_btn": "▶ 실행 미리보기",
        "run_disabled_help": "이 공개 배포판에서는 서버 실행이 비활성화되어 있습니다. "
                             "코드를 내려받아 로컬에서 실행하세요.",
        "download_btn": "📥 다운로드",
        "generated_code_header": "📝 생성된 코드",
        "spinner_analyze": "🔧 Builder가 분석 중입니다...",
        "spinner_run": "⚙️ 코드를 실행 중입니다...",
        "preview_header": "📊 실행 결과",
        "reduced_isolation": "이 실행은 격리 일부 없이 돌았습니다: {gaps}. 프로세스 수는 "
                             "RLIMIT_NPROC 로만 제한됩니다. `./scripts/install_units.sh` 로 systemd "
                             "유닛을 설치하거나 `loginctl enable-linger` 를 켜세요.",
        "console_output": "콘솔 출력",
        "no_output": "(출력 없음)",
        "stderr_info": "stderr (info/warnings):",
        "user_bubble": "🧑 사용자",
        "assistant_bubble": "🔧 Builder",
        "err_agent_not_found": "❌ Coding_Agent를 찾을 수 없습니다",
        "err_prefix": "❌ 오류: ",
        "code_done": "✅ 코드 생성 완료! {desc}",
        "code_usage": "\n\n**실행 방법:** {usage}",
    },
    "en": {
        "slogan": "Make it, Use it, and Dump it.",
        "subtitle": "Bioinformatics Code Generator",
        "empty_hint": "💬 Type a query below to start — e.g. 'R code for lung cancer DEG volcano plot'",
        "reset_btn": "🔄 Reset",
        "chat_placeholder": "e.g. generate R code for lung cancer DEG volcano plot",
        "paste_label_empty": "📋 Paste data structure (optional) — header + 5–10 rows lets Builder auto-detect columns",
        "paste_label_filled": "📋 Data structure ✓ ({n} lines pasted)",
        "paste_caption": "When pasted, Builder generates code directly without follow-up questions. Leave empty to proceed with clarifying questions.",
        "paste_clear_btn": "Clear",
        "edit_btn": "✏️ Edit",
        "view_btn": "👁 View",
        "run_btn": "▶ Run Preview",
        "run_disabled_help": "Server-side execution is disabled in this public "
                             "deployment. Download the code and run it locally.",
        "download_btn": "📥 Download",
        "generated_code_header": "📝 Generated Code",
        "spinner_analyze": "🔧 Builder is analyzing...",
        "spinner_run": "⚙️ Running code...",
        "preview_header": "📊 Execution Result",
        "reduced_isolation": "This run had reduced isolation: {gaps}. The process count "
                             "is capped only by RLIMIT_NPROC. Install the systemd units "
                             "(`./scripts/install_units.sh`) or enable `loginctl enable-linger`.",
        "console_output": "Console Output",
        "no_output": "(no output)",
        "stderr_info": "stderr (info/warnings):",
        "user_bubble": "🧑 You",
        "assistant_bubble": "🔧 Builder",
        "err_agent_not_found": "❌ Coding_Agent not found",
        "err_prefix": "❌ Error: ",
        "code_done": "✅ Code generated! {desc}",
        "code_usage": "\n\n**How to run:** {usage}",
    },
}


def _t(key: str, **kwargs) -> str:
    """Translate — read from current ui_lang (fallback to Korean)."""
    lang = st.session_state.get("ui_lang", "ko")
    text = _I18N.get(lang, _I18N["ko"]).get(key, _I18N["ko"].get(key, key))
    return text.format(**kwargs) if kwargs else text


# === Session state defaults ===

_DEFAULTS = {
    # Timeline is a flat list of events. Each event is a dict:
    #   {"type": "user" | "assistant" | "code" | "preview", ...fields}
    "builder_timeline": [],
    "builder_context": {
        "data_format": None,
        "columns": [],
        "thresholds": {},
        "n_rows": None,
    },
    "builder_query": "",
    "builder_level": None,
    "builder_latest_code": "",           # For download (latest generated code)
    "builder_latest_code_lang": "r",
    "builder_data_paste": "",            # Optional: header + sample rows pasted by user
    "builder_pending_plan": "",          # Plan text awaiting user approval
}


def _init_builder_state() -> None:
    for k, v in _DEFAULTS.items():
        if k not in st.session_state:
            if isinstance(v, dict):
                st.session_state[k] = dict(v)
            elif isinstance(v, list):
                st.session_state[k] = list(v)
            else:
                st.session_state[k] = v


def render_copal_builder() -> None:
    """Main Builder page renderer (timeline layout)"""
    _init_builder_state()
    _inject_builder_css()
    _render_header()
    # 데이터 분석 모드는 local 설치에서만 보인다 (global 은 서버도 라우터를 등록하지 않는다)
    if not is_global_mode():
        from web.components.analysis_view import render_analysis_view, render_mode_switch
        if render_mode_switch() == "analysis":
            render_analysis_view()
            return
    _render_timeline()
    _render_input()


def _inject_builder_css() -> None:
    """Builder 전용 CSS.

    - View mode (st.code): VS Code Dark+ 팔레트로 오버라이드. Streamlit 1.54의 기본
      light 테마를 Builder 페이지에서만 dark로 덮는다.
    - Edit mode (st.text_area): 흰 배경 + 검정 텍스트 + 보이는 caret.
    """
    st.markdown(
        """
        <style>
        /* ============================================================
           VIEW MODE — st.code() 다크 테마 (VS Code Dark+ 기반)
           ============================================================ */
        [data-testid="stCodeBlock"],
        [data-testid="stCode"] {
            background-color: #1e1e1e !important;
            border-radius: 0 !important;
        }
        [data-testid="stCodeBlock"] pre,
        [data-testid="stCodeBlock"] code,
        [data-testid="stCode"] pre,
        [data-testid="stCode"] code {
            background: transparent !important;
            color: #d4d4d4 !important;
            font-family: 'Menlo', 'Monaco', 'Courier New', Courier, monospace !important;
        }
        /* Prism.js syntax tokens (Streamlit's highlighter) */
        [data-testid="stCodeBlock"] .token.keyword,
        [data-testid="stCode"] .token.keyword          { color: #569cd6 !important; }
        [data-testid="stCodeBlock"] .token.string,
        [data-testid="stCode"] .token.string           { color: #ce9178 !important; }
        [data-testid="stCodeBlock"] .token.comment,
        [data-testid="stCode"] .token.comment          { color: #6a9955 !important; font-style: italic; }
        [data-testid="stCodeBlock"] .token.function,
        [data-testid="stCode"] .token.function         { color: #dcdcaa !important; }
        [data-testid="stCodeBlock"] .token.number,
        [data-testid="stCodeBlock"] .token.boolean,
        [data-testid="stCode"] .token.number,
        [data-testid="stCode"] .token.boolean          { color: #b5cea8 !important; }
        [data-testid="stCodeBlock"] .token.operator,
        [data-testid="stCode"] .token.operator         { color: #d4d4d4 !important; background: transparent !important; }
        [data-testid="stCodeBlock"] .token.punctuation,
        [data-testid="stCode"] .token.punctuation      { color: #808080 !important; }
        [data-testid="stCodeBlock"] .token.class-name,
        [data-testid="stCodeBlock"] .token.builtin,
        [data-testid="stCode"] .token.class-name,
        [data-testid="stCode"] .token.builtin          { color: #4ec9b0 !important; }
        [data-testid="stCodeBlock"] .token.variable,
        [data-testid="stCode"] .token.variable         { color: #9cdcfe !important; }
        /* Line numbers */
        [data-testid="stCodeBlock"] code > div > span:first-child {
            color: #858585 !important;
        }
        /* Copy button on dark bg */
        [data-testid="stCodeBlock"] button,
        [data-testid="stCode"] button {
            background: rgba(255,255,255,0.08) !important;
            color: #d4d4d4 !important;
            border-color: rgba(255,255,255,0.15) !important;
        }

        /* ============================================================
           EDIT MODE — st.text_area code editor (흰 배경 + 보이는 커서)
           ============================================================ */
        textarea[aria-label="Code editor"] {
            font-family: 'Menlo', 'Monaco', 'Courier New', Courier, monospace !important;
            font-size: 13px !important;
            line-height: 1.5 !important;
            background-color: #ffffff !important;
            color: #1a1a1a !important;
            caret-color: #1a1a1a !important;
            border: 1px solid #d0d0d0 !important;
            border-radius: 0 0 8px 8px !important;
            tab-size: 2 !important;
        }
        textarea[aria-label="Code editor"]:focus {
            border-color: #666 !important;
            box-shadow: 0 0 0 1px #666 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_header() -> None:
    """Logo + slogan (with scramble animation)"""
    st.markdown(
        f"""
        <div style="
            padding: 16px 24px;
            background: linear-gradient(135deg, #1a1a1a, #2a2a2a);
            border-radius: 12px;
            margin-bottom: 8px;
        ">
            <h1 style="color:#e0e0e0; margin:0; font-size:28px; font-weight:800;">
                🔧 COPAL Builder
            </h1>
            <p style="color:#888; margin:4px 0 0; font-size:12px;
                      text-transform:uppercase; letter-spacing:2px;">
                {_t("subtitle")}
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 애니메이션 슬로건 — _t() 가 session_state의 ui_lang을 읽으므로 한/영 전환 시 자동 재렌더
    render_text_scramble_single(
        text=_t("slogan"),
        bg="#fafafa",
        fg="#1a1a1a",
        dud="#ccc",
        height=90,
        font_size="clamp(22px, 3.5vw, 34px)",
    )
    st.markdown("<div style='margin-bottom:12px;'></div>", unsafe_allow_html=True)


def _render_timeline() -> None:
    """타임라인: 시간순으로 모든 이벤트를 렌더링"""
    if not st.session_state.builder_timeline:
        st.info(_t("empty_hint"))
        return

    for idx, event in enumerate(st.session_state.builder_timeline):
        etype = event.get("type")
        if etype == "user":
            _render_user_bubble(event["text"])
        elif etype == "assistant":
            _render_assistant_bubble(event["text"])
        elif etype == "code":
            _render_code_block(event, idx)
        elif etype == "preview":
            _render_preview_block(event)

    # 대화 초기화 버튼 (타임라인 하단)
    st.divider()
    col1, col2 = st.columns([3, 1])
    with col2:
        if st.button(_t("reset_btn"), use_container_width=True, key="builder_reset"):
            _reset_builder()


def _render_user_bubble(text: str) -> None:
    """사용자 메시지 버블"""
    st.markdown(
        f'<div style="background:#e8f0fe; color:#1a1a1a; padding:12px 16px; '
        f'border-radius:12px; margin:8px 0; font-size:14px; '
        f'border-left:3px solid #4a9eff;">'
        f'<b>{_t("user_bubble")}</b><br>{text}</div>',
        unsafe_allow_html=True,
    )


def _render_assistant_bubble(text: str) -> None:
    """Builder 메시지 버블"""
    st.markdown(
        f'<div style="background:#f5f5f5; color:#1a1a1a; padding:12px 16px; '
        f'border-radius:12px; margin:8px 0; font-size:14px; '
        f'border-left:3px solid #999;">'
        f'<b>{_t("assistant_bubble")}</b><br>{text}</div>',
        unsafe_allow_html=True,
    )


def _render_code_block(event: dict, idx: int) -> None:
    """코드 블록 + 실행/다운로드 버튼"""
    code = event.get("code", "")
    lang = event.get("language", "r")
    desc = event.get("description", "")

    desc_html = (
        f'<br><span style="color:#aaa; font-size:12px;">{desc}</span>' if desc else ''
    )
    # Edit mode toggle per code block
    edit_key = f"builder_edit_{idx}"
    if edit_key not in st.session_state:
        st.session_state[edit_key] = False

    with st.container():
        # Header bar (다크)
        st.markdown(
            f'<div style="background:#1e1e1e; color:#e0e0e0; padding:10px 16px; '
            f'border-radius:12px 12px 0 0; margin:8px 0 0; font-size:13px;">'
            f'<b>{_t("generated_code_header")}</b> '
            f'<span style="color:#888; font-size:11px; padding-left:6px;">({lang.upper()})</span>'
            f'{desc_html}'
            f'</div>',
            unsafe_allow_html=True,
        )

        # Edit/View toggle + Buttons
        bc_edit, bc_run, bc_dl, _ = st.columns([1, 1, 1, 3])
        with bc_edit:
            if st.button(
                _t("edit_btn") if not st.session_state[edit_key] else _t("view_btn"),
                key=f"edit_toggle_{idx}",
                use_container_width=True,
            ):
                st.session_state[edit_key] = not st.session_state[edit_key]
                st.rerun()

        # Code area — View mode: st.code (다크 테마 syntax highlight)
        #             Edit mode: st.text_area
        if st.session_state[edit_key]:
            editor_key = f"builder_code_{idx}"
            edited_code = st.text_area(
                "Code editor",
                value=code,
                height=350,
                key=editor_key,
                label_visibility="collapsed",
            )
            event["code"] = edited_code
            code_to_use = edited_code
        else:
            # Dark theme syntax highlight via st.code
            st.code(code, language=lang, line_numbers=True)
            code_to_use = code

        # Track latest code
        st.session_state.builder_latest_code = code_to_use
        st.session_state.builder_latest_code_lang = lang

        with bc_run:
            # global(외부 공개) 모드에서는 샌드박스 실행이 비활성화되어 있다.
            # 버튼을 비활성 상태로 남겨 "왜 없지?"가 아니라 "왜 막혔는지"를 알려준다.
            # 실제 차단은 gateway/code_executor.execute_code()에서 수행된다.
            if is_global_mode():
                st.button(_t("run_btn"), key=f"run_{idx}", type="secondary",
                          use_container_width=True, disabled=True,
                          help=_t("run_disabled_help"))
            elif st.button(_t("run_btn"), key=f"run_{idx}", type="primary",
                           use_container_width=True, disabled=not code_to_use.strip()):
                _run_preview(code_to_use, lang, idx)
        with bc_dl:
            ext = "R" if lang == "r" else "py"
            st.download_button(
                _t("download_btn"),
                data=code_to_use,
                file_name=f"copal_{idx}.{ext}",
                mime="text/plain",
                key=f"dl_{idx}",
                use_container_width=True,
            )


def _render_preview_block(event: dict) -> None:
    """실행 결과 블록 — 차트 + 콘솔"""
    result = event.get("result", {})
    status = result.get("status", "unknown")
    exec_time = result.get("execution_time", 0)

    badge_color = {
        "success": "#4caf50",
        "error": "#f44336",
        "blocked": "#ff9800",
        "timeout": "#ff5722",
    }.get(status, "#999")

    st.markdown(
        f'<div style="background:#fff; color:#1a1a1a; padding:12px 16px; '
        f'border-radius:12px; margin:8px 0; font-size:13px; '
        f'border-left:3px solid {badge_color};">'
        f'<b>{_t("preview_header")}</b> '
        f'<span style="background:{badge_color}; color:white; padding:2px 10px; '
        f'border-radius:10px; font-size:11px; font-weight:600; margin-left:6px;">'
        f'{status.upper()}</span> '
        f'<span style="color:#888; font-size:11px;">({exec_time:.2f}s)</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # Isolation gaps the sandbox ran with (local mode without a user scope). Shown
    # here, not on /system/capacity: the sandbox runs in this (UI) process.
    gaps = result.get("isolation_gaps") or []
    if gaps and status != "blocked":  # a blocked run lists why it was refused in its stderr
        st.warning(_t("reduced_isolation", gaps=", ".join(gaps)))

    # Charts — prefer interactive HTML when both formats exist (avoid duplicates
    # from LLM output). If only PNG, show PNG. A small expander still lets the
    # user peek at the PNG fallback when HTML was chosen.
    outputs = result.get("outputs", {})
    pngs = outputs.get("png", [])
    htmls = outputs.get("html", [])

    if htmls:
        for html in htmls[:3]:
            st.components.v1.html(html, height=500, scrolling=True)
        if pngs:
            # Static snapshot fallback (kept collapsed to avoid visual duplication)
            lang_ui = st.session_state.get("ui_lang", "ko")
            label = "정적 이미지도 함께 저장됨" if lang_ui == "ko" else "Static image also saved"
            with st.expander(f"🖼 {label}", expanded=False):
                for png in pngs[:3]:
                    st.image(png)
    elif pngs:
        for png in pngs[:3]:
            st.image(png)

    # Console — stdout + stderr always rendered as monospace code for readability.
    # When status is error: surface the last meaningful line as a banner on top,
    # but still show full stderr as code (so package-attach noise doesn't look like
    # a wall of red blocks).
    stdout = result.get("stdout", "")
    stderr = result.get("stderr", "")
    is_error = status in ("error", "timeout", "blocked")

    with st.expander(_t("console_output"), expanded=bool(is_error and stderr)):
        if is_error and stderr:
            # Find the actual error line (last non-empty line that starts with "Error"
            # or contains "Execution halted"). Fallback to last non-empty line.
            lines = [ln for ln in stderr.splitlines() if ln.strip()]
            err_line = ""
            for ln in reversed(lines):
                low = ln.lower()
                if low.startswith("error") or "execution halted" in low or "error:" in low:
                    err_line = ln.strip()
                    break
            if not err_line and lines:
                err_line = lines[-1].strip()
            if err_line:
                st.error(err_line)

        if stdout:
            st.code(stdout, language="text")
        if stderr:
            if not is_error:
                st.caption(_t("stderr_info"))
            st.code(stderr, language="text")
        if not stdout and not stderr:
            st.caption(_t("no_output"))


def _render_input() -> None:
    """최하단 고정 입력창 — 데이터 붙여넣기 (선택) + chat_input"""
    current_paste = st.session_state.get("builder_data_paste", "")
    paste_label = (
        _t("paste_label_empty")
        if not current_paste.strip()
        else _t("paste_label_filled", n=len(current_paste.splitlines()))
    )
    with st.expander(paste_label, expanded=False):
        st.caption(_t("paste_caption"))
        data_paste = st.text_area(
            "Data paste",
            value=current_paste,
            height=140,
            key="builder_data_paste_input",
            placeholder=(
                "gene_symbol\tlog2FC\tpadj\tbaseMean\n"
                "BRCA1\t2.5\t0.001\t1250\n"
                "TP53\t-1.8\t0.003\t890\n..."
            ),
            label_visibility="collapsed",
        )
        st.session_state.builder_data_paste = data_paste
        col_clear, _ = st.columns([1, 5])
        with col_clear:
            if data_paste and st.button(_t("paste_clear_btn"), key="builder_paste_clear"):
                st.session_state.builder_data_paste = ""
                st.rerun()

    user_input = st.chat_input(
        _t("chat_placeholder"),
        key="builder_chat_input",
    )
    if user_input and user_input.strip():
        _handle_user_message(user_input.strip())


# === Event handlers ===

def _handle_user_message(text: str) -> None:
    """사용자 입력 처리 → CodingAgent 호출 → 타임라인 업데이트"""
    # 0) Pre-flight capacity gate (Builder shares the same backend resource pool)
    try:
        from web.api_client import get_api_client
        cap = get_api_client().check_capacity()
        if cap.get("status") == "block":
            st.session_state.builder_timeline.append({"type": "user", "text": text})
            block_msg = (
                "🔴 **접속자가 많아 리소스가 부족합니다.**\n\n"
                f"{cap.get('reason', '잠시 후 다시 시도해주세요.')}\n\n"
                f"_현재 동시 작업 {cap.get('active_jobs', 0)}건, "
                f"GPU {cap.get('gpu_percent', 0)}%, GPU 온도 {cap.get('gpu_temp_c', 0)}°C_"
            )
            st.session_state.builder_timeline.append({
                "type": "assistant", "text": block_msg,
            })
            st.rerun()
            return
        # warn → 사용자 메시지 추가 + assistant 안내 + 진행
        if cap.get("status") == "warn":
            st.toast(
                "🟠 " + cap.get(
                    "reason",
                    "현재 시스템이 바쁩니다. 응답이 평소보다 늦을 수 있습니다."
                ),
                icon="⏳",
            )
    except Exception:
        # API 실패해도 진행 (서버측 게이트가 백업)
        pass

    # 1) Add user event
    st.session_state.builder_timeline.append({"type": "user", "text": text})

    # Determine mode
    is_first = st.session_state.builder_level is None
    mode = "auto" if is_first else "question"

    if is_first:
        st.session_state.builder_query = text
    else:
        _update_context_from_answer(text)

    # 2) Call agent with progress popup
    agent = ToolRegistry.get_agent_instance("Coding_Agent")
    if not agent:
        st.session_state.builder_timeline.append({
            "type": "assistant",
            "text": _t("err_agent_not_found"),
        })
        st.rerun()
        return

    # 전체 대화 히스토리를 합쳐서 query로 전달 (맥락 유지)
    all_user_turns = [
        ev["text"] for ev in st.session_state.builder_timeline
        if ev.get("type") == "user"
    ]
    composite_query = st.session_state.builder_query
    if len(all_user_turns) > 1:
        # 첫 질의 + 이후 모든 응답/수정 요청을 누적
        composite_query = all_user_turns[0] + "\n\n추가 맥락/수정 요청:\n" + "\n".join(
            f"- {t}" for t in all_user_turns[1:]
        )

    lang = st.session_state.get("ui_lang", "ko")
    data_paste = st.session_state.get("builder_data_paste", "").strip()
    # Follow-up context: if code was generated in a previous turn, pass it
    # so the agent can classify the new message (modify / explain / chat / unclear).
    last_code = st.session_state.get("builder_latest_code", "")
    last_lang = st.session_state.get("builder_latest_code_lang", "r")
    # Plan-mode context: if a plan is awaiting approval, pass it so the agent
    # can classify the user's reply as approve/revise/question/unclear.
    pending_plan = st.session_state.get("builder_pending_plan", "")
    input_obj = AgentInput(
        query=composite_query,
        parameters={
            "mode": mode,
            "context": st.session_state.builder_context,
            "lang": lang,
            "data_paste": data_paste,
            "last_code": last_code,
            "last_lang": last_lang,
            "pending_plan": pending_plan,
            # ONLY the user's latest reply — used by plan-approval classifier
            # so it isn't confused by the cumulative conversation history.
            "latest_user_text": text,
        },
    )

    with st.spinner(_t("spinner_analyze")):
        try:
            result = _run_async(agent._execute_with_timing(input_obj))
        except Exception as e:
            st.session_state.builder_timeline.append({
                "type": "assistant",
                "text": _t("err_prefix") + str(e),
            })
            st.rerun()
            return

    # 3) Process result
    if result.status == "success" and result.result:
        r = result.result

        def _get(key, default=None):
            if isinstance(r, dict):
                return r.get(key, default)
            return getattr(r, key, default)

        level = _get("level")
        if level:
            st.session_state.builder_level = level

        result_mode = _get("mode")

        if result_mode == "guidance":
            st.session_state.builder_timeline.append({
                "type": "assistant",
                "text": _get("guidance", ""),
            })
        elif result_mode == "question":
            # Asking for missing info — clear any pending plan
            st.session_state.builder_pending_plan = ""
            st.session_state.builder_timeline.append({
                "type": "assistant",
                "text": _get("next_question", "?"),
            })
        elif result_mode == "plan":
            # Implementation plan presented — store it so next user reply is
            # classified as approve/revise/question/unclear.
            plan_text = _get("guidance", "")
            st.session_state.builder_pending_plan = plan_text
            header = "📋 구현 계획" if lang == "ko" else "📋 Implementation Plan"
            footer = (
                "\n\n_위 계획대로 진행할까요? '네' 또는 수정 요청을 입력해 주세요._"
                if lang == "ko"
                else "\n\n_Approve to proceed, or tell me what to change._"
            )
            st.session_state.builder_timeline.append({
                "type": "assistant",
                "text": f"**{header}**\n\n{plan_text}{footer}",
            })
        elif result_mode == "code":
            # Code generated — plan is consumed
            st.session_state.builder_pending_plan = ""
            code = _get("code", "")
            desc = _get("description", "")
            usage = _get("usage", "")

            msg = _t("code_done", desc=desc)
            if usage:
                msg += _t("code_usage", usage=usage)
            st.session_state.builder_timeline.append({
                "type": "assistant",
                "text": msg,
            })
            st.session_state.builder_timeline.append({
                "type": "code",
                "code": code,
                "language": _get("language", "r"),
                "description": desc,
            })
    else:
        st.session_state.builder_timeline.append({
            "type": "assistant",
            "text": _t("err_prefix") + str(result.reasoning),
        })

    st.rerun()


def _update_context_from_answer(text: str) -> None:
    """대화형 질문의 답변에서 context 업데이트 (간단한 휴리스틱)"""
    t = text.lower()
    ctx = st.session_state.builder_context

    if not ctx.get("data_format"):
        for fmt in ["csv", "tsv", "excel", "xlsx", "rdata", "rds", "data.frame", "dataframe"]:
            if fmt in t:
                ctx["data_format"] = fmt.upper()
                break

    if not ctx.get("columns") and "," in text:
        cols = [c.strip() for c in text.split(",") if c.strip()]
        if 1 < len(cols) <= 20:
            ctx["columns"] = cols


def _run_preview(code: str, language: str, code_idx: int) -> None:
    """샌드박스 실행 → 타임라인에 결과 추가"""
    with st.spinner(_t("spinner_run")):
        try:
            result = execute_code(code, language=language, timeout=30)
        except Exception as e:
            result = {
                "status": "error",
                "stdout": "",
                "stderr": str(e),
                "outputs": {"png": [], "html": [], "svg": []},
                "execution_time": 0.0,
            }

    # 새 preview 이벤트를 code 이벤트 직후에 삽입 (중복 방지: 같은 code_idx의 기존 preview 제거)
    timeline = st.session_state.builder_timeline
    # Remove existing preview for this code_idx if any
    new_timeline = []
    skip_next_preview = False
    for i, ev in enumerate(timeline):
        new_timeline.append(ev)
        if i == code_idx:
            # Insert new preview right after this code
            new_timeline.append({"type": "preview", "result": result, "for_code": code_idx})
            # Mark next event (if preview for same code) for removal
            skip_next_preview = True
            continue
        if skip_next_preview and ev.get("type") == "preview" and ev.get("for_code") == code_idx:
            # Duplicate preview — drop it (already added above)
            new_timeline.pop()
            skip_next_preview = False
    st.session_state.builder_timeline = new_timeline
    st.rerun()


def _reset_builder() -> None:
    """대화 초기화"""
    for k, v in _DEFAULTS.items():
        if isinstance(v, dict):
            st.session_state[k] = dict(v)
        elif isinstance(v, list):
            st.session_state[k] = list(v)
        else:
            st.session_state[k] = v
    st.rerun()

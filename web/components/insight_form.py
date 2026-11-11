"""COPAL Insight — 구조화 입력 폼 + 페이지 라우터.

사용자가 (a) 연구 목표/취지 등 구조화 컨텍스트를 입력하고 (b) 분석 결과 테이블
1개를 업로드하면, 백엔드 4-persona 파이프라인이 영문 논문 초안 1편을 작성한다.

세션 키는 전부 `insight_` 접두사 — 기존 builder_*/session_id/workflow 등과 충돌 없음.
`copal_builder.py`의 _DEFAULTS/_init_builder_state 패턴을 그대로 따른다.
"""
import time
from pathlib import Path

import streamlit as st

from web.api_client import get_api_client
from web.components.text_scramble import render_text_scramble_single


# === i18n ===

_I18N = {
    "ko": {
        "title": "COPAL Insight",
        "subtitle": "Analysis Result → Scientific Paper",
        "slogan": "분석 결과를 논문으로.",
        "intro": (
            "실험실 분석 결과 테이블 1개와 연구 취지를 입력하면, 4명의 전문 에이전트가 "
            "Introduction · Results · Methods · Discussion 4개 섹션의 영문 논문 초안을 작성합니다."
        ),
        "field_label": "연구 분야",
        "goal_label": "연구 목표 / 취지",
        "goal_ph": "예: 폐암 환자에서 유전자 X의 발현 변화가 예후에 미치는 영향을 규명한다…",
        "hyp_label": "가설 (선택)",
        "hyp_ph": "예: 유전자 X 고발현군은 저발현군 대비 생존율이 낮을 것이다.",
        "study_label": "연구 유형 (선택)",
        "study_ph": "예: retrospective cohort, RNA-seq DEG, case-control…",
        "group_col_label": "그룹 컬럼명 (선택)",
        "group_col_ph": "예: group, condition, treatment",
        "group_val_label": "예상 그룹 값 (콤마 구분, 선택)",
        "group_val_ph": "예: tumor, normal",
        "intent_label": "분석 의도 (선택)",
        "intent_ph": "예: 두 그룹 간 차등발현 유전자 비교 및 경로 분석",
        "keycol_label": "핵심 컬럼들 (콤마 구분, 선택)",
        "keycol_ph": "예: gene_symbol, log2FC, padj, baseMean",
        "upload_label": "분석 결과 테이블 (CSV / .xlsx, ≤50MB)",
        "upload_help": "테이블 1개당 논문 1편이 작성됩니다.",
        "file_ready": "업로드 준비됨: {name} ({size})",
        "prefill_ready": "COPAL 데이터 분석 결과 표가 준비되었습니다: {name} ({size}). 아래 칸을 채우고 시작하세요.",
        "prefill_clear": "다른 파일을 직접 올리기",
        "example_btn": "예제 불러오기",
        "example_caption": "처음이라면 예제로 바로 시작해 보세요. 합성 RNA-seq 데이터의 DESeq2 결과 표(유전자 3,000개)와 입력 예시가 채워집니다.",
        "example_ready": "예제 표가 준비되었습니다: {name} ({size}). 실제 실험이 아닌 합성 데이터입니다. 아래 칸을 확인하고 시작하세요.",
        "example_download": "예제 표 내려받기 (CSV)",
        "example_missing": "예제 표 파일을 찾을 수 없습니다.",
        "file_too_large": "파일이 50MB를 초과합니다 ({size}). 더 작은 파일을 사용하세요.",
        "submit": "논문 생성 시작",
        "need_file": "분석 결과 테이블을 먼저 업로드하세요.",
        "need_goal": "연구 목표 / 취지를 입력하세요.",
        "uploading": "테이블 업로드 및 구조 분석 중…",
        "upload_failed": "업로드 실패: {msg}",
        "launch_failed": "논문 생성 시작 실패: {msg}",
        "cap_block": "🔴 접속자가 많아 리소스가 부족합니다. {reason}",
        "cap_warn": "🟠 현재 시스템이 바쁩니다. 응답이 평소보다 늦을 수 있습니다.",
        "cap_busy_503": "시스템이 현재 최대 부하 상태입니다. 잠시 후 다시 시도하세요.",
        "dup_409": "이 세션은 이미 실행 중입니다.",
        # clarification
        "clarify_header": "몇 가지 확인이 필요합니다",
        "clarify_intro": "정확한 논문 작성을 위해 아래 질문에 답해 주세요.",
        "clarify_answer_ph": "답변을 입력하세요…",
        "clarify_submit": "답변 제출",
        "clarify_empty": "최소 한 개의 질문에 답해 주세요.",
        "blocking_errors": "해결이 필요한 문제",
    },
    "en": {
        "title": "COPAL Insight",
        "subtitle": "Analysis Result → Scientific Paper",
        "slogan": "Turn results into a paper.",
        "intro": (
            "Upload one analysis-result table and describe your research intent; four "
            "specialist agents draft a scientific paper with Introduction · Results · "
            "Methods · Discussion sections."
        ),
        "field_label": "Research field",
        "goal_label": "Research goal / intent",
        "goal_ph": "e.g. Investigate how expression change of gene X affects prognosis in lung cancer…",
        "hyp_label": "Hypothesis (optional)",
        "hyp_ph": "e.g. High gene-X expression group has lower survival than low group.",
        "study_label": "Study type (optional)",
        "study_ph": "e.g. retrospective cohort, RNA-seq DEG, case-control…",
        "group_col_label": "Group column (optional)",
        "group_col_ph": "e.g. group, condition, treatment",
        "group_val_label": "Expected group values (comma-separated, optional)",
        "group_val_ph": "e.g. tumor, normal",
        "intent_label": "Analysis intent (optional)",
        "intent_ph": "e.g. Compare DEGs between two groups and run pathway analysis",
        "keycol_label": "Key columns (comma-separated, optional)",
        "keycol_ph": "e.g. gene_symbol, log2FC, padj, baseMean",
        "upload_label": "Analysis result table (CSV / .xlsx, ≤50MB)",
        "upload_help": "One paper is written per table.",
        "file_ready": "Ready to upload: {name} ({size})",
        "prefill_ready": "A COPAL data-analysis result table is ready: {name} ({size}). Fill in the fields below and start.",
        "prefill_clear": "Upload a different file instead",
        "example_btn": "Load example",
        "example_caption": "New here? Start with the example. It fills in a DESeq2 result table from synthetic RNA-seq data (3,000 genes) and sample inputs.",
        "example_ready": "The example table is ready: {name} ({size}). It is synthetic data, not a real experiment. Check the fields below and start.",
        "example_download": "Download the example table (CSV)",
        "example_missing": "The example table file could not be found.",
        "file_too_large": "File exceeds 50MB ({size}). Please use a smaller file.",
        "submit": "Generate paper",
        "need_file": "Upload an analysis result table first.",
        "need_goal": "Enter a research goal / intent.",
        "uploading": "Uploading table and analyzing structure…",
        "upload_failed": "Upload failed: {msg}",
        "launch_failed": "Failed to start generation: {msg}",
        "cap_block": "🔴 System is at capacity. {reason}",
        "cap_warn": "🟠 System is busy; responses may be slower than usual.",
        "cap_busy_503": "System is at maximum load right now. Please try again shortly.",
        "dup_409": "This session is already running.",
        # clarification
        "clarify_header": "A few clarifications needed",
        "clarify_intro": "Please answer the questions below for an accurate paper.",
        "clarify_answer_ph": "Type your answer…",
        "clarify_submit": "Submit answers",
        "clarify_empty": "Please answer at least one question.",
        "blocking_errors": "Issues to resolve",
    },
}

_FIELD_OPTIONS = [
    "Molecular Biology",
    "Bioinformatics",
    "Molecular Medicine",
    "Clinical Oncology",
]

_MAX_UPLOAD_BYTES = 50 * 1024 * 1024

# 예제: 저장소에 든 합성 RNA-seq 카운트로 만든 DESeq2 결과 표 (Treated 대 Control).
# 표에 샘플별 그룹 열이 없으므로 그룹 칸은 비워 두고 그 사실을 분석 의도에 적는다 — 적지 않으면 되묻는다.
_EXAMPLE_FILE = Path(__file__).resolve().parents[1] / "static" / "examples" / "insight_deg_example.csv"
_EXAMPLE_FORM = {
    "ko": {
        "insight_research_goal": "COPAL에 포함된 합성 RNA-seq 예제 데이터에서 처리군과 대조군 사이에 발현이 달라진 "
                                 "유전자를 찾고, 그 유전자들이 나타내는 생물학적 과정을 요약한다.",
        "insight_hypothesis": "처리가 대조군에 비해 유전자 발현을 바꾼다.",
        "insight_study_type": "차등 발현 분석 (처리군 대 대조군)",
        "insight_analysis_intent": "차등 발현 유전자를 요약하고 발현 변화량을 시각화한다. 표에는 처리군 대 대조군 "
                                   "DESeq2 결과가 이미 들어 있으며(log2FoldChange = 처리군/대조군), 샘플별 그룹 열은 없다.",
    },
    "en": {
        "insight_research_goal": "Identify genes differentially expressed between treated and control samples in the "
                                 "synthetic RNA-seq example data bundled with COPAL and summarise the processes they represent.",
        "insight_hypothesis": "Treatment alters gene expression relative to control.",
        "insight_study_type": "differential expression (treated vs control)",
        "insight_analysis_intent": "Summarise the differentially expressed genes and visualise fold changes. The table "
                                   "already contains the treated-versus-control DESeq2 results (log2FoldChange = "
                                   "treated/control); there is no per-sample group column.",
    },
}
_EXAMPLE_COMMON = {
    "insight_field": "Bioinformatics",
    "insight_group_column": "",
    "insight_expected_groups": "",
    "insight_key_columns": "gene_symbol, log2FoldChange, padj",
}


def _load_example() -> None:
    """예제 버튼의 on_click. 위젯이 그려지기 전에 실행되므로 여기서 위젯 값을 넣을 수 있다."""
    try:
        data = _EXAMPLE_FILE.read_bytes()
    except OSError:
        st.session_state.insight_example_error = True
        return
    values = {**_EXAMPLE_COMMON, **_EXAMPLE_FORM[st.session_state.get("ui_lang", "ko")]}
    for key, value in values.items():
        st.session_state[key] = value
    st.session_state.insight_prefill = {
        "name": _EXAMPLE_FILE.name, "bytes": data, "example": True,
        "intent": values["insight_analysis_intent"], "filled": values,
    }


def _t(key: str, **kwargs) -> str:
    lang = st.session_state.get("ui_lang", "ko")
    text = _I18N.get(lang, _I18N["ko"]).get(key, _I18N["ko"].get(key, key))
    return text.format(**kwargs) if kwargs else text


def _human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# === Session state defaults ===

_INSIGHT_DEFAULTS = {
    "insight_session_id": None,
    # None | uploaded | running | needs_clarification | plan_ready
    #      | completed | partial | error | cancelled
    "insight_status": None,
    "insight_df_summary": None,
    "insight_result": None,
    "insight_reasoning_log": [],
    "insight_clarify_questions": [],
    "insight_last_poll": 0,
    "insight_run_start": 0.0,
}


def _init_insight_state() -> None:
    for k, v in _INSIGHT_DEFAULTS.items():
        if k not in st.session_state:
            if isinstance(v, list):
                st.session_state[k] = list(v)
            else:
                st.session_state[k] = v


# === Page router ===

def render_insight_page() -> None:
    """COPAL Insight 페이지 최상위 렌더러 — 상태에 따라 분기."""
    _init_insight_state()
    _render_header()

    status = st.session_state.get("insight_status")

    if status == "running":
        from web.components.insight_progress import render_insight_progress
        render_insight_progress()
    elif status == "needs_clarification":
        render_clarification_form()
    elif status == "plan_ready":
        from web.components.insight_progress import render_insight_plan_card
        render_insight_plan_card()
    elif status in ("completed", "partial"):
        from web.components.insight_progress import render_insight_result
        render_insight_result()
    elif status in ("error", "cancelled"):
        from web.components.insight_progress import render_insight_terminal
        render_insight_terminal(status)
    else:
        # None / uploaded / idle → 입력 폼
        render_insight_form()


def _render_header() -> None:
    st.markdown(
        f"""
        <div style="
            padding: 16px 24px;
            background: linear-gradient(135deg, #1a1a1a, #2a2a2a);
            border-radius: 12px;
            margin-bottom: 8px;
        ">
            <h1 style="color:#e0e0e0; margin:0; font-size:28px; font-weight:800;">
                📄 {_t("title")}
            </h1>
            <p style="color:#888; margin:4px 0 0; font-size:12px;
                      text-transform:uppercase; letter-spacing:2px;">
                {_t("subtitle")}
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    render_text_scramble_single(
        text=_t("slogan"),
        bg="#fafafa",
        fg="#1a1a1a",
        dud="#ccc",
        height=90,
        font_size="clamp(22px, 3.5vw, 34px)",
    )
    st.markdown("<div style='margin-bottom:12px;'></div>", unsafe_allow_html=True)


def _clear_prefill() -> None:
    """미리 넣은 표를 치운다. 함께 채운 칸은 사용자가 고치지 않았을 때만 비운다 — 다른 파일에 잘못된 설명이 붙지 않게."""
    prefill = st.session_state.pop("insight_prefill", None) or {}
    filled = prefill.get("filled") or {"insight_analysis_intent": prefill.get("intent")}
    for key, value in filled.items():
        if key != "insight_field" and value and st.session_state.get(key) == value:
            st.session_state[key] = ""


# === Input form ===

def render_insight_form() -> None:
    """구조화 입력 폼 + 파일 업로드 + 제출."""
    st.info(_t("intro"))

    if not st.session_state.get("insight_prefill"):
        col_btn, col_cap = st.columns([1, 4])
        with col_btn:
            st.button(_t("example_btn"), key="insight_example_btn", on_click=_load_example,
                      type="primary", use_container_width=True)
        with col_cap:
            st.caption(_t("example_caption"))
    if st.session_state.pop("insight_example_error", False):
        st.error(_t("example_missing"))

    field = st.selectbox(_t("field_label"), _FIELD_OPTIONS, key="insight_field")
    research_goal = st.text_area(
        _t("goal_label"), placeholder=_t("goal_ph"), height=90, key="insight_research_goal"
    )
    hypothesis = st.text_area(
        _t("hyp_label"), placeholder=_t("hyp_ph"), height=70, key="insight_hypothesis"
    )

    col_a, col_b = st.columns(2)
    with col_a:
        study_type = st.text_input(
            _t("study_label"), placeholder=_t("study_ph"), key="insight_study_type"
        )
        group_column = st.text_input(
            _t("group_col_label"), placeholder=_t("group_col_ph"), key="insight_group_column"
        )
    with col_b:
        expected_groups_raw = st.text_input(
            _t("group_val_label"), placeholder=_t("group_val_ph"), key="insight_expected_groups"
        )
        key_columns_raw = st.text_input(
            _t("keycol_label"), placeholder=_t("keycol_ph"), key="insight_key_columns"
        )

    analysis_intent = st.text_area(
        _t("intent_label"), placeholder=_t("intent_ph"), height=70, key="insight_analysis_intent"
    )

    # 데이터 분석(Builder)에서 넘어온 결과 표 — 파일을 다시 올리지 않고 그대로 쓴다
    prefill = st.session_state.get("insight_prefill")
    if prefill:
        ready_key = "example_ready" if prefill.get("example") else "prefill_ready"
        st.success(_t(ready_key, name=prefill["name"], size=_human_size(len(prefill["bytes"]))))
        col_dl, col_clear, _ = st.columns([1, 1, 2])
        if prefill.get("example"):
            with col_dl:
                st.download_button(_t("example_download"), data=prefill["bytes"], file_name=prefill["name"],
                                   mime="text/csv", key="insight_example_download", use_container_width=True)
        with (col_clear if prefill.get("example") else col_dl):
            st.button(_t("prefill_clear"), key="insight_prefill_clear", on_click=_clear_prefill,
                      use_container_width=True)
        if len(prefill["bytes"]) > _MAX_UPLOAD_BYTES:
            st.error(_t("file_too_large", size=_human_size(len(prefill["bytes"]))))

        class _Prefilled:  # file_uploader 결과와 같은 모양
            name = prefill["name"]
            size = len(prefill["bytes"])
            type = "text/csv"

            @staticmethod
            def getvalue() -> bytes:
                return prefill["bytes"]

        uploaded = _Prefilled()
    else:
        uploaded = st.file_uploader(
            _t("upload_label"),
            type=["csv", "xlsx"],
            help=_t("upload_help"),
            key="insight_file_uploader",
            # 업로드 창이 스스로 표시하는 한도를 라벨·서버 검사(50MB)와 맞춘다.
            max_upload_size=_MAX_UPLOAD_BYTES // (1024 * 1024),
        )

    file_ok = False
    if uploaded is not None and not prefill:
        size = getattr(uploaded, "size", 0) or 0
        if size > _MAX_UPLOAD_BYTES:
            st.error(_t("file_too_large", size=_human_size(size)))
        else:
            st.success(_t("file_ready", name=uploaded.name, size=_human_size(size)))
            file_ok = True

    if prefill:
        file_ok = len(prefill["bytes"]) <= _MAX_UPLOAD_BYTES
    if st.button(_t("submit"), type="primary", use_container_width=True,
                 disabled=not file_ok, key="insight_submit"):
        if uploaded is None:
            st.warning(_t("need_file"))
            return
        if not research_goal.strip():
            st.warning(_t("need_goal"))
            return

        # --- Pre-flight capacity gate (Insight shares the backend resource pool) ---
        client = get_api_client()
        cap = client.check_capacity()
        cap_status = cap.get("status", "ok")
        if cap_status == "block":
            st.error(_t("cap_block", reason=cap.get("reason", "")))
            return
        if cap_status == "warn":
            st.warning(_t("cap_warn"))

        # --- Upload table ---
        with st.spinner(_t("uploading")):
            up = client.upload_insight_table(
                file_name=uploaded.name,
                file_bytes=uploaded.getvalue(),
                mime=uploaded.type or "application/octet-stream",
                group_column=group_column.strip() or None,
                lang=st.session_state.get("ui_lang", "ko"),
            )
        if "error" in up:
            st.error(_t("upload_failed", msg=up.get("error", "")))
            return

        session_id = up.get("session_id")
        st.session_state.insight_session_id = session_id
        st.session_state.insight_df_summary = up.get("df_summary")

        # --- Build structured input (omit empties) ---
        structured = _build_structured_input(
            field, research_goal, hypothesis, study_type, group_column,
            expected_groups_raw, analysis_intent, key_columns_raw,
        )

        # --- Launch generation ---
        gen = client.generate_insight_paper(session_id, structured)
        if "error" in gen:
            st.error(_t("launch_failed", msg=_launch_error_msg(gen)))
            return

        st.session_state.insight_status = "running"
        st.session_state.insight_reasoning_log = []
        st.session_state.insight_last_poll = 0
        st.session_state.insight_run_start = time.time()
        st.session_state.pop("insight_prefill", None)  # 넘겨받은 표는 한 번만 쓴다
        st.rerun()


def _build_structured_input(
    field, research_goal, hypothesis, study_type, group_column,
    expected_groups_raw, analysis_intent, key_columns_raw,
) -> dict:
    """빈 필드는 제외하고 구조화 입력 dict 구성."""
    # lang 은 플랜 요약·되묻기 문구의 언어를 정한다. 빠뜨리면 백엔드가 기본값 ko 로 떨어져
    # 영문 모드에서도 플랜이 한국어로 나온다 (2026-12-21 사용자 보고).
    structured: dict = {"field": field, "lang": st.session_state.get("ui_lang", "ko")}
    if research_goal.strip():
        structured["research_goal"] = research_goal.strip()
    if hypothesis.strip():
        structured["hypothesis"] = hypothesis.strip()
    if study_type.strip():
        structured["study_type"] = study_type.strip()
    if group_column.strip():
        structured["group_column"] = group_column.strip()
    expected_groups = [g.strip() for g in expected_groups_raw.split(",") if g.strip()]
    if expected_groups:
        structured["expected_groups"] = expected_groups
    if analysis_intent.strip():
        structured["analysis_intent"] = analysis_intent.strip()
    key_columns = [c.strip() for c in key_columns_raw.split(",") if c.strip()]
    if key_columns:
        structured["key_columns"] = key_columns
    return structured


def _launch_error_msg(gen: dict) -> str:
    """generate/clarify 오류를 상태코드별 사용자 메시지로 변환."""
    code = gen.get("status_code")
    if code == 503:
        return _t("cap_busy_503")
    if code == 409:
        return _t("dup_409")
    return str(gen.get("error", ""))


# === Clarification form ===

def render_clarification_form() -> None:
    """needs_clarification 상태 — 확인 질문 표시 + 답변 제출."""
    st.subheader(_t("clarify_header"))
    st.caption(_t("clarify_intro"))

    result = st.session_state.get("insight_result") or {}
    questions = (
        st.session_state.get("insight_clarify_questions")
        or result.get("clarifying_questions")
        or []
    )
    blocking = result.get("blocking_errors") or []

    if blocking:
        with st.expander(_t("blocking_errors"), expanded=True):
            for e in blocking:
                st.markdown(f"- {e}")

    answers: list[str] = []
    for idx, q in enumerate(questions):
        ans = st.text_input(
            str(q),
            key=f"insight_clarify_ans_{idx}",
            placeholder=_t("clarify_answer_ph"),
        )
        answers.append(ans)

    if st.button(_t("clarify_submit"), type="primary", key="insight_clarify_submit"):
        # 질문↔답변을 매핑해 전송 (질문이 없으면 자유 텍스트 리스트)
        if questions:
            payload = {
                str(q): a.strip()
                for q, a in zip(questions, answers)
                if a.strip()
            }
        else:
            payload = [a.strip() for a in answers if a.strip()]

        if not payload:
            st.warning(_t("clarify_empty"))
            return

        client = get_api_client()
        session_id = st.session_state.get("insight_session_id")
        res = client.clarify_insight(session_id, answers=payload)
        if "error" in res:
            st.error(_t("launch_failed", msg=_launch_error_msg(res)))
            return

        st.session_state.insight_status = "running"
        st.session_state.insight_reasoning_log = []
        st.session_state.insight_last_poll = 0
        st.session_state.insight_run_start = time.time()
        st.session_state.insight_clarify_questions = []
        st.rerun()

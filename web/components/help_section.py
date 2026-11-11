"""About 의 Help & Examples 탭.

맨 위에 도구별 저장된 결과를 여는 카드 셋이 있고, 그 아래에 결과 화면의 표시를
설명하는 표와 한계·개인정보가 온다. 저장된 결과는 한 번에 하나만 열린다.
사용자가 카드의 버튼을 눌렀을 때만 파일을 읽고 그린다 — Streamlit 은 닫힌 탭과
접힌 상자의 본문도 실행하므로 상태로 직접 막는다. 저장된 결과를 그리는 동안
게이트웨이를 부르지 않고, 코드를 실행하지 않고, 실행 화면의 상태를 쓰지 않는다.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Callable

import streamlit as st
from loguru import logger

SAMPLE_SCHEMA = 1
_SAMPLE_DIR = Path(__file__).resolve().parents[1] / "static" / "samples"
# 도구 → (파일 이름, 그 종류의 샘플이 꼭 가져야 하는 칸)
_SAMPLES = {
    "apps": ("apps_brca1", (("session_state", dict), ("agent_results", dict))),
    "builder": ("builder_volcano", (("timeline", list),)),
    "insight": ("insight_deg", (("result", dict),)),
}
_OPEN_KEY = "sample_open"   # 열려 있는 도구 이름 또는 None — 한 번에 하나만 연다


def _t(en: str, ko: str) -> str:
    return en if st.session_state.get("ui_lang", "ko") == "en" else ko


def _unpack(value):
    """저장할 때 {"__b64__": ...} 로 적어 둔 바이트(그림)를 되돌린다."""
    if isinstance(value, dict):
        if set(value) == {"__b64__"}:
            return base64.b64decode(value["__b64__"], validate=True)
        return {k: _unpack(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unpack(v) for v in value]
    return value


def load_sample(tool: str) -> dict | None:
    """저장한 샘플을 읽는다. 없거나 모양이 다르면 None (사유는 로그)."""
    name, required = _SAMPLES[tool]
    path = _SAMPLE_DIR / f"{name}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        logger.warning(f"help sample missing: {path.name}")
        return None
    except (OSError, ValueError) as e:
        logger.warning(f"help sample unreadable: {path.name}: {e}")
        return None
    ok = (
        isinstance(data, dict)
        and data.get("schema") == SAMPLE_SCHEMA
        and data.get("kind") == tool
        and isinstance(data.get("meta"), dict)
        and all(isinstance(data.get(k), kind) and data[k] for k, kind in required)
        and all(isinstance(ev, dict) for ev in data.get("timeline") or [])
    )
    if not ok:
        logger.warning(f"help sample has an unexpected shape: {path.name}")
        return None
    try:
        return _unpack(data)
    except (ValueError, TypeError) as e:
        logger.warning(f"help sample has undecodable binary data: {path.name}: {e}")
        return None


def _table(rows: list[tuple[str, str]]) -> None:
    head = _t("| What you see | What it means |", "| 화면에 보이는 것 | 뜻 |")
    body = "\n".join(f"| {a} | {b} |" for a, b in rows)
    st.markdown(f"{head}\n|---|---|\n{body}")


# --------------------------------------------------------------------------
# Apps
# --------------------------------------------------------------------------
def _apps_guide() -> None:
    _table([
        (_t("Five tabs: Summary Report, Agent Results, Literature, Sequences, Raw JSON",
            "탭 다섯 개: 종합 리포트, 에이전트별 결과, 문헌, 서열, Raw JSON"),
         _t("Summary Report gathers every step in one page. The other tabs show one "
            "kind of result each. Raw JSON is the unformatted output of every agent.",
            "종합 리포트는 모든 단계를 한 페이지에 모읍니다. 나머지 탭은 결과를 종류별로 "
            "보여 줍니다. Raw JSON 은 각 에이전트의 출력 원본입니다.")),
        (_t("The summary at the top of the Summary Report",
            "종합 리포트 맨 위의 종합 결론"),
         _t("Written by the language model from the step results below it. "
            "Read it against those steps.",
            "아래 단계 결과를 바탕으로 언어 모델이 쓴 글입니다. 아래 단계들과 대조해 읽으세요.")),
        (_t("A PMID shown as a link", "링크로 보이는 PMID"),
         _t("Opens the PubMed record. The hypothesis, inference and protocol steps may "
            "cite only records that the literature step retrieved in the same run. "
            "Code removes any other PMID from their text.",
            "PubMed 기록이 열립니다. 가설·추론·프로토콜 단계는 같은 실행에서 문헌 단계가 "
            "조회한 기록만 인용할 수 있습니다. 그 밖의 PMID 는 코드가 본문에서 지웁니다.")),
        (_t("A table whose caption names a database (UniProt, NCBI, ChEMBL, IEDB …)",
            "설명줄에 데이터베이스 이름(UniProt, NCBI, ChEMBL, IEDB …)이 적힌 표"),
         _t("Values looked up in that database, or computed from its record, during "
            "this run. They were not written by the language model.",
            "이 실행에서 그 데이터베이스를 조회했거나 그 기록으로 계산한 값입니다. "
            "언어 모델이 쓴 값이 아닙니다.")),
        ("`[unverified value]`" if st.session_state.get("ui_lang") == "en"
         else "`[확인 안 된 값]`",
         _t("The model wrote a value here that the database lookup corrected or could "
            "not support. COPAL replaced it with this marker.",
            "모델이 쓴 값을 데이터베이스 조회가 교정했거나 뒷받침하지 못했습니다. "
            "COPAL 이 그 값을 이 표시로 바꿨습니다.")),
        (_t("`[unverified — not in the public DB and not computed by this analysis]`",
            "`[확인 안 된 값 — 공개 DB 에 없고 이 분석이 계산하지 않았다]`"),
         _t("The value before the marker has no database source. It appears on "
            "pharmacokinetic fields such as bioavailability.",
            "표시 앞의 값은 데이터베이스 출처가 없습니다. 생체이용률 같은 약동학 칸에 붙습니다.")),
        (_t("`[must be measured — not produced by this analysis]`",
            "`[측정해야 하는 값 — 이 분석이 산출하지 않았다]`"),
         _t("The value depends on your own reagents and instruments, for example a "
            "detection limit. No database holds it.",
            "검출 한계처럼 그 실험실의 시약과 장비로 재야 나오는 값입니다. "
            "어느 데이터베이스에도 없습니다.")),
    ])


# --------------------------------------------------------------------------
# 저장해 둔 결과를 그리는 함수 — 받은 sample 만 쓴다
# --------------------------------------------------------------------------
def _render_apps_sample(sample: dict) -> None:
    from web.components.result_panel import render_result_panel
    render_result_panel(
        session_state=sample["session_state"],
        agent_results=sample["agent_results"],
        readonly=True,
        key_prefix="sample_apps_",
    )


def _render_builder_sample(sample: dict) -> None:
    """대화·코드·실행 결과를 읽기만 하게 그린다. 실행·편집·초기화 버튼이 없다.

    Builder 화면 모듈(copal_builder)을 불러오지 않는다 — 그 모듈은 에이전트와
    샌드박스 실행기를 함께 들여오는데, 저장된 출력을 보이는 데는 필요 없다.
    """
    paste = sample.get("data_paste") or ""
    if paste:
        st.caption(_t("Rows pasted into Builder before the request",
                      "요청 전에 Builder 에 붙여 넣은 행"))
        st.code(paste, language="text")
    for ev in sample["timeline"]:
        kind = ev.get("type")
        if kind in ("user", "assistant"):
            with st.chat_message(kind):
                st.markdown(ev.get("text") or "")
        elif kind == "code":
            lang = ev.get("language") or "r"
            st.caption(_t("Generated code", "생성된 코드") + f" ({lang.upper()})")
            st.code(ev.get("code") or "", language=lang, line_numbers=True)
        elif kind == "preview":
            _render_saved_preview(ev.get("result") or {})


def _render_saved_preview(result: dict) -> None:
    """저장된 실행 미리보기 결과: 상태·그림·콘솔."""
    status = str(result.get("status") or "unknown").upper()
    seconds = result.get("execution_time")
    line = _t("Execution Result", "실행 결과") + f": **{status}**"
    if isinstance(seconds, (int, float)):
        line += f" ({seconds:.2f} s)"
    st.markdown(line)
    gaps = result.get("isolation_gaps") or []
    if gaps:
        st.caption(_t("Isolation not applied in this run: ", "이 실행에 적용되지 않은 격리: ")
                   + ", ".join(map(str, gaps)))
    outputs = result.get("outputs") or {}
    figures = [f for f in (outputs.get("plotly") or []) if isinstance(f, dict)]
    pngs = [p for p in (outputs.get("png") or []) if isinstance(p, (bytes, bytearray))]
    for n, fig in enumerate(figures[:3]):
        st.plotly_chart(fig, theme=None, key=f"sample_builder_fig_{n}")
    if figures:
        st.caption(_t("Chart redrawn from the figure data saved by the script. "
                      "Zoom, pan and hover work as in the original.",
                      "스크립트가 저장한 그림 데이터로 다시 그린 차트입니다. 확대, 이동, "
                      "마우스 올리기는 원본과 같이 동작합니다."))
    else:
        for png in pngs[:3]:
            st.image(bytes(png))
    stdout, stderr = result.get("stdout") or "", result.get("stderr") or ""
    if stdout or stderr:
        with st.expander(_t("Console Output", "콘솔 출력"), expanded=False):
            if stdout:
                st.code(stdout, language="text")
            if stderr:
                st.code(stderr, language="text")


def _render_insight_sample(sample: dict) -> None:
    from web.components.insight_progress import render_insight_paper
    render_insight_paper(sample["result"], sample.get("status"))


# --------------------------------------------------------------------------
# Builder / Insight
# --------------------------------------------------------------------------
def _builder_guide() -> None:
    _table([
        (_t("Questions before any code", "코드보다 먼저 나오는 질문"),
         _t("Builder asks about the shape of your data (format, columns, thresholds) "
            "so the code matches your file. Paste a header and a few rows to skip them.",
            "코드가 파일에 맞도록 데이터 모양(형식, 컬럼, 기준값)을 묻습니다. 헤더와 몇 줄을 "
            "붙여 넣으면 질문을 건너뜁니다.")),
        (_t("Guidance instead of code", "코드 대신 나오는 안내"),
         _t("The request is beyond a script, for example read alignment or a full "
            "pipeline. Builder names the tools made for that job.",
            "리드 정렬이나 전체 파이프라인처럼 스크립트 범위를 넘는 요청입니다. "
            "그 일에 맞는 도구를 안내합니다.")),
        (_t("A greyed-out Run Preview button", "비활성화된 실행 미리보기 버튼"),
         _t("The public server does not execute code that users write or edit. "
            "Download the script and run it on your own machine. A local installation "
            "runs the preview in a sandbox with a 30-second limit.",
            "공개 서버는 사용자가 쓰거나 고친 코드를 실행하지 않습니다. 스크립트를 내려받아 "
            "자신의 컴퓨터에서 실행하세요. 로컬 설치판은 30초 제한의 샌드박스에서 미리보기를 "
            "실행합니다.")),
        (_t("Execution Result with SUCCESS, ERROR, BLOCKED or TIMEOUT (local installation)",
            "실행 결과의 SUCCESS, ERROR, BLOCKED, TIMEOUT (로컬 설치판)"),
         _t("The outcome of the sandbox run. BLOCKED means the code contained a call "
            "the sandbox refuses. Console Output holds the full messages.",
            "샌드박스 실행의 결과입니다. BLOCKED 는 샌드박스가 거부하는 호출이 코드에 "
            "있었다는 뜻입니다. 전체 메시지는 콘솔 출력에 있습니다.")),
    ])
    st.markdown(_t(
        "**Example.** On the Builder page, ask for *an R script that draws a volcano "
        "plot from a DESeq2 result table*. Builder asks which columns hold the fold "
        "change and adjusted p-value, shows a plan, then writes a script you can "
        "download.",
        "**예제.** Builder 화면에서 *DESeq2 결과 표로 volcano plot 을 그리는 R 스크립트*를 "
        "요청해 보세요. fold change 와 보정 p-value 가 어느 컬럼인지 묻고, 플랜을 보여 준 "
        "뒤, 내려받을 수 있는 스크립트를 씁니다.",
    ))


def _insight_guide() -> None:
    _table([
        (_t("“AI-generated draft — please review before submission.”",
            "“AI가 생성한 초안입니다 — 제출 전 반드시 검토하세요.”"),
         _t("Every draft carries this line. The text is a starting point for the "
            "authors to check and rewrite.",
            "모든 초안에 붙습니다. 저자가 확인하고 고쳐 쓸 출발점입니다.")),
        (_t("Four sections: Introduction, Results, Methods, Discussion",
            "네 섹션: Introduction, Results, Methods, Discussion"),
         _t("Each is written by its own agent from the table you uploaded and the "
            "design you declared in the form.",
            "올린 표와 양식에 적은 실험 설계를 바탕으로 섹션마다 다른 에이전트가 씁니다.")),
        (_t("Results chart (sandbox output)", "결과 차트 (sandbox 실행 산출물)"),
         _t("The figure was drawn by running generated analysis code on your table "
            "in the sandbox.",
            "생성한 분석 코드를 올린 표에 대해 샌드박스에서 실행해 그린 그림입니다.")),
        (_t("Numbers in square brackets and the References list",
            "대괄호 번호와 References 목록"),
         _t("Each number points to an entry in References. Every entry is a PubMed "
            "record retrieved during this run, listed with its PMID.",
            "번호는 References 의 항목을 가리킵니다. 항목은 모두 이 실행에서 조회한 PubMed "
            "기록이며 PMID 와 함께 적힙니다.")),
        (_t("“Some stages completed partially.”", "“일부 단계가 부분 완료되었습니다.”"),
         _t("At least one stage did not finish cleanly. Check every section before "
            "using the draft.",
            "끝까지 깨끗하게 마치지 못한 단계가 있습니다. 초안을 쓰기 전에 모든 섹션을 "
            "확인하세요.")),
    ])
    st.markdown(_t(
        "**Example.** On the Insight page, press **Load example**. It fills in a "
        "DESeq2 result table from synthetic RNA-seq data (3,000 genes) and the form. "
        "Start the run, approve the plan, and the draft appears with PDF, Markdown "
        "and DOCX downloads.",
        "**예제.** Insight 화면에서 **예제 불러오기**를 누르세요. 합성 RNA-seq 데이터의 "
        "DESeq2 결과 표(유전자 3,000개)와 양식이 채워집니다. 실행을 시작하고 플랜을 "
        "승인하면 초안이 나오고 PDF, Markdown, DOCX 로 내려받을 수 있습니다.",
    ))


def _limits() -> None:
    st.markdown(_t(
        "- Summaries, hypotheses, protocols and manuscript text are written by "
        "language models. Check them against the cited records before you rely on them.\n"
        "- COPAL queries public databases during a run. When one cannot be reached, "
        "the step reports an error and does not present an empty result as a finding.\n"
        "- The public server runs on shared hardware. When it reaches capacity, new "
        "runs are blocked until running jobs finish.\n"
        "- To keep your results, download the report.\n"
        "- No account is needed. The site sets one session cookie that the web "
        "framework requires and uses no analytics or tracking.",
        "- 요약, 가설, 프로토콜, 논문 본문은 언어 모델이 씁니다. 쓰기 전에 인용된 기록과 "
        "대조해 확인하세요.\n"
        "- COPAL 은 실행 중에 공개 데이터베이스를 조회합니다. 연결되지 않으면 그 단계는 "
        "오류를 보고하며, 빈 결과를 발견인 것처럼 내지 않습니다.\n"
        "- 공개 서버는 공용 장비에서 돕니다. 한도에 닿으면 실행 중인 작업이 끝날 때까지 새 "
        "실행이 차단됩니다.\n"
        "- 결과를 보관하려면 리포트를 내려받으세요.\n"
        "- 계정이 필요 없습니다. 웹 프레임워크에 필요한 세션 쿠키 하나만 쓰며, 분석·추적 "
        "도구는 쓰지 않습니다.",
    ))


# --------------------------------------------------------------------------
# 카드와 열린 예제
# --------------------------------------------------------------------------
# 도구 → (아이콘, 도구 이름, 예제 제목, 한 줄 설명, 버튼 글자). 글자는 (en, ko).
_CARDS = {
    "apps": ("\U0001f52c", "COPAL Apps",
             ("BRCA1 DNA repair", "BRCA1 DNA 복구"),
             ("A finished report: literature, sequences, structure, interactions.",
              "완료된 리포트: 문헌, 서열, 구조, 상호작용."),
             ("Open Apps report", "Apps 리포트 보기")),
    "builder": ("\U0001f527", "COPAL Builder",
                ("R volcano plot", "R volcano plot"),
                ("A request, the script Builder wrote, and its preview chart.",
                 "요청, Builder 가 쓴 스크립트, 미리보기 차트."),
                ("Open Builder example", "Builder 예제 보기")),
    "insight": ("\U0001f4c4", "COPAL Insight",
                ("Synthetic RNA-seq", "합성 RNA-seq"),
                ("A four-section manuscript draft with a figure and references.",
                 "그림과 참고문헌이 들어간 4섹션 논문 초안."),
                ("Open Insight draft", "Insight 초안 보기")),
}
_NOTE = {
    "apps": ("Saved output in English. Not a live run.",
             "영어로 저장된 출력입니다. 실시간 실행이 아닙니다."),
    "builder": ("Saved output in English, captured on a local installation. "
                "Run Preview is disabled on the public server.",
                "로컬 설치판에서 영어로 저장한 출력입니다. 공개 서버에서는 실행 미리보기가 "
                "꺼져 있습니다."),
    "insight": ("Saved draft in English. Not a live run.",
                "영어로 저장된 초안입니다. 실시간 실행이 아닙니다."),
}
# 이 예제 읽는 법 — 저장된 결과에 실제로 있는 내용만 짚는다. 숫자·이름을 바꾸면
# tests/test_help_sample.py 의 test_howto_matches_the_samples 가 샘플과 대조한다.
_HOWTO = {
    "apps": (
        ["**4/4** means all four agents in the workflow finished.",
         "**Overall Conclusion** is written by the language model. Check each "
         "statement against the sections below it.",
         "Open the **Literature** tab and follow a PMID link to see the PubMed record "
         "a statement rests on.",
         "The **Sequences** tab lists UniProt entries from several species. For human "
         "BRCA1, pick the human entry (P38398)."],
        ["**4/4** 는 워크플로우의 에이전트 넷이 모두 끝났다는 뜻입니다.",
         "**종합 결론**은 언어 모델이 쓴 글입니다. 각 문장을 아래 구역과 대조해 확인하세요.",
         "**문헌** 탭에서 PMID 링크를 눌러 그 문장이 기대는 PubMed 기록을 보세요.",
         "**서열** 탭에는 여러 종의 UniProt 항목이 나옵니다. 사람 BRCA1 은 사람 "
         "항목(P38398)을 고르세요."]),
    "builder": (
        ["The x axis is the log2 fold change and the y axis is −log10 of the adjusted "
         "p-value. Points that pass both thresholds are red.",
         "The table is **simulated inside the script**, as the request asked. Replace "
         "it with your own file before you use the plot.",
         "**SUCCESS** means the script ran in the sandbox without an error. It does "
         "not check that the script does what you asked.",
         "Compare the plan with the code. Here the plan says *saved as PDF* and the "
         "script saves an HTML file."],
        ["x 축은 log2 변화량, y 축은 보정 p-value 의 −log10 입니다. 두 기준을 모두 넘은 "
         "점이 빨간색입니다.",
         "표는 요청대로 **스크립트 안에서 만든 모의 데이터**입니다. 그림을 쓰기 전에 "
         "자신의 파일로 바꾸세요.",
         "**SUCCESS** 는 스크립트가 샌드박스에서 오류 없이 돌았다는 뜻입니다. 요청한 "
         "일을 하는지는 확인해 주지 않습니다.",
         "플랜과 코드를 견주어 보세요. 여기서는 플랜이 *PDF 로 저장*이라 했는데 "
         "스크립트는 HTML 파일을 저장합니다."]),
    "insight": (
        ["The numbers in **Results** come from code that ran on the uploaded table. "
         "3,000 genes = 220 significant + 2,777 with padj ≥ 0.05 + 3 with padj < 0.05 "
         "but a fold change below the threshold (the yellow points).",
         "The genes named in Results have the largest fold changes. Two of them "
         "(FOXR1, MIR493) do not pass the significance threshold. Check named genes "
         "against your table.",
         "A number in square brackets points to the **References** list, where each "
         "entry carries its PMID.",
         "The Introduction and Discussion are the model's reading of the retrieved "
         "papers. Rewrite them for your own study."],
        ["**Results** 의 숫자는 올린 표에 대해 실행한 코드에서 나옵니다. 유전자 "
         "3,000개 = 유의 220개 + padj ≥ 0.05 인 2,777개 + padj < 0.05 이지만 변화량이 "
         "기준에 못 미친 3개(노란 점).",
         "Results 에 이름이 나온 유전자는 변화량이 가장 큰 것들입니다. 그중 둘(FOXR1, "
         "MIR493)은 유의 기준을 넘지 못했습니다. 이름이 나온 유전자는 표와 대조하세요.",
         "대괄호 번호는 **References** 목록을 가리키며, 항목마다 PMID 가 적혀 있습니다.",
         "Introduction 과 Discussion 은 조회한 논문을 모델이 읽은 결과입니다. 자신의 "
         "연구에 맞게 다시 쓰세요."]),
}
_RENDERERS = {
    "apps": _render_apps_sample,
    "builder": _render_builder_sample,
    "insight": _render_insight_sample,
}


def _toggle(tool: str) -> None:
    """카드 버튼의 on_click. 열려 있던 것을 누르면 닫고, 다른 것을 누르면 바꾼다."""
    st.session_state[_OPEN_KEY] = None if st.session_state.get(_OPEN_KEY) == tool else tool


def _pick(pair: tuple[str, str]) -> str:
    return _t(pair[0], pair[1])


def _cards(current: str | None) -> None:
    for col, (tool, (icon, name, title, blurb, label)) in zip(st.columns(3), _CARDS.items()):
        with col, st.container(border=True):
            st.markdown(f"**{icon} {name}**")
            st.markdown(f"##### {_pick(title)}")
            st.caption(_pick(blurb))
            st.button(
                _t("Close", "닫기") if current == tool else _pick(label),
                key=f"sample_toggle_{tool}", on_click=_toggle, args=(tool,),
                type="secondary" if current == tool else "primary", width="stretch",
            )


def _opened_sample(tool: str) -> None:
    """열린 예제 하나: 제목, 한 줄 안내, 샘플 정보, 읽는 법, 저장된 결과."""
    icon, name, title, _, _ = _CARDS[tool]
    with st.container(border=True):
        st.markdown(f"#### {icon} " + _t("Saved example", "저장된 예제")
                    + f" · {name} · {_pick(title)}")
        sample = load_sample(tool)
        if sample is None:
            st.warning(_t("The sample result is not available in this installation.",
                          "이 설치본에는 샘플 결과가 없습니다."))
            return
        st.caption(_pick(_NOTE[tool]))
        meta = sample["meta"]
        with st.expander(_t("Sample details", "샘플 정보")):
            run = meta.get("duration_s")
            line = (_t("Captured", "저장일") + f": {meta.get('captured', '')} · "
                    + _t("Code", "코드") + f": {meta.get('code', '')}")
            if isinstance(run, (int, float)):
                line += " · " + _t("Run time", "실행 시간") + f": {run:.0f} s"
            st.text(_t("Request", "요청") + f": {meta.get('query', '')}")
            st.text(line)
            st.caption(_t(
                "A new run of the same request can differ. Session identifiers and "
                "internal fields were removed. Downloads are offered on the tool's own page.",
                "같은 요청을 다시 실행하면 결과가 달라질 수 있습니다. 세션 식별자와 내부 칸은 "
                "뺐습니다. 내려받기는 각 도구 화면에서 제공합니다."))
        st.markdown("**" + _t("How to read this example", "이 예제 읽는 법") + "**")
        lines = _HOWTO[tool][0 if st.session_state.get("ui_lang", "ko") == "en" else 1]
        st.markdown("\n".join(f"- {line}" for line in lines))
        st.divider()
        _RENDERERS[tool](sample)


def render_help_tab(sec: Callable[[str, str, str], None]) -> None:
    """Help & Examples 탭 본문. sec 은 About 의 섹션 머리 함수(kicker, 제목, 설명)."""
    current = st.session_state.get(_OPEN_KEY)
    if current not in _CARDS:
        current = None

    sec("Examples",
        _t("See a finished result", "완료된 결과 보기"),
        _t("Open a saved result from each tool. Nothing is run and there is no waiting.",
           "도구마다 저장해 둔 결과를 열어 볼 수 있습니다. 아무것도 실행하지 않고 기다릴 "
           "필요도 없습니다."))
    _cards(current)
    if current:
        _opened_sample(current)

    sec("Reference",
        _t("What the result pages show", "결과 화면에 나오는 것들"),
        _t("The tabs, links, tables and markers of each tool, explained.",
           "도구별 탭, 링크, 표, 표시의 뜻입니다."))
    with st.expander("\U0001f52c " + _t("Reading an Apps result", "Apps 결과 읽는 법")):
        _apps_guide()
    with st.expander("\U0001f527 " + _t("Reading a Builder result", "Builder 결과 읽는 법")):
        _builder_guide()
    with st.expander("\U0001f4c4 " + _t("Reading an Insight draft", "Insight 초안 읽는 법")):
        _insight_guide()

    sec("Limitations",
        _t("Limits and privacy", "한계와 개인정보"),
        _t("What to keep in mind when you use the results.",
           "결과를 쓸 때 알아 둘 점입니다."))
    _limits()

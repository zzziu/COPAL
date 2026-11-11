"""Insight Plan — 플랜 텍스트 조립 + 사용자 피드백 분류 (COPAL Insight plan mode).

COPAL Builder(`agents/core/coding_agent.py`)의 플랜 승인 흐름과 **같은 스타일**을
Insight 전용으로 독립 재구현한 모듈이다. Coding_Agent를 import하지 않는다 —
Builder와 Insight가 서로 결합되면 한쪽 프롬프트 변경이 다른 쪽 회귀로 번지기 때문.

두 가지 책임:
  1. `build_plan_summary()` — 검증 통과 후 확정된 `context_schema` + `df_summary`를
     사람이 읽는 불릿 플랜으로 조립한다. **LLM 호출 없음**(전부 결정론적) — 이미
     ContextValidator가 확정한 값만 재배열하므로 새 사실을 만들 여지가 없다.
  2. `classify_plan_feedback()` / `revise_plan_summary()` — 사용자가 플랜에 자유
     텍스트로 답했을 때 approve / revise / question / unclear 4가지로 분류하고,
     revise면 새 플랜을 만든다. 명백한 승인(네/yes/진행/ok…)은 fast-path로
     LLM 없이 즉시 통과시킨다.

revise 처리 원칙: Insight의 플랜은 자유 텍스트가 아니라 **구조화 필드의 조합**이라,
피드백이 group_column/key_columns/hypothesis/analysis_intent 중 하나를 가리키면
`context_schema`를 갱신하고 플랜을 결정론적으로 다시 조립한다(예측 가능·안전).
구조화 필드로 매핑되지 않는 애매한 피드백만 LLM에 맡기고, 이때도 Builder의
`_revise_plan`과 동일한 방어(이전과 동일하거나 너무 짧으면 marker 문구 prepend)를 쓴다.
"""
from __future__ import annotations

import re
from typing import Any

from loguru import logger

from agents.base import OllamaClient, parse_json_response
from config.settings import get_settings

SUPPORTED_LANGS = ("ko", "en")

# 플랜에 나열할 컬럼 개수 상한 (전체 나열은 불릿을 망침)
_MAX_COLUMNS_SHOWN = 12
_MAX_GROUP_VALUES_SHOWN = 6


def resolve_lang(value: Any, default: str = "ko") -> str:
    """언어 힌트를 'ko'/'en' 중 하나로 정규화 (알 수 없으면 default)."""
    if isinstance(value, str):
        v = value.strip().lower()
        if v.startswith("ko"):
            return "ko"
        if v.startswith("en"):
            return "en"
    return default if default in SUPPORTED_LANGS else "ko"


# ===========================================================================
# 1. 플랜 텍스트 조립 (결정론적 — LLM 호출 없음)
# ===========================================================================

def build_plan_summary(
    context_schema: dict[str, Any],
    df_summary: dict[str, Any] | None = None,
    lang: str = "ko",
) -> str:
    """확정된 context_schema + df_summary로 사람이 읽는 플랜 불릿을 조립한다.

    Args:
        context_schema: ContextValidator가 확정한 최종 스키마
            (field / research_goal / hypothesis / study_type / group_column /
             expected_groups / analysis_intent / key_columns / significance /
             data_rows / data_cols / data_columns / group_sizes).
        df_summary: table_analyzer 요약 (n_rows/n_cols/columns/group_value_counts).
            없으면 context_schema의 data_* 값으로 대체한다.
        lang: "ko" | "en".

    Returns:
        10~14줄 내외의 plain-text 불릿 목록 (마크다운 헤더/코드펜스 없음).
        마지막 줄은 승인 안내 문구.
    """
    schema = context_schema or {}
    summary = df_summary or {}
    lang = resolve_lang(lang)
    ko = lang == "ko"

    lines: list[str] = []

    def add(label_ko: str, label_en: str, value: Any) -> None:
        if value in (None, "", [], {}):
            return
        lines.append(f"- {label_ko if ko else label_en}: {value}")

    add("분야", "Field", _one_line(schema.get("field")))
    add("연구 목표", "Research goal", _one_line(schema.get("research_goal"), 300))
    add("가설", "Hypothesis", _one_line(schema.get("hypothesis"), 300))
    add("연구 유형", "Study type", _one_line(schema.get("study_type")))

    # 데이터 규모 + 컬럼
    n_rows = summary.get("n_rows", schema.get("data_rows"))
    n_cols = summary.get("n_cols", schema.get("data_cols"))
    columns = [str(c) for c in (summary.get("columns") or schema.get("data_columns") or [])]
    if n_rows is not None or columns:
        parts: list[str] = []
        if n_rows is not None and n_cols is not None:
            parts.append(f"{n_rows:,}{'행' if ko else ' rows'} × {n_cols}{'열' if ko else ' columns'}")
        elif n_rows is not None:
            parts.append(f"{n_rows:,}{'행' if ko else ' rows'}")
        if columns:
            shown = ", ".join(columns[:_MAX_COLUMNS_SHOWN])
            if len(columns) > _MAX_COLUMNS_SHOWN:
                shown += f" … (+{len(columns) - _MAX_COLUMNS_SHOWN})"
            parts.append(f"{'컬럼' if ko else 'columns'}: {shown}")
        add("데이터", "Data", " / ".join(parts))

    # 그룹 구분
    group_column = schema.get("group_column")
    if group_column:
        group_desc = str(group_column)
        gvc = summary.get("group_value_counts") or schema.get("group_sizes")
        expected = _as_str_list(schema.get("expected_groups"))
        if isinstance(gvc, dict) and gvc:
            items = list(gvc.items())[:_MAX_GROUP_VALUES_SHOWN]
            rendered = ", ".join(f"{k}(n={v})" for k, v in items)
            if len(gvc) > _MAX_GROUP_VALUES_SHOWN:
                rendered += " …"
            group_desc += f" ({'값' if ko else 'values'}: {rendered})"
        elif expected:
            group_desc += f" ({'값' if ko else 'values'}: {', '.join(expected)})"
        add("그룹 구분", "Grouping", group_desc)
    else:
        add(
            "그룹 구분",
            "Grouping",
            "지정되지 않음 — 데이터에서 자동 판단" if ko else "not specified — auto-detected from the data",
        )

    key_columns = _as_str_list(schema.get("key_columns"))
    if key_columns:
        add("핵심 컬럼", "Key columns", ", ".join(key_columns))

    add("실행할 분석", "Analysis to run", _one_line(schema.get("analysis_intent"), 300))
    add("유의성 기준", "Significance criteria", _one_line(schema.get("significance"), 200))

    lines.append(
        "- 작성될 섹션: Results(업로드한 테이블을 샌드박스에서 실제 실행) → Methods → "
        "Introduction → Discussion"
        if ko
        else "- Sections to be written: Results (real sandbox execution on your uploaded "
        "table) → Methods → Introduction → Discussion"
    )
    lines.append(
        "- 인용: PubMed 검색 결과를 Vancouver 형식으로 자동 번호 부여"
        if ko
        else "- Citations: PubMed search results, auto-numbered in Vancouver style"
    )

    assumptions = _build_assumptions(schema, lang)
    if assumptions:
        add("가정", "Assumptions", "; ".join(assumptions))

    lines.append(_approval_prompt_line(lang))
    return "\n".join(lines)


def _approval_prompt_line(lang: str = "ko") -> str:
    """플랜 마지막 줄에 붙는 **표준** 승인 안내 문구 (단일 출처).

    결정론적 조립(build_plan_summary), 결정론적 revise, LLM revise 폴백 세 경로가
    모두 이 함수를 쓴다 — 경로마다 문구가 달라지면 사용자가 "승인"이라는 정확한
    표현을 못 찾아 fast-path를 놓치게 된다.
    """
    return (
        '이대로 진행하려면 "승인"(또는 "네")이라고 답해 주세요. 바꿀 부분이 있으면 알려주세요.'
        if resolve_lang(lang) == "ko"
        else 'Reply "approve" to proceed, or describe what to change.'
    )


def _build_assumptions(schema: dict[str, Any], lang: str) -> list[str]:
    """플랜에 명시할 가정 목록 — 미입력/자동보정된 항목을 사용자에게 드러낸다."""
    ko = lang == "ko"
    out: list[str] = []
    if not schema.get("hypothesis"):
        out.append(
            "가설 미입력 — 연구 목표에서 유도" if ko else "no hypothesis given — derived from the research goal"
        )
    if not schema.get("group_column"):
        out.append(
            "그룹 컬럼 미지정 — 분석 단계에서 데이터로 추론"
            if ko
            else "no group column declared — inferred during analysis"
        )
    if not schema.get("analysis_intent"):
        out.append(
            "분석 의도 미입력 — 데이터 구조에 맞는 기본 통계 적용"
            if ko
            else "no analysis intent given — default statistics chosen from the data structure"
        )
    if not schema.get("significance"):
        out.append(
            "유의성 기준 미입력 — 통상 기준(p<0.05) 적용"
            if ko
            else "no significance threshold given — conventional p<0.05 applied"
        )
    return out


def _one_line(value: Any, limit: int = 160) -> str:
    """여러 줄/긴 텍스트를 한 줄 불릿용으로 축약 (없으면 빈 문자열)."""
    if value in (None, "", [], {}):
        return ""
    if isinstance(value, (list, tuple)):
        text = ", ".join(str(v).strip() for v in value if str(v).strip())
    elif isinstance(value, dict):
        text = ", ".join(f"{k}={v}" for k, v in value.items())
    else:
        text = str(value)
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _as_str_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [p.strip() for p in value.split(",") if p.strip()]
    return []


# ===========================================================================
# 2. 피드백 분류 (fast-path 우선, 애매할 때만 LLM)
# ===========================================================================

# 명백한 승인 토큰 — LLM 호출을 건너뛰는 fast-path.
# Builder(_APPROVAL_TOKENS)와 같은 사고방식이지만 의도적으로 독립 사본이다
# (Insight는 폼 UX라 "승인"/"approve" 같은 어휘가 추가로 필요).
_APPROVAL_TOKENS = frozenset({
    # Korean
    "네", "예", "응", "어", "넵", "넹",
    "진행", "진행해", "진행해줘", "진행하자", "진행합시다", "진행해주세요",
    "그래", "그래요", "그렇게", "그렇게해", "좋아", "좋아요", "좋습니다",
    "알겠어", "알겠어요", "알겠습니다", "알았어", "알았어요",
    "승인", "승인함", "승인합니다", "확인", "동의", "찬성", "맞아", "맞아요",
    "ok", "okay", "오케이", "오키", "콜", "고", "고고",
    "이대로", "이대로진행", "그대로", "그대로진행",
    # English
    "yes", "y", "yeah", "yep", "yup", "sure", "proceed", "go",
    "alright", "fine", "agreed", "approve", "approved", "confirm", "confirmed",
    "doit", "goahead", "letsgo", "lgtm", "looksgood", "sgtm",
})

_PUNCT = ".!?。！？,，、\"'`~ \t\n"


def is_obvious_approval(text: str) -> bool:
    """휴리스틱 fast-path: 명백한 승인 표현이면 LLM 호출 없이 True.

    Builder의 `_is_obvious_approval`과 동일한 방식 — 구두점/공백 제거 후
    토큰 집합과 정확히 일치할 때만 True (부분 일치 금지: "ok but use python"은
    승인이 아니라 revise이므로 False가 되어야 한다).
    """
    if not text:
        return False
    t = text.strip().lower()
    for ch in _PUNCT:
        t = t.replace(ch, "")
    if not t:
        return False
    if t in _APPROVAL_TOKENS:
        return True
    return t.replace(" ", "") in _APPROVAL_TOKENS


_CLASSIFY_PROMPT = """You showed a researcher this plan for auto-drafting a scientific paper
from their uploaded result table:
---
{plan}
---

The researcher's latest reply (this is what to classify): {message}

Classify the reply and respond. JSON only.

Shape A — approve (PURE affirmative reply with NO change request, NO addition):
  Examples: "네", "yes", "승인", "진행", "go ahead", "looks good"
  Counter-example: "ok but use the treatment column" → that is revise (Shape B).
{{"action": "approve"}}

Shape B — revise (the researcher wants ANY change to the plan — even a tiny tweak):
  This includes ALL of:
    - Replacements: "group column should be treatment", "그룹 컬럼을 dose로 바꿔줘"
    - Additions: "also include the age column", "가설도 추가해줘"
    - Modifications: "use p<0.01 instead", "분석을 survival analysis로"
    - Scope/emphasis requests: "focus on the responder subgroup"
  CRITICAL: even a minor change is Shape B — the researcher opted into the plan
  review step and expects an UPDATED plan to look at before generation starts.
{{"action": "revise", "feedback": "concise note of what to change"}}

Shape C — question (asks ABOUT the plan without requesting any change):
  Examples: "왜 Results를 먼저 쓰는거야?" (asking rationale),
            "will it invent p-values?" (asking about behaviour),
            "Results 섹션에서 p-value를 모델이 만들어내지는 않나요?" (asking about behaviour),
            "PubMed 인용은 몇 개 정도 들어가?" (asking about scope)
  DECISIVE RULE: if the reply is phrased as a question — it ends with "?" or "나요"/
  "가요"/"까요", or starts with why/what/how/will/does/왜/어떻게/무엇 — it is Shape C,
  NEVER Shape B, even if it mentions a plan item. A question asks; it does not instruct.
  Directives end imperatively ("바꿔줘", "use X", "…로 해줘").
{{"action": "question", "text": "1-3 sentence answer grounded ONLY in the plan above"}}

Shape D — unclear (cannot tell what the researcher wants):
  DECISIVE RULE: hesitation or filler with NO specific instruction and NO question is
  Shape D — e.g. "음... 글쎄요", "hmm", "잘 모르겠어요", "…", "글쎄".
  Do NOT invent a change request for such replies; there is nothing to revise.
{{"action": "unclear"}}

Write any prose in {lang_name}. JSON only, no prose outside the JSON."""


async def classify_plan_feedback(
    message: str,
    plan_summary: str,
    lang: str = "ko",
) -> dict[str, Any]:
    """사용자의 플랜 응답을 approve / revise / question / unclear로 분류한다.

    Args:
        message: 사용자의 **이번 턴** 자유 텍스트 (누적 대화가 아님 —
            Builder에서 누적 텍스트를 넘겨 분류가 혼동됐던 회귀를 피한다).
        plan_summary: 사용자에게 보여준 현재 플랜 텍스트.
        lang: "ko" | "en" — question/안내 문구 언어.

    Returns:
        {"action": "approve"}
        | {"action": "revise", "feedback": str}
        | {"action": "question", "text": str}
        | {"action": "unclear"}

    LLM 실패 시에는 사용자 의도를 추측하지 않고 {"action": "unclear"}를 반환한다
    (잘못된 approve로 무거운 4-에이전트 파이프라인을 도는 것이 최악의 실패이므로).
    """
    lang = resolve_lang(lang)
    text = (message or "").strip()
    if not text:
        return {"action": "unclear"}

    # fast-path: 명백한 승인은 LLM 없이 즉시 통과
    if is_obvious_approval(text):
        return {"action": "approve"}

    settings = get_settings()
    # balanced(12B) 티어를 쓴다 — fast(4B)로 실측했을 때 question/unclear를 모두
    # revise로 오분류했다(2026-07-29 검증). 오분류의 대가가 크다: question을
    # revise로 잘못 읽으면 사용자가 묻기만 했는데 플랜이 바뀌고, unclear를
    # revise로 읽으면 없는 요청을 발명한다. 분류는 세션당 몇 번뿐이라 비용도 작다.
    client = OllamaClient(model=settings.llm_model_balanced, timeout=180)
    try:
        prompt = _CLASSIFY_PROMPT.format(
            plan=(plan_summary or "")[:1500],
            message=text[:800],
            lang_name="Korean" if lang == "ko" else "English",
        )
        response = await client.generate(prompt=prompt, temperature=0.1)
        data = parse_json_response(response)
    except Exception as e:
        logger.warning(f"Insight plan feedback classification failed: {e}")
        return {"action": "unclear"}
    finally:
        try:
            await client.close()
        except Exception:
            pass

    if not isinstance(data, dict):
        logger.warning("Insight plan feedback: JSON parse failed → unclear")
        return {"action": "unclear"}

    action = str(data.get("action") or "").strip().lower()

    if action == "approve":
        return {"action": "approve"}
    if action == "revise":
        feedback = str(data.get("feedback") or "").strip() or text
        return {"action": "revise", "feedback": feedback}
    if action == "question":
        answer = str(data.get("text") or "").strip()
        if not answer:
            answer = (
                "위 플랜에 대해 더 궁금한 점이 있으면 알려주세요."
                if lang == "ko"
                else "Let me know if you have more questions about the plan."
            )
        return {"action": "question", "text": answer}
    return {"action": "unclear"}


def unclear_guidance(lang: str = "ko") -> str:
    """unclear 액션에서 사용자에게 돌려줄 안내 문구."""
    return (
        '위 플랜대로 진행하시려면 "승인" 또는 "네"라고 답해 주세요. '
        "수정이 필요하면 어느 부분을 어떻게 바꿀지 알려주세요."
        if resolve_lang(lang) == "ko"
        else 'To proceed with this plan, reply "approve" or "yes". '
        "If you want changes, tell me which part to adjust and how."
    )


def question_reminder(lang: str = "ko") -> str:
    """question 액션 답변 뒤에 덧붙이는 승인 리마인더."""
    return (
        "\n\n위 플랜대로 진행할까요? (승인 / 수정 요청 / 다른 질문)"
        if resolve_lang(lang) == "ko"
        else "\n\nShall I proceed with this plan? (approve / request a change / another question)"
    )


# ===========================================================================
# 3. 플랜 수정
# ===========================================================================

# 피드백이 어떤 구조화 필드를 가리키는지 판별하는 키워드
_GROUP_KEYWORDS = ("group column", "group_column", "grouping", "group by",
                   "그룹 컬럼", "그룹컬럼", "그룹 열", "그룹을", "그룹은", "군을", "군은")
_KEYCOL_KEYWORDS = ("key column", "key_columns", "columns of interest", "핵심 컬럼",
                    "핵심컬럼", "주요 컬럼", "컬럼 추가", "컬럼도", "변수 추가")
_HYPOTHESIS_KEYWORDS = ("hypothesis", "가설")
_ANALYSIS_KEYWORDS = ("analysis", "analyse", "analyze", "statistic", "test",
                      "분석", "검정", "통계")
# 개념어만 넣는다 — "padj"/"fdr"처럼 컬럼명으로도 쓰이는 토큰을 여기 넣으면
# "핵심 컬럼에 padj도 추가해줘" 같은 컬럼 요청이 유의성 변경으로 오인된다.
# 숫자 임계값이 실제로 적힌 경우는 아래 _THRESHOLD_RE가 잡는다.
_SIGNIFICANCE_KEYWORDS = ("significance", "significant", "threshold", "cutoff",
                          "cut-off", "유의성", "유의수준", "임계", "기준값", "컷오프")
# "padj < 0.01", "p<=0.05", "FDR < 0.1", "q value < .05" 형태를 그대로 뽑아낸다.
_THRESHOLD_RE = re.compile(
    r"(?:p\s*-?\s*(?:value|val)?|padj|p\.?adj|fdr|q\s*-?\s*(?:value|val)?|alpha)"
    r"\s*(?:<=|>=|<|>|≤|≥|=)\s*0?\.\d+",
    re.IGNORECASE,
)


async def revise_plan_summary(
    prev_summary: str,
    feedback: str,
    context_schema: dict[str, Any],
    df_summary: dict[str, Any] | None = None,
    lang: str = "ko",
) -> tuple[str, dict[str, Any], str]:
    """사용자 피드백을 반영한 새 플랜을 만든다.

    Args:
        prev_summary: 사용자에게 보여준 이전 플랜 텍스트.
        feedback: 반영할 수정 요청 (classify_plan_feedback의 "feedback").
        context_schema: 현재 확정 스키마 (원본은 변경하지 않고 복사해 갱신).
        df_summary: table_analyzer 요약 (컬럼 유효성 확인 + 플랜 재조립용).
        lang: "ko" | "en".

    Returns:
        (new_plan_summary, updated_context_schema, notice)
        구조화 필드로 매핑되면 스키마가 갱신된 새 사본이 함께 돌아오고,
        애매한 피드백이면 스키마는 입력과 동일한 사본이 돌아온다.
        `notice`는 "반영하지 못한 요청"을 사용자에게 알릴 안내 문구다(없으면 "").

    **불변식**: 반환된 plan_summary가 서술하는 내용과 반환된 context_schema는 항상
    일치해야 한다. 반영할 수 없는 요청(존재하지 않는 컬럼 등)은 조용히 플랜 텍스트만
    바꾸는 대신 `notice`로 명시적으로 알린다 — 화면에 보이는 것과 실제 실행되는 것이
    갈라지면 사용자는 승인 시점에 그 사실을 알 방법이 없다.

    구조화 매핑이 되면 결정론적으로 플랜을 재조립하고(예측 가능), 매핑이 안 되는
    애매한 피드백만 LLM에 맡긴다. LLM 경로에는 Builder `_revise_plan`과 동일한
    방어가 걸려 있다 — 결과가 이전 플랜과 동일하거나 너무 짧으면 수정 요청 문구를
    앞에 붙여 최소한 사용자가 자기 요청이 접수됐음을 볼 수 있게 한다.
    """
    lang = resolve_lang(lang)
    schema = dict(context_schema or {})
    fb = (feedback or "").strip()
    if not fb:
        return prev_summary, schema, ""

    summary = df_summary or {}
    columns = [str(c) for c in (summary.get("columns") or schema.get("data_columns") or [])]
    changes, unresolved = _apply_structured_feedback(fb, schema, summary, lang)
    notice = "\n".join(unresolved)

    if changes:
        rebuilt = build_plan_summary(schema, df_summary, lang)
        header = (
            "반영된 수정: " + "; ".join(changes)
            if lang == "ko"
            else "Applied changes: " + "; ".join(changes)
        )
        return f"{header}\n{rebuilt}", schema, notice

    if unresolved:
        # 컬럼 매핑에 실패한 요청 — LLM 폴백으로 넘기면 안 된다. LLM은 존재하지 않는
        # 컬럼명을 플랜 텍스트에 그대로 적어 넣지만 context_schema는 갱신되지 않아
        # "보이는 플랜 ≠ 실행되는 설정"이 된다(실측 확인). 플랜은 그대로 두고 왜
        # 반영하지 못했는지만 알린다 — ContextValidator의 blocking 안내와 같은 방식.
        logger.info(f"Insight plan revise: unresolved column request → plan unchanged ({fb[:80]})")
        return prev_summary, schema, notice

    # 구조화 필드로 매핑되지 않는 피드백 → LLM에게 새 플랜을 맡긴다.
    revised = await _llm_revise(prev_summary, fb, lang, columns)
    return revised, schema, ""


def _apply_structured_feedback(
    feedback: str,
    schema: dict[str, Any],
    df_summary: dict[str, Any],
    lang: str,
) -> tuple[list[str], list[str]]:
    """피드백을 구조화 필드에 반영 (schema를 제자리 갱신).

    Returns:
        (changes, unresolved)
        changes: 실제로 스키마에 적용된 변경 설명 목록.
        unresolved: **반영하지 못한** 요청의 사용자 안내 문구 목록
            (컬럼 변경 의도는 읽었지만 그 컬럼이 테이블에 없는 경우).

    안전 규칙:
      - 컬럼명은 실제 테이블에 존재하는 것만 채택한다(없는 컬럼을 넣으면 이후
        분석 자체가 깨지므로 — ContextValidator의 blocking 기준과 동일한 사고).
      - 존재하지 않는 컬럼 요청은 **조용히 무시하지 않는다** — unresolved로 올려
        사용자에게 "반영 못 했고 현재 값은 그대로다"를 명시적으로 알린다.
      - group_column이 바뀌면 이전 컬럼 기준으로 계산된 expected_groups /
        group_sizes를 제거한다(오래된 값이 플랜에 그대로 남는 것을 방지).
    """
    ko = lang == "ko"
    lowered = feedback.lower()
    columns = [str(c) for c in (df_summary.get("columns") or schema.get("data_columns") or [])]
    # 컬럼 후보를 뽑을 때 임계값 표현("padj < 0.01")은 가려낸다 — 가리지 않으면
    # "그룹을 treatment로 바꾸고 유의성은 padj < 0.01로" 같은 복합 요청에서 임계식의
    # 'padj'가 그룹 컬럼으로 잘못 채택된다(실측 확인). 유의성 파싱은 원문을 그대로 쓴다.
    mentioned = _mentioned_columns(_THRESHOLD_RE.sub(" ", feedback), columns)
    changes: list[str] = []
    unresolved: list[str] = []

    def has(keywords: tuple[str, ...]) -> bool:
        return any(k in lowered for k in keywords)

    # 1. group_column 교체
    if has(_GROUP_KEYWORDS):
        if mentioned:
            new_group = mentioned[0]
            if new_group != schema.get("group_column"):
                schema["group_column"] = new_group
                schema.pop("expected_groups", None)
                schema.pop("group_sizes", None)
                changes.append(
                    f"그룹 컬럼 → {new_group}" if ko else f"group column → {new_group}"
                )
        else:
            unresolved.append(_unresolved_column_note("group", schema, columns, lang))

    # 2. key_columns 추가/교체
    if has(_KEYCOL_KEYWORDS):
        if mentioned:
            existing = _as_str_list(schema.get("key_columns"))
            added = [c for c in mentioned if c not in existing and c != schema.get("group_column")]
            if added:
                schema["key_columns"] = existing + added
                changes.append(
                    f"핵심 컬럼 추가 → {', '.join(added)}"
                    if ko
                    else f"key columns added → {', '.join(added)}"
                )
        else:
            unresolved.append(_unresolved_column_note("key", schema, columns, lang))

    # 3. hypothesis 보강 (덮어쓰지 않고 덧붙인다 — 원 가설 정보를 잃지 않도록)
    if has(_HYPOTHESIS_KEYWORDS):
        existing = str(schema.get("hypothesis") or "").strip()
        marker = "[사용자 수정]" if ko else "[user revision]"
        if feedback not in existing:
            schema["hypothesis"] = f"{existing}\n\n{marker} {feedback}".strip()
            changes.append("가설 갱신" if ko else "hypothesis updated")

    # 4. significance 교체 (유의성 기준 — 임계값 표현이 있으면 그것만 정확히 반영)
    thresholds = _THRESHOLD_RE.findall(feedback)
    if thresholds or has(_SIGNIFICANCE_KEYWORDS):
        new_sig = ", ".join(dict.fromkeys(t.strip() for t in thresholds)) or feedback
        if str(schema.get("significance") or "").strip() != new_sig:
            schema["significance"] = new_sig
            changes.append(
                f"유의성 기준 → {new_sig}" if ko else f"significance criteria → {new_sig}"
            )
            # analysis_intent 안에 예전 임계값이 문장으로 박혀 있으면(예: "flag padj
            # < 0.05") 새 significance와 모순된 지시가 그대로 에이전트 프롬프트에
            # 함께 들어간다. 사용자 문장을 고쳐쓰지는 않고, 어느 쪽이 최신인지
            # 명시하는 override 주석만 덧붙여 모순을 없앤다.
            intent = str(schema.get("analysis_intent") or "")
            old_thresholds = [
                t for t in _THRESHOLD_RE.findall(intent)
                if t.strip().lower() not in {x.strip().lower() for x in thresholds}
            ]
            if old_thresholds:
                note = (
                    f" [사용자 수정: 유의성 기준은 {new_sig}을 적용 — 위 {old_thresholds[0]}는 무시]"
                    if ko
                    else f" [user revision: use {new_sig} — supersedes {old_thresholds[0]} above]"
                )
                if note.strip() not in intent:
                    schema["analysis_intent"] = intent + note

    # 5. analysis_intent 교체 (분석 방법 관련 요청)
    if has(_ANALYSIS_KEYWORDS):
        if str(schema.get("analysis_intent") or "").strip() != feedback:
            schema["analysis_intent"] = feedback
            changes.append("분석 의도 갱신" if ko else "analysis intent updated")

    if changes:
        schema["plan_revisions"] = list(schema.get("plan_revisions") or []) + [feedback]
    return changes, unresolved


def _unresolved_column_note(
    kind: str, schema: dict[str, Any], columns: list[str], lang: str
) -> str:
    """컬럼 변경 요청을 반영하지 못했을 때 사용자에게 보여줄 안내 문구.

    ContextValidator의 blocking 문구와 같은 형태 — "무엇을 못 했는지 + 현재 값은
    무엇으로 유지되는지 + 실제로 쓸 수 있는 컬럼은 무엇인지"를 모두 밝힌다.
    """
    ko = resolve_lang(lang) == "ko"
    if columns:
        shown = ", ".join(columns[:_MAX_COLUMNS_SHOWN])
        if len(columns) > _MAX_COLUMNS_SHOWN:
            shown += f" … (+{len(columns) - _MAX_COLUMNS_SHOWN})"
        avail = (
            f"업로드한 테이블의 컬럼: {shown}" if ko else f"Columns in your uploaded table: {shown}"
        )
    else:
        avail = (
            "업로드한 테이블의 컬럼 정보를 확인할 수 없습니다."
            if ko
            else "The uploaded table's column list is unavailable."
        )

    if kind == "group":
        current = schema.get("group_column")
        if ko:
            keep = (
                f"그룹 컬럼은 현재 값({current})을 그대로 유지합니다."
                if current
                else "그룹 컬럼은 '미지정' 상태를 그대로 유지합니다."
            )
            return (
                "그룹 컬럼 변경 요청으로 보이지만, 요청에서 실제 테이블 컬럼을 찾지 못해 "
                f"반영하지 못했습니다. {keep} {avail}"
            )
        keep = (
            f"The group column stays as '{current}'."
            if current
            else "The group column stays unspecified."
        )
        return (
            "This looks like a request to change the group column, but no matching column "
            f"was found in your table, so it was not applied. {keep} {avail}"
        )

    existing = _as_str_list(schema.get("key_columns"))
    if ko:
        keep = (
            f"핵심 컬럼은 현재 값({', '.join(existing)})을 그대로 유지합니다."
            if existing
            else "핵심 컬럼은 '미지정' 상태를 그대로 유지합니다."
        )
        return (
            "핵심 컬럼 변경 요청으로 보이지만, 요청에서 실제 테이블 컬럼을 찾지 못해 "
            f"반영하지 못했습니다. {keep} {avail}"
        )
    keep = (
        f"Key columns stay as: {', '.join(existing)}."
        if existing
        else "Key columns stay unspecified."
    )
    return (
        "This looks like a request to change the key columns, but no matching column was "
        f"found in your table, so it was not applied. {keep} {avail}"
    )


def _mentioned_columns(feedback: str, columns: list[str]) -> list[str]:
    """피드백 텍스트에 등장한 실제 컬럼명 목록 (긴 이름 우선, 중복 제거).

    부분 일치 오탐을 줄이려고 컬럼명 양옆이 영문/숫자/밑줄이 아닐 때만 매칭한다
    (예: 컬럼 'age'가 'average'에 걸리지 않게).
    """
    found: list[str] = []
    for col in sorted({c for c in columns if c}, key=len, reverse=True):
        pattern = r"(?<![A-Za-z0-9_])" + re.escape(col) + r"(?![A-Za-z0-9_])"
        if re.search(pattern, feedback, re.IGNORECASE) and col not in found:
            found.append(col)
    return found


_REVISE_PROMPT = """You proposed the following plan for auto-drafting a scientific paper:
=== PREVIOUS PLAN ===
{prev}
=== END PREVIOUS PLAN ===

The researcher requested this SPECIFIC CHANGE: {feedback}

{columns_block}
Your task: produce a NEW plan that incorporates the requested change. The new plan
MUST differ from the previous plan in a way that clearly reflects the change. If you
return text identical or near-identical to the previous plan, you have failed.

Hard constraints (do NOT violate):
- Keep the same compact bullet-list shape as the previous plan.
- Do NOT invent data, columns, group values, sample sizes, or statistics that are
  not already in the previous plan. Only rearrange/adjust what is there plus the
  requested change.
- COLUMN NAMES ARE FIXED: only column names from the list above may appear in the
  plan. If the researcher's request names something that is NOT in that list, do NOT
  silently write it into the plan as if it existed — keep the original setting and add
  one short line stating plainly that the requested name is not a column in the
  uploaded table.
- Keep the line stating the section order (Results → Methods → Introduction → Discussion).
- Total under 14 lines.
- Plain text only — NO markdown headers, NO code fences, and NO "===" separator lines.
- End with EXACTLY this final line: {approval_line}
- Write in {lang_name}.

Now produce the revised plan:"""

# 프롬프트 구분자가 응답에 새어 나온 줄 ("=== NEW PLAN ===", "======" 등)
_SEPARATOR_LINE_RE = re.compile(r"^\s*={2,}.*$")
# 마지막 줄이 비표준 승인 안내인지 판단하는 힌트 토큰
_APPROVAL_HINT_TOKENS = ("승인", "진행", "approve", "proceed", "go ahead")


def _columns_block(columns: list[str]) -> str:
    """LLM revise 프롬프트에 넣을 '실제 존재하는 컬럼' 목록 블록 (지시문은 영어 고정)."""
    if not columns:
        return (
            "The uploaded table's column list is unavailable — do NOT introduce any "
            "column name that is not already written in the previous plan.\n"
        )
    shown = ", ".join(columns[:_MAX_COLUMNS_SHOWN])
    if len(columns) > _MAX_COLUMNS_SHOWN:
        shown += f" … (+{len(columns) - _MAX_COLUMNS_SHOWN} more)"
    return (
        "The ONLY columns that exist in the researcher's uploaded table are:\n"
        f"  {shown}\n"
    )


def _strip_prompt_separators(text: str) -> str:
    """응답에 에코된 프롬프트 구분자 줄("=== NEW PLAN ===" 등)을 제거한다."""
    lines = [ln for ln in (text or "").splitlines() if not _SEPARATOR_LINE_RE.match(ln)]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines).strip()


def _ensure_approval_line(text: str, lang: str) -> str:
    """마지막 줄을 표준 승인 안내 문구로 정규화한다.

    LLM이 "승인하시겠습니까?" / "approve" 처럼 제멋대로 줄인 안내를 내보내면 다른
    두 경로(결정론적 revise, 최초 build_plan_summary)와 문구가 갈려 사용자가 어떤
    표현이 승인인지 헷갈린다. 비표준 승인 줄은 표준 문구로 교체하고, 아예 없으면
    표준 문구를 덧붙인다.
    """
    standard = _approval_prompt_line(lang)
    lines = (text or "").splitlines()
    while lines and not lines[-1].strip():
        lines.pop()

    if lines:
        last = lines[-1].strip()
        if last == standard:
            return "\n".join(lines)
        # 불릿(- …)은 플랜 항목이므로 절대 제거하지 않는다.
        if (
            not last.startswith("-")
            and len(last) <= 200
            and any(tok in last.lower() for tok in _APPROVAL_HINT_TOKENS)
        ):
            lines.pop()

    lines.append(standard)
    return "\n".join(lines)


async def _llm_revise(
    prev_summary: str, feedback: str, lang: str, columns: list[str] | None = None
) -> str:
    """애매한 피드백 → LLM으로 새 플랜 생성 (동일/과소 응답은 marker로 방어)."""
    settings = get_settings()
    client = OllamaClient(model=settings.llm_model_fast, timeout=180)
    marker = (
        f"수정 사항 반영: {feedback}\n\n" if lang == "ko" else f"With change: {feedback}\n\n"
    )
    try:
        prompt = _REVISE_PROMPT.format(
            prev=(prev_summary or "")[:1500],
            feedback=feedback[:500],
            columns_block=_columns_block([str(c) for c in (columns or [])]),
            approval_line=_approval_prompt_line(lang),
            lang_name="Korean" if lang == "ko" else "English",
        )
        response = await client.generate(prompt=prompt, temperature=0.4)
        new_plan = (response or "").strip()
    except Exception as e:
        logger.warning(f"Insight plan revision LLM failed: {e}")
        return marker + (prev_summary or "")
    finally:
        try:
            await client.close()
        except Exception:
            pass

    # 프롬프트 구분자 누출 제거 → 표준 승인 안내로 마지막 줄 정규화
    new_plan = _strip_prompt_separators(new_plan)
    if not new_plan or new_plan == (prev_summary or "").strip() or len(new_plan) < 30:
        return marker + (prev_summary or "")
    return _ensure_approval_line(new_plan, lang)

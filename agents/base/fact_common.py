"""공개 DB 조회·계산 값(사실값) 공통 도구.

- tr(): 사용자에게 보이는 문구를 현재 응답 언어(ko/en)로 고른다. BaseAgent.tr 과 같다.
- 상태값: 판단 로직은 화면 문구가 아니라 이 상태값으로 한다. 문구는 번역되기 때문이다.
- db_fact_table(): 결과 화면에 표로 보일 묶음의 공통 형식.
- prepend_block(): 프롬프트의 이전 결과 요약 앞에 사실값 블록을 붙인다.
- redact_values(): 교정·삭제한 옛 값이 LLM 서술 칸에 남지 않게 지운다.
- mark_measured(): 그 실험실에서 측정해야 나오는 값을 LLM 이 적었으면 표시한다.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from .llm_client import get_response_lang

# 값 하나의 확인 상태 (기계용). 화면에는 status_label() 로 번역해 보인다.
CONFIRMED = "confirmed"      # DB 에서 확인되어 그대로 둠
CORRECTED = "corrected"      # DB 값으로 바꿈
DELETED = "deleted"          # 근거가 없어 지움
UNVERIFIED = "unverified"    # 조회 실패로 판단 못 함 — LLM 값을 두되 확정하지 않음

_STATUS_LABELS = {
    CONFIRMED: ("확인됨", "confirmed"),
    CORRECTED: ("교정됨", "corrected"),
    DELETED: ("삭제됨", "deleted"),
    UNVERIFIED: ("미확인", "unverified"),
}

# 표의 행에서 기계용 키는 '_' 로 시작한다. 화면은 이 키를 보이지 않는다.
STATUS_KEY = "_status"
LLM_VALUE_KEY = "_llm_value"
FINAL_KEY = "_final"


def tr(ko: str, en: str) -> str:
    """현재 응답 언어로 문구를 고른다 (Orchestrator 가 parameters['lang'] 으로 정한다)."""
    return en if get_response_lang() == "en" else ko


def status_label(status: str) -> str:
    ko, en = _STATUS_LABELS.get(status, (status, status))
    return tr(ko, en)


def db_fact_table(title: str, source: str, rows: list[dict], note: str = "") -> dict:
    """결과 화면에 표로 보일 사실값 묶음. rows 의 '_' 키는 화면에 나오지 않는다."""
    return {"title": title, "source": source, "rows": rows, "note": note}


def prepend_block(block: str, previous_text: str) -> str:
    """이전 결과 요약 앞에 사실값 블록을 붙인다. 블록이 비면 요약 그대로."""
    return f"{block}\n\n{previous_text}" if block else previous_text


def unverified_marker() -> str:
    return tr("[확인 안 된 값]", "[unverified value]")


def measured_marker() -> str:
    """그 실험실에서 측정해야 나오는 값이라 이 분석이 산출하지 않았다는 표시."""
    return tr("[측정해야 하는 값 — 이 분석이 산출하지 않았다]",
              "[must be measured — not produced by this analysis]")


# 이미 측정 표시가 붙은 칸을 다시 표시하지 않기 위한 검사.
# molecule_facts 의 판정과 공유하지 않는다 — 그쪽은 칸 전체가 "미확인"·"N/A" 뿐이면
# '표시됨' 으로 본다. 측정 표시는 자기 문구로만 중복을 판정한다.
_MEASURED_MARKED = re.compile(r"측정해야 하는 값|must be measured")


def mark_measured(obj: Any, keys: frozenset[str],
                  patterns: tuple[Any, ...]) -> list[str]:
    """이름이 ``keys`` 인 문자열 칸에 ``patterns`` 가 걸리면 끝에 측정 표시를 붙인다.

    ``obj`` 를 재귀로 돈다 — 대상 칸이 ``parts_selection.promoters[i].strength`` 처럼
    list·dict 안쪽에 있을 수 있기 때문이다. dict 는 제자리 수정.

    ``patterns`` 의 원소는 ``.search(text)`` 만 있으면 된다. 호출자가 제외 조건을
    붙인 객체를 넘길 수 있게 compiled regex 로 좁히지 않는다.

    값은 **지우지 않는다**. 지우면 문장이 깨지고 무엇이 빠졌는지도 안 보인다
    (ADMET ``mark_unsourced`` 와 같은 판단).

    매칭 전에 NFKC 로 정규화한다 — ``μL``(U+03BC)·``µL``(U+00B5)·``uL`` 를 하나로 본다.

    표시를 붙인 칸의 경로 목록을 돌려준다(list 인덱스는 넣지 않으므로 형제 둘이
    걸리면 같은 경로가 두 번 들어간다 — 건수를 세는 용도다). 호출자는 이것을
    ``metadata["measured_fields"]`` 에 남긴다.
    """
    marked: list[str] = []

    def hit(text: str) -> bool:
        norm = unicodedata.normalize("NFKC", text)
        return any(p.search(norm) for p in patterns)

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                sub = f"{path}.{k}" if path else k
                if k in keys and isinstance(v, str) and v.strip():
                    if not _MEASURED_MARKED.search(v) and hit(v):
                        node[k] = f"{v.rstrip()} {measured_marker()}"
                        marked.append(sub)
                else:
                    walk(v, sub)
        elif isinstance(node, list):
            for item in node:
                walk(item, path)

    walk(obj, "")
    return marked


def redact_values(obj: Any, tokens: list[str], replacement: str | None = None) -> Any:
    """문자열 안의 근거 없는 값(tokens)을 지운다. dict·list 는 제자리 수정.

    숫자로 시작·끝나는 값은 더 긴 숫자의 일부를 지우지 않는다
    ("21 bp" 속 "1 bp", "2.7.1.11" 속 "2.7.1.1").
    """
    if not tokens:
        return obj
    rep = replacement if replacement is not None else unverified_marker()
    if isinstance(obj, str):
        for t in tokens:
            lead = r"(?<![\d.])" if t[:1].isdigit() else ""
            trail = r"(?![\d])" if t[-1:].isdigit() else ""
            obj = re.sub(lead + re.escape(t) + trail, rep, obj)
        return obj
    if isinstance(obj, dict):
        for k, v in obj.items():
            obj[k] = redact_values(v, tokens, rep)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = redact_values(v, tokens, rep)
    return obj

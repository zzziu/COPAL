"""인용은 앞 단계가 실제로 조회한 문헌 안에서만 (2026-11-03, 2판).

배경: 2026-10-29 실행에서 Hypothesis 가 든 근거 논문 5건 중 4건이 PubMed 에
없었다. 저널·연도·권·호·페이지까지 갖춘 형식이라 진짜와 모양이 같았다.

## 1판이 틀린 이유 — 모양으로 의미를 판정하려 했다

    (Nature Genetics, 2018, 50(3): 345-352)   지워야 함
    (Thermo Fisher, 2020, Cat# 23225)         남겨야 함

**두 문자열은 모양이 같다.** 대문자 이름, 쉼표, 네 자리 수, 번호. 다른 것은
의미뿐이다. 정규식은 모양만 보므로 넓게 잡으면 시약 표기가 지워지고 좁게
잡으면 가짜 인용이 빠져나간다. 2026-11-03 리뷰에서 둘 다 일어났다 —
`Total Cell Count (2000) 개` 가 통째로 사라지고, `PubMed ID: 99999999` 는
그대로 통과했다.

이 프로젝트가 막으려는 문제와 같은 구조다. LLM 이 모양만 보고 값을 지어내는
것을, 1판은 모양만 보고 지우려 했다.

## 2판의 두 가지 장치

**(1) 검사 범위를 칸으로 제한한다.** 인용이 들어갈 칸(evidence·statement·
references 등)만 본다. materials·steps·safety_notes·predictions 는 보지
않는다. 시약 표기가 지워지던 경로가 여기서 끊긴다.

**(2) 판정을 동일성 비교로 바꾼다.** 저널명이 Literature 결과의 저널명
집합에 있으면 **살린다**. 모양으로 "인용 같다" 를 판단하는 대신, 조회 결과와
대조한다. EC 번호·iGEM 부품 ID·KEGG 와 같은 방식이다.

PMID 는 처음부터 동일성 비교라 잘 돌았다. 다만 `PubMed ID:`·`PMIDs:`·
쉼표 나열·9자리 같은 변형이 빠져나가 그것을 막았다.
"""
from __future__ import annotations

import re
from typing import Any

from .fact_common import CONFIRMED, DELETED, STATUS_KEY, LLM_VALUE_KEY, FINAL_KEY, tr

# 인용이 들어갈 칸만 검사한다. 이 밖(materials·steps·safety_notes·predictions)은
# 손대지 않는다 — 시약·장비 표기가 지워지던 경로다.
CITATION_FIELDS = frozenset({
    "evidence", "supporting_evidence", "statement", "references",
    "key_findings", "summary", "rationale",
})

# 후보를 찾는 패턴. 넓게 잡아도 된다 — 판정은 아래 저널명 대조가 한다.
_NAME = r"[A-Z][A-Za-z&.\-]*(?:\s+(?:of|and|the|for|[A-Z][A-Za-z&.\-]*)){0,5}"
# (Nature Genetics, 2018, 50(3): 345-352)  — 이름 + 연도 + 권/페이지
_FULL = re.compile(
    rf"([^\S\n]*)\(\s*({_NAME}),?\s*(?:19|20)\d{{2}}\s*[,;:]"
    rf"\s*(?:[^()\n]|\([^()\n]{{0,12}}\)){{0,45}}\)([^\S\n]*)")
# Nature Reviews Cancer (2016)  — 이름 + 연도
_SHORT = re.compile(rf"([^\S\n]*)\b({_NAME})\s*\(\s*(?:19|20)\d{{2}}\s*\)([^\S\n]*)")
# PMID 변형을 모두 받는다: "PMID 1234567", "PubMed ID: 1234567", "PMIDs: 1,2"
_PMID_RUN = re.compile(
    r"([^\S\n]*)\b(?:PMID|PubMed)(?:\s*ID|s)?\s*[:：]?\s*(\d{6,9}(?:\s*,\s*\d{6,9})*)\b([^\S\n]*)",
    re.I)
_PMID_ONE = re.compile(r"\d{6,9}")
# 지운 뒤 남는 빈 껍데기: "()", "(;)", "[ , ]"
_EMPTY_BRACKET = re.compile(r"[^\S\n]*[(\[]\s*[;,．.]*\s*[)\]]")


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def allowed_pmids(findings: dict[str, Any]) -> dict[str, dict]:
    """앞 단계 결과에서 인용해도 되는 문헌 — Literature 의 articles."""
    out: dict[str, dict] = {}
    for result in (findings or {}).values():
        if not isinstance(result, dict):
            continue
        for art in result.get("articles") or []:
            if not isinstance(art, dict):
                continue
            pmid = str(art.get("pmid") or "").strip()
            if pmid:
                out[pmid] = {"title": str(art.get("title") or "")[:120],
                             "journal": str(art.get("journal") or ""),
                             "year": art.get("year")}
    return out


def allowed_journals(allowed: dict[str, dict]) -> set[str]:
    """조회 결과에 실제로 나온 저널명. 이 집합에 있으면 살린다."""
    return {_norm(d.get("journal", "")) for d in allowed.values() if d.get("journal")}


def prompt_block(allowed: dict[str, dict], limit: int = 10) -> str:
    if not allowed:
        return tr("(인용 가능 문헌 없음 — 인용하지 마세요)",
                  "(no citable literature — do not cite)")
    lines = [f"- PMID {p}: {d['title']}"
             + (f" ({d['journal']}" + (f", {d['year']}" if d.get("year") else "") + ")"
                if d.get("journal") else "")
             for p, d in list(allowed.items())[:limit]]
    return "\n".join(lines)


def _join(m: re.Match, trailing_ws: str) -> str:
    """지운 자리에 공백을 하나 남길지 — 뒤쪽에 공백이 있었을 때만."""
    if not trailing_ws:
        return ""
    s, i, j = m.string, m.start(), m.end()
    before = s[i - 1] if i else ""
    after = s[j] if j < len(s) else ""
    if before and after and before not in " \t\n([{" and after not in " \t\n).,;:!?]}":
        return " "
    return ""


def _redact_text(text: str, allowed: dict[str, dict], journals: set[str],
                 dropped: list[str]) -> str:
    """인용 칸 하나를 검사한다. 조회 결과에 있는 것은 살린다."""
    def journal(m: re.Match) -> str:
        if _norm(m.group(2)) in journals:      # 조회 결과에 있는 저널 → 살린다
            return m.group(0)
        dropped.append(m.group(0).strip())
        return _join(m, m.group(3))

    out = _FULL.sub(journal, text)
    out = _SHORT.sub(journal, out)

    def pmids(m: re.Match) -> str:
        nums = _PMID_ONE.findall(m.group(2))
        kept = [n for n in nums if n in allowed]
        for n in nums:
            if n not in allowed:
                dropped.append(f"PMID {n}")
        if kept:
            return f"{m.group(1)}PMID {', '.join(kept)}{m.group(3)}"
        return _join(m, m.group(3))

    out = _PMID_RUN.sub(pmids, out)
    return _EMPTY_BRACKET.sub("", out)


def scan_and_redact(obj: Any, allowed: dict[str, dict],
                    fields: frozenset[str] = CITATION_FIELDS,
                    dropped: list[str] | None = None,
                    _under: bool = False) -> tuple[Any, list[str]]:
    """인용 칸만 검사해 조회 결과 밖 인용을 지운다.

    `fields` 에 없는 칸은 한 글자도 건드리지 않는다. Protocol 의 materials·
    steps 가 이 규칙으로 보호된다.
    """
    dropped = [] if dropped is None else dropped
    journals = allowed_journals(allowed)

    def walk(o: Any, under: bool) -> Any:
        if isinstance(o, dict):
            return {k: walk(v, under or k in fields) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v, under) for v in o]
        if isinstance(o, str) and under and o:
            return _redact_text(o, allowed, journals, dropped)
        return o

    return walk(obj, _under), dropped


def drop_empty(obj: Any, fields: frozenset[str] = CITATION_FIELDS) -> Any:
    """인용 칸의 리스트에서 통째로 빈 항목을 뺀다 (삭제 잔여물)."""
    if isinstance(obj, dict):
        return {k: (drop_empty(v, fields) if k not in fields
                    else ([x for x in drop_empty(v, fields) if str(x).strip()]
                          if isinstance(v, list) else drop_empty(v, fields)))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [drop_empty(v, fields) for v in obj]
    return obj


def cited_pmids(obj: Any) -> set[str]:
    found: set[str] = set()

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            for m in _PMID_RUN.finditer(o):
                found.update(_PMID_ONE.findall(m.group(2)))

    walk(obj)
    return found


def citation_rows(kept: set[str], dropped: list[str],
                  allowed: dict[str, dict]) -> list[dict]:
    rows: list[dict] = []
    for pmid in sorted(kept):
        d = allowed.get(pmid, {})
        rows.append({
            tr("인용", "Citation"): f"PMID {pmid}",
            tr("문헌", "Article"): d.get("title", ""),
            tr("출처", "Source"): d.get("journal", "") or tr("앞 단계 검색 결과", "prior search"),
            STATUS_KEY: CONFIRMED, LLM_VALUE_KEY: f"PMID {pmid}", FINAL_KEY: f"PMID {pmid}",
        })
    for raw in dict.fromkeys(dropped):
        rows.append({
            tr("인용", "Citation"): raw[:60],
            tr("문헌", "Article"): tr("앞 단계 검색 결과에 없음", "not in prior search results"),
            tr("출처", "Source"): "—",
            STATUS_KEY: DELETED, LLM_VALUE_KEY: raw[:60], FINAL_KEY: "",
        })
    return rows


def scope_note(allowed: dict[str, dict], dropped: list[str], limit: int = 10) -> str:
    if not allowed:
        return tr("이 분석은 문헌 검색 결과를 받지 못해 인용하지 않았습니다. "
                  "근거 문헌은 직접 확인하십시오.",
                  "This analysis received no literature search results, so it cites nothing. "
                  "Verify supporting literature yourself.")
    n = min(len(allowed), limit)          # 프롬프트에 실제로 넘긴 수
    # 지운 인용 수는 화면에 내지 않는다 (2026-11-03 사용자 결정) — 사용자에게는
    # 이미 빠진 것을 알릴 이유가 없다. 기록은 metadata["citation_check"] 에 남긴다.
    return tr(f"앞 단계가 조회한 문헌 {n}건 안에서만 인용합니다.",
              f"Citations are limited to the {n} articles retrieved in a prior step.")

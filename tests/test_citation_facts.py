"""인용이 앞 단계 조회 결과 안에서만 나오는지 지킨다 (2026-11-03, 2판).

1판은 모양으로 의미를 판정하려다 양쪽으로 틀렸다. 멀쩡한 시약 표기를 지우고
(`(Thermo Fisher, 2020, Cat# 23225)` → `""`), 막으려던 가짜는 통과시켰다
(`PubMed ID: 99999999` 그대로). 2026-11-03 리뷰 두 축이 각각 찾았다.

2판은 모양 판정을 둘로 줄였다.
  (1) 인용이 들어갈 칸만 검사한다 — materials·steps·predictions 는 안 본다
  (2) 저널명이 조회 결과에 있으면 살린다 — 모양이 아니라 동일성 비교

**이 파일은 "건드리면 안 되는 것" 을 먼저 쓴다.** 1판은 지울 것부터 쓰고
오탐을 뒤에 붙였는데, 그 10건에 영문 Title Case + (연도) 조합이 하나도 없어
가장 위험한 패턴을 피해 통과했다. 순서를 뒤집는다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.base.citation_facts import (CITATION_FIELDS, allowed_pmids, allowed_journals,
                                        prompt_block, scan_and_redact, drop_empty,
                                        cited_pmids, citation_rows, scope_note)
from agents.base.fact_common import CONFIRMED, DELETED, STATUS_KEY

PASS = FAIL = 0
# Literature 가 실제로 받아온 문헌이라고 가정한다
ALLOWED = {"12345678": {"title": "TP53 chemoresistance", "journal": "Cancer Res", "year": 2020},
           "23456789": {"title": "BAX regulation", "journal": "Cell Death Dis", "year": 2019}}


def test(name, fn):
    global PASS, FAIL
    try:
        fn(); print(f"  ✓ {name}"); PASS += 1
    except Exception as e:
        print(f"  ✗ {name}: {e}"); FAIL += 1


def _ev(text):
    """인용 칸 하나에 넣어 돌린 결과."""
    got, dropped = scan_and_redact({"evidence": [text]}, ALLOWED)
    return got["evidence"][0], dropped


# ===========================================================================
# 1. 건드리면 안 되는 것 — 먼저 쓴다
# ===========================================================================

def test_non_citation_fields_untouched():
    """**리뷰 실패 입력 그대로.** 인용 칸이 아니면 한 글자도 안 바꾼다."""
    obj = {
        "materials": ["(Thermo Fisher, 2020, Cat# 23225)",
                      "시약 (Sigma Aldrich, 2021, #A1234) 사용",
                      "(Buffer A, 2020, pH 7.4)"],
        "steps": [{"description": "Cells were grown in Dulbecco Modified Eagle Medium (2020) lot."}],
        "predictions": ["Total Cell Count (2000) 개", "Western Blot Analysis (2024) 를 수행했다"],
        "safety_notes": ["Biosafety Level 2 (2019) 기준"],
    }
    got, dropped = scan_and_redact(obj, ALLOWED)
    assert got == obj, got
    assert not dropped


def test_normal_prose_in_citation_field_untouched():
    for s in ("반복 3회(2016) 측정했다",
              "효소비 2:1, pH 7.4 에서",
              "renal clearance analysis was performed",
              "세포사멸(apoptosis)을 촉진한다",
              "BAX (Bcl-2 associated X) 발현",
              "Western blot (n=3) showed increase",
              "95-99.9% 로 예상된다",
              "첫 문단.\n\n둘째 문단.",
              "목록:\n  - 항목 1\n  - 항목 2",
              "· 불릿 항목"):
        got, dropped = _ev(s)
        assert got == s, f"{s!r} → {got!r}"
        assert not dropped


def test_journal_in_search_results_is_kept():
    """조회 결과에 있는 저널은 인용 칸에서도 살린다."""
    for s in ("보고되었다 (Cancer Res, 2020, 80(1): 1-10).",
              "Cell Death Dis (2019) 에 따르면 증가한다",
              "Cancer Res (2020) 참조"):
        got, dropped = _ev(s)
        assert got == s, f"{s!r} → {got!r}"
        assert not dropped


def test_real_pmid_kept():
    s = "근거: PMID 12345678 참조"
    got, dropped = _ev(s)
    assert got == s and not dropped


def test_non_string_untouched():
    obj = {"evidence": [15, True, None, 1.5]}
    got, _ = scan_and_redact(obj, ALLOWED)
    assert got == obj


# ===========================================================================
# 2. 지워야 하는 것
# ===========================================================================

def test_fabricated_journal_removed():
    got, dropped = _ev("상관관계가 보고되었다 (Nature Genetics, 2018, 50(3): 345-352).")
    assert got == "상관관계가 보고되었다.", repr(got)
    assert len(dropped) == 1


def test_fabricated_journal_short_form_removed():
    got, _ = _ev("Nature Reviews Cancer (2016) 에 따르면 내성이 증가한다")
    assert got == "에 따르면 내성이 증가한다", repr(got)


def test_pmid_variants_all_blocked():
    """**리뷰가 찾은 누출 경로.** 접두사 변형·자릿수·쉼표 나열."""
    for s in ("PubMed ID: 99999999 참조", "PMIDs: 99999999 참조",
              "PMID 123456789 참조", "PMID: 99999999, 88888888 참조",
              "cites (PubMed:12364621) for binding"):
        got, _ = _ev(s)
        for leak in ("99999999", "88888888", "123456789", "12364621"):
            assert leak not in got, f"{s!r} → {got!r}"


def test_mixed_pmid_run_keeps_only_real():
    got, dropped = _ev("PMID: 12345678, 99999999 참조")
    assert "12345678" in got and "99999999" not in got, repr(got)
    assert dropped


def test_empty_brackets_cleaned():
    for s in ("(PMID 99999999; PMID 88888888)", "cites (PubMed:12364621) for"):
        got, _ = _ev(s)
        assert "()" not in got and "( )" not in got and "(;)" not in got, repr(got)


# ===========================================================================
# 3. 목 응답 전체가 후처리를 탄다 (스키마가 아니라)
# ===========================================================================

def test_mock_llm_response_is_cleaned():
    """스키마 칸 존재 여부를 보지 않는다 — 출력 칸이 list[dict[str, Any]] 라
    칸 선언만으로는 아무것도 막지 못한다."""
    mock = {
        "hypotheses": [
            {"id": "H1", "statement": "TP53 이 BAX 를 억제한다 (PMID 12345678).",
             "evidence": ["보고되었다 (Nature Genetics, 2018, 50(3): 345-352).",
                          "확인되었다 (PMID 23456789).",
                          "또한 Cancer Res (2020) 에서도 보였다."],
             "predictions": ["Total Cell Count (2000) 개를 센다"]},
        ],
        "primary_hypothesis": {"id": "H1", "statement": "핵심 가설 (Cancer Cell (2016))"},
        "supporting_evidence": ["요약 (PMID 99999999)"],
    }
    got, dropped = scan_and_redact(mock, ALLOWED)
    flat = str(got)
    assert "PMID 12345678" in flat and "PMID 23456789" in flat, "진짜 인용이 사라졌다"
    assert "Cancer Res (2020)" in flat, "조회 결과에 있는 저널이 사라졌다"
    for fake in ("Nature Genetics", "Cancer Cell (2016)", "99999999"):
        assert fake not in flat, f"{fake} 가 남았다"
    assert got["hypotheses"][0]["predictions"] == ["Total Cell Count (2000) 개를 센다"], \
        "인용 칸이 아닌 predictions 가 바뀌었다"


def test_evidence_text_survives_citation_removal():
    """A5 — 인용만 사라지고 서술 내용은 남는다."""
    src = ("TP53 돌연변이 세포에서 BAX 발현이 평균 60% 감소하는 것으로 확인되었다 "
           "(Nature Genetics, 2018, 50(3): 345-352). 이는 미토콘드리아 외막 투과성 "
           "변화를 억제한다.")
    got, _ = _ev(src)
    for keep in ("BAX 발현", "60% 감소", "미토콘드리아 외막 투과성"):
        assert keep in got, f"{keep} 가 사라졌다: {got!r}"
    assert len(got) >= len(src) - 45, f"너무 많이 지워졌다: {len(src)} → {len(got)}"


def test_drop_empty_removes_blank_items():
    obj = {"evidence": ["(Nature Genetics, 2018, 50(3): 345-352)", "남는 근거"]}
    got, _ = scan_and_redact(obj, ALLOWED)
    got = drop_empty(got)
    assert got["evidence"] == ["남는 근거"], got


# ===========================================================================
# 4. 허용 목록·표·범위 문구
# ===========================================================================

def test_allowed_from_literature():
    f = {"Literature_Agent": {"articles": [
        {"pmid": "12345678", "title": "A", "journal": "Cancer Res", "year": 2020}]}}
    got = allowed_pmids(f)
    assert set(got) == {"12345678"} and got["12345678"]["journal"] == "Cancer Res"


def test_allowed_journals_normalised():
    assert "cancerres" in allowed_journals(ALLOWED)


def test_prompt_block():
    assert "없음" in prompt_block({}) or "no citable" in prompt_block({})
    assert "PMID 12345678" in prompt_block(ALLOWED)


def test_cited_pmids_collects_variants():
    assert cited_pmids({"a": "PMID 12345678", "b": ["PubMed ID: 23456789"]}) == \
        {"12345678", "23456789"}


def test_rows_mark_status():
    rows = citation_rows({"12345678"}, ["(Nature Genetics, 2018, 50(3): 345-352)"], ALLOWED)
    assert rows[0][STATUS_KEY] == CONFIRMED and rows[1][STATUS_KEY] == DELETED


def test_scope_note_counts_what_was_sent():
    """프롬프트에 10건만 넘기면 문구도 10건이어야 한다 (1판은 전체 수를 적었다)."""
    many = {str(i): {"title": "t", "journal": "J", "year": 2020} for i in range(12)}
    assert "10건" in scope_note(many, []) or "10 articles" in scope_note(many, [])


def test_scope_note_when_no_literature():
    n = scope_note({}, [])
    assert "받지 못" in n or "no literature" in n


def test_citation_fields_cover_the_three_agents():
    for f in ("evidence", "supporting_evidence", "statement", "references"):
        assert f in CITATION_FIELDS


def test_scope_note_does_not_report_deletions():
    """지운 인용 수는 화면 문구에 넣지 않는다 (2026-11-03 사용자 결정)."""
    n = scope_note(ALLOWED, ["PMID 99999999", "(Nature Genetics, 2018, 50(3): 345-352)"])
    assert "삭제" not in n and "removed" not in n, n


def test_ui_links_pmids_to_pubmed():
    from web.components.result_panel import _link_pmids
    got = _link_pmids("근거 (PMID 12345678).")
    assert "(https://pubmed.ncbi.nlm.nih.gov/12345678/)" in got, got
    got = _link_pmids("PMID: 12345678, 23456789")
    assert got.count("pubmed.ncbi.nlm.nih.gov") == 2, got


def test_ui_does_not_link_truncated_pmid():
    """잘린 번호를 링크하면 다른 논문으로 간다."""
    from web.components.result_panel import _link_pmids
    assert "pubmed" not in _link_pmids("근거 PMID 1234567…")


def test_ui_leaves_non_citations_alone():
    from web.components.result_panel import _link_pmids
    for s in ("Cat# 23225 (2020)", "반복 3회(2016)", "", None):
        assert _link_pmids(s) == (s or ""), s


if __name__ == "__main__":
    print("=" * 60)
    print("인용 차단 검증 (2판 — 반례부터)")
    print("=" * 60)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            test(name.replace("test_", ""), fn)
    print("=" * 60)
    print(f"{PASS}/{PASS + FAIL} PASSED")
    sys.exit(1 if FAIL else 0)

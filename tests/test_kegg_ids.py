"""KEGG 경로 ID 가 출력에 나가지 않는지 지킨다 (2026-11-03).

배경: 참조 데이터(metabolic_pathways.json)에는 15개 경로의 진짜 ID 가 있지만
KEGG 사람 경로는 372개다. 참조 밖을 물으면 LLM 이 기억에서 꺼냈고, 실측에서
6개 중 2개가 존재하지 않는 번호였다(hsa00274·hsa00481). 실재하는 번호가
엉뚱한 경로에 붙기도 했다 — "retinol metabolism" 질문에 hsa00400
(= Phenylalanine, tyrosine and tryptophan biosynthesis).

경로명은 산문이라 전문가가 틀린 것을 알아보지만 ID 는 DB 키라서 조회 결과처럼
보인다. 확인할 수단이 없으므로 ID 는 전부 지우고 경로명만 남긴다.

오탐 테스트를 함께 둔다. 정규식에 단어 경계가 빠져 영어 답변에서 안전장치가
통째로 무력화된 적이 있다(`\\bN/?A\\b` 사건, 2026-11-02 리뷰).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.domain.aging.metabolism_agent import strip_kegg_ids

PASS = FAIL = 0


def test(name, fn):
    global PASS, FAIL
    try:
        fn()
        print(f"  ✓ {name}")
        PASS += 1
    except Exception as e:
        print(f"  ✗ {name}: {e}")
        FAIL += 1


# --- 지워야 하는 것 ---------------------------------------------------------

def test_bare_id_removed():
    assert strip_kegg_ids("주요 경로는 hsa00230 입니다") == "주요 경로는 입니다"


def test_parenthesised_id_removed_with_brackets():
    assert strip_kegg_ids("퓨린 대사 (hsa00230)") == "퓨린 대사"
    assert strip_kegg_ids("Purine metabolism [hsa00230]") == "Purine metabolism"


def test_multiple_ids_in_one_bracket():
    """괄호 안 ID 가 둘 이상이면 '(, )' 껍데기가 남았다 (2026-11-03 리뷰)."""
    assert strip_kegg_ids("(map00010, hsa00020)") == ""
    assert strip_kegg_ids("경로 (hsa00010; hsa00020) 참고") == "경로 참고"


def test_leftover_punctuation_cleaned():
    assert strip_kegg_ids("KEGG: hsa00010.") == "KEGG."
    assert strip_kegg_ids("ko04150 / mTOR") == "mTOR"


# --- 건드리지 않아야 하는 것 (가장 중요) -----------------------------------

def test_string_without_id_is_untouched():
    """ID 가 없으면 한 글자도 바꾸지 않는다.

    처음 판은 공백 정리를 무조건 돌려 ID 와 무관한 서술의 문단 구분까지 뭉갰다.
    """
    for s in ("해당과정은 중요하다.\n\n두 번째 문단이다.\n세 번째 줄.",
              "  앞뒤 공백이 있는 문장  ",
              "두  칸  띄어쓴  문장",
              "- 목록 1\n- 목록 2"):
        assert strip_kegg_ids(s) == s, repr(s)


def test_paragraph_breaks_survive_when_id_removed():
    """ID 를 지우더라도 문단 구분(\\n\\n)은 남아야 한다."""
    s = "해당과정 (hsa00010)은 중요하다.\n\n두 번째 문단이다."
    assert strip_kegg_ids(s) == "해당과정은 중요하다.\n\n두 번째 문단이다."


def test_only_the_removal_site_is_touched():
    """ID 가 있는 문자열에서도 **지운 자리 밖은 한 글자도 바뀌지 않는다.**

    두 번째 판은 ID 가 하나라도 있으면 문자열 전체를 훑어, 목록 들여쓰기와
    맨 앞 불릿과 원래 있던 빈 괄호와 "3 : 1" 의 간격까지 건드렸다
    (2026-11-03 2차 리뷰). 아래는 그때 나온 실패 입력 그대로다.
    """
    cases = [
        ("주요 경로:\n  - 해당과정 hsa00010\n  - TCA 회로",
         "주요 경로:\n  - 해당과정\n  - TCA 회로"),          # 들여쓰기 2칸 유지
        ("· 해당과정 hsa00010 이 중요", "· 해당과정 이 중요"),   # 맨 앞 불릿 유지
        ("표: A(1) B() C hsa00010", "표: A(1) B() C"),      # 원래 있던 빈 괄호 유지
        ("비율 3 : 1 과 hsa00010", "비율 3 : 1 과"),          # 콜론 앞뒤 간격 유지
        ("해당과정 hsa00010\n다음 줄", "해당과정\n다음 줄"),      # 줄 끝에 공백을 남기지 않음
    ]
    for src, want in cases:
        assert strip_kegg_ids(src) == want, f"{src!r} → {strip_kegg_ids(src)!r}"


def test_korean_particle_attaches_back():
    """괄호 앞 공백은 괄호를 떼어 놓으려던 것이라 함께 사라진다.

    "해당과정 (hsa00010)은" 은 "해당과정은" 이지 "해당과정 은" 이 아니다.
    공백을 양옆 글자로만 판단하면 이 구분이 안 된다 — 뒤쪽에 공백이
    있었는지를 봐야 한다.
    """
    assert strip_kegg_ids("해당과정 (hsa00010)은 중요하다.") == "해당과정은 중요하다."
    assert strip_kegg_ids("해당과정(hsa00010)은 중요하다.") == "해당과정은 중요하다."
    # 뒤쪽에 공백이 있으면 하나 남긴다
    assert strip_kegg_ids("(참조(hsa00010) 포함)") == "(참조 포함)"


def test_nearby_punctuation_not_eaten():
    """ID 와 무관한 콜론·슬래시·괄호는 먹지 않는다."""
    assert strip_kegg_ids("효소비 2:1, 경로 hsa00010.") == "효소비 2:1, 경로."
    assert strip_kegg_ids("AMPK/mTOR hsa00010 축") == "AMPK/mTOR 축"
    assert strip_kegg_ids("(참조(hsa00010) 포함)") == "(참조 포함)"


def test_fabricated_id_removed():
    """실측에서 나온 존재하지 않는 번호."""
    for bad in ("hsa00274", "hsa00481"):
        assert bad not in strip_kegg_ids(f"글루타티온 대사 ({bad})")


def test_reference_ids_also_removed():
    """참조 15개의 진짜 ID 도 지운다 — 예외를 두지 않는다."""
    assert "hsa00010" not in strip_kegg_ids("해당과정 (hsa00010)")


def test_other_prefixes_removed():
    for s in ("map00010", "ko00020", "mmu00190", "path:hsa00071"):
        assert not any(c.isdigit() for c in strip_kegg_ids(f"경로 {s} 참고"))


def test_nested_structure():
    data = {
        "pathway_analysis": {"primary_pathway": "퓨린 대사 (hsa00230)",
                             "connected_pathways": ["해당과정 (hsa00010)"]},
        "key_enzymes": [{"ec_number": "2.7.1.1", "reaction": "map00010 참조"}],
    }
    out = strip_kegg_ids(data)
    assert out["pathway_analysis"]["primary_pathway"] == "퓨린 대사"
    assert out["pathway_analysis"]["connected_pathways"] == ["해당과정"]
    assert out["key_enzymes"][0]["ec_number"] == "2.7.1.1", "EC 번호는 건드리지 않는다"


# --- 지우면 안 되는 것 (오탐 방지) -----------------------------------------

def test_ec_numbers_survive():
    for ec in ("2.7.1.1", "1.1.1.27", "EC 2.7.1.-"):
        assert ec in strip_kegg_ids(f"효소 EC {ec} 입니다")


def test_plain_numbers_survive():
    assert "37" in strip_kegg_ids("배양 온도 37도")
    assert "00010" in strip_kegg_ids("샘플 번호 00010")


def test_english_words_survive():
    """ko/map 접두사가 영어 단어 안에서 매치되면 안 된다."""
    for s in ("roadmap analysis", "knockout study", "mapping strategy",
              "renal clearance", "nanomolar range"):
        assert strip_kegg_ids(s) == s, s


def test_gene_names_survive():
    for g in ("HK1", "PFKM", "SIRT1", "NAD+", "TP53"):
        assert g in strip_kegg_ids(f"{g} 유전자")


def test_uniprot_accession_survives():
    assert "P04637" in strip_kegg_ids("UniProt P04637 참조")


def test_non_string_untouched():
    assert strip_kegg_ids({"n": 15, "ok": True, "x": None}) == {"n": 15, "ok": True, "x": None}


# --- 스키마·프롬프트에서 칸이 사라졌다 --------------------------------------

def test_kegg_id_field_gone():
    body = (Path(__file__).resolve().parents[1]
            / "agents/domain/aging/metabolism_agent.py").read_text(encoding="utf-8")
    assert '"kegg_id"' not in body, "출력 칸이 되살아났다"
    assert "p.get('kegg_id'" in body, "참조 데이터를 프롬프트에 넣는 쪽은 남아 있어야 한다"


if __name__ == "__main__":
    print("=" * 60)
    print("KEGG 경로 ID 제거 검증")
    print("=" * 60)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            test(name.replace("test_", ""), fn)
    print("=" * 60)
    print(f"{PASS}/{PASS + FAIL} PASSED")
    sys.exit(1 if FAIL else 0)

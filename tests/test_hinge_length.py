"""hinge 길이를 아미노산 수로 내지 않는다 (2026-11-03).

출력 양식에 `"length_aa": 45` 가 예시값으로 박혀 있었다. 프롬프트의 참조
블록(`_format_reference_data`)은 hinge 이름·특징만 넣고 길이는 넣지 않으므로,
LLM 이 본 숫자는 그 예시값 하나뿐이었다 — 점수 사다리가 예시값 0.95 를
베끼던 것과 같은 구조다.

CAR 분야의 "CD8α hinge 45 aa" 는 UniProt 의 어느 주석 구간이 아니라
구조물을 만들 때 잘라 쓰는 범위를 가리킨다(UniProt P01732 에는 hinge 주석
자체가 없다). 논문마다 다르므로 숫자를 지우고 도메인 이름만 남긴다 —
KEGG 경로 번호를 빼고 경로명만 남긴 것과 같은 판단이다.

**이 파일은 "지우면 안 되는 것" 을 먼저 쓴다.** `length_aa` 는
protein_facts 가 UniProt 서열에서 센 실제 길이의 이름이기도 하다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.domain.immunology.car_design_agent import (CAR_DESIGN_PROMPT, CARDesignOutput,
                                                       drop_hinge_lengths)

PASS = FAIL = 0


def test(name, fn):
    global PASS, FAIL
    try:
        fn(); print(f"  ✓ {name}"); PASS += 1
    except Exception as e:
        print(f"  ✗ {name}: {e}"); FAIL += 1


# ===========================================================================
# 1. 지우면 안 되는 것
# ===========================================================================

def test_domain_name_kept():
    """이름이 길이를 함축한다 — 이름까지 지우면 설계가 사라진다."""
    got = drop_hinge_lengths([{"hinge": {"domain": "CD8α hinge", "rationale": "근거"}}])
    assert got == [{"hinge": {"domain": "CD8α hinge", "rationale": "근거"}}], got


def test_other_fields_untouched():
    arch = [{"rank": 1, "name": "2nd-gen anti-CD19 4-1BB CAR",
             "scfv": {"clone": "FMC63", "humanized": True},
             "costimulatory": {"domain": "4-1BB", "generation": "2nd"},
             "signaling": "CD3ζ", "advantages": ["a"], "limitations": ["b"]}]
    assert drop_hinge_lengths(arch) == arch


def test_protein_facts_length_is_a_different_value():
    """같은 이름의 진짜 값 — UniProt 서열에서 센 길이는 지우면 안 된다.

    그래서 호출자가 car_architecture 안에서만 부른다. 이 테스트는 그 약속을
    호출 지점에서 지키는지 본다 (DBTL throughput 과 같은 함정).
    """
    import inspect
    from agents.domain.immunology import car_design_agent as m
    src = inspect.getsource(m.CARDesignAgent.run)
    assert 'drop_hinge_lengths(\n                result_data.get("car_architecture"' in src \
        or 'drop_hinge_lengths(result_data.get("car_architecture"' in src, \
        "car_architecture 밖에도 적용하면 protein_facts 의 length_aa 가 지워진다"


# ===========================================================================
# 2. 지워야 하는 것
# ===========================================================================

def test_length_aa_removed():
    got = drop_hinge_lengths([{"hinge": {"domain": "CD8α hinge", "length_aa": 45}}])
    assert got == [{"hinge": {"domain": "CD8α hinge"}}], got


def test_variant_spellings_removed():
    for key in ("length_aa", "length_AA", "hinge_length_aa"):
        got = drop_hinge_lengths([{"hinge": {"domain": "CD28 hinge", key: 39}}])
        assert got == [{"hinge": {"domain": "CD28 hinge"}}], (key, got)


def test_nested_depth_removed():
    """LLM 이 어디에 넣든 car_architecture 안이면 지운다."""
    got = drop_hinge_lengths({"a": [{"b": {"c": [{"length_aa": 229}]}}]})
    assert got == {"a": [{"b": {"c": [{}]}}]}, got


def test_non_dict_input_safe():
    for v in ([], {}, None, "text", 12):
        drop_hinge_lengths(v)


# ===========================================================================
# 3. 프롬프트·scope_note
# ===========================================================================

def test_prompt_has_no_example_length():
    """예시값이 남아 있으면 LLM 이 그것을 베낀다 (0.95 사다리와 같은 구조)."""
    assert '"length_aa"' not in CAR_DESIGN_PROMPT
    assert "45," not in CAR_DESIGN_PROMPT


def test_prompt_asks_for_domain_name():
    assert "아미노산 수로 적지 마세요" in CAR_DESIGN_PROMPT
    assert "spacer_length" in CAR_DESIGN_PROMPT


def test_scope_note_says_why():
    note = CARDesignOutput().scope_note
    assert "hinge" in note and "아미노산" in note, note


# ===========================================================================
# 4. 결합 친화도(Kd) — 2026-11-04 추가
#
# 기준선 실측 6회 중 2회에서 "Kd ~ 10 nM", "Kd ~ 1 nM" 을 지어냈다.
# 같은 scFv 라도 측정 형식(scFv/IgG, SPR/BLI)에 따라 값이 달라져
# 조회할 정답이 없다 — hinge 길이와 같은 유형이라 같은 재귀로 지운다.
# ===========================================================================

def test_binding_affinity_dropped():
    got = drop_hinge_lengths([{"scfv": {"clone": "FMC63", "binding_affinity": "Kd ~ 1 nM",
                                        "target": "CD19"}}])
    assert got == [{"scfv": {"clone": "FMC63", "target": "CD19"}}], got


def test_binding_affinity_dropped_when_nested():
    """중첩 안쪽에 있어도 지운다 — 실제 출력 경로가 car_architecture[].scfv 다."""
    got = drop_hinge_lengths({"car_architecture": [
        {"rank": 1, "scfv": {"clone": "FMC63", "binding_affinity": "Kd ~ 10 nM"}},
        {"rank": 2, "scfv": {"clone": "SJ25C1", "binding_affinity": "high"}},
    ]})
    for arch in got["car_architecture"]:
        assert "binding_affinity" not in arch["scfv"], got
    assert got["car_architecture"][0]["scfv"]["clone"] == "FMC63", got


def test_prompt_has_no_kd_example():
    """출력 양식에 Kd 칸이 남아 있으면 LLM 이 그 자리를 채운다."""
    assert '"binding_affinity"' not in CAR_DESIGN_PROMPT, "출력 양식에 Kd 칸이 남아 있다"


def test_reference_block_does_not_leak_kd():
    """car_components.json 에 binding_affinity_kd_nm 과 notes 의 "Kd ~50nM" 이 있다.

    지금은 notes[:120] 자르기 덕에 프롬프트에 들어가지 않는다. 자르는 길이를
    누가 늘리면 출처 없는 Kd 가 조용히 LLM 에 흘러든다 — 그것을 여기서 막는다.
    """
    from agents.domain.immunology.car_design_agent import (CARDesignAgent,
                                                           _load_car_components)
    text = CARDesignAgent._format_reference_data(CARDesignAgent, _load_car_components())
    assert "Kd" not in text, f"참조 블록에 Kd 가 샜다: {text[text.find('Kd') - 80:][:160]}"


def test_scope_note_says_why_kd_omitted():
    note = CARDesignOutput().scope_note
    assert "Kd" in note or "친화도" in note, note


if __name__ == "__main__":
    print("=" * 60)
    print("hinge 길이 · 결합 친화도 검증 (반례부터)")
    print("=" * 60)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            test(name.replace("test_", ""), fn)
    print("=" * 60)
    print(f"{PASS}/{PASS + FAIL} PASSED")
    sys.exit(1 if FAIL else 0)

"""측정해야 나오는 값에만 표시를 붙인다 (2026-11-04).

LOD·분석적 민감도는 그 검사법의 시약·장비·검체로 측정해야 생긴다. 어떤 공개 DB 에도
정답이 없으므로 조회해 채울 수 없고, 프롬프트로 막고 그래도 쓰면 표시한다.

**이 파일은 "표시하면 안 되는 것" 을 먼저 쓴다.** 과잉 표시가 더 나쁘기 때문이다 —
설계 목표("민감도 98% 이상을 목표로")와 검체 수는 연구자가 정하는 값이고, 프롬프트가
애초에 그것을 요구한다. Flow 의 viability_threshold_percent 를 남긴 판단과 같은 규칙이다.

실제 기준선 출력(.omc/research/measured-baseline-2026-11-04/before)에서 가져온 문장을
쓴다. 지어낸 예문으로는 오탐을 못 잡는다.
"""
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.base.fact_common import mark_measured, measured_marker
from agents.domain.infectious.diagnostics_agent import (MEASURED_KEYS, MEASURED_PATTERNS,
                                                        DIAGNOSTICS_PROMPT, DiagnosticsOutput,
                                                        measured_params_table)

PASS = FAIL = 0
MARK = "측정해야 하는 값"


def test(name, fn):
    global PASS, FAIL
    try:
        fn(); print(f"  ✓ {name}"); PASS += 1
    except Exception as e:
        print(f"  ✗ {name}: {e}"); FAIL += 1


def marked(text: str, key: str = "sensitivity_analysis") -> bool:
    """한 문장을 넣어 표시가 붙는지 본다."""
    obj = {key: text}
    hits = mark_measured(obj, MEASURED_KEYS, MEASURED_PATTERNS)
    got = MARK in obj[key] or "must be measured" in obj[key]
    assert got == bool(hits), f"반환값과 실제 표시가 어긋남: {hits} vs {obj[key]}"
    return got


# ===========================================================================
# 1. 표시하면 안 되는 것 (과잉 표시 방지) — 실제 출력 문장
# ===========================================================================

def test_target_performance_not_marked():
    """설계 목표다. 프롬프트가 '성능 목표' 를 요구하므로 지우면 안 된다."""
    assert not marked("민감도 목표는 98% 이상, 특이도는 99% 이상으로 설정하고, "
                      "다기관 검증을 통해 결과의 재현성을 확보해야 합니다.",
                      "clinical_validation")


def test_target_with_inequality_not_marked():
    """'목표 성능 (민감도 ≥ 95%)' — 부등호가 목표임을 드러낸다."""
    assert not marked("민감도와 특이도는 카파 통계량을 사용하여 평가하며, 95% 신뢰 구간 "
                      "내에서 목표 성능 (민감도 ≥ 95%, 특이도 ≥ 98%)을 달성해야 합니다.",
                      "clinical_validation")


def test_confidence_interval_not_marked():
    """'95% 신뢰구간' 의 95% 는 성능 수치가 아니다."""
    assert not marked("민감도와 특이도는 95% 신뢰구간 내에서 설정하고, 다기관 검증을 "
                      "통해 결과의 재현성을 확보해야 합니다.", "clinical_validation")


def test_sample_size_not_marked():
    """검체 수는 연구자가 정하는 값이다."""
    assert not marked("최소 300명의 확진 환자와 300명의 대조군을 대상으로 합니다.",
                      "clinical_validation")


def test_ct_dynamic_range_not_marked():
    """LOD 언급 없는 Ct 범위는 동적 범위 서술로 정상이다."""
    assert not marked("동적 범위는 Ct 값이 17-38 사이일 때 선형성을 유지하도록 설계합니다.")


def test_cross_reactivity_not_marked():
    """같은 칸의 정상 서술이 사라지면 안 된다 — 칸을 지우지 않는 이유."""
    assert not marked("교차 반응성은 다른 호흡기 바이러스와의 차별성을 확보하기 위해 "
                      "주의 깊게 평가해야 합니다.")


def test_english_false_positive_words():
    """'renal'·'analysis' 속 글자에 걸리던 사건(2026-11-02)을 되풀이하지 않는다."""
    assert not marked("Interference from renal clearance and haemolysis is assessed "
                      "during analysis of the specimen panel.")


def test_method_without_numbers_not_marked():
    """수치 없는 측정 방법 서술 — 프롬프트가 바라는 모양이다."""
    assert not marked("LOD 는 표준물질 희석계열을 농도별 20회 반복해 95% 이상 검출되는 "
                      "최저 농도로 결정합니다.")


def test_lod_not_as_ct_statement_not_marked():
    """프롬프트의 정의를 지켜 '그렇게 쓰지 않는다' 고 밝힌 문장이다.

    규칙을 따른 문장에 표시가 붙으면 모델이 규칙을 지킬수록 결과가 지저분해진다
    (2026-11-04 수정 후 실측에서 실제로 걸렸다).
    """
    assert not marked("LOD는 Ct 값으로 표현하지 않고 copies/mL 단위로 나타냅니다.")


def test_lod_not_as_ct_english_not_marked():
    assert not marked("The LOD is reported in copies/mL and is not expressed as a Ct value.")


def test_correct_lod_ct_relationship_not_marked():
    """LOD 는 농도, Ct 는 그 농도에서 관측되는 값 — 측정 절차 표에 적은 그대로다.

    두 단어가 한 문장에 있다는 이유만으로 표시하면, 모델이 관계를 바르게
    설명할수록 결과가 지저분해진다 (2026-11-04 3차 실측에서 걸렸다).
    """
    assert not marked("최소 10회 이상의 반복 측정 후 95% 검출률을 보이는 가장 낮은 농도를 "
                      "LOD로 설정하며, Ct 값은 해당 농도에서 관측되는 값을 기록합니다.")


def test_lod_defined_by_ct_threshold_still_marked():
    """반례 — 위 제외가 넓어져 진짜 개념 오류까지 놓치면 안 된다.

    LOD 를 '95% 검출되는 농도' 가 아니라 'Ct 임계값 근처의 농도' 로 정의했다.
    같은 3차 실측에서 나온 문장이다."""
    assert marked("판정 기준은 실험실에서 설정한 Ct 값 임계값을 기준으로 하며, "
                  "LOD는 이 임계값 근처의 Ct 값을 가진 검체의 농도를 나타낸다.")


def test_confidence_level_not_marked():
    """'신뢰 수준 95%' 는 통계 설계값이다 — '신뢰 구간' 과 함께 제외해야 한다
    (2026-11-04 2차 실측에서 걸렸다)."""
    assert not marked("임상 검증은 최소 300명의 의심 환자 검체를 대상으로 수행하며, 이는 "
                      "민감도와 특이도를 신뢰 수준 95%로 추정하기에 충분한 표본 크기입니다.",
                      "clinical_validation")


def test_power_calculation_assumption_not_marked():
    """검체 수 산출은 예상 성능을 가정해야 한다 — 설계 입력이지 측정 결과가 아니다."""
    assert not marked(
        "The sample size is based on power calculations to achieve sufficient statistical "
        "power (80%) to detect clinically meaningful differences in sensitivity and "
        "specificity, assuming a true sensitivity/specificity of 95%/99% respectively.",
        "clinical_validation")


# ===========================================================================
# 2. 표시해야 하는 것 — 실제 출력 문장
# ===========================================================================

def test_lod_as_ct_marked():
    """LOD 는 농도, Ct 는 사이클 수다. 단위가 다르고 인과도 거꾸로다."""
    assert marked("RT-qPCR의 분석적 민감도는 Ct 값 20 이하로 설정하여 LOD "
                  "(limit of detection)를 최소화하고, 임상적 민감도와 특이도를 "
                  "95% 이상으로 확보해야 합니다.")


def test_lod_concentration_marked():
    assert marked("RT-qPCR의 LOD (Limit of Detection)는 일반적으로 10~100 copies/µL "
                  "수준으로 예상되며, 이는 민감도 95% 이상을 확보할 수 있는 수준입니다.")


def test_lod_exponent_marked():
    assert marked("LOD (Limit of Detection)를 결정하며, 이는 약 10^3 copies/mL 입니다.")


def test_lod_english_marked():
    assert marked("The assay achieves a LOD of approximately 10-100 copies/μL.")


def test_fabricated_performance_marked():
    """'95-99.9%로 예상' — 측정하지 않은 결과를 적었다."""
    assert marked("임상적 민감도 및 특이도는 95-99.9%로 예상되며, 교차 반응성은 다른 "
                  "호흡기 바이러스와의 차별성을 확보하기 위해 평가해야 합니다.")


def test_micro_sign_variants_marked():
    """μL(U+03BC)·µL(U+00B5)·uL 셋 다 — NFKC 정규화 확인."""
    for unit in ("copies/μL", "copies/µL", "copies/uL"):
        assert marked(f"LOD 는 50 {unit} 입니다."), unit


# ===========================================================================
# 2.5 2026-11-04 리뷰에서 나온 미탐·오탐 (전부 실행으로 재현했다)
#
# 제외 조건은 넓힐수록 진짜 위반을 놓친다. 여기 반례와 정례를 짝으로 둔다.
# ===========================================================================

def test_violation_after_excluded_match_in_earlier_sentence():
    """앞 문장의 '목표' 가 뒤 문장의 지어낸 수치를 덮으면 안 된다.

    글자 수 창(±25자)을 쓰던 때는 두 절의 **거리**에 따라 판정이 갈렸다.
    문장 경계로 끊어 고쳤다.
    """
    assert marked("민감도 목표는 95% 이상으로 설정합니다. 그러나 특이도는 99.8% 였습니다.")


def test_common_verbs_do_not_neuter_marker():
    """'설정·확보·기준' 은 너무 흔해 결과 문장까지 덮었다. 제외에서 뺐다."""
    for s in ("임상 민감도 99.1% 를 확보하였습니다.",
              "임상 민감도는 98.5%로 측정되었으며 이를 기준으로 판정합니다.",
              "본 검사의 민감도는 97.3% 로 설정 값과 일치합니다."):
        assert marked(s), s


def test_dilution_series_not_marked():
    """프롬프트가 요구한 희석계열 서술이다 — 규칙을 지킨 문장."""
    assert not marked("LOD 는 표준물질을 10^6 ~ 10^1 copies/mL 로 단계희석하여 결정합니다.")


def test_dilution_word_does_not_hide_a_real_number():
    """위 제외는 매치 '바로 뒤' 만 본다. 같은 문장에 dilution 이 있어도
    지어낸 농도는 잡아야 한다 (실측 after/ko_1 문장)."""
    assert marked("LOD는 serial dilution을 통해 결정하며, 최소 10 copies/mL 농도에서 "
                  "95% 이상의 검출률을 보이는 최저 농도를 LOD로 설정한다.")


def test_detection_rate_is_not_a_performance_number():
    """'95% 검출률' 은 LOD 의 정의다. 성능 수치로 읽으면 안 된다 (실측 after2/ko_4)."""
    assert not marked("RT-PCR의 분석적 민감도는 희석계열을 이용하여 측정하며, "
                      "최소 95% 검출률이 확인되는 최저 농도를 LOD로 설정한다.")


def test_non_naat_units_marked():
    """이 에이전트는 혈청학적 검사·POCT 도 설계한다. 기준선이 RT-qPCR 질의
    하나뿐이라 핵산증폭 단위만 넣었었다 — 면역측정·배양 단위도 잡아야 한다."""
    for s in ("LOD는 0.5 ng/mL 입니다.", "검출한계는 50 pg/mL 수준입니다.",
              "LOD는 10^2 TCID50/mL 로 측정되었습니다.", "LOD는 1.2 mIU/mL 입니다."):
        assert marked(s), s


def test_non_sensitivity_performance_marked():
    """민감도·특이도만 보면 양성예측도·정확도·재현성이 빠져나간다."""
    for s in ("양성예측도는 97% 로 나타났습니다.", "정확도는 99.2% 였습니다.",
              "재현성은 CV 2.1% 수준입니다."):
        assert marked(s), s


def test_other_performance_target_still_not_marked():
    """위를 넓히면서 목표 문장까지 표시하면 안 된다."""
    assert not marked("정확도 95% 이상을 목표로 한다.")


def test_sentence_boundary_ignores_decimal_point():
    """소수점에서 문장을 자르면 앞쪽 제외어가 보이지 않는다 (2026-11-04 계획 리뷰에서 재현).
    "MBP 융합 시 42.5 + 43.6 = 86.1 kDa" 가 "6 = 86.1 kDa" 로 잘렸었다."""
    from agents.domain.infectious.diagnostics_agent import _sentence_around
    t = "MBP 융합 시 42.5 + 43.6 = 86.1 kDa 입니다. 다음 문장."
    i = t.find("86.1")
    assert _sentence_around(t, i, i + 4).strip() == "MBP 융합 시 42.5 + 43.6 = 86.1 kDa 입니다.", \
        _sentence_around(t, i, i + 4)


def test_sentence_boundary_keeps_number_ending_sentence():
    """반례 — 소수점을 피하려다 숫자로 끝나는 문장을 다음 문장과 붙이면 안 된다.
    마침표는 앞뒤가 **모두** 숫자일 때만 소수점이다."""
    from agents.domain.infectious.diagnostics_agent import _sentence_around
    t = "The LOD is 35. Next sentence has 99%."
    i = t.find("99%")
    assert _sentence_around(t, i, i + 3).strip() == "Next sentence has 99%."
    t2 = "pH 7.4. 다음 문장 95%."
    j = t2.find("95%")
    assert _sentence_around(t2, j, j + 3).strip() == "다음 문장 95%."


def test_sentence_boundary_keeps_abbreviations():
    """K. pneumoniae · e.g. · ca. 의 마침표는 문장 끝이 아니다."""
    from agents.domain.infectious.diagnostics_agent import _sentence_around
    for t, w, want in (
        ("K. pneumoniae 의 게놈은 5.5 Mb 이다. 끝.", "5.5", "K. pneumoniae 의 게놈은 5.5 Mb 이다."),
        ("Use e.g. serial dilution at 10 copies/mL here. Next.", "10 copies",
         "Use e.g. serial dilution at 10 copies/mL here."),
        ("ca. 5 Mb genome. Next.", "5 Mb", "ca. 5 Mb genome."),
    ):
        i = t.find(w)
        assert _sentence_around(t, i, i + len(w)).strip() == want, (t, _sentence_around(t, i, i + len(w)))


def test_table_lod_unit_is_not_hardcoded_to_naat():
    """표가 무조건 붙으므로 ELISA 설계 질의에도 나온다. copies/mL 을 박아 두면
    틀린 단위를 화면에 남긴다 — 이 작업이 막으려는 유형 그대로다."""
    unit = str(measured_params_table()["rows"][0])
    assert "검사법에 따름" in unit or "depends on the assay" in unit, unit


# ===========================================================================
# 3. 표시 동작
# ===========================================================================

def test_value_not_deleted():
    """지우면 문장이 깨지고 무엇이 빠졌는지도 안 보인다 (ADMET 와 같은 판단)."""
    obj = {"sensitivity_analysis": "LOD 는 100 copies/mL 입니다."}
    mark_measured(obj, MEASURED_KEYS, MEASURED_PATTERNS)
    assert "100 copies/mL" in obj["sensitivity_analysis"]


def test_no_duplicate_marker():
    obj = {"sensitivity_analysis": "LOD 는 100 copies/mL 입니다."}
    mark_measured(obj, MEASURED_KEYS, MEASURED_PATTERNS)
    once = obj["sensitivity_analysis"]
    assert mark_measured(obj, MEASURED_KEYS, MEASURED_PATTERNS) == []
    assert obj["sensitivity_analysis"] == once


def test_unverified_marker_does_not_block():
    """'(미확인)' 은 ADMET 쪽 표시다. 그것을 '이미 표시됨' 으로 보면 측정값이 빠져나간다
    — _ALREADY_MARKED 를 공유하지 않는 이유."""
    assert marked("LOD 는 50 copies/mL [확인 안 된 값] 입니다.")


def test_nested_field_marked():
    """대상 칸이 list·dict 안쪽에 있어도 닿아야 한다 (재귀 확인)."""
    obj = {"sections": [{"sensitivity_analysis": "LOD 는 100 copies/mL 입니다."}]}
    hits = mark_measured(obj, MEASURED_KEYS, MEASURED_PATTERNS)
    assert hits == ["sections.sensitivity_analysis"], hits
    assert MARK in obj["sections"][0]["sensitivity_analysis"]


def test_other_keys_untouched():
    """대상이 아닌 칸은 건드리지 않는다."""
    obj = {"assay_design": "LOD 는 100 copies/mL 입니다."}
    assert mark_measured(obj, MEASURED_KEYS, MEASURED_PATTERNS) == []
    assert MARK not in obj["assay_design"]


def test_empty_and_non_string_safe():
    obj = {"sensitivity_analysis": "", "clinical_validation": None, "n": 3}
    assert mark_measured(obj, MEASURED_KEYS, MEASURED_PATTERNS) == []


# ===========================================================================
# 4. 이름 대조 — 'vd' ≠ 'volume_of_distribution' 사건 재발 방지
# ===========================================================================

def test_keys_exist_in_schema():
    """칸 이름이 틀리면 mark_measured 는 조용히 아무 일도 안 한다."""
    fields = set(DiagnosticsOutput.model_fields)
    missing = MEASURED_KEYS - fields
    assert not missing, f"스키마에 없는 칸: {missing}"


def test_db_facts_field_exists():
    """표는 db_facts 로만 화면에 나온다 (_report_section_domain)."""
    assert "db_facts" in DiagnosticsOutput.model_fields
    assert DiagnosticsOutput().db_facts == []


# ===========================================================================
# 5. 측정 절차 표와 프롬프트
# ===========================================================================

def test_table_shape_matches_db_facts():
    t = measured_params_table()
    assert set(t) == {"title", "source", "rows", "note"}, t.keys()
    assert t["rows"] and all(isinstance(r, dict) for r in t["rows"])


def test_table_corrects_ct_concept():
    """프롬프트가 지켜지지 않아도 표가 개념 교정을 화면에 남긴다."""
    flat = str(measured_params_table()["rows"])
    assert "Ct" in flat and "LOD 자체가 아니다" in flat, flat


def test_table_lists_lod_and_sample_size():
    flat = str(measured_params_table()["rows"])
    for item in ("LOD", "copies/mL", "검체 수"):
        assert item in flat, item


def test_prompt_defines_lod():
    assert "95% 이상 검출되는 최저" in DIAGNOSTICS_PROMPT
    assert "copies/mL" in DIAGNOSTICS_PROMPT


def test_prompt_bans_numbers_but_keeps_targets():
    assert "구체적 수치를 쓰지 마십시오" in DIAGNOSTICS_PROMPT
    assert "적어도 됩니다" in DIAGNOSTICS_PROMPT, "성능 목표를 허용한다는 문장이 있어야 한다"


def test_marker_text_is_translated():
    ko = measured_marker()
    assert MARK in ko, ko


if __name__ == "__main__":
    print("=" * 60)
    print("측정해야 나오는 값 표시 (과잉 표시 반례부터)")
    print("=" * 60)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            test(name.replace("test_", ""), fn)
    print("=" * 60)
    print(f"{PASS}/{PASS + FAIL} PASSED")
    sys.exit(1 if FAIL else 0)

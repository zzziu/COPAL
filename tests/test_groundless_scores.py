"""근거 없는 점수가 다시 들어오지 않는지 지킨다 (2026-11-03).

배경: Cloning 0.98/0.85/0.75, Expression·Hypothesis 0.85/0.75/0.65 처럼
네 에이전트가 실행마다 같은 사다리를 냈다. 계산이 아니라 프롬프트 예시값
("score": 0.95)을 베낀 것이다.

이 테스트가 지키는 것은 둘이다.
1. 지운 칸이 스키마·프롬프트로 되돌아오지 않는다.
2. **같은 이름인데 진짜인 값은 살아 있다.** DrugTarget_Score 의 계산값과
   STRING 실측 combined_score 는 이름이 겹쳐서 일괄 치환하면 함께 지워진다
   (`vd` ≠ `volume_of_distribution` 사건과 같은 유형).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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


SRC = Path(__file__).resolve().parents[1]


def _text(rel):
    return (SRC / rel).read_text(encoding="utf-8")


# --- 1. 지운 칸이 스키마에 없다 -------------------------------------------
#
# 주의: 아래 네 건은 "스키마 선언에서 사라졌다"만 본다. **출력을 막지는 못한다.**
# vector_selection·expression_systems·hypotheses·conclusions 는 전부
# list[dict[str, Any]] 로 선언돼 있어 VectorSelection·ExpressionSystemRank 는
# 실제 검증에 쓰이지 않는다(정의만 있고 호출자가 이 테스트뿐이다).
# 지금 점수를 막는 것은 프롬프트뿐이고, 구조적 보장은 계획서 3-2 의 공통
# 후처리에서 온다. 아래 test_dict_fields_are_not_enforced 가 그 빈틈을 못 박는다.
# 이 주석이 없으면 다음 사람이 "테스트가 있으니 막혀 있다"고 읽는다
# (2026-11-03 2축 리뷰 지적).

def test_cloning_has_no_score():
    from agents.domain.molecular.cloning_agent import VectorSelection
    assert "score" not in VectorSelection.model_fields, VectorSelection.model_fields.keys()
    assert "rank" in VectorSelection.model_fields, "순위를 잃지 않도록 rank 가 있어야 한다"


def test_expression_has_no_score():
    from agents.domain.molecular.expression_agent import ExpressionSystemRank
    assert "score" not in ExpressionSystemRank.model_fields
    assert "rank" in ExpressionSystemRank.model_fields


def test_inference_has_no_confidence():
    from agents.core.inference_agent import InferenceOutput
    assert "confidence" not in InferenceOutput.model_fields


def test_admet_calc_has_no_pk_ci():
    from agents.domain.drug_analytics.admet_calc_agent import ADMETDescriptors
    for f in ("pk_ci_lower", "pk_ci_upper"):
        assert f not in ADMETDescriptors.model_fields, f


# --- 2. 프롬프트가 점수를 요구하지 않는다 ---------------------------------

def test_prompts_ask_for_no_scores():
    cases = [
        ("agents/domain/molecular/cloning_agent.py", '"score"'),
        ("agents/domain/molecular/expression_agent.py", '"score"'),
        ("agents/core/hypothesis_agent.py", "confidence"),
        ("agents/core/inference_agent.py", "confidence"),
        ("agents/domain/drug/target_agent.py", "druggability_score"),
    ]
    for rel, token in cases:
        assert token not in _text(rel), f"{rel} 에 {token} 가 되살아났다"


def test_inference_has_no_hardcoded_default():
    """LLM 이 값을 안 주면 코드가 0.5, 파싱 실패하면 0.3 을 넣고 있었다."""
    body = _text("agents/core/inference_agent.py")
    for bad in ('"confidence": 0.3', 'get("confidence", 0.5)'):
        assert bad not in body, bad


# --- 3. 같은 이름인데 진짜인 값은 살아 있다 (핵심) ------------------------

def test_drugtarget_score_still_computed():
    """pLDDT·포켓 가중합으로 코드가 계산하는 값 — 지우면 안 된다."""
    from agents.domain.drug_analytics.drugtarget_score_agent import DrugTargetScoreOutput
    assert "druggability_score" in DrugTargetScoreOutput.model_fields


def test_string_combined_score_survives():
    """STRING DB 실측값."""
    from agents.core.knowledge_agent import ProteinInteraction
    assert "combined_score" in ProteinInteraction.model_fields


def test_story_matcher_score_survives():
    assert "match_score" in _text("agents/system/story_matcher.py")


def test_moldock_score_survives():
    """RDKit 계산값. 별개 사안(유형 5)으로 다룬다."""
    from agents.domain.drug_analytics.moldock_agent import BindingScoreEntry
    assert "score" in BindingScoreEntry.model_fields


# --- 4. 화면이 신뢰도 0% 를 찍지 않는다 ------------------------------------

def test_conclusion_template_has_no_confidence():
    """가드가 없던 자리라, 칸만 지우면 '[추론, 신뢰도:0%]' 가 찍혔다."""
    from web.config import UI_TEXTS
    for lang in ("ko", "en"):
        tpl = UI_TEXTS[lang]["rp_concl_item"]
        assert "conf" not in tpl, f"{lang}: {tpl}"
        tpl.format(ctype="confirmed", statement="x")  # 인자 불일치면 여기서 깨진다


def test_result_panel_drops_pk_ci():
    body = _text("web/components/result_panel.py")
    assert "pk_ci_lower" not in body and "pk_ci_upper" not in body


# --- 5. 목 응답에 점수를 넣어도 출력에 남지 않는다 -------------------------

def test_mock_score_is_dropped_by_schema():
    """typed 모델에 직접 넣으면 떨어진다 — 다만 실제 출력 경로는 이게 아니다."""
    from agents.domain.molecular.cloning_agent import VectorSelection
    v = VectorSelection(vector_name="pET-28a", rank=1, reasoning="His-tag")
    assert "score" not in v.model_dump()


def test_dict_fields_are_not_enforced():
    """**빈틈을 못 박는 테스트.** 지금 상태를 사실대로 기록한다.

    출력 칸이 list[dict[str, Any]] 라 LLM 이 점수를 다시 써 넣으면 그대로
    통과한다. 계획서 3-2 의 공통 후처리가 들어오면 이 테스트는 깨지고,
    그때 "이제 막힌다"로 뒤집어 쓰면 된다. 깨지는 것이 진전이다.
    """
    from agents.domain.molecular.cloning_agent import CloningOutput
    from agents.core.inference_agent import InferenceOutput

    out = CloningOutput(vector_selection=[{"vector_name": "pET-28a", "score": 0.95}])
    assert "score" in out.model_dump()["vector_selection"][0], (
        "구조적 보장이 생겼다면 이 테스트를 뒤집어라 (3-2 공통 후처리)")

    inf = InferenceOutput(conclusions=[{"statement": "x", "confidence": 0.85}])
    assert "confidence" in inf.model_dump()["conclusions"][0]


if __name__ == "__main__":
    print("=" * 60)
    print("근거 없는 점수 삭제 검증")
    print("=" * 60)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            test(name.replace("test_", ""), fn)
    print("=" * 60)
    print(f"{PASS}/{PASS + FAIL} PASSED")
    sys.exit(1 if FAIL else 0)

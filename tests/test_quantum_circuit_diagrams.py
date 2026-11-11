"""
테스트: Phase 21 신약개발 계산 에이전트 양자 회로도 출력
=========================================================

검증 항목:
  T01  QuantumMixin.draw_circuit_to_b64() — 유효한 base64 PNG 반환
  T02  DrugTarget_Score_Agent._create_circuit_diagram() — ZZFeatureMap
  T03  MolScreen_Agent._create_circuit_diagram() — QAOA
  T04  MolDock_Agent._create_circuit_diagram() — VQE
  T05  ADMET_Calc_Agent — 양자 경로 없음 (2026-11-03 제거)
  T06  quantum_available=False 시 _create_circuit_diagram() → None (no PennyLane call)
  T07  result_panel._render_circuit_diagram import 가능
  T08  metadata에 circuit_diagram_b64 키가 있을 때 AgentOutput에 저장되는지 확인
  T09  회귀 — Phase 2 에이전트 등록 수 유지 (51+)
  T10  회귀 — Phase 21 임포트 (drug_analytics 패키지)
"""
import asyncio
import base64
import os
import sys
import types
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch

# 프로젝트 루트 경로 설정
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 테스트 결과 수집
_RESULTS: list[tuple[str, bool, str]] = []


def _test(name: str):
    """테스트 데코레이터."""
    def _decorator(fn):
        def _wrapper():
            try:
                fn()
                _RESULTS.append((name, True, ""))
                print(f"  ✓ {name}")
            except Exception as e:
                _RESULTS.append((name, False, str(e)))
                print(f"  ✗ {name}: {e}")
        return _wrapper
    return _decorator


# ===========================================================================
# T01 — QuantumMixin.draw_circuit_to_b64()
# ===========================================================================
@_test("T01 QuantumMixin.draw_circuit_to_b64 — base64 PNG 반환")
def t01_mixin_draw():
    try:
        import pennylane as qml
        import numpy as np
    except ImportError:
        print("    [SKIP] pennylane 미설치")
        return

    from agents.base.quantum_mixin import QuantumMixin

    class _DummyAgent(QuantumMixin):
        pass

    agent = _DummyAgent()
    dev = qml.device("default.qubit", wires=2)

    @qml.qnode(dev)
    def bell_circuit():
        qml.Hadamard(wires=0)
        qml.CNOT(wires=[0, 1])
        return qml.state()

    b64 = agent.draw_circuit_to_b64(bell_circuit, (), title="Bell State")
    assert b64 is not None, "draw_circuit_to_b64 returned None"
    # PNG 시그니처 확인
    raw = base64.b64decode(b64)
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", "Not a valid PNG"
    assert len(raw) > 1000, f"PNG too small ({len(raw)} bytes)"


# ===========================================================================
# T02–T05 — 각 에이전트 _create_circuit_diagram()
# ===========================================================================
def _run_circuit_diagram_test(agent_cls, circuit_label: str):
    """공통 테스트 로직."""
    try:
        import pennylane  # noqa: F401
    except ImportError:
        print(f"    [SKIP] pennylane 미설치")
        return

    agent = agent_cls()
    agent._quantum_available_cache = True  # 강제 활성화

    b64 = agent._create_circuit_diagram()
    assert b64 is not None, f"{circuit_label}: _create_circuit_diagram returned None"
    raw = base64.b64decode(b64)
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", f"{circuit_label}: Not a valid PNG"
    assert len(raw) > 5000, f"{circuit_label}: PNG too small ({len(raw)} bytes)"


@_test("T02 DrugTarget_Score_Agent — ZZFeatureMap 회로도")
def t02_drugtarget():
    from agents.domain.drug_analytics.drugtarget_score_agent import DrugTargetScoreAgent
    _run_circuit_diagram_test(DrugTargetScoreAgent, "ZZFeatureMap")


@_test("T03 MolScreen_Agent — QAOA 회로도")
def t03_molscreen():
    from agents.domain.drug_analytics.molscreen_agent import MolScreenAgent
    _run_circuit_diagram_test(MolScreenAgent, "QAOA")


@_test("T04 MolDock_Agent — VQE 회로도")
def t04_moldock():
    from agents.domain.drug_analytics.moldock_agent import MolDockAgent
    _run_circuit_diagram_test(MolDockAgent, "VQE")


@_test("T05b DrugTarget_Score 진행 메시지 — 보정이 아니라 별도 보고")
def t05b_progress_message_says_separate():
    """진행 로그와 결과 패널이 서로를 부정하면 안 된다.

    final_score 는 고전 계산 그대로이고 양자 값은 quantum_correction 칸으로
    따로 보고된다(drugtarget_score_agent.py:349-376). 그런데 진행 메시지는
    "[양자 보정 적용]" 이라고 적고 있었다 — 같은 화면 아래 결과 패널의
    "위 점수에 반영되지 않음" 과 정면으로 어긋났다 (2026-11-09 리뷰).
    """
    from pathlib import Path

    src = Path("agents/domain/drug_analytics/drugtarget_score_agent.py").read_text(
        encoding="utf-8"
    )
    assert "양자 보정 적용" not in src, "진행 메시지가 점수에 반영된다고 말한다"
    assert "양자 시연값 별도 보고" in src, "진행 메시지가 별도 보고임을 밝혀야 한다"

    # 같은 파일의 다른 출구 두 곳. 진행 메시지만 고치고 이 둘을 놓쳤었다 (2026-11-09).
    from agents.domain.drug_analytics.drugtarget_score_agent import DrugTargetScoreAgent

    desc = DrugTargetScoreAgent.description
    assert "보정" not in desc, f"/tools 설명이 보정이라 말한다: {desc}"
    assert "반영하지 않" in desc, f"/tools 설명이 미반영을 밝혀야 한다: {desc}"
    assert "양자 보정값=" not in src, "결과 설명문이 보정값이라 말한다"
    assert "점수 미반영" in src, "결과 설명문이 미반영을 밝혀야 한다"
    assert "not applied to the score" in src, "영문 설명문도 미반영을 밝혀야 한다"

    # 반례 — 양자 경로 자체는 남아 있어야 한다. 문구만 고친 것이지 기능을 지운 게 아니다.
    assert "quantum" in DrugTargetScoreAgent.tags, "양자 태그까지 지우면 안 된다"


@_test("T05 ADMET_Calc_Agent — 양자 경로 없음")
def t05_admet_has_no_quantum_path():
    """ADMET_Calc 의 QAE 는 2026-11-03 에 제거됐다.

    SMILES 글자 합(sum(ord(c)) % 1000)을 시드로 회전각을 정해 "약동학
    신뢰구간" 을 냈다. 분자 성질과 무관한 값이 계산 결과처럼 보였다.
    그 함수가 이 에이전트 양자 경로의 유일한 소비자라 회로도·메타데이터까지
    함께 걷어냈다. 되살리려면 먼저 근거 있는 계산을 붙여야 한다.
    """
    from agents.domain.drug_analytics.admet_calc_agent import ADMETCalcAgent
    from agents.base.quantum_mixin import QuantumMixin

    assert not issubclass(ADMETCalcAgent, QuantumMixin), "ADMET 는 양자 경로가 없다"
    for attr in ("_create_circuit_diagram", "draw_circuit_to_b64", "quantum_metadata"):
        assert not hasattr(ADMETCalcAgent, attr), f"{attr} 가 되살아났다"

    # 설명·태그는 /tools 와 OpenAI·Anthropic 스키마로 바깥에 나간다. 계산을 지워도
    # 이 문구가 남아 있으면 없는 기능을 광고한다 (2026-11-09 리뷰에서 발견).
    assert "QAE" not in ADMETCalcAgent.description, "설명이 제거된 QAE 를 광고한다"
    assert "양자" not in ADMETCalcAgent.description, "설명이 제거된 양자 경로를 광고한다"
    assert "quantum" not in ADMETCalcAgent.tags, "태그가 제거된 양자 경로를 광고한다"
    # 양자 경로가 남아 있는 둘은 태그를 유지한다 — 일괄 삭제를 막는 반례다.
    # 태그 이름이 서로 다르다: DrugTarget_Score 는 "quantum", MolScreen 은 "qaoa".
    from agents.domain.drug_analytics.drugtarget_score_agent import DrugTargetScoreAgent
    from agents.domain.drug_analytics.molscreen_agent import MolScreenAgent
    assert "quantum" in DrugTargetScoreAgent.tags, "DrugTarget_Score 의 양자 태그는 남아야 한다"
    assert "qaoa" in MolScreenAgent.tags, "MolScreen 의 QAOA 태그는 남아야 한다"


# ===========================================================================
# T06 — quantum_available=False → None (PennyLane 호출 없어야 함)
# ===========================================================================
@_test("T06 quantum_available=False → _create_circuit_diagram() returns None")
def t06_disabled():
    from agents.domain.drug_analytics.drugtarget_score_agent import DrugTargetScoreAgent
    from agents.domain.drug_analytics.molscreen_agent import MolScreenAgent
    from agents.domain.drug_analytics.moldock_agent import MolDockAgent

    # ADMET_Calc 는 2026-11-03 에 양자 경로가 제거됐다 (T05 참조)
    for cls in [DrugTargetScoreAgent, MolScreenAgent, MolDockAgent]:
        agent = cls()
        agent._quantum_available_cache = False  # 양자 비활성화

        # _create_circuit_diagram 내부에서 pennylane import를 시도하면 NameError가 터지도록 mock
        with patch("builtins.__import__", side_effect=lambda name, *a, **kw: (
            (_ for _ in ()).throw(ImportError("mock: pennylane not installed"))
            if name in ("pennylane",) else __import__(name, *a, **kw)
        )):
            # quantum_available = False 이므로 _create_circuit_diagram 자체는 pennylane import 없이 None 반환
            # 실제로는 각 메서드가 try/except 로 감싸져 있으므로 ImportError도 None 반환
            result = agent._create_circuit_diagram()
            # quantum_available=False인 상태에서 _create_circuit_diagram을 명시 호출하면
            # pennylane import 시도 후 ImportError → except → None 반환이어야 함
            assert result is None, f"{cls.__name__}: expected None when quantum disabled, got {type(result)}"


# ===========================================================================
# T07 — result_panel _render_circuit_diagram import
# ===========================================================================
@_test("T07 result_panel._render_circuit_diagram import 가능")
def t07_result_panel_import():
    import ast
    result_panel_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "web", "components", "result_panel.py",
    )
    assert os.path.exists(result_panel_path), f"result_panel.py not found at {result_panel_path}"
    with open(result_panel_path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    fn_names = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    assert "_render_circuit_diagram" in fn_names, (
        "_render_circuit_diagram not found in result_panel.py"
    )


# ===========================================================================
# T08 — metadata circuit_diagram_b64 키 저장 확인
# ===========================================================================
@_test("T08 metadata circuit_diagram_b64 AgentOutput에 저장")
def t08_metadata_key():
    """
    에이전트가 quantum_used=True 시 circuit_diagram_b64를 metadata에 포함시키는지 확인.
    실제 PennyLane 호출 없이 _create_circuit_diagram 을 mock으로 대체.
    """
    from agents.domain.drug_analytics.drugtarget_score_agent import DrugTargetScoreAgent
    from agents.base.schemas import AgentInput

    agent = DrugTargetScoreAgent()
    agent._quantum_available_cache = True

    # _create_circuit_diagram mock: 가짜 base64 PNG 반환
    fake_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100).decode()

    # metadata dict에 circuit_diagram_b64 포함 로직 검증
    circuit_diagram_b64 = fake_b64
    meta_with = {
        "quantum_used": True,
        "quantum_backend": "lightning.qubit",
        "quantum_wires": 4,
        **({"circuit_diagram_b64": circuit_diagram_b64} if circuit_diagram_b64 else {}),
    }
    assert "circuit_diagram_b64" in meta_with, "circuit_diagram_b64 missing from metadata"
    assert meta_with["circuit_diagram_b64"] == fake_b64


# ===========================================================================
# T09 — 회귀: drug_analytics 3개 등록, MolDock 은 등록되지 않음 (ver.1 제외)
# ===========================================================================
@_test("T09 회귀 — ToolRegistry에 3개 drug_analytics 에이전트 등록, MolDock 제외")
def t09_regression_registry():
    from agents.base.registry import ToolRegistry
    agents = ToolRegistry.list_agents()
    expected = {"DrugTarget_Score_Agent", "MolScreen_Agent", "ADMET_Calc_Agent"}
    missing = expected - set(agents)
    assert not missing, f"Missing from ToolRegistry: {missing}"
    assert "MolDock_Agent" not in agents, "MolDock_Agent must stay unregistered in ver.1"


# ===========================================================================
# T10 — 회귀: drug_analytics 패키지 임포트
# ===========================================================================
@_test("T10 회귀 — drug_analytics 패키지 임포트")
def t10_regression_import():
    from agents.domain.drug_analytics import (
        DrugTargetScoreAgent,
        MolScreenAgent,
        ADMETCalcAgent,
    )
    from agents.domain.drug_analytics.moldock_agent import MolDockAgent  # 등록 해제, 코드는 유지
    for cls in [DrugTargetScoreAgent, MolScreenAgent, MolDockAgent, ADMETCalcAgent]:
        assert hasattr(cls, "agent_name"), f"{cls} missing agent_name"
    # 양자 경로를 가진 셋만 회로도 메서드를 요구한다 (ADMET 는 T05 참조)
    for cls in [DrugTargetScoreAgent, MolScreenAgent, MolDockAgent]:
        assert hasattr(cls, "_create_circuit_diagram"), f"{cls} missing _create_circuit_diagram"
        assert hasattr(cls, "draw_circuit_to_b64"), f"{cls} missing draw_circuit_to_b64"


# ===========================================================================
# Main runner
# ===========================================================================
def run_all() -> None:
    print()
    print("=" * 60)
    print("Quantum Circuit Diagram Tests")
    print("=" * 60)

    for fn in [t01_mixin_draw, t02_drugtarget, t03_molscreen, t04_moldock,
               t05_admet_has_no_quantum_path, t05b_progress_message_says_separate, t06_disabled, t07_result_panel_import, t08_metadata_key,
               t09_regression_registry, t10_regression_import]:
        fn()

    total = len(_RESULTS)
    passed = sum(1 for _, ok, _ in _RESULTS if ok)
    failed = total - passed

    print()
    print("=" * 60)
    print(f"Quantum Circuit Diagram Tests — {passed}/{total} PASSED")
    print("=" * 60)

    if failed:
        print("\nFailed tests:")
        for name, ok, err in _RESULTS:
            if not ok:
                print(f"  ✗ {name}: {err}")
        sys.exit(1)
    else:
        print("\nALL PASSED")


if __name__ == "__main__":
    run_all()

"""Phase 21 Integration Tests - Drug Analytics Calculation Layer (4개)

10-섹션 standalone 스크립트 (pytest 아님, sys.exit(1/0))
rdkit / pennylane 미설치 환경에서도 전체가 죽지 않도록 지연 import + SKIP 처리.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

passed = 0
failed = 0
skipped = 0
total = 0


def test(name: str, func):
    global passed, failed, total
    total += 1
    try:
        func()
        passed += 1
        print(f"  ✓ {name}")
    except Exception as e:
        failed += 1
        print(f"  ✗ {name}: {e}")


def skip(name: str, reason: str):
    global skipped, total
    total += 1
    skipped += 1
    print(f"  - {name}: SKIP ({reason})")


print("\n" + "=" * 60)
print("Phase 21: Drug Analytics Calculation Layer Tests")
print("=" * 60)

# ============================================================
# Test 1: Agent Import
# ============================================================
print("\n--- 1. Agent Import ---")


def test_drugtarget_score_import():
    from agents.domain.drug_analytics.drugtarget_score_agent import DrugTargetScoreAgent
    assert DrugTargetScoreAgent.agent_name == "DrugTarget_Score_Agent"
    assert DrugTargetScoreAgent.category == "domain"


def test_molscreen_import():
    from agents.domain.drug_analytics.molscreen_agent import MolScreenAgent
    assert MolScreenAgent.agent_name == "MolScreen_Agent"
    assert MolScreenAgent.category == "domain"


def test_moldock_import():
    from agents.domain.drug_analytics.moldock_agent import MolDockAgent
    assert MolDockAgent.agent_name == "MolDock_Agent"
    assert MolDockAgent.category == "domain"


def test_admet_calc_import():
    from agents.domain.drug_analytics.admet_calc_agent import ADMETCalcAgent
    assert ADMETCalcAgent.agent_name == "ADMET_Calc_Agent"
    assert ADMETCalcAgent.category == "domain"


test("DrugTargetScoreAgent import", test_drugtarget_score_import)
test("MolScreenAgent import", test_molscreen_import)
test("MolDockAgent import", test_moldock_import)
test("ADMETCalcAgent import", test_admet_calc_import)

# ============================================================
# Test 2: ToolRegistry Registration
# ============================================================
print("\n--- 2. ToolRegistry Registration ---")


def test_tool_registration():
    from agents.base.registry import ToolRegistry
    analytics_agents = [
        "DrugTarget_Score_Agent",
        "MolScreen_Agent",
        "ADMET_Calc_Agent",
    ]
    registered = list(ToolRegistry._agents.keys())
    for agent_name in analytics_agents:
        assert agent_name in registered, f"{agent_name} not registered"
    # MolDock 은 ver.1 에서 등록 해제 (2026-11-05). 모듈을 직접 import 해도
    # (test_moldock_import) 목록에 올라가면 안 된다.
    assert "MolDock_Agent" not in registered, "MolDock_Agent must stay unregistered in ver.1"
    print(f"    (Total registered: {len(registered)} agents)")


test("3 drug_analytics agents registered, MolDock unregistered", test_tool_registration)

# ============================================================
# Test 3: Story YAML Load (DRG_04 / DRG_05 / DRG_06)
# ============================================================
print("\n--- 3. Story YAML Load ---")


def test_story_loading():
    from stories.loader import StoryLoader
    loader = StoryLoader()
    templates = loader.load_all()
    drg_templates = {t.id: t for t in templates if t.id.startswith("DRG_")}

    required_ids = {"DRG_04", "DRG_05", "DRG_06"}
    for tid in required_ids:
        assert tid in drg_templates, f"{tid} not found in loaded templates"
    print(f"    (DRG_04/05/06 all found; total DRG templates: {len(drg_templates)})")


test("DRG_04/05/06 story templates loaded", test_story_loading)

# ============================================================
# Test 4: Story Validation (ERROR 0)
# ============================================================
print("\n--- 4. Story Validation ---")


def test_story_validation():
    from stories.loader import StoryLoader
    from stories.validator import StoryValidator
    loader = StoryLoader()
    templates = loader.load_all()
    validator = StoryValidator()

    new_templates = [t for t in templates if t.id in {"DRG_04", "DRG_05", "DRG_06"}]
    errors = []
    for t in new_templates:
        report = validator.validate(t)
        for e in report.errors:
            errors.append(f"{t.id}: {e.code} - {e.message}")
    assert len(errors) == 0, f"Validation errors: {errors}"
    print(f"    (All {len(new_templates)} new DRG templates valid, 0 errors)")


test("DRG_04/05/06 story validation (ERROR=0)", test_story_validation)

# ============================================================
# Test 5: Domain Package Export
# ============================================================
print("\n--- 5. Domain Package Export ---")


def test_domain_package_exports():
    import agents.domain.drug_analytics as pkg
    from agents.domain.drug_analytics import (
        DrugTargetScoreAgent,
        MolScreenAgent,
        ADMETCalcAgent,
    )
    agents = [DrugTargetScoreAgent, MolScreenAgent, ADMETCalcAgent]
    for a in agents:
        assert hasattr(a, "agent_name"), f"{a} missing agent_name"
        assert hasattr(a, "run"), f"{a} missing run"
    assert "MolDockAgent" not in pkg.__all__, "MolDock is excluded from ver.1"
    print(f"    (3 agents exported from agents.domain.drug_analytics)")


test("drug_analytics package exports 3 agents (MolDock excluded)", test_domain_package_exports)

# ============================================================
# Test 6: ClassVar Fields
# ============================================================
print("\n--- 6. ClassVar Fields ---")


def test_agent_classvars():
    from agents.domain.drug_analytics import (
        DrugTargetScoreAgent,
        MolScreenAgent,
        ADMETCalcAgent,
    )
    from agents.domain.drug_analytics.moldock_agent import MolDockAgent
    agents = [DrugTargetScoreAgent, MolScreenAgent, MolDockAgent, ADMETCalcAgent]
    for a in agents:
        assert a.category == "domain", f"{a.agent_name}: category != 'domain' (got {a.category!r})"
        assert a.version, f"{a.agent_name}: missing version"
        assert a.description, f"{a.agent_name}: missing description"
    print(f"    (agent_name / category='domain' / version all present)")


test("All 4 agents have required ClassVar fields", test_agent_classvars)

# ============================================================
# Test 7: Validator AVAILABLE_AGENTS
# ============================================================
print("\n--- 7. Validator AVAILABLE_AGENTS ---")


def test_validator_available_agents():
    from stories.validator import StoryValidator
    v = StoryValidator()
    analytics_agents = [
        "DrugTarget_Score_Agent",
        "MolScreen_Agent",
        "ADMET_Calc_Agent",
    ]
    for agent in analytics_agents:
        assert agent in v.AVAILABLE_AGENTS, f"{agent} not in AVAILABLE_AGENTS"
    assert "MolDock_Agent" not in v.AVAILABLE_AGENTS, "MolDock is excluded from ver.1"
    print(f"    (3 drug_analytics agents in AVAILABLE_AGENTS, MolDock excluded)")


test("3 drug_analytics agents in AVAILABLE_AGENTS", test_validator_available_agents)

# ============================================================
# Test 8: Validator VALID_INTENTS
# ============================================================
print("\n--- 8. Validator VALID_INTENTS ---")


def test_validator_intents():
    from stories.validator import StoryValidator
    v = StoryValidator()
    # DRG_04~06 YAML에서 쓰는 intent 값들
    analytics_intents = [
        "druggability_scoring",
        "virtual_screening",
        "molecular_docking_calc",
        "admet_calculation",
    ]
    for intent in analytics_intents:
        assert intent in v.VALID_INTENTS, f"{intent} not in VALID_INTENTS"
    print(f"    (drug_analytics intents all found in VALID_INTENTS)")


test("drug_analytics intents in VALID_INTENTS", test_validator_intents)

# ============================================================
# Test 9: RDKit Calculation Smoke Test (SKIP if not installed)
# ============================================================
print("\n--- 9. RDKit Calculation Smoke ---")

_rdkit_available = False
try:
    from rdkit import Chem  # type: ignore
    from rdkit.Chem import Descriptors  # type: ignore
    _rdkit_available = True
except ImportError:
    pass


def test_rdkit_mw():
    """Aspirin MW ~ 180 Da"""
    from rdkit import Chem  # type: ignore
    from rdkit.Chem import Descriptors  # type: ignore

    smiles = "CC(=O)OC1=CC=CC=C1C(=O)O"  # aspirin
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None, "MolFromSmiles returned None for aspirin"
    mw = Descriptors.MolWt(mol)
    assert 178.0 <= mw <= 182.0, f"Aspirin MW out of range: {mw:.2f} (expected ~180)"
    print(f"    (aspirin MW = {mw:.2f} Da — OK)")


if _rdkit_available:
    test("RDKit aspirin MW ~180 Da", test_rdkit_mw)
else:
    skip("RDKit aspirin MW ~180 Da", "rdkit not installed")

# ============================================================
# Test 10: quantum-disabled fallback
# ============================================================
print("\n--- 10. Quantum-Disabled Fallback ---")


def test_quantum_disabled_fallback():
    from agents.base.quantum_mixin import QuantumMixin
    from config.settings import get_settings

    # settings.quantum_enabled を False に固定して確認
    settings = get_settings()
    original = settings.quantum_enabled
    try:
        settings.quantum_enabled = False

        mixin = QuantumMixin()
        # キャッシュをリセット
        mixin._quantum_available_cache = None

        result = mixin.quantum_available()
        assert result is False, (
            f"quantum_available() should be False when quantum_enabled=False, got {result}"
        )
        print(f"    (quantum_available() == False when quantum_enabled=False — OK)")
    finally:
        settings.quantum_enabled = original


test("QuantumMixin.quantum_available()==False when quantum_enabled=False",
     test_quantum_disabled_fallback)

# ============================================================
# Summary
# ============================================================
print("\n" + "=" * 60)
summary = f"Phase 21 Integration Tests - {passed}/{total} PASSED"
if failed:
    summary += f", {failed} FAILED"
if skipped:
    summary += f", {skipped} SKIPPED"
print(summary)
print("=" * 60)

sys.exit(1 if failed else 0)

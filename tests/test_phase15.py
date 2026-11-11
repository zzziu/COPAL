"""Phase 15 Integration Tests - Infectious Disease Domain Agents (3개)"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

passed = 0
failed = 0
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


print("\n" + "=" * 60)
print("Phase 15: Infectious Disease Domain Agent Tests")
print("=" * 60)

# ============================================================
# Test 1: Agent Import
# ============================================================
print("\n--- 1. Agent Import ---")


def test_pathogen_import():
    from agents.domain.infectious.pathogen_agent import PathogenAgent
    assert PathogenAgent.agent_name == "Pathogen_Agent"
    assert PathogenAgent.category == "domain"


def test_vaccine_import():
    from agents.domain.infectious.vaccine_agent import VaccineAgent
    assert VaccineAgent.agent_name == "Vaccine_Agent"
    assert VaccineAgent.category == "domain"


def test_diagnostics_import():
    from agents.domain.infectious.diagnostics_agent import DiagnosticsAgent
    assert DiagnosticsAgent.agent_name == "Diagnostics_Agent"
    assert DiagnosticsAgent.category == "domain"


test("Pathogen_Agent import", test_pathogen_import)
test("Vaccine_Agent import", test_vaccine_import)
test("Diagnostics_Agent import", test_diagnostics_import)

# ============================================================
# Test 2: ToolRegistry Registration
# ============================================================
print("\n--- 2. ToolRegistry Registration ---")


def test_tool_registration():
    from agents.base.registry import ToolRegistry
    inf_agents = ["Pathogen_Agent", "Vaccine_Agent", "Diagnostics_Agent"]
    registered = list(ToolRegistry._agents.keys())
    for agent_name in inf_agents:
        assert agent_name in registered, f"{agent_name} not registered"
    print(f"    (Total registered: {len(registered)} agents)")


test("All 3 INF agents registered", test_tool_registration)

# ============================================================
# Test 3: Reference JSON Files
# ============================================================
print("\n--- 3. Reference JSON Data ---")

REF_DIR = Path(__file__).parent.parent / "data" / "reference" / "inf"

REF_FILES = {
    "pathogens.json": 10,
    "vaccine_platforms.json": 10,
    "diagnostic_methods.json": 10,
}


def make_json_test(filename, min_count):
    def _test():
        filepath = REF_DIR / filename
        assert filepath.exists(), f"{filename} not found"
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert isinstance(data, list), f"{filename} root is not array"
        assert len(data) >= min_count, f"{filename}: {len(data)} entries < {min_count}"
        print(f"    ({len(data)} entries)")
    return _test


for fname, min_cnt in REF_FILES.items():
    test(f"{fname}", make_json_test(fname, min_cnt))

# ============================================================
# Test 4: Story YAML Templates
# ============================================================
print("\n--- 4. Story YAML Templates ---")


def test_story_loading():
    from stories.loader import StoryLoader
    loader = StoryLoader()
    templates = loader.load_all()
    inf_templates = [t for t in templates if t.id.startswith("INF_")]
    assert len(inf_templates) >= 4, f"Expected >= 4 INF templates, got {len(inf_templates)}"
    print(f"    (Total INF templates: {len(inf_templates)})")

    new_ids = {"INF_01", "INF_02", "INF_03", "INF_04"}
    found_ids = {t.id for t in inf_templates}
    for tid in new_ids:
        assert tid in found_ids, f"{tid} not found"


test("INF story templates loaded (>=4)", test_story_loading)

# ============================================================
# Test 5: Story Validation
# ============================================================
print("\n--- 5. Story Validation ---")


def test_story_validation():
    from stories.loader import StoryLoader
    from stories.validator import StoryValidator
    loader = StoryLoader()
    templates = loader.load_all()
    validator = StoryValidator()

    inf_templates = [t for t in templates if t.id.startswith("INF_")]
    errors = []
    for t in inf_templates:
        report = validator.validate(t)
        if not report.is_valid:
            for e in report.errors:
                errors.append(f"{t.id}: {e.code} - {e.message}")
    assert len(errors) == 0, f"Validation errors: {errors}"
    print(f"    (All {len(inf_templates)} INF templates valid)")


test("INF story template validation", test_story_validation)

# ============================================================
# Test 6: Domain Package Exports
# ============================================================
print("\n--- 6. Domain Package Exports ---")


def test_domain_exports():
    from agents.domain import PathogenAgent, VaccineAgent, DiagnosticsAgent
    agents = [PathogenAgent, VaccineAgent, DiagnosticsAgent]
    for a in agents:
        assert hasattr(a, "agent_name")
        assert hasattr(a, "run")


test("Domain package exports all 3 INF agents", test_domain_exports)

# ============================================================
# Test 7: Agent ClassVar Fields
# ============================================================
print("\n--- 7. Agent ClassVar Fields ---")


def test_agent_classvars():
    from agents.domain.infectious import PathogenAgent, VaccineAgent, DiagnosticsAgent
    agents = [PathogenAgent, VaccineAgent, DiagnosticsAgent]
    for a in agents:
        assert a.category == "domain", f"{a.agent_name} category != domain"
        assert a.version, f"{a.agent_name} missing version"
        assert a.description, f"{a.agent_name} missing description"
        assert a.tags, f"{a.agent_name} missing tags"
        assert a.input_schema is not None, f"{a.agent_name} missing input_schema"
        assert a.output_schema is not None, f"{a.agent_name} missing output_schema"


test("All agents have required ClassVar fields", test_agent_classvars)

# ============================================================
# Test 8: Validator AVAILABLE_AGENTS
# ============================================================
print("\n--- 8. Validator Agent Registry ---")


def test_validator_agents():
    from stories.validator import StoryValidator
    v = StoryValidator()
    inf_agents = ["Pathogen_Agent", "Vaccine_Agent", "Diagnostics_Agent"]
    for agent in inf_agents:
        assert agent in v.AVAILABLE_AGENTS, f"{agent} not in AVAILABLE_AGENTS"


test("All 3 INF agents in AVAILABLE_AGENTS", test_validator_agents)

# ============================================================
# Test 9: Validator VALID_INTENTS
# ============================================================
print("\n--- 9. Validator VALID_INTENTS ---")


def test_validator_intents():
    from stories.validator import StoryValidator
    v = StoryValidator()
    inf_intents = [
        "pathogen_analysis", "antimicrobial_resistance",
        "vaccine_design", "immunogenicity",
        "diagnostic_development",
    ]
    for intent in inf_intents:
        assert intent in v.VALID_INTENTS, f"{intent} not in VALID_INTENTS"


test("INF intents in VALID_INTENTS", test_validator_intents)

# ============================================================
# Test 10: Regression - Previous agents still registered
# ============================================================
print("\n--- 10. Regression Test ---")


def test_regression():
    # Import all agents to trigger registration
    from agents.system import IntentAnalyzerAgent, StoryMatcherAgent, OrchestratorAgent, StoryGeneratorAgent  # noqa
    from agents.core import (  # noqa
        LiteratureAgent, SequenceAgent, StructureAgent, KnowledgeAgent,
        HypothesisAgent, InferenceAgent, ProtocolAgent, RecommendationAgent,
    )
    from agents.base.registry import ToolRegistry
    previous_agents = [
        "Intent_Analyzer", "Story_Matcher", "Orchestrator", "Story_Generator",
        "Literature_Agent", "Sequence_Agent", "Structure_Agent", "Knowledge_Agent",
        "Hypothesis_Agent", "Inference_Agent", "Protocol_Agent", "Recommendation_Agent",
        "Cloning_Agent", "Expression_Agent", "Purification_Agent", "Data_Agent",
        "Immune_Cell_Agent", "CAR_Design_Agent", "Cytokine_Agent",
        "Cell_Therapy_Agent", "Flow_Cytometry_Agent",
        "NGS_Agent", "Transcriptome_Agent", "SingleCell_Agent",
        "Proteomics_Agent", "Integration_Agent", "Biomarker_Agent", "Survival_Agent",
        "Aging_Agent", "Metabolism_Agent", "Epigenetics_Agent",
        "Microbiome_Agent", "Taxonomy_Agent", "Metabolome_Agent", "Host_Interaction_Agent",
        "Circuit_Agent", "Metabolic_Eng_Agent", "Parts_Agent", "DBTL_Agent",
        "Target_Agent", "Compound_Agent", "Docking_Agent", "ADMET_Agent",
    ]
    registered = list(ToolRegistry._agents.keys())
    for agent in previous_agents:
        assert agent in registered, f"Regression: {agent} missing from ToolRegistry"
    print(f"    (All {len(previous_agents)} previous + 3 INF = {len(registered)} total)")


test("All previous agents still registered", test_regression)

# ============================================================
# Test 11: KNOWN_AGENTS == AVAILABLE_AGENTS (all implemented)
# ============================================================
print("\n--- 11. All Agents Implemented ---")


def test_all_implemented():
    from stories.validator import StoryValidator
    v = StoryValidator()
    assert v.KNOWN_AGENTS == v.AVAILABLE_AGENTS, (
        f"KNOWN != AVAILABLE. Diff: {v.KNOWN_AGENTS - v.AVAILABLE_AGENTS}"
    )
    print(f"    (All {len(v.AVAILABLE_AGENTS)} agents implemented)")


test("KNOWN_AGENTS == AVAILABLE_AGENTS", test_all_implemented)

# ============================================================
# Summary
# ============================================================
print("\n" + "=" * 60)
print(f"Phase 15 Integration Tests - {passed}/{total} PASSED" +
      (f", {failed} FAILED" if failed else ""))
print("=" * 60)

sys.exit(1 if failed else 0)

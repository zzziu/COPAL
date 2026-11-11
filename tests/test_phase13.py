"""Phase 13 Integration Tests - Synthetic Biology Domain Agents (4개)"""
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
print("Phase 13: Synthetic Biology Domain Agent Tests")
print("=" * 60)

# ============================================================
# Test 1: Agent Import
# ============================================================
print("\n--- 1. Agent Import ---")


def test_circuit_import():
    from agents.domain.synbio.circuit_agent import CircuitAgent
    assert CircuitAgent.agent_name == "Circuit_Agent"
    assert CircuitAgent.category == "domain"


def test_metabolic_eng_import():
    from agents.domain.synbio.metabolic_eng_agent import MetabolicEngAgent
    assert MetabolicEngAgent.agent_name == "Metabolic_Eng_Agent"
    assert MetabolicEngAgent.category == "domain"


def test_parts_import():
    from agents.domain.synbio.parts_agent import PartsAgent
    assert PartsAgent.agent_name == "Parts_Agent"
    assert PartsAgent.category == "domain"


def test_dbtl_import():
    from agents.domain.synbio.dbtl_agent import DBTLAgent
    assert DBTLAgent.agent_name == "DBTL_Agent"
    assert DBTLAgent.category == "domain"


test("Circuit_Agent import", test_circuit_import)
test("Metabolic_Eng_Agent import", test_metabolic_eng_import)
test("Parts_Agent import", test_parts_import)
test("DBTL_Agent import", test_dbtl_import)

# ============================================================
# Test 2: ToolRegistry Registration
# ============================================================
print("\n--- 2. ToolRegistry Registration ---")


def test_tool_registration():
    from agents.base.registry import ToolRegistry
    syn_agents = ["Circuit_Agent", "Metabolic_Eng_Agent", "Parts_Agent", "DBTL_Agent"]
    registered = list(ToolRegistry._agents.keys())
    for agent_name in syn_agents:
        assert agent_name in registered, f"{agent_name} not registered"
    print(f"    (Total registered: {len(registered)} agents)")


test("All 4 synbio agents registered", test_tool_registration)

# ============================================================
# Test 3: Reference JSON Files
# ============================================================
print("\n--- 3. Reference JSON Data ---")

REF_DIR = Path(__file__).parent.parent / "data" / "reference" / "syn"

REF_FILES = {
    "gene_circuits.json": 10,
    "metabolic_engineering.json": 10,
    "bioparts_registry.json": 10,
    "dbtl_methods.json": 10,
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
    syn_templates = [t for t in templates if t.id.startswith("SYN_")]
    assert len(syn_templates) >= 3, f"Expected >= 3 SYN templates, got {len(syn_templates)}"
    print(f"    (Total SYN templates: {len(syn_templates)})")

    new_ids = {"SYN_01", "SYN_02", "SYN_03"}
    found_ids = {t.id for t in syn_templates}
    for tid in new_ids:
        assert tid in found_ids, f"{tid} not found"


test("SYN story templates loaded (>=3)", test_story_loading)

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

    syn_templates = [t for t in templates if t.id.startswith("SYN_")]
    errors = []
    for t in syn_templates:
        report = validator.validate(t)
        if not report.is_valid:
            for e in report.errors:
                errors.append(f"{t.id}: {e.code} - {e.message}")
    assert len(errors) == 0, f"Validation errors: {errors}"
    print(f"    (All {len(syn_templates)} SYN templates valid)")


test("SYN story template validation", test_story_validation)

# ============================================================
# Test 6: Domain Package Exports
# ============================================================
print("\n--- 6. Domain Package Exports ---")


def test_domain_exports():
    from agents.domain import CircuitAgent, MetabolicEngAgent, PartsAgent, DBTLAgent
    agents = [CircuitAgent, MetabolicEngAgent, PartsAgent, DBTLAgent]
    for a in agents:
        assert hasattr(a, "agent_name")
        assert hasattr(a, "run")


test("Domain package exports all 4 synbio agents", test_domain_exports)

# ============================================================
# Test 7: Agent ClassVar Fields
# ============================================================
print("\n--- 7. Agent ClassVar Fields ---")


def test_agent_classvars():
    from agents.domain.synbio import CircuitAgent, MetabolicEngAgent, PartsAgent, DBTLAgent
    agents = [CircuitAgent, MetabolicEngAgent, PartsAgent, DBTLAgent]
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
    syn_agents = ["Circuit_Agent", "Metabolic_Eng_Agent", "Parts_Agent", "DBTL_Agent"]
    for agent in syn_agents:
        assert agent in v.AVAILABLE_AGENTS, f"{agent} not in AVAILABLE_AGENTS"


test("All 4 synbio agents in AVAILABLE_AGENTS", test_validator_agents)

# ============================================================
# Test 9: Validator VALID_INTENTS
# ============================================================
print("\n--- 9. Validator VALID_INTENTS ---")


def test_validator_intents():
    from stories.validator import StoryValidator
    v = StoryValidator()
    syn_intents = [
        "gene_circuit_design", "metabolic_engineering",
        "bioparts_assembly", "dbtl_cycle", "synthetic_biology",
    ]
    for intent in syn_intents:
        assert intent in v.VALID_INTENTS, f"{intent} not in VALID_INTENTS"


test("SYN intents in VALID_INTENTS", test_validator_intents)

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
    ]
    registered = list(ToolRegistry._agents.keys())
    for agent in previous_agents:
        assert agent in registered, f"Regression: {agent} missing from ToolRegistry"
    print(f"    (All {len(previous_agents)} previous + 4 synbio = {len(registered)} total)")


test("All previous agents still registered", test_regression)

# ============================================================
# Summary
# ============================================================
print("\n" + "=" * 60)
print(f"Phase 13 Integration Tests - {passed}/{total} PASSED" +
      (f", {failed} FAILED" if failed else ""))
print("=" * 60)

sys.exit(1 if failed else 0)

"""Phase 12 Integration Tests - Microbiome Domain Agents (4개)"""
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
print("Phase 12: Microbiome Domain Agent Tests")
print("=" * 60)

# ============================================================
# Test 1: Agent Import
# ============================================================
print("\n--- 1. Agent Import ---")


def test_microbiome_import():
    from agents.domain.microbiome.microbiome_agent import MicrobiomeAgent
    assert MicrobiomeAgent.agent_name == "Microbiome_Agent"
    assert MicrobiomeAgent.category == "domain"


def test_taxonomy_import():
    from agents.domain.microbiome.taxonomy_agent import TaxonomyAgent
    assert TaxonomyAgent.agent_name == "Taxonomy_Agent"
    assert TaxonomyAgent.category == "domain"


def test_metabolome_import():
    from agents.domain.microbiome.metabolome_agent import MetabolomeAgent
    assert MetabolomeAgent.agent_name == "Metabolome_Agent"
    assert MetabolomeAgent.category == "domain"


def test_host_interaction_import():
    from agents.domain.microbiome.host_interaction_agent import HostInteractionAgent
    assert HostInteractionAgent.agent_name == "Host_Interaction_Agent"
    assert HostInteractionAgent.category == "domain"


test("Microbiome_Agent import", test_microbiome_import)
test("Taxonomy_Agent import", test_taxonomy_import)
test("Metabolome_Agent import", test_metabolome_import)
test("Host_Interaction_Agent import", test_host_interaction_import)

# ============================================================
# Test 2: ToolRegistry Registration
# ============================================================
print("\n--- 2. ToolRegistry Registration ---")


def test_tool_registration():
    from agents.base.registry import ToolRegistry
    mic_agents = ["Microbiome_Agent", "Taxonomy_Agent", "Metabolome_Agent", "Host_Interaction_Agent"]
    registered = list(ToolRegistry._agents.keys())
    for agent_name in mic_agents:
        assert agent_name in registered, f"{agent_name} not registered"
    print(f"    (Total registered: {len(registered)} agents)")


test("All 4 microbiome agents registered", test_tool_registration)

# ============================================================
# Test 3: Reference JSON Files
# ============================================================
print("\n--- 3. Reference JSON Data ---")

REF_DIR = Path(__file__).parent.parent / "data" / "reference" / "mic"

REF_FILES = {
    "microbiome_methods.json": 10,
    "taxonomy_databases.json": 10,
    "metabolome_methods.json": 10,
    "host_interaction_pathways.json": 10,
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
    mic_templates = [t for t in templates if t.id.startswith("MIC_")]
    assert len(mic_templates) >= 3, f"Expected >= 3 MIC templates, got {len(mic_templates)}"
    print(f"    (Total MIC templates: {len(mic_templates)})")

    new_ids = {"MIC_01", "MIC_02", "MIC_03"}
    found_ids = {t.id for t in mic_templates}
    for tid in new_ids:
        assert tid in found_ids, f"{tid} not found"


test("MIC story templates loaded (>=3)", test_story_loading)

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

    mic_templates = [t for t in templates if t.id.startswith("MIC_")]
    errors = []
    for t in mic_templates:
        report = validator.validate(t)
        if not report.is_valid:
            for e in report.errors:
                errors.append(f"{t.id}: {e.code} - {e.message}")
    assert len(errors) == 0, f"Validation errors: {errors}"
    print(f"    (All {len(mic_templates)} MIC templates valid)")


test("MIC story template validation", test_story_validation)

# ============================================================
# Test 6: Domain Package Exports
# ============================================================
print("\n--- 6. Domain Package Exports ---")


def test_domain_exports():
    from agents.domain import MicrobiomeAgent, TaxonomyAgent, MetabolomeAgent, HostInteractionAgent
    agents = [MicrobiomeAgent, TaxonomyAgent, MetabolomeAgent, HostInteractionAgent]
    for a in agents:
        assert hasattr(a, "agent_name")
        assert hasattr(a, "run")


test("Domain package exports all 4 microbiome agents", test_domain_exports)

# ============================================================
# Test 7: Agent ClassVar Fields
# ============================================================
print("\n--- 7. Agent ClassVar Fields ---")


def test_agent_classvars():
    from agents.domain.microbiome import MicrobiomeAgent, TaxonomyAgent, MetabolomeAgent, HostInteractionAgent
    agents = [MicrobiomeAgent, TaxonomyAgent, MetabolomeAgent, HostInteractionAgent]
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
    mic_agents = ["Microbiome_Agent", "Taxonomy_Agent", "Metabolome_Agent", "Host_Interaction_Agent"]
    for agent in mic_agents:
        assert agent in v.AVAILABLE_AGENTS, f"{agent} not in AVAILABLE_AGENTS"


test("All 4 microbiome agents in AVAILABLE_AGENTS", test_validator_agents)

# ============================================================
# Test 9: Validator VALID_INTENTS
# ============================================================
print("\n--- 9. Validator VALID_INTENTS ---")


def test_validator_intents():
    from stories.validator import StoryValidator
    v = StoryValidator()
    mic_intents = [
        "microbiome_analysis", "metagenomics", "diversity_analysis",
        "metabolomics_analysis", "metabolite_profiling",
        "host_microbiome_interaction", "immune_modulation", "gut_barrier",
    ]
    for intent in mic_intents:
        assert intent in v.VALID_INTENTS, f"{intent} not in VALID_INTENTS"


test("MIC intents in VALID_INTENTS", test_validator_intents)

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
    ]
    registered = list(ToolRegistry._agents.keys())
    for agent in previous_agents:
        assert agent in registered, f"Regression: {agent} missing from ToolRegistry"
    print(f"    (All {len(previous_agents)} previous + 4 microbiome = {len(registered)} total)")


test("All previous agents still registered", test_regression)

# ============================================================
# Summary
# ============================================================
print("\n" + "=" * 60)
print(f"Phase 12 Integration Tests - {passed}/{total} PASSED" +
      (f", {failed} FAILED" if failed else ""))
print("=" * 60)

sys.exit(1 if failed else 0)

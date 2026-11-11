"""Phase 10 Integration Tests - Omics Domain Agents (7개)"""
import json
import sys
import os
from pathlib import Path

# 프로젝트 루트를 Python path에 추가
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


# ============================================================
# Test 1: Agent Import
# ============================================================
print("\n" + "=" * 60)
print("Phase 10: Omics Domain Agent Tests")
print("=" * 60)

print("\n--- 1. Agent Import ---")


def test_ngs_import():
    from agents.domain.omics.ngs_agent import NGSAgent
    assert NGSAgent.agent_name == "NGS_Agent"
    assert NGSAgent.category == "domain"


def test_transcriptome_import():
    from agents.domain.omics.transcriptome_agent import TranscriptomeAgent
    assert TranscriptomeAgent.agent_name == "Transcriptome_Agent"


def test_singlecell_import():
    from agents.domain.omics.singlecell_agent import SingleCellAgent
    assert SingleCellAgent.agent_name == "SingleCell_Agent"


def test_proteomics_import():
    from agents.domain.omics.proteomics_agent import ProteomicsAgent
    assert ProteomicsAgent.agent_name == "Proteomics_Agent"


def test_integration_import():
    from agents.domain.omics.integration_agent import IntegrationAgent
    assert IntegrationAgent.agent_name == "Integration_Agent"


def test_biomarker_import():
    from agents.domain.omics.biomarker_agent import BiomarkerAgent
    assert BiomarkerAgent.agent_name == "Biomarker_Agent"


def test_survival_import():
    from agents.domain.omics.survival_agent import SurvivalAgent
    assert SurvivalAgent.agent_name == "Survival_Agent"


test("NGS_Agent import", test_ngs_import)
test("Transcriptome_Agent import", test_transcriptome_import)
test("SingleCell_Agent import", test_singlecell_import)
test("Proteomics_Agent import", test_proteomics_import)
test("Integration_Agent import", test_integration_import)
test("Biomarker_Agent import", test_biomarker_import)
test("Survival_Agent import", test_survival_import)

# ============================================================
# Test 2: ToolRegistry Registration
# ============================================================
print("\n--- 2. ToolRegistry Registration ---")


def test_tool_registration():
    from agents.base.registry import ToolRegistry
    omics_agents = [
        "NGS_Agent", "Transcriptome_Agent", "SingleCell_Agent",
        "Proteomics_Agent", "Integration_Agent", "Biomarker_Agent",
        "Survival_Agent",
    ]
    registered = list(ToolRegistry._agents.keys())
    for agent_name in omics_agents:
        assert agent_name in registered, f"{agent_name} not registered in ToolRegistry"
    print(f"    (Total registered: {len(registered)} agents)")


test("All 7 omics agents registered", test_tool_registration)

# ============================================================
# Test 3: Reference JSON Files
# ============================================================
print("\n--- 3. Reference JSON Data ---")

REF_DIR = Path(__file__).parent.parent / "data" / "reference" / "omi"

REF_FILES = {
    "ngs_platforms.json": 10,
    "transcriptome_methods.json": 10,
    "singlecell_tools.json": 10,
    "proteomics_methods.json": 10,
    "integration_methods.json": 8,
    "biomarker_criteria.json": 10,
    "survival_methods.json": 8,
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
    omi_templates = [t for t in templates if t.id.startswith("OMI_")]
    assert len(omi_templates) >= 8, f"Expected >= 8 OMI templates, got {len(omi_templates)}"
    print(f"    (Total OMI templates: {len(omi_templates)})")

    # 새로 추가된 5개 확인
    new_ids = {"OMI_04", "OMI_05", "OMI_06", "OMI_07", "OMI_08"}
    found_ids = {t.id for t in omi_templates}
    for tid in new_ids:
        assert tid in found_ids, f"{tid} not found in loaded templates"


test("OMI story templates loaded (>=8)", test_story_loading)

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

    omi_templates = [t for t in templates if t.id.startswith("OMI_")]
    errors = []
    for t in omi_templates:
        report = validator.validate(t)
        if not report.is_valid:
            for e in report.errors:
                errors.append(f"{t.id}: {e.code} - {e.message}")
    assert len(errors) == 0, f"Validation errors: {errors}"
    print(f"    (All {len(omi_templates)} OMI templates valid)")


test("OMI story template validation", test_story_validation)

# ============================================================
# Test 6: Domain __init__ Exports
# ============================================================
print("\n--- 6. Domain Package Exports ---")


def test_domain_exports():
    from agents.domain import (
        NGSAgent, TranscriptomeAgent, SingleCellAgent,
        ProteomicsAgent, IntegrationAgent, BiomarkerAgent, SurvivalAgent,
    )
    agents = [NGSAgent, TranscriptomeAgent, SingleCellAgent,
              ProteomicsAgent, IntegrationAgent, BiomarkerAgent, SurvivalAgent]
    for a in agents:
        assert hasattr(a, "agent_name"), f"{a} missing agent_name"
        assert hasattr(a, "run"), f"{a} missing run method"


test("Domain package exports all 7 omics agents", test_domain_exports)

# ============================================================
# Test 7: Agent ClassVar Fields
# ============================================================
print("\n--- 7. Agent ClassVar Fields ---")


def test_agent_classvars():
    from agents.domain.omics import (
        NGSAgent, TranscriptomeAgent, SingleCellAgent,
        ProteomicsAgent, IntegrationAgent, BiomarkerAgent, SurvivalAgent,
    )
    agents = [NGSAgent, TranscriptomeAgent, SingleCellAgent,
              ProteomicsAgent, IntegrationAgent, BiomarkerAgent, SurvivalAgent]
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
    omics_agents = [
        "NGS_Agent", "Transcriptome_Agent", "SingleCell_Agent",
        "Proteomics_Agent", "Integration_Agent", "Biomarker_Agent",
        "Survival_Agent",
    ]
    for agent in omics_agents:
        assert agent in v.AVAILABLE_AGENTS, f"{agent} not in AVAILABLE_AGENTS"


test("All 7 omics agents in AVAILABLE_AGENTS", test_validator_agents)

# ============================================================
# Summary
# ============================================================
print("\n" + "=" * 60)
print(f"Phase 10 Integration Tests - {passed}/{total} PASSED" +
      (f", {failed} FAILED" if failed else ""))
print("=" * 60)

sys.exit(1 if failed else 0)

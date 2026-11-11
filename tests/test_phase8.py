"""Phase 8 Integration Tests - Immunology & Cell Therapy Domain Agents"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.base import ToolRegistry, AgentInput, AgentOutput

# Import ALL agents upfront to trigger registration
from agents.system import IntentAnalyzerAgent, StoryMatcherAgent, OrchestratorAgent, StoryGeneratorAgent
from agents.core import (
    LiteratureAgent, SequenceAgent, StructureAgent, KnowledgeAgent,
    HypothesisAgent, InferenceAgent, ProtocolAgent, RecommendationAgent,
)
from agents.domain.molecular import (
    CloningAgent, ExpressionAgent, PurificationAgent, MolDataAgent,
)
from agents.domain.immunology import (
    ImmuneCellAgent, CARDesignAgent, CytokineAgent,
    CellTherapyAgent, FlowCytometryAgent,
)


def test_imm_agent_registration():
    """5개 IMM 도메인 에이전트 ToolRegistry 등록 확인"""
    print("\n=== IMM Agent Registration Test ===")

    agents = ToolRegistry.list_agents()
    print(f"Total registered agents: {len(agents)}")

    phase8_agents = [
        "Immune_Cell_Agent",
        "CAR_Design_Agent",
        "Cytokine_Agent",
        "Cell_Therapy_Agent",
        "Flow_Cytometry_Agent",
    ]

    for agent_name in phase8_agents:
        assert agent_name in agents, f"{agent_name} not registered"
        schema = ToolRegistry.get_tool_schema(agent_name)
        assert schema is not None, f"{agent_name} schema is None"
        print(f"  ✓ {agent_name}: {schema.description[:60]}...")

    assert len(agents) >= 21, f"Expected at least 21 agents, got {len(agents)}"
    print(f"\n✓ All {len(phase8_agents)} Phase 8 agents registered (total: {len(agents)})")
    return True


def test_imm_agent_schemas():
    """에이전트 스키마 검증: category=domain, llm_model_type=balanced"""
    print("\n=== IMM Agent Schema Validation Test ===")

    phase8_agents = {
        "Immune_Cell_Agent": {"category": "domain", "llm": "balanced"},
        "CAR_Design_Agent": {"category": "domain", "llm": "balanced"},
        "Cytokine_Agent": {"category": "domain", "llm": "balanced"},
        "Cell_Therapy_Agent": {"category": "domain", "llm": "balanced"},
        "Flow_Cytometry_Agent": {"category": "domain", "llm": "balanced"},
    }

    for name, expected in phase8_agents.items():
        agent_cls = ToolRegistry._agents[name]
        assert agent_cls is not None

        assert agent_cls.category == expected["category"], \
            f"{name}: expected category={expected['category']}, got {agent_cls.category}"

        assert agent_cls.llm_model_type == expected["llm"], \
            f"{name}: expected llm={expected['llm']}, got {agent_cls.llm_model_type}"

        assert len(agent_cls.tags) > 0, f"{name}: no tags"

        print(f"  ✓ {name}: category={agent_cls.category}, llm={agent_cls.llm_model_type}, tags={agent_cls.tags}")

    print("✓ All IMM agent schemas valid")
    return True


def test_openai_anthropic_schema():
    """OpenAI/Anthropic 함수 스키마 생성 확인"""
    print("\n=== OpenAI/Anthropic Schema Generation Test ===")

    functions = ToolRegistry.get_openai_functions()
    function_names = [f["name"] for f in functions]

    phase8_names = [
        "Immune_Cell_Agent", "CAR_Design_Agent",
        "Cytokine_Agent", "Cell_Therapy_Agent", "Flow_Cytometry_Agent",
    ]

    for name in phase8_names:
        assert name in function_names, f"{name} not in OpenAI functions"

    print(f"  ✓ All Phase 8 agents in OpenAI schema ({len(functions)} total functions)")

    tools = ToolRegistry.get_anthropic_tools()
    tool_names = [t["name"] for t in tools]

    for name in phase8_names:
        assert name in tool_names, f"{name} not in Anthropic tools"

    print(f"  ✓ All Phase 8 agents in Anthropic schema ({len(tools)} total tools)")
    print("✓ Schema generation OK")
    return True


def test_imm_pseudo_data_load():
    """5개 IMM JSON 참조 데이터 로드 확인"""
    print("\n=== IMM Pseudo Data Load Test ===")

    data_dir = Path(__file__).resolve().parents[1] / "data" / "reference" / "imm"

    expected_files = {
        "immune_cell_markers.json": 10,
        "car_components.json": 10,
        "cytokine_profiles.json": 10,
        "cell_therapy_protocols.json": 5,
        "flow_panels.json": 5,
    }

    for filename, min_count in expected_files.items():
        filepath = data_dir / filename
        assert filepath.exists(), f"{filename} not found at {filepath}"

        with open(filepath, encoding="utf-8") as f:
            data = json.load(f)

        assert isinstance(data, list), f"{filename}: expected list, got {type(data)}"
        assert len(data) >= min_count, \
            f"{filename}: expected >= {min_count} items, got {len(data)}"

        assert isinstance(data[0], dict), f"{filename}: first item is not dict"

        print(f"  ✓ {filename}: {len(data)} items loaded")

    print("✓ All IMM pseudo data files loaded successfully")
    return True


def test_imm_agent_instantiation():
    """에이전트 인스턴스 생성 테스트"""
    print("\n=== IMM Agent Instantiation Test ===")

    phase8_agents = [
        "Immune_Cell_Agent", "CAR_Design_Agent",
        "Cytokine_Agent", "Cell_Therapy_Agent", "Flow_Cytometry_Agent",
    ]

    for name in phase8_agents:
        instance = ToolRegistry.get_agent_instance(name)
        assert instance is not None, f"Failed to instantiate {name}"
        assert instance.agent_name == name
        print(f"  ✓ {name} instantiated: {repr(instance)}")

    print("✓ All IMM agents instantiated successfully")
    return True


def test_imm_previous_results_collection():
    """이전 결과 수집 메서드 테스트"""
    print("\n=== IMM Previous Results Collection Test ===")

    from agents.domain.immunology.immune_cell_agent import ImmuneCellAgent

    agent = ImmuneCellAgent()

    prev1 = AgentOutput(
        agent_name="Literature_Agent",
        status="success",
        result={"articles": [{"title": "CAR-T cell therapy review"}]},
        reasoning="문헌 검색 완료",
    )
    prev2 = AgentOutput(
        agent_name="Sequence_Agent",
        status="success",
        result={"proteins": [{"name": "CD19_HUMAN", "accession": "P15391"}]},
        reasoning="서열 조회 완료",
    )
    prev_error = AgentOutput(
        agent_name="Structure_Agent",
        status="error",
        result=None,
        reasoning="구조 분석 실패",
    )

    test_input = AgentInput(
        query="NK cell profiling",
        previous_results=[prev1, prev2, prev_error],
        context={"extra_data": {"info": "test"}},
    )

    results = agent._collect_previous_results(test_input)
    assert "Literature_Agent" in results
    assert "Sequence_Agent" in results
    assert "Structure_Agent" not in results
    assert "extra_data" in results
    print(f"  ✓ Collected from {len(results)} sources: {list(results.keys())}")

    formatted = agent._format_previous_results(results)
    assert "Literature_Agent" in formatted
    assert len(formatted) > 50
    print(f"  ✓ Formatted: {len(formatted)} chars")

    empty = agent._format_previous_results({})
    assert "없음" in empty
    print(f"  ✓ Empty results handled: '{empty}'")

    print("✓ Previous results collection OK")
    return True


def test_imm_json_parsing():
    """JSON 파싱 메서드 테스트"""
    print("\n=== IMM JSON Parsing Test ===")

    from agents.domain.immunology.car_design_agent import CARDesignAgent

    agent = CARDesignAgent()

    # Case 1: 순수 JSON
    raw1 = '{"target_antigen": {"name": "CD19"}, "car_architecture": []}'
    result1 = agent._parse_json_response(raw1)
    assert "target_antigen" in result1
    print(f"  ✓ Pure JSON parsed")

    # Case 2: ```json 블록
    raw2 = 'Here is the result:\n```json\n{"target_antigen": {}, "car_architecture": []}\n```\nDone.'
    result2 = agent._parse_json_response(raw2)
    assert "target_antigen" in result2
    print(f"  ✓ Markdown JSON block parsed")

    # Case 3: ``` 블록
    raw3 = '```\n{"safety_features": {"suicide_gene": "iCasp9"}}\n```'
    result3 = agent._parse_json_response(raw3)
    assert "safety_features" in result3
    print(f"  ✓ Generic code block parsed")

    # Case 4: 텍스트 중간에 JSON
    raw4 = 'Analysis: {"target_antigen": {}} end.'
    result4 = agent._parse_json_response(raw4)
    assert "target_antigen" in result4
    print(f"  ✓ Embedded JSON parsed")

    # Case 5: 잘못된 JSON → 기본값
    raw5 = 'This is not JSON at all'
    result5 = agent._parse_json_response(raw5)
    assert isinstance(result5, dict)
    print(f"  ✓ Invalid JSON returns defaults")

    print("✓ JSON parsing OK")
    return True


def test_imm_story_templates():
    """IMM_01~07 Story Template 검증"""
    print("\n=== IMM Story Templates Test ===")

    from stories import StoryRegistry

    StoryRegistry.reload()
    templates = StoryRegistry.list_all()
    print(f"Total templates: {len(templates)}")

    imm_templates = ["IMM_01", "IMM_02", "IMM_03", "IMM_04", "IMM_05", "IMM_06", "IMM_07"]

    registered = ToolRegistry.list_agents()

    for tid in imm_templates:
        template = StoryRegistry.get(tid)
        assert template is not None, f"Template {tid} not found"
        assert template.stream == "IMM"
        assert template.enabled is True

        for step in template.workflow:
            assert step.agent in registered, \
                f"{tid}: Agent '{step.agent}' not registered"

        print(f"  ✓ {tid}: {template.name} ({len(template.workflow)} steps)")

    print("✓ All IMM story templates valid")
    return True


def test_regression_phase2():
    """Phase 2 회귀 테스트"""
    print("\n=== Phase 2 Regression Test ===")

    existing_agents = [
        "Intent_Analyzer", "Story_Matcher", "Orchestrator", "Story_Generator",
        "Literature_Agent", "Sequence_Agent", "Structure_Agent", "Knowledge_Agent",
        "Hypothesis_Agent", "Inference_Agent", "Protocol_Agent", "Recommendation_Agent",
    ]

    agents = ToolRegistry.list_agents()

    for name in existing_agents:
        assert name in agents, f"Regression: {name} not registered"

    print(f"  ✓ All {len(existing_agents)} existing agents still registered")
    print("✓ Regression test OK")
    return True


def test_regression_phase7():
    """Phase 7 회귀 테스트"""
    print("\n=== Phase 7 Regression Test ===")

    phase7_agents = [
        "Cloning_Agent", "Expression_Agent",
        "Purification_Agent", "Data_Agent",
    ]

    agents = ToolRegistry.list_agents()

    for name in phase7_agents:
        assert name in agents, f"Regression: {name} not registered"
        agent_cls = ToolRegistry._agents[name]
        assert agent_cls.category == "domain"
        assert agent_cls.llm_model_type == "balanced"

    print(f"  ✓ All {len(phase7_agents)} Phase 7 agents still registered with correct schemas")
    print("✓ Phase 7 regression OK")
    return True


# === Main ===

def main():
    tests = [
        test_imm_agent_registration,
        test_imm_agent_schemas,
        test_openai_anthropic_schema,
        test_imm_pseudo_data_load,
        test_imm_agent_instantiation,
        test_imm_previous_results_collection,
        test_imm_json_parsing,
        test_imm_story_templates,
        test_regression_phase2,
        test_regression_phase7,
    ]

    passed = 0
    failed = 0
    errors = []

    print("=" * 60)
    print("Phase 8 Integration Tests - Immunology Domain Agents")
    print("=" * 60)

    for test in tests:
        try:
            if test():
                passed += 1
        except Exception as e:
            failed += 1
            errors.append((test.__name__, str(e)))
            print(f"\n✗ {test.__name__} FAILED: {e}")

    print("\n" + "=" * 60)
    print(f"Phase 8 Integration Tests - {passed}/{len(tests)} PASSED")
    if errors:
        print(f"\nFailed tests:")
        for name, error in errors:
            print(f"  ✗ {name}: {error}")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)

"""Phase 7 Integration Tests - Molecular Biology Domain Agents"""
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


def test_domain_agent_registration():
    """4개 도메인 에이전트 ToolRegistry 등록 확인"""
    print("\n=== Domain Agent Registration Test ===")

    agents = ToolRegistry.list_agents()
    print(f"Total registered agents: {len(agents)}")

    phase7_agents = [
        "Cloning_Agent",
        "Expression_Agent",
        "Purification_Agent",
        "Data_Agent",
    ]

    for agent_name in phase7_agents:
        assert agent_name in agents, f"{agent_name} not registered"
        schema = ToolRegistry.get_tool_schema(agent_name)
        assert schema is not None, f"{agent_name} schema is None"
        print(f"  ✓ {agent_name}: {schema.description[:60]}...")

    assert len(agents) >= 16, f"Expected at least 16 agents, got {len(agents)}"
    print(f"\n✓ All {len(phase7_agents)} Phase 7 agents registered (total: {len(agents)})")
    return True


def test_domain_agent_schemas():
    """에이전트 스키마 검증: category=domain, llm_model_type=balanced"""
    print("\n=== Domain Agent Schema Validation Test ===")

    phase7_agents = {
        "Cloning_Agent": {"category": "domain", "llm": "balanced"},
        "Expression_Agent": {"category": "domain", "llm": "balanced"},
        "Purification_Agent": {"category": "domain", "llm": "balanced"},
        "Data_Agent": {"category": "domain", "llm": "balanced"},
    }

    for name, expected in phase7_agents.items():
        agent_cls = ToolRegistry._agents[name]
        assert agent_cls is not None

        assert agent_cls.category == expected["category"], \
            f"{name}: expected category={expected['category']}, got {agent_cls.category}"

        assert agent_cls.llm_model_type == expected["llm"], \
            f"{name}: expected llm={expected['llm']}, got {agent_cls.llm_model_type}"

        # tags 확인
        assert len(agent_cls.tags) > 0, f"{name}: no tags"

        print(f"  ✓ {name}: category={agent_cls.category}, llm={agent_cls.llm_model_type}, tags={agent_cls.tags}")

    print("✓ All domain agent schemas valid")
    return True


def test_openai_anthropic_schema():
    """OpenAI/Anthropic 함수 스키마 생성 확인"""
    print("\n=== OpenAI/Anthropic Schema Generation Test ===")

    # OpenAI
    functions = ToolRegistry.get_openai_functions()
    function_names = [f["name"] for f in functions]

    phase7_names = [
        "Cloning_Agent", "Expression_Agent",
        "Purification_Agent", "Data_Agent",
    ]

    for name in phase7_names:
        assert name in function_names, f"{name} not in OpenAI functions"

    print(f"  ✓ All Phase 7 agents in OpenAI schema ({len(functions)} total functions)")

    # Anthropic
    tools = ToolRegistry.get_anthropic_tools()
    tool_names = [t["name"] for t in tools]

    for name in phase7_names:
        assert name in tool_names, f"{name} not in Anthropic tools"

    print(f"  ✓ All Phase 7 agents in Anthropic schema ({len(tools)} total tools)")
    print("✓ Schema generation OK")
    return True


def test_pseudo_data_load():
    """4개 JSON 참조 데이터 로드 확인"""
    print("\n=== Pseudo Data Load Test ===")

    data_dir = Path(__file__).resolve().parents[1] / "data" / "reference" / "mol"

    expected_files = {
        "vectors.json": 25,
        "expression_systems.json": 5,
        "purification_methods.json": 5,
        "characterization_methods.json": 5,
    }

    for filename, min_count in expected_files.items():
        filepath = data_dir / filename
        assert filepath.exists(), f"{filename} not found at {filepath}"

        with open(filepath, encoding="utf-8") as f:
            data = json.load(f)

        assert isinstance(data, list), f"{filename}: expected list, got {type(data)}"
        assert len(data) >= min_count, \
            f"{filename}: expected >= {min_count} items, got {len(data)}"

        # 첫 번째 항목이 dict인지 확인
        assert isinstance(data[0], dict), f"{filename}: first item is not dict"

        print(f"  ✓ {filename}: {len(data)} items loaded")

    print("✓ All pseudo data files loaded successfully")
    return True


def test_agent_instantiation():
    """에이전트 인스턴스 생성 테스트"""
    print("\n=== Agent Instantiation Test ===")

    phase7_agents = [
        "Cloning_Agent", "Expression_Agent",
        "Purification_Agent", "Data_Agent",
    ]

    for name in phase7_agents:
        instance = ToolRegistry.get_agent_instance(name)
        assert instance is not None, f"Failed to instantiate {name}"
        assert instance.agent_name == name
        print(f"  ✓ {name} instantiated: {repr(instance)}")

    print("✓ All agents instantiated successfully")
    return True


def test_previous_results_collection():
    """이전 결과 수집 메서드 테스트"""
    print("\n=== Previous Results Collection Test ===")

    from agents.domain.molecular.cloning_agent import CloningAgent

    agent = CloningAgent()

    # Mock previous results
    prev1 = AgentOutput(
        agent_name="Sequence_Agent",
        status="success",
        result={"proteins": [{"name": "BRCA1_HUMAN", "accession": "P38398"}]},
        reasoning="서열 조회 완료",
    )
    prev2 = AgentOutput(
        agent_name="Literature_Agent",
        status="success",
        result={"articles": [{"title": "BRCA1 cloning study"}]},
        reasoning="문헌 검색 완료",
    )
    prev_error = AgentOutput(
        agent_name="Structure_Agent",
        status="error",
        result=None,
        reasoning="구조 분석 실패",
    )

    test_input = AgentInput(
        query="BRCA1 클로닝",
        previous_results=[prev1, prev2, prev_error],
        context={"extra_context": {"data": "test"}},
    )

    results = agent._collect_previous_results(test_input)
    assert "Sequence_Agent" in results
    assert "Literature_Agent" in results
    assert "Structure_Agent" not in results  # error 상태 제외
    assert "extra_context" in results  # context에서도 수집
    print(f"  ✓ Collected from {len(results)} sources: {list(results.keys())}")

    # 포맷팅 테스트
    formatted = agent._format_previous_results(results)
    assert "Sequence_Agent" in formatted
    assert len(formatted) > 50
    print(f"  ✓ Formatted: {len(formatted)} chars")

    # 빈 결과
    empty = agent._format_previous_results({})
    assert "없음" in empty
    print(f"  ✓ Empty results handled: '{empty}'")

    print("✓ Previous results collection OK")
    return True


def test_json_parsing():
    """JSON 파싱 메서드 테스트"""
    print("\n=== JSON Parsing Test ===")

    from agents.domain.molecular.expression_agent import ExpressionAgent

    agent = ExpressionAgent()

    # Case 1: 순수 JSON
    raw1 = '{"expression_systems": [{"rank": 1, "system": "E. coli"}]}'
    result1 = agent._parse_json_response(raw1)
    assert "expression_systems" in result1
    print(f"  ✓ Pure JSON parsed")

    # Case 2: ```json 블록
    raw2 = 'Here is the result:\n```json\n{"expression_systems": []}\n```\nDone.'
    result2 = agent._parse_json_response(raw2)
    assert "expression_systems" in result2
    print(f"  ✓ Markdown JSON block parsed")

    # Case 3: ``` 블록 (json 미지정)
    raw3 = '```\n{"codon_optimization": {"recommendation": "test"}}\n```'
    result3 = agent._parse_json_response(raw3)
    assert "codon_optimization" in result3
    print(f"  ✓ Generic code block parsed")

    # Case 4: 텍스트 중간에 JSON
    raw4 = 'The analysis shows: {"expression_systems": []} end of analysis.'
    result4 = agent._parse_json_response(raw4)
    assert "expression_systems" in result4
    print(f"  ✓ Embedded JSON parsed")

    # Case 5: 잘못된 JSON → 기본값 반환
    raw5 = 'This is not JSON at all'
    result5 = agent._parse_json_response(raw5)
    assert isinstance(result5, dict)
    assert "expression_systems" in result5
    print(f"  ✓ Invalid JSON returns defaults")

    print("✓ JSON parsing OK")
    return True


def test_story_templates_mol09_mol10():
    """MOL_09, MOL_10 Story Template 검증"""
    print("\n=== Story Templates MOL_09, MOL_10 Test ===")

    from stories import StoryRegistry

    # Force reload to pick up updated validator with all agents
    StoryRegistry.reload()
    templates = StoryRegistry.list_all()
    print(f"Total templates: {len(templates)}")

    new_templates = ["MOL_09", "MOL_10"]

    for tid in new_templates:
        template = StoryRegistry.get(tid)
        assert template is not None, f"Template {tid} not found"
        assert template.stream == "MOL"
        assert template.enabled is True

        # 워크플로우의 에이전트가 등록되어 있는지
        registered = ToolRegistry.list_agents()
        for step in template.workflow:
            assert step.agent in registered, \
                f"{tid}: Agent '{step.agent}' not registered"

        print(f"  ✓ {tid}: {template.name} ({len(template.workflow)} steps)")

    print("✓ Story template validation OK")
    return True


def test_regression_phase2():
    """Phase 2 회귀 테스트 (기존 에이전트 등록 확인)"""
    print("\n=== Phase 2 Regression Test ===")

    # Import all existing agents
    from agents.system import IntentAnalyzerAgent, StoryMatcherAgent, OrchestratorAgent, StoryGeneratorAgent
    from agents.core import (
        LiteratureAgent, SequenceAgent, StructureAgent, KnowledgeAgent,
        HypothesisAgent, InferenceAgent, ProtocolAgent, RecommendationAgent,
    )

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


def test_regression_phase6():
    """Phase 6 회귀 테스트 (LLM-Only 에이전트 스키마)"""
    print("\n=== Phase 6 Regression Test ===")

    phase6_agents = {
        "Hypothesis_Agent": "reasoning",
        "Inference_Agent": "reasoning",
        "Protocol_Agent": "balanced",
        "Recommendation_Agent": "balanced",
    }

    for name, expected_llm in phase6_agents.items():
        agent_cls = ToolRegistry._agents[name]
        assert agent_cls.llm_model_type == expected_llm, \
            f"{name}: llm changed from {expected_llm} to {agent_cls.llm_model_type}"

    print(f"  ✓ All Phase 6 agent schemas unchanged")
    print("✓ Phase 6 regression OK")
    return True


# === Main ===

def main():
    tests = [
        test_domain_agent_registration,
        test_domain_agent_schemas,
        test_openai_anthropic_schema,
        test_pseudo_data_load,
        test_agent_instantiation,
        test_previous_results_collection,
        test_json_parsing,
        test_story_templates_mol09_mol10,
        test_regression_phase2,
        test_regression_phase6,
    ]

    passed = 0
    failed = 0
    errors = []

    print("=" * 60)
    print("Phase 7 Integration Tests - Molecular Biology Domain Agents")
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
    print(f"Phase 7 Integration Tests - {passed}/{len(tests)} PASSED")
    if errors:
        print(f"\nFailed tests:")
        for name, error in errors:
            print(f"  ✗ {name}: {error}")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)

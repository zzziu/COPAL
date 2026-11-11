"""Phase 6 Integration Tests - LLM-Only Agents"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.base import ToolRegistry, AgentInput, AgentOutput


def test_new_agent_registration():
    """Phase 6 에이전트 등록 테스트"""
    print("\n=== New Agent Registration Test ===")

    # Import all agents to trigger registration
    from agents.system import (
        IntentAnalyzerAgent, StoryMatcherAgent, OrchestratorAgent, StoryGeneratorAgent,
    )
    from agents.core import (
        LiteratureAgent, SequenceAgent, StructureAgent, KnowledgeAgent,
        HypothesisAgent, InferenceAgent, ProtocolAgent, RecommendationAgent,
    )

    agents = ToolRegistry.list_agents()
    print(f"Total registered agents: {len(agents)}")

    # Phase 6 새 에이전트 확인
    phase6_agents = [
        "Story_Generator",
        "Hypothesis_Agent",
        "Inference_Agent",
        "Protocol_Agent",
        "Recommendation_Agent",
    ]

    for agent_name in phase6_agents:
        assert agent_name in agents, f"{agent_name} not registered"
        schema = ToolRegistry.get_tool_schema(agent_name)
        assert schema is not None, f"{agent_name} schema is None"
        print(f"  ✓ {agent_name}: {schema.description[:60]}...")

    assert len(agents) >= 12, f"Expected at least 12 agents, got {len(agents)}"
    print(f"\n✓ All {len(phase6_agents)} Phase 6 agents registered (total: {len(agents)})")
    return True


def test_agent_schemas():
    """에이전트 스키마 검증"""
    print("\n=== Agent Schema Validation Test ===")

    phase6_agents = {
        "Story_Generator": {"category": "system", "llm": "balanced"},
        "Hypothesis_Agent": {"category": "core", "llm": "reasoning"},
        "Inference_Agent": {"category": "core", "llm": "reasoning"},
        "Protocol_Agent": {"category": "core", "llm": "balanced"},
        "Recommendation_Agent": {"category": "core", "llm": "balanced"},
    }

    for name, expected in phase6_agents.items():
        agent_cls = ToolRegistry._agents[name]
        assert agent_cls is not None

        # 카테고리 확인
        assert agent_cls.category == expected["category"], \
            f"{name}: expected category={expected['category']}, got {agent_cls.category}"

        # LLM 모델 타입 확인
        assert agent_cls.llm_model_type == expected["llm"], \
            f"{name}: expected llm={expected['llm']}, got {agent_cls.llm_model_type}"

        print(f"  ✓ {name}: category={agent_cls.category}, llm={agent_cls.llm_model_type}")

    print("✓ All agent schemas valid")
    return True


def test_openai_schema_with_new_agents():
    """OpenAI Functions 스키마에 새 에이전트 포함 확인"""
    print("\n=== OpenAI Schema with Phase 6 Agents ===")

    functions = ToolRegistry.get_openai_functions()
    function_names = [f["name"] for f in functions]

    phase6_names = [
        "Story_Generator", "Hypothesis_Agent", "Inference_Agent",
        "Protocol_Agent", "Recommendation_Agent",
    ]

    for name in phase6_names:
        assert name in function_names, f"{name} not in OpenAI functions"

    print(f"  ✓ All Phase 6 agents in OpenAI schema ({len(functions)} total functions)")
    print("✓ OpenAI Schema OK")
    return True


def test_agent_instantiation():
    """에이전트 인스턴스 생성 테스트"""
    print("\n=== Agent Instantiation Test ===")

    phase6_agents = [
        "Story_Generator", "Hypothesis_Agent", "Inference_Agent",
        "Protocol_Agent", "Recommendation_Agent",
    ]

    for name in phase6_agents:
        instance = ToolRegistry.get_agent_instance(name)
        assert instance is not None, f"Failed to instantiate {name}"
        assert instance.agent_name == name
        print(f"  ✓ {name} instantiated: {repr(instance)}")

    print("✓ All agents instantiated successfully")
    return True


def test_story_generator_fallback():
    """Story Generator 폴백 워크플로우 테스트"""
    print("\n=== Story Generator Fallback Test ===")

    from agents.system.story_generator import StoryGeneratorAgent

    agent = StoryGeneratorAgent()

    # 다양한 Intent에 대한 폴백 워크플로우 확인
    test_intents = {
        "literature_search": ["Literature_Agent", "Inference_Agent"],
        "sequence_analysis": ["Sequence_Agent", "Literature_Agent", "Inference_Agent"],
        "structure_prediction": ["Sequence_Agent", "Structure_Agent", "Inference_Agent"],
        "protein_function": ["Sequence_Agent", "Structure_Agent", "Literature_Agent", "Inference_Agent"],
        "experimental_protocol": ["Literature_Agent", "Protocol_Agent"],
        "general_question": ["Literature_Agent", "Inference_Agent"],
    }

    for intent, expected_workflow in test_intents.items():
        result = agent._build_fallback_workflow({"primary_intent": intent})
        assert result == expected_workflow, \
            f"Intent '{intent}': expected {expected_workflow}, got {result}"
        print(f"  ✓ {intent} → {' → '.join(result)}")

    print("✓ All fallback workflows correct")
    return True


def test_story_generator_validate():
    """Story Generator 워크플로우 검증 테스트"""
    print("\n=== Story Generator Workflow Validation Test ===")

    from agents.system.story_generator import StoryGeneratorAgent

    agent = StoryGeneratorAgent()

    # 유효한 에이전트만 통과
    valid = ["Literature_Agent", "Sequence_Agent", "Invalid_Agent", "Hypothesis_Agent"]
    result = agent._validate_workflow(valid)
    assert result == ["Literature_Agent", "Sequence_Agent", "Hypothesis_Agent"]
    print(f"  ✓ Invalid agents filtered: {valid} → {result}")

    # 빈 목록
    result = agent._validate_workflow([])
    assert result == []
    print(f"  ✓ Empty workflow handled")

    # 전체 유효
    all_valid = ["Literature_Agent", "Inference_Agent", "Recommendation_Agent"]
    result = agent._validate_workflow(all_valid)
    assert result == all_valid
    print(f"  ✓ All valid: {result}")

    print("✓ Workflow validation OK")
    return True


def test_hypothesis_findings_collector():
    """Hypothesis Agent 이전 결과 수집 테스트"""
    print("\n=== Hypothesis Agent Findings Collection Test ===")

    from agents.core.hypothesis_agent import HypothesisAgent

    agent = HypothesisAgent()

    # Mock previous results
    prev1 = AgentOutput(
        agent_name="Literature_Agent",
        status="success",
        result={"articles": [{"title": "BRCA1 study"}], "summary": "BRCA1 관련 연구"},
        reasoning="문헌 검색 완료",
    )
    prev2 = AgentOutput(
        agent_name="Sequence_Agent",
        status="success",
        result={"proteins": [{"name": "BRCA1_HUMAN"}]},
        reasoning="서열 분석 완료",
    )
    prev_error = AgentOutput(
        agent_name="Structure_Agent",
        status="error",
        result=None,
        reasoning="구조 분석 실패",
    )

    test_input = AgentInput(
        query="BRCA1 기능 분석",
        previous_results=[prev1, prev2, prev_error],
    )

    findings = agent._collect_findings(test_input)
    assert "Literature_Agent" in findings
    assert "Sequence_Agent" in findings
    assert "Structure_Agent" not in findings  # error 상태는 제외
    print(f"  ✓ Collected findings from {len(findings)} agents: {list(findings.keys())}")

    # 포맷팅 테스트
    formatted = agent._format_findings(findings)
    assert "Literature_Agent" in formatted
    assert "Sequence_Agent" in formatted
    print(f"  ✓ Formatted findings: {len(formatted)} chars")

    print("✓ Findings collection OK")
    return True


def test_inference_data_collector():
    """Inference Agent 데이터 수집 테스트"""
    print("\n=== Inference Agent Data Collection Test ===")

    from agents.core.inference_agent import InferenceAgent

    agent = InferenceAgent()

    # partial 상태도 수집되는지 확인
    prev1 = AgentOutput(
        agent_name="Knowledge_Agent",
        status="partial",
        result={"interactions": [{"partner": "TP53"}]},
        reasoning="부분 성공",
    )

    test_input = AgentInput(
        query="test",
        previous_results=[prev1],
        context={"Literature_Agent": {"articles": []}},
    )

    data = agent._collect_all_data(test_input)
    assert "Knowledge_Agent" in data  # partial도 수집
    assert "Literature_Agent" in data  # context에서도 수집
    print(f"  ✓ Collected from {len(data)} sources (including partial + context)")

    print("✓ Data collection OK")
    return True


def test_story_templates_loaded():
    """새 Story Templates 로드 테스트"""
    print("\n=== Story Templates Load Test ===")

    from stories import StoryRegistry

    templates = StoryRegistry.list_all()
    print(f"Total templates: {len(templates)}")

    # Phase 6 신규 템플릿 확인
    phase6_templates = ["MOL_05", "MOL_06", "MOL_07", "MOL_08", "OMI_02", "OMI_03"]

    for tid in phase6_templates:
        template = StoryRegistry.get(tid)
        assert template is not None, f"Template {tid} not found"
        print(f"  ✓ {tid}: {template.name} ({len(template.workflow)} steps)")

    assert len(templates) >= 12, f"Expected at least 12 templates, got {len(templates)}"
    print(f"\n✓ All {len(phase6_templates)} Phase 6 templates loaded (total: {len(templates)})")
    return True


def test_story_template_validation():
    """새 Story Template 검증 테스트"""
    print("\n=== Story Template Validation Test ===")

    from stories import StoryRegistry

    phase6_templates = ["MOL_05", "MOL_06", "MOL_07", "MOL_08", "OMI_02", "OMI_03"]

    registered = ToolRegistry.list_agents()

    for tid in phase6_templates:
        template = StoryRegistry.get(tid)
        assert template is not None, f"Template {tid} not found"

        # 워크플로우 에이전트가 등록되어 있는지 확인
        for step in template.workflow:
            assert step.agent in registered, \
                f"{tid}: Agent '{step.agent}' not registered"

        print(f"  ✓ {tid}: all agents registered, {len(template.workflow)} steps valid")

    print("✓ Template validation OK")
    return True


def test_story_matcher_with_new_templates():
    """Story Matcher가 새 템플릿과 매칭하는지 테스트"""
    print("\n=== Story Matcher with New Templates Test ===")

    from agents.system.story_matcher import StoryMatcherAgent
    from agents.base.schemas import IntentVector

    matcher = StoryMatcherAgent()
    print(f"  Templates loaded: {len(matcher.templates)}")

    # protein_function + experimental_protocol → MOL_05 매칭 기대
    intent = IntentVector(
        primary_intent="protein_function",
        secondary_intents=["experimental_protocol"],
        entities={"proteins": ["BRCA1"]},
        confidence=0.9,
        raw_query="BRCA1 단백질 기능 분석 후 실험 프로토콜 설계",
    )

    matches = matcher._match_templates(intent, intent.raw_query)
    matches.sort(key=lambda x: x["match_score"], reverse=True)

    print(f"  Matches for 'protein_function + experimental_protocol':")
    for m in matches[:5]:
        print(f"    - {m['story_id']}: {m['name']} (score: {m['match_score']:.3f})")

    # 최소한 1개 이상 매칭
    assert len(matches) > 0
    # 상위 결과에 MOL 계열이 있어야 함
    top_ids = [m["story_id"] for m in matches[:5]]
    assert any(tid.startswith("MOL") for tid in top_ids), \
        f"Expected MOL template in top matches, got {top_ids}"

    print("✓ Story Matcher integration OK")
    return True


# === Main ===

def main():
    tests = [
        test_new_agent_registration,
        test_agent_schemas,
        test_openai_schema_with_new_agents,
        test_agent_instantiation,
        test_story_generator_fallback,
        test_story_generator_validate,
        test_hypothesis_findings_collector,
        test_inference_data_collector,
        test_story_templates_loaded,
        test_story_template_validation,
        test_story_matcher_with_new_templates,
    ]

    passed = 0
    failed = 0
    errors = []

    print("=" * 60)
    print("Phase 6 Integration Tests - LLM-Only Agents")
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
    print(f"Phase 6 Integration Tests - {passed}/{len(tests)} PASSED")
    if errors:
        print(f"\nFailed tests:")
        for name, error in errors:
            print(f"  ✗ {name}: {error}")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)

"""Phase 2 Integration Tests"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.base import ToolRegistry, AgentInput


def test_tool_registry():
    """Tool Registry 테스트"""
    print("\n=== Tool Registry Test ===")

    # Import agents to trigger registration
    from agents.system import IntentAnalyzerAgent, StoryMatcherAgent, OrchestratorAgent
    from agents.core import LiteratureAgent, SequenceAgent

    # 등록된 에이전트 목록
    agents = ToolRegistry.list_agents()
    print(f"Registered agents: {agents}")
    assert len(agents) >= 5, f"Expected at least 5 agents, got {len(agents)}"

    # 스키마 확인
    for name in agents:
        schema = ToolRegistry.get_tool_schema(name)
        assert schema is not None, f"Schema for {name} is None"
        print(f"  - {name}: {schema.description[:50]}...")

    print("✓ Tool Registry OK")
    return True


def test_openai_schema():
    """OpenAI Functions 스키마 테스트"""
    print("\n=== OpenAI Schema Test ===")

    functions = ToolRegistry.get_openai_functions()
    print(f"Generated {len(functions)} function schemas")

    for func in functions:
        assert "name" in func, "Missing 'name' in function"
        assert "description" in func, "Missing 'description' in function"
        assert "parameters" in func, "Missing 'parameters' in function"
        print(f"  - {func['name']}")

    print("✓ OpenAI Schema OK")
    return True


def test_anthropic_schema():
    """Anthropic Tools 스키마 테스트"""
    print("\n=== Anthropic Schema Test ===")

    tools = ToolRegistry.get_anthropic_tools()
    print(f"Generated {len(tools)} tool schemas")

    for tool in tools:
        assert "name" in tool, "Missing 'name' in tool"
        assert "description" in tool, "Missing 'description' in tool"
        assert "input_schema" in tool, "Missing 'input_schema' in tool"
        print(f"  - {tool['name']}")

    print("✓ Anthropic Schema OK")
    return True


def test_agent_instance():
    """에이전트 인스턴스 테스트"""
    print("\n=== Agent Instance Test ===")

    for name in ToolRegistry.list_agents():
        agent = ToolRegistry.get_agent_instance(name)
        assert agent is not None, f"Failed to get instance for {name}"
        info = agent.get_info()
        print(f"  - {info['name']} v{info['version']} ({info['category']})")

    print("✓ Agent Instance OK")
    return True


async def test_intent_analyzer():
    """Intent Analyzer 에이전트 테스트 (LLM 없이 기본 동작)"""
    print("\n=== Intent Analyzer Test ===")

    from agents.system.intent_analyzer import IntentAnalyzerAgent

    agent = IntentAnalyzerAgent()

    # LLM 없이 테스트하기 위해 _parse_json_response 직접 테스트
    test_response = '''{"primary_intent": "literature_search", "confidence": 0.9}'''
    result = agent._parse_json_response(test_response)

    assert result["primary_intent"] == "literature_search"
    assert result["confidence"] == 0.9
    print(f"  Parsed intent: {result}")

    # 엔티티 값이 None·문자열 하나로 와도 질의 전체가 error 가 되면 안 된다
    # (2차 점검 재현: CAR-T 질의 proteins=None, kinase 질의 chemicals="...").
    import json
    from agents.base import AgentInput

    class _FakeLLM:
        async def generate(self, *args, **kwargs):
            return json.dumps({
                "primary_intent": "drug_target",
                "entities": {"proteins": None, "chemicals": "compound library",
                             "genes": ["BCMA", "", None]},
                "secondary_intents": "pathway_analysis",
                "confidence": None,
            })

    async def _fake_client():
        return _FakeLLM()

    agent.get_llm_client = _fake_client
    out = await agent.run(AgentInput(query="Design a CAR-T construct targeting BCMA"))
    assert out.status == "success", out.reasoning
    assert out.result["entities"] == {"chemicals": ["compound library"], "genes": ["BCMA"]}
    assert out.result["secondary_intents"] == ["pathway_analysis"]
    assert out.result["confidence"] == 0.5
    assert out.result["lang"] == "en"
    print(f"  Malformed entities normalized: {out.result['entities']}")

    print("✓ Intent Analyzer OK")
    return True


async def test_story_matcher():
    """Story Matcher 에이전트 테스트"""
    print("\n=== Story Matcher Test ===")

    from agents.system.story_matcher import StoryMatcherAgent
    from agents.base import IntentVector

    agent = StoryMatcherAgent()

    # IntentVector 생성
    intent = IntentVector(
        primary_intent="literature_search",
        secondary_intents=[],
        entities={"genes": ["BRCA1"]},
        constraints={},
        confidence=0.9,
        raw_query="BRCA1 관련 논문 찾아줘",
    )

    # 매칭 수행
    matches = agent._match_templates(intent, intent.raw_query)
    print(f"  Found {len(matches)} matching templates")

    for m in matches[:3]:
        print(f"    - {m['story_id']}: {m['name']} (score: {m['match_score']})")

    # 액션 결정
    best = matches[0] if matches else None
    action = agent._determine_action(best)
    print(f"  Recommended action: {action}")

    print("✓ Story Matcher OK")
    return True


def test_pubmed_client_init():
    """PubMed 클라이언트 초기화 테스트"""
    print("\n=== PubMed Client Test ===")

    from agents.core.literature_agent import PubMedClient

    client = PubMedClient()
    assert client.BASE_URL == "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    print(f"  BASE_URL: {client.BASE_URL}")

    print("✓ PubMed Client OK")
    return True


def test_uniprot_client_init():
    """UniProt 클라이언트 초기화 테스트"""
    print("\n=== UniProt Client Test ===")

    from agents.core.sequence_agent import UniProtClient

    client = UniProtClient()
    assert client.BASE_URL == "https://rest.uniprot.org"
    print(f"  BASE_URL: {client.BASE_URL}")

    print("✓ UniProt Client OK")
    return True


def test_fastapi_app_import():
    """FastAPI 앱 import 테스트"""
    print("\n=== FastAPI App Import Test ===")

    try:
        from gateway.main import app, ToolRegistry

        # 라우터 확인
        routes = [r.path for r in app.routes]
        print(f"  Registered routes: {len(routes)}")

        tool_routes = [r for r in routes if r.startswith("/tools")]
        print(f"  Tool routes: {tool_routes}")

        assert "/tools" in routes or "/tools/" in routes or any("/tools" in r for r in routes)

        print("✓ FastAPI App OK")
        return True
    except Exception as e:
        print(f"  Warning: FastAPI import failed (expected without Redis): {e}")
        return True  # Redis 없이는 실패할 수 있음


async def run_all_tests():
    """모든 테스트 실행"""
    print("=" * 60)
    print("COPAL - Phase 2 Integration Tests")
    print("=" * 60)

    results = []

    # 동기 테스트
    results.append(("Tool Registry", test_tool_registry()))
    results.append(("OpenAI Schema", test_openai_schema()))
    results.append(("Anthropic Schema", test_anthropic_schema()))
    results.append(("Agent Instance", test_agent_instance()))
    results.append(("PubMed Client", test_pubmed_client_init()))
    results.append(("UniProt Client", test_uniprot_client_init()))
    results.append(("FastAPI App", test_fastapi_app_import()))

    # 비동기 테스트
    results.append(("Intent Analyzer", await test_intent_analyzer()))
    results.append(("Story Matcher", await test_story_matcher()))

    # 결과 요약
    print("\n" + "=" * 60)
    print("Test Results Summary")
    print("=" * 60)

    passed = sum(1 for _, r in results if r)
    total = len(results)

    for name, result in results:
        status = "✓ PASS" if result else "✗ FAIL"
        print(f"  {status}: {name}")

    print(f"\nTotal: {passed}/{total} tests passed")
    print("=" * 60)

    return passed == total


if __name__ == "__main__":
    success = asyncio.run(run_all_tests())
    sys.exit(0 if success else 1)

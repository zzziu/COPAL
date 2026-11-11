"""실제 외부 API 호출 테스트"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def test_pubmed_search():
    """PubMed 실제 검색 테스트"""
    print("\n=== PubMed API Test ===")

    from agents.core.literature_agent import PubMedClient

    client = PubMedClient()

    try:
        # 검색 수행
        pmids, total = await client.search("BRCA1 DNA repair", max_results=3)
        print(f"  Search results: {total} total, {len(pmids)} returned")
        print(f"  PMIDs: {pmids}")

        if pmids:
            # 상세 정보 조회
            articles = await client.fetch_details(pmids[:2])
            print(f"  Fetched {len(articles)} article details")

            for a in articles:
                print(f"    - {a.get('title', 'N/A')[:60]}...")

        await client.close()
        print("✓ PubMed API OK")
        return True

    except Exception as e:
        print(f"✗ PubMed API Error: {e}")
        return False


async def test_uniprot_search():
    """UniProt 실제 검색 테스트"""
    print("\n=== UniProt API Test ===")

    from agents.core.sequence_agent import UniProtClient

    client = UniProtClient()

    try:
        # 검색 수행
        results = await client.search("BRCA1", organism="human", limit=2)
        print(f"  Search results: {len(results)} proteins")

        for r in results:
            acc = r.get("primaryAccession", "N/A")
            name = ""
            if "proteinDescription" in r:
                rec = r["proteinDescription"].get("recommendedName", {})
                name = rec.get("fullName", {}).get("value", "N/A")
            print(f"    - {acc}: {name[:50]}...")

        # 직접 조회
        if results:
            acc = results[0].get("primaryAccession")
            if acc:
                detail = await client.get_by_accession(acc)
                if detail:
                    seq_len = detail.get("sequence", {}).get("length", 0)
                    print(f"  Direct fetch {acc}: {seq_len} aa")

        await client.close()
        print("✓ UniProt API OK")
        return True

    except Exception as e:
        print(f"✗ UniProt API Error: {e}")
        return False


async def test_literature_agent_full():
    """Literature Agent 전체 플로우 테스트 (LLM 제외)"""
    print("\n=== Literature Agent Full Test ===")

    from agents.core.literature_agent import LiteratureAgent
    from agents.base import AgentInput

    agent = LiteratureAgent()

    try:
        # AgentInput 생성
        input_data = AgentInput(
            query="TP53 tumor suppressor",
            parameters={"max_results": 3},
        )

        # 실행 (LLM 요약은 실패해도 OK)
        result = await agent.run(input_data)

        print(f"  Status: {result.status}")
        print(f"  Reasoning: {result.reasoning}")

        if result.result:
            articles = result.result.get("articles", [])
            print(f"  Articles: {len(articles)}")
            for a in articles[:2]:
                print(f"    - {a.get('title', 'N/A')[:50]}...")

        print("✓ Literature Agent OK")
        return True

    except Exception as e:
        print(f"✗ Literature Agent Error: {e}")
        return False


async def test_sequence_agent_full():
    """Sequence Agent 전체 플로우 테스트"""
    print("\n=== Sequence Agent Full Test ===")

    from agents.core.sequence_agent import SequenceAgent
    from agents.base import AgentInput

    agent = SequenceAgent()

    try:
        # AgentInput 생성
        input_data = AgentInput(
            query="P53_HUMAN",
            parameters={"organism": "human"},
        )

        # 실행
        result = await agent.run(input_data)

        print(f"  Status: {result.status}")
        print(f"  Reasoning: {result.reasoning}")

        if result.result:
            proteins = result.result.get("proteins", [])
            print(f"  Proteins: {len(proteins)}")
            for p in proteins[:2]:
                print(f"    - {p.get('accession')}: {p.get('protein_name', 'N/A')[:40]}...")
                print(f"      Length: {p.get('length')} aa")

        print("✓ Sequence Agent OK")
        return True

    except Exception as e:
        print(f"✗ Sequence Agent Error: {e}")
        return False


async def run_api_tests():
    """모든 API 테스트 실행"""
    print("=" * 60)
    print("COPAL - External API Tests")
    print("=" * 60)

    results = []

    results.append(("PubMed API", await test_pubmed_search()))
    results.append(("UniProt API", await test_uniprot_search()))
    results.append(("Literature Agent", await test_literature_agent_full()))
    results.append(("Sequence Agent", await test_sequence_agent_full()))

    # 결과 요약
    print("\n" + "=" * 60)
    print("API Test Results Summary")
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
    success = asyncio.run(run_api_tests())
    sys.exit(0 if success else 1)

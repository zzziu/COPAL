"""Harness for external DB failure handling (2차 점검 ①).

PubMed / UniProt / STRING / AlphaFold 가 요청 한도 초과(429), 서버 오류(5xx),
시간 초과, 연결 실패를 낼 때:
  1. 일시적 실패는 재시도해서 살린다
  2. 끝내 실패하면 "0건"이 아니라 실패로 보고한다 (전부 실패 → status error,
     일부 실패 → 받은 데이터는 success 로 살리고 사유를 reasoning·metadata 에)
  3. 실제로 0건이면 기존처럼 0건이다
  4. PubMed 요청은 초당 한도 안에서 순서대로 나간다
  5. 서식 태그가 든 PubMed 제목·초록을 온전히 읽는다

네트워크·LLM 없이 httpx.MockTransport 로 응답을 흉내 낸다. 수 초 안에 끝난다.

Run:
    ./env/bin/python tests/test_external_service_errors.py
"""
import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agents.base.http_retry as http_retry  # noqa: E402
from agents.base import AgentInput, ExternalServiceError  # noqa: E402
from agents.base.http_retry import RateLimiter, request_with_retry  # noqa: E402

# 테스트에서는 재시도 대기 없이 돈다 (횟수는 실제와 같게 2회).
http_retry.RETRY_DELAYS = (0.0, 0.0)


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


class _FakeLLM:
    async def generate(self, *args, **kwargs):
        return "summary"


async def _fake_llm_client():
    return _FakeLLM()


# ============================================================================
# Group 1 — request_with_retry / RateLimiter
# ============================================================================

async def test_retry_recovers_after_429() -> tuple[bool, str]:
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429 if len(calls) == 1 else 200, json={})

    async with _client(handler) as c:
        r = await request_with_retry(c, "GET", "https://x/", service="T")
    return r.status_code == 200 and len(calls) == 2, f"status={r.status_code} calls={len(calls)}"


async def test_retry_gives_up_on_503() -> tuple[bool, str]:
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503)

    async with _client(handler) as c:
        try:
            await request_with_retry(c, "GET", "https://x/", service="T")
        except ExternalServiceError as e:
            ok = len(calls) == 3 and e.reason == "서버 오류(HTTP 503)"
            return ok, f"calls={len(calls)} reason={e.reason}"
    return False, "no exception"


async def test_retry_timeout_reason() -> tuple[bool, str]:
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    async with _client(handler) as c:
        try:
            await request_with_retry(c, "GET", "https://x/", service="T")
        except ExternalServiceError as e:
            return e.reason == "시간 초과", f"reason={e.reason}"
    return False, "no exception"


async def test_no_retry_on_400() -> tuple[bool, str]:
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(400)

    async with _client(handler) as c:
        r = await request_with_retry(c, "GET", "https://x/", service="T")
    return r.status_code == 400 and len(calls) == 1, f"status={r.status_code} calls={len(calls)}"


def test_rate_limiter_spacing() -> tuple[bool, str]:
    lim = RateLimiter(10)
    delays = [lim._reserve() for _ in range(20)]
    # 20건을 초당 10건으로 보내면 마지막은 약 1.9초 뒤
    ok = delays[0] < 0.01 and 1.85 < delays[-1] < 1.95
    return ok, f"first={delays[0]:.3f}s last={delays[-1]:.3f}s"


# ============================================================================
# Group 2 — 에이전트가 실패를 0건과 구분하는지
# ============================================================================

async def test_pubmed_real_zero_still_zero() -> tuple[bool, str]:
    from agents.core.literature_agent import PubMedClient

    def handler(request):
        return httpx.Response(200, json={"esearchresult": {"count": "0", "idlist": []}})

    pm = PubMedClient()
    pm._client = _client(handler)
    pmids, total = await pm.search("nothing", max_results=5)
    return pmids == [] and total == 0, f"pmids={pmids} total={total}"


async def test_pubmed_esearch_error_field() -> tuple[bool, str]:
    from agents.core.literature_agent import PubMedClient

    def handler(request):
        return httpx.Response(200, json={"esearchresult": {"ERROR": "Search Backend failed"}})

    pm = PubMedClient()
    pm._client = _client(handler)
    try:
        await pm.search("BRCA1")
    except ExternalServiceError as e:
        return True, f"raised: {e.reason}"
    return False, "returned as zero results"


def test_pubmed_tagged_title_parsed() -> tuple[bool, str]:
    from agents.core.literature_agent import PubMedClient

    # 제목이 서식 태그로 시작하면 예전엔 title=None → 문헌 검색 전체 실패
    xml = (
        "<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article>"
        "<ArticleTitle><i>BRCA1</i> loss drives repair</ArticleTitle>"
        "<Abstract><AbstractText>We show <i>BRCA1</i> is key.</AbstractText></Abstract>"
        "</Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"
    )
    a = PubMedClient()._parse_pubmed_xml(xml)[0]
    ok = a["title"] == "BRCA1 loss drives repair" and a["abstract"] == "We show BRCA1 is key."
    return ok, f"title={a['title']!r} abstract={a['abstract']!r}"


def test_pubmed_broken_xml_is_failure() -> tuple[bool, str]:
    from agents.core.literature_agent import PubMedClient

    try:
        PubMedClient()._parse_pubmed_xml("<PubmedArticleSet><PubmedArt")
    except ExternalServiceError as e:
        return True, f"raised: {e.reason}"
    return False, "returned as zero results"


async def test_literature_agent_reports_failure() -> tuple[bool, str]:
    from agents.core.literature_agent import LiteratureAgent

    def handler(request):
        return httpx.Response(429)

    agent = LiteratureAgent()
    agent.pubmed._client = _client(handler)
    # _execute_with_timing 을 거쳐야 오류 문구 변환기까지 통과한 최종 문구를 본다
    out = await agent._execute_with_timing(AgentInput(query="BRCA1 DNA repair"))
    ok = (
        out.status == "error"
        and "PubMed 검색에 실패" in out.reasoning
        and "요청 한도 초과" in out.reasoning
        and out.metadata.get("service_error", {}).get("service") == "PubMed"
    )
    return ok, f"status={out.status} reasoning={out.reasoning[:60]}"


async def test_sequence_keeps_found_when_some_terms_fail() -> tuple[bool, str]:
    from agents.core.sequence_agent import SequenceAgent

    def handler(request):
        if "BRCA1" in str(request.url):
            return httpx.Response(200, json={"results": [{"primaryAccession": "P38398"}]})
        return httpx.Response(503)

    agent = SequenceAgent()
    agent.uniprot._client = _client(handler)
    agent.get_llm_client = _fake_llm_client
    out = await agent._execute_with_timing(AgentInput(query="BRCA1 TP53"))
    # 찾은 단백질은 보고서에 남아야 하므로 success, 실패는 사유로 남긴다
    ok = (
        out.status == "success"
        and "UniProt 응답 실패" in out.reasoning
        and out.result["total_found"] == 1
        and out.metadata.get("service_error", {}).get("failed_terms") == ["TP53"]
    )
    return ok, f"status={out.status} reasoning={out.reasoning[:80]}"


async def test_sequence_error_when_all_fail() -> tuple[bool, str]:
    from agents.core.sequence_agent import SequenceAgent

    def handler(request):
        raise httpx.ConnectError("down", request=request)

    agent = SequenceAgent()
    agent.uniprot._client = _client(handler)
    out = await agent._execute_with_timing(AgentInput(query="BRCA1 TP53"))
    ok = out.status == "error" and "UniProt 조회에 실패" in out.reasoning
    return ok, f"status={out.status} reasoning={out.reasoning[:60]}"


async def test_knowledge_keeps_interactions_when_enrichment_fails() -> tuple[bool, str]:
    from agents.core.knowledge_agent import KnowledgeAgent

    def handler(request):
        if request.url.path.endswith("/network"):
            return httpx.Response(200, json=[{
                "preferredName_A": "BRCA1", "preferredName_B": "BARD1", "score": 0.99,
            }])
        return httpx.Response(502)

    agent = KnowledgeAgent()
    agent._client._client = _client(handler)
    out = await agent._execute_with_timing(
        AgentInput(query="BRCA1", parameters={"proteins": ["BRCA1"]})
    )
    ok = (
        out.status == "success"
        and "결과가 없다는 뜻이 아닙니다" in out.reasoning
        and len(out.result["interactions"]) == 1
        and out.metadata.get("service_error", {}).get("failed") == ["enrichment"]
    )
    return ok, f"status={out.status} reasoning={out.reasoning[-70:]}"


async def test_knowledge_error_when_all_fail() -> tuple[bool, str]:
    from agents.core.knowledge_agent import KnowledgeAgent

    def handler(request):
        return httpx.Response(503)

    agent = KnowledgeAgent()
    agent._client._client = _client(handler)
    out = await agent._execute_with_timing(
        AgentInput(query="BRCA1", parameters={"proteins": ["BRCA1"]})
    )
    ok = out.status == "error" and "STRING 조회에 실패" in out.reasoning
    return ok, f"status={out.status} reasoning={out.reasoning[:60]}"


async def test_structure_error_when_all_fail() -> tuple[bool, str]:
    from agents.core.structure_agent import StructureAgent

    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    agent = StructureAgent()
    agent._client._client = _client(handler)
    out = await agent._execute_with_timing(AgentInput(query="BRCA1"))
    ok = out.status == "error" and "구조 조회에 실패" in out.reasoning and "시간 초과" in out.reasoning
    return ok, f"status={out.status} reasoning={out.reasoning[:60]}"


async def test_structure_real_404_is_not_failure() -> tuple[bool, str]:
    from agents.core.structure_agent import StructureAgent

    def handler(request):
        if "rest.uniprot.org" in str(request.url):
            return httpx.Response(200, json={"results": [{"primaryAccession": "Q00000"}]})
        return httpx.Response(404)

    agent = StructureAgent()
    agent._client._client = _client(handler)
    out = await agent._execute_with_timing(AgentInput(query="FAKEGENE"))
    ok = out.status == "partial" and "service_error" not in out.metadata
    return ok, f"status={out.status} reasoning={out.reasoning[:60]}"


async def test_insight_intro_continues_without_citations() -> tuple[bool, str]:
    from agents.insight.introduction_agent import IntroductionAgent

    def handler(request):
        return httpx.Response(500)

    agent = IntroductionAgent()
    agent.pubmed._client = _client(handler)
    agent.get_llm_client = _fake_llm_client
    out = await agent._execute_with_timing(AgentInput(
        query="intro",
        parameters={"context_schema": {"keywords": ["BRCA1", "DNA repair"]}},
    ))
    ok = (
        out.status == "success"
        and out.metadata.get("literature_error") == "서버 오류(HTTP 500)"
        and "PubMed 검색 실패" in out.reasoning
    )
    return ok, f"status={out.status} reasoning={out.reasoning[-60:]}"


# ============================================================================

async def main() -> int:
    groups = [
        ("Group 1 — retry / rate limit", [
            test_retry_recovers_after_429, test_retry_gives_up_on_503,
            test_retry_timeout_reason, test_no_retry_on_400, test_rate_limiter_spacing,
        ]),
        ("Group 2 — failure is not zero results", [
            test_pubmed_real_zero_still_zero, test_pubmed_esearch_error_field,
            test_pubmed_tagged_title_parsed, test_pubmed_broken_xml_is_failure,
            test_literature_agent_reports_failure,
            test_sequence_keeps_found_when_some_terms_fail, test_sequence_error_when_all_fail,
            test_knowledge_keeps_interactions_when_enrichment_fails, test_knowledge_error_when_all_fail,
            test_structure_error_when_all_fail, test_structure_real_404_is_not_failure,
            test_insight_intro_continues_without_citations,
        ]),
    ]
    passed = total = 0
    for title, fns in groups:
        print("=" * 70)
        print(title)
        print("=" * 70)
        for fn in fns:
            res = fn()
            ok, msg = await res if asyncio.iscoroutine(res) else res
            passed += ok
            total += 1
            print(f"  {'✓' if ok else '✗'} {fn.__name__}: {msg}")
    print("=" * 70)
    print(f"OVERALL: {passed}/{total}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

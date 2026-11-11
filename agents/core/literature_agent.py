"""Literature Agent - PubMed 문헌 검색 및 요약"""
import asyncio
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import quote_plus

import httpx
from pydantic import BaseModel, Field
from loguru import logger
from agents.base.fact_common import tr

from agents.base import (
    BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel,
    ExternalServiceError, build_pubmed_query, extract_search_terms,
)
from agents.base.http_retry import NCBI_LIMITERS, request_with_retry
from config.settings import get_settings


# === Input/Output Schemas ===

class LiteratureSearchInput(BaseModel):
    """문헌 검색 입력 스키마"""

    query: str = Field(..., description="검색 쿼리 (예: 'BRCA1 DNA repair')")
    max_results: int = Field(10, description="최대 결과 수", ge=1, le=100)
    year_from: int | None = Field(None, description="시작 연도 (기본: 최근 10년)")
    year_to: int | None = Field(None, description="종료 연도 (기본: 현재)")
    sort: str = Field("relevance", description="정렬 기준 (relevance, date)")


class Article(FlexibleModel):
    """논문 정보"""

    pmid: str = Field(..., description="PubMed ID")
    title: str = Field(..., description="논문 제목")
    authors: list[str] = Field(default_factory=list, description="저자 목록")
    journal: str = Field("", description="저널명")
    year: int | None = Field(None, description="발행 연도")
    abstract: str = Field("", description="초록")
    doi: str | None = Field(None, description="DOI")
    keywords: list[str] = Field(default_factory=list, description="키워드")


class LiteratureSearchOutput(FlexibleModel):
    """문헌 검색 출력 스키마"""

    articles: list[Article] = Field(default_factory=list, description="검색된 논문 목록")
    total_count: int = Field(0, description="전체 결과 수")
    query_used: str = Field("", description="실제 사용된 검색 쿼리")
    summary: str = Field("", description="검색 결과 요약")


# === PubMed API Client ===

# NCBI 요청 한도: API 키 있으면 초당 10건, 없으면 3건. 서버 프로세스 하나에서
# Literature·Insight 의 모든 PubMedClient 가 같은 창구를 쓰도록 모듈에 둔다.
# 한도에 딱 맞추면 몰릴 때 429 가 난다 (2026-10-26 실측, 40건 연속: 10/s 재시도
# 5회, 9/s 2회, 8/s 1회, 실패는 모두 0) — 조금 낮춰 잡고 나머지는 재시도로 받는다.
# Cloning 의 NCBI 염기서열 조회와 같은 한도를 공유한다 (http_retry.NCBI_LIMITERS)
_PUBMED_LIMITERS = NCBI_LIMITERS


class PubMedClient:
    """PubMed E-utilities API 클라이언트

    검색·조회가 재시도 후에도 실패하면 ExternalServiceError 를 던진다.
    빈 결과([], 0)는 실제로 0건일 때만 돌려준다.
    """

    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or get_settings().pubmed_api_key
        self._client: httpx.AsyncClient | None = None
        self._limiter = _PUBMED_LIMITERS[bool(self.api_key)]

    async def _get(self, endpoint: str, params: dict[str, Any]) -> httpx.Response:
        client = await self._get_client()
        return await request_with_retry(
            client, "GET", f"{self.BASE_URL}/{endpoint}",
            service="PubMed", limiter=self._limiter, params=params,
        )

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=30.0, verify=False)
        return self._client

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    async def search(
        self,
        query: str,
        max_results: int = 10,
        year_from: int | None = None,
        year_to: int | None = None,
        sort: str = "relevance",
    ) -> tuple[list[str], int]:
        """
        PubMed 검색 수행

        Returns:
            (PMID 리스트, 전체 결과 수)
        """
        # 연도 필터 추가 (PubMed mindate/maxdate 파라미터 사용)
        use_date_filter = year_from is not None or year_to is not None

        params = {
            "db": "pubmed",
            "term": query,
            "retmax": max_results,
            "retmode": "json",
            "sort": sort,
        }

        if use_date_filter:
            params["datetype"] = "pdat"
            if year_from:
                params["mindate"] = f"{year_from}/01/01"
            if year_to:
                params["maxdate"] = f"{year_to}/12/31"

        if self.api_key:
            params["api_key"] = self.api_key

        try:
            response = await self._get("esearch.fcgi", params)
            response.raise_for_status()
            data = response.json()

            result = data.get("esearchresult", {})
            # NCBI 내부 장애는 200 응답 안에 ERROR 로 온다 — 0건이 아니다.
            if "ERROR" in result:
                logger.error(f"PubMed search error: {result['ERROR']}")
                raise ExternalServiceError("PubMed", "서버 오류")
            pmids = result.get("idlist", [])
            total = int(result.get("count", 0))

            return pmids, total

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"PubMed search error: {e}")
            return [], 0

    async def fetch_details(self, pmids: list[str]) -> list[dict[str, Any]]:
        """
        PMID로 논문 상세 정보 조회

        Returns:
            논문 정보 리스트
        """
        if not pmids:
            return []

        params = {
            "db": "pubmed",
            "id": ",".join(pmids),
            "retmode": "xml",
        }

        if self.api_key:
            params["api_key"] = self.api_key

        try:
            response = await self._get("efetch.fcgi", params)
            response.raise_for_status()

            # XML 파싱
            articles = self._parse_pubmed_xml(response.text)
            return articles

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"PubMed fetch error: {e}")
            return []

    @staticmethod
    def _full_text(elem: ET.Element | None) -> str:
        """요소 안의 글자를 태그째 이어 붙인다.

        제목·초록에는 <i>BRCA1</i>, <sup>2+</sup> 같은 서식 태그가 들어온다.
        elem.text 는 첫 태그 앞까지만 돌려줘서, 제목이 태그로 시작하면 None 이
        되어 Article 검증이 문헌 검색 전체를 실패시켰고 초록은 중간에서 잘렸다.
        """
        if elem is None:
            return ""
        return "".join(elem.itertext()).strip()

    def _parse_pubmed_xml(self, xml_text: str) -> list[dict[str, Any]]:
        """PubMed XML 응답 파싱"""
        articles = []

        try:
            root = ET.fromstring(xml_text)

            for article_elem in root.findall(".//PubmedArticle"):
                article = {}

                # PMID
                pmid_elem = article_elem.find(".//PMID")
                article["pmid"] = pmid_elem.text if pmid_elem is not None else ""

                # 제목
                article["title"] = self._full_text(article_elem.find(".//ArticleTitle"))

                # 저널
                journal_elem = article_elem.find(".//Journal/Title")
                article["journal"] = journal_elem.text if journal_elem is not None else ""

                # 연도
                year_elem = article_elem.find(".//PubDate/Year")
                if year_elem is not None and year_elem.text:
                    article["year"] = int(year_elem.text)
                else:
                    article["year"] = None

                # 저자
                authors = []
                for author_elem in article_elem.findall(".//Author"):
                    lastname = author_elem.find("LastName")
                    forename = author_elem.find("ForeName")
                    if lastname is not None:
                        name = lastname.text or ""
                        if forename is not None and forename.text:
                            name = f"{forename.text} {name}"
                        authors.append(name)
                article["authors"] = authors

                # 초록
                abstract_parts = []
                for abstract_elem in article_elem.findall(".//AbstractText"):
                    text = self._full_text(abstract_elem)
                    if text:
                        abstract_parts.append(text)
                article["abstract"] = " ".join(abstract_parts)

                # DOI
                for id_elem in article_elem.findall(".//ArticleId"):
                    if id_elem.get("IdType") == "doi":
                        article["doi"] = id_elem.text
                        break

                # 키워드
                keywords = []
                for kw_elem in article_elem.findall(".//Keyword"):
                    text = self._full_text(kw_elem)
                    if text:
                        keywords.append(text)
                article["keywords"] = keywords

                articles.append(article)

        except ET.ParseError as e:
            # 깨진 응답을 0건으로 보고하지 않는다
            logger.error(f"XML parse error: {e}")
            raise ExternalServiceError("PubMed", "응답 형식 오류")

        return articles


@ToolRegistry.register
class LiteratureAgent(BaseAgent):
    """
    PubMed 문헌 검색 및 요약 에이전트

    - PubMed API를 통한 문헌 검색
    - 검색 결과 요약 (LLM 사용)
    - 연도, 정렬 등 필터 지원
    """

    agent_name: ClassVar[str] = "Literature_Agent"
    description: ClassVar[str] = "PubMed: 생물학 논문을 검색하고 요약합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["literature", "pubmed", "search", "summarization"]

    # 요약 생성용 균형 모델 (gemma3:12b)
    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = LiteratureSearchInput
    output_schema: ClassVar = LiteratureSearchOutput

    def __init__(self):
        super().__init__()
        self.pubmed = PubMedClient()

    async def run(self, input: AgentInput) -> AgentOutput:
        """
        문헌 검색 수행

        Args:
            input: AgentInput with query

        Returns:
            AgentOutput with search results and summary
        """
        raw_query = input.query
        params = input.parameters

        max_results = params.get("max_results", 10)
        default_year_from = datetime.now().year - 10
        year_from = params.get("year_from", default_year_from)
        # NCBI esearch 는 datetype 과 함께 범위 양끝이 모두 있어야 필터를 건다.
        # mindate 만 보내면 조용히 무시한다 (실측: mindate 단독 5,884건 =
        # 필터 없을 때와 동일, maxdate 를 더하면 3,571건). year_to 가 비어
        # 있으면 mindate 만 나가 year_from 이 통째로 무효가 되고, 그런데도
        # reasoning 은 "{year_from}~present" 로 적용된 것처럼 보고했다.
        year_to = params.get("year_to", datetime.now().year)
        sort = params.get("sort", "relevance")

        # Intent_Analyzer 엔티티에서 영문 PubMed 검색어 생성
        query = build_pubmed_query(raw_query, input.previous_results)

        logger.info(f"Searching PubMed: {query[:50]}... (raw: {raw_query[:30]})")

        try:
            await self.emit_progress(
                f"PubMed: '{query[:40]}' searching...",
                {"phase": "search", "search_query": query},
            )

            # 검색 수행
            pmids, total_count = await self.pubmed.search(
                query=query,
                max_results=max_results,
                year_from=year_from,
                year_to=year_to,
                sort=sort,
            )

            # 0건 → 더 좁은 엔티티 타입으로 정확히 1회 재시도.
            # build_pubmed_query()는 6개 타입 엔티티를 전부 공백으로 이어붙이고
            # PubMed는 연산자 없는 다중어를 사실상 AND로 좁혀 매칭하므로,
            # genes/proteins/diseases만 재추출해 상위 3개로 다시 검색한다.
            if total_count == 0:
                # include_raw_query_fallback=False 필수: 기본값(True)이면
                # 원본 쿼리가 영어일 때 그 안의 모든 영단어가 다시 추가돼
                # narrow_terms가 1차 쿼리와 같아지고 재시도가 발동하지 않는다.
                narrow_terms = extract_search_terms(
                    raw_query,
                    input.previous_results,
                    term_types=["genes", "proteins", "diseases"],
                    include_raw_query_fallback=False,
                )
                fallback_query = " ".join(narrow_terms[:3]) if narrow_terms else ""
                # 용어가 없거나 1차 쿼리와 동일하면 불필요한 API 호출을 하지 않음
                if fallback_query and fallback_query != query:
                    logger.info(
                        f"PubMed 0 results for '{query[:50]}' — "
                        f"retrying with narrower query: '{fallback_query[:50]}'"
                    )
                    await self.emit_progress(
                        f"No results — retrying with broader search: '{fallback_query[:40]}'",
                        {"phase": "retry", "search_query": fallback_query},
                    )
                    fb_pmids, fb_total = await self.pubmed.search(
                        query=fallback_query,
                        max_results=max_results,
                        year_from=year_from,
                        year_to=year_to,
                        sort=sort,
                    )
                    logger.info(f"Retry '{fallback_query[:50]}': {fb_total} results")
                    if fb_total > 0:
                        query, pmids, total_count = fallback_query, fb_pmids, fb_total

            logger.info(f"Found {total_count} articles, fetching {len(pmids)}")
            await self.emit_progress(
                f"Search complete: {total_count:,}found, fetching top {len(pmids)}articles...",
                {"phase": "fetch", "total_count": total_count},
            )

            # 상세 정보 조회
            article_dicts = await self.pubmed.fetch_details(pmids)

            # Article 모델로 변환
            articles = [
                Article(
                    pmid=a.get("pmid", ""),
                    title=a.get("title", ""),
                    authors=a.get("authors", []),
                    journal=a.get("journal", ""),
                    year=a.get("year"),
                    abstract=a.get("abstract", ""),
                    doi=a.get("doi"),
                    keywords=a.get("keywords", []),
                )
                for a in article_dicts
            ]

            await self.emit_progress(
                f"{len(articles)}articles parsed, generating LLM summary...",
                {"phase": "summarize", "article_count": len(articles)},
            )

            # 결과 요약 생성
            summary = await self._generate_summary(query, articles)

            output_data = LiteratureSearchOutput(
                articles=articles,
                total_count=total_count,
                query_used=query,
                summary=summary,
            )
            # result dict에 search_query 키도 추가 (UI 호환)
            result_dict = output_data.model_dump()
            result_dict["search_query"] = query

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=result_dict,
                reasoning=f"PubMed search: '{query}': {year_from}~{year_to or 'present'} {total_count} total, {len(articles)} articles reviewed",
                next_suggested_agents=["Knowledge_Agent", "Inference_Agent"],
                metadata={
                    "pmids": pmids,
                    "total_count": total_count,
                },
            )

        except ExternalServiceError as e:
            # 외부 장애를 "논문 0건"으로 보이면 연구자와 후속 에이전트가
            # "선행 연구 없음"으로 받아들인다. 실패로 보고한다.
            await self.emit_progress(
                f"PubMed search failed ({e.reason}) — this is a service error, not zero results",
                {"phase": "error", "service": "PubMed", "reason": e.reason},
            )
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=(
                    self.tr(
                        f"PubMed 검색에 실패했습니다 ({e.reason}). 논문이 없다는 뜻이 "
                    f"아니라 외부 서비스가 응답하지 못한 것이니 잠시 후 다시 시도해 주세요.",
                        f"PubMed search failed ({e.reason}). This does not mean there are no papers; "
                        f"the external service did not respond, so please try again shortly.",
                    )
                ),
                metadata={"service_error": {"service": "PubMed", "reason": e.reason}},
            )

        except Exception as e:
            logger.error(f"Literature search failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"문헌 검색 실패: {str(e)}",
                    f"Literature search failed: {str(e)}",
                ),
            )

    async def _generate_summary(self, query: str, articles: list[Article]) -> str:
        """검색 결과 요약 생성"""
        if not articles:
            return tr("검색 결과가 없습니다.", "No search results.")

        # 초록 요약용 프롬프트
        abstracts = "\n\n".join([
            f"[{a.title}] ({a.year}): {a.abstract[:500]}..."
            if len(a.abstract) > 500 else f"[{a.title}] ({a.year}): {a.abstract}"
            for a in articles[:5]  # 상위 5개만
            if a.abstract
        ])

        if not abstracts:
            return f"'{query}' 관련 {len(articles)} articles reviewed을 찾았습니다."

        prompt = f"""다음은 '{query}'에 대한 PubMed 검색 결과입니다.
주요 논문들의 내용을 2-3문장으로 간단히 요약해주세요.

{abstracts}

요약:"""

        try:
            llm_client = await self.get_llm_client()
            summary = await llm_client.generate(
                prompt=prompt,
                temperature=0.5,
                max_tokens=1500,
            )
            return summary.strip()
        except Exception as e:
            logger.warning(f"Summary generation failed: {e}")
            return f"'{query}' 관련 {len(articles)} articles reviewed을 찾았습니다."


# CLI 진입점
if __name__ == "__main__":
    LiteratureAgent.cli_main()

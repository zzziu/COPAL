"""Sequence Agent - 서열 분석 및 UniProt 조회"""
import re
from typing import Any, ClassVar

import httpx
from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, ExternalServiceError, extract_search_terms
from agents.base.http_retry import request_with_retry


# UniProt 공식 accession 포맷 정규식 (6자리 또는 10자리).
# gene명(DYNLL1, BRCA1 등)이 느슨한 휴리스틱에 걸려 get_by_accession으로
# 잘못 조회되던 문제(400 에러 로그 노이즈) 방지용.
_UNIPROT_ACCESSION_RE = re.compile(
    r"^([A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}|[OPQ][0-9][A-Z0-9]{3}[0-9])$"
)

# 생물종 이름 비교에서 빼는 일반어 — "Heartland virus" 가 "Ebola virus" 와
# "virus" 하나로 같은 종이 되지 않게 한다.
_ORGANISM_STOPWORDS = frozenset({
    "virus", "viruses", "strain", "isolate", "protein", "proteins", "gene", "genes",
    "type", "subtype", "human", "cell", "cells", "glycoprotein", "envelope",
})


# 학명에 나오지 않는 흔한 이름 → 학명. "human NPC1" 질의에서 Homo sapiens 를,
# "in yeast" 에서 Saccharomyces 를 질의가 가리킨 종으로 알아보게 한다.
_COMMON_ORGANISM_NAMES = {
    "human": "homo sapiens", "인간": "homo sapiens", "사람": "homo sapiens",
    "mouse": "mus musculus", "마우스": "mus musculus", "생쥐": "mus musculus",
    "rat": "rattus norvegicus", "쥐": "rattus norvegicus",
    "yeast": "saccharomyces cerevisiae", "효모": "saccharomyces cerevisiae",
    "대장균": "escherichia coli",
    "애기장대": "arabidopsis thaliana",
    "fruit fly": "drosophila melanogaster", "초파리": "drosophila melanogaster",
    "c. elegans": "caenorhabditis elegans", "예쁜꼬마선충": "caenorhabditis elegans",
    "zebrafish": "danio rerio", "제브라피쉬": "danio rerio",
}

_HANGUL_RE = re.compile(r"[가-힣ㄱ-ㆎ]")


def _organism_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _ORGANISM_STOPWORDS}


def _asked_organism_words(mention_text: str) -> set[str]:
    lowered = mention_text.lower()
    extra = " ".join(sci for common, sci in _COMMON_ORGANISM_NAMES.items()
                     if re.search(rf"(?<![a-z]){re.escape(common)}(?![a-z])", lowered))
    return _organism_words(f"{mention_text} {extra}")


def _keep_named_organisms(proteins: list[dict], mention_text: str) -> list[dict]:
    """질의가 이름을 댄 생물종의 결과만 남긴다. 그런 결과가 하나도 없으면 그대로.

    "Ebola … GP" 질의에 "GP" 로 조회하면 한타·SFTSV·Heartland 의 GP 가 섞인다.
    결과 생물종 이름이 질의 단어와 앞부분이 겹칠 때(ebola ↔ ebolavirus,
    zaire ↔ zaire) 질의가 가리킨 종으로 본다. 흔한 이름(human, yeast, 인간 …)은
    학명으로 바꿔 비교한다. 질의에 생물종이 없으면(BRCA1 등) 어떤 결과도 겹치지
    않으므로 아무것도 거르지 않고, 생물종이 비어 있는 결과는 남긴다.
    """
    asked = _asked_organism_words(mention_text)
    if not asked:
        return proteins

    def named(p: dict) -> bool:
        org = (p.get("organism") or {}).get("scientificName", "")
        if not org:
            return True
        return any(o.startswith(a) or a.startswith(o)
                   for o in _organism_words(org) for a in asked)

    kept = [p for p in proteins if named(p)]
    if kept and len(kept) < len(proteins):
        dropped = sorted({(p.get("organism") or {}).get("scientificName", "?")
                          for p in proteins if not named(p)})
        logger.info(f"Dropped {len(proteins) - len(kept)} protein(s) of organisms not in query: {dropped}")
    return kept or proteins


# === Input/Output Schemas ===

class SequenceAnalysisInput(BaseModel):
    """서열 분석 입력 스키마"""

    query: str = Field(
        ...,
        description="gene(s)/단백질 이름 또는 서열 (예: 'BRCA1', 'P38398', 'MVLSPADKTN...')",
    )
    analysis_type: str = Field(
        "info",
        description="분석 유형: info (정보 조회), domain (도메인 분석), features (기능 특징)",
    )
    organism: str | None = Field(
        None, description="생물종 (예: 'human', 'mouse')"
    )


class ProteinInfo(FlexibleModel):
    """단백질 정보"""

    accession: str = Field(..., description="UniProt Accession")
    entry_name: str = Field("", description="Entry Name")
    protein_name: str = Field("", description="단백질 이름")
    gene_names: list[str] = Field(default_factory=list, description="gene(s) 이름")
    organism: str = Field("", description="생물종")
    sequence: str = Field("", description="아미노산 서열")
    length: int = Field(0, description="서열 길이")
    function: str = Field("", description="기능 설명")
    subcellular_location: list[str] = Field(default_factory=list, description="세포 내 위치")
    domains: list[dict[str, Any]] = Field(default_factory=list, description="도메인 정보")
    # 결합·활성 부위. DrugTarget_Score 의 포켓 축이 이걸 센다 — UniProt 이
    # 갖고 있는데 요청하지 않아 비어 있었다(CDK2 결합부위 21개, EGFR 4개).
    # 기본값이 빈 리스트라 이 필드를 안 읽는 기존 소비자에는 영향이 없다.
    binding_sites: list[str] = Field(default_factory=list, description="결합 부위 (잔기 위치)")
    active_sites: list[str] = Field(default_factory=list, description="활성 부위 (잔기 위치)")
    go_terms: list[dict[str, str]] = Field(default_factory=list, description="GO terms")


class SequenceAnalysisOutput(FlexibleModel):
    """서열 분석 출력 스키마"""

    proteins: list[ProteinInfo] = Field(default_factory=list, description="단백질 정보 목록")
    total_found: int = Field(0, description="검색된 총 개수")
    analysis_summary: str = Field("", description="분석 요약")


# === UniProt API Client ===

class UniProtClient:
    """UniProt REST API 클라이언트

    서비스 장애(재시도 후에도 429/5xx/시간 초과/연결 실패)는
    ExternalServiceError 로 던진다. 잘못된 검색어나 없는 ID 는 기존처럼 빈 결과.
    """

    BASE_URL = "https://rest.uniprot.org"

    def __init__(self):
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=30.0,
                headers={"Accept": "application/json"},
                verify=False,
            )
        return self._client

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    async def search(
        self,
        query: str,
        organism: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """
        UniProt 검색

        Args:
            query: 검색어 (gene(s)명, 단백질명, accession)
            organism: 생물종 필터
            limit: 최대 결과 수

        Returns:
            검색 결과 리스트
        """
        client = await self._get_client()

        # 쿼리 구성
        search_query = query
        if organism:
            organism_map = {
                "human": "9606",
                "mouse": "10090",
                "rat": "10116",
                "yeast": "559292",
                "ecoli": "83333",
            }
            tax_id = organism_map.get(organism.lower(), organism)
            search_query = f"({query}) AND (organism_id:{tax_id})"

        params = {
            "query": search_query,
            "format": "json",
            "size": limit,
            "fields": "accession,id,protein_name,gene_names,organism_name,length,sequence,cc_function,cc_subcellular_location,ft_domain,ft_binding,ft_act_site,go",
        }

        try:
            response = await request_with_retry(
                client, "GET", f"{self.BASE_URL}/uniprotkb/search",
                service="UniProt", params=params,
            )
            response.raise_for_status()
            data = response.json()

            return data.get("results", [])

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"UniProt search error: {e}")
            return []

    async def search_advanced(
        self,
        query_string: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """
        UniProt 고급 검색 (조건 기반 쿼리)

        Args:
            query_string: UniProt 쿼리 문법 문자열
                예: "(organism_id:9606) AND (length:[1 TO 300]) AND (reviewed:true)"
            limit: 최대 결과 수

        Returns:
            검색 결과 리스트
        """
        client = await self._get_client()

        params = {
            "query": query_string,
            "format": "json",
            "size": limit,
            "fields": "accession,id,protein_name,gene_names,organism_name,length,sequence,cc_function,cc_subcellular_location,ft_domain,ft_binding,ft_act_site,go",
        }

        try:
            response = await request_with_retry(
                client, "GET", f"{self.BASE_URL}/uniprotkb/search",
                service="UniProt", params=params,
            )
            response.raise_for_status()
            data = response.json()

            return data.get("results", [])

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"UniProt advanced search error: {e}")
            return []

    async def get_by_accession(self, accession: str) -> dict[str, Any] | None:
        """
        Accession으로 단백질 정보 조회

        Args:
            accession: UniProt Accession (예: P38398)

        Returns:
            단백질 정보 또는 None
        """
        client = await self._get_client()

        try:
            response = await request_with_retry(
                client, "GET", f"{self.BASE_URL}/uniprotkb/{accession}",
                service="UniProt", params={"format": "json"},
            )
            response.raise_for_status()
            return response.json()

        except ExternalServiceError:
            raise
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                logger.warning(f"Protein not found: {accession}")
            else:
                logger.error(f"UniProt fetch error: {e}")
            return None
        except Exception as e:
            logger.error(f"UniProt fetch error: {e}")
            return None


@ToolRegistry.register
class SequenceAgent(BaseAgent):
    """
    서열 분석 및 UniProt 조회 에이전트

    - UniProt 데이터베이스 검색
    - 단백질 정보 조회 (기능, 도메인, GO terms)
    - 서열 특성 분석
    """

    agent_name: ClassVar[str] = "Sequence_Agent"
    description: ClassVar[str] = "UniProt: 단백질/gene(s) 정보를 조회하고 서열을 분석합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["sequence", "uniprot", "protein", "gene"]

    # 분석 요약용 균형 모델 (gemma3:12b) - 현재는 규칙 기반 요약 사용
    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = SequenceAnalysisInput
    output_schema: ClassVar = SequenceAnalysisOutput

    def __init__(self):
        super().__init__()
        self.uniprot = UniProtClient()

    # Organism 이름 → NCBI Taxonomy ID 매핑
    _ORGANISM_MAP: ClassVar[dict[str, str]] = {
        "human": "9606",
        "mouse": "10090",
        "rat": "10116",
        "yeast": "559292",
        "ecoli": "83333",
        "e. coli": "83333",
        "arabidopsis": "3702",
        "drosophila": "7227",
        "c. elegans": "6239",
        "zebrafish": "7955",
        # 한국어 매핑
        "인간": "9606",
        "사람": "9606",
        "마우스": "10090",
        "쥐": "10116",
        "효모": "559292",
        "대장균": "83333",
        "애기장대": "3702",
        "초파리": "7227",
        "제브라피쉬": "7955",
    }

    async def run(self, input: AgentInput) -> AgentOutput:
        """
        서열 분석 수행

        Args:
            input: AgentInput with query (gene/protein name or accession)

        Returns:
            AgentOutput with protein information
        """
        query = input.query
        params = input.parameters

        organism = params.get("organism")
        analysis_type = params.get("analysis_type", "info")
        search_mode = params.get("search_mode", "standard")

        logger.info(f"Sequence analysis: {query[:50]}... (mode={search_mode})")

        try:
            if search_mode == "advanced":
                return await self._run_advanced(input, query, analysis_type)

            return await self._run_standard(input, query, organism, analysis_type)

        except ExternalServiceError as e:
            # 장애를 "단백질 없음"으로 보고하지 않는다.
            await self.emit_progress(
                f"UniProt request failed ({e.reason}) — this is a service error, not zero results",
                {"phase": "error", "service": "UniProt", "reason": e.reason},
            )
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=(
                    self.tr(
                        f"UniProt 조회에 실패했습니다 ({e.reason}). 단백질이 없다는 뜻이 "
                    f"아니라 외부 서비스가 응답하지 못한 것이니 잠시 후 다시 시도해 주세요.",
                        f"UniProt lookup failed ({e.reason}). This does not mean there is no protein; "
                        f"the external service did not respond, so please try again shortly.",
                    )
                ),
                metadata={"service_error": {"service": "UniProt", "reason": e.reason}},
            )

        except Exception as e:
            logger.error(f"Sequence analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"서열 분석 실패: {str(e)}",
                    f"Sequence analysis failed: {str(e)}",
                ),
            )

    async def _run_standard(
        self,
        input: AgentInput,
        query: str,
        organism: str | None,
        analysis_type: str,
    ) -> AgentOutput:
        """기존 표준 검색 모드"""
        # Intent_Analyzer 엔티티에서 검색어 추출
        search_terms = await self._prepare_terms(
            extract_search_terms(query, input.previous_results, gene_like_only=True))
        search_query = search_terms[0] if search_terms else query

        await self.emit_progress(
            f"UniProt: '{search_query[:30]}' querying...",
            {"phase": "search", "terms": search_terms[:5]},
        )

        proteins = []
        # 장애로 조회하지 못한 검색어. 일부만 실패하면 찾은 것은 쓰고 사유를
        # 남기며, 전부 실패해서 아무것도 없으면 error 로 보고한다.
        failed: list[tuple[str, ExternalServiceError]] = []

        # 각 검색어에 대해 조회 시도
        for term in search_terms[:5]:
            # Accession 패턴 확인 (P12345, Q9Y6K9 등) — 공식 UniProt 포맷 정규식
            is_accession = bool(_UNIPROT_ACCESSION_RE.match(term.upper()))

            try:
                if is_accession:
                    result = await self.uniprot.get_by_accession(term.upper())
                    if result:
                        proteins.append(result)
                        continue

                # gene(s)/단백질명으로 검색
                results = await self.uniprot.search(term, organism=organism, limit=3)
                proteins.extend(results)
            except ExternalServiceError as e:
                failed.append((term, e))

        # 검색어로 결과 못 찾으면 원본 쿼리 fallback.
        # 장애로 못 찾은 것이면 재검색해도 같은 서비스라 의미가 없다.
        if not proteins and not failed and search_query != query:
            results = await self.uniprot.search(query, organism=organism, limit=5)
            proteins = results

        if failed and not proteins:
            raise failed[0][1]

        # 질의가 이름을 댄 생물종만 남긴 뒤 중복 제거 (accession 기준)
        mention = f"{self._mention_text(query, input)} {' '.join(search_terms)}"
        proteins = _keep_named_organisms(proteins, mention)
        proteins = self._deduplicate_proteins(proteins, max_count=5)

        logger.info(f"Found {len(proteins)} proteins (terms: {search_terms[:3]})")
        await self.emit_progress(
            f"{len(proteins)}proteins found, parsing sequence/domain info...",
            {"phase": "parse", "count": len(proteins)},
        )

        # ProteinInfo로 변환
        protein_infos = [self._parse_protein(p) for p in proteins]

        # 분석 요약 생성
        summary = await self._generate_summary(query, protein_infos, analysis_type)

        output_data = SequenceAnalysisOutput(
            proteins=protein_infos,
            total_found=len(protein_infos),
            analysis_summary=summary,
        )

        reasoning = f"UniProt: {len(protein_infos)} protein(s) retrieved"
        metadata = {
            "accessions": [p.accession for p in protein_infos],
            "analysis_type": analysis_type,
        }
        # 일부 검색어만 실패하고 찾은 단백질이 있으면 status 는 success 로 둔다.
        # 결과 화면·종합 결론은 success 단계만 쓰므로, partial 로 내리면 실제로
        # 찾은 단백질까지 보고서에서 빠진다. 실패는 reasoning·metadata 에 남긴다.
        if failed:
            terms = ", ".join(t for t, _ in failed)
            reasoning += self.tr(
                f" — 일부 검색어({terms})는 UniProt 응답 실패"
                f"({failed[0][1].reason})로 조회하지 못했습니다",
                f" — some search terms ({terms}) could not be looked up due to a "
                f"UniProt response failure ({failed[0][1].reason})",
            )
            metadata["service_error"] = {
                "service": "UniProt", "reason": failed[0][1].reason,
                "failed_terms": [t for t, _ in failed],
            }

        return AgentOutput(
            agent_name=self.agent_name,
            status="success",
            result=output_data.model_dump(),
            reasoning=reasoning,
            next_suggested_agents=["Structure_Agent", "Knowledge_Agent"],
            metadata=metadata,
        )

    async def _run_advanced(
        self,
        input: AgentInput,
        query: str,
        analysis_type: str,
    ) -> AgentOutput:
        """조건 기반 고급 검색 모드"""
        advanced_query = self._build_advanced_query(input)

        await self.emit_progress(
            f"UniProt advanced search: {advanced_query[:60]} running...",
            {"phase": "advanced_search", "query": advanced_query},
        )

        results = await self.uniprot.search_advanced(advanced_query, limit=10)

        # 중복 제거
        proteins = self._deduplicate_proteins(results, max_count=10)

        logger.info(f"Advanced search found {len(proteins)} proteins: {advanced_query[:80]}")
        await self.emit_progress(
            f"{len(proteins)}proteins found, parsing sequence/domain info...",
            {"phase": "parse", "count": len(proteins)},
        )

        # ProteinInfo로 변환
        protein_infos = [self._parse_protein(p) for p in proteins]

        # 분석 요약 생성
        summary = await self._generate_summary(query, protein_infos, analysis_type)

        output_data = SequenceAnalysisOutput(
            proteins=protein_infos,
            total_found=len(protein_infos),
            analysis_summary=summary,
        )

        return AgentOutput(
            agent_name=self.agent_name,
            status="success",
            result=output_data.model_dump(),
            reasoning=f"UniProt advanced search: {len(protein_infos)} protein(s) found (query: {advanced_query[:80]})",
            next_suggested_agents=["Structure_Agent", "Inference_Agent"],
            metadata={
                "accessions": [p.accession for p in protein_infos],
                "analysis_type": analysis_type,
                "search_mode": "advanced",
                "advanced_query": advanced_query,
            },
        )

    def _build_advanced_query(self, input: AgentInput) -> str:
        """
        input.context 및 Intent_Analyzer 엔티티로부터 UniProt 고급 검색 쿼리를 구성합니다.

        매핑 규칙:
            organism → (organism_id:XXXX) 또는 (organism_name:X)
            max_length → (length:[1 TO {val}])
            min_length → (length:[{val} TO *])
            keyword/function → (keyword:{val})
            gene → (gene:{val})
            ec_number → (ec:{val})
            protein_name → (protein_name:{val})
            go_term → (go:{val})
            location → (cc_subcellular_location:{val})
            has_structure → (database:PDB)

        항상 (reviewed:true)를 추가하여 Swiss-Prot 검증 엔트리만 반환.
        """
        clauses: list[str] = []

        # 1. input.context에서 구조화된 조건 추출
        ctx = input.context or {}
        conditions = ctx.get("conditions", ctx)

        # 2. Intent_Analyzer 엔티티에서도 조건 추출
        entities: dict[str, Any] = {}
        for prev in input.previous_results:
            if hasattr(prev, "agent_name") and prev.agent_name == "Intent_Analyzer":
                result = prev.result if isinstance(prev.result, dict) else {}
                entities = result.get("entities", {})
                break

        # organism 처리
        organism_val = conditions.get("organism") or conditions.get("species")
        if not organism_val:
            # 엔티티에서 organisms 가져오기
            org_list = entities.get("organisms", [])
            if org_list:
                organism_val = org_list[0] if isinstance(org_list, list) else org_list

        if organism_val:
            org_lower = str(organism_val).lower().strip()
            tax_id = self._ORGANISM_MAP.get(org_lower)
            if tax_id:
                clauses.append(f"(organism_id:{tax_id})")
            else:
                clauses.append(f"(organism_name:{organism_val})")

        # 서열 길이 범위
        max_length = conditions.get("max_length")
        min_length = conditions.get("min_length")
        if max_length and min_length:
            clauses.append(f"(length:[{int(min_length)} TO {int(max_length)}])")
        elif max_length:
            clauses.append(f"(length:[1 TO {int(max_length)}])")
        elif min_length:
            clauses.append(f"(length:[{int(min_length)} TO *])")

        # gene 처리
        gene_val = conditions.get("gene")
        if not gene_val:
            gene_list = entities.get("genes", [])
            if gene_list:
                gene_val = gene_list[0] if isinstance(gene_list, list) else gene_list
        if gene_val:
            clauses.append(f"(gene:{gene_val})")

        # keyword / function
        keyword_val = conditions.get("keyword") or conditions.get("function")
        if keyword_val:
            clauses.append(f"(keyword:{keyword_val})")

        # protein_name
        protein_name_val = conditions.get("protein_name")
        if protein_name_val:
            clauses.append(f"(protein_name:{protein_name_val})")

        # ec_number
        ec_val = conditions.get("ec_number")
        if ec_val:
            ec_str = str(ec_val)
            if not ec_str.endswith("*"):
                ec_str = ec_str.rstrip(".") + ".*"
            clauses.append(f"(ec:{ec_str})")

        # go_term
        go_val = conditions.get("go_term")
        if go_val:
            clauses.append(f"(go:{go_val})")

        # subcellular location
        loc_val = conditions.get("location")
        if loc_val:
            clauses.append(f"(cc_subcellular_location:{loc_val})")

        # has_structure
        if conditions.get("has_structure"):
            clauses.append("(database:PDB)")

        # Fallback: 구조화 조건 없으면 영문 키워드에서 추출
        if not clauses:
            search_terms = extract_search_terms(input.query, input.previous_results,
                                                gene_like_only=True)
            if search_terms:
                # 첫 번째 항을 gene 또는 protein_name으로 사용
                term = search_terms[0]
                clauses.append(f"(gene:{term})")
            else:
                # 최후 fallback: 원본 쿼리에서 ASCII 단어 추출
                import re
                ascii_words = re.findall(r"[A-Za-z0-9_-]{2,}", input.query)
                if ascii_words:
                    clauses.append(f"(gene:{ascii_words[0]})")

        # 항상 Swiss-Prot 검증 엔트리만
        clauses.append("(reviewed:true)")

        return " AND ".join(clauses)

    async def _prepare_terms(self, terms: list[str]) -> list[str]:
        """UniProt 검색어를 다듬는다.

        1. 한글이 섞인 이름("Ebola virus Zaire형 GP 단백질", "분디분교")은 UniProt 에서
           0건이거나 엉뚱한 종이 나온다. 표준 영문명으로 바꾼다(실패하면 한글만 뺀다).
        2. 여러 단어로 된 구체적 이름을 먼저, "GP" 같은 짧은 기호를 나중에 조회한다.
           짧은 기호는 여러 종에 같은 이름이 있어(GP → 한타·SFTSV·Heartland) 먼저
           조회하면 결과 5개를 엉뚱한 종이 채운다. 지우지는 않는다.
        """
        hangul = [t for t in terms if _HANGUL_RE.search(t)]
        translated = await self._translate_terms(hangul) if hangul else {}
        cleaned: list[str] = []
        for t in terms:
            t = translated.get(t) or " ".join(_HANGUL_RE.sub("", t).split())
            t = re.sub(r"\s+(protein|gene)$", "", t, flags=re.IGNORECASE).strip()
            if t and t.upper() not in {c.upper() for c in cleaned}:
                cleaned.append(t)
        return sorted(cleaned, key=lambda t: 0 if " " in t else 1)

    async def _translate_terms(self, terms: list[str]) -> dict[str, str]:
        """한글이 섞인 생물학 용어 → UniProt 에서 쓰는 영문명. 실패하면 빈 dict."""
        prompt = (
            "Rewrite each biological name below as the standard English name used in UniProt "
            "(organism + protein, e.g. '에볼라 분디부교 GP 단백질' -> 'Bundibugyo ebolavirus GP'). "
            "Transliterate Korean organism or strain names to their official English spelling. "
            "Drop words like 단백질/유전자/형. Reply with JSON only: "
            '{"names": ["...", ...]} in the same order.\n\n'
            + "\n".join(f"- {t}" for t in terms)
        )
        try:
            llm = await self.get_llm_client()
            data = parse_json_response(await llm.generate(prompt=prompt, temperature=0.0)) or {}
            names = data.get("names") or []
        except Exception as e:  # 번역은 보조 단계 — 실패해도 조회는 계속한다
            logger.warning(f"Term translation failed, falling back to stripping Hangul: {e}")
            return {}
        if len(names) != len(terms):
            return {}
        out = {t: n.strip() for t, n in zip(terms, names)
               if isinstance(n, str) and n.strip() and not _HANGUL_RE.search(n)}
        if out:
            logger.info(f"Translated search terms: {out}")
        return out

    @staticmethod
    def _mention_text(query: str, input: AgentInput) -> str:
        """생물종 비교에 쓸 글: 질의 + Intent 의 단백질·유전자·질병 엔티티.

        Intent 의 organisms 는 넣지 않는다 — 병원체 질의에도 숙주(Homo sapiens)를
        적는 일이 잦아(에볼라 GP 질의 실측) 기준으로 삼기 어렵다.
        """
        parts = [query]
        for prev in input.previous_results:
            if prev.agent_name == "Intent_Analyzer" and isinstance(prev.result, dict):
                entities = prev.result.get("entities") or {}
                for key in ("proteins", "genes", "diseases"):
                    vals = entities.get(key) or []
                    parts.extend(v for v in vals if isinstance(v, str))
        return " ".join(parts)

    @staticmethod
    def _deduplicate_proteins(
        proteins: list[dict[str, Any]], max_count: int = 5
    ) -> list[dict[str, Any]]:
        """중복 제거 (accession 기준)"""
        seen: set[str] = set()
        unique: list[dict[str, Any]] = []
        for p in proteins:
            acc = p.get("primaryAccession", "")
            if acc and acc not in seen:
                seen.add(acc)
                unique.append(p)
        return unique[:max_count]

    def _parse_protein(self, data: dict[str, Any]) -> ProteinInfo:
        """UniProt API 응답을 ProteinInfo로 변환"""
        # 기본 정보
        accession = data.get("primaryAccession", "")
        entry_name = data.get("uniProtkbId", "")

        # 단백질 이름
        protein_name = ""
        if "proteinDescription" in data:
            rec_name = data["proteinDescription"].get("recommendedName", {})
            if rec_name:
                protein_name = rec_name.get("fullName", {}).get("value", "")

        # gene(s) 이름
        gene_names = []
        for gene in data.get("genes", []):
            if "geneName" in gene:
                gene_names.append(gene["geneName"].get("value", ""))

        # 생물종
        organism = ""
        if "organism" in data:
            organism = data["organism"].get("scientificName", "")

        # 서열
        sequence = ""
        length = 0
        if "sequence" in data:
            sequence = data["sequence"].get("value", "")
            length = data["sequence"].get("length", 0)

        # 기능
        function = ""
        for comment in data.get("comments", []):
            if comment.get("commentType") == "FUNCTION":
                texts = comment.get("texts", [])
                if texts:
                    function = texts[0].get("value", "")
                break

        # 세포 내 위치
        subcellular = []
        for comment in data.get("comments", []):
            if comment.get("commentType") == "SUBCELLULAR LOCATION":
                for loc in comment.get("subcellularLocations", []):
                    if "location" in loc:
                        subcellular.append(loc["location"].get("value", ""))

        # 도메인
        domains = []
        for feature in data.get("features", []):
            if feature.get("type") == "Domain":
                domains.append({
                    "name": feature.get("description", ""),
                    "start": feature.get("location", {}).get("start", {}).get("value"),
                    "end": feature.get("location", {}).get("end", {}).get("value"),
                })

        # 결합·활성 부위. 같은 features 배열을 한 번 더 훑는다 — 도메인 루프를
        # 건드리지 않으려고 따로 돈다. 위치는 "start-end" 또는 "start" 로 적고,
        # 그 문자열 하나가 부위 하나다(DrugTarget_Score 는 개수만 센다).
        binding_sites: list[str] = []
        active_sites: list[str] = []
        for feature in data.get("features", []):
            ftype = feature.get("type")
            if ftype not in ("Binding site", "Active site"):
                continue
            loc = feature.get("location", {})
            start = loc.get("start", {}).get("value")
            end = loc.get("end", {}).get("value")
            if start is None:
                continue
            label = f"{start}-{end}" if end is not None and end != start else str(start)
            (binding_sites if ftype == "Binding site" else active_sites).append(label)

        # GO terms
        go_terms = []
        for ref in data.get("uniProtKBCrossReferences", []):
            if ref.get("database") == "GO":
                go_id = ref.get("id", "")
                props = {p["key"]: p["value"] for p in ref.get("properties", [])}
                go_terms.append({
                    "id": go_id,
                    "term": props.get("GoTerm", ""),
                    "category": props.get("GoEvidenceType", ""),
                })

        return ProteinInfo(
            accession=accession,
            entry_name=entry_name,
            protein_name=protein_name,
            gene_names=gene_names,
            organism=organism,
            sequence=sequence,
            length=length,
            function=function,
            subcellular_location=subcellular,
            domains=domains,
            binding_sites=binding_sites,
            active_sites=active_sites,
            go_terms=go_terms[:10],  # 상위 10개만
        )

    async def _generate_summary(
        self,
        query: str,
        proteins: list[ProteinInfo],
        analysis_type: str,
    ) -> str:
        """분석 요약 생성"""
        if not proteins:
            return f"'{query}'에 대한 정보를 찾지 못했습니다."

        p = proteins[0]  # 첫 번째 결과로 요약

        if analysis_type == "domain":
            if p.domains:
                domain_str = ", ".join([d["name"] for d in p.domains])
                return f"{p.protein_name}: {len(p.domains)}개 도메인 ({domain_str})"
            return f"{p.protein_name}: 알려진 도메인 없음"

        elif analysis_type == "features":
            features = []
            if p.function:
                features.append(f"기능: {p.function[:100]}...")
            if p.subcellular_location:
                features.append(f"위치: {', '.join(p.subcellular_location[:3])}")
            if p.domains:
                features.append(f"도메인: {len(p.domains)}개")
            return " | ".join(features) if features else "추가 정보 없음"

        else:  # info
            return f"{p.protein_name} ({p.accession}): {p.organism}, {p.length} aa"


# CLI 진입점
if __name__ == "__main__":
    SequenceAgent.cli_main()

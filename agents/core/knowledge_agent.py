"""Knowledge Agent - STRING DB 및 생물학적 지식 통합 조회"""
import httpx
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, LLMModelType, ExternalServiceError, extract_search_terms, FlexibleModel
from agents.base.http_retry import request_with_retry


# === API Clients ===

class STRINGClient:
    """STRING Database API Client

    서비스 장애(재시도 후에도 429/5xx/시간 초과/연결 실패)는
    ExternalServiceError 로 던진다. 잘못된 요청(4xx)은 기존처럼 빈 결과.
    """

    BASE_URL = "https://string-db.org/api"
    SPECIES_HUMAN = 9606

    def __init__(self, timeout: float = 30.0):
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout, verify=False)
        return self._client

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    async def get_string_ids(self, identifiers: list[str], species: int = SPECIES_HUMAN) -> list[dict]:
        """
        Convert gene names to STRING IDs

        Args:
            identifiers: List of gene/protein names
            species: NCBI Taxonomy ID (default: human)

        Returns:
            List of STRING ID mappings
        """
        client = await self._get_client()
        url = f"{self.BASE_URL}/json/get_string_ids"

        params = {
            "identifiers": "\r".join(identifiers),
            "species": species,
            "limit": 1,  # Best match per identifier
            "caller_identity": "copal",
        }

        try:
            response = await request_with_retry(
                client, "POST", url, service="STRING", data=params,
            )
            response.raise_for_status()
            return response.json()
        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"STRING ID lookup error: {e}")
            return []

    async def get_interactions(
        self,
        proteins: list[str],
        species: int = SPECIES_HUMAN,
        required_score: int = 400,
        network_type: str = "functional",
    ) -> list[dict]:
        """
        Get protein-protein interactions from STRING

        Args:
            proteins: List of protein identifiers
            species: NCBI Taxonomy ID
            required_score: Minimum confidence score (0-1000)
            network_type: "functional" or "physical"

        Returns:
            List of interaction data
        """
        client = await self._get_client()
        url = f"{self.BASE_URL}/json/network"

        params = {
            "identifiers": "\r".join(proteins),
            "species": species,
            "required_score": required_score,
            "network_type": network_type,
            "caller_identity": "copal",
        }

        try:
            response = await request_with_retry(
                client, "POST", url, service="STRING", data=params,
            )
            response.raise_for_status()
            return response.json()
        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"STRING network error: {e}")
            return []

    async def get_functional_enrichment(
        self,
        proteins: list[str],
        species: int = SPECIES_HUMAN,
    ) -> list[dict]:
        """
        Get functional enrichment analysis

        Args:
            proteins: List of protein identifiers
            species: NCBI Taxonomy ID

        Returns:
            List of enriched terms (GO, KEGG, etc.)
        """
        client = await self._get_client()
        url = f"{self.BASE_URL}/json/enrichment"

        params = {
            "identifiers": "\r".join(proteins),
            "species": species,
            "caller_identity": "copal",
        }

        try:
            response = await request_with_retry(
                client, "POST", url, service="STRING", data=params,
            )
            response.raise_for_status()
            return response.json()
        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"STRING enrichment error: {e}")
            return []

    async def get_interaction_partners(
        self,
        protein: str,
        species: int = SPECIES_HUMAN,
        limit: int = 10,
    ) -> list[dict]:
        """
        Get top interaction partners for a protein

        Args:
            protein: Protein identifier
            species: NCBI Taxonomy ID
            limit: Maximum number of partners

        Returns:
            List of interaction partners
        """
        client = await self._get_client()
        url = f"{self.BASE_URL}/json/interaction_partners"

        params = {
            "identifiers": protein,
            "species": species,
            "limit": limit,
            "caller_identity": "copal",
        }

        try:
            response = await request_with_retry(
                client, "POST", url, service="STRING", data=params,
            )
            response.raise_for_status()
            return response.json()
        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"STRING partners error: {e}")
            return []


# === Input/Output Schemas ===

class ProteinInteraction(FlexibleModel):
    """단백질 상호작용 정보"""
    protein_a: str = Field(..., description="단백질 A")
    protein_b: str = Field(..., description="단백질 B")
    combined_score: int = Field(..., description="통합 신뢰도 점수 (0-1000)")
    experimental_score: float | None = Field(None, description="실험 증거 점수 (0-1)")
    database_score: float | None = Field(None, description="데이터베이스 증거 점수 (0-1)")
    textmining_score: float | None = Field(None, description="텍스트마이닝 점수 (0-1)")
    coexpression_score: float | None = Field(None, description="공동발현 점수 (0-1)")


class EnrichmentTerm(FlexibleModel):
    """기능 농축 분석 결과"""
    category: str = Field(..., description="카테고리 (GO, KEGG 등)")
    term: str = Field(..., description="용어 ID")
    description: str = Field(..., description="용어 설명")
    count: int = Field(..., description="해당 용어의 단백질 수")
    p_value: float = Field(..., description="p-value")
    fdr: float = Field(..., description="FDR")


class KnowledgeAgentInput(FlexibleModel):
    """Knowledge Agent 입력 스키마"""
    query: str = Field(..., description="분석할 단백질/gene(s) 목록")
    proteins: list[str] = Field(default_factory=list, description="단백질 목록")
    analysis_type: str = Field(
        "all",
        description="분석 유형: interactions, enrichment, partners, all"
    )
    min_score: int = Field(400, description="최소 상호작용 신뢰도 점수")


class KnowledgeAgentOutput(FlexibleModel):
    """Knowledge Agent 출력 스키마"""
    proteins: list[str] = Field(default_factory=list, description="분석된 단백질 목록")
    interactions: list[ProteinInteraction] = Field(
        default_factory=list, description="상호작용 목록"
    )
    enrichment: list[EnrichmentTerm] = Field(
        default_factory=list, description="기능 농축 분석 결과"
    )
    network_stats: dict[str, Any] = Field(
        default_factory=dict, description="네트워크 통계"
    )
    query: str = Field(..., description="원본 쿼리")


@ToolRegistry.register
class KnowledgeAgent(BaseAgent):
    """
    STRING DB 기반 단백질 상호작용 및 기능 분석 에이전트

    - 단백질-단백질 상호작용 네트워크 조회
    - 기능 농축 분석 (GO, KEGG)
    - 상호작용 파트너 탐색
    """

    agent_name: ClassVar[str] = "Knowledge_Agent"
    description: ClassVar[str] = "STRING DB: 단백질 상호작용 및 기능 정보를 조회합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["knowledge", "string", "ppi", "network", "go"]

    # 지식 조회는 빠른 응답 필요
    llm_model_type: ClassVar[LLMModelType] = "fast"

    input_schema: ClassVar = KnowledgeAgentInput
    output_schema: ClassVar = KnowledgeAgentOutput

    def __init__(self):
        super().__init__()
        self._client = STRINGClient()

    async def close(self) -> None:
        """리소스 정리 - httpx 클라이언트 종료"""
        await self._client.close()

    async def run(self, input: AgentInput) -> AgentOutput:
        """
        단백질 상호작용 및 기능 분석 실행

        Args:
            input: AgentInput with proteins or query

        Returns:
            AgentOutput with interaction and enrichment data
        """
        query = input.query
        proteins = input.parameters.get("proteins", [])
        analysis_type = input.parameters.get("analysis_type", "all")
        min_score = input.parameters.get("min_score", 400)

        logger.info(f"Knowledge analysis for: {query[:50]}..., type: {analysis_type}")

        # 단백질 목록 추출
        if not proteins:
            proteins = await self._extract_proteins(query, input)

        if not proteins:
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result={"proteins": [], "interactions": [], "enrichment": [],
                        "network_stats": {}, "query": query},
                reasoning="No specific protein/gene names extracted from query. "
                          "Downstream agents will continue with literature-based analysis.",
                next_suggested_agents=["Literature_Agent", "Inference_Agent"],
            )

        try:
            await self.emit_progress(
                f"STRING DB: {', '.join(proteins[:3])} interaction analysis...",
                {"phase": "query", "proteins": proteins[:5]},
            )

            interactions: list[ProteinInteraction] = []
            enrichment: list[EnrichmentTerm] = []
            network_stats: dict[str, Any] = {}
            # 장애로 받지 못한 조회. 상호작용·농축 중 하나만 실패하면 나머지는
            # 쓰고 사유를 남기며, 요청한 조회가 전부 실패하면 error 로 보고한다.
            # (status 를 partial 로 내리면 결과 화면·종합 결론이 받은 데이터까지
            # 버린다 — success 단계만 쓰기 때문)
            failed: list[tuple[str, ExternalServiceError]] = []

            if analysis_type in ["interactions", "all"]:
                # 상호작용 네트워크 조회
                try:
                    raw_interactions = await self._client.get_interactions(
                        proteins, required_score=min_score
                    )
                except ExternalServiceError as e:
                    failed.append(("interactions", e))
                    raw_interactions = []
                interactions = self._parse_interactions(raw_interactions)
                network_stats["interaction_count"] = len(interactions)

                await self.emit_progress(
                    f"PPI network: {len(interactions)}개 interactions found",
                    {"phase": "interactions", "count": len(interactions)},
                )

                # 네트워크 통계 계산
                if interactions:
                    network_stats["avg_score"] = sum(
                        i.combined_score for i in interactions
                    ) / len(interactions)
                    unique_proteins = set()
                    for i in interactions:
                        unique_proteins.add(i.protein_a)
                        unique_proteins.add(i.protein_b)
                    network_stats["unique_proteins"] = len(unique_proteins)

            if analysis_type in ["enrichment", "all"]:
                await self.emit_progress(
                    "Running functional enrichment (GO, KEGG)...",
                    {"phase": "enrichment"},
                )
                # 기능 농축 분석
                try:
                    raw_enrichment = await self._client.get_functional_enrichment(proteins)
                except ExternalServiceError as e:
                    failed.append(("enrichment", e))
                    raw_enrichment = []
                enrichment = self._parse_enrichment(raw_enrichment)
                network_stats["enrichment_terms"] = len(enrichment)

            if analysis_type == "partners":
                # 상호작용 파트너 조회 (첫 번째 단백질 기준)
                partners = await self._client.get_interaction_partners(proteins[0])
                interactions = self._parse_interactions(partners)

            requested = (
                {"interactions", "enrichment"} if analysis_type == "all"
                else {analysis_type} & {"interactions", "enrichment"}
            )
            if failed and {kind for kind, _ in failed} >= requested:
                raise failed[0][1]

            output_data = KnowledgeAgentOutput(
                proteins=proteins,
                interactions=interactions,
                enrichment=enrichment,
                network_stats=network_stats,
                query=query,
            )

            reasoning = self._generate_reasoning(output_data)
            metadata = {
                "protein_count": len(proteins),
                "interaction_count": len(interactions),
                "enrichment_count": len(enrichment),
            }
            if failed:
                kinds = ", ".join(
                    self.tr("상호작용", "interactions")
                    if kind == "interactions"
                    else self.tr("기능 농축", "functional enrichment")
                    for kind, _ in failed
                )
                reasoning += self.tr(
                    f" | {kinds} 조회는 STRING 응답 실패({failed[0][1].reason})로 "
                    f"받지 못했습니다 — 결과가 없다는 뜻이 아닙니다",
                    f" | {kinds} lookup was not retrieved due to a STRING response failure "
                    f"({failed[0][1].reason}) — this does not mean there are no results",
                )
                metadata["service_error"] = {
                    "service": "STRING", "reason": failed[0][1].reason,
                    "failed": [kind for kind, _ in failed],
                }

            return AgentOutput(
                agent_name=self.agent_name,
                status="success" if (interactions or enrichment) else "partial",
                result=output_data.model_dump(),
                reasoning=reasoning,
                next_suggested_agents=["Inference_Agent", "Literature_Agent"],
                metadata=metadata,
            )

        except ExternalServiceError as e:
            await self.emit_progress(
                f"STRING request failed ({e.reason}) — this is a service error, not zero results",
                {"phase": "error", "service": "STRING", "reason": e.reason},
            )
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=(
                    self.tr(
                        f"STRING 조회에 실패했습니다 ({e.reason}). 상호작용이 없다는 뜻이 "
                    f"아니라 외부 서비스가 응답하지 못한 것이니 잠시 후 다시 시도해 주세요.",
                        f"STRING lookup failed ({e.reason}). This does not mean there are no interactions; "
                        f"the external service did not respond, so please try again shortly.",
                    )
                ),
                metadata={"service_error": {"service": "STRING", "reason": e.reason}},
            )

        except Exception as e:
            logger.error(f"Knowledge analysis error: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"Knowledge analysis error: {str(e)}",
            )

    # 기술 용어 — 단백질/gene(s)가 아닌 것들 (STRING에 보내면 안 됨)
    _NON_GENE_TERMS: ClassVar[set[str]] = {
        "RNA-seq", "DEG", "NGS", "PCR", "CRISPR", "ChIP-seq", "ATAC-seq",
        "scRNA-seq", "WGS", "WES", "Hi-C", "FACS", "ELISA", "qPCR",
        "RNA", "DNA", "mRNA", "miRNA", "siRNA", "shRNA", "lncRNA",
        "FBA", "FVA", "DBTL", "GMP", "ADMET", "PDB", "GO", "KEGG",
    }

    # Pre-computed uppercase set for filtering
    _NON_GENE_UPPER: ClassVar[set[str]] = {t.upper() for t in _NON_GENE_TERMS}

    async def _extract_proteins(self, query: str, input: AgentInput) -> list[str]:
        """쿼리와 이전 결과에서 단백질/gene(s)명 추출 (기술 용어 필터링)

        Intent_Analyzer 가 찾은 이름은 그대로 쓰고, 질의 단어·논문 제목 약어는
        STRING 의 공식 이름과 정확히 같을 때만 쓴다. STRING 은 모르는 이름도
        추정 매핑해서(MRI→CYREN, ASIC→STOML3) 엉뚱한 단백질이 분석에 섞였고,
        후보가 많아질수록 상호작용이 줄었다(영문 BRCA1 질의 0건).
        """
        terms = extract_search_terms(query, input.previous_results, gene_like_only=True)
        filtered = [t for t in terms if t.upper() not in self._NON_GENE_UPPER]
        intent_only = [p for p in input.previous_results
                       if getattr(p, "agent_name", None) == "Intent_Analyzer"]
        trusted = {t.upper() for t in extract_search_terms(
            query, intent_only, include_raw_query_fallback=False, gene_like_only=True)}
        unverified = [t for t in filtered if t.upper() not in trusted]
        if unverified:
            try:
                mapped = await self._client.get_string_ids(unverified)
            except ExternalServiceError as e:
                # 확인하지 못하면 Intent 가 찾은 이름만 쓴다 — 추정 매핑을 피한다.
                logger.warning(f"STRING 이름 확인 실패 — Intent 엔티티만 사용: {e}")
                mapped = []
            # 공식 이름과 같거나, 숫자가 든 이름이 공식 이름의 앞부분일 때만
            # (IL23→IL23A 는 받고, 숫자 없는 약어 ROS→ROS1 은 버린다).
            exact = set()
            for m in mapped:
                q = str(m.get("queryItem", "")).upper()
                name = str(m.get("preferredName", "")).upper()
                if name == q or (any(c.isdigit() for c in q) and name.startswith(q)):
                    exact.add(q)
            filtered = [t for t in filtered if t.upper() in trusted or t.upper() in exact]
        return filtered[:20]

    def _parse_interactions(self, raw: list[dict]) -> list[ProteinInteraction]:
        """STRING 상호작용 결과 파싱"""
        interactions = []

        for item in raw:
            # STRING API returns different field names
            protein_a = item.get("preferredName_A") or item.get("stringId_A", "").split(".")[-1]
            protein_b = item.get("preferredName_B") or item.get("stringId_B", "").split(".")[-1]

            if protein_a and protein_b:
                interactions.append(ProteinInteraction(
                    protein_a=protein_a,
                    protein_b=protein_b,
                    combined_score=int(item.get("score", 0) * 1000) if item.get("score", 0) <= 1 else int(item.get("score", 0)),
                    experimental_score=item.get("escore"),
                    database_score=item.get("dscore"),
                    textmining_score=item.get("tscore"),
                    coexpression_score=item.get("ascore"),
                ))

        return interactions

    def _parse_enrichment(self, raw: list[dict]) -> list[EnrichmentTerm]:
        """STRING 농축 분석 결과 파싱"""
        enrichment = []

        for item in raw:
            try:
                enrichment.append(EnrichmentTerm(
                    category=item.get("category", "unknown"),
                    term=item.get("term", ""),
                    description=item.get("description", ""),
                    count=item.get("number_of_genes", 0),
                    p_value=float(item.get("p_value", 1.0)),
                    fdr=float(item.get("fdr", 1.0)),
                ))
            except Exception as e:
                logger.warning(f"Enrichment parsing error: {e}")

        # FDR 기준 정렬
        enrichment.sort(key=lambda x: x.fdr)
        return enrichment[:50]  # 상위 50개

    def _generate_reasoning(self, output: KnowledgeAgentOutput) -> str:
        """분석 추론 생성"""
        parts = []

        if output.proteins:
            parts.append(
                self.tr(
                    f"분석 대상 단백질: {', '.join(output.proteins[:5])}",
                    f"Proteins analyzed: {', '.join(output.proteins[:5])}",
                )
            )

        if output.interactions:
            parts.append(
                self.tr(
                    f"발견된 상호작용: {len(output.interactions)}개",
                    f"Interactions found: {len(output.interactions)}",
                )
            )
            top_interactions = sorted(
                output.interactions, key=lambda x: x.combined_score, reverse=True
            )[:3]
            for i in top_interactions:
                parts.append(f"  - {i.protein_a} ↔ {i.protein_b} (score: {i.combined_score})")

        if output.enrichment:
            parts.append(
                self.tr(
                    f"기능 농축 분석 결과: {len(output.enrichment)}개 용어",
                    f"Functional enrichment results: {len(output.enrichment)} terms",
                )
            )
            significant = [e for e in output.enrichment if e.fdr < 0.05][:3]
            for e in significant:
                parts.append(f"  - {e.category}: {e.description} (FDR: {e.fdr:.2e})")

        if not parts:
            return self.tr(
                "단백질 상호작용 또는 기능 정보를 찾을 수 없습니다.",
                "No protein interaction or functional information found.",
            )

        return " | ".join(parts)


# CLI 진입점
if __name__ == "__main__":
    KnowledgeAgent.cli_main()

"""Structure Agent - AlphaFold DB 연동 단백질 구조 분석"""
import httpx
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, LLMModelType, FlexibleModel, ExternalServiceError, extract_search_terms
from agents.base.http_retry import request_with_retry


# === API Client ===

class AlphaFoldClient:
    """AlphaFold Database API Client

    서비스 장애(재시도 후에도 429/5xx/시간 초과/연결 실패)는
    ExternalServiceError 로 던진다. 예측이 없는 단백질(404)은 기존처럼 None.
    """

    BASE_URL = "https://alphafold.ebi.ac.uk/api"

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

    async def get_prediction(self, uniprot_id: str) -> dict | None:
        """
        Get AlphaFold structure prediction for a UniProt ID

        Args:
            uniprot_id: UniProt accession (e.g., P04637)

        Returns:
            Prediction data including confidence metrics and structure URLs
        """
        client = await self._get_client()
        url = f"{self.BASE_URL}/prediction/{uniprot_id}"

        try:
            response = await request_with_retry(
                client, "GET", url, service="AlphaFold",
            )

            if response.status_code == 404:
                logger.warning(f"No AlphaFold prediction for {uniprot_id}")
                return None

            response.raise_for_status()
            data = response.json()

            # AlphaFold returns a list, get first entry
            if isinstance(data, list) and len(data) > 0:
                return data[0]
            return data

        except httpx.HTTPError as e:
            logger.error(f"AlphaFold API error for {uniprot_id}: {e}")
            return None

    async def search_by_gene(self, gene_name: str, organism: str = "HUMAN") -> list[dict]:
        """
        Search for AlphaFold structures by gene name

        Args:
            gene_name: Gene symbol (e.g., BRCA1)
            organism: Organism suffix (default: HUMAN)

        Returns:
            List of matching predictions
        """
        # AlphaFold API uses UniProt IDs, so we need to search UniProt first
        # For simplicity, we try common UniProt name patterns
        uniprot_name = f"{gene_name}_{organism}"
        client = await self._get_client()

        # Try UniProt API to get the ID
        try:
            uniprot_url = f"https://rest.uniprot.org/uniprotkb/search?query=gene:{gene_name}+AND+organism_id:9606&format=json&size=5"
            response = await request_with_retry(
                client, "GET", uniprot_url, service="UniProt",
            )

            if response.status_code != 200:
                return []

            data = response.json()
            results = []

            for entry in data.get("results", []):
                uniprot_id = entry.get("primaryAccession")
                if uniprot_id:
                    prediction = await self.get_prediction(uniprot_id)
                    if prediction:
                        # Add UniProt info
                        prediction["uniprotEntry"] = {
                            "id": uniprot_id,
                            "geneName": gene_name,
                            "proteinName": entry.get("proteinDescription", {}).get("recommendedName", {}).get("fullName", {}).get("value", ""),
                        }
                        results.append(prediction)

            return results

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error(f"Error searching AlphaFold for gene {gene_name}: {e}")
            return []


# === Input/Output Schemas ===

class StructureAgentInput(BaseModel):
    """Structure Agent 입력 스키마"""
    query: str = Field(..., description="분석할 단백질 또는 gene(s) 이름")
    uniprot_id: str | None = Field(None, description="직접 지정할 UniProt ID")
    include_pdb_url: bool = Field(True, description="PDB 파일 URL 포함 여부")


class StructureResult(FlexibleModel):
    """구조 분석 결과"""
    uniprot_id: str = Field(..., description="UniProt ID")
    gene_name: str | None = Field(None, description="gene(s) 이름")
    protein_name: str | None = Field(None, description="단백질 이름")
    organism: str | None = Field(None, description="생물종")
    plddt_score: float | None = Field(None, description="평균 pLDDT 신뢰도 점수")
    model_url: str | None = Field(None, description="AlphaFold 모델 URL")
    pdb_url: str | None = Field(None, description="PDB 파일 URL")
    cif_url: str | None = Field(None, description="CIF 파일 URL")
    pae_image_url: str | None = Field(None, description="PAE 이미지 URL")
    sequence_length: int | None = Field(None, description="서열 길이")


class StructureAgentOutput(FlexibleModel):
    """Structure Agent 출력 스키마"""
    structures: list[StructureResult] = Field(default_factory=list, description="구조 분석 결과 목록")
    total_count: int = Field(0, description="총 결과 수")
    query: str = Field(..., description="검색 쿼리")


@ToolRegistry.register
class StructureAgent(BaseAgent):
    """
    AlphaFold DB를 사용한 단백질 구조 분석 에이전트

    - UniProt ID로 구조 예측 조회
    - gene(s) 이름으로 구조 검색
    - pLDDT 신뢰도 점수 확인
    - 구조 파일 URL 제공 (PDB, CIF)
    """

    agent_name: ClassVar[str] = "Structure_Agent"
    description: ClassVar[str] = "AlphaFold DB에서 단백질 구조 예측 정보를 조회합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["structure", "alphafold", "protein", "3d"]

    # 구조 분석은 빠른 응답 필요
    llm_model_type: ClassVar[LLMModelType] = "fast"

    input_schema: ClassVar = StructureAgentInput
    output_schema: ClassVar = StructureAgentOutput

    def __init__(self):
        super().__init__()
        self._client = AlphaFoldClient()

    async def close(self) -> None:
        """리소스 정리 - httpx 클라이언트 종료"""
        await self._client.close()

    async def run(self, input: AgentInput) -> AgentOutput:
        """
        단백질 구조 정보 조회

        Args:
            input: AgentInput with query or uniprot_id

        Returns:
            AgentOutput with structure predictions
        """
        query = input.query
        uniprot_id = input.parameters.get("uniprot_id")
        include_pdb = input.parameters.get("include_pdb_url", True)

        logger.info(f"Searching AlphaFold structures for: {query[:50]}...")

        structures: list[StructureResult] = []

        try:
            await self.emit_progress(
                f"AlphaFold DB에서 구조 예측 searching...",
                {"phase": "search"},
            )

            # 장애로 조회하지 못한 유전자. 일부만 실패하면 찾은 구조는 쓰고 사유를
            # 남기며(status 는 기존 규칙대로 — partial 이면 보고서에서 빠진다),
            # 전부 실패해서 아무것도 없으면 error 로 보고한다.
            failed: list[tuple[str, ExternalServiceError]] = []

            if uniprot_id:
                # 직접 UniProt ID로 조회 — 실패하면 그대로 error 로 간다
                prediction = await self._client.get_prediction(uniprot_id)
                if prediction:
                    structures.append(self._parse_prediction(prediction, include_pdb))
            else:
                # 쿼리에서 gene(s)명/단백질명 추출
                gene_names = self._extract_gene_names(query, input)

                await self.emit_progress(
                    f"gene(s) {', '.join(gene_names[:3])} 구조 querying...",
                    {"phase": "fetch", "genes": gene_names[:5]},
                )

                for gene in gene_names[:5]:  # 최대 5개
                    try:
                        predictions = await self._client.search_by_gene(gene)
                    except ExternalServiceError as e:
                        failed.append((gene, e))
                        continue
                    for pred in predictions[:3]:  # gene(s)당 최대 3개
                        structures.append(self._parse_prediction(pred, include_pdb))

            if failed and not structures:
                raise failed[0][1]

            # 결과 없으면 쿼리 자체를 gene(s)명으로 시도
            if not structures:
                # 쿼리에서 첫 번째 단어를 gene(s)명으로 시도
                first_word = query.split()[0].upper() if query else ""
                if first_word and len(first_word) >= 2:
                    predictions = await self._client.search_by_gene(first_word)
                    for pred in predictions[:3]:
                        structures.append(self._parse_prediction(pred, include_pdb))

            output_data = StructureAgentOutput(
                structures=structures,
                total_count=len(structures),
                query=query,
            )

            reasoning = self._generate_reasoning(structures, query)
            metadata = {
                "structure_count": len(structures),
                "has_high_confidence": any(
                    s.plddt_score and s.plddt_score > 70 for s in structures
                ),
            }
            if failed:
                genes = ", ".join(g for g, _ in failed)
                err = failed[0][1]
                reasoning += self.tr(
                    f" 일부 유전자({genes})는 {err.service} 응답 실패({err.reason})로 "
                    f"조회하지 못했습니다.",
                    f" Some genes ({genes}) could not be looked up due to a "
                    f"{err.service} response failure ({err.reason}).",
                )
                metadata["service_error"] = {
                    "service": err.service, "reason": err.reason,
                    "failed_genes": [g for g, _ in failed],
                }

            return AgentOutput(
                agent_name=self.agent_name,
                status="success" if structures else "partial",
                result=output_data.model_dump(),
                reasoning=reasoning,
                next_suggested_agents=["Inference_Agent"] if structures else ["Literature_Agent"],
                metadata=metadata,
            )

        except ExternalServiceError as e:
            await self.emit_progress(
                f"{e.service} request failed ({e.reason}) — this is a service error, not zero results",
                {"phase": "error", "service": e.service, "reason": e.reason},
            )
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=(
                    self.tr(
                        f"구조 조회에 실패했습니다 ({e.service}: {e.reason}). 구조가 없다는 뜻이 "
                    f"아니라 외부 서비스가 응답하지 못한 것이니 잠시 후 다시 시도해 주세요.",
                        f"Structure lookup failed ({e.service}: {e.reason}). This does not mean there is no structure; "
                        f"the external service did not respond, so please try again shortly.",
                    )
                ),
                metadata={"service_error": {"service": e.service, "reason": e.reason}},
            )

        except Exception as e:
            logger.error(f"Structure analysis error: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"구조 분석 중 오류 발생: {str(e)}",
                    f"Error during structure analysis: {str(e)}",
                ),
            )

    def _extract_gene_names(self, query: str, input: AgentInput) -> list[str]:
        """쿼리와 이전 결과에서 gene(s)명 추출 (공통 유틸리티 사용)"""
        return extract_search_terms(query, input.previous_results, gene_like_only=True)

    def _parse_prediction(self, prediction: dict, include_pdb: bool = True) -> StructureResult:
        """AlphaFold 예측 결과 파싱"""
        uniprot_entry = prediction.get("uniprotEntry", {})

        return StructureResult(
            uniprot_id=prediction.get("uniprotAccession", uniprot_entry.get("id", "")),
            gene_name=uniprot_entry.get("geneName") or prediction.get("gene"),
            protein_name=uniprot_entry.get("proteinName") or prediction.get("uniprotDescription"),
            organism=prediction.get("organismScientificName"),
            plddt_score=prediction.get("globalMetricValue"),
            model_url=prediction.get("modelUrl"),
            pdb_url=prediction.get("pdbUrl") if include_pdb else None,
            cif_url=prediction.get("cifUrl"),
            pae_image_url=prediction.get("paeImageUrl"),
            sequence_length=prediction.get("uniprotEnd"),
        )

    def _generate_reasoning(self, structures: list[StructureResult], query: str) -> str:
        """분석 추론 생성"""
        if not structures:
            return self.tr(
                f"'{query}'에 대한 AlphaFold 구조 예측을 찾을 수 없습니다.",
                f"No AlphaFold structure prediction found for '{query}'.",
            )

        reasoning_parts = [
            self.tr(
                f"총 {len(structures)}개의 구조 예측을 찾았습니다.",
                f"Found {len(structures)} structure predictions in total.",
            )
        ]

        high_conf = [s for s in structures if s.plddt_score and s.plddt_score > 70]
        if high_conf:
            reasoning_parts.append(f"High-confidence structures: {len(high_conf)} (pLDDT > 70)")

        for s in structures[:3]:
            if s.plddt_score:
                confidence = (
                    self.tr("높음", "high")
                    if s.plddt_score > 70
                    else self.tr("중간", "medium")
                    if s.plddt_score > 50
                    else self.tr("낮음", "low")
                )
                reasoning_parts.append(
                    f"- {s.uniprot_id} ({s.gene_name or 'N/A'}): pLDDT={s.plddt_score:.1f} ({confidence})"
                )

        return " ".join(reasoning_parts)


# CLI 진입점
if __name__ == "__main__":
    StructureAgent.cli_main()

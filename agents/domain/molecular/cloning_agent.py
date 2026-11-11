"""Cloning Agent - 유전자 클로닝 전략 설계"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import db_fact_table, tr
from agents.base.ncbi_cds import (apply_to_cloning_output, cds_fact_table, collect_cds_facts,
                                  format_cds_block)
from agents.base.protein_facts import (collect_protein_facts, prepend_facts_block,
                                       selection_table, sequence_for)


# === Input/Output Schemas ===

class CloningInput(FlexibleModel):
    """Cloning Agent 입력 스키마"""

    query: str = Field(..., description="클로닝 관련 질문 또는 요청")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class VectorSelection(FlexibleModel):
    """벡터 선택 정보"""

    vector_name: str = Field("", description="추천 벡터명")
    vector_type: str = Field("", description="벡터 유형")
    promoter: str = Field("", description="프로모터")
    tag: str = Field("", description="태그 정보")
    selection_marker: str = Field("", description="선발 마커")
    rank: int = Field(0, description="추천 순위 (1 이 가장 권장)")
    reasoning: str = Field("", description="선택 근거")


class RestrictionSites(BaseModel):
    """제한효소 절단 부위"""

    enzyme_5prime: str = Field("", description="5' 제한효소")
    enzyme_3prime: str = Field("", description="3' 제한효소")
    compatible_with_vector: bool = Field(True, description="벡터 MCS 호환 여부")
    alternatives: list[str] = Field(default_factory=list, description="대안 효소 쌍")


class PrimerDesign(FlexibleModel):
    """프라이머 설계 정보"""

    forward_primer: str = Field("", description="정방향 프라이머 서열")
    reverse_primer: str = Field("", description="역방향 프라이머 서열")
    tm_forward: float = Field(0.0, description="정방향 Tm (°C)")
    tm_reverse: float = Field(0.0, description="역방향 Tm (°C)")
    amplicon_size_bp: int = Field(0, description="예상 증폭 산물 크기 (bp)")
    notes: list[str] = Field(default_factory=list, description="프라이머 설계 주의사항")


class CloningOutput(FlexibleModel):
    """Cloning Agent 출력 스키마"""

    # 앞 단계 UniProt 조회에서 고른 질문의 단백질 + Biopython 계산값 (LLM 출력과 별개)
    protein_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="UniProt 조회·Biopython 계산 단백질 사실값"
    )
    # 공개 DB 조회·계산 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회·계산 결과 표"
    )

    target_gene: dict[str, Any] = Field(
        default_factory=dict, description="대상 유전자 정보"
    )
    vector_selection: list[dict[str, Any]] = Field(
        default_factory=list, description="추천 벡터 순위"
    )
    restriction_sites: dict[str, Any] = Field(
        default_factory=dict, description="제한효소 절단 부위"
    )
    primer_design: dict[str, Any] = Field(
        default_factory=dict, description="프라이머 설계"
    )
    cloning_strategy: str = Field("", description="클로닝 전략 요약")


# === Pseudo Data Loader ===

def _load_vectors() -> list[dict[str, Any]]:
    """vectors.json 참조 데이터 로드"""
    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data"
        / "reference"
        / "mol"
        / "vectors.json"
    )
    try:
        with open(data_path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        logger.warning(f"Vectors data load failed: {e}")
        return []


# === Prompts ===

CLONING_PROMPT = """당신은 유전자 클로닝 전략 설계 전문가입니다.

연구 질문과 이전 분석 결과, 벡터 데이터베이스를 바탕으로 최적의 클로닝 전략을 설계하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 벡터 데이터베이스
{vectors_db}

## 분석 가이드라인
1. 대상 유전자의 특성(크기, GC 함량, 코돈 사용)을 파악하세요
2. 연구 목적(발현, 기능 연구, 구조 분석 등)에 맞는 벡터를 순위화하세요
3. 적절한 제한효소 절단 부위를 선택하세요
4. 프라이머 설계 전략을 제시하세요 (RE 사이트 포함)
5. 이전 분석 결과(서열 정보, 구조 예측, 문헌)가 있으면 반영하세요

## 중요: 실제 실험실에서 활용 가능한 수준의 구체적 클로닝 전략을 제시하세요
- vector_selection은 최소 3개 이상 순위화하고, 각 벡터의 선택 근거를 명시하세요
- restriction_sites는 벡터 MCS와 호환성을 확인하고 대안 효소 쌍도 제시하세요
- primer_design은 RE 사이트 오버행 포함 서열과 Tm을 제시하세요
- cloning_strategy는 전체 클로닝 워크플로우를 3~5문장으로 요약하세요

JSON 형식으로 응답하세요:
{{
    "target_gene": {{
        "gene_name": "유전자명",
        "organism": "유기체",
        "size_bp": 0,
        "gc_content_percent": 0.0,
        "notes": "특이사항"
    }},
    "vector_selection": [
        {{
            "vector_name": "벡터명",
            "vector_type": "벡터 유형",
            "promoter": "프로모터",
            "tag": "태그 정보",
            "selection_marker": "선발 마커",
            "rank": 1,
            "reasoning": "선택 근거 (왜 이 벡터가 더 적합한지. 점수를 매기지 말고 근거를 서술하라)"
        }}
    ],
    "restriction_sites": {{
        "enzyme_5prime": "5' 제한효소",
        "enzyme_3prime": "3' 제한효소",
        "compatible_with_vector": true,
        "alternatives": ["대안 효소 쌍 1", "대안 효소 쌍 2"]
    }},
    "primer_design": {{
        "forward_primer": "5'-RE_site-overhang-gene_specific-3'",
        "reverse_primer": "5'-RE_site-overhang-gene_specific-3'",
        "tm_forward": 62.5,
        "tm_reverse": 63.0,
        "amplicon_size_bp": 0,
        "notes": ["프라이머 설계 주의사항 1", "주의사항 2"]
    }},
    "cloning_strategy": "전체 클로닝 전략 요약 (3~5문장)"
}}
"""


@ToolRegistry.register
class CloningAgent(BaseAgent):
    """
    유전자 클로닝 전략 설계 및 벡터 선택, 프라이머 설계를 수행하는 에이전트

    - 대상 유전자 특성 분석
    - 연구 목적에 맞는 벡터 순위화
    - 제한효소 절단 부위 선택
    - 프라이머 설계 전략 제시
    """

    agent_name: ClassVar[str] = "Cloning_Agent"
    description: ClassVar[str] = "유전자 클로닝 전략 설계 및 벡터 선택, 프라이머 설계를 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = [
        "cloning",
        "molecular_biology",
        "vector",
        "primer",
    ]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = CloningInput
    output_schema: ClassVar = CloningOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """유전자 클로닝 전략 설계"""
        query = input.query
        logger.info(f"Designing cloning strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        # UniProt 조회값 + Biopython 계산값. 이전 결과 요약은 서열을 버리므로
        # 따로 계산해 프롬프트 앞에 붙이고, 결과에도 LLM 출력과 분리해 남긴다.
        protein_facts, protein_note = collect_protein_facts(
            previous_results, input.query, list(input.previous_results))
        # 질문의 단백질을 고르지 못했으면 그 사유를 결과 화면에 보인다
        db_facts: list[dict] = [] if protein_facts else [
            t for t in [selection_table(protein_note)] if t]
        # NCBI RefSeq CDS — 유전자 크기·GC%·프라이머·Tm 을 실제 염기서열로 계산.
        # 유전자명·생물종은 앞 단계 UniProt 조회 결과에서 가져온다.
        cds_facts, cds_note = None, tr("앞 단계 UniProt 조회 결과가 없어 NCBI 조회를 하지 않음",
                                       "no UniProt result from the previous step; NCBI not queried")
        if protein_facts and protein_facts[0].get("gene_names"):
            pf = protein_facts[0]
            cds_facts, cds_note = await collect_cds_facts(
                pf["gene_names"][0], pf.get("organism", ""),
                sequence_for(previous_results, pf["accession"]))

        try:
            # 1. 이전 결과 수집 및 참조 데이터 로드
            sources = list(previous_results.keys())
            vectors = _load_vectors()
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, "
                f"벡터 DB {len(vectors)}개 로드 완료",
                {"phase": "collect", "sources": sources,
                 "vectors_count": len(vectors)},
            )

            # 2. 벡터 DB를 프롬프트에 주입
            vectors_text = json.dumps(vectors, ensure_ascii=False, indent=2)
            prompt = CLONING_PROMPT.format(
                query=query,
                previous_results="\n\n".join(filter(None, [
                    format_cds_block(cds_facts) if cds_facts else "",
                    prepend_facts_block(protein_facts, self._format_previous_results(previous_results)),
                ])),
                vectors_db=vectors_text,
            )

            await self.emit_progress(
                "LLM 기반 최적 클로닝 전략 분석 중...",
                {"phase": "llm_generate"},
            )

            # 3. LLM 호출
            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)
            if cds_facts:
                changes = apply_to_cloning_output(result_data, cds_facts)
                db_facts.append(cds_fact_table(cds_facts, changes))
            elif not db_facts:   # 단백질 선택 실패 사유가 이미 있으면 겹쳐 쓰지 않는다
                db_facts.append(db_fact_table(tr("NCBI CDS 조회·계산", "NCBI CDS lookup and calculation"),
                                              "NCBI RefSeq", [], cds_note))

            output_data = CloningOutput(
                target_gene=result_data.get("target_gene", {}),
                vector_selection=result_data.get("vector_selection", []),
                restriction_sites=result_data.get("restriction_sites", {}),
                primer_design=result_data.get("primer_design", {}),
                cloning_strategy=result_data.get("cloning_strategy", ""),
            )

            vector_count = len(output_data.vector_selection)
            top_vector = ""
            if output_data.vector_selection:
                top_vector = output_data.vector_selection[0].get("vector_name", "")

            await self.emit_progress(
                f"벡터 {vector_count}개 분석 완료, "
                f"1순위: {top_vector}",
                {"phase": "complete", "vector_count": vector_count,
                 "top_vector": top_vector},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(update={"protein_facts": protein_facts,
                                                    "db_facts": db_facts}).model_dump(),
                reasoning=self.tr(
                    f"클로닝 전략 설계 완료: "
                f"{vector_count}개 벡터 순위화, 1순위 '{top_vector}'",
                    f"Cloning strategy designed: "
                    f"{vector_count} vectors ranked, top choice '{top_vector}'",
                ),
                next_suggested_agents=["Expression_Agent"],
                metadata={
                    "vector_count": vector_count,
                    "top_vector": top_vector,
                    "target_gene": output_data.target_gene.get(
                        "gene_name", "unknown"
                    ),
                },
            )

        except Exception as e:
            logger.error(f"Cloning strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"클로닝 전략 설계 실패: {str(e)}",
                    f"Cloning strategy design failed: {str(e)}",
                ),
            )

    def _collect_previous_results(self, input: AgentInput) -> dict[str, Any]:
        """이전 에이전트 결과 수집"""
        results = {}
        for prev in input.previous_results:
            if prev.status in ("success", "partial") and prev.result:
                results[prev.agent_name] = prev.result
        for key, val in input.context.items():
            if key not in results and isinstance(val, dict):
                results[key] = val
        return results

    def _format_previous_results(self, results: dict[str, Any]) -> str:
        """이전 결과를 텍스트로 포맷팅 (상위 3개 항목, 150자 제한)"""
        if not results:
            return "(이전 분석 결과 없음)"

        parts = []
        for agent, result in list(results.items())[:3]:
            parts.append(f"### {agent}")
            if isinstance(result, dict):
                for key, val in result.items():
                    if isinstance(val, str) and len(val) > 5:
                        parts.append(f"- {key}: {val[:150]}")
                    elif isinstance(val, list):
                        parts.append(f"- {key}: {len(val)}건")
                        for item in val[:3]:
                            if isinstance(item, dict):
                                details = []
                                for k in (
                                    "title", "name", "statement", "description",
                                    "finding", "accession", "function",
                                ):
                                    if k in item and item[k]:
                                        details.append(
                                            f"{k}: {str(item[k])[:150]}"
                                        )
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:150]}")
                            else:
                                parts.append(f"  - {str(item)[:150]}")
                    elif isinstance(val, dict):
                        parts.append(
                            f"- {key}: {json.dumps(val, ensure_ascii=False)[:150]}"
                        )
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- {str(result)[:150]}")
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for cloning response")
        return {
            "target_gene": {},
            "vector_selection": [],
            "restriction_sites": {},
            "primer_design": {},
            "cloning_strategy": "",
        }


# CLI 진입점
if __name__ == "__main__":
    CloningAgent.cli_main()

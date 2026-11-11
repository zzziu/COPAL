"""Taxonomy Agent - 미생물 분류학적 분석 및 계통 분류 전략 설계"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import CONFIRMED, CORRECTED, prepend_block
from agents.base.organism_facts import collect_organism_facts, lineage_dict


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_TAXONOMY_DATABASES: list[dict] | None = None

def _load_taxonomy_databases() -> list[dict]:
    """taxonomy_databases.json 로드 (한 번만 읽고 캐싱)"""
    global _TAXONOMY_DATABASES
    if _TAXONOMY_DATABASES is not None:
        return _TAXONOMY_DATABASES

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "mic" / "taxonomy_databases.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _TAXONOMY_DATABASES = json.load(f)
        logger.info(f"Loaded {len(_TAXONOMY_DATABASES)} taxonomy databases from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load taxonomy databases: {e}")
        _TAXONOMY_DATABASES = []
    return _TAXONOMY_DATABASES


def _lineage_agrees(llm: Any, ncbi: dict[str, str]) -> bool:
    """LLM 이 적은 계급이 모두 NCBI 와 같으면 참.

    LLM 이 비워 둔 계급은 묻지 않는다. 하나도 적지 않았으면 '맞혔다' 고 하지 않는다.
    이름 비교는 대소문자·앞뒤 공백을 무시한다.
    """
    if not isinstance(llm, dict):
        return False
    checked = 0
    for rank, name in llm.items():
        if not isinstance(name, str) or not name.strip():
            continue
        if rank not in ncbi:
            return False                      # NCBI 에 없는 계급을 적었다
        if name.strip().lower() != ncbi[rank].strip().lower():
            return False
        checked += 1
    return checked > 0


# === Input/Output Schemas ===

class TaxonomyInput(FlexibleModel):
    """Taxonomy Agent 입력 스키마"""

    query: str = Field(..., description="미생물 분류학적 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    target_organism: str | None = Field(
        default=None, description="분류 대상 미생물 (예: Lactobacillus, Streptococcus)"
    )
    classification_level: str | None = Field(
        default=None, description="분류 수준 (phylum, class, order, family, genus, species, strain)"
    )


class TaxonomyOutput(FlexibleModel):
    """Taxonomy Agent 출력 스키마"""

    # 공개 DB 조회 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회 결과 표"
    )

    taxonomic_profile: dict[str, Any] = Field(
        default_factory=dict, description="분류학적 프로파일"
    )
    classification_strategy: dict[str, Any] = Field(
        default_factory=dict, description="분류 전략 및 도구"
    )
    phylogenetic_analysis: dict[str, Any] = Field(
        default_factory=dict, description="계통 분석 전략"
    )
    database_recommendations: dict[str, Any] = Field(
        default_factory=dict, description="참조 데이터베이스 추천"
    )
    experimental_design: dict[str, Any] = Field(
        default_factory=dict, description="실험 설계 및 검증 전략"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="분석 추천 사항"
    )


# === Prompts ===

TAXONOMY_ANALYSIS_PROMPT = """당신은 미생물 분류학 및 계통분류학 전문가입니다.
미생물 분류 체계, 16S/18S rRNA 분석, 전장 유전체 기반 분류, 계통수 구축 방법론에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 분류학 데이터베이스/도구 레퍼런스 데이터를 참고하여
미생물 분류학적 분석 전략과 계통 분류 설계를 수행하세요.

## 연구 질문
{query}

## 대상 미생물
{target_organism}

## 분류 수준
{classification_level}

## 이전 분석 결과
{previous_results}

## 분류학 데이터베이스/도구 레퍼런스
{reference_data}

## 분석 가이드라인
1. 대상 미생물의 현재 분류학적 위치와 계통 관계를 정확히 파악하세요
2. 적절한 마커 유전자(16S rRNA, ITS, 전장 유전체 등)와 분석 파이프라인을 설계하세요
3. 계통수 구축 방법(ML, Bayesian, NJ)과 적절한 진화 모델을 선택하세요
4. 종 수준 동정 기준(ANI, dDDH 등)과 분류학적 할당 전략을 포함하세요
5. 사용할 참조 데이터베이스와 도구를 구체적으로 추천하세요

## 중요
- GTDB와 NCBI Taxonomy 등 최신 분류 체계의 차이를 고려하세요
- 분류 수준별 적절한 마커 유전자와 분석 방법을 구분하세요
- 메타유전체 분석과 단일 균주 분석의 전략 차이를 반영하세요

JSON 형식으로 응답하세요:
{{
    "taxonomic_profile": {{
        "target_organism": "대상 미생물명 또는 분류군",
        "current_taxonomy": {{
            "domain": "Domain",
            "phylum": "Phylum",
            "class": "Class",
            "order": "Order",
            "family": "Family",
            "genus": "Genus",
            "species": "Species (해당 시)"
        }},
        "taxonomic_notes": "분류학적 특이사항 (재분류 이력, 동의어 등)",
        "ecological_niche": "서식 환경 및 생태적 역할",
        "clinical_or_industrial_relevance": "임상적/산업적 중요성"
    }},
    "classification_strategy": {{
        "recommended_markers": [
            {{
                "marker": "마커 유전자명 (예: 16S rRNA V3-V4)",
                "target_region": "타겟 영역",
                "resolution_level": "분류 해상도 (genus/species/strain)",
                "primer_pair": "권장 프라이머 쌍"
            }}
        ],
        "analysis_pipeline": {{
            "sequencing_platform": "권장 시퀀싱 플랫폼",
            "read_processing": "전처리 파이프라인 (QC, chimera 제거 등)",
            "classification_method": "분류 방법 (feature-classifier, Kraken2 등)",
            "reference_database": "참조 데이터베이스 및 버전"
        }},
        "species_delineation": {{
            "method": "종 경계 판정 방법 (ANI, dDDH 등)",
            "threshold": "기준값",
            "complementary_analyses": ["보완 분석 방법"]
        }}
    }},
    "phylogenetic_analysis": {{
        "tree_building_method": "계통수 구축 방법 (ML/Bayesian/NJ)",
        "software": "사용 소프트웨어 (IQ-TREE, RAxML, MrBayes 등)",
        "substitution_model": "치환 모델 (GTR+G, WAG+I+G 등)",
        "model_selection": "모델 선택 방법 (ModelFinder, BIC 등)",
        "bootstrap_method": "신뢰도 검정 방법 (UFBoot, SH-aLRT 등)",
        "outgroup_selection": "외군 선택 전략",
        "alignment_method": "서열 정렬 방법 (MAFFT, MUSCLE 등)",
        "tree_visualization": "계통수 시각화 도구 (iTOL, FigTree 등)"
    }},
    "database_recommendations": {{
        "primary_databases": [
            {{
                "name": "데이터베이스명",
                "purpose": "사용 목적",
                "version": "권장 버전",
                "access_method": "접근 방법"
            }}
        ],
        "classification_tools": [
            {{
                "name": "도구명",
                "purpose": "사용 목적",
                "strengths": "강점"
            }}
        ],
        "visualization_tools": ["시각화 도구 목록"]
    }},
    "experimental_design": {{
        "sequencing_strategy": {{
            "method": "시퀀싱 방법 (앰플리콘/WGS/하이브리드)",
            "platform": "시퀀싱 플랫폼",
            "read_depth": "권장 시퀀싱 깊이",
            "replicates": "반복 수 권장"
        }},
        "sample_processing": {{
            "dna_extraction": "DNA 추출 방법",
            "library_preparation": "라이브러리 준비",
            "quality_control": ["QC 기준 목록"]
        }},
        "controls": ["양성/음성 대조군 설계"],
        "statistical_considerations": "통계적 고려사항 (다중 검정 보정 등)"
    }},
    "recommendations": [
        "분류학적 분석 권장 사항 1",
        "분류학적 분석 권장 사항 2",
        "분류학적 분석 권장 사항 3"
    ]
}}
"""


@ToolRegistry.register
class TaxonomyAgent(BaseAgent):
    """
    미생물 분류학적 분석 전략 설계 에이전트

    - 분류 전략 권장 (marker gene vs WGS 기반)
    - 참조 데이터베이스 추천
    - 계통수 구축 방법 설계
    - 종 수준 이하 분류 전략
    - 분류 결과 검증 방법
    """

    agent_name: ClassVar[str] = "Taxonomy_Agent"
    description: ClassVar[str] = "미생물 분류학적 분석 및 계통 분류 전략 설계"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["taxonomy", "phylogenetics", "classification", "species_identification", "16S_rRNA"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = TaxonomyInput
    output_schema: ClassVar = TaxonomyOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """미생물 분류학적 분석 전략 설계"""
        query = input.query
        logger.info(f"Designing taxonomy analysis for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        # 입력 파라미터에서 대상 미생물 및 분류 수준 추출
        target_organism = input.parameters.get("target_organism", "")
        classification_level = input.parameters.get("classification_level", "")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 분류학적 분석 전략 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            databases = _load_taxonomy_databases()
            reference_text = self._format_reference_data(databases)

            # 분류 계통은 LLM 이 지어내던 칸이다. NCBI Taxonomy 에서 먼저 확정해
            # 프롬프트 앞에 넣고, 아래에서 출력의 current_taxonomy 도 이 값으로 맞춘다.
            org_facts = await collect_organism_facts(
                query, list(input.previous_results), previous_results,
                extra=[target_organism] if target_organism else None)

            prompt = TAXONOMY_ANALYSIS_PROMPT.format(
                query=query,
                target_organism=target_organism or "(질문에서 추론)",
                classification_level=classification_level or "(적절한 수준 자동 결정)",
                previous_results=prepend_block(
                    org_facts["block"], self._format_previous_results(previous_results)),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"분류학 DB/도구 {len(databases)}종 레퍼런스 참조, LLM 기반 분류 전략 설계 중...",
                {"phase": "llm_generate", "databases_count": len(databases)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = TaxonomyOutput(
                taxonomic_profile=result_data.get("taxonomic_profile", {}),
                classification_strategy=result_data.get("classification_strategy", {}),
                phylogenetic_analysis=result_data.get("phylogenetic_analysis", {}),
                database_recommendations=result_data.get("database_recommendations", {}),
                experimental_design=result_data.get("experimental_design", {}),
                recommendations=result_data.get("recommendations", []),
            )

            # NCBI 에서 생물종을 확정했으면 LLM 이 쓴 분류 계통을 조회값으로 바꾼다.
            # 확정하지 못했으면(조회 실패·생물종 불명) 손대지 않고 사유만 표로 남긴다.
            if t := org_facts["taxonomy"]:
                prof = output_data.taxonomic_profile
                ncbi_lineage = lineage_dict(t)
                llm_lineage = prof.get("current_taxonomy")
                prof["current_taxonomy"] = ncbi_lineage
                prof["taxonomy_source"] = f"NCBI Taxonomy {t['tax_id']}"
                # LLM 이 쓴 계급만 대조한다. 두 dict 를 통째로 비교하면 안 된다 —
                # 프롬프트는 domain~species 7개만 요구하는데 NCBI 는 realm·kingdom 도
                # 주므로 키 집합이 달라 LLM 이 다 맞혀도 '교정됨' 이 돼 버린다.
                prof["taxonomy_status"] = (
                    CONFIRMED if _lineage_agrees(llm_lineage, ncbi_lineage) else CORRECTED)
                if not prof.get("target_organism"):
                    prof["target_organism"] = t["name"]

            target = output_data.taxonomic_profile.get("target_organism", "unknown")
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"분류학적 분석 전략 설계 완료: {target}, 권장사항 {rec_count}건",
                {"phase": "complete", "target": target, "recommendations": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(
                    update={"db_facts": org_facts["tables"]}).model_dump(),
                reasoning=self.tr(
                    f"분류학적 분석 전략 설계 완료: {target} "
                f"(권장사항 {rec_count}건, "
                f"DB/도구 {len(databases)}종 참조)",
                    f"Taxonomic analysis strategy designed: {target} "
                    f"({rec_count} recommendations, "
                    f"{len(databases)} DBs/tools referenced)",
                ),
                next_suggested_agents=["Microbiome_Agent", "Host_Interaction_Agent"],
                metadata={
                    "target_organism": target,
                    "recommendation_count": rec_count,
                    "databases_referenced": len(databases),
                },
            )

        except Exception as e:
            logger.error(f"Taxonomy analysis design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"분류학적 분석 전략 설계 실패: {str(e)}",
                    f"Taxonomic analysis strategy design failed: {str(e)}",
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
        """이전 결과를 텍스트로 포맷팅"""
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
                                for k in ("title", "name", "statement", "description",
                                          "finding", "accession", "function"):
                                    if k in item and item[k]:
                                        details.append(f"{k}: {str(item[k])[:150]}")
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:150]}")
                            else:
                                parts.append(f"  - {str(item)[:150]}")
                    elif isinstance(val, dict):
                        parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:150]}")
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- {str(result)[:150]}")
        return "\n".join(parts)

    def _format_reference_data(self, databases: list[dict]) -> str:
        """분류학 DB/도구 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not databases:
            return "(분류학 데이터베이스 레퍼런스 없음)"

        parts = []
        for db in databases:
            features = ", ".join(db.get("key_features", [])[:3])
            parts.append(
                f"- **{db['name']}** ({db['category']}): "
                f"{db.get('description', '')[:80]} | "
                f"적용={db.get('application', '')[:60]} | "
                f"커버리지={db.get('coverage', '')} | "
                f"특징={features}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for taxonomy classification response")
        return {
            "taxonomic_profile": {
                "target_organism": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "current_taxonomy": {
                    "domain": "", "phylum": "", "class": "",
                    "order": "", "family": "", "genus": "", "species": "",
                },
                "taxonomic_notes": "",
                "ecological_niche": "",
                "clinical_or_industrial_relevance": "",
            },
            "classification_strategy": {
                "recommended_markers": [],
                "analysis_pipeline": {
                    "sequencing_platform": "",
                    "read_processing": "",
                    "classification_method": "",
                    "reference_database": "",
                },
                "species_delineation": {
                    "method": "", "threshold": "",
                    "complementary_analyses": [],
                },
            },
            "phylogenetic_analysis": {
                "tree_building_method": "",
                "software": "",
                "substitution_model": "",
                "model_selection": "",
                "bootstrap_method": "",
                "outgroup_selection": "",
                "alignment_method": "",
                "tree_visualization": "",
            },
            "database_recommendations": {
                "primary_databases": [],
                "classification_tools": [],
                "visualization_tools": [],
            },
            "experimental_design": {
                "sequencing_strategy": {
                    "method": "", "platform": "",
                    "read_depth": "", "replicates": "",
                },
                "sample_processing": {
                    "dna_extraction": "",
                    "library_preparation": "",
                    "quality_control": [],
                },
                "controls": [],
                "statistical_considerations": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    TaxonomyAgent.cli_main()

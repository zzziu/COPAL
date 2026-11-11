"""Epigenetics Agent - DNA 메틸화 분석 전략, 히스톤 변형 패널, 크로마틴 접근성 분석 및 후성유전체 실험 설계"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_EPIGENETIC_MARKS: list[dict] | None = None

def _load_epigenetic_marks() -> list[dict]:
    """epigenetic_marks.json 로드 (한 번만 읽고 캐싱)"""
    global _EPIGENETIC_MARKS
    if _EPIGENETIC_MARKS is not None:
        return _EPIGENETIC_MARKS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "age" / "epigenetic_marks.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _EPIGENETIC_MARKS = json.load(f)
        logger.info(f"Loaded {len(_EPIGENETIC_MARKS)} epigenetic marks from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load epigenetic marks: {e}")
        _EPIGENETIC_MARKS = []
    return _EPIGENETIC_MARKS


# === Input/Output Schemas ===

class EpigeneticsInput(FlexibleModel):
    """Epigenetics Agent 입력 스키마"""

    query: str = Field(..., description="후성유전체 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class EpigeneticsOutput(FlexibleModel):
    """Epigenetics Agent 출력 스키마"""

    epigenetic_profile: dict[str, Any] = Field(
        default_factory=dict, description="후성유전적 프로파일 개요"
    )
    methylation_analysis: dict[str, Any] = Field(
        default_factory=dict, description="DNA 메틸화 분석 전략"
    )
    histone_modifications: list[dict[str, Any]] = Field(
        default_factory=list, description="히스톤 변형 목록 및 분석"
    )
    chromatin_accessibility: dict[str, Any] = Field(
        default_factory=dict, description="크로마틴 접근성 분석"
    )
    experimental_design: dict[str, Any] = Field(
        default_factory=dict, description="후성유전체 실험 설계"
    )


# === Prompts ===

EPIGENETICS_ANALYSIS_PROMPT = """당신은 후성유전학(Epigenetics) 전문가입니다.
DNA 메틸화, 히스톤 변형, 크로마틴 리모델링, 후성유전적 시계(epigenetic clock) 및
후성유전체 실험 설계에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 후성유전적 마크 레퍼런스 데이터를 참고하여
후성유전체 분석 전략, 메틸화 패턴, 히스톤 변형, 크로마틴 접근성 분석 및 실험 설계를 수행하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 후성유전적 마크 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. DNA 메틸화 패턴 분석 전략을 수립하세요 (CpG islands, shores, shelves, open sea)
2. 관련 히스톤 변형을 식별하고 분석 전략을 제시하세요 (H3K4me3, H3K27me3, H3K27ac 등)
3. 크로마틴 접근성 분석 방법을 추천하세요 (ATAC-seq, DNase-seq, FAIRE-seq)
4. ChIP-seq 실험 설계를 포함하세요
5. 후성유전적 시계 분석을 고려하세요 (Horvath, Hannum, PhenoAge, GrimAge)
6. 후성유전 약물 표적을 포함하세요 (DNMT 억제제, HDAC 억제제)

## 중요
- 구체적인 실험 프로토콜 수준의 분석 전략을 제공하세요
- 노화(aging)와의 연관성을 반드시 포함하세요
- 질병 연관성과 치료적 잠재력을 고려하세요

JSON 형식으로 응답하세요:
{{
    "epigenetic_profile": {{
        "target_gene_or_region": "분석 대상 유전자 또는 게놈 영역",
        "epigenetic_context": "후성유전적 맥락 설명",
        "overview": "후성유전적 프로파일 종합 설명 (3문장 이상)",
        "key_regulatory_elements": ["주요 조절 요소 목록"],
        "tissue_specificity": "조직 특이적 후성유전 패턴",
        "developmental_stage": "발달 단계별 후성유전 변화"
    }},
    "methylation_analysis": {{
        "analysis_strategy": "DNA 메틸화 분석 전략 요약",
        "target_regions": [
            {{
                "region_type": "CpG island/shore/shelf/open sea",
                "genomic_location": "유전체 위치",
                "expected_pattern": "예상 메틸화 패턴",
                "biological_significance": "생물학적 의의"
            }}
        ],
        "detection_methods": [
            {{
                "method": "분석 방법명 (WGBS/RRBS/450K/EPIC 등)",
                "resolution": "해상도",
                "coverage": "커버리지",
                "recommended_for": "추천 용도"
            }}
        ],
        "epigenetic_clocks": {{
            "applicable_clocks": ["적용 가능한 후성유전적 시계"],
            "age_acceleration_markers": ["연령 가속 마커"],
            "clinical_utility": "임상적 활용 가능성"
        }},
        "therapeutic_targets": ["메틸화 관련 치료 표적 (DNMT 억제제 등)"]
    }},
    "histone_modifications": [
        {{
            "mark_name": "히스톤 마크명 (H3K4me3 등)",
            "modification_type": "활성/억제/이가(bivalent)",
            "genomic_distribution": "유전체 내 분포 (프로모터/인핸서/유전자체 등)",
            "functional_role": "기능적 역할",
            "writers": ["기록 효소"],
            "erasers": ["제거 효소"],
            "readers": ["판독 단백질"],
            "detection_protocol": "검출 프로토콜 (ChIP-seq/CUT&Tag 등)",
            "aging_changes": "노화에 따른 변화"
        }}
    ],
    "chromatin_accessibility": {{
        "analysis_overview": "크로마틴 접근성 분석 개요",
        "recommended_methods": [
            {{
                "method": "방법명 (ATAC-seq/DNase-seq/FAIRE-seq 등)",
                "principle": "원리",
                "input_requirement": "입력 시료 요구사항",
                "advantages": ["장점"],
                "limitations": ["제한점"]
            }}
        ],
        "expected_findings": ["예상 발견"],
        "integration_with_other_data": "다른 오믹스 데이터와의 통합 전략"
    }},
    "experimental_design": {{
        "study_design": "실험 설계 개요",
        "sample_requirements": {{
            "tissue_type": "시료 유형",
            "cell_count": "필요 세포 수",
            "replicates": "반복 수",
            "controls": ["대조군 설계"]
        }},
        "workflow": ["실험 워크플로우 단계"],
        "bioinformatics_pipeline": ["생물정보학 분석 파이프라인"],
        "quality_control": ["품질관리 항목"],
        "estimated_timeline": "예상 소요 기간",
        "drug_targets": {{
            "dnmt_inhibitors": ["DNMT 억제제 목록"],
            "hdac_inhibitors": ["HDAC 억제제 목록"],
            "other_epigenetic_drugs": ["기타 후성유전 약물"]
        }}
    }}
}}
"""


@ToolRegistry.register
class EpigeneticsAgent(BaseAgent):
    """
    DNA 메틸화 분석 전략, 히스톤 변형 패널, 크로마틴 접근성 분석 및
    후성유전체 실험 설계를 수행하는 에이전트

    - DNA 메틸화 패턴 분석 (CpG islands, shores, shelves)
    - 히스톤 변형 분석 (H3K4me3, H3K27me3, H3K27ac 등)
    - 크로마틴 접근성 분석 (ATAC-seq, DNase-seq, FAIRE-seq)
    - 후성유전적 시계 해석 (Horvath, Hannum, PhenoAge, GrimAge)
    - 후성유전 약물 표적 (DNMT 억제제, HDAC 억제제)
    """

    agent_name: ClassVar[str] = "Epigenetics_Agent"
    description: ClassVar[str] = "DNA 메틸화 분석 전략, 히스톤 변형 패널, 크로마틴 접근성 분석 및 후성유전체 실험 설계를 제안합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["epigenetics", "dna_methylation", "histone_modification", "chromatin", "atac_seq"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = EpigeneticsInput
    output_schema: ClassVar = EpigeneticsOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """후성유전체 분석 전략 수립"""
        query = input.query
        logger.info(f"Analyzing epigenetics for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 후성유전체 분석 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 후성유전적 마크 레퍼런스 로드
            marks = _load_epigenetic_marks()
            reference_text = self._format_reference_data(marks)

            prompt = EPIGENETICS_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"후성유전적 마크 {len(marks)}종 레퍼런스 참조, LLM 기반 후성유전체 분석 중...",
                {"phase": "llm_generate", "marks_count": len(marks)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = EpigeneticsOutput(
                epigenetic_profile=result_data.get("epigenetic_profile", {}),
                methylation_analysis=result_data.get("methylation_analysis", {}),
                histone_modifications=result_data.get("histone_modifications", []),
                chromatin_accessibility=result_data.get("chromatin_accessibility", {}),
                experimental_design=result_data.get("experimental_design", {}),
            )

            target = output_data.epigenetic_profile.get("target_gene_or_region", "unknown")
            histone_count = len(output_data.histone_modifications)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"후성유전체 분석 완료: {target}, 히스톤 변형 {histone_count}개 분석",
                {"phase": "complete", "target": target, "histone_count": histone_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"후성유전체 분석 완료: {target} "
                f"(히스톤 변형 {histone_count}개 분석, "
                f"메틸화 분석 전략 수립, 크로마틴 접근성 분석 설계)",
                    f"Epigenome analysis complete: {target} "
                    f"({histone_count} histone modifications analyzed, "
                    f"methylation analysis strategy established, chromatin accessibility analysis designed)",
                ),
                next_suggested_agents=["Aging_Agent", "Protocol_Agent"],
                metadata={
                    "target": target,
                    "histone_count": histone_count,
                    "marks_referenced": len(marks),
                },
            )

        except Exception as e:
            logger.error(f"Epigenetics analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"후성유전체 분석 실패: {str(e)}",
                    f"Epigenome analysis failed: {str(e)}",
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
        """이전 결과를 텍스트로 포맷팅 (상위 3개, 150자 제한)"""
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

    def _format_reference_data(self, marks: list[dict]) -> str:
        """후성유전적 마크 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not marks:
            return "(후성유전적 마크 레퍼런스 없음)"

        parts = []
        for m in marks:
            writers = ", ".join(m.get("writers", [])[:3])
            erasers = ", ".join(m.get("erasers", [])[:3])
            methods = ", ".join(m.get("detection_methods", [])[:3])
            parts.append(
                f"- **{m['mark_name']}** ({m.get('category', '')}, {m.get('mark_type', '')}): "
                f"표적={m.get('target', 'N/A')} | "
                f"기록효소={writers} | 제거효소={erasers} | "
                f"검출={methods} | "
                f"노화관련={m.get('aging_relevance', 'N/A')[:80]}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for epigenetics analysis response")
        return {
            "epigenetic_profile": {
                "target_gene_or_region": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "epigenetic_context": "",
                "overview": "",
                "key_regulatory_elements": [],
                "tissue_specificity": "",
                "developmental_stage": "",
            },
            "methylation_analysis": {
                "analysis_strategy": "",
                "target_regions": [],
                "detection_methods": [],
                "epigenetic_clocks": {
                    "applicable_clocks": [],
                    "age_acceleration_markers": [],
                    "clinical_utility": "",
                },
                "therapeutic_targets": [],
            },
            "histone_modifications": [],
            "chromatin_accessibility": {
                "analysis_overview": "",
                "recommended_methods": [],
                "expected_findings": [],
                "integration_with_other_data": "",
            },
            "experimental_design": {
                "study_design": "",
                "sample_requirements": {
                    "tissue_type": "",
                    "cell_count": "",
                    "replicates": "",
                    "controls": [],
                },
                "workflow": [],
                "bioinformatics_pipeline": [],
                "quality_control": [],
                "estimated_timeline": "",
                "drug_targets": {
                    "dnmt_inhibitors": [],
                    "hdac_inhibitors": [],
                    "other_epigenetic_drugs": [],
                },
            },
        }


# CLI 진입점
if __name__ == "__main__":
    EpigeneticsAgent.cli_main()

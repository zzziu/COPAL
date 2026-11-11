"""Aging Agent - 노화 바이오마커 분석, 세포 노화(senescence) 경로, 텔로미어/후성유전적 시계 해석"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_AGING_BIOMARKERS: list[dict] | None = None

def _load_aging_biomarkers() -> list[dict]:
    """aging_biomarkers.json 로드 (한 번만 읽고 캐싱)"""
    global _AGING_BIOMARKERS
    if _AGING_BIOMARKERS is not None:
        return _AGING_BIOMARKERS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "age" / "aging_biomarkers.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _AGING_BIOMARKERS = json.load(f)
        logger.info(f"Loaded {len(_AGING_BIOMARKERS)} aging biomarkers from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load aging biomarkers: {e}")
        _AGING_BIOMARKERS = []
    return _AGING_BIOMARKERS


# === Input/Output Schemas ===

class AgingInput(FlexibleModel):
    """Aging Agent 입력 스키마"""

    query: str = Field(..., description="노화 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class AgingOutput(FlexibleModel):
    """Aging Agent 출력 스키마"""

    aging_profile: dict[str, Any] = Field(
        default_factory=dict, description="노화 관련 유전자/단백질 프로파일"
    )
    biomarkers: list[dict[str, Any]] = Field(
        default_factory=list, description="노화 바이오마커 목록"
    )
    senescence_pathway: dict[str, Any] = Field(
        default_factory=dict, description="세포 노화 경로 분석"
    )
    epigenetic_clock: dict[str, Any] = Field(
        default_factory=dict, description="후성유전적 시계 해석"
    )
    therapeutic_targets: dict[str, Any] = Field(
        default_factory=dict, description="항노화 치료 표적"
    )


# === Prompts ===

AGING_ANALYSIS_PROMPT = """당신은 노화 생물학(aging biology) 전문가입니다.
세포 노화(senescence), 텔로미어 생물학, 후성유전적 시계, SASP, 항노화 치료 전략에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 노화 바이오마커 레퍼런스 데이터를 참고하여
노화 바이오마커 분석, 세포 노화 경로 해석 및 항노화 치료 전략을 수행하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 노화 바이오마커 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 질문에 관련된 노화 관련 유전자/단백질을 정확히 식별하세요
2. 세포 노화(senescence) 바이오마커 (p16, p21, SA-β-gal 등)를 분석하세요
3. 텔로미어 길이 분석 전략을 제안하세요
4. 후성유전적 시계 (Horvath, Hannum 등) 해석을 포함하세요
5. SASP(Senescence-Associated Secretory Phenotype) 인자를 분석하세요
6. 항노화 치료 표적 및 전략 (senolytics, senomorphics)을 제안하세요

## 중요
- 노화 바이오마커의 조직 특이성과 검출 방법을 구체적으로 명시하세요
- 생물학적 나이(biological age) vs 연대기적 나이(chronological age) 구분을 고려하세요
- 임상 적용 가능성과 진행 중인 항노화 임상시험 동향을 포함하세요

JSON 형식으로 응답하세요:
{{
    "aging_profile": {{
        "target_genes_proteins": ["분석 대상 노화 관련 유전자/단백질"],
        "aging_hallmarks": ["관련 노화 특징 (Hallmarks of Aging)"],
        "overview": "노화 프로파일 종합 설명 (3문장 이상)",
        "biological_age_indicators": "생물학적 나이 추정 지표",
        "tissue_specificity": "조직 특이적 노화 패턴"
    }},
    "biomarkers": [
        {{
            "biomarker_name": "바이오마커명",
            "category": "카테고리 (Cellular Senescence/Telomere/Epigenetic 등)",
            "detection_method": "검출 방법",
            "age_association": "노화와의 연관성",
            "clinical_utility": "임상적 유용성",
            "tissue_types": ["적용 가능 조직"]
        }}
    ],
    "senescence_pathway": {{
        "primary_pathway": "주요 세포 노화 경로 (p53/p21 또는 p16/Rb)",
        "triggers": ["세포 노화 유도 요인"],
        "sasp_factors": ["SASP 인자 목록"],
        "senescence_markers": ["세포 노화 마커"],
        "downstream_effects": ["하위 생물학적 효과"],
        "clearance_mechanisms": "노화세포 제거 메커니즘"
    }},
    "epigenetic_clock": {{
        "clock_type": "시계 유형 (Horvath/Hannum/PhenoAge/GrimAge 등)",
        "cpg_sites": "관련 CpG 사이트 정보",
        "accuracy": "정확도 및 한계",
        "tissue_applicability": "적용 가능 조직",
        "age_acceleration": "노화 가속/감속 해석",
        "clinical_applications": "임상 적용 가능성"
    }},
    "therapeutic_targets": {{
        "senolytic_targets": ["세노리틱 표적 분자"],
        "senomorphic_targets": ["세노모르픽 표적 분자"],
        "drug_candidates": ["후보 약물 목록"],
        "combination_strategies": ["병용 치료 전략"],
        "clinical_trials": "관련 임상시험 현황",
        "safety_considerations": "안전성 고려사항"
    }}
}}
"""


@ToolRegistry.register
class AgingAgent(BaseAgent):
    """
    노화 바이오마커 분석, 세포 노화 경로 해석, 항노화 치료 전략을 수행하는 에이전트

    - 노화 관련 유전자/단백질 프로파일링
    - 세포 노화(senescence) 바이오마커 분석
    - 텔로미어 길이 분석 전략
    - 후성유전적 시계 (Horvath, Hannum 등) 해석
    - SASP 인자 분석
    - 항노화 치료 표적 및 전략 (senolytics, senomorphics)
    """

    agent_name: ClassVar[str] = "Aging_Agent"
    description: ClassVar[str] = "노화 바이오마커 분석, 세포 노화(senescence) 경로, 텔로미어/후성유전적 시계 해석 전략을 제안합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["aging", "senescence", "biomarkers", "telomere", "epigenetic_clock"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = AgingInput
    output_schema: ClassVar = AgingOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """노화 바이오마커 분석"""
        query = input.query
        logger.info(f"Analyzing aging biomarkers for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 노화 바이오마커 분석 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 노화 바이오마커 레퍼런스 로드
            biomarkers = _load_aging_biomarkers()
            reference_text = self._format_reference_data(biomarkers)

            prompt = AGING_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"노화 바이오마커 {len(biomarkers)}종 레퍼런스 참조, LLM 기반 노화 분석 중...",
                {"phase": "llm_generate", "biomarkers_count": len(biomarkers)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = AgingOutput(
                aging_profile=result_data.get("aging_profile", {}),
                biomarkers=result_data.get("biomarkers", []),
                senescence_pathway=result_data.get("senescence_pathway", {}),
                epigenetic_clock=result_data.get("epigenetic_clock", {}),
                therapeutic_targets=result_data.get("therapeutic_targets", {}),
            )

            overview = output_data.aging_profile.get("overview", "unknown")
            biomarker_count = len(output_data.biomarkers)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"노화 바이오마커 분석 완료: 바이오마커 {biomarker_count}개, 치료 표적 분석 포함",
                {"phase": "complete", "biomarker_count": biomarker_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"노화 바이오마커 분석 완료: "
                f"바이오마커 {biomarker_count}개 분석, "
                f"세노리틱 표적 {len(output_data.therapeutic_targets.get('senolytic_targets', []))}건",
                    f"Aging biomarker analysis complete: "
                    f"{biomarker_count} biomarkers analyzed, "
                    f"{len(output_data.therapeutic_targets.get('senolytic_targets', []))} senolytic targets",
                ),
                next_suggested_agents=["Hypothesis_Agent", "Recommendation_Agent"],
                metadata={
                    "biomarker_count": biomarker_count,
                    "biomarkers_referenced": len(biomarkers),
                    "has_epigenetic_clock": bool(output_data.epigenetic_clock),
                },
            )

        except Exception as e:
            logger.error(f"Aging biomarker analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"노화 바이오마커 분석 실패: {str(e)}",
                    f"Aging biomarker analysis failed: {str(e)}",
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
                                          "finding", "accession", "function",
                                          "biomarker_name", "category"):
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

    def _format_reference_data(self, biomarkers: list[dict]) -> str:
        """노화 바이오마커 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not biomarkers:
            return "(노화 바이오마커 레퍼런스 없음)"

        parts = []
        for m in biomarkers:
            detection = ", ".join(m.get("detection_methods", [])[:3])
            tissues = ", ".join(m.get("tissue_types", [])[:3])
            pathways = ", ".join(m.get("related_pathways", [])[:3])
            parts.append(
                f"- **{m['biomarker_name']}** ({m['category']}, {m['marker_type']}): "
                f"유전자={m.get('gene', 'N/A')} | 검출={detection} | "
                f"조직={tissues} | 경로={pathways} | "
                f"임상적 의의={m.get('clinical_significance', 'N/A')[:80]}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for aging analysis response")
        return {
            "aging_profile": {
                "target_genes_proteins": [],
                "aging_hallmarks": [],
                "overview": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "biological_age_indicators": "",
                "tissue_specificity": "",
            },
            "biomarkers": [],
            "senescence_pathway": {
                "primary_pathway": "",
                "triggers": [],
                "sasp_factors": [],
                "senescence_markers": [],
                "downstream_effects": [],
                "clearance_mechanisms": "",
            },
            "epigenetic_clock": {
                "clock_type": "",
                "cpg_sites": "",
                "accuracy": "",
                "tissue_applicability": "",
                "age_acceleration": "",
                "clinical_applications": "",
            },
            "therapeutic_targets": {
                "senolytic_targets": [],
                "senomorphic_targets": [],
                "drug_candidates": [],
                "combination_strategies": [],
                "clinical_trials": "",
                "safety_considerations": "",
            },
        }


# CLI 진입점
if __name__ == "__main__":
    AgingAgent.cli_main()

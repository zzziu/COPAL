"""Immune Cell Agent - 면역세포 특성화, 표면 마커 패널 분석, 분화 경로 및 기능 분석"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_IMMUNE_CELL_MARKERS: list[dict] | None = None

def _load_immune_cell_markers() -> list[dict]:
    """immune_cell_markers.json 로드 (한 번만 읽고 캐싱)"""
    global _IMMUNE_CELL_MARKERS
    if _IMMUNE_CELL_MARKERS is not None:
        return _IMMUNE_CELL_MARKERS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "imm" / "immune_cell_markers.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _IMMUNE_CELL_MARKERS = json.load(f)
        logger.info(f"Loaded {len(_IMMUNE_CELL_MARKERS)} immune cell markers from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load immune cell markers: {e}")
        _IMMUNE_CELL_MARKERS = []
    return _IMMUNE_CELL_MARKERS


# === Input/Output Schemas ===

class ImmuneCellInput(FlexibleModel):
    """Immune Cell Agent 입력 스키마"""

    query: str = Field(..., description="면역세포 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class ImmuneCellOutput(FlexibleModel):
    """Immune Cell Agent 출력 스키마"""

    cell_profile: dict[str, Any] = Field(
        default_factory=dict, description="세포 유형, 계통, 분화 단계"
    )
    surface_markers: list[dict[str, Any]] = Field(
        default_factory=list, description="양성/음성 마커, 활성화 마커"
    )
    functional_characteristics: dict[str, Any] = Field(
        default_factory=dict, description="이펙터 기능, 사이토카인 분비"
    )
    differentiation_pathway: dict[str, Any] = Field(
        default_factory=dict, description="분화 경로, 전사인자"
    )
    clinical_relevance: dict[str, Any] = Field(
        default_factory=dict, description="질병 연관성, 치료 표적"
    )


# === Prompts ===

IMMUNE_CELL_PROFILING_PROMPT = """당신은 면역세포 프로파일링 전문가입니다.
면역학, 유세포분석(flow cytometry), 면역세포 분화 및 기능에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 면역세포 마커 레퍼런스 데이터를 참고하여
면역세포 특성화, 표면 마커 패널, 분화 경로 및 기능 분석을 수행하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 면역세포 마커 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 질문에 관련된 면역세포 유형을 정확히 식별하세요
2. 각 세포 유형의 양성/음성 표면 마커와 활성화 마커를 명시하세요
3. 이펙터 기능과 사이토카인 분비 프로파일을 기술하세요
4. 분화 경로와 관련 전사인자를 설명하세요
5. 질병 연관성과 잠재적 치료 표적을 포함하세요

## 중요
- 유세포분석 패널 설계에 활용 가능한 수준의 구체적인 마커 정보를 제공하세요
- 세포 분화 경로와 가소성(plasticity)을 고려하세요
- 임상적 의미와 면역치료 관련성을 반드시 포함하세요

JSON 형식으로 응답하세요:
{{
    "cell_profile": {{
        "primary_cell_type": "주요 분석 대상 면역세포 유형",
        "lineage": "면역 계통 (Adaptive/Innate/Innate-like)",
        "category": "세포 카테고리 (T cell/B cell/NK cell/Myeloid 등)",
        "overview": "세포 유형에 대한 종합 설명 (3문장 이상)",
        "developmental_origin": "발달 기원 (골수/흉선/말초 등)",
        "tissue_distribution": "주요 분포 조직"
    }},
    "surface_markers": [
        {{
            "marker_name": "CD 마커명",
            "expression": "positive/negative/high/low/variable",
            "role": "이 마커의 기능적 역할",
            "detection_method": "검출 방법 (surface staining/intracellular 등)",
            "panel_priority": "essential/recommended/optional"
        }}
    ],
    "functional_characteristics": {{
        "effector_functions": ["이펙터 기능 목록"],
        "cytokine_profile": {{
            "produced": ["분비 사이토카인"],
            "responsive_to": ["반응 사이토카인/자극"]
        }},
        "killing_mechanisms": ["세포독성 메커니즘 (해당 시)"],
        "regulatory_functions": ["조절 기능 (해당 시)"],
        "metabolic_profile": "대사 특성"
    }},
    "differentiation_pathway": {{
        "precursor": "전구세포",
        "stages": ["분화 단계 목록"],
        "key_transcription_factors": ["핵심 전사인자"],
        "key_cytokines": ["분화 유도 사이토카인"],
        "plasticity": "다른 세포 유형으로의 전환 가능성",
        "epigenetic_regulators": ["후성유전 조절인자"]
    }},
    "clinical_relevance": {{
        "disease_associations": ["연관 질병 목록"],
        "therapeutic_targets": ["치료 표적 분자"],
        "immunotherapy_applications": ["면역치료 적용"],
        "biomarker_potential": "바이오마커로서의 잠재력",
        "ongoing_clinical_trials": "관련 임상시험 동향"
    }}
}}
"""


@ToolRegistry.register
class ImmuneCellAgent(BaseAgent):
    """
    면역세포 특성화, 표면 마커 패널 분석, 분화 경로 및 기능 분석을 수행하는 에이전트

    - 면역세포 유형 식별 및 프로파일링
    - 유세포분석용 표면 마커 패널 구성
    - 분화 경로 및 전사인자 분석
    - 이펙터 기능 및 사이토카인 프로파일
    - 질병 연관성 및 면역치료 적용
    """

    agent_name: ClassVar[str] = "Immune_Cell_Agent"
    description: ClassVar[str] = "면역세포 특성화, 표면 마커 패널 분석, 분화 경로 및 기능 분석을 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["immunology", "cell_profiling", "surface_markers", "differentiation"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = ImmuneCellInput
    output_schema: ClassVar = ImmuneCellOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """면역세포 특성화 분석"""
        query = input.query
        logger.info(f"Profiling immune cells for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 면역세포 프로파일링 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 면역세포 마커 레퍼런스 로드
            markers = _load_immune_cell_markers()
            reference_text = self._format_reference_data(markers)

            prompt = IMMUNE_CELL_PROFILING_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"면역세포 마커 {len(markers)}종 레퍼런스 참조, LLM 기반 면역세포 프로파일링 중...",
                {"phase": "llm_generate", "markers_count": len(markers)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = ImmuneCellOutput(
                cell_profile=result_data.get("cell_profile", {}),
                surface_markers=result_data.get("surface_markers", []),
                functional_characteristics=result_data.get("functional_characteristics", {}),
                differentiation_pathway=result_data.get("differentiation_pathway", {}),
                clinical_relevance=result_data.get("clinical_relevance", {}),
            )

            cell_type = output_data.cell_profile.get("primary_cell_type", "unknown")
            marker_count = len(output_data.surface_markers)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"면역세포 프로파일링 완료: {cell_type}, 표면 마커 {marker_count}개 분석",
                {"phase": "complete", "cell_type": cell_type, "marker_count": marker_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"면역세포 프로파일링 완료: {cell_type} "
                f"(표면 마커 {marker_count}개 분석, "
                f"질병 연관 {len(output_data.clinical_relevance.get('disease_associations', []))}건)",
                    f"Immune cell profiling complete: {cell_type} "
                    f"({marker_count} surface markers analyzed, "
                    f"{len(output_data.clinical_relevance.get('disease_associations', []))} disease associations)",
                ),
                next_suggested_agents=["CAR_Design_Agent", "Cytokine_Agent"],
                metadata={
                    "cell_type": cell_type,
                    "marker_count": marker_count,
                    "markers_referenced": len(markers),
                },
            )

        except Exception as e:
            logger.error(f"Immune cell profiling failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"면역세포 프로파일링 실패: {str(e)}",
                    f"Immune cell profiling failed: {str(e)}",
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

    def _format_reference_data(self, markers: list[dict]) -> str:
        """면역세포 마커 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not markers:
            return "(면역세포 마커 레퍼런스 없음)"

        parts = []
        for m in markers:
            positive = ", ".join(m.get("surface_markers", {}).get("positive", [])[:5])
            negative = ", ".join(m.get("surface_markers", {}).get("negative", [])[:3])
            effectors = ", ".join(m.get("effector_molecules", [])[:3])
            parts.append(
                f"- **{m['cell_type']}** ({m['category']}, {m['lineage']}): "
                f"양성={positive} | 음성={negative} | "
                f"이펙터={effectors} | "
                f"빈도={m.get('typical_frequency_percent', 'N/A')} | "
                f"임상적 의의={m.get('clinical_significance', 'N/A')[:80]}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for immune cell profiling response")
        return {
            "cell_profile": {
                "primary_cell_type": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "lineage": "",
                "category": "",
                "overview": "",
                "developmental_origin": "",
                "tissue_distribution": "",
            },
            "surface_markers": [],
            "functional_characteristics": {
                "effector_functions": [],
                "cytokine_profile": {"produced": [], "responsive_to": []},
                "killing_mechanisms": [],
                "regulatory_functions": [],
                "metabolic_profile": "",
            },
            "differentiation_pathway": {
                "precursor": "",
                "stages": [],
                "key_transcription_factors": [],
                "key_cytokines": [],
                "plasticity": "",
                "epigenetic_regulators": [],
            },
            "clinical_relevance": {
                "disease_associations": [],
                "therapeutic_targets": [],
                "immunotherapy_applications": [],
                "biomarker_potential": "",
                "ongoing_clinical_trials": "",
            },
        }


# CLI 진입점
if __name__ == "__main__":
    ImmuneCellAgent.cli_main()

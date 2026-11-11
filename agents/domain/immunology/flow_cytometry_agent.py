"""Flow Cytometry Agent - 유세포분석 패널 설계, 게이팅 전략, 보상 매트릭스 및 데이터 분석 가이드 제공"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_FLOW_PANELS: list[dict] | None = None


def _load_flow_panels() -> list[dict]:
    """flow_panels.json 로드 (한 번만 읽고 캐싱)"""
    global _FLOW_PANELS
    if _FLOW_PANELS is not None:
        return _FLOW_PANELS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "imm" / "flow_panels.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _FLOW_PANELS = json.load(f)
        logger.info(f"Loaded {len(_FLOW_PANELS)} flow panels from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load flow panels: {e}")
        _FLOW_PANELS = []
    return _FLOW_PANELS


# === Input/Output Schemas ===

class FlowCytometryInput(FlexibleModel):
    """Flow Cytometry Agent 입력 스키마"""

    query: str = Field(..., description="유세포분석 관련 연구 질문 또는 분석 대상")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class FlowCytometryOutput(FlexibleModel):
    """Flow Cytometry Agent 출력 스키마"""

    panel_design: list[dict[str, Any]] = Field(
        default_factory=list, description="마커/형광체 조합, 레이저, 클론"
    )
    gating_strategy: dict[str, Any] = Field(
        default_factory=dict, description="게이팅 순서, 각 단계 설명"
    )
    expected_populations: list[dict[str, Any]] = Field(
        default_factory=list, description="예상 세포 집단, 빈도"
    )
    controls_required: dict[str, Any] = Field(
        default_factory=dict, description="보상 컨트롤, FMO, isotype"
    )
    analysis_parameters: dict[str, Any] = Field(
        default_factory=dict, description="통계 방법, 품질 기준"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "세포 아형의 예상 빈도는 검체 종류, 공여자, 자극 조건에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 예비 염색으로 확인해야 합니다.",
            "Expected subset frequencies depend on specimen type, donor and stimulation condition. This analysis does not estimate them; confirm with a pilot stain."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

FLOW_CYTOMETRY_DESIGN_PROMPT = """당신은 유세포분석(Flow Cytometry) 패널 설계 및 데이터 분석 전문가입니다.

연구 질문, 이전 분석 결과, 그리고 사용 가능한 유세포분석 패널 레퍼런스를 참고하여
최적의 유세포분석 실험 설계를 제안하세요.

## 연구 질문 / 분석 대상
{query}

## 이전 분석 결과
{previous_results}

## 사용 가능한 유세포분석 패널 레퍼런스
{reference_data}

## 설계 가이드라인
1. 연구 질문에 가장 적합한 마커/형광체 조합을 선택하세요
2. 스펙트럼 오버랩(spectral overlap)을 최소화하는 형광체 배치를 고려하세요
3. 고발현 마커에는 dim 형광체, 저발현 마커에는 bright 형광체를 매칭하세요
4. 실제 항체 클론명과 레이저 요구사양을 명시하세요
5. 각 게이팅 단계의 목적과 판별 기준을 구체적으로 기술하세요
6. 필수 컨트롤(보상 컨트롤, FMO, isotype, 양성/음성 컨트롤)을 빠짐없이 포함하세요

## 중요: 실제 실험실에서 바로 적용할 수 있는 수준의 구체적인 프로토콜을 작성하세요
- 각 마커별 항체 정보(클론, 형광체, 레이저, 권장 희석비)를 명시하세요
- 표면 염색과 세포내 염색 순서를 구분하세요
- 시료 준비 조건(세포 수, 부피, 고정/투과화 필요 여부)을 포함하세요

JSON 형식으로 응답하세요:
{{
    "panel_design": [
        {{
            "marker": "마커명 (예: CD3)",
            "fluorochrome": "형광체 (예: BV421)",
            "laser": "여기 레이저 (예: 405nm)",
            "clone": "항체 클론명 (예: UCHT1)",
            "staining_type": "surface 또는 intracellular",
            "dilution": "권장 희석비 (예: 1:100)",
            "rationale": "이 마커/형광체 선택 근거"
        }}
    ],
    "gating_strategy": {{
        "steps": [
            {{
                "order": 1,
                "gate_name": "게이트 이름 (예: FSC/SSC Lymphocyte Gate)",
                "parameters": "사용 파라미터 (예: FSC-A vs SSC-A)",
                "purpose": "이 게이트의 목적",
                "criteria": "게이팅 판별 기준"
            }}
        ],
        "hierarchy": "전체 게이팅 계층 요약 (예: FSC/SSC → Singlets → Live → CD3+ → CD4/CD8)"
    }},
    "expected_populations": [
        {{
            "population": "세포 집단명 (예: CD4+ Central Memory T cells)",
            "phenotype": "표현형 정의 (예: CD3+CD4+CD45RA-CCR7+)",
            "biological_significance": "생물학적 의의"
        }}
    ],
    "controls_required": {{
        "compensation_controls": ["단색 보상 컨트롤 목록"],
        "fmo_controls": ["FMO 컨트롤 목록 (어떤 마커를 빼는지)"],
        "isotype_controls": ["Isotype 컨트롤 목록 (필요시)"],
        "biological_controls": ["양성/음성 생물학적 컨트롤"],
        "notes": "컨트롤 관련 추가 참고사항"
    }},
    "analysis_parameters": {{
        "minimum_events": "최소 수집 이벤트 수",
        "acquisition_settings": "수집 설정 (속도, 역치 등)",
        "statistical_methods": ["통계 분석 방법 목록"],
        "quality_criteria": {{
            "viability_threshold_percent": 80,
            "singlet_recovery_percent": 90,
            "cv_threshold_percent": 5
        }},
        "software_recommendations": ["분석 소프트웨어 추천"]
    }}
}}
"""


@ToolRegistry.register
class FlowCytometryAgent(BaseAgent):
    """
    유세포분석 패널 설계 및 데이터 분석 전략을 LLM으로 설계하는 에이전트

    - 마커/형광체 조합 최적화 (스펙트럼 오버랩 최소화)
    - 게이팅 전략 및 계층 설계
    - 보상 매트릭스 및 컨트롤 설계
    - 세포 집단 정의 및 게이팅 전략
    - 데이터 분석 방법 및 품질 기준 제시
    """

    agent_name: ClassVar[str] = "Flow_Cytometry_Agent"
    description: ClassVar[str] = "유세포분석 패널 설계, 게이팅 전략, 보상 매트릭스 및 데이터 분석 가이드를 제공합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["flow_cytometry", "facs", "gating", "cell_analysis"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = FlowCytometryInput
    output_schema: ClassVar = FlowCytometryOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """유세포분석 패널 설계 및 분석 전략 생성"""
        query = input.query
        logger.info(f"Designing flow cytometry panel for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 유세포분석 패널 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 유세포분석 패널 레퍼런스 로드
            panels = _load_flow_panels()
            reference_text = self._format_reference_data(panels)

            prompt = FLOW_CYTOMETRY_DESIGN_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"유세포분석 패널 {len(panels)}개 레퍼런스 참조, LLM 기반 패널 설계 중...",
                {"phase": "llm_generate", "panels_count": len(panels)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = FlowCytometryOutput(
                panel_design=result_data.get("panel_design", []),
                gating_strategy=result_data.get("gating_strategy", {}),
                expected_populations=result_data.get("expected_populations", []),
                controls_required=result_data.get("controls_required", {}),
                analysis_parameters=result_data.get("analysis_parameters", {}),
            )

            marker_count = len(output_data.panel_design)
            population_count = len(output_data.expected_populations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"유세포분석 패널 설계 완료: {marker_count}개 마커, {population_count}개 예상 세포 집단",
                {"phase": "complete", "marker_count": marker_count, "population_count": population_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"유세포분석 패널 설계 완료: {marker_count}개 마커/형광체 조합, "
                f"{population_count}개 예상 세포 집단 식별, "
                f"게이팅 전략 및 컨트롤 설계 포함",
                    f"Flow cytometry panel designed: {marker_count} marker/fluorochrome combinations, "
                    f"{population_count} expected cell populations identified, "
                    f"including gating strategy and control design",
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={
                    "marker_count": marker_count,
                    "population_count": population_count,
                    "panels_referenced": len(panels),
                },
            )

        except Exception as e:
            logger.error(f"Flow cytometry panel design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"유세포분석 패널 설계 실패: {str(e)}",
                    f"Flow cytometry panel design failed: {str(e)}",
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

    def _format_reference_data(self, panels: list[dict]) -> str:
        """유세포분석 패널 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not panels:
            return "(유세포분석 패널 레퍼런스 없음)"

        parts = []
        for p in panels:
            markers_str = ", ".join(
                f"{m['marker']}({m['fluorochrome']})" for m in p.get("markers", [])[:6]
            )
            populations_str = ", ".join(p.get("populations_identified", [])[:3])
            parts.append(
                f"- **{p['panel_name']}**: {p['purpose']} | "
                f"마커: {markers_str} | "
                f"게이팅: {p.get('gating_strategy', 'N/A')} | "
                f"식별 집단: {populations_str} | "
                f"장비: {p.get('instrument', 'N/A')}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for flow cytometry response")
        return {
            "panel_design": [],
            "gating_strategy": {"steps": [], "hierarchy": ""},
            "expected_populations": [],
            "controls_required": {
                "compensation_controls": [],
                "fmo_controls": [],
                "isotype_controls": [],
                "biological_controls": [],
                "notes": "",
            },
            "analysis_parameters": {
                "minimum_events": "",
                "acquisition_settings": "",
                "statistical_methods": [],
                "quality_criteria": {},
                "software_recommendations": [],
            },
        }


# CLI 진입점
if __name__ == "__main__":
    FlowCytometryAgent.cli_main()

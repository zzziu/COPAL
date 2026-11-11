"""Docking Agent - 분자 도킹 시뮬레이션 설계 및 결합 에너지 예측"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_DOCKING_METHODS: list[dict] | None = None


def _load_docking_methods() -> list[dict]:
    """docking_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _DOCKING_METHODS
    if _DOCKING_METHODS is not None:
        return _DOCKING_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "drg" / "docking_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _DOCKING_METHODS = json.load(f)
        logger.info(f"Loaded {len(_DOCKING_METHODS)} docking methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load docking methods: {e}")
        _DOCKING_METHODS = []
    return _DOCKING_METHODS


# === Input/Output Schemas ===

class DockingInput(FlexibleModel):
    """Docking Agent 입력 스키마"""

    query: str = Field(..., description="분자 도킹 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    docking_method: str | None = Field(
        default=None, description="도킹 방법 (rigid, flexible, ensemble, covalent 등)"
    )
    target_structure: str | None = Field(
        default=None, description="타겟 구조 (PDB ID 또는 설명)"
    )


class DockingOutput(FlexibleModel):
    """Docking Agent 출력 스키마"""

    structure_preparation: dict[str, Any] = Field(
        default_factory=dict, description="단백질/리간드 준비, 결합 사이트 식별, 그리드 설정"
    )
    docking_protocol: dict[str, Any] = Field(
        default_factory=dict, description="도킹 소프트웨어, 스코어링 함수, 파라미터, 검증"
    )
    binding_analysis: dict[str, Any] = Field(
        default_factory=dict, description="핵심 상호작용, 결합 에너지 분해, hotspot 잔기"
    )
    virtual_screening: dict[str, Any] = Field(
        default_factory=dict, description="라이브러리 필터링, 도킹 워크플로우, 후처리"
    )
    md_simulation: dict[str, Any] = Field(
        default_factory=dict, description="MD 정제 프로토콜, MM-GBSA/PBSA, 궤적 분석"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )


# === Prompts ===

DOCKING_PROMPT = """당신은 분자 도킹 및 구조 기반 약물 설계(SBDD) 전문가입니다.
리지드 도킹, 플렉서블 도킹, 앙상블 도킹, 공유 결합 도킹, 프래그먼트 도킹 등 다양한 도킹 방법론과
스코어링 함수, MD 시뮬레이션 기반 결합 에너지 계산에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 도킹 방법론 레퍼런스 데이터를 참고하여
분자 도킹 프로토콜을 설계하고 결합 에너지를 예측하는 전략을 수립하세요.

## 연구 질문
{query}

## 도킹 방법
{docking_method}

## 타겟 구조
{target_structure}

## 이전 분석 결과
{previous_results}

## 도킹 방법론 레퍼런스 데이터
{reference_data}

## 설계 가이드라인
1. 타겟 단백질 및 리간드의 구조 준비 절차를 상세히 기술하세요
2. 연구 목적에 적합한 도킹 소프트웨어와 스코어링 함수를 선택하세요
3. 결합 모드 분석, 에너지 분해, 핵심 상호작용을 포함하세요
4. 가상 스크리닝 워크플로우와 후처리 전략을 포함하세요
5. MD 시뮬레이션 기반 결합 에너지 정제 프로토콜을 제시하세요

## 중요
- 도킹 방법 선택 시 계산 비용과 정확도의 트레이드오프를 고려하세요
- 최신 AI 기반 스코어링 함수(gnina, DiffDock 등)도 참고하세요
- 도킹 결과의 실험적 검증 방법(SPR, ITC, X-ray 등)을 포함하세요

JSON 형식으로 응답하세요:
{{
    "structure_preparation": {{
        "protein_preparation": "단백질 구조 준비 절차 (프로톤화, 루프 모델링, 에너지 최소화)",
        "ligand_preparation": "리간드 준비 절차 (3D 생성, 프로톤화, 형태 생성)",
        "binding_site": "결합 사이트 식별 방법 및 그리드 박스 설정",
        "water_treatment": "결합 사이트 내 물 분자 처리 전략",
        "overview": "구조 준비 전략 종합 설명 (3문장 이상)"
    }},
    "docking_protocol": {{
        "software": "선택한 도킹 소프트웨어 및 버전",
        "scoring_function": "스코어링 함수 설명 및 선택 근거",
        "parameters": "도킹 파라미터 설정 (exhaustiveness, num_modes 등)",
        "validation": "도킹 프로토콜 검증 방법 (재도킹, 교차 도킹 등)",
        "post_processing": "도킹 결과 후처리 (클러스터링, 필터링, 시각화)"
    }},
    "binding_analysis": {{
        "key_interactions": ["핵심 비공유 상호작용 (수소결합, 소수성, π-π 등)"],
        "energy_decomposition": "결합 에너지 분해 분석 (잔기별 기여도)",
        "hotspot_residues": ["핫스팟 잔기 목록 및 역할"],
        "selectivity_determinants": "선택성 결정 인자 분석",
        "binding_mode_summary": "결합 모드 종합 요약"
    }},
    "virtual_screening": {{
        "library_preparation": "화합물 라이브러리 준비 및 필터링 (Lipinski, PAINS 등)",
        "screening_workflow": "가상 스크리닝 워크플로우 (단계별 필터링)",
        "hit_selection": "히트 선별 기준 및 다양성 분석",
        "experimental_validation": "히트 실험적 검증 방법 (SPR, ITC, 효소 활성)"
    }},
    "md_simulation": {{
        "protocol": "MD 시뮬레이션 프로토콜 (력장, 시뮬레이션 시간, 앙상블)",
        "binding_energy": "결합 에너지 계산 방법 (MM-GBSA, MM-PBSA, FEP)",
        "trajectory_analysis": "궤적 분석 (RMSD, RMSF, 수소결합 점유율)",
        "stability_assessment": "결합 안정성 평가 기준"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class DockingAgent(BaseAgent):
    """
    분자 도킹 시뮬레이션 설계 및 결합 에너지 예측 에이전트

    - 단백질/리간드 구조 준비 및 결합 사이트 식별
    - 도킹 프로토콜 설계 (소프트웨어, 스코어링 함수, 파라미터)
    - 결합 모드 분석 및 에너지 분해
    - 가상 스크리닝 워크플로우 설계
    - MD 시뮬레이션 기반 결합 에너지 정제
    """

    agent_name: ClassVar[str] = "Docking_Agent"
    description: ClassVar[str] = "분자 도킹 시뮬레이션을 설계하고 결합 에너지를 예측합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["drug_discovery", "molecular_docking", "binding_energy", "virtual_screening", "scoring_function"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = DockingInput
    output_schema: ClassVar = DockingOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """분자 도킹 프로토콜 설계 및 결합 분석"""
        query = input.query
        logger.info(f"Designing molecular docking protocol for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        docking_method = input.parameters.get("docking_method", "not specified")
        target_structure = input.parameters.get("target_structure", "not specified")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 분자 도킹 프로토콜 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 도킹 방법론 레퍼런스 로드
            methods = _load_docking_methods()
            reference_text = self._format_reference_data(methods)

            prompt = DOCKING_PROMPT.format(
                query=query,
                docking_method=docking_method,
                target_structure=target_structure,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"도킹 방법론 {len(methods)}종 레퍼런스 참조, 분자 도킹 프로토콜 설계 및 결합 분석 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = DockingOutput(
                structure_preparation=result_data.get("structure_preparation", {}),
                docking_protocol=result_data.get("docking_protocol", {}),
                binding_analysis=result_data.get("binding_analysis", {}),
                virtual_screening=result_data.get("virtual_screening", {}),
                md_simulation=result_data.get("md_simulation", {}),
                recommendations=result_data.get("recommendations", []),
            )

            software = output_data.docking_protocol.get("software", docking_method)
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"분석 완료: {str(software)[:30]} 기반 도킹 프로토콜, 추천 사항 {rec_count}건",
                {"phase": "complete", "software": software, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"분자 도킹 프로토콜 설계 완료: {str(software)[:50]} "
                f"(구조 준비, 결합 분석, 가상 스크리닝, MD 정제 포함, "
                f"추천 사항 {rec_count}건)",
                    f"Molecular docking protocol designed: {str(software)[:50]} "
                    f"(including structure preparation, binding analysis, virtual screening, MD refinement, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["ADMET_Agent", "Compound_Agent"],
                metadata={
                    "docking_method": docking_method,
                    "target_structure": target_structure,
                    "recommendation_count": rec_count,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Molecular docking protocol design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"분자 도킹 프로토콜 설계 실패: {str(e)}",
                    f"Molecular docking protocol design failed: {str(e)}",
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

    def _format_reference_data(self, methods: list[dict]) -> str:
        """도킹 방법론 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(도킹 방법론 레퍼런스 없음)"

        parts = []
        for m in methods:
            platforms = ", ".join(m.get("platforms", [])[:3])
            metrics = ", ".join(m.get("key_metrics", [])[:3])
            advantages = ", ".join(m.get("advantages", [])[:2])
            parts.append(
                f"- **{m['name']}** ({m['category']}): "
                f"{m.get('description', '')[:80]} | "
                f"플랫폼={platforms} | "
                f"지표={metrics} | "
                f"장점={advantages}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for molecular docking response")
        return {
            "structure_preparation": {
                "protein_preparation": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "ligand_preparation": "",
                "binding_site": "",
                "water_treatment": "",
                "overview": "",
            },
            "docking_protocol": {
                "software": "",
                "scoring_function": "",
                "parameters": "",
                "validation": "",
                "post_processing": "",
            },
            "binding_analysis": {
                "key_interactions": [],
                "energy_decomposition": "",
                "hotspot_residues": [],
                "selectivity_determinants": "",
                "binding_mode_summary": "",
            },
            "virtual_screening": {
                "library_preparation": "",
                "screening_workflow": "",
                "hit_selection": "",
                "experimental_validation": "",
            },
            "md_simulation": {
                "protocol": "",
                "binding_energy": "",
                "trajectory_analysis": "",
                "stability_assessment": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    DockingAgent.cli_main()

"""Circuit Agent - 유전자 회로 설계 및 시뮬레이션 전략 수립"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_GENE_CIRCUITS: list[dict] | None = None

def _load_gene_circuits() -> list[dict]:
    """gene_circuits.json 로드 (한 번만 읽고 캐싱)"""
    global _GENE_CIRCUITS
    if _GENE_CIRCUITS is not None:
        return _GENE_CIRCUITS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "syn" / "gene_circuits.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _GENE_CIRCUITS = json.load(f)
        logger.info(f"Loaded {len(_GENE_CIRCUITS)} gene circuits from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load gene circuits: {e}")
        _GENE_CIRCUITS = []
    return _GENE_CIRCUITS


# === Input/Output Schemas ===

class CircuitInput(FlexibleModel):
    """Circuit Agent 입력 스키마"""

    query: str = Field(..., description="유전자 회로 설계 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    circuit_type: str | None = Field(
        default=None, description="회로 유형 (toggle_switch, oscillator, logic_gate, biosensor 등)"
    )
    host_organism: str | None = Field(
        default=None, description="숙주 세포 (E. coli, S. cerevisiae 등)"
    )


class CircuitOutput(FlexibleModel):
    """Circuit Agent 출력 스키마"""

    circuit_design: dict[str, Any] = Field(
        default_factory=dict, description="회로 토폴로지, 구성 요소, 설계 원리"
    )
    parts_selection: dict[str, Any] = Field(
        default_factory=dict, description="프로모터, RBS, 터미네이터 선택 및 근거"
    )
    simulation_strategy: dict[str, Any] = Field(
        default_factory=dict, description="ODE 모델링, 파라미터 추정, 시뮬레이션 도구"
    )
    characterization_plan: dict[str, Any] = Field(
        default_factory=dict, description="회로 특성화 실험 계획"
    )
    optimization_strategy: dict[str, Any] = Field(
        default_factory=dict, description="회로 최적화 전략"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )


# === Prompts ===

CIRCUIT_DESIGN_PROMPT = """당신은 합성생물학 유전자 회로 설계 전문가입니다.
토글 스위치, 오실레이터, 논리 게이트, 바이오센서, CRISPRi 회로 등 다양한 유전자 회로의 설계, 시뮬레이션, 특성화에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 유전자 회로 레퍼런스 데이터를 참고하여
유전자 회로 설계 전략을 수립하고 최적의 시뮬레이션 및 특성화 방법론을 추천하세요.

## 연구 질문
{query}

## 회로 유형
{circuit_type}

## 숙주 세포
{host_organism}

## 이전 분석 결과
{previous_results}

## 유전자 회로 레퍼런스 데이터
{reference_data}

## 설계 가이드라인
1. 연구 목적에 적합한 회로 토폴로지와 구성 요소를 설계하세요
2. 프로모터, RBS, 터미네이터 등 유전자 부품 선택의 근거를 제시하세요
3. ODE 모델링, 확률적 시뮬레이션 등 시뮬레이션 전략을 수립하세요
4. 회로 특성화를 위한 실험 계획을 구체적으로 작성하세요
5. 회로 성능 최적화를 위한 전략을 포함하세요

## 중요
- 회로 토폴로지 설계 시 정성적/정량적 설계 원리를 모두 포함하세요
- 최신 시뮬레이션 도구(Cello, iBioSim, COPASI 등)를 우선 추천하세요
- 숙주 세포 특이적 고려사항(부담, 크로스토크, 문맥 효과)을 포함하세요

JSON 형식으로 응답하세요:
{{
    "circuit_design": {{
        "topology": "회로 토폴로지 설명",
        "components": ["회로 구성 요소 목록"],
        "design_principles": ["설계 원리 및 근거"],
        "circuit_diagram": "회로 다이어그램 텍스트 설명",
        "expected_behavior": "예상 동작 특성 설명",
        "overview": "유전자 회로 설계 전략 종합 설명 (3문장 이상)"
    }},
    "parts_selection": {{
        "promoters": [
            {{"name": "프로모터명", "type": "유형", "strength": "강도", "rationale": "선택 근거"}}
        ],
        "rbs_elements": [
            {{"name": "RBS명", "translation_rate": "번역 속도", "rationale": "선택 근거"}}
        ],
        "terminators": [
            {{"name": "터미네이터명", "efficiency": "효율", "rationale": "선택 근거"}}
        ],
        "reporters": ["리포터 유전자 목록"],
        "selection_criteria": "부품 선택 기준 설명"
    }},
    "simulation_strategy": {{
        "modeling_approach": "모델링 접근법 (ODE, stochastic, hybrid)",
        "mathematical_model": "수학적 모델 설명 (Hill function, mass action 등)",
        "parameter_estimation": "파라미터 추정 방법",
        "simulation_tools": ["추천 시뮬레이션 도구"],
        "sensitivity_analysis": "민감도 분석 전략",
        "expected_dynamics": "예상 동역학 결과"
    }},
    "characterization_plan": {{
        "transfer_function": "전달 함수 측정 계획",
        "dynamic_range": "동적 범위 측정 방법",
        "temporal_response": "시간 응답 측정 방법",
        "orthogonality_test": "직교성 검증 실험",
        "robustness_test": "강건성 검증 실험",
        "measurement_methods": ["측정 방법 (플레이트 리더, 유세포, 현미경 등)"]
    }},
    "optimization_strategy": {{
        "parameter_tuning": "파라미터 튜닝 전략",
        "library_approach": "부품 라이브러리 기반 최적화",
        "directed_evolution": "지향 진화 적용 가능성",
        "computational_optimization": "계산적 최적화 방법",
        "context_effects": "문맥 효과 완화 전략",
        "host_burden": "숙주 부담 최소화 전략"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class CircuitAgent(BaseAgent):
    """
    유전자 회로 설계 및 시뮬레이션 전략 수립 에이전트

    - 회로 토폴로지 설계 (토글 스위치, 오실레이터, 논리 게이트, 바이오센서)
    - 유전자 부품 선택 (프로모터, RBS, 터미네이터)
    - 시뮬레이션 전략 수립 (ODE, 확률적 시뮬레이션, 도구 추천)
    - 회로 특성화 실험 계획
    - 회로 최적화 전략 (파라미터 튜닝, 문맥 효과 완화)
    """

    agent_name: ClassVar[str] = "Circuit_Agent"
    description: ClassVar[str] = "유전자 회로 설계 및 시뮬레이션 전략 수립"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["synthetic_biology", "gene_circuit", "toggle_switch", "oscillator", "logic_gate"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = CircuitInput
    output_schema: ClassVar = CircuitOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """유전자 회로 설계 전략 수립"""
        query = input.query
        logger.info(f"Designing gene circuit strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        circuit_type = input.parameters.get("circuit_type", "not specified")
        host_organism = input.parameters.get("host_organism", "E. coli")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 유전자 회로 설계 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 유전자 회로 레퍼런스 로드
            circuits = _load_gene_circuits()
            reference_text = self._format_reference_data(circuits)

            prompt = CIRCUIT_DESIGN_PROMPT.format(
                query=query,
                circuit_type=circuit_type,
                host_organism=host_organism,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"유전자 회로 {len(circuits)}종 레퍼런스 참조, LLM 기반 회로 설계 전략 수립 중...",
                {"phase": "llm_generate", "circuits_count": len(circuits)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = CircuitOutput(
                circuit_design=result_data.get("circuit_design", {}),
                parts_selection=result_data.get("parts_selection", {}),
                simulation_strategy=result_data.get("simulation_strategy", {}),
                characterization_plan=result_data.get("characterization_plan", {}),
                optimization_strategy=result_data.get("optimization_strategy", {}),
                recommendations=result_data.get("recommendations", []),
            )

            topology = output_data.circuit_design.get("topology", circuit_type)
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"유전자 회로 설계 전략 수립 완료: {topology[:30]} 토폴로지, 추천 사항 {rec_count}건",
                {"phase": "complete", "topology": topology, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"유전자 회로 설계 전략 수립 완료: {topology[:50]} 토폴로지 "
                f"(부품 선택, 시뮬레이션 전략, 특성화 계획 포함, "
                f"추천 사항 {rec_count}건)",
                    f"Genetic circuit design strategy established: {topology[:50]} topology "
                    f"(including part selection, simulation strategy, characterization plan, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["Parts_Agent", "DBTL_Agent"],
                metadata={
                    "circuit_type": circuit_type,
                    "host_organism": host_organism,
                    "recommendation_count": rec_count,
                    "circuits_referenced": len(circuits),
                },
            )

        except Exception as e:
            logger.error(f"Gene circuit design strategy failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"유전자 회로 설계 전략 수립 실패: {str(e)}",
                    f"Genetic circuit design strategy failed: {str(e)}",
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

    def _format_reference_data(self, circuits: list[dict]) -> str:
        """유전자 회로 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not circuits:
            return "(유전자 회로 레퍼런스 없음)"

        parts = []
        for c in circuits:
            platforms = ", ".join(c.get("platforms", [])[:3])
            metrics = ", ".join(c.get("key_metrics", [])[:3])
            advantages = ", ".join(c.get("advantages", [])[:2])
            parts.append(
                f"- **{c['name']}** ({c['category']}): "
                f"{c.get('description', '')[:80]} | "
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
        logger.warning("JSON parse failed for gene circuit design response")
        return {
            "circuit_design": {
                "topology": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "components": [],
                "design_principles": [],
                "circuit_diagram": "",
                "expected_behavior": "",
                "overview": "",
            },
            "parts_selection": {
                "promoters": [],
                "rbs_elements": [],
                "terminators": [],
                "reporters": [],
                "selection_criteria": "",
            },
            "simulation_strategy": {
                "modeling_approach": "",
                "mathematical_model": "",
                "parameter_estimation": "",
                "simulation_tools": [],
                "sensitivity_analysis": "",
                "expected_dynamics": "",
            },
            "characterization_plan": {
                "transfer_function": "",
                "dynamic_range": "",
                "temporal_response": "",
                "orthogonality_test": "",
                "robustness_test": "",
                "measurement_methods": [],
            },
            "optimization_strategy": {
                "parameter_tuning": "",
                "library_approach": "",
                "directed_evolution": "",
                "computational_optimization": "",
                "context_effects": "",
                "host_burden": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    CircuitAgent.cli_main()

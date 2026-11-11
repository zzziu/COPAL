"""Survival Agent - 생존 분석 전략 설계, 통계 모델 추천, Kaplan-Meier/Cox 분석 가이드"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_SURVIVAL_METHODS: list[dict] | None = None


def _load_survival_methods() -> list[dict]:
    """survival_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _SURVIVAL_METHODS
    if _SURVIVAL_METHODS is not None:
        return _SURVIVAL_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "omi" / "survival_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _SURVIVAL_METHODS = json.load(f)
        logger.info(f"Loaded {len(_SURVIVAL_METHODS)} survival methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load survival methods: {e}")
        _SURVIVAL_METHODS = []
    return _SURVIVAL_METHODS


# === Input/Output Schemas ===

class SurvivalInput(FlexibleModel):
    """Survival Agent 입력 스키마"""

    query: str = Field(..., description="생존 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class SurvivalOutput(FlexibleModel):
    """Survival Agent 출력 스키마"""

    analysis_design: dict[str, Any] = Field(
        default_factory=dict, description="생존 분석 연구 설계"
    )
    statistical_methods: list[dict[str, Any]] = Field(
        default_factory=list, description="추천 통계 방법론 목록"
    )
    model_selection: dict[str, Any] = Field(
        default_factory=dict, description="모델 선택 전략 및 비교"
    )
    visualization_strategy: dict[str, Any] = Field(
        default_factory=dict, description="시각화 전략 및 권장 도구"
    )
    interpretation_guide: dict[str, Any] = Field(
        default_factory=dict, description="결과 해석 가이드 및 주의사항"
    )


# === Prompts ===

SURVIVAL_ANALYSIS_PROMPT = """당신은 생존 분석(Survival Analysis) 전문 통계학자입니다.
Kaplan-Meier, Cox 비례위험 모형, 경쟁 위험 분석, 기계학습 기반 생존 예측 등에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 생존 분석 방법론 레퍼런스 데이터를 참고하여
최적의 생존 분석 전략을 설계하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 생존 분석 방법론 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 목적과 데이터 특성에 적합한 생존 분석 방법을 선택하세요
2. 비례위험 가정 검정, 경쟁 위험, 시간 의존 공변량 등을 고려하세요
3. 주요 통계 방법과 보완적 분석 방법을 함께 제시하세요
4. Kaplan-Meier 곡선, Forest plot 등 시각화 전략을 포함하세요
5. 결과 해석 시 주의사항과 보고 가이드라인을 제공하세요

## 중요
- 비례위험 가정 위반 시 대안적 방법(RMST, landmark 등)을 제시하세요
- R과 Python 모두에서 구현 가능한 도구를 권장하세요
- 임상시험 보고 기준(CONSORT, STROBE)을 고려하세요

JSON 형식으로 응답하세요:
{{
    "analysis_design": {{
        "study_type": "연구 유형 (임상시험/관찰연구/후향적 등)",
        "primary_endpoint": "1차 평가변수 (OS, PFS, DFS 등)",
        "secondary_endpoints": ["2차 평가변수"],
        "time_origin": "시간 원점 정의 (진단일/치료시작일 등)",
        "event_definition": "사건 정의",
        "censoring_mechanism": "중도절단 유형 및 처리",
        "follow_up_plan": "추적 관찰 계획",
        "sample_size": {{
            "required_events": "필요 사건 수",
            "total_sample": "총 표본 크기",
            "power_analysis": "검정력 분석 근거",
            "assumptions": "가정 (HR, median survival, accrual 등)"
        }}
    }},
    "statistical_methods": [
        {{
            "method_name": "분석 방법명",
            "category": "nonparametric/semiparametric/parametric/machine_learning",
            "role": "primary/secondary/sensitivity/exploratory",
            "rationale": "이 방법을 선택한 근거",
            "assumptions_to_check": ["확인해야 할 가정"],
            "implementation": {{
                "r_code_example": "R 코드 예시 (패키지::함수)",
                "python_code_example": "Python 코드 예시 (패키지.함수)"
            }},
            "expected_output": "기대되는 산출물"
        }}
    ],
    "model_selection": {{
        "primary_model": "주요 모형",
        "alternative_models": ["대안 모형 (PH 위반 시 등)"],
        "model_comparison_criteria": ["모형 비교 기준 (AIC, C-index 등)"],
        "variable_selection": "변수 선택 방법",
        "interaction_testing": "교호작용 검정 계획",
        "sensitivity_analyses": ["민감도 분석 계획"]
    }},
    "visualization_strategy": {{
        "kaplan_meier": {{
            "elements": ["포함 요소 (CI, number at risk, censoring marks 등)"],
            "style_guide": "스타일 가이드라인"
        }},
        "forest_plot": {{
            "subgroups": ["하위군 목록"],
            "metrics_displayed": "표시 지표 (HR, CI)"
        }},
        "additional_plots": ["추가 시각화 (cumulative hazard, residual plots 등)"],
        "tools": ["시각화 도구 (ggsurvplot, matplotlib 등)"]
    }},
    "interpretation_guide": {{
        "key_metrics_interpretation": {{
            "hazard_ratio": "HR 해석 가이드",
            "median_survival": "중위 생존 해석",
            "survival_rate": "생존율 해석 (1년, 3년, 5년)"
        }},
        "common_pitfalls": ["흔한 해석 오류"],
        "reporting_checklist": ["보고 시 포함 항목 체크리스트"],
        "limitations": ["분석 제한점"]
    }}
}}
"""


@ToolRegistry.register
class SurvivalAgent(BaseAgent):
    """
    생존 분석 전략 설계, 통계 모델 추천, Kaplan-Meier/Cox 분석 가이드를 수행하는 에이전트

    - 생존 분석 연구 설계 및 endpoint 정의
    - 최적 통계 방법론 선택 (KM, Cox, competing risks 등)
    - 모델 선택 및 비교 전략
    - 시각화 전략 (KM 곡선, Forest plot 등)
    - 결과 해석 가이드 및 보고 체크리스트
    """

    agent_name: ClassVar[str] = "Survival_Agent"
    description: ClassVar[str] = "생존 분석 전략 설계, 통계 모델 추천, Kaplan-Meier/Cox 분석 가이드를 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["omics", "survival_analysis", "statistics", "kaplan_meier", "cox_regression"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = SurvivalInput
    output_schema: ClassVar = SurvivalOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """생존 분석 전략 설계"""
        query = input.query
        logger.info(f"Designing survival analysis strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 생존 분석 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 생존 분석 방법론 레퍼런스 로드
            methods = _load_survival_methods()
            reference_text = self._format_reference_data(methods)

            prompt = SURVIVAL_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"생존 분석 방법론 {len(methods)}종 레퍼런스 참조, LLM 기반 분석 전략 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = SurvivalOutput(
                analysis_design=result_data.get("analysis_design", {}),
                statistical_methods=result_data.get("statistical_methods", []),
                model_selection=result_data.get("model_selection", {}),
                visualization_strategy=result_data.get("visualization_strategy", {}),
                interpretation_guide=result_data.get("interpretation_guide", {}),
            )

            method_count = len(output_data.statistical_methods)
            primary_endpoint = output_data.analysis_design.get("primary_endpoint", "unknown")

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"생존 분석 전략 설계 완료: {primary_endpoint}, 통계 방법 {method_count}개 추천",
                {"phase": "complete", "primary_endpoint": primary_endpoint, "method_count": method_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"생존 분석 전략 설계 완료: {primary_endpoint} "
                f"(통계 방법 {method_count}개 추천, "
                f"시각화 전략 포함)",
                    f"Survival analysis strategy designed: {primary_endpoint} "
                    f"({method_count} statistical methods recommended, "
                    f"including visualization strategy)",
                ),
                next_suggested_agents=["Recommendation_Agent", "Inference_Agent"],
                metadata={
                    "method_count": method_count,
                    "primary_endpoint": primary_endpoint,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Survival analysis strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"생존 분석 전략 설계 실패: {str(e)}",
                    f"Survival analysis strategy design failed: {str(e)}",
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
        """생존 분석 방법론 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(생존 분석 방법론 레퍼런스 없음)"

        parts = []
        for m in methods:
            assumptions = ", ".join(m.get("assumptions", [])[:3])
            tools_r = ", ".join(m.get("tools_r", [])[:2])
            tools_py = ", ".join(m.get("tools_python", [])[:2])
            best_for = ", ".join(m.get("best_for", [])[:2])
            parts.append(
                f"- **{m['method_name']}** ({m['category']}): "
                f"가정={assumptions} | "
                f"R={tools_r} | Python={tools_py} | "
                f"적합={best_for} | "
                f"해석={m.get('interpretation_guide', 'N/A')[:80]}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for survival analysis response")
        return {
            "analysis_design": {
                "study_type": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "primary_endpoint": "",
                "secondary_endpoints": [],
                "time_origin": "",
                "event_definition": "",
                "censoring_mechanism": "",
                "follow_up_plan": "",
                "sample_size": {},
            },
            "statistical_methods": [],
            "model_selection": {
                "primary_model": "",
                "alternative_models": [],
                "model_comparison_criteria": [],
                "variable_selection": "",
                "interaction_testing": "",
                "sensitivity_analyses": [],
            },
            "visualization_strategy": {
                "kaplan_meier": {"elements": [], "style_guide": ""},
                "forest_plot": {"subgroups": [], "metrics_displayed": ""},
                "additional_plots": [],
                "tools": [],
            },
            "interpretation_guide": {
                "key_metrics_interpretation": {
                    "hazard_ratio": "",
                    "median_survival": "",
                    "survival_rate": "",
                },
                "common_pitfalls": [],
                "reporting_checklist": [],
                "limitations": [],
            },
        }


# CLI 진입점
if __name__ == "__main__":
    SurvivalAgent.cli_main()

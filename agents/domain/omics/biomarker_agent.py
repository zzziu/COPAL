"""Biomarker Agent - 바이오마커 발굴 전략 설계, 검증 파이프라인 가이드, ROC 분석 및 통계적 평가 추천"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_BIOMARKER_CRITERIA: list[dict] | None = None


def _load_biomarker_criteria() -> list[dict]:
    """biomarker_criteria.json 로드 (한 번만 읽고 캐싱)"""
    global _BIOMARKER_CRITERIA
    if _BIOMARKER_CRITERIA is not None:
        return _BIOMARKER_CRITERIA

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "omi" / "biomarker_criteria.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _BIOMARKER_CRITERIA = json.load(f)
        logger.info(f"Loaded {len(_BIOMARKER_CRITERIA)} biomarker criteria from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load biomarker criteria: {e}")
        _BIOMARKER_CRITERIA = []
    return _BIOMARKER_CRITERIA


# === Input/Output Schemas ===

class BiomarkerInput(FlexibleModel):
    """Biomarker Agent 입력 스키마"""

    query: str = Field(..., description="바이오마커 발굴 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class BiomarkerOutput(FlexibleModel):
    """Biomarker Agent 출력 스키마"""

    biomarker_candidates: list[dict[str, Any]] = Field(
        default_factory=list, description="후보 바이오마커 목록 및 근거"
    )
    discovery_strategy: dict[str, Any] = Field(
        default_factory=dict, description="바이오마커 발굴 전략 및 방법론"
    )
    validation_pipeline: dict[str, Any] = Field(
        default_factory=dict, description="검증 파이프라인 설계"
    )
    statistical_evaluation: dict[str, Any] = Field(
        default_factory=dict, description="통계적 평가 방법 및 기준"
    )
    clinical_translation: dict[str, Any] = Field(
        default_factory=dict, description="임상 적용 전략 및 규제 고려사항"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "AUC·민감도 같은 성능 값은 코호트 구성과 측정 플랫폼에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 검증 코호트에서 산출해야 합니다.",
            "Performance values such as AUC and sensitivity depend on cohort composition and assay platform. This analysis does not estimate them; derive them from a validation cohort."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

BIOMARKER_DISCOVERY_PROMPT = """당신은 바이오마커 발굴 및 검증 전문가입니다.
오믹스 데이터 분석, 통계적 평가, 임상 검증 파이프라인에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 바이오마커 기준 레퍼런스 데이터를 참고하여
바이오마커 발굴 전략, 검증 파이프라인, 통계적 평가 방법을 설계하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 바이오마커 기준 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 목적에 적합한 바이오마커 유형(diagnostic/prognostic/predictive 등)을 식별하세요
2. 발굴 전략과 오믹스 데이터 분석 파이프라인을 설계하세요
3. 내부/외부 검증 계획을 수립하세요
4. ROC 분석, sensitivity/specificity 등 통계적 평가 기준을 제시하세요
5. 임상 적용 가능성과 규제 경로를 포함하세요

## 중요
- 발굴(discovery) → 검증(validation) → 임상적용(clinical translation) 단계를 명확히 구분하세요
- 각 바이오마커 후보에 대해 근거 수준(evidence level)을 명시하세요
- 통계적 평가에서 다중 검정 보정, 과적합 방지 전략을 포함하세요

JSON 형식으로 응답하세요:
{{
    "biomarker_candidates": [
        {{
            "name": "후보 바이오마커 이름",
            "type": "diagnostic/prognostic/predictive/pharmacodynamic/safety",
            "rationale": "선정 근거 (3문장 이상)",
            "data_source": "발굴에 사용된 데이터 유형",
            "evidence_level": "근거 수준",
            "priority": "high/medium/low"
        }}
    ],
    "discovery_strategy": {{
        "study_design": "연구 설계 유형",
        "omics_approach": ["사용할 오믹스 기술"],
        "sample_requirements": {{
            "sample_type": "검체 유형",
            "discovery_cohort_size": "발굴 코호트 크기",
            "validation_cohort_size": "검증 코호트 크기",
            "inclusion_criteria": ["포함 기준"],
            "exclusion_criteria": ["제외 기준"]
        }},
        "analysis_pipeline": ["분석 파이프라인 단계별 설명"],
        "feature_selection_method": "변수 선택 방법",
        "quality_control": ["품질 관리 단계"]
    }},
    "validation_pipeline": {{
        "internal_validation": {{
            "method": "내부 검증 방법 (cross-validation, bootstrap 등)",
            "metrics": ["평가 지표"]
        }},
        "external_validation": {{
            "cohort_requirements": "외부 검증 코호트 요건",
            "multi_center_plan": "다기관 검증 계획"
        }},
        "analytical_validation": {{
            "assay_development": "분석법 개발 계획",
            "reproducibility": "재현성 평가",
            "stability": "검체 안정성 평가"
        }},
        "clinical_validation": {{
            "study_design": "임상 검증 연구 설계",
            "primary_endpoint": "1차 평가변수",
            "sample_size_justification": "표본 크기 근거"
        }}
    }},
    "statistical_evaluation": {{
        "primary_metrics": ["주요 통계 지표 (AUC-ROC, sensitivity, specificity 등)"],
        "roc_analysis": {{
            "method": "ROC 분석 방법",
            "optimal_cutoff": "최적 cutoff 결정 방법 (Youden index 등)",
            "confidence_interval": "신뢰구간 산출 방법"
        }},
        "multiple_testing_correction": "다중 비교 보정 방법",
        "overfitting_prevention": ["과적합 방지 전략"],
        "subgroup_analysis": "하위군 분석 계획",
        "software_tools": ["사용 권장 도구 (R/Python 패키지)"]
    }},
    "clinical_translation": {{
        "regulatory_pathway": "규제 경로 (FDA/KFDA)",
        "companion_diagnostic": "동반진단 개발 가능성",
        "clinical_utility": "임상적 유용성 (기존 대비 개선점)",
        "implementation_barriers": ["임상 적용 장벽"],
        "cost_effectiveness": "비용 효과성 고려사항",
        "timeline": "개발 타임라인 예상"
    }}
}}
"""


@ToolRegistry.register
class BiomarkerAgent(BaseAgent):
    """
    바이오마커 발굴 전략 설계, 검증 파이프라인 가이드, ROC 분석 및 통계적 평가를 수행하는 에이전트

    - 후보 바이오마커 식별 및 우선순위화
    - 발굴 전략 및 오믹스 파이프라인 설계
    - 내부/외부/분석적/임상적 검증 파이프라인
    - ROC 분석 및 통계적 평가 기준
    - 임상 적용 전략 및 규제 고려사항
    """

    agent_name: ClassVar[str] = "Biomarker_Agent"
    description: ClassVar[str] = "바이오마커 발굴 전략 설계, 검증 파이프라인 가이드, ROC 분석 및 통계적 평가를 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["omics", "biomarker", "discovery", "validation", "ROC"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = BiomarkerInput
    output_schema: ClassVar = BiomarkerOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """바이오마커 발굴 전략 설계"""
        query = input.query
        logger.info(f"Designing biomarker strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 바이오마커 발굴 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 바이오마커 기준 레퍼런스 로드
            criteria = _load_biomarker_criteria()
            reference_text = self._format_reference_data(criteria)

            prompt = BIOMARKER_DISCOVERY_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"바이오마커 기준 {len(criteria)}종 레퍼런스 참조, LLM 기반 바이오마커 전략 설계 중...",
                {"phase": "llm_generate", "criteria_count": len(criteria)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = BiomarkerOutput(
                biomarker_candidates=result_data.get("biomarker_candidates", []),
                discovery_strategy=result_data.get("discovery_strategy", {}),
                validation_pipeline=result_data.get("validation_pipeline", {}),
                statistical_evaluation=result_data.get("statistical_evaluation", {}),
                clinical_translation=result_data.get("clinical_translation", {}),
            )

            candidate_count = len(output_data.biomarker_candidates)
            high_priority = sum(
                1 for c in output_data.biomarker_candidates
                if c.get("priority") == "high"
            )

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"바이오마커 전략 설계 완료: 후보 {candidate_count}개 (high priority {high_priority}개)",
                {"phase": "complete", "candidate_count": candidate_count, "high_priority": high_priority},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"바이오마커 전략 설계 완료: 후보 {candidate_count}개 "
                f"(high priority {high_priority}개, "
                f"검증 파이프라인 {len(output_data.validation_pipeline)}단계)",
                    f"Biomarker strategy designed: {candidate_count} candidates "
                    f"({high_priority} high priority, "
                    f"{len(output_data.validation_pipeline)}-step validation pipeline)",
                ),
                next_suggested_agents=["Survival_Agent", "Protocol_Agent"],
                metadata={
                    "candidate_count": candidate_count,
                    "high_priority_count": high_priority,
                    "criteria_referenced": len(criteria),
                },
            )

        except Exception as e:
            logger.error(f"Biomarker strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"바이오마커 전략 설계 실패: {str(e)}",
                    f"Biomarker strategy design failed: {str(e)}",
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

    def _format_reference_data(self, criteria: list[dict]) -> str:
        """바이오마커 기준 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not criteria:
            return "(바이오마커 기준 레퍼런스 없음)"

        parts = []
        for c in criteria:
            discovery = ", ".join(c.get("discovery_methods", [])[:3])
            validation = ", ".join(c.get("validation_methods", [])[:3])
            metrics = ", ".join(c.get("statistical_metrics", [])[:3])
            examples = ", ".join(c.get("examples", [])[:3])
            parts.append(
                f"- **{c['biomarker_type']}** ({c['category']}): "
                f"발굴={discovery} | 검증={validation} | "
                f"지표={metrics} | "
                f"예시={examples} | "
                f"근거수준={c.get('evidence_level', 'N/A')[:80]}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for biomarker strategy response")
        return {
            "biomarker_candidates": [],
            "discovery_strategy": {
                "study_design": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "omics_approach": [],
                "sample_requirements": {},
                "analysis_pipeline": [],
                "feature_selection_method": "",
                "quality_control": [],
            },
            "validation_pipeline": {
                "internal_validation": {"method": "", "metrics": []},
                "external_validation": {"cohort_requirements": "", "multi_center_plan": ""},
                "analytical_validation": {"assay_development": "", "reproducibility": "", "stability": ""},
                "clinical_validation": {"study_design": "", "primary_endpoint": "", "sample_size_justification": ""},
            },
            "statistical_evaluation": {
                "primary_metrics": [],
                "roc_analysis": {"method": "", "optimal_cutoff": "", "confidence_interval": ""},
                "multiple_testing_correction": "",
                "overfitting_prevention": [],
                "subgroup_analysis": "",
                "software_tools": [],
            },
            "clinical_translation": {
                "regulatory_pathway": "",
                "companion_diagnostic": "",
                "clinical_utility": "",
                "implementation_barriers": [],
                "cost_effectiveness": "",
                "timeline": "",
            },
        }


# CLI 진입점
if __name__ == "__main__":
    BiomarkerAgent.cli_main()

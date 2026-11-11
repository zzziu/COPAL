"""DBTL Agent - DBTL(Design-Build-Test-Learn) 사이클 관리 및 자동화 전략 수립"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_DBTL_METHODS: list[dict] | None = None

def _load_dbtl_methods() -> list[dict]:
    """dbtl_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _DBTL_METHODS
    if _DBTL_METHODS is not None:
        return _DBTL_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "syn" / "dbtl_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _DBTL_METHODS = json.load(f)
        logger.info(f"Loaded {len(_DBTL_METHODS)} DBTL methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load DBTL methods: {e}")
        _DBTL_METHODS = []
    return _DBTL_METHODS


# === Input/Output Schemas ===

class DBTLInput(FlexibleModel):
    """DBTL Agent 입력 스키마"""

    query: str = Field(..., description="DBTL 사이클 관련 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    cycle_phase: str | None = Field(
        default=None, description="현재 DBTL 단계 (design, build, test, learn)"
    )
    iteration_count: str | None = Field(
        default=None, description="반복 사이클 수"
    )


class DBTLOutput(FlexibleModel):
    """DBTL Agent 출력 스키마"""

    design_phase: dict[str, Any] = Field(
        default_factory=dict, description="설계 단계 전략 (라이브러리 설계, CAD)"
    )
    build_phase: dict[str, Any] = Field(
        default_factory=dict, description="구축 단계 (DNA 어셈블리, 자동화)"
    )
    test_phase: dict[str, Any] = Field(
        default_factory=dict, description="테스트 단계 (고속 스크리닝, 분석)"
    )
    learn_phase: dict[str, Any] = Field(
        default_factory=dict, description="학습 단계 (데이터 분석, ML 모델)"
    )
    automation_strategy: dict[str, Any] = Field(
        default_factory=dict, description="실험 자동화 전략"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "처리량과 사이클 소요 시간은 보유 자동화 장비와 인력에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 실제 운영 데이터로 산출해야 합니다.",
            "Throughput and cycle time depend on the automation hardware and staffing available. This analysis does not estimate them; derive them from your own operating data."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

DBTL_ANALYSIS_PROMPT = """당신은 합성생물학 DBTL(Design-Build-Test-Learn) 사이클 전문가입니다.
실험 자동화, 고속 스크리닝, 머신러닝 기반 최적화, 바이오파운드리 운영에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 DBTL 방법론 레퍼런스 데이터를 참고하여
DBTL 사이클 관리 전략을 설계하고 자동화 방안을 추천하세요.

## 연구 질문
{query}

## 현재 DBTL 단계
{cycle_phase}

## 반복 사이클 수
{iteration_count}

## 이전 분석 결과
{previous_results}

## DBTL 방법론 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. Design 단계: 조합 라이브러리 설계, CAD 도구 활용, 설계 공간 탐색 전략을 제시하세요
2. Build 단계: DNA 어셈블리 방법, 자동화 플랫폼, 구축 효율화 전략을 추천하세요
3. Test 단계: 고속 스크리닝 방법, 분석 플랫폼, 데이터 수집 전략을 구체적으로 설계하세요
4. Learn 단계: 데이터 분석 방법, ML/AI 모델, 다음 사이클 설계 피드백 전략을 제시하세요
5. 전체 DBTL 사이클의 자동화 및 통합 전략을 포함하세요

## 중요
- 연구 목적에 맞는 DBTL 사이클 반복 횟수와 규모를 권장하세요
- 최신 바이오파운드리 도구(Opentrons, Hamilton, Tecan 등)를 우선 추천하세요
- 머신러닝 기반 실험 최적화(Bayesian optimization, active learning)를 포함하세요

JSON 형식으로 응답하세요:
{{
    "design_phase": {{
        "library_design": "조합 라이브러리 설계 전략",
        "cad_tools": ["추천 CAD/설계 도구"],
        "design_space": "설계 공간 크기 및 탐색 전략",
        "constraints": ["설계 제약 조건"],
        "overview": "Design 단계 종합 설명 (3문장 이상)"
    }},
    "build_phase": {{
        "assembly_method": "추천 DNA 어셈블리 방법",
        "automation_platform": "자동화 플랫폼 추천",
        "quality_control": ["구축 품질 관리 방법"],
        "overview": "Build 단계 종합 설명 (3문장 이상)"
    }},
    "test_phase": {{
        "screening_method": "추천 스크리닝 방법",
        "analytical_platform": "분석 플랫폼 추천",
        "data_collection": ["데이터 수집 항목"],
        "overview": "Test 단계 종합 설명 (3문장 이상)"
    }},
    "learn_phase": {{
        "data_analysis": "데이터 분석 전략",
        "ml_model": "추천 ML/AI 모델",
        "feature_engineering": ["주요 피처 목록"],
        "feedback_strategy": "다음 사이클 설계 피드백 전략",
        "overview": "Learn 단계 종합 설명 (3문장 이상)"
    }},
    "automation_strategy": {{
        "integration_platform": "통합 자동화 플랫폼",
        "workflow_management": "워크플로우 관리 도구",
        "data_infrastructure": "데이터 인프라 및 LIMS",
        "scale_recommendation": "추천 실험 규모"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class DBTLAgent(BaseAgent):
    """
    DBTL(Design-Build-Test-Learn) 사이클 관리 및 자동화 전략 수립 에이전트

    - Design: 조합 라이브러리 설계, CAD 도구 활용, 설계 공간 탐색
    - Build: DNA 어셈블리 자동화, 바이오파운드리 플랫폼 활용
    - Test: 고속 스크리닝, 마이크로플레이트/FACS/질량분석 기반 분석
    - Learn: 머신러닝 모델, Bayesian optimization, active learning
    - 전체 사이클 자동화 및 통합 전략
    """

    agent_name: ClassVar[str] = "DBTL_Agent"
    description: ClassVar[str] = "DBTL(Design-Build-Test-Learn) 사이클 관리 및 자동화 전략 수립"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["synthetic_biology", "DBTL", "automation", "high_throughput", "machine_learning"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = DBTLInput
    output_schema: ClassVar = DBTLOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """DBTL 사이클 전략 설계"""
        query = input.query
        logger.info(f"Designing DBTL cycle strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        cycle_phase = input.parameters.get("cycle_phase", "all")
        iteration_count = input.parameters.get("iteration_count", "not specified")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, DBTL 사이클 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # DBTL 방법론 레퍼런스 로드
            methods = _load_dbtl_methods()
            reference_text = self._format_reference_data(methods)

            prompt = DBTL_ANALYSIS_PROMPT.format(
                query=query,
                cycle_phase=cycle_phase,
                iteration_count=iteration_count,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"DBTL 방법론 {len(methods)}종 레퍼런스 참조, LLM 기반 사이클 전략 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = DBTLOutput(
                design_phase=result_data.get("design_phase", {}),
                build_phase=result_data.get("build_phase", {}),
                test_phase=result_data.get("test_phase", {}),
                learn_phase=result_data.get("learn_phase", {}),
                automation_strategy=result_data.get("automation_strategy", {}),
                recommendations=result_data.get("recommendations", []),
            )

            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"DBTL 사이클 전략 설계 완료: {cycle_phase} 단계, 추천 사항 {rec_count}건",
                {"phase": "complete", "cycle_phase": cycle_phase, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"DBTL 사이클 전략 설계 완료: {cycle_phase} 단계 "
                f"(Design-Build-Test-Learn 4단계 전략 포함, "
                f"추천 사항 {rec_count}건)",
                    f"DBTL cycle strategy designed: {cycle_phase} phase "
                    f"(including 4-phase Design-Build-Test-Learn strategy, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={
                    "cycle_phase": cycle_phase,
                    "iteration_count": iteration_count,
                    "recommendation_count": rec_count,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"DBTL cycle strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"DBTL 사이클 전략 설계 실패: {str(e)}",
                    f"DBTL cycle strategy design failed: {str(e)}",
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
        """DBTL 방법론 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(DBTL 방법론 레퍼런스 없음)"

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
        logger.warning("JSON parse failed for DBTL analysis response")
        return {
            "design_phase": {
                "library_design": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "cad_tools": [],
                "design_space": "",
                "constraints": [],
                "overview": "",
            },
            "build_phase": {
                "assembly_method": "",
                "automation_platform": "",
                "quality_control": [],
                "overview": "",
            },
            "test_phase": {
                "screening_method": "",
                "analytical_platform": "",
                "data_collection": [],
                "overview": "",
            },
            "learn_phase": {
                "data_analysis": "",
                "ml_model": "",
                "feature_engineering": [],
                "feedback_strategy": "",
                "overview": "",
            },
            "automation_strategy": {
                "integration_platform": "",
                "workflow_management": "",
                "data_infrastructure": "",
                "scale_recommendation": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    DBTLAgent.cli_main()

"""Integration Agent - 멀티오믹스 데이터 통합 전략 설계, 상관관계 분석 가이드, 통합 시각화 추천"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_INTEGRATION_METHODS: list[dict] | None = None


def _load_integration_methods() -> list[dict]:
    """integration_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _INTEGRATION_METHODS
    if _INTEGRATION_METHODS is not None:
        return _INTEGRATION_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "omi" / "integration_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _INTEGRATION_METHODS = json.load(f)
        logger.info(f"Loaded {len(_INTEGRATION_METHODS)} integration methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load integration methods: {e}")
        _INTEGRATION_METHODS = []
    return _INTEGRATION_METHODS


# === Input/Output Schemas ===

class IntegrationInput(FlexibleModel):
    """Integration Agent 입력 스키마"""

    query: str = Field(..., description="멀티오믹스 통합 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class IntegrationOutput(FlexibleModel):
    """Integration Agent 출력 스키마"""

    integration_strategy: dict[str, Any] = Field(
        default_factory=dict, description="전체 멀티오믹스 통합 전략 및 목표"
    )
    data_preprocessing: dict[str, Any] = Field(
        default_factory=dict, description="각 오믹스 데이터 전처리 및 정규화 방법"
    )
    statistical_methods: dict[str, Any] = Field(
        default_factory=dict, description="통합 통계 분석 방법 및 파이프라인"
    )
    network_analysis: dict[str, Any] = Field(
        default_factory=dict, description="네트워크 기반 통합 분석 및 모듈 탐색"
    )
    visualization_plan: dict[str, Any] = Field(
        default_factory=dict, description="통합 시각화 전략 및 도구"
    )


# === Prompts ===

INTEGRATION_STRATEGY_PROMPT = """당신은 멀티오믹스 데이터 통합 분석 전문가입니다.
유전체, 전사체, 프로테오믹스, 대사체 등 다중 오믹스 데이터의 통합 분석, 상관관계 분석,
네트워크 기반 분석, 통합 시각화에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 멀티오믹스 통합 방법 레퍼런스 데이터를 참고하여
최적의 멀티오믹스 통합 분석 전략을 설계하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 멀티오믹스 통합 방법 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 사용 가능한 오믹스 데이터 유형을 파악하고 통합 전략을 수립하세요
2. 각 오믹스 데이터의 전처리 및 정규화 방법을 구체적으로 제안하세요
3. 적합한 통합 통계 방법(MOFA+, DIABLO, iCluster+ 등)을 선택하고 근거를 설명하세요
4. 네트워크 기반 분석(SNF, WGCNA 등)의 적용 가능성을 평가하세요
5. 결과 해석을 위한 시각화 전략과 도구를 추천하세요

## 중요
- 연구 목적(탐색적/분류/바이오마커 발굴 등)에 맞는 방법을 선택하세요
- 시료 수, 피쳐 수, 데이터 유형에 따른 방법 적합성을 고려하세요
- 배치 효과, 결측 데이터 처리 전략을 포함하세요
- 구체적인 R/Python 패키지와 파이프라인을 명시하세요

JSON 형식으로 응답하세요:
{{
    "integration_strategy": {{
        "study_objective": "연구 목표 (1-2문장)",
        "available_omics": ["사용 가능한 오믹스 데이터 유형"],
        "recommended_approach": "추천 통합 접근법",
        "rationale": "추천 이유 (3문장 이상)",
        "integration_level": "통합 수준 (early/intermediate/late fusion)",
        "expected_outcome": "기대 결과",
        "challenges": ["예상 도전 과제"]
    }},
    "data_preprocessing": {{
        "per_omics_steps": [
            {{
                "omics_type": "오믹스 유형",
                "normalization": "정규화 방법",
                "filtering": "필터링 기준",
                "transformation": "변환 방법 (log2 등)",
                "batch_correction": "배치 효과 보정 (필요 시)"
            }}
        ],
        "missing_data_strategy": "결측 데이터 처리 전략",
        "outlier_detection": "이상치 탐지 방법",
        "feature_selection": "피쳐 선택/필터링 전략",
        "sample_matching": "시료 매칭 방법"
    }},
    "statistical_methods": {{
        "primary_method": {{
            "name": "주요 통합 방법",
            "description": "방법 설명",
            "software": "소프트웨어/패키지",
            "parameters": "주요 파라미터",
            "validation": "검증 방법 (교차 검증 등)"
        }},
        "secondary_methods": [
            {{
                "name": "보조 분석 방법",
                "purpose": "분석 목적",
                "software": "소프트웨어"
            }}
        ],
        "enrichment_analysis": "경로/기능 농축 분석 방법",
        "multiple_testing": "다중 검정 보정 방법"
    }},
    "network_analysis": {{
        "network_type": "네트워크 유형 (PPI/co-expression/multi-layer)",
        "construction_method": "네트워크 구축 방법",
        "module_detection": "모듈/커뮤니티 탐색 알고리즘",
        "hub_identification": "허브 노드 식별 방법",
        "cross_omics_edges": "오믹스 간 연결 방법",
        "tools": ["네트워크 분석 도구"]
    }},
    "visualization_plan": {{
        "overview_plots": ["전체 데이터 개관 시각화"],
        "integration_plots": ["통합 결과 시각화"],
        "network_visualization": "네트워크 시각화 도구/방법",
        "interactive_tools": ["인터랙티브 시각화 도구"],
        "publication_figures": ["출판용 그림 유형"],
        "recommended_tools": ["시각화 도구/패키지"]
    }}
}}
"""


@ToolRegistry.register
class IntegrationAgent(BaseAgent):
    """
    멀티오믹스 데이터 통합 전략 설계, 상관관계 분석 가이드, 통합 시각화 추천을 수행하는 에이전트

    - 멀티오믹스 통합 전략 수립 (MOFA+, DIABLO, iCluster+ 등)
    - 데이터 전처리 및 정규화 방법
    - 네트워크 기반 통합 분석 (SNF, WGCNA)
    - 경로 수준 통합 분석
    - 통합 시각화 전략 및 도구 추천
    """

    agent_name: ClassVar[str] = "Integration_Agent"
    description: ClassVar[str] = "멀티오믹스 데이터 통합 전략 설계, 상관관계 분석 가이드, 통합 시각화 추천을 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["multi_omics", "data_integration", "network_analysis", "visualization"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = IntegrationInput
    output_schema: ClassVar = IntegrationOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """멀티오믹스 통합 전략 설계"""
        query = input.query
        logger.info(f"Designing multi-omics integration strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 멀티오믹스 통합 전략 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 통합 방법 레퍼런스 로드
            methods = _load_integration_methods()
            reference_text = self._format_reference_data(methods)

            prompt = INTEGRATION_STRATEGY_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"통합 방법 {len(methods)}종 레퍼런스 참조, LLM 기반 통합 전략 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = IntegrationOutput(
                integration_strategy=result_data.get("integration_strategy", {}),
                data_preprocessing=result_data.get("data_preprocessing", {}),
                statistical_methods=result_data.get("statistical_methods", {}),
                network_analysis=result_data.get("network_analysis", {}),
                visualization_plan=result_data.get("visualization_plan", {}),
            )

            approach = output_data.integration_strategy.get("recommended_approach", "unknown")
            omics_count = len(output_data.integration_strategy.get("available_omics", []))

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"멀티오믹스 통합 전략 설계 완료: {approach}, {omics_count}종 오믹스 통합",
                {"phase": "complete", "approach": approach, "omics_count": omics_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"멀티오믹스 통합 전략 설계 완료: {approach} "
                f"({omics_count}종 오믹스 통합, "
                f"통합 수준: {output_data.integration_strategy.get('integration_level', 'N/A')})",
                    f"Multi-omics integration strategy designed: {approach} "
                    f"({omics_count} omics layers integrated, "
                    f"integration level: {output_data.integration_strategy.get('integration_level', 'N/A')})",
                ),
                next_suggested_agents=["Biomarker_Agent", "Inference_Agent"],
                metadata={
                    "approach": approach,
                    "omics_count": omics_count,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Multi-omics integration strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"멀티오믹스 통합 전략 설계 실패: {str(e)}",
                    f"Multi-omics integration strategy design failed: {str(e)}",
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
        """통합 방법 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(멀티오믹스 통합 방법 레퍼런스 없음)"

        parts = []
        for m in methods:
            input_types = ", ".join(m.get("input_data_types", [])[:4])
            tools = ", ".join(m.get("tools", [])[:3])
            advantages = ", ".join(m.get("advantages", [])[:3])
            best_for = ", ".join(m.get("best_for", [])[:3])
            parts.append(
                f"- **{m['method_name']}** ({m['category']}): "
                f"{m.get('description', '')[:80]}... | "
                f"입력={input_types} | "
                f"도구={tools} | "
                f"장점={advantages} | "
                f"확장성={m.get('scalability', 'N/A')} | "
                f"적합={best_for}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for integration strategy response")
        return {
            "integration_strategy": {
                "study_objective": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "available_omics": [],
                "recommended_approach": "",
                "rationale": "",
                "integration_level": "",
                "expected_outcome": "",
                "challenges": [],
            },
            "data_preprocessing": {
                "per_omics_steps": [],
                "missing_data_strategy": "",
                "outlier_detection": "",
                "feature_selection": "",
                "sample_matching": "",
            },
            "statistical_methods": {
                "primary_method": {
                    "name": "",
                    "description": "",
                    "software": "",
                    "parameters": "",
                    "validation": "",
                },
                "secondary_methods": [],
                "enrichment_analysis": "",
                "multiple_testing": "",
            },
            "network_analysis": {
                "network_type": "",
                "construction_method": "",
                "module_detection": "",
                "hub_identification": "",
                "cross_omics_edges": "",
                "tools": [],
            },
            "visualization_plan": {
                "overview_plots": [],
                "integration_plots": [],
                "network_visualization": "",
                "interactive_tools": [],
                "publication_figures": [],
                "recommended_tools": [],
            },
        }


# CLI 진입점
if __name__ == "__main__":
    IntegrationAgent.cli_main()

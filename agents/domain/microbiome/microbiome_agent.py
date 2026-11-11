"""Microbiome Agent - 마이크로바이옴 분석 전략 설계 및 군집 분석 방법론 추천"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_MICROBIOME_METHODS: list[dict] | None = None

def _load_microbiome_methods() -> list[dict]:
    """microbiome_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _MICROBIOME_METHODS
    if _MICROBIOME_METHODS is not None:
        return _MICROBIOME_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "mic" / "microbiome_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _MICROBIOME_METHODS = json.load(f)
        logger.info(f"Loaded {len(_MICROBIOME_METHODS)} microbiome methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load microbiome methods: {e}")
        _MICROBIOME_METHODS = []
    return _MICROBIOME_METHODS


# === Input/Output Schemas ===

class MicrobiomeInput(FlexibleModel):
    """Microbiome Agent 입력 스키마"""

    query: str = Field(..., description="마이크로바이옴 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    target_environment: str | None = Field(
        default=None, description="분석 대상 환경 (gut, skin, oral, soil 등)"
    )
    analysis_type: str | None = Field(
        default=None, description="분석 유형 (diversity, composition, function 등)"
    )


class MicrobiomeOutput(FlexibleModel):
    """Microbiome Agent 출력 스키마"""

    community_profile: dict[str, Any] = Field(
        default_factory=dict, description="군집 프로파일 개요, 대상 환경, 주요 특성"
    )
    diversity_analysis: dict[str, Any] = Field(
        default_factory=dict, description="알파/베타 다양성 분석 전략 및 추천 지표"
    )
    taxonomic_composition: dict[str, Any] = Field(
        default_factory=dict, description="분류학적 조성 분석 방법론 및 파이프라인"
    )
    functional_prediction: dict[str, Any] = Field(
        default_factory=dict, description="기능 예측 및 대사 경로 분석 전략"
    )
    experimental_design: dict[str, Any] = Field(
        default_factory=dict, description="실험 설계, 시료 수집, 시퀀싱 전략"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )


# === Prompts ===

MICROBIOME_ANALYSIS_PROMPT = """당신은 마이크로바이옴 분석 전문가입니다.
16S rRNA 앰플리콘 시퀀싱, 전장 메타게놈 시퀀싱, 군집 생태학, 생물정보학 분석에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 마이크로바이옴 분석 방법론 레퍼런스 데이터를 참고하여
마이크로바이옴 군집 분석 전략을 설계하고 최적의 방법론을 추천하세요.

## 연구 질문
{query}

## 대상 환경
{target_environment}

## 분석 유형
{analysis_type}

## 이전 분석 결과
{previous_results}

## 마이크로바이옴 분석 방법론 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 질문에 적합한 시퀀싱 전략(16S vs shotgun vs ITS)을 추천하세요
2. 알파/베타 다양성 분석 지표와 통계 검정 방법을 구체적으로 제시하세요
3. 분류학적 조성 분석 파이프라인과 도구를 추천하세요
4. 기능 예측 및 대사 경로 분석 전략을 포함하세요
5. 시료 수집, DNA 추출, 라이브러리 준비 등 실험 설계 가이드를 제공하세요

## 중요
- 연구 목적에 맞는 시퀀싱 깊이와 시료 수를 권장하세요
- 최신 분석 도구(QIIME2, MetaPhlAn4, HUMAnN3 등)를 우선 추천하세요
- 조성적 데이터(compositional data) 분석의 통계적 주의사항을 포함하세요

JSON 형식으로 응답하세요:
{{
    "community_profile": {{
        "target_environment": "분석 대상 환경",
        "expected_dominant_phyla": ["예상 우점 문(phylum) 목록"],
        "ecological_characteristics": "환경의 생태학적 특성 설명",
        "key_factors": ["군집 구조에 영향을 미치는 주요 요인"],
        "overview": "마이크로바이옴 분석 전략 종합 설명 (3문장 이상)"
    }},
    "diversity_analysis": {{
        "alpha_diversity": {{
            "recommended_indices": ["추천 알파 다양성 지표"],
            "statistical_tests": ["통계 검정 방법"],
            "rarefaction_strategy": "레어팩션 전략"
        }},
        "beta_diversity": {{
            "recommended_distances": ["추천 거리 지표"],
            "ordination_methods": ["시각화 방법 (PCoA, NMDS 등)"],
            "statistical_tests": ["PERMANOVA, ANOSIM 등"]
        }},
        "sample_size_recommendation": "권장 시료 수 및 근거"
    }},
    "taxonomic_composition": {{
        "sequencing_strategy": "추천 시퀀싱 방법 및 근거",
        "analysis_pipeline": "추천 분석 파이프라인",
        "classification_tools": ["분류학적 할당 도구"],
        "visualization": ["시각화 방법 (bar plot, heatmap 등)"],
        "resolution_level": "기대 분류 해상도 (종/속/과 수준)"
    }},
    "functional_prediction": {{
        "prediction_method": "기능 예측 방법",
        "pathway_databases": ["참조 대사 경로 데이터베이스"],
        "tools": ["기능 분석 도구"],
        "limitations": ["기능 예측의 한계점"],
        "validation_strategy": "기능 예측 검증 전략"
    }},
    "experimental_design": {{
        "sample_collection": "시료 수집 가이드",
        "dna_extraction": "DNA 추출 방법 추천",
        "library_preparation": "라이브러리 준비 프로토콜",
        "sequencing_depth": "권장 시퀀싱 깊이",
        "controls": ["필요한 대조군 (음성/양성/mock community)"],
        "batch_effect_mitigation": "배치 효과 완화 전략"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class MicrobiomeAgent(BaseAgent):
    """
    마이크로바이옴 분석 전략 설계 및 군집 분석 방법론 추천 에이전트

    - 시퀀싱 전략 설계 (16S rRNA vs shotgun vs ITS)
    - 알파/베타 다양성 분석 지표 및 통계 검정 추천
    - 분류학적 조성 분석 파이프라인 구성
    - 기능 예측 및 대사 경로 분석 전략
    - 실험 설계 가이드 (시료 수집, DNA 추출, 시퀀싱 깊이)
    """

    agent_name: ClassVar[str] = "Microbiome_Agent"
    description: ClassVar[str] = "마이크로바이옴 분석 전략 설계 및 군집 분석 방법론 추천"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["microbiome", "metagenomics", "16S_rRNA", "shotgun", "diversity"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = MicrobiomeInput
    output_schema: ClassVar = MicrobiomeOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """마이크로바이옴 분석 전략 설계"""
        query = input.query
        logger.info(f"Designing microbiome analysis strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        target_environment = input.parameters.get("target_environment", "not specified")
        analysis_type = input.parameters.get("analysis_type", "comprehensive")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 마이크로바이옴 분석 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 마이크로바이옴 방법론 레퍼런스 로드
            methods = _load_microbiome_methods()
            reference_text = self._format_reference_data(methods)

            prompt = MICROBIOME_ANALYSIS_PROMPT.format(
                query=query,
                target_environment=target_environment,
                analysis_type=analysis_type,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"마이크로바이옴 방법론 {len(methods)}종 레퍼런스 참조, LLM 기반 분석 전략 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = MicrobiomeOutput(
                community_profile=result_data.get("community_profile", {}),
                diversity_analysis=result_data.get("diversity_analysis", {}),
                taxonomic_composition=result_data.get("taxonomic_composition", {}),
                functional_prediction=result_data.get("functional_prediction", {}),
                experimental_design=result_data.get("experimental_design", {}),
                recommendations=result_data.get("recommendations", []),
            )

            env = output_data.community_profile.get("target_environment", target_environment)
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"마이크로바이옴 분석 전략 설계 완료: {env} 환경, 추천 사항 {rec_count}건",
                {"phase": "complete", "environment": env, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"마이크로바이옴 분석 전략 설계 완료: {env} 환경 "
                f"(다양성 분석, 분류학적 조성, 기능 예측 포함, "
                f"추천 사항 {rec_count}건)",
                    f"Microbiome analysis strategy designed: {env} environment "
                    f"(including diversity analysis, taxonomic composition, functional prediction, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["Taxonomy_Agent", "Metabolome_Agent"],
                metadata={
                    "target_environment": env,
                    "analysis_type": analysis_type,
                    "recommendation_count": rec_count,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Microbiome analysis strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"마이크로바이옴 분석 전략 설계 실패: {str(e)}",
                    f"Microbiome analysis strategy design failed: {str(e)}",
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
        """마이크로바이옴 방법론 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(마이크로바이옴 방법론 레퍼런스 없음)"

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
        logger.warning("JSON parse failed for microbiome analysis response")
        return {
            "community_profile": {
                "target_environment": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "expected_dominant_phyla": [],
                "ecological_characteristics": "",
                "key_factors": [],
                "overview": "",
            },
            "diversity_analysis": {
                "alpha_diversity": {
                    "recommended_indices": [],
                    "statistical_tests": [],
                    "rarefaction_strategy": "",
                },
                "beta_diversity": {
                    "recommended_distances": [],
                    "ordination_methods": [],
                    "statistical_tests": [],
                },
                "sample_size_recommendation": "",
            },
            "taxonomic_composition": {
                "sequencing_strategy": "",
                "analysis_pipeline": "",
                "classification_tools": [],
                "visualization": [],
                "resolution_level": "",
            },
            "functional_prediction": {
                "prediction_method": "",
                "pathway_databases": [],
                "tools": [],
                "limitations": [],
                "validation_strategy": "",
            },
            "experimental_design": {
                "sample_collection": "",
                "dna_extraction": "",
                "library_preparation": "",
                "sequencing_depth": "",
                "controls": [],
                "batch_effect_mitigation": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    MicrobiomeAgent.cli_main()

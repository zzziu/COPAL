"""Metabolic Engineering Agent - 대사공학 기반 세포공장 설계 및 대사 경로 최적화"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_METABOLIC_ENGINEERING: list[dict] | None = None

def _load_metabolic_engineering() -> list[dict]:
    """metabolic_engineering.json 로드 (한 번만 읽고 캐싱)"""
    global _METABOLIC_ENGINEERING
    if _METABOLIC_ENGINEERING is not None:
        return _METABOLIC_ENGINEERING

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "syn" / "metabolic_engineering.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _METABOLIC_ENGINEERING = json.load(f)
        logger.info(f"Loaded {len(_METABOLIC_ENGINEERING)} metabolic engineering methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load metabolic engineering methods: {e}")
        _METABOLIC_ENGINEERING = []
    return _METABOLIC_ENGINEERING


# === Input/Output Schemas ===

class MetabolicEngInput(FlexibleModel):
    """Metabolic Engineering Agent 입력 스키마"""

    query: str = Field(..., description="대사공학 설계 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    target_product: str | None = Field(
        default=None, description="목표 생산물"
    )
    host_organism: str | None = Field(
        default=None, description="숙주 유기체"
    )


class MetabolicEngOutput(FlexibleModel):
    """Metabolic Engineering Agent 출력 스키마"""

    pathway_design: dict[str, Any] = Field(
        default_factory=dict, description="대사 경로 설계 (이종 유전자, 경로 재구성)"
    )
    flux_analysis: dict[str, Any] = Field(
        default_factory=dict, description="유속 균형 분석 전략 (FBA, FVA)"
    )
    host_engineering: dict[str, Any] = Field(
        default_factory=dict, description="숙주 균주 엔지니어링 전략"
    )
    optimization_strategy: dict[str, Any] = Field(
        default_factory=dict, description="생산 최적화 (발효 조건, 배양 전략)"
    )
    scale_up_considerations: dict[str, Any] = Field(
        default_factory=dict, description="스케일업 고려사항"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )


# === Prompts ===

METABOLIC_ENG_PROMPT = """당신은 대사공학(Metabolic Engineering) 전문가입니다.
대사 경로 설계, 유속 균형 분석(FBA), 숙주 균주 엔지니어링, 세포공장 최적화에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 대사공학 방법론 레퍼런스 데이터를 참고하여
세포공장 설계 및 대사 경로 최적화 전략을 제안하세요.

## 연구 질문
{query}

## 목표 생산물
{target_product}

## 숙주 유기체
{host_organism}

## 이전 분석 결과
{previous_results}

## 대사공학 방법론 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 목표 생산물 합성을 위한 대사 경로를 설계하고 이종 유전자 도입 전략을 제시하세요
2. 유속 균형 분석(FBA/FVA) 기반 최적 경로 및 대사 플럭스 분배 전략을 포함하세요
3. 숙주 균주의 유전체 엔지니어링 전략(녹아웃, 과발현, 동적 조절)을 구체적으로 제시하세요
4. 발효 조건 최적화 및 배양 전략을 포함하세요
5. 실험실 규모에서 산업 스케일업까지의 고려사항을 제시하세요

## 중요
- 최신 대사공학 도구(COBRA, OptKnock, MOMA 등)를 우선 추천하세요
- 동적 대사 조절(dynamic regulation) 전략을 가능한 경우 포함하세요
- 경쟁 경로 차단 및 부산물 최소화 전략을 반드시 포함하세요

JSON 형식으로 응답하세요:
{{
    "pathway_design": {{
        "target_product": "목표 생산물",
        "biosynthetic_pathway": "합성 경로 설명",
        "heterologous_genes": ["도입할 이종 유전자 목록"],
        "pathway_reconstruction": "경로 재구성 전략",
        "competing_pathways": ["차단할 경쟁 경로"],
        "precursor_supply": "전구체 공급 전략",
        "overview": "대사 경로 설계 종합 설명 (3문장 이상)"
    }},
    "flux_analysis": {{
        "fba_strategy": "FBA 기반 분석 전략",
        "fva_application": "FVA 적용 방안",
        "optknock_targets": ["OptKnock/OptForce 예측 녹아웃 대상"],
        "flux_optimization": "대사 플럭스 최적화 전략",
        "computational_tools": ["활용할 계산 도구"],
        "stoichiometric_model": "화학양론 모델 구축 전략"
    }},
    "host_engineering": {{
        "host_organism": "선택된 숙주 유기체",
        "knockout_targets": ["유전자 녹아웃 대상"],
        "overexpression_targets": ["과발현 대상 유전자"],
        "dynamic_regulation": "동적 조절 전략 (바이오센서, QS 등)",
        "tolerance_engineering": "생산물 내성 엔지니어링",
        "genome_editing_tools": ["활용할 유전체 편집 도구"]
    }},
    "optimization_strategy": {{
        "fermentation_conditions": "발효 조건 최적화 (온도, pH, DO 등)",
        "media_optimization": "배지 조성 최적화",
        "fed_batch_strategy": "유가 배양 전략",
        "process_monitoring": "실시간 모니터링 지표",
        "yield_improvement": "수율 향상 전략"
    }},
    "scale_up_considerations": {{
        "lab_to_pilot": "실험실→파일럿 전환 주의사항",
        "mixing_mass_transfer": "혼합 및 물질전달 이슈",
        "downstream_processing": "다운스트림 공정 전략",
        "economic_analysis": "경제성 분석 요약",
        "regulatory_considerations": "규제 고려사항"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class MetabolicEngAgent(BaseAgent):
    """
    대사공학 기반 세포공장 설계 및 대사 경로 최적화 에이전트

    - 목표 생산물 합성을 위한 대사 경로 설계 및 이종 유전자 도입 전략
    - 유속 균형 분석(FBA/FVA) 기반 최적 경로 탐색
    - 숙주 균주 엔지니어링 전략 (녹아웃, 과발현, 동적 조절)
    - 발효 조건 최적화 및 배양 전략
    - 실험실-파일럿-산업 스케일업 고려사항
    """

    agent_name: ClassVar[str] = "Metabolic_Eng_Agent"
    description: ClassVar[str] = "대사공학 기반 세포공장 설계 및 대사 경로 최적화"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["synthetic_biology", "metabolic_engineering", "flux_balance", "cell_factory", "pathway_design"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = MetabolicEngInput
    output_schema: ClassVar = MetabolicEngOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """대사공학 기반 세포공장 설계"""
        query = input.query
        logger.info(f"Designing metabolic engineering strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        target_product = input.parameters.get("target_product", "not specified")
        host_organism = input.parameters.get("host_organism", "not specified")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 대사공학 설계 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 대사공학 방법론 레퍼런스 로드
            methods = _load_metabolic_engineering()
            reference_text = self._format_reference_data(methods)

            prompt = METABOLIC_ENG_PROMPT.format(
                query=query,
                target_product=target_product,
                host_organism=host_organism,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"대사공학 방법론 {len(methods)}종 레퍼런스 참조, LLM 기반 세포공장 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = MetabolicEngOutput(
                pathway_design=result_data.get("pathway_design", {}),
                flux_analysis=result_data.get("flux_analysis", {}),
                host_engineering=result_data.get("host_engineering", {}),
                optimization_strategy=result_data.get("optimization_strategy", {}),
                scale_up_considerations=result_data.get("scale_up_considerations", {}),
                recommendations=result_data.get("recommendations", []),
            )

            product = output_data.pathway_design.get("target_product", target_product)
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"대사공학 설계 완료: {product} 생산 전략, 추천 사항 {rec_count}건",
                {"phase": "complete", "target_product": product, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"대사공학 세포공장 설계 완료: {product} 생산 "
                f"(경로 설계, 유속 분석, 숙주 엔지니어링, 최적화 전략 포함, "
                f"추천 사항 {rec_count}건)",
                    f"Metabolic engineering cell factory designed: {product} production "
                    f"(including pathway design, flux analysis, host engineering, optimization strategy, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["DBTL_Agent", "Protocol_Agent"],
                metadata={
                    "target_product": product,
                    "host_organism": host_organism,
                    "recommendation_count": rec_count,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Metabolic engineering strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"대사공학 세포공장 설계 실패: {str(e)}",
                    f"Metabolic engineering cell factory design failed: {str(e)}",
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
        """대사공학 방법론 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(대사공학 방법론 레퍼런스 없음)"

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
        logger.warning("JSON parse failed for metabolic engineering response")
        return {
            "pathway_design": {
                "target_product": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "biosynthetic_pathway": "",
                "heterologous_genes": [],
                "pathway_reconstruction": "",
                "competing_pathways": [],
                "precursor_supply": "",
                "overview": "",
            },
            "flux_analysis": {
                "fba_strategy": "",
                "fva_application": "",
                "optknock_targets": [],
                "flux_optimization": "",
                "computational_tools": [],
                "stoichiometric_model": "",
            },
            "host_engineering": {
                "host_organism": "",
                "knockout_targets": [],
                "overexpression_targets": [],
                "dynamic_regulation": "",
                "tolerance_engineering": "",
                "genome_editing_tools": [],
            },
            "optimization_strategy": {
                "fermentation_conditions": "",
                "media_optimization": "",
                "fed_batch_strategy": "",
                "process_monitoring": "",
                "yield_improvement": "",
            },
            "scale_up_considerations": {
                "lab_to_pilot": "",
                "mixing_mass_transfer": "",
                "downstream_processing": "",
                "economic_analysis": "",
                "regulatory_considerations": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    MetabolicEngAgent.cli_main()

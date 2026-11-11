"""Metabolome Agent - 미생물 대사체 분석 전략 설계 및 대사 경로 해석"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_METABOLOME_METHODS: list[dict] | None = None

def _load_metabolome_methods() -> list[dict]:
    """metabolome_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _METABOLOME_METHODS
    if _METABOLOME_METHODS is not None:
        return _METABOLOME_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "mic" / "metabolome_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _METABOLOME_METHODS = json.load(f)
        logger.info(f"Loaded {len(_METABOLOME_METHODS)} metabolome methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load metabolome methods: {e}")
        _METABOLOME_METHODS = []
    return _METABOLOME_METHODS


# === Input/Output Schemas ===

class MetabolomeInput(FlexibleModel):
    """Metabolome Agent 입력 스키마"""

    query: str = Field(..., description="대사체 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    sample_type: str | None = Field(
        default=None, description="시료 유형 (fecal, serum, culture_supernatant 등)"
    )
    analysis_platform: str | None = Field(
        default=None, description="분석 플랫폼 (LC-MS, GC-MS, NMR)"
    )


class MetabolomeOutput(FlexibleModel):
    """Metabolome Agent 출력 스키마"""

    metabolite_profile: dict[str, Any] = Field(
        default_factory=dict, description="대사체 프로파일"
    )
    pathway_analysis: dict[str, Any] = Field(
        default_factory=dict, description="대사 경로 분석 전략"
    )
    platform_recommendation: dict[str, Any] = Field(
        default_factory=dict, description="분석 플랫폼 추천"
    )
    data_analysis_strategy: dict[str, Any] = Field(
        default_factory=dict, description="데이터 분석 파이프라인"
    )
    experimental_design: dict[str, Any] = Field(
        default_factory=dict, description="실험 설계"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="분석 추천 사항"
    )


# === Prompts ===

METABOLOME_ANALYSIS_PROMPT = """당신은 미생물 대사체학(metabolomics) 전문가입니다.
질량분석법(LC-MS/MS, GC-MS), NMR 분광법, 대사 경로 분석, 미생물-숙주 대사 상호작용에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 대사체 분석 방법론 레퍼런스를 참고하여
미생물 대사체 프로파일링 및 대사 경로 분석 전략을 설계하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 대사체 분석 방법론 레퍼런스
{reference_data}

## 분석 가이드라인
1. 연구 목적에 적합한 분석 플랫폼(LC-MS, GC-MS, NMR)을 권장하세요
2. 표적/비표적 대사체 분석 전략을 제안하세요
3. 시료 전처리 및 추출 프로토콜을 설계하세요
4. 데이터 처리 및 통계 분석 파이프라인을 제시하세요
5. 대사 경로 분석 및 생물학적 해석 전략을 포함하세요

## 중요
- SCFA, 담즙산, 트립토판 대사체 등 주요 미생물 대사체를 고려하세요
- MetaboAnalyst, XCMS, GNPS 등 구체적인 도구를 명시하세요
- 정량 분석 시 내부 표준물질 및 검증 전략을 포함하세요

JSON 형식으로 응답하세요:
{{
    "metabolite_profile": {{
        "target_metabolites": "분석 대상 대사체 그룹",
        "analysis_approach": "표적/비표적 분석 접근법",
        "key_metabolite_classes": ["주요 대사체 분류"],
        "expected_findings": "예상 주요 발견",
        "overview": "대사체 프로파일링 종합 설명 (3문장 이상)"
    }},
    "pathway_analysis": {{
        "target_pathways": ["분석 대상 대사 경로"],
        "pathway_database": "경로 데이터베이스 (KEGG, MetaCyc 등)",
        "enrichment_analysis": "경로 농축 분석 방법",
        "network_analysis": "대사 네트워크 분석 전략",
        "host_microbiome_metabolic_crosstalk": "숙주-미생물 대사 크로스톡 분석"
    }},
    "platform_recommendation": {{
        "primary_platform": "주요 분석 플랫폼",
        "chromatography": "크로마토그래피 조건",
        "detection_method": "검출 방법",
        "ionization_mode": "이온화 모드 (positive/negative)",
        "mass_range": "질량 범위",
        "internal_standards": ["내부 표준물질"]
    }},
    "data_analysis_strategy": {{
        "preprocessing": "데이터 전처리 (peak picking, alignment 등)",
        "normalization": "정규화 방법",
        "statistical_analysis": "통계 분석 (PCA, PLS-DA, t-test 등)",
        "metabolite_identification": "대사체 동정 전략",
        "software_tools": ["사용할 소프트웨어 도구"]
    }},
    "experimental_design": {{
        "sample_preparation": "시료 전처리 프로토콜",
        "extraction_method": "대사체 추출 방법",
        "sample_size": "권장 시료 크기",
        "quality_control": "QC 전략 (pooled QC, blanks 등)",
        "batch_correction": "배치 보정 방법"
    }},
    "recommendations": ["추천 사항 목록"]
}}
"""


@ToolRegistry.register
class MetabolomeAgent(BaseAgent):
    """
    미생물 대사체 분석 전략 설계 에이전트

    - 분석 플랫폼 권장 (LC-MS, GC-MS, NMR)
    - 표적/비표적 대사체 분석 전략
    - 시료 전처리 및 추출 프로토콜
    - 대사 경로 분석 설계
    - 데이터 처리 파이프라인 설계
    """

    agent_name: ClassVar[str] = "Metabolome_Agent"
    description: ClassVar[str] = "미생물 대사체 분석 전략 설계 및 대사 경로 해석"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["metabolomics", "metabolite", "mass_spectrometry", "NMR", "pathway_analysis"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = MetabolomeInput
    output_schema: ClassVar = MetabolomeOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """미생물 대사체 분석 전략 설계"""
        query = input.query
        logger.info(f"Designing metabolome analysis for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 대사체 분석 전략 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            methods = _load_metabolome_methods()
            reference_text = self._format_reference_data(methods)

            prompt = METABOLOME_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            await self.emit_progress(
                f"대사체 분석 방법 {len(methods)}종 레퍼런스 참조, LLM 기반 분석 전략 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = MetabolomeOutput(
                metabolite_profile=result_data.get("metabolite_profile", {}),
                pathway_analysis=result_data.get("pathway_analysis", {}),
                platform_recommendation=result_data.get("platform_recommendation", {}),
                data_analysis_strategy=result_data.get("data_analysis_strategy", {}),
                experimental_design=result_data.get("experimental_design", {}),
                recommendations=result_data.get("recommendations", []),
            )

            target = output_data.metabolite_profile.get("target_metabolites", "unknown")
            platform = output_data.platform_recommendation.get("primary_platform", "N/A")

            await self.emit_progress(
                f"대사체 분석 전략 설계 완료: {target}, 플랫폼={platform}",
                {"phase": "complete", "target": target, "platform": platform},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"대사체 분석 전략 설계 완료: {target}, "
                f"플랫폼={platform}, 추천 {len(output_data.recommendations)}건",
                    f"Metabolome analysis strategy designed: {target}, "
                    f"platform={platform}, {len(output_data.recommendations)} recommendations",
                ),
                next_suggested_agents=["Host_Interaction_Agent", "Recommendation_Agent"],
                metadata={
                    "target_metabolites": target,
                    "platform": platform,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Metabolome analysis design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"대사체 분석 전략 설계 실패: {str(e)}",
                    f"Metabolome analysis strategy design failed: {str(e)}",
                ),
            )

    def _collect_previous_results(self, input: AgentInput) -> dict[str, Any]:
        results = {}
        for prev in input.previous_results:
            if prev.status in ("success", "partial") and prev.result:
                results[prev.agent_name] = prev.result
        for key, val in input.context.items():
            if key not in results and isinstance(val, dict):
                results[key] = val
        return results

    def _format_previous_results(self, results: dict[str, Any]) -> str:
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
        if not methods:
            return "(대사체 분석 방법 레퍼런스 없음)"

        parts = []
        for m in methods:
            metabolites = ", ".join(m.get("key_metabolites", [])[:3]) if isinstance(m.get("key_metabolites"), list) else m.get("key_metabolites", "")
            advantages = ", ".join(m.get("advantages", [])[:2]) if isinstance(m.get("advantages"), list) else m.get("advantages", "")
            parts.append(
                f"- **{m['name']}** ({m.get('category', '')}): "
                f"{m.get('description', '')[:100]} | "
                f"플랫폼={m.get('platform', 'N/A')} | "
                f"대사체={metabolites} | "
                f"장점={advantages}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for metabolome analysis response")
        return {
            "metabolite_profile": {},
            "pathway_analysis": {},
            "platform_recommendation": {},
            "data_analysis_strategy": {},
            "experimental_design": {},
            "recommendations": [],
        }


if __name__ == "__main__":
    MetabolomeAgent.cli_main()

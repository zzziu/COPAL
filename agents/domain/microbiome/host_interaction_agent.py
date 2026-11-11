"""Host Interaction Agent - 숙주-미생물 상호작용 분석 전략 설계 및 면역-대사 크로스톡 해석"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_HOST_INTERACTION_PATHWAYS: list[dict] | None = None

def _load_host_interaction_pathways() -> list[dict]:
    """host_interaction_pathways.json 로드 (한 번만 읽고 캐싱)"""
    global _HOST_INTERACTION_PATHWAYS
    if _HOST_INTERACTION_PATHWAYS is not None:
        return _HOST_INTERACTION_PATHWAYS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "mic" / "host_interaction_pathways.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _HOST_INTERACTION_PATHWAYS = json.load(f)
        logger.info(f"Loaded {len(_HOST_INTERACTION_PATHWAYS)} host interaction pathways from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load host interaction pathways: {e}")
        _HOST_INTERACTION_PATHWAYS = []
    return _HOST_INTERACTION_PATHWAYS


# === Input/Output Schemas ===

class HostInteractionInput(FlexibleModel):
    """Host Interaction Agent 입력 스키마"""

    query: str = Field(..., description="숙주-미생물 상호작용 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    host_system: str | None = Field(
        default=None, description="숙주 시스템 (gut_epithelium, immune_system, nervous_system 등)"
    )
    interaction_type: str | None = Field(
        default=None, description="상호작용 유형 (metabolic, immune, structural)"
    )


class HostInteractionOutput(FlexibleModel):
    """Host Interaction Agent 출력 스키마"""

    interaction_profile: dict[str, Any] = Field(
        default_factory=dict, description="숙주-미생물 상호작용 프로파일"
    )
    immune_modulation: dict[str, Any] = Field(
        default_factory=dict, description="면역 조절 분석"
    )
    barrier_function: dict[str, Any] = Field(
        default_factory=dict, description="장벽 기능 분석"
    )
    signaling_pathways: dict[str, Any] = Field(
        default_factory=dict, description="시그널링 경로 분석"
    )
    experimental_design: dict[str, Any] = Field(
        default_factory=dict, description="실험 설계"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="분석 추천 사항"
    )


# === Prompts ===

HOST_INTERACTION_PROMPT = """당신은 숙주-마이크로바이옴 상호작용 전문가입니다.
점막 면역학, 장 장벽 기능, 미생물 대사체-숙주 시그널링, 장-뇌 축에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 숙주-미생물 상호작용 경로 레퍼런스를 참고하여
숙주-마이크로바이옴 상호작용 분석 전략을 설계하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 숙주-미생물 상호작용 경로 레퍼런스
{reference_data}

## 분석 가이드라인
1. 연구 질문에 관련된 주요 숙주-미생물 상호작용 경로를 식별하세요
2. 면역 조절 메커니즘(TLR, NLR, Treg 유도 등)을 분석하세요
3. 장 장벽 기능과 점막 방어 전략을 평가하세요
4. 미생물 대사체-숙주 수용체 시그널링을 해석하세요
5. 실험적 검증을 위한 모델 시스템과 분석법을 제안하세요

## 중요
- TLR/NLR 시그널링, SCFA-GPR 경로, AhR 경로 등 구체적인 분자 메커니즘을 포함하세요
- in vitro (장 오가노이드, Transwell), in vivo (무균 마우스, 단일균 정착) 모델을 고려하세요
- 질병 모델(IBD, 대사증후군, 신경퇴행성 질환 등)과의 연관성을 포함하세요

JSON 형식으로 응답하세요:
{{
    "interaction_profile": {{
        "primary_interaction": "주요 상호작용 유형",
        "host_component": "숙주 측 구성요소",
        "microbial_factors": ["미생물 측 인자"],
        "interaction_site": "상호작용 부위",
        "overview": "숙주-미생물 상호작용 종합 설명 (3문장 이상)"
    }},
    "immune_modulation": {{
        "innate_immunity": "선천면역 조절 (TLR, NLR, inflammasome 등)",
        "adaptive_immunity": "적응면역 조절 (Treg, Th17, IgA 등)",
        "cytokine_response": "사이토카인 반응 프로파일",
        "immune_training": "면역 훈련/내성 메커니즘",
        "disease_relevance": "질병 연관성"
    }},
    "barrier_function": {{
        "tight_junctions": "밀착연접 조절",
        "mucus_layer": "점액층 항상성",
        "antimicrobial_peptides": "항균 펩타이드 (defensin, RegIII 등)",
        "epithelial_turnover": "상피세포 재생",
        "permeability_assessment": "투과성 평가 방법"
    }},
    "signaling_pathways": {{
        "metabolite_signaling": "대사체 시그널링 (SCFA-GPR, bile acid-FXR, Trp-AhR 등)",
        "pattern_recognition": "패턴 인식 수용체 경로",
        "neuroimmune_axis": "신경면역 축 (장-뇌 축)",
        "crosstalk_mechanisms": "크로스톡 메커니즘",
        "key_molecules": ["핵심 분자"]
    }},
    "experimental_design": {{
        "in_vitro_models": "시험관 모델 (오가노이드, Transwell 등)",
        "in_vivo_models": "동물 모델 (GF mice, gnotobiotic 등)",
        "multi_omics_integration": "다중 오믹스 통합 전략",
        "functional_assays": ["기능 분석법"],
        "validation_strategy": "결과 검증 전략"
    }},
    "recommendations": ["추천 사항 목록"]
}}
"""


@ToolRegistry.register
class HostInteractionAgent(BaseAgent):
    """
    숙주-마이크로바이옴 상호작용 분석 전략 설계 에이전트

    - 숙주-미생물 상호작용 경로 식별
    - 면역 조절 메커니즘 분석
    - 장 장벽 기능 평가
    - 대사체-숙주 시그널링 해석
    - 실험 모델 시스템 설계
    """

    agent_name: ClassVar[str] = "Host_Interaction_Agent"
    description: ClassVar[str] = "숙주-미생물 상호작용 분석 전략 설계 및 면역-대사 크로스톡 해석"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["host_microbiome", "interaction", "immune_modulation", "gut_barrier", "colonization"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = HostInteractionInput
    output_schema: ClassVar = HostInteractionOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """숙주-미생물 상호작용 분석 전략 설계"""
        query = input.query
        logger.info(f"Designing host-microbiome interaction analysis for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 숙주-미생물 상호작용 분석 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            pathways = _load_host_interaction_pathways()
            reference_text = self._format_reference_data(pathways)

            prompt = HOST_INTERACTION_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            await self.emit_progress(
                f"숙주-미생물 상호작용 경로 {len(pathways)}종 레퍼런스 참조, LLM 기반 분석 전략 설계 중...",
                {"phase": "llm_generate", "pathways_count": len(pathways)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = HostInteractionOutput(
                interaction_profile=result_data.get("interaction_profile", {}),
                immune_modulation=result_data.get("immune_modulation", {}),
                barrier_function=result_data.get("barrier_function", {}),
                signaling_pathways=result_data.get("signaling_pathways", {}),
                experimental_design=result_data.get("experimental_design", {}),
                recommendations=result_data.get("recommendations", []),
            )

            interaction = output_data.interaction_profile.get("primary_interaction", "unknown")
            host = output_data.interaction_profile.get("host_component", "N/A")

            await self.emit_progress(
                f"숙주-미생물 상호작용 분석 전략 설계 완료: {interaction}, 숙주={host}",
                {"phase": "complete", "interaction": interaction, "host": host},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"숙주-미생물 상호작용 분석 전략 설계 완료: {interaction}, "
                f"숙주={host}, 추천 {len(output_data.recommendations)}건",
                    f"Host-microbe interaction analysis strategy designed: {interaction}, "
                    f"host={host}, {len(output_data.recommendations)} recommendations",
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={
                    "interaction": interaction,
                    "host_component": host,
                    "pathways_referenced": len(pathways),
                },
            )

        except Exception as e:
            logger.error(f"Host-microbiome interaction analysis design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"숙주-미생물 상호작용 분석 전략 설계 실패: {str(e)}",
                    f"Host-microbe interaction analysis strategy design failed: {str(e)}",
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

    def _format_reference_data(self, pathways: list[dict]) -> str:
        if not pathways:
            return "(숙주-미생물 상호작용 경로 레퍼런스 없음)"

        parts = []
        for p in pathways:
            molecules = ", ".join(p.get("key_molecules", [])[:3]) if isinstance(p.get("key_molecules"), list) else p.get("key_molecules", "")
            parts.append(
                f"- **{p['name']}** ({p.get('category', '')}): "
                f"{p.get('description', '')[:100]} | "
                f"숙주={p.get('host_component', 'N/A')} | "
                f"미생물={p.get('microbial_factor', 'N/A')} | "
                f"핵심분자={molecules}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for host interaction analysis response")
        return {
            "interaction_profile": {},
            "immune_modulation": {},
            "barrier_function": {},
            "signaling_pathways": {},
            "experimental_design": {},
            "recommendations": [],
        }


if __name__ == "__main__":
    HostInteractionAgent.cli_main()

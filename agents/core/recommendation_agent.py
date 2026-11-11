"""Recommendation Agent - 후속 연구 방향 및 우선순위 제안"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, get_lang_instruction, parse_json_response


# === Input/Output Schemas ===

class RecommendationInput(BaseModel):
    """Recommendation Agent 입력 스키마"""

    query: str = Field(..., description="원본 연구 질문")
    analysis_results: dict[str, Any] = Field(
        default_factory=dict, description="Aggregating"
    )


class RecommendationOutput(FlexibleModel):
    """Recommendation Agent 출력 스키마"""

    summary: str = Field("", description="연구 결과 종합 요약")
    recommendations: list[dict[str, Any]] = Field(
        default_factory=list, description="후속 연구 추천 목록"
    )
    next_experiments: list[dict[str, Any]] = Field(
        default_factory=list, description="recommended experiments 목록"
    )
    collaborations: list[str] = Field(
        default_factory=list, description="추천 공동 연구 분야"
    )
    resources: list[dict[str, Any]] = Field(
        default_factory=list, description="추천 리소스/데이터베이스"
    )


# === Prompts ===

RECOMMENDATION_PROMPT = """당신은 생물학 연구의 후속 방향을 제안하는 전문 연구 컨설턴트입니다.

이전 에이전트들의 분석 결과를 종합하여 후속 연구 방향과 우선순위를 제안하세요.

## 원본 연구 질문
{query}

## 분석 결과 종합
{analysis_results}

## 제안 가이드라인
1. 현재 분석에서 발견된 지식 격차를 파악하세요
2. 연구의 논리적 다음 단계를 제안하세요
3. 각 추천의 우선순위와 실행 가능성을 평가하세요
4. 필요한 실험/분석 도구를 명시하세요
5. 관련 분야 공동 연구 기회를 제시하세요

## 중요: 상세하고 풍부한 제안을 작성하세요
- summary는 분석 결과를 종합한 상세한 요약을 최소 5문장 이상 작성하세요
- 각 recommendation의 description은 구체적 연구 방법론, 예상 기간, 기대 효과를 포함하여 3~5문장으로 작성하세요
- 각 recommendation의 rationale은 데이터 기반 근거를 구체적으로 서술하세요
- next_experiments의 objective는 구체적 실험 설계와 기대 결과를 포함하세요
- 최소 3~5개 이상의 추천 연구 방향과 3~5개 이상의 recommended experiments을 제안하세요

{lang_inst}

JSON 형식으로 응답하세요:
{{
    "summary": "연구 결과 종합 요약 (상세하게 5문장 이상)",
    "recommendations": [
        {{
            "id": "R1",
            "title": "추천 연구 방향",
            "description": "상세 설명 (연구 방법론, 예상 기간, 기대 효과 포함 3~5문장)",
            "priority": "high|medium|low",
            "feasibility": "high|medium|low",
            "rationale": "추천 근거 (데이터 기반 구체적 서술)",
            "required_resources": ["필요 리소스"]
        }}
    ],
    "next_experiments": [
        {{
            "title": "실험 제목",
            "technique": "사용 기법 (예: Western blot, qPCR)",
            "objective": "실험 목적 (구체적 설계와 기대 결과 포함)",
            "priority": "high|medium|low"
        }}
    ],
    "collaborations": ["추천 공동 연구 분야 1", "추천 공동 연구 분야 2"],
    "resources": [
        {{
            "name": "리소스/DB 이름",
            "url": "URL (있다면)",
            "description": "활용 방법 (구체적 활용 시나리오 포함)"
        }}
    ]
}}
"""


@ToolRegistry.register
class RecommendationAgent(BaseAgent):
    """
    Aggregating를 종합하여 후속 연구 방향을 제안하는 에이전트

    - 연구 결과 종합 요약
    - 후속 연구 방향 우선순위 제안
    - recommended experiments 목록 (기법, 목적)
    - 공동 연구 기회 및 리소스 제시
    """

    agent_name: ClassVar[str] = "Recommendation_Agent"
    description: ClassVar[str] = "분석 결과를 바탕으로 후속 연구 방향과 우선순위를 제안합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["recommendation", "next-steps", "priority", "planning"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = RecommendationInput
    output_schema: ClassVar = RecommendationOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """후속 연구 방향 제안"""
        query = input.query
        logger.info(f"Generating recommendations for: {query[:50]}...")

        analysis_results = self._collect_all_results(input)

        try:
            sources = list(analysis_results.keys())
            await self.emit_progress(
                f"Aggregating {len(sources)}results...",
                {"phase": "collect", "sources": sources},
            )

            lang = input.parameters.get("lang", "ko")
            lang_inst = get_lang_instruction(lang)
            prompt = RECOMMENDATION_PROMPT.format(
                query=query,
                analysis_results=self._format_analysis_results(analysis_results),
                lang_inst=lang_inst,
            )

            await self.emit_progress(
                "Generating research recommendations via LLM...",
                {"phase": "llm_generate"},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.5,
            )

            result_data = self._parse_json_response(response)

            await self.emit_progress(
                f"Recommendations complete: {len(result_data.get('recommendations', []))}research directions, "
                f"{len(result_data.get('next_experiments', []))}개 실험 제안",
                {"phase": "complete"},
            )

            output_data = RecommendationOutput(
                summary=result_data.get("summary", ""),
                recommendations=result_data.get("recommendations", []),
                next_experiments=result_data.get("next_experiments", []),
                collaborations=result_data.get("collaborations", []),
                resources=result_data.get("resources", []),
            )

            rec_count = len(output_data.recommendations)
            exp_count = len(output_data.next_experiments)

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"후속 연구 제안 완료: {rec_count}research directions, "
                f"{exp_count}개 실험 추천",
                    f"Follow-up research proposed: {rec_count} research directions, "
                    f"{exp_count} recommended experiments",
                ),
                next_suggested_agents=[],  # 마지막 에이전트
                metadata={
                    "recommendation_count": rec_count,
                    "experiment_count": exp_count,
                },
            )

        except Exception as e:
            logger.error(f"Recommendation generation failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"추천 생성 실패: {str(e)}",
                    f"Recommendation generation failed: {str(e)}",
                ),
            )

    def _collect_all_results(self, input: AgentInput) -> dict[str, Any]:
        """Aggregating 수집"""
        results = {}

        for prev in input.previous_results:
            if prev.status in ("success", "partial") and prev.result:
                results[prev.agent_name] = prev.result

        for key, val in input.context.items():
            if key not in results and isinstance(val, dict):
                results[key] = val

        return results

    def _format_analysis_results(self, results: dict[str, Any]) -> str:
        """분석 결과를 텍스트로 포맷팅 (상세)"""
        if not results:
            return "(분석 결과 없음)"

        parts = []
        for agent, result in results.items():
            parts.append(f"### {agent}")

            if isinstance(result, dict):
                for key, val in result.items():
                    if isinstance(val, str) and len(val) > 5:
                        parts.append(f"- {key}: {val[:800]}")
                    elif isinstance(val, list):
                        parts.append(f"- {key}: {len(val)}건")
                        for item in val[:8]:
                            if isinstance(item, dict):
                                details = []
                                for k in ("statement", "title", "description", "finding",
                                          "name", "accession", "organism", "technique",
                                          "objective", "rationale", "evidence", "confidence"):
                                    if k in item and item[k]:
                                        details.append(f"{k}: {str(item[k])[:500]}")
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:500]}")
                            else:
                                parts.append(f"  - {str(item)[:500]}")
                    elif isinstance(val, dict):
                        parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:600]}")
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- {str(result)[:500]}")

        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for recommendation response")
        return {
            "summary": self.tr("추천 결과를 파싱할 수 없습니다", "Could not parse the recommendation result"),
            "recommendations": [],
            "next_experiments": [],
        }


# CLI 진입점
if __name__ == "__main__":
    RecommendationAgent.cli_main()

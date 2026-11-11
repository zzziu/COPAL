"""Intent Analyzer Agent - 사용자 질문 의도 분석"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger
from agents.base.fact_common import tr

from agents.base import BaseAgent, AgentInput, AgentOutput, IntentVector, ToolRegistry, detect_language, parse_json_response


# === Input/Output Schemas ===

class IntentAnalyzerInput(BaseModel):
    """Intent Analyzer 입력 스키마"""

    query: str = Field(..., description="분석할 사용자 질문")
    context: dict[str, Any] = Field(
        default_factory=dict,
        description="추가 컨텍스트 (이전 대화 등)",
    )


class IntentAnalyzerOutput(BaseModel):
    """Intent Analyzer 출력 스키마"""

    primary_intent: str = Field(..., description="주요 의도")
    secondary_intents: list[str] = Field(
        default_factory=list, description="보조 의도"
    )
    entities: dict[str, list[str]] = Field(
        default_factory=dict, description="추출된 엔티티"
    )
    constraints: dict[str, Any] = Field(
        default_factory=dict, description="제약 조건"
    )
    confidence: float = Field(..., description="분석 신뢰도 (0-1)")
    suggested_agents: list[str] = Field(
        default_factory=list, description="추천 에이전트"
    )


# === Prompts ===

INTENT_ANALYSIS_PROMPT = """당신은 생물학 연구 질문을 분석하는 전문가입니다.

사용자 질문을 분석하여 다음 정보를 JSON 형식으로 추출하세요:

1. primary_intent: 주요 의도 (아래 목록 중 하나)
   - literature_search: 문헌 검색
   - sequence_analysis: 서열 분석 (BLAST, 정렬 등)
   - structure_prediction: 구조 예측/분석
   - pathway_analysis: 경로/네트워크 분석
   - gene_expression: 유전자 발현 분석
   - protein_function: 단백질 기능 예측
   - drug_target: 약물 타겟 분석
   - disease_association: 질병 연관성 분석
   - experimental_protocol: 실험 프로토콜
   - general_question: 일반 질문

2. secondary_intents: 보조 의도 (복합 질문인 경우)

3. entities: 추출된 엔티티
   - genes: 유전자 이름 (예: BRCA1, TP53)
   - proteins: 단백질 이름
   - diseases: 질병명
   - organisms: 생물종
   - pathways: 경로명
   - chemicals: 화학물질/약물
   - techniques: 실험 기법

4. constraints: 제약 조건
   - year_range: 연도 범위
   - organism: 특정 생물종
   - database: 특정 데이터베이스

5. confidence: 분석 신뢰도 (0.0 ~ 1.0)

6. keywords: 질문의 핵심 키워드를 영문으로 추출 (외부 API 검색용)
   예: ["BRCA1", "DNA repair", "mechanism"]

사용자 질문: {query}

JSON 형식으로만 응답하세요:
"""


def _as_str_list(value: Any) -> list[str]:
    """LLM 이 준 값을 문자열 목록으로 맞춘다.

    None → [], "x" → ["x"], [..] → 빈 값을 뺀 문자열 목록.
    dict 처럼 목록으로 볼 수 없는 값은 의미를 추측하지 않고 버린다.
    """
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    elif not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value:
        if isinstance(item, (str, int, float)) and not isinstance(item, bool):
            text = str(item).strip()
            if text:
                out.append(text)
    return out


def _as_confidence(value: Any) -> float:
    """신뢰도를 0~1 실수로 맞춘다. 읽을 수 없으면 0.5 (기존 기본값)."""
    try:
        conf = float(value)
    except (TypeError, ValueError):
        return 0.5
    if conf != conf:  # NaN
        return 0.5
    return min(max(conf, 0.0), 1.0)


@ToolRegistry.register
class IntentAnalyzerAgent(BaseAgent):
    """
    사용자 질문의 의도를 분석하는 시스템 에이전트

    - 주요 의도 분류
    - 엔티티 추출 (유전자, 단백질, 질병 등)
    - 제약 조건 파악
    - 후속 에이전트 추천
    """

    agent_name: ClassVar[str] = "Intent_Analyzer"
    description: ClassVar[str] = "사용자 질문의 의도를 분석하고 엔티티를 추출합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "system"
    tags: ClassVar[list[str]] = ["intent", "nlp", "entity-extraction"]

    # 빠른 분류용 모델 사용 (gemma3 4B)
    llm_model_type: ClassVar[str] = "fast"
    # 언어 감지·분류만 한다. 응답 언어 지시를 붙이면 분류 결과가 흔들릴 수 있다.
    follow_response_lang: ClassVar[bool] = False

    input_schema: ClassVar = IntentAnalyzerInput
    output_schema: ClassVar = IntentAnalyzerOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """
        사용자 질문 의도 분석

        Args:
            input: AgentInput (query 필수)

        Returns:
            AgentOutput with IntentVector in result
        """
        query = input.query
        logger.info(f"Analyzing intent for: {query[:50]}...")

        try:
            # LLM으로 의도 분석
            prompt = INTENT_ANALYSIS_PROMPT.format(query=query)

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.3,  # 낮은 temperature로 일관성 확보
            )

            # JSON 파싱
            intent_data = self._parse_json_response(response)

            # LLM이 간헐적으로 entities/constraints를 dict 대신 list([])나 다른
            # 타입으로 반환해 IntentVector(dict 기대) 검증이 실패하는 문제 방지.
            # 잘못된 타입이면 안전한 기본값(빈 dict)으로 대체 — 크래시 대신 폴백.
            raw_entities = intent_data.get("entities", {})
            entities = raw_entities if isinstance(raw_entities, dict) else {}
            raw_constraints = intent_data.get("constraints", {})
            constraints = raw_constraints if isinstance(raw_constraints, dict) else {}

            # 바깥 dict 만 맞고 안의 값이 틀리는 경우도 같은 방식으로 막는다.
            # gemma3 는 "proteins": null, "chemicals": "compound library" 처럼
            # 빈 값·문자열 하나를 자주 돌려주는데, 이게 IntentVector 검증에서
            # 질의 전체를 error 로 만들었다(2차 점검 실측 16종×3회 중 7건).
            # 그러면 Story_Matcher 까지 실패해 워크플로우가 Literature 하나로
            # 줄고 lang 도 빠진다. 값은 문자열 목록으로 맞추고 빈 것은 버린다.
            entities = {
                k: v for k, v in
                ((str(k), _as_str_list(v)) for k, v in entities.items())
                if v
            }

            # IntentVector 생성
            intent_vector = IntentVector(
                primary_intent=str(intent_data.get("primary_intent") or "general_question"),
                secondary_intents=_as_str_list(intent_data.get("secondary_intents")),
                entities=entities,
                constraints=constraints,
                confidence=_as_confidence(intent_data.get("confidence")),
                raw_query=query,
            )

            # 출력 스키마
            output_data = IntentAnalyzerOutput(
                primary_intent=intent_vector.primary_intent,
                secondary_intents=intent_vector.secondary_intents,
                entities=intent_vector.entities,
                constraints=intent_vector.constraints,
                confidence=intent_vector.confidence,
                suggested_agents=_as_str_list(intent_data.get("suggested_agents")),
            )

            result_dict = output_data.model_dump()
            # keywords를 result dict에 포함 (외부 API 검색용)
            keywords = _as_str_list(intent_data.get("keywords"))
            if keywords:
                result_dict["keywords"] = keywords

            # 언어 감지 결과 포함
            lang = detect_language(input.query)
            result_dict["lang"] = lang

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=result_dict,
                reasoning=(
                    f"Primary intent: {intent_vector.primary_intent}, "
                    f"confidence: {intent_vector.confidence:.2f}"
                    if (input.parameters or {}).get("lang") == "en" else
                    f"분석된 주요 의도: {intent_vector.primary_intent}, "
                    f"신뢰도: {intent_vector.confidence:.2f}"
                ),
                next_suggested_agents=_as_str_list(intent_data.get("suggested_agents")),
                metadata={"intent_vector": intent_vector.model_dump()},
            )

        except Exception as e:
            logger.error(f"Intent analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"의도 분석 실패: {str(e)}",
            )

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning(f"JSON parse failed, response: {response[:100]}")
        # 기본값 반환
        return {
            "primary_intent": "general_question",
            "confidence": 0.3,
        }


# CLI 진입점
if __name__ == "__main__":
    IntentAnalyzerAgent.cli_main()

"""Agent Input/Output Schemas"""
from __future__ import annotations

from typing import Any, Literal, get_args, get_origin
from pydantic import BaseModel, Field, model_validator
from datetime import datetime


class FlexibleModel(BaseModel):
    """
    타입 강제 변환을 지원하는 에이전트 스키마 베이스 클래스

    Pydantic v2는 float→int 변환을 거부합니다 (lossy coercion).
    외부 API(STRING, AlphaFold 등)와 LLM JSON 출력에서
    int 필드에 float(1.0, 0.0 등)이 들어오는 경우를 자동 처리합니다.
    """

    @model_validator(mode="before")
    @classmethod
    def coerce_float_to_int(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        for field_name, field_info in cls.model_fields.items():
            if field_name not in data:
                continue
            val = data[field_name]
            if val is None:
                continue
            # int 필드에 float가 들어온 경우 변환
            anno = field_info.annotation
            if _is_int_type(anno) and isinstance(val, float):
                data[field_name] = int(val)
        return data


def _is_int_type(annotation: Any) -> bool:
    """어노테이션이 int 또는 int | None인지 확인"""
    if annotation is int:
        return True
    origin = get_origin(annotation)
    if origin is not None:
        args = get_args(annotation)
        return int in args
    return False


class AgentOutput(BaseModel):
    """에이전트 출력 스키마"""

    agent_name: str = Field(..., description="에이전트 이름")
    status: Literal["success", "error", "partial"] = Field(
        ..., description="실행 상태"
    )
    result: Any = Field(None, description="실행 결과")
    reasoning: str = Field("", description="추론 과정 설명")
    next_suggested_agents: list[str] = Field(
        default_factory=list, description="다음 추천 에이전트"
    )
    metadata: dict = Field(default_factory=dict, description="메타데이터")
    execution_time: float = Field(0.0, description="실행 시간 (초)")
    timestamp: datetime = Field(default_factory=datetime.now, description="실행 시각")


# Streamlit 의 reload 사이클에서 Pydantic 2.x schema 재생성이 깨지지 않게 하는
# 방어적 rebuild. forward ref 가 없는 지금 구조에서는 사실상 no-op 이라 안전하다.
AgentOutput.model_rebuild()


class AgentInput(BaseModel):
    """에이전트 입력 스키마"""

    query: str = Field(..., description="사용자 질문 또는 작업 요청")
    context: dict = Field(default_factory=dict, description="추가 컨텍스트 정보")
    previous_results: list[AgentOutput] = Field(
        default_factory=list, description="이전 에이전트 실행 결과"
    )
    session_id: str | None = Field(None, description="세션 ID")
    parameters: dict = Field(default_factory=dict, description="에이전트별 파라미터")


class IntentVector(BaseModel):
    """Intent 분석 결과"""

    primary_intent: str = Field(..., description="주요 의도")
    secondary_intents: list[str] = Field(
        default_factory=list, description="보조 의도"
    )
    entities: dict[str, list[str]] = Field(
        default_factory=dict, description="추출된 엔티티"
    )
    constraints: dict = Field(default_factory=dict, description="제약 조건")
    confidence: float = Field(0.0, description="분석 신뢰도")
    raw_query: str = Field("", description="원본 질문")


class StoryMatch(BaseModel):
    """Story 매칭 결과"""

    story_id: str = Field(..., description="Story Template ID")
    name: str = Field(..., description="Story 이름")
    match_score: float = Field(..., description="매칭 점수")
    matched_intents: list[str] = Field(
        default_factory=list, description="매칭된 의도"
    )
    missing_entities: list[str] = Field(
        default_factory=list, description="누락된 엔티티"
    )



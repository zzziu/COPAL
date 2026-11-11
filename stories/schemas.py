"""Story Template Pydantic Models"""
from typing import Any
from pydantic import BaseModel, Field, field_validator


class IntentConfig(BaseModel):
    """Intent 설정"""

    primary: list[str] = Field(
        ..., description="주요 의도 (가중치 0.6)", min_length=1
    )
    secondary: list[str] = Field(
        default_factory=list, description="보조 의도 (가중치 0.2)"
    )


class EntityConfig(BaseModel):
    """엔티티 설정"""

    required: list[str] = Field(default_factory=list, description="필수 엔티티")
    optional: list[str] = Field(default_factory=list, description="선택 엔티티")


class WorkflowStep(BaseModel):
    """워크플로우 단계"""

    agent: str = Field(..., description="에이전트 이름")
    description: str = Field("", description="단계 설명")
    description_en: str = Field("", description="English step description")
    timeout: int = Field(120, description="타임아웃 (초)", ge=1, le=600)
    optional: bool = Field(False, description="선택적 단계 여부")
    depends_on: list[str] = Field(
        default_factory=list, description="선행 에이전트 목록"
    )


class StoryTemplate(BaseModel):
    """Story Template 모델"""

    id: str = Field(..., description="템플릿 ID (예: MOL_01)", pattern=r"^[A-Z]{3}_\d{2}$")
    name: str = Field(..., description="템플릿 이름", min_length=1)
    name_en: str = Field("", description="English name")
    version: str = Field("1.0.0", description="버전")
    stream: str = Field(
        ..., description="연구 스트림",
        pattern=r"^(MOL|OMI|IMM|AGE|MIC|SYN|DRG|INF|CRS)$"
    )
    enabled: bool = Field(True, description="활성화 여부")
    description: str = Field(..., description="상세 설명", min_length=10)
    description_en: str = Field("", description="English description")

    intents: IntentConfig = Field(..., description="Intent 설정")
    entities: EntityConfig = Field(default_factory=EntityConfig, description="엔티티 설정")
    workflow: list[WorkflowStep] = Field(
        ..., description="워크플로우 단계", min_length=1
    )
    tags: list[str] = Field(default_factory=list, description="태그")

    @field_validator("id")
    @classmethod
    def validate_id_stream_match(cls, v: str, info) -> str:
        """ID와 stream 일치 검증"""
        # info.data가 있으면 stream 확인
        if info.data and "stream" in info.data:
            expected_prefix = info.data["stream"]
            if not v.startswith(expected_prefix):
                raise ValueError(f"ID '{v}' must start with stream prefix '{expected_prefix}'")
        return v

    def to_legacy_dict(self) -> dict[str, Any]:
        """
        story_matcher.py 호환용 legacy dict 변환

        Returns:
            기존 STORY_TEMPLATES 형식의 dict
        """
        return {
            "id": self.id,
            "name": self.name,
            "name_en": self.name_en,
            "description": self.description,
            "description_en": self.description_en,
            "intents": self.intents.primary + self.intents.secondary,
            "required_entities": self.entities.required,
            "workflow": [step.agent for step in self.workflow],
            "tags": self.tags,
            # 확장 필드 (선택적 사용)
            "_version": self.version,
            "_stream": self.stream,
            "_enabled": self.enabled,
            "_workflow_details": [step.model_dump() for step in self.workflow],
        }

    def get_workflow_agents(self) -> list[str]:
        """워크플로우에 포함된 에이전트 이름 목록"""
        return [step.agent for step in self.workflow]

    def get_required_agents(self) -> list[str]:
        """필수 에이전트 (optional=False) 목록"""
        return [step.agent for step in self.workflow if not step.optional]


class StoryTemplateList(BaseModel):
    """Story Template 목록 응답"""

    templates: list[StoryTemplate] = Field(default_factory=list)
    total: int = Field(0, description="전체 템플릿 수")
    enabled: int = Field(0, description="활성화된 템플릿 수")

    @classmethod
    def from_templates(cls, templates: list[StoryTemplate]) -> "StoryTemplateList":
        """템플릿 목록으로부터 생성"""
        return cls(
            templates=templates,
            total=len(templates),
            enabled=sum(1 for t in templates if t.enabled),
        )

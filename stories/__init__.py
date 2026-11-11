"""Story Template System

COPAL의 연구 워크플로우 템플릿 시스템

Usage:
    from stories import StoryRegistry, StoryTemplate

    # 템플릿 목록 조회
    templates = StoryRegistry.list_all()

    # ID로 조회
    template = StoryRegistry.get("MOL_01")

    # 스트림별 조회
    mol_templates = StoryRegistry.list_by_stream("MOL")

    # 검증
    report = StoryRegistry.validate("MOL_01")

    # story_matcher.py 호환
    legacy_templates = StoryRegistry.get_legacy_templates()
"""

from .schemas import (
    IntentConfig,
    EntityConfig,
    WorkflowStep,
    StoryTemplate,
    StoryTemplateList,
)
from .loader import StoryLoader, get_default_loader
from .validator import (
    StoryValidator,
    ValidationLevel,
    ValidationResult,
    ValidationReport,
    get_default_validator,
)
from .registry import StoryRegistry

__all__ = [
    # Schemas
    "IntentConfig",
    "EntityConfig",
    "WorkflowStep",
    "StoryTemplate",
    "StoryTemplateList",
    # Loader
    "StoryLoader",
    "get_default_loader",
    # Validator
    "StoryValidator",
    "ValidationLevel",
    "ValidationResult",
    "ValidationReport",
    "get_default_validator",
    # Registry
    "StoryRegistry",
]

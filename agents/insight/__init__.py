"""COPAL Insight - 분석 결과 → 영문 논문 자동 작성 (Phase 20).

순수 유틸리티부터 페르소나 에이전트, 오케스트레이터까지 이 패키지에 배선된다.
Phase가 진행되며 아래 export 목록이 확장된다.
"""

from agents.insight.table_analyzer import (
    analyze_table,
    load_and_analyze,
    TableAnalysisError,
    TableTooLargeError,
)
from agents.insight.reference_manager import (
    merge_and_number_references,
    format_vancouver,
)
from agents.insight.methods_agent import MethodsAgent
from agents.insight.introduction_agent import IntroductionAgent
from agents.insight.discussion_agent import DiscussionAgent
from agents.insight.results_agent import ResultsAgent
from agents.insight.context_validator import ContextValidator, ValidationResult
from agents.insight.plan_classifier import (
    build_plan_summary,
    classify_plan_feedback,
    is_obvious_approval,
    resolve_lang,
    revise_plan_summary,
)
from agents.insight.orchestrator import InsightOrchestrator

__all__ = [
    "analyze_table",
    "load_and_analyze",
    "TableAnalysisError",
    "TableTooLargeError",
    "merge_and_number_references",
    "format_vancouver",
    # Persona agents (Phase 2)
    "MethodsAgent",
    "IntroductionAgent",
    "DiscussionAgent",
    "ResultsAgent",
    # Validation + orchestration (Phase 3)
    "ContextValidator",
    "ValidationResult",
    "InsightOrchestrator",
    # Plan mode (플랜 확인 → 승인)
    "build_plan_summary",
    "classify_plan_feedback",
    "is_obvious_approval",
    "resolve_lang",
    "revise_plan_summary",
]

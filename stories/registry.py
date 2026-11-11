"""Story Template Registry - Singleton Pattern"""
from pathlib import Path
from typing import Any

from loguru import logger

from .schemas import StoryTemplate, StoryTemplateList
from .loader import StoryLoader
from .validator import StoryValidator, ValidationReport


class StoryRegistry:
    """
    Story Template 레지스트리 (싱글톤)

    ToolRegistry 패턴을 참조하여 구현
    모든 Story Template을 중앙에서 관리

    Usage:
        # 템플릿 로드
        templates = StoryRegistry.list_all()

        # ID로 조회
        template = StoryRegistry.get("MOL_01")

        # 스트림별 조회
        mol_templates = StoryRegistry.list_by_stream("MOL")

        # 검증
        report = StoryRegistry.validate("MOL_01")
    """

    _instance: "StoryRegistry | None" = None
    _loader: StoryLoader | None = None
    _validator: StoryValidator | None = None
    _templates: dict[str, StoryTemplate] = {}
    _initialized: bool = False
    # 검증에 걸려 빠진 템플릿: id → 에러 메시지. 조용히 사라지지 않게 남긴다.
    _skipped: dict[str, list[str]] = {}
    # 파일은 있는데 로더가 읽지 못한 개수(YAML 문법 오류, 스키마 불일치 등).
    _unloaded: int = 0

    def __new__(cls) -> "StoryRegistry":
        """싱글톤 패턴"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def _ensure_initialized(cls) -> None:
        """초기화 보장"""
        if not cls._initialized:
            cls.initialize()

    @classmethod
    def initialize(
        cls,
        templates_dir: Path | str | None = None,
        auto_validate: bool = True,
        strict: bool = False,
    ) -> None:
        """
        레지스트리 초기화

        Args:
            templates_dir: 템플릿 디렉토리 (기본: stories/templates)
            auto_validate: 로드 시 자동 검증 여부
            strict: 읽지 못했거나 검증에 실패한 템플릿이 하나라도 있으면 예외.
                테스트/CI 용이다. 서비스 경로는 기본값(False)을 쓴다 —
                초기화가 최초 접근 시점에 일어나므로, 여기서 예외를 던지면
                기동이 아니라 사용자의 첫 질의가 죽는다.

        Raises:
            ValueError: strict=True 이고 빠진 템플릿이 있을 때
        """
        cls._loader = StoryLoader(templates_dir)
        cls._validator = StoryValidator()
        cls._templates.clear()
        cls._skipped = {}

        # 템플릿 로드
        templates = cls._loader.load_all()

        # 파일 수와 실제로 읽힌 수를 대조한다. 로더는 실패한 파일을 None 으로
        # 흘려보내므로(loader.py), 여기서 세지 않으면 YAML 이 깨진 템플릿은
        # 흔적조차 남지 않는다.
        root = cls._loader.templates_dir
        try:
            file_count = len(list(Path(root).rglob("*.yaml")))
        except Exception:
            file_count = len(templates)
        cls._unloaded = max(0, file_count - len(templates))
        if cls._unloaded:
            logger.error(
                f"YAML {file_count}개 중 {cls._unloaded}개를 읽지 못했다 "
                "— 위의 loader 에러 로그를 확인할 것"
            )

        for template in templates:
            if auto_validate:
                report = cls._validator.validate(template)
                if not report.is_valid:
                    msgs = [f"{e.code}: {e.message}" for e in report.errors]
                    # WARNING 이 아니라 ERROR 다. 템플릿이 사라지는 건 기능
                    # 손실이지 참고 사항이 아니다. 예전에는 WARNING 이라
                    # 기본 로그 레벨에서 묻히고, 지연 초기화라 기동도 성공해서
                    # 템플릿 개수가 줄어든 걸 아무도 몰랐다.
                    logger.error(
                        f"Template {template.id} 검증 실패 — 등록하지 않는다: {msgs}"
                    )
                    cls._skipped[template.id] = msgs
                    continue
                if report.has_warnings:
                    for warn in report.warnings:
                        logger.debug(f"Template {template.id}: {warn.code} - {warn.message}")

            cls._templates[template.id] = template

        cls._initialized = True
        logger.info(f"StoryRegistry initialized with {len(cls._templates)} templates")

        if cls._skipped or cls._unloaded:
            logger.error(
                f"템플릿 {len(cls._skipped)}개가 검증 실패로 빠지고 "
                f"{cls._unloaded}개는 읽히지도 않았다. "
                f"등록된 것은 {len(cls._templates)}개뿐이다."
            )
            if strict:
                raise ValueError(
                    f"빠진 템플릿: 검증실패={sorted(cls._skipped)} "
                    f"읽기실패={cls._unloaded}개"
                )

    @classmethod
    def skipped(cls) -> dict[str, list[str]]:
        """검증에 걸려 등록되지 않은 템플릿: id → 에러 메시지."""
        cls._ensure_initialized()
        return dict(cls._skipped)

    @classmethod
    def unloaded_count(cls) -> int:
        """파일은 있는데 읽지 못한 YAML 개수."""
        cls._ensure_initialized()
        return cls._unloaded

    @classmethod
    def get(cls, story_id: str) -> StoryTemplate | None:
        """
        ID로 템플릿 조회

        Args:
            story_id: 템플릿 ID (예: MOL_01)

        Returns:
            StoryTemplate 또는 None
        """
        cls._ensure_initialized()
        return cls._templates.get(story_id)

    @classmethod
    def list_all(cls) -> list[StoryTemplate]:
        """
        모든 템플릿 목록

        Returns:
            StoryTemplate 목록
        """
        cls._ensure_initialized()
        return list(cls._templates.values())

    @classmethod
    def list_enabled(cls) -> list[StoryTemplate]:
        """활성화된 템플릿만"""
        cls._ensure_initialized()
        return [t for t in cls._templates.values() if t.enabled]

    @classmethod
    def list_by_stream(cls, stream: str) -> list[StoryTemplate]:
        """
        스트림별 템플릿 조회

        Args:
            stream: 스트림 코드 (예: MOL, OMI)

        Returns:
            해당 스트림의 템플릿 목록
        """
        cls._ensure_initialized()
        return [t for t in cls._templates.values() if t.stream == stream.upper()]

    @classmethod
    def list_ids(cls) -> list[str]:
        """템플릿 ID 목록"""
        cls._ensure_initialized()
        return list(cls._templates.keys())

    @classmethod
    def get_streams(cls) -> list[str]:
        """사용 가능한 스트림 목록"""
        cls._ensure_initialized()
        return sorted(set(t.stream for t in cls._templates.values()))

    @classmethod
    def validate(cls, story_id: str) -> ValidationReport | None:
        """
        템플릿 검증

        Args:
            story_id: 템플릿 ID

        Returns:
            ValidationReport 또는 None (템플릿 없음)
        """
        cls._ensure_initialized()
        template = cls._templates.get(story_id)
        if template is None:
            return None
        return cls._validator.validate(template) if cls._validator else None

    @classmethod
    def validate_all(cls) -> dict[str, ValidationReport]:
        """모든 템플릿 검증"""
        cls._ensure_initialized()
        if cls._validator is None:
            return {}
        return cls._validator.validate_all(list(cls._templates.values()))

    @classmethod
    def get_legacy_templates(cls) -> list[dict[str, Any]]:
        """
        story_matcher.py 호환용 legacy dict 목록

        Returns:
            기존 STORY_TEMPLATES 형식의 dict 목록
        """
        cls._ensure_initialized()
        return [t.to_legacy_dict() for t in cls._templates.values() if t.enabled]

    @classmethod
    def count(cls) -> int:
        """템플릿 수"""
        cls._ensure_initialized()
        return len(cls._templates)

    @classmethod
    def count_by_stream(cls) -> dict[str, int]:
        """스트림별 템플릿 수"""
        cls._ensure_initialized()
        counts: dict[str, int] = {}
        for t in cls._templates.values():
            counts[t.stream] = counts.get(t.stream, 0) + 1
        return counts

    @classmethod
    def reload(cls, templates_dir: Path | str | None = None) -> None:
        """캐시 초기화 후 다시 로드"""
        cls._initialized = False
        cls._templates.clear()
        cls.initialize(templates_dir)

    @classmethod
    def clear(cls) -> None:
        """레지스트리 초기화 (테스트용)"""
        cls._templates.clear()
        cls._initialized = False
        cls._loader = None
        cls._validator = None

    @classmethod
    def is_initialized(cls) -> bool:
        """초기화 상태 확인"""
        return cls._initialized

    @classmethod
    def get_summary(cls) -> StoryTemplateList:
        """템플릿 요약 정보"""
        cls._ensure_initialized()
        return StoryTemplateList.from_templates(list(cls._templates.values()))

"""Story Template YAML Loader"""
from pathlib import Path
from typing import Iterator

import yaml
from loguru import logger
from pydantic import ValidationError

from .schemas import StoryTemplate


class StoryLoader:
    """
    YAML Story Template 로더

    Features:
        - glob 패턴으로 템플릿 검색
        - 캐싱 지원
        - 스트림별 로딩
    """

    DEFAULT_TEMPLATES_DIR = Path(__file__).parent / "templates"

    def __init__(self, templates_dir: Path | str | None = None):
        """
        Args:
            templates_dir: 템플릿 디렉토리 (기본: stories/templates)
        """
        if templates_dir is None:
            self.templates_dir = self.DEFAULT_TEMPLATES_DIR
        else:
            self.templates_dir = Path(templates_dir)

        self._cache: dict[str, StoryTemplate] = {}
        self._loaded: bool = False

    def _discover_yaml_files(self) -> Iterator[Path]:
        """YAML 파일 검색 (glob 패턴)"""
        patterns = ["**/*.yaml", "**/*.yml"]
        for pattern in patterns:
            yield from self.templates_dir.glob(pattern)

    def _load_yaml_file(self, path: Path) -> StoryTemplate | None:
        """
        단일 YAML 파일 로드

        Args:
            path: YAML 파일 경로

        Returns:
            StoryTemplate 또는 None (실패 시)
        """
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)

            if not data:
                logger.warning(f"Empty YAML file: {path}")
                return None

            template = StoryTemplate.model_validate(data)
            logger.debug(f"Loaded template: {template.id} from {path}")
            return template

        except yaml.YAMLError as e:
            logger.error(f"YAML parse error in {path}: {e}")
            return None
        except ValidationError as e:
            logger.error(f"Validation error in {path}: {e}")
            return None
        except Exception as e:
            logger.error(f"Failed to load {path}: {e}")
            return None

    def load_all(self, force_reload: bool = False) -> list[StoryTemplate]:
        """
        모든 템플릿 로드

        Args:
            force_reload: 캐시 무시하고 다시 로드

        Returns:
            로드된 StoryTemplate 목록
        """
        if self._loaded and not force_reload:
            return list(self._cache.values())

        self._cache.clear()

        for yaml_path in self._discover_yaml_files():
            template = self._load_yaml_file(yaml_path)
            if template:
                if template.id in self._cache:
                    logger.warning(f"Duplicate template ID: {template.id}")
                self._cache[template.id] = template

        self._loaded = True
        logger.info(f"Loaded {len(self._cache)} story templates")
        return list(self._cache.values())

    def load_by_id(self, story_id: str) -> StoryTemplate | None:
        """
        ID로 단일 템플릿 로드

        Args:
            story_id: 템플릿 ID (예: MOL_01)

        Returns:
            StoryTemplate 또는 None
        """
        if not self._loaded:
            self.load_all()
        return self._cache.get(story_id)

    def load_by_stream(self, stream: str) -> list[StoryTemplate]:
        """
        스트림별 템플릿 로드

        Args:
            stream: 스트림 코드 (예: MOL, OMI)

        Returns:
            해당 스트림의 템플릿 목록
        """
        if not self._loaded:
            self.load_all()

        return [t for t in self._cache.values() if t.stream == stream.upper()]

    def load_enabled(self) -> list[StoryTemplate]:
        """활성화된 템플릿만 로드"""
        if not self._loaded:
            self.load_all()
        return [t for t in self._cache.values() if t.enabled]

    def reload(self) -> list[StoryTemplate]:
        """캐시 초기화 후 다시 로드"""
        return self.load_all(force_reload=True)

    def get_streams(self) -> list[str]:
        """사용 가능한 스트림 목록"""
        if not self._loaded:
            self.load_all()
        return sorted(set(t.stream for t in self._cache.values()))

    def get_template_count(self) -> dict[str, int]:
        """스트림별 템플릿 수"""
        if not self._loaded:
            self.load_all()

        counts: dict[str, int] = {}
        for t in self._cache.values():
            counts[t.stream] = counts.get(t.stream, 0) + 1
        return counts

    def is_loaded(self) -> bool:
        """로드 상태 확인"""
        return self._loaded

    def clear_cache(self) -> None:
        """캐시 초기화"""
        self._cache.clear()
        self._loaded = False


# 기본 인스턴스 (편의용)
_default_loader: StoryLoader | None = None


def get_default_loader() -> StoryLoader:
    """기본 로더 인스턴스 반환 (싱글톤)"""
    global _default_loader
    if _default_loader is None:
        _default_loader = StoryLoader()
    return _default_loader

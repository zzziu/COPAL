"""분석 기능 설정과 경로."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PIPELINES_DIR = PROJECT_ROOT / "analysis" / "pipelines"


class AnalysisSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(PROJECT_ROOT / ".env"),
                                      env_file_encoding="utf-8", extra="ignore")

    # 작업 하나의 한도. 시간은 실제 경과 시간이다(CPU 시간 합계가 아니다).
    analysis_timeout_min: float = 120
    analysis_mem_gb: int = 32
    analysis_threads: int = 8
    # "폴더에서 고르기"로 보여 줄 폴더들 (":" 로 구분)
    analysis_input_dirs: str = "~/copal-data"
    # 올린 파일 보관: 총량 상한과, 실행 중 작업이 쓰지 않는 입력을 지우기까지의 일수
    analysis_upload_max_gb: float = 20
    analysis_input_keep_days: float = 7
    # 분석 전용 conda 환경 (install.sh --with-analysis 가 만든다)
    analysis_env: str = "./aenv"
    # SnpEff·ClinVar·참조 서열
    analysis_refdb: str = "~/.local/share/copal/refdb"
    # 데이터·작업 폴더 (테스트에서 바꾼다)
    analysis_data_dir: str = "./data/analysis"

    def _abs(self, p: str) -> Path:
        path = Path(os.path.expanduser(p))
        return path if path.is_absolute() else (PROJECT_ROOT / path)

    @property
    def data_dir(self) -> Path:
        return self._abs(self.analysis_data_dir)

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def lock_path(self) -> Path:
        return self.data_dir / "run.lock"

    @property
    def token_path(self) -> Path:
        return self.data_dir / ".token"

    @property
    def env_prefix(self) -> Path:
        return self._abs(self.analysis_env)

    @property
    def refdb(self) -> Path:
        return self._abs(self.analysis_refdb)

    @property
    def input_dirs(self) -> list[Path]:
        return [self._abs(p) for p in self.analysis_input_dirs.split(":") if p.strip()]

    @property
    def timeout_sec(self) -> int:
        return max(3, int(self.analysis_timeout_min * 60))

    @property
    def mem_bytes(self) -> int:
        return max(1, self.analysis_mem_gb) * 1024 ** 3


@lru_cache()
def get_analysis_settings() -> AnalysisSettings:
    return AnalysisSettings()

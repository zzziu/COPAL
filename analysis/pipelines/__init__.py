"""고정 분석 파이프라인 목록.

파이프라인은 `<인터프리터> <스크립트> <작업 폴더>` 로 실행된다. 스크립트는
<작업 폴더>/params.json 을 읽고(읽기만 가능), params["work_dir"] 아래에만 쓴다:
results/ 에 결과, progress.jsonl 에 단계별 진행. 작업 폴더의 다른 파일은 runner 전용이다.
네트워크·소켓은 쓸 수 없다(socket() 차단) — R 병렬은 fork 기반(mclapply)만 쓴다.
설정값은 언제나 params.json 데이터로만 전달한다 — 스크립트 소스에 끼워 넣지 않는다.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from analysis.config import PIPELINES_DIR, get_analysis_settings


class SelftestParams(BaseModel):
    """실행기 점검용. 실제 분석이 아니라 진행률·취소·한도·격리를 확인한다."""
    model_config = ConfigDict(extra="forbid")

    seconds: float = Field(2.0, ge=0, le=7200)
    cpu_threads: int = Field(0, ge=0, le=64)       # 바쁜 스레드 수 (시간 한도 확인)
    alloc_mb: int = Field(0, ge=0, le=1024 * 1024)  # 잡아 둘 메모리 (메모리 상한 확인)
    probe_paths: list[str] = Field(default_factory=list, max_length=20)  # 읽기 시도 (격리 확인)
    probe_tcp: list[int] = Field(default_factory=list, max_length=5)     # 127.0.0.1 연결 시도
    probe_sockets: list[Literal["unix", "udp", "udp6", "netlink"]] = Field(default_factory=list)
    probe_write: list[str] = Field(default_factory=list, max_length=20)  # 쓰기 시도
    probe_prlimit: int | None = Field(None, ge=1)  # 이 pid 의 자원 한도 읽기 시도 (seccomp 확인)
    make_fifos: bool = False  # progress.jsonl 과 results/ 안에 FIFO 를 만든다 (API 가 멈추면 안 됨)
    results_symlink: str | None = None  # work/results 를 이 경로로 가는 symlink 로 바꿔 본다 (API 가 따라가면 안 됨)
    fail: bool = False


_GROUP = r"^[A-Za-z0-9][A-Za-z0-9_.\- ]{0,39}$"


class Comparison(BaseModel):
    model_config = ConfigDict(extra="forbid")
    treat: str = Field(..., pattern=_GROUP)
    control: str = Field(..., pattern=_GROUP)


class RnaDegParams(BaseModel):
    """RNA-seq DEG 설정. 샘플 이름은 파일에서 오므로 길이만 제한하고, 그룹·batch 이름은 형식을 제한한다."""
    model_config = ConfigDict(extra="forbid")

    groups: dict[str, str] = Field(..., max_length=200)        # 샘플 → 그룹 ("" 이면 분석에서 제외)
    batch: dict[str, str] | None = Field(None, max_length=200)  # 샘플 → batch (선택)
    comparisons: list[Comparison] = Field(..., min_length=1, max_length=6)
    species: Literal["human", "mouse"]
    padj: float = Field(0.05, gt=0, le=0.25)
    lfc: float = Field(1.0, ge=0, le=10)
    min_count: int = Field(10, ge=1, le=1000)
    expected_counts: bool = False  # Salmon/RSEM 추정 count 임을 사용자가 확인함 (반올림해 사용)

    @field_validator("groups", "batch")
    @classmethod
    def _names(cls, v):
        import re
        if v is None:
            return v
        for k, g in v.items():
            if not (0 < len(k) <= 200) or (g and not re.match(_GROUP, g)):
                raise ValueError("bad sample or group name")
        return v


class ProteinDepParams(BaseModel):
    """단백질 DEP 설정. RNA 와 같은 그룹·비교 형식에 결측 처리 값이 더해진다."""
    model_config = ConfigDict(extra="forbid")

    groups: dict[str, str] = Field(..., max_length=200)
    batch: dict[str, str] | None = Field(None, max_length=200)
    comparisons: list[Comparison] = Field(..., min_length=1, max_length=6)
    padj: float = Field(0.05, gt=0, le=0.25)
    lfc: float = Field(1.0, ge=0, le=10)
    min_valid_frac: float = Field(0.7, ge=0.3, le=1.0)  # 어느 한 그룹에서 측정돼야 하는 비율
    impute_q: float = Field(0.01, gt=0, le=0.1)          # MinProb 하위 분위
    seed: int = Field(1, ge=0, le=2**31 - 1)
    species: Literal["human", "mouse"] | None = None  # GO 분석용. 없으면 GO 를 하지 않는다 (DEP 는 그대로)

    _names = field_validator("groups", "batch")(RnaDegParams._names.__func__)

    @field_validator("min_valid_frac")
    @classmethod
    def _round_frac(cls, v: float) -> float:
        return round(v, 4)  # 화면의 +/- 버튼이 0.7999999… 같은 값을 넘긴다


class VcfParams(BaseModel):
    """VCF 주석 설정. 빌드는 파일에서 알 수 없을 때 사용자가 고른다(작업에서 다시 확인)."""
    model_config = ConfigDict(extra="forbid")

    build: Literal["GRCh38", "GRCm39"]
    mode: Literal["somatic", "germline"]
    pass_only: bool = True


@dataclass(frozen=True)
class Pipeline:
    name: str
    label_ko: str
    label_en: str
    interpreter: Literal["python-app", "python", "r"]
    script: str
    params_model: type[BaseModel]
    hidden: bool = False  # 화면 목록에서 숨김 (점검용)
    needs_r: bool = False  # 분석 환경의 Rscript 가 있어야 함
    needs_refdb: bool = False  # 참조 데이터(scripts/fetch_annotation_db.sh)가 있어야 함

    @property
    def script_path(self) -> Path:
        return PIPELINES_DIR / self.script

    def interpreter_path(self) -> Path:
        env = get_analysis_settings().env_prefix
        if self.interpreter == "python-app":
            # 점검용은 분석 환경 없이도 돌도록 COPAL 자체 파이썬을 쓴다.
            return Path(sys.executable)
        if self.interpreter == "python":
            return env / "bin" / "python"
        return env / "bin" / "Rscript"

    def available(self) -> tuple[bool, str]:
        if not self.script_path.is_file():
            return False, "pipeline_missing"
        if not self.interpreter_path().exists():
            return False, "analysis_env_missing"
        if self.needs_r and not (get_analysis_settings().env_prefix / "bin" / "Rscript").exists():
            return False, "analysis_env_missing"
        if self.needs_refdb and not self.refdb_builds():
            return False, "refdb_missing"
        return True, ""

    def refdb_builds(self) -> list[str]:
        root = get_analysis_settings().refdb
        return sorted(b for b in ("GRCh38", "GRCm39") if (root / b / "manifest.json").is_file())


PIPELINES: dict[str, Pipeline] = {
    p.name: p for p in [
        Pipeline("selftest", "실행기 점검", "Runner self-test", "python-app",
                 "selftest.py", SelftestParams, hidden=True),
        Pipeline("rnaseq_deg", "RNA-seq 차등발현 (DESeq2)", "RNA-seq differential expression (DESeq2)",
                 "python", "rnaseq/run.py", RnaDegParams, needs_r=True),
        Pipeline("protein_dep", "단백질 차등발현 (limma)", "Protein differential abundance (limma)",
                 "python", "protein/run.py", ProteinDepParams, needs_r=True),
        Pipeline("vcf_annotate", "변이 주석 (SnpEff·ClinVar)", "Variant annotation (SnpEff, ClinVar)",
                 "python", "vcf/run.py", VcfParams, needs_r=True, needs_refdb=True),
    ]
}

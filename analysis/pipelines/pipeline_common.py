"""파이프라인 공용: 표 읽기, 그룹·대조군 제안, 설계 검사, 오류 형식.

API 프로세스(analysis.pipelines.pipeline_common 으로 import)와 격리된 작업(파이프라인 폴더를
sys.path 에 넣고 import pipeline_common) 양쪽에서 쓴다. 표준 라이브러리 + pandas/numpy 만 쓴다.
"""
from __future__ import annotations

import gzip
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

GROUP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\- ]{0,39}$")
CONTROL_WORDS = ("ctrl", "control", "con", "wt", "wildtype", "veh", "vehicle", "mock",
                 "dmso", "untreated", "pbs", "sham", "normal", "nc")
MAX_ROWS = 200_000


class CheckError(ValueError):
    """code 는 화면 문구 키다."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail



# ── 읽기 ──────────────────────────────────────────────────

def _open_text(path: Path):
    if path.suffix.lower() == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def _sniff_sep(path: Path) -> str:
    with _open_text(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            return "\t" if line.count("\t") >= line.count(",") else ","
    return ","


def read_table(path: str | Path, comment: str | None = "#") -> pd.DataFrame:
    """파일을 그대로 읽는다 (판정 전). 첫 줄이 머리글."""
    path = Path(path)
    name = path.name.lower()
    try:
        if name.endswith((".xlsx", ".xls")):
            df = pd.read_excel(path, sheet_name=0, nrows=MAX_ROWS + 1)
        else:
            sep = "," if name.endswith((".csv", ".csv.gz")) else _sniff_sep(path)
            df = pd.read_csv(path, sep=sep, comment=comment, low_memory=False, nrows=MAX_ROWS + 1)
    except Exception as e:  # 파서 오류 종류가 많다 — 사용자에게는 "읽을 수 없음" 하나로
        raise CheckError("unreadable", str(e)[:200]) from e
    if len(df) > MAX_ROWS:
        raise CheckError("too_many_rows", str(MAX_ROWS))
    return df



# ── 그룹 ──────────────────────────────────────────────────

def _valid_grouping(labels: list[str | None], n: int) -> bool:
    counts = Counter(labels)
    return (None not in counts and 2 <= len(counts) <= n // 2 and all(v >= 2 for v in counts.values())
            and all(GROUP_NAME_RE.match(g) for g in counts))


def suggest_groups(samples: list[str]) -> dict[str, str | None]:
    """샘플 이름에서 그룹을 제안한다. 확실하지 않으면 전부 None (사용자가 직접).

    후보: (1) 끝의 반복 번호를 뗀 이름 (Ctrl_1 → Ctrl), (2) 구분자(_ - . 공백)로 나눈 각 칸
    (Dex_N61311 → Dex). 그룹이 2개 이상·그룹마다 2개 이상으로 나뉘는 후보 가운데, 그룹 이름에 숫자가
    없는 것을 먼저, 그다음 이름이 짧은 것을 고른다 (세포주·환자 번호 칸은 숫자가 있어 뒤로 밀린다).
    batch 는 제안하지 않는다.
    """
    n = len(samples)
    cands: list[list[str | None]] = [[re.sub(r"[_\-. ]?(?:rep|r|s)?\d+$", "", str(s), flags=re.I) or None
                                      for s in samples]]
    parts = [re.split(r"[_\-. ]+", str(s)) for s in samples]
    width = min(len(p) for p in parts) if parts else 0
    if all(len(p) == width for p in parts):
        cands += [[p[i] or None for p in parts] for i in range(width)]
    valid = [c for c in cands if _valid_grouping(c, n)]
    if not valid:
        return {s: None for s in samples}
    best = min(valid, key=lambda c: (any(ch.isdigit() for g in c for ch in g),
                                     sum(len(g) for g in c) / n))
    return dict(zip(samples, best))


def suggest_control(groups: list[str]) -> str | None:
    for g in groups:
        tokens = re.split(r"[_\-. ]+", g.lower())
        if any(t in CONTROL_WORDS for t in tokens):
            return g
    return None


def validate_design(samples: list[str], groups: dict[str, str], batch: dict[str, str] | None,
                    comparisons: list[dict]) -> None:
    """설계 검사. groups 값이 빈 문자열인 샘플은 분석에서 뺀다."""
    unknown = [s for s in groups if s not in samples]
    if unknown:
        raise CheckError("unknown_samples", ", ".join(unknown[:5]))
    used = {s: g for s, g in groups.items() if g}
    if any(not GROUP_NAME_RE.match(g) for g in used.values()):
        raise CheckError("bad_group_name")
    n = Counter(used.values())
    if len(n) < 2:
        raise CheckError("need_two_groups")
    if any(v < 2 for v in n.values()):
        raise CheckError("need_replicates", ", ".join(g for g, v in n.items() if v < 2))
    if not comparisons:
        raise CheckError("no_comparison")
    for c in comparisons:
        if c.get("treat") not in n or c.get("control") not in n or c["treat"] == c["control"]:
            raise CheckError("bad_comparison")
    if batch:
        b = {s: batch.get(s, "") for s in used}
        if any(not v or not GROUP_NAME_RE.match(v) for v in b.values()):
            raise CheckError("batch_incomplete")
        if len(set(b.values())) < 2:
            raise CheckError("batch_single_level")
        # 설계 행렬이 full rank 인가 (batch 와 group 이 완전히 겹치면 효과를 나눌 수 없다)
        levels_g = sorted(n)
        levels_b = sorted(set(b.values()))
        rows = [[1.0] + [1.0 if b[s] == lb else 0.0 for lb in levels_b[1:]]
                + [1.0 if used[s] == lg else 0.0 for lg in levels_g[1:]] for s in used]
        if np.linalg.matrix_rank(np.array(rows)) < len(rows[0]):
            raise CheckError("batch_confounded")

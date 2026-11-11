"""RNA-seq count 표 읽기와 입력 판정.

API(화면의 "자동 확인")와 분석 작업(run.py) 양쪽이 이 파일 하나를 쓴다 — 판정이 어긋나지 않게.
표준 라이브러리 + pandas/numpy 만 쓴다(작업 환경 ./aenv 와 앱 환경 ./env 둘 다에 있다).

판정은 위에서부터 순서대로 하고, 하나라도 오류면 분석하지 않는다:
  1. featureCounts 형식: '#' 줄과 Chr/Start/End/Strand/Length 컬럼을 뺀다
  2. 컬럼 이름에 FPKM·RPKM·TPM·CPM·normalized·log·vst·rlog → 거부 (raw count 가 아님)
  3. 음수·빈 값 → 거부
  4. 최댓값 < 50 → log 척도로 보고 거부
  5. 모든 열 합이 100만 ±5% → TPM/CPM 으로 보고 거부
  6. 정수가 아닌 값이 1% 넘음 → 사용자가 "expected count(Salmon/RSEM)"라고 확인해야만 반올림해 진행
  7. (설계 검사) 그룹당 반복 2 이상, batch 와 group 이 겹치지 않음 — validate_design()
  8. 유전자 ID: Ensembl 버전 접미사 제거, ENSG → 사람·ENSMUSG → 마우스, 기호만 있으면 종을 묻는다,
     Excel 이 날짜로 바꾼 유전자 이름 경고, 중복 ID 는 합산(경고), 빈 ID 행은 버린다(경고)
  그 밖에: 숫자가 대부분인데 글자가 섞인 샘플 열은 조용히 빼지 않고 거부한다("1,234", "#VALUE!").
  컬럼 이름만 FPKM 등처럼 보이고 값은 정수면 경고만 한다(이름이 우연히 걸리는 경우 — 예: 유전자 TPM1).
  expected count 라고 확인해도, 열 합 중앙값이 20만 미만이면 FPKM·잘린 TPM 으로 보고 거부한다.
  행은 최대 MAX_ROWS 까지만 읽는다(API 프로세스에서 큰 파일·압축 폭탄으로 메모리를 다 쓰지 않게).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

try:  # API 프로세스
    from analysis.pipelines import pipeline_common as pc
except ImportError:  # 격리된 작업: 파이프라인 폴더만 읽을 수 있다
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import pipeline_common as pc

CountTableError = pc.CheckError
read_table = pc.read_table
suggest_groups = pc.suggest_groups
suggest_control = pc.suggest_control
validate_design = pc.validate_design
GROUP_NAME_RE = pc.GROUP_NAME_RE

FEATURECOUNTS_META = {"chr", "start", "end", "strand", "length"}
NORMALIZED_RE = re.compile(r"(?:^|[^a-z])(fpkm|rpkm|tpm|cpm|normali[sz]ed|log2?|vst|rlog)(?:$|[^a-z])", re.I)
EXCEL_DATE_RE = re.compile(r"^\d{1,2}-(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$", re.I)
ENS_VERSION_RE = re.compile(r"^(ENS[A-Z]*G\d+)\.\d+$")
MAX_SAMPLES = 200
MIN_EXPECTED_COLSUM = 2e5


# ── 판정 ──────────────────────────────────────────────────

def _strip_featurecounts(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    drop = [c for c in df.columns if str(c).strip().lower() in FEATURECOUNTS_META]
    return df.drop(columns=drop), [str(c) for c in drop]


def _is_count_col(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)


def _split_columns(df: pd.DataFrame) -> tuple[str, list[str], list[str]]:
    """(유전자 ID 컬럼, 샘플 컬럼들, 버린 글자 컬럼들)."""
    if df.shape[1] < 2:
        raise CountTableError("too_few_columns")
    first = df.columns[0]
    if _is_count_col(df[first]):
        # 숫자 ID(Entrez 등): 이름이 ID 처럼 보이고 값이 서로 다른 정수일 때만 ID 로 본다
        name = str(first).lower()
        col = df[first]
        if (re.search(r"id|gene|entrez|name|symbol", name) and col.notna().all()
                and (col == col.round()).all() and col.is_unique):
            df[first] = col.astype("int64").astype(str)
        else:
            raise CountTableError("no_gene_column")
    samples, dropped, mixed = [], [], []
    for c in df.columns[1:]:
        col = df[c]
        if _is_count_col(col):
            samples.append(c)
        elif pd.api.types.is_bool_dtype(col):
            dropped.append(str(c))
        else:
            num = pd.to_numeric(col.astype(str).str.replace(",", "", regex=False).str.strip(),
                                errors="coerce")
            if len(col) and num.notna().mean() >= 0.9:
                mixed.append(str(c))  # 숫자가 대부분 — 몇 칸만 글자("1,234", "#VALUE!")
            else:
                dropped.append(str(c))
    if mixed:
        raise CountTableError("non_numeric_sample", ", ".join(mixed[:5]))
    return first, samples, dropped


def _species_from_ids(ids: pd.Series) -> tuple[str, str | None]:
    """(ID 종류, 종 추정). 종을 확신할 수 없으면 None."""
    s = ids.astype(str)
    human = s.str.match(r"^ENSG\d+").mean()
    mouse = s.str.match(r"^ENSMUSG\d+").mean()
    if human > 0.5:
        return "ensembl", "human"
    if mouse > 0.5:
        return "ensembl", "mouse"
    return "symbol", None


def inspect(path: str | Path, expected_counts: bool = False) -> dict:
    """화면용 판정 결과. 오류가 있으면 errors 에 코드가 들어간다(예외를 내지 않는다)."""
    errors: list[str] = []
    warnings: list[str] = []
    info: dict = {}
    try:
        counts, meta = load_counts(path, expected_counts=expected_counts, collect=warnings)
        info.update(meta)
    except CountTableError as e:
        errors.append(e.code)
        info["detail"] = e.detail
        return {"ok": False, "errors": errors, "warnings": warnings, "info": info,
                "group_suggestion": {}, "control_suggestion": None}
    samples = list(counts.columns)
    sugg = suggest_groups(samples)
    groups = sorted({g for g in sugg.values() if g})
    return {"ok": True, "errors": errors, "warnings": warnings, "info": info,
            "group_suggestion": sugg, "control_suggestion": suggest_control(groups)}


def load_counts(path: str | Path, expected_counts: bool = False,
                collect: list[str] | None = None) -> tuple[pd.DataFrame, dict]:
    """판정을 통과한 count 행렬(유전자 × 샘플, 정수)과 정보. 오류는 CountTableError."""
    warn = collect if collect is not None else []
    df = read_table(path)
    df, fc_dropped = _strip_featurecounts(df)
    gene_col, samples, dropped = _split_columns(df)
    if len(samples) < 4:
        raise CountTableError("too_few_samples", str(len(samples)))
    if len(samples) > MAX_SAMPLES:
        raise CountTableError("too_many_samples", str(len(samples)))

    bad_names = [str(c) for c in samples if NORMALIZED_RE.search(str(c))]

    values = df[samples].apply(pd.to_numeric, errors="coerce")
    if values.isna().any().any():
        raise CountTableError("missing_values")
    arr = values.to_numpy(dtype=float)
    if (arr < 0).any():
        raise CountTableError("negative_values")
    if arr.max() < 50:
        raise CountTableError("log_scale", f"max={arr.max():.2f}")
    col_sums = arr.sum(axis=0)
    if np.all(np.abs(col_sums - 1e6) <= 5e4):
        raise CountTableError("tpm_like")
    frac_nonint = float(np.mean(np.abs(arr - np.round(arr)) > 1e-6))
    if bad_names:
        if frac_nonint > 0.01:
            raise CountTableError("normalized_values", ", ".join(bad_names[:5]))
        warn.append("names_look_normalized")  # 값은 정수 — 이름만 우연히 걸린 것으로 본다
    value_kind = "integer"
    if frac_nonint > 0.01:
        if not expected_counts:
            raise CountTableError("not_integer", f"{frac_nonint:.0%}")
        if float(np.median(col_sums)) < MIN_EXPECTED_COLSUM:
            # 추정 count 의 열 합은 라이브러리 크기(보통 수백만)다. 작으면 FPKM·일부만 남긴 TPM 이다
            raise CountTableError("looks_normalized_small_sums", f"{np.median(col_sums):.0f}")
        value_kind = "expected_counts_rounded"
        warn.append("rounded_expected_counts")

    raw_ids = df[gene_col]
    blank = raw_ids.isna() | raw_ids.astype(str).str.strip().isin(["", "nan", "NaN", "None"])
    if blank.any():
        warn.append("blank_ids_dropped")
        df = df.loc[~blank.to_numpy()]
        arr = arr[~blank.to_numpy()]
    ids = df[gene_col].astype(str).str.strip()
    ids = ids.str.replace(ENS_VERSION_RE, r"\1", regex=True)
    id_type, species = _species_from_ids(ids)
    if id_type == "symbol" and ids.str.match(EXCEL_DATE_RE).any():
        warn.append("excel_dates")
    counts = pd.DataFrame(np.round(arr).astype(np.int64), columns=[str(c) for c in samples])
    counts.index = ids.to_numpy()
    if counts.index.duplicated().any():
        n_dup = int(counts.index.duplicated().sum())
        counts = counts.groupby(level=0, sort=False).sum()
        warn.append("duplicates_summed")
    else:
        n_dup = 0
    counts.index.name = "gene"
    meta = {"n_genes": int(counts.shape[0]), "n_samples": int(counts.shape[1]),
            "samples": list(counts.columns), "gene_column": str(gene_col),
            "id_type": id_type, "species_guess": species, "value_kind": value_kind,
            "dropped_columns": fc_dropped + dropped, "duplicates_summed": n_dup,
            "featurecounts": bool(fc_dropped)}
    return counts, meta



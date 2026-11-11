"""단백질 intensity 표 읽기와 입력 판정.

API(화면의 "자동 확인")와 분석 작업(run.py) 양쪽이 이 파일 하나를 쓴다.

형식
  - MaxQuant proteinGroups.txt: "Protein IDs" + "LFQ intensity <샘플>" 또는 "Intensity <샘플>" 열.
    Reverse·Potential contaminant·Only identified by site 가 "+" 인 행을 뺀다.
    LFQ 가 있으면 LFQ, 없으면 Intensity (경고).
  - 일반 표(DIA-NN pg_matrix 포함): 첫 글자 열 = ID, 숫자 열 = 샘플. "Genes"·"Gene names" 열이 있으면
    표시용 유전자 이름으로 쓴다. 샘플 이름이 파일 경로면 파일 이름만 남긴다.

판정 (오류면 분석하지 않는다)
  1. 샘플 4개 이상, 단백질 50개 이상(정리 후)
  2. 0 은 "측정 안 됨"(결측)으로 바꾼다
  3. 척도는 샘플 열마다 따로 본다 — log2 intensity(중앙값 10~45, 최대 50 이하), 원래 intensity(중앙값 100 초과).
     둘이 섞이면 mixed_scales, 어느 쪽도 아니면(비율·log10 등) ambiguous_scale 로 멈춘다
  4. 일반 표에서 이름이 주석처럼 보이는 숫자 열(Peptides, Coverage, Length, Score, q-value …)과
     값이 하나도 없는 열은 샘플로 보지 않는다. 숫자에 글자가 섞인 샘플 열은 거부
  5. SILAC·TMT(Ratio H/L, Reporter intensity) 표는 지원하지 않는다
  6. ID·유전자 이름의 빈 값은 pandas 판과 상관없이 같은 방식으로 처리한다(fillna 먼저)
정보: species_guess (GO 용 종 선택의 기본값) — FASTA 헤더·ID 의 OS=Homo sapiens / _HUMAN (마우스도 같게),
  없으면 유전자 기호 꼴(사람 ACTB, 마우스 Actb). 유전자 이름 열이 없으면 기호로는 추정하지 않는다.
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

CheckError = pc.CheckError
suggest_groups = pc.suggest_groups
suggest_control = pc.suggest_control
validate_design = pc.validate_design

MQ_FILTERS = ("Reverse", "Potential contaminant", "Only identified by site")
MQ_ALIASES = {"Potential contaminant": ("Potential contaminant", "Contaminant")}  # 1.5 이전은 "Contaminant"
ANNOT_RE = re.compile(r"(peptide|coverage|length|score|q[ ._-]?val|^pep$|spectral|razor|unique|weight|^mw\b|"
                      r"sequence|count|ratio|difference|p[ ._-]?val|fdr|t[ ._-]?test|significan|charge|"
                      r"position|number|^#|^id$|^ids?\b)", re.I)
NA_TOKENS = ["", "NaN", "nan", "NA", "N/A", "Filtered", "None"]
MIN_PROTEINS = 50
SPECIES_TAGS = {"human": re.compile(r"OS=Homo sapiens|_HUMAN\b"), "mouse": re.compile(r"OS=Mus musculus|_MOUSE\b")}
SYM_HUMAN = re.compile(r"^(?=.*[A-Z])[A-Z0-9-]+$")
SYM_MOUSE = re.compile(r"^[A-Z][a-z0-9-]*[a-z][a-z0-9-]*$")
MAX_SAMPLES = 200


def _clean_sample(name: str) -> str:
    """DIA-NN 처럼 샘플 이름이 파일 경로면 파일 이름(확장자 제외)만 남긴다."""
    base = re.split(r"[\\/]", str(name))[-1]
    return re.sub(r"\.(raw|d|wiff|mzml|dia|mzxml)$", "", base, flags=re.I) or str(name)


def _is_num(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)


def _text(s: pd.Series) -> pd.Series:
    """빈 값을 "" 로 먼저 바꾼 뒤 글자로 — pandas 2 는 NaN 을 "nan" 으로, 3 은 결측으로 남기기 때문."""
    return s.astype(object).where(s.notna(), "").astype(str).str.strip()


def _guess_species(df: pd.DataFrame, genes: pd.Series | None) -> str | None:
    """종 추정 (화면 기본값일 뿐 — 작업은 ID 연결률로 다시 거른다). 모르면 None."""
    text_cols = [c for c in df.columns if str(c) in ("Fasta headers", "Protein IDs", "Majority protein IDs",
                                                     "Protein names", "Protein.Names", "Protein.Ids",
                                                     "Protein.Group")] or [df.columns[0]]
    hits = {}
    for sp, rx in SPECIES_TAGS.items():
        hits[sp] = int(sum(_text(df[c]).str.contains(rx).sum() for c in text_cols))
    total = sum(hits.values())
    if total >= 10:
        best = max(hits, key=hits.get)
        if hits[best] >= 0.8 * total:
            return best
    if genes is None:
        return None
    sym = genes.str.split(";").str[0].str.strip()
    sym = sym[sym != ""]
    if len(sym) < 50:
        return None
    if sym.str.match(SYM_HUMAN).mean() >= 0.8:
        return "human"
    if sym.str.match(SYM_MOUSE).mean() >= 0.8:
        return "mouse"
    return None


def _maxquant(df: pd.DataFrame, warn: list[str]) -> tuple[pd.DataFrame, pd.Series, pd.Series, dict]:
    if any(str(c).startswith(("Ratio H/L", "Ratio M/L", "Reporter intensity")) for c in df.columns):
        raise CheckError("unsupported_labeling")
    label = re.compile(r"^(LFQ intensity|Intensity) [LMH]( |$)")  # SILAC 채널 합계 열
    lfq = [c for c in df.columns if str(c).startswith("LFQ intensity ") and not label.match(str(c))]
    raw = [c for c in df.columns if str(c).startswith("Intensity ") and not label.match(str(c))]
    if lfq:
        cols, prefix, kind = lfq, "LFQ intensity ", "LFQ intensity"
    elif raw:
        cols, prefix, kind = raw, "Intensity ", "Intensity"
        warn.append("intensity_not_lfq")
    else:
        raise CheckError("no_intensity_columns")
    removed = {}
    keep = pd.Series(True, index=df.index)
    missing_filters = []
    for col in MQ_FILTERS:
        src = next((c for c in MQ_ALIASES.get(col, (col,)) if c in df.columns), None)
        if src is not None:
            hit = _text(df[src]) == "+"
            removed[col] = int((hit & keep).sum())
            keep &= ~hit
        else:
            missing_filters.append(col)
    if missing_filters:
        warn.append("contaminant_filter_unavailable")  # "0개 뺌"과 구분: 열이 없어 거르지 못했다
    df = df[keep]
    ids = _text(df["Protein IDs"])
    genes = _text(df["Gene names"]) if "Gene names" in df.columns else ids
    values = df[cols].copy()
    values.columns = [str(c)[len(prefix):] for c in cols]
    return values, ids, genes, {"format": "maxquant", "value_kind": kind, "removed": removed,
                                "missing_filters": missing_filters,
                                "species_guess": _guess_species(df, genes if "Gene names" in df.columns else None)}


def _generic(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series, pd.Series, dict]:
    first = df.columns[0]
    if _is_num(df[first]):
        raise CheckError("no_id_column")
    gene_col = next((c for c in df.columns if str(c).lower() in ("genes", "gene names", "gene", "gene_name",
                                                                  "gene name", "symbol")), None)
    samples, mixed, dropped = [], [], []
    for c in df.columns[1:]:
        col = df[c]
        text = _text(col)
        na_token = text.isin(NA_TOKENS)
        if na_token.all() or c == gene_col:
            dropped.append(str(c))  # 값이 하나도 없는 열, 유전자 이름 열
            continue
        if ANNOT_RE.search(str(c)):
            dropped.append(str(c))  # 주석 열 (Peptides, Coverage, Score …)
            continue
        if pd.api.types.is_bool_dtype(col):
            dropped.append(str(c))
            continue
        strict = pd.to_numeric(text, errors="coerce")  # 쉼표 등은 숫자로 보지 않는다
        if (strict.notna() | na_token).all():
            samples.append(c)  # 숫자 열 (빈칸 표시 "NA" 등은 허용)
            continue
        filled = ~na_token
        loose = pd.to_numeric(text[filled].str.replace(",", "", regex=False), errors="coerce")
        if filled.sum() and loose.notna().mean() >= 0.9:
            mixed.append(str(c))  # 비어 있지 않은 칸 대부분이 숫자 — 몇 칸만 글자("1,234")
        else:
            dropped.append(str(c))
    if mixed:
        raise CheckError("non_numeric_sample", ", ".join(mixed[:5]))
    values = df[samples].apply(lambda s: pd.to_numeric(_text(s), errors="coerce"))
    values.columns = [_clean_sample(c) for c in samples]
    if values.columns.duplicated().any():
        values.columns = [str(c) for c in samples]
    ids = _text(df[first])
    genes = _text(df[gene_col]) if gene_col is not None else ids
    return values, ids, genes, {"format": "matrix", "value_kind": "intensity",
                                "dropped_columns": dropped, "gene_column": str(gene_col) if gene_col else None,
                                "species_guess": _guess_species(df, genes if gene_col is not None else None)}


def load_intensities(path: str | Path, collect: list[str] | None = None) -> tuple[pd.DataFrame, dict]:
    """판정을 통과한 log2 intensity 행렬(단백질 × 샘플, 결측은 NaN)과 정보. 오류는 CheckError.

    행 이름은 단백질 ID, meta["genes"] 는 같은 순서의 표시용 유전자 이름.
    """
    warn = collect if collect is not None else []
    df = pc.read_table(path, comment=None)
    if df.shape[1] < 2:
        raise CheckError("too_few_columns")
    is_mq = "Protein IDs" in df.columns and any(
        str(c).startswith(("LFQ intensity ", "Intensity ")) for c in df.columns)
    values, ids, genes, meta = _maxquant(df, warn) if is_mq else _generic(df)
    n_samples = values.shape[1]
    if n_samples < 4:
        raise CheckError("too_few_samples", str(n_samples))
    if n_samples > MAX_SAMPLES:
        raise CheckError("too_many_samples", str(n_samples))

    blank = ids.isin(NA_TOKENS[:1]).to_numpy()
    if blank.any():
        warn.append("blank_ids_dropped")
    arr = values.to_numpy(dtype=float)[~blank]
    ids, genes = ids[~blank], genes[~blank]

    arr[arr == 0] = np.nan  # 0 = 측정 안 됨
    if np.isnan(arr).all():
        raise CheckError("no_values")
    scales = []
    for j in range(arr.shape[1]):
        col = arr[:, j][~np.isnan(arr[:, j])]
        if col.size == 0:
            scales.append("empty")
            continue
        med = float(np.median(col))
        if 10 <= med <= 45 and col.max() <= 50:
            scales.append("log2")
        elif med > 100:
            scales.append("raw")
        else:
            scales.append("unknown")
    kinds = {k for k in scales if k != "empty"}
    if "unknown" in kinds:
        bad = [str(values.columns[j]) for j, k in enumerate(scales) if k == "unknown"]
        raise CheckError("ambiguous_scale", ", ".join(bad[:5]))
    if kinds == {"log2", "raw"}:
        raise CheckError("mixed_scales")
    already_log = kinds == {"log2"}
    if already_log:
        warn.append("already_log2")
        log2 = arr
    else:
        if (arr[~np.isnan(arr)] < 0).any():
            raise CheckError("negative_values")
        obs = arr[~np.isnan(arr)]
        if np.all(obs == np.round(obs)) and obs.max() < 1e5:
            warn.append("looks_like_counts")  # 정수이고 작다 — count 표를 올린 것 아닌지
        log2 = np.log2(arr)
    all_missing = np.isnan(log2).all(axis=1)
    log2, ids, genes = log2[~all_missing], ids[~all_missing], genes[~all_missing]
    if log2.shape[0] < MIN_PROTEINS:
        raise CheckError("too_few_proteins", str(log2.shape[0]))

    mat = pd.DataFrame(log2, columns=[str(c) for c in values.columns])
    names = list(ids.to_numpy())
    if len(set(names)) != len(names):
        warn.append("duplicate_ids_renamed")
        seen: set[str] = set()
        uniq = []
        for n in names:  # 이름을 바꾼 결과가 다른 원래 이름과 겹치지 않을 때까지 번호를 올린다
            cand, k = n, 1
            while cand in seen:
                cand, k = f"{n}#{k}", k + 1
            seen.add(cand)
            uniq.append(cand)
        names = uniq
    mat.index = names
    mat.index.name = "protein"
    missing = float(np.isnan(log2).mean())
    meta.update({"n_proteins": int(mat.shape[0]), "n_samples": int(mat.shape[1]),
                 "samples": list(mat.columns), "already_log2": already_log,
                 "missing_fraction": round(missing, 4),
                 "genes": [g if g else i for g, i in zip(genes.to_numpy(), mat.index)]})
    return mat, meta


def inspect(path: str | Path) -> dict:
    """화면용 판정 결과. 예외를 내지 않는다."""
    warnings: list[str] = []
    try:
        mat, meta = load_intensities(path, collect=warnings)
    except CheckError as e:
        return {"ok": False, "errors": [e.code], "warnings": warnings, "info": {"detail": e.detail},
                "group_suggestion": {}, "control_suggestion": None}
    meta.pop("genes", None)
    sugg = suggest_groups(list(mat.columns))
    groups = sorted({g for g in sugg.values() if g})
    return {"ok": True, "errors": [], "warnings": warnings, "info": meta,
            "group_suggestion": sugg, "control_suggestion": suggest_control(groups)}

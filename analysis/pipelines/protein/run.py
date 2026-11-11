"""단백질 exp/DEP 파이프라인 — 입력 판정 → limma.R → 요약·Excel·Methods.

    <aenv>/bin/python run.py <작업 폴더>

실패하면 stderr 에 "[pipeline-error] <코드>" 를 남기고 2 로 끝난다.
"""
import json
import math
import os
import re
import subprocess
import sys
import time

import pandas as pd

from detect import CheckError, load_intensities, validate_design

job = sys.argv[1]
P = json.load(open(os.path.join(job, "params.json"), encoding="utf-8"))
p = P["params"]
work = P["work_dir"]
out = os.path.join(work, "results")


def progress(step: str, frac: float) -> None:
    with open(os.path.join(work, "progress.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"step": step, "frac": frac, "t": time.time()}) + "\n")


def fail(code: str, detail: str = "") -> None:
    sys.stderr.write(f"[pipeline-error] {code}\n{detail}\n")
    sys.exit(2)


def safe(x: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", x)


def excel_safe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in df.columns:
        if df[col].dtype == object or str(df[col].dtype).startswith("str"):
            df[col] = df[col].map(lambda v: "'" + v if isinstance(v, str) and v[:1] in "=+-@" else v)
    return df


progress("read", 0.05)
warnings: list[str] = []
try:
    mat, meta = load_intensities(P["input_path"], collect=warnings)
    validate_design(list(mat.columns), p["groups"], p.get("batch"), p["comparisons"])
except CheckError as e:
    fail(e.code, e.detail)

used = [s for s in mat.columns if p["groups"].get(s)]
# 표시용 유전자 이름은 별도 파일로 (단백질 ID 순서와 같게)
info = pd.DataFrame({"protein": mat.index, "gene": meta.pop("genes")})
info.to_csv(os.path.join(work, "protein_info.tsv"), sep="\t", index=False)
mat[used].to_csv(os.path.join(work, "intensity.tsv"), sep="\t", na_rep="")
cols = {"group": [p["groups"][s] for s in used]}
if p.get("batch"):
    cols["batch"] = [p["batch"][s] for s in used]
pd.DataFrame(cols, index=pd.Index(used, name="sample")).to_csv(os.path.join(work, "coldata.tsv"), sep="\t")
tags = [f"{i + 1}_{safe(c['treat'])}_vs_{safe(c['control'])}" for i, c in enumerate(p["comparisons"])]
with open(os.path.join(work, "comparisons.json"), "w", encoding="utf-8") as f:
    json.dump([{**c, "tag": t} for c, t in zip(p["comparisons"], tags)], f)

progress("limma", 0.15)
rscript = os.path.join(os.path.dirname(sys.executable), "Rscript")
r = subprocess.run([rscript, os.path.join(os.path.dirname(os.path.abspath(__file__)), "limma.R"), job])
if r.returncode < 0 or r.returncode == 137:
    fail("killed_memory_suspected", f"Rscript signal {r.returncode}")
if r.returncode == 2:
    sys.exit(2)  # R 이 이미 [pipeline-error] 코드를 남겼다 — 덮어쓰지 않는다
if r.returncode != 0:
    fail("limma_failed", f"Rscript exited {r.returncode}")

progress("report", 0.92)
ver = json.load(open(os.path.join(work, "versions.json"), encoding="utf-8"))
groups = {g: sorted(s for s in used if p["groups"][s] == g) for g in sorted(set(cols["group"]))}
summary = {"meta": meta, "warnings": warnings, "groups": groups,
           "versions": {k: v for k, v in ver.items() if k != "comparisons"},
           "params": {**{k: p[k] for k in ("padj", "lfc", "min_valid_frac", "impute_q", "seed")},
                      "species": p.get("species")},
           "comparisons": []}
sheets: dict[str, pd.DataFrame] = {}
GO_TEXT = {"done": "done (see GO sheet)", "no_terms": "no significantly over-represented process",
           "skipped_too_few_genes": "not run: fewer than 10 significant genes matched",
           "id_unmapped": "not run: fewer than half of the protein IDs matched the species database",
           "skipped_no_species": "not run: no species chosen", "failed": "failed (see the run log)"}
KEY_TEXT = {"SYMBOL": "gene symbol", "UNIPROT": "UniProt accession (converted to Entrez Gene ID)"}
SKEW_THRESHOLD = 0.3  # |최빈값| 이 이 이상이면 정규화 기준이 치우쳤을 수 있다고 알린다


def _skew(v: dict) -> dict:
    """정규화 점검 결과. 점검을 못 했으면(실측 단백질 100개 미만) 'skipped' 로 남겨 '문제없음'과 구분한다."""
    m, n = v.get("logfc_mode"), int(v.get("n_mode") or 0)
    if not isinstance(m, (int, float)) or m != m:
        return {"logfc_mode": None, "normalization_skew": False, "normalization_check": "skipped",
                "n_mode_proteins": n}
    skew = abs(m) >= SKEW_THRESHOLD
    return {"logfc_mode": round(float(m), 2), "normalization_skew": skew,
            "normalization_check": "skewed" if skew else "ok", "n_mode_proteins": n}


show = ["protein", "gene", "logFC", "adj.P.Val", "imputation_driven"]
for i, (c, tag) in enumerate(zip(p["comparisons"], tags)):
    dep = pd.read_csv(os.path.join(out, f"dep_{tag}.tsv"), sep="\t", keep_default_na=False,
                      na_values=[""])
    sig = dep[dep["significant"]]
    drv = sig["imputation_driven"].astype(bool)
    meas = sig[~drv]
    # 상위 표는 측정 기반만 — 대체값 의존 단백질은 MinProb 값 때문에 fold change 가 늘 맨 위로 온다
    up = meas[meas["direction"] == "up"].sort_values("logFC", ascending=False)
    down = meas[meas["direction"] == "down"].sort_values("logFC")
    only = sig[drv].sort_values("adj.P.Val")
    vc = (ver.get("comparisons") or {}).get(tag) or {}
    go_path = os.path.join(out, f"go_{tag}.tsv")
    go = (pd.read_csv(go_path, sep="\t") if os.path.exists(go_path) and os.path.getsize(go_path) > 1
          else pd.DataFrame())
    summary["comparisons"].append({
        "treat": c["treat"], "control": c["control"], "tag": tag,
        "n_up": int((sig["direction"] == "up").sum()), "n_down": int((sig["direction"] == "down").sum()),
        "n_up_measured": int(len(up)), "n_down_measured": int(len(down)),
        "n_tested": int(ver.get("n_tested") or 0),
        "n_sig_imputation_driven": int(drv.sum()),
        **_skew(vc),
        "go_status": vc.get("go") or "skipped_no_species", "go_id_map_rate": vc.get("go_id_map_rate"),
        "go_keytype": vc.get("go_keytype"), "go_n_genes": vc.get("go_n_genes"),
        "go_n_universe": vc.get("go_n_universe"),
        "go_top": go.head(5)[["Description", "p.adjust", "Count"]].to_dict("records") if len(go) else [],
        "top_up": up.head(10)[show].to_dict("records"), "top_down": down.head(10)[show].to_dict("records"),
        "imputation_driven": only.head(20)[show].to_dict("records")})
    sheets[f"{i + 1} DEP {c['treat']} vs {c['control']}"[:31]] = dep
    if len(go):
        sheets[f"{i + 1} GO {c['treat']} vs {c['control']}"[:31]] = go

progress("excel", 0.95)
norm = pd.read_csv(os.path.join(out, "expression_normalized.tsv"), sep="\t", keep_default_na=False, na_values=[""])
imp = pd.read_csv(os.path.join(out, "expression_imputed.tsv"), sep="\t", keep_default_na=False, na_values=[""])
with pd.ExcelWriter(os.path.join(out, "results.xlsx"), engine="openpyxl") as xw:
    rows = [("Analysis", "Proteomics differential abundance (limma)"),
            ("Input format", meta["format"]), ("Values", meta["value_kind"]),
            ("Proteins in input", meta["n_proteins"]), ("Proteins tested (after valid-value filter)", ver.get("n_tested")),
            ("Significance", f"adj.P < {p['padj']} and |log2FC| >= {p['lfc']}"),
            ("Imputation-driven", "one group of the comparison is >= 50% imputed — interpret with care")]
    for item in summary["comparisons"]:
        rows.append((f"{item['treat']} vs {item['control']}",
                     f"up {item['n_up']}, down {item['n_down']} (relative to {item['control']}); "
                     f"{item['n_sig_imputation_driven']} of these imputation-driven"))
        if item.get("normalization_check") == "skipped":
            rows.append((f"{item['treat']} vs {item['control']} — normalization check",
                         f"not run: only {item['n_mode_proteins']} proteins measured in both groups (100 needed)"))
        if item.get("normalization_skew"):
            rows.append((f"{item['treat']} vs {item['control']} — normalization check",
                         f"log2FC of fully measured proteins peaks at {item['logfc_mode']:.2f} instead of ~0: many proteins "
                         f"may change in one direction, so median normalization can shift unchanged proteins"))
        rows.append((f"{item['treat']} vs {item['control']} — GO", GO_TEXT.get(item["go_status"], item["go_status"])
                     + (f" (genes matched: {item['go_id_map_rate']:.0%}, by {item['go_keytype']})"
                        if isinstance(item.get("go_id_map_rate"), (int, float)) else "")))
    excel_safe(pd.DataFrame(rows, columns=["item", "value"])).to_excel(xw, sheet_name="Summary", index=False)
    for name, df in sheets.items():
        excel_safe(df).to_excel(xw, sheet_name=re.sub(r"[\[\]:*?/\\]", "_", name), index=False)
    excel_safe(norm).to_excel(xw, sheet_name="Expression (normalized)", index=False)
    excel_safe(imp).to_excel(xw, sheet_name="Expression (imputed)", index=False)

groups_txt = "; ".join(f"{g} (n={len(s)})" for g, s in groups.items())
need = ", ".join(f"{g}: {math.ceil(p['min_valid_frac'] * len(s) - 1e-9)} of {len(s)}" for g, s in groups.items())
removed = meta.get("removed") or {}
methods = (
    (f"Protein groups from MaxQuant ({meta['value_kind']}) were filtered to remove "
     + ", ".join(f"{k.lower()} ({v})" for k, v in removed.items()) + " entries. "
     if meta["format"] == "maxquant" else "")
    + ("Intensities were provided on a log2 scale. " if meta.get("already_log2")
       else "Zero intensities were treated as missing and values were log2-transformed. ")
    + f"Proteins quantified in at least {round(p['min_valid_frac'] * 100)}% of samples in at least one group "
    f"({need}) were retained ({ver.get('n_tested')} of {meta['n_proteins']}). Samples were grouped as "
    f"{groups_txt}. Log2 intensities were median-normalized, and remaining missing values were imputed "
    f"from a down-shifted distribution (MinProb, q = {p['impute_q']}; imputeLCMD v{ver.get('imputeLCMD')}; "
    f"random seed {p['seed']}). Differential abundance was tested with limma (v{ver.get('limma')}; "
    f"{ver.get('R')}) using a linear model "
    + ("with batch as a covariate " if p.get("batch") else "")
    + f"and empirical Bayes moderation with an intensity trend; p-values were adjusted with the "
    f"Benjamini-Hochberg method. Proteins with adjusted p < {p['padj']} and |log2 fold change| >= {p['lfc']} "
    f"were considered differentially abundant. Proteins for which either compared group was at least 50% "
    f"imputed were flagged as imputation-driven."
    + (f" Gene Ontology biological process over-representation of significant proteins was tested with "
       f"clusterProfiler (v{ver.get('clusterProfiler')}; {'org.Mm.eg.db' if p.get('species') == 'mouse' else 'org.Hs.eg.db'} "
       f"v{ver.get('OrgDb')}) against all tested proteins as the background, matching proteins to genes by "
       f"{' / '.join(sorted({KEY_TEXT.get(c['go_keytype'], c['go_keytype']) for c in summary['comparisons'] if c.get('go_keytype')}) or ['gene symbol'])}"
       f" (Benjamini-Hochberg adjusted p < 0.05, q < 0.2; only when at least 10 significant genes were matched)."
       if any(c["go_status"] in ("done", "no_terms") for c in summary["comparisons"]) else "")
)
summary["methods"] = methods
with open(os.path.join(out, "methods.txt"), "w", encoding="utf-8") as f:
    f.write(methods + "\n")
with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
progress("done", 1.0)

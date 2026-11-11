"""RNA-seq DEG 파이프라인 — 입력 판정 → DESeq2(deseq2.R) → 요약·Excel·Methods.

    <aenv>/bin/python run.py <작업 폴더>

실패하면 stderr 에 "[pipeline-error] <코드>" 를 남기고 2 로 끝난다(runner 가 코드를 화면 문구로 바꾼다).
"""
import json
import os
import re
import subprocess
import sys
import time

from detect import CountTableError, load_counts, validate_design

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


def tag_of(i: int, c: dict) -> str:
    """비교별 파일 이름. 번호를 붙여 "A B"/"A_B" 처럼 정리 후 같아지는 이름도 겹치지 않게 한다."""
    return f"{i + 1}_{safe(c['treat'])}_vs_{safe(c['control'])}"


def excel_safe(df):
    """Excel 이 수식으로 읽는 값(=, +, -, @ 로 시작하는 글자)을 글자로 남긴다."""
    df = df.copy()
    for col in df.columns:
        if df[col].dtype == object or str(df[col].dtype).startswith("str"):
            df[col] = df[col].map(lambda v: "'" + v if isinstance(v, str) and v[:1] in "=+-@" else v)
    return df


progress("read", 0.05)
warnings: list[str] = []
try:
    counts, meta = load_counts(P["input_path"], expected_counts=p["expected_counts"], collect=warnings)
    validate_design(list(counts.columns), p["groups"], p.get("batch"), p["comparisons"])
except CountTableError as e:
    fail(e.code, e.detail)
if meta["species_guess"] and meta["species_guess"] != p["species"]:
    fail("species_mismatch", f"ids look {meta['species_guess']}, chosen {p['species']}")

used = [s for s in counts.columns if p["groups"].get(s)]
counts = counts[used]
counts.to_csv(os.path.join(work, "counts.tsv"), sep="\t")
cols = {"group": [p["groups"][s] for s in used]}
if p.get("batch"):
    cols["batch"] = [p["batch"][s] for s in used]
import pandas as pd  # noqa: E402  (detect 가 이미 불러온다)
pd.DataFrame(cols, index=pd.Index(used, name="sample")).to_csv(os.path.join(work, "coldata.tsv"), sep="\t")
tags = [tag_of(i, c) for i, c in enumerate(p["comparisons"])]
with open(os.path.join(work, "analysis.json"), "w", encoding="utf-8") as f:
    json.dump({"id_type": meta["id_type"], "species": p["species"]}, f)
# R 은 params.json 의 comparisons 에 tag 가 없으므로 여기서 붙인 목록을 따로 넘긴다
with open(os.path.join(work, "comparisons.json"), "w", encoding="utf-8") as f:
    json.dump([{**c, "tag": t} for c, t in zip(p["comparisons"], tags)], f)

progress("deseq2", 0.15)
rscript = os.path.join(os.path.dirname(sys.executable), "Rscript")
r = subprocess.run([rscript, os.path.join(os.path.dirname(os.path.abspath(__file__)), "deseq2.R"), job])
if r.returncode < 0 or r.returncode == 137:
    fail("killed_memory_suspected", f"Rscript signal {r.returncode}")  # cgroup OOM 은 SIGKILL
if r.returncode != 0:
    fail("deseq2_failed", f"Rscript exited {r.returncode}")

progress("report", 0.92)
ver = json.load(open(os.path.join(work, "versions.json"), encoding="utf-8"))
summary = {"meta": meta, "warnings": warnings, "versions": {k: v for k, v in ver.items() if k != "comparisons"},
           "params": {k: p[k] for k in ("padj", "lfc", "min_count", "species", "expected_counts")},
           "groups": {g: sorted(s for s in used if p["groups"][s] == g) for g in sorted(set(cols["group"]))},
           "comparisons": []}
sheets: dict[str, pd.DataFrame] = {}
n_tested = int(ver.get("n_tested") or 0)
for i, (c, tag) in enumerate(zip(p["comparisons"], tags)):
    deg = pd.read_csv(os.path.join(out, f"deg_{tag}.tsv"), sep="\t")
    sig = deg[deg["significant"]]
    # "많이 증가·감소한 유전자"는 축소 fold change(ashr) 크기 순 — 발현이 낮아 부풀려진 값을 피한다
    up = sig[sig["direction"] == "up"].sort_values("log2FC_shrunk", ascending=False)
    down = sig[sig["direction"] == "down"].sort_values("log2FC_shrunk", ascending=True)
    show = ["gene", "log2FC_shrunk", "log2FoldChange", "padj"]
    go_path = os.path.join(out, f"go_{tag}.tsv")
    go = pd.read_csv(go_path, sep="\t") if os.path.exists(go_path) and os.path.getsize(go_path) > 1 else pd.DataFrame()
    item = {"treat": c["treat"], "control": c["control"], "tag": tag,
            "n_up": int((sig["direction"] == "up").sum()), "n_down": int((sig["direction"] == "down").sum()),
            "n_tested": n_tested,
            "top_up": up.head(10)[show].to_dict("records"),
            "top_down": down.head(10)[show].to_dict("records"),
            "go_status": ver["comparisons"][tag]["go"],
            "go_top": go.head(5)[["Description", "p.adjust", "Count"]].to_dict("records") if len(go) else []}
    summary["comparisons"].append(item)
    sheets[f"{i + 1} DEG {c['treat']} vs {c['control']}"[:31]] = deg
    if len(go):
        sheets[f"{i + 1} GO {c['treat']} vs {c['control']}"[:31]] = go

progress("excel", 0.95)
norm = pd.read_csv(os.path.join(out, "normalized_counts.tsv"), sep="\t")
with pd.ExcelWriter(os.path.join(out, "results.xlsx"), engine="openpyxl") as xw:
    rows = [("Analysis", "RNA-seq differential expression (DESeq2)"),
            ("Species", p["species"]), ("Genes in input", meta["n_genes"]),
            ("Genes tested (after filter)", ver.get("n_tested")),
            ("Significance", f"padj < {p['padj']} and |log2FC| >= {p['lfc']} (MLE)")]
    for item in summary["comparisons"]:
        rows.append((f"{item['treat']} vs {item['control']}",
                     f"up {item['n_up']}, down {item['n_down']} (relative to {item['control']})"))
    excel_safe(pd.DataFrame(rows, columns=["item", "value"])).to_excel(xw, sheet_name="Summary", index=False)
    for name, df in sheets.items():
        excel_safe(df).to_excel(xw, sheet_name=re.sub(r"[\[\]:*?/\\]", "_", name), index=False)
    excel_safe(norm).to_excel(xw, sheet_name="Normalized counts", index=False)

groups_txt = "; ".join(f"{g} (n={len(s)})" for g, s in summary["groups"].items())
design_txt = "~ batch + group" if p.get("batch") else "~ group"
methods = (
    f"Differential expression analysis was performed with DESeq2 (v{ver.get('DESeq2')}) in "
    f"{ver.get('R')}. Genes with at least {p['min_count']} counts in at least as many samples as the "
    f"smallest group were retained ({ver.get('n_tested')} of {meta['n_genes']} genes). Samples were "
    f"grouped as {groups_txt} and modelled with the design {design_txt}. For each comparison, Wald test "
    f"p-values were adjusted with the Benjamini-Hochberg method; genes with adjusted p < {p['padj']} and "
    f"|log2 fold change| >= {p['lfc']} were considered differentially expressed. Shrunken fold changes "
    f"(ashr v{ver.get('ashr')}) were used only to rank significant genes and for MA plots. "
    + ("Sample-level plots (PCA, distances, heatmaps) used VST values with the batch effect removed "
       "by limma removeBatchEffect; testing used the full design. " if p.get("batch") else "")
    + f"Gene Ontology biological process "
    f"over-representation was tested with clusterProfiler (v{ver.get('clusterProfiler')}) against all "
    f"tested genes as background (BH-adjusted p < 0.05)."
)
if meta["value_kind"] == "expected_counts_rounded":
    methods += " Estimated counts from transcript quantification were rounded to integers before analysis."
summary["methods"] = methods
with open(os.path.join(out, "methods.txt"), "w", encoding="utf-8") as f:
    f.write(methods + "\n")
with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=1, default=str)
progress("done", 1.0)

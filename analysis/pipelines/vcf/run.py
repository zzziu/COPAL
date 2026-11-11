"""VCF 주석 파이프라인 — 판정 → 전처리 → 정규화(bcftools) → 기능 주석(SnpEff) → ClinVar 대조(사람) → 표·그림·Excel.

    <aenv>/bin/python run.py <작업 폴더>

참조 데이터는 scripts/fetch_annotation_db.sh 가 <refdb>/<빌드>/ 에 받아 둔 것만 쓴다(네트워크 없음).
실패하면 stderr 에 "[pipeline-error] <코드>" 를 남기고 2 로 끝난다.

고정 절차
  1. 전처리(파이썬, 두 번 읽기): bcftools 가 거부하는 흔한 입력을 고친다
     - 염색체 이름을 참조(Ensembl 식 1..22, X, Y, MT)에 맞춘다 (chr1 → 1, chrM → MT)
     - ##contig 를 참조 색인으로 채우고, 헤더에 정의되지 않은 INFO·FORMAT 태그 정의를 넣는다
     - 참조에 없는 조각 서열 줄, 기호 대립유전자(<DEL> 등) 줄, 빈 줄을 빼고 센다
     - 입력에 이미 있던 ClinVar 태그(CLNSIG 등)를 지운다 — 이번 ClinVar 대조 결과와 섞이지 않게
     - 정렬되어 있지 않으면 bcftools sort
  2. (선택) FILTER 가 PASS·"." 인 변이만 남긴다 (뺀 수를 센다)
  3. bcftools norm -m -any -f genome.fa --check-ref x: 다중 대립유전자를 나누고 indel 을 왼쪽으로 정렬한다.
     REF 가 참조와 다른 변이는 빼고 센다 — 5% 를 넘으면 빌드가 틀린 것으로 보고 멈춘다
  4. SnpEff (사람: MANE 전사체 DB — 유전자당 대표 전사체 1개, 마우스: Ensembl DB + -canon)
     사람 MANE DB 에는 미토콘드리아(MT) 유전자가 없다 — MT 변이 수를 세어 알린다
  5. 사람이면 ClinVar 와 CHROM·POS·REF·ALT 로 대조 (germline 분류 CLNSIG, somatic 모드는 ONC·SCI 도)
     대조가 0건이면 "결과 0건"이 아니라 경고로 알린다
  6. 변이마다 가장 영향이 큰 주석 1개로 표를 만든다 (SnpEff 는 영향 순으로 적는다)
"""
import gzip
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from detect import SPECIES, CheckError, _open, check_build, scan

job = sys.argv[1]
P = json.load(open(os.path.join(job, "params.json"), encoding="utf-8"))
p = P["params"]
work = P["work_dir"]
out = os.path.join(work, "results")
tmp = os.path.join(work, "tmp")
BIN = os.path.dirname(sys.executable)
T = str(max(1, int(P.get("threads") or 1)))
IMPACTS = ["HIGH", "MODERATE", "LOW", "MODIFIER"]
CLINVAR_TAGS = ["CLNSIG", "CLNDN", "CLNREVSTAT", "CLNVC", "ALLELEID", "ONC", "ONCDN", "ONCREVSTAT",
                "SCI", "SCIDN", "SCIREVSTAT"]
HIGH_TABLE_MAX = 50000
EXCEL_CELL_MAX = 32000


def progress(step: str, frac: float) -> None:
    with open(os.path.join(work, "progress.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"step": step, "frac": frac, "t": time.time()}) + "\n")


def fail(code: str, detail: str = "") -> None:
    sys.stderr.write(f"[pipeline-error] {code}\n{detail}\n")
    sys.exit(2)


def tool(name: str) -> str:
    return os.path.join(BIN, name)


def memory_rc(rc: int) -> bool:
    # 신호로 죽음(음수), 셸식 137, bioconda snpEff 래퍼가 java 의 SIGKILL 을 247(-9 & 0xFF)로 돌려줌
    return rc < 0 or rc in (137, 247)


def run(cmd: list[str], code: str, **kw) -> subprocess.CompletedProcess:
    """명령을 돌리고, 실패하면 화면 문구가 있는 코드로 끝낸다."""
    r = subprocess.run(cmd, **kw)
    if memory_rc(r.returncode):
        fail("killed_memory_suspected", f"{os.path.basename(cmd[0])} exit {r.returncode}")
    if r.returncode != 0:
        fail(code, f"{os.path.basename(cmd[0])} exit {r.returncode}")
    return r


# ── 0. 판정 ──────────────────────────────────────────────
progress("check", 0.03)
build = p["build"]
species = SPECIES[build]
try:
    info = scan(P["input_path"], max_lines=10**12)  # 작업에서는 끝까지 센다
    check_build(info, build)
except CheckError as e:
    fail(e.code, e.detail)
ref = os.path.join(P["refdb"], build)
try:
    manifest = json.load(open(os.path.join(ref, "manifest.json"), encoding="utf-8"))
except OSError:
    fail("refdb_missing", ref)
snpeff_version = " ".join(str(manifest.get("snpeff_version", "SnpEff")).split())  # 탭 제거
fasta = os.path.join(ref, "genome.fa")
lengths = dict(line.split("\t")[:2] for line in open(fasta + ".fai", encoding="utf-8"))
samples = info["samples"]


def rename(c: str) -> str:
    c2 = c[3:] if c.startswith("chr") else c
    return "MT" if c2 in ("M", "MT") else c2


# ── 1. 전처리 ────────────────────────────────────────────
progress("prepare", 0.08)
# 첫 번째 읽기: 헤더에 정의된 태그와 데이터에 쓰인 태그를 모은다
defined = {"INFO": set(), "FORMAT": set()}
used_info, used_flag, used_fmt = set(), set(), set()
with _open(Path(P["input_path"])) as src:
    for line in src:
        if line.startswith("##"):
            m = re.match(r"##(INFO|FORMAT)=<ID=([^,>]+)", line)
            if m:
                defined[m.group(1)].add(m.group(2))
            continue
        if line.startswith("#") or not line.strip():
            continue
        f = line.rstrip("\n").split("\t", 9)
        if len(f) > 7 and f[7] not in (".", ""):
            for kv in f[7].split(";"):
                k, eq, _ = kv.partition("=")
                (used_info if eq else used_flag).add(k)
        if len(f) > 8:
            used_fmt.update(f[8].split(":"))
missing_info = sorted((used_info | used_flag) - defined["INFO"] - set(CLINVAR_TAGS) - {""})
missing_fmt = sorted(used_fmt - defined["FORMAT"] - {""})

# 두 번째 읽기: 고쳐 쓴다
prep_vcf = os.path.join(work, "input.vcf.gz")
dropped = Counter()
last = (None, 0)
seen_chroms: set[str] = set()
unsorted = False
n_fail_filter = n_kept_lines = 0
strip_re = re.compile(r"(?:^|;)(?:" + "|".join(CLINVAR_TAGS) + r")(?:=[^;]*)?(?=;|$)")
with open(prep_vcf, "wb") as fo:
    bg = subprocess.Popen([tool("bgzip"), "-@", T, "-c"], stdin=subprocess.PIPE, stdout=fo)
    w = bg.stdin.write
    with _open(Path(P["input_path"])) as src:
        for line in src:
            if line.startswith("##"):
                if line.startswith("##contig"):
                    continue
                m = re.match(r"##INFO=<ID=([^,>]+)", line)
                if m and m.group(1) in CLINVAR_TAGS:
                    continue  # 입력의 옛 ClinVar 정의는 버린다
                w(line.encode())
                continue
            if line.startswith("#CHROM"):
                w("".join(f"##contig=<ID={c},length={n}>\n" for c, n in lengths.items()).encode())
                for k in missing_info:
                    typ = "Number=0,Type=Flag" if k in used_flag and k not in used_info else "Number=.,Type=String"
                    w(f'##INFO=<ID={k},{typ},Description="Not defined in the input header (added by COPAL)">\n'.encode())
                for k in missing_fmt:
                    w(f'##FORMAT=<ID={k},Number=.,Type=String,Description="Not defined in the input header '
                      f'(added by COPAL)">\n'.encode())
                w(line.encode())
                continue
            if line.startswith("#"):
                w(line.encode())
                continue
            if not line.strip():
                continue
            f = line.rstrip("\r\n").split("\t")
            chrom = rename(f[0])
            if chrom not in lengths:
                dropped["nonprimary_contig"] += 1
                continue
            if "<" in f[4] or "[" in f[4] or "]" in f[4]:
                dropped["symbolic_allele"] += 1  # <DEL>·<NON_REF>·breakend 는 주석 대상이 아니다
                continue
            if p.get("pass_only", True) and f[6] not in ("PASS", "."):
                n_fail_filter += 1
                continue
            pos = int(f[1])
            if chrom != last[0]:
                if chrom in seen_chroms:
                    unsorted = True
                seen_chroms.add(chrom)
            elif pos < last[1]:
                unsorted = True
            last = (chrom, pos)
            f[0] = chrom
            if len(f) > 7 and f[7] not in (".", ""):
                kept = strip_re.sub("", f[7]).strip(";")
                f[7] = kept or "."
            n_kept_lines += 1
            w(("\t".join(f) + "\n").encode())
    bg.stdin.close()
    if bg.wait() != 0:
        fail("normalize_failed", "bgzip")
if n_kept_lines == 0:
    if dropped["nonprimary_contig"] and not n_fail_filter:
        fail("chrom_names_unrecognized", f"{dropped['nonprimary_contig']} lines on unknown chromosomes")
    fail("no_variants_after_filter")
if unsorted:
    progress("sort", 0.12)
    sorted_vcf = os.path.join(work, "input.sorted.vcf.gz")
    run([tool("bcftools"), "sort", "-T", tmp, "-m", "1G", "-Oz", "-o", sorted_vcf, prep_vcf], "sort_failed")
    os.replace(sorted_vcf, prep_vcf)

# ── 2–3. 정규화 ───────────────────────────────────────────
progress("normalize", 0.15)
norm_vcf = os.path.join(work, "norm.vcf.gz")
norm_log = os.path.join(work, "norm.log")
with open(norm_log, "w") as nlog:
    r = subprocess.run([tool("bcftools"), "norm", "-m", "-any", "-f", fasta, "--check-ref", "x",
                        "--threads", T, "-Oz", "-o", norm_vcf, prep_vcf], stderr=nlog)
if memory_rc(r.returncode):
    fail("killed_memory_suspected", "bcftools norm")
if r.returncode != 0:
    fail("normalize_failed", open(norm_log, errors="replace").read()[-400:])
log_text = open(norm_log, errors="replace").read()
# 예: "Lines   total/split/joined/realigned/mismatch_removed/dup_removed/skipped:\t10/0/0/1/0/0/0"
m = re.search(r"Lines\s+(total[\w/]*):\s*([\d/]+)", log_text)
norm_counts = dict(zip(m.group(1).split("/"), map(int, m.group(2).split("/")))) if m else {}
if "mismatch_removed" not in norm_counts:
    # 옛 bcftools 는 REF 불일치 수를 알려 주지 않는다 — 조용히 검사를 끄지 않고 멈춘다
    fail("normalize_failed", "bcftools norm summary without mismatch_removed (bcftools >= 1.20 needed)")
n_total = norm_counts.get("total", 0)
n_realigned = norm_counts.get("realigned", 0)
mismatch = norm_counts["mismatch_removed"]
if n_total and mismatch > 0.05 * n_total:
    fail("ref_mismatch", f"{mismatch} of {n_total} variants do not match the {build} reference")
run([tool("tabix"), "-f", "-p", "vcf", norm_vcf], "normalize_failed")
stats = run([tool("bcftools"), "stats", norm_vcf], "normalize_failed", capture_output=True, text=True).stdout
sn = {k.strip(): int(v) for k, v in re.findall(r"^SN\t0\t([^\t]+):\t(\d+)", stats, re.M)}
tstv = re.search(r"^TSTV\t0\t(\d+)\t(\d+)\t([\d.]+)", stats, re.M)
if sn.get("number of records", 1) == 0:
    fail("no_variants_after_filter", "all records removed by normalization")

# ── 4. SnpEff (출력을 바로 압축한다 — 압축 안 한 주석 VCF 는 수십 GB 가 될 수 있다) ─────────
progress("snpeff", 0.3)
xmx = max(1, int(float(P.get("mem_gb") or 4) * 0.6))
ann_vcf = os.path.join(work, "ann.vcf.gz")
cmd = [tool("snpEff"), f"-Xmx{xmx}g", "-XX:-UsePerfData", f"-Djava.io.tmpdir={tmp}",
       "-noLog", "-nodownload", "-noStats", "-dataDir", os.path.join(ref, "snpeff")]
if species == "mouse":
    cmd.append("-canon")
cmd += [manifest["snpeff_db"], norm_vcf]
with open(ann_vcf, "wb") as fo:
    se = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    bz = subprocess.Popen([tool("bgzip"), "-@", T, "-c"], stdin=se.stdout, stdout=fo)
    se.stdout.close()
    rc_se, rc_bz = se.wait(), bz.wait()
if memory_rc(rc_se):
    fail("killed_memory_suspected", f"snpEff exit {rc_se}")
if rc_se != 0 or rc_bz != 0:
    fail("snpeff_failed", f"snpEff exit {rc_se}, bgzip {rc_bz}")
for f_ in (prep_vcf, norm_vcf, norm_vcf + ".tbi"):
    if os.path.exists(f_):
        os.remove(f_)

# ── 5. ClinVar ─────────────────────────────────────────
final = os.path.join(out, "annotated.vcf.gz")
clin = os.path.join(ref, "clinvar.vcf.gz")
use_clinvar = species == "human" and os.path.exists(clin)
somatic = p["mode"] == "somatic"
clin_cols = ["CLNSIG", "CLNDN", "CLNREVSTAT", "ALLELEID"] + (["ONC", "ONCDN", "SCI", "SCIDN"] if somatic else [])
if use_clinvar:
    progress("clinvar", 0.7)
    run([tool("tabix"), "-f", "-p", "vcf", ann_vcf], "clinvar_failed")
    tags = ",".join(f"INFO/{t}" for t in clin_cols + ["CLNVC"])
    # -x 로 먼저 지우고 -c 로 붙인다 — 일치하지 않는 변이에 옛 값이 남지 않게 (전처리에서도 지웠다)
    run([tool("bcftools"), "annotate", "-a", clin, "-x", tags, "-c", tags, "--threads", T,
         "-Oz", "-o", final, ann_vcf], "clinvar_failed")
    os.remove(ann_vcf)
    os.remove(ann_vcf + ".tbi")
else:
    os.replace(ann_vcf, final)
run([tool("tabix"), "-f", "-p", "vcf", final], "query_failed")

# ── 6. 표 ──────────────────────────────────────────────
progress("tables", 0.8)
has_gt = "GT" in (defined["FORMAT"] | set(missing_fmt))
fmt = "%CHROM\\t%POS\\t%REF\\t%ALT\\t%QUAL\\t%FILTER\\t%INFO/ANN"
if use_clinvar:
    fmt += "".join(f"\\t%INFO/{t}" for t in clin_cols)
if samples and has_gt:
    fmt += "[\\t%GT]"
q = subprocess.Popen([tool("bcftools"), "query", "-f", fmt + "\\n", final], stdout=subprocess.PIPE, text=True)

head = ["chrom", "pos", "ref", "alt", "qual", "filter", "effect", "impact", "gene", "gene_id",
        "transcript", "biotype", "hgvs_c", "hgvs_p"]
col_names = {"CLNSIG": "clinvar_germline_classification", "CLNDN": "clinvar_condition",
             "CLNREVSTAT": "clinvar_review", "ALLELEID": "clinvar_allele_id", "ONC": "clinvar_oncogenicity",
             "ONCDN": "clinvar_oncogenicity_condition", "SCI": "clinvar_somatic_impact",
             "SCIDN": "clinvar_somatic_condition"}
if use_clinvar:
    head += [col_names[t] for t in clin_cols]
gt_samples = samples if (samples and has_gt) else []
head += gt_samples
by_effect, by_impact = Counter(), Counter()
genes = defaultdict(Counter)
gene_samples = defaultdict(set)   # HIGH·MODERATE 변이를 가진 샘플
per_sample = Counter()
n_var = n_clin = n_mt_unannotated = 0
high_rows, path_rows = [], []
n_high_rows = 0
P_LP = {"Pathogenic", "Likely_pathogenic"}
nclin = len(clin_cols) if use_clinvar else 0
with gzip.open(os.path.join(out, "variants.tsv.gz"), "wt", encoding="utf-8") as vt:
    vt.write("\t".join(head) + "\n")
    for line in q.stdout:
        f = line.rstrip("\n").split("\t")
        chrom, pos, r_, a_, qual, filt, ann = f[:7]
        rest = f[7:]
        clin_f = [x if x != "." else "" for x in rest[:nclin]]
        gts = rest[nclin:]
        first = ann.split(",")[0].split("|") if ann not in (".", "") else []
        first += [""] * (11 - len(first))
        effect, impact, gene, gene_id, feat, biotype, hc, hp = (first[1], first[2], first[3], first[4],
                                                                 first[6], first[7], first[9], first[10])
        if chrom == "MT" and species == "human" and not gene:
            n_mt_unannotated += 1
        row = [chrom, pos, r_, a_, qual, filt, effect, impact, gene, gene_id, feat, biotype, hc, hp] + clin_f + gts
        vt.write("\t".join(row) + "\n")
        n_var += 1
        by_effect[effect.split("&")[0] or "unannotated"] += 1
        by_impact[impact or "NONE"] += 1
        if gene:
            genes[gene][impact or "NONE"] += 1
        carriers = [s for s, g in zip(gt_samples, gts) if re.search(r"[1-9]", g)]
        for s in carriers:
            per_sample[s] += 1
        if impact in ("HIGH", "MODERATE") and gene:
            gene_samples[gene].update(carriers)
        if impact == "HIGH":
            n_high_rows += 1
            if len(high_rows) < HIGH_TABLE_MAX:
                high_rows.append(row)
        if use_clinvar and any(clin_f):
            n_clin += 1
            sig = clin_f[0]
            if sig and "onflicting" not in sig and set(re.split(r"[|,/]", sig)) & P_LP:
                path_rows.append(row)
if q.wait() != 0:
    fail("query_failed")
if n_var == 0:
    fail("no_variants_after_filter")


def write_tsv(name: str, rows: list[list[str]], cols: list[str]) -> None:
    with open(os.path.join(out, name), "w", encoding="utf-8") as fo:
        fo.write("\t".join(cols) + "\n")
        for r_ in rows:
            fo.write("\t".join(map(str, r_)) + "\n")


write_tsv("high_impact.tsv", high_rows, head)
if use_clinvar:
    write_tsv("clinvar_pathogenic.tsv", path_rows, head)
gene_rows = sorted(([g, sum(c.values())] + [c[i] for i in IMPACTS] + [len(gene_samples[g])]
                    for g, c in genes.items()), key=lambda r_: (-r_[2], -r_[3], -r_[1]))
write_tsv("genes.tsv", gene_rows, ["gene", "n_variants"] + [f"n_{i.lower()}" for i in IMPACTS]
          + ["n_samples_high_or_moderate"])

warnings = []          # 코드만
counts = {}            # 경고 문구에 넣을 수
if p["mode"] == "germline":
    warnings.append("germline_no_population_filter")
if use_clinvar and n_clin == 0:
    warnings.append("clinvar_no_match")
if species == "mouse":
    warnings.append("clinvar_human_only")
if info["chrom_style"] == "chr":
    warnings.append("chrom_renamed")
for key, n in (("dropped_nonprimary_contigs", dropped["nonprimary_contig"]),
               ("dropped_symbolic_alleles", dropped["symbolic_allele"]),
               ("filtered_not_pass", n_fail_filter), ("ref_mismatch_removed", mismatch),
               ("mt_not_annotated", n_mt_unannotated),
               ("high_table_truncated", n_high_rows if n_high_rows > HIGH_TABLE_MAX else 0)):
    if n:
        warnings.append(key)
        counts[key] = n
if missing_info or missing_fmt:
    warnings.append("added_header_definitions")
    counts["added_header_definitions"] = len(missing_info) + len(missing_fmt)
if samples and not has_gt:
    warnings.append("no_genotypes")

# 그림용 작은 표
progress("plots", 0.88)
with open(os.path.join(work, "plot_effects.tsv"), "w") as fo:
    fo.write("effect\tn\n" + "".join(f"{k}\t{v}\n" for k, v in by_effect.most_common(15)))
with open(os.path.join(work, "plot_impact.tsv"), "w") as fo:
    fo.write("impact\tn\n" + "".join(f"{i}\t{by_impact[i]}\n" for i in IMPACTS))
top_genes = sorted(gene_samples, key=lambda g: (-len(gene_samples[g]), -genes[g]["HIGH"], -genes[g]["MODERATE"]))[:25] \
    if len(gt_samples) >= 2 else [r_[0] for r_ in gene_rows[:25] if r_[2] + r_[3] > 0]
with open(os.path.join(work, "plot_genes.tsv"), "w") as fo:
    fo.write("gene\tn_high\tn_moderate\tn_samples\n" + "".join(
        f"{g}\t{genes[g]['HIGH']}\t{genes[g]['MODERATE']}\t{len(gene_samples[g])}\n" for g in top_genes))
with open(os.path.join(work, "plot_samples.tsv"), "w") as fo:
    fo.write("sample\tn\n" + "".join(f"{s}\t{per_sample[s]}\n" for s in gt_samples))
r = subprocess.run([tool("Rscript"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "plots.R"), job])
if r.returncode != 0:
    warnings.append("plots_failed")

# ── 7. 요약 · Excel · Methods ────────────────────────────
progress("report", 0.93)
import pandas as pd  # noqa: E402


def excel_safe(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in df.columns:
        if df[col].dtype == object or str(df[col].dtype).startswith("str"):
            df[col] = df[col].map(lambda v: (("'" + v) if v[:1] in "=+-@" else v)[:EXCEL_CELL_MAX]
                                  if isinstance(v, str) else v)
    return df


summary = {
    "build": build, "species": species, "mode": p["mode"], "pass_only": p.get("pass_only", True),
    "n_input_lines": info["n_variants"], "n_variants": n_var, "n_split_realigned": n_realigned,
    "n_ref_mismatch": mismatch, "n_filtered_not_pass": n_fail_filter,
    "n_dropped_contig": dropped["nonprimary_contig"], "n_dropped_symbolic": dropped["symbolic_allele"],
    "samples": samples, "has_genotypes": bool(gt_samples),
    "snps": sn.get("number of SNPs", 0), "indels": sn.get("number of indels", 0),
    "mnps": sn.get("number of MNPs", 0), "tstv": float(tstv.group(3)) if tstv else None,
    "by_impact": {i: by_impact[i] for i in IMPACTS}, "by_effect": dict(by_effect.most_common(15)),
    "n_high": by_impact["HIGH"], "clinvar_used": use_clinvar, "clinvar_matched": n_clin,
    "clinvar_pathogenic": len(path_rows), "warnings": warnings, "warning_counts": counts,
    "manifest": {**manifest, "snpeff_version": snpeff_version},
    "top_genes": [{"gene": g, "n_high": genes[g]["HIGH"], "n_moderate": genes[g]["MODERATE"],
                   "n_samples": len(gene_samples[g])} for g in top_genes[:15]],
}
rd = lambda name: pd.read_csv(os.path.join(out, name), sep="\t", dtype=str, keep_default_na=False)  # noqa: E731
with pd.ExcelWriter(os.path.join(out, "results.xlsx"), engine="openpyxl") as xw:
    rows = [("Analysis", "Variant annotation (bcftools + SnpEff" + (" + ClinVar)" if use_clinvar else ")")),
            ("Research use only", "Not a clinical interpretation"),
            ("Reference", f"{build}; {manifest['fasta']}"), ("SnpEff database", manifest["snpeff_db"]),
            ("Input lines / variant records after normalization", f"{info['n_variants']} / {n_var}"),
            ("SNVs / indels", f"{summary['snps']} / {summary['indels']}"),
            ("Ts/Tv", summary["tstv"]), ("HIGH impact", by_impact["HIGH"])]
    rows += [(k, v) for k, v in counts.items()]
    if use_clinvar:
        rows += [("ClinVar", f"{manifest['clinvar']['file_date']}; matched {n_clin}, germline classification "
                             f"pathogenic/likely pathogenic {len(path_rows)}")]
    excel_safe(pd.DataFrame(rows, columns=["item", "value"])).to_excel(xw, sheet_name="Summary", index=False)
    if use_clinvar:
        excel_safe(rd("clinvar_pathogenic.tsv")).to_excel(xw, sheet_name="ClinVar P-LP", index=False)
    excel_safe(rd("high_impact.tsv").head(100000)).to_excel(xw, sheet_name="HIGH impact", index=False)
    excel_safe(rd("genes.tsv").head(100000)).to_excel(xw, sheet_name="Genes", index=False)

ref_name = "UCSC hg38" if build == "GRCh38" else "UCSC mm39"
methods = (
    f"Variants were analysed against {build} (primary chromosomes of {ref_name}, renamed to Ensembl-style "
    f"chromosome names). "
    + ("Only variants with FILTER PASS or '.' were kept. " if p.get("pass_only", True) else "")
    + f"Multiallelic records were split and indels left-aligned with bcftools norm; records whose reference "
    f"allele did not match the reference genome were removed ({mismatch}). After normalization "
    f"{n_var} variant record{'s' if n_var != 1 else ''} remained. Functional consequences were annotated with "
    f"{snpeff_version} using the {manifest['snpeff_db']} database"
    + (" (MANE Select transcripts)" if species == "human" else " (canonical transcripts)")
    + "; the most severe consequence per variant is reported. "
    + ((f"Variants were matched to ClinVar (file date {manifest['clinvar']['file_date']}) by chromosome, "
        f"position, reference and alternate allele after normalization with the same reference; the germline "
        f"classification (CLNSIG) is reported"
        + (", together with oncogenicity and somatic clinical impact classifications. " if somatic else ". "))
       if use_clinvar else "")
    + ("No population-frequency filtering was applied. " if p["mode"] == "germline" else "")
    + "Results are for research use only and are not a clinical interpretation."
)
summary["methods"] = methods
with open(os.path.join(out, "methods.txt"), "w", encoding="utf-8") as fo:
    fo.write(methods + "\n")
with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as fo:
    json.dump(summary, fo, ensure_ascii=False, indent=1, default=str)
progress("done", 1.0)

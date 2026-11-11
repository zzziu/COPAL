"""VCF 주석 파이프라인(P3) 테스트 — LLM·네트워크 불필요.

A. 입력 판정 (분석 환경 없이 돈다)
   VCF 아님·변이 없음 거부, ##contig chr1 길이와 ##reference 로 빌드 판별, GRCh37·GRCm38 거부,
   헤더에 빌드가 없으면 build_unknown, 고른 빌드와 헤더·위치가 다르면 build_mismatch, chr 표기·샘플 판별
B. 실제 분석 (분석 환경과 참조 데이터 GRCh38 이 있을 때만 — scripts/fetch_annotation_db.sh)
   정답을 아는 입력은 설치된 ClinVar·참조 서열에서 고른다:
   - ClinVar 병원성 SNV 들 → chr1 표기·1 표기 둘 다 모두 병원성으로 보고, 유전자 이름이 ClinVar 와 같음
   - ClinVar 병원성 결실을 반복 서열 안에서 오른쪽으로 민 표기 → 정규화 뒤 같은 ClinVar 항목과 대조
   - REF 를 일부러 틀린 VCF → ref_mismatch, 헤더는 GRCh38 인데 GRCm39 선택 → build_mismatch
   - ClinVar 에 없는 위치들 → 결과 0건이 아니라 clinvar_no_match 경고
   - 다중 샘플·germline → 샘플별 그림·인구 빈도 미필터 경고, Excel 에 수식 없음, Methods 에 ClinVar 날짜
   - (GRCm39 참조 데이터가 있으면) 마우스 VCF 주석 완료, ClinVar 는 쓰지 않음

Run:
    ./env/bin/python tests/test_analysis_vcf.py
"""
import gzip
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="copal_vcf_test_"))
os.environ.update({"ANALYSIS_DATA_DIR": str(TMP / "data"), "ANALYSIS_INPUT_DIRS": str(TMP / "in"),
                   "ANALYSIS_MEM_GB": "6", "DEPLOYMENT_MODE": "local"})
(TMP / "in").mkdir()

from analysis.pipelines.vcf import detect  # noqa: E402

results: list[tuple[str, bool, str]] = []
CONTIG38 = "##contig=<ID=chr1,length=248956422>\n"
CONTIG37 = "##contig=<ID=1,length=249250621>\n"
HEAD = "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO"


def check(name: str, ok: bool, info: str = "") -> None:
    results.append((name, ok, info))
    print(f"  {'✓' if ok else '✗'} {name}" + (f"  — {info}" if info and not ok else ""))


def vcf(name: str, rows: list[tuple], header: str = "", samples: list[str] | None = None,
        gz: bool = False) -> Path:
    path = TMP / "in" / name
    cols = HEAD + ("\tFORMAT\t" + "\t".join(samples) if samples else "")
    text = "##fileformat=VCFv4.2\n" + header + cols + "\n"
    for r in rows:
        line = "\t".join(map(str, r[:8]))
        if samples:
            line += "\tGT\t" + "\t".join(r[8])
        text += line + "\n"
    if gz:
        with gzip.open(path, "wt") as f:
            f.write(text)
    else:
        path.write_text(text)
    return path


def part_a() -> None:
    print("A. 입력 판정")
    (TMP / "in" / "x.vcf").write_text("gene,a\nG1,1\n")
    check("VCF 아님 거부", detect.inspect(TMP / "in" / "x.vcf")["errors"] == ["not_vcf"])
    check("변이 없음 거부", detect.inspect(vcf("empty.vcf", []))["errors"] == ["no_variants"])
    r1 = [("chr1", 1000, ".", "A", "G", 50, "PASS", ".")]
    res = detect.inspect(vcf("h38.vcf.gz", r1, CONTIG38, gz=True))
    check("contig 길이로 GRCh38 + gz 읽기", res["ok"] and res["info"]["build_guess"] == "GRCh38"
          and res["info"]["chrom_style"] == "chr", str(res))
    res = detect.inspect(vcf("ref.vcf", [("1", 1000, ".", "A", "G", 50, "PASS", ".")], "##reference=file:///ref/hg38.fa\n"))
    check("##reference 로 GRCh38, 1 표기", res["ok"] and res["info"]["build_guess"] == "GRCh38"
          and res["info"]["chrom_style"] == "plain")
    res = detect.inspect(vcf("h37.vcf", [("1", 1000, ".", "A", "G", 50, "PASS", ".")], CONTIG37))
    check("GRCh37 거부", res["errors"] == ["unsupported_build"], str(res["errors"]))
    res = detect.inspect(vcf("mm10.vcf", r1, "##reference=mm10\n"))
    check("GRCm38/mm10 거부", res["errors"] == ["unsupported_build"])
    res = detect.inspect(vcf("nohdr.vcf", r1, samples=["S1", "S2"]
                             ) if False else vcf("nohdr.vcf", [r + (["0/1", "1/1"],) for r in r1], samples=["S1", "S2"]))
    check("빌드 정보 없음 → 경고·사용자가 고름, 샘플 2개",
          res["ok"] and "build_unknown" in res["warnings"] and res["info"]["samples"] == ["S1", "S2"], str(res))
    info = detect.scan(vcf("pos.vcf", [("1", 230_000_000, ".", "A", "G", 50, "PASS", ".")]))
    try:
        detect.check_build(info, "GRCm39")
        check("chr1 위치가 빌드 길이를 넘으면 거부", False)
    except detect.CheckError as e:
        check("chr1 위치가 빌드 길이를 넘으면 거부", e.code == "build_mismatch")
    res = detect.inspect(vcf("refseq.vcf", [("NC_000017.11", 1000, ".", "A", "G", 50, "PASS", ".")]))
    check("RefSeq 염색체 이름 → 알아볼 수 없음", res["errors"] == ["chrom_names_unrecognized"], str(res["errors"]))
    res = detect.inspect(vcf("g.vcf", [("1", 1000, ".", "A", "<NON_REF>", 50, ".", "END=1100")]))
    check("gVCF 거부", res["errors"] == ["gvcf_not_supported"], str(res["errors"]))
    info = detect.scan(TMP / "in" / "h38.vcf.gz")
    try:
        detect.check_build(info, "GRCm39")
        check("헤더 빌드와 다른 선택 거부", False)
    except detect.CheckError as e:
        check("헤더 빌드와 다른 선택 거부", e.code == "build_mismatch")


def find_env() -> Path | None:
    for cand in (os.environ.get("ANALYSIS_ENV"), str(ROOT / "aenv")):
        if cand and (Path(cand) / "bin" / "bcftools").exists():
            return Path(cand)
    return None


def part_b(env: Path, refdb: Path) -> None:
    os.environ["ANALYSIS_ENV"] = str(env)
    from analysis import inputs, runner
    r = runner.get_runner()
    ref = refdb / "GRCh38"
    bcf, sam = str(env / "bin" / "bcftools"), str(env / "bin" / "samtools")

    def run(path: Path, params: dict) -> tuple[str, dict]:
        iid = inputs.save_upload(path.name, path.read_bytes())
        jid = r.start("vcf_annotate", iid, params)
        while runner.read_status(jid)["state"] == "running":
            time.sleep(1)
        return jid, runner.read_status(jid)

    def read(jid: str, name: str) -> bytes:
        with os.fdopen(runner.open_result(jid, name), "rb") as f:
            return f.read()

    def base(p: Path) -> str:
        return subprocess.run([sam, "faidx", str(ref / "genome.fa"), p], capture_output=True,
                              text=True).stdout.split("\n", 1)[1].replace("\n", "").upper()

    print("B. 실제 분석 (GRCh38)")
    # ClinVar 병원성 SNV 8개 (여러 염색체), 결실 1개
    q = subprocess.run([bcf, "query", "-i", 'INFO/CLNSIG="Pathogenic" && INFO/CLNVC="single_nucleotide_variant"',
                        "-f", "%CHROM\t%POS\t%REF\t%ALT\t%INFO/GENEINFO\n", "-r", "13,17,7,2",
                        str(ref / "clinvar.vcf.gz")], capture_output=True, text=True).stdout.splitlines()
    rnd = random.Random(1)
    snv = rnd.sample(q[:5000], 8)
    snv = [s.split("\t") for s in snv]
    rows = [(c, p_, ".", r_, a_, 60, "PASS", ".") for c, p_, r_, a_, _ in snv]
    rows.sort(key=lambda x: (x[0], int(x[1])))
    expect_genes = {g.split(":")[0] for *_, g in snv}

    for style in ("plain", "chr"):
        rr = [((("chr" + x[0]) if style == "chr" else x[0]),) + x[1:] for x in rows]
        jid, st = run(vcf(f"clin_{style}.vcf", rr, CONTIG38 if style == "chr" else "##reference=GRCh38\n"),
                      {"build": "GRCh38", "mode": "somatic"})
        ok = st["state"] == "done"
        sm = json.loads(read(jid, "summary.json")) if ok else {}
        check(f"ClinVar 병원성 SNV 8개 모두 보고 ({style} 표기)", ok and sm.get("clinvar_pathogenic") == 8,
              f"{st.get('error')} {sm.get('clinvar_pathogenic')}")
        if ok and style == "plain":
            import pandas as pd
            pt = pd.read_csv(io.BytesIO(read(jid, "clinvar_pathogenic.tsv")), sep="\t", dtype=str)
            check("SnpEff 유전자 이름이 ClinVar 유전자와 같음", set(pt["gene"]) == expect_genes,
                  f"{set(pt['gene'])} vs {expect_genes}")
            check("Methods 에 ClinVar 날짜·연구용 문구", "ClinVar (file date" in sm["methods"]
                  and "research use only" in sm["methods"])

    # 반복 서열 안의 ClinVar 병원성 결실을 오른쪽으로 민 표기 → 정규화 뒤 대조
    dels = subprocess.run([bcf, "query", "-i", 'INFO/CLNSIG="Pathogenic" && INFO/CLNVC="Deletion"',
                           "-f", "%CHROM\t%POS\t%REF\t%ALT\n", "-r", "17,13", str(ref / "clinvar.vcf.gz")],
                          capture_output=True, text=True).stdout.splitlines()
    shifted = None
    for line in dels:
        c, p_, r_, a_ = line.split("\t")
        p_ = int(p_)
        if len(a_) != 1 or not 2 <= len(r_) <= 4 or r_[0] != a_:
            continue
        d = r_[1:]                                   # 지운 염기
        seq = base(f"{c}:{p_}-{p_ + 60}")            # pos 부터
        k = 0
        while seq[1 + len(d) + k] == seq[1 + k]:     # 지운 서열이 오른쪽으로 반복되는 동안 민다
            k += 1
        if k >= 2:
            np_ = p_ + k
            shifted = (c, np_, ".", seq[k:k + 1 + len(d)], seq[k], 60, "PASS", ".")
            break
    if shifted is None:
        check("오른쪽으로 민 결실 찾기", False, "no candidate")
    else:
        jid, st = run(vcf("shift.vcf", [shifted], "##reference=GRCh38\n"), {"build": "GRCh38", "mode": "germline"})
        sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
        check("오른쪽으로 민 결실도 정규화 뒤 ClinVar 병원성으로", sm.get("clinvar_pathogenic") == 1
              and sm.get("n_split_realigned", 0) >= 1, f"{st.get('error')} {shifted[:5]} {sm.get('clinvar_pathogenic')}")

    # REF 를 틀린 VCF → ref_mismatch
    bad = [(x[0], x[1], ".", "ACGT"[("ACGT".index(x[3]) + 1) % 4] if x[3] in "ACGT" else "A", x[4], 60, "PASS", ".")
           for x in rows]
    _, st = run(vcf("bad.vcf", bad, "##reference=GRCh38\n"), {"build": "GRCh38", "mode": "somatic"})
    check("REF 가 참조와 다르면 ref_mismatch", st["error"] == "ref_mismatch", str(st.get("error")))
    _, st = run(vcf("wrong.vcf", rows, "##reference=GRCh38\n"), {"build": "GRCm39", "mode": "somatic"})
    check("헤더 GRCh38 + GRCm39 선택 → build_mismatch", st["error"] == "build_mismatch", str(st.get("error")))

    # ClinVar 에 없는 위치 + 다중 샘플 + germline
    rng = random.Random(2)
    plain = []
    for i in range(30):
        pos = rng.randrange(60_000_000, 120_000_000)
        b0 = base(f"8:{pos}-{pos}")
        if b0 in "ACGT":
            alt = "ACGT"[("ACGT".index(b0) + 2) % 4]
            plain.append(("8", pos, ".", b0, alt, 50, "PASS", ".", [rng.choice(["0/0", "0/1", "1/1"]) for _ in range(3)]))
    plain.sort(key=lambda x: x[1])
    jid, st = run(vcf("noclin.vcf", plain, "##reference=GRCh38\n", samples=["A", "B", "C"]),
                  {"build": "GRCh38", "mode": "germline"})
    sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
    check("ClinVar 에 없는 위치 → clinvar_no_match 경고 (0건으로 숨기지 않음)",
          "clinvar_no_match" in sm.get("warnings", []), f"{st.get('error')} {sm.get('warnings')}")
    check("germline → 인구 빈도 미필터 경고", "germline_no_population_filter" in sm.get("warnings", []))
    files = set(runner.job_detail(jid)["files"]) if st["state"] == "done" else set()
    check("다중 샘플 그림·주석 VCF·Excel", {"per_sample.png", "impact.png", "annotated.vcf.gz",
                                             "results.xlsx", "variants.tsv.gz"} <= files, str(files))
    if "results.xlsx" in files:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(read(jid, "results.xlsx")))
        cells = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row]
        check("Excel 에 수식 없음", not any(isinstance(v, str) and v.startswith("=") for v in cells))

    # 입력에 미리 있던 CLNSIG 는 지우고 이번 대조 결과만 (ClinVar 에 없는 동의 변이에 Pathogenic 을 심어 둠)
    pos0 = None
    for cand in range(70_000_000, 70_000_400, 7):   # ClinVar 에 없는 위치를 고른다
        if not subprocess.run([bcf, "query", "-r", f"8:{cand}", "-f", "%POS\n", str(ref / "clinvar.vcf.gz")],
                              capture_output=True, text=True).stdout.strip() and base(f"8:{cand}-{cand}") in "ACGT":
            pos0 = cand
            break
    b0 = base(f"8:{pos0}-{pos0}")
    fake = [("8", pos0, ".", b0, "ACGT"[("ACGT".index(b0) + 1) % 4], 60, "PASS", "CLNSIG=Pathogenic;DP=10")]
    pre = vcf("preclin.vcf", rows + fake if False else sorted(rows + fake, key=lambda x: (x[0], int(x[1]))),
              '##reference=GRCh38\n##INFO=<ID=CLNSIG,Number=.,Type=String,Description="old">\n')
    jid, st = run(pre, {"build": "GRCh38", "mode": "somatic"})
    sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
    check("입력에 있던 옛 CLNSIG 는 남지 않음", sm.get("clinvar_pathogenic") == 8, f"{st.get('error')} {sm.get('clinvar_pathogenic')}")
    check("정의 안 된 INFO(DP) 를 보충하고 진행", "added_header_definitions" in sm.get("warnings", []))
    # 정의 안 된 FORMAT, 끝 빈 줄, 정렬 안 됨, 다중 대립유전자 1|2, 조각 서열, MT
    mt = base("MT:3243-3243")
    r17 = base("17:7675088-7675088")
    mess = [("chr17", 7675088, ".", r17, "ACGT"[("ACGT".index(r17) + 1) % 4] if r17 in "ACGT" else "A", 50,
             "PASS", ".", ["0/1", "0/0"]),
            ("chr13", 32316000, ".", base("13:32316000-32316000"),
             ",".join(x for x in "ACGT" if x != base("13:32316000-32316000"))[:3], 50, "PASS", ".", ["1|2", "0|1"]),
            ("chrUn_KI270302v1", 100, ".", "A", "G", 50, "PASS", ".", ["0/1", "0/1"]),
            ("chrM", 3243, ".", mt, "G" if mt != "G" else "A", 50, "PASS", ".", ["1/1", "0/0"])]
    mess = [m_ for m_ in mess if m_[3] in "ACGT"]
    path = TMP / "in" / "mess.vcf"
    txt = "##fileformat=VCFv4.2\n##reference=GRCh38\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tA\tB\n"
    for m_ in mess:
        alts = m_[4].split(",")
        if any(a_ == m_[3] for a_ in alts):
            continue
        txt += "\t".join(map(str, m_[:8])) + "\tGT:AD\t" + "\t".join(g + ":3,4" for g in m_[8]) + "\n"
    path.write_text(txt + "\n\n")
    jid, st = run(path, {"build": "GRCh38", "mode": "somatic"})
    sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
    check("정의 안 된 FORMAT·끝 빈 줄·정렬 안 됨 → 완료", st["state"] == "done", f"{st.get('error')} "
          + (runner.job_detail(jid)["log_tail"][-300:] if st["state"] != "done" else ""))
    w = sm.get("warnings", [])
    check("조각 서열 제거·MT 미주석 경고(개수 포함)", "dropped_nonprimary_contigs" in w and "mt_not_annotated" in w
          and sm.get("warning_counts", {}).get("dropped_nonprimary_contigs") == 1, str(sm.get("warning_counts")))
    if st["state"] == "done":
        import pandas as pd
        vt = pd.read_csv(io.BytesIO(gzip.decompress(read(jid, "variants.tsv.gz"))), sep="\t", dtype=str)
        b13 = vt[vt["chrom"] == "13"]
        check("1|2 분리 뒤 운반자 (A 는 두 대립유전자 모두, B 는 첫째만)", len(b13) == 2
              and list(b13["A"]) == ["1|0", "0|1"] and list(b13["B"]) == ["0|1", "0|0"], str(b13[["alt", "A", "B"]].values.tolist()))
    # REF 불일치 <5% → 빼고 경고
    many = [(c, p_, ".", r_, a_, 60, "PASS", ".") for c, p_, r_, a_, _ in [x.split("\t") for x in rnd.sample(q[:20000], 40)]]
    many.sort(key=lambda x: (x[0], int(x[1])))
    x0 = many[0]
    many[0] = (x0[0], x0[1], ".", "ACGT"[("ACGT".index(x0[3]) + 1) % 4] if x0[3] in "ACGT" else "A", x0[4], 60, "PASS", ".")
    jid, st = run(vcf("few_mismatch.vcf", many, "##reference=GRCh38\n"), {"build": "GRCh38", "mode": "somatic"})
    sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
    check("REF 불일치 1/40 → 빼고 개수 경고", sm.get("warning_counts", {}).get("ref_mismatch_removed") == 1,
          f"{st.get('error')} {sm.get('warning_counts')}")

    mref = refdb / "GRCm39"
    if (mref / "manifest.json").exists():
        mb = subprocess.run([sam, "faidx", str(mref / "genome.fa"), "11:69580000-69580040"], capture_output=True,
                            text=True).stdout.split("\n", 1)[1].replace("\n", "").upper()
        mrows = [("11", 69580000 + i, ".", mb[i], "ACGT"[("ACGT".index(mb[i]) + 1) % 4], 50, "PASS", ".")
                 for i in range(0, 40, 5) if mb[i] in "ACGT"]
        jid, st = run(vcf("mouse.vcf", mrows, "##reference=GRCm39\n"), {"build": "GRCm39", "mode": "somatic"})
        sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
        check("마우스 VCF 주석 완료, ClinVar 미사용", st["state"] == "done" and not sm.get("clinvar_used")
              and "clinvar_human_only" in sm.get("warnings", []), f"{st.get('error')} {sm.get('warnings')}")


def main() -> int:
    part_a()
    env = find_env()
    from analysis.config import get_analysis_settings
    refdb = get_analysis_settings().refdb
    if env is None or not (refdb / "GRCh38" / "manifest.json").exists():
        print("B. 실제 분석 — 건너뜀 (분석 환경 또는 GRCh38 참조 데이터 없음)")
    else:
        from analysis import runner
        if not runner.availability()["enabled"]:
            print(f"B. 실제 분석 — 건너뜀 ({runner.availability()['reasons']})")
        else:
            part_b(env, refdb)
    passed = sum(ok for _, ok, _ in results)
    print(f"\nOVERALL: {passed}/{len(results)}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)

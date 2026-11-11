"""RNA-seq DEG 파이프라인(P1) 테스트 — LLM·네트워크 불필요.

A. 입력 판정 (분석 환경 없이 돈다)
   거부: FPKM 컬럼명, log 척도, TPM(열 합 100만), 음수, 빈 값, 확인 없는 소수, 샘플 4개 미만,
         반복 1개, batch·group 교락, 잘못된 비교
   통과: featureCounts 형식(메타 컬럼 제거), 확인한 expected count(반올림 경고)
   정보: 종 추정(ENSG·ENSMUSG), Ensembl 버전 제거, 중복 합산, Excel 날짜 경고, 그룹 제안
B. 실제 분석 (분석 환경 ./aenv 또는 ANALYSIS_ENV 가 있을 때만)
   합성 데이터(고정 시드, NB, 유전자 2000, 3 vs 3, 평균 log-정규(5, 1.5), dispersion 0.1,
   200개에 log2FC ±2): 심은 것 ≥180 검출, 거짓 양성 ≤20 / 아무것도 안 심은 데이터: 유의 ≤2 /
   같은 입력 두 번 → DEG 표 같음 / 증가·감소 방향이 비교 방향과 맞음 / 실제 Ensembl ID 로 GO 결과 /
   판정 실패가 작업 오류 코드로 전달됨 / 종 불일치 거부

Run:
    ./env/bin/python tests/test_analysis_rna.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="copal_rna_test_"))
os.environ.update({"ANALYSIS_DATA_DIR": str(TMP / "data"), "ANALYSIS_INPUT_DIRS": str(TMP / "in"),
                   "ANALYSIS_MEM_GB": "4", "DEPLOYMENT_MODE": "local"})
(TMP / "in").mkdir()

from analysis.pipelines.rnaseq import detect  # noqa: E402

results: list[tuple[str, bool, str]] = []
SAMPLES = ["Ctrl_1", "Ctrl_2", "Ctrl_3", "KO_1", "KO_2", "KO_3"]
GROUPS = {s: s.split("_")[0] for s in SAMPLES}


def check(name: str, ok: bool, info: str = "") -> None:
    results.append((name, ok, info))
    print(f"  {'✓' if ok else '✗'} {name}" + (f"  — {info}" if info and not ok else ""))


def write(df: pd.DataFrame, name: str, **kw) -> Path:
    path = TMP / "in" / name
    if name.endswith(".xlsx"):
        df.to_excel(path, index=False)
    else:
        df.to_csv(path, index=False, sep="\t" if name.endswith((".tsv", ".txt")) else ",", **kw)
    return path


def nb_table(groups: dict[str, int], g: int, seed: int, ids: list[str] | None = None,
             mean: float = 5.0) -> pd.DataFrame:
    """그룹별 샘플 수만 받아 변화 없는 NB count 표를 만든다."""
    rng = np.random.default_rng(seed)
    mu = np.exp(rng.normal(mean, 1.5, g))
    cols = {f"{grp}_{i + 1}": rng.negative_binomial(10, 10 / (10 + mu)) for grp, n in groups.items()
            for i in range(n)}
    df = pd.DataFrame(cols)
    df.insert(0, "gene_id", ids or [f"ENSG{i:011d}" for i in range(g)])
    return df


def synthetic(seed: int = 1, plant: int = 200, ids: list[str] | None = None,
              planted_idx: np.ndarray | None = None) -> tuple[pd.DataFrame, set[str]]:
    rng = np.random.default_rng(seed)
    g = len(ids) if ids else 2000
    ids = ids or [f"ENSG{i:011d}" for i in range(g)]
    mu = np.exp(rng.normal(5, 1.5, g))
    lfc = np.zeros(g)
    idx = planted_idx if planted_idx is not None else rng.choice(g, plant, replace=False)
    half = len(idx) // 2
    lfc[idx[:half]], lfc[idx[half:]] = 2, -2
    r = 1 / 0.1

    def nb(m):
        return rng.negative_binomial(r, r / (r + m))
    mat = np.hstack([np.stack([nb(mu) for _ in range(3)], 1), np.stack([nb(mu * 2 ** lfc) for _ in range(3)], 1)])
    df = pd.DataFrame(mat, columns=SAMPLES)
    df.insert(0, "gene_id", ids)
    return df, {ids[i] for i in idx}


def expect_error(name: str, path: Path, code: str, **kw) -> None:
    res = detect.inspect(path, **kw)
    check(name, not res["ok"] and res["errors"] == [code], str(res["errors"]))


def part_a() -> None:
    print("A. 입력 판정")
    base, _ = synthetic(plant=0)
    ok = detect.inspect(write(base, "ok.csv"))
    check("정상 count 표 통과", ok["ok"], str(ok["errors"]))
    check("종 추정: ENSG → human", ok["info"]["species_guess"] == "human")
    check("그룹 제안 Ctrl/KO", ok["group_suggestion"] == GROUPS, str(ok["group_suggestion"]))
    check("대조군 제안 Ctrl", ok["control_suggestion"] == "Ctrl")

    df = base.copy(); df[SAMPLES] = df[SAMPLES] * 0.731; df.columns = ["gene_id"] + [f"{s}_FPKM" for s in SAMPLES]
    expect_error("FPKM 컬럼명 + 소수 값 거부", write(df, "fpkm.csv"), "normalized_values")
    df = base.copy(); df[SAMPLES] = np.log2(df[SAMPLES] + 1)
    expect_error("log 척도 거부", write(df, "log.csv"), "log_scale")
    df = base.copy(); df[SAMPLES] = df[SAMPLES] / df[SAMPLES].sum() * 1e6
    expect_error("TPM(열 합 100만) 거부", write(df, "tpm.csv"), "tpm_like")
    df = base.copy(); df.loc[0, "KO_1"] = -5
    expect_error("음수 거부", write(df, "neg.csv"), "negative_values")
    df = base.copy().astype({"KO_1": float}); df.loc[0, "KO_1"] = np.nan
    expect_error("빈 값 거부", write(df, "na.csv"), "missing_values")
    df = base.copy(); df[SAMPLES] = df[SAMPLES] * 1.37
    expect_error("확인 없는 소수 거부", write(df, "frac.csv"), "not_integer")
    res = detect.inspect(TMP / "in" / "frac.csv", expected_counts=True)
    check("expected count 확인하면 반올림해 통과", res["ok"] and "rounded_expected_counts" in res["warnings"])
    expect_error("샘플 4개 미만 거부", write(base.iloc[:, :4], "few.csv"), "too_few_samples")

    fc = base.copy()
    fc.insert(1, "Chr", "chr1"); fc.insert(2, "Start", 1); fc.insert(3, "End", 100)
    fc.insert(4, "Strand", "+"); fc.insert(5, "Length", 1000)
    p = TMP / "in" / "featurecounts.txt"
    p.write_text("# Program:featureCounts v2.0.6; Command:\"featureCounts\" ...\n" + fc.to_csv(sep="\t", index=False))
    res = detect.inspect(p)
    check("featureCounts 형식 통과 (Length 를 샘플로 보지 않음)",
          res["ok"] and res["info"]["n_samples"] == 6 and "Length" in res["info"]["dropped_columns"],
          str(res["info"].get("dropped_columns")))
    res = detect.inspect(write(base, "ok.xlsx"))
    check("xlsx 읽기", res["ok"])

    df = base.copy(); df["gene_id"] = [f"ENSMUSG{i:011d}.{i % 5 + 1}" for i in range(len(df))]
    res = detect.inspect(write(df, "mouse.csv"))
    check("ENSMUSG → mouse, 버전 제거", res["info"]["species_guess"] == "mouse"
          and res["ok"], str(res["info"].get("species_guess")))
    df = base.copy(); df.loc[1, "gene_id"] = df.loc[0, "gene_id"]
    res = detect.inspect(write(df, "dup.csv"))
    check("중복 ID 합산 경고", res["ok"] and "duplicates_summed" in res["warnings"]
          and res["info"]["n_genes"] == len(df) - 1)
    df = base.copy(); df["gene_id"] = [f"GENE{i}" for i in range(len(df))]; df.loc[0, "gene_id"] = "1-Mar"
    res = detect.inspect(write(df, "dates.csv"))
    check("기호 ID: 종 모름 + Excel 날짜 경고", res["info"]["species_guess"] is None
          and "excel_dates" in res["warnings"])
    air = ["Untreated_N61311", "Dex_N61311", "Untreated_N052611", "Dex_N052611",
           "Untreated_N080611", "Dex_N080611", "Untreated_N061011", "Dex_N061011"]
    sg = detect.suggest_groups(air)
    check("이름 앞 칸으로 그룹 제안 (Dex_N61311 → Dex, 세포주 칸 아님)",
          set(sg.values()) == {"Dex", "Untreated"}, str(set(sg.values())))
    check("반복 번호 형식도 그대로 (WT_rep1 → WT)",
          set(detect.suggest_groups(["WT_rep1", "WT_rep2", "KO_rep1", "KO_rep2"]).values()) == {"WT", "KO"})
    check("S1..S6 이름은 그룹을 비워 둠",
          set(detect.suggest_groups([f"S{i}" for i in range(1, 7)]).values()) == {None})

    df = base.copy().astype({"KO_2": object}); df.loc[3, "KO_2"] = "1,234"
    expect_error("숫자에 글자 섞인 샘플 열 거부", write(df, "mixed.csv"), "non_numeric_sample")
    df = base.copy(); df[SAMPLES] = df[SAMPLES] / 10 + 0.37
    expect_error("확인해도 열 합이 작으면(FPKM) 거부", write(df, "fpkm_like.csv"), "looks_normalized_small_sums",
                 expected_counts=True)
    df = base.copy(); df.columns = ["gene_id", "TPM1_ctl_1", "TPM1_ctl_2", "TPM1_ctl_3", "TPM1_ko_1", "TPM1_ko_2", "TPM1_ko_3"]
    res = detect.inspect(write(df, "tpm1_name.csv"))
    check("이름만 TPM 처럼 보이고 값은 정수 → 경고만", res["ok"] and "names_look_normalized" in res["warnings"],
          str(res["errors"]))
    df = base.copy().astype({"gene_id": object}); df.loc[[3, 7], "gene_id"] = [np.nan, ""]
    res = detect.inspect(write(df, "blank_ids.csv"))
    check("빈 ID 행은 버리고 경고", res["ok"] and "blank_ids_dropped" in res["warnings"]
          and res["info"]["n_genes"] == len(df) - 2, str(res["info"].get("n_genes")))
    df = base.copy(); df["gene_id"] = range(1, len(df) + 1); df = df.rename(columns={"gene_id": "EntrezID"})
    res = detect.inspect(write(df, "entrez.csv"))
    check("숫자 Entrez ID 첫 열 허용", res["ok"] and res["info"]["n_samples"] == 6, str(res["errors"]))
    df = base.copy(); df["is_marker"] = False
    res = detect.inspect(write(df, "boolcol.csv"))
    check("참/거짓 열은 샘플로 보지 않음", res["ok"] and res["info"]["n_samples"] == 6)
    res = detect.inspect(write(base, "ok.csv.gz", compression="gzip"))
    check("gz 읽기", res["ok"], str(res["errors"]))

    samples = SAMPLES
    for name, groups, batch, cmp, code in [
        ("반복 1개 거부", {**GROUPS, "KO_2": "", "KO_3": ""}, None, [{"treat": "KO", "control": "Ctrl"}], "need_replicates"),
        ("그룹 1개 거부", {s: "A" for s in samples}, None, [{"treat": "A", "control": "A"}], "need_two_groups"),
        ("batch 교락 거부", GROUPS, {s: ("b1" if s.startswith("Ctrl") else "b2") for s in samples},
         [{"treat": "KO", "control": "Ctrl"}], "batch_confounded"),
        ("없는 그룹 비교 거부", GROUPS, None, [{"treat": "X", "control": "Ctrl"}], "bad_comparison"),
    ]:
        try:
            detect.validate_design(samples, groups, batch, cmp)
            check(name, False, "통과함")
        except detect.CountTableError as e:
            check(name, e.code == code, e.code)
    try:
        detect.validate_design(samples, GROUPS, {s: ("b1" if s[-1] in "12" else "b2") for s in samples},
                               [{"treat": "KO", "control": "Ctrl"}])
        check("교차된 batch 는 통과", True)
    except detect.CountTableError as e:
        check("교차된 batch 는 통과", False, e.code)


def find_env() -> Path | None:
    for cand in (os.environ.get("ANALYSIS_ENV"), str(ROOT / "aenv")):
        if cand and (Path(cand) / "bin" / "Rscript").exists():
            return Path(cand)
    return None


def part_b(env: Path) -> None:
    os.environ["ANALYSIS_ENV"] = str(env)
    from analysis import inputs, runner
    r = runner.get_runner()

    def run(df: pd.DataFrame | None, params: dict, path: Path | None = None) -> tuple[str, dict]:
        path = path or write(df, f"in_{time.time_ns()}.csv")
        iid = inputs.save_upload(path.name, path.read_bytes())
        jid = r.start("rnaseq_deg", iid, params)
        while runner.read_status(jid)["state"] == "running":
            time.sleep(1)
        return jid, runner.read_status(jid)

    def read(jid: str, name: str) -> bytes:
        with os.fdopen(runner.open_result(jid, name), "rb") as f:
            return f.read()

    base_params = {"groups": GROUPS, "comparisons": [{"treat": "KO", "control": "Ctrl"}], "species": "human"}
    print("B. 실제 분석")
    df, planted = synthetic(seed=1)
    jid, st = run(df, base_params)
    check("합성 데이터 분석 완료", st["state"] == "done", str(st.get("error")))
    if st["state"] == "done":
        deg = pd.read_csv(pd.io.common.BytesIO(read(jid, "deg_1_KO_vs_Ctrl.tsv")), sep="\t")
        sig = set(deg.loc[deg["significant"], "gene"])
        check("심은 것 ≥180/200 검출", len(sig & planted) >= 180, str(len(sig & planted)))
        check("거짓 양성 ≤20", len(sig - planted) <= 20, str(len(sig - planted)))
        up = set(deg.loc[deg["direction"] == "up", "gene"])
        planted_up = {g for g in planted if df.set_index("gene_id").loc[g, ["KO_1", "KO_2", "KO_3"]].mean()
                      > df.set_index("gene_id").loc[g, ["Ctrl_1", "Ctrl_2", "Ctrl_3"]].mean()}
        check("증가 방향 = KO 에서 높음", len(up & planted_up) >= 0.9 * len(up), f"{len(up & planted_up)}/{len(up)}")
        sm = json.loads(read(jid, "summary.json"))
        check("요약·Excel·Methods 생성", {"results.xlsx", "methods.txt", "pca.png", "volcano_1_KO_vs_Ctrl.png"}
              <= set(runner.job_detail(jid)["files"]) and "DESeq2" in sm["methods"])
        h1 = hashlib.sha256(read(jid, "deg_1_KO_vs_Ctrl.tsv")).hexdigest()
        jid2, _ = run(df, base_params)
        check("같은 입력 두 번 → 같은 DEG 표", h1 == hashlib.sha256(read(jid2, "deg_1_KO_vs_Ctrl.tsv")).hexdigest())
        top = sm["comparisons"][0]["top_up"]
        check("많이 증가한 유전자는 축소 fold change 순", top == sorted(top, key=lambda r: -r["log2FC_shrunk"]))

    null, _ = synthetic(seed=2, plant=0)
    jid, st = run(null, base_params)
    if st["state"] == "done":
        deg = pd.read_csv(pd.io.common.BytesIO(read(jid, "deg_1_KO_vs_Ctrl.tsv")), sep="\t")
        check("변화 없는 데이터 → 유의 ≤2", int(deg["significant"].sum()) <= 2, str(int(deg["significant"].sum())))
    else:
        check("변화 없는 데이터 분석 완료", False, str(st.get("error")))

    tpm = synthetic(seed=3, plant=0)[0]
    tpm[SAMPLES] = tpm[SAMPLES] / tpm[SAMPLES].sum() * 1e6
    _, st = run(tpm, base_params)
    check("판정 실패가 작업 오류 코드로 (tpm_like)", st["state"] == "failed" and st["error"] == "tpm_like", str(st["error"]))
    _, st = run(synthetic(seed=4, plant=0)[0], {**base_params, "species": "mouse"})
    check("종 불일치 거부", st["error"] == "species_mismatch", str(st["error"]))

    # 오류 코드가 화면 문구 키 그대로 전달되는지 (숫자 포함 코드)
    jd = Path(os.environ["ANALYSIS_DATA_DIR"]) / "fake"
    jd.mkdir(parents=True, exist_ok=True)
    (jd / "log.txt").write_text("...\n[pipeline-error] deseq2_failed\nRscript exited 1\n")
    check("오류 코드 deseq2_failed 그대로", runner._classify_failure(jd, 2) == "deseq2_failed")
    (jd / "log.txt").write_text("Error: cannot allocate vector of size 2 Gb\n[pipeline-error] deseq2_failed\n")
    check("메모리 부족은 메모리로 보고", runner._classify_failure(jd, 2) == "killed_memory_suspected")

    # 유전자가 적고 발현이 낮아 vst() 를 못 쓰는 경우 → 전체 변환으로 대체
    small = nb_table({"Ctrl": 3, "KO": 3}, 400, seed=6, mean=1.5)
    jid, st = run(small, {**base_params, "min_count": 1})
    check("저발현·소수 유전자도 완료 (vst 대체)", st["state"] == "done", str(st.get("error")))

    # 3개 그룹, 공백·하이픈 이름, 비교 2개, 교차 batch
    tri = nb_table({"Ctrl grp": 3, "KO-a": 3, "KO-b": 3}, 1500, seed=7)
    tri.loc[0, "gene_id"] = "=SUM(1,1)"
    samples3 = list(tri.columns[1:])
    g3 = {s: s.rsplit("_", 1)[0] for s in samples3}
    b3 = {s: ("b1" if s.endswith(("_1", "_2")) else "b2") for s in samples3}
    jid, st = run(tri, {"groups": g3, "batch": b3, "species": "human", "comparisons": [
        {"treat": "KO-a", "control": "Ctrl grp"}, {"treat": "KO-b", "control": "Ctrl grp"}]})
    check("그룹 3개·비교 2개·batch 완료", st["state"] == "done", str(st.get("error")))
    if st["state"] == "done":
        files = runner.job_detail(jid)["files"]
        check("비교마다 별도 결과", {"deg_1_KO-a_vs_Ctrl_grp.tsv", "deg_2_KO-b_vs_Ctrl_grp.tsv"} <= set(files),
              str([f for f in files if f.startswith("deg_")]))
        import openpyxl
        wb = openpyxl.load_workbook(pd.io.common.BytesIO(read(jid, "results.xlsx")))
        cells = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row]
        check("Excel 에 수식이 들어가지 않음", not any(isinstance(v, str) and v.startswith("=") for v in cells))
        sm = json.loads(read(jid, "summary.json"))
        check("batch 그림 문구가 Methods 에", "removeBatchEffect" in sm["methods"])

    # 기호 ID 인데 종을 잘못 고름 → GO 를 "결과 없음"이 아니라 "ID 연결 안 됨"으로
    symbols = subprocess.run([str(env / "bin" / "Rscript"), "-e",
                              "suppressMessages(library(org.Hs.eg.db)); set.seed(2);"
                              "cat(head(sample(unique(keys(org.Hs.eg.db, keytype='SYMBOL'))), 2000), sep='\\n')"],
                             capture_output=True, text=True, timeout=300).stdout.split()
    df, _ = synthetic(seed=8, ids=symbols[:2000])
    jid, st = run(df, {**base_params, "species": "mouse"})
    sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
    go = (sm.get("comparisons") or [{}])[0].get("go_status")
    check("종을 잘못 고른 기호 ID → GO id_unmapped", go == "id_unmapped", f"{st.get('error')} {go}")

    # 실제 Ensembl ID: 한 GO 용어(면역 반응) 유전자에 변화를 심으면 GO 결과에 그 계열이 나와야 한다
    rscript = env / "bin" / "Rscript"
    out = subprocess.run([str(rscript), "-e", (
        "suppressMessages(library(org.Hs.eg.db)); set.seed(1);"
        "all <- unique(keys(org.Hs.eg.db, keytype='ENSEMBL'));"
        "imm <- unique(na.omit(AnnotationDbi::select(org.Hs.eg.db, keys='GO:0006955', keytype='GOALL',"
        " columns='ENSEMBL')$ENSEMBL));"
        "cat(head(sample(imm), 150), sep='\\n'); cat('---\\n'); cat(head(sample(setdiff(all, imm)), 1850), sep='\\n')")],
        capture_output=True, text=True, timeout=300)
    imm, rest = out.stdout.split("---\n")
    imm, rest = imm.split(), rest.split()
    ids = imm + rest
    df, _ = synthetic(seed=5, ids=ids, planted_idx=np.arange(len(imm)))
    jid, st = run(df, base_params)
    sm = json.loads(read(jid, "summary.json")) if st["state"] == "done" else {}
    c = (sm.get("comparisons") or [{}])[0]
    terms = " ".join(t["Description"] for t in c.get("go_top", [])).lower()
    check("실제 ID: GO 결과에 면역 계열", c.get("go_status") == "done" and ("immun" in terms or "defense" in terms),
          f"{c.get('go_status')} {terms[:120]}")


def main() -> int:
    part_a()
    env = find_env()
    if env is None:
        print("B. 실제 분석 — 건너뜀 (분석 환경 없음: ./scripts/install.sh --with-analysis 또는 ANALYSIS_ENV)")
    else:
        from analysis import runner
        if not runner.availability()["enabled"]:
            print(f"B. 실제 분석 — 건너뜀 ({runner.availability()['reasons']})")
        else:
            part_b(env)
    passed = sum(ok for _, ok, _ in results)
    print(f"\nOVERALL: {passed}/{len(results)}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)

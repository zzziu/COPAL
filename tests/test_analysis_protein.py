"""단백질 exp/DEP 파이프라인(P2) 테스트 — LLM·네트워크 불필요.

A. 입력 판정 (분석 환경 없이 돈다)
   MaxQuant: 오염·역서열·site 행 제거 수, LFQ 우선·없으면 Intensity(경고), 0 → 결측(-Inf 없음)
   일반 표: "NA" 섞인 열, DIA-NN 식 경로 샘플 이름 정리, 이미 log2 인 값(경고), 음수 거부,
            글자 섞인 열 거부, 샘플·단백질 수 하한, 그룹 제안
B. 실제 분석 (분석 환경 ./aenv 또는 ANALYSIS_ENV 가 있을 때만) — tests/_proteomics_fixture.py
   6개 샘플 모두에서 측정된 심은 단백질 ≥75% 검출, 심지 않은 단백질의 거짓 양성 ≤1%,
   KO 에만 있는 단백질 10개는 모두 imputation_driven·증가, 변화 없는 데이터 유의 ≤3,
   같은 입력 두 번 → 같은 DEP 표(시드 고정), batch·일반 표·log2 입력 완료, Excel 에 수식 없음
   GO: 실제 기호(사람·마우스)·UniProt 만 있는 표 → 심은 GO 과정이 나옴, 종 없음·가짜 이름·유의 부족은
       각각 skipped_no_species·id_unmapped·skipped_too_few_genes, 종을 골라도 DEP 표는 같음

Run:
    ./env/bin/python tests/test_analysis_protein.py
"""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
TMP = Path(tempfile.mkdtemp(prefix="copal_prot_test_"))
os.environ.update({"ANALYSIS_DATA_DIR": str(TMP / "data"), "ANALYSIS_INPUT_DIRS": str(TMP / "in"),
                   "ANALYSIS_MEM_GB": "4", "DEPLOYMENT_MODE": "local"})
(TMP / "in").mkdir()

from _proteomics_fixture import SAMPLES, make, real_names  # noqa: E402
from analysis.pipelines.protein import detect  # noqa: E402

results: list[tuple[str, bool, str]] = []
GROUPS = {s: s.split("_")[0] for s in SAMPLES}


def check(name: str, ok: bool, info: str = "") -> None:
    results.append((name, ok, info))
    print(f"  {'✓' if ok else '✗'} {name}" + (f"  — {info}" if info and not ok else ""))


def write(df: pd.DataFrame, name: str) -> Path:
    path = TMP / "in" / name
    df.to_csv(path, sep="\t" if name.endswith((".txt", ".tsv")) else ",", index=False)
    return path


def matrix_from(mq: pd.DataFrame, log2: bool = False) -> pd.DataFrame:
    """MaxQuant 표에서 일반 행렬(결측은 빈칸)을 만든다."""
    mq = mq[mq["Potential contaminant"] != "+"]
    mq = mq[(mq["Reverse"] != "+") & (mq["Only identified by site"] != "+")]
    m = mq[[f"LFQ intensity {s}" for s in SAMPLES]].replace(0, np.nan)
    if log2:
        m = np.log2(m)
    m.columns = SAMPLES
    m.insert(0, "Protein", mq["Protein IDs"].to_numpy())
    m.insert(1, "Genes", mq["Gene names"].to_numpy())
    return m


def part_a() -> None:
    print("A. 입력 판정")
    mq, _, _ = make()
    res = detect.inspect(write(mq, "proteinGroups.txt"))
    info = res["info"]
    check("MaxQuant 인식·LFQ 사용", res["ok"] and info.get("format") == "maxquant"
          and info.get("value_kind") == "LFQ intensity", str(res["errors"]))
    check("오염 20·역서열 15·site 5 제거",
          info.get("removed") == {"Reverse": 15, "Potential contaminant": 20, "Only identified by site": 5},
          str(info.get("removed")))
    check("그룹 제안 Ctrl/KO", res["group_suggestion"] == GROUPS)
    old_mq = mq.rename(columns={"Potential contaminant": "Contaminant"})  # MaxQuant 1.5 이전 열 이름
    res = detect.inspect(write(old_mq, "pg_old.txt"))
    check("옛 'Contaminant' 열도 거름",
          res["ok"] and res["info"].get("removed", {}).get("Potential contaminant") == 20
          and "contaminant_filter_unavailable" not in res["warnings"], str(res["info"].get("removed")))
    mat, meta = detect.load_intensities(TMP / "in" / "proteinGroups.txt")
    check("0 → 결측, -Inf 없음", not np.isinf(mat.to_numpy()).any() and mat.isna().any().any())
    no_lfq = mq.drop(columns=[c for c in mq.columns if c.startswith("LFQ intensity ")])
    res = detect.inspect(write(no_lfq, "pg_intensity.txt"))
    check("LFQ 없으면 Intensity + 경고", res["ok"] and res["info"]["value_kind"] == "Intensity"
          and "intensity_not_lfq" in res["warnings"])

    m = matrix_from(mq)
    p = TMP / "in" / "matrix_na.tsv"
    m.to_csv(p, sep="\t", index=False, na_rep="NA")
    res = detect.inspect(p)
    check("일반 표 (빈칸 NA)", res["ok"] and res["info"]["format"] == "matrix"
          and res["info"]["n_samples"] == 6, str(res["errors"]))
    dia = m.copy()
    dia.columns = ["Protein.Group", "Genes"] + [f"D:\\runs\\2026\\{s}.raw" for s in SAMPLES]
    res = detect.inspect(write(dia, "report.pg_matrix.tsv"))
    check("DIA-NN 경로 샘플 이름 → 파일 이름", res["ok"] and res["info"]["samples"] == SAMPLES,
          str(res["info"].get("samples")))
    res = detect.inspect(write(matrix_from(mq, log2=True), "log2.csv"))
    check("이미 log2 인 값 → 경고하고 그대로", res["ok"] and "already_log2" in res["warnings"])
    neg = matrix_from(mq); neg.loc[neg.index[0], "KO_1"] = -100
    res = detect.inspect(write(neg, "neg.csv"))
    check("log 아닌 값에 음수 → 거부", res["errors"] == ["negative_values"], str(res["errors"]))
    mixed = matrix_from(mq).astype({"KO_2": object}); mixed.loc[mixed.index[:3], "KO_2"] = "1,234"
    mixed["KO_2"] = mixed["KO_2"].fillna("5000")
    res = detect.inspect(write(mixed, "mixed.csv"))
    check("숫자에 글자 섞인 열 거부", res["errors"] == ["non_numeric_sample"], str(res["errors"]))
    res = detect.inspect(write(matrix_from(mq).iloc[:30], "few.csv"))
    check("단백질 50개 미만 거부", res["errors"] == ["too_few_proteins"], str(res["errors"]))
    res = detect.inspect(write(matrix_from(mq).iloc[:, :5], "few_samples.csv"))
    check("샘플 4개 미만 거부", res["errors"] == ["too_few_samples"], str(res["errors"]))

    lg = matrix_from(mq, log2=True); lg.insert(2, "Peptides", np.arange(len(lg)) % 120 + 1)
    lg.insert(3, "Sequence coverage [%]", 55.5)
    res = detect.inspect(write(lg, "log2_annot.csv"))
    check("log2 표 + 숫자 주석 열 → 주석 열 빼고 log2 로", res["ok"] and "already_log2" in res["warnings"]
          and res["info"]["samples"] == SAMPLES, f"{res['errors']} {res['info'].get('samples')}")
    mix = matrix_from(mq)
    for s_ in SAMPLES[:3]:
        mix[s_] = np.log2(mix[s_])
    res = detect.inspect(write(mix, "mixed_scale.csv"))
    check("log2·원래 값 섞임 → 거부", res["errors"] == ["mixed_scales"], str(res["errors"]))
    ratio = matrix_from(mq)
    rng = np.random.default_rng(3)
    ratio[SAMPLES] = 2 ** rng.normal(0, 1, (len(ratio), 6))
    res = detect.inspect(write(ratio, "ratio.csv"))
    check("비율 값 → 척도 판단 불가로 거부", res["errors"] == ["ambiguous_scale"], str(res["errors"]))
    dia = matrix_from(mq)
    dia.insert(1, "Protein.Names", np.nan)
    dia["Genes"] = np.nan
    dia.loc[dia.index[:5], "Genes"] = "ABC"
    dia.insert(2, "Note", np.nan)
    dia.loc[dia.index[:3], "Note"] = "check"
    res = detect.inspect(write(dia, "dia_empty.tsv"))
    check("빈 글자 열·드문 메모 열은 샘플이 아님", res["ok"] and res["info"]["samples"] == SAMPLES,
          f"{res['errors']} {res['info'].get('samples')}")
    sil = mq.copy(); sil["Ratio H/L Ctrl_1"] = 1.0
    res = detect.inspect(write(sil, "silac.txt"))
    check("SILAC 표 → 지원 안 함", res["errors"] == ["unsupported_labeling"], str(res["errors"]))
    nof = mq.drop(columns=["Reverse", "Potential contaminant", "Only identified by site"])
    res = detect.inspect(write(nof, "nofilter.txt"))
    check("필터 열 없음 → 경고", res["ok"] and "contaminant_filter_unavailable" in res["warnings"])
    ids = matrix_from(mq)
    ids.iloc[0, 0], ids.iloc[1, 0], ids.iloc[2, 0], ids.iloc[3, 0], ids.iloc[4, 0] = "P0", "P0", "P0#1", "NA", np.nan
    p_ids = write(ids, "ids.csv")
    w: list[str] = []
    mat, _ = detect.load_intensities(p_ids, collect=w)
    # "NA"·빈 ID 는 읽을 때 결측이 되어 빠진다 (화면·작업 같은 동작, 경고)
    check("중복 ID 는 겹치지 않게 바꾸고, 빈·'NA' ID 는 경고하고 뺌",
          mat.index.is_unique and {"P0", "P0#1", "P0#1#1"} <= set(mat.index)
          and "blank_ids_dropped" in w and "NA" not in mat.index, str(list(mat.index[:5])))
    # GO 용 종 추정 (화면 기본값)
    mq0, _, _ = make(seed=5, n=200, planted=0, only_ko=0)
    mm = mq0.copy()
    mm["Fasta headers"] = [f">sp|Q{i:05d}|X_MOUSE Foo OS=Mus musculus OX=10090" for i in range(len(mm))]
    check("종 추정: FASTA 헤더 OS=Mus musculus → mouse",
          detect.inspect(write(mm, "pg_mouse_hdr.txt"))["info"].get("species_guess") == "mouse")
    mm = mq0.copy()
    mm["Gene names"] = [f"Gm{i}a;Gm{i}b" for i in range(len(mm))]
    check("종 추정: 마우스 꼴 기호(Actb) → mouse",
          detect.inspect(write(mm, "pg_mouse_sym.txt"))["info"].get("species_guess") == "mouse")
    m0 = matrix_from(mq0).drop(columns=["Genes"])
    check("종 추정: 유전자 열 없고 ID 만 → 모름(None)",
          detect.inspect(write(m0, "noguess.csv"))["info"].get("species_guess") is None)
    m0["Protein"] = [f"sp|P{i:05d}|G{i}_HUMAN" for i in range(len(m0))]
    check("종 추정: DIA-NN 식 _HUMAN ID → human",
          detect.inspect(write(m0, "human_ids.csv"))["info"].get("species_guess") == "human")
    # 분석 환경(pandas 3)에서도 같은 판정이 나오는지 — 화면과 작업이 어긋나지 않게
    env = find_env()
    if env is not None:
        import subprocess
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import detect; "
                "r = detect.inspect(sys.argv[2]); i = r['info']; "
                "print(json.dumps([r['ok'], r['errors'], sorted(r['warnings']), i.get('n_proteins'), i.get('samples'), "
                "i.get('species_guess')]))")
        for f in ("ids.csv", "dia_empty.tsv", "log2_annot.csv", "proteinGroups.txt"):
            out = subprocess.run([str(env / "bin" / "python"), "-c", code,
                                  str(ROOT / "analysis" / "pipelines" / "protein"), str(TMP / "in" / f)],
                                 capture_output=True, text=True, timeout=120)
            here = detect.inspect(TMP / "in" / f)
            mine = [here["ok"], here["errors"], sorted(here["warnings"]), here["info"].get("n_proteins"),
                    here["info"].get("samples"), here["info"].get("species_guess")]
            check(f"pandas 2·3 판정 일치: {f}", out.stdout.strip() == json.dumps(mine),
                  f"aenv={out.stdout.strip()[:120]} api={json.dumps(mine)[:120]} {out.stderr[-200:]}")


def find_env() -> Path | None:
    for cand in (os.environ.get("ANALYSIS_ENV"), str(ROOT / "aenv")):
        if cand and (Path(cand) / "bin" / "Rscript").exists():
            return Path(cand)
    return None


def part_b(env: Path) -> None:
    os.environ["ANALYSIS_ENV"] = str(env)
    from analysis import inputs, runner
    r = runner.get_runner()

    def run(path: Path, params: dict) -> tuple[str, dict]:
        iid = inputs.save_upload(path.name, path.read_bytes())
        jid = r.start("protein_dep", iid, params)
        while runner.read_status(jid)["state"] == "running":
            time.sleep(0.5)
        return jid, runner.read_status(jid)

    def read(jid: str, name: str) -> bytes:
        with os.fdopen(runner.open_result(jid, name), "rb") as f:
            return f.read()

    base = {"groups": GROUPS, "comparisons": [{"treat": "KO", "control": "Ctrl"}]}
    print("B. 실제 분석")
    mq, planted, ko_only = make(seed=1)
    path = write(mq, "pg1.txt")
    jid, st = run(path, base)
    check("합성 MaxQuant 분석 완료", st["state"] == "done", str(st.get("error")))
    if st["state"] != "done":
        print(runner.job_detail(jid)["log_tail"][-1500:])
        return
    dep = pd.read_csv(io.BytesIO(read(jid, "dep_1_KO_vs_Ctrl.tsv")), sep="\t").set_index("protein")
    sig = set(dep.index[dep["significant"]])
    lfq = mq.set_index("Protein IDs")[[f"LFQ intensity {s}" for s in SAMPLES]]
    full = set(lfq.index[(lfq > 0).all(axis=1)])
    pl_full = planted & full
    check("모두 측정된 심은 단백질 ≥75% 검출", len(sig & pl_full) >= 0.75 * len(pl_full),
          f"{len(sig & pl_full)}/{len(pl_full)}")
    null_tested = set(dep.index) - planted - ko_only
    fp = sig & null_tested
    check("심지 않은 단백질 거짓 양성 ≤1%", len(fp) <= 0.01 * len(null_tested), f"{len(fp)}/{len(null_tested)}")
    drv = set(dep.index[dep["imputation_driven"]])
    check("KO 전용 10개 모두 imputation_driven", ko_only <= drv, f"{len(ko_only & drv)}/10")
    check("KO 전용 10개는 증가로 판정", set(dep.loc[list(ko_only), "direction"]) == {"up"},
          str(dep.loc[list(ko_only), "direction"].value_counts().to_dict()))
    files = set(runner.job_detail(jid)["files"])
    check("결과 파일", {"results.xlsx", "methods.txt", "missing_values.png", "normalization.png", "pca.png",
                        "volcano_1_KO_vs_Ctrl.png", "expression_imputed.tsv"} <= files, str(files))
    sm = json.loads(read(jid, "summary.json"))
    c0 = sm["comparisons"][0]
    check("보통 데이터 → 정규화 경고 없음 (최빈값 0 근처)",
          c0.get("normalization_skew") is False and c0.get("logfc_mode") is not None
          and abs(c0["logfc_mode"]) < 0.2, str(c0.get("logfc_mode")))
    check("Methods 에 시드·MinProb·제거 수", "seed 1" in sm["methods"] and "MinProb" in sm["methods"]
          and "reverse (15)" in sm["methods"])
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(read(jid, "results.xlsx")))
    cells = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row]
    check("Excel 에 수식 없음", not any(isinstance(v, str) and v.startswith("=") for v in cells))
    h1 = hashlib.sha256(read(jid, "dep_1_KO_vs_Ctrl.tsv")).hexdigest()
    jid2, _ = run(path, base)
    check("같은 입력 두 번 → 같은 DEP 표 (시드 고정)",
          h1 == hashlib.sha256(read(jid2, "dep_1_KO_vs_Ctrl.tsv")).hexdigest())
    jid3, _ = run(path, {**base, "seed": 7})
    check("시드를 바꾸면 대체값이 달라짐", read(jid, "expression_imputed.tsv") != read(jid3, "expression_imputed.tsv"))

    skew, _, _ = make(seed=3, planted=450, only_ko=0, effect=1.6, one_sided=True)
    jid, st = run(write(skew, "pg_skew.txt"), base)
    c = json.loads(read(jid, "summary.json"))["comparisons"][0] if st["state"] == "done" else {}
    check("30% 가 한 방향으로 증가 → 정규화 경고, 최빈값 음수",
          c.get("normalization_skew") is True and (c.get("logfc_mode") or 0) <= -0.3, str(c.get("logfc_mode")))
    if st["state"] == "done":
        wb = openpyxl.load_workbook(io.BytesIO(read(jid, "results.xlsx")))
        cells = [str(x.value) for x in wb["Summary"]["A"]]
        check("Excel 요약에 정규화 점검 줄", any("normalization check" in v for v in cells))

    small, _, _ = make(seed=4, n=90, planted=0, only_ko=0)
    jid, st = run(write(small, "pg_small.txt"), base)
    c = json.loads(read(jid, "summary.json"))["comparisons"][0] if st["state"] == "done" else {}
    check("실측 단백질 100개 미만 → 점검 못 함으로 표시", c.get("normalization_check") == "skipped"
          and c.get("logfc_mode") is None and 0 < c.get("n_mode_proteins", 0) < 100, str(c.get("n_mode_proteins")))
    if st["state"] == "done":
        wb = openpyxl.load_workbook(io.BytesIO(read(jid, "results.xlsx")))
        check("Excel 요약에 '점검 못 함' 줄", any("not run" in str(x.value) for x in wb["Summary"]["B"]))

    nul, _, _ = make(seed=2, planted=0, only_ko=0)
    jid, st = run(write(nul, "pg_null.txt"), base)
    if st["state"] == "done":
        d = pd.read_csv(io.BytesIO(read(jid, "dep_1_KO_vs_Ctrl.tsv")), sep="\t")
        check("변화 없는 데이터 → 유의 ≤3", int(d["significant"].sum()) <= 3, str(int(d["significant"].sum())))
        c = json.loads(read(jid, "summary.json"))["comparisons"][0]
        check("변화 없는 데이터 → 점검은 하고 경고 없음",
              c.get("normalization_check") == "ok" and c.get("logfc_mode") is not None
              and c.get("normalization_skew") is False, str(c.get("logfc_mode")))
    else:
        check("변화 없는 데이터 분석 완료", False, str(st.get("error")))

    batch = {s: ("b1" if s.endswith(("_1", "_2")) else "b2") for s in SAMPLES}
    _, st = run(path, {**base, "batch": batch})
    check("batch 보정 분석 완료", st["state"] == "done", str(st.get("error")))
    m = matrix_from(mq)
    _, st = run(write(m, "matrix.csv"), base)
    check("일반 표 분석 완료", st["state"] == "done", str(st.get("error")))
    _, st = run(write(matrix_from(mq, log2=True), "matrix_log2.csv"), base)
    check("log2 입력 분석 완료", st["state"] == "done", str(st.get("error")))
    _, st = run(write(matrix_from(mq).iloc[:30], "few.csv"), base)
    check("판정 실패가 작업 오류 코드로", st["error"] == "too_few_proteins", str(st.get("error")))
    top = sm["comparisons"][0]
    check("상위 표는 측정 기반만", all(not r["imputation_driven"] for r in top["top_up"] + top["top_down"])
          and len(top["imputation_driven"]) >= 10, str(len(top["imputation_driven"])))
    check("증가·감소 수 = 측정 기반 + 대체값 의존", top["n_up"] + top["n_down"]
          == top["n_up_measured"] + top["n_down_measured"] + top["n_sig_imputation_driven"])
    _, st = run(TMP / "in" / "ids.csv", base)
    check("빈·중복·'NA' ID 표도 분석 완료", st["state"] == "done", str(st.get("error")))
    sparse = matrix_from(mq).iloc[:80].copy()
    sparse.loc[sparse.index[5:], [SAMPLES[0], SAMPLES[3]]] = np.nan  # 두 그룹 모두 3/3 기준 미달
    _, st = run(write(sparse, "sparse.csv"), {**base, "min_valid_frac": 1.0})
    check("필터 뒤 단백질 부족 → 전용 오류 코드", st["error"] == "too_few_after_filter", str(st.get("error")))
    tri, _, _ = make(seed=4)
    tri3 = matrix_from(tri)
    for s_ in ("C_1", "C_2", "C_3"):
        tri3[s_] = tri3["KO_1"] * 1.05
    g3 = {**GROUPS, "C_1": "C", "C_2": "C", "C_3": "C"}
    _, st = run(write(tri3, "tri.csv"), {"groups": g3, "comparisons": [{"treat": "KO", "control": "Ctrl"},
                                                                       {"treat": "C", "control": "Ctrl"}]})
    check("그룹 3개·비교 2개 완료", st["state"] == "done", str(st.get("error")))

    # GO — 종을 고르지 않은 첫 실행(가짜 이름)은 GO 를 하지 않는다
    check("종 없음 → GO skipped_no_species", sm["comparisons"][0].get("go_status") == "skipped_no_species",
          str(sm["comparisons"][0].get("go_status")))
    jh, st = run(path, {**base, "species": "human"})
    if st["state"] == "done":
        ch = json.loads(read(jh, "summary.json"))["comparisons"][0]
        check("가짜 이름(GENE0…) + human → GO id_unmapped", ch.get("go_status") == "id_unmapped",
              f"{ch.get('go_status')} {ch.get('go_id_map_rate')}")
        check("종을 골라도 DEP 표는 같음",
              h1 == hashlib.sha256(read(jh, "dep_1_KO_vs_Ctrl.tsv")).hexdigest())
    else:
        check("가짜 이름 + human 분석 완료", False, str(st.get("error")))
    rscript = str(env / "bin" / "Rscript")
    genes, ids, pool = real_names(rscript)
    real, _, _ = make(seed=6, genes=genes, ids=ids, planted_pool=pool)
    rpath = write(real, "pg_real.txt")
    check("실제 사람 기호 → 종 추정 human", detect.inspect(rpath)["info"].get("species_guess") == "human")
    jr, st = run(rpath, {**base, "species": "human"})
    cr = json.loads(read(jr, "summary.json"))["comparisons"][0] if st["state"] == "done" else {}
    terms = " ".join(t["Description"] for t in cr.get("go_top", [])).lower()
    check("실제 기호 + human → GO done, 면역 계열이 상위", cr.get("go_status") == "done"
          and ("immun" in terms or "defense" in terms), f"{st.get('error')} {cr.get('go_status')} {terms[:100]}")
    check("GO 는 기호로 연결, 배경 ≤ 검정한 단백질",
          cr.get("go_keytype") == "SYMBOL" and (cr.get("go_id_map_rate") or 0) > 0.9
          and 0 < (cr.get("go_n_universe") or 0) <= cr.get("n_tested", 0), str({k: cr.get(k) for k in (
              "go_keytype", "go_id_map_rate", "go_n_universe", "n_tested")}))
    if st["state"] == "done":
        files = set(runner.job_detail(jr)["files"])
        check("GO 표·그림 파일", {"go_1_KO_vs_Ctrl.tsv", "go_1_KO_vs_Ctrl.png"} <= files, str(files))
        wb = openpyxl.load_workbook(io.BytesIO(read(jr, "results.xlsx")))
        check("Excel 에 GO 시트·요약 줄", any(n.startswith("1 GO") for n in wb.sheetnames)
              and any("— GO" in str(x.value) for x in wb["Summary"]["A"]), str(wb.sheetnames))
        msm = json.loads(read(jr, "summary.json"))
        check("Methods 에 GO·배경 설명", "clusterProfiler" in msm["methods"]
              and "all tested proteins as the background" in msm["methods"])
    # 유전자 이름이 빈 단백질은 GO 유전자 수에 들어가지 않는다 (ID 로 대신 채운 이름이 세어지면 안 됨)
    holes = real.copy()
    holes.loc[holes.index[:1500:2], "Gene names"] = ""
    fake = [f"P{i:05d}" for i in range(1500)]  # UniProt 으로 대신 연결되지 않게 ID 는 가짜로
    holes.loc[holes.index[:1500], "Protein IDs"] = fake
    holes.loc[holes.index[:1500], "Majority protein IDs"] = fake
    jr, st = run(write(holes, "pg_real_holes.txt"), {**base, "species": "human"})
    chh = json.loads(read(jr, "summary.json"))["comparisons"][0] if st["state"] == "done" else {}
    nsig = chh.get("n_up", 0) + chh.get("n_down", 0)
    check("이름 빈 단백질은 GO 유전자 수에서 빠짐", st["state"] == "done"
          and 0 < (chh.get("go_n_genes") or 0) <= 0.6 * nsig and (chh.get("go_n_universe") or 0) <= 800,
          f"{st.get('error')} genes={chh.get('go_n_genes')} sig={nsig} univ={chh.get('go_n_universe')}")
    # UniProt accession 만 있는 일반 표 (유전자 열 없음)
    um = matrix_from(real).drop(columns=["Genes"])
    jr, st = run(write(um, "uniprot_only.csv"), {**base, "species": "human"})
    cu = json.loads(read(jr, "summary.json"))["comparisons"][0] if st["state"] == "done" else {}
    check("UniProt ID 만 있는 표 → UNIPROT 로 연결해 GO done",
          cu.get("go_status") == "done" and cu.get("go_keytype") == "UNIPROT",
          f"{st.get('error')} {cu.get('go_status')} {cu.get('go_keytype')} {cu.get('go_id_map_rate')}")
    # 유의 부족
    few, _, _ = make(seed=2, planted=0, only_ko=0, genes=genes, ids=ids)
    jr, st = run(write(few, "pg_real_null.txt"), {**base, "species": "human"})
    cf = json.loads(read(jr, "summary.json"))["comparisons"][0] if st["state"] == "done" else {}
    check("유의 유전자 < 10 → skipped_too_few_genes", cf.get("go_status") == "skipped_too_few_genes",
          f"{st.get('error')} {cf.get('go_status')}")
    # 마우스
    mg, mi, mpool = real_names(rscript, species="mouse")
    mouse, _, _ = make(seed=7, genes=mg, ids=mi, planted_pool=mpool)
    mpath = write(mouse, "pg_mouse.txt")
    check("실제 마우스 기호 → 종 추정 mouse", detect.inspect(mpath)["info"].get("species_guess") == "mouse")
    jr, st = run(mpath, {**base, "species": "mouse"})
    cm = json.loads(read(jr, "summary.json"))["comparisons"][0] if st["state"] == "done" else {}
    check("마우스 기호 + mouse → GO done", cm.get("go_status") == "done",
          f"{st.get('error')} {cm.get('go_status')} {cm.get('go_id_map_rate')}")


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

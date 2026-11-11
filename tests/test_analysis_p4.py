"""데이터 분석 P4 테스트 — 화면 문구·쉬운 말 요약·예제·Insight 연결. LLM·네트워크 불필요.

  1. 화면 문구: 분석 화면 모듈의 KO·EN 문구 키가 서로 같다
  2. 파이프라인·판정·실행기 소스에 나오는 모든 오류·경고 코드에 KO·EN 문구가 있다
     (새 코드를 추가하고 문구를 잊으면 화면에 키 이름이 그대로 나간다)
  3. 쉬운 말 요약: 표에 있는 숫자·이름만 쓴 문장은 통과, 없는 숫자·유전자·인과 표현은 고정 문장으로 대체,
     LLM 실패도 고정 문장으로
  4. 예제 3개가 자동 확인을 통과한다 (분석 환경·참조 데이터가 있으면 실제 분석까지 — RNA 는 GO 에 면역 계열,
     단백질은 종 추정 human·GO 에 면역 계열, VCF 는 ClinVar 병원성이 1개 이상)
  5. Insight 로 넘긴 표가 Insight 입력 화면에 올라가 있고 시작 버튼이 켜진다

Run:
    ./env/bin/python tests/test_analysis_p4.py
"""
import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="copal_p4_test_"))
os.environ.update({"ANALYSIS_DATA_DIR": str(TMP / "data"), "ANALYSIS_INPUT_DIRS": str(TMP / "in"),
                   "ANALYSIS_MEM_GB": "6", "DEPLOYMENT_MODE": "local"})
(TMP / "in").mkdir()

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, info: str = "") -> None:
    results.append((name, ok, info))
    print(f"  {'✓' if ok else '✗'} {name}" + (f"  — {info}" if info and not ok else ""))


def part_texts() -> None:
    print("1·2. 화면 문구")
    from web.components import analysis_protein, analysis_rna, analysis_vcf, analysis_view
    tables = {"analysis_view._I18N": analysis_view._I18N, "analysis_view._ERRORS": analysis_view._ERRORS,
              "analysis_rna.T": analysis_rna.T, "analysis_protein.T": analysis_protein.T,
              "analysis_vcf.T": analysis_vcf.T}
    for name, t in tables.items():
        diff = set(t["ko"]) ^ set(t["en"])
        check(f"KO·EN 키 같음: {name}", not diff, str(sorted(diff)[:8]))

    src = ""
    for p in list((ROOT / "analysis").rglob("*.py")) + list((ROOT / "analysis").rglob("*.R")):
        src += p.read_text(encoding="utf-8") + "\n"
    errors = set(re.findall(r'(?:fail|CheckError|CountTableError|JobError|InputError)\(\s*"([a-z0-9_]+)"', src))
    errors |= set(re.findall(r"\[pipeline-error\] ([a-z0-9_]+)", src))
    warns = set(re.findall(r'(?:warn|warnings|collect)\.append\("([a-z0-9_]+)"\)', src))
    warns |= set(re.findall(r'\("([a-z_]+)", (?:dropped|n_|mismatch)', src))  # VCF 개수 경고
    internal = {"bad_job_id", "bad_file_name", "file_not_found", "job_not_done", "unknown_pipeline_internal"}
    err_ko, err_en = analysis_view._ERRORS["ko"], analysis_view._ERRORS["en"]
    missing_err = sorted(c for c in errors - internal if not (c in err_ko and c in err_en)
                         and not (f"reason_{c}" in analysis_view._I18N["ko"]))
    check("모든 오류 코드에 KO·EN 문구", not missing_err, str(missing_err))
    warn_tables = [analysis_rna.T, analysis_protein.T, analysis_vcf.T]
    missing_w = sorted(w for w in warns if not any(f"warn_{w}" in t["ko"] and f"warn_{w}" in t["en"]
                                                   for t in warn_tables))
    check("모든 경고 코드에 KO·EN 문구", not missing_w, str(missing_w))


def part_interpret() -> None:
    print("3. 쉬운 말 요약")
    from analysis import interpret
    sm = {"groups": {"Ctrl": ["c1", "c2", "c3"], "KO": ["k1", "k2", "k3"]},
          "comparisons": [{"treat": "KO", "control": "Ctrl", "n_up": 120, "n_down": 87, "n_tested": 15234,
                           "top_up": [{"gene": "IL6", "log2FC_shrunk": 3.21, "padj": 1.2e-8}],
                           "top_down": [{"gene": "ALB", "log2FC_shrunk": -2.5, "padj": 3e-6}],
                           "go_top": [{"Description": "inflammatory response", "p.adjust": 1e-5, "Count": 12}]}]}

    class Fake:
        def __init__(self, t, err=False):
            self.t, self.err = t, err

        async def generate(self, *a, **k):
            if self.err:
                raise RuntimeError("down")
            return self.t

    def run(t, lang="ko", err=False):
        return asyncio.run(interpret.summarize(Fake(t, err), "m", "rnaseq_deg", sm, lang))

    ok = run("Ctrl 에 비해 KO 에서 유전자 120개가 증가하고 87개가 감소했습니다 (검정 15,234개). IL6 이 가장 많이 "
             "증가했고(log2FC 3.21), 염증 반응 관련 GO 과정이 많이 나왔습니다.")
    check("표의 숫자·이름만 쓴 요약 통과", ok["source"] == "llm", str(ok["problems"]))
    for label, t in (("없는 숫자", "KO 에서 유전자 125개가 증가했습니다."),
                     ("없는 유전자", "KO 에서 TNF 가 가장 많이 증가했습니다."),
                     ("조사가 붙은 없는 유전자", "BRCA1이 가장 많이 증가했습니다."),
                     ("단위가 붙은 없는 숫자", "총999개 유전자를 검정했습니다."),
                     ("부호를 뒤집은 값", "IL6 은 log2FC -3.21 로 감소했습니다."),
                     ("소문자 유전자 이름", "Tnf 도 증가했습니다."),
                     ("그룹 이름 풀어 쓰기", "knockout 그룹에서 증가했습니다."),
                     ("지어낸 작은 수", "7개 그룹을 비교했습니다."),
                     ("배수 표현", "IL6 이 두 배 늘었습니다."),
                     ("인과 표현", "KO 에서 IL6 증가가 염증을 유발합니다."),
                     ("영어 인과", "IL6 increase causes inflammation in KO."),
                     ("영어 풀어 쓰기", "The knockout reduces inflammation.")):
        r = run(t, "en" if label.startswith("영어") else "ko")
        check(f"{label} → 고정 문장", r["source"] == "template" and "120" in r["text"], str(r["problems"]))
    # 그룹 이름 Treated 가 금지어(treat)에 걸리지 않고, 고정 문장은 스스로의 검사를 통과한다
    sm_t = {**sm, "groups": {"Control": [1, 2, 3], "Treated": [1, 2, 3]},
            "comparisons": [{**sm["comparisons"][0], "treat": "Treated", "control": "Control"}]}
    for lang in ("ko", "en"):
        t = interpret.template("rnaseq_deg", sm_t, lang)
        check(f"Control/Treated 고정 문장 자기 검사 통과 ({lang})", not interpret.check(t, interpret.facts("rnaseq_deg", sm_t), lang),
              str(interpret.check(t, interpret.facts("rnaseq_deg", sm_t), lang)))
    r = asyncio.run(interpret.summarize(Fake("Control 에 비해 Treated 에서 유전자 120개가 증가했고 2 그룹을 비교했습니다."),
                                        "m", "rnaseq_deg", sm_t, "ko"))
    check("Treated 그룹 문장 통과", r["source"] == "llm", str(r["problems"]))
    check("요약 파일 없으면 문장을 만들지 않음",
          interpret.template("vcf_annotate", {}, "ko") == "" and interpret.template("rnaseq_deg", {}, "en") == "")
    r = run("", err=True)
    check("LLM 실패 → 고정 문장", r["source"] == "template" and r["problems"][0].startswith("llm_error"))
    for pipe, s in (("protein_dep", {**sm, "comparisons": [{**sm["comparisons"][0], "n_sig_imputation_driven": 5}]}),
                    ("vcf_annotate", {"n_variants": 30, "snps": 28, "indels": 2, "n_high": 3, "clinvar_used": True,
                                      "clinvar_pathogenic": 4, "clinvar_matched": 20, "mode": "germline",
                                      "top_genes": [{"gene": "BRCA1", "n_high": 2, "n_moderate": 1, "n_samples": 1}]})):
        for lang in ("ko", "en"):
            t = interpret.template(pipe, s, lang)
            check(f"고정 문장 {pipe} {lang}", t and not interpret.check(t, interpret.facts(pipe, s), lang), t[:80])
    skew = {**sm, "comparisons": [{**sm["comparisons"][0], "logfc_mode": -0.6, "normalization_skew": True}]}
    for lang, word in (("ko", "감소로"), ("en", "decreased")):
        t = interpret.template("protein_dep", skew, lang)
        f = interpret.facts("protein_dep", skew)
        check(f"정규화 경고 고정 문장 ({lang})", "-0.60" in t and word in t and not interpret.check(t, f, lang),
              str(interpret.check(t, f, lang)) + t[-120:])
    check("정규화 경고가 LLM 사실에 들어감", "peaks at -0.60" in f["text"])
    bad = interpret.check("측정값의 log2FC 가 0.60 근처에 몰려 있습니다.", f, "ko")
    check("부호를 뺀 최빈값은 거부", "number:0.60" in bad, str(bad))
    plain = interpret.template("protein_dep", sm, "ko")
    check("경고 없으면 정규화 문장 없음", "log2FC 가 0 이 아닌" not in plain)
    pf = interpret.facts("protein_dep", sm)
    check("단백질 GO 용어가 LLM 사실에 들어감", "GO term enriched: inflammatory response" in pf["text"], pf["text"][-200:])


def find_env() -> Path | None:
    for cand in (os.environ.get("ANALYSIS_ENV"), str(ROOT / "aenv")):
        if cand and (Path(cand) / "bin" / "Rscript").exists():
            return Path(cand)
    return None


def part_examples() -> None:
    print("4. 예제")
    from analysis import inputs
    from analysis.pipelines.protein import detect as pd_
    from analysis.pipelines.rnaseq import detect as rd
    from analysis.pipelines.vcf import detect as vd
    ex = ROOT / "analysis" / "examples"
    r = rd.inspect(ex / inputs.EXAMPLES["rnaseq_deg"])
    check("RNA 예제 판정·그룹 제안", r["ok"] and set(r["group_suggestion"].values()) == {"Control", "Treated"}
          and r["control_suggestion"] == "Control", str(r["errors"]))
    r = pd_.inspect(ex / inputs.EXAMPLES["protein_dep"])
    check("단백질 예제 판정", r["ok"] and set(r["group_suggestion"].values()) == {"Control", "Treated"}, str(r["errors"]))
    r = vd.inspect(ex / inputs.EXAMPLES["vcf_annotate"])
    check("VCF 예제 판정 (GRCh38)", r["ok"] and r["info"]["build_guess"] == "GRCh38", str(r))

    env = find_env()
    from analysis.config import get_analysis_settings
    if env is None:
        print("   실제 분석 — 건너뜀 (분석 환경 없음)")
        return
    os.environ["ANALYSIS_ENV"] = str(env)
    get_analysis_settings.cache_clear()
    from analysis import runner
    if not runner.availability()["enabled"]:
        print(f"   실제 분석 — 건너뜀 ({runner.availability()['reasons']})")
        return
    rr = runner.get_runner()

    def run(pipe, params):
        iid, _, _ = inputs.save_example(pipe)
        jid = rr.start(pipe, iid, params)
        while runner.read_status(jid)["state"] == "running":
            time.sleep(1)
        st = runner.read_status(jid)
        sm = {}
        if st["state"] == "done":
            with os.fdopen(runner.open_result(jid, "summary.json"), "rb") as f:
                sm = json.loads(f.read())
        return st, sm

    groups = lambda path, det: {s: g for s, g in det.inspect(path)["group_suggestion"].items()}  # noqa: E731
    cmp = [{"treat": "Treated", "control": "Control"}]
    st, sm = run("rnaseq_deg", {"groups": groups(ex / inputs.EXAMPLES["rnaseq_deg"], rd), "comparisons": cmp,
                                "species": "human"})
    c = (sm.get("comparisons") or [{}])[0]
    terms = " ".join(t["Description"] for t in c.get("go_top", [])).lower()
    check("RNA 예제 분석: DEG + GO 면역 계열", st["state"] == "done" and c.get("n_up", 0) > 50
          and ("immun" in terms or "defense" in terms), f"{st.get('error')} {c.get('n_up')} {terms[:80]}")
    pex = pd_.inspect(ex / inputs.EXAMPLES["protein_dep"])
    st, sm = run("protein_dep", {"groups": groups(ex / inputs.EXAMPLES["protein_dep"], pd_), "comparisons": cmp,
                                 "species": pex["info"].get("species_guess")})
    c = (sm.get("comparisons") or [{}])[0]
    check("단백질 예제 분석: 대체값 의존 ≥10", st["state"] == "done" and c.get("n_sig_imputation_driven", 0) >= 10,
          f"{st.get('error')} {c.get('n_sig_imputation_driven')}")
    terms = " ".join(t["Description"] for t in c.get("go_top", [])).lower()
    check("단백질 예제: 종 추정 human, GO 면역 계열", pex["info"].get("species_guess") == "human"
          and c.get("go_status") == "done" and ("immun" in terms or "defense" in terms),
          f"{c.get('go_status')} {terms[:80]}")
    if "GRCh38" in runner.availability()["pipelines"]["vcf_annotate"].get("builds", []):
        st, sm = run("vcf_annotate", {"build": "GRCh38", "mode": "germline"})
        check("VCF 예제 분석: ClinVar 병원성 ≥1", st["state"] == "done" and sm.get("clinvar_pathogenic", 0) >= 1,
              f"{st.get('error')} {sm.get('clinvar_pathogenic')}")


def part_insight() -> None:
    print("5. Insight 연결")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "web" / "pages" / "3_📄_COPAL_Insight.py"), default_timeout=60)
    at.session_state["ui_lang"] = "ko"
    at.session_state["insight_prefill"] = {"name": "deg_1_Treated_vs_Control.csv", "bytes": b"gene,log2FoldChange\nA,1\n"}
    at.session_state["insight_analysis_intent"] = "DEG Treated vs Control\n\n분석 방법: DESeq2 …"
    at.run()
    ok = [s.value for s in at.success if "deg_1_Treated_vs_Control.csv" in s.value]
    check("Insight 에 결과 표가 미리 올라감", bool(ok) and not at.exception, str([e.value for e in at.exception]))
    btn = [b for b in at.button if b.key == "insight_submit"]
    check("Insight 시작 버튼 켜짐", bool(btn) and not btn[0].disabled)
    check("분석 방법이 분석 의도 칸에", "DESeq2" in at.text_area(key="insight_analysis_intent").value)
    check("파일 올리기 칸은 숨김", not [u for u in at.get("file_uploader")])


def main() -> int:
    part_texts()
    part_interpret()
    part_examples()
    part_insight()
    passed = sum(ok for _, ok, _ in results)
    print(f"\nOVERALL: {passed}/{len(results)}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)

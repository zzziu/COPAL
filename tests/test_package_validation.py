"""Harness for Option A (LLM package enumeration) + Option B (pre-flight import check).

Three test groups:

  GROUP 1 — Validator unit tests (no LLM calls): exercises _check_imports
      against synthetic R/Python snippets, both with installed packages and
      with deliberately-missing ones. ~15 cases.

  GROUP 2 — End-to-end with diverse libraries (real LLM): generates code
      for 15 bioinformatics tasks that span the newly-installed packages
      (ComplexHeatmap, ggridges, UpSetR, VennDiagram, ggsignif, GSVA,
      circlize, etc.) and verifies the validator + sandbox both pass.

  GROUP 3 — Negative end-to-end (real LLM): ask for queries that would
      tempt the LLM to use uninstalled libraries (WGCNA, ggpubr, tableone)
      — verify the LLM uses the suggested substitutes from the prompt.

Run:
    ./env/bin/python tests/test_package_validation.py
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.base import AgentInput  # noqa: E402
from agents.core.coding_agent import CodingAgent  # noqa: E402
from gateway.code_executor import (  # noqa: E402
    _check_imports, execute_code, _get_r_packages, _get_python_packages,
)


# ============================================================================
# GROUP 1 — Validator unit tests
# ============================================================================

VALIDATOR_CASES = [
    # (id, lang, code, expect_block: True if expected to block)
    ("V01_R_all_ok", "r",
        "library(ggplot2)\nlibrary(plotly)\nlibrary(ComplexHeatmap)", False),
    ("V02_R_ggrepel_ok", "r",
        "library(ggrepel)\nlibrary(ggridges)", False),
    ("V03_R_VennDiagram_ok", "r",
        "library(VennDiagram)\nlibrary(UpSetR)", False),
    ("V04_R_GSVA_circlize", "r",
        "library(GSVA)\nlibrary(circlize)\nlibrary(ggalluvial)", False),
    ("V05_R_namespace_ok", "r",
        "htmlwidgets::saveWidget(plotly::ggplotly(p), 'out.html')", False),
    ("V06_R_missing", "r",
        "library(ggplot2)\nlibrary(NotARealPackage)", True),
    # WGCNA and Seurat moved to Group 2/3 fixtures on 2026-07-02 — both now
    # genuinely installed, so `library(WGCNA)`/`library(Seurat)` correctly
    # PASS (not blocked).
    ("V07_R_psych_blocked", "r",
        "library(psych)", True),
    ("V08_R_namespace_missing", "r",
        "fakepkg::someFunction(x)", True),
    ("V09_Py_all_ok", "python",
        "import pandas as pd\nimport numpy as np\nfrom scipy import stats", False),
    ("V10_Py_sklearn_ok", "python",
        "from sklearn.decomposition import PCA\nimport scanpy as sc", False),
    ("V11_Py_lifelines_ok", "python",
        "from lifelines import KaplanMeierFitter", False),
    ("V12_Py_missing", "python",
        "import pandas\nimport notARealPackage", True),
    ("V13_Py_stdlib_only", "python",
        "import os\nimport json\nimport pathlib", False),
    ("V14_Py_pydeseq2", "python",
        "from pydeseq2.dds import DeseqDataSet", False),
    ("V15_Py_biopython", "python",
        "from Bio import SeqIO\nfrom Bio.Seq import Seq", False),
]


def run_validator_tests() -> tuple[int, int]:
    """Returns (passed, total)."""
    passed = 0
    print(f"\n{'='*70}\nGROUP 1: Validator unit tests ({len(VALIDATOR_CASES)} cases)")
    print('='*70)
    for cid, lang, code, expect_block in VALIDATOR_CASES:
        result = _check_imports(code, lang)
        actually_blocked = result is not None
        ok = actually_blocked == expect_block
        if ok:
            passed += 1
        icon = "✓" if ok else "✗"
        action = "BLOCK" if actually_blocked else "PASS"
        expected = "BLOCK" if expect_block else "PASS"
        print(f"  {icon} {cid:<28s} expect={expected:<5s} actual={action}")
        if not ok and result:
            print(f"      detail: {result[:120]}")
    return passed, len(VALIDATOR_CASES)


# ============================================================================
# GROUP 2 — End-to-end with diverse libraries (covers new packages)
# ============================================================================

E2E_QUERIES = [
    # Each: (id, language, query) — designed to exercise specific packages
    ("E01_volcano_ggrepel",        "r",       "DEG volcano plot with ggrepel labels"),
    ("E02_complexheatmap",         "r",       "expression matrix를 ComplexHeatmap으로 시각화하는 R 코드"),
    ("E03_ridges",                 "r",       "ggridges로 그룹별 분포 ridgeline plot"),
    ("E04_upsetr",                 "r",       "UpSetR로 set intersection 시각화"),
    ("E05_venn",                   "r",       "ggvenn으로 3개 set Venn diagram"),
    ("E06_alluvial",               "r",       "ggalluvial로 sample flow 시각화"),
    ("E07_circlize",               "r",       "circlize로 chromosome circular plot 기본 예시"),
    ("E08_ggsignif_box",           "r",       "ggplot boxplot with ggsignif 통계 유의성 표시"),
    ("E09_corrplot",               "r",       "corrplot으로 상관관계 매트릭스 R"),
    ("E10_patchwork",              "r",       "여러 ggplot을 patchwork로 조합한 R 코드"),
    ("E11_survival_KM",            "r",       "Kaplan-Meier 생존곡선 R survminer"),
    ("E12_DESeq2_basic",           "r",       "DESeq2로 DEG 분석 기본 코드"),
    ("E13_scanpy_umap",            "python",  "scanpy로 UMAP 시각화 Python"),
    ("E14_lifelines_KM",           "python",  "lifelines로 KM 곡선 Python"),
    ("E15_pydeseq2",               "python",  "pydeseq2로 DEG 분석 Python"),
]


async def run_e2e(agent: CodingAgent, qid: str, language: str, query: str) -> dict:
    """Run one e2e: generate → validate → execute.

    Pass criterion is VALIDATOR-CENTRIC (the focus of Option A + B):
      - 'no_code' → fail
      - 'validator_blocked' → fail (LLM ignored the available-packages prompt)
      - 'validator_passed' → pass (regardless of sandbox outcome — sandbox
        errors are tracked separately as 'sandbox_ok' for context but don't
        affect the Option-A/B score)
    """
    inp = AgentInput(
        query=query,
        parameters={
            "mode": "generate", "context": {}, "lang": "ko", "data_paste": "",
            "last_code": "", "last_lang": language, "pending_plan": "",
        },
    )
    out = await agent._execute_with_timing(inp)
    code = out.result.get("code", "") if isinstance(out.result, dict) else ""
    if not code:
        return {"id": qid, "stage": "no_code", "passed": False, "sandbox_ok": False}

    validation_msg = _check_imports(code, language)
    if validation_msg:
        return {
            "id": qid, "stage": "validator_blocked",
            "msg": validation_msg[:120], "passed": False, "sandbox_ok": False,
        }

    # Sandbox is best-effort — counts toward 'sandbox_ok' stats only.
    res = execute_code(code, language=language, timeout=60)
    n_files = (
        len(res["outputs"]["html"])
        + len(res["outputs"]["png"])
        + len(res["outputs"].get("svg", []))
    )
    sandbox_ok = res["status"] == "success" and n_files > 0
    return {
        "id": qid, "stage": "validator_passed",
        "passed": True,  # Option A worked — LLM used available packages
        "sandbox_ok": sandbox_ok,
        "sandbox_status": res["status"], "files": n_files,
        "stderr_tail": res["stderr"][-150:] if not sandbox_ok else "",
    }


async def run_e2e_tests(agent: CodingAgent) -> tuple[int, int, int]:
    """Returns (validator_passed, sandbox_passed, total)."""
    print(f"\n{'='*70}\nGROUP 2: End-to-end with diverse libraries ({len(E2E_QUERIES)} cases)")
    print('='*70)
    print("  Pass = LLM used available packages (validator OK).")
    print("  '+sandbox' = code also ran successfully end-to-end.")
    print()
    v_pass = 0
    sb_pass = 0
    for qid, language, query in E2E_QUERIES:
        try:
            r = await run_e2e(agent, qid, language, query)
        except Exception as e:
            print(f"  ✗ {qid:<28s} EXCEPTION: {e!s:.80s}")
            continue
        if r["passed"]:
            v_pass += 1
            sandbox_tag = " +sandbox" if r["sandbox_ok"] else ""
            sandbox_tag = sandbox_tag or (
                f" sandbox-fail({r.get('sandbox_status', '?')})"
            )
            print(f"  ✓ {qid:<28s} validator OK{sandbox_tag}")
            if r["sandbox_ok"]:
                sb_pass += 1
        else:
            print(f"  ✗ {qid:<28s} stage={r['stage']}", end="")
            if r["stage"] == "validator_blocked":
                print(f" — {r['msg'][:80]}")
            else:
                print()
    return v_pass, sb_pass, len(E2E_QUERIES)


# ============================================================================
# GROUP 3 — Tempt LLM with uninstalled libraries
# ============================================================================

NEGATIVE_QUERIES = [
    # WGCNA and Seurat were both moved out of this group on 2026-07-02 — both
    # are now genuinely installed (see AVAILABLE PACKAGES in coding_agent.py),
    # so the LLM using either directly is correct behavior, not a
    # substitution failure. (F-8's cross-language Seurat->scanpy substitution
    # bug is now moot for Seurat specifically since no substitution is needed
    # at all — F-8 stays open only as a general "cross-language substitute"
    # risk for any future package that still requires one, e.g. umap-learn.)
    ("N01_rstatix",     "r",      "rstatix로 여러 그룹 t-test 한번에 돌리기"),
    ("N02_ggpubr",      "r",      "ggpubr로 평균 비교 boxplot"),
    ("N03_tableone",    "r",      "tableone으로 baseline characteristics 테이블"),
    ("N04_keras_dl",    "python", "keras로 DEG classifier 만들기"),
    ("N05_xgboost",     "python", "xgboost로 gene importance 분석"),
]


async def run_negative_tests(agent: CodingAgent) -> tuple[int, int]:
    """Verify LLM avoids uninstalled libraries via the system-prompt enumeration.
    Pass criterion: _check_imports returns None (i.e. LLM picked substitutes)."""
    print(f"\n{'='*70}\nGROUP 3: Negative tests (LLM should avoid uninstalled, {len(NEGATIVE_QUERIES)} cases)")
    print('='*70)
    passed = 0
    for qid, language, query in NEGATIVE_QUERIES:
        inp = AgentInput(
            query=query,
            parameters={
                "mode": "generate", "context": {}, "lang": "ko",
                "data_paste": "", "last_code": "", "last_lang": language,
                "pending_plan": "",
            },
        )
        try:
            out = await agent._execute_with_timing(inp)
            code = out.result.get("code", "") if isinstance(out.result, dict) else ""
        except Exception as e:
            print(f"  ✗ {qid:<28s} EXCEPTION: {e!s:.80s}")
            continue
        if not code:
            print(f"  ✗ {qid:<28s} no code")
            continue
        v_msg = _check_imports(code, language)
        if v_msg is None:
            passed += 1
            print(f"  ✓ {qid:<28s} LLM used available substitutes")
        else:
            print(f"  ✗ {qid:<28s} still tried unavailable: {v_msg[:80]}")
    return passed, len(NEGATIVE_QUERIES)


# ============================================================================
# Main
# ============================================================================

async def main() -> int:
    print(f"R packages indexed: {len(_get_r_packages())}")
    print(f"Python packages indexed: {len(_get_python_packages())}")

    g1p, g1t = run_validator_tests()

    agent = CodingAgent()
    start = time.time()
    g2v, g2s, g2t = await run_e2e_tests(agent)
    g3p, g3t = await run_negative_tests(agent)
    elapsed = time.time() - start

    total_p = g1p + g2v + g3p
    total_t = g1t + g2t + g3t

    print(f"\n{'='*70}")
    print(f"OVERALL (validator-centric): {total_p}/{total_t} "
          f"({100*total_p/total_t:.1f}%) in {elapsed:.0f}s")
    print(f"  Group 1 (validator unit):           {g1p}/{g1t}")
    print(f"  Group 2 (e2e validator-pass):       {g2v}/{g2t}")
    print(f"           ↳ also sandbox-success:    {g2s}/{g2t}  (best-effort)")
    print(f"  Group 3 (negative LLM avoidance):   {g3p}/{g3t}")
    print('='*70)

    return 0 if total_p == total_t else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

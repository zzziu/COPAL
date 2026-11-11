"""50-scenario stress test for COPAL Builder dialogue + plan + follow-up.

Categories:
  1. Plan approval (12)  — diverse 'yes' phrases, fast-path validation
  2. Plan revision (8)   — concrete change requests
  3. Plan question (4)   — questions about the plan
  4. Plan unclear (3)    — ambiguous replies
  5. Initial data-dep (10) — volcano/heatmap/PCA/survival/etc.
  6. Initial skeleton (5)  — t-test/ANOVA/basic plots
  7. Initial off-scope (3) — FASTQ/BAM/whole-genome
  8. Follow-up after code (5) — casual/clarify/explain/modify/unclear

Run:
    ./env/bin/python tests/test_builder_50_scenarios.py
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.base import AgentInput  # noqa: E402
from agents.core.coding_agent import CodingAgent  # noqa: E402


# Synthetic plan + prior code used as preconditions
_PLAN = """libraries: ggplot2, dplyr

- log2FoldChange와 padj 컬럼 기반 volcano plot 생성
- 유의 유전자 (|log2FC| > 1, padj < 0.05) 색상 구분
- ggplot2로 정적 PNG, plotly로 인터랙티브 HTML 둘 중 하나 선택
- assuming DESeq2 표준 출력 (gene_symbol, log2FoldChange, padj)

Please approve to proceed, or tell me what to change."""

_PRIOR_CODE = """library(ggplot2)
library(plotly)
library(htmlwidgets)

set.seed(42)
df <- data.frame(
  gene = paste0("g", 1:200),
  log2FC = rnorm(200, 0, 2),
  padj   = runif(200, 0, 0.2)
)
df$sig <- ifelse(df$padj < 0.05 & abs(df$log2FC) > 1, "sig", "ns")
p <- ggplot(df, aes(log2FC, -log10(padj), color=sig)) + geom_point()
saveWidget(ggplotly(p), "volcano.html", selfcontained=TRUE)
cat("OK\\n")"""


# ============================================================================
# 50 scenarios
# ============================================================================

SCENARIOS = [

    # ---------- 1. Plan approval (12) — fast-path ----------
    *[{"id": f"A{i:02d}_approve_{q.replace(' ', '_')[:20]}",
       "category": "approve",
       "precondition": "pending_plan",
       "lang": "ko" if any(c in q for c in "네예응진행좋아그래넵") else "en",
       "query": q,
       "expected_mode": "code",
       "expected_lang": "r"}
      for i, q in enumerate([
          "네", "예", "응", "넵",
          "진행", "진행해줘", "좋아요", "그래",
          "yes", "ok", "OK", "go ahead",
      ], 1)],

    # ---------- 2. Plan revision (8) — concrete changes ----------
    {"id": "R01_revise_python", "category": "revise", "precondition": "pending_plan",
     "lang": "ko", "query": "파이썬으로 바꿔줘", "expected_mode": "plan",
     "expected_keyword": ["python", "pandas", "matplotlib", "seaborn"]},
    {"id": "R02_revise_threshold", "category": "revise", "precondition": "pending_plan",
     "lang": "ko", "query": "log2FC threshold를 2로 올려",
     "expected_mode": "plan", "expected_keyword": ["2", "threshold"]},
    {"id": "R03_revise_color", "category": "revise", "precondition": "pending_plan",
     "lang": "ko", "query": "색깔을 빨간색과 파란색으로 해줘",
     "expected_mode": "plan", "expected_keyword": ["red", "blue", "빨간", "파란", "color"]},
    {"id": "R04_revise_remove_legend", "category": "revise", "precondition": "pending_plan",
     "lang": "ko", "query": "범례 제거해줘", "expected_mode": "plan",
     "expected_keyword": ["legend", "범례"]},
    {"id": "R05_revise_heatmap", "category": "revise", "precondition": "pending_plan",
     "lang": "en", "query": "use a heatmap instead", "expected_mode": "plan",
     "expected_keyword": ["heatmap"]},
    {"id": "R06_revise_add_hist", "category": "revise", "precondition": "pending_plan",
     "lang": "en", "query": "also add a histogram of p-values",
     "expected_mode": "plan", "expected_keyword": ["histogram"]},
    {"id": "R07_revise_title", "category": "revise", "precondition": "pending_plan",
     "lang": "ko", "query": "제목을 영어로 'Lung Cancer DEG'로",
     "expected_mode": "plan", "expected_keyword": ["lung cancer", "title", "Lung"]},
    {"id": "R08_revise_save_pdf", "category": "revise", "precondition": "pending_plan",
     "lang": "en", "query": "save as PDF instead of PNG",
     "expected_mode": "plan", "expected_keyword": ["pdf", "PDF"]},

    # ---------- 3. Plan question (4) ----------
    {"id": "Q01_question_lib", "category": "plan_question", "precondition": "pending_plan",
     "lang": "ko", "query": "ggplot2 대신 plotly만 쓰면 안 돼?",
     "expected_mode": "plan"},
    {"id": "Q02_question_log10", "category": "plan_question", "precondition": "pending_plan",
     "lang": "ko", "query": "왜 -log10을 쓰는거야?",
     "expected_mode": "plan"},
    {"id": "Q03_question_na", "category": "plan_question", "precondition": "pending_plan",
     "lang": "en", "query": "what if my data has NA values?",
     "expected_mode": "plan"},
    {"id": "Q04_question_format", "category": "plan_question", "precondition": "pending_plan",
     "lang": "ko", "query": "PNG 말고 SVG로도 저장 가능해?",
     "expected_mode": "plan"},

    # ---------- 4. Plan unclear (3) ----------
    {"id": "U01_unclear_hmm", "category": "plan_unclear", "precondition": "pending_plan",
     "lang": "ko", "query": "음...", "expected_mode": "plan"},
    {"id": "U02_unclear_meh", "category": "plan_unclear", "precondition": "pending_plan",
     "lang": "ko", "query": "글쎄요", "expected_mode": "plan"},
    {"id": "U03_unclear_gibberish", "category": "plan_unclear", "precondition": "pending_plan",
     "lang": "ko", "query": "asdfgh qwerty", "expected_mode": "plan"},

    # ---------- 5. Initial data-dependent (10) ----------
    {"id": "I01_volcano_R", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "DESeq2 volcano plot R 코드",
     "expected_modes": ["question", "plan"]},
    {"id": "I02_heatmap_top50", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "RNA-seq heatmap 상위 50 유전자",
     "expected_modes": ["question", "plan"]},
    {"id": "I03_PCA_R", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "PCA scatter plot R 코드",
     "expected_modes": ["question", "plan"]},
    {"id": "I04_survival", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "Kaplan-Meier 생존 곡선",
     "expected_modes": ["question", "plan"]},
    {"id": "I05_boxplot", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "그룹 비교 boxplot 그리기",
     "expected_modes": ["question", "plan"]},
    {"id": "I06_correlation", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "두 변수 상관관계 scatter plot",
     "expected_modes": ["question", "plan"]},
    {"id": "I07_MA_plot", "category": "initial_dep", "precondition": "fresh",
     "lang": "en", "query": "MA plot for differential expression",
     "expected_modes": ["question", "plan"]},
    {"id": "I08_dendrogram", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "샘플 클러스터링 dendrogram",
     "expected_modes": ["question", "plan"]},
    {"id": "I09_doseresponse", "category": "initial_dep", "precondition": "fresh",
     "lang": "en", "query": "dose-response curve fitting",
     "expected_modes": ["question", "plan"]},
    {"id": "I10_scanpy_umap", "category": "initial_dep", "precondition": "fresh",
     "lang": "ko", "query": "scanpy UMAP 시각화 Python 코드",
     "expected_modes": ["question", "plan"]},

    # ---------- 6. Initial skeleton (5) ----------
    {"id": "S01_ttest_basic", "category": "initial_skeleton", "precondition": "fresh",
     "lang": "ko", "query": "기본 t-test R 코드 보여줘",
     "expected_mode": "plan"},
    {"id": "S02_anova_basic", "category": "initial_skeleton", "precondition": "fresh",
     "lang": "ko", "query": "ANOVA 기본 사용법", "expected_mode": "plan"},
    {"id": "S03_rnorm_dist", "category": "initial_skeleton", "precondition": "fresh",
     "lang": "ko", "query": "rnorm으로 정규분포 히스토그램 그리기",
     "expected_mode": "plan"},
    {"id": "S04_hello_plot", "category": "initial_skeleton", "precondition": "fresh",
     "lang": "ko", "query": "ggplot2 hello world 예시",
     "expected_mode": "plan"},
    {"id": "S05_pandas_df", "category": "initial_skeleton", "precondition": "fresh",
     "lang": "ko", "query": "pandas DataFrame 기본 만드는 법",
     "expected_mode": "plan"},

    # ---------- 7. Initial out-of-scope (3) ----------
    {"id": "O01_fastq_align", "category": "initial_offscope", "precondition": "fresh",
     "lang": "ko", "query": "FASTQ 파일 BWA로 정렬해줘",
     "expected_mode": "guidance"},
    {"id": "O02_bam_variant", "category": "initial_offscope", "precondition": "fresh",
     "lang": "ko", "query": "BAM 파일에서 variant calling",
     "expected_mode": "guidance"},
    {"id": "O03_genome_assembly", "category": "initial_offscope", "precondition": "fresh",
     "lang": "ko", "query": "전체 게놈 assembly 파이프라인",
     "expected_mode": "guidance"},

    # ---------- 8. Follow-up after code (5) ----------
    {"id": "F01_thanks", "category": "followup", "precondition": "last_code",
     "lang": "ko", "query": "고마워 잘 작동해", "expected_mode": "guidance",
     "expected_followup": "casual"},
    {"id": "F02_clarify", "category": "followup", "precondition": "last_code",
     "lang": "ko", "query": "어딘가 좀 이상한데?", "expected_mode": "guidance",
     "expected_followup": "clarify"},
    {"id": "F03_explain", "category": "followup", "precondition": "last_code",
     "lang": "ko", "query": "이 코드가 정확히 뭘 하는거야?",
     "expected_mode": "guidance", "expected_followup": "explain"},
    {"id": "F04_modify", "category": "followup", "precondition": "last_code",
     "lang": "ko", "query": "log2FC threshold를 2로 바꿔줘",
     "expected_mode": "code"},
    {"id": "F05_unclear", "category": "followup", "precondition": "last_code",
     "lang": "ko", "query": "asdfqwer asdfasdf", "expected_mode": "guidance",
     "expected_followup": "unclear"},
]


# ============================================================================
# Runner
# ============================================================================

async def run_one(agent: CodingAgent, sc: dict) -> dict:
    pre = sc["precondition"]
    pending_plan = _PLAN if pre == "pending_plan" else ""
    last_code = _PRIOR_CODE if pre == "last_code" else ""
    mode = "auto" if pre == "fresh" else "question"

    inp = AgentInput(
        query=sc["query"],
        parameters={
            "mode": mode,
            "context": {},
            "lang": sc["lang"],
            "data_paste": "",
            "last_code": last_code,
            "last_lang": "r",
            "pending_plan": pending_plan,
            "latest_user_text": sc["query"],
        },
    )
    out = await agent._execute_with_timing(inp)
    r = out.result if isinstance(out.result, dict) else {}

    actual_mode = r.get("mode")
    text_out = (
        r.get("code") or r.get("guidance") or r.get("next_question") or ""
    )

    # Determine pass/fail per scenario type
    if "expected_modes" in sc:  # initial data-dep — accepts question OR plan
        passed = actual_mode in sc["expected_modes"]
    elif sc.get("expected_mode") == "guidance" and "expected_followup" in sc:
        # Follow-up classification — check guidance + heuristic for sub-intent
        passed = actual_mode == "guidance"
        if passed:
            t = text_out.lower()
            sub = sc["expected_followup"]
            if sub == "casual":
                passed = (
                    "다행" in text_out or "감사" in text_out
                    or "you're welcome" in t or "glad" in t
                    or len(text_out) < 200
                )
            elif sub == "clarify":
                passed = (
                    "어느 부분" in text_out or "구체적으로" in text_out
                    or "which part" in t or "specific" in t
                    or "어디를" in text_out
                )
            elif sub == "explain":
                # Explanation tends to be longer and reference code/plot
                passed = len(text_out) > 100
            elif sub == "unclear":
                passed = "reset" in t or "초기화" in text_out or "🔄" in text_out
    elif "expected_keyword" in sc:  # revision check — keyword in plan
        passed = actual_mode == sc["expected_mode"]
        if passed and sc["expected_keyword"]:
            t = text_out.lower()
            passed = any(kw.lower() in t for kw in sc["expected_keyword"])
    else:
        passed = actual_mode == sc["expected_mode"]

    return {
        "id": sc["id"],
        "category": sc["category"],
        "expected": sc.get("expected_mode") or sc.get("expected_modes") or "",
        "actual": actual_mode,
        "passed": passed,
        "preview": text_out[:80].replace("\n", " "),
    }


async def main() -> int:
    agent = CodingAgent()
    print(f"Running {len(SCENARIOS)} scenarios...\n")

    start = time.time()
    results = []
    for i, sc in enumerate(SCENARIOS, 1):
        r = await run_one(agent, sc)
        results.append(r)
        icon = "✓" if r["passed"] else "✗"
        elapsed = time.time() - start
        print(f"  [{i:02d}/{len(SCENARIOS)}] {icon} {r['id']:<40s} "
              f"actual={r['actual']:<10s} ({elapsed:.0f}s)")

    # Per-category summary
    by_cat: dict = {}
    for r in results:
        c = r["category"]
        by_cat.setdefault(c, [0, 0])
        by_cat[c][1] += 1
        if r["passed"]:
            by_cat[c][0] += 1

    print(f"\n{'='*70}")
    print("Results by category:")
    print('='*70)
    for cat, (p, t) in sorted(by_cat.items()):
        icon = "✓" if p == t else "⚠" if p > t * 0.6 else "✗"
        print(f"  {icon} {cat:<20s} {p}/{t}")

    print(f"\n{'='*70}")
    total_pass = sum(1 for r in results if r["passed"])
    total = len(results)
    print(f"OVERALL: {total_pass}/{total} ({100*total_pass/total:.1f}%) "
          f"in {time.time()-start:.0f}s")
    print('='*70)

    # Show failures
    failures = [r for r in results if not r["passed"]]
    if failures:
        print(f"\nFailures ({len(failures)}):")
        for r in failures:
            print(f"  ✗ {r['id']:<40s} expected={r['expected']!s:<25s} "
                  f"actual={r['actual']}")
            print(f"      preview: {r['preview']}")

    return 0 if total_pass == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

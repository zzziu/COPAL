"""Harness for Coding_Agent clarification-question behavior.

Exercises the agent's ability to:
  A. Generate code directly when pasted columns are unambiguous
  B. Ask a clarification question when columns are ambiguous
  C. Resolve after the user answers — generate code on the next turn

Runs REAL LLM calls against Ollama (qwen3-coder:30b). Requires Ollama to be
up at OLLAMA_HOST. Takes ~20-60s depending on model responsiveness.

Run:
    ./env/bin/python tests/test_coding_clarification.py
"""
import asyncio
import sys
from pathlib import Path

# Project root on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.base import AgentInput  # noqa: E402
from agents.core.coding_agent import CodingAgent  # noqa: E402


# === Synthetic test cases ===

CASES = [
    # A. Unambiguous — DESeq2-style header → expect direct code
    {
        "id": "A1_unambiguous_deseq2",
        "expect": "code",
        "query": "volcano plot 그려줘 R 코드로",
        "data_paste": (
            "gene_symbol\tlog2FoldChange\tpadj\tbaseMean\n"
            "BRCA1\t2.5\t0.001\t1250\n"
            "TP53\t-1.8\t0.003\t890\n"
            "EGFR\t3.1\t0.0001\t2100\n"
        ),
    },
    # B1. Multiple log2FC columns — expect clarification
    {
        "id": "B1_multi_log2fc",
        "expect": "question",
        "query": "volcano plot 그려줘 R 코드로",
        "data_paste": (
            "gene\tlog2FC_TreatA\tlog2FC_TreatB\tpadj_A\tpadj_B\n"
            "BRCA1\t2.5\t1.2\t0.001\t0.04\n"
            "TP53\t-1.8\t-0.5\t0.003\t0.1\n"
        ),
    },
    # B2. Generic column names — expect clarification
    {
        "id": "B2_generic_cols",
        "expect": "question",
        "query": "volcano plot R 코드",
        "data_paste": (
            "name\tcol1\tcol2\tcol3\n"
            "geneA\t2.5\t0.001\t1250\n"
            "geneB\t-1.8\t0.003\t890\n"
        ),
    },
    # C. No paste + simple task that doesn't need data → direct code
    {
        "id": "C1_no_paste_simple",
        "expect": "code",
        "query": "two-sample t-test 기본 R 코드",
        "data_paste": "",
    },
]


# === Runner ===

async def run_case(agent: CodingAgent, case: dict) -> dict:
    """Execute one case, return verdict dict.

    Uses mode='generate' to bypass plan-mode and exercise the ambiguity check
    inside _generate_code directly (which is what we want to validate).
    """
    inp = AgentInput(
        query=case["query"],
        parameters={
            "mode": "generate",
            "context": {},
            "lang": "ko",
            "data_paste": case["data_paste"],
        },
    )
    out = await agent._execute_with_timing(inp)

    result = out.result or {}
    mode = result.get("mode") if isinstance(result, dict) else None
    question = (result.get("next_question") or "").strip() if isinstance(result, dict) else ""
    code = (result.get("code") or "").strip() if isinstance(result, dict) else ""

    # Expected outcome
    expected = case["expect"]
    if expected == "question":
        passed = mode == "question" and bool(question)
    elif expected == "code":
        passed = mode == "code" and bool(code)
    else:
        passed = False

    return {
        "id": case["id"],
        "expected": expected,
        "actual_mode": mode,
        "has_code": bool(code),
        "has_question": bool(question),
        "question_preview": question[:120] + ("…" if len(question) > 120 else ""),
        "code_preview": (code[:80] + "…") if len(code) > 80 else code,
        "status": out.status,
        "passed": passed,
    }


async def main() -> int:
    agent = CodingAgent()
    results = []
    for case in CASES:
        print(f"▶ {case['id']} — expect: {case['expect']}")
        try:
            r = await run_case(agent, case)
            results.append(r)
            icon = "✓" if r["passed"] else "✗"
            print(f"  {icon} mode={r['actual_mode']}  status={r['status']}")
            if r["has_question"]:
                print(f"    Q: {r['question_preview']}")
            if r["has_code"]:
                print(f"    code: {r['code_preview']}")
        except Exception as e:
            results.append({"id": case["id"], "passed": False, "error": str(e)})
            print(f"  ✗ EXCEPTION: {e}")
        print()

    # Summary
    print("=" * 60)
    passed = sum(1 for r in results if r.get("passed"))
    total = len(results)
    print(f"Harness: {passed}/{total} cases passed")
    print("=" * 60)
    for r in results:
        icon = "✓" if r.get("passed") else "✗"
        print(f"  {icon} {r['id']}")

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

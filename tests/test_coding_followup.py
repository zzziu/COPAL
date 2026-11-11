"""Harness for Coding_Agent follow-up turn classification.

Simulates what happens AFTER the first code generation — the user sends a
second message and the agent must decide whether to modify the code, explain
the result, respond casually, or admit the message is unclear.

Runs REAL LLM calls against Ollama (qwen3-coder:30b). Requires Ollama up.
Takes ~30-60s depending on model responsiveness.

Run:
    ./env/bin/python tests/test_coding_followup.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.base import AgentInput  # noqa: E402
from agents.core.coding_agent import CodingAgent  # noqa: E402


# === Fake "prior code" that every follow-up builds on ===

PRIOR_R_CODE = """
library(ggplot2)
library(plotly)
library(htmlwidgets)

set.seed(42)
df <- data.frame(
  gene = paste0("g", 1:200),
  log2FC = rnorm(200, 0, 2),
  padj   = runif(200, 0, 0.2)
)
df$significance <- ifelse(df$padj < 0.05 & abs(df$log2FC) > 1,
                          ifelse(df$log2FC > 0, "Up", "Down"), "NS")

p <- ggplot(df, aes(log2FC, -log10(padj), color=significance)) +
  geom_point(alpha=0.7) +
  theme_bw() +
  labs(title="Volcano Plot", x="log2 Fold Change", y="-log10(padj)")

saveWidget(ggplotly(p), "volcano.html", selfcontained=TRUE)
cat("OK\\n")
"""


# === Follow-up scenarios ===

CASES = [
    {
        "id": "F1_modify_code",
        "expect_intent": "modify",
        "query": "점 크기를 더 크게 하고, 제목을 '폐암 DEG'로 바꿔줘",
        "lang": "ko",
    },
    {
        "id": "F2_explain_result",
        "expect_intent": "explain",
        "query": "이 코드가 생성하는 plot이 뭘 보여주는지 설명해줘",
        "lang": "ko",
    },
    {
        "id": "F3_casual_greeting",
        "expect_intent": "casual",
        "query": "그대여, 안녕하신가?",
        "lang": "ko",
    },
    {
        "id": "F4_casual_thanks",
        "expect_intent": "casual",
        "query": "고마워, 잘 됐어",
        "lang": "ko",
    },
    {
        "id": "F5_unclear",
        "expect_intent": "unclear",
        "query": "asdfjkl; 뀌뺴뿌 ㅋㅋ",
        "lang": "ko",
    },
    {
        "id": "F6_modify_english",
        "expect_intent": "modify",
        "query": "please add horizontal dashed lines at padj = 0.01 and padj = 0.05",
        "lang": "en",
    },
    # NEW: vague complaints should ask for specifics, not regenerate code
    {
        "id": "F7_clarify_vague_ko",
        "expect_intent": "clarify",
        "query": "코드가 이상해",
        "lang": "ko",
    },
    {
        "id": "F8_clarify_vague_en",
        "expect_intent": "clarify",
        "query": "this doesn't look right",
        "lang": "en",
    },
]


async def run_case(agent: CodingAgent, case: dict) -> dict:
    inp = AgentInput(
        query=case["query"],
        parameters={
            "mode": "question",  # follow-up turn
            "context": {},
            "lang": case["lang"],
            "data_paste": "",
            "last_code": PRIOR_R_CODE,
            "last_lang": "r",
        },
    )
    out = await agent._execute_with_timing(inp)
    result = out.result if isinstance(out.result, dict) else {}
    result_mode = result.get("mode")
    code = (result.get("code") or "").strip()
    guidance = (result.get("guidance") or "").strip()

    # Determine actual intent from the shape
    if result_mode == "code" and code:
        actual = "modify"
    elif result_mode == "guidance":
        g_low = guidance.lower()
        # Order: unclear (reset suggestion) → clarify (asking for specifics)
        # → casual (greeting/thanks) → explain (everything else)
        if ("reset" in g_low or "🔄" in guidance or "초기화" in guidance):
            actual = "unclear"
        elif (
            "어느 부분" in guidance or "어디를 바꿀지" in guidance
            or "which part" in g_low or "specifics" in g_low
            or "구체적으로 알려" in guidance or "be specific" in g_low
            or "더 자세히" in guidance
        ):
            actual = "clarify"
        elif (
            "다행" in guidance or "천만에" in guidance[:30]
            or "you're welcome" in g_low[:60] or "glad" in g_low[:60]
            or "happy to help" in g_low[:80]
            or guidance.startswith(("안녕", "Hi", "Hello", "Hey", "네,", "Yes,",
                                    "행복", "기쁘", "감사", "Thanks", "Thank"))
            or len(guidance) < 120  # short replies are typically casual
        ):
            actual = "casual"
        else:
            actual = "explain"
    else:
        actual = "unknown"

    passed = actual == case["expect_intent"]

    return {
        "id": case["id"],
        "expected": case["expect_intent"],
        "actual": actual,
        "result_mode": result_mode,
        "preview": (code[:60] + "…") if code else guidance[:120] + ("…" if len(guidance) > 120 else ""),
        "passed": passed,
    }


async def main() -> int:
    agent = CodingAgent()
    results = []
    for case in CASES:
        print(f"▶ {case['id']} — expect: {case['expect_intent']}")
        print(f"  Q: {case['query']}")
        try:
            r = await run_case(agent, case)
            results.append(r)
            icon = "✓" if r["passed"] else "✗"
            print(f"  {icon} actual={r['actual']}  (mode={r['result_mode']})")
            print(f"    {r['preview']}")
        except Exception as e:
            results.append({"id": case["id"], "passed": False, "error": str(e)})
            print(f"  ✗ EXCEPTION: {e}")
        print()

    print("=" * 60)
    passed = sum(1 for r in results if r.get("passed"))
    total = len(results)
    print(f"Follow-up harness: {passed}/{total} cases passed")
    print("=" * 60)
    for r in results:
        icon = "✓" if r.get("passed") else "✗"
        print(f"  {icon} {r['id']}  expected={r.get('expected')}  actual={r.get('actual')}")

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

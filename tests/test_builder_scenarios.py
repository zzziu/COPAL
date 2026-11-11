"""End-to-end Builder dialogue scenarios.

Exercises the full multi-turn flow: initial query → optional question →
user answer → plan → user approval → code. Real LLM calls (Qwen3-Coder).

Run:
    ./env/bin/python tests/test_builder_scenarios.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.base import AgentInput  # noqa: E402
from agents.core.coding_agent import CodingAgent  # noqa: E402


def build_composite(turns_so_far):
    """Match the Streamlit composite_query pattern."""
    if not turns_so_far:
        return ""
    if len(turns_so_far) == 1:
        return turns_so_far[0]
    return turns_so_far[0] + "\n\n추가 맥락/수정 요청:\n" + "\n".join(
        f"- {t}" for t in turns_so_far[1:]
    )


async def turn(agent, composite, mode, lang, last_code="", pending_plan=""):
    """Run one Builder turn with the proper composite query."""
    inp = AgentInput(
        query=composite,
        parameters={
            "mode": mode,
            "context": {},
            "lang": lang,
            "data_paste": "",
            "last_code": last_code,
            "last_lang": "r",
            "pending_plan": pending_plan,
        },
    )
    out = await agent._execute_with_timing(inp)
    return out.result if isinstance(out.result, dict) else {}


def short(text, n=140):
    text = (text or "").replace("\n", " ")
    return text[:n] + ("…" if len(text) > n else "")


SCENARIOS = [
    # ---- 1. Data-dependent volcano plot, KO, "표준 가정으로 진행" path ----
    {
        "id": "S1_volcano_R_defaults",
        "lang": "ko",
        "turns": [
            ("폐암 DEG volcano plot R 코드", "auto", "question"),
            ("표준 가정으로 진행", "question", "plan"),
            ("진행해줘", "approval", "code"),
        ],
    },
    # ---- 2. Heatmap Python, user provides actual columns ----
    {
        "id": "S2_heatmap_Python_user_cols",
        "lang": "ko",
        "turns": [
            ("Top 50 DEG heatmap Python 코드", "auto", "question"),
            ("샘플별 발현량 매트릭스가 있고 행은 gene, 열은 sample, 값은 log_expr", "question", "plan"),
            ("좋아요 진행", "approval", "code"),
        ],
    },
    # ---- 3. Data-independent skeleton — should skip dialogue ----
    {
        "id": "S3_ttest_skeleton",
        "lang": "ko",
        "turns": [
            ("two-sample t-test 기본 R 코드 보여줘", "auto", "plan"),  # straight to plan
            ("OK", "approval", "code"),
        ],
    },
    # ---- 4. Survival analysis — needs time + status ----
    {
        "id": "S4_survival_KM",
        "lang": "ko",
        "turns": [
            ("Kaplan-Meier 생존 곡선 R 코드", "auto", "question"),
            ("time=days, status=event, group=treatment", "question", "plan"),
            ("진행", "approval", "code"),
        ],
    },
    # ---- 5. Out-of-scope — should redirect, no code ----
    {
        "id": "S5_fastq_alignment_offscope",
        "lang": "ko",
        "turns": [
            ("FASTQ 시퀀싱 데이터 BWA로 정렬해줘", "auto", "guidance"),
        ],
    },
]


async def run_scenario(agent, sc):
    """Run all turns of a scenario; build composite_query like Streamlit does."""
    results = []
    user_turns_so_far = []
    last_code = ""
    pending_plan = ""

    for query, mode_in, expected_mode in sc["turns"]:
        # Append this turn's user text and build composite (mimics Streamlit)
        user_turns_so_far.append(query)
        composite = build_composite(user_turns_so_far)

        # Map "approval" pseudo-mode to the actual streaming "question" mode
        actual_mode_in = "question" if mode_in == "approval" else mode_in

        r = await turn(agent, composite, actual_mode_in, sc["lang"],
                      last_code=last_code, pending_plan=pending_plan)

        actual_mode = r.get("mode")
        passed = actual_mode == expected_mode

        results.append({
            "query": query,
            "expected": expected_mode,
            "actual": actual_mode,
            "passed": passed,
            "preview": short(
                r.get("next_question") or r.get("guidance") or r.get("code") or ""
            ),
        })

        if actual_mode == "code":
            last_code = r.get("code", "")
            pending_plan = ""
        elif actual_mode == "plan":
            pending_plan = r.get("guidance", "")

    return results


async def main():
    agent = CodingAgent()
    overall_pass = 0
    overall_total = 0
    summary = []

    for sc in SCENARIOS:
        print(f"\n{'='*60}")
        print(f"▶ {sc['id']}  (lang={sc['lang']})")
        print('='*60)
        try:
            turns = await run_scenario(agent, sc)
        except Exception as e:
            print(f"  EXCEPTION: {e}")
            summary.append((sc['id'], 0, len(sc['turns'])))
            continue

        passed = sum(1 for t in turns if t["passed"])
        total = len(turns)
        overall_pass += passed
        overall_total += total
        summary.append((sc['id'], passed, total))

        for i, t in enumerate(turns, 1):
            icon = "✓" if t["passed"] else "✗"
            print(f"  Turn {i}: {icon} expected={t['expected']:<10s} actual={t['actual']}")
            print(f"          Q: {short(t['query'], 80)}")
            print(f"          A: {t['preview']}")

    print(f"\n{'='*60}")
    print(f"OVERALL: {overall_pass}/{overall_total} turns passed")
    print('='*60)
    for sid, p, t in summary:
        icon = "✓" if p == t else "⚠" if p > 0 else "✗"
        print(f"  {icon} {sid}: {p}/{t}")

    return 0 if overall_pass == overall_total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

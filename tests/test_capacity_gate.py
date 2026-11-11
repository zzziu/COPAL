"""Harness for the Active-Jobs + Thermal capacity gate.

Tests that:
  1. active_jobs counter increments/decrements correctly with concurrency
  2. counter floors at 0 (no negative)
  3. classify_capacity returns ok/warn/block at the right thresholds
  4. system_monitor reads thermal data without crashing
  5. counter survives async race conditions via the lock
  6. /system/capacity classifier responses match expectations

Pure unit-style — no LLM calls, runs in seconds.

Run:
    ./env/bin/python tests/test_capacity_gate.py
"""
import asyncio
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import gateway.system_monitor as system_monitor  # noqa: E402
import gateway.cluster_monitor as cm  # noqa: E402
from gateway.state import SessionStateManager  # noqa: E402
from gateway.system_monitor import (  # noqa: E402
    classify_capacity, get_system_resources, CAPACITY_THRESHOLDS,
    _cluster_capacity_multiplier,
)


# ============================================================================
# Group 1 — counter mechanics
# ============================================================================

async def test_counter_basic() -> tuple[bool, str]:
    sm = SessionStateManager()
    await sm.reset_active_jobs()
    if await sm.get_active_jobs() != 0:
        return False, "expected 0 after reset"
    await sm.increment_active_jobs()
    await sm.increment_active_jobs()
    await sm.increment_active_jobs()
    if await sm.get_active_jobs() != 3:
        return False, f"expected 3, got {await sm.get_active_jobs()}"
    await sm.decrement_active_jobs()
    if await sm.get_active_jobs() != 2:
        return False, f"expected 2, got {await sm.get_active_jobs()}"
    return True, "counter increment/decrement OK"


async def test_counter_floor() -> tuple[bool, str]:
    """Decrement past 0 should floor at 0 (defensive)."""
    sm = SessionStateManager()
    await sm.reset_active_jobs()
    for _ in range(5):
        await sm.decrement_active_jobs()
    n = await sm.get_active_jobs()
    if n != 0:
        return False, f"expected floor at 0, got {n}"
    return True, "counter floors at 0 (no negative)"


async def test_counter_concurrent() -> tuple[bool, str]:
    """100 concurrent increments + 100 decrements should net to 0."""
    sm = SessionStateManager()
    await sm.reset_active_jobs()
    inc_tasks = [sm.increment_active_jobs() for _ in range(100)]
    dec_tasks = [sm.decrement_active_jobs() for _ in range(100)]
    await asyncio.gather(*inc_tasks, *dec_tasks)
    n = await sm.get_active_jobs()
    if n != 0:
        return False, f"expected 0 after 100+100, got {n}"
    return True, "100+100 concurrent ops net to 0 (lock works)"


async def test_counter_imbalanced() -> tuple[bool, str]:
    """50 increments, 30 decrements concurrent → 20."""
    sm = SessionStateManager()
    await sm.reset_active_jobs()
    tasks = (
        [sm.increment_active_jobs() for _ in range(50)]
        + [sm.decrement_active_jobs() for _ in range(30)]
    )
    await asyncio.gather(*tasks)
    n = await sm.get_active_jobs()
    if n != 20:
        return False, f"expected 20, got {n}"
    return True, "imbalanced 50+30 nets to 20"


# ============================================================================
# Group 2 — classify_capacity decision matrix
# ============================================================================

CLASSIFY_CASES = [
    # (name, active_jobs, gpu_temp, gpu_pct, expected_status)
    ("idle",                 0,  50,  10,  "ok"),
    ("light_load",           3,  60,  40,  "ok"),
    ("at_jobs_warn",         6,  60,  40,  "warn"),
    ("just_below_jobs_warn", 5,  60,  40,  "ok"),
    ("at_jobs_block",       10,  60,  40,  "block"),
    ("just_below_block",     9,  60,  40,  "warn"),
    ("over_jobs_block",     15,  60,  40,  "block"),
    ("at_temp_warn",         0,  76,  40,  "warn"),
    ("just_below_temp_warn", 0,  75,  40,  "ok"),
    ("at_temp_block",        0,  85,  40,  "block"),
    ("over_temp_block",      0,  90,  40,  "block"),
    ("gpu_pct_warn",         0,  60,  95,  "warn"),
    ("gpu_pct_just_below",   0,  60,  94,  "ok"),
    ("temp_no_data",         0, None, 40,  "ok"),
    ("everything_blocks",   12,  90,  98,  "block"),
    ("warn_combined",        7,  78,  96,  "warn"),
]


def test_classify_one(case: tuple) -> tuple[bool, str]:
    name, jobs, temp, pct, expected = case
    res = {"gpu_temp_c": temp, "gpu_percent": pct}
    # 이 매트릭스는 단독-설치 기준값(multiplier=1.0)을 가정하므로 실제
    # cluster_capacity.conf(라이브 클러스터에 존재)를 무시하도록 고정한다.
    with _with_conf(None):
        out = classify_capacity(jobs, res)
    actual = out.get("status")
    if actual != expected:
        return False, f"{name}: expected={expected} actual={actual} reason={out.get('reason')}"
    return True, f"{name}: {actual}"


def run_classify_group() -> tuple[int, int, list[str]]:
    passed = 0
    msgs = []
    for case in CLASSIFY_CASES:
        ok, msg = test_classify_one(case)
        if ok:
            passed += 1
        msgs.append((ok, msg))
    return passed, len(CLASSIFY_CASES), msgs


# ============================================================================
# Group 3 — system_monitor read sanity
# ============================================================================

def test_thermal_read() -> tuple[bool, str]:
    """get_system_resources must not crash and should return the new keys."""
    res = get_system_resources()
    required = {"cpu_percent", "memory_percent", "gpu_percent",
                "gpu_temp_c", "gpu_power_w", "max_thermal_c"}
    missing = required - set(res.keys())
    if missing:
        return False, f"missing keys: {missing}"
    # GPU temp should be in a sane range or None
    gt = res.get("gpu_temp_c")
    if gt is not None and not (10 <= gt <= 110):
        return False, f"gpu_temp_c out of sane range: {gt}"
    return True, (
        f"resources OK — cpu={res['cpu_percent']}% mem={res['memory_percent']}% "
        f"gpu={res['gpu_percent']}% temp={res['gpu_temp_c']}°C "
        f"power={res['gpu_power_w']}W"
    )


# ============================================================================
# Group 4 — capacity classification reason text
# ============================================================================

def test_block_has_reason() -> tuple[bool, str]:
    # multiplier=1.0 고정 (라이브 cluster_capacity.conf 무시) — 아래 두 함수도 동일
    with _with_conf(None):
        out = classify_capacity(15, {"gpu_temp_c": 60, "gpu_percent": 40})
    if out.get("status") != "block":
        return False, f"expected block, got {out.get('status')}"
    if not out.get("reason"):
        return False, "block must include a reason"
    if "10" not in str(out.get("reason", "")) and "한도" not in str(out.get("reason", "")):
        return False, f"reason doesn't reference threshold: {out.get('reason')}"
    return True, f"block reason OK: '{out['reason'][:50]}'"


def test_warn_has_reason() -> tuple[bool, str]:
    with _with_conf(None):
        out = classify_capacity(7, {"gpu_temp_c": 60, "gpu_percent": 40})
    if out.get("status") != "warn":
        return False, f"expected warn, got {out.get('status')}"
    if not out.get("reason"):
        return False, "warn must include a reason"
    return True, f"warn reason OK: '{out['reason'][:50]}'"


def test_ok_has_no_reason() -> tuple[bool, str]:
    with _with_conf(None):
        out = classify_capacity(0, {"gpu_temp_c": 50, "gpu_percent": 10})
    if out.get("status") != "ok":
        return False, f"expected ok, got {out.get('status')}"
    if out.get("reason") is not None:
        return False, f"ok status should have null reason, got: {out.get('reason')}"
    return True, "ok status has null reason"


# ============================================================================
# Group 5 — cluster-aware capacity scaling (cluster_capacity.conf)
# ============================================================================

def _with_conf(content: str | None):
    """Context manager patching CLUSTER_CAPACITY_CONF.

    If content is None → point at a nonexistent path (simulate no file).
    Otherwise write content to a temp file and point at it.
    """
    class _Ctx:
        def __enter__(self):
            if content is None:
                self._tmp = None
                self._patch = patch.object(
                    system_monitor, "CLUSTER_CAPACITY_CONF",
                    "/nonexistent/path/cluster_capacity.conf",
                )
            else:
                self._tmp = tempfile.NamedTemporaryFile(
                    mode="w", suffix=".conf", delete=False, encoding="utf-8"
                )
                self._tmp.write(content)
                self._tmp.close()
                self._patch = patch.object(
                    system_monitor, "CLUSTER_CAPACITY_CONF", self._tmp.name
                )
            self._patch.start()
            return self

        def __exit__(self, *exc):
            self._patch.stop()
            if self._tmp is not None:
                Path(self._tmp.name).unlink(missing_ok=True)

    return _Ctx()


def test_cluster_no_conf_multiplier_and_block() -> tuple[bool, str]:
    """No conf → multiplier 1.0, thresholds unchanged (regression)."""
    with _with_conf(None):
        mult = _cluster_capacity_multiplier()
        if mult != 1.0:
            return False, f"expected multiplier 1.0, got {mult}"
        out = classify_capacity(10, {})
        if out.get("status") != "block":
            return False, f"expected block at 10 (baseline), got {out.get('status')}"
    return True, "no conf → multiplier 1.0, classify(10)=block unchanged"


def test_cluster_two_node_scaling() -> tuple[bool, str]:
    """2 nodes @4 each → multiplier 2.0, block cutoff 20."""
    conf = (
        "# cluster_capacity.conf\n"
        "master  10.0.0.11  4   3\n"
        "worker  10.0.0.12  4   3\n"
    )
    with _with_conf(conf):
        mult = _cluster_capacity_multiplier()
        if mult != 2.0:
            return False, f"expected multiplier 2.0, got {mult}"
        # was block at baseline (10>=10); with 2x, block=20, warn=12 → 11 is ok
        ok_out = classify_capacity(11, {})
        if ok_out.get("status") != "ok":
            return False, f"expected ok at 11 (block scaled to 20, warn to 12), got {ok_out.get('status')}"
        # 15 is now warn (>=12) but no longer block (<20)
        warn_out = classify_capacity(15, {})
        if warn_out.get("status") == "block":
            return False, f"expected non-block at 15 under 2x scaling, got block"
        # 20 hits the scaled block cutoff
        block_out = classify_capacity(20, {})
        if block_out.get("status") != "block":
            return False, f"expected block at 20 (scaled cutoff), got {block_out.get('status')}"
    return True, "2 nodes → mult 2.0, block cutoff 20 (11=ok, 15=non-block, 20=block)"


def test_cluster_unknown_node_conservative() -> tuple[bool, str]:
    """'?' capacity treated as baseline (4), not skipped/over-counted."""
    conf = (
        "master  10.0.0.11  4   3\n"
        "worker  10.0.0.12  ?   ?\n"
    )
    with _with_conf(conf):
        mult = _cluster_capacity_multiplier()
        # (4 + 4[baseline for ?]) / 4 = 2.0
        if mult != 2.0:
            return False, f"expected multiplier 2.0 ('?' → baseline 4), got {mult}"
    return True, "'?' node treated conservatively as baseline (mult 2.0)"


def test_cluster_broken_conf_fallback() -> tuple[bool, str]:
    """Garbage content → safe fallback to 1.0."""
    conf = "!!! totally broken @@@\nnot a b\nx y z\n"
    with _with_conf(conf):
        mult = _cluster_capacity_multiplier()
        if mult != 1.0:
            return False, f"expected safe fallback 1.0, got {mult}"
        out = classify_capacity(10, {})
        if out.get("status") != "block":
            return False, f"expected baseline block at 10 on fallback, got {out.get('status')}"
    return True, "broken conf → safe fallback 1.0, baseline behavior preserved"


# ============================================================================
# Group 6 — cluster-aware GPU aggregation (LB-3 item 3)
# ============================================================================

def _worker_entry(mgmt: str, pct: int | None, temp: int | None, stale: bool):
    return {
        "mgmt_ip": mgmt, "fast_ip": mgmt, "role": "worker",
        "gpu_percent": pct, "gpu_temp_c": temp,
        "last_updated": 0.0, "stale": stale, "reachable": not stale,
    }


def test_cluster_gpu_worker_hotter_than_local() -> tuple[bool, str]:
    """워커 GPU가 로컬(A)보다 뜨거울 때 워커 값 기준으로 차단해야 한다."""
    original_workers, original_cache = cm._workers, dict(cm._cache)
    try:
        cm._workers = [{"role": "worker", "mgmt_ip": "10.0.0.9",
                        "fast_ip": "10.0.0.9", "port": 22}]
        # 워커 90°C (block 임계 85°C 초과), 로컬(A)은 50°C
        cm._cache = {"10.0.0.9": _worker_entry("10.0.0.9", 20, 90, False)}
        out = classify_capacity(0, {"gpu_temp_c": 50, "gpu_percent": 10})
        ok = out["status"] == "block" and out["gpu_temp_c"] == 90
        return ok, f"status={out['status']} gpu_temp_c={out['gpu_temp_c']} (worker 90°C wins)"
    finally:
        cm._workers, cm._cache = original_workers, original_cache


def test_cluster_gpu_worker_util_warn() -> tuple[bool, str]:
    """워커 GPU 사용률이 로컬보다 높고 warn 임계 초과 → 워커 값 기준 warn."""
    original_workers, original_cache = cm._workers, dict(cm._cache)
    try:
        cm._workers = [{"role": "worker", "mgmt_ip": "10.0.0.9",
                        "fast_ip": "10.0.0.9", "port": 22}]
        # 워커 사용률 98% (warn 임계 95% 초과), 로컬은 30%, 온도는 둘 다 정상
        cm._cache = {"10.0.0.9": _worker_entry("10.0.0.9", 98, 60, False)}
        out = classify_capacity(0, {"gpu_temp_c": 55, "gpu_percent": 30})
        ok = out["status"] == "warn" and out["gpu_percent"] == 98
        return ok, f"status={out['status']} gpu_percent={out['gpu_percent']} (worker 98% wins)"
    finally:
        cm._workers, cm._cache = original_workers, original_cache


def test_cluster_gpu_no_workers_local_only() -> tuple[bool, str]:
    """클러스터 미설정(캐시 비어있음) → 기존 로컬-only 동작 그대로 (회귀)."""
    original_workers, original_cache = cm._workers, dict(cm._cache)
    try:
        cm._workers = []
        cm._cache = {}
        # 로컬 온도만으로 판정 — 90°C면 block, 50°C면 ok
        hot = classify_capacity(0, {"gpu_temp_c": 90, "gpu_percent": 10})
        cool = classify_capacity(0, {"gpu_temp_c": 50, "gpu_percent": 10})
        ok = (hot["status"] == "block" and hot["gpu_temp_c"] == 90
              and cool["status"] == "ok" and cool["gpu_temp_c"] == 50)
        return ok, f"no workers → local-only (hot={hot['status']}, cool={cool['status']})"
    finally:
        cm._workers, cm._cache = original_workers, original_cache


# ============================================================================
# Runner
# ============================================================================

async def main() -> int:
    print("=" * 70)
    print("Group 1 — Counter mechanics")
    print("=" * 70)
    g1 = []
    for fn in (test_counter_basic, test_counter_floor,
               test_counter_concurrent, test_counter_imbalanced):
        ok, msg = await fn()
        g1.append(ok)
        icon = "✓" if ok else "✗"
        print(f"  {icon} {fn.__name__}: {msg}")

    print(f"\n" + "=" * 70)
    print(f"Group 2 — classify_capacity decision matrix ({len(CLASSIFY_CASES)} cases)")
    print("=" * 70)
    g2_pass, g2_total, g2_msgs = run_classify_group()
    for ok, msg in g2_msgs:
        icon = "✓" if ok else "✗"
        print(f"  {icon} {msg}")

    print(f"\n" + "=" * 70)
    print("Group 3 — system_monitor read sanity")
    print("=" * 70)
    g3_ok, g3_msg = test_thermal_read()
    icon = "✓" if g3_ok else "✗"
    print(f"  {icon} {g3_msg}")

    print(f"\n" + "=" * 70)
    print("Group 4 — capacity reason text")
    print("=" * 70)
    g4 = []
    for fn in (test_block_has_reason, test_warn_has_reason, test_ok_has_no_reason):
        ok, msg = fn()
        g4.append(ok)
        icon = "✓" if ok else "✗"
        print(f"  {icon} {fn.__name__}: {msg}")

    print(f"\n" + "=" * 70)
    print("Group 5 — cluster-aware capacity scaling")
    print("=" * 70)
    g5 = []
    for fn in (test_cluster_no_conf_multiplier_and_block,
               test_cluster_two_node_scaling,
               test_cluster_unknown_node_conservative,
               test_cluster_broken_conf_fallback):
        ok, msg = fn()
        g5.append(ok)
        icon = "✓" if ok else "✗"
        print(f"  {icon} {fn.__name__}: {msg}")

    print(f"\n" + "=" * 70)
    print("Group 6 — cluster-aware GPU aggregation (LB-3 item 3)")
    print("=" * 70)
    g6 = []
    for fn in (test_cluster_gpu_worker_hotter_than_local,
               test_cluster_gpu_worker_util_warn,
               test_cluster_gpu_no_workers_local_only):
        ok, msg = fn()
        g6.append(ok)
        icon = "✓" if ok else "✗"
        print(f"  {icon} {fn.__name__}: {msg}")

    total_pass = sum(g1) + g2_pass + (1 if g3_ok else 0) + sum(g4) + sum(g5) + sum(g6)
    total = len(g1) + g2_total + 1 + len(g4) + len(g5) + len(g6)

    print(f"\n" + "=" * 70)
    print(f"OVERALL: {total_pass}/{total} ({100*total_pass/total:.1f}%)")
    print(f"  Group 1 (counter):       {sum(g1)}/{len(g1)}")
    print(f"  Group 2 (classify):      {g2_pass}/{g2_total}")
    print(f"  Group 3 (thermal):       {(1 if g3_ok else 0)}/1")
    print(f"  Group 4 (reason text):   {sum(g4)}/{len(g4)}")
    print(f"  Group 5 (cluster scale): {sum(g5)}/{len(g5)}")
    print(f"  Group 6 (cluster GPU):   {sum(g6)}/{len(g6)}")
    print(f"  Thresholds: {CAPACITY_THRESHOLDS}")
    print("=" * 70)

    return 0 if total_pass == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

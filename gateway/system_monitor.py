"""System resource monitor helpers — CPU, memory, GPU, thermal, active jobs.

Used by /system/resources endpoint and the Streamlit top-bar resource badges.
Minimal overhead: psutil for CPU/RAM, nvidia-smi subprocess for GPU,
sysfs read for ACPI thermal zones.
"""
import glob
import os
import subprocess
from typing import Any

from gateway.cluster_monitor import get_cluster_gpu_max

try:
    import psutil
    _HAS_PSUTIL = True
except ImportError:
    _HAS_PSUTIL = False


def _query_nvidia_smi(field: str) -> str | None:
    """Single-field nvidia-smi query helper."""
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--query-gpu={field}",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        pass
    return None


def _read_gpu_utilization() -> int | None:
    """Max GPU utilization percent across GPUs."""
    raw = _query_nvidia_smi("utilization.gpu")
    if not raw:
        return None
    try:
        vals = [int(x.strip()) for x in raw.splitlines() if x.strip().isdigit()]
        return max(vals) if vals else None
    except ValueError:
        return None


def _read_gpu_temperature() -> int | None:
    """Max GPU edge temperature in °C."""
    raw = _query_nvidia_smi("temperature.gpu")
    if not raw:
        return None
    try:
        vals = [int(x.strip()) for x in raw.splitlines() if x.strip().isdigit()]
        return max(vals) if vals else None
    except ValueError:
        return None


def _read_gpu_power() -> float | None:
    """Total GPU power draw in watts (sum across GPUs)."""
    raw = _query_nvidia_smi("power.draw")
    if not raw:
        return None
    try:
        total = sum(
            float(x.strip()) for x in raw.splitlines()
            if x.strip().replace(".", "").replace("-", "").isdigit()
        )
        return round(total, 1) if total > 0 else None
    except ValueError:
        return None


def _read_max_acpi_thermal() -> float | None:
    """Highest ACPI thermal-zone reading in °C (motherboard / CPU package).

    Useful as an early-warning signal even when GPU edge temp is fine —
    sustained ARM SoC load shows up here.
    """
    max_temp = -1.0
    for path in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            with open(path, "r") as f:
                milli = int(f.read().strip())
            if milli > 0:
                c = milli / 1000.0
                if c > max_temp:
                    max_temp = c
        except (OSError, ValueError):
            continue
    return round(max_temp, 1) if max_temp > 0 else None


def get_system_resources() -> dict[str, Any]:
    """Snapshot of current system load and thermal state.

    Returns dict with keys:
      cpu_percent: 0-100 or None
      memory_percent: 0-100 or None
      gpu_percent: 0-100 or None
      gpu_temp_c: int or None — GPU edge temperature
      gpu_power_w: float or None — total GPU power draw
      max_thermal_c: float or None — max ACPI thermal zone (mainboard/SoC)
    """
    result: dict[str, Any] = {
        "cpu_percent": None,
        "memory_percent": None,
        "gpu_percent": None,
        "gpu_temp_c": None,
        "gpu_power_w": None,
        "max_thermal_c": None,
    }
    if _HAS_PSUTIL:
        result["cpu_percent"] = psutil.cpu_percent(interval=None)
        result["memory_percent"] = psutil.virtual_memory().percent
    result["gpu_percent"] = _read_gpu_utilization()
    result["gpu_temp_c"] = _read_gpu_temperature()
    result["gpu_power_w"] = _read_gpu_power()
    result["max_thermal_c"] = _read_max_acpi_thermal()
    return result


# === 클러스터 인지형 capacity 스케일링 ===

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLUSTER_CAPACITY_CONF = os.path.join(PROJECT_ROOT, "scripts", "cluster_capacity.conf")

# CAPACITY_THRESHOLDS의 active_jobs 값은 원래 단독 노드(NUM_PARALLEL=4, Phase 9
# 2026-02-24 DGX Spark 튜닝) 기준으로 튜닝됐다. cluster_capacity.conf가 있으면
# 노드별 NUM_PARALLEL 합을 이 기준값으로 나눈 배율만큼 active_jobs 컷오프를 늘린다.
_BASELINE_NUM_PARALLEL = 4


def _cluster_capacity_multiplier() -> float:
    """cluster_capacity.conf가 있으면 노드별 NUM_PARALLEL 합/기준값 배율을 반환.

    파일이 없으면(단독 설치, 지금까지의 기본 동작) 1.0 — 기존 임계값 그대로.
    파싱 실패/빈 파일이면 안전하게 1.0으로 폴백한다(그대로 동작 유지가 클러스터
    스케일링 시도보다 안전).
    """
    if not os.path.isfile(CLUSTER_CAPACITY_CONF):
        return 1.0

    total_parallel = 0
    try:
        with open(CLUSTER_CAPACITY_CONF, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split()
                if len(parts) < 3:
                    continue
                # <role> <mgmt_ip> <NUM_PARALLEL> <MAX_LOADED_MODELS>
                np_str = parts[2]
                if np_str == "?":
                    # 감지 실패한 노드 — 보수적으로 기준값 취급 (과대평가 방지)
                    np_str = str(_BASELINE_NUM_PARALLEL)
                total_parallel += int(np_str)
    except (OSError, ValueError):
        return 1.0

    if total_parallel <= 0:
        return 1.0
    return total_parallel / _BASELINE_NUM_PARALLEL


# === Capacity classification thresholds ===

CAPACITY_THRESHOLDS = {
    "block_active_jobs": 10,    # >= this many in-flight workflows → block
    "warn_active_jobs": 6,      # >= this many → warn
    "block_gpu_temp": 85,       # GPU temp >= 85°C → block (thermal protection)
    "warn_gpu_temp": 76,        # GPU temp >= 76°C → warn
    "warn_gpu_percent": 95,     # GPU util >= 95% → warn
}


def classify_capacity(active_jobs: int, resources: dict[str, Any]) -> dict[str, Any]:
    """Decide whether new submissions should pass / warn / block.

    cluster_capacity.conf가 있으면 노드별 capacity 합에 비례해
    block_active_jobs/warn_active_jobs를 스케일링한다(Phase B). GPU 사용률/온도
    임계값은 로컬(master) 값과 cluster_monitor가 캐시한 워커 노드들의 최댓값
    중 더 높은 쪽을 사용한다(LB-3 항목 3) — 한 노드라도 과열이면 차단/경고.
    클러스터 캐시가 비어있으면(단독 설치 또는 첫 폴링 전) 로컬 값만 사용한다.

    Returns:
      {"status": "ok" | "warn" | "block",
       "reason": str | None,
       "active_jobs": int,
       "gpu_temp_c": int | None,
       "gpu_percent": int | None}
    """
    multiplier = _cluster_capacity_multiplier()
    t = dict(CAPACITY_THRESHOLDS)  # 원본 상수를 변경하지 않도록 복사
    t["block_active_jobs"] = max(1, round(CAPACITY_THRESHOLDS["block_active_jobs"] * multiplier))
    t["warn_active_jobs"] = max(1, round(CAPACITY_THRESHOLDS["warn_active_jobs"] * multiplier))
    gpu_temp = resources.get("gpu_temp_c")
    gpu_pct = resources.get("gpu_percent")

    # LB-3: 워커 노드들의 GPU 최댓값과 비교해 더 뜨거운/바쁜 쪽을 채택.
    # 캐시가 비어있으면(단독 설치/첫 폴링 전) 모두 None → 로컬 값 유지.
    cluster_max = get_cluster_gpu_max()
    worker_temp = cluster_max.get("gpu_temp_c")
    worker_pct = cluster_max.get("gpu_percent")
    if worker_temp is not None and (gpu_temp is None or worker_temp > gpu_temp):
        gpu_temp = worker_temp
    if worker_pct is not None and (gpu_pct is None or worker_pct > gpu_pct):
        gpu_pct = worker_pct

    # BLOCK — hard cap
    if active_jobs >= t["block_active_jobs"]:
        return {
            "status": "block",
            "reason": (
                f"동시 작업 {active_jobs}건 진행 중 (한도 {t['block_active_jobs']}). "
                "1-2분 후 다시 시도해주세요."
            ),
            "active_jobs": active_jobs,
            "gpu_temp_c": gpu_temp,
            "gpu_percent": gpu_pct,
        }
    if gpu_temp is not None and gpu_temp >= t["block_gpu_temp"]:
        return {
            "status": "block",
            "reason": (
                f"GPU 온도 {gpu_temp}°C — 안전을 위해 잠시 차단. "
                "1-2분 후 다시 시도해주세요."
            ),
            "active_jobs": active_jobs,
            "gpu_temp_c": gpu_temp,
            "gpu_percent": gpu_pct,
        }

    # WARN — degraded but allowed
    warn_reasons = []
    if active_jobs >= t["warn_active_jobs"]:
        warn_reasons.append(f"{active_jobs}건 동시 진행 중")
    if gpu_temp is not None and gpu_temp >= t["warn_gpu_temp"]:
        warn_reasons.append(f"GPU {gpu_temp}°C")
    if gpu_pct is not None and gpu_pct >= t["warn_gpu_percent"]:
        warn_reasons.append(f"GPU 사용률 {gpu_pct}%")
    if warn_reasons:
        return {
            "status": "warn",
            "reason": (
                "현재 시스템이 바쁩니다 — " + ", ".join(warn_reasons)
                + ". 응답이 평소보다 늦을 수 있습니다 (1-3분)."
            ),
            "active_jobs": active_jobs,
            "gpu_temp_c": gpu_temp,
            "gpu_percent": gpu_pct,
        }

    return {
        "status": "ok",
        "reason": None,
        "active_jobs": active_jobs,
        "gpu_temp_c": gpu_temp,
        "gpu_percent": gpu_pct,
    }

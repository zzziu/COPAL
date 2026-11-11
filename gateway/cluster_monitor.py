"""클러스터 워커 노드 GPU 원격 수집 (LB-3 항목 2).

master(A)는 COPAL이 로컬에서 도는 노드라 `gateway/system_monitor.py`가
`nvidia-smi`를 직접 호출해 이미 GPU 상태를 본다. 이 모듈은 **워커 노드**
(예: worker-01, COPAL 없이 Ollama+GPU만 제공)를 SSH로 폴링해 GPU 사용률/
온도만 수집한다. CPU/RAM은 수집하지 않는다 — 워커에서 그 값은 로드밸런싱
용량 판단에 의미가 없다.

설계 원칙 (LB-2 cluster-infra-builder 원칙 계승):
- **감지/설정 기반**: `scripts/cluster.conf`가 있으면 클러스터 모드, 없으면
  단독 설치 모드 — 폴링 태스크 자체를 시작하지 않아 오버헤드 0.
- **부분 실패는 부분 성공**: 한 워커 SSH가 실패해도 다른 워커 폴링은 계속되며
  (`asyncio.gather(..., return_exceptions=True)`), 실패한 노드는 마지막 정상값을
  유지한 채 `stale=True` 플래그만 세운다 (값을 지우지 않는다).
- **즉시 읽기 캐시**: `/system/resources` 요청은 `get_cluster_gpu_snapshot()`으로
  모듈 레벨 캐시를 즉시 읽는다. 요청 경로에서 SSH를 하지 않으므로 워커가
  다운돼도 응답이 지연되지 않는다.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLUSTER_CONF = os.path.join(PROJECT_ROOT, "scripts", "cluster.conf")

POLL_INTERVAL_S = 10.0   # 폴링 주기
SSH_TIMEOUT_S = 5.0      # SSH 명령 전체 타임아웃 (ConnectTimeout=3 + 여유)
SSH_CONNECT_TIMEOUT = 3  # SSH 연결 타임아웃 (초)

_REMOTE_GPU_CMD = (
    "nvidia-smi --query-gpu=utilization.gpu,temperature.gpu "
    "--format=csv,noheader,nounits"
)

# 모듈 레벨 캐시. 키 = 워커 관리망 IP.
# 값 shape은 get_cluster_gpu_snapshot() docstring 참고.
_cache: dict[str, dict[str, Any]] = {}
_workers: list[dict[str, Any]] = []
_poll_task: asyncio.Task | None = None


def _parse_worker_nodes(conf_path: str | None = None) -> list[dict[str, Any]]:
    """cluster.conf에서 워커 노드만 뽑아 리스트로 반환.

    형식: `<역할> <관리망IP> <고속망IP> <SSH포트>` (setup_cluster.sh parse_conf 형식).
    master 노드는 제외 (로컬 처리). 파싱은 관대하게(malformed 줄은 조용히 스킵) —
    모니터가 살짝 잘못된 conf 때문에 앱 전체를 죽이면 안 된다. 파일 자체가
    없거나 워커가 하나도 없으면 빈 리스트 → 폴링 미시작(단독 설치와 동일).

    conf_path 미지정 시 모듈 상수 CLUSTER_CONF를 호출 시점에 읽는다(테스트에서
    경로를 재지정할 수 있도록 def-time 바인딩을 피함).
    """
    if conf_path is None:
        conf_path = CLUSTER_CONF
    if not os.path.isfile(conf_path):
        return []
    workers: list[dict[str, Any]] = []
    try:
        with open(conf_path, "r", encoding="utf-8") as f:
            for rawline in f:
                line = rawline.split("#", 1)[0].strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) < 4:
                    continue
                role, mgmt, fast, port = parts[0], parts[1], parts[2], parts[3]
                if role != "worker":
                    continue
                if not port.isdigit():
                    continue
                workers.append({
                    "role": role,
                    "mgmt_ip": mgmt,
                    "fast_ip": fast,
                    "port": int(port),
                })
    except OSError:
        return []
    return workers


async def _poll_node(node: dict[str, Any]) -> None:
    """워커 하나를 SSH로 조회해 캐시를 갱신. 실패 시 stale 플래그만 세운다.

    시스템 변경이 없는 순수 읽기 명령(nvidia-smi)이므로 dry-run 개념 불필요 —
    항상 실제 실행한다.
    """
    mgmt = node["mgmt_ip"]
    port = node["port"]
    entry = _cache[mgmt]

    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ssh", "-p", str(port),
            "-o", f"ConnectTimeout={SSH_CONNECT_TIMEOUT}",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=accept-new",
            mgmt, _REMOTE_GPU_CMD,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, _stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=SSH_TIMEOUT_S
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            _mark_stale(entry, "ssh timeout")
            return

        if proc.returncode != 0:
            _mark_stale(entry, f"ssh rc={proc.returncode}")
            return

        util, temp = _parse_gpu_output(stdout_b.decode("utf-8", "replace"))
        if util is None and temp is None:
            # SSH는 됐지만 nvidia-smi 출력이 파싱 불가(GPU 없는 노드/[N/A] 등)
            _mark_stale(entry, "unparseable nvidia-smi output")
            return

        entry["gpu_percent"] = util
        entry["gpu_temp_c"] = temp
        entry["last_updated"] = time.time()
        entry["stale"] = False
        entry["reachable"] = True
    except asyncio.CancelledError:
        if proc is not None and proc.returncode is None:
            proc.kill()
        raise
    except (OSError, ValueError) as e:
        _mark_stale(entry, f"{type(e).__name__}: {e}")


def _mark_stale(entry: dict[str, Any], why: str) -> None:
    """폴링 실패 — 마지막 정상값은 유지하고 stale 플래그만 세운다."""
    entry["stale"] = True
    entry["reachable"] = False
    logger.debug("cluster GPU poll failed for %s: %s", entry.get("mgmt_ip"), why)


def _parse_gpu_output(text: str) -> tuple[int | None, int | None]:
    """`nvidia-smi --query-gpu=utilization.gpu,temperature.gpu` 출력 파싱.

    각 줄이 하나의 GPU (`util, temp`). 여러 GPU면 각각 최댓값을 취한다
    (system_monitor.py의 로컬 GPU 집계와 동일 방침).
    """
    utils: list[int] = []
    temps: list[int] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        cols = [c.strip() for c in line.split(",")]
        if len(cols) >= 1 and cols[0].isdigit():
            utils.append(int(cols[0]))
        if len(cols) >= 2 and cols[1].isdigit():
            temps.append(int(cols[1]))
    return (max(utils) if utils else None, max(temps) if temps else None)


async def _poll_all_once() -> None:
    """모든 워커를 병렬 폴링. 한 노드 실패가 다른 노드를 막지 않는다."""
    if not _workers:
        return
    await asyncio.gather(
        *(_poll_node(n) for n in _workers),
        return_exceptions=True,
    )


async def _poll_loop() -> None:
    """백그라운드 폴링 루프. 즉시 1회 폴링 후 POLL_INTERVAL_S 주기 반복."""
    while True:
        try:
            await _poll_all_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("cluster GPU poll cycle error")
        await asyncio.sleep(POLL_INTERVAL_S)


async def start_cluster_monitor() -> bool:
    """폴링 태스크 시작. cluster.conf가 없거나 워커가 없으면 시작하지 않는다.

    Returns:
        True  — 클러스터 모드로 폴링 태스크 시작됨
        False — 단독 설치(또는 워커 없음) → 태스크 미시작, 오버헤드 0
    """
    global _workers, _cache, _poll_task

    if _poll_task is not None and not _poll_task.done():
        # 이미 실행 중 (중복 시작 방지, 멱등성)
        return True

    _workers = _parse_worker_nodes()
    if not _workers:
        logger.info("cluster_monitor: cluster.conf 없음/워커 없음 → 폴링 미시작 (단독 설치 모드)")
        return False

    _cache = {
        w["mgmt_ip"]: {
            "mgmt_ip": w["mgmt_ip"],
            "fast_ip": w["fast_ip"],
            "role": w["role"],
            "gpu_percent": None,
            "gpu_temp_c": None,
            "last_updated": None,
            "stale": True,       # 첫 폴링 전까지는 stale
            "reachable": False,
        }
        for w in _workers
    }

    _poll_task = asyncio.create_task(_poll_loop())
    logger.info(
        "cluster_monitor: %d개 워커 GPU 폴링 시작 (%ds 주기): %s",
        len(_workers), int(POLL_INTERVAL_S),
        ", ".join(w["mgmt_ip"] for w in _workers),
    )
    return True


async def stop_cluster_monitor() -> None:
    """폴링 태스크 종료 (FastAPI lifespan shutdown에서 호출)."""
    global _poll_task
    if _poll_task is None:
        return
    _poll_task.cancel()
    try:
        await _poll_task
    except asyncio.CancelledError:
        pass
    finally:
        _poll_task = None
    logger.info("cluster_monitor: 폴링 태스크 종료")


def get_cluster_gpu_snapshot() -> dict[str, Any]:
    """캐시된 워커 GPU 상태의 즉시 스냅샷 (SSH 왕복 없음).

    이 함수가 항목 3(`gateway/system_monitor.py` 집계)과 항목 4(UI 배지)가
    가져다 쓰는 공개 진입점이다.

    Returns dict:
      {
        "enabled": bool,          # 클러스터 모드로 폴링 중이면 True,
                                  #   단독 설치(워커 없음)면 False
        "worker_count": int,      # 워커 노드 수 (enabled=False면 0)
        "nodes": [                # 워커별 상태 (mgmt_ip 순서 안정)
          {
            "mgmt_ip": str,
            "fast_ip": str,
            "role": "worker",
            "gpu_percent": int | None,   # 최근 정상값 (미조회/파싱실패면 None)
            "gpu_temp_c": int | None,    # 최근 정상값 (°C)
            "last_updated": float | None,# epoch 초, 마지막 정상 조회 시각
            "stale": bool,               # True면 마지막 폴링 실패(값은 최근 정상값)
            "reachable": bool,           # 마지막 폴링에서 SSH+조회 성공 여부
          },
          ...
        ],
      }

    항목 3에서 "워커 중 최댓값"을 쉽게 얻으려면 편의 함수
    get_cluster_gpu_max()를 사용할 수 있다.
    """
    nodes = [dict(entry) for entry in _cache.values()]
    return {
        "enabled": bool(_workers),
        "worker_count": len(_workers),
        "nodes": nodes,
    }


def get_cluster_gpu_max() -> dict[str, Any]:
    """워커들의 GPU 사용률/온도 최댓값 (항목 3 집계 편의 함수).

    마지막 정상값을 유지하는 stale 노드의 값도 포함한다 — 워커가 뜨거웠다가
    응답 불가가 됐을 때 "여유 있음"으로 오판하지 않도록 보수적으로 처리
    (LB-3 설계: 실패 노드는 값을 지우지 않고 유지). 값이 하나도 없으면 None.

    Returns:
      {
        "gpu_percent": int | None,   # 워커 중 최고 사용률
        "gpu_temp_c": int | None,    # 워커 중 최고 온도
        "worker_count": int,         # 워커 수
        "any_stale": bool,           # 하나라도 stale이면 True
      }
    """
    utils = [e["gpu_percent"] for e in _cache.values() if e["gpu_percent"] is not None]
    temps = [e["gpu_temp_c"] for e in _cache.values() if e["gpu_temp_c"] is not None]
    any_stale = any(e["stale"] for e in _cache.values())
    return {
        "gpu_percent": max(utils) if utils else None,
        "gpu_temp_c": max(temps) if temps else None,
        "worker_count": len(_workers),
        "any_stale": any_stale,
    }

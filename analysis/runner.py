"""분석 작업 실행기.

- 상태는 data/analysis/jobs/<id>/status.json 에만 둔다. 쓰는 곳은 이 모듈뿐이고
  (tmp → rename 원자적 쓰기), 끝난 상태(done/failed/cancelled/interrupted)는 다시 바꾸지 않는다.
- 동시 1건: data/analysis/run.lock 을 flock 으로 잡고 그 fd 를 작업 프로세스에 넘긴다.
  작업이 살아 있는 동안 lock 이 유지되고, 끝나면 커널이 풀어 준다.
- 시간 한도는 실제 경과 시간이다. RLIMIT_CPU 는 쓰지 않는다(스레드 합산이라 8스레드면 1/8 에 죽는다).
- 메모리 한도는 systemd-run --user --scope 의 MemoryMax(+MemorySwapMax=0). 쓸 수 없으면
  RLIMIT_AS 로 대신하고 상태에 memory_guard="rlimit" 를 남긴다.
- API 가 다시 시작하면 reconcile() 이 남은 작업을 끝내고 interrupted 로 적는다.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import ValidationError

from analysis import inputs
from analysis.config import PIPELINES_DIR, PROJECT_ROOT, get_analysis_settings
from analysis.pipelines import PIPELINES

TERMINAL = {"done", "failed", "cancelled", "interrupted"}
_JOB_RE = re.compile(r"^[0-9a-f]{32}$")
_FILE_RE = re.compile(r"^[\w.\-]{1,160}$")
_SYSTEM_READ = ["/usr", "/lib", "/lib32", "/lib64", "/bin", "/sbin", "/etc"]
_DEV_RW = ["/dev/null", "/dev/zero"]
_DEV_READ = ["/dev/urandom", "/dev/random"]
_LAUNCH_FAIL = 126  # analysis/_launch.py 가 격리 설정에 실패했을 때
_LAUNCHER = PROJECT_ROOT / "analysis" / "_launch.py"
_KILL_GRACE = 5.0
_FREE_DISK_MIN = 2 * 1024 ** 3


class JobError(Exception):
    """화면에 코드와 함께 보여 줄 수 있는 오류."""

    def __init__(self, code: str, status: int = 400, detail: str = ""):
        super().__init__(code)
        self.code, self.status, self.detail = code, status, detail


# ── 상태 파일 ──────────────────────────────────────────────

def _job_dir(job_id: str) -> Path:
    if not _JOB_RE.match(job_id or ""):
        raise JobError("bad_job_id", 400)
    return get_analysis_settings().jobs_dir / job_id


def read_status(job_id: str) -> dict:
    try:
        return json.loads((_job_dir(job_id) / "status.json").read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise JobError("job_not_found", 404) from e


def _write_status(job_dir: Path, status: dict) -> None:
    tmp = job_dir / f".status.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, job_dir / "status.json")


_status_lock = threading.Lock()


def _update_status(job_dir: Path, **fields: Any) -> dict:
    """끝난 상태를 덮지 않는 갱신. 종료 상태를 쓰는 쪽이 먼저 이긴다."""
    with _status_lock:
        cur = json.loads((job_dir / "status.json").read_text(encoding="utf-8"))
        if cur.get("state") in TERMINAL:
            return cur
        cur.update(fields)
        _write_status(job_dir, cur)
        return cur


# ── 프로세스 확인 ──────────────────────────────────────────

def _proc_start_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return int(stat.rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _same_process_alive(status: dict) -> bool:
    pid, ticks = status.get("pid"), status.get("start_ticks")
    return bool(pid) and ticks is not None and _proc_start_ticks(pid) == ticks


def _killpg(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        pass


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _terminate_group(pgid: int, proc: subprocess.Popen | None = None) -> None:
    def alive() -> bool:
        if proc is not None:
            proc.poll()  # 끝난 리더를 거둬야 killpg(0) 이 남은 그룹원만 본다
        return _group_alive(pgid)

    _killpg(pgid, signal.SIGTERM)
    deadline = time.time() + _KILL_GRACE
    while time.time() < deadline and alive():
        time.sleep(0.1)
    if alive():
        _killpg(pgid, signal.SIGKILL)


def _kill_unit(unit: str | None) -> None:
    """scope(cgroup) 전체를 끝낸다 — 새 세션을 만든 자손까지(lock fd 를 쥔 채 남지 않게)."""
    if not unit:
        return
    try:
        subprocess.run(["systemctl", "--user", "kill", "--signal=SIGKILL", unit],
                       capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning(f"analysis: could not kill {unit}: {e}")


# ── 환경 점검 ──────────────────────────────────────────────

@lru_cache()
def landlock_abi() -> int:
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    return max(libc.syscall(444, None, 0, 1), 0)


# scope 탐침 결과. True 는 프로세스 수명 동안 유지한다(되던 것이 안 되면 실행 시점의 systemd-run
# 실패로 드러난다). False 는 _SCOPE_RETRY_SEC 뒤 다시 탐침한다 — 사용자 버스가 잠깐 죽었을 때
# lru_cache 로 False 를 영구 캐시하면 global 모드는 재시작 전까지 모든 샌드박스를 거부했다.
_SCOPE_OK: bool | None = None
_SCOPE_CHECKED_AT = 0.0
_SCOPE_RETRY_SEC = 60.0
_SCOPE_PROBING = False
_SCOPE_LOCK = threading.Lock()
_SCOPE_COND = threading.Condition(_SCOPE_LOCK)


def _probe_scope() -> bool:
    exe = shutil.which("systemd-run")
    if not exe:
        return False
    try:
        r = subprocess.run([exe, "--user", "--scope", "-q", "--collect",
                            "-p", "MemoryMax=64M", "--", "true"],
                           capture_output=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        logger.info(f"systemd-run scope unavailable: {e}")
        return False


def systemd_scope_ok() -> bool:
    """systemd user 매니저에 scope 를 만들 수 있는가 (MemoryMax 사용 가능 여부).

    첫 호출은 최대 15초 걸린다 — async 코드에서는 to_thread 로 부른다(code_executor 경유 포함).
    """
    global _SCOPE_OK, _SCOPE_CHECKED_AT, _SCOPE_PROBING
    with _SCOPE_LOCK:
        if _SCOPE_OK is True:
            return True
        fresh = time.monotonic() - _SCOPE_CHECKED_AT < _SCOPE_RETRY_SEC
        if _SCOPE_OK is False and (fresh or _SCOPE_PROBING):
            return False  # 재탐침 중이어도 직전 결과로 답한다 — 탐침(최대 15초) 뒤에 줄 서지 않는다
        if _SCOPE_PROBING:  # 첫 탐침이 진행 중: 아직 결과가 없으니 그것만 기다린다
            _SCOPE_COND.wait_for(lambda: not _SCOPE_PROBING)
            return bool(_SCOPE_OK)
        _SCOPE_PROBING = True  # 탐침은 락 밖에서 — 한 번에 하나만
    ok = _probe_scope()
    with _SCOPE_LOCK:
        _SCOPE_OK, _SCOPE_CHECKED_AT, _SCOPE_PROBING = ok, time.monotonic(), False
        _SCOPE_COND.notify_all()
    return ok


def availability() -> dict:
    """분석 기능을 쓸 수 있는지와 이유. 파이프라인별 상태 포함."""
    from config.settings import is_global_mode
    reasons = []
    if is_global_mode():
        reasons.append("global_mode")
    abi = landlock_abi()
    if not abi:
        reasons.append("landlock_unavailable")
    elif abi < 4:
        reasons.append("landlock_too_old")  # 네트워크(TCP) 차단은 ABI 4 부터
    pipelines = {}
    for name, p in PIPELINES.items():
        ok, why = p.available()
        pipelines[name] = {"available": ok, "reason": why, "hidden": p.hidden,
                           "label_ko": p.label_ko, "label_en": p.label_en}
        if p.needs_refdb:
            pipelines[name]["builds"] = p.refdb_builds()
    return {"enabled": not reasons, "reasons": reasons, "pipelines": pipelines,
            "memory_guard": "cgroup" if systemd_scope_ok() else "rlimit",
            "landlock_abi": landlock_abi()}


def _mem_available() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError) as e:
        logger.warning(f"meminfo unreadable: {e}")
    return 0


# ── 실행 ──────────────────────────────────────────────────

class Runner:
    def __init__(self) -> None:
        self._procs: dict[str, subprocess.Popen] = {}
        self._cancel: set[str] = set()
        self._mu = threading.Lock()

    # 시작
    def start(self, pipeline: str, input_id: str | None, params: dict) -> str:
        s = get_analysis_settings()
        avail = availability()
        if not avail["enabled"]:
            raise JobError("analysis_disabled", 503, ",".join(avail["reasons"]))
        p = PIPELINES.get(pipeline)
        if not p:
            raise JobError("unknown_pipeline", 400)
        ok, why = p.available()
        if not ok:
            raise JobError(why, 503)
        try:
            clean = p.params_model.model_validate(params or {}).model_dump()
        except ValidationError as e:
            raise JobError("bad_params", 400, str(e.errors()[:3])) from e

        input_path, input_meta = None, None
        if input_id:
            try:
                input_path, input_meta = inputs.resolve(input_id)
            except inputs.InputError as e:
                raise JobError(str(e), 400) from e

        if _mem_available() < s.mem_bytes:
            raise JobError("not_enough_memory", 409,
                           f"available={_mem_available() >> 30}GB need={s.analysis_mem_gb}GB")
        s.jobs_dir.mkdir(parents=True, exist_ok=True)
        need_disk = _FREE_DISK_MIN + (input_meta or {}).get("size", 0) * 5
        if shutil.disk_usage(s.jobs_dir).free < need_disk:
            raise JobError("not_enough_disk", 409)

        lock_fd = os.open(s.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            os.close(lock_fd)
            raise JobError("another_job_running", 409) from e

        try:
            return self._spawn(p, clean, input_id, input_path, lock_fd)
        finally:
            os.close(lock_fd)  # 작업 프로세스가 사본을 들고 있다

    def _spawn(self, p, clean: dict, input_id, input_path: Path | None, lock_fd: int) -> str:
        """작업 폴더 구성:
            jobs/<id>/status.json params.json launch.json log.txt   ← runner 만 쓴다 (작업은 params.json 읽기만)
            jobs/<id>/work/{results,tmp,progress.jsonl}             ← 작업이 쓸 수 있는 유일한 곳
        """
        s = get_analysis_settings()
        job_id = uuid.uuid4().hex
        job = s.jobs_dir / job_id
        work = job / "work"
        (work / "results").mkdir(parents=True)
        (work / "tmp").mkdir()

        params_path = job / "params.json"
        params_path.write_text(json.dumps({
            "pipeline": p.name, "params": clean, "threads": s.analysis_threads, "mem_gb": s.analysis_mem_gb,
            "input_path": str(input_path) if input_path else None,
            "work_dir": str(work), "refdb": str(s.refdb),
        }, ensure_ascii=False, indent=1), encoding="utf-8")

        def pinned(path: Path) -> dict:
            st = os.stat(path)
            return {"path": str(path), "dev": st.st_dev, "ino": st.st_ino}

        interp = p.interpreter_path()
        read_dirs = [d for d in _SYSTEM_READ if os.path.isdir(d)]
        read_dirs += [os.path.realpath(sys.prefix), str(PIPELINES_DIR)]
        for extra in (interp.parent.parent, s.env_prefix, s.refdb):
            if extra.is_dir():
                read_dirs.append(os.path.realpath(extra))
        read_files = [pinned(params_path)] + [{"path": d} for d in _DEV_READ if os.path.exists(d)]
        if input_path:
            read_files.append(pinned(input_path))
        threads = str(s.analysis_threads)
        env = {
            "PATH": f"{s.env_prefix / 'bin'}:/usr/bin:/bin",
            "HOME": str(work / "tmp"), "TMPDIR": str(work / "tmp"),
            "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "OMP_NUM_THREADS": threads, "OPENBLAS_NUM_THREADS": threads,
            "MKL_NUM_THREADS": threads, "MALLOC_ARENA_MAX": "2",
            "PYTHONDONTWRITEBYTECODE": "1", "R_LIBS_USER": str(work / "tmp" / "Rlib"),
        }
        use_scope = systemd_scope_ok()
        unit = f"copal-analysis-{job_id}.scope" if use_scope else None
        launch = {
            "cmd": [str(interp), str(p.script_path), str(job)],
            "cwd": str(work), "env": env,
            "read_dirs": list(dict.fromkeys(read_dirs)),
            "read_files": read_files,
            "rw_files": [f for f in _DEV_RW if os.path.exists(f)],
            "write_dirs": [str(work)],
            "rlimit_as": None if use_scope else s.mem_bytes,
        }
        (job / "launch.json").write_text(json.dumps(launch, indent=1), encoding="utf-8")

        now = time.time()
        status = {"id": job_id, "pipeline": p.name, "state": "running", "input_id": input_id,
                  "created": now, "started": now, "finished": None,
                  "timeout_sec": s.timeout_sec, "mem_gb": s.analysis_mem_gb,
                  "threads": s.analysis_threads,
                  "memory_guard": "cgroup" if use_scope else "rlimit", "unit": unit,
                  "pid": None, "pgid": None, "start_ticks": None,
                  "returncode": None, "error": None}
        _write_status(job, status)

        cmd = [sys.executable, "-I", str(_LAUNCHER), str(job / "launch.json")]
        if use_scope:
            cmd = ["systemd-run", "--user", "--scope", "-q", "--collect", f"--unit={unit}",
                   "-p", f"MemoryMax={s.mem_bytes}", "-p", "MemorySwapMax=0", "--"] + cmd
        log = open(job / "log.txt", "ab")
        try:
            proc = subprocess.Popen(cmd, cwd=str(work), stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True, pass_fds=(lock_fd,),
                                    env={"PATH": "/usr/bin:/bin",
                                         "XDG_RUNTIME_DIR": os.environ.get(
                                             "XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"),
                                         "DBUS_SESSION_BUS_ADDRESS": os.environ.get(
                                             "DBUS_SESSION_BUS_ADDRESS", "")})
        except OSError as e:
            log.close()
            _update_status(job, state="failed", finished=time.time(), error="spawn_failed")
            raise JobError("spawn_failed", 500, str(e)) from e
        log.close()
        _update_status(job, pid=proc.pid, pgid=proc.pid, start_ticks=_proc_start_ticks(proc.pid))
        with self._mu:
            self._procs[job_id] = proc
        threading.Thread(target=self._watch, args=(job_id, proc, s.timeout_sec, unit),
                         daemon=True, name=f"analysis-{job_id[:8]}").start()
        logger.info(f"analysis job {job_id} started: {p.name}")
        return job_id

    def _watch(self, job_id: str, proc: subprocess.Popen, timeout: float, unit: str | None) -> None:
        job = _job_dir(job_id)
        deadline = time.time() + timeout
        timed_out = False
        while True:
            try:
                rc = proc.wait(timeout=1.0)
                break
            except subprocess.TimeoutExpired:
                if job_id in self._cancel:
                    _terminate_group(proc.pid, proc)
                elif not timed_out and time.time() > deadline:
                    timed_out = True
                    _terminate_group(proc.pid, proc)
        # 같은 그룹·같은 scope 에 남은 자손까지 정리 (lock fd 를 쥔 채 남지 않게)
        if _group_alive(proc.pid):
            _terminate_group(proc.pid, proc)
        _kill_unit(unit)
        with self._mu:
            cancelled = job_id in self._cancel
        if cancelled:
            state, err = "cancelled", None
        elif timed_out:
            state, err = "failed", "timeout"
        elif rc == 0:
            state, err = "done", None
        else:
            state, err = "failed", _classify_failure(job, rc)
        _update_status(job, state=state, error=err, returncode=rc, finished=time.time())
        # 끝난 상태를 쓴 다음에 목록에서 뺀다 — 그 사이 들어온 취소가 "남의 작업" 경로로 가지 않게
        with self._mu:
            self._procs.pop(job_id, None)
            self._cancel.discard(job_id)
        logger.info(f"analysis job {job_id} {state} ({err or 'ok'})")

    # 취소
    def cancel(self, job_id: str) -> dict:
        st = read_status(job_id)
        if st["state"] in TERMINAL:
            return st
        with self._mu:
            proc = self._procs.get(job_id)
            if proc is not None:
                self._cancel.add(job_id)
        if proc is not None:
            if proc.poll() is None:  # 이미 거둔 리더의 pid 는 다른 프로세스가 쓸 수 있다
                _killpg(proc.pid, signal.SIGTERM)  # 감시 스레드가 마무리한다
            return read_status(job_id)
        # 이 프로세스가 띄우지 않은 작업(재시작 전 작업): 상태를 먼저 확정하고 끝낸다
        out = _update_status(_job_dir(job_id), state="cancelled", finished=time.time())
        _end_foreign(st)
        return out

    def reconcile(self) -> int:
        """API 시작 시: 끝나지 않은 작업을 끝내고 interrupted 로 적는다."""
        jobs_dir = get_analysis_settings().jobs_dir
        n = 0
        if not jobs_dir.is_dir():
            return 0
        for d in jobs_dir.iterdir():
            if not _JOB_RE.match(d.name):
                continue
            try:
                st = read_status(d.name)
                if st.get("state") in TERMINAL:
                    continue
                # 상태를 먼저 확정한 뒤 끝낸다 — 종료를 본 다른 감시자가 다른 상태를 쓰지 못하게
                _update_status(d, state="interrupted", finished=time.time(),
                               error="server_restarted")
                _end_foreign(st)
                n += 1
            except Exception as e:  # 작업 하나 때문에 API 가 뜨지 못하면 안 된다
                logger.warning(f"analysis job {d.name}: reconcile failed ({e})")
        if n:
            logger.warning(f"analysis: {n} job(s) interrupted by restart")
        return n


def _end_foreign(st: dict) -> None:
    """이 프로세스가 띄우지 않은 작업을 끝낸다. 상태 값은 형식을 확인하고 쓴다."""
    pid, pgid = st.get("pid"), st.get("pgid")
    if isinstance(pid, int) and isinstance(pgid, int) and pid == pgid > 1 \
            and _same_process_alive(st):
        _terminate_group(pgid)
    unit = st.get("unit")
    if isinstance(unit, str) and re.fullmatch(r"copal-analysis-[0-9a-f]{32}\.scope", unit):
        _kill_unit(unit)


def _tail(path: Path, n: int) -> str:
    try:
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fd = _open_regular(path.name, dfd)
        finally:
            os.close(dfd)
    except OSError:
        return ""
    with os.fdopen(fd, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - n))
        return f.read().decode("utf-8", "replace")


def _classify_failure(job: Path, rc: int) -> str:
    tail = _tail(job / "log.txt", 4000)
    if rc == _LAUNCH_FAIL and "[launch]" in tail:
        return "sandbox_setup_failed"
    # 메모리 신호를 먼저 본다 — 파이프라인이 하위 단계 실패로 감싸 보고해도 원인이 메모리면 그렇게 알린다
    if rc in (-signal.SIGKILL, 137):
        return "killed_memory_suspected"
    if "MemoryError" in tail or "cannot allocate" in tail.lower() or "OutOfMemoryError" in tail:
        return "killed_memory_suspected"
    m = re.findall(r"\[pipeline-error\] ([a-z0-9_]{1,40})", tail)
    if m:  # 파이프라인이 스스로 알린 사유 (입력 판정 실패 등)
        return m[-1]
    return f"exit_{rc}"


def running_count() -> int:
    jobs_dir = get_analysis_settings().jobs_dir
    if not jobs_dir.is_dir():
        return 0
    n = 0
    for d in jobs_dir.iterdir():
        try:
            st = json.loads((d / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if st.get("state") not in TERMINAL and _same_process_alive(st):
            n += 1
    return n


def list_jobs(limit: int = 50) -> list[dict]:
    jobs_dir = get_analysis_settings().jobs_dir
    if not jobs_dir.is_dir():
        return []
    out = []
    for d in jobs_dir.iterdir():
        if _JOB_RE.match(d.name) and (d / "status.json").is_file():
            try:
                out.append(read_status(d.name))
            except (JobError, ValueError):
                continue
    out.sort(key=lambda s: s.get("created") or 0, reverse=True)
    return out[:limit]


# ── 작업이 쓴 파일 읽기 ─────────────────────────────────────
# work/ 아래는 작업이 마음대로 바꿀 수 있다. symlink 를 따라가지 않도록 dir fd 에서 O_NOFOLLOW 로,
# FIFO·장치 파일에서 멈추지 않도록 O_NONBLOCK 으로 연 뒤 일반 파일만 받는다.

def _open_regular(name: str, dir_fd: int) -> int:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("not a regular file")
    flags = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, flags & ~os.O_NONBLOCK)
    return fd

def _open_results_dir(job_id: str) -> int:
    job = _job_dir(job_id)
    try:
        wfd = os.open(job / "work", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as e:
        raise JobError("file_not_found", 404) from e
    try:
        return os.open("results", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=wfd)
    except OSError as e:
        raise JobError("file_not_found", 404) from e
    finally:
        os.close(wfd)


def _list_results(job_id: str) -> list[str]:
    try:
        dfd = _open_results_dir(job_id)
    except JobError:
        return []
    try:
        return sorted(e.name for e in os.scandir(dfd)
                      if e.is_file(follow_symlinks=False) and _FILE_RE.match(e.name)
                      and not e.name.startswith("."))
    finally:
        os.close(dfd)


def _result_sizes(job_id: str) -> dict[str, int]:
    try:
        dfd = _open_results_dir(job_id)
    except JobError:
        return {}
    try:
        return {e.name: e.stat(follow_symlinks=False).st_size for e in os.scandir(dfd)
                if e.is_file(follow_symlinks=False) and _FILE_RE.match(e.name)}
    finally:
        os.close(dfd)


def _read_progress(job_id: str) -> dict | None:
    job = _job_dir(job_id)
    try:
        wfd = os.open(job / "work", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        fd = _open_regular("progress.jsonl", wfd)
    except OSError:
        return None
    finally:
        os.close(wfd)
    with os.fdopen(fd, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 8192))
        lines = f.read().decode("utf-8", "replace").strip().splitlines()
    try:
        last = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    if not isinstance(last, dict):
        return None
    return {"step": str(last.get("step", ""))[:80], "frac": last.get("frac")
            if isinstance(last.get("frac"), (int, float)) else None}


def job_detail(job_id: str) -> dict:
    st = read_status(job_id)
    return {**{k: v for k, v in st.items() if k not in ("pid", "pgid", "start_ticks", "unit")},
            "progress": _read_progress(job_id), "log_tail": _tail(_job_dir(job_id) / "log.txt", 4000),
            "files": _list_results(job_id), "file_sizes": _result_sizes(job_id)}


def open_result(job_id: str, name: str) -> int:
    """결과 파일을 열어 fd 를 돌려준다 (일반 파일만, symlink 거부)."""
    if not _FILE_RE.match(name or "") or name.startswith("."):
        raise JobError("bad_file_name", 400)
    dfd = _open_results_dir(job_id)
    try:
        return _open_regular(name, dfd)
    except OSError as e:
        raise JobError("file_not_found", 404) from e
    finally:
        os.close(dfd)


def delete_job(job_id: str) -> None:
    st = read_status(job_id)
    if st["state"] not in TERMINAL:
        raise JobError("job_running", 409)
    shutil.rmtree(_job_dir(job_id))


_RUNNER: Runner | None = None


def get_runner() -> Runner:
    global _RUNNER
    if _RUNNER is None:
        _RUNNER = Runner()
    return _RUNNER

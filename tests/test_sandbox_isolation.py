"""Harness for sandbox Layer 2b (Landlock) — 샌드박스 코드가 작업 폴더 밖을 읽던 문제.

  1. 금지 목록(Layer 1)을 피하는 경로 조립("/ho"+"me")으로도 .env·홈을 못 읽는다
  2. API 서버의 /proc/<pid>/environ(API 키)을 못 읽는다
  3. TCP 연결은 localhost 를 포함해 전부 막힌다
  3b. unix 소켓(systemd --user D-Bus 로 샌드박스 밖 명령 실행)·UDP·netlink 소켓을 만들 수 없다
  4. 정상 분석(차트 저장, R 패키지, pandoc 위젯)은 그대로 된다
  5. 다른 프로세스에 신호를 못 보낸다(kill(-1)·서버 PID), 그룹을 못 벗어난다(setsid).
     자기 프로세스·자기 그룹에는 보낼 수 있다
  5b. 다른 프로세스의 자원 한도·우선순위·CPU 친화도·스케줄러·I/O 우선순위를 못 바꾼다
     (2026-11-17). 자기 자신에게는 된다. 두 런처의 규칙 표와 필터 판정이 같다. 분석 런처는
     자식 pid 신호는 허용하고 kill(-1)·pidfd_send_signal 만 막는다
  5c. cancel_event 를 세우면 감시 루프가 곧 끝내고 그룹을 죽인다(Insight 의 to_thread 취소 경로).
     scope 탐침은 False 를 영구 캐시하지 않는다
  6. 시간 초과·정상 종료 뒤 손자 프로세스가 남지 않는다
  7. cgroup scope 가 있으면: 프로세스 수·메모리 합계가 묶이고, 작업 폴더 총량을 넘으면 멈춘다
  8. global 에서 격리를 못 걸면 실행하지 않는다
  9. local 에서 scope 가 없으면 RLIMIT_NPROC(uid 태스크 + 64)로 프로세스 수를 묶고 결과에
     isolation_gaps 를 남긴다. root 면 거부. Landlock·seccomp 가 없으면 모든 모드에서 거부하고
     런처를 띄우지 않는다. NPROC 적용 실패는 런처가 126 으로 끝난다

Layer 1 을 거치지 않도록 _run_sandboxed 를 직접 부른다. LLM·네트워크 불필요.
Landlock 이 없는 커널에서는 건너뛴다.

Run:
    ./env/bin/python tests/test_sandbox_isolation.py
"""
import json
import os
import platform
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gateway.code_executor import (  # noqa: E402
    _landlock_abi, _run_sandboxed, _check_code_safety, _check_imports, _LAUNCHER, PYTHON_BIN,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
HAS_R = bool(shutil.which("Rscript") or os.environ.get("COPAL_R_BIN"))


def _split(path: str) -> str:
    """Python expression that rebuilds path without the literal string."""
    return f"'{path[:3]}' + '{path[3:]}'"


def _denied(code: str, language: str = "python") -> tuple[bool, str]:
    # EACCES specifically — a missing file or a refused connection is not proof.
    res = _run_sandboxed(code, language, 60)
    err = (res.get("stderr") or "").strip().splitlines()
    ok = (res["status"] == "error" and "SECRET" not in (res.get("stdout") or "")
          and "PermissionError" in (res.get("stderr") or ""))
    return ok, f"status={res['status']} {err[-1][:70] if err else ''}"


def test_env_file_denied() -> tuple[bool, str]:
    # A file outside the work dir standing in for .env, so the test needs no real secrets.
    with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as d:
        secret = Path(d) / ".env"
        secret.write_text("SECRET=1\n")
        return _denied(f"print(open({_split(str(secret))}).read())")


def test_home_listing_denied() -> tuple[bool, str]:
    return _denied(f"import os; print(os.listdir({_split(str(Path.home()))}))")


def test_parent_environ_denied() -> tuple[bool, str]:
    # The test process plays the API server: its environ holds the secret.
    os.environ["COPAL_TEST_SECRET"] = "SECRET"
    return _denied(f"print(open('/proc/{os.getpid()}/environ').read())")


def test_tcp_denied() -> tuple[bool, str]:
    return _denied("import socket; socket.create_connection(('127.0.0.1', 8000), timeout=3)")


def test_unix_socket_denied() -> tuple[bool, str]:
    # Landlock does not cover unix sockets; without seccomp this reaches the systemd --user bus.
    return _denied("from socket import socket, AF_UNIX\n"
                   "s = socket(AF_UNIX)\n"
                   "import os; s.connect('/run/user/%d/bus' % os.getuid()); print('SECRET')")


def test_udp_denied() -> tuple[bool, str]:
    return _denied("from socket import socket, AF_INET, SOCK_DGRAM\n"
                   "socket(AF_INET, SOCK_DGRAM).sendto(b'x', ('127.0.0.1', 53)); print('SECRET')")


def test_netlink_denied() -> tuple[bool, str]:
    return _denied("from socket import socket, AF_NETLINK, SOCK_RAW\nsocket(AF_NETLINK, SOCK_RAW)")


def test_python_chart_ok() -> tuple[bool, str]:
    res = _run_sandboxed(
        "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "plt.plot([1, 2, 3]); plt.savefig('p.png')", "python", 60)
    return res["status"] == "success" and len(res["outputs"]["png"]) == 1, f"status={res['status']}"


def test_r_chart_ok() -> tuple[bool, str]:
    if not HAS_R:
        return True, "skipped (no R)"
    res = _run_sandboxed(
        "library(ggplot2); ggsave('p.png', ggplot(data.frame(x=1:3, y=1:3), aes(x, y)) + geom_point())",
        "r", 60)
    return res["status"] == "success" and len(res["outputs"]["png"]) == 1, f"status={res['status']}"


def test_r_widget_ok() -> tuple[bool, str]:
    # saveWidget(selfcontained=TRUE) shells out to pandoc with "> /dev/null".
    if not HAS_R:
        return True, "skipped (no R)"
    res = _run_sandboxed(
        "suppressMessages({library(plotly); library(htmlwidgets)})\n"
        "saveWidget(plot_ly(x=1:3, y=1:3, type='scatter', mode='markers'), 'p.html', selfcontained=TRUE)",
        "r", 60)
    return res["status"] == "success" and len(res["outputs"]["html"]) == 1, f"status={res['status']}"


def test_kill_all_denied() -> tuple[bool, str]:
    # 신호 0 은 보내는 시늉만 한다 — 막히지 않더라도 아무것도 죽지 않는다.
    return _denied("import os; os.kill(-1, 0); print('SECRET')")


def test_kill_server_denied() -> tuple[bool, str]:
    # 이 테스트 프로세스가 API 서버 역할이다.
    return _denied(f"import os; os.kill({os.getpid()}, 0); print('SECRET')")


def test_setsid_denied() -> tuple[bool, str]:
    return _denied("import os; os.setsid(); print('SECRET')")


def test_own_signals_ok() -> tuple[bool, str]:
    res = _run_sandboxed("import os, signal\n"
                         "os.kill(os.getpid(), 0); os.killpg(0, 0)\n"
                         "signal.signal(signal.SIGUSR1, lambda *a: print('got'))\n"
                         "os.kill(os.getpid(), signal.SIGUSR1)", "python", 60)
    return res["status"] == "success" and "got" in res["stdout"], f"status={res['status']}"


def test_prlimit_outside_denied() -> tuple[bool, str]:
    # 이 테스트 프로세스가 API 서버 역할이다. 한도를 읽기만 하는 호출도 대상 pid 로 막혀야 한다.
    return _denied(f"import resource; print(resource.prlimit({os.getpid()}, resource.RLIMIT_NOFILE)); print('SECRET')")


def test_setpriority_outside_denied() -> tuple[bool, str]:
    return _denied(f"import os; os.setpriority(os.PRIO_PROCESS, {os.getpid()}, 0); print('SECRET')")


def test_affinity_outside_denied() -> tuple[bool, str]:
    return _denied(f"import os; os.sched_setaffinity({os.getpid()}, os.sched_getaffinity(0)); print('SECRET')")


def test_scheduler_outside_denied() -> tuple[bool, str]:
    return _denied(f"import os; os.sched_setscheduler({os.getpid()}, os.SCHED_OTHER, os.sched_param(0)); print('SECRET')")


def test_priority_user_wide_denied() -> tuple[bool, str]:
    # which=PRIO_USER 는 한 사용자의 모든 프로세스가 대상이라 who 와 무관하게 막는다. 대상은
    # 존재하지 않는 uid: 필터가 없으면 ProcessLookupError(거짓 통과 불가), 있으면 PermissionError.
    return _denied("import os; os.setpriority(os.PRIO_USER, 2**31 - 7, 0); print('SECRET')")


def test_sched_param_outside_denied() -> tuple[bool, str]:
    return _denied(f"import os; os.sched_setparam({os.getpid()}, os.sched_param(0)); print('SECRET')")


def _raw_syscall_denied(name: str, *args: int) -> tuple[bool, str]:
    # Python 래퍼가 없는 호출은 번호로 직접 부른다. 필터가 있으면 EPERM → PermissionError.
    # 필터가 없으면 성공(0)이나 다른 errno 라 PermissionError 가 나오지 않는다(거짓 통과 불가).
    import gateway._sandbox_launch as g
    nr = g._PID_RULES[platform.machine()][name][0]
    return _denied("import ctypes, errno\n"
                   "libc = ctypes.CDLL(None, use_errno=True)\n"
                   f"r = libc.syscall({nr}, {', '.join(str(a) for a in args)})\n"
                   "e = ctypes.get_errno()\n"
                   "if r != 0 and e == errno.EPERM: raise PermissionError(e, 'EPERM')\n"
                   "print('SECRET', r, e)\n")


def test_sched_attr_outside_denied() -> tuple[bool, str]:
    # sched_setattr(pid, attr=NULL, flags): 필터 없이는 EINVAL/EFAULT.
    return _raw_syscall_denied("sched_setattr", os.getpid(), 0, 0)


def test_ioprio_outside_denied() -> tuple[bool, str]:
    # ioprio_set(IOPRIO_WHO_PROCESS=1, pid, ioprio=0): 같은 사용자라 필터 없이는 성공한다.
    return _raw_syscall_denied("ioprio_set", 1, os.getpid(), 0)


def test_self_resource_calls_ok() -> tuple[bool, str]:
    # seccomp 만 본다(_run_sandboxed 는 Layer 1 을 거치지 않는다; execute_code 경로에서는 prlimit·
    # sched_set 패턴에 걸린다). 자기 자신 대상 호출은 0 과 자기 pid 둘 다 통과한다.
    res = _run_sandboxed("import os, resource\n"
                         "resource.prlimit(0, resource.RLIMIT_NOFILE)\n"
                         "resource.prlimit(os.getpid(), resource.RLIMIT_NOFILE)\n"
                         "os.setpriority(os.PRIO_PROCESS, 0, os.getpriority(os.PRIO_PROCESS, 0))\n"
                         "os.sched_setaffinity(0, os.sched_getaffinity(0))\n"
                         "os.sched_setscheduler(os.getpid(), os.SCHED_OTHER, os.sched_param(0))\n"
                         "os.sched_setparam(0, os.sched_param(0))\n"
                         "print('got')", "python", 60)
    return res["status"] == "success" and "got" in res["stdout"], f"status={res['status']} {res['stderr'][-80:]}"


def test_launchers_share_rules() -> tuple[bool, str]:
    # 두 런처(샌드박스·분석)는 -I 스크립트라 import 로 공유할 수 없어 표를 복제한다. 같아야 한다.
    import gateway._sandbox_launch as g
    import analysis._launch as a
    same = g._DENY_SHARED == a._DENY_SHARED and g._PID_RULES == a._PID_RULES
    machine = platform.machine()
    known = machine in g._PID_RULES and machine in g._DENY_SHARED
    return same and known, f"same={same} arch={machine} known={known}"


def _bpf_verdict(arr, nr: int, args: list[int], audit_arch: int) -> str:
    # seccomp BPF 해석기(필터가 쓰는 명령만): LD_ABS·JEQ·JGE·JA·RET.
    import struct
    args = [(x & 0xFFFFFFFFFFFFFFFF) for x in (args + [0] * 6)[:6]]
    data = struct.pack("<IIQ6Q", nr & 0xFFFFFFFF, audit_arch, 0, *args)
    pc, acc = 0, 0
    while True:
        f = arr[pc]
        if f.code == 0x20:
            acc = struct.unpack_from("<I", data, f.k)[0]; pc += 1
        elif f.code == 0x15:
            pc += 1 + (f.jt if acc == f.k else f.jf)
        elif f.code == 0x35:
            pc += 1 + (f.jt if acc >= f.k else f.jf)
        elif f.code == 0x05:
            pc += 1 + f.k
        elif f.code == 0x06:
            return "ALLOW" if f.k == 0x7FFF0000 else "EPERM"
        else:
            raise AssertionError(f"unexpected bpf op {f.code:#x}")


def test_launchers_same_verdicts() -> tuple[bool, str]:
    # 표만이 아니라 조립 코드도 복제돼 있다. 공유 규칙의 판정이 두 필터에서 같은지 본다.
    import gateway._sandbox_launch as g
    import analysis._launch as a
    machine, pid = platform.machine(), 4242
    audit = g._ARCH[machine][0]
    filters = {m.__name__: m.build_filter(pid)[0] for m in (g, a)}
    cases: list[tuple[str, int, list[int], str]] = []
    for name, nr in g._DENY_SHARED[machine].items():
        cases.append((name, nr, [0], "EPERM"))
    for name, (nr, conds) in g._PID_RULES[machine].items():
        for me in (0, pid):
            ok_args = [0] * 6
            for arg, allowed in conds:
                ok_args[arg] = me if allowed == "self" else min(allowed)
            cases.append((f"{name} self={me}", nr, ok_args, "ALLOW"))
            for arg, allowed in conds:
                bad = list(ok_args)
                bad[arg] = 1 if allowed == "self" else 7  # 다른 pid / 허용되지 않는 which
                cases.append((f"{name} bad arg{arg}", nr, bad, "EPERM"))
    bad = []
    for label, nr, args, want in cases:
        got = {k: _bpf_verdict(arr, nr, args, audit) for k, arr in filters.items()}
        if any(v != want for v in got.values()):
            bad.append((label, got))
    return not bad, f"cases={len(cases)} mismatches={bad[:3]}"


def test_analysis_launcher_signals() -> tuple[bool, str]:
    # 분석 런처 필터를 실제로 건 뒤: 자식 pid 신호는 되고, kill(-1) 과 pidfd_send_signal 은 EPERM.
    import analysis._launch as a
    nr_pidfd = a._ARCH[platform.machine()][1]["pidfd_send_signal"]
    code = f"""
import ctypes, errno, json, os, signal, sys, time
sys.path.insert(0, {str(PROJECT_ROOT)!r})
import analysis._launch as a
child = os.fork()
if child == 0:
    time.sleep(30); os._exit(0)
a.libc.prctl(a._PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
a.apply_seccomp()
out = {{}}
try:
    os.kill(child, 0); out['child'] = 'ok'
except OSError as e:
    out['child'] = e.strerror
try:
    os.kill(-1, 0); out['all'] = 'ALLOWED'
except PermissionError:
    out['all'] = 'EPERM'
fd = a.libc.syscall(434, child, 0)  # pidfd_open: x86_64·aarch64 모두 434
assert fd >= 0, 'pidfd_open'
r = a.libc.syscall({nr_pidfd}, fd, 0, None, 0)
out['pidfd'] = 'EPERM' if r != 0 and ctypes.get_errno() == errno.EPERM else f'r={{r}}'
os.kill(child, signal.SIGKILL); os.waitpid(child, 0)
print(json.dumps(out))
"""
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    try:
        out = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, f"rc={res.returncode} {res.stderr.strip()[-120:]}"
    ok = out == {"child": "ok", "all": "EPERM", "pidfd": "EPERM"}
    return ok, str(out)


def test_layer1_catches_resource_calls() -> tuple[bool, str]:
    # 정적 검사(Layer 1): 한 줄에 여러 모듈을 import 해도 전부 보고, 자원·스케줄링 호출 이름을 막는다.
    blocked = _check_code_safety("import os, resource\nresource.prlimit(1, 7)\n", "python") is not None
    # 모듈 import 자체는 막지 않는다 — "resource" 라는 낱말이 든 정상 코드가 흔하다.
    benign = _check_code_safety("import pandas as pd\nresources = pd.read_csv('resource.csv')\nprint(resources)\n", "python") is None
    one_line = _check_imports("import numpy, notapkgzz_abc\n", "python") or ""
    # 한 줄의 모든 모듈을 보게 되면서 표준 라이브러리 전체가 허용 목록에 있어야 한다(platform 등).
    stdlib_ok = _check_imports("import os, sys, platform, fractions\nimport resource\n", "python") is None
    tab_as_ok = _check_imports("import numpy\tas np, pandas  as  pd\n", "python") is None
    return (blocked and benign and "notapkgzz_abc" in one_line and stdlib_ok and tab_as_ok,
            f"blocked={blocked} benign_ok={benign} multi_import={'notapkgzz_abc' in one_line} "
            f"stdlib_ok={stdlib_ok} tab_as_ok={tab_as_ok}")


def _gone(pid: int) -> bool:
    for _ in range(40):
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().split(") ")[1].startswith("Z"):
                    return True  # 죽었고 회수만 남았다
        except (FileNotFoundError, ProcessLookupError):
            return True  # 열고 읽는 사이에 사라져도 "없어짐" 이다
        time.sleep(0.05)
    return False


def test_cancel_event_stops_run() -> tuple[bool, str]:
    # 30초 자는 코드를 0.5초 뒤 취소: 2초 안에 "cancelled" 로 돌아오고 샌드박스 프로세스는 없다.
    ev = threading.Event()
    box: dict = {}
    t = threading.Thread(target=lambda: box.update(_run_sandboxed(
        "import os, sys, time\nprint(os.getpid(), flush=True)\ntime.sleep(30)\n",
        "python", 60, cancel_event=ev)))
    t.start()
    time.sleep(0.5)
    ev.set()
    t.join(timeout=5)
    if t.is_alive():
        return False, "run did not return within 5s after cancel"
    res = box
    try:
        pid = int((res.get("stdout") or "").split()[0])
    except (IndexError, ValueError):
        return False, f"status={res.get('status')} stdout={res.get('stdout')!r}"
    return (res["status"] == "cancelled" and res["execution_time"] < 5 and _gone(pid),
            f"status={res['status']} t={res['execution_time']:.2f}s child {pid} gone={_gone(pid)}")


def test_scope_probe_retries_false() -> tuple[bool, str]:
    # False 는 재시도 간격 뒤 다시 탐침, True 는 유지. 실제 탐침은 띄우지 않는다.
    import analysis.runner as r
    saved = (r._SCOPE_OK, r._SCOPE_CHECKED_AT)
    calls: list[bool] = []
    def fake_probe():
        calls.append(True)
        return len(calls) >= 2  # 첫 탐침 실패, 둘째부터 성공
    try:
        r._SCOPE_OK, r._SCOPE_CHECKED_AT = None, 0.0
        now = [1000.0]
        with mock.patch.object(r, "_probe_scope", fake_probe), \
             mock.patch.object(r.time, "monotonic", lambda: now[0]):
            first = r.systemd_scope_ok()           # 탐침 1 → False
            again = r.systemd_scope_ok()           # 간격 안 → 캐시된 False, 탐침 없음
            now[0] += r._SCOPE_RETRY_SEC + 1
            retried = r.systemd_scope_ok()         # 탐침 2 → True
            now[0] += r._SCOPE_RETRY_SEC + 1
            kept = r.systemd_scope_ok()            # True 는 재탐침 없음
        ok = (first, again, retried, kept) == (False, False, True, True) and len(calls) == 2
        return ok, f"results={(first, again, retried, kept)} probes={len(calls)}"
    finally:
        r._SCOPE_OK, r._SCOPE_CHECKED_AT = saved


def test_leftover_children_killed() -> tuple[bool, str]:
    # 부모는 바로 끝나고 자식은 오래 잔다. 실행이 끝나면 자식도 없어야 한다.
    res = _run_sandboxed("import os, time\n"
                         "pid = os.fork()\n"
                         "if pid == 0:\n    time.sleep(300)\n"
                         "print(pid)", "python", 60)
    try:
        child = int(res["stdout"].strip())
    except ValueError:
        return False, f"status={res['status']} stdout={res['stdout'][:40]!r}"
    return _gone(child), f"status={res['status']} child {child} gone={_gone(child)}"


def test_timeout_kills_group() -> tuple[bool, str]:
    res = _run_sandboxed("import os, sys, time\n"
                         "pid = os.fork()\n"
                         "print(pid if pid else '', flush=True)\n"
                         "time.sleep(300)", "python", 3)
    try:
        child = int(res["stdout"].split()[0])
    except (ValueError, IndexError):
        return False, f"status={res['status']} stdout={res['stdout'][:40]!r}"
    return res["status"] == "timeout" and _gone(child), f"status={res['status']} child gone={_gone(child)}"


def _scope() -> bool:
    from analysis.runner import systemd_scope_ok
    return systemd_scope_ok()


def test_tasks_capped() -> tuple[bool, str]:
    if not _scope():
        return True, "skipped (no systemd user scope)"
    res = _run_sandboxed("import os, time\n"
                         "n = 0\n"
                         "for _ in range(500):\n"
                         "    try:\n"
                         "        if os.fork() == 0:\n            time.sleep(300)\n"
                         "        n += 1\n"
                         "    except OSError:\n        break\n"
                         "print(n)", "python", 60)
    n = int(res["stdout"].strip() or -1) if res["stdout"].strip().isdigit() else -1
    return 0 < n < 64, f"status={res['status']} forked={n} (cap 64)"


def test_memory_total_capped() -> tuple[bool, str]:
    # 프로세스마다 1.5GB(각자 RLIMIT_AS 2GB 안) x 3 = 4.5GB > scope 합계 4GB.
    if not _scope():
        return True, "skipped (no systemd user scope)"
    res = _run_sandboxed("import os, time\n"
                         "for _ in range(2):\n"
                         "    if os.fork() == 0:\n        break\n"
                         "b = b'x' * (1500 * 1024 * 1024)\n"
                         "time.sleep(5)\n"
                         "print('survived')", "python", 30)
    return res["status"] != "success", f"status={res['status']} rc={res.get('returncode')}"


def test_work_dir_capped() -> tuple[bool, str]:
    # 파일 하나는 10MB 상한 안(9MB)이지만 30개면 270MB > 200MB.
    res = _run_sandboxed("import time\n"
                         "for i in range(30):\n"
                         "    open(f'f{i}.bin', 'wb').write(b'x' * 9 * 1024 * 1024)\n"
                         "time.sleep(5)", "python", 60)
    return (res["status"] == "error" and "200" in (res.get("message") or ""),
            f"status={res['status']} {res.get('message', '')[:50]}")


def test_global_refuses_without_isolation() -> tuple[bool, str]:
    with mock.patch("gateway.code_executor.is_global_mode", return_value=True), \
         mock.patch("analysis.runner.systemd_scope_ok", return_value=False):
        res = _run_sandboxed("print('SECRET')", "python", 30)
    return (res["status"] == "blocked" and "SECRET" not in (res.get("stdout") or ""),
            f"status={res['status']}")


def _no_scope():
    return mock.patch("analysis.runner.systemd_scope_ok", return_value=False)


def test_nproc_fallback_caps_forks() -> tuple[bool, str]:
    # scope 없이 local: NPROC 이 uid 태스크 수 + 64 라 fork 가 64 근처에서 EAGAIN. 자식은 전부 정리된다.
    with _no_scope(), mock.patch("gateway.code_executor.is_global_mode", return_value=False):
        res = _run_sandboxed("import os, resource, time\n"
                             "soft, hard = resource.getrlimit(resource.RLIMIT_NPROC)\n"
                             "kids = []\n"
                             "for _ in range(500):\n"
                             "    try:\n"
                             "        pid = os.fork()\n"
                             "        if pid == 0:\n            time.sleep(300)\n"
                             "        kids.append(pid)\n"
                             "    except OSError:\n        break\n"
                             "print(soft, hard, len(kids), *kids)", "python", 60)
    parts = (res.get("stdout") or "").split()
    if len(parts) < 3:
        return False, f"status={res['status']} stderr={res.get('stderr', '')[-120:]}"
    soft, hard, n = int(parts[0]), int(parts[1]), int(parts[2])
    kids = [int(x) for x in parts[3:]]
    finite = soft != resource.RLIM_INFINITY and soft == hard
    gone = all(_gone(k) for k in kids)
    # 한도는 "런처가 센 uid 태스크 + 64" 라 그 사이 다른 프로세스가 늘면 조금 적게 fork 된다 → 64±8.
    ok = res["isolation_gaps"] == ["systemd-run --user --scope"] and finite and 64 - 8 <= n <= 64 + 8 and gone
    return ok, f"status={res['status']} nproc={soft} forked={n} (cap 64±8) gone={gone} gaps={res['isolation_gaps']}"


def test_hard_gap_refused() -> tuple[bool, str]:
    # Landlock 또는 seccomp 표가 없으면 모든 모드에서 blocked, 런처는 뜨지 않는다.
    out = []
    for label, patch in (("landlock", mock.patch("gateway.code_executor._landlock_abi", return_value=0)),
                         ("seccomp", mock.patch("platform.machine", return_value="riscv64"))):
        for glob_ in (False, True):
            # scope 탐침도 Popen 을 쓰므로 함께 막는다(캐시 상태에 따라 결과가 달라지지 않게).
            with patch, _no_scope(), mock.patch("gateway.code_executor.is_global_mode", return_value=glob_), \
                 mock.patch("gateway.code_executor.subprocess.Popen") as popen:
                res = _run_sandboxed("print('SECRET')", "python", 30)
            out.append((label, glob_, res["status"], popen.called, bool(res["isolation_gaps"])))
    ok = all(st == "blocked" and not called and gaps for _, _, st, called, gaps in out)
    return ok, " ".join(f"{l}/{'g' if g else 'l'}={st}{'!' if c else ''}" for l, g, st, c, _ in out)


def test_root_without_scope_refused() -> tuple[bool, str]:
    # NPROC 은 root 에 걸리지 않으므로 scope 없는 root 실행은 거부한다.
    with _no_scope(), mock.patch("gateway.code_executor.is_global_mode", return_value=False), \
         mock.patch("gateway.code_executor.os.getuid", return_value=0), \
         mock.patch("gateway.code_executor.subprocess.Popen") as popen:
        res = _run_sandboxed("print('SECRET')", "python", 30)
    ok = res["status"] == "blocked" and not popen.called and "root" in res["message"]
    return ok, f"status={res['status']} launched={popen.called}"


def test_nproc_failure_is_fatal() -> tuple[bool, str]:
    # NPROC 이 유일한 상한이면 적용 실패는 치명: 런처가 126 으로 끝나고 명령은 돌지 않는다.
    with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as d:
        spec = {"rlimits": {}, "nproc_headroom": -10**9,
                "landlock": {"read_dirs": [], "rw_files": [], "write_dir": d, "require": False},
                "require_seccomp": False, "cwd": d,
                "cmd": [sys.executable, "-c", "print('SECRET')"], "env": {}}
        out = subprocess.run([PYTHON_BIN, "-I", _LAUNCHER, json.dumps(spec)],
                             capture_output=True, text=True, timeout=30)
    ok = out.returncode == 126 and "RLIMIT_NPROC" in out.stderr and "SECRET" not in out.stdout
    return ok, f"rc={out.returncode} {out.stderr.strip()[-80:]}"


def test_python_analysis_ok() -> tuple[bool, str]:
    # COPAL Insight 가 만드는 모양의 코드: 표를 읽고 요약을 찍고 PNG 하나를 저장한다.
    table = b"gene,log2FC,padj\n" + b"".join(
        f"G{i},{(i % 7) - 3}.5,{0.001 * (i % 50)}\n".encode() for i in range(300))
    code = ("import pandas as pd, numpy as np, matplotlib\n"
            "matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
            "df = pd.read_csv('table.csv')\n"
            "sig = df[(df.padj < 0.05) & (df.log2FC.abs() > 1)]\n"
            "print('n', len(df), 'sig', len(sig), 'up', int((sig.log2FC > 0).sum()))\n"
            "fig, ax = plt.subplots(figsize=(5, 4))\n"
            "ax.scatter(df.log2FC, -np.log10(df.padj + 1e-300), s=4)\n"
            "fig.savefig('volcano.png', dpi=150)")
    res = _run_sandboxed(code, "python", 60, input_files={"table.csv": table})
    return (res["status"] == "success" and len(res["outputs"]["png"]) == 1 and "sig" in res["stdout"],
            f"status={res['status']} {res['stdout'].strip()[:40]} {res['stderr'][-80:]}")


def test_r_analysis_ok() -> tuple[bool, str]:
    if not HAS_R:
        return True, "skipped (no R)"
    table = b"gene,log2FC,padj\n" + b"".join(
        f"G{i},{(i % 7) - 3}.5,{0.001 * (i % 50)}\n".encode() for i in range(300))
    code = ("suppressMessages({library(ggplot2); library(dplyr)})\n"
            "df <- read.csv('table.csv')\n"
            "sig <- df %>% filter(padj < 0.05, abs(log2FC) > 1)\n"
            "cat('n', nrow(df), 'sig', nrow(sig), '\\n')\n"
            "p <- ggplot(df, aes(log2FC, -log10(padj + 1e-300))) + geom_point(size = 0.5)\n"
            "ggsave('volcano.png', p, width = 5, height = 4, dpi = 150)")
    res = _run_sandboxed(code, "r", 120, input_files={"table.csv": table})
    return (res["status"] == "success" and len(res["outputs"]["png"]) == 1 and "sig" in res["stdout"],
            f"status={res['status']} {res['stdout'].strip()[:40]} {res['stderr'][-80:]}")


def main() -> int:
    if not _landlock_abi():
        print("Landlock unavailable on this kernel — skipped")
        return 0
    tests = [
        test_env_file_denied, test_home_listing_denied, test_parent_environ_denied,
        test_tcp_denied, test_unix_socket_denied, test_udp_denied, test_netlink_denied,
        test_python_chart_ok, test_r_chart_ok, test_r_widget_ok,
        test_kill_all_denied, test_kill_server_denied, test_setsid_denied, test_own_signals_ok,
        test_prlimit_outside_denied, test_setpriority_outside_denied, test_affinity_outside_denied,
        test_scheduler_outside_denied, test_sched_param_outside_denied, test_priority_user_wide_denied,
        test_sched_attr_outside_denied, test_ioprio_outside_denied, test_self_resource_calls_ok,
        test_launchers_share_rules, test_launchers_same_verdicts, test_analysis_launcher_signals,
        test_layer1_catches_resource_calls,
        test_cancel_event_stops_run, test_scope_probe_retries_false,
        test_leftover_children_killed, test_timeout_kills_group,
        test_tasks_capped, test_memory_total_capped, test_work_dir_capped,
        test_global_refuses_without_isolation,
        test_nproc_fallback_caps_forks, test_hard_gap_refused, test_root_without_scope_refused,
        test_nproc_failure_is_fatal,
        test_python_analysis_ok, test_r_analysis_ok,
    ]
    passed = 0
    print("=" * 70)
    print(f"Sandbox isolation (Landlock ABI {_landlock_abi()})")
    print("=" * 70)
    for fn in tests:
        ok, msg = fn()
        passed += ok
        print(f"  {'✓' if ok else '✗'} {fn.__name__}: {msg}")
    print("=" * 70)
    print(f"OVERALL: {passed}/{len(tests)}")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())

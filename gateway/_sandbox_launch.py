"""샌드박스 시작기: 격리를 건 뒤 R/Python 인터프리터로 바뀐다(execve).

    python -I gateway/_sandbox_launch.py '<spec json>'

gateway/code_executor.py 가 부른다. systemd-run --scope 안에서 돌면 scope(cgroup)의
TasksMax·MemoryMax·CPUQuota 가 이 프로세스와 모든 자손에 걸린다. 이 파일은 그 안에서
  1. 자원 한도(RLIMIT_AS·FSIZE·CPU; cgroup scope 가 없을 때는 RLIMIT_NPROC 도)를 걸고
  2. Landlock 규칙(시스템 폴더·인터프리터 읽기, 작업 폴더만 쓰기, TCP 차단)을 자신에게 걸고
  3. seccomp 로 아래 시스템 호출을 막은 뒤
  4. 지정한 환경변수만 가지고 명령을 실행한다.
셋 다 exec 뒤에도 유지되고 자식 프로세스에도 물려진다.

seccomp 가 막는 것:
  - socket·io_uring: Landlock 은 unix 소켓 connect 를 막지 않는다. systemd --user D-Bus 에
    붙으면 격리 밖에서 명령을 실행할 수 있고 UDP 로 데이터를 내보낼 수도 있다.
  - 다른 프로세스에 신호 보내기(kill·tgkill 은 자기 프로세스 그룹 안만 허용, tkill·
    rt_sigqueueinfo·rt_tgsigqueueinfo·pidfd_send_signal 은 전부): API·UI·nginx·redis 가 같은
    사용자로 돌기 때문에 kill(-1, SIGKILL) 한 줄이면 서비스가 모두 죽는다.
  - 다른 프로세스 들여다보기·고치기(ptrace·process_vm_readv/writev·pidfd_getfd·perf_event_open).
  - 프로세스 그룹 벗어나기(setsid·setpgid): 시간 초과 때 부모가 그룹째 죽이는데, 빠져나가면
    살아남는다.
  - 다른 프로세스의 자원 한도·우선순위·스케줄링 바꾸기(prlimit64·setpriority·sched_set*·
    ioprio_set): 대상 pid 가 0 이나 자기 자신일 때만 허용한다. 같은 사용자의 서비스 프로세스에
    한도를 걸어 멈추게 하는 길이었다(2026-11-17 리뷰). 다른 프로세스의 메모리 페이지를 옮기거나
    비교하는 호출(process_madvise·migrate_pages·move_pages·kcmp)은 쓰임이 없어 전부 막는다.
  - 다른 ABI(32-bit·x32)는 같은 호출을 다른 번호로 부르는 길이라 통째로 막는다.

제약: "자기" 는 필터를 건 이 프로세스의 pid 와 0 뿐이다. 스레드가 자기 tid 로, 자손이 자기
getpid() 로 친화도·우선순위를 바꾸는 호출은 EPERM 이다(0 을 넘기면 된다). 그래서
OMP_PROC_BIND 같은 스레드 고정은 쓸 수 없다 — 샌드박스 env 는 BLAS·OpenMP 를 1스레드로 둔다.

번호는 커널 헤더에서 읽었다: x86_64 는 asm/unistd_64.h, aarch64 는 asm-generic/unistd.h.
analysis/_launch.py 가 _PID_RULES·_DENY_SHARED 표와 build_filter 의 조립 코드를 같은 내용으로
복제한다(-I 스크립트라 import 로 공유할 수 없다). tests/test_sandbox_isolation.py 가 표와
필터 판정을 대조한다.

/proc 은 규칙에 넣지 않는다 — /proc/<pid>/environ 에 다른 프로세스의 API 키가 있다.
이 파일은 프로젝트 모듈을 import 하지 않는다(-I 로 실행, 표준 라이브러리만 사용).
"""
import ctypes
import json
import os
import platform
import resource
import sys

LAUNCH_FAIL = 126  # 격리를 못 걸었을 때 — 이 경우 명령을 실행하지 않는다

_CREATE, _ADD, _RESTRICT = 444, 445, 446
_PATH_BENEATH = 1
_READ = 1 | 4 | 8            # EXECUTE | READ_FILE | READ_DIR
_NET_TCP = 1 | 2             # BIND_TCP | CONNECT_TCP
_PR_SET_NO_NEW_PRIVS = 38
_PR_SET_SECCOMP, _SECCOMP_MODE_FILTER = 22, 2

# 두 런처가 공유하는 부분 — analysis/_launch.py 에 같은 표가 있다.
# 조건 없이 막는 호출: 다른 프로세스 들여다보기·고치기, 메모리 페이지 이동·비교.
_DENY_SHARED = {
    "x86_64": {
        "ptrace": 101, "process_vm_readv": 310, "process_vm_writev": 311, "pidfd_getfd": 438,
        "perf_event_open": 298, "process_madvise": 440, "kcmp": 312,
        "migrate_pages": 256, "move_pages": 279,
    },
    "aarch64": {
        "ptrace": 117, "process_vm_readv": 270, "process_vm_writev": 271, "pidfd_getfd": 438,
        "perf_event_open": 241, "process_madvise": 440, "kcmp": 272,
        "migrate_pages": 238, "move_pages": 239,
    },
}
# 대상 pid 를 받는 자원·스케줄링 호출: 이름 → (번호, [(인자 위치, 허용값 집합), ...]).
# 모든 조건이 맞아야 허용. "self" 는 {0, 자기 pid} 로 바뀐다. setpriority/ioprio_set 은
# which 가 "프로세스 하나" 일 때만(PRIO_PROCESS=0, IOPRIO_WHO_PROCESS=1) — PRIO_USER 는
# 같은 사용자의 모든 프로세스가 대상이다.
_PID_RULES = {
    "x86_64": {
        "prlimit64": (302, [(0, "self")]),
        "setpriority": (141, [(0, {0}), (1, "self")]),
        "sched_setaffinity": (203, [(0, "self")]),
        "sched_setscheduler": (144, [(0, "self")]),
        "sched_setparam": (142, [(0, "self")]),
        "sched_setattr": (314, [(0, "self")]),
        "ioprio_set": (251, [(0, {1}), (1, "self")]),
    },
    "aarch64": {
        "prlimit64": (261, [(0, "self")]),
        "setpriority": (140, [(0, {0}), (1, "self")]),
        "sched_setaffinity": (122, [(0, "self")]),
        "sched_setscheduler": (119, [(0, "self")]),
        "sched_setparam": (118, [(0, "self")]),
        "sched_setattr": (274, [(0, "self")]),
        "ioprio_set": (30, [(0, {1}), (1, "self")]),
    },
}

# audit arch, 이 런처만 막는 호출(소켓·신호·세션), kill, tgkill
_ARCH = {
    "x86_64": (0xC000003E, {
        "socket": 41, "io_uring_setup": 425,
        "tkill": 200, "rt_sigqueueinfo": 129, "rt_tgsigqueueinfo": 297, "pidfd_send_signal": 424,
        "setsid": 112, "setpgid": 109,
    }, 62, 234),
    "aarch64": (0xC00000B7, {
        "socket": 198, "io_uring_setup": 425,
        "tkill": 130, "rt_sigqueueinfo": 138, "rt_tgsigqueueinfo": 240, "pidfd_send_signal": 424,
        "setsid": 157, "setpgid": 154,
    }, 129, 131),
}

libc = ctypes.CDLL(None, use_errno=True)


class _RulesetAttr(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64), ("handled_access_net", ctypes.c_uint64)]


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


class _SockFilter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8),
                ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(_SockFilter))]


def _fail(msg: str) -> None:
    sys.stderr.write(f"[sandbox] {msg}\n")
    sys.exit(LAUNCH_FAIL)


def landlock_abi() -> int:
    return max(libc.syscall(_CREATE, None, 0, 1), 0)


def apply_rlimits(lim: dict) -> None:
    for name, value in lim.items():
        try:
            resource.setrlimit(getattr(resource, name), (value, value))
        except (ValueError, OSError) as e:
            # 어떤 환경은 RLIMIT_AS 를 거부한다. 나머지 격리는 계속 건다.
            sys.stderr.write(f"[sandbox] {name} not applied: {e}\n")


def count_uid_tasks(uid: int) -> int:
    """이 uid 의 태스크(프로세스 + 스레드) 수. RLIMIT_NPROC 은 프로세스 트리가 아니라 uid 전체에
    걸리므로 한도는 이 값 위에 얹어야 한다. /proc/<pid> 의 소유자로 세면 non-dumpable 프로세스가
    root 소유로 보여 적게 센다 — status 의 real uid 를 읽는다."""
    n = 0
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        ruid, threads = None, 1
        try:
            with open(f"/proc/{name}/status") as f:
                for line in f:
                    if line.startswith("Uid:"):
                        ruid = int(line.split()[1])
                    elif line.startswith("Threads:"):
                        threads = int(line.split()[1])
        except (OSError, ValueError):
            continue  # 읽는 사이에 사라진 프로세스 — 정상이라 알리지 않는다(런처는 stderr 만 있다)
        if ruid == uid:
            n += threads
    return n


def apply_nproc(headroom: int) -> None:
    """cgroup scope 가 없을 때의 프로세스 수 상한: uid 전체 태스크 수 + headroom.
    유일한 상한이므로 실패는 치명이다(apply_rlimits 와 달리). root 에는 NPROC 이 걸리지 않는다."""
    if os.getuid() == 0:
        _fail("RLIMIT_NPROC does not apply to root — refusing to run without a cgroup scope")
    limit = count_uid_tasks(os.getuid()) + headroom
    try:
        resource.setrlimit(resource.RLIMIT_NPROC, (limit, limit))
    except (ValueError, OSError) as e:
        _fail(f"RLIMIT_NPROC {limit} not applied: {e}")


def apply_landlock(spec: dict) -> None:
    abi = landlock_abi()
    if not abi:
        if spec.get("require"):
            _fail("Landlock unavailable")
        sys.stderr.write("[sandbox] Landlock unavailable — running without filesystem isolation\n")
        return
    fs_all = (1 << (12 + min(abi, 3))) - 1  # REFER 는 v2, TRUNCATE 는 v3 부터
    attr = _RulesetAttr(fs_all, _NET_TCP if abi >= 4 else 0)
    size = ctypes.sizeof(attr) if abi >= 4 else ctypes.sizeof(ctypes.c_uint64)
    rs = libc.syscall(_CREATE, ctypes.byref(attr), size, 0)
    if rs < 0:
        _fail(f"landlock_create_ruleset: {os.strerror(ctypes.get_errno())}")
    # 파일 규칙에는 파일 권한만 된다: READ_FILE | WRITE_FILE | TRUNCATE (셸 ">" 는 O_TRUNC).
    dev_rw = fs_all & (2 | 4 | (1 << 14))
    rules = ([(p, _READ) for p in spec["read_dirs"]]
             + [(p, dev_rw) for p in spec["rw_files"]]
             + [(spec["write_dir"], fs_all)])
    for path, access in rules:
        try:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except OSError as e:
            _fail(f"cannot open {path}: {e}")
        try:
            rule = _PathBeneath(access, fd)
            if libc.syscall(_ADD, rs, _PATH_BENEATH, ctypes.byref(rule), 0) != 0:
                _fail(f"landlock_add_rule {path}: {os.strerror(ctypes.get_errno())}")
        finally:
            os.close(fd)
    if libc.syscall(_RESTRICT, rs, 0) != 0:
        _fail(f"landlock_restrict_self: {os.strerror(ctypes.get_errno())}")
    os.close(rs)


def build_filter(pid: int):
    """seccomp BPF. pid 는 이 프로세스(= 새 세션·프로세스 그룹의 대표)."""
    machine = platform.machine()
    arch = _ARCH.get(machine)
    if not arch:
        return None
    audit_arch, denied, nr_kill, nr_tgkill = arch
    denied = {**denied, **_DENY_SHARED[machine]}
    pid_rules = _PID_RULES[machine]
    LD_ABS, JEQ, JGE, RET = 0x20, 0x15, 0x35, 0x06
    ALLOW, EPERM = 0x7FFF0000, 0x00050000 | 1
    # seccomp_data: nr@0, arch@4, ip@8, args[i]@16+8i. pid_t 는 인자의 하위 32비트(리틀 엔디언).
    ARG0 = 16
    own, group = pid & 0xFFFFFFFF, (-pid) & 0xFFFFFFFF
    self_ok = {0, own}

    # 항목: ("L", 이름) = 레이블, ("JA", 이름) = 무조건 점프, (op, 참일 때, 거짓일 때, k).
    # 점프 대상은 레이블 이름(None = 바로 다음 문장). 마지막에 상대 거리로 바꾼다.
    prog: list = [
        (LD_ABS, None, None, 4), (JEQ, None, "deny", audit_arch),
        (LD_ABS, None, None, 0), (JGE, "deny", None, 0x40000000),
        *[(JEQ, "deny", None, nr) for nr in denied.values()],
        (JEQ, "kill", None, nr_kill),
        (JEQ, "tgkill", None, nr_tgkill),
        *[(JEQ, name, None, nr) for name, (nr, _) in pid_rules.items()],
        ("JA", "allow"),
        # kill(pid, sig): 0(자기 그룹)·자기 자신·-자기(자기 그룹)만. 자식 pid 를 직접 지정하는
        # kill 은 막힌다(BPF 는 "내 자식인지" 를 모른다) — killpg(0) 으로 그룹째 보낼 수 있다.
        ("L", "kill"), (LD_ABS, None, None, ARG0),
        (JEQ, "allow", None, 0), (JEQ, "allow", None, own), (JEQ, "allow", None, group),
        ("JA", "deny"),
        # tgkill(tgid, tid, sig): 이 프로세스의 스레드끼리만
        ("L", "tgkill"), (LD_ABS, None, None, ARG0), (JEQ, "allow", "deny", own),
    ]
    # 대상 pid 를 받는 호출: 조건마다 인자를 읽어 허용값이면 다음 조건으로, 아니면 deny.
    for name, (_, conds) in pid_rules.items():
        prog.append(("L", name))
        for i, (arg, allowed) in enumerate(conds):
            values = sorted(self_ok if allowed == "self" else allowed)
            nxt = f"{name}:{i + 1}" if i + 1 < len(conds) else "allow"
            prog.append((LD_ABS, None, None, ARG0 + 8 * arg))
            prog.extend((JEQ, nxt, None, v) for v in values)
            prog.append(("JA", "deny"))
            if i + 1 < len(conds):
                prog.append(("L", nxt))
    prog += [
        ("L", "allow"), (RET, None, None, ALLOW),
        ("L", "deny"), (RET, None, None, EPERM),
    ]
    labels, stmts = {}, []
    for item in prog:
        if item[0] == "L":
            labels[item[1]] = len(stmts)
        else:
            stmts.append(item)

    def rel(target, at):
        off = 0 if target is None else labels[target] - at - 1
        # jt/jf 는 8비트다. ctypes 는 넘친 값을 조용히 잘라 엉뚱한 문장으로 점프하게 한다.
        assert 0 <= off <= 255, f"seccomp jump too far: {off}"
        return off

    code = []
    for at, item in enumerate(stmts):
        if item[0] == "JA":
            code.append((0x05, 0, 0, rel(item[1], at)))
        else:
            op, jt, jf, k = item
            code.append((op, rel(jt, at), rel(jf, at), k))
    arr = (_SockFilter * len(code))(*[_SockFilter(*c) for c in code])
    return arr, _SockFprog(len(code), arr)


def main() -> None:
    spec = json.loads(sys.argv[1])
    apply_rlimits(spec.get("rlimits", {}))
    if spec.get("nproc_headroom") is not None:
        apply_nproc(int(spec["nproc_headroom"]))
    if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        _fail("PR_SET_NO_NEW_PRIVS failed")
    # code_executor 는 require·require_seccomp 를 항상 True 로 보낸다(격리 공백은 그쪽 게이트가
    # 먼저 거른다). 아래의 "없어도 계속" 분기는 런처를 직접 띄우는 테스트·진단용으로 남긴다.
    apply_landlock(spec["landlock"])
    built = build_filter(os.getpid())
    if built is None:
        if spec.get("require_seccomp"):
            _fail(f"seccomp filter unavailable on {platform.machine()}")
        sys.stderr.write(f"[sandbox] seccomp unavailable on {platform.machine()} — sockets and signals not filtered\n")
    elif libc.prctl(_PR_SET_SECCOMP, _SECCOMP_MODE_FILTER, ctypes.byref(built[1]), 0, 0) != 0:
        _fail(f"seccomp: {os.strerror(ctypes.get_errno())}")
    os.chdir(spec["cwd"])
    try:
        os.execve(spec["cmd"][0], spec["cmd"], spec["env"])
    except OSError as e:
        _fail(f"exec {spec['cmd'][0]}: {e}")


if __name__ == "__main__":
    main()

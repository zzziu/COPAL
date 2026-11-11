"""분석 작업 시작기: 격리를 건 뒤 파이프라인 명령으로 바뀐다(execve).

    python -I analysis/_launch.py <job_dir>/launch.json

runner 가 만든 launch.json 을 읽어
  1. 자원 한도(core 0, 필요하면 RLIMIT_AS)를 걸고
  2. Landlock 규칙(읽기·쓰기 허용 경로, TCP 차단)을 자신에게 걸고
  3. seccomp 로 socket()·io_uring, 다른 프로세스 들여다보기, 다른 프로세스의 자원·스케줄링
     변경을 막은 뒤
  4. 지정한 환경변수만 가지고 명령을 실행한다.
둘 다 exec 뒤에도 유지된다.

왜 seccomp 도 거는가: Landlock 은 파일 경로와 TCP 만 다룬다. unix 소켓 connect 는 막지 않아
작업이 /run/user/<uid>/bus(systemd --user)에 붙어 격리 밖에서 명령을 실행할 수 있고,
UDP 로 데이터를 내보낼 수도 있다. 파이프라인은 네트워크가 필요 없으므로 socket() 자체를 막는다
(socketpair 는 이름 없는 쌍이라 허용). io_uring 은 socket 을 우회하는 길이라 함께 막는다.
2026-11-17 부터는 gateway/_sandbox_launch.py 와 같은 _DENY_SHARED·_PID_RULES 도 건다 —
파이프라인은 고정 코드지만 입력 파일 파서가 뚫리면 같은 사용자의 서비스 프로세스에 자원 한도를
걸 수 있었다. 신호는 파이프라인이 자식 프로세스를 관리하는 데 쓰므로 열어 두되, 같은 사용자의
모든 프로세스로 가는 kill(-1) 과 pidfd_send_signal 만 막는다. 두 파일은 -I 스크립트라 import 로
공유할 수 없어 표(_DENY_SHARED·_PID_RULES)와 build_filter 의 조립 코드를 복제한다 —
tests/test_sandbox_isolation.py 가 표와 필터 판정을 대조한다.

/proc 은 규칙에 넣지 않는다 — /proc/<pid>/environ 에 다른 프로세스의 API 키가 있다.
이 파일은 프로젝트 모듈을 import 하지 않는다(-I 로 실행, 표준 라이브러리만 사용).
"""
import ctypes
import json
import os
import platform
import resource
import stat
import sys

_CREATE, _ADD, _RESTRICT = 444, 445, 446
_PATH_BENEATH = 1
_EXECUTE, _WRITE_FILE, _READ_FILE, _READ_DIR = 1, 2, 4, 8
_READ = _EXECUTE | _READ_FILE | _READ_DIR
_NET_TCP = 1 | 2
_PR_SET_NO_NEW_PRIVS = 38
_PR_SET_SECCOMP = 22
_SECCOMP_MODE_FILTER = 2
LAUNCH_FAIL = 126

libc = ctypes.CDLL(None, use_errno=True)


class _RulesetAttr(ctypes.Structure):
    _fields_ = [("fs", ctypes.c_uint64), ("net", ctypes.c_uint64)]


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


class _SockFilter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8),
                ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(_SockFilter))]


# 아키텍처별 audit arch 값, 막을 syscall 번호, kill 번호.
# 신호는 자식 관리에 필요해 열어 두되, 같은 사용자의 모든 프로세스로 가는 kill(-1) 과
# pidfd 로 보내는 신호(pidfd_send_signal)는 파이프라인에 쓰임이 없어 막는다.
_ARCH = {
    "x86_64": (0xC000003E, {"socket": 41, "io_uring_setup": 425, "pidfd_send_signal": 424}, 62),
    "aarch64": (0xC00000B7, {"socket": 198, "io_uring_setup": 425, "pidfd_send_signal": 424}, 129),
}
# gateway/_sandbox_launch.py 와 같은 표(테스트가 대조한다). 번호는 커널 헤더 기준.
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


def landlock_abi() -> int:
    return max(libc.syscall(_CREATE, None, 0, 1), 0)


def _fail(msg: str) -> None:
    sys.stderr.write(f"[launch] {msg}\n")
    sys.exit(LAUNCH_FAIL)


def _open_checked(path: str, expect: dict | None, directory: bool) -> int:
    """규칙 대상 경로를 연다. 파일은 symlink 를 따르지 않고, 확인 시점의 inode 와 같아야 한다."""
    flags = os.O_PATH | os.O_CLOEXEC | (0 if directory else os.O_NOFOLLOW)
    try:
        fd = os.open(path, flags)
    except OSError as e:
        _fail(f"cannot open {path}: {e}")
    st = os.fstat(fd)
    if stat.S_ISLNK(st.st_mode):
        os.close(fd)
        _fail(f"refusing symlink: {path}")
    if expect and (st.st_dev, st.st_ino) != (expect.get("dev"), expect.get("ino")):
        os.close(fd)
        _fail(f"input changed since it was checked: {path}")
    return fd


def apply_landlock(spec: dict) -> None:
    abi = landlock_abi()
    if abi < 4:
        _fail(f"Landlock ABI {abi} < 4 (network isolation unavailable)")
    fs_all = (1 << (12 + min(abi, 3))) - 1  # TRUNCATE 는 v3 부터
    attr = _RulesetAttr(fs_all, _NET_TCP)
    rs = libc.syscall(_CREATE, ctypes.byref(attr), ctypes.sizeof(attr), 0)
    if rs < 0:
        _fail(f"landlock_create_ruleset: {os.strerror(ctypes.get_errno())}")
    file_rw = fs_all & (_WRITE_FILE | _READ_FILE | (1 << 14))
    rules = ([(p, _READ, None, True) for p in spec.get("read_dirs", [])]
             + [(f["path"], _READ_FILE, f if "ino" in f else None, False) for f in spec.get("read_files", [])]
             + [(p, file_rw, None, False) for p in spec.get("rw_files", [])]
             + [(p, fs_all, None, True) for p in spec.get("write_dirs", [])])
    for path, access, expect, is_dir in rules:
        fd = _open_checked(path, expect, is_dir)
        try:
            rule = _PathBeneath(access, fd)
            if libc.syscall(_ADD, rs, _PATH_BENEATH, ctypes.byref(rule), 0) != 0:
                _fail(f"landlock_add_rule {path}: {os.strerror(ctypes.get_errno())}")
        finally:
            os.close(fd)
    if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        _fail("PR_SET_NO_NEW_PRIVS failed")
    if libc.syscall(_RESTRICT, rs, 0) != 0:
        _fail(f"landlock_restrict_self: {os.strerror(ctypes.get_errno())}")
    os.close(rs)


def build_filter(pid: int):
    """seccomp BPF. pid 는 이 프로세스(자손도 같은 필터를 물려받으므로 자손에게 '자기' 는 0 뿐)."""
    machine = platform.machine()
    arch = _ARCH.get(machine)
    if not arch:
        return None
    audit_arch, denied, nr_kill = arch
    denied = {**denied, **_DENY_SHARED[machine]}
    pid_rules = _PID_RULES[machine]
    LD_ABS, JEQ, JGE, RET = 0x20, 0x15, 0x35, 0x06
    ALLOW, EPERM = 0x7FFF0000, 0x00050000 | 1
    ARG0 = 16  # seccomp_data.args[0]; args[i] 는 16 + 8i, pid_t 는 하위 32비트
    self_ok = {0, pid & 0xFFFFFFFF}
    everyone = (-1) & 0xFFFFFFFF

    # ("L", 이름) = 레이블, ("JA", 이름) = 무조건 점프, (op, 참일 때, 거짓일 때, k). 점프 대상은
    # 레이블 이름(None = 다음 문장). gateway/_sandbox_launch.py 와 같은 조립 방식.
    prog: list = [
        (LD_ABS, None, None, 4), (JEQ, None, "deny", audit_arch),
        (LD_ABS, None, None, 0), (JGE, "deny", None, 0x40000000),
        *[(JEQ, "deny", None, nr) for nr in denied.values()],
        (JEQ, "kill", None, nr_kill),
        *[(JEQ, name, None, nr) for name, (nr, _) in pid_rules.items()],
        ("JA", "allow"),
        # kill(pid, sig): -1(같은 사용자의 모든 프로세스)만 막는다. 자식 pid 는 허용.
        ("L", "kill"), (LD_ABS, None, None, ARG0), (JEQ, "deny", "allow", everyone),
    ]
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
    prog += [("L", "allow"), (RET, None, None, ALLOW), ("L", "deny"), (RET, None, None, EPERM)]

    labels, stmts = {}, []
    for item in prog:
        if item[0] == "L":
            labels[item[1]] = len(stmts)
        else:
            stmts.append(item)

    def rel(target, at):
        off = 0 if target is None else labels[target] - at - 1
        assert 0 <= off <= 255, f"seccomp jump too far: {off}"  # jt/jf 는 8비트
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


def apply_seccomp() -> None:
    built = build_filter(os.getpid())
    if built is None:
        _fail(f"seccomp: unsupported architecture {platform.machine()}")
    if libc.prctl(_PR_SET_SECCOMP, _SECCOMP_MODE_FILTER, ctypes.byref(built[1]), 0, 0) != 0:
        _fail(f"seccomp: {os.strerror(ctypes.get_errno())}")


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as f:
        spec = json.load(f)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if spec.get("rlimit_as"):
        n = int(spec["rlimit_as"])
        resource.setrlimit(resource.RLIMIT_AS, (n, n))
    apply_landlock(spec)
    apply_seccomp()
    os.chdir(spec["cwd"])
    cmd = spec["cmd"]
    try:
        os.execve(cmd[0], cmd, spec["env"])
    except OSError as e:
        _fail(f"exec {cmd[0]}: {e}")


if __name__ == "__main__":
    main()

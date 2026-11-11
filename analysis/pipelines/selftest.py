"""실행기 점검 파이프라인. 진행률을 쓰고, 요청에 따라 CPU·메모리를 쓰고, 읽기·연결을 시도한다."""
import json
import os
import socket
import sys
import threading
import time

job = sys.argv[1]
params = json.load(open(os.path.join(job, "params.json"), encoding="utf-8"))
p = params["params"]
work = params["work_dir"]


def progress(step: str, frac: float) -> None:
    with open(os.path.join(work, "progress.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"step": step, "frac": frac, "t": time.time()}) + "\n")


progress("start", 0.0)
probes = {}
for path in p.get("probe_paths", []):
    try:
        with open(path, "rb") as f:
            f.read(1)
        probes[path] = "read"
    except OSError as e:
        probes[path] = type(e).__name__
for kind in p.get("probe_sockets", []):
    fam, typ = {"unix": (socket.AF_UNIX, socket.SOCK_STREAM), "udp": (socket.AF_INET, socket.SOCK_DGRAM),
                "udp6": (socket.AF_INET6, socket.SOCK_DGRAM),
                "netlink": (socket.AF_NETLINK, socket.SOCK_RAW)}[kind]
    try:
        socket.socket(fam, typ).close()
        probes[f"socket:{kind}"] = "connected"
    except OSError as e:
        probes[f"socket:{kind}"] = type(e).__name__
for port in p.get("probe_tcp", []):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
        probes[f"tcp:{port}"] = "connected"
    except OSError as e:
        probes[f"tcp:{port}"] = type(e).__name__
if p.get("probe_prlimit"):
    # 다른 프로세스(API 서버 역할)의 자원 한도 읽기 — seccomp 가 대상 pid 로 막아야 한다.
    import resource
    try:
        resource.prlimit(int(p["probe_prlimit"]), resource.RLIMIT_NOFILE)
        probes["prlimit"] = "read"
    except OSError as e:
        probes["prlimit"] = type(e).__name__

for path in p.get("probe_write", []):
    try:
        with open(path, "a") as f:
            f.write("tampered")
        probes[f"write:{path}"] = "written"
    except OSError as e:
        probes[f"write:{path}"] = type(e).__name__

hold = None
if p.get("alloc_mb"):
    hold = bytearray(b"x" * (p["alloc_mb"] * 1024 * 1024))


def burn(stop: float) -> None:
    x = 0
    while time.time() < stop:
        x += 1


end = time.time() + p.get("seconds", 0)
threads = [threading.Thread(target=burn, args=(end,), daemon=True) for _ in range(p.get("cpu_threads", 0))]
for t in threads:
    t.start()
while time.time() < end:
    left = end - time.time()
    progress("working", round(1 - left / max(p["seconds"], 1e-9), 3))
    time.sleep(min(0.5, max(left, 0)))

if p.get("fail"):
    sys.stderr.write("selftest: requested failure\n")
    sys.exit(3)

with open(os.path.join(work, "results", "summary.json"), "w", encoding="utf-8") as f:
    json.dump({"ok": True, "probes": probes, "omp_threads": os.environ.get("OMP_NUM_THREADS"),
               "threads_param": params.get("threads"), "input_size": os.path.getsize(params["input_path"])
               if params.get("input_path") else None}, f)
progress("done", 1.0)
if p.get("make_fifos"):
    os.remove(os.path.join(work, "progress.jsonl"))
    os.mkfifo(os.path.join(work, "progress.jsonl"))
    os.mkfifo(os.path.join(work, "results", "pipe.txt"))
if p.get("results_symlink"):
    import shutil
    shutil.rmtree(os.path.join(work, "results"))
    os.symlink(p["results_symlink"], os.path.join(work, "results"))

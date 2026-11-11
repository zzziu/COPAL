"""데이터 분석 실행기(P0) 회귀 테스트 — LLM·네트워크·분석 환경(./aenv) 불필요.

  1. API 문지기: global 모드·토큰 없음·form 요청 거부, 정상 요청 통과
  2. 경로 조작: input_id·결과 파일 이름·허용 폴더 밖 파일 거부
  3. 실행·진행률·결과, 취소 후 남은 프로세스 0
  4. API 재시작(새 Runner 의 reconcile) 뒤 남은 작업을 끝내고 interrupted
  5. 격리: .env·/proc/<api>/environ·다른 작업 폴더·data/ 읽기, TCP 연결, 바깥 쓰기 실패,
     unix·UDP·netlink 소켓(D-Bus 로 격리 밖 실행) 차단, 상태·로그 파일 변조 불가,
     results 를 symlink 로 바꿔도 API 가 따라가지 않음
  6. 시간 한도는 경과 시간 기준: 여러 스레드가 CPU 를 써도 한도 전엔 살아 있고, 한도에서 끝난다
  7. 메모리 상한을 넘긴 작업만 죽고 이 프로세스(API 역할)는 산다
  8. .env 의 ANALYSIS_* 값이 실제 작업에 반영된다
  9. 끝난 상태는 다시 바뀌지 않는다 (취소·종료 경합)
 10. 동시 1건
 11. 입력 관리: 같은 파일 재사용, 업로드 총량 상한, 오래된 입력 정리
 12. 기타: Landlock ABI<4 차단, 비ASCII 토큰 → 403

Landlock 이 없는 커널에서는 건너뛴다.

Run:
    ./env/bin/python tests/test_analysis_p0.py
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="copal_analysis_test_"))
INPUT_DIR = TMP / "copal-data"
INPUT_DIR.mkdir()
OUTSIDE = TMP / "outside.txt"
OUTSIDE.write_text("SECRET")
os.environ.update({
    "ANALYSIS_DATA_DIR": str(TMP / "data"),
    "ANALYSIS_INPUT_DIRS": str(INPUT_DIR),
    "ANALYSIS_MEM_GB": "1",
    "ANALYSIS_THREADS": "3",
    "ANALYSIS_TIMEOUT_MIN": "1",
    "DEPLOYMENT_MODE": "local",
})

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from analysis import config as acfg  # noqa: E402
from analysis import inputs, runner  # noqa: E402
from analysis import token as tok  # noqa: E402
from config import settings as app_settings  # noqa: E402
from gateway.routers.analysis import router  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, info: str = "") -> None:
    results.append((name, ok, info))
    print(f"  {'✓' if ok else '✗'} {name}" + (f"  — {info}" if info and not ok else ""))


def reset_settings(**env: str) -> None:
    os.environ.update(env)
    acfg.get_analysis_settings.cache_clear()
    app_settings.get_settings.cache_clear()


def wait_done(job_id: str, limit: float = 90) -> dict:
    end = time.time() + limit
    while time.time() < end:
        st = runner.read_status(job_id)
        if st["state"] in runner.TERMINAL:
            return st
        time.sleep(0.2)
    return runner.read_status(job_id)


def summary(job_id: str) -> dict:
    with os.fdopen(runner.open_result(job_id, "summary.json"), "rb") as f:
        return json.loads(f.read())


def group_gone(st: dict) -> bool:
    return not runner._group_alive(st["pgid"]) if st.get("pgid") else True


def main() -> int:
    if not runner.landlock_abi():
        print("SKIP: Landlock unavailable on this kernel")
        return 0
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    token = tok.ensure_token()
    H = {tok.HEADER: token}
    r = runner.get_runner()

    print("1. API 문지기")
    check("토큰 없음 → 403", client.get("/analysis/status").status_code == 403)
    check("틀린 토큰 → 403", client.get("/analysis/status", headers={tok.HEADER: "x"}).status_code == 403)
    check("form 요청 → 415", client.post("/analysis/jobs", headers=H,
                                         data={"pipeline": "selftest"}).status_code == 415)
    check("정상 → 200", client.get("/analysis/status", headers=H).status_code == 200)
    reset_settings(DEPLOYMENT_MODE="global")
    check("global → 403", client.get("/analysis/status", headers=H).status_code == 403)
    reset_settings(DEPLOYMENT_MODE="local")
    check("토큰 파일 0600", (os.stat(acfg.get_analysis_settings().token_path).st_mode & 0o777) == 0o600)

    print("2. 경로 조작")
    bad = client.post("/analysis/jobs", headers=H, json={"pipeline": "selftest", "input_id": "../../etc"})
    check("input_id '../' → 422", bad.status_code == 422, str(bad.status_code))
    bad = client.post("/analysis/inputs/link", headers=H, json={"path": str(OUTSIDE)})
    check("허용 폴더 밖 파일 → 400", bad.status_code == 400, bad.text)
    (INPUT_DIR / "link_out").symlink_to(OUTSIDE)
    bad = client.post("/analysis/inputs/link", headers=H, json={"path": str(INPUT_DIR / "link_out")})
    check("symlink 로 밖을 가리킴 → 400", bad.status_code == 400, bad.text)
    check("목록에 밖을 가리키는 symlink 없음",
          all("link_out" not in f["path"] for f in inputs.list_local()))
    (INPUT_DIR / "counts.csv").write_text("gene,a,b\nG1,1,2\n")
    ok = client.post("/analysis/inputs/link", headers=H, json={"path": str(INPUT_DIR / "counts.csv")})
    check("허용 폴더 안 파일 → id", ok.status_code == 200 and inputs.valid_id(ok.json().get("input_id", "")))
    local_id = ok.json().get("input_id")

    print("3. 실행·진행률·취소")
    up_id = inputs.save_upload("../../evil name.csv", b"a,b\n1,2\n")
    _, meta = inputs.resolve(up_id)
    check("업로드 이름 정리", "/" not in meta["name"] and not meta["name"].startswith("."), meta["name"])
    res = client.post("/analysis/jobs", headers=H, json={"pipeline": "selftest", "input_id": local_id,
                                                         "params": {"seconds": 1}})
    check("작업 시작", res.status_code == 200, res.text)
    jid = res.json().get("job_id", "")
    st = wait_done(jid)
    check("완료", st["state"] == "done", str(st))
    det = client.get(f"/analysis/jobs/{jid}", headers=H).json()
    check("진행률 마지막 단계 done", (det.get("progress") or {}).get("step") == "done")
    check("결과 파일 목록", det.get("files") == ["summary.json"], str(det.get("files")))
    check("상태에 pid 노출 안 함", "pid" not in det)
    check("파일 이름 '..' → 400",
          client.get(f"/analysis/jobs/{jid}/files/..%2Fstatus.json", headers=H).status_code in (400, 404))
    check("없는 파일 → 404", client.get(f"/analysis/jobs/{jid}/files/nope.txt", headers=H).status_code == 404)
    check("입력 파일 읽힘", summary(jid).get("input_size") == len("gene,a,b\nG1,1,2\n"))

    jid = r.start("selftest", None, {"seconds": 30})
    time.sleep(1.0)
    st = runner.read_status(jid)
    t0 = time.time()
    r.cancel(jid)
    st2 = wait_done(jid, 20)
    check("취소 → cancelled", st2["state"] == "cancelled", str(st2))
    check("취소가 3초 안에 끝남", time.time() - t0 < 3, f"{time.time() - t0:.1f}s")
    check("취소 후 프로세스 그룹 없음", group_gone(st))

    print("4. 재시작 뒤 정리")
    jid = r.start("selftest", None, {"seconds": 60})
    time.sleep(1.0)
    st = runner.read_status(jid)
    n = runner.Runner().reconcile()  # 새 API 프로세스가 뜬 상황
    st2 = runner.read_status(jid)
    check("reconcile 이 1건 정리", n == 1, str(n))
    check("상태 interrupted", st2["state"] == "interrupted" and st2["error"] == "server_restarted", str(st2))
    time.sleep(0.5)
    check("남은 프로세스 없음", group_gone(st))
    time.sleep(1.5)  # 옛 감시 스레드가 끝 상태를 덮지 않는지
    check("끝 상태 유지", runner.read_status(jid)["state"] == "interrupted")

    print("5. 격리")
    other = runner.list_jobs()[-1]["id"]
    s = acfg.get_analysis_settings()
    probes = [str(ROOT / ".env"), f"/proc/{os.getpid()}/environ", "/proc/self/environ",
              str(s.jobs_dir / other / "params.json"), str(ROOT / "data"), str(OUTSIDE),
              str(s.token_path), "/dev/shm"]
    jid = r.start("selftest", None, {"seconds": 0, "probe_paths": probes, "probe_tcp": [8000, 11434],
                                     "probe_sockets": ["unix", "udp", "udp6", "netlink"],
                                     "probe_prlimit": os.getpid()})
    wait_done(jid)
    got = summary(jid).get("probes", {})
    leaks = {k: v for k, v in got.items() if v in ("read", "connected")}
    check("읽기·TCP·소켓·타 프로세스 자원 한도 모두 막힘", not leaks and len(got) == len(probes) + 2 + 4 + 1, str(leaks or got))
    jd = s.jobs_dir / jid
    targets = [str(jd / "status.json"), str(jd / "log.txt"), str(jd / "params.json"),
               str(jd / "launch.json"), str(ROOT / "x_should_not_exist")]
    jid = r.start("selftest", None, {"seconds": 0, "probe_write": targets})
    st = wait_done(jid)
    got = summary(jid).get("probes", {})
    check("상태·로그·설정 파일 변조 불가", st["state"] == "done"
          and not [k for k, v in got.items() if v == "written"], str(got))
    check("변조 시도 뒤 상태 파일 정상", runner.read_status(jid)["state"] == "done")
    jid = r.start("selftest", None, {"seconds": 0, "make_fifos": True})
    wait_done(jid)
    import threading as _th
    out = {}
    t = _th.Thread(target=lambda: out.update(
        d=client.get(f"/analysis/jobs/{jid}", headers=H).status_code,
        f=client.get(f"/analysis/jobs/{jid}/files/pipe.txt", headers=H).status_code), daemon=True)
    t.start(); t.join(10)
    check("FIFO 를 만들어도 API 가 멈추지 않음", out == {"d": 200, "f": 404}, str(out))
    jid = r.start("selftest", None, {"seconds": 0, "results_symlink": str(TMP)})
    wait_done(jid)
    det = client.get(f"/analysis/jobs/{jid}", headers=H)
    check("results→바깥 symlink: 목록 비어 있음", det.status_code == 200 and det.json()["files"] == [],
          det.text[:200])
    check("results→바깥 symlink: 파일 못 받음",
          client.get(f"/analysis/jobs/{jid}/files/outside.txt", headers=H).status_code == 404)

    print("6. 시간 한도 (경과 시간)")
    jid = r.start("selftest", None, {"seconds": 25, "cpu_threads": 3})
    st = wait_done(jid)
    check("3스레드×25초(CPU 75초 > 한도 60초)도 살아서 완료", st["state"] == "done", str(st))
    jid = r.start("selftest", None, {"seconds": 120})
    t0 = time.time()
    st = wait_done(jid, 100)
    check("한도 60초에서 종료", st["state"] == "failed" and st["error"] == "timeout"
          and 55 < time.time() - t0 < 80, f"{st['state']} {st['error']} {time.time() - t0:.0f}s")

    print("7. 메모리 상한")
    jid = r.start("selftest", None, {"seconds": 2, "alloc_mb": 1600})
    st = wait_done(jid)
    check("1GB 상한 넘긴 작업 실패", st["state"] == "failed", str(st))
    # cgroup 상한이면 커널이 죽이고(SIGKILL), RLIMIT_AS 대체 경로면 MemoryError 로 끝난다 — 둘 다 같은 코드
    check("사유 메모리", st["error"] == "killed_memory_suspected", f"{st['memory_guard']} {st['error']}")
    check("이 프로세스는 살아 있음", True)

    print("8. 설정 반영")
    jid = r.start("selftest", None, {"seconds": 0})
    wait_done(jid)
    sm = summary(jid)
    st = runner.read_status(jid)
    check("스레드 수 반영", sm.get("omp_threads") == "3" and sm.get("threads_param") == 3, str(sm))
    check("메모리 한도 반영", st["mem_gb"] == 1)
    check("시간 한도 반영", st["timeout_sec"] == 60)

    print("9. 끝난 상태 고정")
    job_dir = s.jobs_dir / jid
    runner._update_status(job_dir, state="failed", error="late")
    check("done 위에 덮어쓰기 안 됨", runner.read_status(jid)["state"] == "done")
    jid = r.start("selftest", None, {"seconds": 0.3})
    time.sleep(0.25)
    r.cancel(jid)
    st = wait_done(jid)
    time.sleep(0.5)
    check("경합 뒤 상태 1개로 고정", st["state"] in ("done", "cancelled")
          and runner.read_status(jid)["state"] == st["state"], str(st))

    print("10. 동시 1건")
    jid = r.start("selftest", None, {"seconds": 3})
    try:
        r.start("selftest", None, {"seconds": 1})
        check("두 번째 작업 거부", False)
    except runner.JobError as e:
        check("두 번째 작업 거부", e.code == "another_job_running", e.code)
    check("busy 카운트 1", runner.running_count() == 1)
    wait_done(jid)
    jid = r.start("selftest", None, {"seconds": 0})
    check("끝난 뒤 다시 시작 가능", wait_done(jid)["state"] == "done")
    check("삭제", client.delete(f"/analysis/jobs/{jid}", headers=H).status_code == 200
          and not (s.jobs_dir / jid).exists())

    print("11. 입력 관리")
    p1 = client.post("/analysis/inputs/link", headers=H, json={"path": str(INPUT_DIR / "counts.csv")}).json()
    check("같은 파일은 같은 id", p1.get("input_id") == local_id, str(p1))
    reset_settings(ANALYSIS_UPLOAD_MAX_GB="0.000001")  # 약 1KB
    try:
        inputs.save_upload("big.csv", b"x" * 4096)
        check("업로드 총량 상한", False)
    except inputs.InputError as e:
        check("업로드 총량 상한", str(e) == "upload_quota", str(e))
    reset_settings(ANALYSIS_UPLOAD_MAX_GB="20", ANALYSIS_INPUT_KEEP_DAYS="0")
    jid = r.start("selftest", up_id, {"seconds": 3})
    time.sleep(0.5)
    n = inputs.prune()
    check("오래된 입력 정리", n >= 1 and not (s.uploads_dir / local_id).exists())
    check("실행 중 작업의 입력은 남김", (s.uploads_dir / up_id).exists())
    wait_done(jid)
    reset_settings(ANALYSIS_INPUT_KEEP_DAYS="7")

    print("12. 기타")
    orig = runner.landlock_abi
    runner.landlock_abi = lambda: 3
    av = runner.availability()
    runner.landlock_abi = orig
    check("Landlock ABI 3 → 분석 끔", not av["enabled"] and "landlock_too_old" in av["reasons"], str(av["reasons"]))
    res = client.get("/analysis/status", headers={tok.HEADER: b"\xff\xfe"})
    check("비ASCII 토큰 → 403", res.status_code == 403, str(res.status_code))
    jid = r.start("selftest", None, {"seconds": 0})
    wait_done(jid)
    os.rename(s.jobs_dir / jid / "work" / "results" / "summary.json",
              s.jobs_dir / jid / "work" / "results" / "결과.json")
    res = client.get(f"/analysis/jobs/{jid}/files/결과.json", headers=H)
    check("한글 파일 이름 다운로드", res.status_code == 200, str(res.status_code))

    passed = sum(ok for _, ok, _ in results)
    print(f"\nOVERALL: {passed}/{len(results)}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)

"""클러스터 스크립트 검사 — S4(로드밸런서 노출) 처리 확인. LLM·네트워크·sudo 불필요.

setup_cluster.sh 를 source 만 한다(실행 가드가 main 을 막고 최상위 set -e 가 없어 부작용 없음).
dry-run 은 돌리지 않는다 — cluster.conf.example 의 주소로 ssh 를 시도해 패킷이 밖으로 나간다.

  1. 생성된 nginx 블록: listen 은 127.0.0.1:11435 하나뿐, 허용 경로 8개만 location = 로 프록시,
     그 밖은 location / { return 403 }, 스트리밍용 proxy_buffering off 가 블록마다 있다
  2. upstream 에 마스터(127.0.0.1)와 워커(고속망 IP)가 모두 있다
  3. .env 의 OLLAMA_HOST 판정(ok / local / stale / other, 파일 없음 = local)
  4. 워커 systemd 오버라이드에 OLLAMA_ORIGINS 가 없다
  5. 스크립트 4개 문법(bash -n)
  6. setup_cluster.sh 를 source 해도 아무것도 실행·출력하지 않는다(add/remove/diagnose 가 source 한다)

Run:
    ./env/bin/python tests/test_cluster_scripts.py
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = PROJECT_ROOT / "scripts"
SETUP = SCRIPTS / "setup_cluster.sh"
LB = "127.0.0.1:11435"
ALLOWED = ["/api/generate", "/api/chat", "/api/embeddings", "/api/embed",
           "/api/tags", "/api/show", "/api/version", "/api/ps"]


def _bash(snippet: str) -> subprocess.CompletedProcess:
    # setup_cluster.sh 를 source 한 셸에서 snippet 실행. 노드 표는 cluster.conf.example 과 같은 마스터 1 + 워커 1.
    code = (f'source "{SETUP}"\n'
            'ROLES=(master worker); MGMT=(10.0.0.11 10.0.0.12); FAST=(10.0.100.1 10.0.100.2); PORT=(22 22)\n'
            + snippet)
    return subprocess.run(["bash", "-c", code], capture_output=True, text=True, timeout=30)


def test_block_listens_on_loopback_only() -> tuple[bool, str]:
    out = _bash("generate_ollama_block").stdout
    listens = re.findall(r"^\s*listen\s+([^;]+);", out, re.M)
    ok = listens == [LB]
    return ok, f"listen={listens}"


def test_block_allows_only_inference_paths() -> tuple[bool, str]:
    out = _bash("generate_ollama_block").stdout
    exact = re.findall(r"^\s*location = (\S+) \{", out, re.M)
    catch_all = re.search(r"^\s*location / \{ return 403; \}", out, re.M) is not None
    buffering = out.count("proxy_buffering off;")
    proxied = out.count("proxy_pass http://ollama_backend;")
    ok = exact == ALLOWED and catch_all and buffering == len(ALLOWED) and proxied == len(ALLOWED)
    return ok, f"exact={len(exact)} catch_all_403={catch_all} buffering_off={buffering} proxied={proxied}"


def test_block_upstream_has_every_node() -> tuple[bool, str]:
    out = _bash("generate_ollama_block").stdout
    servers = re.findall(r"^\s*server\s+([\d.]+:11434)", out, re.M)
    ok = servers == ["127.0.0.1:11434", "10.0.100.2:11434"]  # 마스터는 로컬, 워커는 고속망
    return ok, f"upstream={servers}"


def test_env_host_state() -> tuple[bool, str]:
    cases = {  # 내용 → 기대 상태 (마스터 관리망 IP 는 10.0.0.11)
        "OLLAMA_HOST=http://127.0.0.1:11435\n": "ok",
        "OLLAMA_HOST=http://127.0.0.1:11435/\n": "ok",
        "OLLAMA_HOST=http://localhost:11434\n": "local",
        "OLLAMA_MODEL=x\n": "local",                      # 키 없음
        "OLLAMA_HOST=http://10.0.0.11:11434\n": "stale",  # 옛 LB = 마스터 관리망 IP
        "OLLAMA_HOST=http://gpu-box.example:11434\n": "other",
        # python-dotenv 가 받는 형태들: export, 들여쓰기, 따옴표, 값 뒤 주석, CRLF, 마지막 줄 우선
        "export OLLAMA_HOST=http://10.0.0.11:11434\n": "stale",
        "  OLLAMA_HOST = 'http://10.0.0.11:11434'\n": "stale",
        "OLLAMA_HOST=http://127.0.0.1:11435  # LB\n": "ok",
        "OLLAMA_HOST=http://127.0.0.1:11435\r\n": "ok",
        "OLLAMA_HOST=http://10.0.0.11:11434\nOLLAMA_HOST=http://127.0.0.1:11435\n": "ok",
        "# OLLAMA_HOST=http://10.0.0.11:11434\n": "local",
    }
    got = {}
    with tempfile.TemporaryDirectory() as d:
        for i, (content, want) in enumerate(cases.items()):
            p = Path(d) / f"env{i}"
            p.write_text(content)
            got[content.strip()] = (_bash(f'env_ollama_host_state "{p}" 10.0.0.11').stdout.strip(), want)
        missing = _bash(f'env_ollama_host_state "{d}/none" 10.0.0.11').stdout.strip()
        p = Path(d) / "prefix"; p.write_text("OLLAMA_HOST=http://10.0.0.11:11434\n")
        prefix = _bash(f'env_ollama_host_state "{p}" 10.0.0.1').stdout.strip()  # 10.0.0.1 ≠ 10.0.0.11
    bad = {k: v for k, v in got.items() if v[0] != v[1]}
    ok = not bad and missing == "local" and prefix == "other"
    return ok, f"mismatch={bad} missing_file={missing} prefix_match={prefix}"


def test_worker_override_has_no_origins() -> tuple[bool, str]:
    text = SETUP.read_text()
    # 워커 heredoc 에서 OLLAMA_ORIGINS 가 사라졌고, OLLAMA_HOST 바인드는 그대로다.
    ok = "OLLAMA_ORIGINS" not in text and 'Environment="OLLAMA_HOST=${fast}:11434"' in text
    return ok, f"origins_present={'OLLAMA_ORIGINS' in text}"


def test_scripts_parse() -> tuple[bool, str]:
    bad = []
    for name in ("setup_cluster.sh", "cluster_add_node.sh", "cluster_remove_node.sh", "cluster_diagnose.sh"):
        r = subprocess.run(["bash", "-n", str(SCRIPTS / name)], capture_output=True, text=True)
        if r.returncode != 0:
            bad.append(f"{name}: {r.stderr.strip()[:80]}")
    return not bad, f"errors={bad}"


def test_source_has_no_side_effects() -> tuple[bool, str]:
    # source 만으로는 아무것도 출력하지 않고 종료 코드 0 (main 이 실행 가드 뒤에 있다).
    r = subprocess.run(["bash", "-c", f'source "{SETUP}"; echo sourced'], capture_output=True, text=True, timeout=30)
    ok = r.returncode == 0 and r.stdout.strip() == "sourced" and not r.stderr.strip()
    return ok, f"rc={r.returncode} out={r.stdout.strip()!r} err={r.stderr.strip()[:60]!r}"


def main() -> int:
    tests = [
        test_block_listens_on_loopback_only, test_block_allows_only_inference_paths,
        test_block_upstream_has_every_node, test_env_host_state,
        test_worker_override_has_no_origins, test_scripts_parse, test_source_has_no_side_effects,
    ]
    passed = 0
    print("=" * 70)
    print("Cluster scripts (S4: loopback load balancer, inference-only paths)")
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

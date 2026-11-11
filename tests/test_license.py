"""라이선스 표시가 서로 어긋나지 않는지 확인한다 (오프라인).

  1. LICENSE 는 Apache-2.0 공식 원문 그대로다
  2. README · NOTICE · 랜딩 · 화면 아래의 한 줄이 같은 라이선스를 말한다
  3. 저장소 어디에도 "all rights reserved" 가 COPAL 자신의 코드에 대해 남아 있지 않다
"""
import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# https://www.apache.org/licenses/LICENSE-2.0.txt 의 SHA-256
APACHE_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_license_text_is_unmodified():
    assert hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest() == APACHE_SHA256


def test_every_surface_names_the_same_license():
    assert "Apache License 2.0" in _read("README.md")
    assert "Apache License, Version 2.0" in _read("NOTICE")
    assert "Apache 2.0" in _read("scripts/generate_landing.py")
    assert "Apache 2.0" in _read("web/landing/index.html")
    assert "Apache 2.0" in _read("web/components/terms.py")  # 모든 화면 아래의 한 줄


def test_notice_lists_bundled_third_party_files():
    notice = _read("NOTICE")
    for rel in ("web/static/fonts/LICENSE", "web/static/icons/LICENSE"):
        assert rel in notice and (ROOT / rel).is_file()


def test_no_leftover_all_rights_reserved():
    tracked = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split("\n")
    hits = []
    for rel in tracked:
        p = ROOT / rel
        if not rel or rel == "tests/test_license.py" or not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if "all rights" in text.lower() or "모든 권리" in text:
            hits.append(rel)
    assert hits == [], hits

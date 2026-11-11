"""랜딩 피드백 저장소 — 서버 파일이 원본이고 Notion 은 사본이다.

data/feedback/feedback.jsonl 에 한 줄에 한 건씩 쌓는다. Notion 이 멈추거나
토큰이 만료돼도 피드백은 여기 남고, scripts/feedback_sync.py 가 나중에
`notion_synced=false` 인 줄만 다시 보낸다.

동시성: 게이트웨이(쓰기)와 재전송 스크립트(다시 쓰기)가 다른 프로세스라
asyncio 락으로는 못 막는다. 같은 디렉터리의 잠금 파일에 flock 을 건다.
다시 쓰기는 임시 파일 → rename 으로 원자적으로 바꾼다 — 중간에 죽어도
반쯤 쓴 파일이 남지 않는다.

IP 는 저장하지 않는다. 속도 제한은 nginx 가 맡는다.
"""
from __future__ import annotations

import fcntl
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = PROJECT_ROOT / "data" / "feedback"


def feedback_dir() -> Path:
    """테스트가 COPAL_FEEDBACK_DIR 로 바꿀 수 있게 매번 읽는다."""
    return Path(os.environ.get("COPAL_FEEDBACK_DIR", DEFAULT_DIR))


def _paths() -> tuple[Path, Path]:
    d = feedback_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "feedback.jsonl", d / "feedback.lock"


@contextmanager
def _locked() -> Iterator[Path]:
    data, lock = _paths()
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield data
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def make_record(message: str, lang: str, page: str) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex,
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "message": message,
        "lang": lang,
        "page": page,
        "notion_synced": False,
    }


def append(record: dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=False)
    with _locked() as data:
        with open(data, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())


def _read(data: Path) -> list[dict[str, Any]]:
    if not data.exists():
        return []
    out = []
    for raw in data.read_text(encoding="utf-8").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            out.append(json.loads(raw))
        except json.JSONDecodeError:
            # 깨진 줄은 버리지 않고 그대로 보존한다(다시 쓰기에서 사라지지 않게).
            out.append({"_raw": raw})
    return out


def load() -> list[dict[str, Any]]:
    with _locked() as data:
        return _read(data)


def pending() -> list[dict[str, Any]]:
    return [r for r in load() if "_raw" not in r and not r.get("notion_synced")]


def mark_synced(ids: set[str]) -> int:
    """주어진 id 들을 notion_synced=true 로 바꾼다. 바꾼 건수를 돌려준다."""
    if not ids:
        return 0
    with _locked() as data:
        rows = _read(data)
        n = 0
        for r in rows:
            if r.get("id") in ids and not r.get("notion_synced"):
                r["notion_synced"] = True
                n += 1
        if n:
            _rewrite(data, rows)
        return n


def _rewrite(data: Path, rows: list[dict[str, Any]]) -> None:
    tmp = data.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write((r["_raw"] if "_raw" in r else json.dumps(r, ensure_ascii=False)) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, data)


def read_text(name: str) -> str:
    p = feedback_dir() / name
    return p.read_text(encoding="utf-8").strip() if p.exists() else ""


def write_text(name: str, value: str) -> None:
    d = feedback_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(value + "\n", encoding="utf-8")

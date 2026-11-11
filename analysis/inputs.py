"""분석 입력 등록.

API 는 경로를 받지 않는다. 입력은 먼저 등록해 `input_id`(uuid) 를 받고, 작업은 그 id 로만 가리킨다.
  - 업로드: 화면(Streamlit)이 `save_upload()` 로 data/analysis/uploads/<id>/ 에 저장
  - 장비 안 파일: `link_local()` 이 허용 폴더 안인지 확인한 뒤 경로만 기록(복사 없음)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import BinaryIO

from loguru import logger

from analysis.config import get_analysis_settings

_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_MAX_LIST = 500


class InputError(ValueError):
    """사용자에게 보여 줄 수 있는 입력 오류."""


def valid_id(input_id: str) -> bool:
    return bool(_ID_RE.match(input_id or ""))


def _safe_name(name: str) -> str:
    base = os.path.basename(name or "").strip().replace("\x00", "")
    base = re.sub(r"[^\w.\-]+", "_", base)[:120].lstrip(".")
    return base or "input"


def _write_meta(d: Path, meta: dict) -> None:
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _uploads_bytes() -> int:
    total = 0
    root = get_analysis_settings().uploads_dir
    if not root.is_dir():
        return 0
    for d in root.iterdir():
        for f in d.iterdir() if d.is_dir() else []:
            try:
                if f.is_file() and not f.is_symlink():
                    total += f.stat().st_size
            except OSError:
                continue
    return total


def _active_input_ids() -> set[str]:
    """끝나지 않은 작업이 쓰는 입력 id."""
    out: set[str] = set()
    jobs = get_analysis_settings().jobs_dir
    if not jobs.is_dir():
        return out
    for d in jobs.iterdir():
        try:
            st = json.loads((d / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if st.get("state") not in ("done", "failed", "cancelled", "interrupted") and st.get("input_id"):
            out.add(st["input_id"])
    return out


def prune() -> int:
    """보관 기간이 지난 입력 등록을 지운다 (실행 중 작업이 쓰는 입력은 남긴다)."""
    s = get_analysis_settings()
    root = s.uploads_dir
    if not root.is_dir():
        return 0
    keep = _active_input_ids()
    cutoff = time.time() - s.analysis_input_keep_days * 86400
    n = 0
    for d in root.iterdir():
        if not valid_id(d.name) or d.name in keep:
            continue
        try:
            if d.stat().st_mtime < cutoff:
                shutil.rmtree(d)
                n += 1
        except OSError as e:
            logger.warning(f"analysis input prune {d.name}: {e}")
    return n


def save_upload(name: str, data: bytes | BinaryIO) -> str:
    s = get_analysis_settings()
    size = len(data) if isinstance(data, (bytes, bytearray)) else None
    if size is not None and _uploads_bytes() + size > s.analysis_upload_max_gb * 1024 ** 3:
        prune()
        if _uploads_bytes() + size > s.analysis_upload_max_gb * 1024 ** 3:
            raise InputError("upload_quota")
    input_id = uuid.uuid4().hex
    d = s.uploads_dir / input_id
    d.mkdir(parents=True, exist_ok=False)
    fname = _safe_name(name)
    target = d / fname
    with open(target, "wb") as f:
        if isinstance(data, (bytes, bytearray)):
            f.write(data)
        else:
            while chunk := data.read(1 << 20):
                f.write(chunk)
    _write_meta(d, {"kind": "upload", "name": fname, "size": target.stat().st_size})
    return input_id


EXAMPLES = {
    "rnaseq_deg": "rnaseq_counts_example.csv",
    "protein_dep": "proteinGroups_example.txt",
    "vcf_annotate": "variants_example.vcf",
}


def save_example(pipeline: str) -> tuple[str, str, int]:
    """저장소의 예제 파일을 입력으로 등록한다. (input_id, 파일 이름, 크기)"""
    name = EXAMPLES.get(pipeline)
    if not name:
        raise InputError("no_example")
    path = Path(__file__).resolve().parent / "examples" / name
    data = path.read_bytes()
    return save_upload(name, data), name, len(data)


def _allowed_roots() -> list[Path]:
    return [Path(os.path.realpath(p)) for p in get_analysis_settings().input_dirs if p.is_dir()]


def _within_allowed(real: Path) -> bool:
    return any(real == root or root in real.parents for root in _allowed_roots())


def link_local(path: str) -> str:
    real = Path(os.path.realpath(os.path.expanduser(path)))
    if not real.is_file():
        raise InputError("file_not_found")
    if not _within_allowed(real):
        raise InputError("outside_allowed_dirs")
    s = get_analysis_settings()
    # 같은 파일을 다시 고르면 기존 등록을 쓴다
    if s.uploads_dir.is_dir():
        for d in s.uploads_dir.iterdir():
            try:
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if meta.get("kind") == "local" and meta.get("path") == str(real):
                os.utime(d)
                return d.name
    input_id = uuid.uuid4().hex
    d = s.uploads_dir / input_id
    d.mkdir(parents=True, exist_ok=False)
    _write_meta(d, {"kind": "local", "name": real.name, "path": str(real),
                    "size": real.stat().st_size})
    return input_id


def resolve(input_id: str) -> tuple[Path, dict]:
    """input_id → (읽을 파일 경로, meta). 형식·허용 범위를 다시 확인한다."""
    if not valid_id(input_id):
        raise InputError("bad_input_id")
    d = get_analysis_settings().uploads_dir / input_id
    try:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise InputError("input_not_found") from e
    try:
        os.utime(d)  # 쓰는 입력은 보관 기간을 새로 센다 (정리와 작업 시작이 겹치지 않게)
    except OSError as e:
        logger.warning(f"analysis input touch {input_id}: {e}")
    if meta.get("kind") == "upload":
        p = d / _safe_name(meta.get("name", ""))
        if not p.is_file():
            raise InputError("input_not_found")
        return p, meta
    if meta.get("kind") == "local":
        real = Path(os.path.realpath(meta.get("path", "")))
        if not real.is_file() or not _within_allowed(real):
            raise InputError("outside_allowed_dirs")
        return real, meta
    raise InputError("input_not_found")


def list_local() -> list[dict]:
    """허용 폴더 아래 파일 목록 (숨김 제외, 깊이 3, 최대 500개)."""
    out: list[dict] = []
    for root in _allowed_roots():
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            if len(Path(dirpath).parts) - base_depth >= 3:
                dirnames[:] = []
            for fn in sorted(filenames):
                if fn.startswith("."):
                    continue
                p = Path(dirpath) / fn
                real = Path(os.path.realpath(p))
                if not real.is_file() or not _within_allowed(real):
                    continue
                out.append({"path": str(p), "rel": str(p.relative_to(root)),
                            "root": str(root), "size": real.stat().st_size})
                if len(out) >= _MAX_LIST:
                    return out
    return out

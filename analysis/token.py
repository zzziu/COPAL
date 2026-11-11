"""화면(Streamlit) ↔ API 사이의 로컬 토큰.

API 가 처음 시작할 때 data/analysis/.token(0600)을 만든다. 같은 사용자로 도는 Streamlit 은
이 파일을 읽어 X-COPAL-Token 헤더로 보낸다. 같은 장비의 다른 웹페이지는 이 값을 모르므로
CORS 가 localhost 출처를 허용하더라도(gateway/main.py) 분석 API 를 부를 수 없다.
"""
from __future__ import annotations

import hmac
import os
import secrets

from analysis.config import get_analysis_settings

HEADER = "X-COPAL-Token"


def ensure_token() -> str:
    path = get_analysis_settings().token_path
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return read_token() or _rewrite(path)
    with os.fdopen(fd, "w") as f:
        tok = secrets.token_urlsafe(32)
        f.write(tok)
    return tok


def _rewrite(path) -> str:
    tok = secrets.token_urlsafe(32)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok)
    os.replace(tmp, path)
    return tok


def read_token() -> str:
    try:
        return get_analysis_settings().token_path.read_text().strip()
    except OSError:
        return ""


def check(given: str | None) -> bool:
    expected = read_token()
    if not expected or not given:
        return False
    return hmac.compare_digest(expected.encode(), given.encode("utf-8", "surrogateescape"))

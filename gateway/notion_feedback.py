"""피드백 한 건을 Notion 데이터베이스의 한 행으로 넣는다.

Notion API 2022-06-28 판을 고정한다. 판이 바뀌면 데이터베이스 생성 형식이
달라질 수 있어서, 올리려면 이 파일만 고치면 되게 한 곳에 둔다.

데이터베이스 ID 는 이 순서로 정한다.
  1) 설정 NOTION_FEEDBACK_DB
  2) data/feedback/notion_db_id (처음 만들 때 적어 둔 것)
  3) 둘 다 없으면 NOTION_FEEDBACK_PARENT 페이지 아래에 새로 만들고 2) 에 적는다

토큰과 페이지 ID 는 .env 에만 둔다. 이 파일에는 어떤 값도 적지 않는다.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

from config.settings import get_settings
from gateway import feedback_store

API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
TIMEOUT = 5.0
DB_TITLE = "COPAL Feedback"
DB_ID_FILE = "notion_db_id"
STATUS_NEW = "새로움"

# 열 이름은 Notion 화면에 그대로 보인다.
COL_TITLE, COL_BODY = "제목", "내용"
COL_LANG, COL_PAGE, COL_TS, COL_STATUS, COL_ID = "언어", "페이지", "받은 시각", "상태", "ID"

_HEX32 = re.compile(r"[0-9a-fA-F]{32}")
_create_lock = asyncio.Lock()


class NotionError(Exception):
    """Notion 이 실패를 돌려줬거나 연결이 안 됐다. 호출자는 파일에 남겨 두고 넘어간다."""


def normalize_id(value: str) -> str:
    """URL·대시 포함 ID 어느 쪽이 와도 32자리 ID 만 뽑는다. 못 뽑으면 ""."""
    m = _HEX32.findall((value or "").replace("-", ""))
    return m[-1].lower() if m else ""


def configured() -> bool:
    s = get_settings()
    return bool(s.notion_token and (s.notion_feedback_db or s.notion_feedback_parent))


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {get_settings().notion_token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


async def _post(client: httpx.AsyncClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        r = await client.post(f"{API}{path}", headers=_headers(), json=body, timeout=TIMEOUT)
    except httpx.HTTPError as e:
        raise NotionError(f"연결 실패: {type(e).__name__}") from e
    if r.status_code >= 400:
        # 본문의 message 만 남긴다 — 헤더(토큰)는 절대 로그로 내보내지 않는다.
        try:
            msg = r.json().get("message", "")
        except ValueError:
            msg = ""
        raise NotionError(f"HTTP {r.status_code}: {msg[:200]}")
    return r.json()


def database_schema(parent_id: str) -> dict[str, Any]:
    return {
        "parent": {"type": "page_id", "page_id": parent_id},
        "title": [{"type": "text", "text": {"content": DB_TITLE}}],
        "properties": {
            COL_TITLE: {"title": {}},
            COL_BODY: {"rich_text": {}},
            COL_LANG: {"select": {"options": [{"name": "ko"}, {"name": "en"}]}},
            COL_PAGE: {"rich_text": {}},
            COL_TS: {"date": {}},
            COL_STATUS: {"select": {"options": [
                {"name": STATUS_NEW, "color": "blue"},
                {"name": "확인함", "color": "yellow"},
                {"name": "반영함", "color": "green"},
            ]}},
            COL_ID: {"rich_text": {}},
        },
    }


def _text(s: str) -> list[dict[str, Any]]:
    # rich_text 한 조각은 2000자까지다. 입력 검증이 2000자로 막지만 한 번 더 자른다.
    return [{"type": "text", "text": {"content": s[:2000]}}] if s else []


def title_of(message: str, n: int = 60) -> str:
    one = " ".join(message.split())
    return one if len(one) <= n else one[: n - 1] + "…"


def page_properties(rec: dict[str, Any]) -> dict[str, Any]:
    return {
        COL_TITLE: {"title": _text(title_of(rec["message"]))},
        COL_BODY: {"rich_text": _text(rec["message"])},
        COL_LANG: {"select": {"name": rec.get("lang", "ko")}},
        COL_PAGE: {"rich_text": _text(rec.get("page", ""))},
        COL_TS: {"date": {"start": rec["ts"]}},
        COL_STATUS: {"select": {"name": STATUS_NEW}},
        COL_ID: {"rich_text": _text(rec["id"])},
    }


async def ensure_database(client: httpx.AsyncClient) -> str:
    s = get_settings()
    db = normalize_id(s.notion_feedback_db) or feedback_store.read_text(DB_ID_FILE)
    if db:
        return db
    async with _create_lock:
        db = feedback_store.read_text(DB_ID_FILE)   # 기다리는 동안 다른 요청이 만들었을 수 있다
        if db:
            return db
        parent = normalize_id(s.notion_feedback_parent)
        if not parent:
            raise NotionError("NOTION_FEEDBACK_PARENT 가 비었거나 페이지 ID 형식이 아니다")
        created = await _post(client, "/databases", database_schema(parent))
        db = normalize_id(created.get("id", ""))
        if not db:
            raise NotionError("데이터베이스를 만들었지만 ID 를 받지 못했다")
        feedback_store.write_text(DB_ID_FILE, db)
        return db


async def already_sent(client: httpx.AsyncClient, db: str, rec_id: str) -> bool:
    """재전송 전에 같은 ID 행이 이미 있는지 본다 — 보낸 뒤 파일 표시만 실패한 경우."""
    res = await _post(client, f"/databases/{db}/query", {
        "filter": {"property": COL_ID, "rich_text": {"equals": rec_id}},
        "page_size": 1,
    })
    return bool(res.get("results"))


async def send(rec: dict[str, Any], client: httpx.AsyncClient | None = None,
               check_duplicate: bool = False) -> bool:
    """한 건을 보낸다. 새로 넣었으면 True, 이미 있어 건너뛰었으면 False. 실패하면 NotionError."""
    if not configured():
        raise NotionError("Notion 설정 없음")
    own = client is None
    client = client or httpx.AsyncClient()
    try:
        db = await ensure_database(client)
        if check_duplicate and await already_sent(client, db, rec["id"]):
            return False
        await _post(client, "/pages", {"parent": {"database_id": db},
                                       "properties": page_properties(rec)})
        return True
    finally:
        if own:
            await client.aclose()

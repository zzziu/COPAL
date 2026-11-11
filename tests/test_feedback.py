"""랜딩 피드백 → 서버 파일 + Notion (2026-11-03).

계획: .omc/plans/feedback-to-notion.md 의 수용 기준 2·3·5·6·7·8 을 확인한다.
실제 네트워크는 쓰지 않는다 — Notion 은 httpx.MockTransport 로 대신한다.
게이트웨이 전체(gateway.main)는 에이전트를 전부 올리므로 무겁다. 라우터만
작은 앱에 붙여 확인한다.
"""
import asyncio
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from gateway import feedback_store, notion_feedback  # noqa: E402
from gateway.routers import feedback as feedback_router  # noqa: E402

PASS = FAIL = 0
FAKE_PAGE = "0123456789abcdef0123456789abcdef"


def test(name, fn):
    global PASS, FAIL
    tmp = tempfile.mkdtemp(prefix="copal_fb_")
    os.environ["COPAL_FEEDBACK_DIR"] = tmp
    saved_settings = notion_feedback.get_settings
    saved_send = notion_feedback.send
    try:
        fn(); print(f"  ✓ {name}"); PASS += 1
    except Exception as e:
        print(f"  ✗ {name}: {type(e).__name__}: {e}"); FAIL += 1
    finally:
        notion_feedback.get_settings = saved_settings
        notion_feedback.send = saved_send
        os.environ.pop("COPAL_FEEDBACK_DIR", None)


def _settings(token="", parent="", db=""):
    s = SimpleNamespace(notion_token=token, notion_feedback_parent=parent, notion_feedback_db=db)
    notion_feedback.get_settings = lambda: s


def _client():
    app = FastAPI()
    app.include_router(feedback_router.router)
    return TestClient(app)


def _lines():
    p = feedback_store.feedback_dir() / "feedback.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


# ===========================================================================
# 1. 받기 — 거절할 것부터
# ===========================================================================

def test_rejects_without_writing():
    _settings()
    c = _client()
    bad = [
        {"message": ""},
        {"message": "   \n  "},
        {"message": "x" * 2001},
        {"message": "ok", "lang": "fr"},
        {"message": "ok", "page": "../etc"},
        {"message": "ok", "page": "Landing"},
        {},
    ]
    for body in bad:
        r = c.post("/feedback", json=body)
        assert r.status_code == 422, f"{body} → {r.status_code}"
    assert _lines() == [], "거절한 입력이 파일에 남았다"


def test_honeypot_rejected():
    _settings()
    r = _client().post("/feedback", json={"message": "buy now", "website": "http://spam"})
    assert r.status_code == 400, r.status_code
    assert _lines() == []


def test_valid_submit_written():
    _settings()
    r = _client().post("/feedback", json={"message": "  버튼이 안 보여요  ",
                                          "lang": "ko", "page": "landing"})
    assert r.status_code == 200 and r.json() == {"ok": True}, r.text
    rows = _lines()
    assert len(rows) == 1
    rec = rows[0]
    assert rec["message"] == "버튼이 안 보여요"          # 앞뒤 공백 제거
    assert rec["notion_synced"] is False                  # Notion 설정 없음
    assert len(rec["id"]) == 32 and rec["ts"].endswith("+00:00")


def test_ip_not_stored():
    """수용 기준 8 — 저장하는 칸은 이것뿐이다."""
    _settings()
    _client().post("/feedback", json={"message": "hi"}, headers={"X-Forwarded-For": "1.2.3.4"})
    assert set(_lines()[0]) == {"id", "ts", "message", "lang", "page", "notion_synced"}
    assert "1.2.3.4" not in json.dumps(_lines())


def test_contact_not_stored():
    """연락처 칸은 지웠다(2026-11-03). 예전 페이지가 보내도 저장하지 않는다."""
    _settings()
    r = _client().post("/feedback", json={"message": "hi", "contact": "a@b.c"})
    assert r.status_code == 200
    assert "contact" not in _lines()[0] and "a@b.c" not in json.dumps(_lines())


def test_max_lengths_accepted():
    _settings()
    r = _client().post("/feedback", json={"message": "가" * 2000})
    assert r.status_code == 200, r.text


# ===========================================================================
# 2. Notion 으로 넘기기 (라우터 백그라운드)
# ===========================================================================

def test_notion_success_marks_synced():
    _settings(token="t", parent=FAKE_PAGE)
    sent = []

    async def fake_send(rec, client=None, check_duplicate=False):
        sent.append(rec["id"])
    notion_feedback.send = fake_send
    _client().post("/feedback", json={"message": "hello"})
    rows = _lines()
    assert sent == [rows[0]["id"]]
    assert rows[0]["notion_synced"] is True


def test_notion_failure_still_ok():
    """수용 기준 6 — Notion 이 실패해도 사용자는 200, 줄은 미전송으로 남는다."""
    _settings(token="t", parent=FAKE_PAGE)

    async def boom(rec, client=None, check_duplicate=False):
        raise notion_feedback.NotionError("HTTP 502")
    notion_feedback.send = boom
    r = _client().post("/feedback", json={"message": "hello"})
    assert r.status_code == 200
    assert _lines()[0]["notion_synced"] is False
    assert len(feedback_store.pending()) == 1


def test_unconfigured_skips_notion():
    _settings(token="", parent=FAKE_PAGE)
    called = []

    async def spy(rec, client=None, check_duplicate=False):
        called.append(1)
    notion_feedback.send = spy
    _client().post("/feedback", json={"message": "hello"})
    assert not called


# ===========================================================================
# 3. Notion 요청 형식 (MockTransport)
# ===========================================================================

class FakeNotion:
    def __init__(self, existing_ids=()):
        self.calls = []
        self.existing = set(existing_ids)

    def handler(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content or b"{}")
        self.calls.append((req.method, req.url.path, body, dict(req.headers)))
        if req.url.path == "/v1/databases":
            return httpx.Response(200, json={"id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"})
        if req.url.path.endswith("/query"):
            want = body["filter"]["rich_text"]["equals"]
            return httpx.Response(200, json={"results": [{}] if want in self.existing else []})
        if req.url.path == "/v1/pages":
            return httpx.Response(200, json={"id": "p"})
        return httpx.Response(404, json={"message": "nope"})

    def paths(self):
        return [p for _, p, _, _ in self.calls]


def _run(coro):
    return asyncio.run(coro)


def test_database_created_once_then_reused():
    """수용 기준 7 — 처음에만 만들고 ID 를 파일에 적는다."""
    _settings(token="secret-token", parent=f"https://app.notion.com/p/{FAKE_PAGE}")
    fake = FakeNotion()

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as c:
            for i in range(2):
                await notion_feedback.send(feedback_store.make_record(f"m{i}", "ko", "landing"), client=c)
    _run(go())
    assert fake.paths() == ["/v1/databases", "/v1/pages", "/v1/pages"], fake.paths()
    assert feedback_store.read_text("notion_db_id") == "aaaaaaaabbbbccccddddeeeeeeeeeeee"
    _, _, db_body, headers = fake.calls[0]
    assert db_body["parent"]["page_id"] == FAKE_PAGE
    assert headers["notion-version"] == notion_feedback.NOTION_VERSION
    assert headers["authorization"] == "Bearer secret-token"
    props = fake.calls[1][2]["properties"]
    assert props["내용"]["rich_text"][0]["text"]["content"] == "m0"
    assert props["상태"]["select"]["name"] == "새로움"


def test_configured_db_id_skips_create():
    _settings(token="t", db="ffffffff-ffff-ffff-ffff-ffffffffffff")
    fake = FakeNotion()

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake.handler)) as c:
            await notion_feedback.send(feedback_store.make_record("m", "en", "landing"), client=c)
    _run(go())
    assert fake.paths() == ["/v1/pages"]
    assert fake.calls[0][2]["parent"]["database_id"] == "f" * 32


def test_error_message_has_no_token():
    _settings(token="secret-token", db="f" * 32)

    def deny(req):
        return httpx.Response(401, json={"message": "API token is invalid."})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(deny)) as c:
            await notion_feedback.send(feedback_store.make_record("m", "ko", "landing"), client=c)
    try:
        _run(go())
    except notion_feedback.NotionError as e:
        assert "401" in str(e) and "secret-token" not in str(e), str(e)
    else:
        raise AssertionError("401 인데 예외가 없다")


def test_normalize_id():
    assert notion_feedback.normalize_id(f"https://app.notion.com/p/{FAKE_PAGE}") == FAKE_PAGE
    assert notion_feedback.normalize_id("01234567-89ab-cdef-0123-456789abcdef") == FAKE_PAGE
    assert notion_feedback.normalize_id("not an id") == ""
    assert notion_feedback.normalize_id("") == ""


def test_title_truncated():
    assert notion_feedback.title_of("짧음") == "짧음"
    t = notion_feedback.title_of("가" * 100)
    assert len(t) == 60 and t.endswith("…")
    assert notion_feedback.title_of("줄\n바꿈   여러   칸") == "줄 바꿈 여러 칸"


# ===========================================================================
# 4. 재전송 스크립트 — 여러 번 돌려도 중복이 없다
# ===========================================================================

def test_sync_is_idempotent():
    _settings(token="t", db="f" * 32)
    a = feedback_store.make_record("이미 보냄", "ko", "landing")
    b = feedback_store.make_record("아직", "ko", "landing")
    feedback_store.append(a); feedback_store.append(b)
    fake = FakeNotion(existing_ids={a["id"]})

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import feedback_sync
    real = httpx.AsyncClient
    feedback_sync.httpx = SimpleNamespace(AsyncClient=lambda: real(transport=httpx.MockTransport(fake.handler)))
    try:
        assert _run(feedback_sync.main(dry=False)) == 0
        assert fake.paths().count("/v1/pages") == 1, fake.paths()   # b 만 보냈다
        assert feedback_store.pending() == []
        n = len(fake.calls)
        assert _run(feedback_sync.main(dry=False)) == 0
        assert len(fake.calls) == n, "두 번째 실행이 Notion 을 불렀다"
    finally:
        feedback_sync.httpx = httpx


# ===========================================================================
# 5. 파일 — 깨진 줄 보존, 동시 쓰기
# ===========================================================================

def test_corrupt_line_survives_rewrite():
    r = feedback_store.make_record("m", "ko", "landing")
    feedback_store.append(r)
    p = feedback_store.feedback_dir() / "feedback.jsonl"
    with open(p, "a", encoding="utf-8") as fh:
        fh.write("{not json\n")
    assert feedback_store.mark_synced({r["id"]}) == 1
    text = p.read_text(encoding="utf-8")
    assert "{not json" in text and '"notion_synced": true' in text


def test_concurrent_appends():
    def w(i):
        for j in range(25):
            feedback_store.append(feedback_store.make_record(f"{i}-{j}", "ko", "landing"))
    ts = [threading.Thread(target=w, args=(i,)) for i in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    rows = _lines()
    assert len(rows) == 100 and len({r["id"] for r in rows}) == 100


# ===========================================================================
# 6. 배포 설정 — 바깥에 여는 경로는 하나, 속도·크기 제한이 붙어 있다
# ===========================================================================

def test_nginx_template_limits_feedback():
    conf = (Path(__file__).resolve().parents[1] / "deploy" / "config" / "nginx.conf.in").read_text()
    assert "limit_req_zone" in conf and "zone=feedback" in conf
    block = conf.split("location = /api/feedback", 1)[1].split("\n        }", 1)[0]
    for need in ("limit_req zone=feedback", "limit_req_status 429", "client_max_body_size",
                 "proxy_pass http://127.0.0.1:@API_PORT@/feedback"):
        assert need in block, f"{need} 없음"
    assert "location /api/" not in conf, "게이트웨이 전체를 여는 블록이 있다"


def test_landing_has_button_and_dialog():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import generate_landing as g
    out = Path(tempfile.mkdtemp(prefix="copal_landing_")) / "index.html"
    saved = g.OUT
    g.OUT = out
    try:
        g.build()   # 글리프 검사도 여기서 함께 돈다
    finally:
        g.OUT = saved
    doc = out.read_text(encoding="utf-8")
    assert 'class="fbtn"' in doc and 'class="fdlg"' in doc
    assert "fetch('/api/feedback'" in doc
    assert 'name="website"' in doc and 'tabindex="-1"' in doc
    assert 'name="contact"' not in doc and "[name=contact]" not in doc
    assert doc.index('class="vbtn"') < doc.index('class="fbtn"') < doc.index('class="lang"')


if __name__ == "__main__":
    print("=" * 60)
    print("랜딩 피드백 → 파일 + Notion")
    print("=" * 60)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and name != "test":
            test(name.replace("test_", ""), fn)
    print("=" * 60)
    print(f"{PASS}/{PASS + FAIL} PASSED")
    sys.exit(1 if FAIL else 0)

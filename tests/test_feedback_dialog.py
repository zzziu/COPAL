"""이용 화면 피드백 버튼 (2026-11-09).

랜딩에만 있던 피드백을 Apps·Builder·Insight·About 의 상단 바에 넣었다.
Streamlit 화면은 AppTest 로 실제로 돌려 본다. 게이트웨이 호출은 가짜 클라이언트로
바꾼다 — 실제 저장 경로(/feedback → 파일 → Notion)는 tests/test_feedback.py 가 본다.
"""
import re
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from streamlit.testing.v1 import AppTest  # noqa: E402

import web.components.feedback_dialog as fd  # noqa: E402

PASS = FAIL = 0
CALLS: list[tuple] = []


class FakeClient:
    def __init__(self, ok=True):
        self.ok = ok

    def submit_feedback(self, message, lang, page):
        CALLS.append((message, lang, page))
        return {"ok": True} if self.ok else {"status": "error", "error": "down"}


# AppTest 는 아래 함수들의 소스만 떼어 스크립트로 돌린다 — 바깥 이름을 참조하면 안 된다.
def _app_builder():
    from web.components.feedback_dialog import render_feedback_button
    render_feedback_button("builder")


def _app_main():
    from web.components.feedback_dialog import render_feedback_button
    render_feedback_button("app")


def _app_top_nav_about():
    from web.components.top_nav import render_top_nav
    render_top_nav("about")


def run(script, ok=True, lang=None):
    CALLS.clear()
    patch = mock.patch.object(fd, "get_api_client", lambda: FakeClient(ok))
    patch.start()
    at = AppTest.from_function(script, default_timeout=30)
    if lang:
        at.session_state["ui_lang"] = lang
    return at.run(), patch


def open_and_type(at, key, text):
    at.button(key=key).click().run()
    at.text_area(key="_fb_msg_0").input(text).run()
    return at


def test(name, fn):
    global PASS, FAIL
    try:
        fn(); print(f"  ✓ {name}"); PASS += 1
    except Exception as e:
        print(f"  ✗ {name}: {type(e).__name__}: {e}"); FAIL += 1
    finally:
        mock.patch.stopall()


def test_button_closed_by_default():
    at, _ = run(_app_builder)
    assert [b.label for b in at.button] == ["피드백"]
    assert not at.text_area, "누르기 전에는 창이 없어야 한다"
    assert not at.exception


def test_send_records_page_and_lang():
    at, _ = run(_app_builder)
    open_and_type(at, "fb_btn_builder", "  Builder 결과가 이상해요  ")
    at.button(key="_fb_send").click().run()
    assert CALLS == [("Builder 결과가 이상해요", "ko", "builder")], CALLS
    assert "_fb_open" not in at.session_state, "보낸 뒤 창이 닫혀야 한다"
    assert [t.value for t in at.toast] == ["의견을 보내 주셔서 고맙습니다."]
    assert not at.exception


def test_main_page_saved_as_apps():
    at, _ = run(_app_main)
    open_and_type(at, "fb_btn_app", "메인 화면 의견")
    at.button(key="_fb_send").click().run()
    assert CALLS and CALLS[0][2] == "apps", CALLS


def test_empty_message_not_sent():
    at, _ = run(_app_builder)
    at.button(key="fb_btn_builder").click().run()
    at.text_area(key="_fb_msg_0").input("   ").run()
    at.button(key="_fb_send").click().run()
    assert CALLS == []
    assert [w.value for w in at.warning] == ["내용을 입력하세요."]
    assert at.session_state["_fb_open"], "빈 내용이면 창이 열린 채로 남아야 한다"


def test_cooldown_blocks_second_send():
    # 서버 쪽 호출이라 nginx 의 1분 5건 제한을 거치지 않는다 — 앱에서 막아야 한다
    at, _ = run(_app_builder)
    open_and_type(at, "fb_btn_builder", "첫 번째")
    at.button(key="_fb_send").click().run()
    at.button(key="fb_btn_builder").click().run()
    at.text_area(key="_fb_msg_1").input("두 번째").run()   # 보낸 뒤 키가 바뀌어 칸이 비어 있다
    at.button(key="_fb_send").click().run()
    assert [c[0] for c in CALLS] == ["첫 번째"], CALLS
    assert [w.value for w in at.warning] == ["방금 보내셨습니다. 잠시 뒤에 다시 보내 주세요."]


def test_failure_keeps_text_and_window():
    at, _ = run(_app_builder, ok=False)
    open_and_type(at, "fb_btn_builder", "실패해도 남아야 한다")
    at.button(key="_fb_send").click().run()
    assert [e.value for e in at.error] == ["보내지 못했습니다. 잠시 뒤에 다시 시도해 주세요."]
    assert at.session_state["_fb_open"]
    assert at.text_area(key="_fb_msg_0").value == "실패해도 남아야 한다", "쓴 글을 잃으면 안 된다"
    assert "_fb_last" not in at.session_state, "실패는 대기 시간을 걸지 않는다"


def test_close_button():
    at, _ = run(_app_builder)
    at.button(key="fb_btn_builder").click().run()
    at.button(key="_fb_cancel").click().run()
    assert "_fb_open" not in at.session_state
    assert not at.text_area and CALLS == []


def test_english():
    at, _ = run(_app_builder, lang="en")
    assert [b.label for b in at.button] == ["Feedback"]
    open_and_type(at, "fb_btn_builder", "Results look wrong")
    at.button(key="_fb_send").click().run()
    assert CALLS == [("Results look wrong", "en", "builder")]
    assert [t.value for t in at.toast] == ["Thank you for your feedback."]


def test_top_nav_has_button():
    # 네 화면이 공유하는 상단 바에 실제로 붙었는지 — 화면 이름이 키와 page 로 이어진다
    at, _ = run(_app_top_nav_about)
    labels = [b.label for b in at.button]
    assert labels == ["피드백", "KO", "EN"], labels
    open_and_type(at, "fb_btn_about", "About 의견")
    at.button(key="_fb_send").click().run()
    assert CALLS and CALLS[0][2] == "about", CALLS


def test_all_pages_call_top_nav():
    root = Path(__file__).resolve().parents[1] / "web"
    called = set()
    for f in [root / "app.py", *sorted((root / "pages").glob("*.py"))]:
        called |= set(re.findall(r'render_top_nav\(current="(\w+)"\)', f.read_text("utf-8")))
    assert called == set(fd.PAGE_NAMES), f"상단 바를 쓰는 화면 {called} ↔ PAGE_NAMES {set(fd.PAGE_NAMES)}"


def test_values_match_gateway():
    from gateway.routers import feedback as router
    assert fd.MAX_MESSAGE == router.MAX_MESSAGE
    pattern = router.FeedbackIn.model_fields["page"].metadata
    rx = next(m.pattern for m in pattern if hasattr(m, "pattern"))
    for page in fd.PAGE_NAMES.values():
        assert re.fullmatch(rx, page), f"{page} 는 게이트웨이가 거절한다"


def test_api_client_posts_to_feedback():
    from web.api_client import CopalApiClient

    resp = mock.Mock(status_code=200)
    resp.json.return_value = {"ok": True}
    with mock.patch("web.api_client.requests.request", return_value=resp) as req:
        out = CopalApiClient(base_url="http://gw").submit_feedback("내용", "ko", "builder")
    method, url = req.call_args.args
    assert (method, url) == ("POST", "http://gw/feedback")
    assert req.call_args.kwargs["json"] == {"message": "내용", "lang": "ko", "page": "builder"}
    assert out == {"ok": True}


if __name__ == "__main__":
    print("=" * 60)
    print("이용 화면 피드백 버튼")
    print("=" * 60)
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and name != "test":
            test(name.replace("test_", ""), fn)
    print("=" * 60)
    print(f"{PASS}/{PASS + FAIL} PASSED")
    sys.exit(1 if FAIL else 0)

"""이용 화면의 피드백 버튼 — 랜딩의 피드백 버튼과 같은 게이트웨이 /feedback 으로 보낸다.

랜딩은 브라우저가 nginx 의 /api/feedback 으로 보내고 거기서 1분 5건 제한을 받는다.
여기서는 Streamlit 서버가 게이트웨이를 직접 부르므로 그 제한을 거치지 않는다.
그래서 같은 세션에서 연달아 보내는 것을 앱에서 막는다(_COOLDOWN).

저장되는 것은 내용·언어·보낸 화면(page)·시각뿐이다(gateway/feedback_store.make_record).
"""
from __future__ import annotations

import time

import streamlit as st

from web.api_client import get_api_client

MAX_MESSAGE = 2000  # gateway/routers/feedback.py 의 MAX_MESSAGE 와 같아야 한다
_COOLDOWN = 30      # 초

# render_top_nav 의 current → 저장할 page 값 (게이트웨이 패턴 ^[a-z][a-z0-9_-]{0,39}$)
PAGE_NAMES = {"app": "apps", "builder": "builder", "insight": "insight", "about": "about"}

_T = {
    "ko": {
        "button": "피드백",
        "title": "의견 보내기",
        "label": "내용",
        "placeholder": "불편한 점, 원하는 기능, 틀린 결과 등 무엇이든 적어 주세요.",
        "note": "이름·연락처는 받지 않습니다. 어느 화면에서 보냈는지만 함께 저장됩니다.",
        "cancel": "닫기",
        "send": "보내기",
        "empty": "내용을 입력하세요.",
        "wait": "방금 보내셨습니다. 잠시 뒤에 다시 보내 주세요.",
        "fail": "보내지 못했습니다. 잠시 뒤에 다시 시도해 주세요.",
        "thanks": "의견을 보내 주셔서 고맙습니다.",
    },
    "en": {
        "button": "Feedback",
        "title": "Send feedback",
        "label": "Message",
        "placeholder": "Anything: problems, features you want, results that look wrong.",
        "note": "We don't ask for your name or contact. Only the screen you sent it from is stored with it.",
        "cancel": "Close",
        "send": "Send",
        "empty": "Please enter a message.",
        "wait": "You just sent one. Please wait a moment before sending another.",
        "fail": "Could not send. Please try again shortly.",
        "thanks": "Thank you for your feedback.",
    },
}


def _lang() -> str:
    return "en" if st.session_state.get("ui_lang") == "en" else "ko"


def _t(key: str) -> str:
    return _T[_lang()][key]


def _close() -> None:
    st.session_state.pop("_fb_open", None)


def _body(page: str) -> None:
    # 보낸 뒤 입력칸을 비우려면 키를 바꾼다 — 만들어진 위젯의 값을 직접 지우면 Streamlit 이 막는다.
    n = st.session_state.get("_fb_n", 0)
    msg = st.text_area(_t("label"), key=f"_fb_msg_{n}", max_chars=MAX_MESSAGE, height=160,
                       placeholder=_t("placeholder"))
    st.caption(_t("note"))

    c_cancel, c_send = st.columns(2)
    if c_cancel.button(_t("cancel"), key="_fb_cancel", use_container_width=True):
        _close()
        st.rerun()
    if c_send.button(_t("send"), key="_fb_send", type="primary", use_container_width=True):
        text = (msg or "").strip()
        if not text:
            st.warning(_t("empty"))
            return
        if time.time() - st.session_state.get("_fb_last", 0.0) < _COOLDOWN:
            st.warning(_t("wait"))
            return
        res = get_api_client().submit_feedback(text, _lang(), page)
        if not res.get("ok"):
            st.error(_t("fail"))
            return
        st.session_state._fb_last = time.time()
        st.session_state._fb_n = n + 1
        st.session_state._fb_sent = True
        _close()
        st.rerun()


def render_feedback_button(current: str) -> None:
    """상단 바에 넣는 피드백 버튼. current 는 render_top_nav 의 화면 이름."""
    page = PAGE_NAMES.get(current, current)

    if st.session_state.pop("_fb_sent", False):
        st.toast(_t("thanks"))

    if st.button(_t("button"), key=f"fb_btn_{current}", use_container_width=True):
        st.session_state._fb_open = True

    # 열림 상태를 세션에 두고 매 실행 다시 연다. 분석 중에는 화면이 계속 다시 그려지므로
    # 버튼 클릭 한 번에만 기대면 창이 바로 닫힌다(2026-06-16 중단 확인 창과 같은 문제).
    if st.session_state.get("_fb_open"):
        st.dialog(_t("title"), on_dismiss=_close)(_body)(page)

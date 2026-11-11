"""상단 유틸리티 바 — 모든 페이지가 공유한다.

원래는 페이지 탭 4개 + 리소스 배지 + 언어 토글이었는데, 페이지 탭은
사이드바의 st.navigation 이 이미 같은 4개를 보여주고 있어 두 벌이었다.
탭을 걷어내고 중복이 없는 것(리소스·언어)만 남겼다.
2026-11-09 피드백 버튼을 더했다 — 랜딩에만 있고 이용 화면에는 없었다.

주의: 걷어낸 탭에는 "분석 중 이동 시 확인" 가드(_pending_nav_target)가
붙어 있었다. 다만 사이드바 네비게이션은 처음부터 그 가드를 우회했으므로
가드는 이미 반쪽이었고, 지금은 일관되게 없다. 실행 중 중단은 본문의
"분석 중단하고 처음으로" 버튼이 그대로 담당한다.
"""
import streamlit as st

from web.components.feedback_dialog import render_feedback_button
from web.components.resource_bar import render_resource_badges


def render_top_nav(current: str) -> None:
    """리소스 배지 + 피드백 + 언어 토글.

    Args:
        current: "app" | "builder" | "insight" | "about"
                 피드백을 어느 화면에서 보냈는지 남기는 데 쓴다.
    """
    col_monitor, col_fb, col_ko, col_en = st.columns([7, 1.1, 0.7, 0.7])

    with col_monitor:
        render_resource_badges()

    with col_fb:
        render_feedback_button(current)

    if "ui_lang" not in st.session_state:
        st.session_state.ui_lang = "ko"

    with col_ko:
        if st.button("KO",
                     type="primary" if st.session_state.ui_lang == "ko" else "secondary",
                     use_container_width=True,
                     key=f"lang_ko_{current}"):
            st.session_state.ui_lang = "ko"
            st.rerun()

    with col_en:
        if st.button("EN",
                     type="primary" if st.session_state.ui_lang == "en" else "secondary",
                     use_container_width=True,
                     key=f"lang_en_{current}"):
            st.session_state.ui_lang = "en"
            st.rerun()

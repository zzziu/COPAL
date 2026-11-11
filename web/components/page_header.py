"""페이지 헤더 — 세 작업 페이지가 공유한다.

Builder / Insight 가 쓰던 다크 패널 형태를 컴포넌트로 뽑았다. 세 페이지가
같은 코드를 쓰므로 한 곳만 고치면 전부 따라온다.
"""
import streamlit as st


def render_page_header(icon: str, title: str, subtitle: str) -> None:
    """다크 패널 — 아이콘 + 제목 + 영문 부제(대문자 자간).

    Builder(copal_builder._render_header)와 같은 값이라 세 페이지가
    한 줄로 맞는다.
    """
    st.markdown(
        f"""
        <div style="
            padding: 16px 24px;
            background: linear-gradient(135deg, #1a1a1a, #2a2a2a);
            border-radius: 12px;
            margin-bottom: 8px;
        ">
            <h1 style="color:#e0e0e0; margin:0; font-size:28px; font-weight:800;">
                {icon} {title}
            </h1>
            <p style="color:#888; margin:4px 0 0; font-size:12px;
                      text-transform:uppercase; letter-spacing:2px;">
                {subtitle}
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

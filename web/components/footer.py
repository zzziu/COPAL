"""앱 공통 테마: 왼쪽 위 로고, 헤더, 전역 CSS"""
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import streamlit as st
import streamlit.components.v1 as components

from web.config import get_web_settings


_STATIC_DIR = Path(__file__).parent.parent / "static"
_LOGO_FIX_KEY = "copal_logo_same_tab"


def get_logo_path() -> Path | None:
    """앱 왼쪽 위 COPAL 로고 (334×178 틀)"""
    svg = _STATIC_DIR / "copal_logo.svg"
    return svg if svg.exists() else None


def _landing_link() -> str | None:
    """로고를 눌렀을 때 갈 곳. 절대 URL 이어야 한다.

    st.logo(link=) 는 외부 링크만 받는다. 상대 경로 "/" 를 주면
    StreamlitAPIException("the link param supports external links only")
    이 난다. 그래서 브라우저가 보고 있는 주소에서 origin 을 떼어 붙인다.

    settings.landing_url 이 이미 http(s) 로 시작하면 그대로 쓴다.
    origin 을 못 구하면 None — 로고는 그냥 링크 없이 그려진다.
    """
    target = get_web_settings().landing_url
    if target.startswith(("http://", "https://")):
        return target
    try:
        parts = urlsplit(st.context.url or "")
    except Exception:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    return urljoin(f"{parts.scheme}://{parts.netloc}", target)


def _force_same_tab_logo() -> None:
    """로고를 같은 탭에서 열리게 한다.

    st.logo 는 링크를 외부로 보고 target="_blank" 를 강제한다(1.61 기준
    이를 끄는 인자가 없다). 사이트 안의 홈으로 가는 링크가 새 탭을 여는
    건 어색하므로 부모 문서에서 그 속성만 지운다.

    st.markdown 으로는 안 된다 — innerHTML 로 넣은 <script> 는 실행되지
    않는다(HTML 명세). 그래서 컴포넌트 iframe 을 쓴다. 이 iframe 은
    높이 0 이고, 본문 흐름에서 자리를 차지하지 않도록 _THEME_CSS 가
    감춘다(빈 칸 하나가 flex gap 을 먹는 것을 이미 겪었다).

    Streamlit 은 상호작용마다 헤더를 다시 그리므로 MutationObserver 로
    계속 다시 적용한다.
    """
    # 키를 준 컨테이너는 .st-key-<key> 클래스를 얻는다. iframe 자체에는
    # 붙잡을 만한 표시가 없어(height 속성도 없다) 이 방법으로 지목한다.
    with st.container(key=_LOGO_FIX_KEY):
        components.html(
            """<script>
        (function () {
          var doc;
          try { doc = window.parent && window.parent.document; } catch (e) { return; }
          if (!doc) return;
          function fix() {
            var a = doc.querySelector('a[data-testid="stLogoLink"]');
            if (a && a.getAttribute('target')) {
              a.removeAttribute('target');
              a.removeAttribute('rel');
            }
          }
          fix();
          var host = doc.querySelector('header') || doc.body;
          try { new MutationObserver(fix).observe(host, {childList: true, subtree: true}); }
          catch (e) { setInterval(fix, 1000); }
        })();
            </script>""",
            height=0,
        )


def apply_sidebar_theme() -> None:
    """사이드바 테마 + 헤더바 적용

    모든 페이지에서 호출하여 일관된 스타일을 적용합니다.
    st.set_page_config() 직후에 호출하세요.
    """
    logo = get_logo_path()
    if logo:
        # 로고 설정이 실패해도 아래 테마 CSS 는 반드시 주입되어야 한다.
        # st.logo 가 예외를 던지면서 CSS 주입을 통째로 건너뛰어 페이지가
        # 깨진 적이 있다 — 부수적인 요소가 본체를 죽이면 안 된다.
        try:
            st.logo(str(logo), size="large", link=_landing_link())
        except Exception:
            try:
                st.logo(str(logo), size="large")
            except Exception:
                pass

    st.markdown(_THEME_CSS, unsafe_allow_html=True)

    if logo:
        _force_same_tab_logo()


_THEME_CSS = """<style>
/* ============================================
   COPAL — Global Design System
   Grayscale Only
   ============================================ */

/* === Accessibility === */
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
        animation-duration: 0.01ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.01ms !important;
        scroll-behavior: auto !important;
    }
}

/* ========== MAIN CONTENT AREA ========== */
.stApp {
    background: #f5f5f5 !important;
}
.stApp > header + div > div > div > div > section > div {
    max-width: 1200px;
}

/* Remove default Streamlit padding bloat */
.block-container {
    padding-top: 2rem !important;
    padding-bottom: 2rem !important;
}

/* ========== TYPOGRAPHY ========== */
.stMarkdown h1, .stMarkdown h2, .stMarkdown h3 {
    text-wrap: balance;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    letter-spacing: -0.02em;
}
.stMarkdown h2 {
    font-size: 1.35rem !important;
    font-weight: 700 !important;
    color: #1a1a1a !important;
    padding-bottom: 8px;
    border-bottom: 2px solid #333;
    margin-bottom: 16px !important;
    display: inline-block;
}
[data-testid="stMetricValue"] {
    font-variant-numeric: tabular-nums;
    font-weight: 800 !important;
    color: #1a1a1a !important;
}
[data-testid="stMetricLabel"] p {
    font-weight: 600 !important;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    font-size: 0.7rem !important;
    color: #666 !important;
}

/* ========== CARD CONTAINERS ========== */
/* Wrap all major sections in elevated cards */
[data-testid="stVerticalBlock"] > [data-testid="stVerticalBlock"] {
    background: #ffffff;
    border-radius: 16px;
    padding: 24px !important;
    border: 1px solid rgba(0,0,0,0.06);
    box-shadow: 0 1px 3px rgba(0,0,0,0.04), 0 4px 12px rgba(0,0,0,0.03);
    margin-bottom: 12px;
}

/* ========== BUTTONS ========== */
.stButton > button {
    border-radius: 12px !important;
    font-weight: 600 !important;
    font-size: 14px !important;
    padding: 8px 20px !important;
    transition: transform 150ms cubic-bezier(0.4,0,0.2,1),
                box-shadow 150ms cubic-bezier(0.4,0,0.2,1) !important;
    border: 1.5px solid #ddd !important;
    letter-spacing: 0.01em;
    /* Prevent label wrapping on narrow viewports — clip with ellipsis instead */
    white-space: nowrap !important;
    overflow: hidden;
    text-overflow: ellipsis;
}
.stButton > button:hover {
    transform: translateY(-2px) !important;
    box-shadow: 0 6px 20px rgba(0,0,0,0.1) !important;
}
.stButton > button:active {
    transform: translateY(0) !important;
}
/* Primary CTA button */
.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #333 0%, #444 100%) !important;
    border: none !important;
    color: white !important;
    font-weight: 700 !important;
    padding: 10px 24px !important;
    font-size: 15px !important;
    box-shadow: 0 2px 8px rgba(0,0,0,0.15) !important;
}
.stButton > button[kind="primary"]:hover {
    background: linear-gradient(135deg, #222 0%, #333 100%) !important;
    box-shadow: 0 6px 24px rgba(0,0,0,0.2) !important;
}

/* ========== TABS — Pill Style ========== */
.stTabs [data-baseweb="tab-list"] {
    gap: 4px !important;
    background: #f0f0f0;
    border-radius: 12px;
    padding: 4px;
    border-bottom: none !important;
}
.stTabs [data-baseweb="tab"] {
    border-radius: 10px !important;
    font-weight: 600 !important;
    font-size: 13px !important;
    padding: 8px 16px !important;
    border-bottom: none !important;
    color: #666 !important;
    background: transparent !important;
    transition: all 150ms ease !important;
}
.stTabs [data-baseweb="tab"]:hover {
    background: rgba(0,0,0,0.05) !important;
    color: #1a1a1a !important;
}
.stTabs [aria-selected="true"] {
    background: white !important;
    color: #1a1a1a !important;
    box-shadow: 0 2px 8px rgba(0,0,0,0.08) !important;
}
/* Hide default tab indicator line */
.stTabs [data-baseweb="tab-highlight"] {
    display: none !important;
}
.stTabs [data-baseweb="tab-border"] {
    display: none !important;
}

/* ========== EXPANDERS — Modern Accordion ========== */
.streamlit-expanderHeader {
    font-weight: 600 !important;
    font-size: 14px !important;
    border-radius: 12px !important;
    background: #f8f8f8 !important;
    border: 1px solid #e5e5e5 !important;
    padding: 12px 16px !important;
    transition: background 150ms ease !important;
}
.streamlit-expanderHeader:hover {
    background: #f0f0f0 !important;
}
details[open] .streamlit-expanderHeader {
    border-bottom-left-radius: 0 !important;
    border-bottom-right-radius: 0 !important;
    border-bottom-color: transparent !important;
    background: #efefef !important;
}
.streamlit-expanderContent {
    border: 1px solid #e5e5e5 !important;
    border-top: none !important;
    border-radius: 0 0 12px 12px !important;
    padding: 16px !important;
    background: white !important;
    color: #1a1a1a !important;
}
/* Expander body text fallback — narrow scope only.
   Earlier broader rule on stVerticalBlock cascaded into dark-background
   components (reasoning log panel, top_nav buttons, code blocks) and
   forced their text to #1a1a1a, making them unreadable. Keep this
   restricted to .streamlit-expanderContent which is unambiguously
   light-background. */
.streamlit-expanderContent,
.streamlit-expanderContent p,
.streamlit-expanderContent li,
.streamlit-expanderContent span {
    color: #1a1a1a;
}

/* ========== PROGRESS BAR ========== */
.stProgress > div > div > div > div {
    background: linear-gradient(90deg, #333 0%, #555 60%, #444 100%) !important;
    border-radius: 8px !important;
}
.stProgress > div > div {
    background: #e0e0e0 !important;
    border-radius: 8px !important;
    height: 8px !important;
}

/* ========== METRIC CARDS ========== */
[data-testid="stMetric"] {
    background: linear-gradient(135deg, #f8f8f8 0%, #f0f0f0 100%) !important;
    border: 1px solid #e0e0e0 !important;
    border-radius: 14px !important;
    padding: 16px 20px !important;
    transition: transform 150ms ease, box-shadow 150ms ease;
}
[data-testid="stMetric"]:hover {
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(0,0,0,0.06);
}

/* ========== TEXT INPUTS — Force light scheme regardless of Streamlit theme
   Reason: Streamlit dark theme sets default input text color to white. We
   force `background: white`, but if `color` is unset the user types white
   text on white — invisible. Lock both background and text color. */
.stTextArea textarea,
.stTextInput input,
[data-testid="stChatInput"] textarea,
[data-testid="stChatInput"] input {
    border-radius: 14px !important;
    border: 2px solid #ddd !important;
    padding: 14px 18px !important;
    font-size: 14px !important;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
    background: white !important;
    color: #1a1a1a !important;
    -webkit-text-fill-color: #1a1a1a !important;  /* Safari/Chrome force */
    transition: border-color 150ms ease, box-shadow 150ms ease !important;
    line-height: 1.6 !important;
}
.stTextArea textarea:focus,
.stTextInput input:focus,
[data-testid="stChatInput"] textarea:focus,
[data-testid="stChatInput"] input:focus {
    border-color: #333 !important;
    box-shadow: 0 0 0 4px rgba(0,0,0,0.06) !important;
}
.stTextArea textarea::placeholder,
.stTextInput input::placeholder,
[data-testid="stChatInput"] textarea::placeholder,
[data-testid="stChatInput"] input::placeholder {
    color: #999 !important;
    -webkit-text-fill-color: #999 !important;
}

/* ========== INFO/WARNING/ERROR ========== */
.stAlert {
    border-radius: 14px !important;
    border-left: 4px solid !important;
}

/* ========== DIVIDERS ========== */
hr {
    border: none !important;
    height: 1px !important;
    background: linear-gradient(90deg, transparent, #ccc, transparent) !important;
    margin: 20px 0 !important;
}

/* ========== SIDEBAR ========== */
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] > div {
    background: linear-gradient(180deg, #1a1a1a 0%, #111 100%) !important;
}
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] .stMarkdown {
    color: #e0e0e0 !important;
}
section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {
    color: #888 !important;
}
section[data-testid="stSidebar"] a {
    color: #ccc !important;
}
section[data-testid="stSidebar"] hr {
    border-color: rgba(255,255,255,0.1) !important;
}
section[data-testid="stSidebar"] .stButton > button {
    background: rgba(255,255,255,0.08) !important;
    border-color: rgba(255,255,255,0.15) !important;
    color: #e0e0e0 !important;
}
section[data-testid="stSidebar"] .stButton > button:hover {
    background: rgba(255,255,255,0.15) !important;
}
/* Sidebar code block */
section[data-testid="stSidebar"] .stCodeBlock {
    background: rgba(0,0,0,0.3) !important;
}

/* ========== SIDEBAR LOGO ========== */
[data-testid="stSidebarHeader"] {
    display: flex;
    flex-direction: column;
    align-items: center !important;
}
[data-testid="stSidebarHeader"] > a,
[data-testid="stSidebarHeader"] > div {
    display: flex;
    justify-content: center;
    width: 100%;
}
[data-testid="stSidebarHeader"] img {
    display: block;
    margin: 0 auto !important;
    filter: brightness(0) invert(1) !important;
    opacity: 0.9;
}

/* ========== HEADER BAR ========== */
[data-testid="stHeader"] {
    background: linear-gradient(135deg, #1a1a1a, #111) !important;
    border-bottom: 1px solid rgba(255,255,255,0.08);
}
@keyframes wipe-in {
    from { clip-path: inset(0 100% 0 0); }
    to   { clip-path: inset(0 0 0 0); }
}
[data-testid="stHeader"]::after {
    content: "\U0001F52C  COPAL: AI Co-Scientist for Biology";
    position: absolute;
    left: 0;
    right: 0;
    top: 50%;
    transform: translateY(-50%);
    text-align: center;
    font-size: 18px;
    font-weight: 700;
    color: #e0e0e0;
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    pointer-events: none;
    letter-spacing: -0.01em;
    animation: wipe-in 0.8s ease-out both;
}
/* Make deploy button visible on dark header */
[data-testid="stHeader"] button {
    color: #e0e0e0 !important;
}
[data-testid="stHeader"] [data-testid="stToolbar"] {
    color: #e0e0e0 !important;
}

/* ========== SIDEBAR COLLAPSE/EXPAND BUTTONS — White on dark ==========
   When the sidebar is collapsed, Streamlit shows an "expand" chevron in the
   top-left of the main area. When open, there's a "collapse" chevron inside
   the sidebar header. Both sit on dark backgrounds in our theme — force the
   icon and button to white so they're visible. */
[data-testid="stSidebarCollapsedControl"],
[data-testid="stSidebarCollapsedControl"] button,
[data-testid="stSidebarCollapsedControl"] svg,
[data-testid="collapsedControl"],
[data-testid="collapsedControl"] button,
[data-testid="collapsedControl"] svg {
    color: #ffffff !important;
    fill: #ffffff !important;
    stroke: #ffffff !important;
    opacity: 1 !important;
}
[data-testid="stSidebarCollapsedControl"] button:hover,
[data-testid="collapsedControl"] button:hover {
    background: rgba(255,255,255,0.12) !important;
}
/* Sidebar header collapse button (when sidebar is open) */
[data-testid="stSidebarHeader"] button,
[data-testid="stSidebarHeader"] button svg {
    color: #ffffff !important;
    fill: #ffffff !important;
}
/* Streamlit 1.5x newer selector */
button[kind="headerNoPadding"],
button[kind="headerNoPadding"] svg {
    color: #ffffff !important;
    fill: #ffffff !important;
}
/* Streamlit 1.61+ renamed the collapsed-sidebar control to
   stExpandSidebarButton and moved it inside the header toolbar. The selectors
   above target testids that no longer exist, so the button was left at its
   default colour — and that default is a *prop*, not inherited CSS:
   the icon is rendered with color={theme.colors.fadedText60}, which resolves
   to the light theme's bodyText (#31333F). Against our forced dark header
   (#1a1a1a) that is 1.39:1 contrast — invisible. Once a user collapsed the
   sidebar there was no visible way back.
   The icon is a Material *font glyph* (data-testid="stIconMaterial"), not an
   SVG, so the `svg` selectors above miss it too — it must be targeted by
   colour on the element itself. */
[data-testid="stExpandSidebarButton"],
[data-testid="stExpandSidebarButton"] button,
[data-testid="stExpandSidebarButton"] svg,
[data-testid="stExpandSidebarButton"] [data-testid="stIconMaterial"],
[data-testid="stExpandSidebarButton"] span {
    color: #ffffff !important;
    fill: #ffffff !important;
    opacity: 1 !important;
}
/* No chip, no border — the white glyph alone carries it (17.4:1 on the dark
   header). A resting background was tried first as insurance and removed once
   the colour fix was confirmed to work; keep only a faint hover so the icon
   still reads as clickable. */
[data-testid="stExpandSidebarButton"] {
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
}
[data-testid="stExpandSidebarButton"]:hover {
    background: rgba(255,255,255,0.12) !important;
    border-radius: 6px !important;
}

/* ══════════════════════════════════════════════════════════════════════
   랜딩 디자인 시스템 이식 (scripts/generate_landing.py 와 같은 토큰)

   기존 규칙 뒤에 덧붙여 순서로 이긴다. 위쪽 421 줄은 손대지 않아서
   문제가 생기면 이 블록만 들어내면 원래대로 돌아온다.
   ══════════════════════════════════════════════════════════════════ */

/* 폰트. 경로를 상대로 쓰는 이유: 개발은 baseUrlPath=app 이라 실제 주소가
   /app/app/static/… 이고 라이브는 /app/static/… 이다. 페이지가 /app/ 이나
   / 아래에 있으므로 상대 경로면 양쪽 다 맞는다.
   원본 가변 폰트를 쓴다 — 에이전트가 만드는 결과 텍스트는 임의의
   한글이라 어떤 글자가 필요할지 미리 알 수 없다. 랜딩도 같은 파일이다. */
@font-face {
    font-family: "Pretendard";
    src: url("app/static/fonts/PretendardVariable.woff2") format("woff2");
    font-weight: 100 900;
    font-display: swap;
}

:root {
    --ink: #1a1a1a;
    --muted: #666;
    --faint: #999;
    --line: #e0e0e0;
    --bg: #f5f5f5;
    --card: #ffffff;
    --accent: #1c605a;
    --accent-light: #7ab4ac;
    --ease-out: cubic-bezier(0.22, 1, 0.36, 1);
    --ease-std: cubic-bezier(0.4, 0, 0.2, 1);
}

html, body, .stApp, [data-testid="stAppViewContainer"],
[data-testid="stSidebar"], .stMarkdown, input, textarea, button, select {
    font-family: "Pretendard", -apple-system, BlinkMacSystemFont,
                 "Segoe UI", Roboto, sans-serif !important;
}

.stApp, [data-testid="stAppViewContainer"] {
    background: var(--bg) !important;
}

/* 숫자는 자리를 고정한다. 폴링으로 값이 계속 바뀌는데 폭이 흔들리면
   레이아웃이 들썩인다. */
[data-testid="stMetricValue"], .stat-num, .stat-card-num, code, pre {
    font-variant-numeric: tabular-nums;
}

/* 그레인. 완전한 평면은 화면처럼 보인다. 고정 오버레이라 스크롤 중
   리페인트가 생기지 않는다. */
.stApp::after {
    content: "";
    position: fixed;
    inset: 0;
    z-index: 9999;
    pointer-events: none;
    opacity: 0.03;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.82' numOctaves='3'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)'/%3E%3C/svg%3E");
}

/* 포커스 링 — 키보드로 다니는 사람에게 현재 위치를 알려주는 유일한 신호. */
:focus-visible {
    outline: 2px solid var(--accent) !important;
    outline-offset: 3px !important;
}

/* 주 버튼에 액센트. 랜딩의 [연구 시작하기] 와 같은 무게를 준다. */
.stButton > button[kind="primary"] {
    background: var(--ink) !important;
    border-color: var(--ink) !important;
    color: var(--bg) !important;
}
.stButton > button[kind="primary"]:hover {
    background: #000 !important;
    border-color: #000 !important;
}
.stButton > button {
    border-radius: 8px !important;
    transition: background .18s var(--ease-std),
                border-color .18s var(--ease-std),
                transform .18s var(--ease-std) !important;
}
.stButton > button:active { transform: translateY(1px) !important; }

/* 입력 — 포커스 시 액센트 테두리. */
.stTextArea textarea:focus, .stTextInput input:focus {
    border-color: var(--accent) !important;
    box-shadow: 0 0 0 3px rgba(28,96,90,.12) !important;
}

/* st.markdown 으로 넣은 <style> 은 화면에 아무것도 안 그리지만, 본문 세로
   블록이 flex(gap:16px)라 빈 칸 한 개를 그대로 차지한다. Builder 는 전용
   CSS 를 한 번 더 주입해서 그 16px 만큼 헤더가 아래로 밀려 있었다 —
   랜딩에 나란히 놓인 세 스크린샷의 검은 헤더 높이가 어긋나 보인 원인이다
   (Apps/Insight 132px, Builder 148px). 안 보이는 요소는 자리도 차지하지
   않게 한다. display:none 이어도 <style> 규칙은 그대로 적용된다. */
[data-testid="stElementContainer"]:has([data-testid="stMarkdownContainer"] > style:only-child) {
    display: none !important;
}

/* 같은 이유로, 로고를 같은 탭에서 열게 만드는 높이 0 컴포넌트도 감춘다.
   그리는 건 없지만 칸 하나를 차지해 gap 16px 을 먹는다(실제로 헤더가
   16px 내려갔다). iframe 에는 붙잡을 표시가 없어서 — Streamlit 1.61 은
   height 속성을 안 붙인다 — st.container(key=) 가 만들어 주는
   .st-key-<key> 클래스로 지목한다. */
.st-key-copal_logo_same_tab,
/* st.container(key=) 는 키 클래스가 붙은 stVerticalBlock 을 stLayoutWrapper
   로 한 번 더 감싼다. 안쪽만 감추면 바깥 래퍼가 그대로 칸을 차지한다. */
[data-testid="stLayoutWrapper"]:has(> .st-key-copal_logo_same_tab) {
    display: none !important;
}

/* ── 탭 ──────────────────────────────────────────────────────────────
   Streamlit 1.61 이 탭을 baseweb 에서 react-aria 로 갈아치우면서 위쪽의
   [data-baseweb="tab-list"] 규칙이 전부 헛돌게 됐다(선택자가 아무것도
   못 잡는다). 그래서 기본 스킨 — 빨간 밑줄 — 이 그대로 보였는데, 이건
   랜딩의 액센트(#1c605a)와 어긋난다. 새 선택자로 다시 잡는다.
   상단 페이지 헤더와 같은 규칙: 흐린 글자 + 현재 항목만 잉크 + 액센트 밑줄. */
.stTabs [role="tablist"] {
    gap: 4px !important;
    border-bottom: 1px solid var(--line) !important;
}
.stTabs [data-testid="stTab"] {
    color: var(--muted) !important;
    font-weight: 600 !important;
    font-size: 13px !important;
    padding: 8px 14px !important;
}
.stTabs [data-testid="stTab"]:hover { color: var(--ink) !important; }
/* 위쪽 pill 시절 규칙 중 `.stTabs [aria-selected="true"]` 는 baseweb 을
   안 끼고 있어 새 DOM 에도 그대로 걸린다 — 흰 알약 배경과 그림자가 남아
   밑줄 탭 위에 상자가 겹쳐 보였다. 여기서 되돌린다. */
.stTabs [data-testid="stTab"][aria-selected="true"] {
    color: var(--ink) !important;
    background: transparent !important;
    box-shadow: none !important;
}
.stTabs .react-aria-SelectionIndicator {
    background: var(--accent) !important;
    height: 2px !important;
}

/* 그림자를 잉크 색조로. 순검정 그림자는 배경에서 떠 보인다. */
[data-testid="stExpander"], .stTabs [data-baseweb="tab-panel"] {
    box-shadow: 0 1px 2px rgba(26,26,26,.05);
}

/* ── 상단 헤더 ────────────────────────────────────────────────────────
   사이드바를 걷어내고 st.navigation(position="top") 으로 옮겼다.
   기본 스타일은 다크 바에 흐린 링크라 랜딩과 어긋난다. 랜딩 헤더처럼
   밝은 바탕에 잉크 글자, 현재 페이지만 액센트 밑줄로 바꾼다. */
header[data-testid="stHeader"] {
    background: var(--card) !important;
    border-bottom: 1px solid var(--line) !important;
    box-shadow: none !important;
    backdrop-filter: none !important;
}

/* 페이지 링크 */
header[data-testid="stHeader"] a {
    color: var(--muted) !important;
    font-weight: 600 !important;
    font-size: 14px !important;
    border-radius: 8px !important;
    background: transparent !important;
    transition: color .16s var(--ease-std), background .16s var(--ease-std) !important;
}
header[data-testid="stHeader"] a:hover {
    color: var(--ink) !important;
    background: var(--bg) !important;
}
/* 현재 페이지 — 밑줄 대신 진한 글자 + 옅은 바탕. 액센트는 아껴 쓴다. */
header[data-testid="stHeader"] a[aria-current],
header[data-testid="stHeader"] a[aria-current="page"] {
    color: var(--ink) !important;
    background: var(--bg) !important;
    box-shadow: inset 0 -2px 0 var(--accent) !important;
}

/* 헤더 안의 앱 제목 */
header[data-testid="stHeader"] [data-testid="stAppTitle"],
header[data-testid="stHeader"] h1,
header[data-testid="stHeader"] span {
    color: var(--ink) !important;
}

/* 개발용 크롬(Deploy, 햄버거)만 뺀다. stToolbar 전체를 숨겼다가 그 안에
   있던 페이지 네비게이션까지 같이 사라졌다 — 대상을 좁힌다. */
.stAppDeployButton,
[data-testid="stMainMenu"],
[data-testid="stStatusWidget"] { display: none !important; }

/* 헤더 오른쪽 제목.
   이건 DOM 요소가 아니라 header::after 의사요소로 그려진 글자다(그래서
   요소 검색에 안 잡혀 한참 헤맸다). 글자는 그대로 두고 세 가지만 바꾼다.
     - 아이콘 🔬 제거: content 문자열에서 뺀다
     - wipe-in 애니메이션 제거
     - 가운데 정렬 → 오른쪽. 상단 네비게이션이 생기면서 About 과 겹쳤다. */
header[data-testid="stHeader"]::after {
    content: "COPAL: AI Co-Scientist for Biology" !important;
    animation: none !important;
    left: auto !important;
    right: 24px !important;
    text-align: right !important;
    white-space: nowrap !important;
}
header[data-testid="stHeader"] [data-testid="stAppTitle"] { display: none !important; }

/* 헤더 아래 본문이 바짝 붙어 있었다. 랜딩과 같은 호흡을 준다. */
/* .main 은 이 버전 DOM 에 없다. 실제 testid 로 잡는다 — 예전 셀렉터는
   조용히 안 맞아 패딩이 32px 그대로였고 배지가 헤더에 물렸다. */
[data-testid="stMainBlockContainer"] {
    /* 상단 네이티브 헤더가 60px 를 덮는다. 리소스 배지가 그 바로 아래
       붙어 헤더와 맞물려 보였다. 헤더 높이 + 여백만큼 띄운다.
       폭에는 손대지 않는다 — max-width 를 걸었더니 본문 전체가 좁아졌다.

       3.1rem(49.6px) 이었는데, 그때는 맨 앞의 보이지 않는 <style> 칸이
       flex gap 16px 를 만들어 배지를 66px 로 밀어주고 있었다. 그 칸을
       숨기면서 그 우연한 여백이 사라져 배지가 헤더에 10px 물렸다.
       같은 자리(66px)가 되도록 패딩에 명시한다. */
    padding-top: 4.125rem !important;
}

/* 리소스 배지 줄과 그 아래 페이지 헤더 사이 간격 */
[data-testid="stMainBlockContainer"] [data-testid="stHorizontalBlock"]:first-of-type {
    margin-bottom: 8px !important;
}
</style>"""

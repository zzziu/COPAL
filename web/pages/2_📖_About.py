"""COPAL - About Page

레이아웃은 Apps / Builder / Insight 와 같은 골격을 쓴다.
  다크 헤더 패널 → 슬로건 한 줄 → 본문
예전의 hero(궤도 그래픽 + 다크 푸터)는 랜딩 페이지가 같은 일을 더 잘 하고
있어 걷어냈다. 본문 11,000px 를 한 번에 스크롤하던 것도 네 갈래 탭으로
나눴다 — Apps / Builder / Insight / 기술 스택.
"""
from pathlib import Path

import streamlit as st

from web.config import RESEARCH_STREAMS, IMPLEMENTED_STORIES, TOTAL_AGENTS
from web.components.about_sections import (
    render_research_streams_section,
    render_agents_section,
    render_stories_section,
    render_workflow_demo_section,
    render_tech_stack_section,
    render_copal_builder_section,
    render_copal_insight_section,
)
from web.components.help_section import render_help_tab
from web.components.footer import apply_sidebar_theme
from web.components.page_header import render_page_header
from web.components.terms import render_terms
from web.components.top_nav import render_top_nav

# st.set_page_config is owned by app.py (the navigation entry). When pages
# are loaded via st.Page, Streamlit forbids a second set_page_config call.

apply_sidebar_theme()
render_top_nav(current="about")

# Session state 초기화 (ui_lang) - top_nav 도달 전 안전망
if "ui_lang" not in st.session_state:
    st.session_state.ui_lang = "ko"

_is_en = st.session_state.ui_lang == "en"


def _t(en: str, ko: str) -> str:
    return en if _is_en else ko


# =====================================================
# 헤더 — 세 작업 페이지와 같은 다크 패널
# =====================================================
render_page_header("\U0001f4d6", "COPAL About",
                   "Multi-Agent Virtual Lab System")

# 슬로건 — Apps 의 스크램블 자리와 같은 높이(90px)를 쓴다. About 은
# 문구가 고정이라 애니메이션 없이 한 줄만 놓는다.
st.html("""
<style>
.ab-slogan {
  min-height:80px; padding:16px 24px; display:flex; align-items:center;
  font-size:clamp(22px, 3.5vw, 34px); font-weight:800; letter-spacing:-.02em;
  color:#1a1a1a;
}
/* 통계 스트립 — 랜딩의 숫자 표기와 같은 규칙(큰 숫자 + 작은 대문자 라벨) */
.ab-stats { display:flex; gap:0; border-top:1px solid #e0e0e0;
            border-bottom:1px solid #e0e0e0; margin:4px 0 20px; }
.ab-stat { flex:1; padding:16px 20px; border-right:1px solid #e0e0e0; }
.ab-stat:last-child { border-right:none; }
.ab-stat-num { font-size:30px; font-weight:800; color:#1a1a1a;
               letter-spacing:-.03em; line-height:1; font-variant-numeric:tabular-nums; }
.ab-stat-label { margin-top:6px; font-size:10px; font-weight:700; color:#999;
                 text-transform:uppercase; letter-spacing:1.6px; }
/* 섹션 머리 — st.subheader 기본형 대신 랜딩의 kicker + 제목 + 설명 */
.ab-sec { margin:32px 0 12px; }
.ab-kicker { font-size:10px; font-weight:700; color:#1c605a;
             text-transform:uppercase; letter-spacing:2px; }
.ab-sec h3 { margin:6px 0 0; font-size:22px; font-weight:800; color:#1a1a1a;
             letter-spacing:-.02em; }
.ab-sec p { margin:6px 0 0; font-size:13px; color:#666; line-height:1.6; }
/* 탭 본문 상단 여백 — 패널 경계가 없어 탭과 붙어 보였다. */
.stTabs [data-baseweb="tab-panel"] { padding-top:8px !important; }
</style>
""")

st.html(f'<div class="ab-slogan">{_t("How COPAL works.", "COPAL이 어떻게 동작하는지.")}</div>')

_stats = [
    (len(RESEARCH_STREAMS), _t("Research Streams", "연구 분야")),
    (TOTAL_AGENTS, _t("AI Agents", "AI 에이전트")),
    (len(IMPLEMENTED_STORIES), _t("Story Templates", "스토리 템플릿")),
    (3, _t("Companion Tools", "구성 도구")),
]
st.html(
    '<div class="ab-stats">'
    + "".join(
        f'<div class="ab-stat"><div class="ab-stat-num">{n}</div>'
        f'<div class="ab-stat-label">{label}</div></div>'
        for n, label in _stats
    )
    + "</div>"
)


def _sec(kicker: str, title: str, desc: str) -> None:
    """섹션 머리 — kicker / 제목 / 한 줄 설명."""
    st.html(
        f'<div class="ab-sec"><div class="ab-kicker">{kicker}</div>'
        f"<h3>{title}</h3><p>{desc}</p></div>"
    )


# =====================================================
# 소개 영상 — 파일은 저장소 밖 media/ 에 있고 nginx 의 /media/ 가 내보낸다
# (큰 파일은 커밋하지 않는다, deploy/config/nginx.conf.in). 영상이 없는
# 설치본에서는 섹션을 통째로 숨긴다. 영문판은 media/ 에 파일만 넣으면
# EN 화면에 붙고, 그 전까지는 한국어판을 보여 준다.
# =====================================================
_MEDIA = Path(__file__).resolve().parents[2] / "media"
_promo = next(
    (f for f in ([f"copal_promo_{st.session_state.ui_lang}.mp4", "copal_promo_ko.mp4"])
     if (_MEDIA / f).is_file()),
    None,
)
if _promo:
    _sec(
        _t("Introduction", "Introduction"),
        _t("COPAL at a glance", "COPAL 소개 영상"),
        _t(
            "A short tour of what COPAL does and how the three tools fit together.",
            "COPAL이 무엇을 하는지, 세 도구가 어떻게 이어지는지 짧게 소개합니다.",
        ),
    )
    st.html(
        '<video src="/media/' + _promo + '" controls preload="metadata" playsinline '
        'style="display:block;width:100%;max-width:960px;aspect-ratio:16/9;'
        'background:#000;border-radius:12px;margin:4px 0 28px"></video>'
    )

# 탭 — Help & Examples 가 첫 번째다. /app/about?tab=help 처럼 주소로 탭을 고를 수
# 있다. on_change="rerun" 을 주면 탭마다 .open 이 생겨, Help 본문(저장해 둔 결과
# 포함)은 그 탭이 열렸을 때만 그린다. 나머지 탭은 예전처럼 항상 그린다.
_TAB_LABELS = {
    "help": _t("\u2753 Help & Examples", "\u2753 도움말과 예제"),
    "apps": "\U0001f52c COPAL Apps",
    "builder": "\U0001f527 COPAL Builder",
    "insight": "\U0001f4c4 COPAL Insight",
    "stack": _t("Technology Stack", "기술 스택"),
    "terms": _t("Terms", "이용 약관"),
}
_tab_help, _tab_apps, _tab_builder, _tab_insight, _tab_stack, _tab_terms = st.tabs(
    list(_TAB_LABELS.values()),
    default=_TAB_LABELS.get(str(st.query_params.get("tab", "")).lower()),
    key="about_tabs",
    on_change="rerun",
)

# =====================================================
# PART 0: Help & Examples
# =====================================================
with _tab_help:
    if _tab_help.open:
        render_help_tab(_sec)

# =====================================================
# PART 1: COPAL Apps
# =====================================================
with _tab_apps:
    _sec(
        "Overview",
        _t("Multi-agent virtual research lab", "멀티 에이전트 가상 연구실"),
        _t(
            f"{TOTAL_AGENTS} specialized AI agents collaborate across "
            f"{len(RESEARCH_STREAMS)} research domains to answer scientific questions "
            "with data-driven reasoning. Template-First workflows ensure quality "
            "and reproducibility.",
            f"{TOTAL_AGENTS}명의 전문 AI 에이전트가 {len(RESEARCH_STREAMS)}개 연구 "
            "분야에 걸쳐 협력하여 데이터 기반 추론으로 과학적 질문에 답합니다. "
            "Template-First 워크플로우로 품질과 재현성을 보장합니다.",
        ),
    )

    _sec(
        "Research Streams",
        _t("Eight research domains", "8개 연구 분야"),
        _t(
            "Aligned with KRIBB's organizational structure — covering all biology "
            "workflows from molecular biology to infectious diseases.",
            "KRIBB 조직 구조에 맞췄습니다 — 분자생물학에서 감염병까지 모든 "
            "생물학 워크플로우를 커버합니다.",
        ),
    )
    render_research_streams_section()

    _sec(
        "Architecture",
        _t("Multi-agent architecture", "멀티 에이전트 구조"),
        _t(
            f"A virtual research system with {TOTAL_AGENTS} specialized agents "
            "collaborating — System, Core, Insight, and Domain.",
            f"{TOTAL_AGENTS}개 전문 에이전트가 협력하는 가상 연구 시스템 — "
            "시스템, 공통, Insight 전용, 도메인으로 나뉩니다.",
        ),
    )
    render_agents_section()

    _sec(
        "How It Works",
        _t("From question to insight", "질문에서 인사이트까지"),
        _t(
            "The multi-agent collaboration process, from query input to research "
            "insight generation.",
            "질문 입력부터 연구 인사이트 도출까지, 다중 에이전트 협업 과정입니다.",
        ),
    )
    render_workflow_demo_section()

    _sec(
        "Story Templates",
        _t("Validated workflow library", "검증된 워크플로우 라이브러리"),
        _t(
            "A library of validated research workflow templates — the Template-First "
            "approach ensures quality and reproducibility.",
            "검증된 연구 워크플로우 템플릿 라이브러리 — Template-First 접근으로 "
            "품질과 재현성을 보장합니다.",
        ),
    )
    render_stories_section()

# =====================================================
# PART 2: COPAL Builder
# =====================================================
with _tab_builder:
    _sec(
        "Companion Tool",
        _t("Bioinformatics code generator", "생물정보 코드 생성 도구"),
        _t(
            "A separate companion tool for everyday R/Python coding. Generate code "
            "through conversation, preview in a sandbox, download to run locally.",
            "일상적인 R/Python 코딩을 위한 별도의 동반 도구입니다. 대화로 코드를 "
            "생성하고, 샌드박스에서 미리 보고, 로컬에서 실행할 수 있도록 "
            "다운로드합니다.",
        ),
    )
    render_copal_builder_section()

# =====================================================
# PART 3: COPAL Insight
# =====================================================
with _tab_insight:
    _sec(
        "Companion Tool",
        _t("Automated manuscript drafting", "논문 초안 자동 작성"),
        _t(
            "A separate companion tool that turns a completed analysis into a "
            "four-section English manuscript. Grounded in sandbox-executed code and "
            "real PubMed citations, with a Builder-style plan approved before "
            "writing begins.",
            "완료된 분석을 4개 섹션 영문 논문 초안으로 만들어주는 별도의 동반 "
            "도구입니다. 샌드박스에서 실행된 코드와 실제 PubMed 인용에 근거하며, "
            "작성 시작 전 Builder 스타일 플랜을 승인받습니다.",
        ),
    )
    render_copal_insight_section()

# =====================================================
# PART 4: Technology Stack
# =====================================================
with _tab_stack:
    _sec(
        "Under the hood",
        _t("Technology stack", "기술 스택"),
        _t(
            "The technology stack powering the entire COPAL platform.",
            "COPAL 플랫폼 전체를 구성하는 기술 스택입니다.",
        ),
    )
    render_tech_stack_section()

# =====================================================
# PART 5: Terms of Use
# =====================================================
with _tab_terms:
    render_terms(_sec)

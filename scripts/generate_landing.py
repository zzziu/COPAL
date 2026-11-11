#!/usr/bin/env python
"""COPAL 랜딩 페이지 생성 — web/config.py 를 읽어 web/landing/index.html 을 만든다.

왜 생성하는가:
    수치(에이전트 수, 템플릿 수, 연구 분야)가 web/config.py 에 이미 있다. 랜딩을
    손으로 쓰면 에이전트를 하나 추가할 때 두 곳을 고쳐야 하고 반드시 어긋난다.

왜 Streamlit 밖인가:
    st.html() iframe 은 부모의 스크롤을 못 보고, 리렌더마다 통째로 재생성돼
    CSS transition 이 무효가 된다. 랜딩은 기능이 없는
    소개 페이지라 Streamlit 일 이유가 없고, 밖으로 빼면 그 제약이 사라진다.

모션 원칙 (design-motion-principles, 랜딩 = Jakub 주 · Jhey 부):
    - 등장은 opacity + translateY + blur 조합, 400~500ms, 커스텀 이징
    - 반복되는 주목 유도 모션(펄스·글로우) 없음
    - transform / opacity / filter 만 애니메이트 (레이아웃 속성 금지)
    - 지연 등장에는 animation-fill-mode: backwards (없으면 깜빡임)
    - prefers-reduced-motion 필수

    사용법:  ./env/bin/python scripts/generate_landing.py
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from web.config import (  # noqa: E402
    AGENT_CATEGORIES,
    EXAMPLE_QUERIES,
    INSIGHT_ONLY_AGENTS,
    RESEARCH_STREAMS,
    TOTAL_AGENTS,
)

OUT = PROJECT_ROOT / "web" / "landing" / "index.html"


# 앱과 같은 회색 계열. 빈도순으로 실제 코드에서 뽑았다.
INK = "#1a1a1a"
MUTED = "#666"
FAINT = "#999"
LINE = "#e0e0e0"
BG = "#f5f5f5"
CARD = "#ffffff"

# 기존 컴포넌트가 쓰는 이징을 그대로 쓴다. 새 곡선을 도입하면 앱으로 넘어갔을 때
# 랜딩만 다른 리듬으로 움직여 이질감이 생긴다.
# 액센트는 딥 틸 하나. 페이지 나머지는 그레이스케일로 두고 그래프만
# 색을 갖게 해서, 계통수가 이 페이지의 브랜드 마크 역할을 하도록 한다.
# 채도는 80% 아래로 눌러 둔다. 국가연구기관 톤에 맞고, 순색에 가까울수록
# 화면마다 색이 튀어 보인다.
ACCENT = "#1c605a"
ACCENT_LIGHT = "#7ab4ac"

EASE_OUT = "cubic-bezier(0.22, 1, 0.36, 1)"
EASE_STD = "cubic-bezier(0.4, 0, 0.2, 1)"


def e(s: str) -> str:
    return html.escape(str(s), quote=True)


def bi_alt(ko: str, en: str) -> str:
    """alt 속성용. 속성 안에는 data-ko/en 요소를 넣을 수 없어 한국어로 고정한다.
    언어 전환 시 alt 까지 바꾸는 건 JS 로 처리한다."""
    return e(ko)


def bi(ko: str, en: str, tag: str = "span", cls: str = "") -> str:
    """KO/EN 텍스트를 한 요소에 담는다. 정적 페이지라 세션이 없어서
    JS 가 data-ko / data-en 을 읽어 바꿔치기한다."""
    c = f' class="{cls}"' if cls else ""
    return f'<{tag}{c} data-ko="{e(ko)}" data-en="{e(en)}">{e(ko)}</{tag}>'


# ── 데이터 집계 ──────────────────────────────────────────────────────────────
def stats() -> dict:
    # 총계는 web/config.py 한 곳에서만 센다. 예전엔 여기서 따로 계산해서
    # 앱 히어로(51)와 랜딩(55)이 서로 다른 수를 말한 적이 있다.
    ui_agents = sum(len(c["agents"]) for c in AGENT_CATEGORIES.values())
    agents = TOTAL_AGENTS
    templates = sum(s["template_count"] for s in RESEARCH_STREAMS.values())
    return {
        "agents": agents,
        "ui_agents": ui_agents,
        "templates": templates,
        "streams": len(RESEARCH_STREAMS),
    }


# ── 섹션 ────────────────────────────────────────────────────────────────────
def _mix(a: str, b: str, t: float) -> str:
    """두 hex 색을 t 만큼 섞는다. 도메인 8개에 액센트 명도 램프를 깔려고 쓴다."""
    ah = a.lstrip("#"); bh = b.lstrip("#")
    out = []
    for i in (0, 2, 4):
        x, y = int(ah[i:i + 2], 16), int(bh[i:i + 2], 16)
        out.append(round(x + (y - x) * t))
    return "#%02x%02x%02x" % tuple(out)


def stream_ramp() -> dict:
    """스트림 코드 → 액센트 램프 색. 계통수·히어로 칩·연구 분야 목록이
    같은 램프를 공유해야 액센트가 그래프 전용 장식이 아니라 페이지의
    체계로 읽힌다. config.py 는 앱이 쓰므로 손대지 않는다."""
    codes = list(RESEARCH_STREAMS)
    return {c: _mix(ACCENT, ACCENT_LIGHT, i / max(len(codes) - 1, 1))
            for i, c in enumerate(codes)}


def asset(name: str) -> str:
    """자산 경로에 내용 해시를 붙인다.

    파일명이 그대로면 브라우저가 옛 파일을 계속 쓴다. 스크린샷을 새로
    찍어 넣었는데 화면에는 예전 것이 나오는 일이 실제로 있었다. 내용이
    바뀌면 URL 도 바뀌게 해서 그 문제를 없앤다."""
    for base in (PROJECT_ROOT / "web" / "static",
                 PROJECT_ROOT / "web" / "static" / "fonts",
                 OUT.parent / "assets"):
        f = base / name
        if f.exists():
            h = hashlib.sha1(f.read_bytes()).hexdigest()[:8]
            return f"./assets/{name}?v={h}"
    return f"./assets/{name}"


ICON_DIR = PROJECT_ROOT / "web" / "static" / "icons"


def icon(name: str) -> str:
    """Tabler 아이콘(MIT)을 인라인한다. 외부 CDN 을 부르지 않는 건 취향이
    아니라 이 제품의 약속 때문이다 — '데이터가 밖으로 나가지 않는다'고
    적어놓은 페이지가 스스로 외부 요청을 보내면 안 된다."""
    f = ICON_DIR / f"{name}.svg"
    if not f.exists():
        return ""
    svg = f.read_text(encoding="utf-8")
    svg = re.sub(r'\s(width|height|class)="[^"]*"', "", svg, count=6)
    svg = svg.replace("<svg", '<svg aria-hidden="true" focusable="false"', 1)
    return re.sub(r"\s+", " ", svg).strip()


# 히어로에서 재생할 워크플로우. 스트림당 하나씩 고른 실제 템플릿이다.
# 고른 기준 둘:
#   1) 단계가 많아 "여러 에이전트가 협력한다"가 눈에 보인다
#   2) 의존 깊이가 6 이하 — 8초 사이클에서 단계당 1초 이상 확보된다
#      (깊이 8 인 DRG_03 은 0.81초라 한글 라벨을 읽을 시간이 없어 뺐다)
WORKFLOW_PICKS = [
    "MOL_06", "OMI_07", "IMM_04", "DRG_02",
    "INF_04", "MIC_03", "SYN_03", "AGE_03",
]

TEMPLATE_DIR = PROJECT_ROOT / "stories" / "templates"

# 앱이 워크플로우 앞뒤에 끼워 넣는 시스템 에이전트. workflow_panel.py 의
# _SYS_PREFIX/_SYS_SUFFIX 와 같아야 한다 — build() 가 검사한다.
_SYS_AGENTS = ("Intent_Analyzer", "Story_Matcher", "Orchestrator")


def workflow_specs() -> list[dict]:
    """stories/templates 의 진짜 YAML 을 읽어 히어로용으로 압축한다.

    레벨과 의존 관계는 앱이 쓰는 함수를 그대로 부른다
    (web/components/workflow_panel.py). 랜딩이 자기만의 계산을 갖고 있으면
    앱과 다른 그림을 그리게 되고, 앱이 바뀌어도 랜딩은 옛 그림을 계속
    보여준다. 같은 함수를 부르면 그 어긋남이 생기지 않는다.

    앱과 똑같이 시스템 에이전트(Intent_Analyzer · Story_Matcher · 앞뒤,
    Orchestrator · 끝)를 감싸므로, 랜딩이 보여주는 것이 사용자가 앱에서
    실제로 보게 될 파이프라인 전모다.
    """
    import yaml  # 빌드 때만 필요하다. 런타임 의존을 늘리지 않는다.

    from web.components.workflow_panel import _build_dag, _wrap_system_agents

    files = {f.stem: f for f in TEMPLATE_DIR.rglob("*.yaml")}
    ramp = stream_ramp()
    out = []
    for tid in WORKFLOW_PICKS:
        f = files.get(tid)
        assert f is not None, f"템플릿을 못 찾았다: {tid} ({TEMPLATE_DIR})"
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        steps = d.get("workflow") or []
        assert steps, f"{tid} 에 workflow 가 비었다"

        wf = [x["agent"] for x in steps]
        details = [{"agent": x["agent"], "depends_on": x.get("depends_on") or []}
                   for x in steps]
        full_wf, full_details = _wrap_system_agents(wf, details)
        levels, deps = _build_dag(full_wf, full_details)

        # 세로 목록으로 펴되 레벨 정보를 남긴다. lv 는 몇 번째로 켜지는지,
        # br 은 같은 레벨 안에서 몇 번째인지(분기 표시용).
        order, meta = [], {}
        for li, lv in enumerate(levels):
            for bi, agent in enumerate(lv):
                meta[agent] = {"lv": li + 1, "br": bi, "w": len(lv)}
                order.append(agent)

        sysset = set(_SYS_AGENTS)
        out.append({
            "id": d["id"],
            "stream": d["stream"],
            "color": ramp.get(d["stream"], ACCENT),
            "ko": d["name"],
            "en": d.get("name_en") or d["name"],
            # 에이전트 이름은 밑줄을 공백으로 편다. Literature_Agent 는
            # 코드에서 쓰는 식별자고, 화면에서는 읽는 이름이어야 한다.
            "steps": [{
                "n": a.replace("_", " "),
                "l": meta[a]["lv"],
                "b": meta[a]["br"],
                "w": meta[a]["w"],
                # 시스템 에이전트는 도메인 에이전트와 성격이 달라
                # 회색으로 눌러 둔다. 앱의 카테고리 색과 같은 취급이다.
                "sys": 1 if a in sysset else 0,
                # 이 노드가 의존하는 것들의 인덱스. 간선을 이걸로 그린다.
                "d": [order.index(x) for x in deps.get(a, []) if x in order],
            } for a in order],
            "depth": len(levels),
        })
    return out


def section_hero(st: dict) -> str:
    ramp = stream_ramp()
    chips = "".join(
        f'<span class="chip" data-reveal style="--c:{e(ramp[code])};--d:{300 + i * 40}ms">'
        f'<span class="ico">{icon(code)}</span>{e(code)}</span>'
        for i, code in enumerate(RESEARCH_STREAMS)
    )
    stats_html = "".join(
        f'<div class="stat"><b data-count="{v}">0</b>{bi(ko, en, "i")}</div>'
        for v, ko, en in [
            (st["agents"], "전문 에이전트", "specialist agents"),
            (st["templates"], "검증된 워크플로우", "validated workflows"),
            (st["streams"], "연구 분야", "research streams"),
        ]
    )
    return f"""
<section class="hero">
  <div class="wrap hero-grid">
  <div class="hero-in">
    <p class="eyebrow" data-reveal>AI Co-Scientist for Biology</p>
    <h1 data-reveal style="--d:60ms"><span id="wordmark" data-word="COPAL">COPAL</span></h1>
    <p class="lede" data-reveal style="--d:120ms">
      <span class="lede-kicker">Multi-Agent Virtual Lab System</span>
      {bi(str(st["agents"]) + "개 AI 에이전트가 협력하여 연구 질문을 분석하고,",
          f"{st['agents']} AI agents collaborate to analyze research questions")}<br>
      {bi("데이터 기반 인사이트를 제공합니다.", "and provide data-driven insights.")}
    </p>
    <div class="stats" data-reveal style="--d:180ms">{stats_html}</div>
    <div class="cta" data-reveal style="--d:240ms">
      <a class="btn primary mag" href="/app/">{bi("연구 시작하기", "Start researching")}</a>
      <a class="btn mag" href="#products">{bi("무엇을 할 수 있나", "What it does")}</a>
    </div>
    <div class="chips">{chips}</div>
  </div>
  <!-- 실행 중인 워크플로우. stories/templates 의 진짜 템플릿을 재생한다.
       장식이 아니라 제품 설명이므로 aria-hidden 을 걸지 않고, 스크린
       리더에는 정적 요약 한 줄을 준다(안쪽은 aria-hidden). -->
  <div class="wfviz" data-specs='{e(json.dumps(workflow_specs(), ensure_ascii=False))}'>
    <p class="sr-only">{bi(
        "연구 분야별 워크플로우 예시가 순서대로 재생됩니다.",
        "Example workflows for each research stream play in sequence.")}</p>
    <div class="wf-card" aria-hidden="true">
      <div class="wf-head">
        <span class="wf-chip"></span>
        <span class="wf-name"></span>
      </div>
      <div class="wf-body"><svg class="wf-svg" aria-hidden="true"></svg></div>
      <div class="wf-foot"><span class="wf-status"></span></div>
    </div>
  </div>
  </div>
</section>"""

def section_products() -> str:
    # 스크린샷 실제 높이. width/height 를 박아야 이미지가 늦게 와도
    # 레이아웃이 밀리지 않는다 (CLS).
    # 세 장을 같은 뷰포트(1500x900)·같은 스크롤 위치에서 찍으므로 높이가 같다.
    shot_h = {"apps": 540, "builder": 540, "insight": 540}
    items = [
        ("apps", "", "COPAL Apps", "연구 어시스턴트", "Research assistant",
         "질문을 이해하고 워크플로우를 제안합니다. 승인하면 에이전트들이 문헌·서열·구조·상호작용을 조사해 결론을 만듭니다.",
         "Understands your question and proposes a workflow. Approve it and the agents gather literature, sequences, structures and interactions, then synthesise a conclusion.",
         ["문헌 검색 (PubMed)", "서열·구조 조회", "가설 수립", "실험 프로토콜"],
         ["Literature (PubMed)", "Sequence & structure", "Hypothesis", "Protocols"]),
        ("builder", "", "COPAL Builder", "생물정보 코드 생성", "Bioinformatics code",
         "분석 코드를 R 또는 Python 으로 만들어 줍니다. 데이터 구조를 대화로 확인한 뒤 계획을 보여주고, 승인하면 코드를 씁니다.",
         "Writes analysis code in R or Python. It asks about your data shape, shows a plan, and only then writes the code.",
         ["DESeq2, edgeR, limma", "ggplot2, plotly", "생존분석, PCA", "다운로드 후 로컬 실행"],
         ["DESeq2, edgeR, limma", "ggplot2, plotly", "Survival, PCA", "Download and run locally"]),
        ("insight", "", "COPAL Insight", "분석 결과 → 논문 초안", "Results → paper draft",
         "분석 결과 테이블을 올리면 Introduction, Results, Methods, Discussion 네 섹션의 영문 초안을 만듭니다. 인용은 PubMed 기준입니다.",
         "Upload a results table and get an English draft with Introduction, Results, Methods and Discussion. Citations come from PubMed.",
         ["CSV, Excel 업로드", "실제 데이터로 분석", "Vancouver 인용", "PDF, DOCX, Markdown"],
         ["CSV, Excel upload", "Analysis on real data", "Vancouver citations", "PDF, DOCX, Markdown"]),
    ]
    cards = []
    for i, (slug, _emoji, name, tag_ko, tag_en, d_ko, d_en, f_ko, f_en) in enumerate(items):
        feats = "".join(
            f"<li>{bi(k, v)}</li>" for k, v in zip(f_ko, f_en)
        )
        cards.append(f"""
    <article class="pcard" data-reveal style="--d:{i * 90}ms">
      <figure class="pshot">
        <img src="{asset(f'shot_{slug}.webp')}" width="900" height="{shot_h[slug]}"
             loading="lazy" decoding="async"
             alt="{e(name)} {bi_alt("실제 화면", "actual screen")}">
      </figure>
      <div class="pico">{icon(slug)}</div>
      <h3>{e(name)}</h3>
      <p class="ptag">{bi(tag_ko, tag_en)}</p>
      <p class="pdesc">{bi(d_ko, d_en)}</p>
      <ul class="pfeat">{feats}</ul>
      <a class="btn small" href="/app/{'' if slug == 'apps' else slug}">{bi(name + " 열기", "Open " + name)} <span aria-hidden="true">→</span></a>
    </article>""")
    return f"""
<section id="products" class="band">
  <div class="wrap">
    <h2 data-reveal>{bi("세 가지 도구", "Three tools")}</h2>
    <p class="sub" data-reveal style="--d:60ms">{bi(
        "연구의 서로 다른 단계를 맡습니다. 같은 에이전트 기반 위에 있습니다.",
        "Each covers a different stage of the work, on the same agent platform.")}</p>
    <div class="pgrid">{"".join(cards)}</div>
  </div>
</section>"""


def section_how() -> str:
    steps = [
        ("질문", "Ask", "연구 질문을 자연어로 입력합니다.", "Type a research question in plain language."),
        ("계획", "Plan", "의도를 분석해 맞는 워크플로우를 찾아 보여줍니다.", "Intent is analysed and a matching workflow is proposed."),
        ("승인", "Approve", "실행 전에 어떤 에이전트가 어떤 순서로 도는지 확인합니다.", "You see which agents run, in what order, before anything executes."),
        ("실행", "Run", "에이전트들이 순서대로 돌며 진행 상황이 실시간으로 보입니다.", "Agents run in sequence with live progress."),
        ("결과", "Result", "종합 결론과 에이전트별 근거를 함께 받습니다.", "A synthesis plus the evidence each agent contributed."),
    ]
    cells = "".join(
        f"""
      <li data-reveal style="--d:{i * 90}ms">
        <span class="dot" aria-hidden="true"></span>
        <span class="num">{i + 1:02d}</span>
        <h4>{bi(ko, en)}</h4>
        <p>{bi(dko, den)}</p>
      </li>""" for i, (ko, en, dko, den) in enumerate(steps)
    )
    return f"""
<section class="band alt">
  <div class="wrap">
    <h2 data-reveal>{bi("어떻게 동작하나", "How it works")}</h2>
    <p class="sub" data-reveal style="--d:60ms">{bi(
        "실행 전에 항상 계획을 보여주고 승인을 받습니다. 무엇이 돌지 모르는 채로 시작하지 않습니다.",
        "A plan is always shown and approved before anything runs. Nothing starts unseen.")}</p>
    <ol class="steps" style="--n:{len(steps)}">{cells}</ol>
  </div>
</section>"""


def section_streams() -> str:
    ramp = stream_ramp()
    cards = "".join(
        f"""
      <li class="srow" data-reveal style="--c:{e(ramp[code])};--d:{(i % 2) * 60}ms">
        <span class="sico" aria-hidden="true">{icon(code)}</span>
        <div class="sbody">
          <b>{bi(s["name_ko"], s["name_en"])}</b>
          <p>{bi(s["description_ko"], s.get("description_en", s["description_ko"]))}</p>
        </div>
        <span class="snum">{s["template_count"]}<i>{e(code)}</i></span>
      </li>""" for i, (code, s) in enumerate(RESEARCH_STREAMS.items())
    )
    return f"""
<section class="band">
  <div class="wrap">
    <h2 data-reveal>{bi("연구 분야", "Research streams")}</h2>
    <p class="sub" data-reveal style="--d:60ms">{bi(
        "KRIBB 조직 구조에 맞춰 나눈 8개 분야. 숫자는 그 분야의 검증된 워크플로우 수입니다.",
        "Eight streams mapped to KRIBB's structure. The number is how many validated workflows each has.")}</p>
    <ul class="sgrid">{cards}</ul>
  </div>
</section>"""


def section_agents(st: dict) -> str:
    names = [a["name"].replace("_", " ") for c in AGENT_CATEGORIES.values() for a in c["agents"]]
    # 마퀴는 목록을 두 번 이어 붙여 -50% 지점에서 이음매 없이 반복된다.
    row = "".join(f"<span>{e(n)}</span>" for n in names)
    # 범주별 수도 목록에서 센다. 손으로 적은 수는 에이전트를 뺄 때마다 어긋났다.
    n_sys = len(AGENT_CATEGORIES["system"]["agents"])
    n_common = len(AGENT_CATEGORIES["common"]["agents"])
    n_domain = sum(len(c["agents"]) for k, c in AGENT_CATEGORIES.items() if k.startswith("domain_"))
    cats = "".join(
        f"""
      <div class="acat" data-reveal style="--d:{i * 60}ms">
        <span class="aico">{icon(k if k in ("system", "common") else k.split("_")[1].upper())}</span>
        <b>{bi(c["label_ko"], c["label"])}</b>
        <i>{len(c["agents"])}</i>
      </div>""" for i, (k, c) in enumerate(AGENT_CATEGORIES.items())
    )
    return f"""
<section class="band alt">
  <div class="wrap">
    <h2 data-reveal>{bi(f"{st['agents']}개의 전문 에이전트", f"{st['agents']} specialist agents")}</h2>
    <p class="sub wide" data-reveal style="--d:60ms">{bi(
        f"시스템 {n_sys}개, 공통 {n_common}개, 도메인 {n_domain}개, Insight 전용 {INSIGHT_ONLY_AGENTS}개. "
        "각자 하나를 잘하고, 워크플로우가 필요한 것만 골라 순서대로 실행합니다.",
        f"{n_sys} system, {n_common} common, {n_domain} domain, {INSIGHT_ONLY_AGENTS} Insight. "
        "Each does one thing well; a workflow picks the ones it needs and runs them in order.")}</p>
    <div class="acats">{cats}</div>
  </div>
  <div class="marquee" aria-hidden="true">
    <div class="mtrack">{row}{row}</div>
  </div>
</section>"""




def section_footer() -> str:
    return f"""
<footer>
  <div class="wrap frow">
    <div class="fbrand">
      <div>
        <b>COPAL</b>
        <p>AI Co-Scientist for Biology</p>
        <p>{bi("COPAL을 이용하면 이용 약관에 동의한 것으로 봅니다.", "By using COPAL you agree to the Terms of Use.")}</p>
        <p>License: <a href="https://www.apache.org/licenses/LICENSE-2.0" target="_blank" rel="noopener">Apache 2.0</a> · <a href="/app/about?tab=terms">Terms of Use</a> · © 2026 COPAL Team</p>
      </div>
    </div>
    <nav>
      <a href="/app/">Apps</a>
      <a href="/app/builder">Builder</a>
      <a href="/app/insight">Insight</a>
      <a href="/app/about">About</a>
      <a href="/app/about?tab=help">Help</a>
      <a href="/app/about?tab=terms">Terms</a>
    </nav>
  </div>
</footer>"""


# ── CSS ─────────────────────────────────────────────────────────────────────
def css() -> str:
    return f"""
/* Pretendard(OFL) 원본 가변 폰트. 시스템 폰트 스택은 기기마다 다른 얼굴로 뜨고
   한국어가 특히 들쭉날쭉하다. 가변 폰트라 파일 하나로 500~800 무게를 전부 쓴다.
   글자를 잘라낸 서브셋은 OFL 의 수정본이라 예약 글꼴 이름(Pretendard)을 쓸 수 없어
   원본을 그대로 쓴다(앱과 같은 파일, 약 2MB, 브라우저가 한 번만 받는다). */
@font-face{{
  font-family:"Pretendard";
  src:url("{asset("PretendardVariable.woff2")}") format("woff2");
  font-weight:100 900;
  font-display:swap;
}}
*,*::before,*::after{{box-sizing:border-box;margin:0;padding:0}}
:root{{
  --ink:{INK}; --muted:{MUTED}; --faint:{FAINT};
  --line:{LINE}; --bg:{BG}; --card:{CARD};
  --accent:{ACCENT}; --accent-light:{ACCENT_LIGHT};
  --ease-out:{EASE_OUT}; --ease-std:{EASE_STD};
  --wrap:1120px;
}}
html{{scroll-behavior:smooth}}
body{{
  background:var(--bg); color:var(--ink);
  font:16px/1.65 "Pretendard",-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
  -webkit-font-smoothing:antialiased;
}}
.wrap{{max-width:var(--wrap);margin:0 auto;padding:0 24px}}
h1,h2,h3,h4{{text-wrap:balance;line-height:1.2;font-weight:800;letter-spacing:-0.02em}}
h1{{font-size:clamp(48px,9vw,104px);letter-spacing:-0.045em}}
h2{{font-size:clamp(26px,4vw,40px)}}
b,strong{{font-weight:700}}

/* ── 등장 ──────────────────────────────────────────────────────────
   Jakub 레시피: opacity + translateY + blur. blur 가 "초점이 맞는" 느낌을
   만들어 단순 페이드보다 물리적이다. fill-mode:backwards 가 없으면 지연된
   요소가 먼저 한 번 보였다가 사라진 뒤 다시 나타나 깜빡인다. */
@keyframes rise{{from{{opacity:0;transform:translateY(10px);filter:blur(4px)}}
                 to{{opacity:1;transform:none;filter:blur(0)}}}}
[data-reveal]{{opacity:0}}
[data-reveal].in{{animation:rise .5s var(--ease-out) var(--d,0ms) backwards;opacity:1}}

/* 히어로 */
.hero{{padding:clamp(72px,14vh,140px) 0 72px}}
.eyebrow{{color:var(--faint);font-size:13px;letter-spacing:.08em;text-transform:uppercase;font-weight:600}}
.lede{{max-width:640px;margin-top:20px;color:var(--muted);font-size:clamp(16px,2vw,19px)}}
/* 시스템명은 본문과 성격이 달라 한 급 낮춰 윗줄에 얹는다. */
.lede-kicker{{
  display:block;margin-bottom:6px;
  font-size:13px;font-weight:600;letter-spacing:.02em;color:var(--faint);
}}
.stats{{display:flex;gap:40px;margin-top:40px;flex-wrap:wrap}}
.stat b{{display:block;font-size:38px;font-weight:800;font-variant-numeric:tabular-nums;letter-spacing:-0.03em}}
.stat i{{font-style:normal;color:var(--faint);font-size:13px}}
.cta{{display:flex;gap:12px;margin-top:36px;flex-wrap:wrap}}
.btn{{
  display:inline-flex;align-items:center;gap:8px;
  padding:12px 22px;border:1px solid var(--ink);border-radius:8px;
  color:var(--ink);text-decoration:none;font-weight:600;font-size:15px;
  background:transparent;
  transition:background .18s var(--ease-std),color .18s var(--ease-std),transform .18s var(--ease-std);
}}
.btn:hover{{background:var(--ink);color:var(--bg)}}
.btn:active{{transform:translateY(1px)}}
.btn.primary{{background:var(--ink);color:var(--bg)}}
.btn.primary:hover{{background:#000}}
.btn.small{{padding:9px 16px;font-size:14px}}
.chips{{display:flex;gap:8px;margin-top:44px;flex-wrap:wrap}}
.chip{{
  border:1px solid var(--line);background:var(--card);border-radius:999px;
  padding:6px 14px;font-size:13px;color:var(--muted);
  border-left:3px solid var(--c,var(--line));
}}

/* 그레인. 완전한 평면은 인쇄물보다 화면처럼 보인다. 고정 오버레이로 깔아
   스크롤 중 리페인트가 안 생기게 한다(스크롤 컨테이너에 필터를 걸면 모바일
   FPS 가 무너진다). */
body::after{{
  content:"";position:fixed;inset:0;z-index:70;pointer-events:none;opacity:.035;
  background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.82' numOctaves='3'/%3E%3C/filter%3E%3Crect width='140' height='140' filter='url(%23n)'/%3E%3C/svg%3E");
}}

/* 밴드 */
.band{{padding:88px 0;border-top:1px solid var(--line)}}
.band.alt{{background:var(--card)}}
.sub{{color:var(--muted);max-width:620px;margin-top:12px}}
/* 에이전트 구성은 한 줄로 읽혀야 의미가 산다 — 끊기면 숫자 나열이
   두 덩어리로 갈라진다. 폭 제한을 풀고 글자를 한 급 줄인다. 좁은
   화면에서는 자연스럽게 접히게 두고 nowrap 은 쓰지 않는다(가로 넘침). */
.sub.wide{{max-width:none;font-size:15.5px;line-height:1.6}}
@media (max-width:1180px){{.sub.wide{{font-size:15px}}}}

/* 제품 카드 */
/* 동일 폭 3단. 셋이 같은 층위의 도구라 크기로 서열을 매기지 않는다.
   "동일 카드 3장"이 흔한 AI 서명인 건 카드가 글자만 든 빈 상자일 때다.
   여기는 각 카드가 실제 앱 스크린샷을 이고 있어 서로 구분된다. */
.pgrid{{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;margin-top:44px}}
@media (max-width:900px){{.pgrid{{grid-template-columns:1fr}}}}
.pcard{{
  background:var(--card);border:1px solid var(--line);border-radius:14px;
  padding:0 28px 28px;display:flex;flex-direction:column;overflow:hidden;
  transition:transform .22s var(--ease-out),box-shadow .22s var(--ease-out),border-color .22s var(--ease-out);
}}
.band.alt .pcard{{background:var(--bg)}}
.pcard:hover{{transform:translateY(-4px);box-shadow:0 12px 32px rgba(26,26,26,.10);border-color:#c8c8c8}}
/* 스크린샷 — 카드 폭에서 전체를 축소하면 글자가 안 읽히니 위쪽을 잘라
   보여준다. 제품이 뭔지는 상단 제목 띠에서 이미 드러난다. */
.pshot{{
  margin:0 -28px 22px;border-bottom:1px solid var(--line);
  aspect-ratio:16/9;overflow:hidden;background:var(--bg);
}}
.pshot img{{
  width:100%;height:100%;object-fit:cover;object-position:top center;display:block;
  transform:scale(1.01);transition:transform .5s var(--ease-out);
}}
.pcard:hover .pshot img{{transform:scale(1.06)}}

.pcard h3{{font-size:21px;margin-top:14px}}
.ptag{{color:var(--faint);font-size:13px;margin-top:4px;font-weight:600}}
.pdesc{{color:var(--muted);font-size:15px;margin-top:14px}}
.pfeat{{list-style:none;margin:18px 0 22px;display:grid;gap:7px}}
.pfeat li{{font-size:14px;color:var(--muted);padding-left:16px;position:relative}}
.pfeat li::before{{content:"";position:absolute;left:0;top:9px;width:5px;height:5px;border-radius:50%;background:var(--faint)}}
.pcard .btn{{margin-top:auto;align-self:flex-start}}

/* 단계 */
/* 스토리라인. 다섯 칸을 관통하는 선 하나가 순서를 만들고, 각 단계는 그
   선 위의 점이다. 선은 스크롤에 맞춰 왼쪽부터 그어진다 — 진행을 보여주는
   것이지 스크롤을 유도하는 장치가 아니다. */
.steps{{
  list-style:none;position:relative;margin-top:52px;
  display:grid;grid-template-columns:repeat(var(--n),1fr);gap:24px;
}}
.steps::before,.steps::after{{content:"";position:absolute;left:0;right:0;top:5px;height:2px}}
.steps::before{{background:var(--line)}}
/* 기본은 그어진 상태. 스크롤 타임라인을 지원하면 아래에서 0 부터
   다시 그리게 덮어쓴다 — 미지원 브라우저에서 선이 사라지지 않게. */
.steps::after{{background:var(--ink);transform-origin:0 50%;transform:scaleX(1)}}
@supports (animation-timeline: view()){{.steps::after{{transform:scaleX(0)}}}}
@supports (animation-timeline: view()){{
  .steps::after{{animation:draw linear both;animation-timeline:view();
                animation-range:cover 8% cover 62%}}
  @keyframes draw{{to{{transform:scaleX(1)}}}}
}}
.steps li{{position:relative;padding-top:26px}}
.dot{{
  position:absolute;left:0;top:0;width:12px;height:12px;border-radius:50%;
  background:var(--bg);border:2px solid var(--ink);
}}
.band.alt .dot{{background:var(--bg)}}
.num{{display:block;font-size:12px;font-weight:700;color:var(--faint);
     font-variant-numeric:tabular-nums;letter-spacing:.08em}}
.steps h4{{font-size:17px;margin-top:6px}}
.steps p{{color:var(--muted);font-size:14px;margin-top:8px}}
@media (max-width:820px){{
  .steps{{grid-template-columns:1fr;gap:0}}
  .steps::before,.steps::after{{top:0;bottom:0;left:5px;right:auto;width:2px;height:auto}}
  .steps::after{{transform-origin:50% 0;transform:scaleY(0)}}
  @supports (animation-timeline: view()){{
    @keyframes draw{{to{{transform:scaleY(1)}}}}
  }}
  .steps li{{padding:0 0 26px 28px}}
  .dot{{top:4px}}
}}

/* 연구 분야 */
/* 인덱스 행. 제품(벤토)·스토리(카드 그리드)와 계열이 겹치지 않게 카드를 뺐다.
   행마다 위아래 선을 다 긋지 않고 위쪽 한 줄만 쓴다. */
.sgrid{{display:grid;
        /* min() 이 없으면 뷰포트가 380px 보다 좁을 때 그 값을 그대로 강제해
           페이지가 가로로 넘친다 (390px 에서 14px 초과 확인). */
        grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));
        gap:0 48px;margin-top:40px;list-style:none}}
.srow{{display:flex;align-items:flex-start;gap:14px;padding:20px 0;border-top:1px solid var(--line)}}

.sbody{{flex:1;min-width:0}}
.sbody b{{display:block;font-size:16px}}
.sbody p{{color:var(--muted);font-size:14px;margin-top:5px}}
.snum{{
  flex:none;text-align:right;font-size:26px;font-weight:800;line-height:1;
  font-variant-numeric:tabular-nums;letter-spacing:-0.02em;color:var(--c);
}}
.snum i{{display:block;font-style:normal;font-size:11px;font-weight:700;
        letter-spacing:.08em;color:var(--faint);margin-top:5px}}

/* 에이전트 */
.acats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-top:44px}}
.acat{{display:flex;align-items:center;gap:10px;background:var(--bg);border:1px solid var(--line);
  border-radius:10px;padding:14px 16px}}
.band.alt .acat{{background:var(--card)}}

.acat b{{font-size:14px;font-weight:600}}
.acat i{{margin-left:auto;font-style:normal;color:var(--faint);font-size:13px;font-variant-numeric:tabular-nums}}

/* 마퀴 — 장식이므로 hover 로 멈추고 reduced-motion 에서는 정지한다.
   두 벌을 이어 붙이고 -50% 까지만 움직이면 이음매가 보이지 않는다. */
.marquee{{margin-top:56px;overflow:hidden;
  -webkit-mask-image:linear-gradient(90deg,transparent,#000 12%,#000 88%,transparent);
          mask-image:linear-gradient(90deg,transparent,#000 12%,#000 88%,transparent)}}
@keyframes slide{{from{{transform:translateX(0)}}to{{transform:translateX(-50%)}}}}
.mtrack{{display:flex;gap:28px;width:max-content;animation:slide 72s linear infinite;will-change:transform}}
/* 상시 회전. 스크롤에 묶으면 스크롤을 멈추는 순간 같이 서버려서
   "계속 움직인다"는 인상이 안 남는다. 대신 hover 로 세울 수 있게 둔다. */
.marquee:hover .mtrack{{animation-play-state:paused}}
.mtrack span{{color:var(--faint);font-size:13px;white-space:nowrap;font-weight:500}}



/* ── 스크롤 진행 막대 ────────────────────────────────────────────────
   긴 페이지(스토리 45장)에서 현재 위치를 알려주는 상태 표시다. 스크롤을
   유도하는 문구가 아니라 피드백이고, JS 없이 스크롤 타임라인으로만 돈다. */
.prog{{position:fixed;inset:0 0 auto 0;height:2px;z-index:60;pointer-events:none;
      background:var(--ink);transform-origin:0 50%;transform:scaleX(0)}}
@supports (animation-timeline: scroll()){{
  .prog{{animation:grow linear both;animation-timeline:scroll(root)}}
  @keyframes grow{{to{{transform:scaleX(1)}}}}
}}

/* ── 히어로: 문구 | 워크플로우 2열 ────────────────────────────────────
   DNA 나선은 마스크로 흐린 배경이라 본문과 겹쳐도 됐다. 이 패널은 읽으라고
   두는 것이라 겹치면 안 된다. 그래서 히어로만 그리드로 쪼갠다. wrap 이
   max-width:1120px 고정이라 1280 폭에서는 좌우 여백이 80px 뿐이었다 —
   절대 배치로는 자리가 안 나온다. */
.hero{{position:relative;isolation:isolate}}
.hero-grid{{
  display:grid;grid-template-columns:minmax(0,1fr) minmax(0,520px);
  gap:48px;align-items:center;
}}
.hero-in{{position:relative;z-index:1;min-width:0}}

/* ── 워크플로우 패널 ──────────────────────────────────────────────────
   8초에 한 바퀴. 단계는 의존 깊이로 묶여 같은 깊이끼리 동시에 켜진다 —
   실제 Orchestrator 가 그렇게 돌고, 한 줄씩 순차로 켜면 6단계가 8초에
   안 들어간다. */
.wfviz{{min-width:0}}
.sr-only{{
  position:absolute;width:1px;height:1px;padding:0;margin:-1px;
  overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0;
}}
.wf-card{{
  /* 흰 카드는 페이지에서 떠 보인다. 배경(#f5f5f5)에 흰색을 얇게 얹어
     거의 같은 색으로 두고, 테두리와 아주 옅은 그림자로만 경계를 만든다.
     불투명한 흰색이 아니라 반투명이라 배경이 그대로 비친다. */
  background:rgba(255,255,255,.42);
  border:1px solid rgba(0,0,0,.07);border-radius:14px;
  padding:18px 20px 16px;
  box-shadow:0 1px 2px rgba(0,0,0,.02),0 10px 30px -24px rgba(0,0,0,.22);
  /* 가장 긴 템플릿(8단계) 기준으로 높이를 못 박는다. 안 잡으면 카드가
     354~505px 사이를 오가며 8초마다 테두리가 움직인다. */
  height:505px;display:flex;flex-direction:column;
}}
.wf-head{{display:flex;align-items:center;gap:10px;min-height:22px}}
.wf-chip{{
  font-size:11px;font-weight:700;letter-spacing:.06em;
  padding:3px 8px;border-radius:5px;color:#fff;background:var(--wf,{ACCENT});
}}
.wf-name{{font-size:13px;font-weight:600;color:var(--ink);letter-spacing:-0.01em}}
.wf-body{{flex:1;margin-top:14px;min-height:0}}
.wf-svg{{display:block;width:100%;height:100%;overflow:visible}}
.wf-foot{{
  margin-top:12px;padding-top:10px;border-top:1px solid var(--line);
  font-size:11px;color:var(--faint);min-height:16px;
  font-variant-numeric:tabular-nums;
}}

/* 노드 상자. 상태는 클래스가 아니라 속성으로 둔다 — JS 가 매 프레임이
   아니라 상태가 바뀔 때만 건드리고, CSS transition 이 나머지를 한다. */
.wf-node text{{
  /* 아직 안 돈 단계도 읽혀야 한다. --faint(#999) 로 두면 대비가 2.8 로
     WCAG AA(4.5) 에 못 미쳤다. --muted(#666) 면 5.7 이고, 다 돈 단계의
     잉크색과는 여전히 구별된다. */
  font-size:8.6px;font-weight:500;fill:var(--muted);text-anchor:middle;
  transition:fill .35s {EASE_STD};
}}
.wf-node rect{{
  /* 카드만 반투명이고 상자는 불투명하다. 카드는 배경이고 상자가 내용이라,
     내용까지 비치면 흐름도가 배경에 묻힌다. 상자가 불투명해야 반투명한
     카드 위에서 또렷하게 뜬다. */
  fill:#ffffff;stroke:var(--line);stroke-width:1;
  transition:stroke .35s {EASE_STD},fill .35s {EASE_STD},stroke-width .35s {EASE_STD};
}}
.wf-node[data-s="run"] text{{fill:var(--ink);font-weight:600}}
.wf-node[data-s="run"] rect{{stroke:var(--wf,{ACCENT});stroke-width:1.8}}
.wf-node[data-s="done"] text{{fill:var(--ink)}}
/* 완료를 액센트로 꽉 채우면 카드가 통째로 색이 되어 시끄럽다. 테두리만
   액센트로 두고 안쪽은 아주 옅게 깐다. */
.wf-node[data-s="done"] rect{{stroke:var(--wf,{ACCENT});fill:#ebf5f4}}

/* 시스템 에이전트(Intent · Story Matcher · Orchestrator)는 도메인
   에이전트와 성격이 달라 한 급 눌러 둔다 — 앱에서도 회색 카테고리다.
   이게 있어야 '연구를 하는 에이전트'가 어느 것인지 구분된다. */
.wf-node[data-sys="1"] text{{font-weight:400}}
.wf-node[data-sys="1"][data-s="done"] rect{{stroke:#b3bbb9;fill:#f1f1f1}}
.wf-node[data-sys="1"][data-s="run"] rect{{stroke:#9aa3a1}}
.wf-node[data-sys="1"][data-s="done"] text{{fill:var(--muted)}}
.wf-node[data-sys="1"] .wf-check{{stroke:#9aa3a1}}
.wf-node[data-sys="1"] .wf-spin{{stroke:#9aa3a1}}

.wf-check{{stroke:var(--wf,{ACCENT});stroke-width:1.6;fill:none;
  stroke-linecap:round;stroke-linejoin:round;opacity:0}}
.wf-node[data-s="done"] .wf-check{{opacity:1;transition:opacity .2s {EASE_STD} .12s}}
/* 실행 중 표시. 반복 펄스는 이 페이지의 모션 원칙에서 금지라, 점멸 대신
   한 방향으로 도는 호를 쓴다 — 주목을 끌지 않고 '돌고 있다'만 말한다. */
.wf-spin{{stroke:var(--wf,{ACCENT});stroke-width:1.6;fill:none;
  stroke-linecap:round;opacity:0;
  /* SVG 요소의 transform-box 초기값은 view-box 다. 이걸 안 바꾸면
     transform-origin:center 가 '이 호의 중심'이 아니라 'viewBox 의
     중심'을 뜻해서, 회전시킨 호가 카드 밖으로 날아가 페이지 아래에
     떠 있었다. fill-box 라야 제 자리에서 돈다. */
  transform-box:fill-box;transform-origin:center}}
.wf-node[data-s="run"] .wf-spin{{opacity:1;animation:wfspin 1.1s linear infinite}}
@keyframes wfspin{{to{{transform:rotate(360deg)}}}}

/* 간선 — 선 + 화살촉. 선행 단계가 끝나는 순간 그려진다. */
.wf-edge line{{
  stroke:var(--line);stroke-width:1.4;
  stroke-dasharray:var(--len);stroke-dashoffset:var(--len);
  transition:stroke-dashoffset .4s {EASE_OUT},stroke .4s {EASE_STD};
}}
.wf-arrow{{fill:var(--line);opacity:0;transition:opacity .3s {EASE_STD} .18s,fill .4s {EASE_STD}}}
.wf-edge[data-s="on"] line{{stroke-dashoffset:0;stroke:var(--wf,{ACCENT})}}
.wf-edge[data-s="on"] .wf-arrow{{opacity:1;fill:var(--wf,{ACCENT})}}

/* 완료 파열. 방사형 선 + 점, 600ms 한 번. */
.wf-burst line,.wf-burst circle{{stroke:var(--wf,{ACCENT});fill:none;
  stroke-width:1.5;stroke-linecap:round}}

/* 등장 · 퇴장 */
.wf-card{{transition:opacity .4s {EASE_STD},transform .4s {EASE_OUT}}}
.wfviz[data-phase="out"] .wf-card{{opacity:0;transform:translateY(-6px)}}

@media (max-width:1240px){{
  .hero-grid{{grid-template-columns:minmax(0,1fr) minmax(0,430px);gap:32px}}
}}
/* 두 열이 더는 안 되는 폭에서는 패널을 접는다. 세로로 쌓으면 히어로가
   한 화면을 넘고, 첫 화면에서 CTA 가 밀려난다. */
@media (max-width:1100px){{
  .hero-grid{{grid-template-columns:minmax(0,1fr)}}
  .wfviz{{display:none}}
}}

/* 워드마크 — 앱의 스크램블 모티프를 그대로 가져왔다. 한 번만 돈다. */
#wordmark{{display:inline-block;font-variant-ligatures:none}}
#wordmark .g{{color:var(--line)}}

/* 카운터 — 숫자가 이 페이지의 주장이라 시선을 먼저 가져간다. */
.stat b{{font-variant-numeric:tabular-nums}}

/* 마그네틱 버튼 — 커서 쪽으로 살짝 끌린다. 눌리는 대상이라는 신호. */
.btn.mag{{will-change:transform}}

/* 스포트라이트 — 포인터 위치에 은은한 빛. 어느 카드가 대상인지 알려준다. */
.pcard{{position:relative;overflow:hidden}}
.pcard::before{{
  content:"";position:absolute;inset:0;border-radius:inherit;pointer-events:none;
  opacity:0;transition:opacity .25s var(--ease-std);
  background:radial-gradient(240px circle at var(--mx,50%) var(--my,50%),
             rgba(26,26,26,.075),transparent 62%);
}}
.pcard:hover::before{{opacity:1}}

/* 인덱스 행 — 호버 시 액센트가 왼쪽에서 차오른다. */
.srow{{position:relative;transition:padding-left .25s var(--ease-out)}}
.srow::before{{
  content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--c);
  transform:scaleY(0);transform-origin:50% 0;transition:transform .3s var(--ease-out);
}}
.srow:hover{{padding-left:14px}}
.srow:hover::before{{transform:scaleY(1)}}
.srow:hover .snum{{transform:scale(1.08)}}
.snum{{transition:transform .3s var(--ease-out)}}

/* ── 아이콘 ───────────────────────────────────────────────────────────
   Tabler(MIT) 라인 아이콘을 인라인해서 쓴다. stroke 가 currentColor 라
   색은 부모에서 물려받고, 크기는 여기서만 정한다. 이모지를 쓰지 않는 건
   OS 마다 모양이 다르고 다색이라 페이지 팔레트와 싸우기 때문이다. */
svg{{display:block;width:100%;height:100%;stroke-width:1.6}}
.chip .ico{{width:15px;height:15px;flex:none;color:var(--c)}}
.chip{{display:inline-flex;align-items:center;gap:7px}}
.pico{{width:30px;height:30px;color:var(--ink);stroke-width:1.5}}
.sico{{width:21px;height:21px;color:var(--c);flex:none;margin-top:1px}}
.aico{{width:19px;height:19px;color:var(--muted);flex:none}}

/* 푸터 */
.fbrand{{display:flex;align-items:center;gap:14px}}
.fbrand img{{height:30px;width:auto;flex:none}}
footer{{border-top:1px solid var(--line);padding:40px 0;background:var(--card)}}
.frow{{display:flex;justify-content:space-between;align-items:center;gap:24px;flex-wrap:wrap}}
.frow p{{color:var(--faint);font-size:13px;margin-top:2px}}
.frow p a{{color:var(--muted)}}
footer nav{{display:flex;gap:20px}}
footer nav a{{color:var(--muted);text-decoration:none;font-size:14px}}
footer nav a:hover{{color:var(--ink)}}

/* 포커스 링. 키보드로 다니는 사람에게 지금 어디인지 알려주는 유일한 신호다. */
:focus-visible{{
  outline:2px solid var(--accent);outline-offset:3px;border-radius:4px;
}}
.skip-link{{
  position:absolute;left:16px;top:-56px;z-index:80;
  background:var(--ink);color:var(--bg);padding:10px 16px;border-radius:8px;
  font-size:14px;font-weight:600;text-decoration:none;
  transition:top .18s var(--ease-std);
}}
.skip-link:focus{{top:16px}}

/* 우측 상단 — Intro 영상 버튼 + 언어 토글. 둘을 한 묶음으로 고정해야
   언어 토글 폭이 바뀌어도 서로 겹치지 않는다. */
.topright{{position:fixed;top:16px;right:16px;z-index:10;
  display:flex;align-items:center;gap:8px}}

/* Intro 영상 버튼 — 라벨은 KO/EN 공통. 언어 토글과 같은 알약 모양, 글자는 한 단계 진하게 */
.vbtn{{display:inline-flex;align-items:center;gap:7px;cursor:pointer;
  background:var(--card);border:1px solid var(--line);border-radius:999px;
  padding:8px 14px 8px 12px;font:600 12px/1 inherit;color:var(--ink);
  transition:background .16s var(--ease-std),color .16s var(--ease-std),border-color .16s var(--ease-std)}}
.vbtn:hover{{background:var(--ink);color:var(--bg);border-color:var(--ink)}}
.vbtn:focus-visible{{outline:2px solid var(--accent);outline-offset:2px}}
.vbtn svg{{width:9px;height:10px;fill:currentColor}}

/* 피드백 버튼 — Intro 와 같은 알약. 영상 유무와 상관없이 늘 보인다. */
.fbtn{{display:inline-flex;align-items:center;cursor:pointer;
  background:var(--card);border:1px solid var(--line);border-radius:999px;
  padding:8px 14px;font:600 12px/1 inherit;color:var(--ink);
  transition:background .16s var(--ease-std),color .16s var(--ease-std),border-color .16s var(--ease-std)}}
.fbtn:hover{{background:var(--ink);color:var(--bg);border-color:var(--ink)}}
.fbtn:focus-visible{{outline:2px solid var(--accent);outline-offset:2px}}

/* 피드백 창 — 영상 창과 같은 네이티브 <dialog> (Esc 로 닫힘, 포커스 가둠) */
.fdlg{{border:1px solid var(--line);border-radius:14px;padding:24px;
  background:var(--card);color:var(--ink);
  width:min(520px,calc(100vw - 32px));max-height:calc(100vh - 32px);margin:auto}}
.fdlg::backdrop{{background:rgba(10,10,10,.55)}}
.fdlg[open]{{animation:vdlg-in .26s var(--ease-out)}}
.fdlg h2{{font-size:18px;font-weight:700;margin-bottom:6px}}
.fdlg .fhint{{font-size:13px;color:var(--muted);margin-bottom:16px}}
.fdlg label{{display:block;font-size:13px;font-weight:600;margin:12px 0 6px}}
.fdlg textarea,.fdlg input{{width:100%;font:15px/1.5 inherit;color:var(--ink);
  background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 12px}}
.fdlg textarea{{resize:vertical;min-height:120px}}
.fdlg textarea:focus-visible,.fdlg input:focus-visible{{outline:2px solid var(--accent);outline-offset:1px}}
.fdlg .fhp{{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}}
.fdlg .fstatus{{min-height:20px;margin-top:12px;font-size:13px;color:var(--muted)}}
.fdlg .fstatus[data-kind="ok"]{{color:var(--ink);font-weight:600}}
.fdlg .factions{{display:flex;justify-content:flex-end;gap:8px;margin-top:8px}}
.fdlg .factions button{{cursor:pointer;border-radius:999px;padding:9px 18px;font:600 13px/1 inherit;
  border:1px solid var(--line);background:var(--card);color:var(--ink)}}
.fdlg .factions .fsend{{background:var(--ink);color:var(--bg);border-color:var(--ink)}}
.fdlg .factions button:disabled{{opacity:.5;cursor:default}}
.fdlg .factions button:focus-visible{{outline:2px solid var(--accent);outline-offset:2px}}

/* 영상 창 — 네이티브 <dialog>: Esc 로 닫히고 포커스가 창 안에 갇힌다 */
.vdlg{{border:0;padding:0;background:transparent;max-width:none;max-height:none;
  width:min(960px,calc(100vw - 32px));
  margin:auto}}  /* 전역 초기화(margin:0)가 브라우저의 가운데 정렬을 지운다 — 되살린다 */
.vdlg::backdrop{{background:rgba(10,10,10,.72)}}
.vdlg[open]{{animation:vdlg-in .26s var(--ease-out)}}
@keyframes vdlg-in{{from{{opacity:0;transform:translateY(8px) scale(.98)}}to{{opacity:1;transform:none}}}}
.vdlg video{{display:block;width:100%;aspect-ratio:16/9;background:#000;border-radius:12px}}
.vdlg .vclose{{position:absolute;top:-44px;right:0;width:36px;height:36px;cursor:pointer;
  border:0;border-radius:999px;background:rgba(255,255,255,.14);color:#fff;font:400 22px/1 inherit}}
.vdlg .vclose:hover{{background:rgba(255,255,255,.26)}}
.vdlg .vclose:focus-visible{{outline:2px solid #fff;outline-offset:2px}}
.vdlg{{overflow:visible}}

/* 언어 토글 */
.lang{{display:flex;gap:2px;
  background:var(--card);border:1px solid var(--line);border-radius:999px;padding:3px}}
.lang button{{border:0;background:transparent;color:var(--faint);cursor:pointer;
  padding:5px 13px;border-radius:999px;font:600 12px/1 inherit;
  transition:background .16s var(--ease-std),color .16s var(--ease-std)}}
.lang button[aria-pressed="true"]{{background:var(--ink);color:var(--bg)}}

@media (max-width:640px){{
  .stack li{{grid-template-columns:28px 1fr;row-gap:4px}}
  .stack code,.stack p{{grid-column:2}}
  .stats{{gap:24px}}
}}

/* 접근성 — 모든 모션은 여기서 멈춘다. 최종 상태는 유지되므로 레이아웃이
   깨지지 않는다. motionsites.ai 에는 이 블록이 없었다. */
@media (prefers-reduced-motion: reduce){{
  *,*::before,*::after{{
    animation-duration:.01ms !important;
    animation-iteration-count:1 !important;
    transition-duration:.01ms !important;
    scroll-behavior:auto !important;
  }}
  [data-reveal]{{opacity:1}}
  .mtrack{{animation:none;transform:none}}
  .prog{{display:none}}
  .steps li{{transform:none !important;opacity:1 !important}}
  .steps::after{{transform:none !important}}
  .btn.mag{{transform:none !important}}
  .pcard::before{{display:none}}
  .pcard:hover .pshot img{{transform:none}}
  /* 나선은 JS 의 RM 분기에서 정지 프레임 한 장만 그린다. */
  .srow:hover{{padding-left:0}}
}}"""


def js() -> str:
    return """
// 모션 총괄 스위치. 아래 인터랙션은 전부 이걸 먼저 본다.
var RM = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// ── 워드마크 스크램블 ─────────────────────────────────────────────────
// 앱(text_scramble.py)의 모티프. 주기적으로 다시 풀리고, 호버하면 즉시 돈다.
// 화면 밖으로 나가면 타이머를 멈춘다 — 안 보이는 걸 돌릴 이유가 없다.
(function () {
  var el = document.getElementById('wordmark');
  if (!el) return;
  var word = el.dataset.word || el.textContent;
  if (RM) { el.textContent = word; return; }
  var duds = 'ACGTUXZ#%*/\\|<>';
  var running = false;

  function run() {
    if (running) return;
    running = true;
    var frame = 0;
    var until = word.split('').map(function (_, i) { return 6 + i * 5; });
    (function tick() {
      var out = '', done = 0;
      for (var i = 0; i < word.length; i++) {
        if (frame >= until[i]) { out += word[i]; done++; }
        else out += '<span class="g">' + duds[(Math.random() * duds.length) | 0] + '</span>';
      }
      el.innerHTML = out;
      frame++;
      if (done < word.length) requestAnimationFrame(tick);
      else running = false;
    })();
  }

  var timer = 0;
  function start() { if (!timer) timer = setInterval(run, 7000); }
  function stop() { clearInterval(timer); timer = 0; }
  run(); start();
  el.addEventListener('pointerenter', run);
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (en) {
      en[0].isIntersecting ? start() : stop();
    }, { threshold: 0 }).observe(el);
  }
})();

// ── 통계 카운터 ───────────────────────────────────────────────────────
// 55 / 45 / 8 이 이 페이지의 주장이라 시선을 먼저 가져간다. 한 번만 돈다.
(function () {
  var els = document.querySelectorAll('[data-count]');
  if (!els.length) return;
  if (RM || !('IntersectionObserver' in window)) {
    els.forEach(function (n) { n.textContent = n.dataset.count; });
    return;
  }
  var io = new IntersectionObserver(function (ens) {
    ens.forEach(function (en) {
      var el = en.target;
      if (!en.isIntersecting) { el.dataset.ran = ''; return; }  // 나가면 다시 셀 준비
      if (el.dataset.ran) return;
      el.dataset.ran = '1';
      var to = +el.dataset.count, t0 = 0;
      requestAnimationFrame(function step(t) {
        if (!t0) t0 = t;
        var k = Math.min((t - t0) / 900, 1);
        el.textContent = Math.round(to * (1 - Math.pow(1 - k, 3)));
        if (k < 1) requestAnimationFrame(step);
      });
    });
  }, { threshold: 0.6 });
  els.forEach(function (n) { io.observe(n); });
})();

// ── 스포트라이트 + 마그네틱 ────────────────────────────────────────────
// 포인터 좌표는 CSS 사용자 정의 속성으로만 넘긴다. 프레임마다 레이아웃을
// 다시 계산하지 않도록 rAF 로 한 번씩 묶어서 쓴다.
(function () {
  if (RM) return;
  var pending = null;
  function flush() {
    pending && pending(); pending = null;
  }
  document.querySelectorAll('.pcard').forEach(function (c) {
    c.addEventListener('pointermove', function (ev) {
      var b = c.getBoundingClientRect();
      var x = ev.clientX - b.left, y = ev.clientY - b.top;
      if (!pending) requestAnimationFrame(flush);
      pending = function () {
        c.style.setProperty('--mx', x + 'px');
        c.style.setProperty('--my', y + 'px');
      };
    });
  });
  document.querySelectorAll('.btn.mag').forEach(function (b) {
    var rafId = 0;
    b.addEventListener('pointermove', function (ev) {
      var r = b.getBoundingClientRect();
      var dx = (ev.clientX - (r.left + r.width / 2)) * 0.22;
      var dy = (ev.clientY - (r.top + r.height / 2)) * 0.3;
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(function () {
        b.style.transform = 'translate(' + dx + 'px,' + dy + 'px)';
      });
    });
    b.addEventListener('pointerleave', function () {
      cancelAnimationFrame(rafId);
      b.style.transform = '';
    });
  });
})();

// 등장 — 양방향. 관찰을 끊지 않아서 위로 되돌아가도 다시 들어온다.
// 화면에 걸쳐 있는 동안 클래스를 빼면 깜빡이므로, 완전히 밖으로 나갔을 때만
// 초기화한다.
(function () {
  var els = document.querySelectorAll('[data-reveal]');
  if (!('IntersectionObserver' in window)) {
    els.forEach(function (n) { n.classList.add('in'); });
    return;
  }
  // 관찰자를 둘로 나눈다. IntersectionObserver 는 "임계값을 넘는 순간"에만
  // 발화하므로, 하나로 처리하면 요소가 비교차가 된 그 한 번의 발화 때만
  // 초기화를 판단하게 되고 그 시점엔 아직 화면에 걸쳐 있어서 영영 초기화가
  // 안 된다(실제로 되돌아온 뒤 47개 전부 in 으로 남는 걸 확인했다).
  //   ioIn  : 화면 안으로 들어오면 표시
  //   ioOut : 화면에서 한 뷰포트의 25% 이상 벗어나면 초기화
  var ioIn = new IntersectionObserver(function (entries) {
    entries.forEach(function (en) {
      if (en.isIntersecting) en.target.classList.add('in');
    });
  }, { rootMargin: '0px 0px -12% 0px', threshold: 0.08 });
  els.forEach(function (n) { ioIn.observe(n); });

  if (!RM) {
    var ioOut = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) en.target.classList.remove('in');
      });
    }, { rootMargin: '25% 0px 25% 0px', threshold: 0 });
    els.forEach(function (n) { ioOut.observe(n); });
  }
})();


// 언어 — 정적 페이지라 세션이 없다. localStorage 에 담고,
// 앱으로 넘어갈 때 ?lang= 으로 넘겨 Streamlit 쪽과 이어준다.
(function () {
  var KEY = 'copal_lang';
  function apply(lang) {
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-ko]').forEach(function (n) {
      var v = n.getAttribute('data-' + lang);
      if (v !== null) n.textContent = v;
    });
    document.querySelectorAll('.lang button').forEach(function (b) {
      b.setAttribute('aria-pressed', String(b.dataset.lang === lang));
    });
    document.querySelectorAll('a[href^="/app/"]').forEach(function (a) {
      var u = a.getAttribute('href').split('?')[0];
      a.setAttribute('href', u + '?lang=' + lang);
    });
    try { localStorage.setItem(KEY, lang); } catch (e) {}
  }
  // 우선순위: ?lang= → 저장된 선택 → 브라우저 언어 → 한국어
  var initial = 'ko';
  try {
    var q = new URLSearchParams(location.search).get('lang');
    initial = (q === 'ko' || q === 'en') ? q
            : localStorage.getItem(KEY)
              || ((navigator.language || '').slice(0, 2) === 'en' ? 'en' : 'ko');
  } catch (e) {}
  document.querySelectorAll('.lang button').forEach(function (b) {
    b.addEventListener('click', function () { apply(b.dataset.lang); });
  });
  apply(initial);
})();


// 소개 영상 — 파일은 저장소 밖 media/ 에 있고 nginx 의 /media/ 가 내보낸다.
// 영상이 없는 설치본(GitHub 에서 받아 로컬로 띄운 경우)에서 빈 플레이어가
// 뜨지 않도록, 한국어판이 실제로 있을 때만 버튼을 드러낸다.
// 영문판은 아직 없을 수 있다 — EN 으로 열었는데 파일이 없으면 한국어판으로
// 바꿔 튼다. 그래서 영문판은 media/ 에 파일만 넣으면 코드 수정 없이 붙는다.
(function () {
  var SRC = { ko: '/media/copal_promo_ko.mp4', en: '/media/copal_promo_en.mp4' };
  var btn = document.querySelector('.vbtn');
  var dlg = document.querySelector('.vdlg');
  if (!btn || !dlg || typeof dlg.showModal !== 'function') return;
  var video = dlg.querySelector('video');

  fetch(SRC.ko, { method: 'HEAD' }).then(function (r) {
    if (r.ok) btn.hidden = false;
  }).catch(function () {});

  function lang() { return document.documentElement.lang === 'en' ? 'en' : 'ko'; }

  video.addEventListener('error', function () {
    // 영문판이 없을 때 한 번만 한국어판으로 물러난다(무한 반복 방지).
    if (video.getAttribute('src') === SRC.en) {
      video.setAttribute('src', SRC.ko);
      video.play().catch(function () {});
    }
  });

  btn.addEventListener('click', function () {
    var want = SRC[lang()];
    if (video.getAttribute('src') !== want) video.setAttribute('src', want);
    dlg.showModal();
    video.play().catch(function () {});   // 자동재생이 막히면 컨트롤로 시작
  });
  dlg.querySelector('.vclose').addEventListener('click', function () { dlg.close(); });
  // 창 바깥(배경)을 누르면 닫는다
  dlg.addEventListener('click', function (ev) { if (ev.target === dlg) dlg.close(); });
  dlg.addEventListener('close', function () { video.pause(); btn.focus(); });
})();


// 피드백 — 서버 파일에 쌓이고, 설정돼 있으면 Notion 에도 한 행씩 들어간다.
// 받는 곳은 nginx 의 /api/feedback 하나뿐이다(속도·크기 제한도 거기서).
// 안내 문구는 글리프 검사를 타도록 마크업(.fmsgs 의 data-ko/en)에 둔다.
(function () {
  var btn = document.querySelector('.fbtn');
  var dlg = document.querySelector('.fdlg');
  if (!btn || !dlg || typeof dlg.showModal !== 'function') return;
  var form = dlg.querySelector('form');
  var msg = form.querySelector('[name=message]');
  var status = dlg.querySelector('.fstatus');
  var send = dlg.querySelector('.fsend');

  function lang() { return document.documentElement.lang === 'en' ? 'en' : 'ko'; }
  function say(key, kind) {
    var n = dlg.querySelector('.fmsgs [data-key="' + key + '"]');
    status.textContent = n ? n.getAttribute('data-' + lang()) : '';
    status.setAttribute('data-kind', kind || '');
  }

  btn.addEventListener('click', function () { say('', ''); dlg.showModal(); msg.focus(); });
  dlg.querySelector('.fcancel').addEventListener('click', function () { dlg.close(); });
  dlg.addEventListener('click', function (ev) { if (ev.target === dlg) dlg.close(); });
  dlg.addEventListener('close', function () { btn.focus(); });

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (!msg.value.trim()) { say('empty', 'err'); msg.focus(); return; }
    send.disabled = true;
    say('sending', '');
    fetch('/api/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: msg.value,
        website: form.querySelector('[name=website]').value,
        lang: lang(),
        page: 'landing'
      })
    }).then(function (r) {
      if (r.ok) { form.reset(); say('ok', 'ok'); }
      else if (r.status === 429) { say('rate', 'err'); }
      else { say('err', 'err'); }
    }).catch(function () { say('err', 'err'); })
      .then(function () { send.disabled = false; });
  });
})();"""



def workflow_module() -> str:
    """히어로의 워크플로우 재생기.

    왜 SVG 인가:
        본체가 노드·간선·한글 라벨이다. 캔버스로 그리면 DPR 마다 글자를
        직접 관리해야 하고, WebGL 이면 폴백 경로가 하나 더 생긴다. SVG 는
        어느 화면에서도 글자가 선명하고 CSS transition 을 그대로 쓴다.
        예전 나선이 쓰던 three.js 688 KB 가 통째로 빠졌다.

    왜 깊이로 묶는가:
        8초 안에 6단계를 한 줄씩 켜면 단계당 1초가 안 나온다. depends_on
        으로 깊이를 계산해 같은 깊이를 동시에 켜면 여유가 생기고, 실제
        Orchestrator 의 동작과도 맞는다.

    모션 원칙(파일 헤더)을 지킨다: 반복 펄스 없음(도는 호로 대신),
    transform/opacity/stroke 만 애니메이트, prefers-reduced-motion 이면
    첫 템플릿의 완료 상태를 정지 화면으로 두고 끝낸다.
    """
    return """
const NS = 'http://www.w3.org/2000/svg';
const root = document.querySelector('.wfviz');
if (root) {
  const card = root.querySelector('.wf-card');
  const chip = root.querySelector('.wf-chip');
  const name = root.querySelector('.wf-name');
  const svg  = root.querySelector('.wf-svg');
  const foot = root.querySelector('.wf-status');
  let specs = [];
  try { specs = JSON.parse(root.dataset.specs || '[]'); } catch (e) {}

  if (specs.length) {
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    // 8초 예산. 합이 정확히 8000 이어야 한다.
    const ENTER = 450, BURST = 600, EXIT = 450;
    const STEPS = 8000 - ENTER - BURST - EXIT;   // 6500

    // ㄹ 자 흐름. 앱(workflow_panel.py _layout_two_row)이 하는 것과 같다 —
    // 한 줄을 좌→우로 채우고 turn 해서 다음 줄을 우→좌로 되돌아온다.
    // 앱은 4열이라 가로 880px 이 필요한데 이 열은 420px 이므로 3열로 줄이고
    // 레벨 7~9 를 3줄로 접는다. 접는 규칙만 다르고 모양은 같다.
    const COLS = 3;
    const NW = 92, NH = 34, GAP_X = 10, TURN_Y = 22, VGAP = 8, PAD = 4;
    const VBW = COLS * NW + (COLS - 1) * GAP_X + PAD * 2;   // = 300
    // 템플릿마다 단계 수가 5~8 로 다르다. viewBox 높이를 실제 줄 수에
    // 맞추면 카드가 354~505px 사이를 오가며 8초마다 테두리가 움직이고,
    // 스케일이 달라져 글자 크기까지 같이 흔들린다. 가장 긴 템플릿 기준으로
    // 높이를 고정하고 짧은 것은 가운데로 모은다 — 카드 높이도 글자 크기도
    // 사이클 내내 그대로다.
    // 모든 템플릿이 공유할 viewBox 높이. layout() 이 정의된 뒤에 채운다.
    let MAXH = 0;
    const el = (t, a) => { const n = document.createElementNS(NS, t);
      for (const k in a) n.setAttribute(k, a[k]); return n; };
    const lang = () => (document.documentElement.lang === 'en' ? 'en' : 'ko');

    // 상태 문구는 여기 한 곳에서만 만든다. data-ko/en 을 같이 달아 두면
    // 재생 중에 언어를 바꿔도 기존 apply() 가 [data-ko] 를 훑으면서 함께
    // 갈아끼운다 — 안 달았을 때는 다음 사이클까지 한국어로 남아 있었다.
    function say(ko, en) {
      foot.setAttribute('data-ko', ko);
      foot.setAttribute('data-en', en);
      foot.textContent = lang() === 'en' ? en : ko;
    }

    let timers = [], cycle = 0, running = false;
    const later = (fn, ms) => timers.push(setTimeout(fn, ms));
    const clear = () => { timers.forEach(clearTimeout); timers = []; };

    // 레벨 목록 → ㄹ 자 배치. 앱의 _layout_two_row 를 줄 수만 일반화했다.
    function layout(spec) {
      const nlv = spec.depth;
      const byLevel = [];
      for (let l = 1; l <= nlv; l++)
        byLevel.push(spec.steps.map((s, i) => ({ s: s, i: i }))
                               .filter(x => x.s.l === l));

      const rows = [];
      for (let i = 0; i < byLevel.length; i += COLS) rows.push(byLevel.slice(i, i + COLS));

      const pos = {};       // 노드 인덱스 → {x, y}
      let y = PAD, H = PAD;
      rows.forEach((row, r) => {
        const maxB = row.reduce((m, lv) => Math.max(m, lv.length), 1);
        const rh = maxB * NH + (maxB - 1) * VGAP;
        row.forEach((lv, i) => {
          // 홀수 줄은 오른쪽에서 왼쪽으로 되돌아온다. 이게 ㄹ 모양을 만든다.
          const col = (r % 2 === 0) ? i : (COLS - 1 - i);
          const x = PAD + col * (NW + GAP_X);
          const lh = lv.length * NH + (lv.length - 1) * VGAP;
          const sy = y + (rh - lh) / 2;
          lv.forEach((n, k) => { pos[n.i] = { x: x, y: sy + k * (NH + VGAP) }; });
        });
        y += rh + TURN_Y;
        H = y - TURN_Y + PAD;
      });
      return { pos: pos, H: H };
    }

    // 연결점 고르는 규칙은 앱의 _make_css_conn 그대로다. 세로로 크게 벌어져
    // 있으면 turn 이므로 아래→위로, 아니면 진행 방향에 따라 좌우 변에서.
    function anchor(a, b) {
      const dx = b.x - a.x, dy = b.y - a.y;
      if (Math.abs(dy) > NH * 0.8 && Math.abs(dx) < NW * 1.5)
        return [a.x + NW / 2, a.y + NH, b.x + NW / 2, b.y];
      if (dx >= 0) return [a.x + NW, a.y + NH / 2, b.x, b.y + NH / 2];
      return [a.x, a.y + NH / 2, b.x + NW, b.y + NH / 2];
    }

    function draw(spec) {
      svg.textContent = '';
      card.style.setProperty('--wf', spec.color);
      chip.textContent = spec.stream;
      name.textContent = lang() === 'en' ? spec.en : spec.ko;
      // 언어를 바꾸면 기존 apply() 가 [data-ko] 를 훑는다. 여기에도 달아
      // 두면 재생 중에 토글해도 제목이 같이 바뀐다.
      name.setAttribute('data-ko', spec.ko);
      name.setAttribute('data-en', spec.en);

      const L = layout(spec);
      // 모든 템플릿이 같은 높이를 쓴다. 아니면 스케일이 달라져 8초마다
      // 글자 크기가 바뀐다. 짧은 것은 가운데로 모은다.
      const OFF = (MAXH - L.H) / 2;
      svg.setAttribute('viewBox', '0 0 ' + VBW + ' ' + MAXH);
      svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
      const at = i => ({ x: L.pos[i].x, y: L.pos[i].y + OFF });

      // 간선 먼저. 노드 아래에 깔려야 상자 테두리가 위로 온다.
      const edges = [];
      spec.steps.forEach((st, i) => {
        (st.d || []).forEach(j => {
          const [x1, y1, x2, y2] = anchor(at(j), at(i));
          const g = el('g', { class: 'wf-edge' });
          const ln = el('line', { x1: x1, y1: y1, x2: x2, y2: y2 });
          const len = Math.hypot(x2 - x1, y2 - y1);
          ln.style.setProperty('--len', Math.ceil(len));
          g.appendChild(ln);
          // 화살촉. 선 끝에 붙여 진행 방향을 알려 준다 — 우→좌 로 되돌아오는
          // 줄에서는 이게 없으면 어느 쪽으로 흐르는지 알 수 없다.
          const ang = Math.atan2(y2 - y1, x2 - x1) * 180 / Math.PI;
          g.appendChild(el('path', { class: 'wf-arrow',
            d: 'M0 0 L-5 -2.6 L-5 2.6 Z',
            transform: 'translate(' + x2 + ',' + y2 + ') rotate(' + ang + ')' }));
          svg.appendChild(g);
          edges.push({ el: g, to: i });
        });
      });

      const nodes = spec.steps.map((st, i) => {
        const p = at(i);
        const g = el('g', { class: 'wf-node', 'data-s': 'wait',
                            'data-sys': st.sys ? '1' : '0',
                            transform: 'translate(' + p.x + ',' + p.y + ')' });
        g.appendChild(el('rect', { width: NW, height: NH, rx: 7 }));
        // 이름은 두 줄로 접는다. 마지막 낱말(대개 Agent)을 아래로 내리면
        // 첫 줄이 그 에이전트가 무엇인지 말한다.
        const w = st.n.split(' ');
        const l2 = w.length > 1 ? w.pop() : '';
        const l1 = w.join(' ');
        const t = el('text', { x: NW / 2, y: l2 ? NH / 2 - 3 : NH / 2 + 3.2 });
        const s1 = el('tspan', { x: NW / 2 }); s1.textContent = l1;
        t.appendChild(s1);
        if (l2) { const s2 = el('tspan', { x: NW / 2, dy: 11 }); s2.textContent = l2;
                  t.appendChild(s2); }
        g.appendChild(t);
        // 'Recommendation' 처럼 상자보다 긴 낱말은 그대로 두면 테두리를
        // 넘어간다. 넘칠 때만 그 줄을 눌러 맞춘다 — 글자 크기를 일괄로
        // 줄이면 짧은 이름까지 같이 작아진다.
        const room = NW - 10;
        [s1, l2 ? t.lastChild : null].forEach(sp => {
          if (!sp) return;
          let w = 0;
          try { w = sp.getComputedTextLength(); } catch (e) { return; }
          if (w > room) {
            sp.setAttribute('textLength', room);
            sp.setAttribute('lengthAdjust', 'spacingAndGlyphs');
          }
        });
        // 상태 표시는 오른쪽 '아래' 모서리에. 위에 두면 첫 줄과 겹친다 —
        // 첫 줄이 긴 이름('Flow Cytometry')이라 상자 폭을 거의 다 쓴다.
        // 아래 줄은 대개 'Agent' 한 낱말이라 오른쪽이 비어 있다.
        const bx = NW - 9, by = NH - 9;
        g.appendChild(el('path', { class: 'wf-check',
          d: 'M' + (bx - 3) + ' ' + by + ' L' + (bx - 1) + ' ' + (by + 2.4) +
             ' L' + (bx + 3.4) + ' ' + (by - 2.4) }));
        g.appendChild(el('path', { class: 'wf-spin',
          d: 'M' + bx + ' ' + (by - 5) + ' A 5 5 0 0 1 ' + (bx + 5) + ' ' + by }));
        svg.appendChild(g);
        return g;
      });
      return { nodes: nodes, edges: edges, depth: spec.depth };
    }

    function burst() {
      // 마지막 노드에서 터진다. 노드는 <g>, 간선은 <path> 라 마지막 <g> 가
      // 마지막 단계다. 좌표는 g 의 transform 에서 꺼낸다 — g 의 bbox 를
      // 쓰면 라벨까지 포함돼 중심이 글자 쪽으로 밀린다.
      const gs = svg.querySelectorAll('.wf-node');
      const last = gs[gs.length - 1];
      if (!last) return;
      const m = /translate\(([-\d.]+),([-\d.]+)\)/.exec(last.getAttribute('transform'));
      if (!m) return;
      // transform 은 상자의 왼쪽 위다. 파열은 상자 한가운데에서.
      const cx = +m[1] + NW / 2, cy = +m[2] + NH / 2;

      const g = el('g', { class: 'wf-burst' });
      svg.appendChild(g);

      // 이징을 강한 ease-out 으로 두면 앞의 15% 에서 다 끝나 눈에 안 남는다.
      // (실제로 100ms 시점에 불투명도가 0.00002 였다.) 거의 선형으로 두고
      // 불투명도는 중간까지 살려 둔다.
      const EASE = 'cubic-bezier(0.33,0.7,0.5,1)';
      const N = 14;
      for (let i = 0; i < N; i++) {
        const a = (i / N) * Math.PI * 2 - Math.PI / 2;
        const c = Math.cos(a), sn = Math.sin(a);
        const R0 = 22, R1 = R0 + 7;   // 상자 밖에서 시작한다
        const ln = el('line', { x1: cx + c * R0, y1: cy + sn * R0,
                                x2: cx + c * R1, y2: cy + sn * R1,
                                'stroke-width': 1.6 });
        g.appendChild(ln);
        ln.animate([
          { transform: 'translate(0px,0px)', opacity: 0 },
          { transform: 'translate(' + c * 3 + 'px,' + sn * 3 + 'px)',
            opacity: 1, offset: 0.14 },
          { transform: 'translate(' + c * 11 + 'px,' + sn * 11 + 'px)',
            opacity: 0.9, offset: 0.55 },
          { transform: 'translate(' + c * 17 + 'px,' + sn * 17 + 'px)', opacity: 0 }
        ], { duration: BURST, easing: EASE, fill: 'forwards' });
      }

      // 퍼지는 고리. PAD_L 이 26 이라 반지름 24 까지는 카드 안에 있다.
      const ring = el('circle', { cx: cx, cy: cy, r: 20, 'stroke-width': 2 });
      g.appendChild(ring);
      ring.animate([
        { r: 20, opacity: 0.85, strokeWidth: 2 },
        { r: 42, opacity: 0, strokeWidth: 0.6 }
      ], { duration: BURST, easing: EASE, fill: 'forwards' });

      later(() => g.remove(), BURST + 80);
    }

    MAXH = specs.reduce((m, sp) => Math.max(m, layout(sp).H), 0);

    function play() {
      if (!running) return;
      const spec = specs[cycle % specs.length];
      cycle++;
      root.dataset.phase = 'in';
      const g = draw(spec);
      const per = STEPS / g.depth;

      say('', '');
      for (let lv = 1; lv <= g.depth; lv++) {
        const t0 = ENTER + (lv - 1) * per;
        const hit = g.nodes.filter((n, i) => spec.steps[i].l === lv);
        later(() => {
          hit.forEach(n => { n.dataset.s = 'run'; });
          say(lv + ' / ' + g.depth + ' 단계', 'step ' + lv + ' / ' + g.depth);
        }, t0);
        later(() => {
          hit.forEach(n => { n.dataset.s = 'done'; });
          g.edges.forEach(e => {
            if (spec.steps[e.to].l === lv + 1) e.el.dataset.s = 'on';
          });
        }, t0 + per * 0.72);
      }

      later(() => {
        burst();
        say('완료', 'complete');
      }, ENTER + STEPS);
      later(() => { root.dataset.phase = 'out'; }, ENTER + STEPS + BURST);
      later(play, 8000);
    }

    function stop() { running = false; clear(); }
    function start() {
      if (running) return;
      running = true;
      play();
    }

    if (reduce) {
      // 정지 화면. 첫 템플릿을 전부 완료 상태로 그려 둔다 — 빈 카드보다
      // 낫고, 움직이지 않는다.
      const spec = specs[0];
      const g = draw(spec);
      g.nodes.forEach(n => { n.dataset.s = 'done'; });
      g.edges.forEach(e => { e.el.dataset.s = 'on'; });
      say('완료', 'complete');
    } else {
      // 화면 밖이면 돌리지 않는다. 배경 탭도 마찬가지 — setTimeout 이
      // 밀려 쌓이면 되돌아왔을 때 몇 사이클이 한꺼번에 터진다.
      new IntersectionObserver(es => {
        es.forEach(en => { en.isIntersecting ? start() : stop(); });
      }, { threshold: 0 }).observe(root);
      document.addEventListener('visibilitychange', () => {
        document.hidden ? stop()
                        : (root.getBoundingClientRect().top < innerHeight && start());
      });
    }
  }
}
"""


def build() -> Path:
    st = stats()
    body = (
        section_hero(st)
        + section_products()
        + section_how()
        + section_streams()
        + section_agents(st)
        + section_footer()
    )
    doc = f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>COPAL: AI Co-Scientist for Biology</title>
<meta name="description" content="연구 질문을 던지면 {st['agents']}개의 전문 에이전트가 협력해 답을 만듭니다. 모든 연산은 기관 서버에서 이뤄집니다.">
<meta name="theme-color" content="{BG}">
<meta property="og:type" content="website">
<meta property="og:title" content="COPAL: AI Co-Scientist for Biology">
<meta property="og:description" content="{st['agents']}개 AI 에이전트가 협력하여 연구 질문을 분석하고, 데이터 기반 인사이트를 제공합니다.">
<meta property="og:image" content="{asset("shot_apps.webp")}">
<meta name="twitter:card" content="summary_large_image">
<!-- 파비콘 — 앱(Apps/Builder/Insight/About)과 같은 모양으로 맞춘다.
     앱은 Streamlit 이 set_page_config(page_icon=":microscope:") 를 아래
     형태로 그리는데, 랜딩만 검은 사각형에 C 라서 탭에 나란히 띄우면 혼자
     달라 보였다. 마크업을 Streamlit 이 내보내는 것과 글자 하나까지 똑같이
     둬야 같은 크기·같은 여백으로 그려진다. %F0%9F%94%AC 는 U+1F52C 🔬. -->
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>%F0%9F%94%AC</text></svg>">
<style>{css()}</style>
</head>
<body>
<a class="skip-link" href="#products">{bi("본문 바로가기", "Skip to content")}</a>
<div class="prog" aria-hidden="true"></div>
<div class="topright">
  <button class="vbtn" type="button" hidden aria-haspopup="dialog"><svg viewBox="0 0 9 10" aria-hidden="true"><path d="M0 0L9 5L0 10z"/></svg>Intro</button>
  <button class="fbtn" type="button" aria-haspopup="dialog">{bi("피드백", "Feedback")}</button>
  <div class="lang">
    <button data-lang="ko" aria-pressed="true">KO</button>
    <button data-lang="en" aria-pressed="false">EN</button>
  </div>
</div>
<dialog class="vdlg">
  <button class="vclose" type="button"><span aria-hidden="true">×</span>{bi("닫기", "Close", cls="sr-only")}</button>
  <video controls playsinline preload="none"></video>
</dialog>
<dialog class="fdlg" aria-labelledby="fdlg-h">
  <form novalidate>
    <h2 id="fdlg-h">{bi("의견 보내기", "Send feedback")}</h2>
    <p class="fhint">{bi("불편한 점, 바라는 기능 등 무엇이든 적어 주세요. 이름이나 연락처 같은 개인정보는 본문에 적지 말아 주세요.",
                          "Tell us what is broken, what you would like, or anything else. Please keep personal details out of the message.")}</p>
    <label for="fb-msg">{bi("내용", "Message")}</label>
    <textarea id="fb-msg" name="message" maxlength="2000" rows="6"></textarea>
    <div class="fhp" aria-hidden="true"><label for="fb-web">Website</label><input id="fb-web" name="website" tabindex="-1" autocomplete="off"></div>
    <p class="fstatus" role="status" aria-live="polite"></p>
    <div class="factions">
      <button type="button" class="fcancel">{bi("닫기", "Close")}</button>
      <button type="submit" class="fsend">{bi("보내기", "Send")}</button>
    </div>
  </form>
  <div class="fmsgs" hidden>
    <span data-key="sending" data-ko="보내는 중…" data-en="Sending…"></span>
    <span data-key="ok" data-ko="고맙습니다. 잘 받았습니다." data-en="Thank you. We got it."></span>
    <span data-key="empty" data-ko="내용을 적어 주세요." data-en="Please write a message."></span>
    <span data-key="rate" data-ko="잠시 뒤에 다시 보내 주세요." data-en="Too many messages. Please try again shortly."></span>
    <span data-key="err" data-ko="보내지 못했습니다. 잠시 뒤에 다시 시도해 주세요." data-en="Could not send. Please try again later."></span>
  </div>
</dialog>
<main>{body}</main>
<script>{js()}</script>
<script type="module">{workflow_module()}</script>
</body>
</html>"""
    # 히어로가 재생하는 템플릿의 에이전트가 실제로 존재하는지 본다.
    # 랜딩이 없는 에이전트 이름을 자신 있게 띄우는 것이 제일 나쁘다.
    # 에이전트 이름을 바꾸면 여기서 빌드가 멈춘다.
    # 시스템 에이전트 목록이 앱과 어긋나면 랜딩만 다른 파이프라인을 그린다.
    from web.components.workflow_panel import _SYS_PREFIX, _SYS_SUFFIX
    assert set(_SYS_AGENTS) == set(_SYS_PREFIX) | set(_SYS_SUFFIX), (
        f"시스템 에이전트가 앱과 다르다: {_SYS_AGENTS} vs "
        f"{_SYS_PREFIX + _SYS_SUFFIX} (web/components/workflow_panel.py)"
    )

    known = {a["name"] for c in AGENT_CATEGORIES.values() for a in c["agents"]}
    unknown = sorted({s["n"].replace(" ", "_")
                      for w in workflow_specs() for s in w["steps"]} - known)
    assert not unknown, (
        f"템플릿이 부르는데 AGENT_CATEGORIES 에 없는 에이전트: {unknown}\n"
        "web/config.py 와 stories/templates 중 한쪽이 뒤처졌다."
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    # 정적 자산 복사. nginx 의 root 가 web/landing 이라 web/static 을 못 본다.
    assets = OUT.parent / "assets"
    assets.mkdir(exist_ok=True)
    # 예전 빌드가 복사해 둔 KRIBB 로고를 지운다 (랜딩·앱 모두 더 쓰지 않는다).
    for stale in ("kribb_logo.svg", "kribb_logo.png"):
        (assets / stale).unlink(missing_ok=True)
    font = PROJECT_ROOT / "web" / "static" / "fonts" / "PretendardVariable.woff2"
    if font.exists():
        shutil.copyfile(font, assets / font.name)
    # 예전 빌드가 남긴 서브셋 폰트를 지운다 (원본으로 바꿨다).
    (assets / "pretendard-subset.woff2").unlink(missing_ok=True)
    # three.js 는 더 쓰지 않는다. 나선(WebGL)을 워크플로우 패널(SVG)로
    # 바꾸면서 688 KB 가 통째로 빠졌다. 예전 빌드가 남긴 파일을 지운다.
    for stale in ("three.module.min.js", "three.core.min.js"):
        (assets / stale).unlink(missing_ok=True)
    OUT.write_text(doc, encoding="utf-8")
    return OUT


if __name__ == "__main__":
    p = build()
    s = stats()
    print(f"{p}  ({p.stat().st_size:,} bytes)")
    print(f"  에이전트 {s['agents']} · 템플릿 {s['templates']} · 분야 {s['streams']}")

"""About Page Sections - Rich HTML/CSS Visualizations"""
import streamlit as st

from web.config import (
    RESEARCH_STREAMS,
    AGENT_CATEGORIES,
    AGENT_ICONS_UNICODE,
    IMPLEMENTED_STORIES,
    TECH_STACK,
)

_FONT = "Pretendard,-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif"

# ── 색: 랜딩과 같은 액센트 계단 ────────────────────────────────────────
# web/config.py 의 색은 #333~#aaa 회색이라 여덟 분야가 사실상 구분되지
# 않았다. 랜딩은 하나의 액센트를 밝기만 바꿔가며 쓰는데(§4.2 — 액센트는
# 하나), 여기서도 같은 계단을 만들어 쓴다. config 자체는 앱과 공유하므로
# 건드리지 않고 표시할 때만 갈아끼운다.
_ACCENT = "#1c605a"
_ACCENT_LIGHT = "#7ab4ac"


def _mix(a: str, b: str, t: float) -> str:
    """두 hex 색을 t(0~1) 비율로 섞는다."""
    pa = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb))


def _ramp(keys) -> dict:
    """키 목록을 액센트 → 밝은 액센트 계단에 고르게 배치한다."""
    ks = list(keys)
    n = max(len(ks) - 1, 1)
    return {k: _mix(_ACCENT, _ACCENT_LIGHT, i / n) for i, k in enumerate(ks)}


# Insight 전용 에이전트 — agents/insight/*_agent.py 의 agent_name/description.
# 실행 순서(Results → Methods → Introduction → Discussion)대로 적는다.
_INSIGHT_AGENTS = [
    ("Results_Agent", "\U0001f4ca",
     "분석 코드를 실행하고 그 수치로 Results 작성",
     "Runs the analysis code and writes Results from its numbers"),
    ("Methods_Agent", "\U0001f9ea",
     "실행된 코드를 근거로 Methods 작성",
     "Writes Methods grounded in the executed code"),
    ("Introduction_Agent", "\U0001f4d6",
     "PubMed 배경 문헌 검색 후 Introduction 작성",
     "Searches PubMed for background, then writes Introduction"),
    ("Discussion_Agent", "\U0001f4dd",
     "앞선 섹션과 비교 문헌을 종합해 Discussion 작성",
     "Synthesises prior sections and comparative literature"),
]

_STREAM_COLOR = _ramp(RESEARCH_STREAMS)
_CAT_COLOR = _ramp(AGENT_CATEGORIES)
_TECH_COLOR = _ramp(range(len(TECH_STACK)))

_BASE_CSS = f"""
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ background:transparent; font-family:{_FONT}; overflow-x:hidden; }}
"""


# =====================================================
# 1. Research Streams
# =====================================================

def render_research_streams_section() -> None:
    """8개 연구 스트림 카드 그리드"""
    lang = st.session_state.get("ui_lang", "ko")
    cards = []
    for code, s in RESEARCH_STREAMS.items():
        count = s["template_count"]
        badge = (
            f'<span class="rs-badge rs-active">{count} Stories</span>'
            if count > 0
            else '<span class="rs-badge rs-planned">Planned</span>'
        )
        agents_html = " &middot; ".join(s["domain_agents"])
        name_primary = s["name_en"] if lang == "en" else s["name_ko"]
        name_secondary = s["name_ko"] if lang == "en" else s["name_en"]
        desc = s.get("description_en", s["description_ko"]) if lang == "en" else s["description_ko"]
        cards.append(f"""
<div class="rs-card" style="border-left:4px solid {_STREAM_COLOR[code]};">
  <div class="rs-header">
    <span class="rs-icon">{s['icon']}</span>
    <div>
      <div class="rs-code" style="color:{_STREAM_COLOR[code]};">{code}</div>
      <div class="rs-name">{name_primary}</div>
      <div class="rs-name-en">{name_secondary}</div>
    </div>
    {badge}
  </div>
  <div class="rs-desc">{desc}</div>
  <div class="rs-agents">{agents_html}</div>
</div>""")

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_BASE_CSS}
.rs-grid {{
  display:grid; grid-template-columns:repeat(auto-fill, minmax(300px,1fr));
  gap:16px; padding:8px 0;
}}
.rs-card {{
  background:#fff; border-radius:12px; padding:16px 20px;
  border:1px solid #e0e0e0;
  transition:transform 0.2s, box-shadow 0.2s;
}}
.rs-card:hover {{
  transform:translateY(-3px);
  box-shadow:0 6px 20px rgba(0,0,0,0.08);
}}
.rs-header {{
  display:flex; align-items:flex-start; gap:12px; margin-bottom:10px;
}}
.rs-icon {{ font-size:28px; flex-shrink:0; line-height:1.2; }}
.rs-code {{ font-size:11px; font-weight:700; letter-spacing:1px; }}
.rs-name {{ font-size:16px; font-weight:700; color:#1a1a1a; }}
.rs-name-en {{ font-size:11px; color:#888; }}
.rs-badge {{
  margin-left:auto; flex-shrink:0; font-size:10px; font-weight:600;
  padding:3px 10px; border-radius:12px;
}}
.rs-active {{ background:#f0f0f0; color:#333; }}
.rs-planned {{ background:#f0f0f0; color:#999; }}
.rs-desc {{ font-size:13px; color:#555; line-height:1.5; margin-bottom:8px; }}
.rs-agents {{ font-size:11px; color:#999; }}
</style></head>
<body>
<div class="rs-grid">{"".join(cards)}</div>
</body></html>"""
    st.html(html)


# =====================================================
# 2. Agents
# =====================================================

def render_agents_section() -> None:
    """에이전트 카테고리별 시각화 (UI 노출분. 총계는 config.TOTAL_AGENTS)"""
    lang = st.session_state.get("ui_lang", "ko")
    sections = []

    for cat_key in ("system", "common"):
        cat = AGENT_CATEGORIES[cat_key]
        agent_cards = []
        for a in cat["agents"]:
            impl_cls = "ag-impl" if a["implemented"] else "ag-plan"
            impl_badge = (
                '<span class="ag-badge ag-badge-impl">Active</span>'
                if a["implemented"]
                else '<span class="ag-badge ag-badge-plan">Planned</span>'
            )
            desc = a.get("desc_en", a["desc"]) if lang == "en" else a["desc"]
            agent_cards.append(f"""
<div class="ag-card {impl_cls}">
  <div class="ag-icon">{a['icon']}</div>
  <div class="ag-info">
    <div class="ag-name">{a['name'].replace('_', ' ')}</div>
    <div class="ag-desc">{desc}</div>
  </div>
  {impl_badge}
</div>""")

        title = cat["label"] if lang == "en" else cat["label_ko"]
        sub = cat["label_ko"] if lang == "en" else cat["label"]
        sections.append(f"""
<div class="ag-section">
  <div class="ag-section-header" style="border-color:{_CAT_COLOR[cat_key]};">
    <span>{cat['icon']}</span>
    <span class="ag-section-title">{title}</span>
    <span class="ag-section-sub">{sub} ({len(cat['agents'])})</span>
  </div>
  <div class="ag-grid">{"".join(agent_cards)}</div>
</div>""")

    # Insight 전용 4개.
    # config.AGENT_CATEGORIES 에는 이 넷이 없어서, 그대로 두면 위 통계
    # (TOTAL_AGENTS, Insight 포함)와 목록의 합이 Insight 수만큼 어긋난다.
    # config 는 앱과 공유하므로 건드리지 않고 여기서만 채워 넣는다.
    insight_cards = []
    for name, icon, desc, desc_en in _INSIGHT_AGENTS:
        insight_cards.append(f"""
<div class="ag-card ag-impl">
  <div class="ag-icon">{icon}</div>
  <div class="ag-info">
    <div class="ag-name">{name.replace('_', ' ')}</div>
    <div class="ag-desc">{desc_en if lang == 'en' else desc}</div>
  </div>
  <span class="ag-badge ag-badge-impl">Active</span>
</div>""")
    ins_title = "Insight Agents" if lang == "en" else "Insight 전용 에이전트"
    ins_sub = "Insight 전용 에이전트" if lang == "en" else "Insight Agents"
    sections.append(f"""
<div class="ag-section">
  <div class="ag-section-header" style="border-color:{_ACCENT};">
    <span>\U0001f4c4</span>
    <span class="ag-section-title">{ins_title}</span>
    <span class="ag-section-sub">{ins_sub} ({len(_INSIGHT_AGENTS)})</span>
  </div>
  <div class="ag-grid">{"".join(insight_cards)}</div>
</div>""")

    # Domain agents grouped by stream
    domain_cards = []
    for code, s in RESEARCH_STREAMS.items():
        agents_html = ""
        for ag_name in s["domain_agents"]:
            icon = AGENT_ICONS_UNICODE.get(f"{ag_name}_Agent", "\U0001f916")
            agents_html += f"""
<div class="ag-mini">
  <span class="ag-mini-icon">{icon}</span>
  <span class="ag-mini-name">{ag_name.replace('_', ' ')}</span>
</div>"""
        stream_name = s["name_en"] if lang == "en" else s["name_ko"]
        domain_cards.append(f"""
<div class="dm-group">
  <div class="dm-header" style="color:{_STREAM_COLOR[code]};">
    <span>{s['icon']}</span> {stream_name}
    <span class="dm-count">{len(s['domain_agents'])}</span>
  </div>
  <div class="dm-agents">{agents_html}</div>
</div>""")

    # 손으로 적으면 에이전트를 빼고 넣을 때마다 어긋난다 (2026-11-05 MolDock 제외 때 그랬다).
    n_domain = sum(len(s["domain_agents"]) for s in RESEARCH_STREAMS.values())
    domain_title = "Domain Specialized Agents" if lang == "en" else "도메인 특화 에이전트"
    domain_sub = "도메인 특화 에이전트" if lang == "en" else "Domain Agents"
    sections.append(f"""
<div class="ag-section">
  <div class="ag-section-header" style="border-color:{_ACCENT_LIGHT};">
    <span>\U0001f310</span>
    <span class="ag-section-title">{domain_title}</span>
    <span class="ag-section-sub">{domain_sub} ({n_domain})</span>
  </div>
  <div class="dm-grid">{"".join(domain_cards)}</div>
</div>""")

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_BASE_CSS}
.ag-section {{ margin-bottom:24px; }}
.ag-section-header {{
  display:flex; align-items:center; gap:8px;
  padding:8px 16px; border-left:4px solid; margin-bottom:12px;
  font-size:14px;
}}
.ag-section-title {{ font-weight:700; color:#1a1a1a; }}
.ag-section-sub {{ font-size:12px; color:#999; }}
.ag-grid {{
  display:grid; grid-template-columns:repeat(auto-fill, minmax(280px,1fr));
  gap:10px;
}}
.ag-card {{
  display:flex; align-items:center; gap:12px;
  padding:10px 14px; border-radius:10px;
  border:1px solid #e0e0e0; background:#fff;
  transition:transform 0.15s;
}}
.ag-card:hover {{ transform:translateX(4px); }}
.ag-plan {{ opacity:0.55; }}
.ag-icon {{ font-size:24px; flex-shrink:0; }}
.ag-info {{ flex:1; min-width:0; }}
.ag-name {{ font-size:13px; font-weight:600; color:#1a1a1a; }}
.ag-desc {{ font-size:11px; color:#888; }}
.ag-badge {{
  flex-shrink:0; font-size:9px; font-weight:600;
  padding:2px 8px; border-radius:8px;
}}
.ag-badge-impl {{ background:#f0f0f0; color:#333; }}
.ag-badge-plan {{ background:#f0f0f0; color:#bbb; }}

/* Domain */
.dm-grid {{
  display:grid; grid-template-columns:repeat(auto-fill, minmax(240px,1fr));
  gap:12px;
}}
.dm-group {{
  background:#fff; border:1px solid #e0e0e0; border-radius:10px;
  padding:12px 14px;
}}
.dm-header {{
  font-size:14px; font-weight:700; display:flex; align-items:center; gap:6px;
  margin-bottom:8px;
}}
.dm-count {{
  margin-left:auto; font-size:10px; font-weight:600;
  background:#f0f0f0; color:#999; padding:2px 8px; border-radius:8px;
}}
.dm-agents {{ display:flex; flex-wrap:wrap; gap:4px; }}
.dm-agents .ag-mini {{
  display:inline-flex; align-items:center; gap:4px;
  font-size:11px; color:#555; background:#f8f8f8;
  padding:3px 8px; border-radius:6px;
}}
.ag-mini-icon {{ font-size:13px; }}
.ag-mini-name {{ font-size:11px; }}
</style></head>
<body>
{"".join(sections)}
</body></html>"""
    st.html(html)


# =====================================================
# 3. Workflow Demo
# =====================================================

def render_workflow_demo_section() -> None:
    """자동 재생 워크플로우 데모 애니메이션"""
    lang = st.session_state.get("ui_lang", "ko")
    _sub = {
        "query":     "User research query input" if lang == "en" else "사용자 질문 입력",
        "intent":    "Intent analysis + entity extraction" if lang == "en" else "의도 분석 + 엔티티 추출",
        "matcher":   "Select optimal workflow" if lang == "en" else "최적 워크플로우 선택",
        "lit":       "PubMed literature search" if lang == "en" else "PubMed 문헌 검색",
        "seq":       "UniProt sequence analysis" if lang == "en" else "UniProt 서열 분석",
        "struct":    "AlphaFold structure prediction" if lang == "en" else "AlphaFold 구조 예측",
        "insight":   "Integrated analysis results" if lang == "en" else "통합 분석 결과",
    }
    steps = [
        {"icon": "\U0001f4ac", "name": "Research Query", "sub": _sub["query"], "delay": "0s"},
        {"icon": "\U0001f9e0", "name": "Intent Analyzer", "sub": _sub["intent"], "delay": "1s"},
        {"icon": "\U0001f4da", "name": "Story Matcher", "sub": _sub["matcher"], "delay": "2.5s"},
    ]
    parallel = [
        {"icon": "\U0001f4c4", "name": "Literature", "sub": _sub["lit"], "delay": "4s", "color": "#777"},
        {"icon": "\U0001f9ec", "name": "Sequence", "sub": _sub["seq"], "delay": "4.2s", "color": "#888"},
        {"icon": "\U0001f3d7\ufe0f", "name": "Structure", "sub": _sub["struct"], "delay": "4.4s", "color": "#999"},
    ]
    final = {"icon": "\U0001f4ca", "name": "Research Insight", "sub": _sub["insight"], "delay": "7s"}

    def _node(s: dict, extra_cls: str = "") -> str:
        return f"""
<div class="demo-node {extra_cls}" style="animation-delay:{s['delay']};">
  <div class="demo-icon">{s['icon']}</div>
  <div class="demo-name">{s['name']}</div>
  <div class="demo-sub">{s['sub']}</div>
</div>"""

    def _arrow(delay: str) -> str:
        return f"""
<div class="demo-arrow" style="animation-delay:{delay};">
  <div class="demo-arrow-line"></div>
  <div class="demo-arrow-head"></div>
</div>"""

    seq_nodes = ""
    for i, s in enumerate(steps):
        seq_nodes += _node(s)
        if i < len(steps) - 1:
            delay_val = float(s["delay"].replace("s", "")) + 0.5
            seq_nodes += _arrow(f"{delay_val}s")
    seq_nodes += _arrow("3.2s")

    par_nodes = ""
    for s in parallel:
        par_nodes += f"""
<div class="demo-node demo-parallel" style="animation-delay:{s['delay']};border-color:{_ACCENT_LIGHT}66;">
  <div class="demo-icon">{s['icon']}</div>
  <div class="demo-name">{s['name']}</div>
  <div class="demo-sub">{s['sub']}</div>
</div>"""

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_BASE_CSS}
.demo-container {{
  padding:16px 24px; overflow-x:auto;
}}
.demo-flow {{
  display:flex; align-items:center; gap:0; min-width:900px;
}}
.demo-node {{
  width:150px; min-height:80px; border-radius:12px;
  border:2px solid #ddd; background:#f8f8f8;
  display:flex; flex-direction:column; align-items:center; justify-content:center;
  padding:10px 8px; text-align:center; flex-shrink:0;
  opacity:0.3; animation:demo-activate 1.5s ease forwards;
}}
.demo-icon {{ font-size:24px; margin-bottom:4px; }}
.demo-name {{ font-size:12px; font-weight:700; color:#1a1a1a; }}
.demo-sub {{ font-size:10px; color:#888; margin-top:2px; }}
@keyframes demo-activate {{
  0%   {{ opacity:0.3; border-color:#ddd; background:#f8f8f8; transform:scale(0.95); }}
  40%  {{ opacity:1; border-color:#555; background:#f0f0f0; transform:scale(1.03);
          box-shadow:0 0 16px rgba(0,0,0,0.12); }}
  100% {{ opacity:1; border-color:#333; background:#f0f0f0; transform:scale(1); box-shadow:none; }}
}}
.demo-arrow {{
  display:flex; align-items:center; flex-shrink:0; width:40px; height:80px;
  opacity:0; animation:arrow-in 0.4s ease forwards;
}}
@keyframes arrow-in {{
  from {{ opacity:0; }} to {{ opacity:1; }}
}}
.demo-arrow-line {{ flex:1; height:2px; background:#aaa; }}
.demo-arrow-head {{
  width:0; height:0; flex-shrink:0;
  border-top:5px solid transparent; border-bottom:5px solid transparent;
  border-left:8px solid #aaa;
}}
.demo-parallel-group {{
  display:flex; flex-direction:column; gap:8px; flex-shrink:0;
}}
.demo-parallel {{
  width:140px; min-height:70px;
}}
.demo-brace {{
  display:flex; align-items:center; justify-content:center;
  width:30px; height:220px; flex-shrink:0;
  font-size:100px; color:#ddd; font-weight:100; line-height:1;
  opacity:0; animation:arrow-in 0.4s ease forwards;
}}
</style></head>
<body>
<div class="demo-container">
  <div class="demo-flow">
    {seq_nodes}
    <div class="demo-brace" style="animation-delay:3.5s;">{{</div>
    <div class="demo-parallel-group">{par_nodes}</div>
    <div class="demo-brace" style="animation-delay:5.5s;">}}</div>
    {_arrow("6s")}
    {_node(final)}
  </div>
</div>
</body></html>"""
    st.html(html)


# =====================================================
# 4. Story Templates
# =====================================================

def render_stories_section() -> None:
    """구현된 Story + 계획 요약"""
    lang = st.session_state.get("ui_lang", "ko")
    cards = []
    for s in IMPLEMENTED_STORIES:
        workflow_html = ""
        for i, agent in enumerate(s["workflow"]):
            icon = AGENT_ICONS_UNICODE.get(agent, "\U0001f916")
            display = agent.replace("_Agent", "").replace("_", " ")
            workflow_html += f"""
<div class="st-wf-node">
  <span class="st-wf-icon">{icon}</span>
  <span class="st-wf-name">{display}</span>
</div>"""
            if i < len(s["workflow"]) - 1:
                workflow_html += '<div class="st-wf-arrow">&rarr;</div>'

        stream = RESEARCH_STREAMS.get(s["stream"], {})
        color = _STREAM_COLOR.get(s["stream"], _ACCENT)
        title = s.get("name_en", s["name"]) if lang == "en" else s["name"]
        cards.append(f"""
<div class="st-card">
  <div class="st-head">
    <span class="st-id" style="background:{color}15;color:{color};">{s['id']}</span>
    <span class="st-title">{title}</span>
  </div>
  <div class="st-workflow">{workflow_html}</div>
</div>""")

    # 스트림별 구현 현황 (전체 완료)
    plan_items = []
    for code, s in RESEARCH_STREAMS.items():
        plan_name = s["name_en"] if lang == "en" else s["name_ko"]
        plan_items.append(f"""
<div class="plan-item">
  <span class="plan-icon">{s['icon']}</span>
  <span class="plan-code" style="color:{_STREAM_COLOR[code]};">{code}</span>
  <span class="plan-name">{plan_name}</span>
  <span class="plan-bar">
    <span class="plan-fill" style="width:100%;background:{_STREAM_COLOR[code]};"></span>
  </span>
  <span class="plan-count">{s['template_count']}&thinsp;&#x2705;</span>
</div>""")
    roadmap_label = "Implementation by Stream" if lang == "en" else "스트림별 구현 현황"

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_BASE_CSS}
.st-section-label {{
  font-size:13px; font-weight:700; color:#1a1a1a; margin-bottom:12px;
  padding-left:4px;
}}
.st-grid {{
  display:grid; grid-template-columns:repeat(auto-fill, minmax(320px,1fr));
  gap:12px; margin-bottom:28px;
}}
.st-card {{
  background:#fff; border:1px solid #e0e0e0; border-radius:10px;
  padding:14px 16px; transition:transform 0.15s;
}}
.st-card:hover {{ transform:translateY(-2px); box-shadow:0 4px 12px rgba(0,0,0,0.06); }}
.st-head {{ display:flex; align-items:center; gap:10px; margin-bottom:10px; }}
.st-id {{
  font-size:11px; font-weight:700; padding:3px 10px; border-radius:6px;
  letter-spacing:0.5px;
}}
.st-title {{ font-size:14px; font-weight:600; color:#1a1a1a; }}
.st-workflow {{ display:flex; align-items:center; gap:6px; flex-wrap:wrap; }}
.st-wf-node {{
  display:inline-flex; align-items:center; gap:4px;
  background:#f8f8f8; border:1px solid #e0e0e0; border-radius:8px;
  padding:4px 10px; font-size:11px; color:#1a1a1a;
}}
.st-wf-icon {{ font-size:14px; }}
.st-wf-name {{ font-weight:500; }}
.st-wf-arrow {{ color:#aaa; font-size:14px; }}

/* Plan */
.plan-grid {{ display:flex; flex-direction:column; gap:8px; }}
.plan-item {{
  display:flex; align-items:center; gap:10px;
  padding:8px 12px; background:#fff; border:1px solid #e0e0e0; border-radius:8px;
}}
.plan-icon {{ font-size:20px; flex-shrink:0; }}
.plan-code {{ font-size:12px; font-weight:700; width:36px; flex-shrink:0; }}
.plan-name {{ font-size:13px; color:#1a1a1a; width:100px; flex-shrink:0; }}
.plan-bar {{
  flex:1; height:8px; background:#f0f0f0; border-radius:4px; overflow:hidden;
}}
.plan-fill {{ display:block; height:100%; border-radius:4px; transition:width 0.5s; }}
.plan-count {{ font-size:12px; color:#999; font-weight:600; width:40px; text-align:right; }}
</style></head>
<body>
<div class="st-section-label">Implemented Stories ({len(IMPLEMENTED_STORIES)})</div>
<div class="st-grid">{"".join(cards)}</div>
<div class="st-section-label">{roadmap_label}</div>
<div class="plan-grid">{"".join(plan_items)}</div>
</body></html>"""
    st.html(html)


# =====================================================
# 5. Tech Stack
# =====================================================

def render_tech_stack_section() -> None:
    """기술 스택 레이어 다이어그램"""
    lang = st.session_state.get("ui_lang", "ko")
    layers = []
    for i, t in enumerate(TECH_STACK):
        desc = t.get("desc_en", t["desc"]) if lang == "en" else t["desc"]
        layers.append(f"""
<div class="ts-layer" style="animation-delay:{i * 0.1}s;">
  <div class="ts-bar" style="border-left:4px solid {_TECH_COLOR[i]};">
    <span class="ts-icon">{t['icon']}</span>
    <div class="ts-info">
      <div class="ts-layer-name">{t['layer']}</div>
      <div class="ts-tech" style="color:{_TECH_COLOR[i]};">{t['tech']}</div>
    </div>
    <div class="ts-desc">{desc}</div>
  </div>
</div>""")

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_BASE_CSS}
.ts-stack {{
  display:flex; flex-direction:column; gap:8px;
  max-width:700px; padding:8px 0;
}}
.ts-layer {{
  opacity:0; animation:ts-in 0.4s ease forwards;
}}
@keyframes ts-in {{
  from {{ opacity:0; transform:translateX(-12px); }}
  to   {{ opacity:1; transform:translateX(0); }}
}}
.ts-bar {{
  display:flex; align-items:center; gap:14px;
  padding:12px 18px; background:#fff; border:1px solid #e0e0e0;
  border-radius:10px; transition:transform 0.15s;
}}
.ts-bar:hover {{ transform:translateX(6px); }}
.ts-icon {{ font-size:24px; flex-shrink:0; }}
.ts-info {{ min-width:140px; }}
.ts-layer-name {{ font-size:11px; color:#999; font-weight:600; text-transform:uppercase; letter-spacing:1px; }}
.ts-tech {{ font-size:15px; font-weight:700; }}
.ts-desc {{ font-size:12px; color:#888; margin-left:auto; }}
</style></head>
<body>
<div class="ts-stack">{"".join(layers)}</div>
</body></html>"""
    st.html(html)


# =====================================================
# 6. COPAL Builder
# =====================================================

def render_copal_builder_section() -> None:
    """COPAL Builder 소개 — Hero card + 6 feature cards + workflow diagram +
    in/out scope + tech specs. Dark theme matching Builder page identity."""
    lang = st.session_state.get("ui_lang", "ko")

    if lang == "en":
        t = {
            "slogan": "Make it, Use it, and Dump it.",
            "intro": (
                "An AI code generator for the everyday coding needs of bioinformatics "
                "researchers. COPAL Builder understands requirements through conversation, "
                "generates R/Python code, and lets you preview results in a secure sandbox "
                "or download the code to run locally."
            ),
            "features_title": "Key Features",
            "workflow_title": "How It Works",
            "scope_title": "Scope",
            "in_scope": "In Scope",
            "out_scope": "Out of Scope",
            "specs_title": "Technical Specs",
            "features": [
                ("🤖", "Qwen3-Coder:30b",
                 "MoE model — 30B total, 3.3B active. Coding-specialized LLM with 256K context, Apache 2.0."),
                ("🔬", "R + Python",
                 "Bioinformatics packages pre-installed: DESeq2, edgeR, scanpy, plotly, ggplot2, and more."),
                ("🛡️", "3-Layer Sandbox",
                 "Static pattern check → tmpdir + minimal env → ulimit (memory, file size, CPU time)."),
                ("📊", "Interactive Charts",
                 "Plotly HTML widgets + static PNG rendering. Results preview inline in the Builder."),
                ("💬", "Multi-turn Dialog",
                 "Asks for data structure when needed; carries context across turns for refinement."),
                ("📋", "Data Paste",
                 "Paste header + 5–10 sample rows — Builder auto-detects columns and skips questions."),
            ],
            "workflow": [
                ("1", "Query", "User types a code request in plain language"),
                ("2", "Classify", "L1 (large-scale → external tool) / L2 (workflow) / L3 (in-scope snippet)"),
                ("3", "Clarify", "If data is ambiguous, ask one focused question; otherwise skip"),
                ("4", "Generate", "R or Python code under 200 lines (Qwen3-Coder:30b)"),
                ("5", "Preview", "Sandbox execution (30s, 2GB) — charts + console inline"),
                ("6", "Download", "Save .R / .py locally and run with your own data"),
            ],
            "in_scope_items": [
                "R/Python snippets for bioinformatics analysis",
                "DEG visualization (volcano, heatmap), PCA, survival",
                "Statistical tests (t-test, ANOVA, Cox regression)",
                "Tidyverse / pandas data wrangling",
                "Package recommendations + usage code",
                "Short pipeline scripts (tens of MB scale)",
            ],
            "out_scope_items": [
                "FASTQ/BAM alignment (use BWA, STAR, bowtie2)",
                "Whole genome / variant calling (use GATK, nf-core)",
                "TB-scale data (use Nextflow, Snakemake)",
                "Data file uploads (we never accept files)",
                "Package installation / compilation",
                "Long-running jobs (>30s timeout)",
            ],
            "specs": [
                ("Model", "Qwen3-Coder:30b (~19GB VRAM, MoE 3.3B active)"),
                ("Languages", "R 4.x, Python 3.11"),
                ("Timeout", "30s per execution"),
                ("Memory", "2GB virtual address space"),
                ("File output", "10MB max"),
                ("R packages", "DESeq2, edgeR, limma, clusterProfiler, ggplot2, pheatmap, EnhancedVolcano, plotly, survival, survminer, dplyr"),
                ("Python packages", "pandas, scanpy, pydeseq2, matplotlib, seaborn, plotly, scikit-learn, scipy, statsmodels, lifelines, biopython"),
                ("Security", "Static pattern scan + OS isolation (tmpdir) + ulimit enforcement"),
            ],
        }
    else:
        t = {
            "slogan": "코드를 만드세요. 사용하세요. 그리고 버리세요.",
            "intro": (
                "생물정보 연구자의 일상 코딩을 도와주는 AI 코드 생성 도구입니다. "
                "대화를 통해 요구사항을 파악하고, R/Python 코드를 생성하여 안전한 "
                "샌드박스에서 바로 미리보기하거나 로컬에서 실행할 수 있도록 "
                "다운로드합니다."
            ),
            "features_title": "핵심 기능",
            "workflow_title": "동작 흐름",
            "scope_title": "범위",
            "in_scope": "지원",
            "out_scope": "비지원",
            "specs_title": "기술 사양",
            "features": [
                ("🤖", "Qwen3-Coder:30b",
                 "MoE 모델 — 전체 30B, 활성 3.3B. 코딩 특화 LLM, 256K 컨텍스트, Apache 2.0 라이선스."),
                ("🔬", "R + Python",
                 "생물정보 필수 패키지 사전 설치: DESeq2, edgeR, scanpy, plotly, ggplot2 등."),
                ("🛡️", "3-Layer 샌드박스",
                 "정적 패턴 검사 → tmpdir + 최소 환경 → ulimit (메모리, 파일 크기, CPU 시간)."),
                ("📊", "인터랙티브 차트",
                 "Plotly HTML 위젯 + 정적 PNG 렌더링. 결과를 Builder 인라인에서 미리보기."),
                ("💬", "멀티턴 대화",
                 "필요 시 데이터 구조를 묻고, 턴 간 맥락을 유지하여 반복 개선 지원."),
                ("📋", "데이터 붙여넣기",
                 "헤더 + 샘플 5~10줄을 붙여넣으면 Builder가 컬럼을 자동 인식하여 질문을 건너뜁니다."),
            ],
            "workflow": [
                ("1", "질의", "사용자가 자연어로 코드 요청 입력"),
                ("2", "분류", "L1 (대용량 → 외부 도구) / L2 (워크플로우) / L3 (지원 범위)"),
                ("3", "확인", "데이터가 애매하면 질문 하나; 명확하면 건너뜀"),
                ("4", "생성", "Qwen3-Coder:30b가 200줄 이내 R/Python 코드 작성"),
                ("5", "미리보기", "샌드박스 실행 (30초, 2GB) — 차트 + 콘솔 인라인"),
                ("6", "다운로드", ".R / .py 로컬 저장 후 자신의 데이터로 실행"),
            ],
            "in_scope_items": [
                "생물정보 분석용 R/Python 코드 스니펫",
                "DEG 시각화 (volcano, heatmap), PCA, 생존 분석",
                "통계 검정 (t-test, ANOVA, Cox 회귀)",
                "Tidyverse / pandas 데이터 가공",
                "패키지 추천 + 사용법 코드",
                "짧은 파이프라인 스크립트 (수십 MB 규모)",
            ],
            "out_scope_items": [
                "FASTQ/BAM 정렬 (BWA, STAR, bowtie2 권장)",
                "전체 게놈 / variant calling (GATK, nf-core 권장)",
                "TB 규모 데이터 (Nextflow, Snakemake 권장)",
                "데이터 파일 업로드 (파일은 받지 않습니다)",
                "패키지 설치 / 컴파일",
                "장시간 작업 (30초 타임아웃 초과)",
            ],
            "specs": [
                ("모델", "Qwen3-Coder:30b (~19GB VRAM, MoE 활성 3.3B)"),
                ("언어", "R 4.x, Python 3.11"),
                ("타임아웃", "실행당 30초"),
                ("메모리", "가상 주소공간 2GB"),
                ("파일 출력", "최대 10MB"),
                ("R 패키지", "DESeq2, edgeR, limma, clusterProfiler, ggplot2, pheatmap, EnhancedVolcano, plotly, survival, survminer, dplyr"),
                ("Python 패키지", "pandas, scanpy, pydeseq2, matplotlib, seaborn, plotly, scikit-learn, scipy, statsmodels, lifelines, biopython"),
                ("보안", "정적 패턴 검사 + OS 격리 (tmpdir) + ulimit 적용"),
            ],
        }

    # Feature cards
    feat_cards = "".join(f"""
<div class="cb-feat-card">
  <div class="cb-feat-icon">{icon}</div>
  <div class="cb-feat-title">{title}</div>
  <div class="cb-feat-desc">{desc}</div>
</div>""" for icon, title, desc in t["features"])

    # Workflow steps
    workflow_steps = "".join(f"""
<div class="cb-wf-step" style="animation-delay:{i * 0.08}s;">
  <div class="cb-wf-num">{num}</div>
  <div class="cb-wf-body">
    <div class="cb-wf-name">{name}</div>
    <div class="cb-wf-desc">{desc}</div>
  </div>
</div>""" for i, (num, name, desc) in enumerate(t["workflow"]))

    # Scope lists
    in_items = "".join(f'<li><span class="cb-check">✓</span>{x}</li>' for x in t["in_scope_items"])
    out_items = "".join(f'<li><span class="cb-cross">✗</span>{x}</li>' for x in t["out_scope_items"])

    # Tech specs rows
    spec_rows = "".join(f"""
<div class="cb-spec-row">
  <div class="cb-spec-key">{k}</div>
  <div class="cb-spec-val">{v}</div>
</div>""" for k, v in t["specs"])

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_BASE_CSS}

/* === HERO CARD === */
.cb-hero {{
  background: linear-gradient(135deg, #1a1a1a 0%, #2a2a2a 100%);
  color: #e0e0e0;
  border-radius: 16px;
  padding: 32px 40px;
  margin-bottom: 24px;
  position: relative;
  overflow: hidden;
}}
.cb-hero::before {{
  content: "";
  position: absolute;
  top: -50%; right: -20%;
  width: 600px; height: 600px;
  background: radial-gradient(circle, rgba(255,255,255,0.04) 0%, transparent 70%);
  pointer-events: none;
}}
.cb-hero-slogan {{
  font-size: 26px; font-style: italic; font-weight: 700;
  color: #e0e0e0; margin-bottom: 20px;
  letter-spacing: -0.02em;
  line-height: 1.3;
}}
.cb-hero-intro {{
  font-size: 14px; line-height: 1.7;
  color: #b8b8b8; max-width: 680px;
}}

/* === FEATURE GRID === */
.cb-section-title {{
  font-size: 13px; font-weight: 700;
  text-transform: uppercase; letter-spacing: 2px;
  color: #666; margin: 28px 0 14px;
  padding-left: 2px;
}}
.cb-feat-grid {{
  display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 14px;
}}
.cb-feat-card {{
  background: #fff; border: 1px solid #e0e0e0;
  border-radius: 12px; padding: 18px 20px;
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
}}
.cb-feat-card:hover {{
  transform: translateY(-2px);
  box-shadow: 0 6px 20px rgba(0,0,0,0.08);
  border-color: #999;
}}
.cb-feat-icon {{ font-size: 28px; margin-bottom: 8px; }}
.cb-feat-title {{
  font-size: 15px; font-weight: 700;
  color: #1a1a1a; margin-bottom: 6px;
}}
.cb-feat-desc {{
  font-size: 12px; color: #666; line-height: 1.55;
}}

/* === WORKFLOW === */
.cb-wf {{
  display: flex; flex-direction: column; gap: 0;
  background: #fafafa; border: 1px solid #e5e5e5;
  border-radius: 12px; padding: 20px 24px;
}}
.cb-wf-step {{
  display: flex; gap: 16px; padding: 12px 0;
  border-bottom: 1px dashed #e0e0e0;
  opacity: 0; animation: cb-step-in 0.4s ease forwards;
}}
.cb-wf-step:last-child {{ border-bottom: none; }}
@keyframes cb-step-in {{
  from {{ opacity: 0; transform: translateX(-8px); }}
  to   {{ opacity: 1; transform: translateX(0); }}
}}
.cb-wf-num {{
  flex-shrink: 0; width: 28px; height: 28px;
  background: #1a1a1a; color: #fff;
  border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-size: 13px; font-weight: 700;
  font-variant-numeric: tabular-nums;
}}
.cb-wf-body {{ flex: 1; }}
.cb-wf-name {{ font-size: 14px; font-weight: 700; color: #1a1a1a; }}
.cb-wf-desc {{ font-size: 12px; color: #666; margin-top: 2px; }}

/* === SCOPE === */
.cb-scope-grid {{
  display: grid; grid-template-columns: 1fr 1fr;
  gap: 16px;
}}
.cb-scope-col {{
  background: #fff; border: 1px solid #e0e0e0;
  border-radius: 12px; padding: 18px 22px;
}}
.cb-scope-col.cb-in {{ border-top: 3px solid #5cb85c; }}
.cb-scope-col.cb-out {{ border-top: 3px solid #d9534f; }}
.cb-scope-head {{
  font-size: 13px; font-weight: 700;
  text-transform: uppercase; letter-spacing: 1.5px;
  margin-bottom: 10px;
}}
.cb-in .cb-scope-head {{ color: #5cb85c; }}
.cb-out .cb-scope-head {{ color: #d9534f; }}
.cb-scope-col ul {{
  list-style: none; padding: 0;
}}
.cb-scope-col li {{
  font-size: 13px; color: #333; line-height: 1.6;
  padding: 5px 0; display: flex; gap: 8px; align-items: flex-start;
}}
.cb-check {{ color: #5cb85c; font-weight: 700; flex-shrink: 0; }}
.cb-cross {{ color: #d9534f; font-weight: 700; flex-shrink: 0; }}

/* === SPECS === */
.cb-specs {{
  background: #1e1e1e; color: #d4d4d4;
  border-radius: 12px; padding: 18px 24px;
  font-family: 'Menlo', 'Monaco', 'Courier New', monospace;
}}
.cb-spec-row {{
  display: flex; gap: 16px; padding: 7px 0;
  border-bottom: 1px solid rgba(255,255,255,0.08);
  font-size: 12px; line-height: 1.5;
}}
.cb-spec-row:last-child {{ border-bottom: none; }}
.cb-spec-key {{
  flex-shrink: 0; width: 110px;
  color: #9cdcfe; font-weight: 600;
}}
.cb-spec-val {{ color: #d4d4d4; word-break: break-word; }}

/* === RESPONSIVE === */
@media (max-width: 640px) {{
  .cb-scope-grid {{ grid-template-columns: 1fr; }}
  .cb-hero {{ padding: 24px 22px; }}
  .cb-hero-slogan {{ font-size: 22px; }}
}}

/* Reduced motion */
@media (prefers-reduced-motion: reduce) {{
  .cb-wf-step {{ animation: none !important; opacity: 1 !important; }}
  .cb-feat-card {{ transition: none !important; }}
}}
</style></head>
<body>

<div class="cb-hero">
  <div class="cb-hero-slogan">“{t["slogan"]}”</div>
  <div class="cb-hero-intro">{t["intro"]}</div>
</div>

<div class="cb-section-title">{t["features_title"]}</div>
<div class="cb-feat-grid">{feat_cards}</div>

<div class="cb-section-title">{t["workflow_title"]}</div>
<div class="cb-wf">{workflow_steps}</div>

<div class="cb-section-title">{t["scope_title"]}</div>
<div class="cb-scope-grid">
  <div class="cb-scope-col cb-in">
    <div class="cb-scope-head">{t["in_scope"]}</div>
    <ul>{in_items}</ul>
  </div>
  <div class="cb-scope-col cb-out">
    <div class="cb-scope-head">{t["out_scope"]}</div>
    <ul>{out_items}</ul>
  </div>
</div>

<div class="cb-section-title">{t["specs_title"]}</div>
<div class="cb-specs">{spec_rows}</div>

</body></html>"""

    st.html(html)


# =====================================================
# 7. COPAL Insight
# =====================================================

def render_copal_insight_section() -> None:
    """COPAL Insight 소개 — Hero card + 6 feature cards + workflow diagram +
    in/out scope + tech specs. Same visual language as render_copal_builder_section
    (ci- prefixed classes, isolated iframe — no collision risk with cb-)."""
    lang = st.session_state.get("ui_lang", "ko")

    if lang == "en":
        t = {
            "slogan": "One result table becomes a draft manuscript.",
            "intro": (
                "An automated manuscript-drafting pipeline for a completed analysis. "
                "COPAL Insight takes a research briefing, a hypothesis, and a single "
                "result table, and drafts a four-section English-language manuscript "
                "(Introduction, Results, Methods, Discussion) — grounded in code that "
                "actually ran on your data and citations from an actual PubMed search, "
                "never invented."
            ),
            "features_title": "Key Features",
            "workflow_title": "How It Works",
            "scope_title": "Scope",
            "in_scope": "In Scope",
            "out_scope": "Out of Scope",
            "specs_title": "Technical Specs",
            "features": [
                ("🧩", "4 Personas, 4 Model Tiers",
                 "Introduction (balanced 12B), Results (fast 4B + Coding_Agent), Methods (fast 4B), Discussion (reasoning 27B) — each section written by the tier suited to its task."),
                ("🧪", "Sandbox-Grounded Results",
                 "The Results section only reports numbers that literally appear in the console output of R/Python code actually executed on your uploaded table."),
                ("📄", "Builder-Style Plan Approval",
                 "Before any section is drafted, a concise plan (columns, thresholds, section order) is shown for approval — approve, request a change, or ask a question."),
                ("📚", "Vancouver Citations",
                 "Introduction and Discussion cite only PubMed identifiers returned by a real literature search, numbered and merged automatically across sections."),
                ("🛡️", "4-Layer Safety Net",
                 "Structured intake → deterministic + LLM validation → plan approval → frozen-context grounded generation — designed to keep every claim traceable."),
                ("⬇️", "PDF / Markdown / DOCX",
                 "Every export carries an \"AI-generated draft, please review before use\" watermark."),
            ],
            "workflow": [
                ("1", "Upload", "Briefing, hypothesis, and one result table (CSV/Excel, up to 50MB)"),
                ("2", "Validate", "Deterministic checks + one LLM semantic pass; ambiguity surfaces as up to 2 clarifying questions"),
                ("3", "Plan", "A concise plan is shown — approve, revise, or ask about it before anything is drafted"),
                ("4", "Draft", "Results (sandbox execution) → Methods → Introduction (PubMed) → Discussion (PubMed + chains prior sections)"),
                ("5", "Cite", "Vancouver-style numbering, merged and de-duplicated across sections by PMID"),
                ("6", "Export", "Download as PDF, Markdown, or DOCX — always watermarked"),
            ],
            "in_scope_items": [
                "One result table (CSV/Excel, ≤50MB) → 4-section manuscript draft",
                "Introduction / Results / Methods / Discussion, English only",
                "Every citation traced to a real PubMed search result",
                "Every reported number traced to sandbox-executed code",
                "An explicit plan shown for approval before drafting begins",
                "PDF, Markdown, and DOCX export",
            ],
            "out_scope_items": [
                "Multiple tables or multi-experiment synthesis in one draft",
                "Non-English manuscript output (briefing itself may be Korean)",
                "Citing anything the actual search did not return",
                "Skipping the plan-approval step",
                "A publication-ready draft without human review (always watermarked)",
                "Re-running or iterating on an already-completed draft (planned)",
            ],
            "specs": [
                ("Model tiers", "fast=gemma3 4B (Methods, Results narration), balanced=gemma3 12B (Introduction), reasoning=gemma3 27B (Discussion)"),
                ("Real analysis", "Coding_Agent (Qwen3-Coder:30B) generates R/Python, executed in the same 3-layer sandbox as COPAL Builder"),
                ("Table limit", "50MB, CSV or Excel (.xlsx/.xls)"),
                ("Citations", "Vancouver style, PubMed only, globally numbered and de-duplicated by PMID"),
                ("Safety net", "Structured intake -> deterministic + LLM validation -> plan approval -> frozen-context generation"),
                ("Export formats", "PDF, Markdown, DOCX (python-docx) — all watermarked"),
            ],
        }
    else:
        t = {
            "slogan": "분석 결과 표 하나가 초안 논문이 됩니다.",
            "intro": (
                "완료된 분석을 논문 초안으로 자동 작성하는 파이프라인입니다. "
                "연구 브리핑, 가설, 분석 결과 테이블 하나를 입력하면 4개 섹션 "
                "(Introduction, Results, Methods, Discussion)으로 구성된 영문 논문 "
                "초안을 작성합니다 — 실제 데이터에서 실행된 코드와 실제 PubMed "
                "검색 결과에 근거하며, 지어내지 않습니다."
            ),
            "features_title": "핵심 기능",
            "workflow_title": "동작 흐름",
            "scope_title": "범위",
            "in_scope": "지원",
            "out_scope": "비지원",
            "specs_title": "기술 사양",
            "features": [
                ("🧩", "4개 페르소나, 4개 모델 티어",
                 "Introduction(balanced 12B), Results(fast 4B + Coding_Agent), Methods(fast 4B), Discussion(reasoning 27B) — 섹션 성격에 맞는 티어가 각각 작성합니다."),
                ("🧪", "샌드박스 근거 결과",
                 "Results 섹션은 업로드한 테이블로 실제 실행된 R/Python 코드의 콘솔 출력에 그대로 등장하는 수치만 서술합니다."),
                ("📄", "Builder 스타일 플랜 승인",
                 "섹션 작성 전, 어떤 컬럼/기준/순서로 작성할지 요약한 플랜을 먼저 보여주고 승인 — 승인/수정 요청/질문 중 선택할 수 있습니다."),
                ("📚", "Vancouver 인용",
                 "Introduction·Discussion은 실제 PubMed 검색으로 찾은 문헌만 인용하며, 섹션 간 번호를 자동으로 병합·정렬합니다."),
                ("🛡️", "4중 안전망",
                 "구조화 입력 → 결정론적+LLM 검증 → 플랜 승인 → 확정 컨텍스트 기반 생성 — 모든 주장이 근거로 추적 가능하도록 설계했습니다."),
                ("⬇️", "PDF / Markdown / DOCX",
                 "모든 산출물에 \"AI가 생성한 초안 — 제출 전 반드시 검토\" 워터마크가 표시됩니다."),
            ],
            "workflow": [
                ("1", "업로드", "브리핑, 가설, 분석 결과 테이블 1개 (CSV/Excel, 최대 50MB)"),
                ("2", "검증", "결정론적 체크 + LLM 의미 검증 1회; 애매하면 최대 2개 확인 질문"),
                ("3", "플랜 확인", "작성 전 요약 플랜을 보여주고 승인/수정요청/질문 중 선택"),
                ("4", "작성", "Results(샌드박스 실행) → Methods → Introduction(PubMed) → Discussion(PubMed + 앞선 섹션 참조)"),
                ("5", "인용", "Vancouver 형식 번호 부여, 섹션 간 PMID 기준 중복 제거 및 병합"),
                ("6", "다운로드", "PDF / Markdown / DOCX 다운로드 — 항상 워터마크 표시"),
            ],
            "in_scope_items": [
                "결과 테이블 1개(CSV/Excel, ≤50MB) → 4섹션 논문 초안",
                "Introduction / Results / Methods / Discussion, 영문 전용",
                "모든 인용은 실제 PubMed 검색 결과로만 구성",
                "모든 수치는 샌드박스 실행 코드의 출력으로만 구성",
                "작성 시작 전 명시적 플랜 승인 단계",
                "PDF / Markdown / DOCX 다운로드",
            ],
            "out_scope_items": [
                "여러 테이블/다중 실험 통합 초안 작성",
                "영문 외 언어의 논문 출력 (브리핑 자체는 한국어 가능)",
                "실제 검색이 찾지 못한 문헌 인용",
                "플랜 승인 단계 생략",
                "사람의 검토 없이 바로 제출 가능한 원고 (항상 워터마크 표시)",
                "이미 완료된 초안의 재실행/반복 수정 (향후 계획)",
            ],
            "specs": [
                ("모델 티어", "fast=gemma3 4B(Methods, Results 서술), balanced=gemma3 12B(Introduction), reasoning=gemma3 27B(Discussion)"),
                ("실제 분석", "Coding_Agent(Qwen3-Coder:30B)가 R/Python 생성, COPAL Builder와 동일한 3-layer 샌드박스에서 실행"),
                ("테이블 한도", "50MB, CSV 또는 Excel(.xlsx/.xls)"),
                ("인용", "Vancouver 형식, PubMed 전용, PMID 기준 전역 번호 부여 및 중복 제거"),
                ("안전망", "구조화 입력 -> 결정론적+LLM 검증 -> 플랜 승인 -> 확정 컨텍스트 기반 생성"),
                ("출력 형식", "PDF, Markdown, DOCX(python-docx) — 전부 워터마크 표시"),
            ],
        }

    # Feature cards
    feat_cards = "".join(f"""
<div class="ci-feat-card">
  <div class="ci-feat-icon">{icon}</div>
  <div class="ci-feat-title">{title}</div>
  <div class="ci-feat-desc">{desc}</div>
</div>""" for icon, title, desc in t["features"])

    # Workflow steps
    workflow_steps = "".join(f"""
<div class="ci-wf-step" style="animation-delay:{i * 0.08}s;">
  <div class="ci-wf-num">{num}</div>
  <div class="ci-wf-body">
    <div class="ci-wf-name">{name}</div>
    <div class="ci-wf-desc">{desc}</div>
  </div>
</div>""" for i, (num, name, desc) in enumerate(t["workflow"]))

    # Scope lists
    in_items = "".join(f'<li><span class="ci-check">✓</span>{x}</li>' for x in t["in_scope_items"])
    out_items = "".join(f'<li><span class="ci-cross">✗</span>{x}</li>' for x in t["out_scope_items"])

    # Tech specs rows
    spec_rows = "".join(f"""
<div class="ci-spec-row">
  <div class="ci-spec-key">{k}</div>
  <div class="ci-spec-val">{v}</div>
</div>""" for k, v in t["specs"])

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_BASE_CSS}

/* === HERO CARD === */
.ci-hero {{
  background: linear-gradient(135deg, #1a1a1a 0%, #2a2a2a 100%);
  color: #e0e0e0;
  border-radius: 16px;
  padding: 32px 40px;
  margin-bottom: 24px;
  position: relative;
  overflow: hidden;
}}
.ci-hero::before {{
  content: "";
  position: absolute;
  top: -50%; right: -20%;
  width: 600px; height: 600px;
  background: radial-gradient(circle, rgba(255,255,255,0.04) 0%, transparent 70%);
  pointer-events: none;
}}
.ci-hero-slogan {{
  font-size: 26px; font-style: italic; font-weight: 700;
  color: #e0e0e0; margin-bottom: 20px;
  letter-spacing: -0.02em;
  line-height: 1.3;
}}
.ci-hero-intro {{
  font-size: 14px; line-height: 1.7;
  color: #b8b8b8; max-width: 680px;
}}

/* === FEATURE GRID === */
.ci-section-title {{
  font-size: 13px; font-weight: 700;
  text-transform: uppercase; letter-spacing: 2px;
  color: #666; margin: 28px 0 14px;
  padding-left: 2px;
}}
.ci-feat-grid {{
  display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 14px;
}}
.ci-feat-card {{
  background: #fff; border: 1px solid #e0e0e0;
  border-radius: 12px; padding: 18px 20px;
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
}}
.ci-feat-card:hover {{
  transform: translateY(-2px);
  box-shadow: 0 6px 20px rgba(0,0,0,0.08);
  border-color: #999;
}}
.ci-feat-icon {{ font-size: 28px; margin-bottom: 8px; }}
.ci-feat-title {{
  font-size: 15px; font-weight: 700;
  color: #1a1a1a; margin-bottom: 6px;
}}
.ci-feat-desc {{
  font-size: 12px; color: #666; line-height: 1.55;
}}

/* === WORKFLOW === */
.ci-wf {{
  display: flex; flex-direction: column; gap: 0;
  background: #fafafa; border: 1px solid #e5e5e5;
  border-radius: 12px; padding: 20px 24px;
}}
.ci-wf-step {{
  display: flex; gap: 16px; padding: 12px 0;
  border-bottom: 1px dashed #e0e0e0;
  opacity: 0; animation: ci-step-in 0.4s ease forwards;
}}
.ci-wf-step:last-child {{ border-bottom: none; }}
@keyframes ci-step-in {{
  from {{ opacity: 0; transform: translateX(-8px); }}
  to   {{ opacity: 1; transform: translateX(0); }}
}}
.ci-wf-num {{
  flex-shrink: 0; width: 28px; height: 28px;
  background: #1a1a1a; color: #fff;
  border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-size: 13px; font-weight: 700;
  font-variant-numeric: tabular-nums;
}}
.ci-wf-body {{ flex: 1; }}
.ci-wf-name {{ font-size: 14px; font-weight: 700; color: #1a1a1a; }}
.ci-wf-desc {{ font-size: 12px; color: #666; margin-top: 2px; }}

/* === SCOPE === */
.ci-scope-grid {{
  display: grid; grid-template-columns: 1fr 1fr;
  gap: 16px;
}}
.ci-scope-col {{
  background: #fff; border: 1px solid #e0e0e0;
  border-radius: 12px; padding: 18px 22px;
}}
.ci-scope-col.ci-in {{ border-top: 3px solid #5cb85c; }}
.ci-scope-col.ci-out {{ border-top: 3px solid #d9534f; }}
.ci-scope-head {{
  font-size: 13px; font-weight: 700;
  text-transform: uppercase; letter-spacing: 1.5px;
  margin-bottom: 10px;
}}
.ci-in .ci-scope-head {{ color: #5cb85c; }}
.ci-out .ci-scope-head {{ color: #d9534f; }}
.ci-scope-col ul {{
  list-style: none; padding: 0;
}}
.ci-scope-col li {{
  font-size: 13px; color: #333; line-height: 1.6;
  padding: 5px 0; display: flex; gap: 8px; align-items: flex-start;
}}
.ci-check {{ color: #5cb85c; font-weight: 700; flex-shrink: 0; }}
.ci-cross {{ color: #d9534f; font-weight: 700; flex-shrink: 0; }}

/* === SPECS === */
.ci-specs {{
  background: #1e1e1e; color: #d4d4d4;
  border-radius: 12px; padding: 18px 24px;
  font-family: 'Menlo', 'Monaco', 'Courier New', monospace;
}}
.ci-spec-row {{
  display: flex; gap: 16px; padding: 7px 0;
  border-bottom: 1px solid rgba(255,255,255,0.08);
  font-size: 12px; line-height: 1.5;
}}
.ci-spec-row:last-child {{ border-bottom: none; }}
.ci-spec-key {{
  flex-shrink: 0; width: 110px;
  color: #9cdcfe; font-weight: 600;
}}
.ci-spec-val {{ color: #d4d4d4; word-break: break-word; }}

/* === RESPONSIVE === */
@media (max-width: 640px) {{
  .ci-scope-grid {{ grid-template-columns: 1fr; }}
  .ci-hero {{ padding: 24px 22px; }}
  .ci-hero-slogan {{ font-size: 22px; }}
}}

/* Reduced motion */
@media (prefers-reduced-motion: reduce) {{
  .ci-wf-step {{ animation: none !important; opacity: 1 !important; }}
  .ci-feat-card {{ transition: none !important; }}
}}
</style></head>
<body>

<div class="ci-hero">
  <div class="ci-hero-slogan">“{t["slogan"]}”</div>
  <div class="ci-hero-intro">{t["intro"]}</div>
</div>

<div class="ci-section-title">{t["features_title"]}</div>
<div class="ci-feat-grid">{feat_cards}</div>

<div class="ci-section-title">{t["workflow_title"]}</div>
<div class="ci-wf">{workflow_steps}</div>

<div class="ci-section-title">{t["scope_title"]}</div>
<div class="ci-scope-grid">
  <div class="ci-scope-col ci-in">
    <div class="ci-scope-head">{t["in_scope"]}</div>
    <ul>{in_items}</ul>
  </div>
  <div class="ci-scope-col ci-out">
    <div class="ci-scope-head">{t["out_scope"]}</div>
    <ul>{out_items}</ul>
  </div>
</div>

<div class="ci-section-title">{t["specs_title"]}</div>
<div class="ci-specs">{spec_rows}</div>

</body></html>"""

    st.html(html)

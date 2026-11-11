"""Workflow Panel Component - DAG Visualization

- 시스템 에이전트 포함 (Intent → Story → ... → Orchestrator)
- 브랜치/합류 DAG 레이아웃 (CSS div 커넥션)
- 긴 워크플로우 2줄 turn-around
- 펄스 테두리 애니메이션 (Running)
- 모눈종이 배경
"""
import math

import streamlit as st

from web.config import WORKFLOW_STATUS_CONFIG, AGENT_ICONS_UNICODE, UI_TEXTS


# === Layout Constants ===

_NODE_W = 148
_NODE_H = 68
_LEVEL_GAP = 72
_NODE_VGAP = 18
_PAD = 28
_TURN_GAP = 44
_MAX_COLS = 4

_SYS_PREFIX = ["Intent_Analyzer", "Story_Matcher"]
_SYS_SUFFIX = ["Orchestrator"]


# === Public API ===


def render_workflow_panel(
    workflow: list[str] | None = None,
    current_step: int = 0,
    step_status: dict[str, str] | None = None,
    story_id: str | None = None,
    workflow_details: list[dict] | None = None,
) -> None:
    """DAG 워크플로우 시각화 (시스템 에이전트 포함)"""
    if not workflow:
        return

    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    st.subheader(t["workflow_viz"])

    if story_id:
        st.caption(f"**Story:** {story_id}")

    # 시스템 에이전트 포함 전체 파이프라인 구축
    full_wf, full_details = _wrap_system_agents(workflow, workflow_details)
    resolved = _resolve_statuses(full_wf, step_status or {})
    levels, deps = _build_dag(full_wf, full_details)

    st.html(_build_dag_html(levels, deps, resolved))


# === System Agent Wrapping ===


def _wrap_system_agents(
    workflow: list[str],
    workflow_details: list[dict] | None,
) -> tuple[list[str], list[dict]]:
    """시스템 에이전트를 앞뒤에 추가하여 전체 파이프라인 구축"""
    full_wf = _SYS_PREFIX + list(workflow) + _SYS_SUFFIX
    full_details: list[dict] = []

    # Intent_Analyzer: 의존성 없음
    full_details.append({"agent": "Intent_Analyzer", "depends_on": []})
    # Story_Matcher: Intent에 의존
    full_details.append({"agent": "Story_Matcher", "depends_on": ["Intent_Analyzer"]})

    # 워크플로우 에이전트: 의존성 없는 첫 레벨 → Story_Matcher에 의존
    if workflow_details:
        first_level = {
            d["agent"] for d in workflow_details
            if not d.get("depends_on")
        }
        for d in workflow_details:
            new_d = dict(d)
            if new_d["agent"] in first_level:
                new_d["depends_on"] = ["Story_Matcher"]
            full_details.append(new_d)
    else:
        # 선형 폴백
        for i, agent in enumerate(workflow):
            dep = "Story_Matcher" if i == 0 else workflow[i - 1]
            full_details.append({"agent": agent, "depends_on": [dep]})

    # Orchestrator: 마지막 레벨 에이전트에 의존
    wf_set = set(workflow)
    depended_on = set()
    for d in full_details:
        for dep in d.get("depends_on", []):
            if dep in wf_set:
                depended_on.add(dep)
    last_agents = [a for a in workflow if a not in depended_on] or [workflow[-1]]
    full_details.append({"agent": "Orchestrator", "depends_on": last_agents})

    return full_wf, full_details


# === DAG Construction ===


def _build_dag(
    workflow: list[str],
    workflow_details: list[dict] | None,
) -> tuple[list[list[str]], dict[str, list[str]]]:
    """위상 정렬로 실행 레벨 + 의존성 맵 생성"""
    if not workflow_details:
        levels = [[a] for a in workflow]
        deps: dict[str, list[str]] = {}
        for i in range(1, len(workflow)):
            deps[workflow[i]] = [workflow[i - 1]]
        return levels, deps

    wf_set = set(workflow)
    deps = {}
    for step in workflow_details:
        a = step["agent"]
        if a in wf_set:
            deps[a] = [d for d in step.get("depends_on", []) if d in wf_set]
    for a in workflow:
        if a not in deps:
            deps[a] = []

    levels: list[list[str]] = []
    assigned: set[str] = set()
    remaining = set(workflow)
    while remaining:
        cur = [a for a in workflow if a in remaining
               and all(d in assigned for d in deps.get(a, []))]
        if not cur:
            cur = [a for a in workflow if a in remaining]
        levels.append(cur)
        assigned.update(cur)
        remaining -= set(cur)
    return levels, deps


# === Status ===


def _resolve_statuses(
    full_wf: list[str],
    step_status: dict[str, str],
) -> dict[str, str]:
    """이벤트 기반 상태 결정 (없으면 pending)"""
    return {a: step_status.get(a, "pending") for a in full_wf}


# === Layout (Single / Two-Row) ===


def _adaptive_sizes(total_nodes: int) -> tuple[int, int, int, int, int]:
    """노드 수에 따른 반응형 크기 (node_w, node_h, level_gap, font, icon)"""
    if total_nodes >= 9:
        return 120, 56, 56, 10, 15
    if total_nodes >= 7:
        return 136, 62, 64, 10, 16
    if total_nodes >= 5:
        return 148, 68, 72, 11, 18
    return 160, 72, 80, 12, 20


def _compute_layout(
    levels: list[list[str]],
) -> tuple[dict[str, tuple[float, float]], float, float, bool]:
    """
    DAG 레이아웃 계산. 레벨이 MAX_COLS 초과 시 2줄 turn-around.

    Returns: (positions, total_w, total_h, is_two_row)
    """
    total_nodes = sum(len(lv) for lv in levels)
    nw, nh, lg, _, _ = _adaptive_sizes(total_nodes)
    vg = _NODE_VGAP

    n_levels = len(levels)
    use_two_row = n_levels > _MAX_COLS

    if not use_two_row:
        return _layout_single(levels, nw, nh, lg, vg)
    return _layout_two_row(levels, nw, nh, lg, vg)


def _layout_single(
    levels, nw, nh, lg, vg,
) -> tuple[dict[str, tuple[float, float]], float, float, bool]:
    max_b = max(len(lv) for lv in levels)
    n = len(levels)
    tw = n * nw + (n - 1) * lg + 2 * _PAD
    th = max_b * nh + (max_b - 1) * vg + 2 * _PAD

    pos = {}
    for col, lv in enumerate(levels):
        x = _PAD + col * (nw + lg)
        lv_h = len(lv) * nh + (len(lv) - 1) * vg
        sy = _PAD + (th - 2 * _PAD - lv_h) / 2
        for row, agent in enumerate(lv):
            pos[agent] = (x, sy + row * (nh + vg))
    return pos, tw, th, False


def _layout_two_row(
    levels, nw, nh, lg, vg,
) -> tuple[dict[str, tuple[float, float]], float, float, bool]:
    mid = (len(levels) + 1) // 2
    row1 = levels[:mid]
    row2 = levels[mid:]
    n_cols = max(len(row1), len(row2))

    max_b1 = max(len(lv) for lv in row1)
    max_b2 = max(len(lv) for lv in row2) if row2 else 1
    rh1 = max_b1 * nh + (max_b1 - 1) * vg
    rh2 = max_b2 * nh + (max_b2 - 1) * vg

    tw = n_cols * nw + (n_cols - 1) * lg + 2 * _PAD
    th = rh1 + _TURN_GAP + rh2 + 2 * _PAD

    pos = {}
    # Row 1: left-to-right
    for col, lv in enumerate(row1):
        x = _PAD + col * (nw + lg)
        lv_h = len(lv) * nh + (len(lv) - 1) * vg
        sy = _PAD + (rh1 - lv_h) / 2
        for row, agent in enumerate(lv):
            pos[agent] = (x, sy + row * (nh + vg))

    # Row 2: right-to-left (reversed column order)
    r2_top = _PAD + rh1 + _TURN_GAP
    for i, lv in enumerate(row2):
        col = n_cols - 1 - i
        x = _PAD + col * (nw + lg)
        lv_h = len(lv) * nh + (len(lv) - 1) * vg
        sy = r2_top + (rh2 - lv_h) / 2
        for row, agent in enumerate(lv):
            pos[agent] = (x, sy + row * (nh + vg))

    return pos, tw, th, True


# === HTML Assembly ===


def _build_dag_html(
    levels: list[list[str]],
    deps: dict[str, list[str]],
    status_map: dict[str, str],
) -> str:
    pos, tw, th, _ = _compute_layout(levels)
    total_n = sum(len(lv) for lv in levels)
    nw, nh, _, fs, isz = _adaptive_sizes(total_n)

    css = _build_css(nw, nh, fs, isz)
    nodes = _build_nodes(pos, status_map, nw, nh)
    conns = _build_connections_css(pos, deps, status_map, nw, nh)

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>{css}</style></head>
<body>
<div class="wf-container" style="width:{tw}px;height:{th}px;">
{nodes}
{conns}
</div>
</body></html>"""


# === CSS ===


def _build_css(nw: int, nh: int, fs: int, isz: int) -> str:
    px = 10 if nw < 140 else 14
    bf = max(fs - 2, 8)
    br = 12
    bw = 3

    return f"""
    * {{ margin:0; padding:0; box-sizing:border-box; }}
    body {{ font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
            background:transparent; overflow:hidden; }}

    /* === Reduced Motion ===  */
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        animation-duration: 0.01ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.01ms !important;
      }}
      .wf-card::after {{ display:none !important; }}
    }}

    /* === 모눈종이 배경 === */
    .wf-container {{
      position:relative; margin:0 auto;
      background-color: #fafafa;
      background-image:
        radial-gradient(circle, #e2e8f0 1px, transparent 1px);
      background-size: 20px 20px;
      border: 1px solid #e0e0e0;
      border-radius: 16px;
      box-shadow: 0 2px 12px rgba(0,0,0,0.04);
    }}

    /* === NODE === */
    .wf-node {{ position:absolute; z-index:2; }}
    .wf-card {{
      width:{nw}px; height:{nh}px;
      border-radius:{br}px; border:2px solid #ddd;
      background: linear-gradient(135deg, #fafafa, #f2f2f2);
      display:flex; align-items:center; padding:0 {px}px; gap:8px;
      position:relative; overflow:visible;
      box-shadow: 0 1px 4px rgba(0,0,0,0.06);
      cursor:default;
    }}
    .wf-card:hover {{
      transform:translateY(-2px);
      box-shadow:0 6px 20px rgba(0,0,0,0.1);
    }}
    .wf-icon {{ font-size:{isz}px; flex-shrink:0; width:{isz+4}px; text-align:center; }}
    .wf-info {{ display:flex; flex-direction:column; min-width:0; flex:1; }}
    .wf-name {{
      font-size:{fs}px; font-weight:600; color:#1a1a1a;
      white-space:nowrap; overflow:hidden; text-overflow:ellipsis; line-height:1.3;
    }}
    .wf-badge {{
      display:inline-flex; align-items:center; gap:3px;
      font-size:{bf}px; font-weight:500; padding:1px 6px;
      border-radius:8px; margin-top:2px; width:fit-content;
      animation: badge-in 0.4s ease-out both;
    }}
    .wf-badge-icon {{ font-size:{max(bf-1,7)}px; }}
    @keyframes badge-in {{
      0%   {{ opacity:0; transform:translateY(3px); }}
      100% {{ opacity:1; transform:translateY(0); }}
    }}

    /* === PENDING — staggered fade-in === */
    .wf-card.s-pending {{
      border-color:#ddd; opacity:0;
      animation: node-fade-in 0.5s ease-out forwards;
    }}
    @keyframes node-fade-in {{
      0%   {{ opacity:0; transform:scale(0.92); }}
      100% {{ opacity:0.5; transform:scale(1); }}
    }}

    /* === RUNNING — soft glow + ripple pulse === */
    .wf-card.s-running {{
      border: {bw}px solid #555;
      background: linear-gradient(135deg, #f5f5f5, #ececec);
      animation: activate-in 0.6s cubic-bezier(0.34,1.56,0.64,1) both,
                 running-glow 3s ease-in-out 0.6s infinite;
      z-index:3;
    }}
    /* Ripple ring (::after pseudo-element, like ANIMAL_ATLAS node-pulse) */
    .wf-card.s-running::after {{
      content:'';
      position:absolute; inset:-4px;
      border-radius:{br+2}px;
      border:2px solid rgba(80,80,80,0.3);
      animation: ripple-out 1.8s ease-out infinite;
      pointer-events:none;
    }}
    @keyframes activate-in {{
      0%   {{ opacity:0.5; transform:scale(0.95); box-shadow: 0 0 0 rgba(0,0,0,0); }}
      100% {{ opacity:1; transform:scale(1); box-shadow: 0 0 16px rgba(0,0,0,0.12); }}
    }}
    @keyframes running-glow {{
      0%,100% {{
        box-shadow: 0 0 12px rgba(0,0,0,0.10), 0 0 24px rgba(0,0,0,0.04);
        border-color: #555;
        transform: scale(1);
      }}
      50% {{
        box-shadow: 0 0 20px rgba(0,0,0,0.16), 0 0 40px rgba(0,0,0,0.06);
        border-color: #444;
        transform: scale(1.02);
      }}
    }}
    @keyframes ripple-out {{
      0%   {{ opacity:0.5; transform:scale(1); }}
      100% {{ opacity:0; transform:scale(1.25); }}
    }}

    /* === SUCCESS / COMPLETED — settle-in from glow === */
    .wf-card.s-success, .wf-card.s-completed {{
      border-color:#333;
      background: linear-gradient(135deg, #f0f0f0, #e8e8e8);
      animation: settle-in 0.6s cubic-bezier(0.22,1,0.36,1) both;
      box-shadow: 0 2px 8px rgba(0,0,0,0.08);
    }}
    @keyframes settle-in {{
      0%   {{ opacity:0.7; transform:scale(1.04); box-shadow: 0 0 20px rgba(0,0,0,0.15); }}
      40%  {{ transform:scale(0.98); }}
      70%  {{ transform:scale(1.01); }}
      100% {{ opacity:1; transform:scale(1); box-shadow: 0 2px 8px rgba(0,0,0,0.08); }}
    }}

    /* === ERROR === */
    .wf-card.s-error {{
      border-color:#999;
      background: linear-gradient(135deg, #f0f0f0, #e8e8e8);
      animation: shake .5s ease-out both;
      box-shadow: 0 2px 8px rgba(0,0,0,0.08);
    }}
    @keyframes shake {{
      0%,100%{{ transform:translateX(0); }}
      20%{{ transform:translateX(-4px); }}  40%{{ transform:translateX(4px); }}
      60%{{ transform:translateX(-2px); }}  80%{{ transform:translateX(2px); }}
    }}

    /* === PARTIAL === */
    .wf-card.s-partial {{
      border-color:#999;
      background: linear-gradient(135deg, #f5f5f5, #efefef);
      box-shadow: 0 2px 8px rgba(0,0,0,0.06);
      animation: settle-in 0.6s cubic-bezier(0.22,1,0.36,1) both;
    }}

    /* === SKIPPED === */
    .wf-card.s-skipped {{ border-color:#ccc; background:#f5f5f5; opacity:.4; }}

    /* === CONNECTION LINE FLOW (active) === */
    .wf-conn-active {{
      animation: conn-flow 0.8s linear infinite;
    }}
    @keyframes conn-flow {{
      0%   {{ background-position: 0 0; }}
      100% {{ background-position: 20px 0; }}
    }}

    """


# === Nodes ===


def _build_nodes(pos, status_map, nw, nh) -> str:
    default = WORKFLOW_STATUS_CONFIG["pending"]
    parts = []
    # Sort by (x, y) for left-to-right staggered fade-in on pending nodes
    sorted_agents = sorted(pos.items(), key=lambda item: (item[1][0], item[1][1]))
    for idx, (agent, (x, y)) in enumerate(sorted_agents):
        st_ = status_map.get(agent, "pending")
        cfg = WORKFLOW_STATUS_CONFIG.get(st_, default)
        icon = AGENT_ICONS_UNICODE.get(agent, "\U0001f916")
        name = agent.replace("_", " ")
        delay_style = f"animation-delay:{idx * 0.08:.2f}s;" if st_ == "pending" else ""
        parts.append(
            f'  <div class="wf-node" style="left:{x}px;top:{y}px;width:{nw}px;height:{nh}px;">'
            f'<div class="wf-card s-{st_}" style="{delay_style}">'
            f'<div class="wf-icon">{icon}</div>'
            f'<div class="wf-info">'
            f'<div class="wf-name" title="{agent}">{name}</div>'
            f'<div class="wf-badge" style="background:{cfg["badge_bg"]};color:{cfg["badge_text"]};">'
            f'<span class="wf-badge-icon">{cfg["icon"]}</span> {cfg["label"]}'
            f'</div></div></div></div>'
        )
    return "\n".join(parts)


# === CSS Connections (div 기반 직선 + 화살촉) ===


_CONN_COLORS = {
    "done": "#333",
    "active": "#555",
    "pending": "#ddd",
    "default": "#999",
}


def _build_connections_css(pos, deps, status_map, nw, nh) -> str:
    """CSS div 기반 연결선 + 화살촉 생성"""
    parts = []
    for agent, agent_deps in deps.items():
        if agent not in pos:
            continue
        for dep in agent_deps:
            if dep not in pos:
                continue
            parts.append(_make_css_conn(
                pos[dep], pos[agent], nw, nh,
                status_map.get(dep, "pending"),
                status_map.get(agent, "pending"),
            ))
    return "\n".join(parts)


def _make_css_conn(src, tgt, nw, nh, src_st, tgt_st) -> str:
    """단일 연결: 직선 div + CSS border 삼각형 화살촉"""
    sx, sy = src
    tx, ty = tgt
    dx = tx - sx
    dy = ty - sy

    # 연결점 결정 (기존 로직 유지)
    if abs(dy) > nh * 0.8 and abs(dx) < nw * 1.5:
        # 세로 (turn-around)
        x1, y1 = sx + nw / 2, sy + nh
        x2, y2 = tx + nw / 2, ty
    elif dx >= 0:
        # 좌→우
        x1, y1 = sx + nw, sy + nh / 2
        x2, y2 = tx, ty + nh / 2
    else:
        # 우→좌 (row 2)
        x1, y1 = sx, sy + nh / 2
        x2, y2 = tx + nw, ty + nh / 2

    cdx = x2 - x1
    cdy = y2 - y1
    length = math.sqrt(cdx * cdx + cdy * cdy)
    if length < 1:
        return ""
    angle = math.degrees(math.atan2(cdy, cdx))

    # 상태별 스타일
    done = ("success", "completed")
    if src_st in done and tgt_st == "running":
        color, w, opa, dash = _CONN_COLORS["active"], 2.5, 1.0, True
    elif src_st in done and tgt_st in done:
        color, w, opa, dash = _CONN_COLORS["done"], 2.5, 1.0, False
    elif src_st in done:
        color, w, opa, dash = _CONN_COLORS["default"], 2, 0.8, False
    else:
        color, w, opa, dash = _CONN_COLORS["pending"], 1.5, 0.5, True

    arr_w = 8   # 화살촉 길이 (px)
    arr_h = 5   # 화살촉 반높이 (px)
    line_len = max(0, length - arr_w)

    # 직선 div (transform-origin: 왼쪽 중앙, rotate로 방향 설정)
    is_active = src_st in done and tgt_st == "running"
    if dash:
        bg = (f"background:repeating-linear-gradient(90deg,"
              f"{color} 0,{color} 5px,transparent 5px,transparent 10px);"
              f"background-size:20px 100%")
    else:
        bg = f"background:{color}"

    active_cls = ' class="wf-conn-active"' if is_active else ""
    line = (
        f'<div{active_cls} style="position:absolute;left:{x1:.1f}px;top:{y1 - w/2:.1f}px;'
        f'width:{line_len:.1f}px;height:{w}px;{bg};'
        f'transform-origin:0 50%;transform:rotate({angle:.2f}deg);'
        f'opacity:{opa};z-index:1;pointer-events:none;border-radius:1px;"></div>'
    )

    # 화살촉 (CSS border 삼각형 — 기본 우향, rotate로 방향 맞춤)
    # tip(오른쪽 꼭짓점)이 (x2, y2)에 위치하도록 배치
    arrow = (
        f'<div style="position:absolute;'
        f'left:{x2 - arr_w:.1f}px;top:{y2 - arr_h:.1f}px;'
        f'width:0;height:0;'
        f'border-top:{arr_h}px solid transparent;'
        f'border-bottom:{arr_h}px solid transparent;'
        f'border-left:{arr_w}px solid {color};'
        f'transform-origin:{arr_w}px {arr_h}px;'
        f'transform:rotate({angle:.2f}deg);'
        f'opacity:{opa};z-index:1;pointer-events:none;"></div>'
    )

    return line + "\n" + arrow

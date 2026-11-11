"""Compact resource-monitor badges for the top navigation bar.

Shows: active session count, CPU %, GPU %.
Hover tooltip warns when the system is under heavy load.
Cached 5s in session_state to avoid hammering the FastAPI endpoint.
"""
import html
import time

import httpx
import streamlit as st


_CACHE_TTL = 5.0  # seconds

# Load thresholds (percent / count / °C)
_CPU_WARN = 80.0
_GPU_WARN = 85.0
_MEM_WARN = 85.0
_JOBS_WARN = 6        # active jobs warn
_JOBS_BLOCK = 10      # active jobs block (matches backend CAPACITY_THRESHOLDS)
_TEMP_WARN = 76       # GPU temp warn
_TEMP_BLOCK = 85      # GPU temp block (matches backend)


# === i18n for the tooltip (top_nav already uses session_state.ui_lang) ===

_MSGS = {
    "ko": {
        "jobs": "작업",
        "cpu": "CPU",
        "gpu": "GPU",
        "mem": "MEM",
        "temp": "온도",
        "ok": "시스템 여유 있음",
        "warn": "⚠️ 리소스 부하로 분석이 느릴 수 있습니다",
        "block": "🔴 리소스 한도 도달 — 새 작업 차단됨",
        "na": "N/A",
        "unreachable": "확인 불가",
    },
    "en": {
        "jobs": "Jobs",
        "cpu": "CPU",
        "gpu": "GPU",
        "mem": "MEM",
        "temp": "Temp",
        "ok": "System has headroom",
        "warn": "⚠️ Analysis may be slow due to load",
        "block": "🔴 Capacity reached — new jobs blocked",
        "na": "N/A",
        "unreachable": "unreachable",
    },
}


def _fetch_resources() -> dict:
    """GET /system/resources with 5s TTL cache (session_state)."""
    now = time.time()
    cached = st.session_state.get("_resource_cache")
    cached_at = st.session_state.get("_resource_cache_ts", 0)

    if cached is not None and (now - cached_at) < _CACHE_TTL:
        return cached

    try:
        from web.config import get_web_settings  # API_PORT 를 바꾼 설치도 따라가게
        r = httpx.get(get_web_settings().api_base_url.rstrip("/") + "/system/resources", timeout=2.0)
        data = r.json() if r.status_code == 200 else {}
    except Exception:
        data = {}

    st.session_state["_resource_cache"] = data
    st.session_state["_resource_cache_ts"] = now
    return data


def _fmt_pct(v) -> str:
    """Format percentage: None → '—', float → '12%'."""
    if v is None:
        return "—"
    try:
        return f"{int(round(float(v)))}%"
    except (TypeError, ValueError):
        return "—"


def _fmt_temp(v) -> str:
    """Format temperature: None → '—', number → '48°C'."""
    if v is None:
        return "—"
    try:
        return f"{int(round(float(v)))}°C"
    except (TypeError, ValueError):
        return "—"


def _aggregate_gpu(data: dict):
    """Max GPU %/temp across local (master) and cluster worker nodes.

    None values are ignored. Returns (pct, temp), each None if no value.
    """
    pcts = []
    temps = []
    for pct, temp in (
        (data.get("gpu_percent"), data.get("gpu_temp_c")),
        *((n.get("gpu_percent"), n.get("gpu_temp_c")) for n in (data.get("cluster_nodes") or [])),
    ):
        if pct is not None:
            try:
                pcts.append(float(pct))
            except (TypeError, ValueError):
                pass
        if temp is not None:
            try:
                temps.append(float(temp))
            except (TypeError, ValueError):
                pass
    return (max(pcts) if pcts else None, max(temps) if temps else None)


def _node_lines(data: dict, t: dict, local_pct, local_temp) -> str:
    """Per-node GPU breakdown for the hover tooltip (one line per node)."""
    lines = [f"A(master): {_fmt_pct(local_pct)} / {_fmt_temp(local_temp)}"]
    letters = "BCDEFGHIJKLMNOPQRSTUVWXYZ"
    for i, node in enumerate(data.get("cluster_nodes") or []):
        label = letters[i] if i < len(letters) else f"W{i + 1}"
        ip = node.get("mgmt_ip", "?")
        suffix = f" ({t['unreachable']})" if node.get("stale") else ""
        lines.append(
            f"{label}(worker, {ip}): "
            f"{_fmt_pct(node.get('gpu_percent'))} / {_fmt_temp(node.get('gpu_temp_c'))}{suffix}"
        )
    return "\n".join(lines)


def _color_for(pct, warn: float) -> str:
    """Badge color by threshold."""
    if pct is None:
        return "#999"
    try:
        p = float(pct)
    except (TypeError, ValueError):
        return "#999"
    if p >= warn:
        return "#d9534f"  # red
    if p >= warn * 0.7:
        return "#f0ad4e"  # amber
    return "#5cb85c"  # green


def render_resource_badges() -> None:
    """Render compact badge row inside the current Streamlit container."""
    data = _fetch_resources()
    lang = st.session_state.get("ui_lang", "ko")
    t = _MSGS.get(lang, _MSGS["ko"])

    # active_jobs replaces sessions as the primary load metric
    jobs = int(data.get("active_jobs", 0) or 0)
    cpu = data.get("cpu_percent")
    mem = data.get("memory_percent")

    # GPU %/temp: aggregate max across local (master) + cluster workers.
    # Local values are kept separately for the per-node tooltip breakdown.
    local_gpu = data.get("gpu_percent")
    local_temp = data.get("gpu_temp_c")
    gpu, gpu_temp = _aggregate_gpu(data)
    cluster_enabled = bool(data.get("cluster_enabled"))

    # Block / warn decisions (mirror backend thresholds)
    blocked = (
        jobs >= _JOBS_BLOCK
        or (gpu_temp is not None and gpu_temp >= _TEMP_BLOCK)
    )
    warn = (
        jobs >= _JOBS_WARN
        or (gpu_temp is not None and gpu_temp >= _TEMP_WARN)
        or (cpu is not None and float(cpu) >= _CPU_WARN)
        or (gpu is not None and float(gpu) >= _GPU_WARN)
        or (mem is not None and float(mem) >= _MEM_WARN)
    )
    if blocked:
        tooltip = t["block"]
    elif warn:
        tooltip = t["warn"]
    else:
        tooltip = t["ok"]

    if cluster_enabled:
        # 주의: title 속성 안에 빈 줄(\n\n)을 넣으면 Streamlit의 markdown 파서가
        # "빈 줄 = HTML 블록 종료"로 해석해 태그가 끊기고 나머지 텍스트가
        # 페이지에 그대로 노출된다 (한 줄만 띄우는 \n은 안전).
        tooltip = f"{tooltip}\n{_node_lines(data, t, local_gpu, local_temp)}"

    # Colors
    if jobs >= _JOBS_BLOCK:
        jobs_color = "#d9534f"
    elif jobs >= _JOBS_WARN:
        jobs_color = "#f0ad4e"
    else:
        jobs_color = "#5cb85c"
    if gpu_temp is None:
        temp_color = "#999"
    elif gpu_temp >= _TEMP_BLOCK:
        temp_color = "#d9534f"
    elif gpu_temp >= _TEMP_WARN:
        temp_color = "#f0ad4e"
    else:
        temp_color = "#5cb85c"
    cpu_color = _color_for(cpu, _CPU_WARN)
    gpu_color = _color_for(gpu, _GPU_WARN)
    mem_color = _color_for(mem, _MEM_WARN)

    badge_base = (
        "display:inline-flex; align-items:center; gap:5px;"
        "padding:4px 9px; border-radius:999px;"
        "font-size:11px; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;"
        "font-variant-numeric:tabular-nums;"
        "background:#f5f5f5; border:1px solid #e0e0e0; color:#1a1a1a;"
        "white-space:nowrap;"
    )
    dot = "display:inline-block; width:7px; height:7px; border-radius:50%;"

    if blocked:
        status_icon = "🔴 "
    elif warn:
        status_icon = "⚠️ "
    else:
        status_icon = ""

    temp_text = _fmt_temp(gpu_temp)

    if cluster_enabled:
        node_count = 1 + len(data.get("cluster_nodes") or [])
        cluster_badge = f'<span style="{badge_base}">🖥️×{node_count}</span>'
    else:
        cluster_badge = ""

    # 개행을 &#10;으로 인코딩 — 속성값에 원문 \n이 남아있으면(특히 연속 2개,
    # 즉 빈 줄) Streamlit markdown 파서가 "빈 줄 = HTML 블록 종료"로 오인해
    # 태그가 끊기고 나머지가 페이지에 그대로 노출되는 문제가 재발할 수 있다.
    tooltip_attr = html.escape(tooltip, quote=True).replace("\n", "&#10;")

    # 노드 개수(1개/2개/N개)나 어떤 필드가 비든(status_icon=="" 등) 항상
    # 안전하도록, 줄바꿈이 전혀 없는 한 줄짜리 HTML로 조립한다. Streamlit의
    # markdown 파서는 여러 줄 HTML 태그 중간에 빈 줄(공백만 있는 줄)이 있으면
    # "HTML 블록 종료"로 오인해 나머지를 원문 텍스트로 노출시키는데(2026-08-18
    # 실제 발생 — 클러스터 노드가 1개로 줄어 배지가 빈 문자열이 되며 재현됨),
    # 애초에 줄바꿈 자체를 만들지 않으면 이 버그 클래스가 노드 수와 무관하게
    # 구조적으로 재발할 수 없다.
    div_style = (
        "display:flex; justify-content:flex-end; align-items:center; "
        "gap:6px; height:100%; padding-top:2px; cursor:help; flex-wrap:wrap;"
    )
    badges = [
        cluster_badge,
        f'<span style="{badge_base}"><span style="{dot} background:{jobs_color};"></span>{t["jobs"]}: <b>{jobs}</b></span>',
        f'<span style="{badge_base}"><span style="{dot} background:{cpu_color};"></span>{t["cpu"]}: <b>{_fmt_pct(cpu)}</b></span>',
        f'<span style="{badge_base}"><span style="{dot} background:{mem_color};"></span>{t["mem"]}: <b>{_fmt_pct(mem)}</b></span>',
        f'<span style="{badge_base}"><span style="{dot} background:{temp_color};"></span>{t["temp"]}: <b>{temp_text}</b></span>',
        f'<span style="{badge_base}"><span style="{dot} background:{gpu_color};"></span>{t["gpu"]}: <b>{_fmt_pct(gpu)}</b></span>',
        f'<span style="font-size:13px;">{status_icon}</span>',
    ]
    markup = (
        f'<div title="{tooltip_attr}" style="{div_style}">'
        + "".join(badges)
        + "</div>"
    )
    st.markdown(markup, unsafe_allow_html=True)

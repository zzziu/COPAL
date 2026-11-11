#!/usr/bin/env python
"""도움말에 싣는 샘플 결과를 만든다.

실행해서 받은 원본에서 화면이 읽는 칸만 남겨 web/static/samples/ 에 저장한다.
세션 식별자·시각 같은 실행 흔적과 화면에 쓰지 않는 칸은 넣지 않는다.

    ./env/bin/python scripts/capture_sample.py apps    RAW.json apps_brca1   --code v1.0.0
    ./env/bin/python scripts/capture_sample.py insight RAW.json insight_deg  --code v1.0.0
    ./env/bin/python scripts/capture_sample.py builder RAW.json builder_volcano --code v1.0.0

RAW.json:
  apps     `curl -s localhost:8000/session/<id>` 응답
  insight  `curl -s localhost:8000/insight/<id>` 응답
  builder  Builder 화면의 st.session_state.builder_timeline 을 담은
           {"timeline": [...], "data_paste": "..."} — 바이트는 {"__b64__": "..."} 로 적는다
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "web" / "static" / "samples"
SCHEMA = 1

# 결과 화면(web/components/result_panel.py)이 세션에서 읽는 칸
_TOP = ("user_query", "current_story", "status", "total_steps")
_PLAN = ("story_id", "story_name_en", "workflow")
_AGENT = ("agent_name", "status", "result", "reasoning", "execution_time", "metadata")
# 어디에 있든 뺀다. llm_reason 은 템플릿을 고른 이유로, 화면 언어와 무관하게
# 한국어로 만들어져 영문 샘플에 섞인다.
# "abstract": PubMed 초록은 출판사·저자의 저작물이다. 실행 중에 받아 보여 주는 것과 달리
# 저장소에 넣어 다시 배포할 수 없으므로 서지 정보(제목·저자·학술지·PMID)만 남긴다.
_DROP = frozenset({"session_id", "timestamp", "created_at", "updated_at", "llm_reason", "abstract"})


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in _DROP}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def _meta(code: str, query: str, lang: str, elapsed: float | None) -> dict:
    return {"captured": datetime.date.today().isoformat(), "code": code,
            "query": query, "lang": lang, "duration_s": elapsed}


def build_insight(session: dict, code: str, elapsed: float | None) -> dict:
    """Insight 세션 응답 → 초안 화면(render_insight_paper)이 읽는 칸."""
    if session.get("status") not in ("completed", "partial"):
        raise ValueError(f"끝나지 않은 세션이다: status={session.get('status')!r}")
    r = session.get("result") or {}
    results = r.get("results") or {}
    disc = r.get("discussion") or {}
    schema = r.get("context_schema") or {}
    paper = {
        "status": r.get("status"),
        "introduction": {"introduction_text": (r.get("introduction") or {}).get("introduction_text")},
        "results": {k: results.get(k) for k in ("results_text", "chart_png_b64")},
        "methods": {"methods_text": (r.get("methods") or {}).get("methods_text")},
        "discussion": {k: disc.get(k) for k in ("discussion_text", "limitations")},
        "references": [{k: ref.get(k) for k in ("number", "title", "pmid")}
                       for ref in (r.get("references") or []) if isinstance(ref, dict)],
    }
    if not any((paper["introduction"]["introduction_text"], paper["results"]["results_text"])):
        raise ValueError("초안 본문이 비어 있다")
    return {
        "schema": SCHEMA, "kind": "insight",
        "meta": _meta(code, schema.get("research_goal", ""), session.get("plan_lang") or "", elapsed),
        "status": session.get("status"),
        "result": paper,
    }


_EVENT = {
    "user": ("text",), "assistant": ("text",),
    "code": ("code", "language", "description"),
}
_PREVIEW = ("status", "execution_time", "stdout", "stderr", "isolation_gaps")


_WIDGET_JSON = re.compile(r'<script type="application/json" data-for="[^"]+">(.*?)</script>', re.S)


def _figure_from_widget(html: str) -> dict:
    """plotly htmlwidget 에서 그림 데이터(data·layout)만 꺼낸다.

    위젯 HTML 은 plotly.js 전체(수 MB)와 스크립트를 담고 있어 그대로 싣지 않는다.
    도움말은 이 데이터를 st.plotly_chart 로 다시 그린다. R 쪽이 붙이는 전용 칸
    (trace 의 frame 등)은 plotly 가 모르는 칸이라 걸러 낸다.
    """
    import plotly.graph_objects as go

    m = _WIDGET_JSON.search(html)
    if not m:
        raise ValueError("plotly 위젯이 아닌 HTML 출력은 싣지 않는다")
    x = json.loads(m.group(1)).get("x") or {}
    if not x.get("data"):
        raise ValueError("위젯에 그림 데이터가 없다")
    fig = go.Figure({"data": x["data"], "layout": x.get("layout") or {}}, skip_invalid=True)
    out = json.loads(fig.to_json())
    # go.Figure 가 끼워 넣는 plotly 기본 템플릿은 원래 그림에 없던 것이다 — 뺀다.
    out.get("layout", {}).pop("template", None)
    return out


def _preview(res: dict) -> dict:
    out = {k: res.get(k) for k in _PREVIEW}
    outputs = res.get("outputs") or {}
    out["outputs"] = {
        "plotly": [_figure_from_widget(h) for h in (outputs.get("html") or [])[:3]],
        "png": list(outputs.get("png") or [])[:3],
    }
    return out


def build_builder(raw: dict, code: str, elapsed: float | None, lang: str) -> dict:
    """Builder 타임라인 → 말풍선·코드·실행 결과만."""
    timeline = []
    for ev in raw.get("timeline") or []:
        kind = ev.get("type")
        if kind in _EVENT:
            timeline.append({"type": kind, **{k: ev.get(k) for k in _EVENT[kind]}})
        elif kind == "preview":
            timeline.append({"type": "preview", "result": _preview(ev.get("result") or {})})
    if not any(e["type"] == "code" for e in timeline):
        raise ValueError("코드 이벤트가 없다")
    first = next((e["text"] for e in timeline if e["type"] == "user"), "")
    return {
        "schema": SCHEMA, "kind": "builder",
        "meta": _meta(code, first, lang, elapsed),
        "data_paste": raw.get("data_paste", ""),
        "timeline": timeline,
    }


def build(session: dict, code: str, elapsed: float | None) -> dict:
    if session.get("status") not in ("completed", "partial"):
        raise ValueError(f"끝나지 않은 세션이다: status={session.get('status')!r}")
    agents = session.get("agent_results") or {}
    if not agents:
        raise ValueError("agent_results 가 비어 있다")
    plan = session.get("plan") or {}
    state = {k: session.get(k) for k in _TOP}
    state["plan"] = {k: plan.get(k) for k in _PLAN}
    return {
        "schema": SCHEMA, "kind": "apps",
        "meta": _meta(code, session.get("user_query", ""),
                      (session.get("metadata") or {}).get("lang", ""), elapsed),
        "session_state": state,
        "agent_results": {
            name: _strip({k: out.get(k) for k in _AGENT})
            for name, out in agents.items() if isinstance(out, dict)
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("kind", choices=("apps", "insight", "builder"))
    ap.add_argument("session_json", type=Path, help="실행해서 받은 원본 JSON")
    ap.add_argument("name", help="저장할 이름 (확장자 없이)")
    ap.add_argument("--code", required=True, help="결과를 만든 코드 버전 (태그나 커밋)")
    ap.add_argument("--elapsed", type=float, default=None, help="걸린 시간(초)")
    ap.add_argument("--lang", default="en", help="Builder 대화의 언어 (원본에 기록되지 않는다)")
    args = ap.parse_args()

    session = json.loads(args.session_json.read_text(encoding="utf-8"))
    elapsed = args.elapsed if args.elapsed is not None else session.get("_elapsed_s")
    if args.kind == "apps":
        sample = build(session, args.code, elapsed)
    elif args.kind == "insight":
        sample = build_insight(session, args.code, elapsed)
    else:
        sample = build_builder(session, args.code, elapsed, args.lang)
    SAMPLES.mkdir(parents=True, exist_ok=True)
    out = SAMPLES / f"{args.name}.json"
    out.write_text(json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out.relative_to(ROOT)}  {out.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())

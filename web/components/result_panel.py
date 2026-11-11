"""Result Panel Component - 결과 + 실시간 추론 과정 표시"""
import json
import re
from typing import Any

import streamlit as st

from web.config import AGENT_ICONS_UNICODE, UI_TEXTS


def _truncate(text: str, max_len: int) -> str:
    """텍스트가 max_len 초과 시 잘라서 … 추가"""
    if len(text) <= max_len:
        return text
    return text[:max_len] + "…"


def render_result_panel(
    session_state: dict | None = None,
    agent_results: dict | None = None,
    reasoning_log: list[dict] | None = None,
    is_running: bool = False,
    *,
    readonly: bool = False,
    key_prefix: str = "",
) -> None:
    """
    결과 패널 렌더링

    readonly=True 는 저장해 둔 결과를 도움말에서 다시 보여 줄 때 쓴다. PDF 를
    만들지 않고(볼 때마다 만들 이유가 없다), 위젯 key 에 key_prefix 를 붙여
    실행 화면의 위젯과 섞이지 않게 한다.

    - 실행 중: 실시간 추론 과정 표시
    - 완료 후: 최종 결과 탭 표시

    Args:
        session_state: 전체 세션 상태
        agent_results: 에이전트별 결과
        reasoning_log: 추론 과정 로그 [{agent, message, timestamp}, ...]
        is_running: 현재 실행 중 여부
    """
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    st.subheader(t["results"])

    # PDF 다운로드 버튼 (완료/부분완료 시 표시)
    if (not readonly and session_state
            and session_state.get("status") in ("completed", "partial") and agent_results):
        try:
            from web.components.pdf_report import generate_pdf_report
            pdf_data = generate_pdf_report(
                query=session_state.get("user_query", ""),
                session_state=session_state,
                agent_results=agent_results,
            )
            pdf_bytes = bytes(pdf_data) if not isinstance(pdf_data, bytes) else pdf_data
            story_id = session_state.get("current_story", "report")
            st.download_button(
                t["pdf_download"],
                data=pdf_bytes,
                file_name=f"coscientist_{story_id}.pdf",
                mime="application/pdf",
            )
        except Exception as e:
            st.warning(f"{t['pdf_fail']}: {e}")

    if not session_state and not agent_results:
        _render_empty_state()
        return

    # 에이전트 결과 추출
    if not agent_results and session_state:
        agent_results = session_state.get("agent_results", {})

    # 실행 중이면 추론 과정 + 부분 결과 표시
    if is_running and reasoning_log:
        _render_reasoning_panel(reasoning_log, agent_results)
        return

    # 실행 중이지만 아직 reasoning 없으면 대기 메시지
    if is_running:
        _render_waiting_panel()
        return

    # 완료 → 최종 결과 탭
    if not agent_results:
        _render_empty_state()
        return

    _render_final_results(session_state, agent_results, key_prefix=key_prefix)


def _render_empty_state() -> None:
    """빈 상태 패널 (분석 전)"""
    st.html("""
    <div style="
        padding: 48px 20px;
        text-align: center;
        background: #f5f5f5;
        border-radius: 16px;
        border: 1px dashed #ddd;
    ">
        <div style="font-size: 36px; margin-bottom: 12px; opacity: 0.35;">&#x1F4CB;</div>
        <div style="font-size: 14px; font-weight: 600; color: #555; margin-bottom: 4px;">
            No results yet
        </div>
        <div style="font-size: 12px; color: #999;">
            Submit a research query to start analysis&#x2026;
        </div>
    </div>
    """)


def _render_waiting_panel() -> None:
    """분석 대기 중 패널"""
    st.html("""
    <style>
    @media (prefers-reduced-motion: reduce) {
        .wait-pulse { animation: none !important; }
    }
    @keyframes wait-pulse {
        0%, 100% { opacity: 1; }
        50% { opacity: 0.5; }
    }
    .wait-pulse { animation: wait-pulse 2s ease-in-out infinite; }
    </style>
    <div style="
        padding: 48px 20px;
        text-align: center;
        background: linear-gradient(135deg, #f5f5f5 0%, #f0f0f0 100%);
        border-radius: 16px;
        border: 1px solid #ddd;
    ">
        <div class="wait-pulse" style="font-size: 36px; margin-bottom: 14px;">&#x1F52C;</div>
        <div style="font-size: 15px; font-weight: 700; color: #333; margin-bottom: 6px;">
            Preparing analysis&#x2026;
        </div>
        <div style="font-size: 12px; color: #999;">
            Agent reasoning will appear here in real time
        </div>
    </div>
    """)


def _render_reasoning_panel(
    reasoning_log: list[dict],
    agent_results: dict | None = None,
) -> None:
    """실시간 추론 과정 패널 (실행 중 표시)"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]

    # CSS + HTML로 터미널 스타일 로그 렌더링
    log_entries_html = ""
    for entry in reasoning_log:
        agent = entry.get("agent", "")
        message = entry.get("message", "")
        icon = AGENT_ICONS_UNICODE.get(agent, "🤖")

        # 에이전트 이름 색상 (카테고리별 — grayscale only)
        if agent in ("Intent_Analyzer", "Story_Matcher", "Orchestrator"):
            name_color = "#888"  # gray for system
        else:
            name_color = "#aaa"  # lighter gray for core

        log_entries_html += f"""
        <div class="log-entry">
            <span class="log-icon">{icon}</span>
            <span class="log-agent" style="color:{name_color};">{agent}</span>
            <span class="log-msg">{message}</span>
        </div>
        """

    # 마지막에 깜빡이는 커서 추가
    log_entries_html += f"""
    <div class="log-entry log-cursor">
        <span class="log-icon">▶</span>
        <span class="log-msg" style="color:#aaa;">{t["rp_analyzing_progress"]}</span>
        <span class="blink">█</span>
    </div>
    """

    html = f"""
    <style>
        @media (prefers-reduced-motion: reduce) {{
          .reasoning-panel *, .reasoning-panel *::before, .reasoning-panel *::after {{
            animation-duration: 0.01ms !important;
            animation-iteration-count: 1 !important;
          }}
        }}
        .reasoning-panel {{
            background: #1a1a1a;
            border-radius: 14px;
            padding: 18px;
            font-family: 'JetBrains Mono', 'Fira Code', 'Consolas', monospace;
            font-size: 12.5px;
            line-height: 1.8;
            max-height: 420px;
            overflow-y: auto;
            border: 1px solid #333;
            box-shadow: 0 4px 16px rgba(0,0,0,0.3);
        }}
        .reasoning-header {{
            display: flex;
            align-items: center;
            gap: 8px;
            padding-bottom: 10px;
            margin-bottom: 10px;
            border-bottom: 1px solid #333;
        }}
        .reasoning-header .title {{
            color: #ccc;
            font-size: 13px;
            font-weight: 600;
        }}
        .reasoning-header .badge {{
            background: #555;
            color: white;
            padding: 2px 8px;
            border-radius: 10px;
            font-size: 10px;
            font-weight: 600;
            animation: pulse-badge 1.5s ease-in-out infinite;
        }}
        @keyframes pulse-badge {{
            0%, 100% {{ opacity: 1; }}
            50% {{ opacity: 0.6; }}
        }}
        .log-entry {{
            display: flex;
            align-items: flex-start;
            gap: 8px;
            padding: 4px 0;
        }}
        .log-icon {{
            flex-shrink: 0;
            width: 20px;
            text-align: center;
        }}
        .log-agent {{
            flex-shrink: 0;
            font-weight: 600;
            min-width: 140px;
        }}
        .log-msg {{
            color: #999;
        }}
        .log-cursor {{
            margin-top: 4px;
        }}
        .blink {{
            color: #888;
            animation: blink-cursor 1s step-end infinite;
        }}
        @keyframes blink-cursor {{
            0%, 100% {{ opacity: 1; }}
            50% {{ opacity: 0; }}
        }}
    </style>
    <div class="reasoning-panel">
        <div class="reasoning-header">
            <span style="font-size:16px;">🧠</span>
            <span class="title">Agent Reasoning</span>
            <span class="badge">LIVE</span>
        </div>
        {log_entries_html}
    </div>
    <script>
        // 자동 스크롤 to bottom
        const panel = document.querySelector('.reasoning-panel');
        if (panel) panel.scrollTop = panel.scrollHeight;
    </script>
    """

    st.html(html)

    # 부분 완료된 에이전트 결과가 있으면 접힌 상태로 표시
    if agent_results:
        completed = {k: v for k, v in agent_results.items()
                     if v and isinstance(v, dict) and v.get("status") == "success"}
        if completed:
            with st.expander(f"{t['completed_agents']} ({len(completed)})", expanded=False):
                for agent_name, result in completed.items():
                    icon = AGENT_ICONS_UNICODE.get(agent_name, "🤖")
                    st.markdown(f"**{icon} {agent_name}**")
                    reasoning = result.get("reasoning", "")
                    if reasoning:
                        st.caption(reasoning)
                    st.divider()


def _render_final_results(
    session_state: dict | None,
    agent_results: dict,
    key_prefix: str = "",
) -> None:
    """최종 결과 탭 렌더링 (완료 후)"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    # 탭 생성
    tabs = st.tabs([t["tab_report"], t["tab_agents"], t["tab_literature"], t["tab_sequence"], t["tab_raw"]])

    # === 종합 리포트 탭 ===
    with tabs[0]:
        _render_report_tab(session_state, agent_results)

    # === 에이전트별 결과 탭 ===
    with tabs[1]:
        _render_summary_tab(session_state, agent_results)

    # === 문헌 탭 ===
    with tabs[2]:
        _render_literature_tab(agent_results)

    # === 서열 탭 ===
    with tabs[3]:
        _render_sequence_tab(agent_results, key_prefix=key_prefix)

    # === Raw JSON 탭 ===
    with tabs[4]:
        _render_json_tab(session_state, agent_results)


def _render_report_tab(
    session_state: dict | None,
    agent_results: dict,
) -> None:
    """종합 리포트 탭 — 전체 분석 결과를 하나의 보고서로 종합"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    # 시스템 에이전트 제외, 코어/도메인 에이전트만 추출
    _SYS_AGENTS = {"Intent_Analyzer", "Story_Matcher", "Orchestrator"}
    core_results = {
        k: v for k, v in agent_results.items()
        if k not in _SYS_AGENTS and v and isinstance(v, dict)
    }

    # --- 헤더: 질의 + 분석 개요 ---
    query = ""
    if session_state:
        query = session_state.get("user_query", "")
        status = session_state.get("status", "unknown")
        story = session_state.get("current_story", "")

    if query:
        st.markdown(
            f'<div style="'
            f'background:linear-gradient(135deg,#f5f5f5,#f0f0f0);'
            f'border:1px solid #ddd;'
            f'border-left:3px solid #999;'
            f'border-radius:12px;'
            f'padding:16px 20px;'
            f'margin-bottom:16px;'
            f'">'
            f'<div style="font-size:11px;font-weight:700;color:#888;margin-bottom:6px;'
            f'text-transform:uppercase;letter-spacing:1px;">Research Query</div>'
            f'<div style="font-size:14px;color:#1a1a1a;line-height:1.6;">{query}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
    if session_state:
        cols = st.columns(3)
        with cols[0]:
            st.metric(t["agents_count"], f"{len(core_results)}{t['count_suffix']}")
        with cols[1]:
            success_n = sum(
                1 for v in core_results.values() if v.get("status") == "success"
            )
            st.metric(t["rp_success"], f"{success_n}/{len(core_results)}")
        with cols[2]:
            if story:
                st.metric("Story", story)

    st.divider()

    if not core_results:
        st.info(t["rp_no_results"])
        return

    # --- 섹션 0: 종합 결론 (Orchestrator synthesis) ---
    orch_result = agent_results.get("Orchestrator", {})
    if isinstance(orch_result, dict):
        orch_data = orch_result.get("result", {})
        if isinstance(orch_data, dict):
            synthesis = orch_data.get("synthesis", "")
            if synthesis:
                st.markdown(f"### {t['rp_synthesis']}")
                st.markdown(synthesis)
                st.divider()

    # --- 섹션 1: 핵심 발견 요약 ---
    st.markdown(f"### {t['rp_key_summary']}")

    for agent_name, result in core_results.items():
        if result.get("status") != "success":
            continue
        icon = AGENT_ICONS_UNICODE.get(agent_name, "\U0001f916")
        reasoning = result.get("reasoning", "")
        inner = result.get("result", {})

        # 에이전트별 핵심 한줄 요약 추출
        summary_line = _extract_one_liner(agent_name, inner, reasoning)
        if summary_line:
            st.markdown(f"- {icon} **{agent_name.replace('_', ' ')}**: {summary_line}")

    st.divider()

    # --- 섹션 2: 상세 분석 결과 ---
    st.markdown(f"### {t['rp_detailed']}")

    # 문헌 분석
    _report_section_literature(core_results)
    # 서열/구조 분석
    _report_section_sequence(core_results)
    # 상호작용/지식 분석
    _report_section_knowledge(core_results)
    # 가설 & 추론
    _report_section_hypothesis_inference(core_results)
    # 프로토콜
    _report_section_protocol(core_results)
    # 도메인 에이전트 (백신·병원체 등)
    _report_section_domain(core_results)

    # --- 섹션 3: 결론 및 추천 ---
    rec_result = core_results.get("Recommendation_Agent", {})
    if rec_result and rec_result.get("status") == "success":
        rec_data = rec_result.get("result", {})
        st.divider()
        st.markdown(f"### {t['rp_conclusion_rec']}")

        summary = rec_data.get("summary", "")
        if summary:
            st.info(summary)

        recs = rec_data.get("recommendations", [])
        if recs:
            st.markdown(f"**{t['follow_up']}:**")
            for r in recs:
                pri = r.get("priority", "medium")
                pri_icon = {"high": "\u26ab", "medium": "\u26aa", "low": "\u25ab"}.get(pri, "\u26aa")
                st.markdown(
                    f"- {pri_icon} **{r.get('title', '')}** ({pri}) — {r.get('description', '')}"
                )

        exps = rec_data.get("next_experiments", [])
        if exps:
            st.markdown(f"**{t['recommended_exp']}:**")
            for e in exps:
                st.markdown(
                    f"- \U0001f9ea **{e.get('title', '')}** — "
                    f"{e.get('technique', '')} ({e.get('priority', '')})"
                )


def _extract_one_liner(agent_name: str, result: dict, reasoning: str) -> str:
    """에이전트별 핵심 한줄 요약 추출"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    if not isinstance(result, dict):
        return _truncate(reasoning, 120) if reasoning else ""

    if agent_name == "Literature_Agent":
        total = result.get("total_count", 0)
        q = result.get("search_query", "")
        return t["rp_one_lit"].format(q=q, total=total)

    if agent_name == "Sequence_Agent":
        count = result.get("total_found", 0)
        proteins = result.get("proteins", [])
        names = [p.get("protein_name", "") for p in proteins[:3]]
        return t["rp_one_seq"].format(count=count, names=', '.join(names), more='...' if count > 3 else '')

    if agent_name == "Structure_Agent":
        return _truncate(reasoning, 120) if reasoning else t["rp_one_struct"]

    if agent_name == "Knowledge_Agent":
        interactions = result.get("interactions", [])
        enrichment = result.get("enrichment", {})
        parts = []
        if interactions:
            parts.append(t["rp_one_interactions"].format(n=len(interactions)))
        go_terms = enrichment.get("go_terms", []) if isinstance(enrichment, dict) else []
        if go_terms:
            parts.append(t["rp_one_go"].format(n=len(go_terms)))
        return ", ".join(parts) if parts else (_truncate(reasoning, 120) if reasoning else "")

    if agent_name == "Hypothesis_Agent":
        primary = result.get("primary_hypothesis", {})
        stmt = primary.get("statement", "") if isinstance(primary, dict) else ""
        return _truncate(stmt, 150) if stmt else (_truncate(reasoning, 120) if reasoning else "")

    if agent_name == "Inference_Agent":
        findings = result.get("key_findings", [])
        conclusions = result.get("conclusions", [])
        return t["rp_one_inference"].format(findings=len(findings), conclusions=len(conclusions))

    if agent_name == "Protocol_Agent":
        title = result.get("title", "")
        steps = result.get("steps", [])
        return t["rp_one_protocol"].format(title=title, steps=len(steps))

    if agent_name == "Recommendation_Agent":
        recs = result.get("recommendations", [])
        exps = result.get("next_experiments", [])
        return t["rec_summary"].format(recs=len(recs), exps=len(exps))

    # 도메인 에이전트의 reasoning 은 "…분석 완료: 플랫폼 선택, 항원 설계 … 포함"
    # 같은 고정 문장이라 내용을 말해 주지 않는다. 첫 본문 문단을 보여 준다.
    if agent_name not in _REPORT_CORE_AGENTS:
        first = next((v for v in result.values() if isinstance(v, str) and len(v) >= 20), "")
        if first:
            return _truncate(first, 150)

    return _truncate(reasoning, 120) if reasoning else ""


# 리포트에 전용 섹션이 있는 에이전트. 나머지(도메인 에이전트)는 _report_section_domain.
_REPORT_CORE_AGENTS = frozenset({
    "Literature_Agent", "Sequence_Agent", "Structure_Agent", "Knowledge_Agent",
    "Hypothesis_Agent", "Inference_Agent", "Protocol_Agent", "Recommendation_Agent",
    "Coding_Agent",
})


def _render_protein_facts(facts: list) -> None:
    """UniProt 조회 + Biopython 계산 값. LLM 이 쓴 본문과 구분해 표로 보인다."""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    keys = ("accession", "gene_names", "organism", "length_aa", "cds_length_bp",
            "molecular_weight_kda", "isoelectric_point", "extinction_coeff_reduced",
            "abs_0_1_percent")
    rows = []
    for f in facts:
        if not isinstance(f, dict):
            continue
        row = {}
        for col, key in zip(t["rp_pf_cols"], keys):
            val = f.get(key, "")
            row[col] = ", ".join(val) if isinstance(val, list) else val
        rows.append(row)
    if not rows:
        return
    st.markdown(t["rp_pf_title"])
    st.dataframe(rows, hide_index=True, width="stretch")
    first = next((f for f in facts if isinstance(f, dict)), {})
    st.caption(f"{first.get('source', '')} · {first.get('basis', '')}")


def _render_db_fact_table(table: dict) -> None:
    """공개 DB 조회·계산 값(NCBI, ChEMBL, UniProt, ExPASy, iGEM) 표."""
    st.markdown(f"**{table.get('title', '')}**")
    # '_' 로 시작하는 키는 기계용(상태·원래 값)이라 화면에 보이지 않는다
    rows = [{k: v for k, v in r.items() if not str(k).startswith("_")}
            for r in (table.get("rows") or []) if isinstance(r, dict)]
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    caption = " · ".join(x for x in (table.get("source", ""), table.get("note", "")) if x)
    if caption:
        st.caption(caption)


def _report_section_domain(core_results: dict) -> None:
    """리포트: 도메인 에이전트(백신·병원체·면역 …)의 본문 필드.

    예전엔 전용 섹션이 없어 항원 설계·면역원성 예측 같은 본문이 종합 리포트에
    한 줄도 나오지 않았다(에이전트별 결과 탭에만 있었다).
    """
    # 같은 단백질 표가 Cloning·Expression·Purification·Target 마다 반복되지
    # 않도록, 이미 보여준 accession 은 다시 그리지 않는다.
    shown_accessions: set[str] = set()
    for agent_name, res in core_results.items():
        if agent_name in _REPORT_CORE_AGENTS or res.get("status") != "success":
            continue
        data = res.get("result")
        if not isinstance(data, dict):
            continue
        fields = [(k, v) for k, v in data.items()
                  if (isinstance(v, str) and len(v) >= 20)
                  or (isinstance(v, list) and v and all(isinstance(i, str) for i in v))]
        facts = [f for f in (data.get("protein_facts") or [])
                 if isinstance(f, dict) and f.get("accession") not in shown_accessions]
        shown_accessions.update(f.get("accession") for f in facts)
        db_tables = [t for t in (data.get("db_facts") or []) if isinstance(t, dict)]
        if not fields and not facts and not db_tables:
            continue
        icon = AGENT_ICONS_UNICODE.get(agent_name, "\U0001f916")
        with st.expander(f"{icon} {agent_name.replace('_', ' ')}", expanded=True):
            if facts:
                _render_protein_facts(facts)
            for table in db_tables:
                _render_db_fact_table(table)
            for key, value in fields:
                st.markdown(f"**{key.replace('_', ' ').capitalize()}**")
                if isinstance(value, str):
                    st.markdown(value)
                else:
                    st.markdown("\n".join(f"- {item}" for item in value))


def _report_section_literature(core_results: dict) -> None:
    """리포트: 문헌 분석 섹션"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    lit = core_results.get("Literature_Agent", {})
    if not lit or lit.get("status") != "success":
        return
    data = lit.get("result", {})
    articles = data.get("articles", [])
    if not articles:
        return

    with st.expander(f"📚 {t['lit_analysis']} ({len(articles)})", expanded=True):
        for i, a in enumerate(articles[:5], 1):
            title = a.get("title", "Untitled")
            journal = a.get("journal", "")
            year = a.get("year", "")
            pmid = a.get("pmid", "")
            line = f"**{i}. {title}**"
            if journal:
                line += f"  \n_{journal}_ ({year})"
            if pmid:
                line += f" — [PubMed:{pmid}](https://pubmed.ncbi.nlm.nih.gov/{pmid}/)"
            st.markdown(line)
        if len(articles) > 5:
            st.caption(t["more_articles"].format(n=len(articles) - 5))


def _report_section_sequence(core_results: dict) -> None:
    """리포트: 서열/구조 분석 섹션"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    seq = core_results.get("Sequence_Agent", {})
    struct = core_results.get("Structure_Agent", {})
    if not seq and not struct:
        return

    items = []
    if seq and seq.get("status") == "success":
        proteins = seq.get("result", {}).get("proteins", [])
        for p in proteins[:3]:
            items.append(
                f"**{p.get('protein_name', '?')}** ({p.get('accession', '')}) — "
                f"{p.get('organism', '')} / {p.get('length', '?')} aa"
            )
    if struct and struct.get("status") == "success":
        items.append(t["rp_struct_pred"].format(text=_truncate(struct.get('reasoning', ''), 100)))

    if items:
        with st.expander(f"🧬 {t['seq_structure']} ({len(items)})", expanded=True):
            for item in items:
                st.markdown(f"- {item}")


def _report_section_knowledge(core_results: dict) -> None:
    """리포트: 상호작용/지식 분석 섹션"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    know = core_results.get("Knowledge_Agent", {})
    if not know or know.get("status") != "success":
        return
    data = know.get("result", {})
    interactions = data.get("interactions", [])
    enrichment = data.get("enrichment", {})

    items = []
    if interactions:
        for inter in interactions[:5]:
            if isinstance(inter, dict):
                items.append(
                    f"{inter.get('protein_a', '?')} ↔ {inter.get('protein_b', '?')} "
                    f"(score: {inter.get('score', '?')})"
                )
    go_terms = enrichment.get("go_terms", []) if isinstance(enrichment, dict) else []

    if items or go_terms:
        label = t["rp_knowledge_label"].format(n=len(interactions))
        with st.expander(label, expanded=True):
            if items:
                st.markdown(t["rp_main_interactions"])
                for item in items:
                    st.markdown(f"- {item}")
            if go_terms:
                st.markdown(t["rp_go_enrich_n"].format(n=len(go_terms)))
                for g in go_terms[:5]:
                    if isinstance(g, dict):
                        st.markdown(
                            f"- {g.get('term', '')} (p={g.get('p_value', '?')})"
                        )


# "PMID 12345678", "PubMed ID: 1234567", "PMID: 1234567, 2345678"
# 뒤가 숫자나 말줄임(…)이면 잘린 번호라 링크하지 않는다 — 다른 논문으로 간다.
_PMID_LINK = re.compile(
    r"\b(PMIDs?|PubMed(?:\s*ID)?)(\s*[:：]?\s*)(\d{6,9}(?:\s*,\s*\d{6,9})*)(?![\d…])",
    re.I)


def _link_pmids(text: Any) -> str:
    """본문 속 PMID 를 PubMed 링크로 바꾼다.

    인용은 에이전트가 앞 단계 문헌 목록과 대조해 걸러 둔 상태다. 화면은
    확인 표 대신 번호를 눌러 논문을 바로 열 수 있게만 한다 (2026-11-03 결정).
    """
    s = str(text) if text is not None else ""

    def one(m: "re.Match") -> str:
        nums = re.sub(r"(\d{6,9})",
                      r"[\1](https://pubmed.ncbi.nlm.nih.gov/\1/)", m.group(3))
        return f"{m.group(1)}{m.group(2)}{nums}"

    return _PMID_LINK.sub(one, s)


def _render_citation_block(data: dict) -> None:
    """인용 범위 문구.

    인용 확인 표는 화면에 내지 않는다 (2026-11-03 사용자 결정). 본문의 PMID 가
    PubMed 링크라 눌러서 확인할 수 있고, 걸러낸 인용을 사용자에게 보일 이유가
    없다. 확인 기록은 에이전트 metadata["citation_check"] 에 남는다.
    """
    if not isinstance(data, dict):
        return
    note = data.get("scope_note") or ""
    if note:
        st.caption(note)


def _report_section_hypothesis_inference(core_results: dict) -> None:
    """리포트: 가설 & 추론 섹션"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    hyp = core_results.get("Hypothesis_Agent", {})
    inf = core_results.get("Inference_Agent", {})
    if not hyp and not inf:
        return

    with st.expander(t["rp_hyp_expander"], expanded=True):
        if hyp and hyp.get("status") == "success":
            hdata = hyp.get("result", {})
            primary = hdata.get("primary_hypothesis", {})
            if isinstance(primary, dict) and primary.get("statement"):
                st.markdown(f"{t['rp_primary_hyp']} {_link_pmids(primary['statement'])}")
            hypotheses = hdata.get("hypotheses", [])
            if len(hypotheses) > 1:
                st.markdown(t["rp_alt_hyp"].format(n=len(hypotheses) - 1))
                for h in hypotheses[1:3]:
                    if isinstance(h, dict):
                        st.caption(f"- {_link_pmids(h.get('statement', ''))}")

        if inf and inf.get("status") == "success":
            idata = inf.get("result", {})
            findings = idata.get("key_findings", [])
            if findings:
                st.markdown(t["rp_key_findings_n"].format(n=len(findings)))
                for f in findings[:5]:
                    if isinstance(f, dict):
                        st.markdown(f"- {_link_pmids(f.get('finding', f.get('description', str(f))))}")
                    else:
                        st.markdown(f"- {_link_pmids(f)}")

            conclusions = idata.get("conclusions", [])
            if conclusions:
                st.markdown(t["rp_conclusions_n"].format(n=len(conclusions)))
                for c in conclusions[:3]:
                    st.markdown(f"- {_link_pmids(c)}")

        if hyp and hyp.get("status") == "success":
            _render_citation_block(hyp.get("result", {}))
        if inf and inf.get("status") == "success":
            _render_citation_block(inf.get("result", {}))


def _report_section_protocol(core_results: dict) -> None:
    """리포트: 실험 프로토콜 섹션"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    proto = core_results.get("Protocol_Agent", {})
    if not proto or proto.get("status") != "success":
        return
    data = proto.get("result", {})
    title = data.get("title", "")
    steps = data.get("steps", [])
    if not steps:
        return

    with st.expander(t["rp_protocol_expander"].format(title=title, n=len(steps)), expanded=False):
        for i, step in enumerate(steps, 1):
            if isinstance(step, dict):
                st.markdown(
                    f"**{i}.** {step.get('title', step.get('description', _truncate(str(step), 100)))}"
                )
            else:
                st.markdown(f"**{i}.** {_truncate(str(step), 100)}")
        refs = data.get("references") or []
        if isinstance(refs, str):
            refs = [refs]
        refs = [r for r in refs if isinstance(r, str) and r.strip()]
        if refs:
            st.markdown(t["rp_references"])
            for r in refs:
                st.markdown(f"- {_link_pmids(r)}")
        _render_citation_block(data)


def _render_circuit_diagram(agent_name: str, circuit_b64: str, metadata: dict) -> None:
    """양자 회로도 이미지(base64 PNG)를 Streamlit에 표시."""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    import base64
    backend = metadata.get("quantum_backend", "")
    wires = metadata.get("quantum_wires", 4)
    label_map = {
        "DrugTarget_Score_Agent": "ZZFeatureMap",
        "MolScreen_Agent": "QAOA",
        # ADMET_Calc 의 QAE 는 2026-11-03 에 제거됐다 (분자와 무관한 시드를 쓰던 시연).
    }
    circuit_type = label_map.get(agent_name, "Quantum Circuit")
    with st.expander(t["rp_circuit_title"].format(circuit_type=circuit_type, wires=wires, backend=backend), expanded=True):
        try:
            img_bytes = base64.b64decode(circuit_b64)
            st.image(img_bytes, use_container_width=True)
        except Exception:
            st.caption(t["rp_circuit_fail"])


def _render_summary_tab(
    session_state: dict | None,
    agent_results: dict,
) -> None:
    """에이전트별 개별 결과 탭 렌더링"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    # 전체 상태
    if session_state:
        status = session_state.get("status", "unknown")
        query = session_state.get("user_query", "")

        col1, col2 = st.columns([3, 1])
        with col1:
            st.write(f"{t['rp_query_label']} {query}")
        with col2:
            st.write(f"{t['rp_status_label']} {status}")

    st.divider()

    # 에이전트별 요약
    for agent_name, result in agent_results.items():
        if not result:
            continue

        icon = AGENT_ICONS_UNICODE.get(agent_name, "🤖")
        with st.expander(f"{icon} {agent_name}", expanded=True):
            if isinstance(result, dict):
                # reasoning 표시
                reasoning = result.get("reasoning", "")
                if reasoning:
                    st.write(reasoning)

                # 주요 결과 표시
                inner_result = result.get("result", {})
                if isinstance(inner_result, dict):
                    _render_result_summary(agent_name, inner_result)
                elif inner_result:
                    st.write(str(inner_result))

                # 양자 회로도 표시 (quantum_enabled=True 시에만 metadata에 존재)
                metadata = result.get("metadata", {})
                if isinstance(metadata, dict):
                    circuit_b64 = metadata.get("circuit_diagram_b64")
                    if circuit_b64:
                        _render_circuit_diagram(agent_name, circuit_b64, metadata)
            else:
                st.write(str(result))


def _render_literature_tab(agent_results: dict) -> None:
    """문헌 탭 렌더링"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    lit_result = agent_results.get("Literature_Agent", {})

    if not lit_result:
        st.info(t["no_lit_results"])
        return

    result_data = lit_result.get("result", {})
    if not result_data:
        st.info(t["rp_no_lit_data"])
        return

    # 검색 정보
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric(t["rp_total_results"], result_data.get("total_count", 0))
    with col2:
        st.metric(t["rp_returned_articles"], len(result_data.get("articles", [])))
    with col3:
        search_query = result_data.get("search_query", "")
        st.caption(t["rp_search_query"].format(q=search_query))

    st.divider()

    # 논문 목록
    articles = result_data.get("articles", [])
    if articles:
        for idx, article in enumerate(articles, 1):
            with st.container():
                st.markdown(f"**{idx}. {article.get('title', 'Untitled')}**")

                # 저자 및 저널
                authors = article.get("authors", "")
                journal = article.get("journal", "")
                year = article.get("year", "")

                st.caption(f"{authors}")
                st.caption(f"_{journal}_ ({year})")

                # PMID 및 링크
                pmid = article.get("pmid", "")
                if pmid:
                    pubmed_url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
                    st.markdown(f"[PubMed: {pmid}]({pubmed_url})")

                st.divider()
    else:
        st.warning(t["rp_no_articles"])


def _render_sequence_tab(agent_results: dict, key_prefix: str = "") -> None:
    """서열 탭 렌더링"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    seq_result = agent_results.get("Sequence_Agent", {})

    if not seq_result:
        st.info(t["rp_no_seq_results"])
        return

    result_data = seq_result.get("result", {})
    if not result_data:
        st.info(t["rp_no_seq_data"])
        return

    # 검색 정보
    col1, col2 = st.columns(2)
    with col1:
        st.metric(t["rp_result_count"], result_data.get("total_found", 0))
    with col2:
        summary = result_data.get("analysis_summary", "")
        st.caption(t["rp_summary_cap"].format(summary=summary))

    st.divider()

    # 단백질 목록
    proteins = result_data.get("proteins", [])
    if proteins:
        for protein in proteins:
            with st.expander(
                f"🧬 {protein.get('protein_name', 'Unknown')} ({protein.get('accession', '')})",
                expanded=False,
            ):
                # 기본 정보
                st.write(f"**Gene:** {', '.join(protein.get('gene_names', [])) or 'N/A'}")
                st.write(f"**Organism:** {protein.get('organism', 'N/A')}")
                st.write(f"**Length:** {protein.get('length', 'N/A')} aa")

                # 서열
                sequence = protein.get("sequence", "")
                if sequence:
                    accession_id = protein.get("accession", "protein")
                    st.text_area(
                        f"Sequence ({len(sequence)} aa)",
                        value=sequence,
                        height=100,
                        key=f"{key_prefix}seq_{accession_id}",
                        label_visibility="visible",
                    )

                # UniProt 링크
                accession = protein.get("accession", "")
                if accession:
                    uniprot_url = f"https://www.uniprot.org/uniprotkb/{accession}"
                    st.markdown(f"[UniProt: {accession}]({uniprot_url})")
    else:
        st.warning(t["rp_no_proteins"])


def _render_json_tab(
    session_state: dict | None,
    agent_results: dict,
) -> None:
    """Raw JSON 탭 렌더링"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    st.write(t["rp_session_state"])
    if session_state:
        st.json(session_state)
    else:
        st.info(t["rp_no_session"])

    st.divider()

    st.write(f"**{t['agent_results_label']}**")
    if agent_results:
        st.json(agent_results)
    else:
        st.info(t["no_agent_results"])


def _render_result_summary(agent_name: str, result: dict) -> None:
    """에이전트별 상세 결과 표시"""
    t = UI_TEXTS[st.session_state.get("ui_lang", "ko")]
    if agent_name == "Intent_Analyzer":
        intent = result.get("intent", {})
        st.write(f"**Primary Intent:** {intent.get('primary', 'N/A')}")
        st.write(f"**Domain:** {intent.get('domain', 'N/A')}")
        entities = result.get("entities", [])
        if entities:
            st.write(f"**Entities:** {', '.join(entities)}")

    elif agent_name == "Story_Matcher":
        best_match = result.get("best_match", {})
        if best_match:
            st.write(f"**Story ID:** {best_match.get('story_id', 'N/A')}")
            st.write(f"**Confidence:** {best_match.get('confidence', 0):.0%}")
            workflow = best_match.get("workflow", [])
            if workflow:
                st.write(f"**Workflow:** {' → '.join(workflow)}")

    elif agent_name == "Literature_Agent":
        st.metric(t["rp_paper_count"], result.get("total_count", 0))
        articles = result.get("articles", [])
        if articles:
            st.markdown(t["rp_main_papers"])
            for i, a in enumerate(articles[:5], 1):
                title = a.get("title", "Untitled")
                journal = a.get("journal", "")
                year = a.get("year", "")
                pmid = a.get("pmid", "")
                line = f"{i}. **{title}**"
                if journal:
                    line += f" — _{journal}_ ({year})"
                if pmid:
                    line += f" [PubMed:{pmid}](https://pubmed.ncbi.nlm.nih.gov/{pmid}/)"
                st.markdown(line)
        summary = result.get("summary", "")
        if summary:
            st.markdown(f"{t['rp_summary_md']} {summary}")

    elif agent_name == "Sequence_Agent":
        st.metric(t["rp_protein_count"], result.get("total_found", 0))
        proteins = result.get("proteins", [])
        for p in proteins[:5]:
            st.markdown(
                f"- **{p.get('protein_name', '?')}** ({p.get('accession', '')}) — "
                f"{p.get('organism', '')} / {p.get('length', '?')} aa / "
                f"Gene: {', '.join(p.get('gene_names', [])) or 'N/A'}"
            )
            func = p.get("function", "")
            if func:
                st.caption(t["rp_function_cap"].format(func=_truncate(func, 300)))

    elif agent_name == "Structure_Agent":
        structures = result.get("structures", [])
        if structures:
            for s in structures[:5]:
                if isinstance(s, dict):
                    plddt = s.get("plddt_score", 0)
                    conf = t["rp_plddt_high"] if plddt and plddt > 70 else t["rp_plddt_mid"] if plddt and plddt > 50 else t["rp_plddt_low"]
                    st.markdown(
                        f"- **{s.get('uniprot_id', '?')}** ({s.get('gene_name', 'N/A')}) — "
                        f"pLDDT: {plddt:.1f} ({conf})"
                    )

    elif agent_name == "Knowledge_Agent":
        interactions = result.get("interactions", [])
        if interactions:
            st.markdown(t["rp_ppi_n"].format(n=len(interactions)))
            for inter in interactions[:8]:
                if isinstance(inter, dict):
                    st.markdown(
                        f"- {inter.get('protein_a', '?')} ↔ {inter.get('protein_b', '?')} "
                        f"(score: {inter.get('score', inter.get('combined_score', '?'))})"
                    )
        enrichment = result.get("enrichment", {})
        if isinstance(enrichment, dict):
            go_terms = enrichment.get("go_terms", [])
            if go_terms:
                st.markdown(t["rp_go_enrich_bold"].format(n=len(go_terms)))
                for g in go_terms[:5]:
                    if isinstance(g, dict):
                        st.caption(f"  - {g.get('term', '')} — {g.get('description', '')} (p={g.get('p_value', '?')})")
        elif isinstance(enrichment, list):
            st.markdown(t["rp_func_enrich"].format(n=len(enrichment)))
            for e in enrichment[:5]:
                if isinstance(e, dict):
                    st.caption(f"  - {e.get('category', '')}: {e.get('description', '')} (FDR={e.get('fdr', '?')})")

    elif agent_name == "Orchestrator":
        st.write(f"**Story:** {result.get('story_id', 'N/A')}")
        st.write(f"{t['rp_progress']} {result.get('completed_steps', 0)}/{result.get('total_steps', 0)}")

    elif agent_name == "Hypothesis_Agent":
        hypotheses = result.get("hypotheses", [])
        primary = result.get("primary_hypothesis", {})
        if primary and isinstance(primary, dict) and primary.get("statement"):
            st.markdown(f"{t['rp_primary_hyp']} {_link_pmids(primary['statement'])}")
        for i, h in enumerate(hypotheses, 1):
            if isinstance(h, dict):
                st.markdown(f"{t['rp_hyp_item'].format(id=h.get('id', i), type=h.get('type', 'N/A'))} {_link_pmids(h.get('statement', ''))}")
                evidence = h.get("evidence", [])
                if isinstance(evidence, str):
                    evidence = [evidence]
                if evidence:
                    st.markdown(t["rp_evidence_ind"])
                    for e in evidence:
                        if isinstance(e, str) and len(e) > 1:
                            st.caption(f"  - {_link_pmids(e)}")
                predictions = h.get("predictions", [])
                if isinstance(predictions, str):
                    predictions = [predictions]
                if predictions:
                    st.markdown(t["rp_predictions_ind"])
                    for p in predictions:
                        if isinstance(p, str) and len(p) > 1:
                            st.caption(f"  - {p}")
        te = result.get("testable_predictions", [])
        if isinstance(te, str):
            te = [te]
        if te:
            st.markdown(t["rp_testable"])
            for item in te:
                if isinstance(item, str) and len(item) > 1:
                    st.markdown(f"- {item}")

    elif agent_name == "Inference_Agent":
        summary = result.get("summary", "")
        if summary:
            st.markdown(f"{t['rp_overall_analysis']} {_link_pmids(summary)}")
        findings = result.get("key_findings", [])
        if findings:
            st.markdown(t["rp_key_findings_n"].format(n=len(findings)))
            for f in findings:
                if isinstance(f, dict):
                    st.markdown(f"- {_link_pmids(f.get('finding', f.get('description', str(f))))}")
                else:
                    st.markdown(f"- {_link_pmids(f)}")
        patterns = result.get("patterns", [])
        if patterns:
            st.markdown(t["rp_patterns_n"].format(n=len(patterns)))
            for p in patterns:
                if isinstance(p, dict):
                    strength = p.get("strength", "")
                    st.markdown(f"- [{strength}] {p.get('description', '')}")
        conclusions = result.get("conclusions", [])
        if conclusions:
            st.markdown(t["rp_conclusions_n"].format(n=len(conclusions)))
            for c in conclusions:
                if isinstance(c, dict):
                    ctype = c.get("type", "")
                    st.markdown(t["rp_concl_item"].format(ctype=ctype, statement=_link_pmids(c.get('statement', ''))))
                    evidence = c.get("evidence", [])
                    if isinstance(evidence, str):
                        evidence = [evidence]
                    for e in evidence:
                        if isinstance(e, str) and len(e) > 1:
                            st.caption(t["rp_evidence_cap"].format(e=_link_pmids(e)))
                else:
                    st.markdown(f"- {_link_pmids(c)}")
        limitations = result.get("limitations", [])
        if isinstance(limitations, str):
            limitations = [limitations]
        if limitations:
            st.markdown(t["rp_limitations"])
            for lim in limitations:
                if isinstance(lim, str) and len(lim) > 1:
                    st.caption(f"- {lim}")

    elif agent_name == "Protocol_Agent":
        st.markdown(f"### {result.get('title', t['rp_protocol_default'])}")
        objective = result.get("objective", "")
        if objective:
            st.markdown(f"{t['rp_objective']} {objective}")
        materials = result.get("materials", [])
        if isinstance(materials, str):
            materials = [materials]
        if materials:
            st.markdown(t["rp_materials_n"].format(n=len(materials)))
            for m in materials:
                if isinstance(m, str) and len(m) > 1:
                    st.markdown(f"- {m}")
        equipment = result.get("equipment", [])
        if isinstance(equipment, str):
            equipment = [equipment]
        if equipment:
            st.markdown(f"{t['rp_equipment']} {', '.join(str(e) for e in equipment)}")
        steps = result.get("steps", [])
        if steps:
            st.markdown(t["rp_steps_n"].format(n=len(steps)))
            for step in steps:
                if isinstance(step, dict):
                    num = step.get("step_number", "?")
                    title = step.get("title", "")
                    desc = step.get("description", "")
                    dur = step.get("duration", "")
                    st.markdown(f"**{num}. {title}** ({dur})")
                    st.write(desc)
                    notes = step.get("notes", [])
                    if isinstance(notes, str):
                        notes = [notes]
                    for n in notes:
                        if isinstance(n, str) and len(n) > 1:
                            st.caption(f"  Note: {n}")
                else:
                    st.markdown(f"- {step}")
        expected = result.get("expected_results", "")
        if expected:
            st.markdown(f"{t['rp_expected']} {expected}")
        safety = result.get("safety_notes", [])
        if isinstance(safety, str):
            safety = [safety]
        if safety:
            st.markdown(t["rp_safety"])
            for s in safety:
                if isinstance(s, str) and len(s) > 1:
                    st.caption(f"- {s}")
        dur_total = result.get("estimated_duration", "")
        if dur_total:
            st.markdown(f"{t['rp_total_time']} {dur_total}")
        refs = result.get("references", [])
        if isinstance(refs, str):
            refs = [refs]
        refs = [r for r in refs if isinstance(r, str) and r.strip()]
        if refs:
            st.markdown(t["rp_references"])
            for r in refs:
                st.markdown(f"- {_link_pmids(r)}")

    elif agent_name == "Recommendation_Agent":
        summary = result.get("summary", "")
        if summary:
            st.info(summary)
        recs = result.get("recommendations", [])
        if recs:
            st.markdown(t["rp_followup_n"].format(n=len(recs)))
            for r in recs:
                if isinstance(r, dict):
                    pri = r.get("priority", "medium")
                    feas = r.get("feasibility", "")
                    st.markdown(
                        f"**{r.get('id', '')}. {r.get('title', '')}** "
                        + t["rp_priority_feas"].format(pri=pri, feas=feas)
                    )
                    desc = r.get("description", "")
                    if desc:
                        st.write(desc)
                    rationale = r.get("rationale", "")
                    if rationale:
                        st.caption(t["rp_rationale_cap"].format(rationale=rationale))
                    resources = r.get("required_resources", [])
                    if isinstance(resources, str):
                        resources = [resources]
                    if resources:
                        st.caption(t["rp_required_res"].format(res=', '.join(str(x) for x in resources)))
        exps = result.get("next_experiments", [])
        if exps:
            st.markdown(t["rp_rec_exp_n"].format(n=len(exps)))
            for e in exps:
                if isinstance(e, dict):
                    st.markdown(
                        f"- **{e.get('title', '')}** — {e.get('technique', '')} ({e.get('priority', '')})"
                    )
                    obj = e.get("objective", "")
                    if obj:
                        st.caption(t["rp_objective_cap"].format(obj=obj))
        collabs = result.get("collaborations", [])
        if isinstance(collabs, str):
            collabs = [collabs]
        if collabs:
            st.markdown(f"**{t['collab_label']}:** {', '.join(str(c) for c in collabs)}")
        resources = result.get("resources", [])
        if resources:
            st.markdown(t["rp_rec_resources_n"].format(n=len(resources)))
            for res in resources:
                if isinstance(res, dict):
                    st.markdown(f"- **{res.get('name', '')}** — {res.get('description', '')}")

    elif agent_name == "DrugTarget_Score_Agent":
        score = result.get("druggability_score")
        if score is not None:
            st.metric("Druggability Score", f"{score:.3f}")
        confidence = result.get("confidence", "")
        if confidence:
            st.write(f"{t['rp_confidence_label']} {confidence}")
        q_correction = result.get("quantum_correction")
        if q_correction is not None:
            st.write(f"{t['rp_qk_corr']} {q_correction:.4f}")
        reasoning_summary = result.get("reasoning_summary", "")
        if reasoning_summary:
            st.markdown(f"{t['rp_analysis_summary']} {_truncate(reasoning_summary, 400)}")

    elif agent_name == "MolScreen_Agent":
        total = result.get("total_actives_fetched", 0)
        ro5_pass = result.get("ro5_pass_count", 0)
        diversity = result.get("diversity_score")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric(t["rp_collected"], total)
        with col2:
            st.metric(t["rp_ro5_pass"], ro5_pass)
        with col3:
            if diversity is not None:
                st.metric(t["rp_diversity"], f"{diversity:.3f}")
        ranked = result.get("ranked_compounds", [])
        if ranked:
            st.markdown(t["rp_top_candidates"].format(n=min(5, len(ranked))))
            for c in ranked[:5]:
                if isinstance(c, dict):
                    smiles = _truncate(c.get("smiles", "?"), 40)
                    sim = c.get("similarity", 0)
                    ro5 = "✅" if c.get("ro5_pass") else "❌"
                    st.caption(t["rp_sim_line"].format(smiles=smiles, sim=sim, ro5=ro5))
        q_sel = result.get("quantum_selection", [])
        if q_sel:
            st.markdown(t["rp_qaoa_n"].format(n=len(q_sel)))
            for s in q_sel:
                st.caption(f"- {_truncate(s, 50)}")

    elif agent_name == "ADMET_Calc_Agent":
        n_analyzed = result.get("compounds_analyzed", 0)
        n_ro5 = result.get("compounds_passed_ro5", 0)
        oral_ba = result.get("oral_bioavailability_pred", "")
        col1, col2 = st.columns(2)
        with col1:
            st.metric(t["rp_compounds_analyzed"], n_analyzed)
        with col2:
            st.metric(t["rp_ro5_pass"], n_ro5)
        if oral_ba:
            st.write(f"{t['rp_oral_ba']} {oral_ba}")
        violations = result.get("rule_violations_summary", {})
        if violations:
            st.markdown(t["rp_rule_viol"])
            for k, v in list(violations.items())[:6]:
                st.caption(t["rp_viol_count"].format(k=k, v=v))
        admet_table = result.get("admet_table", [])
        if admet_table:
            st.markdown(t["rp_admet_detail"].format(n=min(3, len(admet_table))))
            for row in admet_table[:3]:
                if isinstance(row, dict):
                    smiles = _truncate(row.get("smiles", "?"), 40)
                    mw = row.get("mw", "?")
                    logp = row.get("mol_log_p", "?")
                    tpsa = row.get("tpsa", "?")
                    ro5 = "✅" if row.get("ro5_pass") else "❌"
                    st.caption(f"- {smiles} | MW:{mw} logP:{logp} TPSA:{tpsa} Ro5:{ro5}")

    else:
        for key, value in result.items():
            if key not in ("status", "execution_time", "metadata"):
                if isinstance(value, (str, int, float)):
                    st.write(f"**{key}:** {value}")
                elif isinstance(value, list):
                    st.write(t["rp_generic_count"].format(key=key, n=len(value)))
                    for item in value[:5]:
                        st.caption(f"- {_truncate(str(item), 200)}")

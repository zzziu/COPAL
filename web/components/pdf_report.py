"""PDF Report Generator -- Full analysis report with Korean support"""
import os
import re
from datetime import datetime
from pathlib import Path

from fpdf import FPDF
from loguru import logger


def _find_font(filename: str) -> str:
    """Locate a NanumGothic TTF.

    Checks the system location first (`sudo apt install fonts-nanum`), then a
    per-user font dir — hosts without root can install the fonts there with:
        apt-get download fonts-nanum && dpkg-deb -x fonts-nanum_*.deb out
        cp out/usr/share/fonts/truetype/nanum/NanumGothic*.ttf ~/.local/share/fonts/
    Returns the system path when neither exists so the caller's existing
    "font missing" error path is unchanged.
    """
    candidates = [
        Path("/usr/share/fonts/truetype/nanum") / filename,
        Path(os.environ.get("COPAL_FONT_DIR", "")) / filename
        if os.environ.get("COPAL_FONT_DIR") else None,
        Path.home() / ".local/share/fonts" / filename,
    ]
    for c in candidates:
        if c and c.is_file():
            return str(c)
    return f"/usr/share/fonts/truetype/nanum/{filename}"


# NanumGothic TTF paths
_FONT_REGULAR = _find_font("NanumGothic.ttf")
_FONT_BOLD = _find_font("NanumGothicBold.ttf")


def _clean(text) -> str:
    """Clean text for PDF — keep Korean, strip markdown, fix unicode."""
    if text is None:
        return ""
    text = str(text)
    # Unicode replacements
    text = text.replace("\u2192", "->").replace("\u2190", "<-")
    text = text.replace("\u2022", "-").replace("\u2013", "-").replace("\u2014", "--")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u2191", "^").replace("\u2193", "v")
    # Strip markdown formatting
    text = re.sub(r'^#{1,6}\s+', '', text, flags=re.MULTILINE)  # ## headers
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)  # **bold**
    text = re.sub(r'\*(.+?)\*', r'\1', text)  # *italic*
    text = re.sub(r'^\*\s+', '- ', text, flags=re.MULTILINE)  # * bullet → - bullet
    text = re.sub(r'```[\s\S]*?```', '', text)  # code blocks
    text = re.sub(r'`(.+?)`', r'\1', text)  # `inline code`
    # Whitespace cleanup
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _safe_write(pdf: FPDF, text: str, h: float = 5) -> None:
    """Safe multi_cell — skips empty, catches errors.

    IMPORTANT: fpdf2 2.x defaults multi_cell new_x=RIGHT, leaving the cursor
    at the end of the last line. A subsequent multi_cell(w=0, ...) would then
    only get a narrow strip on the right edge, causing truncated fragments
    ('2. BRC', 'POLR3', etc) to appear in the right margin. We force cursor
    back to the left margin and advance to the next line.
    """
    text = _clean(text).strip()
    if not text:
        return
    try:
        pdf.multi_cell(0, h, text, new_x="LMARGIN", new_y="NEXT")
    except Exception as e:
        # 2차 시도는 같은 글자를 담고 있으므로 원인이 폰트라면 똑같이
        # 실패한다. 그때 조용히 넘어가면 문단이 통째로 사라진 채 PDF 가
        # 만들어지고, 사용자는 무엇이 빠졌는지 알 수 없다 — 실제로
        # "p ≤ 0.05", "α = 0.05", "2 μM" 이 든 문단이 그렇게 사라졌다.
        # 고칠 수는 없어도 흔적은 남긴다.
        try:
            pdf.cell(0, h, text[:100] + "...", new_x="LMARGIN", new_y="NEXT")
            logger.warning(
                f"PDF multi_cell failed ({e}); wrote truncated single line instead"
            )
        except Exception as e2:
            logger.warning(
                f"PDF write failed — paragraph dropped ({len(text)} chars): {e2}. "
                f"First 60: {text[:60]!r}"
            )


def _safe_list(val) -> list:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        return [val]
    return []


def _setup_font(pdf: FPDF) -> str:
    """Setup Korean font, return font family name."""
    from pathlib import Path
    if Path(_FONT_REGULAR).exists():
        pdf.add_font("Nanum", "", _FONT_REGULAR, uni=True)
        bold = _FONT_BOLD if Path(_FONT_BOLD).exists() else _FONT_REGULAR
        pdf.add_font("Nanum", "B", bold, uni=True)
        return "Nanum"
    return "Helvetica"


def generate_pdf_report(query: str, session_state: dict, agent_results: dict) -> bytes:
    """Generate full PDF analysis report with Korean support."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=20)
    _F = _setup_font(pdf)

    pdf.add_page()

    # ===== HEADER =====
    pdf.set_font(_F, "B", 20)
    pdf.cell(0, 12, "COPAL: AI Co-Scientist for Biology", new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.set_font(_F, "", 12)
    pdf.cell(0, 8, "Full Analysis Report", new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.set_font(_F, "", 10)
    pdf.cell(0, 6, datetime.now().strftime('%Y-%m-%d %H:%M'), new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.ln(8)

    # ===== QUERY =====
    _section(pdf, _F, "1. Research Query")
    pdf.set_font(_F, "", 11)
    _safe_write(pdf, query or "(no query)", 7)
    pdf.ln(5)

    # ===== OVERVIEW =====
    story_id = session_state.get("current_story", "N/A") if session_state else "N/A"
    status = session_state.get("status", "N/A") if session_state else "N/A"
    n_agents = len(agent_results) if agent_results else 0

    _section(pdf, _F, "2. Analysis Overview")
    pdf.set_font(_F, "", 11)
    pdf.cell(0, 7, f"Story: {story_id}  |  Status: {status}  |  Agents: {n_agents}",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(5)

    if not agent_results:
        pdf.set_font(_F, "", 11)
        pdf.cell(0, 7, "No agent results available.", new_x="LMARGIN", new_y="NEXT")
        return bytes(pdf.output())

    # ===== SYNTHESIS =====
    orch = agent_results.get("Orchestrator", {})
    if isinstance(orch, dict):
        orch_result = orch.get("result", {})
        if isinstance(orch_result, dict):
            synthesis = orch_result.get("synthesis", "")
            if synthesis:
                _section(pdf, _F, "3. Integrated Conclusions")
                pdf.set_font(_F, "", 10)
                _safe_write(pdf, synthesis, 6)
                pdf.ln(5)

    # ===== AGENT DETAILED RESULTS =====
    _SYS = {"Intent_Analyzer", "Story_Matcher", "Orchestrator"}
    sec = 4

    _write_literature(pdf, _F, agent_results, sec); sec += 1
    _write_sequence(pdf, _F, agent_results, sec); sec += 1
    _write_structure(pdf, _F, agent_results, sec); sec += 1
    _write_knowledge(pdf, _F, agent_results, sec); sec += 1

    for name, title, fields in [
        ("Hypothesis_Agent", "Research Hypotheses",
         ["hypotheses", "main_hypothesis", "alternative_hypotheses", "reasoning", "experimental_validation"]),
        ("Inference_Agent", "Data-Driven Inference",
         ["key_findings", "patterns", "biological_interpretation", "conclusions", "reasoning"]),
        ("Protocol_Agent", "Experimental Protocol",
         ["protocol_name", "steps", "materials", "notes", "safety_considerations", "reasoning"]),
        ("Recommendation_Agent", "Research Recommendations",
         ["recommendations", "priority_experiments", "collaborations", "reasoning"]),
    ]:
        _write_llm_agent(pdf, _F, agent_results, name, sec, title, fields)
        sec += 1

    # Domain agents catch-all
    for agent_name, result in agent_results.items():
        if agent_name in _SYS or agent_name in (
            "Literature_Agent", "Sequence_Agent", "Structure_Agent", "Knowledge_Agent",
            "Hypothesis_Agent", "Inference_Agent", "Protocol_Agent", "Recommendation_Agent"):
            continue
        if not isinstance(result, dict):
            continue
        reasoning = result.get("reasoning", "")
        res_data = result.get("result", {})
        if not reasoning and not res_data:
            continue
        _section(pdf, _F, f"{sec}. {agent_name.replace('_', ' ')}")
        if reasoning:
            pdf.set_font(_F, "", 10)
            _safe_write(pdf, reasoning[:1500], 6)
            pdf.ln(2)
        if isinstance(res_data, dict):
            _write_dict_summary(pdf, _F, res_data)
        pdf.ln(3)
        sec += 1

    # ===== FOOTER =====
    pdf.ln(10)
    pdf.set_font(_F, "", 8)
    pdf.cell(0, 5, f"Generated by COPAL: AI Co-Scientist for Biology | {datetime.now().isoformat()}",
             new_x="LMARGIN", new_y="NEXT", align="C")

    return bytes(pdf.output())


# ===== Helpers =====

def _section(pdf, font, title):
    pdf.set_font(font, "B", 13)
    pdf.cell(0, 10, _clean(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(180, 180, 180)
    pdf.line(pdf.get_x(), pdf.get_y(), pdf.get_x() + 170, pdf.get_y())
    pdf.ln(3)

def _subsection(pdf, font, title):
    pdf.set_font(font, "B", 11)
    pdf.cell(0, 7, _clean(title), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)

def _kv(pdf, font, key, value):
    """Key: value — wraps long values across multiple lines."""
    pdf.set_font(font, "B", 10)
    val = _clean(value)[:500]
    if len(f"{key}: {val}") < 90:
        pdf.cell(0, 6, f"{key}: {val}", new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.cell(0, 6, f"{key}:", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(font, "", 9)
        _safe_write(pdf, val, 5)


# ===== Agent Writers =====

def _write_literature(pdf, font, agent_results, sec):
    lit = agent_results.get("Literature_Agent", {})
    if not isinstance(lit, dict): return
    result = lit.get("result", {})
    if not isinstance(result, dict): return
    articles = result.get("articles", [])
    summary = result.get("summary", "") or lit.get("reasoning", "")
    total = result.get("total_found", result.get("total_count", len(articles)))

    _section(pdf, font, f"{sec}. Literature Search ({total} found, {len(articles)} reviewed)")
    if summary:
        _subsection(pdf, font, "Summary")
        pdf.set_font(font, "", 10)
        _safe_write(pdf, summary[:2000], 6)
        pdf.ln(3)
    if articles:
        _subsection(pdf, font, "References")
        for i, art in enumerate(_safe_list(articles)[:20], 1):
            if not isinstance(art, dict): continue
            title = _clean(art.get("title", "N/A"))
            authors = art.get("authors", "")
            if isinstance(authors, list):
                authors = ", ".join(str(a) for a in authors[:3])
                if len(art.get("authors", [])) > 3: authors += " et al."
            journal = _clean(art.get("journal", ""))
            year = art.get("year", "")
            pmid = art.get("pmid", "")
            abstract = _clean(art.get("abstract", ""))

            pdf.set_font(font, "B", 9)
            _safe_write(pdf, f"{i}. {title}", 5)
            pdf.set_font(font, "", 8)
            _safe_write(pdf, f"{_clean(authors)} | {journal} ({year}) | PMID: {pmid}", 4)
            if abstract:
                pdf.set_font(font, "", 8)
                _safe_write(pdf, abstract[:300] + ("..." if len(abstract) > 300 else ""), 4)
            pdf.ln(2)


def _write_sequence(pdf, font, agent_results, sec):
    seq = agent_results.get("Sequence_Agent", {})
    if not isinstance(seq, dict): return
    result = seq.get("result", {})
    if not isinstance(result, dict): return
    proteins = _safe_list(result.get("proteins", []))
    if not proteins: return

    _section(pdf, font, f"{sec}. Sequence Analysis ({len(proteins)} proteins)")
    for p in proteins[:10]:
        if not isinstance(p, dict): continue
        name = _clean(p.get("protein_name", p.get("name", "Unknown")))
        acc = p.get("accession", "N/A")
        genes = p.get("gene_names", p.get("gene", ""))
        if isinstance(genes, list): genes = ", ".join(str(g) for g in genes)

        _subsection(pdf, font, f"{name} ({acc})")
        _kv(pdf, font, "Organism", str(p.get("organism", "")))
        _kv(pdf, font, "Length", f"{p.get('length', 'N/A')} aa")
        _kv(pdf, font, "Gene(s)", _clean(str(genes)))
        func = _clean(p.get("function", ""))
        if func:
            _kv(pdf, font, "Function", func[:500])
        pdf.ln(3)


def _write_structure(pdf, font, agent_results, sec):
    struc = agent_results.get("Structure_Agent", {})
    if not isinstance(struc, dict): return
    result = struc.get("result", {})
    if not isinstance(result, dict): return
    structures = _safe_list(result.get("structures", []))
    if not structures: return

    _section(pdf, font, f"{sec}. Structure Prediction ({len(structures)} structures)")
    for s in structures[:5]:
        if not isinstance(s, dict): continue
        _subsection(pdf, font, f"Structure: {s.get('uniprot_id', 'N/A')}")
        _kv(pdf, font, "Method", _clean(s.get("method", "AlphaFold")))
        _kv(pdf, font, "pLDDT Score", str(s.get("plddt_score", s.get("avg_plddt", "N/A"))))
        url = s.get("pdb_url", s.get("structure_url", ""))
        if url: _kv(pdf, font, "PDB URL", str(url))
        pdf.ln(3)


def _write_knowledge(pdf, font, agent_results, sec):
    know = agent_results.get("Knowledge_Agent", {})
    if not isinstance(know, dict): return
    result = know.get("result", {})
    if not isinstance(result, dict): return
    interactions = _safe_list(result.get("interactions", []))
    enrichment = _safe_list(result.get("enrichment", []))
    stats = result.get("network_stats", {})
    if not interactions and not enrichment: return

    _section(pdf, font, f"{sec}. Protein Interaction Network")
    if stats and isinstance(stats, dict):
        _subsection(pdf, font, "Network Statistics")
        pdf.set_font(font, "", 10)
        for k, v in stats.items():
            _safe_write(pdf, f"{k.replace('_',' ').title()}: {v}", 6)
        pdf.ln(2)
    if interactions:
        _subsection(pdf, font, f"Top Interactions ({len(interactions)} total)")
        pdf.set_font(font, "", 9)
        for inter in interactions[:15]:
            if not isinstance(inter, dict): continue
            a = _clean(inter.get("protein_a", "?"))
            b = _clean(inter.get("protein_b", "?"))
            _safe_write(pdf, f"{a} <-> {b}  (score: {inter.get('combined_score', 0)})", 5)
        pdf.ln(2)
    if enrichment:
        _subsection(pdf, font, f"Functional Enrichment ({len(enrichment)} terms)")
        pdf.set_font(font, "", 9)
        for e in enrichment[:15]:
            if not isinstance(e, dict): continue
            _safe_write(pdf,
                f"[{_clean(e.get('category',''))}] {_clean(e.get('description',''))} "
                f"(genes: {e.get('count',0)}, FDR: {e.get('fdr',1.0):.2e})", 5)
        pdf.ln(2)


def _write_llm_agent(pdf, font, agent_results, agent_name, sec, title, fields):
    agent = agent_results.get(agent_name, {})
    if not isinstance(agent, dict): return
    result = agent.get("result", {})
    reasoning = agent.get("reasoning", "")
    if not result and not reasoning: return

    _section(pdf, font, f"{sec}. {title}")
    if isinstance(result, dict):
        for field in fields:
            val = result.get(field)
            if not val: continue
            field_title = field.replace("_", " ").title()
            if isinstance(val, list):
                _subsection(pdf, font, field_title)
                pdf.set_font(font, "", 10)
                for i, item in enumerate(val[:20], 1):
                    if isinstance(item, dict):
                        step_text = " | ".join(f"{k}: {v}" for k, v in item.items()
                                               if v and k != "step_number")
                        _safe_write(pdf, f"{i}. {_clean(step_text)}", 5)
                    else:
                        _safe_write(pdf, f"{i}. {_clean(item)}", 5)
                pdf.ln(2)
            elif isinstance(val, str) and val:
                _subsection(pdf, font, field_title)
                pdf.set_font(font, "", 10)
                _safe_write(pdf, val, 6)
                pdf.ln(2)
    elif reasoning:
        pdf.set_font(font, "", 10)
        _safe_write(pdf, reasoning, 6)
        pdf.ln(2)


def _write_dict_summary(pdf, font, data):
    pdf.set_font(font, "", 9)
    for key, val in data.items():
        if key in ("query", "status", "agent_name"): continue
        label = key.replace("_", " ").title()
        if isinstance(val, str) and val:
            _kv(pdf, font, label, val[:500])
        elif isinstance(val, list) and val:
            pdf.set_font(font, "B", 9)
            pdf.cell(0, 5, f"{label} ({len(val)} items):", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(font, "", 9)
            for i, item in enumerate(val[:10], 1):
                if isinstance(item, dict):
                    s = ", ".join(f"{k}={v}" for k, v in item.items()
                                 if v and not isinstance(v, (dict, list)))
                    _safe_write(pdf, f"{i}. {_clean(s)[:200]}", 4)
                else:
                    _safe_write(pdf, f"{i}. {_clean(item)[:200]}", 4)
            pdf.ln(1)
        elif isinstance(val, (int, float)):
            pdf.set_font(font, "B", 9)
            pdf.cell(0, 5, f"{label}: {val}", new_x="LMARGIN", new_y="NEXT")

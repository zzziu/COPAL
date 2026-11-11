"""COPAL Insight — 4섹션 영문 논문 초안 PDF/Markdown/DOCX 렌더러 (Phase 5).

InsightOrchestrator.generate_paper()가 반환하는 dict를 입력으로 받아
Introduction / Results(+차트) / Methods / Discussion(+한계) / References 순서로
렌더링한다. 영어 전용이므로 web/components/pdf_report.py의 NanumGothic 폰트 로직은
드롭하고 내장 Helvetica만 쓴다 (DOCX는 유니코드 제약이 없어 이 드롭이 해당 없음).

재사용(원본 수정 없음):
    web.components.pdf_report._clean       — 마크다운/유니코드 정리 (PDF/DOCX 공용)
    web.components.pdf_report._safe_write  — fpdf2 2.x multi_cell 버그 회피 쓰기
    web.components.pdf_report._section     — 굵은 13pt + 회색 밑줄 헤더
    agents.insight.reference_manager.format_vancouver — 참고문헌 문자열

부분 실패(status="partial") 시에도 있는 섹션만으로 PDF/MD/DOCX가 깨지지 않고
생성된다 (예: results.chart_png_b64가 None이어도 정상).
"""
import base64
import io
from pathlib import Path

from loguru import logger

from fpdf import FPDF
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH

from web.components.pdf_report import _clean, _safe_write, _section
from agents.insight.reference_manager import format_vancouver

# 유니코드 폰트를 쓴다.
#
# 내장 Helvetica 는 latin-1(256자)만 표현한다. 그래서 "p ≤ 0.05", "α = 0.05",
# "2 μM" 같은 표기가 든 문단이 fpdf2 예외를 일으켰고, _safe_write 의
# `except: pass` 가 그걸 삼켜 PDF 에서만 문단이 통째로 사라졌다 — 로그도
# 에러도 없이. Markdown 과 DOCX 에는 멀쩡히 남아 PDF 만 비어 보였다.
# (± 와 × 는 latin-1 에 있어 살아남았던 탓에 더 눈에 안 띄었다.)
#
# Pretendard 원본(자르지 않은 가변 폰트)은 이미 저장소에 있고 앱·랜딩 전체가
# 쓰는 얼굴이라, 새 의존성 없이 그대로 쓴다. 등록에
# 실패하면 Helvetica 로 돌아가되 그때는 경고를 남긴다.
_FONT = "Pretendard"
_FONT_FALLBACK = "Helvetica"
_FONT_PATH = (
    Path(__file__).resolve().parents[2]   # agents/insight/ → agents/ → repo root
    / "web" / "static" / "fonts" / "PretendardVariable.woff2"
)
_WATERMARK = "AI-generated draft - please review before use"


def _register_font(pdf: FPDF) -> str:
    """유니코드 폰트를 등록하고 쓸 이름을 돌려준다.

    fpdf2 는 폰트를 문서마다 등록해야 한다. 가변 폰트라 굵기/기울임도
    같은 파일로 등록한다 — 합성 스타일이지만 없는 것보다 낫다.
    """
    if not _FONT_PATH.exists():
        logger.warning(
            f"PDF unicode font not found at {_FONT_PATH} — falling back to "
            f"{_FONT_FALLBACK}; non-latin1 characters (≤ α μ) will be dropped"
        )
        return _FONT_FALLBACK
    try:
        for style in ("", "B", "I"):
            pdf.add_font(_FONT, style, str(_FONT_PATH))
        return _FONT
    except Exception as e:
        logger.warning(
            f"PDF unicode font registration failed ({e}) — falling back to "
            f"{_FONT_FALLBACK}; non-latin1 characters will be dropped"
        )
        return _FONT_FALLBACK


class _InsightPDF(FPDF):
    """모든 페이지 하단에 옅은 회색 워터마크를 반복 표시하는 FPDF.

    self.font_name 은 _register_font() 가 정한다 — 등록에 실패하면
    Helvetica 로 내려가므로, 본문과 footer 가 같은 이름을 봐야 한다.
    """

    font_name: str = _FONT_FALLBACK

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.font_name, "I", 8)
        self.set_text_color(170, 170, 170)
        self.cell(0, 6, _WATERMARK, align="C")
        self.set_text_color(0, 0, 0)


def _paper_title(paper: dict) -> str:
    """Context Schema의 research_goal 또는 field로 제목 구성."""
    ctx = paper.get("context_schema") or {}
    goal = (ctx.get("research_goal") or "").strip()
    field = (ctx.get("field") or "").strip()
    if goal:
        return goal
    if field:
        return f"{field} — Analysis Report"
    return "COPAL Insight — Analysis Report"


def _sec(d, *keys):
    """paper[k]가 dict/None 모두 안전하게 꺼내기."""
    out = d
    for k in keys:
        if not isinstance(out, dict):
            return None
        out = out.get(k)
    return out


def generate_insight_pdf(paper: dict) -> bytes:
    """논문 초안 dict → PDF bytes (fpdf2 2.x)."""
    pdf = _InsightPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    # 폰트는 페이지를 열기 전에 등록해야 footer 도 같은 것을 쓴다.
    font = _register_font(pdf)
    pdf.font_name = font
    pdf.add_page()

    # ===== TITLE =====
    pdf.set_font(font, "B", 18)
    pdf.multi_cell(0, 10, _clean(_paper_title(paper)), new_x="LMARGIN", new_y="NEXT", align="C")
    pdf.ln(4)

    # ===== INTRODUCTION =====
    intro_text = _sec(paper, "introduction", "introduction_text")
    if intro_text:
        _section(pdf, font, "Introduction")
        pdf.set_font(font, "", 11)
        _safe_write(pdf, intro_text, 6)
        pdf.ln(4)

    # ===== RESULTS (+ chart embed) =====
    results = paper.get("results") or {}
    results_text = results.get("results_text") if isinstance(results, dict) else None
    chart_b64 = results.get("chart_png_b64") if isinstance(results, dict) else None
    if results_text or chart_b64:
        _section(pdf, font, "Results")
        if results_text:
            pdf.set_font(font, "", 11)
            _safe_write(pdf, results_text, 6)
            pdf.ln(2)
        if chart_b64:
            try:
                img = io.BytesIO(base64.b64decode(chart_b64))
                pdf.image(img, w=pdf.epw)
            except Exception:
                pass
        pdf.ln(4)

    # ===== METHODS =====
    methods_text = _sec(paper, "methods", "methods_text")
    if methods_text:
        _section(pdf, font, "Methods")
        pdf.set_font(font, "", 11)
        _safe_write(pdf, methods_text, 6)
        pdf.ln(4)

    # ===== DISCUSSION (+ limitations) =====
    discussion = paper.get("discussion") or {}
    discussion_text = discussion.get("discussion_text") if isinstance(discussion, dict) else None
    limitations = discussion.get("limitations") if isinstance(discussion, dict) else None
    if discussion_text or limitations:
        _section(pdf, font, "Discussion")
        if discussion_text:
            pdf.set_font(font, "", 11)
            _safe_write(pdf, discussion_text, 6)
            pdf.ln(2)
        if isinstance(limitations, list) and limitations:
            pdf.set_font(font, "B", 11)
            pdf.cell(0, 7, "Limitations", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(font, "", 11)
            for lim in limitations:
                _safe_write(pdf, f"- {_clean(str(lim))}", 6)
        pdf.ln(4)

    # ===== REFERENCES =====
    references = paper.get("references") or []
    if isinstance(references, list) and references:
        _section(pdf, font, "References")
        pdf.set_font(font, "", 10)
        for ref in references:
            if not isinstance(ref, dict):
                continue
            number = ref.get("number", "")
            _safe_write(pdf, f"{number}. {format_vancouver(ref)}", 5)

    return bytes(pdf.output())


def generate_insight_markdown(paper: dict) -> str:
    """논문 초안 dict → Markdown 문자열."""
    lines: list[str] = []
    lines.append(f"# {_paper_title(paper)}")
    lines.append("")
    lines.append(f"*{_WATERMARK}*")
    lines.append("")

    intro_text = _sec(paper, "introduction", "introduction_text")
    if intro_text:
        lines.append("## Introduction")
        lines.append("")
        lines.append(str(intro_text).strip())
        lines.append("")

    results = paper.get("results") or {}
    results_text = results.get("results_text") if isinstance(results, dict) else None
    chart_b64 = results.get("chart_png_b64") if isinstance(results, dict) else None
    if results_text or chart_b64:
        lines.append("## Results")
        lines.append("")
        if results_text:
            lines.append(str(results_text).strip())
            lines.append("")
        if chart_b64:
            lines.append(f"![Results chart](data:image/png;base64,{chart_b64})")
            lines.append("")

    methods_text = _sec(paper, "methods", "methods_text")
    if methods_text:
        lines.append("## Methods")
        lines.append("")
        lines.append(str(methods_text).strip())
        lines.append("")

    discussion = paper.get("discussion") or {}
    discussion_text = discussion.get("discussion_text") if isinstance(discussion, dict) else None
    limitations = discussion.get("limitations") if isinstance(discussion, dict) else None
    if discussion_text or limitations:
        lines.append("## Discussion")
        lines.append("")
        if discussion_text:
            lines.append(str(discussion_text).strip())
            lines.append("")
        if isinstance(limitations, list) and limitations:
            lines.append("### Limitations")
            lines.append("")
            for lim in limitations:
                lines.append(f"- {str(lim).strip()}")
            lines.append("")

    references = paper.get("references") or []
    if isinstance(references, list) and references:
        lines.append("## References")
        lines.append("")
        for ref in references:
            if not isinstance(ref, dict):
                continue
            number = ref.get("number", "")
            lines.append(f"{number}. {format_vancouver(ref)}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def _add_docx_body(doc: Document, text: str, size_pt: int = 11) -> None:
    """섹션 본문 한 단락 추가 (마크다운 정리 후)."""
    cleaned = _clean(text).strip()
    if not cleaned:
        return
    p = doc.add_paragraph(cleaned)
    for run in p.runs:
        run.font.size = Pt(size_pt)


def generate_insight_docx(paper: dict) -> bytes:
    """논문 초안 dict → DOCX bytes (python-docx, 편집 가능한 워드 문서).

    PDF와 동일한 섹션 구조(Introduction/Results+차트/Methods/Discussion+한계/
    References)를 따르되, 사용자가 로컬에서 직접 수정할 수 있는 .docx로 낸다.
    """
    doc = Document()

    watermark_p = doc.add_paragraph()
    watermark_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    watermark_run = watermark_p.add_run(_WATERMARK)
    watermark_run.italic = True
    watermark_run.font.size = Pt(9)

    title_p = doc.add_heading(_clean(_paper_title(paper)), level=1)
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    intro_text = _sec(paper, "introduction", "introduction_text")
    if intro_text:
        doc.add_heading("Introduction", level=2)
        _add_docx_body(doc, intro_text)

    results = paper.get("results") or {}
    results_text = results.get("results_text") if isinstance(results, dict) else None
    chart_b64 = results.get("chart_png_b64") if isinstance(results, dict) else None
    if results_text or chart_b64:
        doc.add_heading("Results", level=2)
        if results_text:
            _add_docx_body(doc, results_text)
        if chart_b64:
            try:
                img = io.BytesIO(base64.b64decode(chart_b64))
                pic_p = doc.add_paragraph()
                pic_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pic_p.add_run().add_picture(img, width=Inches(5.5))
            except Exception:
                pass

    methods_text = _sec(paper, "methods", "methods_text")
    if methods_text:
        doc.add_heading("Methods", level=2)
        _add_docx_body(doc, methods_text)

    discussion = paper.get("discussion") or {}
    discussion_text = discussion.get("discussion_text") if isinstance(discussion, dict) else None
    limitations = discussion.get("limitations") if isinstance(discussion, dict) else None
    if discussion_text or limitations:
        doc.add_heading("Discussion", level=2)
        if discussion_text:
            _add_docx_body(doc, discussion_text)
        if isinstance(limitations, list) and limitations:
            doc.add_heading("Limitations", level=3)
            for lim in limitations:
                doc.add_paragraph(_clean(str(lim)), style="List Bullet")

    references = paper.get("references") or []
    if isinstance(references, list) and references:
        doc.add_heading("References", level=2)
        for ref in references:
            if not isinstance(ref, dict):
                continue
            number = ref.get("number", "")
            _add_docx_body(doc, f"{number}. {format_vancouver(ref)}", size_pt=10)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()

"""Discussion_Agent — COPAL Insight 논문 Discussion 섹션 작성 (LLM, reasoning/27b).

가장 통합적인 단계:
  (a) previous_results에서 Introduction/Results/Methods 출력을 모두 읽어온다.
  (b) 결과에서 나온 핵심 발견 키워드로 Introduction과는 다른, 더 특이적인 PubMed
      검색 #2를 수행(해석/비교용).
  (c) 앞선 세 섹션 + 비교 문헌을 근거로 함의/선행문헌 비교/한계를 서술.
      인용은 로컬 인덱스([0], [1] ...) — 전역 번호는 Phase 3 orchestrator가 부여.

한계 목록에는 "단일 테이블 기반, AI 생성 초안" 항목을 반드시 포함하도록 강제.
"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import (
    BaseAgent,
    AgentInput,
    AgentOutput,
    ExternalServiceError,
    ToolRegistry,
    FlexibleModel,
    parse_json_response,
)
from agents.core.literature_agent import PubMedClient


# 대문자 토큰 중 유전자명이 아닌 흔한 기술 약어 (비교 검색어에서 제외)
_NON_GENE_TOKENS = frozenset({
    "DNA", "RNA", "MRNA", "CDNA", "DEG", "DEGS", "PCR", "QPCR", "PCA",
    "GO", "KEGG", "FDR", "FC", "NGS", "RNASEQ", "TPM", "FPKM", "CPM",
    "AND", "OR", "NOT", "WE", "THE", "GSEA", "GO", "ID",
})


# === Input/Output Schemas ===

class DiscussionInput(BaseModel):
    """Discussion_Agent 입력 스키마.

    context_schema는 parameters로, 앞선 섹션 출력은 previous_results로 전달된다.
    """

    context_schema: dict[str, Any] = Field(
        default_factory=dict, description="확정된 Context Schema"
    )


class DiscussionOutput(FlexibleModel):
    """Discussion_Agent 출력 스키마"""

    discussion_text: str = Field("", description="영문 Discussion 섹션 본문 (로컬 인덱스 인용)")
    limitations: list[str] = Field(
        default_factory=list, description="한계 목록 (AI 생성 초안/단일 테이블 항목 포함)"
    )
    citations_used: list[int] = Field(
        default_factory=list, description="본문에서 사용한 로컬 인덱스 목록"
    )
    articles: list[dict[str, Any]] = Field(
        default_factory=list, description="비교용 PubMed 검색 #2의 원본 article dict 리스트"
    )


# === Prompt ===

DISCUSSION_PROMPT = """You are writing the DISCUSSION section (in ENGLISH) of a molecular biology /
bioinformatics research article.

## Research Context
{context_block}

## Preceding sections of THIS paper
### Introduction
{introduction_text}

### Results
{results_text}

### Methods
{methods_text}

## Comparison literature retrieved from PubMed (for interpretation)
Each item is indexed [0], [1], ... — cite these EXACT indices in square brackets.
{literature_block}

## RULES
- Interpret the study's findings, compare them with the comparison literature, discuss
  biological implications and novelty, and state limitations.
- Base all claims on the preceding sections and the retrieved literature. Do NOT introduce
  new numerical results that are not in the Results section.
- Cite ONLY the retrieved articles above, by local index in square brackets (e.g., "[1]").
  NEVER cite an index that is not listed. If no literature is provided, write without citations.
- The limitations list MUST explicitly include that this is an AI-generated draft based on a
  single result table (requiring expert review before submission).
- 3-5 paragraphs of discussion prose. Plain prose, NO markdown headers.

Return JSON only:
{{"discussion_text": "full discussion with [i] citations",
  "limitations": ["limitation 1", "limitation 2", ...],
  "citations_used": [list of local indices actually cited, integers]}}
"""


@ToolRegistry.register
class DiscussionAgent(BaseAgent):
    """앞선 세 섹션 + 비교 문헌을 종합해 영문 Discussion 작성.

    - reasoning(gemma3:27b) 티어
    - previous_results 체이닝 + 독립 PubMed 검색 #2
    """

    agent_name: ClassVar[str] = "Discussion_Agent"
    description: ClassVar[str] = "앞선 섹션과 비교 문헌을 종합해 영문 논문 Discussion 섹션을 작성합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "insight"
    tags: ClassVar[list[str]] = ["insight", "discussion", "pubmed", "paper", "writing"]

    llm_model_type: ClassVar[str] = "reasoning"

    input_schema: ClassVar = DiscussionInput
    output_schema: ClassVar = DiscussionOutput

    _AI_DRAFT_LIMITATION: ClassVar[str] = (
        "This manuscript is an AI-generated draft derived from a single result table and "
        "requires expert review and validation before submission."
    )

    def __init__(self):
        super().__init__()
        self.pubmed = PubMedClient()

    async def run(self, input: AgentInput) -> AgentOutput:
        params = input.parameters or {}
        context_schema = params.get("context_schema") or input.context.get("context_schema") or {}

        logger.info("Composing Discussion section (reasoning/27b)")

        sections = self._collect_sections(input)
        articles: list[dict[str, Any]] = []

        try:
            await self.emit_progress(
                "Reading preceding sections (Introduction/Results/Methods)...",
                {"phase": "collect", "found": list(sections.keys())},
            )

            query = self._build_comparison_query(context_schema, sections)
            await self.emit_progress(
                f"PubMed comparison search: '{query[:50]}'...",
                {"phase": "search", "search_query": query},
            )
            # PubMed 장애는 0건과 구분해 기록하고, 원고는 비교 문헌 없이 계속 쓴다.
            lit_error = ""
            if query:
                try:
                    pmids, _ = await self.pubmed.search(
                        query=query, max_results=8, sort="relevance"
                    )
                    articles = await self.pubmed.fetch_details(pmids)
                except ExternalServiceError as e:
                    lit_error = e.reason
                    articles = []
                    await self.emit_progress(
                        f"PubMed search failed ({e.reason}); writing without comparison literature...",
                        {"phase": "search_failed", "reason": e.reason},
                    )
            await self.pubmed.close()

            await self.emit_progress(
                f"Retrieved {len(articles)} comparison articles; writing Discussion...",
                {"phase": "llm_generate", "article_count": len(articles)},
            )

            prompt = DISCUSSION_PROMPT.format(
                context_block=self._format_context(context_schema),
                introduction_text=(sections.get("introduction") or "(not available)")[:2500],
                results_text=(sections.get("results") or "(not available)")[:2500],
                methods_text=(sections.get("methods") or "(not available)")[:2000],
                literature_block=self._format_literature(articles),
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(prompt=prompt, temperature=0.5)
            result_data = self._parse(response)

            discussion_text = (result_data.get("discussion_text") or "").strip()
            if not discussion_text:
                discussion_text = response.strip()

            limitations = self._ensure_ai_limitation(result_data.get("limitations", []))
            citations_used = self._sanitize_citations(
                result_data.get("citations_used", []), len(articles)
            )

            await self.emit_progress(
                f"Discussion complete ({len(discussion_text)} chars, "
                f"{len(limitations)} limitations)",
                {"phase": "complete"},
            )

            output_data = DiscussionOutput(
                discussion_text=discussion_text,
                limitations=limitations,
                citations_used=citations_used,
                articles=articles,
            )

            if lit_error:
                no_lit_note = f" (PubMed 검색 실패: {lit_error} — 비교 문헌 없이 작성)"
            else:
                no_lit_note = "" if articles else " (비교 문헌 0건)"
            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"Discussion 생성 완료 ({len(discussion_text)} chars, "
                    f"비교 문헌 {len(articles)}건, 한계 {len(limitations)}개){no_lit_note}",
                    f"Discussion written ({len(discussion_text)} chars, "
                    f"{len(articles)} comparison articles, {len(limitations)} limitations){no_lit_note}",
                ),
                next_suggested_agents=[],
                metadata={
                    "article_count": len(articles),
                    "pmids": [a.get("pmid") for a in articles],
                    "sections_seen": list(sections.keys()),
                    "literature_error": lit_error or None,
                },
            )

        except Exception as e:
            logger.error(f"Discussion generation failed: {e}")
            try:
                await self.pubmed.close()
            except Exception:
                pass
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"Discussion 생성 실패: {str(e)}",
            )

    # === Helpers ===

    def _collect_sections(self, input: AgentInput) -> dict[str, str]:
        """previous_results에서 Introduction/Results/Methods 본문을 추출."""
        section_of = {
            "Introduction_Agent": ("introduction", "introduction_text"),
            "Results_Agent": ("results", "results_text"),
            "Methods_Agent": ("methods", "methods_text"),
        }
        sections: dict[str, str] = {}
        for prev in input.previous_results:
            mapping = section_of.get(prev.agent_name)
            if not mapping:
                continue
            key, field = mapping
            if prev.status in ("success", "partial") and isinstance(prev.result, dict):
                text = prev.result.get(field)
                if isinstance(text, str) and text.strip():
                    sections[key] = text.strip()
        return sections

    def _build_comparison_query(
        self, context_schema: dict[str, Any], sections: dict[str, str]
    ) -> str:
        """결과 본문에서 특이적 키워드를 뽑아 Introduction과 다른 검색어 구성.

        Results 텍스트의 대문자 유전자명/토큰을 우선 사용하고, 없으면 context의
        가설/키워드로 폴백.
        """
        results_text = sections.get("results", "")
        gene_like: list[str] = []
        if results_text:
            import re
            # 대문자로 시작하는 유전자-like 토큰 (BRCA1, TP53, CDKN2A ...)
            for tok in re.findall(r"\b[A-Z][A-Z0-9]{2,}\b", results_text):
                if tok not in gene_like and tok.isascii() and tok not in _NON_GENE_TOKENS:
                    gene_like.append(tok)

        # 유전자명은 PubMed에서 특이적이고 잘 매칭된다. 2개 이상 있으면 그것만 써서
        # 비교 검색이 결과를 반환할 가능성을 높인다(가설의 동사/불용어를 AND로 섞으면
        # 0건이 되기 쉬움). 유전자명이 부족하면 keywords로, 그것도 없으면 field로 폴백.
        if len(gene_like) >= 2:
            return " OR ".join(gene_like[:5])

        keywords = context_schema.get("keywords")
        keyword_terms: list[str] = []
        if isinstance(keywords, list) and keywords:
            keyword_terms = [str(k) for k in keywords[:6]]
        elif isinstance(keywords, str) and keywords.strip():
            keyword_terms = [keywords.strip()]

        if gene_like:  # 유전자 1개 + 키워드
            combined = gene_like[:2] + keyword_terms[:3]
            return " ".join(dict.fromkeys(combined))
        if keyword_terms:
            return " ".join(keyword_terms)
        field = context_schema.get("field")
        return str(field) if field else ""

    def _ensure_ai_limitation(self, limitations: Any) -> list[str]:
        """AI 생성 초안 한계 항목이 반드시 포함되도록 보장."""
        result: list[str] = []
        if isinstance(limitations, list):
            for item in limitations:
                if isinstance(item, str) and item.strip():
                    result.append(item.strip())
        elif isinstance(limitations, str) and limitations.strip():
            result.append(limitations.strip())

        has_ai_note = any(
            ("ai-generated" in lim.lower() or "ai generated" in lim.lower()
             or "single result table" in lim.lower() or "single table" in lim.lower())
            for lim in result
        )
        if not has_ai_note:
            result.append(self._AI_DRAFT_LIMITATION)
        return result

    def _format_context(self, context_schema: dict[str, Any]) -> str:
        if not context_schema:
            return "(no structured context provided)"
        parts = []
        for key, val in context_schema.items():
            if val is None or val == "" or val == [] or val == {}:
                continue
            if isinstance(val, (list, dict)):
                parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:400]}")
            else:
                parts.append(f"- {key}: {str(val)[:400]}")
        return "\n".join(parts) if parts else "(no structured context provided)"

    def _format_literature(self, articles: list[dict[str, Any]]) -> str:
        if not articles:
            return "(no comparison literature retrieved — write without citations)"
        parts = []
        for idx, art in enumerate(articles):
            title = (art.get("title") or "").strip()
            year = art.get("year") or ""
            abstract = (art.get("abstract") or "").strip()
            snippet = abstract[:600] + ("..." if len(abstract) > 600 else "")
            parts.append(f"[{idx}] ({year}) {title}\n    {snippet}")
        return "\n\n".join(parts)

    def _sanitize_citations(self, citations: Any, n_articles: int) -> list[int]:
        result: list[int] = []
        if not isinstance(citations, list):
            return result
        for c in citations:
            try:
                ci = int(c)
            except (TypeError, ValueError):
                continue
            if 0 <= ci < n_articles and ci not in result:
                result.append(ci)
        return result

    def _parse(self, response: str) -> dict[str, Any]:
        result = parse_json_response(response)
        if result is not None and isinstance(result, dict):
            return result
        logger.warning("JSON parse failed for discussion response; using raw text")
        return {}

    async def close(self) -> None:
        await super().close()
        try:
            await self.pubmed.close()
        except Exception:
            pass


# CLI 진입점
if __name__ == "__main__":
    DiscussionAgent.cli_main()

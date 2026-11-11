"""Introduction_Agent — COPAL Insight 논문 Introduction 섹션 작성 (LLM, balanced/12b).

두 단계:
  (a) PubMedClient로 가설/키워드 기반 배경 문헌 검색 → 초록 수집.
  (b) 수집한 초록 + Context Schema를 근거로 배경/필요성 서술. 인용은 로컬 인덱스
      [0], [1] ... 로만 남긴다(전역 Vancouver 번호는 Phase 3 orchestrator가
      reference_manager로 부여).

hallucination 방지: 실제로 검색된 초록만 인용하도록 프롬프트에 명시.
PubMed 결과 0건이어도 에러가 아니다 — 인용 없이 진행하고 그 사실을 reasoning에 남긴다.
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


# === Input/Output Schemas ===

class IntroductionInput(BaseModel):
    """Introduction_Agent 입력 스키마 (실값은 AgentInput.parameters로 전달)."""

    context_schema: dict[str, Any] = Field(
        default_factory=dict,
        description="확정된 Context Schema (분야, 가설, 연구 브리핑, 키워드 등)",
    )


class IntroductionOutput(FlexibleModel):
    """Introduction_Agent 출력 스키마"""

    introduction_text: str = Field("", description="영문 Introduction 섹션 본문 (로컬 인덱스 인용)")
    citations_used: list[int] = Field(
        default_factory=list, description="본문에서 사용한 로컬 인덱스 목록"
    )
    articles: list[dict[str, Any]] = Field(
        default_factory=list,
        description="PubMed fetch_details가 반환한 원본 article dict 리스트 (전역 번호 부여용)",
    )


# === Prompt ===

INTRO_PROMPT = """You are writing the INTRODUCTION section (in ENGLISH) of a molecular biology /
bioinformatics research article.

## Research Context
{context_block}

## Background literature retrieved from PubMed
Each item is indexed [0], [1], ... — cite these EXACT indices in square brackets.
{literature_block}

## RULES
- Establish the biological background, state the knowledge gap, and motivate the study /
  hypothesis stated in the context.
- Cite ONLY the retrieved articles above, using their local index in square brackets
  (e.g., "... has been widely reported [0][2]."). NEVER cite an index that is not listed.
- If NO literature is provided, write the introduction WITHOUT any citations. Do not invent
  references or PMIDs.
- Do NOT describe methods, results, or conclusions — Introduction only.
- 2-4 paragraphs. Plain prose, NO markdown headers, NO bullet points.

Return JSON only:
{{"introduction_text": "full introduction with [i] citations",
  "citations_used": [list of local indices actually cited, integers]}}
"""


@ToolRegistry.register
class IntroductionAgent(BaseAgent):
    """PubMed 배경 검색 + Context Schema를 근거로 영문 Introduction 작성.

    - balanced(gemma3:12b) 티어
    - 인용은 실제 검색된 초록의 로컬 인덱스만
    """

    agent_name: ClassVar[str] = "Introduction_Agent"
    description: ClassVar[str] = "PubMed 배경 문헌 검색 후 영문 논문 Introduction 섹션을 작성합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "insight"
    tags: ClassVar[list[str]] = ["insight", "introduction", "pubmed", "paper", "writing"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = IntroductionInput
    output_schema: ClassVar = IntroductionOutput

    def __init__(self):
        super().__init__()
        self.pubmed = PubMedClient()

    async def run(self, input: AgentInput) -> AgentOutput:
        params = input.parameters or {}
        context_schema = params.get("context_schema") or input.context.get("context_schema") or {}

        logger.info("Composing Introduction section (balanced/12b)")

        articles: list[dict[str, Any]] = []
        try:
            query = self._build_query(context_schema)
            await self.emit_progress(
                f"PubMed background search: '{query[:50]}'...",
                {"phase": "search", "search_query": query},
            )

            # PubMed 장애는 0건과 구분해 기록하고, 원고는 인용 없이 계속 쓴다.
            lit_error = ""
            if query:
                try:
                    pmids, total = await self.pubmed.search(
                        query=query, max_results=8, sort="relevance"
                    )
                    articles = await self.pubmed.fetch_details(pmids)
                except ExternalServiceError as e:
                    lit_error = e.reason
                    articles = []
                    await self.emit_progress(
                        f"PubMed search failed ({e.reason}); writing without citations...",
                        {"phase": "search_failed", "reason": e.reason},
                    )
            await self.pubmed.close()

            await self.emit_progress(
                f"Retrieved {len(articles)} background articles; writing Introduction...",
                {"phase": "llm_generate", "article_count": len(articles)},
            )

            prompt = INTRO_PROMPT.format(
                context_block=self._format_context(context_schema),
                literature_block=self._format_literature(articles),
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(prompt=prompt, temperature=0.4)
            result_data = self._parse(response)

            intro_text = (result_data.get("introduction_text") or "").strip()
            if not intro_text:
                intro_text = response.strip()

            citations_used = self._sanitize_citations(
                result_data.get("citations_used", []), len(articles)
            )

            await self.emit_progress(
                f"Introduction complete ({len(intro_text)} chars, "
                f"{len(citations_used)} citations)",
                {"phase": "complete"},
            )

            output_data = IntroductionOutput(
                introduction_text=intro_text,
                citations_used=citations_used,
                articles=articles,
            )

            if lit_error:
                no_lit_note = f" (PubMed 검색 실패: {lit_error} — 인용 없이 작성)"
            else:
                no_lit_note = "" if articles else " (PubMed 결과 0건 — 인용 없이 작성)"
            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"Introduction 생성 완료 ({len(intro_text)} chars, "
                    f"배경 문헌 {len(articles)}건){no_lit_note}",
                    f"Introduction written ({len(intro_text)} chars, "
                    f"{len(articles)} background articles){no_lit_note}",
                ),
                next_suggested_agents=["Results_Agent", "Methods_Agent"],
                metadata={
                    "article_count": len(articles),
                    "pmids": [a.get("pmid") for a in articles],
                    "literature_error": lit_error or None,
                },
            )

        except Exception as e:
            logger.error(f"Introduction generation failed: {e}")
            try:
                await self.pubmed.close()
            except Exception:
                pass
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"Introduction 생성 실패: {str(e)}",
            )

    # === Helpers ===

    def _build_query(self, context_schema: dict[str, Any]) -> str:
        """Context Schema에서 PubMed 검색어 구성 (키워드/가설/분야 조합)."""
        keywords = context_schema.get("keywords") or context_schema.get("key_terms")
        if isinstance(keywords, list) and keywords:
            return " ".join(str(k) for k in keywords[:6])
        if isinstance(keywords, str) and keywords.strip():
            return keywords.strip()

        # 가설/연구목표에서 ASCII 키워드 추출 fallback
        for field in ("hypothesis", "research_goal", "objective", "brief", "title"):
            val = context_schema.get(field)
            if isinstance(val, str) and val.strip():
                ascii_terms = [
                    w for w in val.replace(",", " ").split()
                    if w.isascii() and len(w) > 2 and any(c.isalpha() for c in w)
                ]
                if ascii_terms:
                    return " ".join(ascii_terms[:8])
        field = context_schema.get("field")
        return str(field) if field else ""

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
            return "(no literature retrieved — write without citations)"
        parts = []
        for idx, art in enumerate(articles):
            title = (art.get("title") or "").strip()
            year = art.get("year") or ""
            abstract = (art.get("abstract") or "").strip()
            snippet = abstract[:600] + ("..." if len(abstract) > 600 else "")
            parts.append(f"[{idx}] ({year}) {title}\n    {snippet}")
        return "\n\n".join(parts)

    def _sanitize_citations(self, citations: Any, n_articles: int) -> list[int]:
        """유효 범위(0..n-1) 안의 정수만 남긴다."""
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
        logger.warning("JSON parse failed for introduction response; using raw text")
        return {}

    async def close(self) -> None:
        await super().close()
        try:
            await self.pubmed.close()
        except Exception:
            pass


# CLI 진입점
if __name__ == "__main__":
    IntroductionAgent.cli_main()

"""Methods_Agent — COPAL Insight 논문 Methods 섹션 작성 (LLM, fast/4B).

방법론 서술은 창작이 아니라 "실제로 실행된 것"의 재현가능한 기술이어야 한다.
그래서 프롬프트에 (1) 고정된 Context Schema(분야/그룹/가설 등)와 (2) Results 단계가
실제로 실행한 R/Python 코드를 주입하고, "오직 이 컨텍스트와 코드에 근거해서만
서술, 없는 절차를 만들어내지 말 것"을 강하게 강제한다.

Phase 0 실증: gemma3:1b(micro)는 없는 실험군을 발명하는 등 hallucination이 확인되어
NO-GO 판정 → Methods도 fast(gemma3 4B)를 사용한다.
"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import (
    BaseAgent,
    AgentInput,
    AgentOutput,
    ToolRegistry,
    FlexibleModel,
    parse_json_response,
)


# === Input/Output Schemas ===

class MethodsInput(BaseModel):
    """Methods_Agent 입력 스키마.

    실제 값은 orchestrator가 AgentInput.parameters에 실어 전달한다
    (이 스키마는 Tool 문서화/등록용).
    """

    context_schema: dict[str, Any] = Field(
        default_factory=dict,
        description="확정된 Context Schema (분야, 가설, 그룹 정보 등)",
    )
    analysis_code: str = Field(
        "", description="Results 단계가 실제로 실행한 R/Python 코드"
    )
    analysis_summary: dict[str, Any] = Field(
        default_factory=dict,
        description="table_analyzer.analyze_table()의 반환 dict (스키마/통계 요약)",
    )


class MethodsOutput(FlexibleModel):
    """Methods_Agent 출력 스키마"""

    methods_text: str = Field("", description="영문 Methods 섹션 본문")


# === Prompt ===

METHODS_PROMPT = """You are a scientific methods writer for a molecular biology / bioinformatics research article.

Write the METHODS section (in ENGLISH) describing the analysis that was ACTUALLY performed.

## Research Context (fixed — do not contradict)
{context_block}

## Dataset summary (from the uploaded result table)
{data_block}

## Analysis code that was ACTUALLY executed
```{code_lang}
{analysis_code}
```

## STRICT RULES (violation = failure)
- Describe ONLY procedures that are supported by the context above and the executed code.
- DO NOT invent experimental groups, sample sizes, reagents, instruments, or steps that
  are not present in the context or code. If a detail is unknown, omit it — never fabricate.
- Report software/packages, statistical tests, thresholds, and transformations exactly as
  they appear in the executed code.
- Write in past tense, impersonal scientific style (e.g., "Differential expression was
  assessed using ...").
- Do NOT include results, interpretation, figures, or citations — Methods only.
- 2-4 concise paragraphs. Plain prose, NO markdown headers, NO bullet points.

Return JSON only:
{{"methods_text": "the full Methods section as a single string"}}
"""


@ToolRegistry.register
class MethodsAgent(BaseAgent):
    """실행된 분석 코드 + Context Schema를 근거로 영문 Methods 섹션을 작성.

    - 창작 금지: 컨텍스트/코드에 없는 절차는 서술하지 않음
    - fast(gemma3 4B) 티어 (1B는 hallucination으로 NO-GO)
    """

    agent_name: ClassVar[str] = "Methods_Agent"
    description: ClassVar[str] = "실행된 분석 코드를 근거로 영문 논문 Methods 섹션을 작성합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "insight"
    tags: ClassVar[list[str]] = ["insight", "methods", "paper", "writing"]

    llm_model_type: ClassVar[str] = "fast"

    input_schema: ClassVar = MethodsInput
    output_schema: ClassVar = MethodsOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        params = input.parameters or {}
        context_schema = params.get("context_schema") or input.context.get("context_schema") or {}
        analysis_code = params.get("analysis_code") or input.context.get("analysis_code") or ""
        analysis_summary = params.get("analysis_summary") or input.context.get("analysis_summary") or {}

        logger.info("Composing Methods section (fast/4B)")

        try:
            await self.emit_progress(
                "Collecting analysis context and executed code...",
                {"phase": "collect", "has_code": bool(analysis_code)},
            )

            code_lang = self._infer_code_lang(analysis_code)
            prompt = METHODS_PROMPT.format(
                context_block=self._format_context(context_schema),
                data_block=self._format_data_summary(analysis_summary),
                code_lang=code_lang,
                analysis_code=(analysis_code or "(no analysis code was executed)")[:4000],
            )

            await self.emit_progress(
                "Writing Methods section via LLM...",
                {"phase": "llm_generate"},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(prompt=prompt, temperature=0.2)

            result_data = self._parse(response)
            methods_text = (result_data.get("methods_text") or "").strip()

            if not methods_text:
                # LLM이 JSON 대신 평문을 반환한 경우 원문을 그대로 사용
                methods_text = response.strip()

            await self.emit_progress(
                f"Methods section complete ({len(methods_text)} chars)",
                {"phase": "complete"},
            )

            output_data = MethodsOutput(methods_text=methods_text)

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(f"Methods 섹션 생성 완료 ({len(methods_text)} chars)",
                                  f"Methods written ({len(methods_text)} chars)"),
                next_suggested_agents=["Discussion_Agent"],
                metadata={"char_count": len(methods_text)},
            )

        except Exception as e:
            logger.error(f"Methods generation failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"Methods 생성 실패: {str(e)}",
            )

    # === Helpers ===

    def _infer_code_lang(self, code: str) -> str:
        if not code:
            return "text"
        c = code.lower()
        if "library(" in c or "<-" in c or "ggplot" in c:
            return "r"
        if "import " in c or "def " in c or "pandas" in c:
            return "python"
        return "text"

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

    def _format_data_summary(self, summary: dict[str, Any]) -> str:
        if not summary:
            return "(no dataset summary provided)"
        parts = []
        n_rows = summary.get("n_rows")
        n_cols = summary.get("n_cols")
        if n_rows is not None and n_cols is not None:
            parts.append(f"- {n_rows} rows x {n_cols} columns")
        columns = summary.get("columns")
        if columns:
            parts.append(f"- Columns: {', '.join(str(c) for c in columns[:30])}")
        group_col = summary.get("group_column")
        if group_col:
            parts.append(f"- Group column: {group_col}")
        gvc = summary.get("group_value_counts")
        if gvc:
            parts.append(f"- Group sizes: {json.dumps(gvc, ensure_ascii=False)[:300]}")
        return "\n".join(parts) if parts else "(no dataset summary provided)"

    def _parse(self, response: str) -> dict[str, Any]:
        result = parse_json_response(response)
        if result is not None and isinstance(result, dict):
            return result
        logger.warning("JSON parse failed for methods response; using raw text")
        return {}


# CLI 진입점
if __name__ == "__main__":
    MethodsAgent.cli_main()

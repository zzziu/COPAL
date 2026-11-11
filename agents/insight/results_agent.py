"""Results_Agent — COPAL Insight 논문 Results 섹션 작성 (LLM 서술 fast/4B + 실제 실행).

숫자 사실성이 핵심:
  (a) CodingAgent._generate_code로 분석/차트 R·Python 코드를 생성하고
      code_executor.execute_code 샌드박스에서 실제로 실행한다.
  (b) 실행이 성공하면 그 stdout(실제 계산된 숫자)만 프롬프트에 넣고, fast(4B)가
      "모든 수치는 이 stdout 값만 사용, 창작 금지" 규칙 아래 Results 서술을 쓴다.

부분 실패 허용: 샌드박스가 error/blocked/timeout이면 차트 없이 status="partial"로
진행하고 실패 사유를 reasoning에 남긴다. 파이프라인 전체를 죽이지 않는다.

이 에이전트가 실제 분석을 담당하므로 서술용 LLM은 fast(4B)로 충분하다.
"""
import asyncio
import base64
import json
import threading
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
from agents.core.coding_agent import CodingAgent
from gateway.code_executor import execute_code


# === Input/Output Schemas ===

class ResultsInput(BaseModel):
    """Results_Agent 입력 스키마 (실값은 AgentInput.parameters로 전달)."""

    context_schema: dict[str, Any] = Field(
        default_factory=dict, description="확정된 Context Schema"
    )
    analysis_summary: dict[str, Any] = Field(
        default_factory=dict,
        description="table_analyzer.analyze_table() 반환 dict (head_str 포함)",
    )
    analysis_intent: str = Field(
        "", description="이 테이블로 수행할 분석/시각화 의도 (없으면 context로 구성)"
    )
    table_csv_path: str | None = Field(
        None,
        description=(
            "업로드된 실제 전체 테이블의 CSV 경로 (/insight/upload에서 영속화됨). "
            "있으면 sandbox에 실제 데이터로 주입해 진짜 분석을 수행하고, 없으면 "
            "(구버전 세션 등) placeholder 데이터 기반 데모 코드로 폴백한다."
        ),
    )


class ResultsOutput(FlexibleModel):
    """Results_Agent 출력 스키마"""

    results_text: str = Field("", description="영문 Results 섹션 본문 (stdout 수치만 인용)")
    chart_png_b64: str | None = Field(
        None, description="생성된 차트 PNG의 base64 (없으면 None)"
    )
    stats_used: list[str] = Field(
        default_factory=list, description="본문에서 인용한 통계/수치 목록"
    )
    sandbox_status: str = Field(
        "", description="샌드박스 실행 상태 (success/error/blocked/timeout/skipped)"
    )
    analysis_code: str = Field(
        "", description="실제 실행된 분석 코드 (Methods_Agent에 재사용)"
    )
    code_language: str = Field("r", description="분석 코드 언어 (r/python)")


# === Prompt ===

RESULTS_PROMPT = """You are writing the RESULTS section (in ENGLISH) of a molecular biology /
bioinformatics research article.

## Research Context
{context_block}

## Analysis that was executed
The following code was run in a sandbox and produced the console output below.
```{code_lang}
{analysis_code}
```

## ACTUAL console output — the ONLY source of numbers you may report
stdout:
```
{stdout}
```
stderr (R's `message()`/`warning()` also land here — this can legitimately
contain real computed statistics the script printed via message() instead of
cat()/print(); IGNORE package-loading noise like "Loading required package: ...",
"Attaching package: ...", "The following object(s) is/are masked from ..."):
```
{stderr}
```

## STRICT RULES (violation = failure)
- Report ONLY numbers that literally appear in stdout or stderr above (excluding package
  loading/attaching noise). If a value is not in either stream, DO NOT state it. NEVER invent
  counts, p-values, fold-changes, or percentages.
- Describe what was found in objective past tense (e.g., "A total of N genes were ...").
- If a chart was produced, refer to it as "(Figure 1)" once where appropriate.
- Do NOT interpret biological meaning (that belongs in Discussion) and do NOT restate methods.
- 1-3 concise paragraphs. Plain prose, NO markdown headers.

Return JSON only:
{{"results_text": "the Results section text",
  "stats_used": ["each concrete number/statistic you cited, as a short string"]}}
"""


@ToolRegistry.register
class ResultsAgent(BaseAgent):
    """CodingAgent+샌드박스로 실제 분석을 실행하고, stdout 수치만으로 Results를 서술.

    - 분석: CodingAgent._generate_code → code_executor.execute_code (실제 실행)
    - 서술: fast(gemma3 4B), stdout 값만 사용 (창작 금지)
    - 샌드박스 실패 시 status="partial"
    """

    agent_name: ClassVar[str] = "Results_Agent"
    description: ClassVar[str] = "분석 코드를 실제 실행하고 그 결과 수치로 영문 논문 Results 섹션을 작성합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "insight"
    tags: ClassVar[list[str]] = ["insight", "results", "sandbox", "paper", "writing"]

    llm_model_type: ClassVar[str] = "fast"

    input_schema: ClassVar = ResultsInput
    output_schema: ClassVar = ResultsOutput

    SANDBOX_TIMEOUT: ClassVar[int] = 30

    async def run(self, input: AgentInput) -> AgentOutput:
        params = input.parameters or {}
        context_schema = params.get("context_schema") or input.context.get("context_schema") or {}
        analysis_summary = params.get("analysis_summary") or input.context.get("analysis_summary") or {}
        analysis_intent = (
            params.get("analysis_intent")
            or input.context.get("analysis_intent")
            or self._derive_intent(context_schema)
        )
        table_csv_path = params.get("table_csv_path") or input.context.get("table_csv_path")

        logger.info("Results section: generating + executing analysis code")

        # 업로드된 실제 전체 테이블을 읽어 sandbox에 진짜 데이터로 주입한다.
        # 이게 없으면(구버전 세션, 영속화 실패 등) 기존처럼 head_str 미리보기만
        # 넘기는 placeholder 코드 데모 경로로 안전하게 폴백한다 — 파이프라인은
        # 절대 죽지 않지만, 이 경우 수치는 실제 데이터 기반이 아님을 reasoning에
        # 명시한다.
        real_data_bytes: bytes | None = None
        real_data_filename = "data.csv"
        if table_csv_path:
            try:
                with open(table_csv_path, "rb") as f:
                    real_data_bytes = f.read()
            except OSError as e:
                logger.warning(
                    f"Could not read persisted table at {table_csv_path}: {e}"
                )
        else:
            logger.warning(
                "No table_csv_path provided — Results_Agent will fall back to "
                "placeholder-data demo code (no real analysis)."
            )

        coding_agent = CodingAgent()
        cancel_event = threading.Event()
        try:
            # === Phase (a): generate + execute analysis code ===
            await self.emit_progress(
                "Generating analysis code (CodingAgent)...",
                {"phase": "codegen", "intent": analysis_intent[:80]},
            )

            head_str = analysis_summary.get("head_str", "") or ""
            code_context = self._build_code_context(context_schema, analysis_summary)
            coding_query = self._build_coding_query(analysis_intent)

            coding_out = await coding_agent._generate_code(
                query=coding_query,
                context=code_context,
                lang="en",
                data_paste=head_str,
                use_real_data=real_data_bytes is not None,
                real_data_filename=real_data_filename,
            )

            code = (coding_out.code or "").strip()
            code_lang = coding_out.language or "r"

            if not code or coding_out.mode != "code":
                # CodingAgent가 코드 대신 clarification을 반환 — 실행할 코드 없음.
                logger.warning("CodingAgent did not return runnable code")
                return await self._partial_no_execution(
                    context_schema, analysis_intent,
                    reason="분석 코드를 생성하지 못했습니다 (데이터 구조 모호).",
                    code="", code_lang=code_lang, sandbox_status="skipped",
                )

            await self.emit_progress(
                f"Executing {code_lang.upper()} analysis in sandbox...",
                {"phase": "sandbox", "language": code_lang},
            )

            # execute_code 는 동기(subprocess 대기, 최대 SANDBOX_TIMEOUT + scope 탐침 15초)라
            # 워커 스레드에서 돌린다 — 이벤트 루프를 잡고 있으면 그동안 게이트웨이의 다른 요청이
            # 모두 멈춘다. 취소(POST /cancel)는 cancel_event 로 전달한다: 샌드박스 감시 루프가
            # 이벤트를 보고 자기 스레드에서 프로세스 그룹을 죽인다. 여기서 직접 죽이지 않는다.
            try:
                exec_result = await asyncio.to_thread(
                    execute_code,
                    code, language=code_lang, timeout=self.SANDBOX_TIMEOUT,
                    input_files=(
                        {real_data_filename: real_data_bytes}
                        if real_data_bytes is not None else None
                    ),
                    # This code was generated by Coding_Agent from our own prompt and
                    # is executed without ever being handed to the user for editing,
                    # so it stays enabled in global deployments (see code_executor
                    # Layer 0). Builder's user-editable "Run Preview" does not.
                    origin="internal",
                    cancel_event=cancel_event,
                )
            except asyncio.CancelledError:
                cancel_event.set()  # 스레드를 다시 기다리지 않는다(두 번째 취소가 종료를 막는다)
                raise

            sandbox_status = exec_result.get("status", "error")
            stdout = exec_result.get("stdout", "") or ""
            stderr = exec_result.get("stderr", "") or ""
            outputs = exec_result.get("outputs", {}) or {}

            # === partial path: sandbox failed ===
            if sandbox_status != "success":
                fail_detail = (
                    exec_result.get("message")
                    or (stderr[:400] if stderr else "unknown error")
                )
                logger.warning(f"Sandbox {sandbox_status}: {fail_detail}")
                return await self._partial_no_execution(
                    context_schema, analysis_intent,
                    reason=f"샌드박스 실행 {sandbox_status}: {fail_detail}",
                    code=code, code_lang=code_lang, sandbox_status=sandbox_status,
                )

            # === Phase (b): narrate Results from stdout only ===
            chart_png_b64 = self._extract_chart(outputs)

            await self.emit_progress(
                "Writing Results section from sandbox output...",
                {"phase": "narrate", "has_chart": chart_png_b64 is not None},
            )

            narration = await self._narrate_results(
                context_schema, code, code_lang, stdout, stderr
            )
            results_text = narration.get("results_text", "").strip()
            if not results_text:
                results_text = self._fallback_results_text(stdout, stderr)
            stats_used = self._sanitize_stats(narration.get("stats_used", []))

            await self.emit_progress(
                f"Results complete ({len(results_text)} chars, "
                f"chart={'yes' if chart_png_b64 else 'no'})",
                {"phase": "complete"},
            )

            output_data = ResultsOutput(
                results_text=results_text,
                chart_png_b64=chart_png_b64,
                stats_used=stats_used,
                sandbox_status=sandbox_status,
                analysis_code=code,
                code_language=code_lang,
            )

            data_source_note = (
                "실제 업로드 데이터" if real_data_bytes is not None
                else "placeholder 데이터 — 실제 업로드 테이블을 찾지 못해 수치가 실제 데이터 기반이 아님"
            )
            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"Results 생성 완료 ({len(results_text)} chars, "
                    f"샌드박스 성공, 차트 {'있음' if chart_png_b64 else '없음'}, "
                    f"{data_source_note})",
                    f"Results written ({len(results_text)} chars, sandbox ok, "
                    f"chart {'included' if chart_png_b64 else 'none'}, {data_source_note})",
                ),
                next_suggested_agents=["Methods_Agent", "Discussion_Agent"],
                metadata={
                    "sandbox_status": sandbox_status,
                    "has_chart": chart_png_b64 is not None,
                    "html_count": len(outputs.get("html", [])),
                    "execution_time": exec_result.get("execution_time"),
                    "isolation_gaps": exec_result.get("isolation_gaps", []),
                    "used_real_data": real_data_bytes is not None,
                },
            )

        except Exception as e:
            logger.error(f"Results generation failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"Results 생성 실패: {str(e)}",
            )
        finally:
            # 모든 경로(성공·부분·예외·취소)에서 한 번. CancelledError 는 BaseException 이라
            # 위 except 를 지나치므로 finally 가 아니면 취소 때 LLM 클라이언트가 샌다.
            try:
                await coding_agent.close()
            except Exception as e:
                logger.debug(f"coding_agent.close() failed: {e}")

    # === Phase (b) helpers ===

    async def _narrate_results(
        self, context_schema: dict[str, Any], code: str, code_lang: str,
        stdout: str, stderr: str = "",
    ) -> dict[str, Any]:
        prompt = RESULTS_PROMPT.format(
            context_block=self._format_context(context_schema),
            code_lang=code_lang,
            analysis_code=code[:3000],
            stdout=(stdout or "(no stdout output)")[:3000],
            stderr=(stderr or "(no stderr output)")[:2000],
        )
        try:
            llm_client = await self.get_llm_client()
            response = await llm_client.generate(prompt=prompt, temperature=0.2)
            data = parse_json_response(response)
            if isinstance(data, dict):
                return data
            return {"results_text": response.strip(), "stats_used": []}
        except Exception as e:
            logger.warning(f"Results narration failed: {e}")
            return {}

    async def _partial_no_execution(
        self, context_schema: dict[str, Any], analysis_intent: str,
        reason: str, code: str, code_lang: str, sandbox_status: str,
    ) -> AgentOutput:
        """샌드박스 실패/미실행 시 차트 없이 partial Results 반환.

        전체 파이프라인이 계속 진행될 수 있도록 status="partial"로 최소한의
        서술을 만든다. 없는 수치는 만들지 않는다 (정성적 서술만).
        """
        results_text = (
            f"The planned analysis for '{analysis_intent}' could not be executed in the "
            f"sandbox ({sandbox_status}); quantitative results are therefore unavailable in "
            f"this draft and require re-running the analysis locally. No numerical values are "
            f"reported here to avoid fabrication."
        )
        output_data = ResultsOutput(
            results_text=results_text,
            chart_png_b64=None,
            stats_used=[],
            sandbox_status=sandbox_status,
            analysis_code=code,
            code_language=code_lang,
        )
        await self.emit_progress(
            f"Results partial (no execution): {reason[:80]}",
            {"phase": "complete", "sandbox_status": sandbox_status},
        )
        return AgentOutput(
            agent_name=self.agent_name,
            status="partial",
            result=output_data.model_dump(),
            reasoning=self.tr(f"Results 부분 생성 (차트/수치 없음) — {reason}",
                              f"Results partially written (no chart or numbers) — {reason}"),
            next_suggested_agents=["Methods_Agent", "Discussion_Agent"],
            metadata={"sandbox_status": sandbox_status, "has_chart": False},
        )

    def _extract_chart(self, outputs: dict[str, Any]) -> str | None:
        """outputs['png'][0] (bytes) → base64 ascii 문자열. 없으면 None."""
        pngs = outputs.get("png") or []
        if not pngs:
            return None
        first = pngs[0]
        try:
            if isinstance(first, str):
                first = first.encode("latin-1")
            return base64.b64encode(first).decode("ascii")
        except Exception as e:
            logger.warning(f"Chart b64 encode failed: {e}")
            return None

    # === input construction helpers ===

    def _derive_intent(self, context_schema: dict[str, Any]) -> str:
        """analysis_intent 미지정 시 context로 분석 의도 구성."""
        for field in ("analysis_intent", "analysis_goal", "objective", "hypothesis"):
            val = context_schema.get(field)
            if isinstance(val, str) and val.strip():
                return val.strip()
        study_type = context_schema.get("study_type") or ""
        return f"Summarize and visualize the result table for a {study_type} study".strip()

    def _build_coding_query(self, analysis_intent: str) -> str:
        """CodingAgent에 넘길 코딩 요청. 정적 PNG 차트를 명시적으로 요구한다
        (논문 PDF 임베딩에는 PNG가 필요하므로 — CodingAgent는 명시 요청 시에만 PNG).
        """
        return (
            f"{analysis_intent}. "
            "Summarize the pasted result table and produce ONE publication-quality "
            "static PNG chart saved to disk. Print the key summary statistics "
            "(counts, thresholds, top values) to stdout so they can be reported."
        )

    def _build_code_context(
        self, context_schema: dict[str, Any], analysis_summary: dict[str, Any]
    ) -> dict[str, Any]:
        """CodingAgent._generate_code가 이해하는 context dict 구성."""
        ctx: dict[str, Any] = {}
        columns = analysis_summary.get("columns")
        if columns:
            ctx["columns"] = columns
        # 파일 형식 힌트 (CSV 가정)
        ctx["data_format"] = "CSV"
        thresholds = context_schema.get("significance") or context_schema.get("thresholds")
        if thresholds:
            ctx["thresholds"] = thresholds
        return ctx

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

    def _sanitize_stats(self, stats: Any) -> list[str]:
        result: list[str] = []
        if isinstance(stats, list):
            for s in stats:
                if s is None:
                    continue
                text = str(s).strip()
                if text and text not in result:
                    result.append(text)
        elif isinstance(stats, str) and stats.strip():
            result.append(stats.strip())
        return result

    def _fallback_results_text(self, stdout: str, stderr: str = "") -> str:
        # Prefer stdout; if the script only logged via message()/warning() (R),
        # those numbers still exist in stderr — better to surface them than
        # report "(no output captured)" when real output exists.
        snippet = (stdout or "").strip()[:500] or (stderr or "").strip()[:500]
        return (
            "The analysis executed successfully. Key console output: "
            + (snippet if snippet else "(no output captured).")
        )


# CLI 진입점
if __name__ == "__main__":
    ResultsAgent.cli_main()

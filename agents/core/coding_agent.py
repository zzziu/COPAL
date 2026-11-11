"""Coding Agent - Qwen3-Coder based R/Python code generation"""
import json
import re
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel


# === Input/Output Schemas ===

class CodingInput(BaseModel):
    """Coding_Agent 입력 스키마"""

    query: str = Field(..., description="User code request")
    mode: str = Field("auto", description="auto | analyze | question | generate")
    context: dict = Field(default_factory=dict, description="Conversation context")


class CodingOutput(FlexibleModel):
    """Coding_Agent 출력 스키마"""

    mode: str = Field(..., description="analysis | question | code | guidance")
    level: str | None = Field(None, description="level1 | level2 | level3")
    code: str = Field("", description="Generated code")
    language: str = Field("r", description="r | python")
    description: str = Field("", description="Code explanation")
    usage: str = Field("", description="Usage instructions")
    next_question: str | None = Field(None, description="Next question to ask")
    guidance: str = Field("", description="External tool recommendation (level1/2)")


# === Level 1/2 Response Templates ===

LEVEL1_GUIDANCE_KO = """이 작업은 COPAL Builder의 범위를 벗어납니다.
대용량 데이터는 전용 파이프라인을 사용하세요:

{tool_recommendation}

예시 명령:
```
{example_command}
```

참고: {reference_link}"""

LEVEL1_GUIDANCE_EN = """This task is beyond COPAL Builder's scope.
Use dedicated pipelines for large-scale data:

{tool_recommendation}

Example command:
```
{example_command}
```

Reference: {reference_link}"""

LEVEL2_GUIDANCE_KO = """이 분석은 표준 워크플로우를 권장합니다:

{workflow_recommendation}

권장 도구:
{tools}

참고: {reference_link}"""

LEVEL2_GUIDANCE_EN = """This analysis benefits from standard workflows:

{workflow_recommendation}

Recommended tools:
{tools}

Reference: {reference_link}"""


# === Agent ===

@ToolRegistry.register
class CodingAgent(BaseAgent):
    """R/Python code generator using Qwen3-Coder for bioinformatics snippets.

    Level classification:
    - level1: Out-of-scope (large-scale FASTQ/BAM/whole-genome) — guidance only
    - level2: Standard workflow (nf-core, Snakemake) — workflow recommendation
    - level3: In-scope simple snippet (DEG, volcano plot, PCA) — code generation
    """

    agent_name: ClassVar[str] = "Coding_Agent"
    description: ClassVar[str] = "Generate R/Python code for bioinformatics (Qwen3-Coder)"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["coding", "r", "python", "qwen"]
    llm_model_type: ClassVar[str] = "coding"
    # 코드·설명 언어를 lang 으로 직접 다룬다(Builder).
    follow_response_lang: ClassVar[bool] = False

    # 언어 판정 키워드. 목록이 두 벌이면 반드시 어긋난다 — 실제로 플랜
    # 카드를 만드는 쪽에만 한글이 있고 코드를 생성하는 쪽에는 없어서,
    # "파이썬으로 volcano plot 그려줘" 가 플랜에는 PYTHON 으로 뜨고
    # 사용자가 승인한 뒤 R 코드가 나왔다. 한 곳에서만 센다.
    PYTHON_HINTS: ClassVar[tuple[str, ...]] = (
        "python", "pandas", "scanpy", "matplotlib", "seaborn",
        "파이썬", "파이선",
    )

    input_schema: ClassVar = CodingInput
    output_schema: ClassVar = CodingOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        query = input.query
        params = input.parameters or {}
        mode = params.get("mode", "auto")
        context = params.get("context", {})
        lang = params.get("lang", "ko")
        data_paste = (params.get("data_paste") or "").strip()
        has_paste = bool(data_paste)
        last_code = (params.get("last_code") or "").strip()
        last_lang = params.get("last_lang", "r")
        # Plan mode: Builder presents a plan and waits for user approval.
        pending_plan = (params.get("pending_plan") or "").strip()
        # Latest single user message (not the cumulative composite). Used for
        # plan-approval classification — passing the whole conversation made
        # the LLM second-guess clear "네" / "yes" replies.
        latest_user_text = (params.get("latest_user_text") or query).strip()
        is_followup = bool(last_code) and mode == "question"

        try:
            # If a plan is pending approval, route through plan-approval handler.
            if pending_plan and not last_code:
                result = await self._handle_plan_approval(
                    latest_user_text, pending_plan, context, data_paste, lang,
                    original_query=query,
                )
                return self._make_output(result, "Plan approval handled")

            if is_followup:
                result = await self._handle_followup(
                    query, last_code, last_lang, lang
                )
                return self._make_output(result, "Follow-up turn classified")

            if mode in ("auto", "analyze"):
                level = await self._analyze_query_level(query)

                if level == "level1":
                    guidance = await self._generate_level1_guidance(query, lang)
                    return self._make_output(
                        CodingOutput(
                            mode="guidance", level=level, guidance=guidance
                        ),
                        "Level 1 query - external pipeline guidance",
                    )

                if level == "level2":
                    guidance = await self._generate_level2_guidance(query, lang)
                    return self._make_output(
                        CodingOutput(
                            mode="guidance", level=level, guidance=guidance
                        ),
                        "Level 2 query - standard workflow recommended",
                    )

                # Level 3: query-aware dialogue + plan mode flow
                return await self._level3_flow(
                    query, context, data_paste, has_paste, lang
                )

            elif mode == "question":
                # User is responding to a previous question. Whatever they
                # answered (column names, "use defaults", "표준 가정으로 진행",
                # or even something off-topic) — proceed to the plan stage.
                # Asking the same question again leads to infinite loops.
                return await self._level3_continuation(
                    query, context, data_paste, has_paste, lang
                )

            elif mode == "generate":
                result = await self._generate_code(query, context, lang, data_paste)
                return self._make_output(result, "Code generated (forced)")

            else:
                return AgentOutput(
                    agent_name=self.agent_name,
                    status="error",
                    result=None,
                    reasoning=f"Unknown mode: {mode}",
                )

        except Exception as e:
            logger.error(f"Coding agent error: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"Code generation failed: {e}",
            )

    # === Helper Methods ===

    async def _analyze_query_level(self, query: str) -> str:
        """Classify query into level1/level2/level3 (keyword heuristic).

        Short acronyms (bam/sam/bcl/gwas) use word-boundary regex to avoid
        false positives like "sample" matching "sam".
        """
        q_lower = query.lower()

        # Level 1: Large-scale, out-of-scope
        # Whole-word tokens (word-boundary matching)
        level1_tokens = [
            r"\bfastq\b", r"\bbam\b", r"\bsam\b", r"\bbcl\b", r"\bgwas\b",
            r"\bassembly\b",
        ]
        level1_phrases = [
            "genome alignment", "whole genome", "variant calling",
            "서열 정렬", "전체 게놈", "대용량 시퀀싱",
            "정렬 파이프라인", "게놈 어셈블리",
        ]
        if any(re.search(pat, q_lower) for pat in level1_tokens) or any(
            p in q_lower for p in level1_phrases
        ):
            return "level1"

        # Level 2: Standard workflow
        level2_kw = [
            "nf-core", "snakemake", "nextflow", "galaxy", "pipeline",
            "수백 샘플", "배치 처리", "batch processing", "workflow manager",
        ]
        if any(kw in q_lower for kw in level2_kw):
            return "level2"

        # Default: Level 3 (simple analysis/visualization)
        return "level3"

    def _requires_data_structure(self, query: str) -> bool:
        """Check if query needs data structure info."""
        q_lower = query.lower()
        data_dependent = [
            "deg", "volcano", "heatmap", "pca", "survival", "kaplan",
            "boxplot", "scatter", "correlation", "차등발현", "히트맵",
            "생존", "상관", "박스플롯",
        ]
        return any(kw in q_lower for kw in data_dependent)

    def _has_sufficient_context(self, context: dict) -> bool:
        """Check if we have enough info to generate code."""
        required = ["data_format", "columns"]
        return all(context.get(k) for k in required)

    async def _level3_flow(
        self, query: str, context: dict, data_paste: str, has_paste: bool, lang: str,
    ) -> AgentOutput:
        """Level-3 FIRST-TURN flow: ask once if needed, otherwise plan.

        Only called on the very first turn (mode='auto'). Subsequent turns
        with the user's answer route through _level3_continuation, which
        always proceeds to plan to avoid infinite question loops.
        """
        analysis = await self._analyze_query_requirements(query, lang)
        task_summary = analysis.get("task_summary", "")
        required_inputs = analysis.get("required_inputs", [])
        data_dependent = analysis.get("data_dependent", True)

        # Already have columns from a prior turn (rare on first call but possible
        # if Streamlit pre-populated context) — skip the question.
        already_have_columns = bool(context.get("columns"))

        # If task is data-independent OR user already pasted data OR columns
        # are known — go straight to the plan.
        if not data_dependent or has_paste or already_have_columns:
            plan_text = await self._generate_plan(
                query, context, data_paste, lang, task_summary, required_inputs
            )
            return self._make_output(
                CodingOutput(
                    mode="plan", level="level3", language=self._detect_language(query), guidance=plan_text,
                ),
                "Plan presented; awaiting user approval",
            )

        # Data-dependent task without a paste — ask the targeted question (once).
        next_q = self._compose_query_aware_question(
            task_summary, required_inputs, lang
        )
        if next_q:
            return self._make_output(
                CodingOutput(
                    mode="question", level="level3", next_question=next_q,
                ),
                "Asked query-specific data question",
            )

        # Fallback: nothing to ask, produce a plan
        plan_text = await self._generate_plan(
            query, context, data_paste, lang, task_summary, required_inputs
        )
        return self._make_output(
            CodingOutput(
                mode="plan", level="level3", language=self._detect_language(query), guidance=plan_text,
            ),
            "Plan presented (fallback)",
        )

    async def _level3_continuation(
        self, query: str, context: dict, data_paste: str, has_paste: bool, lang: str,
    ) -> AgentOutput:
        """Level-3 CONTINUATION flow: user has answered the prior question.

        Whatever they said (column names, 'use defaults', '표준 가정', or even
        something off-topic) — proceed straight to the plan. Re-asking the
        same question creates the dialogue loop the user reported.

        The user's answer is part of the composite query passed in here, so the
        plan generator's LLM sees it and can use the column names if provided
        or fall back to standard DESeq2-style assumptions if not.
        """
        analysis = await self._analyze_query_requirements(query, lang)
        plan_text = await self._generate_plan(
            query, context, data_paste, lang,
            analysis.get("task_summary", ""),
            analysis.get("required_inputs", []),
        )
        return self._make_output(
            CodingOutput(
                mode="plan", level="level3", language=self._detect_language(query), guidance=plan_text,
            ),
            "Plan presented after dialogue answer (no re-asking)",
        )

    async def _analyze_query_requirements(
        self, query: str, lang: str,
    ) -> dict:
        """Use LLM to identify the actual data inputs the query needs.

        Returns a dict with:
          task_summary: 1-line summary of what the user wants
          required_inputs: list of {name, role, examples} per column needed
          data_dependent: bool — False for tasks like "basic t-test code"
        """
        prompt = f"""User query: {query}

Identify what data inputs this bioinformatics code task actually needs.
Return JSON only:
{{
  "task_summary": "1-line summary of the task",
  "data_dependent": true/false,
  "required_inputs": [
    {{"role": "x-axis / fold-change / etc", "examples": ["log2FoldChange", "logFC"], "description": "..."}}
  ]
}}

Rules:
- data_dependent=false when the user explicitly asks for a SKELETON / TEMPLATE /
  EXAMPLE / DEMO / BASIC / TUTORIAL code. Trigger phrases include:
    Korean: "기본 코드", "기본 사용법", "예시 코드", "샘플 코드",
            "스켈레톤", "튜토리얼", "보여줘" (in the sense of "show me how"),
            "어떻게 쓰는지", "사용법"
    English: "basic code", "skeleton", "example", "demo", "tutorial",
             "show me how", "boilerplate", "starter"
  Even tasks like t-test/heatmap that normally need data become data_dependent=false
  when the user's intent is clearly to see a generic example.
- data_dependent=true ONLY when the user wants to analyse THEIR data and
  hasn't requested a generic skeleton.
- For volcano plot: required_inputs = [fold-change column, p-value column,
  optional gene-id column].
- For heatmap: required_inputs = [matrix or long-format with row=gene, col=sample,
  value=expression].
- For PCA: required_inputs = [sample-by-feature matrix, optional group label].
- For survival/Kaplan-Meier: required_inputs = [time, event/status, optional group].
- For boxplot/scatter: required_inputs = [x variable, y variable, optional group].
- DO NOT inject "padj" or "log2FoldChange" into tasks where they aren't needed
  (e.g. a generic histogram of expression values doesn't need padj).
- Keep required_inputs minimal — only what the visualization or test needs.
- description in {'Korean' if lang == 'ko' else 'English'}.

JSON only, no markdown."""

        try:
            llm = await self.get_llm_client()
            response = await llm.generate(prompt=prompt, temperature=0.2)
            data = self._extract_json(response) or {}
        except Exception as e:
            logger.warning(f"Query requirements analysis failed: {e}")
            data = {}

        if not isinstance(data, dict):
            data = {}
        data.setdefault("task_summary", query[:120])
        data.setdefault("data_dependent", True)
        data.setdefault("required_inputs", [])
        return data

    def _compose_query_aware_question(
        self, task_summary: str, required_inputs: list, lang: str,
    ) -> str:
        """Build a single targeted question listing only the columns this task needs."""
        if not required_inputs:
            return (
                "어떤 데이터를 사용하시나요? 컬럼 이름 몇 개를 알려주세요."
                if lang == "ko"
                else "What data are you using? Please share a few column names."
            )

        roles = []
        for inp in required_inputs[:5]:
            if not isinstance(inp, dict):
                continue
            role = str(inp.get("role", "")).strip()
            examples = inp.get("examples") or []
            if isinstance(examples, list) and examples:
                ex = ", ".join(str(e) for e in examples[:3])
                roles.append(f"{role} (예: {ex})" if lang == "ko" else f"{role} (e.g. {ex})")
            elif role:
                roles.append(role)

        if not roles:
            return (
                "필요한 컬럼 이름을 알려주세요."
                if lang == "ko"
                else "Please share the column names."
            )

        joined = ", ".join(roles)
        if lang == "ko":
            return (
                f"이 분석에는 {len(required_inputs)}개의 컬럼이 필요합니다: {joined}. "
                "사용하시는 데이터의 실제 컬럼 이름을 알려주시거나, 데이터 붙여넣기 패널에 "
                "헤더 + 샘플 몇 줄을 붙여넣어 주세요. 아니면 \"표준 가정으로 진행\"이라고 답해주세요."
            )
        return (
            f"This task needs {len(required_inputs)} column(s): {joined}. "
            "Tell me your actual column names, or paste header + a few sample rows "
            "in the Data Paste panel. Or reply \"use standard assumptions\" to proceed."
        )

    async def _generate_plan(
        self, query: str, context: dict, data_paste: str, lang: str,
        task_summary: str, required_inputs: list,
    ) -> str:
        """Produce a brief implementation plan as plain text awaiting user approval."""
        ctx_parts = []
        if data_paste:
            preview = "\n".join(data_paste.splitlines()[:5])
            ctx_parts.append(
                f"User pasted data sample:\n```\n{preview}\n```"
            )
        if context.get("columns"):
            ctx_parts.append(f"Known columns: {context['columns']}")
        ctx_str = "\n".join(ctx_parts) if ctx_parts else "(no specific data info)"

        target_lang = self._detect_language(query)

        prompt = f"""User wants: {query}
Task summary: {task_summary}
Context:
{ctx_str}
Target language: {target_lang.upper()}

Write a SHORT implementation plan ({'in Korean' if lang == 'ko' else 'in English'})
covering:
- Libraries to use (1 line)
- Approach (2-4 bullet points)
- Output format (chart type / file)
- Any assumptions you will make

Keep total under 12 lines. End with: 'Please approve to proceed, or tell me what to change.'
Plain text only — NO markdown headers, NO code blocks. Just bullet points."""

        try:
            llm = await self.get_llm_client()
            response = await llm.generate(prompt=prompt, temperature=0.3)
            return response.strip()
        except Exception as e:
            logger.warning(f"Plan generation failed: {e}")
            return (
                f"계획: {task_summary or query} 코드를 생성하겠습니다. 진행할까요?"
                if lang == "ko"
                else f"Plan: I'll generate {target_lang.upper()} code for "
                f"{task_summary or query}. Proceed?"
            )

    # Fast-path approval keywords — bypass LLM for unambiguous cases
    _APPROVAL_TOKENS = frozenset({
        # Korean
        "네", "예", "응", "어", "오", "넵", "넹",
        "진행", "진행해", "진행해줘", "진행하자", "진행합시다",
        "그래", "그래요", "그렇게", "그렇게해", "좋아", "좋아요", "좋습니다",
        "알겠어", "알겠어요", "알겠습니다", "알았어", "알았어요",
        "ok", "okay", "오케이", "오키", "콜", "고", "고고",
        "동의", "찬성", "맞아", "맞아요",
        # English
        "yes", "y", "yeah", "yep", "yup", "sure", "proceed", "go",
        "ok", "okay", "alright", "fine", "agreed", "approved",
        "do it", "go ahead", "let's go", "lgtm", "looks good",
    })

    def _is_obvious_approval(self, text: str) -> bool:
        """Heuristic fast-path: clear approval phrases bypass the LLM call."""
        if not text:
            return False
        # Strip punctuation/whitespace, lowercase
        t = text.strip().lower()
        for ch in ".!?。!?,, \"'":
            t = t.replace(ch, "")
        if not t:
            return False
        if t in self._APPROVAL_TOKENS:
            return True
        # Compact (remove all spaces) — handles "go ahead" / "okay 진행"
        compact = t.replace(" ", "")
        return compact in self._APPROVAL_TOKENS

    async def _revise_plan(
        self, prev_plan: str, feedback: str, original_query: str, lang: str,
    ) -> str:
        """Produce a revised plan that EXPLICITLY incorporates user feedback.

        Used when the user's reply to a plan is a revision request. We
        explicitly anchor on the previous plan and the requested change so
        the LLM cannot just repeat the original text.
        """
        # 이전 계획의 언어를 따라 쓰는 경향이 있다 — 한국어가 섞인 계획에 영어로
        # 수정을 요청해도 한국어로 답했다(tests/test_builder_50_scenarios.py R06,
        # 8회 중 8회). 언어 지시를 맨 앞과 맨 끝에 두고, 이전 계획의 언어는
        # 따르지 말라고 못 박는다.
        reply_lang = "Korean" if lang == "ko" else "English"
        prompt = f"""Write your entire answer in {reply_lang}, even if the previous plan
below is written in another language — translate its content into {reply_lang}.

You proposed the following plan to a user:
=== PREVIOUS PLAN ===
{prev_plan[:1500]}
=== END PREVIOUS PLAN ===

The user has requested this SPECIFIC CHANGE: {feedback}

Your task: produce a NEW plan that incorporates the user's requested change.
The new plan MUST be DIFFERENT from the previous plan in a way that reflects
the change. If you produce text identical or near-identical to the previous
plan, you have failed the task.

Concrete examples of how to incorporate changes:
- If user said "also add a histogram" → the new plan must contain a bullet
  point that mentions a histogram (e.g. "additionally generate histogram
  of p-value distribution")
- If user said "change title to X" → the new plan must mention "title: X"
- If user said "use python instead" → the new plan must list Python
  libraries (pandas, matplotlib) instead of R libraries

Format constraints:
- Compact bullet list — libraries, approach, output format, assumptions
- Total under 14 lines
- End with: 'Please approve to proceed, or tell me what to change.'
- Plain text — NO markdown headers, NO code fences
- Reply in {reply_lang} only; do not copy the previous plan's language

Now produce the revised plan in {reply_lang}:"""

        try:
            llm = await self.get_llm_client()
            response = await llm.generate(prompt=prompt, temperature=0.6)
            new_plan = response.strip()
            # Sanity check: if LLM returned the same plan verbatim, prepend a
            # change marker so at least the user sees the requested feedback.
            if new_plan == prev_plan.strip() or len(new_plan) < 30:
                marker = (
                    f"수정 사항 반영: {feedback}\n\n"
                    if lang == "ko"
                    else f"With change: {feedback}\n\n"
                )
                return marker + prev_plan
            return new_plan
        except Exception as e:
            logger.warning(f"Plan revision failed: {e}")
            note = (
                f"수정 사항 반영: {feedback}\n\n"
                if lang == "ko"
                else f"With change: {feedback}\n\n"
            )
            return note + prev_plan

    async def _handle_plan_approval(
        self, latest_text: str, pending_plan: str, context: dict,
        data_paste: str, lang: str, original_query: str = "",
    ) -> CodingOutput:
        """User has been shown a plan and now responds. Classify and act.

        Outcomes:
          approve  → generate code (using original_query for full task context)
          revise   → produce a new plan with the user's feedback
          question → answer briefly, keep plan pending (mode=plan, same plan)
          unclear  → re-ask for explicit approval

        Args:
            latest_text: ONLY the user's most recent reply (not cumulative
                composite). Used for classification so the LLM doesn't get
                confused by the rest of the conversation.
            original_query: the cumulative task description used for code
                generation when the user approves.
        """
        # Fast path: obvious approvals bypass the LLM
        if self._is_obvious_approval(latest_text):
            return await self._generate_code(
                original_query or latest_text, context, lang, data_paste
            )

        prompt = f"""You showed the user this plan:
---
{pending_plan[:1500]}
---

The user's latest reply (this is what to classify): {latest_text}

Classify the reply and respond. JSON only.

Shape A — approve (PURE affirmative reply with NO change request, NO addition):
  Examples: "네", "yes", "ok", "진행", "go ahead", "sure", "좋아"
  Counter-example: "ok but use python" → that's revise (Shape B), not approve.
{{"action": "approve"}}

Shape B — revise (the user wants ANY change to the plan — even tiny tweaks):
  This includes ALL of:
    - Replacements: "use python instead", "파이썬으로 바꿔줘", "use SVG"
    - Additions: "also add a histogram", "also include X", "X도 추가해줘"
    - Modifications: "change threshold to 2", "title을 영어로", "범례 제거"
    - Format/style requests: "save as PDF", "make dots bigger"
  CRITICAL: Even a minor change requires Shape B, not direct code generation.
  The user opted into the plan-approval flow and expects a NEW plan to review.
{{"action": "revise", "feedback": "concise note of what to change"}}

Shape C — question (user asks ABOUT the plan without requesting any change):
  Examples: "왜 -log10을 쓰는거야?" (asking the rationale),
            "what if NA values?" (asking about edge cases),
            "ggplot2 대신 plotly만 쓰면 안 돼?" (asking if alternative is OK
             — this is a question, not a directive),
            "PNG 말고 SVG로도 저장 가능해?" (asking if format is supported)
  Distinction: questions END WITH "?" or are phrased as inquiry. Directives
  end imperatively ("바꿔줘", "use X").
{{"action": "question", "text": "1-3 sentence answer"}}

Shape D — unclear:
{{"action": "unclear"}}

Reply text in {'Korean' if lang == 'ko' else 'English'}. JSON only."""

        try:
            llm = await self.get_llm_client()
            response = await llm.generate(prompt=prompt, temperature=0.1)
            data = self._extract_json(response) or {}
        except Exception as e:
            logger.warning(f"Plan approval LLM failed: {e}")
            data = {}

        action = (data.get("action") or "").strip().lower()

        if action == "approve":
            return await self._generate_code(
                original_query or latest_text, context, lang, data_paste
            )

        if action == "revise":
            feedback = (data.get("feedback") or latest_text).strip()
            new_plan = await self._revise_plan(
                pending_plan, feedback, original_query, lang
            )
            return CodingOutput(
                mode="plan", level="level3", language=self._detect_language(original_query), guidance=new_plan,
            )

        if action == "question":
            text = (data.get("text") or "").strip()
            if not text:
                text = (
                    "위 계획에 대해 더 궁금한 점이 있으시면 알려주세요."
                    if lang == "ko"
                    else "Let me know if you have more questions about the plan."
                )
            reminder = (
                "\n\n위 계획대로 진행할까요? (네 / 수정 요청 / 다른 질문)"
                if lang == "ko"
                else "\n\nShall I proceed with the plan? (yes / change X / another question)"
            )
            return CodingOutput(
                mode="plan", level="level3", language=self._detect_language(original_query),
                guidance=text + reminder,
            )

        # unclear
        return CodingOutput(
            mode="plan", level="level3", language=self._detect_language(original_query),
            guidance=(
                "위 계획대로 진행하시려면 '네' 또는 '진행'이라고 답해 주세요. "
                "수정이 필요하면 어디를 바꿀지 알려주세요."
                if lang == "ko"
                else "To proceed with the plan, reply 'yes' or 'proceed'. "
                "If you want changes, tell me what to adjust."
            ),
        )

    async def _determine_next_question(
        self, query: str, context: dict, lang: str
    ) -> str | None:
        """[Legacy] Hardcoded fallback retained for backward compatibility.

        New flow uses _level3_flow + _analyze_query_requirements +
        _compose_query_aware_question instead.
        """
        if not context.get("data_format"):
            return (
                "데이터 형식을 알려주세요 (CSV / TSV / Excel / R data.frame)"
                if lang == "ko"
                else "What is the data format? (CSV / TSV / Excel / R data.frame)"
            )
        if not context.get("columns"):
            return (
                "핵심 컬럼 이름을 알려주세요 (예: gene, log2FC, padj)"
                if lang == "ko"
                else "Please list the key column names (e.g., gene, log2FC, padj)"
            )
        return None

    async def _generate_level1_guidance(self, query: str, lang: str) -> str:
        """Generate external tool recommendation for Level 1 queries."""
        template = LEVEL1_GUIDANCE_KO if lang == "ko" else LEVEL1_GUIDANCE_EN

        try:
            llm = await self.get_llm_client()
            prompt = f"""User query: {query}

This is a large-scale bioinformatics task. Recommend a specific tool/pipeline.
Respond in JSON:
{{"tool_recommendation": "...", "example_command": "...", "reference_link": "..."}}

Examples:
- FASTQ alignment: BWA-MEM with `bwa mem ref.fa sample.fq`
- Whole genome: GATK, nf-core/sarek
- Variant calling: GATK HaplotypeCaller

Respond with JSON only."""

            response = await llm.generate(prompt=prompt, temperature=0.3)
            data = self._extract_json(response)
            if data and all(
                k in data for k in ("tool_recommendation", "example_command", "reference_link")
            ):
                return template.format(**data)
        except Exception as e:
            logger.warning(f"Level1 LLM failed: {e}")

        return template.format(
            tool_recommendation="BWA, STAR, GATK, nf-core pipelines",
            example_command="bwa mem reference.fa sample.fq > output.sam",
            reference_link="https://nf-co.re/",
        )

    async def _generate_level2_guidance(self, query: str, lang: str) -> str:
        """Generate workflow recommendation for Level 2 queries."""
        template = LEVEL2_GUIDANCE_KO if lang == "ko" else LEVEL2_GUIDANCE_EN

        try:
            llm = await self.get_llm_client()
            prompt = f"""User query: {query}

This is a medium-scale workflow task. Recommend a standard workflow.
Respond in JSON:
{{"workflow_recommendation": "...", "tools": "...", "reference_link": "..."}}

Examples:
- RNA-seq batch: nf-core/rnaseq
- Single-cell: scanpy/Seurat workflow
- ChIP-seq: nf-core/chipseq

Respond with JSON only."""

            response = await llm.generate(prompt=prompt, temperature=0.3)
            data = self._extract_json(response)
            if data and all(
                k in data for k in ("workflow_recommendation", "tools", "reference_link")
            ):
                return template.format(**data)
        except Exception as e:
            logger.warning(f"Level2 LLM failed: {e}")

        return template.format(
            workflow_recommendation="nf-core standard pipelines",
            tools="- nf-core/rnaseq\n- Galaxy workflows\n- Bioconductor standard workflows",
            reference_link="https://nf-co.re/pipelines",
        )

    @classmethod
    def _detect_language(cls, query: str) -> str:
        """질문에서 목표 언어를 고른다. 힌트가 없으면 R 이 기본값이다.

        플랜 카드와 실제 코드 생성이 이 한 함수를 공유해야 한다 — 따로
        세면 사용자가 승인한 언어와 받는 언어가 달라진다.
        """
        q = query.lower()
        return "python" if any(kw in q for kw in cls.PYTHON_HINTS) else "r"

    async def _generate_code(
        self, query: str, context: dict, lang: str, data_paste: str = "",
        use_real_data: bool = False, real_data_filename: str = "",
    ) -> CodingOutput:
        """Generate actual R/Python code using Qwen3-Coder."""
        target_lang = self._detect_language(query)

        # Build context string
        ctx_parts = []
        if data_paste:
            # Truncate very long pastes (keep header + first ~15 lines)
            lines = data_paste.splitlines()
            shown = "\n".join(lines[:16])
            if len(lines) > 16:
                shown += f"\n... ({len(lines) - 16} more rows)"
            ctx_parts.append(
                "User-pasted data sample (actual column names & types — use these verbatim):\n"
                f"```\n{shown}\n```"
            )
        if context.get("data_format"):
            ctx_parts.append(f"Data format: {context['data_format']}")
        if context.get("columns"):
            ctx_parts.append(f"Columns: {context['columns']}")
        if context.get("thresholds"):
            ctx_parts.append(f"Thresholds: {context['thresholds']}")
        ctx_str = "\n".join(ctx_parts) if ctx_parts else "No specific data info provided"

        if use_real_data:
            # COPAL Insight mode: the caller (Results_Agent) has already written the
            # FULL real uploaded table into the sandbox working directory and column
            # roles were already confirmed upstream by ContextValidator — there is
            # nothing left to guess, and fabricating data here would silently corrupt
            # every downstream statistic (this is the exact bug this mode fixes).
            paste_instruction = (
                f"\nREAL DATA MODE: the ACTUAL uploaded dataset (not a preview) is "
                f"already saved in the sandbox working directory as "
                f"'{real_data_filename}'. Load it directly as the FIRST step of your "
                f"code, e.g. `df <- read.csv(\"{real_data_filename}\")` in R or "
                f"`df = pd.read_csv(\"{real_data_filename}\")` in Python, using EXACTLY "
                f"these column names (do not rename or guess different ones): "
                f"{context.get('columns', [])}.\n"
                f"CRITICAL OUTPUT RULE: print every summary statistic you want reported "
                f"(medians, group counts, test statistics, p-values, etc.) using "
                f"`cat()`/`print()` in R or `print()` in Python — going to STDOUT. "
                f"Do NOT use `message()` or `warning()` in R (these write to stderr and "
                f"will be invisible to the write-up step, causing real computed numbers "
                f"to be silently lost)."
            )
            ambiguity_rule = """
NO AMBIGUITY CHECK NEEDED — column roles for this analysis were already
confirmed by an upstream validation step before this request was made; the
task description above states exactly what to compute and on which columns.
Do NOT ask a clarification question. Always return Shape A (code)."""
        elif data_paste:
            paste_instruction = (
                "\nThe user has pasted a data sample above. Parse its delimiter, header, "
                "and column types from the sample, and USE THOSE EXACT COLUMN NAMES in "
                "the generated code. Do not invent different column names."
            )
            ambiguity_rule = """
AMBIGUITY CHECK (the user DID paste a data sample — run this FIRST):

Step 1. List the columns visible in the pasted sample.
Step 2. For each role the user's task needs (x-axis, y-axis, filter, group),
        count how many pasted columns could fill that role.
Step 3. Decide:
        - EVERY required role has EXACTLY ONE obvious column -> generate code.
        - ANY required role has 0 or 2+ candidates -> DO NOT guess. Ask back.

Ambiguity signals that REQUIRE asking back:
  * Multiple log2FC-like columns (log2FC_TreatA + log2FC_TreatB, FC_1 + FC_2):
    ask which comparison.
  * Multiple p-value-like columns (pvalue + padj, padj_A + padj_B): ask which one.
  * Generic names (col1/col2/x/y) with no biological hint: ask what each column is.
  * Survival task missing clear time or status columns.

Non-ambiguous (generate code without asking):
  * DESeq2 standard output: log2FoldChange + padj + baseMean + gene_symbol.
  * Single FC column + single p-value column + gene ID.

When you ask back: ONE short question, list the candidate columns explicitly."""
        else:
            paste_instruction = ""
            ambiguity_rule = """
NO DATA PASTED — the user wants a self-contained skeleton.
Use realistic placeholder/example data so the code runs standalone.
Do NOT ask about columns. Do NOT return a clarification_question.
Always return Shape A (code)."""

        if use_real_data:
            placeholder_data_section = f"""REAL DATA PROVIDED — DO NOT FABRICATE ANYTHING
═══════════════════════════════════════════════════════════════════════════
The real dataset is already on disk as '{real_data_filename}' in the working
directory (see the REAL DATA MODE instruction above). Load and analyze THAT
file directly. This is NOT a placeholder/skeleton task: every number your
code prints or plots must be computed from this real file. Do NOT generate
any synthetic/random/placeholder rows (no rnorm/rexp/sample/np.random/etc as
a substitute for the real data) anywhere in the script."""
        else:
            placeholder_data_section = """PLACEHOLDER DATA — match the visualization, don't over-engineer
═══════════════════════════════════════════════════════════════════════════
For VISUALIZATION tasks, generate placeholder data DIRECTLY in the shape
the plot expects. Do NOT bring in a full upstream pipeline.

  Volcano plot (DEG result viz):
      df <- data.frame(
        gene   = paste0("g", 1:200),
        log2FC = rnorm(200, 0, 2),       # any sign OK
        padj   = runif(200, 0, 0.2)      # NEVER use rnorm for p-values
      )
      # NOT: build raw counts then run DESeq2 — needs non-negative integers.
      # For viz tasks, start from DEG result (gene, log2FC, padj).
      # PREFER: ggplot2 + ggrepel + plotly::ggplotly composition.
      # AVOID:  EnhancedVolcano (specific arg names — easy to hallucinate).

  Heatmap:
      mat <- matrix(rnorm(500, 5, 1), 50, 10)   # log-expr, not raw counts
      rownames(mat) <- paste0("gene", 1:50)
      colnames(mat) <- paste0("sample", 1:10)

  PCA:
      mat <- matrix(rnorm(500), 50, 10)         # samples × features

  Survival:
      df <- data.frame(
        time   = rexp(100, 0.05),               # positive durations
        status = sample(0:1, 100, replace=TRUE),
        group  = sample(c("A","B"), 100, replace=TRUE)
      )

Only run a full pipeline (DESeq2 / edgeR / limma raw-count workflow) when
the user EXPLICITLY asks for the pipeline, not just the final visualization.
For the count case, use `rpois(n, lambda=100)` (non-negative integers),
NEVER `rnorm` (can be negative)."""

        if use_real_data:
            content_checklist_step2 = (
                f"Load the real dataset from '{real_data_filename}' "
                "(see REAL DATA MODE above) — no fabricated data"
            )
            reference_template_note = (
                f"NOTE — REAL DATA MODE: in the templates below, replace the "
                f"\"Placeholder data\" step with loading '{real_data_filename}' as "
                f"shown in the REAL DATA MODE instruction above. Keep the same "
                f"library-loads -> load-real-data -> build-plot -> save-to-file "
                f"structure; only the data-loading step changes.\n"
            )
        else:
            content_checklist_step2 = (
                "Placeholder data in the FINAL shape the visualization expects "
                "(see above)"
            )
            reference_template_note = ""

        system_prompt = f"""You are a bioinformatics code generator using {target_lang.upper()}.
Generate clean, well-commented code under 200 lines.

═══════════════════════════════════════════════════════════════════════════
AVAILABLE PACKAGES — use ONLY these (the sandbox has no internet access)
═══════════════════════════════════════════════════════════════════════════

R packages installed:
  Differential expression : DESeq2, edgeR, limma
  Pathway / enrichment    : clusterProfiler, EnhancedVolcano, fgsea, GSVA
  Annotation              : org.Hs.eg.db, AnnotationDbi
  Co-expression network   : WGCNA (datExpr MUST be samples-as-rows,
                            genes-as-columns — the opposite of most other
                            bioinformatics tools; placeholder data must have
                            actual correlation structure between genes, not
                            pure independent noise, or module detection finds
                            zero modules)
  Single-cell (R)         : Seurat (v5) — standard pipeline: CreateSeuratObject
                            (counts = genes-as-rows, cells-as-columns, opposite
                            of WGCNA) -> NormalizeData -> FindVariableFeatures
                            -> ScaleData -> RunPCA -> FindNeighbors ->
                            FindClusters -> RunUMAP. Placeholder data needs
                            enough cells for the requested PCA/UMAP dimensions
                            — RunPCA errors if npcs/dims >= number of cells
                            (SVD requires strictly fewer components than
                            samples), so use >=50 placeholder cells with
                            npcs/dims well under that (e.g. dims=1:10)
  Visualization (static)  : ggplot2, ggrepel, ggsignif, ggtext, ggridges,
                            ggalluvial, ggvenn, pheatmap, ComplexHeatmap,
                            UpSetR, VennDiagram, corrplot, cowplot,
                            patchwork, RColorBrewer, viridis, scales
  Visualization (interactive): plotly, htmlwidgets
  Survival                : survival, survminer
  Network / circular      : circlize
  Stats / models          : broom, base stats package
  Data wrangling          : dplyr, tidyr, readr, tibble, magrittr

Python packages installed:
  Single-cell / RNA-seq   : scanpy, pydeseq2, anndata
  Stats / ML              : scipy, statsmodels, scikit-learn, lifelines
  Visualization           : matplotlib, seaborn, plotly
  Bio                     : biopython
  Data                    : pandas, numpy

CRITICAL: Use ONLY packages on the lists above. The sandbox has NO internet
and CANNOT install at runtime — `library(NotInstalled)` or `import notInstalled`
will halt execution.

HARD BAN — you must NEVER write any of these exact calls, no matter how
strongly the user's wording asks for them by name (they will halt execution):
  library(ggpubr), library(tableone),
  import keras, import tensorflow, import xgboost, from xgboost import

If your first instinct is a banned or otherwise unlisted package, replace
it with a listed substitute:
  - ggpubr           → ggplot2 + ggsignif (handles stat_compare_means cases)
  - tableone         → dplyr::group_by() + broom::tidy() summary tables
  - umap-learn       → scanpy.tl.umap (Python) OR base R PCA + ggplot2
  - tidymodels       → scikit-learn (Python) or base lm() / glm()
  - keras / tensorflow → scikit-learn classifiers (LogisticRegression,
                       RandomForestClassifier) — no deep learning available
  - xgboost          → sklearn.ensemble.GradientBoostingClassifier
Even if the user explicitly mentions a banned/unlisted library by name, you
must substitute and add a one-line note in the description: "Replaced X with
Y because X is not available in the sandbox."

═══════════════════════════════════════════════════════════════════════════
HARD REQUIREMENTS (failure here = the user gets a broken result)
═══════════════════════════════════════════════════════════════════════════

(1) LIBRARY-FUNCTION CONSISTENCY
For EVERY function the code calls, the library that provides it MUST be
explicitly loaded at the top of the script. Common pitfalls:
  R:
    geom_text_repel    → MUST `library(ggrepel)`
    ggplotly / saveWidget → MUST `library(plotly)` AND `library(htmlwidgets)`
    pivot_longer / pivot_wider → MUST `library(tidyr)`
    %>%                → MUST `library(dplyr)` (or magrittr)
    EnhancedVolcano    → MUST `library(EnhancedVolcano)`
    DESeq / DESeqDataSetFromMatrix → MUST `library(DESeq2)`
    survfit / Surv     → MUST `library(survival)`
    ggsurvplot         → MUST `library(survminer)`
  Python:
    px.scatter / px.bar → import plotly.express as px
    fig.write_html     → plotly required
    seaborn.heatmap    → import seaborn as sns
If you call a function whose library is not loaded, the script will fail.

(2) PLOT MUST BE WRITTEN TO DISK — `print()` ALONE IS NOT ENOUGH
The sandbox runs in a headless subprocess. `print(p)` in R or `plt.show()`
in Python display NOTHING when there is no GUI. The preview only shows
files that exist on disk in the temp directory after the script runs.

You MUST end the script with EXACTLY ONE save call:
  R interactive (preferred):
      htmlwidgets::saveWidget(plotly::ggplotly(p), "plot.html",
                              selfcontained = TRUE)
  R static:
      ggplot2::ggsave("plot.png", p, width = 8, height = 6, dpi = 150)
  Python interactive (preferred):
      fig.write_html("plot.html")
  Python static:
      fig.savefig("plot.png", dpi = 150, bbox_inches = "tight")

If you skip the save call, the user sees an empty preview. ALWAYS save.

(3) ONE FORMAT PER PLOT — no duplicates
Default to interactive Plotly HTML. Only use PNG when (a) the plot is a
composite/facet layout that Plotly can't render well, or (b) the user
explicitly asked for a static image. Never save the same plot to BOTH
PNG and HTML in one script.

═══════════════════════════════════════════════════════════════════════════
SAFETY (never use these — sandbox will reject)
═══════════════════════════════════════════════════════════════════════════
system(), shell(), file.remove(), unlink(), subprocess, os.system,
eval(), exec(), __import__, socket, requests, urllib, download.file().

═══════════════════════════════════════════════════════════════════════════
{placeholder_data_section}

═══════════════════════════════════════════════════════════════════════════
CONTENT CHECKLIST
═══════════════════════════════════════════════════════════════════════════
1. Required library imports (covering EVERY function used — see Rule 1)
2. {content_checklist_step2}
3. Main analysis/visualization code
4. ONE save-to-file call at the end (see Rule 2)

═══════════════════════════════════════════════════════════════════════════
REFERENCE TEMPLATE — your code MUST follow this structure
═══════════════════════════════════════════════════════════════════════════
{reference_template_note}The LAST executable line MUST be a SAVE call. NEVER end with `print(p)`,
`plot(p)`, or `p` alone — those produce no file in the headless sandbox.

R volcano plot — copy this exact skeleton:

  library(ggplot2)
  library(plotly)
  library(htmlwidgets)
  library(ggrepel)

  # 1) Placeholder data
  df <- data.frame(
    gene   = paste0("g", 1:200),
    log2FC = rnorm(200, 0, 2),
    padj   = runif(200, 0, 0.2)
  )
  df$sig <- ifelse(df$padj < 0.05 & abs(df$log2FC) > 1, "Sig", "NS")

  # 2) Build plot
  p <- ggplot(df, aes(log2FC, -log10(padj), color = sig)) +
       geom_point(alpha = 0.7) +
       theme_minimal()

  # 3) SAVE — this is the MANDATORY last step
  htmlwidgets::saveWidget(plotly::ggplotly(p), "plot.html",
                          selfcontained = TRUE)
  cat("OK\\n")

Python volcano plot — same pattern:

  import pandas as pd, numpy as np
  import plotly.express as px

  df = pd.DataFrame({{
      "gene": [f"g{{i}}" for i in range(200)],
      "log2FC": np.random.normal(0, 2, 200),
      "padj": np.random.uniform(0, 0.2, 200),
  }})
  df["sig"] = ((df["padj"] < 0.05) & (df["log2FC"].abs() > 1)).map(
      {{True: "Sig", False: "NS"}})

  fig = px.scatter(df, x="log2FC", y=-np.log10(df["padj"]), color="sig")

  # SAVE — MANDATORY
  fig.write_html("plot.html")
  print("OK")

EVERY code you produce must end this way. `print(p)` is FORBIDDEN as the
final action for plots. Sandbox = headless = no GUI = print does nothing.
{paste_instruction}
{ambiguity_rule}"""

        user_prompt = f"""User request: {query}

Context:
{ctx_str}

Output JSON only. Return EXACTLY ONE of these two shapes:

Shape A (columns clear — generate code):
{{"code": "...", "description": "brief explanation", "usage": "how to run this code locally"}}

Shape B (columns ambiguous — ask back):
{{"clarification_question": "one short question listing the candidate columns"}}

Respond in the user's language ({'Korean' if lang == 'ko' else 'English'}) for description/usage/clarification_question.
Do not return both shapes. Do not wrap in markdown fences."""

        try:
            llm = await self.get_llm_client()
            response = await llm.generate(
                prompt=user_prompt,
                system=system_prompt,
                temperature=0.2,
            )

            # Try JSON extraction first
            data = self._extract_json(response)

            # Shape B: LLM asked for clarification (columns ambiguous)
            if data and data.get("clarification_question"):
                return CodingOutput(
                    mode="question",
                    level="level3",
                    next_question=data["clarification_question"].strip(),
                )

            # Shape A: code generated
            if data and data.get("code"):
                return CodingOutput(
                    mode="code",
                    level="level3",
                    code=data.get("code", ""),
                    language=target_lang,
                    description=data.get("description", ""),
                    usage=data.get("usage", ""),
                )

            # Fallback: extract code block from markdown fence
            code_match = re.search(
                r"```(?:r|python|R|Python)?\s*\n([\s\S]*?)```", response
            )
            code = code_match.group(1).strip() if code_match else response.strip()

            return CodingOutput(
                mode="code",
                level="level3",
                code=code,
                language=target_lang,
                description="Code generated (fallback extraction)",
                usage=f"Run locally with {target_lang.upper()}script or python3",
            )

        except Exception as e:
            logger.error(f"Code generation failed: {e}")
            return CodingOutput(
                mode="code",
                level="level3",
                code=f"# Error during code generation: {e}",
                language=target_lang,
                description="Generation failed",
                usage="",
            )

    async def _handle_followup(
        self, query: str, last_code: str, last_lang: str, lang: str,
    ) -> CodingOutput:
        """Classify a follow-up message after code has been generated.

        Five outcomes:
          - modify: user provides a SPECIFIC change → regenerate full code
          - explain: user asks about results/interpretation → text only
          - clarify: user complains vaguely ("뭔가 이상해", "잘 안 됨") → ask for specifics
          - casual: greeting/thanks/small talk → brief friendly reply
          - unclear: keyboard mashing or unintelligible → apologize + suggest reset
        """
        # Truncate long code for the classifier prompt
        code_excerpt = last_code
        if len(code_excerpt) > 2500:
            code_excerpt = code_excerpt[:2500] + "\n... (truncated)"

        lang_instr = "Korean (한국어)" if lang == "ko" else "English"

        system_prompt = (
            "You are COPAL Builder, a bioinformatics code generator. "
            "The user has already received generated code in a previous turn. "
            "Their new message must be classified into ONE of five intents.\n\n"
            f"The previously generated {last_lang.upper()} code was:\n"
            f"```{last_lang}\n{code_excerpt}\n```\n\n"
            f"Reply in {lang_instr}.\n"
            "Safety: do NOT use system(), shell(), subprocess, eval(), exec(), "
            "__import__, socket, requests, urllib, download.file(), file.remove(), "
            "unlink() in any generated code."
        )

        user_prompt = f"""User's new message: {query}

Return JSON ONLY (no markdown fences). Pick EXACTLY ONE of these five shapes.

Shape A — modify (ONLY when the user provides a CONCRETE, ACTIONABLE change request):
  Examples that qualify: "make dots bigger", "change title to X", "use log10 not log2",
  "add a horizontal line at p=0.05", "remove the legend", "use blue instead of red"
  Counter-examples (do NOT use Shape A): "this looks weird", "something's off", "코드가 이상해"
  → these vague complaints belong in Shape C (clarify), not Shape A.
{{"intent": "modify", "code": "FULL updated {last_lang.upper()} code (self-contained, under 200 lines)", "description": "what changed in 1 sentence", "usage": "how to run locally"}}

Shape B — explain (user asks what the code does or how to read the output):
  Examples: "explain this plot", "what does padj mean", "이 코드 설명해줘"
{{"intent": "explain", "text": "2-6 sentence explanation of what the code produces and how to interpret typical outputs."}}

Shape C — clarify (vague complaint or feedback without a specific change request):
  Examples: "코드가 이상해", "결과가 별로네요", "this doesn't look right", "잘 안 됨"
  Response: politely ask the user to specify WHICH part is wrong (color/labels/threshold/etc.)
  and offer concrete options. Do NOT regenerate code blindly.
{{"intent": "clarify", "text": "Short polite question (1-2 sentences) asking the user to identify the specific issue. Offer 2-3 concrete possibilities (e.g. '색깔, 레이블 위치, 통계 임계값 중 어느 부분일까요?')."}}

Shape D — casual (greeting, thanks, small talk in recognizable natural language):
  Examples: "hi", "how are you", "안녕", "고마워", "thanks", "수고하셨어요"
  - For greetings/intros: friendly hello + role reminder + ask what's next.
  - For thanks/감사: warm acknowledgement (e.g. "만족하셨다니 다행입니다. 추가 요청이 있으시면 알려주세요.").
{{"intent": "casual", "text": "1-2 sentence reply matching the social register. For thanks, do NOT push for more requests — a simple acknowledgement."}}

Shape E — unclear (NOT recognisable natural language — keyboard mashing like 'asdfjkl', random characters, emoji-only):
{{"intent": "unclear", "text": "Short polite apology (1 sentence). Suggest pressing Reset and starting a new query."}}

IMPORTANT distinctions:
- Vague complaint ("이상해", "별로", "안 좋아") → Shape C (clarify), NEVER Shape A.
- Thanks ("고마워", "감사") → Shape D, with acknowledgement only — no upselling.
- Real sentence but no specific instruction → Shape C.
- Not a real sentence → Shape E.

JSON only."""

        try:
            llm = await self.get_llm_client()
            response = await llm.generate(
                prompt=user_prompt, system=system_prompt, temperature=0.3
            )
            data = self._extract_json(response)
        except Exception as e:
            logger.warning(f"Follow-up LLM failed: {e}")
            data = None

        if not data or not isinstance(data, dict):
            return CodingOutput(
                mode="guidance",
                level="level3",
                guidance=self._unclear_message(lang),
            )

        intent = (data.get("intent") or "").strip().lower()

        if intent == "modify" and data.get("code"):
            return CodingOutput(
                mode="code",
                level="level3",
                code=data["code"],
                language=last_lang,
                description=data.get("description", ""),
                usage=data.get("usage", ""),
            )

        if intent == "explain":
            text = (data.get("text") or "").strip()
            return CodingOutput(
                mode="guidance",
                level="level3",
                guidance=text or self._unclear_message(lang),
            )

        if intent == "clarify":
            text = (data.get("text") or "").strip()
            if not text:
                text = (
                    "어느 부분이 마음에 들지 않으신가요? 예: 색깔, 레이블, 통계 임계값, "
                    "차트 종류 등 구체적으로 알려주시면 그에 맞춰 수정하겠습니다."
                    if lang == "ko"
                    else "Which part should I change? For example: colors, labels, "
                    "statistical thresholds, or chart type. Let me know specifics."
                )
            return CodingOutput(mode="guidance", level="level3", guidance=text)

        if intent == "casual":
            text = (data.get("text") or "").strip()
            if not text:
                text = (
                    "네, 안녕하세요! 저는 COPAL Builder — 생물정보 코드 생성기입니다. "
                    "어떤 R/Python 코드가 필요하신가요?"
                    if lang == "ko"
                    else "Hi there! I'm COPAL Builder, a bioinformatics code generator. "
                    "What R/Python code can I help you with?"
                )
            return CodingOutput(mode="guidance", level="level3", guidance=text)

        # intent == "unclear" or unknown
        text = (data.get("text") or "").strip()
        return CodingOutput(
            mode="guidance",
            level="level3",
            guidance=text or self._unclear_message(lang),
        )

    def _unclear_message(self, lang: str) -> str:
        if lang == "ko":
            return (
                "죄송합니다. 질문의 의도를 파악하지 못했어요. "
                "🔄 대화 초기화 버튼을 누른 뒤 새로운 질의로 코드 생성을 시도해 주세요."
            )
        return (
            "Sorry, I could not understand your message. "
            "Please press 🔄 Reset and try again with a new query."
        )

    def _extract_json(self, response: str) -> dict | None:
        """Extract first JSON object from LLM response."""
        if not response:
            return None
        response = response.strip()

        # Strip markdown fences
        if "```json" in response:
            start = response.find("```json") + 7
            end = response.find("```", start)
            if end > start:
                response = response[start:end].strip()
        elif response.startswith("```"):
            start = response.find("```") + 3
            # Skip optional language tag on first line
            nl = response.find("\n", start)
            if nl != -1:
                start = nl + 1
            end = response.find("```", start)
            if end > start:
                response = response[start:end].strip()

        # Find first {...} block (greedy to last matching brace)
        start = response.find("{")
        end = response.rfind("}")
        if start == -1 or end <= start:
            return None

        candidate = response[start : end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            logger.debug("JSON parse failed in coding agent response")
            return None

    def _make_output(self, output: CodingOutput, reasoning: str) -> AgentOutput:
        return AgentOutput(
            agent_name=self.agent_name,
            status="success",
            result=output.model_dump(),
            reasoning=reasoning,
        )


# CLI entrypoint
if __name__ == "__main__":
    CodingAgent.cli_main()

"""Insight Orchestrator — COPAL Insight 4섹션 논문 생성 파이프라인 (Phase 3).

Story Template/Intent DAG 기반의 기존 agents/system/orchestrator.py를 재사용하지 않고,
4단계 고정 순차 파이프라인 전용으로 가볍게 새로 작성한다. 순차 체이닝(previous_results
누적)과 진행률 콜백(agent.set_progress_callback) 패턴만 기존 Orchestrator에서 차용한다.

실행 순서 (2단계 — plan mode):
    [prepare_plan]
    ContextValidator.validate()  # ok=False → needs_clarification 즉시 반환
      ↓
    build_plan_summary() → status="plan_ready"로 일시정지 (에이전트 실행 0건)
      ↓  ── 사용자 승인 ──
    [execute_plan]
    Results   (분석 코드 생성 + 샌드박스 실행)
      ↓  analysis_code / analysis_summary 전달
    Methods
      ↓
    Introduction  (PubMed 검색 #1)
      ↓
    Discussion    (previous_results = [Intro, Results, Methods], PubMed 검색 #2)
      ↓
    reference_manager.merge_and_number_references() → 전역 Vancouver 번호
      ↓
    Introduction/Discussion 본문의 로컬 인덱스 [i] → 전역 번호로 치환

부분 실패 허용: 어느 한 에이전트가 error/partial이어도 파이프라인을 죽이지 않고
overall status="partial"로 나머지를 계속 진행한다.
"""
import re
from typing import Any, Awaitable, Callable

from loguru import logger

from agents.base import AgentInput, AgentOutput
from agents.insight.context_validator import ContextValidator
from agents.insight.methods_agent import MethodsAgent
from agents.insight.introduction_agent import IntroductionAgent
from agents.insight.discussion_agent import DiscussionAgent
from agents.insight.results_agent import ResultsAgent
from agents.insight.reference_manager import merge_and_number_references
from agents.insight.plan_classifier import build_plan_summary, resolve_lang

# progress_callback(source, message, data) — source는 단계명 또는 에이전트명.
ProgressCallback = Callable[[str, str, dict], Awaitable[None]]

# 로컬 인덱스 인용: 단일 [3] 또는 그룹 [0, 3, 4] 형태 모두 매칭.
_CITATION_RE = re.compile(r"\[\s*\d+(?:\s*,\s*\d+)*\s*\]")



def _m(lang: str, ko: str, en: str) -> str:
    """진행 로그 문구. 이 모듈은 BaseAgent 가 아니라 tr() 의 컨텍스트가 없다."""
    return en if lang == "en" else ko

class InsightOrchestrator:
    """4개 페르소나 에이전트를 고정 순차로 실행해 영문 논문 초안을 조립한다."""

    def __init__(self, progress_callback: ProgressCallback | None = None):
        self._progress_callback = progress_callback

    async def _emit(self, source: str, message: str, data: dict | None = None) -> None:
        """단계 경계 진행률 발행 (콜백이 있으면)."""
        if self._progress_callback:
            try:
                await self._progress_callback(source, message, data or {})
            except Exception as e:  # 콜백 오류가 파이프라인을 죽이지 않도록
                logger.warning(f"Progress callback error: {e}")

    async def prepare_plan(
        self,
        structured_input: dict,
        df_summary: dict,
    ) -> dict:
        """플랜 단계: 컨텍스트 검증 → 플랜 텍스트 조립 후 일시정지.

        **에이전트를 하나도 실행하지 않는다** — 무거운 4-에이전트 파이프라인 앞에서
        멈춰 사용자 승인을 받는 것이 이 메서드의 존재 이유다.

        Returns (needs_clarification — 기존 동작과 완전히 동일):
            {"status": "needs_clarification",
             "clarifying_questions": [...], "blocking_errors": [...]}

        Returns (검증 통과):
            {"status": "plan_ready",
             "plan_summary": "- 분야: ...\\n- ...",   # 사람이 읽는 불릿 플랜
             "context_schema": {...},                 # 확정본 (execute_plan에 그대로 전달)
             "lang": "ko" | "en"}                     # 플랜/피드백 응답 언어
        """
        # 언어는 검증보다 먼저 정한다 — 검증 실패 메시지도 사용자 언어로 나가야 한다.
        lang = resolve_lang((structured_input or {}).get("lang"), default="ko")

        # === 0. 컨텍스트 검증 ===
        await self._emit("validator", _m(lang, "컨텍스트 검증 중...", "Validating context…"),
                         {"phase": "validate"})
        validation = await ContextValidator().validate(structured_input, df_summary, lang)

        if not validation.ok:
            await self._emit(
                "validator",
                _m(lang, "검증 실패 — 사용자 확인 필요", "Validation failed — needs your confirmation"),
                {
                    "phase": "needs_clarification",
                    "blocking": len(validation.blocking_errors),
                    "questions": len(validation.clarifying_questions),
                },
            )
            return {
                "status": "needs_clarification",
                "clarifying_questions": validation.clarifying_questions,
                "blocking_errors": validation.blocking_errors,
                "lang": lang,
            }

        context_schema = validation.context_schema or {}

        # === 1. 플랜 조립 (결정론적 — 새 LLM 호출 없음) ===
        plan_summary = build_plan_summary(context_schema, df_summary, lang)

        await self._emit(
            "orchestrator",
            _m(lang, "실행 계획 준비 완료 — 승인 대기", "Plan ready — waiting for approval"),
            {"phase": "plan_ready", "lang": lang},
        )
        return {
            "status": "plan_ready",
            "plan_summary": plan_summary,
            "context_schema": context_schema,
            "lang": lang,
        }

    async def execute_plan(
        self,
        context_schema: dict,
        df_summary: dict,
        table_csv_path: str | None = None,
        session_id: str | None = None,
        lang: str | None = None,
    ) -> dict:
        """실행 단계: 승인된 플랜으로 4개 페르소나 에이전트를 순차 실행.

        `lang` 은 플랜 단계에서 정한 응답 언어(ko|en)다. 진행 문구와 섹션
        에이전트의 문구가 이 값을 따른다.


        `context_schema`는 `prepare_plan`에서 이미 확정된 값이므로 **재검증하지 않는다**
        (재검증하면 승인 시점과 실행 시점 사이에 결과가 달라질 수 있고, LLM 의미
        검증을 두 번 도는 낭비이기도 하다).

        Returns:
            {"status": "success" | "partial",
             "introduction": {...IntroductionOutput.result...},  # 인용 번호는 전역으로 치환됨
             "results": {...ResultsOutput.result...},
             "methods": {...MethodsOutput.result...},
             "discussion": {...DiscussionOutput.result...},       # 인용 번호는 전역으로 치환됨
             "references": [{"number": 1, "pmid": ..., ...}, ...],
             "context_schema": {...},
             "watermark": True}
        """
        context_schema = context_schema or {}
        df_summary = df_summary or {}
        lang = resolve_lang(lang, default="ko")

        # 에이전트 인스턴스 생성 (레지스트리 싱글톤이 아닌 신규 인스턴스로 격리)
        results_agent = ResultsAgent()
        methods_agent = MethodsAgent()
        intro_agent = IntroductionAgent()
        discussion_agent = DiscussionAgent()

        for agent in (results_agent, methods_agent, intro_agent, discussion_agent):
            if self._progress_callback:
                agent.set_progress_callback(self._progress_callback)

        previous_results: list[AgentOutput] = []
        statuses: list[str] = []

        try:
            # === 1. Results (분석 실행) ===
            await self._emit("Results_Agent", _m(lang, "결과 분석 시작...", "Analysing results…"),
                             {"stage": "results"})
            results_out = await self._run_agent(
                results_agent,
                parameters={
                    "context_schema": context_schema,
                    "analysis_summary": df_summary,
                    "analysis_intent": context_schema.get("analysis_intent", ""),
                    "table_csv_path": table_csv_path,
                    "lang": lang,
                },
                session_id=session_id,
            )
            previous_results.append(results_out)
            statuses.append(results_out.status)
            results_result = results_out.result if isinstance(results_out.result, dict) else {}

            # === 2. Methods (실행된 코드 근거) ===
            await self._emit("Methods_Agent", _m(lang, "방법 섹션 작성...", "Writing Methods…"),
                             {"stage": "methods"})
            methods_out = await self._run_agent(
                methods_agent,
                parameters={
                    "context_schema": context_schema,
                    "analysis_code": results_result.get("analysis_code", ""),
                    "analysis_summary": df_summary,
                    "lang": lang,
                },
                session_id=session_id,
            )
            previous_results.append(methods_out)
            statuses.append(methods_out.status)
            methods_result = methods_out.result if isinstance(methods_out.result, dict) else {}

            # === 3. Introduction (PubMed 검색 #1) ===
            await self._emit("Introduction_Agent", _m(lang, "서론 작성...", "Writing Introduction…"),
                             {"stage": "introduction"})
            intro_out = await self._run_agent(
                intro_agent,
                parameters={"context_schema": context_schema, "lang": lang},
                session_id=session_id,
            )
            previous_results.append(intro_out)
            statuses.append(intro_out.status)
            intro_result = intro_out.result if isinstance(intro_out.result, dict) else {}

            # === 4. Discussion (앞선 3섹션 체이닝 + PubMed 검색 #2) ===
            await self._emit("Discussion_Agent", _m(lang, "고찰 작성...", "Writing Discussion…"),
                             {"stage": "discussion"})
            discussion_out = await self._run_agent(
                discussion_agent,
                parameters={"context_schema": context_schema, "lang": lang},
                # Discussion은 Introduction/Results/Methods 출력을 모두 봐야 한다.
                previous_results=[intro_out, results_out, methods_out],
                session_id=session_id,
            )
            statuses.append(discussion_out.status)
            discussion_result = (
                discussion_out.result if isinstance(discussion_out.result, dict) else {}
            )

            # === 5. 전역 참고문헌 번호 부여 + 로컬→전역 인덱스 치환 ===
            await self._emit("references", _m(lang, "참고문헌 번호 부여...", "Numbering references…"),
                             {"stage": "references"})
            intro_articles = intro_result.get("articles") or []
            discussion_articles = discussion_result.get("articles") or []
            global_refs, remap = merge_and_number_references(
                {"introduction": intro_articles, "discussion": discussion_articles}
            )

            # 본문의 로컬 인덱스 인용을 전역 번호로 치환 (+ citations_used 메타도 일관되게 치환)
            intro_map = remap.get("introduction", {})
            disc_map = remap.get("discussion", {})
            if intro_result:
                intro_result = dict(intro_result)
                if intro_result.get("introduction_text"):
                    intro_result["introduction_text"] = self._remap_citations(
                        intro_result["introduction_text"], intro_map
                    )
                intro_result["citations_used"] = self._remap_citation_list(
                    intro_result.get("citations_used"), intro_map
                )
            if discussion_result:
                discussion_result = dict(discussion_result)
                if discussion_result.get("discussion_text"):
                    discussion_result["discussion_text"] = self._remap_citations(
                        discussion_result["discussion_text"], disc_map
                    )
                discussion_result["citations_used"] = self._remap_citation_list(
                    discussion_result.get("citations_used"), disc_map
                )

            overall = "partial" if any(s != "success" for s in statuses) else "success"

            await self._emit(
                "orchestrator",
                _m(lang, f"논문 초안 완성 (status={overall})",
                   f"Manuscript draft complete (status={overall})"),
                {"stage": "complete", "status": overall},
            )

            return {
                "status": overall,
                "introduction": intro_result,
                "results": results_result,
                "methods": methods_result,
                "discussion": discussion_result,
                "references": global_refs,
                "context_schema": context_schema,
                "watermark": True,
            }
        finally:
            for agent in (results_agent, methods_agent, intro_agent, discussion_agent):
                try:
                    await agent.close()
                except Exception:
                    pass

    # === 헬퍼 ===

    async def _run_agent(
        self,
        agent,
        parameters: dict[str, Any],
        previous_results: list[AgentOutput] | None = None,
        session_id: str | None = None,
    ) -> AgentOutput:
        """단일 에이전트를 _execute_with_timing으로 실행 (타이밍/에러 경계 처리).

        예외를 던지지 않는다 — 실패 시에도 status="error"인 AgentOutput을 반환하므로
        파이프라인이 계속 진행된다.
        """
        agent_input = AgentInput(
            query=str(parameters.get("context_schema", {}).get("research_goal", "")
                      or parameters.get("analysis_intent", "")
                      or "insight paper generation"),
            parameters=parameters,
            previous_results=previous_results or [],
            session_id=session_id,
        )
        return await agent._execute_with_timing(agent_input)

    @staticmethod
    def _remap_citations(text: str, section_remap: dict[int, int]) -> str:
        """본문의 로컬 인덱스 인용 → 전역 Vancouver 번호로 치환.

        단일 [3]과 그룹 [0, 3, 4] 두 형태 모두 처리한다. section_remap에 없는
        인덱스는 원문 그대로 남긴다(드문 out-of-range 인용). re.sub 단일 패스라
        치환된 번호가 다시 매칭되지 않아 캐스케이딩이 없다.
        """
        if not text or not section_remap:
            return text

        def _sub(m: re.Match) -> str:
            inner = m.group(0)[1:-1]  # 대괄호 제거
            locals_ = [int(x) for x in inner.split(",")]
            mapped = [str(section_remap.get(li, li)) for li in locals_]
            return "[" + ", ".join(mapped) + "]"

        return _CITATION_RE.sub(_sub, text)

    @staticmethod
    def _remap_citation_list(
        citations: Any, section_remap: dict[int, int]
    ) -> list[int]:
        """citations_used(로컬 인덱스 리스트)를 전역 번호로 치환."""
        result: list[int] = []
        if not isinstance(citations, list):
            return result
        for c in citations:
            try:
                li = int(c)
            except (TypeError, ValueError):
                continue
            g = section_remap.get(li, li)
            if g not in result:
                result.append(g)
        return result

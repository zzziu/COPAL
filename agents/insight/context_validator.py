"""Context Validator — COPAL Insight 논문 생성 전 컨텍스트 검증 (Phase 3).

Hallucination 방지 3중 안전망 중 2단계(자동 검증)를 담당한다:
  1. 결정론적 체크 (LLM 없이, 먼저): 사용자가 선언한 group_column/그룹값/핵심 컬럼이
     실제 업로드 테이블에 존재하는가, 표본 크기가 충분한가.
  2. 의미 검증 (결정론적 통과 후, LLM 1회, balanced/12b): 가설 텍스트가 실제 컬럼/그룹과
     논리적으로 부합하는가. 애매하면 clarifying_questions(최대 2개)로 사용자 확인을 요청.

전부 통과하면 4개 페르소나 에이전트에 그대로 주입될 최종 context_schema를 확정한다.

`BaseAgent`를 상속하지 않는 순수 유틸 클래스다 — LLM 호출은 OllamaClient를 직접 사용한다.
"""
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from agents.base import OllamaClient, parse_json_response
from config.settings import get_settings

MAX_CLARIFYING_QUESTIONS = 2
MIN_ROWS = 3


@dataclass
class ValidationResult:
    """검증 결과.

    - ok: True면 context_schema가 채워지고 오케스트레이터가 파이프라인을 진행한다.
      blocking_errors 또는 clarifying_questions가 하나라도 있으면 ok=False.
    - blocking_errors: 결정론적으로 확정된 하드 불일치 (선언 컬럼/그룹값 부재, 표본 부족 등).
    - clarifying_questions: 의미적으로 애매해 사용자 확인이 필요한 질문 (최대 2개).
    - context_schema: ok=True일 때만 채워지는 최종 스키마 (4개 에이전트에 그대로 주입).
    """

    ok: bool
    blocking_errors: list[str] = field(default_factory=list)
    clarifying_questions: list[str] = field(default_factory=list)
    context_schema: dict[str, Any] | None = None


class ContextValidator:
    """구조화 입력 + 데이터 요약을 대조해 논문 생성 전 컨텍스트를 검증한다."""

    async def validate(
        self, structured_input: dict, df_summary: dict, lang: str = "ko"
    ) -> ValidationResult:
        """검증 실행.

        Args:
            structured_input: 사용자가 폼에 입력한 구조화 컨텍스트. 인식하는 키(별칭 허용):
                field/research_field/domain, research_goal/brief/objective,
                hypothesis, study_type, group_column/group_col,
                expected_groups/group_values/groups (list),
                analysis_intent/analysis_goal, key_columns/key_cols (list),
                keywords/key_terms, significance/thresholds.
            df_summary: table_analyzer.analyze_table() 반환 dict.
            lang: 사용자에게 돌려줄 문구의 언어 ("ko" | "en"). 영문 모드에서 한국어
                메시지가 나가던 문제를 막는다 (2026-12-21).

        Returns:
            ValidationResult.
        """
        si = structured_input or {}
        summary = df_summary or {}

        blocking: list[str] = []
        clarifying: list[str] = []

        columns = [str(c) for c in (summary.get("columns") or [])]
        columns_set = set(columns)
        group_value_counts = summary.get("group_value_counts")
        n_rows = summary.get("n_rows")

        canon = self._canonicalize(si)

        en = lang == "en"

        # === 1. 결정론적 체크 ===

        # 1a. 표본 크기
        if isinstance(n_rows, int) and n_rows < MIN_ROWS:
            blocking.append(
                f"The table has only {n_rows} rows (at least {MIN_ROWS} are needed). "
                "Statistical analysis and paper drafting are not possible." if en else
                f"데이터 행이 {n_rows}개로 너무 적습니다 (최소 {MIN_ROWS}행 필요). "
                "통계 분석과 논문 작성이 불가능합니다."
            )

        # 1b. group_column 존재
        group_column = canon.get("group_column")
        if group_column and columns_set and group_column not in columns_set:
            blocking.append(
                f"The declared group column '{group_column}' is not in the table. "
                f"Available columns: {columns}" if en else
                f"선언한 그룹 컬럼 '{group_column}'이(가) 테이블에 없습니다. "
                f"사용 가능한 컬럼: {columns}"
            )

        # 1c. 예상 그룹 값 존재 (group_value_counts가 계산돼 있을 때만)
        expected_groups = self._as_str_list(canon.get("expected_groups"))
        if expected_groups and isinstance(group_value_counts, dict) and group_value_counts:
            actual_values = {str(k).strip() for k in group_value_counts.keys()}
            missing_vals = [
                g for g in expected_groups if g.strip() not in actual_values
            ]
            if missing_vals:
                blocking.append(
                    f"The declared group values {missing_vals} do not occur in the "
                    f"'{group_column or 'group'}' column. Actual values: {sorted(actual_values)}"
                    if en else
                    f"선언한 그룹 값 {missing_vals}이(가) '{group_column or 'group'}' 컬럼의 "
                    f"실제 값에 없습니다. 실제 값: {sorted(actual_values)}"
                )

        # 1d. 핵심 컬럼 존재 (명시적으로 지정한 컬럼이 실제로 없으면 하드 불일치 → blocking)
        # 근거: 사용자가 이름을 명시한 컬럼이 데이터에 없다는 것은 모호함이 아니라
        # 확정적 오류다. 없는 컬럼으로는 분석 자체가 불가능하므로 clarifying이 아닌
        # blocking으로 처리한다 (group_column 처리와 동일한 기준).
        key_columns = self._as_str_list(canon.get("key_columns"))
        if key_columns and columns_set:
            missing_cols = [c for c in key_columns if c not in columns_set]
            if missing_cols:
                blocking.append(
                    f"The declared key columns {missing_cols} are not in the table. "
                    f"Available columns: {columns}" if en else
                    f"선언한 핵심 컬럼 {missing_cols}이(가) 테이블에 없습니다. "
                    f"사용 가능한 컬럼: {columns}"
                )

        # 결정론적 체크에서 하드 불일치가 나오면 LLM 의미 검증은 생략(무의미).
        if blocking:
            return ValidationResult(
                ok=False,
                blocking_errors=blocking,
                clarifying_questions=[],
                context_schema=None,
            )

        # === 2. 의미 검증 (LLM 1회, balanced) ===
        try:
            questions = await self._semantic_pass(canon, summary, lang)
            clarifying.extend(questions[:MAX_CLARIFYING_QUESTIONS])
        except Exception as e:
            # LLM 실패는 전체를 막지 않는다 — 결정론적 통과만으로 진행.
            logger.warning(f"Context semantic pass skipped (LLM error): {e}")

        if clarifying:
            return ValidationResult(
                ok=False,
                blocking_errors=[],
                clarifying_questions=clarifying[:MAX_CLARIFYING_QUESTIONS],
                context_schema=None,
            )

        # === 3. 최종 context_schema 확정 ===
        context_schema = self._build_context_schema(canon, summary)
        return ValidationResult(
            ok=True,
            blocking_errors=[],
            clarifying_questions=[],
            context_schema=context_schema,
        )

    # === LLM 의미 검증 ===

    _SEMANTIC_PROMPT = """You are validating whether a researcher's stated hypothesis and analysis
intent are logically consistent with the actual uploaded result table, BEFORE an AI drafts a paper.

## Researcher's stated context
{context_block}

## Actual dataset (ground truth)
{data_block}

## Your task
Judge ONLY logical/semantic consistency (the deterministic column/group existence checks already
passed). Examples of problems to catch:
- The hypothesis mentions a comparison/variable that has no corresponding column or group in the data.
- The analysis intent implies a test (e.g., survival analysis) but the required columns are clearly absent.
- The stated groups do not plausibly map to what the analysis intent needs.

If everything is plausibly consistent, return NO questions. Only raise a question when a real
ambiguity would cause the AI to fabricate. Ask at most 2 short, specific questions
in {question_language}.

Return JSON only:
{{"consistent": true or false,
  "questions": ["question 1", "question 2"]}}
"""

    async def _semantic_pass(
        self, canon: dict[str, Any], summary: dict[str, Any], lang: str = "ko"
    ) -> list[str]:
        """가설/분석의도가 데이터와 부합하는지 LLM으로 1회 판단. 질문 리스트 반환(없으면 [])."""
        # 검증할 의미 정보(가설/분석의도)가 아예 없으면 LLM 호출 불필요.
        if not (canon.get("hypothesis") or canon.get("analysis_intent")):
            return []

        settings = get_settings()
        client = OllamaClient(model=settings.llm_model_balanced, timeout=240)
        try:
            prompt = self._SEMANTIC_PROMPT.format(
                context_block=self._format_context(canon),
                data_block=self._format_data(summary),
                question_language="English" if lang == "en" else "Korean",
            )
            response = await client.generate(prompt=prompt, temperature=0.1)
        finally:
            try:
                await client.close()
            except Exception:
                pass

        data = parse_json_response(response)
        if not isinstance(data, dict):
            logger.warning("Semantic pass: JSON parse failed; treating as consistent")
            return []

        consistent = data.get("consistent", True)
        raw_questions = data.get("questions", [])
        questions: list[str] = []
        if isinstance(raw_questions, list):
            for q in raw_questions:
                if isinstance(q, str) and q.strip():
                    questions.append(q.strip())
        elif isinstance(raw_questions, str) and raw_questions.strip():
            questions.append(raw_questions.strip())

        # consistent=False인데 질문이 없으면 일반 확인 질문 하나를 생성.
        en = lang == "en"
        if consistent is False and not questions:
            questions.append(
                "We need to check that your hypothesis and analysis intent match the "
                "uploaded data. Could you describe the comparison (groups or variables) "
                "you want to analyse a little more precisely?" if en else
                "입력하신 가설/분석 의도가 업로드된 데이터와 잘 맞는지 확인이 필요합니다. "
                "분석하려는 비교(그룹/변수)를 조금 더 구체적으로 알려주시겠어요?"
            )
        # consistent=True면 질문 무시(모델이 습관적으로 질문을 달았을 수 있음).
        if consistent is True:
            return []
        return questions

    # === 스키마 조립/정규화 헬퍼 ===

    def _canonicalize(self, si: dict[str, Any]) -> dict[str, Any]:
        """별칭을 흡수해 정규 키로 정리한 dict 반환 (빈 값은 제외)."""

        def first(*keys: str) -> Any:
            for k in keys:
                v = si.get(k)
                if v not in (None, "", [], {}):
                    return v
            return None

        canon: dict[str, Any] = {
            "field": first("field", "research_field", "domain"),
            "research_goal": first("research_goal", "brief", "objective", "goal"),
            "hypothesis": first("hypothesis"),
            "study_type": first("study_type", "study"),
            "group_column": first("group_column", "group_col"),
            "expected_groups": first("expected_groups", "group_values", "groups"),
            "analysis_intent": first("analysis_intent", "analysis_goal", "intent"),
            "key_columns": first("key_columns", "key_cols", "columns_of_interest"),
            "keywords": first("keywords", "key_terms"),
            "significance": first("significance", "thresholds"),
        }
        return {k: v for k, v in canon.items() if v not in (None, "", [], {})}

    def _build_context_schema(
        self, canon: dict[str, Any], summary: dict[str, Any]
    ) -> dict[str, Any]:
        """검증 통과 후 4개 에이전트에 주입할 최종 context_schema.

        구조화 입력(canon) + 검증된 데이터 요약(그라운딩용)을 합친다.
        """
        schema = dict(canon)
        schema["validated"] = True
        # 데이터 그라운딩 정보 (Introduction/Discussion이 데이터 요약을 직접 못 받으므로 주입)
        if summary.get("n_rows") is not None:
            schema["data_rows"] = summary.get("n_rows")
        if summary.get("n_cols") is not None:
            schema["data_cols"] = summary.get("n_cols")
        columns = summary.get("columns")
        if columns:
            schema["data_columns"] = [str(c) for c in columns[:40]]
        gvc = summary.get("group_value_counts")
        if gvc:
            schema["group_sizes"] = {str(k): int(v) for k, v in gvc.items()}
        return schema

    @staticmethod
    def _as_str_list(value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        if isinstance(value, str) and value.strip():
            # 콤마 구분 문자열도 허용
            return [p.strip() for p in value.split(",") if p.strip()]
        return []

    @staticmethod
    def _format_context(canon: dict[str, Any]) -> str:
        import json

        parts = []
        for key, val in canon.items():
            if isinstance(val, (list, dict)):
                parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:400]}")
            else:
                parts.append(f"- {key}: {str(val)[:400]}")
        return "\n".join(parts) if parts else "(no structured context provided)"

    @staticmethod
    def _format_data(summary: dict[str, Any]) -> str:
        import json

        parts = []
        n_rows = summary.get("n_rows")
        n_cols = summary.get("n_cols")
        if n_rows is not None and n_cols is not None:
            parts.append(f"- {n_rows} rows x {n_cols} columns")
        columns = summary.get("columns")
        if columns:
            parts.append(f"- Columns: {', '.join(str(c) for c in columns[:30])}")
        gvc = summary.get("group_value_counts")
        if gvc:
            parts.append(
                f"- Group value counts: {json.dumps({str(k): int(v) for k, v in gvc.items()}, ensure_ascii=False)[:300]}"
            )
        head = summary.get("head_str")
        if head:
            parts.append(f"- Head (first rows):\n{head[:1200]}")
        return "\n".join(parts) if parts else "(no dataset summary provided)"

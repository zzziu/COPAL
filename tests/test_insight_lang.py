"""COPAL Insight 언어 전달 — 영문 모드에서 플랜 요약이 영어로 나오는지.

2026-12-21: UI 가 structured_input 에 lang 을 넣지 않아 백엔드가 기본값 ko 로 떨어졌고,
영문 모드에서도 플랜 검토 화면이 한국어로 나왔다. 그 회귀를 고정한다.
LLM·네트워크 없이 돈다.
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.insight.plan_classifier import build_plan_summary  # noqa: E402

SCHEMA = {"field": "Bioinformatics", "research_goal": "Identify differentially expressed genes.",
          "hypothesis": "Treatment alters gene expression.", "study_type": "differential expression",
          "key_columns": ["gene_symbol", "padj"], "analysis_intent": "Summarise and visualise."}
DF = {"n_rows": 3000, "n_cols": 6, "columns": ["gene_symbol", "baseMean", "log2FoldChange", "lfcSE", "pvalue", "padj"]}


def _has_hangul(text: str) -> bool:
    return any("\uac00" <= ch <= "\ud7a3" for ch in text)


def test_plan_summary_en_has_no_hangul() -> None:
    out = build_plan_summary(SCHEMA, DF, "en")
    assert not _has_hangul(out), f"영문 플랜에 한국어가 섞였다:\n{out}"
    for label in ("Field:", "Research goal:", "Hypothesis:", "Data:", "Key columns:"):
        assert label in out, f"영문 라벨 없음: {label}"
    print("  ✓ test_plan_summary_en_has_no_hangul")


def test_plan_summary_ko_still_korean() -> None:
    out = build_plan_summary(SCHEMA, DF, "ko")
    for label in ("분야:", "연구 목표:", "가설:", "데이터:", "핵심 컬럼:"):
        assert label in out, f"한국어 라벨 없음: {label}"
    print("  ✓ test_plan_summary_ko_still_korean")


def test_ui_sends_lang_in_structured_input() -> None:
    """UI 가 structured_input 에 lang 을 넣는지 — 이것이 빠져 회귀가 났다."""
    src = (ROOT / "web" / "components" / "insight_form.py").read_text()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_build_structured_input")
    keys = [k.value for node in ast.walk(fn) if isinstance(node, ast.Dict)
            for k in node.keys if isinstance(k, ast.Constant)]
    assert "lang" in keys, "_build_structured_input 이 lang 을 넣지 않는다"
    assert "ui_lang" in ast.get_source_segment(src, fn), "lang 값이 ui_lang 에서 오지 않는다"
    print("  ✓ test_ui_sends_lang_in_structured_input")


def test_orchestrator_reads_lang_from_structured_input() -> None:
    src = (ROOT / "agents" / "insight" / "orchestrator.py").read_text()
    assert '(structured_input or {}).get("lang")' in src, "오케스트레이터가 structured_input 의 lang 을 읽지 않는다"
    print("  ✓ test_orchestrator_reads_lang_from_structured_input")


def test_validator_messages_follow_lang() -> None:
    """검증 실패 메시지가 사용자 언어로 나오는지 (영문 모드에 한국어가 섞이면 안 된다)."""
    import asyncio
    from agents.insight.context_validator import ContextValidator
    df = {"n_rows": 2, "n_cols": 3, "columns": ["a", "b", "c"]}
    bad = {"field": "Bioinformatics", "group_column": "missing_col", "key_columns": ["nope"]}
    en = asyncio.run(ContextValidator().validate(bad, df, "en"))
    assert en.blocking_errors, "영문 검증이 오류를 내지 않았다"
    for m in en.blocking_errors:
        assert not _has_hangul(m), f"영문 검증 메시지에 한국어: {m}"
    ko = asyncio.run(ContextValidator().validate(bad, df, "ko"))
    assert any(_has_hangul(m) for m in ko.blocking_errors), "한국어 검증 메시지가 사라졌다"
    print("  ✓ test_validator_messages_follow_lang")


def test_table_errors_follow_lang() -> None:
    """업로드 표 파싱 오류가 사용자 언어로 나오는지."""
    import io
    from agents.base.llm_client import reset_response_lang, set_response_lang
    from agents.insight.table_analyzer import TableAnalysisError, load_and_analyze
    for lang, want_hangul in (("en", False), ("ko", True)):
        token = set_response_lang(lang)
        try:
            try:
                load_and_analyze(io.BytesIO(b""), None, ".csv")
            except TableAnalysisError as e:
                assert _has_hangul(str(e)) is want_hangul, f"{lang}: {e}"
            else:
                raise AssertionError("빈 파일인데 오류가 없다")
        finally:
            reset_response_lang(token)
    print("  ✓ test_table_errors_follow_lang")


def test_upload_endpoint_accepts_lang() -> None:
    """업로드 엔드포인트가 lang 을 받아 컨텍스트에 넣는지 — 없으면 표 오류가 늘 한국어로 나간다."""
    src = (ROOT / "gateway" / "routers" / "insight.py").read_text()
    assert 'lang: str = Form(' in src, "업로드 엔드포인트에 lang 폼 필드가 없다"
    assert "set_response_lang(" in src and "reset_response_lang(" in src, "응답 언어를 설정/복원하지 않는다"
    client = (ROOT / "web" / "api_client.py").read_text()
    assert '"lang": lang or _ui_lang()' in client, "api_client 가 업로드에 lang 을 보내지 않는다"
    print("  ✓ test_upload_endpoint_accepts_lang")


def test_upload_endpoint_runs() -> None:
    """업로드 핸들러를 실제로 실행한다.

    2026-12-22 배포본은 set_response_lang 을 import 하지 않고 써서 모든 업로드가
    500(NameError)으로 떨어졌다. 위 테스트는 소스에 그 이름이 있는지만 봐서 통과했다.
    여기서는 게이트웨이 없이 핸들러 함수를 직접 불러 끝까지 도는지 본다.
    """
    import asyncio
    import io
    import tempfile
    from unittest import mock

    from fastapi import HTTPException, UploadFile

    from gateway.routers import insight as mod

    class _SM:
        def __init__(self):
            self.created = []

        async def create(self, **kw):
            self.created.append(kw)

        async def add_event(self, *a, **kw):
            pass

    csv = b"gene_symbol,log2FoldChange,padj\nA,1.5,0.01\nB,-2.0,0.001\nC,0.1,0.9\n"
    with tempfile.TemporaryDirectory() as tmp:
        sm = _SM()
        with mock.patch.object(mod, "_require_state_manager", lambda: sm), \
                mock.patch.object(mod, "_INSIGHT_UPLOADS_DIR", Path(tmp)):
            for lang in ("en", "ko"):
                out = asyncio.run(mod.upload_table(
                    file=UploadFile(io.BytesIO(csv), filename="t.csv"), group_column=None, lang=lang))
                assert out["df_summary"]["n_rows"] == 3, out
            assert len(sm.created) == 2
            # 읽을 수 없는 표는 400 과 그 언어의 사유로 돌아온다 (500 이 아니다)
            try:
                asyncio.run(mod.upload_table(
                    file=UploadFile(io.BytesIO(b""), filename="e.csv"), group_column=None, lang="en"))
            except HTTPException as e:
                assert e.status_code == 400, e.status_code
                assert not _has_hangul(str(e.detail)), f"영문 오류에 한국어: {e.detail}"
            else:
                raise AssertionError("빈 표를 받아들였다")
    print("  ✓ test_upload_endpoint_runs")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    print("=" * 60)
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failed += 1
            print(f"  ✗ {t.__name__}: {e}")
    print("=" * 60)
    print(f"OVERALL: {len(tests) - failed}/{len(tests)}")
    sys.exit(1 if failed else 0)

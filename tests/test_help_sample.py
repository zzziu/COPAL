"""About 의 Help & Examples 탭과 저장해 둔 샘플 결과(Apps·Builder·Insight).

고정하는 것:
- 샘플 파일에 실행 흔적·기관 정보·한국어가 없다 (공개 저장소에 들어간다).
- 탭에 들어가기만 해서는 샘플을 읽지도 그리지도 않는다 (Streamlit 은 닫힌 탭과
  접힌 상자의 본문도 실행하므로, 버튼 상태로 막은 것이 풀리면 여기서 걸린다).
- 샘플은 한 번에 하나만 열린다.
- "이 예제 읽는 법" 이 짚는 숫자·이름이 저장된 샘플과 예제 표에 실제로 있다.
- 샘플을 그리는 동안 PDF 를 만들지 않고, 게이트웨이를 부르지 않고, 코드를 실행하지 않는다.
- 문구가 화면 언어를 따른다.
LLM·네트워크·게이트웨이 없이 돈다.
"""
import json
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from scripts.capture_sample import build, build_builder, build_insight  # noqa: E402
from web.components import help_section  # noqa: E402

SAMPLE_DIR = ROOT / "web" / "static" / "samples"
TOOLS = ("apps", "builder", "insight")
_HANGUL = re.compile(r"[\uac00-\ud7a3]")

# About 페이지와 같은 방식으로 탭을 만들고 Help 본문을 그리는 최소 앱
_APP = '''
import streamlit as st
from web.components.help_section import render_help_tab
st.session_state.setdefault("ui_lang", "{lang}")
st.session_state.setdefault("workflow", "LIVE-APPS-STATE")
st.session_state.setdefault("insight_result", "LIVE-INSIGHT-STATE")
tabs = st.tabs(["Help", "Other"], key="about_tabs", on_change="rerun")
with tabs[0]:
    if tabs[0].open:
        render_help_tab(lambda k, t, d: st.markdown(f"#### {{t}}\\n{{d}}"))
'''


def _run(lang: str = "en", open_sample: str | None = None, sample_dir: Path | None = None):
    """(AppTest, 호출 기록) 을 돌려준다. open_sample 은 열어 볼 도구 이름."""
    calls = {"load": 0, "panel": []}
    real_load = help_section.load_sample
    from web.components import result_panel
    real_panel = result_panel.render_result_panel

    def load(name):
        calls["load"] += 1
        return real_load(name)

    def panel(*a, **kw):
        calls["panel"].append(kw)
        return real_panel(*a, **kw)

    # 불리면 안 되는 것들. 예외를 던지면 화면 코드의 except 가 삼킬 수 있으므로
    # (결과 패널의 PDF 블록이 그렇다) 호출을 세어 두고 아래에서 0 인지 확인한다.
    banned = {
        "pdf": "web.components.pdf_report.generate_pdf_report",
        "api": "web.api_client.get_api_client",
        "insight_api": "web.components.insight_progress.get_api_client",
        "insight_reset": "web.components.insight_progress._reset_insight",
        "execute": "gateway.code_executor.execute_code",
        "html_iframe": "streamlit.components.v1.html",
    }
    mocks = {k: mock.MagicMock(name=k) for k in banned}
    calls["banned"] = mocks
    patches = [
        mock.patch.object(help_section, "load_sample", load),
        mock.patch.object(result_panel, "render_result_panel", panel),
    ] + [mock.patch(target, mocks[k]) for k, target in banned.items()]
    if sample_dir is not None:
        patches.append(mock.patch.object(help_section, "_SAMPLE_DIR", sample_dir))
    for p in patches:
        p.start()
    try:
        at = AppTest.from_string(_APP.format(lang=lang), default_timeout=60).run()
        if open_sample:
            at.button(key=f"sample_toggle_{open_sample}").click().run()
    finally:
        for p in patches:
            p.stop()
    assert not at.exception, [e.value for e in at.exception]
    for name, m in mocks.items():
        assert m.call_count == 0, f"저장된 샘플을 보이는 동안 불리면 안 되는 것이 불렸다: {name}"
    return at, calls


def _text(at) -> str:
    out = []
    for kind in ("markdown", "caption", "info", "warning", "button", "expander", "text"):
        for el in getattr(at, kind):
            out.append(str(getattr(el, "value", "") or getattr(el, "label", "")))
            out.append(str(getattr(el, "label", "")))
    return "\n".join(out)


def test_sample_files_are_clean() -> None:
    for tool in TOOLS:
        name, required = help_section._SAMPLES[tool]
        raw = (SAMPLE_DIR / f"{name}.json").read_text(encoding="utf-8")
        data = json.loads(raw)
        assert data["schema"] == help_section.SAMPLE_SCHEMA and data["kind"] == tool, name
        for key, kind in required:
            assert isinstance(data.get(key), kind) and data[key], f"{name}: {key} 가 비었다"
        for key in ("captured", "code", "query", "lang"):
            assert data["meta"].get(key), f"{name}: meta.{key} 가 비었다"
        assert not _HANGUL.search(raw), f"{name}: 영문 샘플에 한국어가 들어 있다"
        for key in ('"session_id"', '"timestamp"', '"created_at"', '"llm_reason"'):
            assert key not in raw, f"{name}: 실행 흔적이 남았다: {key}"
        assert '"abstract"' not in raw, f"{name}: 논문 초록은 저장소에 넣지 않는다"
        for pat in (r"/home/", r"/tmp/", r"\b(?:10|172|192)\.\d+\.\d+\.\d+\b", r"localhost",
                    r"\.re\.kr"):
            assert not re.search(pat, raw), f"{name}: 내부 정보로 보이는 문자열: {pat}"
    apps = json.loads((SAMPLE_DIR / "apps_brca1.json").read_text(encoding="utf-8"))
    assert apps["session_state"]["status"] in ("completed", "partial")
    insight = json.loads((SAMPLE_DIR / "insight_deg.json").read_text(encoding="utf-8"))
    assert insight["result"]["results"]["chart_png_b64"], "Insight 샘플에 차트가 없다"
    assert insight["result"]["references"], "Insight 샘플에 참고문헌이 없다"
    builder = json.loads((SAMPLE_DIR / "builder_volcano.json").read_text(encoding="utf-8"))
    kinds = [e["type"] for e in builder["timeline"]]
    assert "code" in kinds and "preview" in kinds, kinds
    print("  ✓ test_sample_files_are_clean")


def test_capture_strips_and_refuses() -> None:
    session = {
        "session_id": "abc", "user_query": "q", "current_story": "MOL_03",
        "status": "completed", "total_steps": 1, "created_at": "t",
        "plan": {"story_id": "MOL_03", "story_name_en": "n", "workflow": ["A"],
                 "matches": [{"llm_reason": "이유"}]},
        "metadata": {"lang": "en"},
        "agent_results": {"A": {"agent_name": "A", "status": "success", "timestamp": "t",
                                "result": {"x": 1, "m": [{"llm_reason": "이유", "k": 2}]},
                                "reasoning": "r", "execution_time": 1.0, "metadata": {},
                                "next_suggested_agents": ["B"]}},
    }
    out = json.dumps(build(session, "v", 1.0), ensure_ascii=False)
    for gone in ("session_id", "created_at", "timestamp", "llm_reason", "next_suggested_agents",
                 "matches"):
        assert gone not in out, f"빠져야 할 칸이 남았다: {gone}"
    assert '"k": 2' in out, "남겨야 할 값이 사라졌다"
    try:
        build({**session, "status": "running"}, "v", None)
    except ValueError:
        pass
    else:
        raise AssertionError("끝나지 않은 세션을 받아들였다")

    paper = build_insight({
        "session_id": "abc", "status": "completed", "plan_lang": "en",
        "df_summary": {"head_str": "원본 표"}, "structured_input": {"x": 1},
        "result": {"status": "success", "context_schema": {"research_goal": "g"},
                   "introduction": {"introduction_text": "i", "articles": [{"abstract": "a"}]},
                   "results": {"results_text": "r", "chart_png_b64": "QQ==", "analysis_code": "code"},
                   "methods": {"methods_text": "m"},
                   "discussion": {"discussion_text": "d", "limitations": ["l"], "articles": []},
                   "references": [{"number": 1, "title": "t", "pmid": "1", "abstract": "a"}]},
    }, "v", 1.0)
    out = json.dumps(paper, ensure_ascii=False)
    for gone in ("session_id", "df_summary", "structured_input", "analysis_code", "abstract", "articles"):
        assert gone not in out, f"Insight: 빠져야 할 칸이 남았다: {gone}"
    assert paper["meta"]["query"] == "g" and paper["result"]["references"][0]["pmid"] == "1"

    tl = build_builder({"timeline": [
        {"type": "user", "text": "u", "extra": 1},
        {"type": "code", "code": "c", "language": "r", "description": "d", "secret": 1},
        {"type": "preview", "for_code": 1, "result": {"status": "success", "execution_time": 1.0,
                                                      "outputs": {"png": []}, "stdout": "", "stderr": "",
                                                      "workdir": "/x"}},
    ]}, "v", 1.0, "en")
    out = json.dumps(tl, ensure_ascii=False)
    for gone in ("extra", "secret", "workdir", "for_code"):
        assert gone not in out, f"Builder: 빠져야 할 칸이 남았다: {gone}"
    try:
        build_builder({"timeline": [{"type": "user", "text": "u"}]}, "v", None, "en")
    except ValueError:
        pass
    else:
        raise AssertionError("코드가 없는 대화를 받아들였다")
    print("  ✓ test_capture_strips_and_refuses")


def test_nothing_loaded_until_asked() -> None:
    at, calls = _run()
    assert not at.exception, [e.value for e in at.exception]
    assert calls["load"] == 0, "버튼을 누르기 전에 샘플 파일을 읽었다"
    assert not calls["panel"], "버튼을 누르기 전에 결과 화면을 그렸다"
    print("  ✓ test_nothing_loaded_until_asked")


_LIVE = ("ui_lang", "workflow", "insight_result", "about_tabs", "sample_open")


def _assert_isolated(at) -> None:
    """실행 화면의 상태를 건드리지 않았다."""
    assert at.session_state["workflow"] == "LIVE-APPS-STATE"
    assert at.session_state["insight_result"] == "LIVE-INSIGHT-STATE"
    for key in at.session_state._state.filtered_state:
        assert key in _LIVE or key.startswith("sample_"), f"샘플이 예상 밖의 상태를 썼다: {key}"
    assert not list(at.get("download_button")), "읽기 전용 샘플에 내려받기 버튼이 있다"
    assert not list(at.get("chat_input")), "읽기 전용 샘플에 입력창이 있다"


def test_apps_sample_renders_readonly() -> None:
    at, calls = _run(open_sample="apps")
    assert calls["load"] == 1
    assert len(calls["panel"]) == 1
    kw = calls["panel"][0]
    assert kw.get("readonly") is True and kw.get("key_prefix"), kw
    assert len(at.tabs) >= 5 + 2, "결과 탭이 그려지지 않았다"
    assert "BRCA1" in _text(at) and "How to read this example" in _text(at)
    _assert_isolated(at)
    print("  ✓ test_apps_sample_renders_readonly")


def test_insight_sample_renders_readonly() -> None:
    at, calls = _run(open_sample="insight")
    assert calls["load"] == 1 and not calls["panel"]
    text = _text(at)
    for heading in ("Introduction", "Results", "Methods", "Discussion"):
        assert heading in text, f"섹션이 없다: {heading}"
    assert "AI-generated draft" in text, "워터마크가 없다"
    assert len(at.get("image")) >= 1, "차트가 그려지지 않았다"
    assert "PMID:" in text, "참고문헌이 없다"
    assert [b.key for b in at.button] == ["sample_toggle_apps", "sample_toggle_builder",
                                          "sample_toggle_insight"], [b.key for b in at.button]
    _assert_isolated(at)
    print("  ✓ test_insight_sample_renders_readonly")


def test_builder_sample_renders_readonly() -> None:
    at, calls = _run(open_sample="builder")
    assert calls["load"] == 1 and not calls["panel"]
    assert len(at.code) >= 1, "생성된 코드가 보이지 않는다"
    assert len(at.get("plotly_chart")) == 1, "미리보기 차트가 그려지지 않았다"
    assert "Execution Result" in _text(at), "실행 결과가 보이지 않는다"
    # 실행·편집·초기화 버튼이 없다 — 샘플 여닫기 버튼 셋뿐이다
    assert [b.key for b in at.button] == ["sample_toggle_apps", "sample_toggle_builder",
                                          "sample_toggle_insight"], [b.key for b in at.button]
    _assert_isolated(at)
    for key in at.session_state._state.filtered_state:
        assert not key.startswith("builder_"), f"Builder 실행 상태를 썼다: {key}"
    # 도움말은 Builder 화면 모듈을 들여오지 않는다 (에이전트·실행기가 딸려 온다. About 페이지에서는
    # web/config.py 가 최상위 config 패키지를 가려 import 자체가 실패한다)
    src = (ROOT / "web" / "components" / "help_section.py").read_text(encoding="utf-8")
    assert "import copal_builder" not in src and "from web.components.copal_builder" not in src
    print("  ✓ test_builder_sample_renders_readonly")


def test_one_sample_at_a_time() -> None:
    at, calls = _run(open_sample="apps")
    at.button(key="sample_toggle_insight").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["sample_open"] == "insight"
    assert len(at.get("image")) == 1, "Insight 예제가 열리지 않았다 (차트가 없다)"
    assert len(at.tabs) == 2, f"Apps 예제가 닫히지 않았다 (탭 {len(at.tabs)}개)"
    at.button(key="sample_toggle_insight").click().run()   # 같은 버튼을 다시 누르면 닫힌다
    assert at.session_state["sample_open"] is None
    assert len(at.get("image")) == 0 and "Saved example" not in _text(at), "예제가 닫히지 않았다"
    print("  ✓ test_one_sample_at_a_time")


def test_howto_matches_the_samples() -> None:
    """'이 예제 읽는 법' 이 짚는 숫자와 이름이 저장된 샘플·예제 표에 실제로 있다.

    샘플을 다시 만들면 내용이 달라진다. 그때 안내문이 옛 내용을 말하면 여기서 걸린다.
    """
    import pandas as pd

    def sample(tool):
        return json.loads((SAMPLE_DIR / f"{help_section._SAMPLES[tool][0]}.json").read_text(encoding="utf-8"))

    howto = {tool: " ".join(en) for tool, (en, _ko) in help_section._HOWTO.items()}

    # Apps — 에이전트 4개가 모두 성공, 사람 BRCA1 은 P38398
    apps = sample("apps")
    workflow = apps["session_state"]["plan"]["workflow"]
    assert len(workflow) == 4 and "4/4" in howto["apps"]
    assert all(apps["agent_results"][a]["status"] == "success" for a in workflow)
    proteins = apps["agent_results"]["Sequence_Agent"]["result"]["proteins"]
    human = [p for p in proteins if p.get("accession") == "P38398"]
    assert human and "sapiens" in human[0].get("organism", ""), "P38398 이 사람 항목으로 들어 있지 않다"
    assert len({p.get("organism") for p in proteins}) > 1 and "several species" in howto["apps"]

    # Builder — 플랜은 PDF, 코드는 HTML, 표는 스크립트 안에서 만든다, 성공
    tl = sample("builder")["timeline"]
    plan = next(e["text"] for e in tl if e["type"] == "assistant")
    code = next(e["code"] for e in tl if e["type"] == "code")
    preview = next(e["result"] for e in tl if e["type"] == "preview")
    assert "PDF" in plan and "plot.html" in code and ".pdf" not in code.lower()
    assert "data.frame(" in code and preview["status"] == "success"
    assert preview["outputs"]["plotly"], "미리보기 그림 데이터가 없다"

    # Insight — 3000 = 220 + 2777 + 3, FOXR1·MIR493 은 본문에 나오지만 유의하지 않다
    df = pd.read_csv(ROOT / "web" / "static" / "examples" / "insight_deg_example.csv")
    sig = (df.padj < 0.05) & (df.log2FoldChange.abs() > 1)
    assert (len(df), int(sig.sum()), int((df.padj >= 0.05).sum()),
            int(((df.padj < 0.05) & ~sig).sum())) == (3000, 220, 2777, 3)
    results = sample("insight")["result"]["results"]["results_text"]
    for token in ("3000", "220", "2777", "FOXR1", "MIR493"):
        assert token in results, f"Insight 샘플 본문에 없다: {token}"
    for gene in ("FOXR1", "MIR493"):
        assert not bool(sig[df.gene_symbol == gene].any()), f"{gene} 이 유의하다"
    for token in ("3,000", "220", "2,777", "FOXR1", "MIR493"):
        assert token in howto["insight"], f"안내문에 없다: {token}"
    # 두 언어의 안내문이 같은 수의 항목을 가진다
    for tool, (en, ko) in help_section._HOWTO.items():
        assert len(en) == len(ko), tool
    print("  ✓ test_howto_matches_the_samples")


def test_text_follows_language() -> None:
    en, _ = _run("en")
    ko, _ = _run("ko")
    en_text, ko_text = _text(en), _text(ko)
    assert not _HANGUL.search(en_text), "영문 모드에 한국어: " + _HANGUL.search(en_text).group(0)
    assert _HANGUL.search(ko_text), "한글 모드에 한국어 문구가 없다"
    assert "[unverified value]" in en_text and "[확인 안 된 값]" in ko_text
    # 예제를 연 상태에서도 둘러싼 문구는 화면 언어를 따른다 (저장된 내용은 영어 그대로)
    for tool in TOOLS:
        ko_open, _ = _run("ko", open_sample=tool)
        t = _text(ko_open)
        assert "이 예제 읽는 법" in t and "샘플 정보" in t and "닫기" in t, tool
        en_open, _ = _run("en", open_sample=tool)
        outside = "\n".join(str(el.value) for el in en_open.caption) + "\n".join(b.label for b in en_open.button)
        assert not _HANGUL.search(outside), f"{tool}: 영문 모드의 안내에 한국어가 있다"
    print("  ✓ test_text_follows_language")


def test_markers_match_the_code() -> None:
    """해석 표가 인용한 표시 문구가 에이전트가 실제로 붙이는 문구와 같다."""
    from agents.base import fact_common
    from agents.base.llm_client import reset_response_lang, set_response_lang
    src = (ROOT / "web" / "components" / "help_section.py").read_text(encoding="utf-8")
    unsourced = (ROOT / "agents" / "domain" / "drug" / "molecule_facts.py").read_text(encoding="utf-8")
    for lang in ("ko", "en"):
        token = set_response_lang(lang)
        try:
            for marker in (fact_common.unverified_marker(), fact_common.measured_marker()):
                assert marker in src, f"도움말에 없는 표시 문구({lang}): {marker}"
        finally:
            reset_response_lang(token)
    for marker in ("[확인 안 된 값 — 공개 DB 에 없고 이 분석이 계산하지 않았다]",
                   "[unverified — not in the public DB and not computed by this analysis]"):
        assert marker in src and marker in unsourced, f"표시 문구가 어긋난다: {marker}"
    print("  ✓ test_markers_match_the_code")


def test_missing_or_broken_sample_is_reported() -> None:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        wrong_kind = json.dumps({"schema": 1, "kind": "other", "meta": {}, "result": {"x": 1},
                                 "timeline": [1], "session_state": {"a": 1}, "agent_results": {"a": 1}})
        for content in (None, "{not json", json.dumps({"schema": 999}), wrong_kind):
            for tool in TOOLS:
                if content is not None:
                    (d / f"{help_section._SAMPLES[tool][0]}.json").write_text(content, encoding="utf-8")
                at, calls = _run(open_sample=tool, sample_dir=d)
                assert not at.exception, [e.value for e in at.exception]
                assert not calls["panel"], "깨진 샘플로 결과 화면을 그렸다"
                assert not list(at.code), "깨진 샘플로 코드를 그렸다"
                assert any("not available" in w.value for w in at.warning), f"{tool}: 안내 문구가 없다"
    print("  ✓ test_missing_or_broken_sample_is_reported")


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

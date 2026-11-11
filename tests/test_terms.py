"""이용 약관 — 문안, 화면, 그리고 5조가 말하는 숫자가 코드와 같은지 확인한다 (오프라인).

  1. 두 언어 문안이 같은 조항을 갖고, 영문에는 한글이 없다
  2. Gemma 가 요구하는 두 링크(이용 제한 정책, 약관)가 문안에 있다
  3. 5조의 숫자·데이터베이스 목록이 서버 코드와 같다
  4. About 의 Terms 탭과 모든 화면 아래의 한 줄이 그려진다
  5. 랜딩과 README 에서 약관에 닿는다
"""
import re
from pathlib import Path

from streamlit.testing.v1 import AppTest

from web.components import terms

ROOT = Path(__file__).resolve().parents[1]
_HANGUL = re.compile(r"[\uac00-\ud7a3]")


def test_both_languages_have_the_same_sections():
    en, ko = terms.terms_markdown("en"), terms.terms_markdown("ko")
    assert not _HANGUL.search(en)
    for n in range(1, 9):
        assert f"**{n}. " in en and f"**{n}. " in ko, n
    assert en.count("\n- ") == ko.count("\n- ") == 9
    assert f"Version {terms.TERMS_VERSION}" in en and f"{terms.TERMS_VERSION}판" in ko
    assert terms.TERMS_EFFECTIVE[0] in en and terms.TERMS_EFFECTIVE[1] in ko
    assert "{" not in en and "{" not in ko, "채워지지 않은 자리가 있다"
    assert "[" + "date" not in en and "[날짜" not in ko


def test_gemma_conditions_are_met_in_the_text():
    for text in (terms.terms_markdown("en"), terms.terms_markdown("ko")):
        assert terms.GEMMA_POLICY_URL in text   # 3.2 이용 제한을 조항으로 넣고 알린다
        assert terms.GEMMA_TERMS_URL in text    # 약관 사본(링크)
    assert "provided under and subject to the [Gemma Terms of Use]" in terms.terms_markdown("en")
    assert "The full policy governs" in terms.terms_markdown("en")


def test_section_5_matches_the_server():
    from gateway.routers import insight
    from gateway.state import SessionStateManager
    f = terms._facts()
    assert f["session_hours"] * 3600 == SessionStateManager.DEFAULT_TTL
    assert insight.UPLOAD_MAX_AGE_HOURS * 3600 + insight.UPLOAD_SWEEP_SECONDS <= f["upload_hours"] * 3600
    en, ko = terms.terms_markdown("en"), terms.terms_markdown("ko")
    assert "about two hours" in en and "deleted within 24 hours" in en
    assert "약 두 시간" in ko and "24시간 안에 삭제" in ko
    for db in terms.DATABASES:
        assert db in en and db in ko
    # 질문 전체를 기록하지 않는다 — "질문의 앞부분"이라는 문장의 근거
    for rel in ("agents/core/knowledge_agent.py", "agents/core/structure_agent.py", "gateway/main.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert not re.search(r"logger\.\w+\(f?[\"'][^\n]*\{query\}", src), rel


def _page(path: str, lang: str) -> AppTest:
    at = AppTest.from_file(str(ROOT / path), default_timeout=60)
    at.session_state["ui_lang"] = lang
    return at.run()


def test_terms_tab_renders_in_both_languages():
    for lang, title, marker in (("en", "Terms of Use", "Research use only"), ("ko", "이용 약관", "연구용")):
        at = _page("web/pages/2_📖_About.py", lang)
        assert not at.exception, at.exception
        body = "\n".join(m.value for m in at.markdown)
        assert marker in body and terms.GEMMA_POLICY_URL in body, lang
        if lang == "en":
            terms_text = next(m.value for m in at.markdown if "Research use only" in m.value)
            assert not _HANGUL.search(terms_text)
        assert title in "\n".join(str(getattr(t, "label", "")) for t in at.tabs) or title in body


def test_footer_is_wired_into_every_page():
    src = (ROOT / "web/app.py").read_text(encoding="utf-8")
    assert src.rstrip().endswith("render_footer()"), "하단 줄은 페이지 실행 뒤에 그린다"
    assert src.index("_pg.run()") < src.index("\nrender_footer()")

    def app(lang):
        import streamlit as st
        from web.components.terms import render_footer
        st.session_state["ui_lang"] = lang
        render_footer()

    for lang, phrase in (("en", "By using COPAL you agree to the"), ("ko", "COPAL을 이용하면")):
        at = AppTest.from_function(app, args=(lang,)).run()
        assert not at.exception
        text = at.caption[0].value
        assert phrase in text and f"about?tab=terms&lang={lang}" in text and "Apache 2.0" in text
        if lang == "en":
            assert not _HANGUL.search(text)


def test_landing_and_readme_link_to_the_terms():
    landing = (ROOT / "web/landing/index.html").read_text(encoding="utf-8")
    assert landing.count("/app/about?tab=terms") >= 2
    assert "By using COPAL you agree to the Terms of Use." in landing
    assert "about?tab=terms" in (ROOT / "scripts/generate_landing.py").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert terms.GEMMA_TERMS_URL in readme and terms.GEMMA_POLICY_URL in readme
    assert terms.GEMMA_TERMS_URL in (ROOT / "NOTICE").read_text(encoding="utf-8")

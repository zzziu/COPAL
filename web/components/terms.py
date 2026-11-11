"""이용 약관 — 공개 서버의 Terms of Use 본문과 모든 화면 아래의 한 줄.

왜 있는가
  공개 서버는 Gemma 3 을 웹으로 제공한다. Gemma Terms of Use 1.1(b)는 이것을 Distribution
  (Hosted Service)으로 보고, 3.1 은 (가) 3.2 의 이용 제한을 이용자와의 약관에 넣어 알릴 것,
  (나) 약관 사본을 줄 것을 요구한다. 2조가 (가), 3조의 링크가 (나)다.

고칠 때
  - 영문이 정본이고 한국어는 번역이다. 두 쪽을 함께 고친다.
  - 5조는 서버가 실제로 하는 일을 적는다. 숫자는 코드에서 가져온다(_facts). 동작을 바꾸면
    문장도 바꾸고, tests/test_terms.py 가 둘을 대조한다.
  - 내용을 바꾸면 TERMS_VERSION 과 TERMS_EFFECTIVE 를 올린다.
"""
from __future__ import annotations

import streamlit as st

TERMS_VERSION = "1.0"
TERMS_EFFECTIVE = ("December 23, 2026", "2026년 12월 23일")

GEMMA_TERMS_URL = "https://gemma.ai/resources/terms/"
GEMMA_POLICY_URL = "https://gemma.ai/resources/prohibited-use/"
APACHE_URL = "https://www.apache.org/licenses/LICENSE-2.0"

DATABASES = ("PubMed", "UniProt", "AlphaFold", "STRING", "NCBI", "IEDB", "ChEMBL", "ENZYME",
             "iGEM Registry")


def _facts() -> dict[str, int]:
    """5조에 적는 숫자. 세션 보관은 gateway/state.py, 표 삭제는 gateway/routers/insight.py 가 정한다.

    화면 프로세스가 게이트웨이 모듈을 끌어오지 않도록 여기에 값을 적어 두고,
    tests/test_terms.py 가 코드의 값과 같은지 확인한다.
    """
    return {"session_hours": 2, "upload_hours": 24}


def _is_en() -> bool:
    return st.session_state.get("ui_lang", "ko") == "en"


def terms_markdown(lang: str) -> str:
    f = _facts()
    if lang == "en":
        dbs = ", ".join(DATABASES[:-1]) + " and the " + DATABASES[-1]
        return f"""\
Version {TERMS_VERSION}, effective {TERMS_EFFECTIVE[0]}

These terms apply to the public COPAL server. By using the server you agree to them. They are separate from the [Apache License 2.0]({APACHE_URL}), which covers the COPAL source code.

**1. Research use only**

COPAL is a research tool. It does not give medical, legal or other professional advice. Do not use its output to diagnose, treat or make decisions about a patient.

**2. Uses that are not allowed**

COPAL runs Gemma 3, a language model from Google. You must not use COPAL for any purpose that the [Gemma Prohibited Use Policy]({GEMMA_POLICY_URL}) forbids, or in violation of applicable law. In summary, the policy forbids using the model to

- generate content that infringes someone's rights, including copyright,
- carry out or help with dangerous, illegal or malicious activity, including the unlicensed practice of a profession such as medicine or law,
- create content meant to misinform or mislead, including presenting AI-generated text as written by a person in order to deceive,
- generate sexually explicit content.

The full policy governs. We may block use that breaks these terms.

**3. Models**

Gemma 3 is provided under and subject to the [Gemma Terms of Use]({GEMMA_TERMS_URL}). Qwen3-Coder is provided under the Apache License 2.0.

**4. Output**

Summaries, hypotheses, protocols, code and manuscript text are written by language models and can be wrong. You are responsible for checking them and for how you use them. Check a protocol for safety and test code before you rely on it. If you use COPAL text in a paper or report, disclose the AI assistance as your journal or institution requires.

**5. Your data**

Do not enter or upload data that identifies a person, or data you have no right to share.

- No account is needed. The site sets one session cookie that the web framework requires and uses no analytics or tracking.
- Results stay on the server for about {_en_hours(f["session_hours"])} after your last activity. Uploaded tables are deleted within {f["upload_hours"]} hours.
- During a run COPAL sends search terms taken from your question to public databases ({dbs}). The words of your question are among them. The uploaded table file stays on the server.
- The server keeps access logs with the IP address, time, requested address and browser type, and application logs that can include the beginning of a question. We use them to run and repair the service.
- Feedback you send through the feedback button is stored on the server and copied to a third-party workspace service (Notion).

**6. Public databases**

Records that COPAL retrieves remain subject to the terms of the database they come from.

**7. No warranty**

The server is provided as is, without warranty of any kind. It runs on shared hardware and can be slow, unavailable or changed without notice.

**8. Changes and contact**

We may update these terms. The version and date above show the current text. Contact the COPAL Team through the feedback button.

*Local installation.* If you install COPAL yourself, you operate that installation. You download the models yourself and must follow their terms. Sections 5 and 7 describe the public server only.
"""
    dbs = ", ".join(DATABASES)
    return f"""\
{TERMS_VERSION}판, {TERMS_EFFECTIVE[1]} 시행

이 약관은 COPAL 공개 서버에 적용됩니다. 서버를 이용하면 이 약관에 동의한 것으로 봅니다. COPAL 소스 코드에 적용되는 [Apache License 2.0]({APACHE_URL})과는 별개의 문서입니다.

**1. 연구용**

COPAL은 연구용 도구입니다. 의료, 법률 등 전문적인 조언을 제공하지 않습니다. COPAL의 결과를 환자의 진단이나 치료, 환자에 관한 결정에 쓰지 마세요.

**2. 허용되지 않는 이용**

COPAL은 Google의 언어 모델 Gemma 3을 사용합니다. [Gemma 금지 용도 정책]({GEMMA_POLICY_URL})이 금지하는 목적이나 관련 법령에 어긋나는 방식으로 COPAL을 이용해서는 안 됩니다. 정책이 금지하는 것을 요약하면 다음과 같습니다.

- 저작권을 포함해 타인의 권리를 침해하는 내용을 만드는 것
- 위험하거나 불법적이거나 악의적인 활동을 하거나 돕는 것. 의료, 법률 등 자격이 필요한 전문 행위를 자격 없이 하는 것을 포함합니다
- 허위 정보를 퍼뜨리거나 오인하게 하려는 내용을 만드는 것. 속일 목적으로 AI가 쓴 글을 사람이 쓴 것처럼 내놓는 것을 포함합니다
- 성적으로 노골적인 내용을 만드는 것

요약과 정책 원문이 다르면 원문을 따릅니다. 이 약관을 어기는 이용은 차단할 수 있습니다.

**3. 모델**

Gemma 3은 [Gemma 이용 약관]({GEMMA_TERMS_URL})에 따라 제공되며 그 적용을 받습니다. Qwen3-Coder는 Apache License 2.0에 따라 제공됩니다.

**4. 결과물**

요약, 가설, 프로토콜, 코드, 논문 본문은 언어 모델이 쓰며 틀릴 수 있습니다. 결과를 확인하고 활용하는 책임은 이용자에게 있습니다. 프로토콜은 안전한지 확인하고, 코드는 시험해 본 뒤에 쓰세요. COPAL이 쓴 글을 논문이나 보고서에 쓸 때는 학술지나 소속 기관이 요구하는 대로 AI의 도움을 받았음을 밝히세요.

**5. 이용자의 자료**

개인을 식별할 수 있는 자료나 공유할 권리가 없는 자료를 입력하거나 올리지 마세요.

- 계정이 필요 없습니다. 웹 프레임워크에 필요한 세션 쿠키 하나만 쓰며, 분석·추적 도구는 쓰지 않습니다.
- 결과는 마지막 이용 후 약 {_ko_hours(f["session_hours"])} 동안 서버에 남습니다. 올린 표는 {f["upload_hours"]}시간 안에 삭제됩니다.
- 실행 중에 COPAL은 질문에서 뽑은 검색어를 공개 데이터베이스({dbs})로 보냅니다. 질문에 쓴 단어가 검색어에 포함됩니다. 올린 표 파일은 서버 밖으로 나가지 않습니다.
- 서버는 IP 주소, 시각, 요청 주소, 브라우저 종류가 담긴 접속 기록과, 질문의 앞부분이 포함될 수 있는 프로그램 기록을 남깁니다. 서비스를 운영하고 고치는 데 씁니다.
- 피드백 버튼으로 보낸 의견은 서버에 저장되고 외부 업무 도구(Notion)에 사본이 전송됩니다.

**6. 공개 데이터베이스**

COPAL이 가져온 기록에는 그 기록이 나온 데이터베이스의 약관이 적용됩니다.

**7. 보증 없음**

서버는 어떤 보증도 없이 있는 그대로 제공됩니다. 공용 장비에서 돌기 때문에 느리거나 멈추거나 예고 없이 바뀔 수 있습니다.

**8. 변경과 문의**

이 약관은 바뀔 수 있습니다. 위의 판 번호와 날짜가 현재 문안을 나타냅니다. 문의는 피드백 버튼으로 COPAL Team에 보내 주세요.

*로컬 설치.* COPAL을 직접 설치했다면 그 설치본의 운영자는 설치한 사람입니다. 모델을 직접 내려받으며 각 모델의 약관을 따라야 합니다. 5조와 7조는 공개 서버에만 해당합니다.
"""


_EN_NUM = {1: "one hour", 2: "two hours", 3: "three hours", 4: "four hours"}
_KO_NUM = {1: "한 시간", 2: "두 시간", 3: "세 시간", 4: "네 시간"}


def _en_hours(n: int) -> str:
    return _EN_NUM.get(n, f"{n} hours")


def _ko_hours(n: int) -> str:
    return _KO_NUM.get(n, f"{n}시간")


def render_terms(sec) -> None:
    """About 의 Terms 탭. sec 은 About 페이지의 섹션 머리 함수."""
    en = _is_en()
    sec("Terms", "Terms of Use" if en else "이용 약관",
        "What you agree to when you use the public COPAL server." if en
        else "COPAL 공개 서버를 이용할 때 동의하는 내용입니다.")
    st.markdown(terms_markdown("en" if en else "ko"))


def render_footer() -> None:
    """모든 화면 맨 아래의 한 줄 — 라이선스, 약관 링크, 저작권.

    링크는 새 탭으로 열린다(Streamlit 이 본문 링크를 그렇게 만든다). 같은 탭에서 열면
    화면이 새로 고쳐져 진행 중인 세션이 사라진다.
    """
    en = _is_en()
    lang = "en" if en else "ko"
    href = f"about?tab=terms&lang={lang}"
    if en:
        text = (f"By using COPAL you agree to the [Terms of Use]({href}). "
                f"License: [Apache 2.0]({APACHE_URL}) · © 2026 COPAL Team")
    else:
        text = (f"COPAL을 이용하면 [이용 약관]({href})에 동의한 것으로 봅니다. "
                f"License: [Apache 2.0]({APACHE_URL}) · © 2026 COPAL Team")
    st.divider()
    st.caption(text)

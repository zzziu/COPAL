"""Harness for response language (lang=en 결과에 한국어가 섞이던 문제).

  1. lang=en 이면 LLM 요청 프롬프트 끝에 영어 지시가 붙고, ko·없음이면 그대로다
  2. Orchestrator 가 정한 lang 을 하위 에이전트가 이어받는다
  3. 분류기(Story_Matcher 등, follow_response_lang=False)에는 붙지 않는다
  4. 동시에 도는 두 세션의 lang 이 섞이지 않는다 (에이전트는 싱글톤)

네트워크·LLM 없이 httpx.MockTransport 로 Ollama 응답을 흉내 낸다.

Run:
    ./env/bin/python tests/test_response_lang.py
"""
import asyncio
import sys
from pathlib import Path
from typing import ClassVar

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.base import AgentInput, AgentOutput, BaseAgent, OllamaClient  # noqa: E402
from agents.base.llm_client import _EN_RESPONSE_DIRECTIVE  # noqa: E402


def _ollama(prompts: list[str]) -> OllamaClient:
    """보낸 프롬프트를 prompts 에 모으는 Ollama 클라이언트."""
    def handler(request: httpx.Request) -> httpx.Response:
        import json
        prompts.append(json.loads(request.content)["prompt"])
        return httpx.Response(200, json={"response": "ok"})

    client = OllamaClient(host="http://ollama.test", model="m")
    client._client = httpx.AsyncClient(
        base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    client._client_loop = asyncio.get_running_loop()  # 안 맞추면 _get_client 가 새로 만든다
    return client


class _Agent(BaseAgent):
    """run() 에서 LLM 을 한 번 부르고, child 가 있으면 lang 없이 그 child 를 부른다."""
    agent_name: ClassVar[str] = "Lang_Test_Agent"

    def __init__(self, llm: OllamaClient, child: "BaseAgent | None" = None):
        self._llm, self._child = llm, child

    async def run(self, input: AgentInput) -> AgentOutput:
        await self._llm.generate(prompt=f"질문: {input.query}")
        if self._child:
            await self._child._execute_with_timing(AgentInput(query=input.query))
        return AgentOutput(agent_name=self.agent_name, status="success", result={})


class _Classifier(_Agent):
    agent_name: ClassVar[str] = "Lang_Test_Classifier"
    follow_response_lang: ClassVar[bool] = False


async def _run(agent: BaseAgent, lang: str | None) -> None:
    params = {"lang": lang} if lang else {}
    await agent._execute_with_timing(AgentInput(query="q", parameters=params))


async def test_en_appends_directive() -> tuple[bool, str]:
    prompts: list[str] = []
    await _run(_Agent(_ollama(prompts)), "en")
    return prompts == ["질문: q" + _EN_RESPONSE_DIRECTIVE], f"{prompts!r}"[:120]


async def test_ko_and_missing_unchanged() -> tuple[bool, str]:
    prompts: list[str] = []
    llm = _ollama(prompts)
    await _run(_Agent(llm), "ko")
    await _run(_Agent(llm), None)
    return prompts == ["질문: q", "질문: q"], f"{prompts!r}"


async def test_child_inherits_lang() -> tuple[bool, str]:
    prompts: list[str] = []
    llm = _ollama(prompts)
    await _run(_Agent(llm, child=_Agent(llm)), "en")
    ok = len(prompts) == 2 and all(p.endswith(_EN_RESPONSE_DIRECTIVE) for p in prompts)
    return ok, f"{len(prompts)} prompts, directive={[p.endswith(_EN_RESPONSE_DIRECTIVE) for p in prompts]}"


async def test_classifier_opts_out() -> tuple[bool, str]:
    prompts: list[str] = []
    llm = _ollama(prompts)
    # 분류기를 en 으로 직접 부르든, en 인 부모 밑에서 부르든 지시가 붙지 않아야 한다.
    await _run(_Classifier(llm), "en")
    await _run(_Agent(llm, child=_Classifier(llm)), "en")
    flags = [p.endswith(_EN_RESPONSE_DIRECTIVE) for p in prompts]
    return flags == [False, True, False], f"directive={flags}"


async def test_lang_restored_after_run() -> tuple[bool, str]:
    prompts: list[str] = []
    llm = _ollama(prompts)
    await _run(_Agent(llm), "en")
    await llm.generate(prompt="after")  # 에이전트 밖 — 아무 lang 도 남아 있으면 안 된다
    return prompts[-1] == "after", f"{prompts[-1]!r}"[:80]


async def test_concurrent_sessions_isolated() -> tuple[bool, str]:
    prompts: list[str] = []
    llm = _ollama(prompts)
    agent = _Agent(llm)  # 싱글톤처럼 한 인스턴스를 두 세션이 같이 쓴다
    await asyncio.gather(*(
        agent._execute_with_timing(AgentInput(query=f"{lang}{i}", parameters={"lang": lang}))
        for i in range(5) for lang in ("en", "ko")
    ))
    bad = [p for p in prompts
           if p.startswith("질문: en") != p.endswith(_EN_RESPONSE_DIRECTIVE)]
    return len(prompts) == 10 and not bad, f"{len(prompts)} prompts, mixed={len(bad)}"


async def main() -> int:
    tests = [
        test_en_appends_directive, test_ko_and_missing_unchanged, test_child_inherits_lang,
        test_classifier_opts_out, test_lang_restored_after_run, test_concurrent_sessions_isolated,
    ]
    passed = 0
    print("=" * 70)
    print("Response language")
    print("=" * 70)
    for fn in tests:
        ok, msg = await fn()
        passed += ok
        print(f"  {'✓' if ok else '✗'} {fn.__name__}: {msg}")
    print("=" * 70)
    print(f"OVERALL: {passed}/{len(tests)}")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

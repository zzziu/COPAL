"""Ollama LLM Client"""
import asyncio
import contextvars
import json
from typing import Any, AsyncGenerator

import httpx
from loguru import logger
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from config.settings import get_settings
from .exceptions import LLMException, ConnectionException, TimeoutException

# Ollama 동시 요청 제한 (OLLAMA_NUM_PARALLEL=4 와 일치)
_ollama_semaphore = asyncio.Semaphore(4)


# ===== 응답 언어 =====
# 도메인 에이전트 프롬프트는 대부분 한국어로만 쓰여 있고 lang 을 읽지 않는다.
# 영문 질의(lang=en)에도 결과가 한국어로 나와 화면이 두 언어로 섞였다.
# 에이전트마다 프롬프트를 고치는 대신, BaseAgent 가 실행 컨텍스트에 lang 을
# 두고 여기서 en 일 때만 프롬프트 끝에 지시를 붙인다. ko 는 그대로다.
# ContextVar 라 세션(asyncio 태스크)마다 값이 따로다 — 에이전트는 싱글톤이다.
_response_lang_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "copal_response_lang", default=None
)

_EN_RESPONSE_DIRECTIVE = (
    "\n\n---\nIMPORTANT: The instructions above may be written in Korean, but the "
    "user works in English. Write every natural-language value in English only. "
    "Keep JSON keys, IDs, gene/protein symbols and numbers exactly as specified."
)


def set_response_lang(lang: str | None) -> contextvars.Token:
    """현재 실행 컨텍스트의 응답 언어를 정한다. 돌려받은 토큰으로 reset 할 것."""
    return _response_lang_var.set(lang)


def reset_response_lang(token: contextvars.Token) -> None:
    _response_lang_var.reset(token)


def get_response_lang() -> str | None:
    return _response_lang_var.get()


def _with_lang_directive(prompt: str) -> str:
    if _response_lang_var.get() == "en":
        return prompt + _EN_RESPONSE_DIRECTIVE
    return prompt


class OllamaClient:
    """Ollama LLM 클라이언트"""

    def __init__(
        self,
        host: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
    ):
        """
        Ollama 클라이언트 초기화

        Args:
            host: Ollama 서버 호스트 (기본값: 설정에서 로드)
            model: 사용할 모델 (기본값: 설정에서 로드)
            timeout: 요청 타임아웃 (초)
        """
        settings = get_settings()
        self.host = host or settings.ollama_host
        self.model = model or settings.ollama_model
        self.timeout = timeout or settings.ollama_timeout
        self._client: httpx.AsyncClient | None = None
        # Track which event loop the client is bound to. Streamlit creates
        # a fresh loop every async call (see web/components/copal_builder.py
        # _run_async helper), so a client bound to a previously-closed loop
        # would raise "Event loop is closed" on reuse.
        self._client_loop: asyncio.AbstractEventLoop | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """HTTP 클라이언트 반환 — 현재 이벤트 루프 기준으로 재생성."""
        current_loop = asyncio.get_running_loop()
        needs_recreate = (
            self._client is None
            or self._client.is_closed
            or self._client_loop is not current_loop
            or (self._client_loop is not None and self._client_loop.is_closed())
        )
        if needs_recreate:
            # Best-effort cleanup of the stale client
            if self._client is not None:
                try:
                    if not self._client.is_closed:
                        await self._client.aclose()
                except Exception:
                    pass
            self._client = httpx.AsyncClient(
                base_url=self.host,
                timeout=httpx.Timeout(self.timeout, connect=10.0),
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            )
            self._client_loop = current_loop
        return self._client

    async def close(self) -> None:
        """클라이언트 연결 종료"""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    # 재시도는 httpx 원본 예외를 보고 판단한다. 예외 변환은 이 데코레이터
    # 바깥(_translate_httpx_error)에서 하므로, 안쪽에서 미리 바꾸면 안 된다.
    #
    # 전에는 함수 본문이 httpx.ConnectError 를 ConnectionException 으로
    # 바꿔 던지고 있었다. 그래서 retry_if_exception_type(httpx.ConnectError)
    # 가 매칭하지 못해 재시도가 한 번도 돌지 않았다 — 실측으로 시도 1회.
    # Ollama 가 모델을 바꿔 싣거나 큐가 잠깐 차는 순간에 그대로 실패했다.
    @retry(
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(httpx.ConnectError),
        reraise=True,
    )
    async def _generate_raw(
        self,
        prompt: str,
        model: str | None = None,
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> str:
        """
        비동기 텍스트 생성

        Args:
            prompt: 입력 프롬프트
            model: 사용할 모델 (기본값: 인스턴스 모델)
            system: 시스템 프롬프트
            temperature: 샘플링 온도
            max_tokens: 최대 토큰 수
            response_format: Ollama 구조화 출력 스키마(JSON Schema). enum 을 주면
                모델이 그 밖의 문자열을 생성할 수 없다 — 부탁이 아니라 문법으로
                막는 것이라, "표에 있는 ID 를 그대로 쓰라" 는 지시로도 남던
                오타가 사라진다(실측 57건 → 0건).
                주의: payload 최상위로 가야 한다. **kwargs 는 options 안으로
                들어가므로 그 통로로는 전달되지 않는다.
            **kwargs: 추가 Ollama 옵션 (options 안으로 들어간다)

        Returns:
            생성된 텍스트

        Raises:
            LLMException: LLM 호출 실패
            ConnectionException: 연결 실패
            TimeoutException: 타임아웃
        """
        client = await self._get_client()
        use_model = model or self.model

        payload: dict[str, Any] = {
            "model": use_model,
            "prompt": _with_lang_directive(prompt),
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": 16384,
            },
        }

        if system:
            payload["system"] = system
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        if response_format is not None:
            payload["format"] = response_format
        payload["options"].update(kwargs)

        try:
            logger.debug(f"Generating with model={use_model}, prompt_len={len(prompt)}")
            async with _ollama_semaphore:
                response = await client.post("/api/generate", json=payload)
                response.raise_for_status()

            data = response.json()
            result = data.get("response", "")
            logger.debug(f"Generated {len(result)} chars")
            return result

        except httpx.HTTPStatusError as e:
            # 4xx/5xx 는 재시도해도 같은 답이 온다 — 여기서 바로 변환한다.
            raise LLMException(
                message=f"Ollama API error: {e.response.status_code}",
                model=use_model,
                details={"status_code": e.response.status_code, "body": e.response.text},
            ) from e
        # ConnectError / TimeoutException 은 잡지 않는다. 바깥의 @retry 가
        # 봐야 하고, 재시도가 다 실패한 뒤 generate() 가 변환한다.

    async def stream_generate(
        self,
        prompt: str,
        model: str | None = None,
        system: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[str, None]:
        """
        스트리밍 텍스트 생성

        Args:
            prompt: 입력 프롬프트
            model: 사용할 모델
            system: 시스템 프롬프트
            temperature: 샘플링 온도
            max_tokens: 최대 토큰 수
            **kwargs: 추가 옵션

        Yields:
            생성된 텍스트 청크

        Raises:
            LLMException: LLM 호출 실패
        """
        client = await self._get_client()
        use_model = model or self.model

        payload: dict[str, Any] = {
            "model": use_model,
            "prompt": _with_lang_directive(prompt),
            "stream": True,
            "options": {
                "temperature": temperature,
                "num_ctx": 16384,
            },
        }

        if system:
            payload["system"] = system
        if max_tokens:
            payload["options"]["num_predict"] = max_tokens
        payload["options"].update(kwargs)

        try:
            async with _ollama_semaphore:
                async with client.stream("POST", "/api/generate", json=payload) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if line:
                            data = json.loads(line)
                            if chunk := data.get("response"):
                                yield chunk
                            if data.get("done"):
                                break

        except httpx.TimeoutException as e:
            raise TimeoutException(
                message=f"Ollama stream timed out",
                timeout_seconds=self.timeout,
            ) from e
        except httpx.ConnectError as e:
            raise ConnectionException(
                message=f"Failed to connect to Ollama",
                service="ollama",
                url=self.host,
            ) from e
        except Exception as e:
            raise LLMException(
                message=f"Stream generation error: {str(e)}",
                model=use_model,
            ) from e

    # generate 와 같은 이유로 원본 예외를 올린다. 여기는 더 심했다 —
    # 본문 끝의 `except Exception` 이 ConnectError 와 TimeoutException 까지
    # 전부 LLMException 으로 바꿔서, 재시도 대상 두 개가 모두 무력했다.
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((httpx.ConnectError, httpx.TimeoutException)),
        reraise=True,
    )
    async def _embed_raw(
        self,
        text: str | list[str],
        model: str | None = None,
    ) -> list[list[float]]:
        """
        임베딩 생성

        Args:
            text: 임베딩할 텍스트 또는 텍스트 리스트
            model: 임베딩 모델 (기본값: nomic-embed-text)

        Returns:
            임베딩 벡터 리스트

        Raises:
            LLMException: 임베딩 생성 실패
        """
        client = await self._get_client()
        use_model = model or "nomic-embed-text"

        texts = [text] if isinstance(text, str) else text

        try:
            embeddings = []
            for t in texts:
                response = await client.post(
                    "/api/embeddings",
                    json={"model": use_model, "prompt": t},
                )
                response.raise_for_status()
                data = response.json()
                embeddings.append(data.get("embedding", []))

            return embeddings

        except httpx.HTTPStatusError as e:
            raise LLMException(
                message=f"Embedding API error: {e.response.status_code}",
                model=use_model,
                details={"status_code": e.response.status_code},
            ) from e
        except (httpx.ConnectError, httpx.TimeoutException):
            # 바깥 @retry 가 봐야 한다. 전에는 아래 except Exception 이
            # 이것까지 삼켜서 재시도 대상 두 개가 모두 무력했다.
            raise
        except Exception as e:
            raise LLMException(
                message=f"Embedding error: {str(e)}",
                model=use_model,
            ) from e

    def _translate_httpx_error(self, e: Exception, use_model: str) -> Exception:
        """httpx 예외를 이 프로젝트의 예외로 바꾼다.

        재시도가 전부 실패한 뒤에만 부른다 — 안쪽에서 바꾸면 @retry 가
        원본 타입을 못 보고 재시도를 건너뛴다(A3 의 원인).
        """
        if isinstance(e, httpx.TimeoutException):
            return TimeoutException(
                message=f"Ollama request timed out after {self.timeout}s",
                timeout_seconds=self.timeout,
                details={"model": use_model},
            )
        if isinstance(e, httpx.ConnectError):
            return ConnectionException(
                message=f"Failed to connect to Ollama at {self.host}",
                service="ollama",
                url=self.host,
            )
        return LLMException(
            message=f"Unexpected error during generation: {e}",
            model=use_model,
        )

    async def generate(self, *args: Any, **kwargs: Any) -> str:
        """비동기 텍스트 생성. 재시도는 _generate_raw 가, 예외 변환은 여기가 한다."""
        use_model = kwargs.get("model") or (args[1] if len(args) > 1 else None) or self.model
        try:
            return await self._generate_raw(*args, **kwargs)
        except LLMException:
            raise
        except Exception as e:
            raise self._translate_httpx_error(e, use_model) from e

    async def embed(self, *args: Any, **kwargs: Any) -> list[list[float]]:
        """임베딩 생성. 재시도는 _embed_raw 가, 예외 변환은 여기가 한다."""
        use_model = kwargs.get("model") or (args[1] if len(args) > 1 else None) or self.model
        try:
            return await self._embed_raw(*args, **kwargs)
        except LLMException:
            raise
        except Exception as e:
            raise self._translate_httpx_error(e, use_model) from e

    async def health_check(self) -> dict[str, Any]:
        """
        Ollama 서버 상태 확인

        Returns:
            서버 상태 정보

        Raises:
            ConnectionException: 연결 실패
        """
        client = await self._get_client()

        try:
            response = await client.get("/api/tags")
            response.raise_for_status()
            data = response.json()

            models = [m.get("name") for m in data.get("models", [])]
            return {
                "status": "healthy",
                "host": self.host,
                "models": models,
                "default_model": self.model,
                "model_available": self.model in models,
            }

        except httpx.ConnectError as e:
            raise ConnectionException(
                message=f"Cannot connect to Ollama at {self.host}",
                service="ollama",
                url=self.host,
            ) from e
        except Exception as e:
            return {
                "status": "unhealthy",
                "host": self.host,
                "error": str(e),
            }

    async def __aenter__(self) -> "OllamaClient":
        """Context manager 진입"""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager 종료"""
        await self.close()

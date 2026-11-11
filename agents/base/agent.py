"""Base Agent Abstract Class"""
import asyncio
import contextvars
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, ClassVar, Literal, Type

import typer
from loguru import logger
from pydantic import BaseModel

from .schemas import AgentInput, AgentOutput
from .llm_client import set_response_lang, reset_response_lang, get_response_lang
from config.settings import get_settings


# LLM 모델 타입 정의
LLMModelType = Literal["micro", "fast", "balanced", "reasoning", "coding", None]


# ===== Progress callback scope =====
# 진행률 콜백은 에이전트 인스턴스가 아니라 실행 컨텍스트에 둔다.
# ToolRegistry.get_agent_instance() 가 에이전트를 싱글톤으로 캐싱하므로
# (agents/base/registry.py), 콜백을 self 에 저장하면 나중에 시작한 세션이
# 앞 세션의 값을 덮어쓴다. 그러면 앞 세션의 추론 메시지 — 사용자 질의문이
# 그대로 들어 있다 — 가 남의 이벤트 스트림에 기록되고, 정작 본인은 아무것도
# 받지 못한다. 해제 시점도 없어 종료된 세션의 콜백이 계속 살아남는다.
# ContextVar 는 asyncio 태스크마다 값이 독립이므로 싱글톤을 유지한 채
# 세션별로 분리된다. try/finally 로는 막히지 않는다 — await 지점에서 다른
# 세션이 끼어들 수 있고 finally 는 그 뒤에야 돌기 때문이다.
_progress_callback_var: contextvars.ContextVar = contextvars.ContextVar(
    "copal_progress_callback", default=None
)


# ===== Error message humanization =====
# Map raw exception text into user-facing Korean messages. Agents catch
# their own errors and put the raw message into AgentOutput.reasoning;
# we replace common technical patterns at the boundary so the UI shows
# something helpful instead of "Ollama request timed out after 120s".

_TIMEOUT_MARKERS = (
    "timed out after",
    "Ollama request timed out",
    "TimeoutException",
    "asyncio.TimeoutError",
    "ReadTimeout",
)
_CONNECTION_MARKERS = (
    "ConnectError",
    "ConnectionRefusedError",
    "Connection refused",
    "Failed to connect",
)


def _humanize_error(reasoning: str) -> str:
    """Replace technical error markers with user-friendly Korean messages.

    Returns the original text if no known pattern matches.
    """
    if not reasoning:
        return reasoning
    text = str(reasoning)
    if any(m in text for m in _TIMEOUT_MARKERS):
        return (
            "지금 동시 사용자가 많아 응답이 늦어지고 있습니다. "
            "잠시 후(1~2분) 다시 시도해 주세요. "
            "(LLM 추론 큐 적체로 발생하며 일시적입니다)"
        )
    if any(m in text for m in _CONNECTION_MARKERS):
        return (
            "LLM 서버 연결에 일시적 문제가 있습니다. 잠시 후 다시 시도해 주세요. "
            "(증상이 계속되면 관리자에게 문의)"
        )
    return text


class BaseAgent(ABC):
    """모든 에이전트의 기본 추상 클래스"""

    agent_name: ClassVar[str] = "BaseAgent"
    description: ClassVar[str] = "Base agent class"
    version: ClassVar[str] = "1.0.0"

    # Tool 스키마 (하위 클래스에서 정의)
    input_schema: ClassVar[Type[BaseModel] | None] = None
    output_schema: ClassVar[Type[BaseModel] | None] = None

    # 에이전트 카테고리 (system, core, domain)
    category: ClassVar[str] = "core"

    # 태그 (검색 및 필터링용)
    tags: ClassVar[list[str]] = []

    # LLM 모델 타입 (에이전트별 설정)
    # - "fast": 빠른 분류/추출 (gemma3 4B)
    # - "balanced": 요약/분석 (gemma3:12b)
    # - "reasoning": 복잡한 추론 (gemma3:27b)
    # - None: LLM 미사용
    llm_model_type: ClassVar[LLMModelType] = None

    # parameters["lang"] 에 맞춰 LLM 응답 언어를 맞출지 (llm_client._with_lang_directive).
    # 분류만 하는 시스템 에이전트와 언어를 직접 다루는 에이전트는 False 로 둔다.
    follow_response_lang: ClassVar[bool] = True

    def __init__(self):
        """에이전트 초기화"""
        logger.info(f"Initializing {self.agent_name} v{self.version}")
        self._llm_client = None

    def set_progress_callback(self, callback) -> None:
        """추론 과정 브로드캐스트용 콜백 설정.

        값은 인스턴스가 아니라 현재 asyncio 태스크의 컨텍스트에 저장된다.
        따라서 같은 싱글톤 에이전트를 쓰는 다른 세션에는 보이지 않는다.
        """
        _progress_callback_var.set(callback)

    @staticmethod
    def tr(ko: str, en: str) -> str:
        """코드에 박힌 사용자 문구(reasoning 등)를 현재 응답 언어로 고른다.

        LLM 출력은 llm_client 가 맞추지만, f-string 으로 만든 한 줄 요약은
        그대로 한국어라 영문 화면의 "핵심 발견 요약" 에 섞여 나왔다.
        """
        return en if get_response_lang() == "en" else ko

    async def emit_progress(self, message: str, data: dict | None = None) -> None:
        """추론 과정 메시지 발행 (UI 실시간 표시용)"""
        callback = _progress_callback_var.get()
        if callback:
            await callback(self.agent_name, message, data or {})

    def get_llm_model(self) -> str | None:
        """에이전트에 할당된 LLM 모델명 반환"""
        if self.llm_model_type is None:
            return None

        settings = get_settings()
        model_map = {
            "micro": settings.llm_model_micro,
            "fast": settings.llm_model_fast,
            "balanced": settings.llm_model_balanced,
            "reasoning": settings.llm_model_reasoning,
            "coding": settings.llm_model_coding,
        }
        return model_map.get(self.llm_model_type)

    async def get_llm_client(self):
        """LLM 클라이언트 반환 (지연 초기화, 모델 타입별 타임아웃).

        타임아웃 정책 (베타 부하 시 큐 대기 흡수용으로 상향):
          - reasoning / coding: 300s (긴 프롬프트 + 큰 모델)
          - balanced: 240s (베타 시점 GPU 95% 부하에서 120s timeout 빈발 → 상향)
          - fast: None (기본 120s — 간단한 작업, 큐 대기 적음)
        """
        if self._llm_client is None and self.llm_model_type is not None:
            from .llm_client import OllamaClient
            if self.llm_model_type in ("reasoning", "coding"):
                timeout = 300
            elif self.llm_model_type == "balanced":
                timeout = 240
            else:
                timeout = None  # fast: use settings default (120s)
            self._llm_client = OllamaClient(
                model=self.get_llm_model(), timeout=timeout
            )
        return self._llm_client

    async def close(self) -> None:
        """리소스 정리 (하위 클래스에서 오버라이드)"""
        if self._llm_client:
            await self._llm_client.close()
            self._llm_client = None

    @abstractmethod
    async def run(self, input: AgentInput) -> AgentOutput:
        """
        비동기 메인 실행 로직

        Args:
            input: 에이전트 입력

        Returns:
            AgentOutput: 실행 결과
        """
        pass

    def run_sync(self, input: AgentInput) -> AgentOutput:
        """
        동기 실행 (CLI 용)

        Args:
            input: 에이전트 입력

        Returns:
            AgentOutput: 실행 결과
        """
        return asyncio.run(self.run(input))

    async def _execute_with_timing(self, input: AgentInput) -> AgentOutput:
        """
        실행 시간 측정을 포함한 실행

        Args:
            input: 에이전트 입력

        Returns:
            AgentOutput: 실행 결과 (실행 시간 포함)
        """
        start_time = datetime.now()
        if self.follow_response_lang:
            lang = (input.parameters or {}).get("lang")
            # lang 이 없으면 바깥(예: Orchestrator)에서 정한 값을 이어받는다.
            lang_token = set_response_lang(lang) if lang in ("ko", "en") else None
        else:
            lang_token = set_response_lang(None)
        try:
            result = await self.run(input)
            execution_time = (datetime.now() - start_time).total_seconds()
            result.execution_time = execution_time
            # Translate raw timeout/connection errors into a user-friendly
            # message at the boundary, so individual agents don't have to.
            if result.status == "error" and result.reasoning:
                result.reasoning = _humanize_error(result.reasoning)
            return result
        except asyncio.CancelledError:
            raise
        except Exception as e:
            execution_time = (datetime.now() - start_time).total_seconds()
            logger.error(f"{self.agent_name} error: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=_humanize_error(f"Error: {str(e)}"),
                execution_time=execution_time,
            )
        finally:
            if lang_token is not None:
                reset_response_lang(lang_token)

    @classmethod
    def cli_main(cls):
        """CLI 진입점"""
        app = typer.Typer(help=f"{cls.agent_name} CLI")

        @app.command()
        def run(
            query: str = typer.Option(..., "--query", "-q", help="질문 또는 작업"),
            output: str = typer.Option(
                "json", "--output", "-o", help="출력 형식 (json/text)"
            ),
        ):
            """에이전트 실행"""
            agent = cls()
            input_data = AgentInput(query=query)
            result = agent.run_sync(input_data)

            if output == "json":
                typer.echo(result.model_dump_json(indent=2))
            else:
                typer.echo(f"Status: {result.status}")
                typer.echo(f"Result: {result.result}")
                typer.echo(f"Reasoning: {result.reasoning}")

        app()

    def __repr__(self) -> str:
        return f"<{self.agent_name} v{self.version}>"

    @classmethod
    def get_tool_schema(cls) -> dict[str, Any]:
        """
        OpenAPI Function Calling 호환 Tool 스키마 반환

        Returns:
            Tool 스키마 딕셔너리
        """
        # 입력 스키마
        if cls.input_schema:
            parameters = cls.input_schema.model_json_schema()
        else:
            parameters = {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "질문 또는 작업 요청",
                    },
                    "parameters": {
                        "type": "object",
                        "description": "추가 파라미터",
                        "additionalProperties": True,
                    },
                },
                "required": ["query"],
            }

        return {
            "name": cls.agent_name,
            "description": cls.description,
            "parameters": parameters,
            "category": cls.category,
            "tags": cls.tags,
            "version": cls.version,
        }

    @classmethod
    def get_info(cls) -> dict[str, Any]:
        """에이전트 정보 반환"""
        return {
            "name": cls.agent_name,
            "description": cls.description,
            "version": cls.version,
            "category": cls.category,
            "tags": cls.tags,
            "has_custom_schema": cls.input_schema is not None,
        }

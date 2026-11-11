"""Custom Exception Classes for COPAL"""
from typing import Any


class AgentException(Exception):
    """기본 에이전트 예외"""

    def __init__(
        self,
        message: str,
        agent_name: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.message = message
        self.agent_name = agent_name
        self.details = details or {}
        super().__init__(self.message)

    def to_dict(self) -> dict[str, Any]:
        """JSON 직렬화용 딕셔너리 반환"""
        return {
            "type": self.__class__.__name__,
            "message": self.message,
            "agent_name": self.agent_name,
            "details": self.details,
        }


class LLMException(AgentException):
    """LLM 호출 실패 예외"""

    def __init__(
        self,
        message: str,
        model: str | None = None,
        agent_name: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.model = model
        super().__init__(message, agent_name, details)

    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        result["model"] = self.model
        return result


class ValidationException(AgentException):
    """스키마 검증 오류 예외"""

    def __init__(
        self,
        message: str,
        field: str | None = None,
        value: Any = None,
        agent_name: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.field = field
        self.value = value
        super().__init__(message, agent_name, details)

    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        result["field"] = self.field
        result["value"] = str(self.value) if self.value is not None else None
        return result


class TimeoutException(AgentException):
    """실행 시간 초과 예외"""

    def __init__(
        self,
        message: str,
        timeout_seconds: float | None = None,
        agent_name: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.timeout_seconds = timeout_seconds
        super().__init__(message, agent_name, details)

    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        result["timeout_seconds"] = self.timeout_seconds
        return result


class ConnectionException(AgentException):
    """외부 서비스 연결 실패 예외"""

    def __init__(
        self,
        message: str,
        service: str | None = None,
        url: str | None = None,
        agent_name: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.service = service
        self.url = url
        super().__init__(message, agent_name, details)

    def to_dict(self) -> dict[str, Any]:
        result = super().to_dict()
        result["service"] = self.service
        result["url"] = self.url
        return result


class ExternalServiceError(ConnectionException):
    """외부 DB(PubMed, UniProt, STRING, AlphaFold)가 재시도 후에도 응답하지 못함.

    "검색 결과 없음"과 구분하기 위한 예외다. 잡은 쪽은 0건으로 바꾸지 말고
    실패로 보고해야 한다. reason 은 사용자에게 그대로 보이는 한국어 사유.
    """

    def __init__(self, service: str, reason: str, url: str | None = None):
        self.reason = reason
        super().__init__(f"{service} 응답 실패 ({reason})", service=service, url=url)

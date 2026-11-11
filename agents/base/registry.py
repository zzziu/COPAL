"""Agent Tool Registry for OpenAPI Function Calling Compatibility"""
from typing import Any, Type
from pydantic import BaseModel, Field, create_model
from loguru import logger


class ToolSchema(BaseModel):
    """OpenAPI Function Calling 호환 Tool 스키마"""

    name: str = Field(..., description="Tool 이름")
    description: str = Field(..., description="Tool 설명")
    parameters: dict[str, Any] = Field(..., description="입력 파라미터 JSON Schema")
    returns: dict[str, Any] = Field(default_factory=dict, description="출력 JSON Schema")


class ToolRegistry:
    """
    에이전트 Tool 레지스트리

    모든 에이전트를 Tool로 등록하고 OpenAPI 스키마를 제공합니다.
    외부 LLM이 Function Calling으로 호출할 수 있도록 지원합니다.
    """

    _instance: "ToolRegistry | None" = None
    _agents: dict[str, Type["BaseAgent"]] = {}  # type: ignore
    _instances: dict[str, "BaseAgent"] = {}  # type: ignore

    def __new__(cls) -> "ToolRegistry":
        """싱글톤 패턴"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def register(cls, agent_class: Type["BaseAgent"]) -> Type["BaseAgent"]:  # type: ignore
        """
        에이전트 클래스를 Tool로 등록 (데코레이터)

        Usage:
            @ToolRegistry.register
            class MyAgent(BaseAgent):
                ...
        """
        name = agent_class.agent_name
        cls._agents[name] = agent_class
        logger.info(f"Registered agent as tool: {name}")
        return agent_class

    @classmethod
    def get_agent_class(cls, name: str) -> Type["BaseAgent"] | None:  # type: ignore
        """에이전트 클래스 조회"""
        return cls._agents.get(name)

    @classmethod
    def get_agent_instance(cls, name: str) -> "BaseAgent | None":  # type: ignore
        """에이전트 인스턴스 조회 (지연 생성)"""
        if name not in cls._instances:
            agent_class = cls._agents.get(name)
            if agent_class:
                cls._instances[name] = agent_class()
        return cls._instances.get(name)

    @classmethod
    def list_agents(cls) -> list[str]:
        """등록된 에이전트 목록"""
        return list(cls._agents.keys())

    @classmethod
    def get_tool_schema(cls, name: str) -> ToolSchema | None:
        """
        에이전트의 OpenAPI Tool 스키마 반환

        Returns:
            ToolSchema: Function Calling 호환 스키마
        """
        agent_class = cls._agents.get(name)
        if not agent_class:
            return None

        # 에이전트에 정의된 스키마 사용
        input_schema = getattr(agent_class, "input_schema", None)
        output_schema = getattr(agent_class, "output_schema", None)

        # 기본 스키마 (input_schema가 없는 경우)
        if input_schema is None:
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
                        "default": {},
                    },
                },
                "required": ["query"],
            }
        else:
            parameters = input_schema.model_json_schema()

        # 출력 스키마
        returns = {}
        if output_schema:
            returns = output_schema.model_json_schema()

        return ToolSchema(
            name=name,
            description=agent_class.description,
            parameters=parameters,
            returns=returns,
        )

    @classmethod
    def get_all_tool_schemas(cls) -> list[ToolSchema]:
        """모든 에이전트의 Tool 스키마 반환"""
        schemas = []
        for name in cls._agents:
            schema = cls.get_tool_schema(name)
            if schema:
                schemas.append(schema)
        return schemas

    @classmethod
    def get_openai_functions(cls) -> list[dict[str, Any]]:
        """
        OpenAI Function Calling 형식으로 반환

        Returns:
            OpenAI functions 배열
        """
        functions = []
        for schema in cls.get_all_tool_schemas():
            functions.append({
                "name": schema.name,
                "description": schema.description,
                "parameters": schema.parameters,
            })
        return functions

    @classmethod
    def get_anthropic_tools(cls) -> list[dict[str, Any]]:
        """
        Anthropic Tool Use 형식으로 반환

        Returns:
            Anthropic tools 배열
        """
        tools = []
        for schema in cls.get_all_tool_schemas():
            tools.append({
                "name": schema.name,
                "description": schema.description,
                "input_schema": schema.parameters,
            })
        return tools

    @classmethod
    async def close_all(cls) -> None:
        """모든 에이전트 인스턴스의 리소스 정리"""
        for name, instance in cls._instances.items():
            try:
                await instance.close()
                logger.info(f"Closed agent: {name}")
            except Exception as e:
                logger.warning(f"Error closing agent {name}: {e}")
        cls._instances.clear()

    @classmethod
    def clear(cls) -> None:
        """레지스트리 초기화 (테스트용)"""
        cls._agents.clear()
        cls._instances.clear()


# Circular import 방지를 위한 타입 힌트
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .agent import BaseAgent

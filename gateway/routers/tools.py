"""Tool Endpoints for OpenAPI Function Calling Compatibility"""
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from loguru import logger

from agents.base import ToolRegistry, AgentInput, AgentOutput


router = APIRouter(prefix="/tools", tags=["Tools"])


# === Request/Response Models ===

class ToolCallRequest(BaseModel):
    """Tool 호출 요청"""

    query: str = Field(..., description="질문 또는 작업 요청")
    parameters: dict[str, Any] = Field(
        default_factory=dict, description="추가 파라미터"
    )
    session_id: str | None = Field(None, description="세션 ID (선택)")


class ToolCallResponse(BaseModel):
    """Tool 호출 응답"""

    agent_name: str = Field(..., description="에이전트 이름")
    status: str = Field(..., description="실행 상태")
    result: Any = Field(None, description="실행 결과")
    reasoning: str = Field("", description="추론 과정")
    execution_time: float = Field(0.0, description="실행 시간 (초)")


class ToolInfo(BaseModel):
    """Tool 정보"""

    name: str
    description: str
    category: str
    tags: list[str]
    version: str


class ToolSchemaResponse(BaseModel):
    """Tool 스키마 응답 (OpenAPI Function Calling 호환)"""

    name: str
    description: str
    parameters: dict[str, Any]


# === Endpoints ===

@router.get("", summary="등록된 Tool 목록")
async def list_tools() -> list[ToolInfo]:
    """
    등록된 모든 에이전트 Tool 목록을 반환합니다.

    Returns:
        Tool 정보 리스트
    """
    tools = []
    for name in ToolRegistry.list_agents():
        agent_class = ToolRegistry.get_agent_class(name)
        if agent_class:
            tools.append(
                ToolInfo(
                    name=agent_class.agent_name,
                    description=agent_class.description,
                    category=agent_class.category,
                    tags=agent_class.tags,
                    version=agent_class.version,
                )
            )
    return tools


@router.get("/schema", summary="모든 Tool 스키마 (OpenAI Function Calling 형식)")
async def get_all_schemas() -> list[ToolSchemaResponse]:
    """
    모든 Tool의 OpenAPI 스키마를 반환합니다.

    이 스키마를 OpenAI/Claude의 Function Calling에 직접 사용할 수 있습니다.

    Example:
        ```python
        # OpenAI
        response = openai.chat.completions.create(
            model="gpt-4",
            messages=[...],
            functions=requests.get("/tools/schema").json()
        )

        # Anthropic Claude
        response = anthropic.messages.create(
            model="claude-3-opus",
            messages=[...],
            tools=requests.get("/tools/schema").json()
        )
        ```
    """
    schemas = []
    for tool_schema in ToolRegistry.get_all_tool_schemas():
        schemas.append(
            ToolSchemaResponse(
                name=tool_schema.name,
                description=tool_schema.description,
                parameters=tool_schema.parameters,
            )
        )
    return schemas


@router.get("/schema/openai", summary="OpenAI Functions 형식")
async def get_openai_functions() -> list[dict[str, Any]]:
    """
    OpenAI Function Calling 형식의 스키마를 반환합니다.

    Returns:
        OpenAI functions 배열
    """
    return ToolRegistry.get_openai_functions()


@router.get("/schema/anthropic", summary="Anthropic Tools 형식")
async def get_anthropic_tools() -> list[dict[str, Any]]:
    """
    Anthropic Tool Use 형식의 스키마를 반환합니다.

    Returns:
        Anthropic tools 배열
    """
    return ToolRegistry.get_anthropic_tools()


@router.get("/{agent_name}", summary="특정 Tool 스키마")
async def get_tool_schema(agent_name: str) -> ToolSchemaResponse:
    """
    특정 에이전트의 Tool 스키마를 반환합니다.

    Args:
        agent_name: 에이전트 이름

    Returns:
        Tool 스키마
    """
    schema = ToolRegistry.get_tool_schema(agent_name)
    if not schema:
        raise HTTPException(status_code=404, detail=f"Tool not found: {agent_name}")

    return ToolSchemaResponse(
        name=schema.name,
        description=schema.description,
        parameters=schema.parameters,
    )


@router.post("/{agent_name}", summary="Tool 호출")
async def call_tool(agent_name: str, request: ToolCallRequest) -> ToolCallResponse:
    """
    에이전트 Tool을 호출합니다.

    외부 LLM의 Function Calling 결과를 이 엔드포인트로 전달하면
    해당 에이전트가 실행되고 결과를 반환합니다.

    Args:
        agent_name: 에이전트 이름
        request: Tool 호출 요청

    Returns:
        실행 결과

    Example:
        ```bash
        curl -X POST http://localhost:8000/tools/Literature_Agent \\
            -H "Content-Type: application/json" \\
            -d '{"query": "BRCA1 DNA repair mechanisms"}'
        ```
    """
    agent = ToolRegistry.get_agent_instance(agent_name)
    if not agent:
        raise HTTPException(status_code=404, detail=f"Tool not found: {agent_name}")

    logger.info(f"Tool call: {agent_name}, query={request.query[:50]}...")

    try:
        # AgentInput 생성
        agent_input = AgentInput(
            query=request.query,
            parameters=request.parameters,
            session_id=request.session_id,
        )

        # 에이전트 실행 (타이밍 포함)
        result: AgentOutput = await agent._execute_with_timing(agent_input)

        return ToolCallResponse(
            agent_name=result.agent_name,
            status=result.status,
            result=result.result,
            reasoning=result.reasoning,
            execution_time=result.execution_time,
        )

    except Exception as e:
        logger.error(f"Tool call error: {agent_name}, {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{agent_name}/stream", summary="Tool 스트리밍 호출 (미구현)")
async def call_tool_stream(agent_name: str, request: ToolCallRequest):
    """
    에이전트 Tool을 스트리밍 모드로 호출합니다. (향후 구현 예정)

    SSE(Server-Sent Events)로 실시간 결과를 스트리밍합니다.
    """
    raise HTTPException(status_code=501, detail="Streaming not implemented yet")

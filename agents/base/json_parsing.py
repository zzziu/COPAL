"""LLM 응답 JSON 추출 공통 유틸리티.

모든 LLM-Only / LLM+Pseudo Data 에이전트의 `_parse_json_response`가 거의 동일한
3-strategy 파싱 로직(코드펜스 추출 → 중괄호 추출 → 파싱)을 복붙해 왔다. 그 중
`agents/core/protocol_agent.py`만 잘린 JSON을 복구하는 Strategy 3
(`_fix_truncated_json`)을 갖고 있었고, 나머지는 실패 시 바로 기본값을 반환했다.

파싱 실패 시 반환값(기본 dict의 모양, 로그 메시지)은 에이전트마다 다르므로 그건
호출자 쪽에 남겨두고, 이 모듈은 "파싱 자체"만 공통화한다.
"""
import json
from typing import Any


def parse_json_response(response: str) -> dict[str, Any] | None:
    """LLM 응답 문자열에서 JSON 객체를 추출한다.

    Args:
        response: LLM 원본 응답 텍스트

    Returns:
        파싱된 dict, 모든 전략이 실패하면 None (호출자가 자신만의 기본값을 채운다)
    """
    response = response.strip()

    # Strategy 1: ```json ... ``` 또는 ``` ... ``` 코드펜스 추출
    # 닫는 펜스가 없으면(LLM이 여는 펜스만 찍고 끝난 경우) end == -1이 되어
    # response[start:-1]로 마지막 한 글자가 조용히 잘려나가는 버그가 있었다 —
    # 반드시 end != -1 확인 후에만 슬라이싱한다.
    if "```json" in response:
        start = response.find("```json") + 7
        end = response.find("```", start)
        if end != -1:
            response = response[start:end].strip()
    elif "```" in response:
        start = response.find("```") + 3
        end = response.find("```", start)
        if end != -1:
            response = response[start:end].strip()

    # Strategy 2: 첫 '{' ~ 마지막 '}' 추출
    if not response.startswith("{"):
        start = response.find("{")
        end = response.rfind("}") + 1
        if start != -1 and end > start:
            response = response[start:end]

    try:
        return json.loads(response)
    except json.JSONDecodeError:
        pass

    # Strategy 3: 잘린 JSON 복구 (열린 따옴표/브래킷 닫기) 후 재시도
    try:
        fixed = _fix_truncated_json(response)
        return json.loads(fixed)
    except (json.JSONDecodeError, Exception):
        pass

    return None


def _fix_truncated_json(text: str) -> str:
    """잘린 JSON 복구 시도 — 열린 문자열/브래킷을 닫는다."""
    in_string = False
    escape = False
    for ch in text:
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"':
            in_string = not in_string
    if in_string:
        text += '"'

    open_braces = text.count("{") - text.count("}")
    open_brackets = text.count("[") - text.count("]")
    text += "]" * max(0, open_brackets)
    text += "}" * max(0, open_braces)
    return text

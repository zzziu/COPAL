"""Protocol Agent - 실험 프로토콜 자동 생성"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, get_lang_instruction, parse_json_response
from agents.base.citation_facts import (allowed_pmids, prompt_block, scan_and_redact,
                                        drop_empty, cited_pmids, citation_rows, scope_note)
from agents.base.fact_common import tr


# === Input/Output Schemas ===

class ProtocolInput(BaseModel):
    """Protocol Agent 입력 스키마"""

    query: str = Field(..., description="실험 목적 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="Prior analysis results: 컨텍스트"
    )


class ProtocolStep(FlexibleModel):
    """프로토콜 단계"""

    step_number: int = Field(..., description="단계 번호")
    title: str = Field(..., description="단계 제목")
    description: str = Field(..., description="상세 설명")
    duration: str = Field("", description="예상 소요 시간")
    materials: list[str] = Field(default_factory=list, description="필요 재료/시약")
    notes: list[str] = Field(default_factory=list, description="주의사항")


class ProtocolOutput(FlexibleModel):
    """Protocol Agent 출력 스키마"""

    title: str = Field("", description="프로토콜 제목")
    objective: str = Field("", description="실험 목적")
    materials: list[str] = Field(default_factory=list, description="전체 재료 목록")
    equipment: list[str] = Field(default_factory=list, description="장비 목록")
    steps: list[dict[str, Any]] = Field(default_factory=list, description="실험 단계")
    expected_results: str = Field("", description="예상 결과")
    safety_notes: list[str] = Field(default_factory=list, description="안전 주의사항")
    estimated_duration: str = Field("", description="총 예상 소요 시간")
    references: list[str] = Field(default_factory=list, description="참고 문헌/프로토콜")
    scope_note: str = Field("", description="인용 범위와 제약")


# === Prompts ===

PROTOCOL_GENERATION_PROMPT = """당신은 분자생물학/생화학 실험 프로토콜을 작성하는 전문가입니다.

연구 질문과 Prior analysis results:를 바탕으로 구체적이고 실행 가능한 실험 프로토콜을 작성하세요.

## 연구 질문/실험 목적
{query}

## Prior analysis results:
{previous_results}

## 인용 가능 문헌
{citable}

## 프로토콜 작성 가이드라인
1. 각 단계는 구체적이고 재현 가능해야 합니다
2. 필요한 시약과 농도를 명시하세요
3. 온도, 시간 등 조건을 구체적으로 기술하세요
4. 안전 주의사항을 포함하세요
5. 예상 결과와 트러블슈팅 팁을 제시하세요

## 중요: 실제 실험실에서 바로 사용할 수 있는 수준의 상세한 프로토콜을 작성하세요
- objective는 실험의 학술적 배경과 의의를 포함하여 3문장 이상 작성하세요
- 각 step의 description은 정확한 농도, 온도, 시간, 부피, rpm 등을 명시하고 3~5문장으로 기술하세요
- 각 step의 notes에는 흔한 실수, 트러블슈팅 팁, 대안 프로토콜을 포함하세요
- 최소 6~10단계 이상의 상세한 프로토콜을 작성하세요
- expected_results는 정상 결과와 비정상 결과를 모두 기술하세요 (3문장 이상)

{lang_inst}

- references 는 위 '인용 가능 문헌' 의 PMID 로만 인용하세요 (예: PMID 12345678).
  저널명·연도·권·호 형식은 코드가 삭제합니다. 장비·시약 카탈로그 번호와 벤더
  문서는 references 에 그대로 적어도 됩니다. 목록이 비면 문헌은 인용하지 마세요

JSON 형식으로 응답하세요:
{{
    "title": "프로토콜 제목",
    "objective": "실험 목적 (학술적 배경과 의의 포함, 3문장 이상)",
    "materials": ["시약/재료 1 (정확한 농도/규격/카탈로그 번호)", "시약/재료 2"],
    "equipment": ["장비 1 (모델/사양)", "장비 2"],
    "steps": [
        {{
            "step_number": 1,
            "title": "단계 제목",
            "description": "상세 설명 (정확한 농도, 온도, 시간, 부피, rpm 포함, 3~5문장)",
            "duration": "소요 시간",
            "materials": ["이 단계에 필요한 재료 (농도/부피 포함)"],
            "notes": ["주의사항/트러블슈팅 팁"]
        }}
    ],
    "expected_results": "예상 결과 설명 (정상/비정상 결과 모두 포함, 3문장 이상)",
    "safety_notes": ["안전 주의사항 1 (구체적 위험 요소와 대처법)", "안전 주의사항 2"],
    "estimated_duration": "총 예상 소요 시간",
    "references": ["위 '인용 가능 문헌' 의 PMID 만 (예: PMID 12345678). 장비·시약 카탈로그나 벤더 문서는 그대로 적어도 됩니다"]
}}
"""


@ToolRegistry.register
class ProtocolAgent(BaseAgent):
    """
    연구 질문과 분석 결과를 바탕으로 실험 프로토콜을 생성하는 에이전트

    - Wet-lab 실험 절차서 자동 생성
    - 시약/장비 목록 작성
    - 단계별 상세 프로토콜
    - 안전 주의사항 포함
    """

    agent_name: ClassVar[str] = "Protocol_Agent"
    description: ClassVar[str] = "연구 질문에 맞는 실험 프로토콜을 자동 생성합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["protocol", "experiment", "wet-lab", "procedure"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = ProtocolInput
    output_schema: ClassVar = ProtocolOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """실험 프로토콜 생성"""
        query = input.query
        logger.info(f"Generating protocol for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"Prior analysis results: {len(sources)}collected, designing protocol...",
                {"phase": "collect", "sources": sources},
            )

            lang = input.parameters.get("lang", "ko")
            lang_inst = get_lang_instruction(lang)
            allowed = allowed_pmids(previous_results)
            prompt = PROTOCOL_GENERATION_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                citable=prompt_block(allowed),
                lang_inst=lang_inst,
            )

            await self.emit_progress(
                "Generating experimental protocol via LLM...",
                {"phase": "llm_generate"},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)
            # references 칸만 검사한다. materials·steps·safety_notes 는 보지 않아
            # 시약·장비 표기가 지워지지 않는다 (2026-11-03 리뷰).
            result_data, dropped = scan_and_redact(result_data, allowed,
                                                   fields=frozenset({"references"}))
            result_data = drop_empty(result_data, frozenset({"references"}))

            # 인용 확인 기록은 화면에 내지 않고 metadata 에만 남긴다 (개발자 확인용)
            citation_check = citation_rows(cited_pmids(result_data), dropped, allowed)
            output_data = ProtocolOutput(
                title=result_data.get("title", "실험 프로토콜"),
                objective=result_data.get("objective", ""),
                materials=result_data.get("materials", []),
                equipment=result_data.get("equipment", []),
                steps=result_data.get("steps", []),
                expected_results=result_data.get("expected_results", ""),
                safety_notes=result_data.get("safety_notes", []),
                estimated_duration=result_data.get("estimated_duration", ""),
                references=result_data.get("references", []),
                scope_note=scope_note(allowed, dropped),
            )

            step_count = len(output_data.steps)

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"프로토콜 생성 완료: '{output_data.title}' "
                f"({step_count}단계, {output_data.estimated_duration})",
                    f"Protocol generated: '{output_data.title}' "
                    f"({step_count} steps, {output_data.estimated_duration})",
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={
                    "citation_check": citation_check,
                    "step_count": step_count,
                    "material_count": len(output_data.materials),
                },
            )

        except Exception as e:
            logger.error(f"Protocol generation failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"프로토콜 생성 실패: {str(e)}",
                    f"Protocol generation failed: {str(e)}",
                ),
            )

    def _collect_previous_results(self, input: AgentInput) -> dict[str, Any]:
        """이전 에이전트 결과 수집"""
        results = {}
        for prev in input.previous_results:
            if prev.status in ("success", "partial") and prev.result:
                results[prev.agent_name] = prev.result
        for key, val in input.context.items():
            if key not in results and isinstance(val, dict):
                results[key] = val
        return results

    def _format_previous_results(self, results: dict[str, Any]) -> str:
        """이전 결과를 텍스트로 포맷팅 (상세)"""
        if not results:
            return "(Prior analysis results: 없음)"

        parts = []
        for agent, result in results.items():
            parts.append(f"### {agent}")
            if isinstance(result, dict):
                for key, val in result.items():
                    if isinstance(val, str) and len(val) > 5:
                        parts.append(f"- {key}: {val[:800]}")
                    elif isinstance(val, list):
                        parts.append(f"- {key}: {len(val)}건")
                        for item in val[:5]:
                            if isinstance(item, dict):
                                details = []
                                for k in ("title", "name", "statement", "description",
                                          "finding", "accession", "function"):
                                    if k in item and item[k]:
                                        details.append(f"{k}: {str(item[k])[:400]}")
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:400]}")
                            else:
                                parts.append(f"  - {str(item)[:400]}")
                    elif isinstance(val, dict):
                        parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:500]}")
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- {str(result)[:500]}")
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning(
            f"JSON parse failed for protocol response "
            f"(len={len(response)}): {response[:200]}..."
        )
        return {"title": self.tr("프로토콜 생성 실패", "Protocol generation failed"), "steps": []}


# CLI 진입점
if __name__ == "__main__":
    ProtocolAgent.cli_main()

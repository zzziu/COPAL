"""Inference Agent - 데이터 패턴 분석 및 생물학적 추론"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, get_lang_instruction, parse_json_response
from agents.base.citation_facts import (allowed_pmids, prompt_block, scan_and_redact,
                                        drop_empty, cited_pmids, citation_rows, scope_note)
from agents.base.fact_common import tr


# === Input/Output Schemas ===

class InferenceInput(BaseModel):
    """Inference Agent 입력 스키마"""

    query: str = Field(..., description="연구 질문")
    data_sources: dict[str, Any] = Field(
        default_factory=dict, description="분석할 데이터 소스"
    )


class InferenceOutput(FlexibleModel):
    """Inference Agent 출력 스키마"""

    summary: str = Field("", description="종합 분석 요약")
    key_findings: list[str] = Field(
        default_factory=list, description="key findings사항"
    )
    patterns: list[dict[str, Any]] = Field(
        default_factory=list, description="발견된 패턴"
    )
    conclusions: list[dict[str, Any]] = Field(
        default_factory=list, description="도출된 결론"
    )
    limitations: list[str] = Field(
        default_factory=list, description="분석 한계점"
    )
    scope_note: str = Field("", description="인용 범위와 제약")


# === Prompts ===

INFERENCE_PROMPT = """당신은 생물학 데이터 패턴을 분석하고 추론을 도출하는 전문가입니다.

이전 에이전트들이 수집한 모든 데이터를 종합 분석하여 생물학적 추론을 도출하세요.

## 연구 질문
{query}

## 수집된 데이터
{collected_data}

## 인용 가능 문헌
{citable}

## 분석 지침
1. 여러 데이터 소스 간의 일관된 패턴을 찾으세요
2. 상충되는 데이터가 있다면 명시하세요
3. 각 결론의 근거와 신뢰도를 명시하세요
4. 분석의 한계점을 솔직히 기술하세요
5. 후속 연구가 필요한 부분을 제시하세요
6. 위 '인용 가능 문헌' 목록이 비어 있지 않으면, 각 결론의 evidence 중 **최소 1개**에
   그 목록의 PMID 를 넣으세요. 형식은 "PMID 12345678" 입니다

## 중요: 상세하고 풍부한 분석을 제공하세요
- summary는 최소 3~5문장 이상의 상세한 종합 요약을 작성하세요
- key_findings는 각 항목을 2~3문장 이상으로 구체적 근거와 함께 기술하세요
- conclusions는 각 결론에 대해 배경, 메커니즘, 의미를 포함하여 상세히 서술하세요
- patterns는 데이터 간 연관성을 구체적으로 설명하세요
- evidence 는 위 '인용 가능 문헌' 의 PMID 를 본문에 그대로 적어 근거를 밝히세요
  (예: "… 로 보고되었다 (PMID 12345678)")
- 저널명·연도·권·호 형식("Nature Genetics, 2018, 50(3): 345-352")으로 쓰지 마세요.
  그 형식은 코드가 삭제합니다. 목록에 없는 문헌은 인용하지 마세요

{lang_inst}

JSON 형식으로 응답하세요:
{{
    "summary": "종합 분석 요약 (상세하게 3~5문장 이상)",
    "key_findings": [
        "key findings 1 (구체적 근거와 의미를 포함하여 2~3문장)",
        "key findings 2 (구체적 근거와 의미를 포함하여 2~3문장)"
    ],
    "patterns": [
        {{
            "description": "패턴 설명 (데이터 간 연관성을 구체적으로 2~3문장)",
            "data_sources": ["데이터 소스1", "데이터 소스2"],
            "strength": "strong|moderate|weak"
        }}
    ],
    "conclusions": [
        {{
            "statement": "결론 서술 (배경, 메커니즘, 의미를 포함하여 2~3문장)",
            "evidence": ["구체적 근거1 — … 로 보고되었다 (PMID 12345678)", "구체적 근거2 (PMID 23456789)"],
            "type": "confirmed|suggested|speculative"
        }}
    ],
    "limitations": ["한계점1 (구체적 설명)", "한계점2 (구체적 설명)"]
}}
"""


@ToolRegistry.register
class InferenceAgent(BaseAgent):
    """
    수집된 데이터의 패턴을 분석하고 생물학적 추론을 도출하는 에이전트

    - 다중 데이터 소스 통합 분석
    - 패턴 인식 및 상관관계 도출
    - 결론 도출 및 신뢰도 평가
    - 분석 한계점 명시
    """

    agent_name: ClassVar[str] = "Inference_Agent"
    description: ClassVar[str] = "수집된 데이터를 분석하여 생물학적 추론과 결론을 도출합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["inference", "analysis", "reasoning", "pattern"]

    llm_model_type: ClassVar[str] = "reasoning"

    input_schema: ClassVar = InferenceInput
    output_schema: ClassVar = InferenceOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """데이터 분석 및 추론 도출"""
        query = input.query
        logger.info(f"Running inference for: {query[:50]}...")

        # 모든 이전 결과 수집
        collected_data = self._collect_all_data(input)

        try:
            sources = list(collected_data.keys())
            await self.emit_progress(
                f"Collected {len(sources)} prior results, analyzing patterns...",
                {"phase": "collect", "sources": sources},
            )

            lang = input.parameters.get("lang", "ko")
            lang_inst = get_lang_instruction(lang)
            allowed = allowed_pmids(collected_data)
            prompt = INFERENCE_PROMPT.format(
                query=query,
                collected_data=self._format_collected_data(collected_data),
                citable=prompt_block(allowed),
                lang_inst=lang_inst,
            )

            await self.emit_progress(
                "Performing comprehensive inference via LLM (reasoning model)...",
                {"phase": "llm_inference"},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)
            # 스키마 칸을 믿지 않는다 — LLM 이 무엇을 쓰든 문자열을 검사해 지운다
            result_data, dropped = scan_and_redact(result_data, allowed)
            result_data = drop_empty(result_data)

            await self.emit_progress(
                f"Inference complete: {len(result_data.get('key_findings', []))} key findings, "
                f"{len(result_data.get('conclusions', []))}개 결론 도출",
                {"phase": "complete"},
            )

            # 인용 확인 기록은 화면에 내지 않고 metadata 에만 남긴다 (개발자 확인용)
            citation_check = citation_rows(cited_pmids(result_data), dropped, allowed)
            output_data = InferenceOutput(
                summary=result_data.get("summary", ""),
                key_findings=result_data.get("key_findings", []),
                patterns=result_data.get("patterns", []),
                conclusions=result_data.get("conclusions", []),
                limitations=result_data.get("limitations", []),
                scope_note=scope_note(allowed, dropped),
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"추론 완료: 핵심 발견 {len(output_data.key_findings)}건, "
                    f"결론 {len(output_data.conclusions)}건 도출",
                    f"Inference complete: {len(output_data.key_findings)} key findings, "
                    f"{len(output_data.conclusions)} conclusions drawn",
                ),
                next_suggested_agents=["Hypothesis_Agent", "Recommendation_Agent"],
                metadata={
                    "citation_check": citation_check,
                    "finding_count": len(output_data.key_findings),
                    "conclusion_count": len(output_data.conclusions),
                    "data_sources": list(collected_data.keys()),
                },
            )

        except Exception as e:
            logger.error(f"Inference failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"추론 실패: {str(e)}",
                    f"Inference failed: {str(e)}",
                ),
            )

    def _collect_all_data(self, input: AgentInput) -> dict[str, Any]:
        """모든 이전 결과 + 컨텍스트 수집"""
        data = {}

        for prev in input.previous_results:
            if prev.status in ("success", "partial") and prev.result:
                data[prev.agent_name] = prev.result

        for key, val in input.context.items():
            if key not in data and isinstance(val, dict):
                data[key] = val

        return data

    def _format_collected_data(self, data: dict[str, Any]) -> str:
        """수집된 데이터를 프롬프트용 텍스트로 포맷팅 (간결하게 — 타임아웃 방지)"""
        if not data:
            return "(수집된 데이터 없음)"

        parts = []
        for source, result in data.items():
            parts.append(f"### {source}")

            if isinstance(result, dict):
                for key, val in result.items():
                    if isinstance(val, list):
                        parts.append(f"- {key}: {len(val)}건")
                        for item in val[:3]:
                            if isinstance(item, dict):
                                details = []
                                for k in ("title", "name", "statement",
                                          "accession", "organism", "gene"):
                                    if k in item and item[k]:
                                        details.append(f"{k}: {str(item[k])[:150]}")
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:200]}")
                            else:
                                parts.append(f"  - {str(item)[:200]}")
                    elif isinstance(val, str) and len(val) > 10:
                        parts.append(f"- {key}: {val[:300]}")
                    elif isinstance(val, dict):
                        parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:300]}")
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- {str(result)[:300]}")

        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for inference response")
        return {
            "summary": self.tr("추론 결과를 파싱할 수 없습니다", "Could not parse the inference result"),
            "key_findings": [],
            "patterns": [],
            "conclusions": [],
            "limitations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    InferenceAgent.cli_main()

"""Hypothesis Agent - 수집된 데이터 기반 연구 가설 수립"""
import json
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, get_lang_instruction, parse_json_response
from agents.base.citation_facts import (allowed_pmids, prompt_block, scan_and_redact,
                                        drop_empty, cited_pmids, citation_rows, scope_note)
from agents.base.fact_common import tr


# === Input/Output Schemas ===

class HypothesisInput(BaseModel):
    """Hypothesis Agent 입력 스키마"""

    query: str = Field(..., description="연구 질문")
    previous_findings: dict[str, Any] = Field(
        default_factory=dict, description="이전 에이전트 분석 결과"
    )


class HypothesisOutput(FlexibleModel):
    """Hypothesis Agent 출력 스키마"""

    hypotheses: list[dict[str, Any]] = Field(
        default_factory=list, description="생성된 가설 목록"
    )
    primary_hypothesis: dict[str, Any] = Field(
        default_factory=dict, description="주요 가설"
    )
    supporting_evidence: list[str] = Field(
        default_factory=list, description="근거 요약"
    )
    testable_predictions: list[str] = Field(
        default_factory=list, description="검증 가능한 예측"
    )
    scope_note: str = Field("", description="인용 범위와 제약")


# === Prompts ===

HYPOTHESIS_GENERATION_PROMPT = """당신은 생물학 연구 가설을 수립하는 전문 과학자입니다.

이전 에이전트들이 수집한 데이터를 종합하여 연구 가설을 수립하세요.

## 연구 질문
{query}

## 수집된 데이터
{previous_findings}

## 인용 가능 문헌
{citable}

## 가설 수립 가이드라인
1. 데이터에 기반한 논리적 가설을 수립하세요
2. 각 가설은 검증 가능(testable)해야 합니다
3. 가설의 근거를 명확히 제시하세요
4. 3~5개의 가설을 우선순위와 함께 제시하세요
5. 가설 검증을 위한 실험 예측을 포함하세요
6. 위 '인용 가능 문헌' 목록이 비어 있지 않으면, 각 가설의 evidence 중 **최소 1개**에
   그 목록의 PMID 를 넣으세요. 형식은 "PMID 12345678" 입니다

## 중요: 상세하고 학술적인 가설을 수립하세요
- 각 가설의 statement는 과학적 배경, 메커니즘, 예상 결과를 포함하여 3~5문장으로 상세히 기술하세요
- evidence는 각 항목을 2문장 이상으로 서술하고, 위 '인용 가능 문헌' 의 PMID 를
  본문에 그대로 적어 근거를 밝히세요 (예: "… 보고되었다 (PMID 12345678)")
- 저널명·연도·권·호 형식("Nature Genetics, 2018, 50(3): 345-352")으로 쓰지 마세요.
  그 형식은 코드가 삭제합니다. 목록에 없는 문헌은 인용하지 마세요
- predictions는 구체적 실험 조건과 기대되는 관찰 결과를 명시하세요
- primary_hypothesis의 statement는 특히 상세하게 (5문장 이상) 작성하세요

{lang_inst}

JSON 형식으로 응답하세요:
{{
    "hypotheses": [
        {{
            "id": "H1",
            "statement": "가설 서술문 (과학적 배경과 메커니즘을 포함하여 3~5문장)",
            "type": "mechanistic|correlative|predictive",
            "evidence": ["구체적 근거1 — … 로 보고되었다 (PMID 12345678)", "구체적 근거2 (PMID 23456789)"],
            "predictions": ["구체적 실험 예측1 (실험 조건과 기대 결과 명시)", "구체적 실험 예측2"]
        }}
    ],
    "primary_hypothesis": {{
        "id": "H1",
        "statement": "주요 가설 (상세하게 5문장 이상)"
    }},
    "supporting_evidence": ["핵심 근거 요약 1 (2문장 이상, PMID 로 인용)", "핵심 근거 요약 2"],
    "testable_predictions": ["검증 가능한 예측 1 (구체적 실험 방법 포함)", "검증 가능한 예측 2"]
}}
"""


@ToolRegistry.register
class HypothesisAgent(BaseAgent):
    """
    이전 에이전트 결과를 종합하여 연구 가설을 수립하는 에이전트

    - 문헌, 서열, 구조, 네트워크 데이터 종합
    - 논리적 가설 생성 (mechanistic, correlative, predictive)
    - 검증 가능한 예측 제시
    - 가설 우선순위 결정
    """

    agent_name: ClassVar[str] = "Hypothesis_Agent"
    description: ClassVar[str] = "수집된 데이터를 기반으로 연구 가설을 수립합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "core"
    tags: ClassVar[list[str]] = ["hypothesis", "reasoning", "scientific-method"]

    llm_model_type: ClassVar[str] = "reasoning"

    input_schema: ClassVar = HypothesisInput
    output_schema: ClassVar = HypothesisOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """연구 가설 수립"""
        query = input.query
        logger.info(f"Generating hypotheses for: {query[:50]}...")

        # 이전 결과 수집
        previous_findings = self._collect_findings(input)

        try:
            sources = list(previous_findings.keys())
            await self.emit_progress(
                f"Collected {len(sources)} prior results, generating hypotheses...",
                {"phase": "collect", "sources": sources},
            )

            # LLM으로 가설 생성
            lang = input.parameters.get("lang", "ko")
            lang_inst = get_lang_instruction(lang)
            allowed = allowed_pmids(previous_findings)
            prompt = HYPOTHESIS_GENERATION_PROMPT.format(
                query=query,
                previous_findings=self._format_findings(previous_findings),
                citable=prompt_block(allowed),
                lang_inst=lang_inst,
            )

            await self.emit_progress(
                "Generating hypotheses via LLM (reasoning model)...",
                {"phase": "llm_generate"},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.6,
            )

            result_data = self._parse_json_response(response)
            # 스키마 칸을 믿지 않는다 — LLM 이 무엇을 쓰든 문자열을 검사해 지운다
            result_data, dropped = scan_and_redact(result_data, allowed)
            result_data = drop_empty(result_data)

            hypotheses = result_data.get("hypotheses", [])
            primary = result_data.get("primary_hypothesis", {})
            evidence = result_data.get("supporting_evidence", [])
            predictions = result_data.get("testable_predictions", [])

            # 인용 확인 기록은 화면에 내지 않고 metadata 에만 남긴다 (개발자 확인용)
            citation_check = citation_rows(cited_pmids(result_data), dropped, allowed)
            output_data = HypothesisOutput(
                hypotheses=hypotheses,
                primary_hypothesis=primary,
                supporting_evidence=evidence,
                testable_predictions=predictions,
                scope_note=scope_note(allowed, dropped),
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"{len(hypotheses)} hypotheses generated. "
                f"주요 가설: {(lambda s: s[:120] + '…' if len(s) > 120 else s)(primary.get('statement', 'N/A'))}",
                    f"{len(hypotheses)} hypotheses generated. "
                    f"Primary hypothesis: {(lambda s: s[:120] + '…' if len(s) > 120 else s)(primary.get('statement', 'N/A'))}",
                ),
                next_suggested_agents=["Inference_Agent", "Protocol_Agent"],
                metadata={"citation_check": citation_check, "hypothesis_count": len(hypotheses)},
            )

        except Exception as e:
            logger.error(f"Hypothesis generation failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"가설 생성 실패: {str(e)}",
                    f"Hypothesis generation failed: {str(e)}",
                ),
            )

    def _collect_findings(self, input: AgentInput) -> dict[str, Any]:
        """이전 에이전트 결과 수집"""
        findings = {}

        for prev in input.previous_results:
            if prev.status == "success" and prev.result:
                findings[prev.agent_name] = prev.result

        # context에서도 수집
        for key, val in input.context.items():
            if key not in findings and isinstance(val, dict):
                findings[key] = val

        return findings

    def _format_findings(self, findings: dict[str, Any]) -> str:
        """수집된 결과를 프롬프트용 텍스트로 포맷팅 (간결하게 — 타임아웃 방지)"""
        if not findings:
            return "(수집된 데이터 없음)"

        parts = []
        for agent_name, result in findings.items():
            parts.append(f"### {agent_name}")

            if isinstance(result, dict):
                for key, val in result.items():
                    if isinstance(val, list):
                        parts.append(f"- {key}: {len(val)}건")
                        # 문헌은 인용에 쓰이므로 더 많이, 대신 제목을 짧게 (토큰 총량 유지).
                        # pmid·journal·year 가 빠져 있어 인용이 지어내졌다 (2026-11-03).
                        is_lit = key == "articles"
                        for item in val[:10 if is_lit else 3]:
                            if isinstance(item, dict):
                                details = []
                                cap = 100 if is_lit else 150
                                for k in ("pmid", "title", "journal", "year", "name",
                                          "statement", "accession", "organism", "gene"):
                                    if k in item and item[k]:
                                        details.append(f"{k}: {str(item[k])[:cap]}")
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:200]}")
                            else:
                                parts.append(f"  - {str(item)[:200]}")
                    elif isinstance(val, str) and len(val) > 5:
                        parts.append(f"- {key}: {val[:300]}")
                    elif isinstance(val, dict):
                        parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:300]}")
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- 결과: {str(result)[:300]}")

        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for hypothesis response")
        return {
            "hypotheses": [],
            "primary_hypothesis": {},
            "supporting_evidence": [],
            "testable_predictions": [],
        }


# CLI 진입점
if __name__ == "__main__":
    HypothesisAgent.cli_main()

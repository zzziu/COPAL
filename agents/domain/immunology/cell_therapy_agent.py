"""Cell Therapy Agent - 세포치료 제조 프로토콜 설계, GMP 공정, 품질관리 및 규제 고려사항 분석"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_CELL_THERAPY_PROTOCOLS: list[dict] | None = None


def _load_cell_therapy_protocols() -> list[dict]:
    """cell_therapy_protocols.json 로드 (한 번만 읽고 캐싱)"""
    global _CELL_THERAPY_PROTOCOLS
    if _CELL_THERAPY_PROTOCOLS is not None:
        return _CELL_THERAPY_PROTOCOLS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "imm" / "cell_therapy_protocols.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _CELL_THERAPY_PROTOCOLS = json.load(f)
        logger.info(f"Loaded {len(_CELL_THERAPY_PROTOCOLS)} cell therapy protocols from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load cell therapy protocols: {e}")
        _CELL_THERAPY_PROTOCOLS = []
    return _CELL_THERAPY_PROTOCOLS


# === Input/Output Schemas ===

class CellTherapyInput(FlexibleModel):
    """Cell Therapy Agent 입력 스키마"""

    query: str = Field(..., description="세포치료 관련 연구 질문 또는 제조 프로토콜 요청")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class CellTherapyOutput(FlexibleModel):
    """Cell Therapy Agent 출력 스키마"""

    manufacturing_protocol: dict[str, Any] = Field(
        default_factory=dict, description="제조 단계, 기간, 조건"
    )
    quality_control: list[dict[str, Any]] = Field(
        default_factory=list, description="QC 항목별 기준값, 검사 방법"
    )
    scale_up_strategy: dict[str, Any] = Field(
        default_factory=dict, description="확대 전략, 장비, 배지"
    )
    cryopreservation: dict[str, Any] = Field(
        default_factory=dict, description="동결보존 조건, 해동 프로토콜"
    )
    regulatory_considerations: dict[str, Any] = Field(
        default_factory=dict, description="GMP 요건, 허가 요건"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "세포 수율과 해동 후 생존율은 공여자, 배양 조건, 동결 프로토콜에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 공정 검증 배치로 확인해야 합니다.",
            "Cell yield and post-thaw viability depend on donor, culture condition and freezing protocol. This analysis does not estimate them; confirm with process validation batches."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

CELL_THERAPY_DESIGN_PROMPT = """당신은 세포치료제 제조 및 GMP 공정 설계 전문가입니다.

연구 질문, 이전 분석 결과, 그리고 세포치료 프로토콜 레퍼런스를 참고하여
최적의 세포치료제 제조 프로토콜을 설계하고, 품질관리 전략 및 규제 고려사항을 제시하세요.

## 연구 질문 / 세포치료 대상
{query}

## 이전 분석 결과
{previous_results}

## 세포치료 프로토콜 레퍼런스
{reference_data}

## 설계 가이드라인
1. 세포 공급원, 분리, 활성화, 유전자 도입, 확대배양, 수확 전 과정을 포함하세요
2. 각 단계별 핵심 파라미터 (배지, 사이토카인, 온도, 기간)를 구체적으로 기술하세요
3. GMP 환경 요건 (클린룸 등급, 장비, 모니터링)을 명시하세요
4. 출하 시험 (release testing) QC 항목과 합격 기준을 제시하세요
5. 확대 생산 전략 (scale-up)과 동결보존 프로토콜을 포함하세요
6. 규제 관련 고려사항 (FDA/EMA IND 요건, 장기 추적 등)을 포함하세요

## 중요: 실제 GMP 시설에서 바로 적용 가능한 수준의 상세한 프로토콜을 작성하세요
- 각 단계의 시약, 장비, 시간, 조건을 구체적으로 명시하세요
- 품질 관리 항목별 검사 방법과 합격/불합격 기준을 제시하세요
- 해당 세포치료 유형에 승인된 제품이 있다면 참조하세요

JSON 형식으로 응답하세요:
{{
    "manufacturing_protocol": {{
        "cell_source": "세포 공급원 설명",
        "cell_type": "최종 세포 유형",
        "therapy_type": "자가/동종 여부",
        "steps": [
            {{
                "order": 1,
                "name": "단계 이름",
                "description": "상세 절차 설명 (2문장 이상)",
                "duration": "소요 시간/기간",
                "critical_parameters": {{
                    "media": "사용 배지",
                    "supplements": "사이토카인/첨가물",
                    "temperature_celsius": 37,
                    "equipment": "사용 장비"
                }}
            }}
        ],
        "total_duration_days": "전체 제조 기간"
    }},
    "quality_control": [
        {{
            "test_name": "QC 항목명",
            "method": "검사 방법",
            "acceptance_criteria": "합격 기준",
            "testing_stage": "검사 시점 (in-process/release/stability)",
            "turnaround_time": "검사 소요 시간"
        }}
    ],
    "scale_up_strategy": {{
        "approach": "확대 전략 설명",
        "bioreactor_system": "사용 바이오리액터",
        "culture_media": "대량 배양 배지",
        "target_batch_size": "목표 배치 규모",
        "automation": "자동화 수준 및 장비"
    }},
    "cryopreservation": {{
        "medium": "동결 보존액",
        "freezing_protocol": "동결 프로토콜 (속도, 장비)",
        "storage_temperature": "보관 온도",
        "thaw_protocol": "해동 절차",
        "stability_data": "안정성 데이터 요건"
    }},
    "regulatory_considerations": {{
        "classification": "제품 분류 (ATMP/생물학적제제/유전자치료제 등)",
        "gmp_requirements": ["GMP 시설 요건 목록"],
        "ind_requirements": ["IND 신청 요건 목록"],
        "long_term_followup": "장기 추적 요건",
        "comparability_studies": "공정 변경 시 동등성 연구 요건",
        "reference_guidelines": ["관련 가이드라인 목록"]
    }}
}}
"""


@ToolRegistry.register
class CellTherapyAgent(BaseAgent):
    """
    세포치료제 제조 프로토콜 설계, GMP 공정, 품질관리 및 규제 고려사항을 분석하는 에이전트

    - 세포치료제 제조 프로토콜 자동 설계 (세포 분리 → 활성화 → 유전자 도입 → 확대배양 → 수확)
    - QC 항목별 기준값 및 검사 방법 제시
    - 확대 생산 전략 (scale-up) 및 바이오리액터 선정
    - 동결보존 조건 및 해동 프로토콜
    - GMP/규제 요건 (FDA/EMA, IND, 장기 추적)
    """

    agent_name: ClassVar[str] = "Cell_Therapy_Agent"
    description: ClassVar[str] = "세포치료 제조 프로토콜 설계, GMP 공정, 품질관리 및 규제 고려사항을 분석합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["cell_therapy", "manufacturing", "gmp", "quality_control"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = CellTherapyInput
    output_schema: ClassVar = CellTherapyOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """세포치료제 제조 프로토콜 설계"""
        query = input.query
        logger.info(f"Designing cell therapy protocol for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 세포치료 프로토콜 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 세포치료 프로토콜 레퍼런스 로드
            protocols = _load_cell_therapy_protocols()
            reference_text = self._format_reference_data(protocols)

            prompt = CELL_THERAPY_DESIGN_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"세포치료 프로토콜 {len(protocols)}개 레퍼런스 참조, LLM 기반 제조 프로토콜 설계 중...",
                {"phase": "llm_generate", "protocols_count": len(protocols)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = CellTherapyOutput(
                manufacturing_protocol=result_data.get("manufacturing_protocol", {}),
                quality_control=result_data.get("quality_control", []),
                scale_up_strategy=result_data.get("scale_up_strategy", {}),
                cryopreservation=result_data.get("cryopreservation", {}),
                regulatory_considerations=result_data.get("regulatory_considerations", {}),
            )

            step_count = len(output_data.manufacturing_protocol.get("steps", []))
            qc_count = len(output_data.quality_control)
            therapy_type = output_data.manufacturing_protocol.get("therapy_type", "N/A")

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"세포치료 프로토콜 설계 완료: {step_count}단계 제조 공정, {qc_count}개 QC 항목",
                {"phase": "complete", "step_count": step_count, "qc_count": qc_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"세포치료 제조 프로토콜 설계 완료: {step_count}단계 공정 "
                f"({therapy_type}), QC {qc_count}개 항목, "
                f"총 소요기간 {output_data.manufacturing_protocol.get('total_duration_days', 'N/A')}",
                    f"Cell therapy manufacturing protocol designed: {step_count}-step process "
                    f"({therapy_type}), {qc_count} QC items, "
                    f"total duration {output_data.manufacturing_protocol.get('total_duration_days', 'N/A')}",
                ),
                next_suggested_agents=["Flow_Cytometry_Agent", "Recommendation_Agent"],
                metadata={
                    "step_count": step_count,
                    "qc_count": qc_count,
                    "therapy_type": therapy_type,
                    "protocols_referenced": len(protocols),
                },
            )

        except Exception as e:
            logger.error(f"Cell therapy protocol design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"세포치료 프로토콜 설계 실패: {str(e)}",
                    f"Cell therapy protocol design failed: {str(e)}",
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
        """이전 결과를 텍스트로 포맷팅 (상위 3개, 150자 제한)"""
        if not results:
            return "(이전 분석 결과 없음)"

        parts = []
        for agent, result in list(results.items())[:3]:
            parts.append(f"### {agent}")
            if isinstance(result, dict):
                for key, val in result.items():
                    if isinstance(val, str) and len(val) > 5:
                        parts.append(f"- {key}: {val[:150]}")
                    elif isinstance(val, list):
                        parts.append(f"- {key}: {len(val)}건")
                        for item in val[:3]:
                            if isinstance(item, dict):
                                details = []
                                for k in ("title", "name", "statement", "description",
                                          "finding", "accession", "function"):
                                    if k in item and item[k]:
                                        details.append(f"{k}: {str(item[k])[:150]}")
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:150]}")
                            else:
                                parts.append(f"  - {str(item)[:150]}")
                    elif isinstance(val, dict):
                        parts.append(f"- {key}: {json.dumps(val, ensure_ascii=False)[:150]}")
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- {str(result)[:150]}")
        return "\n".join(parts)

    def _format_reference_data(self, protocols: list[dict]) -> str:
        """세포치료 프로토콜 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not protocols:
            return "(세포치료 프로토콜 레퍼런스 없음)"

        parts = []
        for p in protocols:
            approved = p.get("approved_products", [])
            approved_names = ", ".join(
                a["name"] if isinstance(a, dict) else str(a)
                for a in approved[:3]
            ) if approved else "승인 제품 없음"

            steps = p.get("manufacturing_steps", [])
            step_summary = f"{len(steps)}단계" if steps else "N/A"

            parts.append(
                f"- **{p['protocol_name']}** ({p.get('therapy_type', 'N/A')}): "
                f"세포원: {p.get('cell_source', 'N/A')[:60]} | "
                f"세포유형: {p.get('cell_type', 'N/A')} | "
                f"제조기간: {p.get('duration_days', 'N/A')}일 | "
                f"공정: {step_summary} | "
                f"승인제품: {approved_names}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for cell therapy response")
        return {
            "manufacturing_protocol": {
                "cell_source": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "cell_type": "",
                "therapy_type": "",
                "steps": [],
                "total_duration_days": "N/A",
            },
            "quality_control": [],
            "scale_up_strategy": {
                "approach": "",
                "bioreactor_system": "",
                "culture_media": "",
                "target_batch_size": "",
                "automation": "",
            },
            "cryopreservation": {
                "medium": "",
                "freezing_protocol": "",
                "storage_temperature": "",
                "thaw_protocol": "",
                "stability_data": "",
            },
            "regulatory_considerations": {
                "classification": "",
                "gmp_requirements": [],
                "ind_requirements": [],
                "long_term_followup": "",
                "comparability_studies": "",
                "reference_guidelines": [],
            },
        }


# CLI 진입점
if __name__ == "__main__":
    CellTherapyAgent.cli_main()

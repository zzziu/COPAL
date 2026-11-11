"""Purification Agent - 단백질 정제 전략 설계 및 다단계 크로마토그래피 프로토콜 생성"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr
from agents.base.protein_facts import collect_protein_facts, prepend_facts_block, selection_table


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_PURIFICATION_METHODS: list[dict] | None = None

def _load_purification_methods() -> list[dict]:
    """purification_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _PURIFICATION_METHODS
    if _PURIFICATION_METHODS is not None:
        return _PURIFICATION_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "mol" / "purification_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _PURIFICATION_METHODS = json.load(f)
        logger.info(f"Loaded {len(_PURIFICATION_METHODS)} purification methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load purification methods: {e}")
        _PURIFICATION_METHODS = []
    return _PURIFICATION_METHODS


# === Input/Output Schemas ===

class PurificationInput(FlexibleModel):
    """Purification Agent 입력 스키마"""

    query: str = Field(..., description="정제 대상 단백질 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class PurificationStep(FlexibleModel):
    """정제 단계"""

    order: int = Field(..., description="단계 순서")
    name: str = Field(..., description="정제 단계 이름")
    type: str = Field("", description="크로마토그래피 타입 (affinity, ion_exchange, size_exclusion 등)")
    rationale: str = Field("", description="이 단계를 선택한 근거")
    parameters: dict[str, Any] = Field(default_factory=dict, description="실험 파라미터")


class QualityControl(BaseModel):
    """품질 관리"""

    methods: list[str] = Field(default_factory=list, description="QC 방법 목록")
    acceptance_criteria: dict[str, Any] = Field(default_factory=dict, description="합격 기준")


class StorageConditions(FlexibleModel):
    """보관 조건"""

    buffer: str = Field("", description="보관 버퍼")
    temperature_celsius: float = Field(-80, description="보관 온도 (C)")
    additives: list[str] = Field(default_factory=list, description="첨가물 목록")


class PurificationOutput(FlexibleModel):
    """Purification Agent 출력 스키마"""

    # 앞 단계 UniProt 조회에서 고른 질문의 단백질 + Biopython 계산값 (LLM 출력과 별개)
    protein_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="UniProt 조회·Biopython 계산 단백질 사실값"
    )
    # 공개 DB 조회·계산 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회·계산 결과 표"
    )

    purification_strategy: dict[str, Any] = Field(
        default_factory=dict, description="정제 전략 개요"
    )
    steps: list[dict[str, Any]] = Field(
        default_factory=list, description="다단계 정제 단계"
    )
    quality_control: dict[str, Any] = Field(
        default_factory=dict, description="품질 관리 방법"
    )
    storage_conditions: dict[str, Any] = Field(
        default_factory=dict, description="최종 보관 조건"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "예상 순도·수율·회수율은 발현량, 용해도, 컬럼 용량, 시료 상태에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 소규모 예비 정제로 확인해야 합니다.",
            "Expected purity, yield and recovery depend on expression level, solubility, column capacity and sample condition. This analysis does not estimate them; confirm with a small-scale pilot run."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

PURIFICATION_DESIGN_PROMPT = """당신은 단백질 정제 전략을 설계하는 생화학 전문가입니다.

연구 질문, 이전 분석 결과, 그리고 사용 가능한 정제 방법 목록을 참고하여
최적의 다단계 크로마토그래피 정제 프로토콜을 설계하세요.

## 연구 질문 / 정제 대상
{query}

## 이전 분석 결과
{previous_results}

## 사용 가능한 정제 방법 레퍼런스
{purification_methods}

## 설계 가이드라인
1. 단백질의 특성 (태그, 크기, pI, 용해도 등)에 따라 적합한 방법을 선택하세요
2. Capture → Intermediate → Polishing 순서로 다단계 설계하세요
3. 각 단계의 선택 근거를 명확히 기술하세요
4. 예상 순도와 회수율을 단계별로 제시하세요
5. 최종 품질 관리 방법과 보관 조건을 포함하세요

## 중요: 실제 실험실에서 바로 사용할 수 있는 수준의 구체적인 프로토콜을 작성하세요
- 각 단계의 버퍼 조성, 유속, 온도, 컬럼 사양을 명시하세요
- 최소 3단계 이상의 다단계 정제를 설계하세요
- 태그 절단(TEV/3C protease 등)이 필요한 경우 포함하세요

JSON 형식으로 응답하세요:
{{
    "purification_strategy": {{
        "approach": "전체 정제 전략 설명 (3문장 이상)"
    }},
    "steps": [
        {{
            "order": 1,
            "name": "단계 이름 (예: Ni-NTA Affinity Capture)",
            "type": "크로마토그래피 타입 (affinity/ion_exchange/size_exclusion/hydrophobic_interaction/mixed_mode/desalting)",
            "rationale": "이 단계를 선택한 과학적 근거 (2문장 이상)",
            "parameters": {{
                "column": "컬럼명 및 사양",
                "binding_buffer": "결합 버퍼 조성",
                "elution_buffer": "용출 버퍼 조성",
                "flow_rate_ml_min": 1.0,
                "temperature_celsius": 4,
                "sample_preparation": "시료 준비 방법"
            }}
        }}
    ],
    "quality_control": {{
        "methods": ["SDS-PAGE", "Western blot", "SEC-MALS", "활성 분석"],
        "acceptance_criteria": {{
            "purity_percent": 95,
            "endotoxin_EU_per_mg": 1.0,
            "aggregation_percent": 5,
            "activity_retention_percent": 80
        }}
    }},
    "storage_conditions": {{
        "buffer": "보관 버퍼 조성",
        "temperature_celsius": -80,
        "additives": ["10% glycerol", "1mM DTT"]
    }}
}}
"""


@ToolRegistry.register
class PurificationAgent(BaseAgent):
    """
    단백질 발현/구조 정보를 받아 다단계 정제 전략을 LLM으로 설계하는 에이전트

    - 다단계 크로마토그래피 프로토콜 자동 생성
    - Capture / Intermediate / Polishing 단계 설계
    - 품질 관리 및 보관 조건 제시
    - 정제 방법 레퍼런스 DB 참조
    """

    agent_name: ClassVar[str] = "Purification_Agent"
    description: ClassVar[str] = "단백질 정제 전략 설계 및 다단계 크로마토그래피 프로토콜을 생성합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["purification", "chromatography", "molecular_biology", "protein"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = PurificationInput
    output_schema: ClassVar = PurificationOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """단백질 정제 전략 설계"""
        query = input.query
        logger.info(f"Designing purification strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        # UniProt 조회값 + Biopython 계산값. 이전 결과 요약은 서열을 버리므로
        # 따로 계산해 프롬프트 앞에 붙이고, 결과에도 LLM 출력과 분리해 남긴다.
        protein_facts, protein_note = collect_protein_facts(
            previous_results, input.query, list(input.previous_results))
        # 질문의 단백질을 고르지 못했으면 그 사유를 결과 화면에 보인다
        db_facts: list[dict] = [] if protein_facts else [
            t for t in [selection_table(protein_note)] if t]

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 정제 전략 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 정제 방법 레퍼런스 로드
            methods = _load_purification_methods()
            methods_text = self._format_methods_reference(methods)

            prompt = PURIFICATION_DESIGN_PROMPT.format(
                query=query,
                previous_results=prepend_facts_block(
                    protein_facts, self._format_previous_results(previous_results)),
                purification_methods=methods_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"정제 방법 {len(methods)}개 레퍼런스 참조, LLM 기반 정제 전략 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = PurificationOutput(
                purification_strategy=result_data.get("purification_strategy", {}),
                steps=result_data.get("steps", []),
                quality_control=result_data.get("quality_control", {}),
                storage_conditions=result_data.get("storage_conditions", {}),
            )

            step_count = len(output_data.steps)
            approach = output_data.purification_strategy.get("approach", "")

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"정제 전략 설계 완료: {step_count}단계 프로토콜 생성",
                {"phase": "complete", "step_count": step_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(update={"protein_facts": protein_facts,
                                                    "db_facts": db_facts}).model_dump(),
                reasoning=self.tr(
                    f"정제 전략 설계 완료: {step_count}단계 크로마토그래피 프로토콜",
                    f"Purification strategy designed: {step_count}-step chromatography protocol",
                ),
                next_suggested_agents=["Data_Agent"],
                metadata={
                    "step_count": step_count,
                    "strategy_approach": approach[:200],
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Purification strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"정제 전략 설계 실패: {str(e)}",
                    f"Purification strategy design failed: {str(e)}",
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

    def _format_methods_reference(self, methods: list[dict]) -> str:
        """정제 방법 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(정제 방법 레퍼런스 없음)"

        parts = []
        for m in methods:
            parts.append(
                f"- **{m['name']}** ({m['type']}): {m['principle']} | "
                f"적합: {', '.join(m.get('suitable_for', [])[:2])} | "
                f"순도: {m.get('typical_purity_percent', 'N/A')}%, "
                f"회수율: {m.get('typical_recovery_percent', 'N/A')}%"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for purification response")
        return {
            "purification_strategy": {
                "approach": self.tr("JSON 파싱 실패", "JSON parsing failed"),
            },
            "steps": [],
            "quality_control": {"methods": [], "acceptance_criteria": {}},
            "storage_conditions": {"buffer": "", "temperature_celsius": -80, "additives": []},
        }


# CLI 진입점
if __name__ == "__main__":
    PurificationAgent.cli_main()

"""Expression Agent - 단백질 발현 시스템 최적화"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.protein_facts import collect_protein_facts, prepend_facts_block, selection_table


# === Input/Output Schemas ===

class ExpressionInput(FlexibleModel):
    """Expression Agent 입력 스키마"""

    query: str = Field(..., description="단백질 발현 관련 질문 또는 요청")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class ExpressionSystemRank(FlexibleModel):
    """발현 시스템 순위 항목"""

    rank: int = Field(..., description="추천 순위")
    system: str = Field("", description="발현 시스템 이름")
    organism: str = Field("", description="숙주 생물")
    advantages: list[str] = Field(default_factory=list, description="장점")
    disadvantages: list[str] = Field(default_factory=list, description="단점")


class CodonOptimization(FlexibleModel):
    """코돈 최적화 정보"""

    rare_codons_percent: float = Field(0, description="희귀 코돈 비율 (%)")
    recommendation: str = Field("", description="코돈 최적화 권장 사항")


class ExpressionConditions(FlexibleModel):
    """발현 조건"""

    strain: str = Field("", description="추천 균주/세포주")
    media: str = Field("", description="배양 배지")
    temperature_growth: float = Field(37, description="성장 온도 (C)")
    temperature_induction: float = Field(16, description="유도 온도 (C)")
    inducer: str = Field("", description="유도제")
    inducer_concentration: str = Field("", description="유도제 농도")
    induction_time_hours: float = Field(0, description="유도 시간 (시간)")
    cell_density_od600: float = Field(0.0, description="유도 시 세포 밀도 (OD600)")


class SolubilityPrediction(BaseModel):
    """용해도 예측"""

    risk: str = Field("", description="불용성 위험 (low/medium/high)")
    recommendations: list[str] = Field(default_factory=list, description="용해도 개선 권장 사항")


class ExpressionOutput(FlexibleModel):
    """Expression Agent 출력 스키마"""

    # 앞 단계 UniProt 조회에서 고른 질문의 단백질 + Biopython 계산값 (LLM 출력과 별개)
    protein_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="UniProt 조회·Biopython 계산 단백질 사실값"
    )
    # 공개 DB 조회·계산 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회·계산 결과 표"
    )

    expression_systems: list[dict[str, Any]] = Field(
        default_factory=list, description="추천 발현 시스템 순위"
    )
    codon_optimization: dict[str, Any] = Field(
        default_factory=dict, description="코돈 최적화 정보"
    )
    expression_conditions: dict[str, Any] = Field(
        default_factory=dict, description="최적 발현 조건"
    )
    solubility_prediction: dict[str, Any] = Field(
        default_factory=dict, description="용해도 예측"
    )


# === Pseudo Data Loader ===

def _load_expression_systems() -> list[dict[str, Any]]:
    """expression_systems.json 참조 데이터 로드"""
    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data"
        / "reference"
        / "mol"
        / "expression_systems.json"
    )
    try:
        with open(data_path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError) as e:
        logger.warning(f"Expression systems data load failed: {e}")
        return []


# === Prompts ===

EXPRESSION_PROMPT = """당신은 단백질 발현 시스템 최적화 전문가입니다.

연구 질문과 이전 분석 결과, 발현 시스템 데이터베이스를 바탕으로 최적의 발현 전략을 추천하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 발현 시스템 데이터베이스
{expression_systems_db}

## 분석 가이드라인
1. 대상 단백질의 특성(크기, 접힘, PTM 필요 여부, 용해도)을 고려하여 발현 시스템을 순위화하세요
2. 코돈 최적화 필요 여부를 평가하세요
3. 구체적인 발현 조건(균주, 배지, 온도, 유도제, 시간)을 제시하세요
4. 불용성 위험과 대응 방안을 평가하세요
5. 이전 분석 결과(서열 정보, 구조 예측, 문헌)가 있으면 반영하세요

## 중요: 실제 실험실에서 활용 가능한 수준의 구체적 발현 전략을 제시하세요
- expression_systems는 최소 3개 이상 순위화하고, 각 시스템의 장단점을 구체적으로 서술하세요
- expression_conditions의 모든 필드를 빠짐없이 채우세요
- solubility_prediction은 위험도와 함께 구체적인 개선 방안을 3개 이상 제시하세요

JSON 형식으로 응답하세요:
{{
    "expression_systems": [
        {{
            "rank": 1,
            "system": "발현 시스템 이름",
            "organism": "숙주 생물",
            "advantages": ["장점1", "장점2"],
            "disadvantages": ["단점1", "단점2"]
        }}
    ],
    "codon_optimization": {{
        "rare_codons_percent": 0,
        "recommendation": "코돈 최적화 권장 사항"
    }},
    "expression_conditions": {{
        "strain": "추천 균주/세포주",
        "media": "배양 배지",
        "temperature_growth": 37,
        "temperature_induction": 16,
        "inducer": "유도제",
        "inducer_concentration": "유도제 농도",
        "induction_time_hours": 16,
        "cell_density_od600": 0.6
    }},
    "solubility_prediction": {{
        "risk": "low/medium/high",
        "recommendations": ["권장사항1", "권장사항2", "권장사항3"]
    }}
}}
"""


@ToolRegistry.register
class ExpressionAgent(BaseAgent):
    """
    단백질 발현 시스템 선택 및 발현 조건을 최적화하는 에이전트

    - 단백질 특성에 기반한 발현 시스템 순위화
    - 코돈 최적화 필요 여부 평가
    - 구체적인 발현 조건 추천
    - 불용성 위험 평가 및 대응 방안
    """

    agent_name: ClassVar[str] = "Expression_Agent"
    description: ClassVar[str] = "단백질 발현 시스템 선택 및 발현 조건을 최적화합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = [
        "expression",
        "molecular_biology",
        "codon_optimization",
        "protein_production",
    ]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = ExpressionInput
    output_schema: ClassVar = ExpressionOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """단백질 발현 시스템 최적화"""
        query = input.query
        logger.info(f"Optimizing expression system for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        # UniProt 조회값 + Biopython 계산값. 이전 결과 요약은 서열을 버리므로
        # 따로 계산해 프롬프트 앞에 붙이고, 결과에도 LLM 출력과 분리해 남긴다.
        protein_facts, protein_note = collect_protein_facts(
            previous_results, input.query, list(input.previous_results))
        # 질문의 단백질을 고르지 못했으면 그 사유를 결과 화면에 보인다
        db_facts: list[dict] = [] if protein_facts else [
            t for t in [selection_table(protein_note)] if t]

        try:
            # 1. 이전 결과 수집 및 참조 데이터 로드
            sources = list(previous_results.keys())
            expression_systems = _load_expression_systems()
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, "
                f"발현 시스템 DB {len(expression_systems)}개 로드 완료",
                {"phase": "collect", "sources": sources,
                 "systems_count": len(expression_systems)},
            )

            # 2. 발현 시스템 DB를 프롬프트에 주입
            systems_text = json.dumps(expression_systems, ensure_ascii=False, indent=2)
            prompt = EXPRESSION_PROMPT.format(
                query=query,
                previous_results=prepend_facts_block(
                    protein_facts, self._format_previous_results(previous_results)),
                expression_systems_db=systems_text,
            )

            await self.emit_progress(
                "LLM 기반 최적 발현 시스템 분석 중...",
                {"phase": "llm_generate"},
            )

            # 3. LLM 호출
            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = ExpressionOutput(
                expression_systems=result_data.get("expression_systems", []),
                codon_optimization=result_data.get("codon_optimization", {}),
                expression_conditions=result_data.get("expression_conditions", {}),
                solubility_prediction=result_data.get("solubility_prediction", {}),
            )

            system_count = len(output_data.expression_systems)
            top_system = ""
            if output_data.expression_systems:
                top_system = output_data.expression_systems[0].get("system", "")

            await self.emit_progress(
                f"발현 시스템 {system_count}개 분석 완료, "
                f"1순위: {top_system}",
                {"phase": "complete", "system_count": system_count,
                 "top_system": top_system},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(update={"protein_facts": protein_facts,
                                                    "db_facts": db_facts}).model_dump(),
                reasoning=self.tr(
                    f"발현 시스템 최적화 완료: "
                f"{system_count}개 시스템 순위화, 1순위 '{top_system}'",
                    f"Expression system optimization complete: "
                    f"{system_count} systems ranked, top choice '{top_system}'",
                ),
                next_suggested_agents=["Purification_Agent"],
                metadata={
                    "system_count": system_count,
                    "top_system": top_system,
                    "solubility_risk": output_data.solubility_prediction.get(
                        "risk", "unknown"
                    ),
                },
            )

        except Exception as e:
            logger.error(f"Expression optimization failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"발현 시스템 최적화 실패: {str(e)}",
                    f"Expression system optimization failed: {str(e)}",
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
        """이전 결과를 텍스트로 포맷팅 (상위 3개 항목, 150자 제한)"""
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
                                for k in (
                                    "title", "name", "statement", "description",
                                    "finding", "accession", "function",
                                ):
                                    if k in item and item[k]:
                                        details.append(
                                            f"{k}: {str(item[k])[:150]}"
                                        )
                                if details:
                                    parts.append(f"  - {' | '.join(details)}")
                                else:
                                    parts.append(f"  - {str(item)[:150]}")
                            else:
                                parts.append(f"  - {str(item)[:150]}")
                    elif isinstance(val, dict):
                        parts.append(
                            f"- {key}: {json.dumps(val, ensure_ascii=False)[:150]}"
                        )
                    elif isinstance(val, (int, float)):
                        parts.append(f"- {key}: {val}")
            else:
                parts.append(f"- {str(result)[:150]}")
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for expression response")
        return {
            "expression_systems": [],
            "codon_optimization": {},
            "expression_conditions": {},
            "solubility_prediction": {},
        }


# CLI 진입점
if __name__ == "__main__":
    ExpressionAgent.cli_main()

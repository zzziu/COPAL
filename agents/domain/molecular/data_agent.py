"""Data Agent (Molecular Biology) - 단백질 특성화 실험 설계 및 데이터 분석 가이드"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_CHARACTERIZATION_METHODS: list[dict] | None = None


def _load_characterization_methods() -> list[dict]:
    """characterization_methods.json 로드 (캐싱)"""
    global _CHARACTERIZATION_METHODS
    if _CHARACTERIZATION_METHODS is not None:
        return _CHARACTERIZATION_METHODS

    json_path = (
        Path(__file__).parent.parent.parent.parent
        / "data"
        / "reference"
        / "mol"
        / "characterization_methods.json"
    )
    try:
        with open(json_path, encoding="utf-8") as f:
            _CHARACTERIZATION_METHODS = json.load(f)
        logger.info(f"Loaded {len(_CHARACTERIZATION_METHODS)} characterization methods")
    except FileNotFoundError:
        logger.warning(f"Characterization methods file not found: {json_path}")
        _CHARACTERIZATION_METHODS = []
    except json.JSONDecodeError as e:
        logger.warning(f"JSON parse error in characterization methods: {e}")
        _CHARACTERIZATION_METHODS = []

    return _CHARACTERIZATION_METHODS


# === Input/Output Schemas ===


class DataAgentInput(FlexibleModel):
    """Data Agent 입력 스키마"""

    query: str = Field(..., description="특성화 실험 목적 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class ExperimentDesign(BaseModel):
    """개별 실험 설계"""

    id: str = Field(..., description="실험 ID (예: EXP_001)")
    name: str = Field("", description="실험 이름")
    method: str = Field("", description="분석 방법")
    purpose: str = Field("", description="실험 목적")
    protocol_summary: str = Field("", description="프로토콜 요약")
    parameters: dict[str, Any] = Field(default_factory=dict, description="실험 파라미터")
    acceptance_criteria: dict[str, Any] = Field(
        default_factory=dict, description="합격 기준"
    )


class DataAgentOutput(FlexibleModel):
    """Data Agent 출력 스키마"""

    characterization_plan: dict[str, Any] = Field(
        default_factory=dict, description="특성화 계획 (목적, 기간, 장비)"
    )
    experiments: list[dict[str, Any]] = Field(
        default_factory=list, description="실험 목록"
    )
    data_interpretation_guide: dict[str, Any] = Field(
        default_factory=dict, description="데이터 해석 가이드"
    )


# === Prompts ===

DATA_AGENT_PROMPT = """당신은 단백질 특성화 실험 설계 및 데이터 분석 전문가입니다.

연구 질문과 이전 분석 결과(정제, 구조 등)를 바탕으로 포괄적인 단백질 특성화 실험 계획을 수립하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 참조: 사용 가능한 특성화 방법 DB
{characterization_methods}

## 실험 설계 가이드라인
1. 단백질의 특성과 연구 목적에 맞는 분석법을 선택하세요
2. 각 실험의 목적, 프로토콜 요약, 파라미터, 합격 기준을 구체적으로 기술하세요
3. 실험 순서는 논리적으로 배치하세요 (기본 QC → 구조 분석 → 기능 분석)
4. 데이터 해석 가이드에 핵심 지표와 품질 기준을 포함하세요
5. 참조 DB의 정보를 활용하되, 단백질 특성에 맞게 파라미터를 조정하세요

## 중요: 실제 연구실에서 바로 사용할 수 있는 수준의 상세한 실험 계획을 작성하세요
- characterization_plan의 purpose는 실험의 학술적 배경과 의의를 포함하여 3문장 이상 작성하세요
- 최소 3~5개의 실험을 설계하세요
- 각 실험의 protocol_summary는 핵심 절차를 3~5문장으로 기술하세요
- acceptance_criteria는 정량적 기준을 포함하세요
- data_interpretation_guide는 결과 해석에 필요한 구체적 기준값을 포함하세요

JSON 형식으로 응답하세요:
{{
    "characterization_plan": {{
        "purpose": "특성화 목적 (학술적 배경과 의의 포함, 3문장 이상)",
        "estimated_duration_weeks": 2,
        "required_equipment": ["장비1", "장비2"]
    }},
    "experiments": [
        {{
            "id": "EXP_001",
            "name": "실험 이름",
            "method": "분석 방법명",
            "purpose": "이 실험의 구체적 목적",
            "protocol_summary": "핵심 절차 요약 (3~5문장)",
            "parameters": {{
                "protein_concentration": "값",
                "temperature": "값"
            }},
            "acceptance_criteria": {{
                "metric_name": "기준값 및 판정 기준"
            }}
        }}
    ],
    "data_interpretation_guide": {{
        "key_metrics": {{
            "metric_name": "정상 범위 및 해석 방법"
        }},
        "quality_thresholds": {{
            "threshold_name": "기준값 및 판정"
        }}
    }}
}}
"""


@ToolRegistry.register
class MolDataAgent(BaseAgent):
    """
    단백질 특성화 실험 설계 및 데이터 분석 가이드를 제공하는 에이전트

    - 정제된 단백질/구조 정보를 기반으로 특성화 실험 계획 수립
    - DLS, SPR, ITC, DSF, CD, SEC-MALS 등 분석법 추천
    - 실험 파라미터 및 합격 기준 설정
    - 데이터 해석 가이드 제공
    """

    agent_name: ClassVar[str] = "Data_Agent"
    description: ClassVar[str] = "단백질 특성화 실험 설계 및 데이터 분석 가이드를 제공합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = [
        "characterization",
        "biophysics",
        "data_analysis",
        "molecular_biology",
    ]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = DataAgentInput
    output_schema: ClassVar = DataAgentOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """단백질 특성화 실험 설계"""
        query = input.query
        logger.info(f"Designing characterization plan for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # 1) 이전 결과 수집 및 참조 데이터 로드
            sources = list(previous_results.keys())
            methods = _load_characterization_methods()
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, "
                f"특성화 방법 DB {len(methods)}건 로드 완료",
                {"phase": "collect", "sources": sources, "methods_count": len(methods)},
            )

            # 2) 참조 데이터 포맷팅
            methods_text = self._format_methods_reference(methods)

            prompt = DATA_AGENT_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                characterization_methods=methods_text,
            )

            # 3) LLM 기반 실험 설계
            await self.emit_progress(
                "LLM 기반 단백질 특성화 실험 계획 생성 중...",
                {"phase": "llm_generate"},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = DataAgentOutput(
                characterization_plan=result_data.get("characterization_plan", {}),
                experiments=result_data.get("experiments", []),
                data_interpretation_guide=result_data.get(
                    "data_interpretation_guide", {}
                ),
            )

            exp_count = len(output_data.experiments)
            duration = output_data.characterization_plan.get(
                "estimated_duration_weeks", "N/A"
            )

            await self.emit_progress(
                f"특성화 실험 계획 완료: {exp_count}개 실험, "
                f"예상 기간 {duration}주",
                {"phase": "complete", "experiment_count": exp_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"특성화 실험 계획 수립 완료: {exp_count}개 실험, "
                f"예상 기간 {duration}주",
                    f"Characterization experiment plan established: {exp_count} experiments, "
                    f"estimated duration {duration} weeks",
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={
                    "experiment_count": exp_count,
                    "estimated_duration_weeks": duration,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Characterization plan generation failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"특성화 실험 설계 실패: {str(e)}",
                    f"Characterization experiment design failed: {str(e)}",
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
                                for k in (
                                    "title",
                                    "name",
                                    "statement",
                                    "description",
                                    "finding",
                                    "accession",
                                    "function",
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

    def _format_methods_reference(self, methods: list[dict]) -> str:
        """특성화 방법 DB를 프롬프트 주입용 텍스트로 변환"""
        if not methods:
            return "(참조 데이터 없음)"

        parts = []
        for m in methods:
            name = m.get("name", "Unknown")
            category = m.get("category", "")
            purpose = m.get("purpose", "")
            equipment = m.get("equipment", "")
            duration = m.get("duration_hours", "N/A")
            metrics = m.get("key_metrics", {})
            metrics_str = ", ".join(
                f"{k}: {v}" for k, v in list(metrics.items())[:3]
            )
            parts.append(
                f"- **{name}** [{category}]: {purpose} "
                f"(장비: {equipment}, 소요: {duration}h, 지표: {metrics_str})"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for data agent response")
        return {
            "characterization_plan": {
                "purpose": self.tr("특성화 계획 생성 실패", "Characterization plan generation failed"),
                "estimated_duration_weeks": 0,
                "required_equipment": [],
            },
            "experiments": [],
            "data_interpretation_guide": {
                "key_metrics": {},
                "quality_thresholds": {},
            },
        }


# CLI 진입점
if __name__ == "__main__":
    MolDataAgent.cli_main()

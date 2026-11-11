"""Proteomics Agent - 질량분석 기반 프로테오믹스 전략 설계, 단백질 정량 방법 추천, PTM 분석 가이드"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_PROTEOMICS_METHODS: list[dict] | None = None


def _load_proteomics_methods() -> list[dict]:
    """proteomics_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _PROTEOMICS_METHODS
    if _PROTEOMICS_METHODS is not None:
        return _PROTEOMICS_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "omi" / "proteomics_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _PROTEOMICS_METHODS = json.load(f)
        logger.info(f"Loaded {len(_PROTEOMICS_METHODS)} proteomics methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load proteomics methods: {e}")
        _PROTEOMICS_METHODS = []
    return _PROTEOMICS_METHODS


# === Input/Output Schemas ===

class ProteomicsInput(FlexibleModel):
    """Proteomics Agent 입력 스키마"""

    query: str = Field(..., description="프로테오믹스 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class ProteomicsOutput(FlexibleModel):
    """Proteomics Agent 출력 스키마"""

    experimental_strategy: dict[str, Any] = Field(
        default_factory=dict, description="전체 프로테오믹스 실험 전략 및 목표"
    )
    sample_preparation: dict[str, Any] = Field(
        default_factory=dict, description="시료 준비, 단백질 추출, 효소 분해 방법"
    )
    ms_acquisition: dict[str, Any] = Field(
        default_factory=dict, description="질량분석 획득 방법 및 장비 설정"
    )
    quantification_method: dict[str, Any] = Field(
        default_factory=dict, description="정량 방법 선택 및 데이터 분석 파이프라인"
    )
    ptm_analysis: dict[str, Any] = Field(
        default_factory=dict, description="번역 후 변형(PTM) 분석 전략"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "프로테옴 커버리지는 시료 전처리, 장비 성능, 분획 수에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 예비 실행으로 확인해야 합니다.",
            "Proteome coverage depends on sample preparation, instrument performance and fractionation depth. This analysis does not estimate it; confirm with a pilot run."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

PROTEOMICS_STRATEGY_PROMPT = """당신은 질량분석 기반 프로테오믹스 전문가입니다.
단백질 정량, 시료 준비, MS 획득 방법, PTM 분석에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 프로테오믹스 방법 레퍼런스 데이터를 참고하여
최적의 프로테오믹스 실험 전략을 설계하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 프로테오믹스 방법 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 목표에 가장 적합한 프로테오믹스 전략을 수립하세요
2. 시료 유형과 양에 맞는 준비 방법을 구체적으로 제안하세요
3. MS 획득 모드(DDA/DIA/SRM 등)와 장비 설정을 명시하세요
4. 정량 방법(LFQ/TMT/SILAC 등)의 선택 근거를 설명하세요
5. 관련 PTM 분석이 필요한 경우 농축 및 분석 전략을 포함하세요

## 중요
- 실제 실험 수행이 가능한 수준의 구체적인 프로토콜을 제공하세요
- 장비 요구사항, 시약, 예상 소요 시간을 포함하세요
- 데이터 분석 소프트웨어와 파이프라인을 명시하세요
- 대안 방법과 비교하여 선택 이유를 논리적으로 설명하세요

JSON 형식으로 응답하세요:
{{
    "experimental_strategy": {{
        "study_objective": "연구 목표 (1-2문장)",
        "recommended_approach": "추천 접근법 이름",
        "rationale": "추천 이유 (3문장 이상)",
        "timeline": "예상 실험 기간",
        "estimated_cost": "예상 비용 수준 (low/medium/high)"
    }},
    "sample_preparation": {{
        "lysis_method": "세포/조직 용해 방법",
        "protein_extraction": "단백질 추출 버퍼 및 조건",
        "protein_quantification": "단백질 정량 방법 (BCA/Bradford 등)",
        "digestion_protocol": "효소 분해 조건 (trypsin/LysC 등)",
        "cleanup_method": "정제 방법 (C18/SP3/FASP 등)",
        "fractionation": "분획화 방법 (필요 시)",
        "sample_amount": "필요 시료량",
        "quality_checks": ["시료 품질 관리 항목"]
    }},
    "ms_acquisition": {{
        "acquisition_mode": "DDA/DIA/SRM/PRM",
        "instrument": "권장 질량분석기",
        "lc_setup": "LC 설정 (컬럼, 유속, 기울기)",
        "ms_parameters": {{
            "resolution": "분해능 설정",
            "scan_range": "스캔 범위 (m/z)",
            "fragmentation": "단편화 방법 (HCD/ETD/EThcD)",
            "cycle_time": "사이클 시간",
            "isolation_window": "격리 윈도우"
        }},
        "run_time": "분석 시간 (분/시료)",
        "replicates": "기술/생물학적 반복 수"
    }},
    "quantification_method": {{
        "method_name": "정량 방법",
        "labeling_strategy": "표지 전략 (label-free/TMT/SILAC/none)",
        "normalization": "정규화 방법",
        "missing_value_handling": "결측치 처리",
        "statistical_analysis": "통계 분석 방법",
        "software_pipeline": ["사용 소프트웨어 목록"],
        "fdr_threshold": "FDR 기준",
        "fold_change_cutoff": "Fold change 기준"
    }},
    "ptm_analysis": {{
        "target_ptms": ["분석 대상 PTM 유형"],
        "enrichment_method": "농축 방법 (필요 시)",
        "analysis_workflow": "PTM 분석 워크플로우",
        "site_localization": "사이트 국소화 방법",
        "functional_annotation": "기능 주석 DB (PhosphoSitePlus 등)",
        "validation_strategy": "검증 전략"
    }}
}}
"""


@ToolRegistry.register
class ProteomicsAgent(BaseAgent):
    """
    질량분석 기반 프로테오믹스 전략 설계, 단백질 정량 방법 추천, PTM 분석 가이드를 수행하는 에이전트

    - 프로테오믹스 실험 전략 수립 (DDA/DIA/SRM 등)
    - 시료 준비 및 단백질 추출 프로토콜
    - 정량 방법 선택 (TMT/LFQ/SILAC 등)
    - 번역 후 변형(PTM) 분석 전략
    - 데이터 분석 파이프라인 설계
    """

    agent_name: ClassVar[str] = "Proteomics_Agent"
    description: ClassVar[str] = "질량분석 기반 프로테오믹스 전략 설계, 단백질 정량 방법 추천, PTM 분석 가이드를 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["proteomics", "mass_spectrometry", "quantification", "ptm_analysis"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = ProteomicsInput
    output_schema: ClassVar = ProteomicsOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """프로테오믹스 전략 설계"""
        query = input.query
        logger.info(f"Designing proteomics strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 프로테오믹스 전략 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 프로테오믹스 방법 레퍼런스 로드
            methods = _load_proteomics_methods()
            reference_text = self._format_reference_data(methods)

            prompt = PROTEOMICS_STRATEGY_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"프로테오믹스 방법 {len(methods)}종 레퍼런스 참조, LLM 기반 전략 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = ProteomicsOutput(
                experimental_strategy=result_data.get("experimental_strategy", {}),
                sample_preparation=result_data.get("sample_preparation", {}),
                ms_acquisition=result_data.get("ms_acquisition", {}),
                quantification_method=result_data.get("quantification_method", {}),
                ptm_analysis=result_data.get("ptm_analysis", {}),
            )

            approach = output_data.experimental_strategy.get("recommended_approach", "unknown")
            quant_method = output_data.quantification_method.get("method_name", "unknown")

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"프로테오믹스 전략 설계 완료: {approach}, 정량법={quant_method}",
                {"phase": "complete", "approach": approach, "quantification": quant_method},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"프로테오믹스 전략 설계 완료: {approach} "
                f"(정량법: {quant_method}, "
                f"PTM 대상: {len(output_data.ptm_analysis.get('target_ptms', []))}종)",
                    f"Proteomics strategy designed: {approach} "
                    f"(quantification: {quant_method}, "
                    f"PTM targets: {len(output_data.ptm_analysis.get('target_ptms', []))})",
                ),
                next_suggested_agents=["Integration_Agent", "Biomarker_Agent"],
                metadata={
                    "approach": approach,
                    "quantification": quant_method,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Proteomics strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"프로테오믹스 전략 설계 실패: {str(e)}",
                    f"Proteomics strategy design failed: {str(e)}",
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

    def _format_reference_data(self, methods: list[dict]) -> str:
        """프로테오믹스 방법 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(프로테오믹스 방법 레퍼런스 없음)"

        parts = []
        for m in methods:
            instruments = ", ".join(m.get("instruments", [])[:3])
            advantages = ", ".join(m.get("advantages", [])[:3])
            best_for = ", ".join(m.get("best_for", [])[:3])
            parts.append(
                f"- **{m['method_name']}** ({m['category']}): "
                f"{m.get('description', '')[:80]}... | "
                f"장비={instruments} | "
                f"장점={advantages} | "
                f"감도={m.get('sensitivity', 'N/A')} | "
                f"처리량={m.get('throughput', 'N/A')} | "
                f"적합={best_for}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for proteomics strategy response")
        return {
            "experimental_strategy": {
                "study_objective": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "recommended_approach": "",
                "rationale": "",
                "timeline": "",
                "estimated_cost": "",
            },
            "sample_preparation": {
                "lysis_method": "",
                "protein_extraction": "",
                "protein_quantification": "",
                "digestion_protocol": "",
                "cleanup_method": "",
                "fractionation": "",
                "sample_amount": "",
                "quality_checks": [],
            },
            "ms_acquisition": {
                "acquisition_mode": "",
                "instrument": "",
                "lc_setup": "",
                "ms_parameters": {},
                "run_time": "",
                "replicates": "",
            },
            "quantification_method": {
                "method_name": "",
                "labeling_strategy": "",
                "normalization": "",
                "missing_value_handling": "",
                "statistical_analysis": "",
                "software_pipeline": [],
                "fdr_threshold": "",
                "fold_change_cutoff": "",
            },
            "ptm_analysis": {
                "target_ptms": [],
                "enrichment_method": "",
                "analysis_workflow": "",
                "site_localization": "",
                "functional_annotation": "",
                "validation_strategy": "",
            },
        }


# CLI 진입점
if __name__ == "__main__":
    ProteomicsAgent.cli_main()

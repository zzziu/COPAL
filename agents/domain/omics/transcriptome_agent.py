"""Transcriptome Agent - RNA-seq 분석 파이프라인 설계, DEG 해석, 경로 분석 전략 추천"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_TRANSCRIPTOME_METHODS: list[dict] | None = None

def _load_transcriptome_methods() -> list[dict]:
    """transcriptome_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _TRANSCRIPTOME_METHODS
    if _TRANSCRIPTOME_METHODS is not None:
        return _TRANSCRIPTOME_METHODS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "omi" / "transcriptome_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _TRANSCRIPTOME_METHODS = json.load(f)
        logger.info(f"Loaded {len(_TRANSCRIPTOME_METHODS)} transcriptome methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load transcriptome methods: {e}")
        _TRANSCRIPTOME_METHODS = []
    return _TRANSCRIPTOME_METHODS


# === Input/Output Schemas ===

class TranscriptomeInput(FlexibleModel):
    """Transcriptome Agent 입력 스키마"""

    query: str = Field(..., description="RNA-seq 분석 또는 전사체 관련 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class TranscriptomeOutput(FlexibleModel):
    """Transcriptome Agent 출력 스키마"""

    pipeline_design: dict[str, Any] = Field(
        default_factory=dict, description="RNA-seq 분석 파이프라인 설계"
    )
    normalization_strategy: dict[str, Any] = Field(
        default_factory=dict, description="정규화 전략 및 방법 선택"
    )
    deg_analysis: dict[str, Any] = Field(
        default_factory=dict, description="차등 발현 유전자(DEG) 분석 전략"
    )
    pathway_analysis: dict[str, Any] = Field(
        default_factory=dict, description="경로 분석 및 기능 해석 전략"
    )
    visualization_plan: dict[str, Any] = Field(
        default_factory=dict, description="데이터 시각화 계획"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "DEG 개수는 생물학적 효과 크기, 반복 수, 임계값 설정에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 실제 데이터로 산출해야 합니다.",
            "The number of DEGs depends on biological effect size, replicate count and threshold settings. This analysis does not estimate it; derive it from the actual data."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

TRANSCRIPTOME_ANALYSIS_PROMPT = """당신은 전사체(Transcriptome) 분석 전문가입니다.
RNA-seq 데이터 분석, 차등 발현 분석(DEG), 경로 분석, 전사체 어셈블리에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 전사체 분석 방법 레퍼런스 데이터를 참고하여
RNA-seq 분석 파이프라인 설계, DEG 분석 전략, 경로 분석 및 시각화 계획을 수립하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 전사체 분석 방법 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 목적에 최적화된 RNA-seq 분석 파이프라인을 설계하세요
2. 실험 디자인에 적합한 정규화 방법을 선택하고 근거를 설명하세요
3. DEG 분석 도구를 추천하고 파라미터 설정 가이드를 제공하세요
4. GSEA, GO, KEGG 등 경로 분석 전략을 구체적으로 제시하세요
5. 결과 해석에 효과적인 시각화 방법을 제안하세요

## 중요
- 실험 디자인(리플리케이트 수, 조건, 배치 효과)을 고려하세요
- 도구 선택 시 장단점을 비교하고 근거를 명시하세요
- 재현 가능한 분석을 위한 파라미터 설정을 구체적으로 기술하세요

JSON 형식으로 응답하세요:
{{
    "pipeline_design": {{
        "overview": "분석 파이프라인 개요 (3문장 이상)",
        "experimental_design": {{
            "study_type": "실험 유형 (bulk RNA-seq, paired, time-course 등)",
            "conditions": "비교 조건",
            "replicates": "리플리케이트 수 및 권장사항",
            "batch_considerations": "배치 효과 고려사항"
        }},
        "steps": [
            {{
                "order": 1,
                "step_name": "단계명",
                "tool": "사용 도구",
                "description": "설명",
                "input": "입력 데이터",
                "output": "출력 데이터",
                "key_parameters": "주요 파라미터"
            }}
        ],
        "quality_checkpoints": ["품질 확인 포인트"]
    }},
    "normalization_strategy": {{
        "recommended_method": "추천 정규화 방법",
        "rationale": "선택 근거",
        "alternative_methods": ["대안 방법"],
        "implementation": {{
            "tool": "도구명",
            "function": "함수/명령어",
            "parameters": "파라미터 설정"
        }},
        "considerations": ["주의사항"]
    }},
    "deg_analysis": {{
        "recommended_tool": "추천 DEG 도구",
        "rationale": "선택 근거",
        "statistical_model": "통계 모델 설명",
        "parameters": {{
            "test_method": "검정 방법",
            "p_value_cutoff": "유의수준",
            "lfc_threshold": "발현 변화 임계값",
            "multiple_testing": "다중 검정 보정"
        }},
        "filtering_criteria": {{
            "pre_filtering": "사전 필터링 조건",
            "post_filtering": "사후 필터링 조건"
        }},
        "complementary_tools": ["보완 도구"]
    }},
    "pathway_analysis": {{
        "primary_method": "주요 경로 분석 방법",
        "methods": [
            {{
                "name": "방법명",
                "type": "ORA / GSEA / topology-based",
                "tool": "도구",
                "database": "DB (GO, KEGG, Reactome 등)",
                "input": "입력 (DEG list / ranked list)",
                "key_parameters": "주요 파라미터"
            }}
        ],
        "gene_set_databases": ["사용할 유전자 세트 DB"],
        "interpretation_guide": "결과 해석 가이드라인"
    }},
    "visualization_plan": {{
        "quality_plots": ["QC 시각화 (PCA, sample correlation 등)"],
        "deg_plots": ["DEG 시각화 (Volcano, MA, Heatmap 등)"],
        "pathway_plots": ["경로 시각화 (Dot plot, Network, Pathway map 등)"],
        "tools": ["시각화 도구 (ggplot2, pheatmap, EnhancedVolcano 등)"],
        "publication_tips": ["출판용 그림 제작 팁"]
    }}
}}
"""


@ToolRegistry.register
class TranscriptomeAgent(BaseAgent):
    """
    RNA-seq 분석 파이프라인 설계, DEG 해석, 경로 분석 전략을 수행하는 에이전트

    - RNA-seq 분석 파이프라인 설계 (정렬, 정량화, 정규화)
    - 차등 발현 유전자(DEG) 분석 전략 및 도구 추천
    - 경로 분석 (GSEA, GO, KEGG) 전략 수립
    - 결과 시각화 계획
    """

    agent_name: ClassVar[str] = "Transcriptome_Agent"
    description: ClassVar[str] = "RNA-seq 분석 파이프라인 설계, DEG 해석, 경로 분석 전략을 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["transcriptomics", "rna-seq", "deg", "pathway", "gene_expression"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = TranscriptomeInput
    output_schema: ClassVar = TranscriptomeOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """전사체 분석 파이프라인 설계"""
        query = input.query
        logger.info(f"Designing transcriptome analysis for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 전사체 분석 파이프라인 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 전사체 분석 방법 레퍼런스 로드
            methods = _load_transcriptome_methods()
            reference_text = self._format_reference_data(methods)

            prompt = TRANSCRIPTOME_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"전사체 분석 방법 {len(methods)}종 레퍼런스 참조, LLM 기반 파이프라인 설계 중...",
                {"phase": "llm_generate", "methods_count": len(methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = TranscriptomeOutput(
                pipeline_design=result_data.get("pipeline_design", {}),
                normalization_strategy=result_data.get("normalization_strategy", {}),
                deg_analysis=result_data.get("deg_analysis", {}),
                pathway_analysis=result_data.get("pathway_analysis", {}),
                visualization_plan=result_data.get("visualization_plan", {}),
            )

            deg_tool = output_data.deg_analysis.get("recommended_tool", "unknown")
            norm_method = output_data.normalization_strategy.get("recommended_method", "unknown")
            step_count = len(output_data.pipeline_design.get("steps", []))

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"전사체 분석 파이프라인 설계 완료: {deg_tool} + {norm_method} ({step_count}단계)",
                {"phase": "complete", "deg_tool": deg_tool, "steps": step_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"전사체 분석 파이프라인 설계 완료: DEG={deg_tool}, "
                f"정규화={norm_method}, "
                f"파이프라인 {step_count}단계, "
                f"경로 분석 {len(output_data.pathway_analysis.get('methods', []))}종",
                    f"Transcriptome analysis pipeline designed: DEG={deg_tool}, "
                    f"normalization={norm_method}, "
                    f"{step_count}-step pipeline, "
                    f"{len(output_data.pathway_analysis.get('methods', []))} pathway analysis methods",
                ),
                next_suggested_agents=["Inference_Agent", "Biomarker_Agent"],
                metadata={
                    "deg_tool": deg_tool,
                    "normalization": norm_method,
                    "pipeline_steps": step_count,
                    "methods_referenced": len(methods),
                },
            )

        except Exception as e:
            logger.error(f"Transcriptome analysis design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"전사체 분석 파이프라인 설계 실패: {str(e)}",
                    f"Transcriptome analysis pipeline design failed: {str(e)}",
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
        """전사체 분석 방법 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(전사체 분석 방법 레퍼런스 없음)"

        parts = []
        for m in methods:
            tools = ", ".join(m.get("tools", [])[:3])
            advantages = ", ".join(m.get("advantages", [])[:2])
            best = ", ".join(m.get("best_for", [])[:2])
            parts.append(
                f"- **{m['method_name']}** ({m['category']}): "
                f"{m.get('description', '')[:100]} | "
                f"도구={tools} | "
                f"입력={m.get('input_data', 'N/A')[:60]} | "
                f"장점={advantages} | "
                f"최적={best}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for transcriptome analysis response")
        return {
            "pipeline_design": {
                "overview": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "experimental_design": {
                    "study_type": "",
                    "conditions": "",
                    "replicates": "",
                    "batch_considerations": "",
                },
                "steps": [],
                "quality_checkpoints": [],
            },
            "normalization_strategy": {
                "recommended_method": "",
                "rationale": "",
                "alternative_methods": [],
                "implementation": {
                    "tool": "",
                    "function": "",
                    "parameters": "",
                },
                "considerations": [],
            },
            "deg_analysis": {
                "recommended_tool": "",
                "rationale": "",
                "statistical_model": "",
                "parameters": {
                    "test_method": "",
                    "p_value_cutoff": "",
                    "lfc_threshold": "",
                    "multiple_testing": "",
                },
                "filtering_criteria": {
                    "pre_filtering": "",
                    "post_filtering": "",
                },
                "complementary_tools": [],
            },
            "pathway_analysis": {
                "primary_method": "",
                "methods": [],
                "gene_set_databases": [],
                "interpretation_guide": "",
            },
            "visualization_plan": {
                "quality_plots": [],
                "deg_plots": [],
                "pathway_plots": [],
                "tools": [],
                "publication_tips": [],
            },
        }


# CLI 진입점
if __name__ == "__main__":
    TranscriptomeAgent.cli_main()

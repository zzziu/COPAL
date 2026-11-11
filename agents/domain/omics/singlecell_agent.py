"""SingleCell Agent - scRNA-seq 분석 전략 설계, 클러스터링 가이드, 세포 타입 어노테이션 전략"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_SINGLECELL_TOOLS: list[dict] | None = None

def _load_singlecell_tools() -> list[dict]:
    """singlecell_tools.json 로드 (한 번만 읽고 캐싱)"""
    global _SINGLECELL_TOOLS
    if _SINGLECELL_TOOLS is not None:
        return _SINGLECELL_TOOLS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "omi" / "singlecell_tools.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _SINGLECELL_TOOLS = json.load(f)
        logger.info(f"Loaded {len(_SINGLECELL_TOOLS)} single-cell tools from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load single-cell tools: {e}")
        _SINGLECELL_TOOLS = []
    return _SINGLECELL_TOOLS


# === Input/Output Schemas ===

class SingleCellInput(FlexibleModel):
    """SingleCell Agent 입력 스키마"""

    query: str = Field(..., description="단일세포 분석 또는 scRNA-seq 관련 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class SingleCellOutput(FlexibleModel):
    """SingleCell Agent 출력 스키마"""

    platform_recommendation: dict[str, Any] = Field(
        default_factory=dict, description="추천 단일세포 플랫폼 및 프로토콜"
    )
    preprocessing_pipeline: dict[str, Any] = Field(
        default_factory=dict, description="전처리 파이프라인 (QC, 필터링, 정규화)"
    )
    clustering_strategy: dict[str, Any] = Field(
        default_factory=dict, description="클러스터링 전략 및 차원 축소"
    )
    cell_annotation: dict[str, Any] = Field(
        default_factory=dict, description="세포 타입 어노테이션 전략"
    )
    trajectory_analysis: dict[str, Any] = Field(
        default_factory=dict, description="궤적 분석 및 RNA velocity"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "더블릿 비율은 로딩 세포 수와 기기 구성에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 장비 제조사의 로딩 표를 따라야 합니다.",
            "Doublet rate depends on the number of cells loaded and the instrument configuration. This analysis does not estimate it; follow the manufacturer's loading table."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

SINGLECELL_ANALYSIS_PROMPT = """당신은 단일세포 전사체(scRNA-seq) 분석 전문가입니다.
다양한 단일세포 플랫폼(10x Chromium, Drop-seq, Smart-seq2)과 분석 도구(Seurat, Scanpy)에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 단일세포 분석 도구 레퍼런스 데이터를 참고하여
단일세포 분석 전략, 클러스터링 가이드, 세포 타입 어노테이션 전략을 수립하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 단일세포 분석 도구 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 목적에 최적화된 단일세포 플랫폼과 프로토콜을 추천하세요
2. QC 기준, 필터링, 정규화를 포함한 전처리 파이프라인을 설계하세요
3. 차원 축소, 클러스터링 알고리즘, 해상도 선택 가이드를 제공하세요
4. 자동화 및 수동 세포 타입 어노테이션 전략을 제시하세요
5. 궤적 분석, RNA velocity 등 고급 분석 가능성을 평가하세요

## 중요
- 예상 세포 수와 세포 다양성에 맞는 플랫폼을 선택하세요
- 배치 효과 보정과 데이터 통합 전략을 고려하세요
- 재현 가능한 분석을 위한 파라미터 설정을 구체적으로 기술하세요

JSON 형식으로 응답하세요:
{{
    "platform_recommendation": {{
        "recommended_platform": "추천 플랫폼 (10x Chromium, Drop-seq, Smart-seq2 등)",
        "rationale": "추천 근거 (3문장 이상)",
        "chemistry": "추천 chemistry/kit",
        "target_cells": "목표 세포 수",
        "sequencing_depth": "세포당 추천 시퀀싱 깊이",
        "sample_preparation": {{
            "input_requirement": "세포 현탁액 요구사항",
            "viability_threshold": "생존율 기준",
            "dissociation_protocol": "조직 해리 프로토콜",
            "dead_cell_removal": "사세포 제거 방법"
        }},
        "alternatives": [
            {{
                "platform": "대안 플랫폼",
                "use_case": "적합한 사용 사례",
                "trade_off": "트레이드오프"
            }}
        ]
    }},
    "preprocessing_pipeline": {{
        "raw_data_processing": {{
            "tool": "CellRanger / STARsolo 등",
            "reference_genome": "레퍼런스 게놈",
            "parameters": "주요 파라미터"
        }},
        "quality_control": {{
            "metrics": [
                {{
                    "metric": "QC 지표명",
                    "threshold": "기준값",
                    "rationale": "근거"
                }}
            ],
            "doublet_detection": {{
                "tool": "도구 (DoubletFinder, Scrublet 등)"
            }},
            "ambient_rna": "Ambient RNA 보정 (SoupX, CellBender 등)"
        }},
        "normalization": {{
            "method": "정규화 방법 (SCTransform, scran, log-normalize)",
            "rationale": "선택 근거",
            "parameters": "파라미터"
        }},
        "feature_selection": {{
            "method": "고변이 유전자 선택 방법",
            "n_features": "선택할 유전자 수",
            "considerations": "주의사항"
        }},
        "batch_correction": {{
            "method": "배치 보정 방법 (Harmony, scVI, CCA 등)",
            "when_to_apply": "적용 조건",
            "validation": "보정 검증 방법"
        }}
    }},
    "clustering_strategy": {{
        "dimensionality_reduction": {{
            "pca": {{
                "n_components": "PCA 차원 수",
                "selection_method": "차원 수 결정 방법 (Elbow plot, JackStraw)"
            }},
            "visualization": {{
                "method": "UMAP / t-SNE",
                "parameters": "주요 파라미터 (n_neighbors, min_dist 등)",
                "rationale": "선택 근거"
            }}
        }},
        "clustering_algorithm": {{
            "method": "Leiden / Louvain",
            "resolution_range": "해상도 범위",
            "resolution_selection": "최적 해상도 선택 가이드",
            "n_neighbors": "KNN 이웃 수"
        }},
        "cluster_validation": {{
            "methods": ["검증 방법 목록"],
            "marker_gene_analysis": "마커 유전자 분석 방법",
            "subclustering": "서브클러스터링 가이드"
        }},
        "expected_populations": ["예상 세포 집단"]
    }},
    "cell_annotation": {{
        "automated_methods": [
            {{
                "tool": "도구명 (SingleR, CellTypist, Azimuth 등)",
                "reference": "참조 데이터셋",
                "strengths": "장점",
                "limitations": "한계"
            }}
        ],
        "manual_annotation": {{
            "marker_genes": "마커 유전자 기반 어노테이션 가이드",
            "key_markers_per_type": [
                {{
                    "cell_type": "세포 유형",
                    "positive_markers": ["양성 마커"],
                    "negative_markers": ["음성 마커"]
                }}
            ]
        }},
        "validation_strategy": "어노테이션 검증 전략",
        "confidence_assessment": "신뢰도 평가 방법"
    }},
    "trajectory_analysis": {{
        "applicability": "궤적 분석 적합성 평가",
        "recommended_method": "추천 방법 (Monocle3, scVelo 등)",
        "rna_velocity": {{
            "tool": "RNA velocity 도구",
            "mode": "stochastic / dynamical",
            "requirements": "요구사항",
            "interpretation": "결과 해석 가이드"
        }},
        "pseudotime": {{
            "method": "Pseudotime 추정 방법",
            "root_selection": "시작점 선택 가이드",
            "branch_analysis": "분기 분석 방법"
        }},
        "cell_communication": {{
            "tool": "CellChat / CellPhoneDB 등",
            "analysis_type": "리간드-수용체 상호작용 분석"
        }}
    }}
}}
"""


@ToolRegistry.register
class SingleCellAgent(BaseAgent):
    """
    scRNA-seq 분석 전략 설계, 클러스터링 가이드, 세포 타입 어노테이션 전략을 수행하는 에이전트

    - 단일세포 플랫폼 추천 및 프로토콜 설계
    - QC, 필터링, 정규화 전처리 파이프라인
    - 차원 축소, 클러스터링, 해상도 최적화
    - 자동/수동 세포 타입 어노테이션
    - 궤적 분석, RNA velocity, 세포간 통신 분석
    """

    agent_name: ClassVar[str] = "SingleCell_Agent"
    description: ClassVar[str] = "scRNA-seq 분석 전략 설계, 클러스터링 가이드, 세포 타입 어노테이션 전략을 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["single-cell", "scRNA-seq", "clustering", "cell_annotation", "trajectory"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = SingleCellInput
    output_schema: ClassVar = SingleCellOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """단일세포 분석 전략 설계"""
        query = input.query
        logger.info(f"Designing single-cell analysis for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 단일세포 분석 전략 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 단일세포 도구 레퍼런스 로드
            tools = _load_singlecell_tools()
            reference_text = self._format_reference_data(tools)

            prompt = SINGLECELL_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"단일세포 분석 도구 {len(tools)}종 레퍼런스 참조, LLM 기반 분석 전략 설계 중...",
                {"phase": "llm_generate", "tools_count": len(tools)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = SingleCellOutput(
                platform_recommendation=result_data.get("platform_recommendation", {}),
                preprocessing_pipeline=result_data.get("preprocessing_pipeline", {}),
                clustering_strategy=result_data.get("clustering_strategy", {}),
                cell_annotation=result_data.get("cell_annotation", {}),
                trajectory_analysis=result_data.get("trajectory_analysis", {}),
            )

            platform = output_data.platform_recommendation.get("recommended_platform", "unknown")
            clustering = output_data.clustering_strategy.get("clustering_algorithm", {}).get("method", "unknown")
            annotation_count = len(output_data.cell_annotation.get("automated_methods", []))

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"단일세포 분석 전략 설계 완료: {platform}, {clustering} 클러스터링, 어노테이션 {annotation_count}종",
                {"phase": "complete", "platform": platform, "clustering": clustering},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"단일세포 분석 전략 설계 완료: 플랫폼={platform}, "
                f"클러스터링={clustering}, "
                f"어노테이션 도구 {annotation_count}종 추천, "
                f"궤적 분석 {output_data.trajectory_analysis.get('recommended_method', 'N/A')} 포함",
                    f"Single-cell analysis strategy designed: platform={platform}, "
                    f"clustering={clustering}, "
                    f"{annotation_count} annotation tools recommended, "
                    f"including trajectory analysis {output_data.trajectory_analysis.get('recommended_method', 'N/A')}",
                ),
                next_suggested_agents=["Transcriptome_Agent", "Integration_Agent"],
                metadata={
                    "platform": platform,
                    "clustering_method": clustering,
                    "annotation_tools": annotation_count,
                    "tools_referenced": len(tools),
                },
            )

        except Exception as e:
            logger.error(f"Single-cell analysis design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"단일세포 분석 전략 설계 실패: {str(e)}",
                    f"Single-cell analysis strategy design failed: {str(e)}",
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

    def _format_reference_data(self, tools: list[dict]) -> str:
        """단일세포 도구 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not tools:
            return "(단일세포 분석 도구 레퍼런스 없음)"

        parts = []
        for t in tools:
            features = ", ".join(t.get("key_features", [])[:3])
            best = ", ".join(t.get("best_for", [])[:2])
            lang = t.get("language", "N/A")
            parts.append(
                f"- **{t['tool_name']}** ({t['category']}, {lang}): "
                f"{t.get('description', '')[:100]} | "
                f"주요기능={features} | "
                f"최적={best}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for single-cell analysis response")
        return {
            "platform_recommendation": {
                "recommended_platform": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "rationale": "",
                "chemistry": "",
                "target_cells": "",
                "sequencing_depth": "",
                "sample_preparation": {
                    "input_requirement": "",
                    "viability_threshold": "",
                    "dissociation_protocol": "",
                    "dead_cell_removal": "",
                },
                "alternatives": [],
            },
            "preprocessing_pipeline": {
                "raw_data_processing": {
                    "tool": "",
                    "reference_genome": "",
                    "parameters": "",
                },
                "quality_control": {
                    "metrics": [],
                    "doublet_detection": {
                        "tool": "",
                    },
                    "ambient_rna": "",
                },
                "normalization": {
                    "method": "",
                    "rationale": "",
                    "parameters": "",
                },
                "feature_selection": {
                    "method": "",
                    "n_features": "",
                    "considerations": "",
                },
                "batch_correction": {
                    "method": "",
                    "when_to_apply": "",
                    "validation": "",
                },
            },
            "clustering_strategy": {
                "dimensionality_reduction": {
                    "pca": {
                        "n_components": "",
                        "selection_method": "",
                    },
                    "visualization": {
                        "method": "",
                        "parameters": "",
                        "rationale": "",
                    },
                },
                "clustering_algorithm": {
                    "method": "",
                    "resolution_range": "",
                    "resolution_selection": "",
                    "n_neighbors": "",
                },
                "cluster_validation": {
                    "methods": [],
                    "marker_gene_analysis": "",
                    "subclustering": "",
                },
                "expected_populations": [],
            },
            "cell_annotation": {
                "automated_methods": [],
                "manual_annotation": {
                    "marker_genes": "",
                    "key_markers_per_type": [],
                },
                "validation_strategy": "",
                "confidence_assessment": "",
            },
            "trajectory_analysis": {
                "applicability": "",
                "recommended_method": "",
                "rna_velocity": {
                    "tool": "",
                    "mode": "",
                    "requirements": "",
                    "interpretation": "",
                },
                "pseudotime": {
                    "method": "",
                    "root_selection": "",
                    "branch_analysis": "",
                },
                "cell_communication": {
                    "tool": "",
                    "analysis_type": "",
                },
            },
        }


# CLI 진입점
if __name__ == "__main__":
    SingleCellAgent.cli_main()

"""NGS Agent - NGS 데이터 품질관리, 시퀀싱 전략 설계, 플랫폼 비교 추천"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_NGS_PLATFORMS: list[dict] | None = None

def _load_ngs_platforms() -> list[dict]:
    """ngs_platforms.json 로드 (한 번만 읽고 캐싱)"""
    global _NGS_PLATFORMS
    if _NGS_PLATFORMS is not None:
        return _NGS_PLATFORMS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "omi" / "ngs_platforms.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _NGS_PLATFORMS = json.load(f)
        logger.info(f"Loaded {len(_NGS_PLATFORMS)} NGS platforms from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load NGS platforms: {e}")
        _NGS_PLATFORMS = []
    return _NGS_PLATFORMS


# === Input/Output Schemas ===

class NGSInput(FlexibleModel):
    """NGS Agent 입력 스키마"""

    query: str = Field(..., description="NGS 시퀀싱 전략 또는 QC 관련 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class NGSOutput(FlexibleModel):
    """NGS Agent 출력 스키마"""

    platform_recommendation: dict[str, Any] = Field(
        default_factory=dict, description="추천 시퀀싱 플랫폼 및 근거"
    )
    sequencing_strategy: dict[str, Any] = Field(
        default_factory=dict, description="시퀀싱 전략 (read length, depth, library prep)"
    )
    qc_pipeline: dict[str, Any] = Field(
        default_factory=dict, description="데이터 품질관리 파이프라인"
    )
    data_analysis_plan: dict[str, Any] = Field(
        default_factory=dict, description="데이터 분석 전략 및 파이프라인"
    )
    cost_estimation: dict[str, Any] = Field(
        default_factory=dict, description="비용에 영향을 주는 선택과 효율화 방안 (금액 없음)"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "데이터 생산량과 비용은 장비 세대, 플로우셀 구성, 기관 단가 계약에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 시퀀싱 센터에 견적을 요청해야 합니다. 표에 나오는 플랫폼 사양은 참조 데이터에 등록된 값입니다.",
            "Output volume and cost depend on instrument generation, flow-cell configuration and institutional pricing. This analysis does not estimate them; request a quote from the sequencing facility. Platform specifications shown in tables come from the reference dataset."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

NGS_STRATEGY_PROMPT = """당신은 차세대 시퀀싱(NGS) 전문가입니다.
다양한 시퀀싱 플랫폼(Illumina, PacBio, ONT, MGI, Element 등)의 특성과 응용에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 NGS 플랫폼 레퍼런스 데이터를 참고하여
최적의 시퀀싱 플랫폼 추천, QC 파이프라인 설계, 분석 전략을 제안하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## NGS 플랫폼 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 목적에 가장 적합한 시퀀싱 플랫폼을 1순위/대안으로 추천하세요
2. 추천 근거를 read length, throughput, error rate, Gb당 상대 단가 측면에서 설명하세요
   (단가는 위 참조 데이터 기준. 총 견적 금액은 쓰지 마세요)
3. 라이브러리 준비 프로토콜과 시퀀싱 파라미터를 구체적으로 명시하세요
4. 데이터 QC 파이프라인을 단계별로 설계하세요
5. 비용에 영향을 주는 선택(플랫폼·리드 길이·멀티플렉싱)을 설명하되 금액은 쓰지 마세요

## 중요
- 연구 목적(WGS, WES, RNA-seq, metagenomics 등)에 맞는 플랫폼을 선택하세요
- Short-read와 Long-read의 상보적 활용을 고려하세요
- 실현 가능한 예산과 시간 제약을 반영하세요

JSON 형식으로 응답하세요:
{{
    "platform_recommendation": {{
        "primary_platform": "1순위 추천 플랫폼",
        "alternative_platform": "대안 플랫폼",
        "rationale": "추천 근거 (3문장 이상)",
        "technology_type": "short-read / long-read / hybrid",
        "read_configuration": "읽기 구성 (예: PE150, HiFi 15kb)",
        "comparison_table": [
            {{
                "platform": "플랫폼명",
                "pros": "장점",
                "cons": "단점",
                "suitability": "적합도 (high/medium/low)"
            }}
        ]
    }},
    "sequencing_strategy": {{
        "application": "시퀀싱 응용 분야 (WGS/WES/RNA-seq 등)",
        "library_prep": {{
            "protocol": "라이브러리 프로토콜명",
            "input_amount": "투입 DNA/RNA 양",
            "fragmentation": "단편화 방법",
            "size_selection": "크기 선별 범위"
        }},
        "sequencing_parameters": {{
            "read_length": "읽기 길이",
            "paired_end": true,
            "target_depth": "목표 시퀀싱 깊이",
            "number_of_samples": "샘플 수",
            "multiplexing": "다중화 전략"
        }},
        "considerations": ["주의사항 목록"]
    }},
    "qc_pipeline": {{
        "pre_sequencing_qc": ["시퀀싱 전 QC 단계"],
        "raw_data_qc": {{
            "tools": ["FastQC", "MultiQC 등"],
            "metrics": ["평가 지표"],
            "pass_criteria": "통과 기준"
        }},
        "alignment_qc": {{
            "aligner": "정렬 도구",
            "metrics": ["정렬 품질 지표"],
            "duplicate_handling": "중복 처리 방법"
        }},
        "post_alignment_qc": ["정렬 후 QC 단계"],
        "contamination_check": "오염 확인 방법"
    }},
    "data_analysis_plan": {{
        "pipeline_overview": "분석 파이프라인 개요",
        "steps": [
            {{
                "step": "분석 단계명",
                "tool": "사용 도구",
                "description": "설명",
                "parameters": "주요 파라미터"
            }}
        ],
        "variant_calling": "변이 검출 전략 (해당 시)",
        "downstream_analysis": ["후속 분석 방향"]
    }},
    "cost_estimation": {{
        "optimization_tips": ["비용 최적화 방안"]
    }}
}}
"""


@ToolRegistry.register
class NGSAgent(BaseAgent):
    """
    NGS 데이터 품질관리, 시퀀싱 전략 설계, 플랫폼 비교 추천을 수행하는 에이전트

    - 연구 목적에 최적화된 시퀀싱 플랫폼 추천
    - 라이브러리 준비 프로토콜 및 시퀀싱 파라미터 설계
    - 데이터 품질관리(QC) 파이프라인 구성
    - 분석 전략 및 비용 영향 요인
    """

    agent_name: ClassVar[str] = "NGS_Agent"
    description: ClassVar[str] = "NGS 데이터 품질관리, 시퀀싱 전략 설계, 플랫폼 비교 추천을 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["ngs", "sequencing", "genomics", "qc"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = NGSInput
    output_schema: ClassVar = NGSOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """NGS 시퀀싱 전략 설계 및 플랫폼 추천"""
        query = input.query
        logger.info(f"Designing NGS strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, NGS 전략 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # NGS 플랫폼 레퍼런스 로드
            platforms = _load_ngs_platforms()
            reference_text = self._format_reference_data(platforms)

            prompt = NGS_STRATEGY_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"NGS 플랫폼 {len(platforms)}종 레퍼런스 참조, LLM 기반 시퀀싱 전략 설계 중...",
                {"phase": "llm_generate", "platforms_count": len(platforms)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = NGSOutput(
                platform_recommendation=result_data.get("platform_recommendation", {}),
                sequencing_strategy=result_data.get("sequencing_strategy", {}),
                qc_pipeline=result_data.get("qc_pipeline", {}),
                data_analysis_plan=result_data.get("data_analysis_plan", {}),
                cost_estimation=result_data.get("cost_estimation", {}),
            )

            primary = output_data.platform_recommendation.get("primary_platform", "unknown")
            app = output_data.sequencing_strategy.get("application", "unknown")

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"NGS 전략 설계 완료: {primary} ({app})",
                {"phase": "complete", "platform": primary, "application": app},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"NGS 전략 설계 완료: {primary} 추천 "
                f"(응용: {app}, "
                f"QC 파이프라인 {len(output_data.qc_pipeline.get('pre_sequencing_qc', []))}단계 포함)",
                    f"NGS strategy designed: recommended {primary} "
                    f"(application: {app}, "
                    f"including {len(output_data.qc_pipeline.get('pre_sequencing_qc', []))}-step QC pipeline)",
                ),
                next_suggested_agents=["Transcriptome_Agent", "SingleCell_Agent"],
                metadata={
                    "primary_platform": primary,
                    "application": app,
                    "platforms_referenced": len(platforms),
                },
            )

        except Exception as e:
            logger.error(f"NGS strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"NGS 전략 설계 실패: {str(e)}",
                    f"NGS strategy design failed: {str(e)}",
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

    def _format_reference_data(self, platforms: list[dict]) -> str:
        """NGS 플랫폼 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not platforms:
            return "(NGS 플랫폼 레퍼런스 없음)"

        parts = []
        for p in platforms:
            apps = ", ".join(p.get("applications", [])[:4])
            advantages = ", ".join(p.get("advantages", [])[:3])
            best = ", ".join(p.get("best_for", [])[:2])
            parts.append(
                f"- **{p['platform_name']}** ({p['vendor']}, {p['technology']}): "
                f"읽기={p.get('read_length', 'N/A')} | "
                f"처리량={p.get('throughput', 'N/A')} | "
                f"에러율={p.get('error_rate', 'N/A')} | "
                f"비용=${p.get('cost_per_gb', 'N/A')}/Gb | "
                f"응용={apps} | "
                f"장점={advantages} | "
                f"최적={best}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for NGS strategy response")
        return {
            "platform_recommendation": {
                "primary_platform": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "alternative_platform": "",
                "rationale": "",
                "technology_type": "",
                "read_configuration": "",
                "comparison_table": [],
            },
            "sequencing_strategy": {
                "application": "",
                "library_prep": {
                    "protocol": "",
                    "input_amount": "",
                    "fragmentation": "",
                    "size_selection": "",
                },
                "sequencing_parameters": {
                    "read_length": "",
                    "paired_end": True,
                    "target_depth": "",
                    "number_of_samples": "",
                    "multiplexing": "",
                },
                "considerations": [],
            },
            "qc_pipeline": {
                "pre_sequencing_qc": [],
                "raw_data_qc": {
                    "tools": [],
                    "metrics": [],
                    "pass_criteria": "",
                },
                "alignment_qc": {
                    "aligner": "",
                    "metrics": [],
                    "duplicate_handling": "",
                },
                "post_alignment_qc": [],
                "contamination_check": "",
            },
            "data_analysis_plan": {
                "pipeline_overview": "",
                "steps": [],
                "variant_calling": "",
                "downstream_analysis": [],
            },
            "cost_estimation": {
                "optimization_tips": [],
            },
        }


# CLI 진입점
if __name__ == "__main__":
    NGSAgent.cli_main()

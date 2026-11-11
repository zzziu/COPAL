"""Cytokine Agent - 사이토카인 프로파일링, JAK-STAT 시그널링 경로 분석, 면역 반응 모델링"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_CYTOKINE_PROFILES: list[dict] | None = None

def _load_cytokine_profiles() -> list[dict]:
    """cytokine_profiles.json 로드 (한 번만 읽고 캐싱)"""
    global _CYTOKINE_PROFILES
    if _CYTOKINE_PROFILES is not None:
        return _CYTOKINE_PROFILES

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "imm" / "cytokine_profiles.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _CYTOKINE_PROFILES = json.load(f)
        logger.info(f"Loaded {len(_CYTOKINE_PROFILES)} cytokine profiles from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load cytokine profiles: {e}")
        _CYTOKINE_PROFILES = []
    return _CYTOKINE_PROFILES


# === Input/Output Schemas ===

class CytokineInput(FlexibleModel):
    """Cytokine Agent 입력 스키마"""

    query: str = Field(..., description="사이토카인 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class CytokineOutput(FlexibleModel):
    """Cytokine Agent 출력 스키마"""

    cytokine_profile: list[dict[str, Any]] = Field(
        default_factory=list, description="관련 사이토카인 목록 및 역할"
    )
    signaling_pathways: list[dict[str, Any]] = Field(
        default_factory=list, description="JAK-STAT 경로, 수용체, 하위 신호"
    )
    immune_response_model: dict[str, Any] = Field(
        default_factory=dict, description="Th1/Th2/Th17/Treg 밸런스 모델"
    )
    therapeutic_implications: dict[str, Any] = Field(
        default_factory=dict, description="사이토카인 치료, 억제제, CRS 위험 평가"
    )


# === Prompts ===

CYTOKINE_ANALYSIS_PROMPT = """당신은 사이토카인 시그널링과 면역 반응 모델링에 정통한 면역학 전문가입니다.

연구 질문, 이전 분석 결과, 그리고 사이토카인 프로파일 레퍼런스를 참고하여
사이토카인 프로파일링, 시그널링 경로 분석, 면역 반응 모델링을 수행하세요.

## 연구 질문 / 분석 대상
{query}

## 이전 분석 결과
{previous_results}

## 사이토카인 프로파일 레퍼런스
{reference_data}

## 분석 가이드라인
1. 연구 질문에 관련된 핵심 사이토카인을 식별하고 각각의 역할을 기술하세요
2. JAK-STAT 시그널링 경로를 중심으로 수용체-키나제-전사인자 축을 분석하세요
3. Th1/Th2/Th17/Treg 밸런스 관점에서 면역 반응 모델을 구축하세요
4. 사이토카인 기반 치료 전략, 억제제, CRS 위험도를 평가하세요

## 중요: 과학적 근거에 기반한 정확한 분석을 수행하세요
- 사이토카인-수용체-시그널링 경로의 연결을 명확히 기술하세요
- 사이토카인 네트워크의 상호작용(시너지/길항)을 포함하세요
- 임상적 함의와 CAR-T/면역치료 관련성을 평가하세요

JSON 형식으로 응답하세요:
{{
    "cytokine_profile": [
        {{
            "name": "사이토카인 이름 (예: IL-6)",
            "category": "카테고리 (예: pro-inflammatory)",
            "role_in_context": "이 연구 맥락에서의 구체적 역할 (2문장 이상)",
            "source_cells": ["분비 세포 목록"],
            "target_cells": ["표적 세포 목록"],
            "key_effects": ["주요 생물학적 효과 목록"],
            "clinical_significance": "임상적 의의 (1문장)"
        }}
    ],
    "signaling_pathways": [
        {{
            "pathway_name": "경로 이름 (예: IL-6/JAK1/STAT3)",
            "cytokine_trigger": "시작 사이토카인",
            "receptor_complex": "수용체 복합체",
            "jak_kinases": ["관여하는 JAK 키나제"],
            "stat_factors": ["활성화되는 STAT 전사인자"],
            "downstream_targets": ["하위 표적 유전자/경로"],
            "cross_talk": "다른 경로와의 상호작용",
            "therapeutic_targets": ["치료 표적 분자"]
        }}
    ],
    "immune_response_model": {{
        "th1_axis": {{
            "key_cytokines": ["Th1 축 사이토카인"],
            "transcription_factor": "T-bet",
            "effector_functions": ["세포성 면역 기능"],
            "relevance": "연구 맥락에서의 관련성"
        }},
        "th2_axis": {{
            "key_cytokines": ["Th2 축 사이토카인"],
            "transcription_factor": "GATA3",
            "effector_functions": ["체액성 면역 기능"],
            "relevance": "연구 맥락에서의 관련성"
        }},
        "th17_axis": {{
            "key_cytokines": ["Th17 축 사이토카인"],
            "transcription_factor": "ROR\u03b3t",
            "effector_functions": ["점막 방어 기능"],
            "relevance": "연구 맥락에서의 관련성"
        }},
        "treg_axis": {{
            "key_cytokines": ["Treg 축 사이토카인"],
            "transcription_factor": "Foxp3",
            "effector_functions": ["면역 억제 기능"],
            "relevance": "연구 맥락에서의 관련성"
        }},
        "overall_balance": "전체 면역 밸런스 평가 및 질병 연관성 (3문장 이상)"
    }},
    "therapeutic_implications": {{
        "cytokine_therapies": [
            {{
                "name": "치료제 이름",
                "mechanism": "작용 기전",
                "indication": "적응증",
                "evidence_level": "근거 수준 (approved/phase3/phase2/phase1/preclinical)"
            }}
        ],
        "cytokine_inhibitors": [
            {{
                "name": "억제제 이름",
                "target": "표적 사이토카인/수용체",
                "mechanism": "작용 기전",
                "clinical_use": "임상 사용"
            }}
        ],
        "crs_risk_assessment": {{
            "risk_level": "CRS 위험도 (low/moderate/high)",
            "key_mediators": ["핵심 CRS 매개 사이토카인"],
            "monitoring_markers": ["모니터링 바이오마커"],
            "management_strategy": "관리 전략"
        }},
        "recommendation": "종합 치료 전략 권고 (3문장 이상)"
    }}
}}
"""


@ToolRegistry.register
class CytokineAgent(BaseAgent):
    """
    사이토카인 프로파일링, JAK-STAT 시그널링 경로 분석,
    면역 반응 모델링을 LLM으로 수행하는 에이전트

    - 관련 사이토카인 식별 및 역할 분석
    - JAK-STAT 시그널링 경로 매핑
    - Th1/Th2/Th17/Treg 밸런스 모델링
    - 사이토카인 치료 전략 및 CRS 위험 평가
    """

    agent_name: ClassVar[str] = "Cytokine_Agent"
    description: ClassVar[str] = "사이토카인 프로파일링, JAK-STAT 시그널링 경로 분석, 면역 반응 모델링을 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["cytokine", "signaling", "jak_stat", "immune_response"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = CytokineInput
    output_schema: ClassVar = CytokineOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """사이토카인 프로파일링 및 시그널링 경로 분석"""
        query = input.query
        logger.info(f"Analyzing cytokine signaling for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 사이토카인 프로파일 분석 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 사이토카인 프로파일 레퍼런스 로드
            profiles = _load_cytokine_profiles()
            reference_text = self._format_reference_data(profiles)

            prompt = CYTOKINE_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"사이토카인 프로파일 {len(profiles)}개 레퍼런스 참조, LLM 기반 시그널링 경로 분석 중...",
                {"phase": "llm_generate", "profiles_count": len(profiles)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = CytokineOutput(
                cytokine_profile=result_data.get("cytokine_profile", []),
                signaling_pathways=result_data.get("signaling_pathways", []),
                immune_response_model=result_data.get("immune_response_model", {}),
                therapeutic_implications=result_data.get("therapeutic_implications", {}),
            )

            cytokine_count = len(output_data.cytokine_profile)
            pathway_count = len(output_data.signaling_pathways)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"사이토카인 분석 완료: {cytokine_count}개 사이토카인, {pathway_count}개 시그널링 경로 분석",
                {"phase": "complete", "cytokine_count": cytokine_count, "pathway_count": pathway_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"사이토카인 분석 완료: {cytokine_count}개 사이토카인 프로파일링, "
                f"{pathway_count}개 JAK-STAT 시그널링 경로 분석, "
                f"Th1/Th2/Th17/Treg 밸런스 모델링 및 치료 전략 평가",
                    f"Cytokine analysis complete: {cytokine_count} cytokines profiled, "
                    f"{pathway_count} JAK-STAT signaling pathways analyzed, "
                    f"Th1/Th2/Th17/Treg balance modeled and therapeutic strategies evaluated",
                ),
                next_suggested_agents=["Cell_Therapy_Agent", "Flow_Cytometry_Agent"],
                metadata={
                    "cytokine_count": cytokine_count,
                    "pathway_count": pathway_count,
                    "profiles_referenced": len(profiles),
                },
            )

        except Exception as e:
            logger.error(f"Cytokine signaling analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"사이토카인 시그널링 분석 실패: {str(e)}",
                    f"Cytokine signaling analysis failed: {str(e)}",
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

    def _format_reference_data(self, profiles: list[dict]) -> str:
        """사이토카인 프로파일 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not profiles:
            return "(사이토카인 프로파일 레퍼런스 없음)"

        parts = []
        for p in profiles:
            parts.append(
                f"- **{p['name']}** ({p['category']}): "
                f"수용체: {', '.join(p.get('receptors', [])[:2])} | "
                f"경로: {p.get('signaling_pathway', 'N/A')} | "
                f"효과: {', '.join(p.get('biological_effects', [])[:2])} | "
                f"CAR-T 관련: {p.get('relevance_to_car_t', 'N/A')[:80]}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for cytokine analysis response")
        return {
            "cytokine_profile": [],
            "signaling_pathways": [],
            "immune_response_model": {
                "th1_axis": {"key_cytokines": [], "transcription_factor": "T-bet",
                             "effector_functions": [], "relevance": ""},
                "th2_axis": {"key_cytokines": [], "transcription_factor": "GATA3",
                             "effector_functions": [], "relevance": ""},
                "th17_axis": {"key_cytokines": [], "transcription_factor": "RORγt",
                              "effector_functions": [], "relevance": ""},
                "treg_axis": {"key_cytokines": [], "transcription_factor": "Foxp3",
                              "effector_functions": [], "relevance": ""},
                "overall_balance": self.tr("JSON 파싱 실패", "JSON parsing failed"),
            },
            "therapeutic_implications": {
                "cytokine_therapies": [],
                "cytokine_inhibitors": [],
                "crs_risk_assessment": {
                    "risk_level": "unknown",
                    "key_mediators": [],
                    "monitoring_markers": [],
                    "management_strategy": "",
                },
                "recommendation": self.tr("JSON 파싱 실패", "JSON parsing failed"),
            },
        }


# CLI 진입점
if __name__ == "__main__":
    CytokineAgent.cli_main()

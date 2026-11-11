"""Parts Agent - 표준 바이오파츠 라이브러리 검색 및 어셈블리 전략 설계"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.db_lookups import PublicLookupClient, values_to_redact, verify_parts
from agents.base.fact_common import db_fact_table, redact_values, tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_BIOPARTS_REGISTRY: list[dict] | None = None

def _load_bioparts_registry() -> list[dict]:
    """bioparts_registry.json 로드 (한 번만 읽고 캐싱)"""
    global _BIOPARTS_REGISTRY
    if _BIOPARTS_REGISTRY is not None:
        return _BIOPARTS_REGISTRY

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "syn" / "bioparts_registry.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _BIOPARTS_REGISTRY = json.load(f)
        logger.info(f"Loaded {len(_BIOPARTS_REGISTRY)} bioparts from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load bioparts registry: {e}")
        _BIOPARTS_REGISTRY = []
    return _BIOPARTS_REGISTRY


# === Input/Output Schemas ===

class PartsInput(FlexibleModel):
    """Parts Agent 입력 스키마"""

    query: str = Field(..., description="바이오파츠 검색 또는 어셈블리 관련 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    part_type: str | None = Field(
        default=None, description="파츠 유형 (promoter, RBS, CDS, terminator, reporter 등)"
    )
    assembly_standard: str | None = Field(
        default=None, description="어셈블리 표준 (BioBrick, Golden Gate, Gibson 등)"
    )


class PartsOutput(FlexibleModel):
    """Parts Agent 출력 스키마"""

    # 공개 DB 조회·계산 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회·계산 결과 표"
    )

    parts_catalog: dict[str, Any] = Field(
        default_factory=dict, description="추천 바이오파츠 목록 및 특성"
    )
    assembly_strategy: dict[str, Any] = Field(
        default_factory=dict, description="어셈블리 전략 (방법, 프로토콜, 주의사항)"
    )
    characterization_data: dict[str, Any] = Field(
        default_factory=dict, description="파츠 특성화 데이터 및 성능 지표"
    )
    compatibility_analysis: dict[str, Any] = Field(
        default_factory=dict, description="파츠 간 호환성 분석"
    )
    quality_control: dict[str, Any] = Field(
        default_factory=dict, description="QC 전략 (시퀀싱, 기능 검증)"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "바이오파츠의 효율은 숙주, 배지, 측정 방법에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, iGEM Registry 의 측정 데이터나 직접 특성화로 확인해야 합니다.",
            "Part efficiency depends on host, medium and measurement method. This analysis does not estimate it; use measured data from the iGEM Registry or characterise it directly."),
        description="이 분석이 추정하지 않는 값과 그 이유")


# === Prompts ===

PARTS_ANALYSIS_PROMPT = """당신은 합성생물학 바이오파츠 및 DNA 어셈블리 전문가입니다.
iGEM 레지스트리, 표준 바이오파츠(BioBrick, MoClo, BASIC), DNA 어셈블리 기술,
파츠 특성화 및 품질관리에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 바이오파츠 레지스트리 레퍼런스 데이터를 참고하여
최적의 바이오파츠를 추천하고 어셈블리 전략을 설계하세요.

## 연구 질문
{query}

## 파츠 유형
{part_type}

## 어셈블리 표준
{assembly_standard}

## 이전 분석 결과
{previous_results}

## 바이오파츠 레지스트리 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 연구 목적에 적합한 바이오파츠를 카테고리별로 추천하세요 (프로모터, RBS, CDS, 터미네이터, 리포터 등)
2. 선택한 파츠 간 호환성과 어셈블리 전략을 구체적으로 제시하세요
3. 파츠 특성화 데이터 (발현 강도, 누출 수준, 직교성 등)를 포함하세요
4. 어셈블리 표준(BioBrick, Golden Gate, Gibson 등) 선택 근거를 설명하세요
5. 시퀀싱 검증, 기능 검증 등 QC 전략을 포함하세요

## 중요
- 잘 특성화된(well-characterized) 파츠를 우선 추천하세요
- 파츠 간 문맥 의존적(context-dependent) 효과를 고려하세요
- 숙주 유기체(E. coli, yeast 등)에 따른 파츠 호환성을 명시하세요

JSON 형식으로 응답하세요:
{{
    "parts_catalog": {{
        "recommended_parts": [
            {{
                "name": "파츠 이름",
                "category": "카테고리 (promoter/RBS/CDS/terminator/reporter)",
                "registry_id": "레지스트리 ID (예: BBa_J23100)",
                "characteristics": "주요 특성 설명",
                "expression_level": "발현 수준 (high/medium/low)",
                "host_compatibility": ["호환 숙주 목록"]
            }}
        ],
        "selection_rationale": "파츠 선택 근거 설명",
        "alternative_parts": ["대안 파츠 목록"]
    }},
    "assembly_strategy": {{
        "recommended_method": "추천 어셈블리 방법",
        "protocol_overview": "프로토콜 개요",
        "enzyme_requirements": ["필요 효소 목록"],
        "vector_backbone": "추천 벡터 백본",
        "assembly_order": ["어셈블리 순서"],
        "troubleshooting_tips": ["문제 해결 팁"]
    }},
    "characterization_data": {{
        "expression_metrics": "발현 지표 (형광 강도, 단백질 양 등)",
        "dynamic_range": "동적 범위",
        "orthogonality": "직교성 분석",
        "context_dependency": "문맥 의존적 효과 분석",
        "measurement_standards": ["측정 표준 (MEFL, RPU 등)"]
    }},
    "compatibility_analysis": {{
        "genetic_compatibility": "유전적 호환성 분석",
        "metabolic_burden": "대사 부담 분석",
        "cross_talk_risk": "크로스토크 위험 평가",
        "host_range": ["호환 숙주 범위"],
        "growth_condition_effects": "배양 조건에 따른 영향"
    }},
    "quality_control": {{
        "sequence_verification": "시퀀싱 검증 전략",
        "functional_validation": "기능 검증 프로토콜",
        "performance_benchmarks": ["성능 벤치마크"],
        "documentation_requirements": "문서화 요구사항",
        "failure_modes": ["주요 실패 모드 및 대응"]
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class PartsAgent(BaseAgent):
    """
    표준 바이오파츠 라이브러리 검색 및 어셈블리 전략 설계 에이전트

    - 표준 바이오파츠 라이브러리 검색 및 추천 (iGEM, MoClo 등)
    - DNA 어셈블리 전략 설계 (BioBrick, Golden Gate, Gibson, BASIC)
    - 파츠 특성화 데이터 분석 및 성능 지표 제공
    - 파츠 간 호환성 및 직교성 분석
    - 품질관리(QC) 전략 수립 (시퀀싱 검증, 기능 검증)
    """

    agent_name: ClassVar[str] = "Parts_Agent"
    description: ClassVar[str] = "표준 바이오파츠 라이브러리 검색 및 어셈블리 전략 설계"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["synthetic_biology", "bioparts", "biobrick", "iGEM", "assembly", "characterization"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = PartsInput
    output_schema: ClassVar = PartsOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """바이오파츠 검색 및 어셈블리 전략 설계"""
        query = input.query
        logger.info(f"Searching bioparts and designing assembly strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        part_type = input.parameters.get("part_type", "not specified")
        assembly_standard = input.parameters.get("assembly_standard", "not specified")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 바이오파츠 검색 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 바이오파츠 레지스트리 레퍼런스 로드
            registry = _load_bioparts_registry()
            reference_text = self._format_reference_data(registry)

            prompt = PARTS_ANALYSIS_PROMPT.format(
                query=query,
                part_type=part_type,
                assembly_standard=assembly_standard,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"바이오파츠 레지스트리 {len(registry)}종 레퍼런스 참조, LLM 기반 어셈블리 전략 설계 중...",
                {"phase": "llm_generate", "registry_count": len(registry)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)
            # 부품 ID 를 iGEM Registry 에서 확인. 없는 ID 는 지운다.
            catalog = result_data.get("parts_catalog")
            parts = catalog.get("recommended_parts") if isinstance(catalog, dict) else None
            async with PublicLookupClient() as lookup:
                part_rows = await verify_parts(parts if isinstance(parts, list) else [], lookup)
            # 지운 부품 ID 가 추천·어셈블리 설명 등 서술 칸에 남지 않게 한다
            gone = values_to_redact(part_rows)
            if gone:
                redact_values(result_data, gone)
            db_facts = [db_fact_table(
                tr("부품 ID 확인", "Part ID check"), "iGEM Registry (api.registry.igem.org)", part_rows,
                tr("iGEM 에 있는 ID 는 공식 이름·분류를 붙이고, 없는 ID 는 삭제",
                   "IDs found in iGEM get the official name and role; IDs not found are removed"))
            ] if part_rows else []

            output_data = PartsOutput(
                parts_catalog=result_data.get("parts_catalog", {}),
                assembly_strategy=result_data.get("assembly_strategy", {}),
                characterization_data=result_data.get("characterization_data", {}),
                compatibility_analysis=result_data.get("compatibility_analysis", {}),
                quality_control=result_data.get("quality_control", {}),
                recommendations=result_data.get("recommendations", []),
            )

            method = output_data.assembly_strategy.get("recommended_method", assembly_standard)
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"바이오파츠 어셈블리 전략 설계 완료: {method} 방법, 추천 사항 {rec_count}건",
                {"phase": "complete", "method": method, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(update={"db_facts": db_facts}).model_dump(),
                reasoning=self.tr(
                    f"바이오파츠 어셈블리 전략 설계 완료: {method} 방법 "
                f"(파츠 카탈로그, 호환성 분석, QC 전략 포함, "
                f"추천 사항 {rec_count}건)",
                    f"Biopart assembly strategy designed: {method} method "
                    f"(including parts catalog, compatibility analysis, QC strategy, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["Circuit_Agent", "DBTL_Agent"],
                metadata={
                    "part_type": part_type,
                    "assembly_standard": assembly_standard,
                    "recommended_method": method,
                    "recommendation_count": rec_count,
                    "registry_referenced": len(registry),
                },
            )

        except Exception as e:
            logger.error(f"Bioparts search and assembly strategy design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"바이오파츠 어셈블리 전략 설계 실패: {str(e)}",
                    f"Biopart assembly strategy design failed: {str(e)}",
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

    def _format_reference_data(self, registry: list[dict]) -> str:
        """바이오파츠 레지스트리 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not registry:
            return "(바이오파츠 레지스트리 레퍼런스 없음)"

        parts = []
        for m in registry:
            platforms = ", ".join(m.get("platforms", [])[:3])
            metrics = ", ".join(m.get("key_metrics", [])[:3])
            advantages = ", ".join(m.get("advantages", [])[:2])
            parts.append(
                f"- **{m['name']}** ({m['category']}): "
                f"{m.get('description', '')[:80]} | "
                f"플랫폼={platforms} | "
                f"지표={metrics} | "
                f"장점={advantages}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for parts analysis response")
        return {
            "parts_catalog": {
                "recommended_parts": [],
                "selection_rationale": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "alternative_parts": [],
            },
            "assembly_strategy": {
                "recommended_method": "",
                "protocol_overview": "",
                "enzyme_requirements": [],
                "vector_backbone": "",
                "assembly_order": [],
                "troubleshooting_tips": [],
            },
            "characterization_data": {
                "expression_metrics": "",
                "dynamic_range": "",
                "orthogonality": "",
                "context_dependency": "",
                "measurement_standards": [],
            },
            "compatibility_analysis": {
                "genetic_compatibility": "",
                "metabolic_burden": "",
                "cross_talk_risk": "",
                "host_range": [],
                "growth_condition_effects": "",
            },
            "quality_control": {
                "sequence_verification": "",
                "functional_validation": "",
                "performance_benchmarks": [],
                "documentation_requirements": "",
                "failure_modes": [],
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    PartsAgent.cli_main()

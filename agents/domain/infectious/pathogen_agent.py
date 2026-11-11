"""Pathogen Agent - 병원체 게놈 분석, 독력인자 식별, 항생제 내성 프로파일링, 병원성 메커니즘 분석"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import prepend_block
from agents.base.organism_facts import collect_organism_facts


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_PATHOGENS_CACHE: list[dict] | None = None


def _load_pathogens() -> list[dict]:
    """pathogens.json 로드 (한 번만 읽고 캐싱)"""
    global _PATHOGENS_CACHE
    if _PATHOGENS_CACHE is not None:
        return _PATHOGENS_CACHE

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "inf" / "pathogens.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _PATHOGENS_CACHE = json.load(f)
        logger.info(f"Loaded {len(_PATHOGENS_CACHE)} pathogens from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load pathogens: {e}")
        _PATHOGENS_CACHE = []
    return _PATHOGENS_CACHE


# === Input/Output Schemas ===

class PathogenInput(FlexibleModel):
    """Pathogen Agent 입력 스키마"""

    query: str = Field(..., description="병원체 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    pathogen_type: str = Field(
        default="", description="병원체 유형 (예: gram_negative_bacteria, rna_virus, fungal, parasitic)"
    )
    resistance_profile: str = Field(
        default="", description="내성 프로파일 (예: MDR, XDR, carbapenem-resistant)"
    )


class PathogenOutput(FlexibleModel):
    """Pathogen Agent 출력 스키마"""

    # 공개 DB 조회 결과 표 ({title, source, rows, note}) — LLM 서술과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회 결과 표"
    )

    pathogen_identification: str = Field(
        default="", description="병원체 종/균주 동정, 분류학적 위치, 게놈 특징"
    )
    genomic_analysis: str = Field(
        default="", description="게놈 구조, 유전자 구성, 분자 타이핑, 계통 분석"
    )
    virulence_factors: str = Field(
        default="", description="독력 인자, 병원성 섬, 독소 유전자, 면역 회피 메커니즘"
    )
    resistance_profiling: str = Field(
        default="", description="AMR 유전자, 내성 메커니즘, 항균제 감수성 프로파일"
    )
    epidemiology: str = Field(
        default="", description="전파 경로, 유행 역학, 지리적 분포, 감시 현황"
    )
    recommendations: str = Field(
        default="", description="종합 추천 사항: 진단, 치료, 감염 관리, 연구 방향"
    )


# === Prompts ===

PATHOGEN_PROMPT = """당신은 감염병 병원체 게놈 분석, 독력인자 식별, 항생제 내성 프로파일링 전문가입니다.
세균(그람양성/음성), RNA/DNA 바이러스, 진균, 기생충 등 다양한 병원체의 게놈 특성, 독력 인자,
항균제 내성 메커니즘, 병원성 기전, 역학적 특성에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 병원체 레퍼런스 데이터를 참고하여
병원체를 분석하고 독력 인자 및 항생제 내성을 프로파일링하세요.

## 연구 질문
{query}

## 병원체 유형
{pathogen_type}

## 내성 프로파일
{resistance_profile}

## 이전 분석 결과
{previous_results}

## 병원체 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 병원체 종/균주 동정, 분류학적 위치, 게놈 특징을 분석하세요
2. 게놈 구조, 유전자 구성, 분자 타이핑, 계통 분석 결과를 정리하세요
3. 독력 인자, 병원성 섬(pathogenicity island), 독소 유전자, 면역 회피 메커니즘을 식별하세요
4. AMR 유전자, 내성 메커니즘, 항균제 감수성을 프로파일링하세요
5. 전파 경로, 유행 역학, 지리적 분포를 분석하세요
6. 진단, 치료, 감염 관리, 연구 방향에 대한 종합 추천 사항을 제시하세요

## 중요
- WGS 기반 역학 분석과 분자 타이핑 결과를 포함하세요
- AMR 유전자의 수평 전달(HGT) 가능성과 plasmid 분석을 고려하세요
- WHO/CDC 우선순위 병원체 목록과의 관련성을 언급하세요

JSON 형식으로 응답하세요:
{{
    "pathogen_identification": "병원체 종/균주 동정, 분류학적 위치, 생물안전등급, 게놈 특징 종합 설명 (3문장 이상)",
    "genomic_analysis": "게놈 크기, GC%, 유전자 수, 분자 타이핑(MLST, serotype, lineage), 계통 분석, 핵심 게놈/부속 게놈 특징 설명 (3문장 이상)",
    "virulence_factors": "주요 독력 인자 목록, 병원성 섬, 독소 유전자, 부착/침입 인자, 면역 회피 메커니즘, 바이오필름 형성 능력 분석 (3문장 이상)",
    "resistance_profiling": "AMR 유전자 목록, 내성 메커니즘(효소 분해, 표적 변이, 유출 펌프), 감수성 프로파일, 내성 분류(MDR/XDR/PDR), 수평 유전자 전달 가능성 분석 (3문장 이상)",
    "epidemiology": "전파 경로 및 매개체, 발생률/유병률, 지리적 분포 및 유행 지역, 집단발생 위험도, 감시 체계 현황 설명 (3문장 이상)",
    "recommendations": "진단 전략, 1차/대안 치료 옵션, 병용 요법, 감염 관리 조치, 신규 치료 타겟, 향후 연구 방향에 대한 종합 추천 사항 (3문장 이상)"
}}
"""


@ToolRegistry.register
class PathogenAgent(BaseAgent):
    """
    병원체 게놈 분석, 독력인자 식별, 항생제 내성 프로파일링 에이전트

    - 병원체 종/균주 동정 및 분류학적 분석
    - 게놈 구조 분석 및 분자 타이핑
    - 독력 인자 식별 및 병원성 기전 분석
    - AMR 유전자 프로파일링 및 내성 메커니즘 분석
    - 역학적 특성 및 전파 위험도 평가
    - 종합 추천 사항 (진단, 치료, 감염 관리, 연구 방향)
    """

    agent_name: ClassVar[str] = "Pathogen_Agent"
    description: ClassVar[str] = "병원체 게놈 분석, 독력인자 식별, 항생제 내성 프로파일링, 병원성 메커니즘 분석"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["pathogen", "genomics", "virulence", "antimicrobial_resistance", "infectious_disease"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = PathogenInput
    output_schema: ClassVar = PathogenOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """병원체 게놈 분석, 독력인자 식별, 항생제 내성 프로파일링"""
        query = input.query
        logger.info(f"Analyzing pathogen for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        pathogen_type = input.parameters.get("pathogen_type", "not specified")
        resistance_profile = input.parameters.get("resistance_profile", "not specified")

        try:
            # Progress 1: 병원체 참조 데이터 조회
            await self.emit_progress(
                "🔍 병원체 참조 데이터 조회 중...",
                {"phase": "collect", "sources": list(previous_results.keys())},
            )

            # 병원체 레퍼런스 로드
            pathogens = _load_pathogens()
            relevant = self._find_relevant_pathogens(pathogens, query, pathogen_type)
            reference_text = self._format_reference_data(relevant)

            # 분류 계통·게놈 크기·GC% 는 LLM 이 지어내던 값이다(부록 C: K. pneumoniae
            # GC 를 53% 로 썼으나 실제 57%). NCBI 에서 받아 프롬프트 앞에 넣고 표로 남긴다.
            # 숙주(사람·생쥐·랫드)는 건너뛴다 — 병원체 질문의 대상이 아니다.
            org_facts = await collect_organism_facts(
                query, list(input.previous_results), previous_results,
                skip_hosts=True, want_genome=True)

            prompt = self._build_prompt(
                query=query,
                pathogen_type=pathogen_type,
                resistance_profile=resistance_profile,
                previous_results=previous_results,
                reference_text=reference_text,
                organism_block=org_facts["block"],
            )

            # Progress 2: 독력인자 및 내성 프로파일 분석
            await self.emit_progress(
                "🧬 독력인자 및 내성 프로파일 분석 중...",
                {"phase": "llm_generate", "pathogens_count": len(relevant)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = PathogenOutput(
                pathogen_identification=result_data.get("pathogen_identification", ""),
                genomic_analysis=result_data.get("genomic_analysis", ""),
                virulence_factors=result_data.get("virulence_factors", ""),
                resistance_profiling=result_data.get("resistance_profiling", ""),
                epidemiology=result_data.get("epidemiology", ""),
                recommendations=result_data.get("recommendations", ""),
            )

            # Progress 3: 병원체 분석 완료
            await self.emit_progress(
                "✅ 병원체 분석 완료",
                {"phase": "complete", "relevant_pathogens": len(relevant)},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(
                    update={"db_facts": org_facts["tables"]}).model_dump(),
                reasoning=self.tr(
                    f"병원체 게놈 분석 및 내성 프로파일링 완료 "
                f"(독력인자 식별, AMR 프로파일링, 역학 분석, "
                f"참조 병원체 {len(relevant)}종 활용)",
                    f"Pathogen genome analysis and resistance profiling complete "
                    f"(virulence factor identification, AMR profiling, epidemiological analysis, "
                    f"{len(relevant)} reference pathogens used)",
                ),
                next_suggested_agents=["Vaccine_Agent", "Diagnostics_Agent"],
                metadata={
                    "pathogen_type": pathogen_type,
                    "resistance_profile": resistance_profile,
                    "pathogens_referenced": len(relevant),
                    "total_pathogens_available": len(pathogens),
                },
            )

        except Exception as e:
            logger.error(f"Pathogen analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"병원체 분석 실패: {str(e)}",
                    f"Pathogen analysis failed: {str(e)}",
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

    def _find_relevant_pathogens(
        self, pathogens: list[dict], query: str, pathogen_type: str
    ) -> list[dict]:
        """쿼리 및 병원체 유형에 기반하여 관련 병원체 필터링"""
        if not pathogens:
            return []

        query_lower = query.lower()
        type_lower = pathogen_type.lower() if pathogen_type else ""

        scored: list[tuple[int, dict]] = []
        for p in pathogens:
            score = 0
            p_type = p.get("type", "").lower()
            p_name = p.get("name", "").lower()
            p_examples = [ex.lower() for ex in p.get("examples", [])]
            p_features = " ".join(p.get("key_features", [])).lower()
            p_virulence = " ".join(p.get("virulence_factors", [])).lower()
            p_resistance = " ".join(p.get("resistance_mechanisms", [])).lower()

            # 병원체 유형 매칭
            if type_lower and type_lower in p_type:
                score += 5

            # 병원체 이름 매칭
            if p_name in query_lower:
                score += 4

            # 예시 병원체 매칭
            for ex in p_examples:
                if ex in query_lower or any(
                    word in query_lower for word in ex.split() if len(word) > 3
                ):
                    score += 3
                    break

            # 키워드 매칭 (features, virulence, resistance)
            query_words = [w for w in query_lower.split() if len(w) > 3]
            for word in query_words:
                if word in p_features:
                    score += 1
                if word in p_virulence:
                    score += 1
                if word in p_resistance:
                    score += 1

            scored.append((score, p))

        # 점수순 정렬, 상위 항목 반환 (최소 3개, 최대 8개)
        scored.sort(key=lambda x: x[0], reverse=True)

        # 점수 > 0인 것들 우선, 없으면 전체에서 상위
        relevant = [p for score, p in scored if score > 0]
        if not relevant:
            relevant = [p for _, p in scored[:5]]
        else:
            relevant = relevant[:8]

        return relevant

    def _build_prompt(
        self,
        query: str,
        pathogen_type: str,
        resistance_profile: str,
        previous_results: dict[str, Any],
        reference_text: str,
        organism_block: str = "",
    ) -> str:
        """LLM 프롬프트 구성"""
        return PATHOGEN_PROMPT.format(
            query=query,
            pathogen_type=pathogen_type if pathogen_type else "not specified",
            resistance_profile=resistance_profile if resistance_profile else "not specified",
            previous_results=prepend_block(
                organism_block, self._format_previous_results(previous_results)),
            reference_data=reference_text,
        )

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

    def _format_reference_data(self, pathogens: list[dict]) -> str:
        """병원체 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not pathogens:
            return "(병원체 레퍼런스 없음)"

        parts = []
        for p in pathogens:
            examples = ", ".join(p.get("examples", [])[:4])
            virulence = ", ".join(p.get("virulence_factors", [])[:3])
            resistance = ", ".join(p.get("resistance_mechanisms", [])[:3])
            diagnostics = ", ".join(p.get("diagnostic_targets", [])[:3])
            treatments = ", ".join(p.get("treatment_options", [])[:3])
            parts.append(
                f"- **{p.get('name', '')}** ({p.get('type', '')}): "
                f"예시={examples} | "
                f"독력인자={virulence} | "
                f"내성기전={resistance} | "
                f"진단={diagnostics} | "
                f"치료={treatments}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for pathogen analysis response")
        return {
            "pathogen_identification": "",
            "genomic_analysis": "",
            "virulence_factors": "",
            "resistance_profiling": "",
            "epidemiology": "",
            "recommendations": "",
        }


# CLI 진입점
if __name__ == "__main__":
    PathogenAgent.cli_main()

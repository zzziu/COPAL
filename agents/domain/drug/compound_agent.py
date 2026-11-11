"""Compound Agent - 화합물 스크리닝 전략 수립 및 SAR 분석"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.protein_facts import collect_protein_facts
from agents.domain.drug.chembl_facts import (collect_chembl_facts, generate_with_chembl,
                                             resolve_lookup_target)


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_COMPOUND_LIBRARIES: list[dict] | None = None


def _load_compound_libraries() -> list[dict]:
    """compound_libraries.json 로드 (한 번만 읽고 캐싱)"""
    global _COMPOUND_LIBRARIES
    if _COMPOUND_LIBRARIES is not None:
        return _COMPOUND_LIBRARIES

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "drg" / "compound_libraries.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _COMPOUND_LIBRARIES = json.load(f)
        logger.info(f"Loaded {len(_COMPOUND_LIBRARIES)} compound libraries from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load compound libraries: {e}")
        _COMPOUND_LIBRARIES = []
    return _COMPOUND_LIBRARIES


# === Input/Output Schemas ===

class CompoundInput(FlexibleModel):
    """Compound Agent 입력 스키마"""

    query: str = Field(..., description="화합물 스크리닝 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    target_protein: str | None = Field(
        default=None, description="타겟 단백질"
    )
    compound_class: str | None = Field(
        default=None, description="화합물 클래스 (small_molecule, peptide, antibody, degrader 등)"
    )


class CompoundOutput(FlexibleModel):
    """Compound Agent 출력 스키마"""

    # 공개 DB 조회·계산 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회·계산 결과 표"
    )

    screening_strategy: dict[str, Any] = Field(
        default_factory=dict, description="HTS/가상 스크리닝, 라이브러리 선택, assay 설계"
    )
    hit_identification: dict[str, Any] = Field(
        default_factory=dict, description="히트 기준, hit-to-lead, SAR 분석 프레임워크"
    )
    lead_optimization: dict[str, Any] = Field(
        default_factory=dict, description="메디시널 케미스트리, scaffold hopping, ADMET 최적화"
    )
    compound_profiling: dict[str, Any] = Field(
        default_factory=dict, description="in vitro assay, 선택성 패널, 작용 메커니즘"
    )
    synthesis_plan: dict[str, Any] = Field(
        default_factory=dict, description="합성 경로, 스케일업"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )


# === Prompts ===

COMPOUND_PROMPT = """당신은 신약개발 화합물 스크리닝 및 메디시널 케미스트리 전문가입니다.
HTS, 가상 스크리닝, fragment-based drug discovery, SAR 분석, lead optimization,
ADMET 최적화 등 초기 신약개발 단계의 화합물 발굴 및 최적화에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 화합물 라이브러리 레퍼런스 데이터를 참고하여
화합물 스크리닝 전략을 수립하고 SAR 분석 프레임워크를 제시하세요.

## 연구 질문
{query}

## 타겟 단백질
{target_protein}

## 화합물 클래스
{compound_class}

## 이전 분석 결과
{previous_results}

## 화합물 라이브러리 레퍼런스 데이터
{reference_data}

## 설계 가이드라인
1. 표적 특성에 적합한 스크리닝 전략과 라이브러리를 선택하세요
2. 히트 식별 기준과 hit-to-lead 전략을 구체적으로 제시하세요
3. SAR 분석 프레임워크와 lead optimization 전략을 수립하세요
4. 화합물 프로파일링 (in vitro assay, 선택성 패널, MOA) 계획을 포함하세요
5. 합성 경로 및 스케일업 전략을 고려하세요

## 중요
- 표적 druggability와 화합물 클래스에 맞는 스크리닝 전략을 제시하세요
- ADMET 최적화를 초기 단계부터 고려한 멀티파라미터 최적화(MPO) 전략을 포함하세요
- 최신 AI/ML 기반 스크리닝 및 분자 설계 도구를 적절히 활용하세요

JSON 형식으로 응답하세요:
{{
    "screening_strategy": {{
        "approach": "스크리닝 접근법 (HTS, virtual screening, FBDD, DEL 등)",
        "library_selection": ["추천 라이브러리 및 선택 근거"],
        "assay_design": "1차/2차 assay 설계",
        "throughput": "스크리닝 throughput 및 규모",
        "virtual_screening": "가상 스크리닝 전략 (docking, pharmacophore, ML)",
        "overview": "스크리닝 전략 종합 설명 (3문장 이상)"
    }},
    "hit_identification": {{
        "hit_criteria": "히트 판정 기준 (potency, selectivity, drug-likeness)",
        "hit_validation": "히트 검증 방법 (dose-response, counter-screen, orthogonal assay)",
        "hit_to_lead": "hit-to-lead 전략",
        "sar_framework": "SAR 분석 프레임워크 (핵심 pharmacophore, 변환 가능 부위)",
        "triage_criteria": "히트 분류 및 우선순위 기준"
    }},
    "lead_optimization": {{
        "medicinal_chemistry": "메디시널 케미스트리 전략",
        "scaffold_hopping": "scaffold hopping 접근법",
        "admet_optimization": "ADMET 최적화 전략",
        "mpo_strategy": "멀티파라미터 최적화(MPO) 전략",
        "potency_optimization": "활성 최적화 방향",
        "selectivity_strategy": "선택성 확보 전략"
    }},
    "compound_profiling": {{
        "in_vitro_assays": ["in vitro assay 패널 목록"],
        "selectivity_panel": "선택성 패널 설계",
        "mechanism_of_action": "작용 메커니즘 규명 전략",
        "cellular_assays": "세포 기반 assay 계획",
        "biophysical_methods": "생물물리학적 결합 확인 방법",
        "pk_profiling": "초기 PK 프로파일링 계획"
    }},
    "synthesis_plan": {{
        "synthetic_route": "합성 경로 개요",
        "key_intermediates": "핵심 중간체 및 building block",
        "parallel_synthesis": "평행 합성 전략 (SAR 라이브러리)",
        "scale_up": "스케일업 고려사항",
        "synthetic_accessibility": "합성 용이성 평가"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class CompoundAgent(BaseAgent):
    """
    화합물 스크리닝 전략 수립 및 SAR 분석 에이전트

    - 스크리닝 전략 설계 (HTS, 가상 스크리닝, FBDD, DEL)
    - 히트 식별 및 SAR 분석 프레임워크
    - Lead optimization (메디시널 케미스트리, ADMET, MPO)
    - 화합물 프로파일링 (in vitro assay, 선택성, MOA)
    - 합성 경로 및 스케일업 전략
    """

    agent_name: ClassVar[str] = "Compound_Agent"
    description: ClassVar[str] = "화합물 스크리닝 전략을 수립하고 SAR 분석을 수행합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["drug_discovery", "compound_screening", "SAR", "lead_optimization", "medicinal_chemistry"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = CompoundInput
    output_schema: ClassVar = CompoundOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """화합물 스크리닝 전략 수립 및 SAR 분석"""
        query = input.query
        logger.info(f"Designing compound screening strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        target_protein = input.parameters.get("target_protein", "not specified")
        compound_class = input.parameters.get("compound_class", "small_molecule")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 화합물 스크리닝 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 화합물 라이브러리 레퍼런스 로드
            libraries = _load_compound_libraries()
            reference_text = self._format_reference_data(libraries)

            prompt = COMPOUND_PROMPT.format(
                query=query,
                target_protein=target_protein,
                compound_class=compound_class,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"화합물 라이브러리 {len(libraries)}종 레퍼런스 참조, 화합물 스크리닝 전략 수립 및 SAR 분석 중...",
                {"phase": "llm_generate", "libraries_count": len(libraries)},
            )

            llm_client = await self.get_llm_client()
            # 앞 단계 Target 결과의 UniProt ID·유전자로 ChEMBL 공개 활성 화합물을 조회한다.
            # LLM 과 동시에 돌리고 결과에 별도 표로 붙인다.
            tid = (previous_results.get("Target_Agent") or {}).get("target_identification")
            tid = tid if isinstance(tid, dict) else {}
            # Target 이 확인한 ID 만 쓴다. 미확인(LLM 작성) ID 는 버리고 유전자명으로 다시 조회.
            verified_acc = (str(tid.get("uniprot_id") or "")
                            if tid.get("uniprot_id_status") == "verified" else "")
            prefer = (verified_acc, str(tid.get("target_gene") or ""))
            acc, gene, how = await resolve_lookup_target(
                collect_protein_facts(previous_results, query, list(input.previous_results))[0], query,
                list(input.previous_results), prefer)
            response, chembl_table = await generate_with_chembl(
                llm_client, prompt, collect_chembl_facts(acc, gene, how))
            db_facts = [chembl_table] if chembl_table else []

            result_data = self._parse_json_response(response)

            output_data = CompoundOutput(
                screening_strategy=result_data.get("screening_strategy", {}),
                hit_identification=result_data.get("hit_identification", {}),
                lead_optimization=result_data.get("lead_optimization", {}),
                compound_profiling=result_data.get("compound_profiling", {}),
                synthesis_plan=result_data.get("synthesis_plan", {}),
                recommendations=result_data.get("recommendations", []),
            )

            approach = output_data.screening_strategy.get("approach", compound_class)
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"분석 완료: {approach[:30]} 스크리닝 전략, 추천 사항 {rec_count}건",
                {"phase": "complete", "approach": approach, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(update={"db_facts": db_facts}).model_dump(),
                reasoning=self.tr(
                    f"화합물 스크리닝 전략 수립 완료: {approach[:50]} 접근법 "
                f"(히트 식별, lead optimization, 프로파일링 포함, "
                f"추천 사항 {rec_count}건)",
                    f"Compound screening strategy established: {approach[:50]} approach "
                    f"(including hit identification, lead optimization, profiling, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["Docking_Agent", "ADMET_Agent"],
                metadata={
                    "target_protein": target_protein,
                    "compound_class": compound_class,
                    "recommendation_count": rec_count,
                    "libraries_referenced": len(libraries),
                },
            )

        except Exception as e:
            logger.error(f"Compound screening strategy failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"화합물 스크리닝 전략 수립 실패: {str(e)}",
                    f"Compound screening strategy failed: {str(e)}",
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

    def _format_reference_data(self, libraries: list[dict]) -> str:
        """화합물 라이브러리 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not libraries:
            return "(화합물 라이브러리 레퍼런스 없음)"

        parts = []
        for lib in libraries:
            platforms = ", ".join(lib.get("platforms", [])[:3])
            metrics = ", ".join(lib.get("key_metrics", [])[:3])
            advantages = ", ".join(lib.get("advantages", [])[:2])
            parts.append(
                f"- **{lib['name']}** ({lib['category']}): "
                f"{lib.get('description', '')[:80]} | "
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
        logger.warning("JSON parse failed for compound screening response")
        return {
            "screening_strategy": {
                "approach": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "library_selection": [],
                "assay_design": "",
                "throughput": "",
                "virtual_screening": "",
                "overview": "",
            },
            "hit_identification": {
                "hit_criteria": "",
                "hit_validation": "",
                "hit_to_lead": "",
                "sar_framework": "",
                "triage_criteria": "",
            },
            "lead_optimization": {
                "medicinal_chemistry": "",
                "scaffold_hopping": "",
                "admet_optimization": "",
                "mpo_strategy": "",
                "potency_optimization": "",
                "selectivity_strategy": "",
            },
            "compound_profiling": {
                "in_vitro_assays": [],
                "selectivity_panel": "",
                "mechanism_of_action": "",
                "cellular_assays": "",
                "biophysical_methods": "",
                "pk_profiling": "",
            },
            "synthesis_plan": {
                "synthetic_route": "",
                "key_intermediates": "",
                "parallel_synthesis": "",
                "scale_up": "",
                "synthetic_accessibility": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    CompoundAgent.cli_main()

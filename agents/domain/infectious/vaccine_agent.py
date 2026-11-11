"""Vaccine Agent - 백신 플랫폼 선택, 항원 설계, 면역원성 예측, 임상시험 전략 수립"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import prepend_block
from agents.base.organism_facts import collect_organism_facts
from agents.base.protein_facts import collect_protein_facts


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_PLATFORMS_CACHE: list[dict] | None = None


def _load_vaccine_platforms() -> list[dict]:
    """vaccine_platforms.json 로드 (한 번만 읽고 캐싱)"""
    global _PLATFORMS_CACHE
    if _PLATFORMS_CACHE is not None:
        return _PLATFORMS_CACHE

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "inf" / "vaccine_platforms.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _PLATFORMS_CACHE = json.load(f)
        logger.info(f"Loaded {len(_PLATFORMS_CACHE)} vaccine platforms from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load vaccine platforms: {e}")
        _PLATFORMS_CACHE = []
    return _PLATFORMS_CACHE


# === Input/Output Schemas ===

class VaccineInput(FlexibleModel):
    """Vaccine Agent 입력 스키마"""

    query: str = Field(..., description="백신 설계 관련 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    vaccine_platform: str = Field(
        default="", description="백신 플랫폼 유형 (예: mRNA, viral_vector, protein_subunit, VLP 등)"
    )
    target_pathogen: str = Field(
        default="", description="표적 병원체 (예: SARS-CoV-2, influenza, tuberculosis 등)"
    )


class VaccineOutput(FlexibleModel):
    """Vaccine Agent 출력 스키마"""

    platform_selection: str = Field(
        default="", description="추천 백신 플랫폼 및 선정 근거"
    )
    antigen_design: str = Field(
        default="", description="항원 설계 전략 (에피토프 선별, 구조 최적화, 발현 시스템)"
    )
    immunogenicity_prediction: str = Field(
        default="", description="면역원성 예측 (체액성/세포성 면역, 면역 지속성)"
    )
    adjuvant_strategy: str = Field(
        default="", description="어주번트 선택 및 전략 (면역 반응 조절, Th1/Th2 균형)"
    )
    manufacturing: str = Field(
        default="", description="제조 전략 (GMP 공정, 확장성, 품질 관리)"
    )
    scope_note: str = Field(
        default="", description="이 분석이 하지 않는 것 (서열 기반 후보 설계·면역원성 계산)"
    )
    # 공개 DB 조회 결과 표 ({title, source, rows, note}) — LLM 서술과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회 결과 표"
    )
    recommendations: str = Field(
        default="", description="종합 추천 사항 (임상시험 전략, 규제 고려사항, 후속 연구)"
    )


# === Prompts ===

VACCINE_PROMPT = """당신은 백신 개발 및 면역학 전문가입니다.
mRNA, 바이러스 벡터, 재조합 단백질, VLP, 불활화, 약독화, DNA, 접합(conjugate), 나노입자 등
다양한 백신 플랫폼의 설계, 항원 최적화, 면역원성 평가, 임상시험 전략에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 백신 플랫폼 레퍼런스 데이터를 참고하여
최적의 백신 설계 전략을 수립하세요.

## 연구 질문
{query}

## 백신 플랫폼
{vaccine_platform}

## 표적 병원체
{target_pathogen}

## 이전 분석 결과
{previous_results}

## 백신 플랫폼 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 표적 병원체 특성과 면역학적 요구사항에 맞는 최적 백신 플랫폼을 선택하세요
2. 항원 설계 전략 (에피토프 선별, 구조 안정화, 다가 항원 디스플레이)을 수립하세요
3. 체액성 및 세포성 면역 반응, 면역 기억, 점막 면역 유도 가능성을 예측하세요
4. 어주번트 선택과 면역 반응 조절 전략을 제안하세요
5. GMP 제조 공정, 확장성, 품질 관리 전략을 포함하세요
6. 임상시험 설계 및 규제 전략을 수립하세요

## 중요
- 병원체의 면역 회피 메커니즘과 이에 대한 대응 전략을 포함하세요
- 타겟 인구집단(영유아, 고령자, 면역저하자)에 따른 고려사항을 반영하세요
- 범용 백신(universal vaccine) 또는 다가 백신 전략의 가능성을 검토하세요

JSON 형식으로 응답하세요:
{{
    "platform_selection": "추천 백신 플랫폼 및 선정 근거 (3문장 이상)",
    "antigen_design": "항원 설계 전략 (에피토프, 구조 최적화, 발현 시스템) (3문장 이상)",
    "immunogenicity_prediction": "면역원성 예측 (체액성/세포성 면역, 면역 지속성, 교차 반응성) (3문장 이상)",
    "adjuvant_strategy": "어주번트 선택 및 면역 조절 전략 (Th1/Th2 균형, 점막 면역) (3문장 이상)",
    "manufacturing": "GMP 제조 전략 (공정, 확장성, 품질 관리, 냉장 유통) (3문장 이상)",
    "recommendations": "종합 추천: 임상시험 전략, 규제 고려사항, 후속 연구 방향 (3문장 이상)"
}}
"""


@ToolRegistry.register
class VaccineAgent(BaseAgent):
    """
    백신 플랫폼 선택, 항원 설계, 면역원성 예측, 임상시험 전략 수립 에이전트

    - 표적 병원체 특성에 맞는 최적 백신 플랫폼 선택
    - 항원 설계 및 구조 최적화 (에피토프 선별, 다가 디스플레이)
    - 면역원성 예측 (체액성/세포성 면역, 면역 기억)
    - 어주번트 전략 및 면역 반응 조절
    - GMP 제조 공정 및 임상시험 전략 수립
    """

    agent_name: ClassVar[str] = "Vaccine_Agent"
    description: ClassVar[str] = "백신 플랫폼 선택, 항원 설계, 면역원성 예측, 임상시험 전략 수립"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["vaccine", "antigen_design", "immunogenicity", "clinical_trial", "infectious_disease"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = VaccineInput
    output_schema: ClassVar = VaccineOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """백신 플랫폼 선택, 항원 설계, 면역원성 예측"""
        query = input.query
        logger.info(f"Designing vaccine strategy for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        vaccine_platform = input.parameters.get("vaccine_platform", "")
        target_pathogen = input.parameters.get("target_pathogen", "")

        try:
            # Progress 1: 레퍼런스 데이터 조회
            await self.emit_progress(
                "\U0001f50d 백신 플랫폼 참조 데이터 조회 중...",
                {"phase": "load_reference"},
            )

            platforms = _load_vaccine_platforms()
            relevant = self._find_relevant_platforms(platforms, vaccine_platform, target_pathogen, query)
            reference_text = self._format_reference_data(relevant)

            # 에피토프는 LLM 이 지어내던 값이다. IEDB 에 실험으로 보고된 것만 받아
            # 프롬프트 앞에 넣고 표로 남긴다. 앞 단계에서 고른 단백질이 있으면
            # 그 항원의 에피토프로 좁힌다(Ebola 질문이면 GP 의 것).
            antigens = [f["accession"] for f
                        in collect_protein_facts(previous_results, query,
                                                 list(input.previous_results))[0]
                        if f.get("accession")]
            org_facts = await collect_organism_facts(
                query, list(input.previous_results), previous_results,
                skip_hosts=True, want_epitopes=True, antigen_accessions=antigens,
                extra=[target_pathogen] if target_pathogen else None)

            prompt = self._build_prompt(
                query=query,
                vaccine_platform=vaccine_platform or "not specified",
                target_pathogen=target_pathogen or "not specified",
                previous_results=previous_results,
                reference_text=reference_text,
                organism_block=org_facts["block"],
            )

            # Progress 2: LLM 분석 시작
            await self.emit_progress(
                "\U0001f489 항원 설계 및 면역원성 분석 중...",
                {"phase": "llm_generate", "platforms_count": len(relevant)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = VaccineOutput(
                platform_selection=result_data.get("platform_selection", ""),
                antigen_design=result_data.get("antigen_design", ""),
                immunogenicity_prediction=result_data.get("immunogenicity_prediction", ""),
                adjuvant_strategy=result_data.get("adjuvant_strategy", ""),
                manufacturing=result_data.get("manufacturing", ""),
                recommendations=result_data.get("recommendations", ""),
                # 사용자는 "후보물질 제작"을 기대하는데 이 에이전트는 문헌·LLM 기반
                # 전략만 쓴다. 결과가 실제 설계·예측처럼 읽히지 않게 범위를 밝힌다.
                # IEDB 에피토프를 받았으면 '예측한 것이 아니라 보고된 것을 인용'임을 밝힌다.
                scope_note=self._scope_note(org_facts["epitopes"]),
            )

            # Progress 3: 완료 보고
            await self.emit_progress(
                "\u2705 백신 설계 분석 완료",
                {"phase": "complete", "platforms_referenced": len(relevant)},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(
                    update={"db_facts": org_facts["tables"]}).model_dump(),
                reasoning=self.tr(
                    f"백신 설계 분석 완료: "
                f"플랫폼 선택, 항원 설계, 면역원성 예측, 어주번트 전략, "
                f"제조 공정, 임상시험 전략 포함 "
                f"({len(relevant)}개 플랫폼 레퍼런스 참조)",
                    f"Vaccine design analysis complete: "
                    f"including platform selection, antigen design, immunogenicity prediction, adjuvant strategy, "
                    f"manufacturing process, and clinical trial strategy "
                    f"(referencing {len(relevant)} platform references)",
                ),
                next_suggested_agents=["Diagnostics_Agent", "Recommendation_Agent"],
                metadata={
                    "vaccine_platform": vaccine_platform,
                    "target_pathogen": target_pathogen,
                    "platforms_referenced": len(relevant),
                },
            )

        except Exception as e:
            logger.error(f"Vaccine design analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"백신 설계 분석 실패: {str(e)}",
                    f"Vaccine design analysis failed: {str(e)}",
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

    def _find_relevant_platforms(
        self,
        platforms: list[dict],
        vaccine_platform: str,
        target_pathogen: str,
        query: str,
    ) -> list[dict]:
        """질의와 관련된 백신 플랫폼 필터링"""
        if not platforms:
            return []

        search_terms = []
        if vaccine_platform:
            search_terms.extend(vaccine_platform.lower().split())
        if target_pathogen:
            search_terms.extend(target_pathogen.lower().split())
        # 쿼리에서 영문 키워드 추출
        for word in query.split():
            if word.isascii() and len(word) > 2:
                search_terms.append(word.lower())

        if not search_terms:
            return platforms

        scored = []
        for p in platforms:
            score = 0
            searchable = (
                f"{p.get('name', '')} {p.get('type', '')} "
                f"{p.get('description', '')} "
                f"{' '.join(p.get('examples', []))} "
                f"{' '.join(p.get('advantages', []))} "
                f"{' '.join(p.get('key_technologies', []))}"
            ).lower()
            for term in search_terms:
                if term in searchable:
                    score += 1
            scored.append((score, p))

        scored.sort(key=lambda x: x[0], reverse=True)

        # 매칭된 것이 있으면 상위 항목, 없으면 전체 반환
        matched = [p for s, p in scored if s > 0]
        if matched:
            return matched[:8]
        return platforms

    def _scope_note(self, epitopes: list | None) -> str:
        """이 분석이 하지 않은 것. IEDB 결과 유무에 따라 문구가 달라진다."""
        base_ko = ("이 결과는 문헌과 언어 모델에 기반한 설계 전략입니다. 항원 서열 정렬, "
                   "후보 구조체 서열 생성, 면역원성 수치 계산은 수행하지 않았습니다.")
        base_en = ("This is a literature- and language-model-based design strategy. No antigen "
                   "sequence alignment, candidate construct sequence or computed immunogenicity "
                   "score was produced.")
        if epitopes:
            return self.tr(
                base_ko + " 표에 실린 에피토프는 IEDB 에 실험으로 보고된 것을 인용한 것이며, "
                          "이 분석이 예측한 것이 아닙니다.",
                base_en + " The epitopes in the table are cited from experimental reports in "
                          "IEDB; they were not predicted by this analysis.")
        return self.tr(base_ko + " 에피토프 예측도 수행하지 않았습니다.",
                       base_en + " No epitope prediction was performed either.")

    def _build_prompt(
        self,
        query: str,
        vaccine_platform: str,
        target_pathogen: str,
        previous_results: dict[str, Any],
        reference_text: str,
        organism_block: str = "",
    ) -> str:
        """LLM 프롬프트 구성"""
        return VACCINE_PROMPT.format(
            query=query,
            vaccine_platform=vaccine_platform,
            target_pathogen=target_pathogen,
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
                                # protein_name·organism: 어느 종의 어떤 항원인지 모르면
                                # 백신 설계가 엉뚱한 단백질을 대상으로 삼는다.
                                for k in ("title", "name", "statement", "description",
                                          "finding", "accession", "protein_name",
                                          "organism", "function"):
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
        """백신 플랫폼 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not platforms:
            return "(백신 플랫폼 레퍼런스 없음)"

        parts = []
        for p in platforms:
            examples = ", ".join(p.get("examples", [])[:3])
            advantages = ", ".join(p.get("advantages", [])[:2])
            limitations = ", ".join(p.get("limitations", [])[:2])
            parts.append(
                f"- **{p['name']}** ({p.get('type', '')}): "
                f"{p.get('description', '')[:80]} | "
                f"예시={examples} | "
                f"장점={advantages} | "
                f"한계={limitations}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for vaccine design response")
        return {
            "platform_selection": "",
            "antigen_design": "",
            "immunogenicity_prediction": "",
            "adjuvant_strategy": "",
            "manufacturing": "",
            "recommendations": "",
        }


# CLI 진입점
if __name__ == "__main__":
    VaccineAgent.cli_main()

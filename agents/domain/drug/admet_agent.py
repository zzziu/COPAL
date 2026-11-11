"""ADMET Agent - 약물 후보물질의 ADMET 특성 예측 및 안전성 평가"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import prepend_block
from agents.domain.drug.molecule_facts import collect_molecule_facts, mark_unsourced


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_ADMET_MODELS: list[dict] | None = None


def _load_admet_models() -> list[dict]:
    """admet_models.json 로드 (한 번만 읽고 캐싱)"""
    global _ADMET_MODELS
    if _ADMET_MODELS is not None:
        return _ADMET_MODELS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "drg" / "admet_models.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _ADMET_MODELS = json.load(f)
        logger.info(f"Loaded {len(_ADMET_MODELS)} ADMET models from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load ADMET models: {e}")
        _ADMET_MODELS = []
    return _ADMET_MODELS


# === Input/Output Schemas ===

class ADMETInput(FlexibleModel):
    """ADMET Agent 입력 스키마"""

    query: str = Field(..., description="약물 후보물질 또는 ADMET 분석 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    compound_type: str | None = Field(
        default=None, description="화합물 유형 (small_molecule, peptide, antibody 등)"
    )
    administration_route: str | None = Field(
        default=None, description="투여 경로 (oral, iv, topical, inhalation 등)"
    )


class ADMETOutput(FlexibleModel):
    """ADMET Agent 출력 스키마"""

    # 공개 DB 조회 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회 결과 표"
    )

    absorption: dict[str, Any] = Field(
        default_factory=dict, description="투과성, 용해도, Pgp 기질, 생체이용률"
    )
    distribution: dict[str, Any] = Field(
        default_factory=dict, description="혈장 단백 결합, Vd, BBB 투과, 조직 분포"
    )
    metabolism: dict[str, Any] = Field(
        default_factory=dict, description="CYP 프로파일링, 대사 안정성, 대사체 식별, DDI"
    )
    excretion: dict[str, Any] = Field(
        default_factory=dict, description="클리어런스, 반감기, 신장/간 제거"
    )
    toxicity: dict[str, Any] = Field(
        default_factory=dict, description="hERG, 간독성, 유전독성, off-target 안전성 패널"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )


# === Prompts ===

ADMET_PROMPT = """당신은 약물 ADMET(흡수, 분포, 대사, 배설, 독성) 예측 및 안전성 평가 전문가입니다.
약동학, 약력학, 독성학에 대한 깊은 지식을 보유하고 있으며, in silico ADMET 예측 도구와 규제 가이드라인(ICH, FDA)에 정통합니다.

연구 질문, 이전 분석 결과, 그리고 ADMET 모델 레퍼런스 데이터를 참고하여
약물 후보물질의 ADMET 특성을 예측하고 종합적인 안전성 평가를 수행하세요.

## 연구 질문
{query}

## 화합물 유형
{compound_type}

## 투여 경로
{administration_route}

## 이전 분석 결과
{previous_results}

## ADMET 모델 레퍼런스 데이터
{reference_data}

## 평가 가이드라인
1. 흡수(Absorption): Caco-2 투과성, 용해도, P-gp 기질 여부, 경구 생체이용률을 종합 평가하세요
2. 분포(Distribution): 혈장 단백 결합, 분포 용적, BBB 투과, 조직 분포를 분석하세요
3. 대사(Metabolism): CYP 아형별 억제/대사, 대사 안정성, 약물-약물 상호작용 위험을 평가하세요
4. 배설(Excretion): 클리어런스, 반감기, 주요 제거 경로를 예측하세요
5. 독성(Toxicity): hERG 심독성, 간독성, 유전독성, off-target 독성을 종합 평가하세요

## 중요
- 화합물 유형과 투여 경로에 따라 관련성 높은 ADMET 파라미터를 우선 평가하세요
- 각 예측에 대한 신뢰도와 근거를 명시하세요
- 규제 기관(FDA, EMA, ICH) 가이드라인 기준값을 참조하세요
- 리스크 완화 전략과 최적화 방향을 구체적으로 제시하세요

JSON 형식으로 응답하세요:
{{
    "absorption": {{
        "caco2_permeability": "Caco-2 투과성 예측 및 분류",
        "solubility": "수용해도 예측 (log S)",
        "pgp_substrate": "P-gp 기질 여부 및 efflux 영향",
        "bioavailability": "경구 생체이용률 예측 (%F)",
        "bcs_classification": "BCS 분류 (I-IV)",
        "overview": "흡수 특성 종합 평가 (3문장 이상)"
    }},
    "distribution": {{
        "plasma_protein_binding": "혈장 단백 결합률 예측 (%)",
        "volume_of_distribution": "분포 용적 예측 (L/kg)",
        "bbb_penetration": "BBB 투과성 예측 및 CNS 노출",
        "tissue_distribution": "주요 조직 분포 예측",
        "overview": "분포 특성 종합 평가 (3문장 이상)"
    }},
    "metabolism": {{
        "cyp_profile": "CYP 아형별 억제/기질 프로파일",
        "metabolic_stability": "대사 안정성 (t1/2, CLint)",
        "metabolite_identification": "주요 대사체 및 대사 경로",
        "ddi_risk": "약물-약물 상호작용 위험 평가",
        "overview": "대사 특성 종합 평가 (3문장 이상)"
    }},
    "excretion": {{
        "clearance": "총 클리어런스 예측 (mL/min/kg)",
        "half_life": "반감기 예측 (시간)",
        "elimination_route": "주요 제거 경로 (신장/간/담즙)",
        "renal_clearance": "신장 클리어런스 기여도",
        "overview": "배설 특성 종합 평가 (3문장 이상)"
    }},
    "toxicity": {{
        "herg_inhibition": "hERG 억제 위험 및 심독성 평가",
        "hepatotoxicity": "간독성(DILI) 위험 평가",
        "genotoxicity": "유전독성(Ames, 소핵) 위험 평가",
        "off_target_safety": "off-target 안전성 패널 평가",
        "cardiotoxicity": "다중 이온채널 심독성 종합 평가",
        "overview": "독성 종합 평가 (3문장 이상)"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class ADMETAgent(BaseAgent):
    """
    약물 후보물질의 ADMET 특성 예측 및 안전성 평가 에이전트

    - 흡수(Absorption): Caco-2 투과성, 용해도, P-gp 기질, 생체이용률
    - 분포(Distribution): 혈장 단백 결합, Vd, BBB 투과, 조직 분포
    - 대사(Metabolism): CYP 프로파일링, 대사 안정성, 대사체 식별, DDI
    - 배설(Excretion): 클리어런스, 반감기, 신장/간 제거
    - 독성(Toxicity): hERG, 간독성, 유전독성, off-target 안전성 패널
    """

    agent_name: ClassVar[str] = "ADMET_Agent"
    description: ClassVar[str] = "약물 후보물질의 ADMET 특성을 예측하고 안전성을 평가합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["drug_discovery", "ADMET", "pharmacokinetics", "toxicity", "drug_safety"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = ADMETInput
    output_schema: ClassVar = ADMETOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """ADMET 특성 예측 및 안전성 평가"""
        query = input.query
        logger.info(f"Predicting ADMET properties for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        compound_type = input.parameters.get("compound_type", "small_molecule")
        administration_route = input.parameters.get("administration_route", "oral")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집 중...",
                {"phase": "collect", "sources": sources},
            )

            # ADMET 모델 레퍼런스 로드
            models = _load_admet_models()
            reference_text = self._format_reference_data(models)

            # 구조·물성·승인 현황은 ChEMBL 에서 받아 프롬프트 앞에 넣는다.
            # 생체이용률·혈장단백결합률은 ChEMBL 에 없다 — 블록이 수치 작성을 막고,
            # 그래도 LLM 이 쓰면 아래에서 '확인 안 된 값' 으로 표시한다.
            mol_facts = await collect_molecule_facts(
                list(input.previous_results), previous_results)

            prompt = ADMET_PROMPT.format(
                query=query,
                compound_type=compound_type,
                administration_route=administration_route,
                previous_results=prepend_block(
                    mol_facts["block"], self._format_previous_results(previous_results)),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"ADMET 특성 예측 및 안전성 평가 중... ({len(models)}종 모델 레퍼런스 참조)",
                {"phase": "llm_generate", "models_count": len(models)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            output_data = ADMETOutput(
                absorption=result_data.get("absorption", {}),
                distribution=result_data.get("distribution", {}),
                metabolism=result_data.get("metabolism", {}),
                excretion=result_data.get("excretion", {}),
                toxicity=result_data.get("toxicity", {}),
                recommendations=result_data.get("recommendations", []),
            )

            # 공개 DB 에 없는 수치 칸은 출처가 없다. 지우지 않고 표시만 한다.
            unsourced = []
            for section in (output_data.absorption, output_data.distribution,
                            output_data.excretion):
                unsourced += mark_unsourced(section)

            rec_count = len(output_data.recommendations)
            tox_overview = output_data.toxicity.get("overview", "")[:50]

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"분석 완료: ADMET 5개 카테고리 평가, 추천 사항 {rec_count}건",
                {"phase": "complete", "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(
                    update={"db_facts": mol_facts["tables"]}).model_dump(),
                reasoning=self.tr(
                    f"ADMET 특성 예측 완료: {compound_type} ({administration_route}) "
                f"흡수/분포/대사/배설/독성 종합 평가, "
                f"추천 사항 {rec_count}건",
                    f"ADMET property prediction complete: {compound_type} ({administration_route}) "
                    f"comprehensive absorption/distribution/metabolism/excretion/toxicity assessment, "
                    f"{rec_count} recommendations",
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={
                    "compound_type": compound_type,
                    "administration_route": administration_route,
                    "recommendation_count": rec_count,
                    "models_referenced": len(models),
                    "chembl_id": (mol_facts["molecule"] or {}).get("chembl_id", ""),
                    # 출처 없이 수치가 적힌 칸. 결과 화면·보고서에서 확인용.
                    "unsourced_fields": unsourced,
                },
            )

        except Exception as e:
            logger.error(f"ADMET prediction failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"ADMET 특성 예측 실패: {str(e)}",
                    f"ADMET property prediction failed: {str(e)}",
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

    def _format_reference_data(self, models: list[dict]) -> str:
        """ADMET 모델 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not models:
            return "(ADMET 모델 레퍼런스 없음)"

        parts = []
        for m in models:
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
        logger.warning("JSON parse failed for ADMET prediction response")
        return {
            "absorption": {
                "caco2_permeability": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "solubility": "",
                "pgp_substrate": "",
                "bioavailability": "",
                "bcs_classification": "",
                "overview": "",
            },
            "distribution": {
                "plasma_protein_binding": "",
                "volume_of_distribution": "",
                "bbb_penetration": "",
                "tissue_distribution": "",
                "overview": "",
            },
            "metabolism": {
                "cyp_profile": "",
                "metabolic_stability": "",
                "metabolite_identification": "",
                "ddi_risk": "",
                "overview": "",
            },
            "excretion": {
                "clearance": "",
                "half_life": "",
                "elimination_route": "",
                "renal_clearance": "",
                "overview": "",
            },
            "toxicity": {
                "herg_inhibition": "",
                "hepatotoxicity": "",
                "genotoxicity": "",
                "off_target_safety": "",
                "cardiotoxicity": "",
                "overview": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    ADMETAgent.cli_main()

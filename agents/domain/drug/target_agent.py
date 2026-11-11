"""Target Agent - 약물 타겟 발굴 및 드러거빌리티 평가"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr
from agents.base.protein_facts import (collect_protein_facts, match_accessions,
                                       prepend_facts_block, selection_table)
from agents.domain.drug.chembl_facts import (collect_chembl_facts, generate_with_chembl,
                                             resolve_lookup_target)


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_DRUG_TARGETS: list[dict] | None = None


def _load_drug_targets() -> list[dict]:
    """drug_targets.json 로드 (한 번만 읽고 캐싱)"""
    global _DRUG_TARGETS
    if _DRUG_TARGETS is not None:
        return _DRUG_TARGETS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "drg" / "drug_targets.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _DRUG_TARGETS = json.load(f)
        logger.info(f"Loaded {len(_DRUG_TARGETS)} drug targets from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load drug targets: {e}")
        _DRUG_TARGETS = []
    return _DRUG_TARGETS


# === Input/Output Schemas ===

class TargetInput(FlexibleModel):
    """Target Agent 입력 스키마"""

    query: str = Field(..., description="약물 타겟 발굴 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    disease_indication: str | None = Field(
        default=None, description="질환 적응증 (예: non-small cell lung cancer, rheumatoid arthritis)"
    )
    target_class: str | None = Field(
        default=None, description="타겟 클래스 (kinase, GPCR, ion_channel, nuclear_receptor 등)"
    )


class TargetOutput(FlexibleModel):
    """Target Agent 출력 스키마"""

    # 앞 단계 UniProt 조회에서 고른 질문의 단백질 + Biopython 계산값 (LLM 출력과 별개)
    protein_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="UniProt 조회·Biopython 계산 단백질 사실값"
    )
    # 공개 DB 조회·계산 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회·계산 결과 표"
    )

    target_identification: dict[str, Any] = Field(
        default_factory=dict, description="타겟 유전자/단백질 정보, 발현 프로파일, 질환 연관성"
    )
    druggability_assessment: dict[str, Any] = Field(
        default_factory=dict, description="결합 포켓, 드러거빌리티 스코어, 타겟 tractability"
    )
    validation_strategy: dict[str, Any] = Field(
        default_factory=dict, description="유전학적 검증, 화학적 프로브, 바이오마커"
    )
    competitive_landscape: dict[str, Any] = Field(
        default_factory=dict, description="기존 약물, 임상시험, IP 현황"
    )
    risk_assessment: dict[str, Any] = Field(
        default_factory=dict, description="안전성 시그널, off-target 리스크"
    )
    recommendations: list[str] = Field(
        default_factory=list, description="종합 추천 사항"
    )


# === Prompts ===

TARGET_PROMPT = """당신은 신약 타겟 발굴 및 드러거빌리티 평가 전문가입니다.
키나제, GPCR, 이온 채널, 핵수용체, 프로테아제, PPI, 면역 체크포인트, 표적 단백질 분해 등 다양한 약물 타겟 클래스의 발굴, 검증, 드러거빌리티 평가에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 약물 타겟 레퍼런스 데이터를 참고하여
약물 타겟 발굴 전략을 수립하고 드러거빌리티를 평가하세요.

## 연구 질문
{query}

## 질환 적응증
{disease_indication}

## 타겟 클래스
{target_class}

## 이전 분석 결과
{previous_results}

## 약물 타겟 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 타겟 유전자/단백질 정보, 발현 프로파일, 질환 연관성을 종합 분석하세요
2. 결합 포켓, 드러거빌리티 스코어, tractability를 평가하세요
3. 유전학적 검증, 화학적 프로브, 바이오마커 전략을 수립하세요
4. 기존 약물, 임상시험, 지적재산권 현황을 조사하세요
5. 안전성 시그널 및 off-target 리스크를 분석하세요

## 중요
- 타겟 검증을 위한 다중 증거 기반(genetic, pharmacological, clinical) 접근을 포함하세요
- druggability 평가 시 구조 기반 및 리간드 기반 분석을 모두 고려하세요
- 경쟁 현황 분석에서 차별화 전략과 IP freedom-to-operate를 포함하세요

JSON 형식으로 응답하세요:
{{
    "target_identification": {{
        "target_gene": "타겟 유전자명",
        "target_protein": "타겟 단백질명",
        "uniprot_id": "UniProt ID (알려진 경우)",
        "target_class": "타겟 클래스",
        "biological_function": "생물학적 기능 설명",
        "expression_profile": "조직별 발현 프로파일",
        "disease_association": "질환 연관성 근거",
        "genetic_evidence": "유전학적 근거 (GWAS, LOF, GOF 등)",
        "overview": "타겟 발굴 종합 설명 (3문장 이상)"
    }},
    "druggability_assessment": {{
        "binding_pocket": "결합 포켓 특성 분석",
        "druggability_rationale": "드러거빌리티 판단 근거 (포켓 성질, 선례 약물, 구조 가용성). 점수를 매기지 말고 근거를 서술하라",
        "tractability": "타겟 tractability 평가 (small molecule, antibody, other modality)",
        "structural_data": "이용 가능한 구조 데이터 (PDB, cryo-EM 등)",
        "modality_recommendation": "추천 약물 모달리티 및 근거",
        "chemical_starting_points": "화학적 출발점 (known ligands, fragments, virtual hits)"
    }},
    "validation_strategy": {{
        "genetic_validation": "유전학적 검증 전략 (KO, KD, CRISPR 등)",
        "chemical_probes": "화학적 프로브 전략 및 가용 도구 화합물",
        "biomarker_strategy": "바이오마커 전략 (PD, efficacy, patient selection)",
        "in_vivo_models": "동물 모델 검증 전략",
        "translational_evidence": "중개 연구 근거"
    }},
    "competitive_landscape": {{
        "existing_drugs": "기존 승인 약물 현황",
        "clinical_trials": "진행 중인 임상시험 현황",
        "ip_landscape": "지적재산권 현황 및 freedom-to-operate",
        "differentiation_strategy": "차별화 전략",
        "unmet_need": "미충족 의료 수요"
    }},
    "risk_assessment": {{
        "safety_signals": "안전성 시그널 및 독성 우려",
        "off_target_risk": "off-target 리스크 분석",
        "target_related_toxicity": "타겟 관련 독성 (on-target, off-tumor 등)",
        "mitigation_strategy": "리스크 완화 전략",
        "go_no_go_criteria": "Go/No-Go 판단 기준"
    }},
    "recommendations": [
        "종합 추천 사항 1",
        "종합 추천 사항 2",
        "종합 추천 사항 3"
    ]
}}
"""


@ToolRegistry.register
class TargetAgent(BaseAgent):
    """
    약물 타겟 발굴 및 드러거빌리티 평가 에이전트

    - 타겟 유전자/단백질 식별 및 질환 연관성 분석
    - 드러거빌리티 평가 (결합 포켓, tractability, 모달리티 추천)
    - 타겟 검증 전략 수립 (유전학적, 약리학적, 바이오마커)
    - 경쟁 현황 분석 (기존 약물, 임상시험, IP)
    - 리스크 평가 및 Go/No-Go 판단
    """

    agent_name: ClassVar[str] = "Target_Agent"
    description: ClassVar[str] = "약물 타겟을 발굴하고 드러거빌리티를 평가합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["drug_discovery", "target_identification", "druggability", "target_validation", "competitive_landscape"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = TargetInput
    output_schema: ClassVar = TargetOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """약물 타겟 발굴 및 드러거빌리티 평가"""
        query = input.query
        logger.info(f"Identifying drug target for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        # UniProt 조회값 + Biopython 계산값. 이전 결과 요약은 서열을 버리므로
        # 따로 계산해 프롬프트 앞에 붙이고, 결과에도 LLM 출력과 분리해 남긴다.
        protein_facts, protein_note = collect_protein_facts(
            previous_results, input.query, list(input.previous_results))
        # 질문의 단백질을 고르지 못했으면 그 사유를 결과 화면에 보인다
        db_facts: list[dict] = [] if protein_facts else [
            t for t in [selection_table(protein_note)] if t]
        disease_indication = input.parameters.get("disease_indication", "not specified")
        target_class = input.parameters.get("target_class", "not specified")

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 타겟 발굴 전략 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 약물 타겟 레퍼런스 로드
            targets = _load_drug_targets()
            reference_text = self._format_reference_data(targets)

            prompt = TARGET_PROMPT.format(
                query=query,
                disease_indication=disease_indication,
                target_class=target_class,
                previous_results=prepend_facts_block(
                    protein_facts, self._format_previous_results(previous_results)),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"타겟 발굴 및 드러거빌리티 평가 중... ({len(targets)}종 레퍼런스 참조)",
                {"phase": "llm_generate", "targets_count": len(targets)},
            )

            llm_client = await self.get_llm_client()
            # ChEMBL 은 느려서(4~60초) LLM 과 동시에 조회하고 결과에 별도 표로 붙인다.
            acc, gene, how = await resolve_lookup_target(
                protein_facts, query, list(input.previous_results))
            response, chembl_table = await generate_with_chembl(
                llm_client, prompt, collect_chembl_facts(acc, gene, how))
            if chembl_table:
                db_facts.append(chembl_table)

            result_data = self._parse_json_response(response)

            output_data = TargetOutput(
                target_identification=result_data.get("target_identification", {}),
                druggability_assessment=result_data.get("druggability_assessment", {}),
                validation_strategy=result_data.get("validation_strategy", {}),
                competitive_landscape=result_data.get("competitive_landscape", {}),
                risk_assessment=result_data.get("risk_assessment", {}),
                recommendations=result_data.get("recommendations", []),
            )

            # UniProt ID 는 LLM 이 지어내던 칸이다. 앞 단계에서 실제로 조회한
            # 단백질이 있으면 그 accession 으로 맞추고, 조회 목록에 없는 ID 는
            # 근거가 없으므로 비운다. 조회 결과가 없으면(Sequence_Agent 미실행)
            # 손대지 않는다 — 그 경우의 처리는 별도 단계에서 다룬다.
            # 같은 유전자명으로 여러 생물종이 조회됐으면(사람 EGFR + 쥐 Egfr)
            # 하나로 정할 수 없으므로, LLM 이 그중 하나를 골랐으면 두고 아니면 비운다.
            if protein_facts:
                tid = output_data.target_identification
                fetched = {f["accession"] for f in protein_facts}
                candidates = (match_accessions(protein_facts, tid.get("target_gene"))
                              or match_accessions(protein_facts, tid.get("target_protein")))
                current = tid.get("uniprot_id")
                if len(candidates) == 1:
                    tid["uniprot_id"] = candidates[0]
                elif candidates:
                    if current not in candidates:
                        tid["uniprot_id"] = ""
                elif current not in fetched:
                    tid["uniprot_id"] = ""
                if tid.get("uniprot_id"):
                    tid["uniprot_id_status"] = "verified"
                    tid["uniprot_id_source"] = tr("앞 단계 UniProt 조회", "previous UniProt lookup")
            else:
                # 앞 단계 조회가 없으면, LLM 호출 전에 유전자명으로 조회한 accession 과
                # 대조한다. 같은 유전자를 가리킬 때만 맞추고, 아니면 미확인으로 표시한다.
                tid = output_data.target_identification
                llm_gene = tid.get("target_gene")
                same_gene = isinstance(llm_gene, str) and gene and llm_gene.strip().upper() == gene.upper()
                if acc and (same_gene or tid.get("uniprot_id") == acc):
                    tid["uniprot_id"] = acc
                    tid["uniprot_id_status"] = "verified"
                    tid["uniprot_id_source"] = how
                elif tid.get("uniprot_id"):
                    tid["uniprot_id_status"] = "unverified"
                    tid["uniprot_id_source"] = tr("LLM 작성 (미확인)", "written by LLM (unverified)")

            target_gene = output_data.target_identification.get("target_gene", "unknown")
            rec_count = len(output_data.recommendations)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"분석 완료: {target_gene} 타겟 발굴, 추천 사항 {rec_count}건",
                {"phase": "complete", "target_gene": target_gene, "recommendation_count": rec_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(update={"protein_facts": protein_facts,
                                                    "db_facts": db_facts}).model_dump(),
                reasoning=self.tr(
                    f"약물 타겟 발굴 및 드러거빌리티 평가 완료: {target_gene} "
                f"(드러거빌리티 평가, 검증 전략, 경쟁 현황 분석 포함, "
                f"추천 사항 {rec_count}건)",
                    f"Drug target discovery and druggability assessment complete: {target_gene} "
                    f"(including druggability assessment, validation strategy, competitive landscape analysis, "
                    f"{rec_count} recommendations)",
                ),
                next_suggested_agents=["Compound_Agent", "Docking_Agent"],
                metadata={
                    "disease_indication": disease_indication,
                    "target_class": target_class,
                    "recommendation_count": rec_count,
                    "targets_referenced": len(targets),
                },
            )

        except Exception as e:
            logger.error(f"Drug target identification failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"약물 타겟 발굴 실패: {str(e)}",
                    f"Drug target discovery failed: {str(e)}",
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

    def _format_reference_data(self, targets: list[dict]) -> str:
        """약물 타겟 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not targets:
            return "(약물 타겟 레퍼런스 없음)"

        parts = []
        for t in targets:
            platforms = ", ".join(t.get("platforms", [])[:3])
            metrics = ", ".join(t.get("key_metrics", [])[:3])
            advantages = ", ".join(t.get("advantages", [])[:2])
            parts.append(
                f"- **{t['name']}** ({t['category']}): "
                f"{t.get('description', '')[:80]} | "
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
        logger.warning("JSON parse failed for drug target identification response")
        return {
            "target_identification": {
                "target_gene": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "target_protein": "",
                "uniprot_id": "",
                "target_class": "",
                "biological_function": "",
                "expression_profile": "",
                "disease_association": "",
                "genetic_evidence": "",
                "overview": "",
            },
            "druggability_assessment": {
                "binding_pocket": "",
                "druggability_rationale": "",
                "tractability": "",
                "structural_data": "",
                "modality_recommendation": "",
                "chemical_starting_points": "",
            },
            "validation_strategy": {
                "genetic_validation": "",
                "chemical_probes": "",
                "biomarker_strategy": "",
                "in_vivo_models": "",
                "translational_evidence": "",
            },
            "competitive_landscape": {
                "existing_drugs": "",
                "clinical_trials": "",
                "ip_landscape": "",
                "differentiation_strategy": "",
                "unmet_need": "",
            },
            "risk_assessment": {
                "safety_signals": "",
                "off_target_risk": "",
                "target_related_toxicity": "",
                "mitigation_strategy": "",
                "go_no_go_criteria": "",
            },
            "recommendations": [],
        }


# CLI 진입점
if __name__ == "__main__":
    TargetAgent.cli_main()

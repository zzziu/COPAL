"""Metabolism Agent - 대사 경로 분석, 플럭스 모델링 전략, 대사체 프로파일링 실험 설계"""
import json
import re
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.db_lookups import PublicLookupClient, values_to_redact, verify_key_enzymes
from agents.base.fact_common import db_fact_table, redact_values, tr


# KEGG 경로 ID 는 출력에 쓰지 않는다 (2026-11-03).
# 참조 데이터에는 15개 경로의 진짜 ID 가 있지만 KEGG 전체는 사람 경로만 372개다.
# 참조 밖을 물으면 LLM 이 기억에서 꺼내는데, 실측에서 6개 중 2개가 존재하지 않는
# 번호였고(hsa00274·hsa00481), 실재하는 번호가 엉뚱한 경로에 붙기도 했다
# (레티놀 대사에 hsa00400 = 페닐알라닌·티로신·트립토판 생합성).
# 경로명은 산문으로 읽혀 전문가가 틀린 것을 알아보지만, ID 는 DB 키라서
# 조회 결과처럼 보인다. 확인할 수단이 없으므로 ID 는 전부 지우고 경로명만 남긴다.
# 참조 데이터를 프롬프트에 넣을 때는 ID 를 그대로 둔다 — 경로를 정확히 고르게 돕는다.
_KEGG_ONE = r"(?:path:)?(?:hsa|mmu|rno|map|ko)\s?\d{5}"
# ID 와 **그에 붙은 구분자·공백까지** 한 번에 먹는다. 괄호 안이 ID 목록뿐이면 괄호째.
# 앞뒤 공백은 가로 공백만 본다 — \s 를 쓰면 줄바꿈과 들여쓰기가 함께 사라진다.
_KEGG_SPAN = re.compile(
    rf"([^\S\n]*)(?:[:,;/]?[^\S\n]*"
    rf"(?:[(\[]\s*{_KEGG_ONE}(?:\s*[,;/]\s*{_KEGG_ONE})*\s*[)\]]|\b{_KEGG_ONE}\b)"
    rf"(?:[^\S\n]*[,;/])?)([^\S\n]*)",
    re.I)
_BOUNDARY_BEFORE = " \t\n([{\"'"
_BOUNDARY_AFTER = " \t\n).,;:!?]}\"'"


def _join_after_removal(m: re.Match) -> str:
    """지운 자리에 공백을 하나 남길지 정한다.

    **뒤쪽에 공백이 있었을 때만** 남긴다. 앞쪽에만 있었다면 그 공백은 지워진
    것(괄호 등)을 떼어 놓으려고 있던 것이라 함께 사라져야 한다 —
    "해당과정 (hsa00010)은" 은 "해당과정은" 이지 "해당과정 은" 이 아니다.
    양옆 글자만 보고 정하면 이 구분이 안 된다.
    """
    trailing_ws = m.group(2)
    if not trailing_ws:
        return ""
    s, i, j = m.string, m.start(), m.end()
    before = s[i - 1] if i else ""
    after = s[j] if j < len(s) else ""
    if before and after and before not in _BOUNDARY_BEFORE and after not in _BOUNDARY_AFTER:
        return " "
    return ""


def strip_kegg_ids(obj: Any) -> Any:
    """출력에서 KEGG 경로 ID 를 지운다. 괄호 안이 ID 뿐이면 괄호째 지운다.

    **지운 자리 주변만 손본다.** 처음 판은 공백 정리를 문자열 전체에 돌려
    ID 와 무관한 문단 구분(\\n\\n)을 뭉갰고, 두 번째 판은 그걸 고쳤지만 ID 가
    하나라도 있으면 여전히 전체를 훑어 목록 들여쓰기(2칸→1칸)와 맨 앞 불릿,
    원래 있던 빈 괄호, "3 : 1" 의 간격까지 건드렸다 (2026-11-03 리뷰 2회).
    이제 정규식 하나가 ID 와 거기 붙은 구분자만 먹고, 남길 공백은
    양옆 글자를 보고 정한다. 그 밖의 문자는 어떤 경우에도 바뀌지 않는다.
    """
    if isinstance(obj, dict):
        return {k: strip_kegg_ids(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [strip_kegg_ids(v) for v in obj]
    if isinstance(obj, str):
        return _KEGG_SPAN.sub(_join_after_removal, obj)
    return obj


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_METABOLIC_PATHWAYS: list[dict] | None = None

def _load_metabolic_pathways() -> list[dict]:
    """metabolic_pathways.json 로드 (한 번만 읽고 캐싱)"""
    global _METABOLIC_PATHWAYS
    if _METABOLIC_PATHWAYS is not None:
        return _METABOLIC_PATHWAYS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "age" / "metabolic_pathways.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _METABOLIC_PATHWAYS = json.load(f)
        logger.info(f"Loaded {len(_METABOLIC_PATHWAYS)} metabolic pathways from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load metabolic pathways: {e}")
        _METABOLIC_PATHWAYS = []
    return _METABOLIC_PATHWAYS


# === Input/Output Schemas ===

class MetabolismInput(FlexibleModel):
    """Metabolism Agent 입력 스키마"""

    query: str = Field(..., description="대사 분석 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class MetabolismOutput(FlexibleModel):
    """Metabolism Agent 출력 스키마"""

    # 공개 DB 조회·계산 결과 표 ({title, source, rows, note}) — LLM 출력과 별개
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="공개 DB 조회·계산 결과 표"
    )

    pathway_analysis: dict[str, Any] = Field(
        default_factory=dict, description="대사 경로 분석 결과"
    )
    key_enzymes: list[dict[str, Any]] = Field(
        default_factory=list, description="핵심 효소 목록"
    )
    metabolite_profile: dict[str, Any] = Field(
        default_factory=dict, description="대사체 프로파일"
    )
    flux_strategy: dict[str, Any] = Field(
        default_factory=dict, description="플럭스 분석 전략"
    )
    experimental_design: dict[str, Any] = Field(
        default_factory=dict, description="대사체 프로파일링 실험 설계"
    )


# === Prompts ===

METABOLISM_ANALYSIS_PROMPT = """당신은 대사 생화학 및 대사체학(metabolomics) 전문가입니다.
대사 경로 분석, 효소 동역학, 플럭스 분석(MFA/FBA), 대사체 프로파일링에 대한 깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 대사 경로 레퍼런스 데이터를 참고하여
대사 경로 매핑, 핵심 효소 분석, 대사체 프로파일링 전략 및 플럭스 분석 접근법을 제안하세요.

## 연구 질문
{query}

## 이전 분석 결과
{previous_results}

## 대사 경로 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 관련 대사 경로를 식별하세요 (해당 유전자/단백질이 관여하는 경로)
2. 핵심 효소 및 조절 기전을 분석하세요 (알로스테릭 조절, 전사 조절 등)
3. 대사체 프로파일링 전략을 제안하세요 (LC-MS, GC-MS, NMR 등 적합한 플랫폼)
4. 플럭스 분석 접근법을 설계하세요 (13C-MFA, FBA, kinetic modeling)
5. 대사 리프로그래밍과 질병/노화 연관성을 포함하세요
6. 치료 표적으로서의 대사 효소 가능성을 평가하세요

## 중요
- 효소 EC 번호를 포함하세요. KEGG 경로는 ID(hsa00010 같은 번호)가 아니라 경로명으로 쓰세요
- 실험 설계는 실제 수행 가능한 수준의 구체성을 갖추세요
- 노화-대사 연관성 (NAD+ 감소, 미토콘드리아 기능 저하 등)을 반드시 고려하세요

JSON 형식으로 응답하세요:
{{
    "pathway_analysis": {{
        "primary_pathway": "주요 관련 대사 경로명",
        "category": "대사 경로 카테고리 (Central Carbon/Lipid/Amino Acid 등)",
        "overview": "대사 경로에 대한 종합 설명 (3문장 이상)",
        "connected_pathways": ["연결된 대사 경로 목록"],
        "regulation_summary": "주요 조절 메커니즘 요약",
        "aging_metabolic_changes": "노화에 따른 대사 변화"
    }},
    "key_enzymes": [
        {{
            "enzyme_name": "효소명",
            "ec_number": "EC 번호",
            "gene_name": "코딩 유전자명",
            "reaction": "촉매 반응",
            "regulation": "조절 메커니즘 (알로스테릭/전사/PTM)",
            "therapeutic_potential": "치료 표적 가능성",
            "inhibitors_activators": "알려진 저해제/활성제"
        }}
    ],
    "metabolite_profile": {{
        "key_metabolites": ["핵심 대사체 목록"],
        "biomarker_candidates": ["바이오마커 후보 대사체"],
        "altered_in_aging": ["노화에서 변화하는 대사체"],
        "altered_in_disease": ["질병에서 변화하는 대사체"],
        "detection_methods": {{
            "LC-MS": "LC-MS 적용 대사체 및 조건",
            "GC-MS": "GC-MS 적용 대사체 및 조건",
            "NMR": "NMR 적용 대사체 및 조건"
        }}
    }},
    "flux_strategy": {{
        "recommended_approach": "권장 플럭스 분석 방법 (13C-MFA/FBA/kinetic)",
        "tracer_design": "동위원소 추적자 설계 (예: [U-13C6]glucose)",
        "model_description": "대사 네트워크 모델 설명",
        "software_tools": ["분석 소프트웨어 목록 (INCA, COBRA 등)"],
        "expected_insights": "플럭스 분석으로 얻을 수 있는 인사이트",
        "experimental_conditions": "실험 조건 (steady-state/dynamic)"
    }},
    "experimental_design": {{
        "study_type": "연구 유형 (targeted/untargeted metabolomics)",
        "platform": "분석 플랫폼 (LC-MS/MS, GC-MS, NMR 등)",
        "sample_preparation": "시료 전처리 방법",
        "analytical_method": "분석 방법 상세",
        "data_analysis": "데이터 분석 파이프라인",
        "quality_control": "품질관리 방안 (QC samples, IS 등)",
        "expected_timeline": "예상 소요 기간"
    }}
}}
"""


@ToolRegistry.register
class MetabolismAgent(BaseAgent):
    """
    대사 경로 분석, 플럭스 모델링 전략, 대사체 프로파일링 실험 설계를 수행하는 에이전트

    - 대사 경로 식별 및 매핑 (KEGG 기반)
    - 핵심 효소 및 조절 기전 분석
    - 대사체 프로파일링 전략 (LC-MS, GC-MS, NMR)
    - 플럭스 분석 접근법 (13C-MFA, FBA)
    - 대사 리프로그래밍 및 노화/질병 연관성
    - 치료 표적으로서의 대사 효소 평가
    """

    agent_name: ClassVar[str] = "Metabolism_Agent"
    description: ClassVar[str] = "대사 경로 분석, 플럭스 모델링 전략, 대사체 프로파일링 실험 설계를 제안합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["metabolism", "metabolic_pathway", "flux_analysis", "metabolomics"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = MetabolismInput
    output_schema: ClassVar = MetabolismOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """대사 경로 분석 및 대사체 프로파일링 전략 수립"""
        query = input.query
        logger.info(f"Analyzing metabolic pathways for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, 대사 경로 분석 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # 대사 경로 레퍼런스 로드
            pathways = _load_metabolic_pathways()
            reference_text = self._format_reference_data(pathways)

            prompt = METABOLISM_ANALYSIS_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"대사 경로 {len(pathways)}종 레퍼런스 참조, LLM 기반 대사 경로 분석 중...",
                {"phase": "llm_generate", "pathways_count": len(pathways)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)
            # 참조 데이터가 프롬프트에 ID 를 주므로 서술에 베껴 쓸 수 있다
            result_data = strip_kegg_ids(result_data)
            # EC 번호: 유전자명으로 UniProt 에서 확정, 없으면 ExPASy 에서 존재 확인.
            # 근거가 없는 번호는 지운다 (사람 기준 조회).
            enzymes = result_data.get("key_enzymes")
            async with PublicLookupClient() as lookup:
                ec_rows = await verify_key_enzymes(enzymes if isinstance(enzymes, list) else [], lookup)
            # 지운 EC 번호가 경로 설명 등 서술 칸에 남지 않게 한다
            gone = values_to_redact(ec_rows)
            for key in [k for k in result_data if k != "key_enzymes"]:
                result_data[key] = redact_values(result_data[key], gone)
            db_facts = [db_fact_table(
                tr("효소 EC 번호 확인", "Enzyme EC number check"),
                tr("UniProt (사람, Swiss-Prot) · ExPASy ENZYME", "UniProt (human, Swiss-Prot) · ExPASy ENZYME"),
                ec_rows,
                tr("유전자명이 있으면 UniProt 의 EC 로 교정, 없으면 ExPASy 에서 존재 확인, 근거 없는 번호는 삭제",
                   "corrected to UniProt's EC when a gene is given, otherwise checked in ExPASy; "
                   "unsupported numbers removed"))] if ec_rows else []

            output_data = MetabolismOutput(
                pathway_analysis=result_data.get("pathway_analysis", {}),
                key_enzymes=result_data.get("key_enzymes", []),
                metabolite_profile=result_data.get("metabolite_profile", {}),
                flux_strategy=result_data.get("flux_strategy", {}),
                experimental_design=result_data.get("experimental_design", {}),
            )

            pathway_name = output_data.pathway_analysis.get("primary_pathway", "unknown")
            enzyme_count = len(output_data.key_enzymes)

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"대사 경로 분석 완료: {pathway_name}, 핵심 효소 {enzyme_count}개 분석",
                {"phase": "complete", "pathway": pathway_name, "enzyme_count": enzyme_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_copy(update={"db_facts": db_facts}).model_dump(),
                reasoning=self.tr(
                    f"대사 경로 분석 완료: {pathway_name} "
                f"(핵심 효소 {enzyme_count}개 분석, "
                f"대사체 프로파일링 전략 수립 완료)",
                    f"Metabolic pathway analysis complete: {pathway_name} "
                    f"({enzyme_count} key enzymes analyzed, "
                    f"metabolomic profiling strategy established)",
                ),
                next_suggested_agents=["Recommendation_Agent", "Protocol_Agent"],
                metadata={
                    "pathway": pathway_name,
                    "enzyme_count": enzyme_count,
                    "pathways_referenced": len(pathways),
                },
            )

        except Exception as e:
            logger.error(f"Metabolism analysis failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"대사 경로 분석 실패: {str(e)}",
                    f"Metabolic pathway analysis failed: {str(e)}",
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

    def _format_reference_data(self, pathways: list[dict]) -> str:
        """대사 경로 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not pathways:
            return "(대사 경로 레퍼런스 없음)"

        parts = []
        for p in pathways:
            enzymes = ", ".join(p.get("key_enzymes", [])[:4])
            metabolites = ", ".join(p.get("key_metabolites", [])[:4])
            targets = ", ".join(p.get("therapeutic_targets", [])[:3])
            parts.append(
                f"- **{p['pathway_name']}** ({p.get('kegg_id', 'N/A')}, {p.get('category', 'N/A')}): "
                f"효소={enzymes} | 대사체={metabolites} | "
                f"노화연관={p.get('aging_connection', 'N/A')[:80]} | "
                f"치료표적={targets}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for metabolism analysis response")
        return {
            "pathway_analysis": {
                "primary_pathway": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "category": "",
                "overview": "",
                "connected_pathways": [],
                "regulation_summary": "",
                "aging_metabolic_changes": "",
            },
            "key_enzymes": [],
            "metabolite_profile": {
                "key_metabolites": [],
                "biomarker_candidates": [],
                "altered_in_aging": [],
                "altered_in_disease": [],
                "detection_methods": {
                    "LC-MS": "",
                    "GC-MS": "",
                    "NMR": "",
                },
            },
            "flux_strategy": {
                "recommended_approach": "",
                "tracer_design": "",
                "model_description": "",
                "software_tools": [],
                "expected_insights": "",
                "experimental_conditions": "",
            },
            "experimental_design": {
                "study_type": "",
                "platform": "",
                "sample_preparation": "",
                "analytical_method": "",
                "data_analysis": "",
                "quality_control": "",
                "expected_timeline": "",
            },
        }


# CLI 진입점
if __name__ == "__main__":
    MetabolismAgent.cli_main()

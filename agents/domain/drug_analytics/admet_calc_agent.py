"""ADMET Calc Agent — RDKit 기반 경험적 ADMET 계산

양자 경로는 없다. QAE 약동학 확률구간 시연은 2026-11-03 에 제거했다 —
SMILES 글자 코드의 합을 시드로 써서 분자 성질과 무관한 값이었다
(tests/test_quantum_circuit_diagrams.py T05 가 되살아나지 않는 것을 고정한다).

계산 흐름:
  1. 입력 SMILES 수집 (이전 에이전트 결과 또는 query 파싱)
  2. RDKit Descriptors 계산 (지연 import, 미설치 시 status=partial)
     MW, MolLogP, NumHDonors, NumHAcceptors, TPSA, NumRotatableBonds
  3. Lipinski Ro5 / Ro3 판정, rule_violations 목록
  4. 경험적 용해도·투과성·경구생체이용률 예측 (간단 규칙)
  5. 결과 반환

partial-on-empty: SMILES 없음 → status="partial"
실제 예외 → status="error"
"""
from __future__ import annotations

import json
import re
from typing import Any, ClassVar

from loguru import logger
from agents.base.fact_common import tr
from pydantic import Field

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry
from agents.base.schemas import FlexibleModel
from agents.base.entity_utils import extract_search_terms


# ---------------------------------------------------------------------------
# 입출력 서브모델
# ---------------------------------------------------------------------------

class ADMETDescriptors(FlexibleModel):
    """단일 화합물 ADMET descriptor 및 규칙 판정 결과"""

    smiles: str = Field("", description="입력 SMILES")
    mw: float | None = Field(None, description="분자량 (Da)")
    mol_log_p: float | None = Field(None, description="MolLogP (친유성)")
    num_hdonors: int | None = Field(None, description="H-bond donor 수")
    num_hacceptors: int | None = Field(None, description="H-bond acceptor 수")
    tpsa: float | None = Field(None, description="TPSA (Å²)")
    num_rotatable_bonds: int | None = Field(None, description="회전 가능 결합 수")
    # 판정
    ro5_pass: bool = Field(False, description="Lipinski Ro5 통과 여부")
    ro3_pass: bool = Field(False, description="Ro3(fragment) 통과 여부")
    rule_violations: list[str] = Field(default_factory=list, description="위반 규칙 목록")
    # 경험적 예측
    solubility_class: str = Field("", description="용해도 등급 (Low/Moderate/High)")
    permeability_class: str = Field("", description="투과성 등급 (Low/Moderate/High)")
    oral_bioavailability_pred: str = Field("", description="경구생체이용률 예측")


class ADMETCalcInput(FlexibleModel):
    """ADMET Calc Agent 입력 스키마"""

    query: str = Field(..., description="SMILES 문자열 또는 화합물 질문")
    context: dict[str, Any] = Field(default_factory=dict, description="이전 분석 결과 컨텍스트")


class ADMETCalcOutput(FlexibleModel):
    """ADMET Calc Agent 출력 스키마"""

    admet_table: list[ADMETDescriptors] = Field(
        default_factory=list, description="화합물별 ADMET descriptor 결과 테이블"
    )
    rule_violations_summary: dict[str, int] = Field(
        default_factory=dict, description="규칙별 위반 화합물 수"
    )
    oral_bioavailability_pred: str = Field(
        "", description="대표 화합물 경구생체이용률 예측 요약"
    )
    compounds_analyzed: int = Field(0, description="분석된 화합물 수")
    compounds_passed_ro5: int = Field(0, description="Ro5 통과 화합물 수")


# ---------------------------------------------------------------------------
# 헬퍼: RDKit 계산 (지연 import)
# ---------------------------------------------------------------------------

def _compute_descriptors(smiles: str) -> dict[str, Any] | None:
    """RDKit로 단일 SMILES의 descriptor 계산. 미설치 시 None 반환."""
    try:
        from rdkit import Chem  # noqa: PLC0415
        from rdkit.Chem import Descriptors, rdMolDescriptors  # noqa: PLC0415
    except ImportError:
        return None

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return {}  # 유효하지 않은 SMILES → 빈 dict

    mw = Descriptors.MolWt(mol)
    log_p = Descriptors.MolLogP(mol)
    hd = rdMolDescriptors.CalcNumHBD(mol)
    ha = rdMolDescriptors.CalcNumHBA(mol)
    tpsa = Descriptors.TPSA(mol)
    rot = rdMolDescriptors.CalcNumRotatableBonds(mol)

    return {
        "mw": mw,
        "mol_log_p": log_p,
        "num_hdonors": hd,
        "num_hacceptors": ha,
        "tpsa": tpsa,
        "num_rotatable_bonds": rot,
    }


def _check_ro5(d: dict[str, Any]) -> tuple[bool, list[str]]:
    """Lipinski Rule of Five 판정. (위반 0~1건 → pass)"""
    violations: list[str] = []
    if d.get("mw") is not None and d["mw"] > 500:
        violations.append("MW > 500 Da")
    if d.get("mol_log_p") is not None and d["mol_log_p"] > 5:
        violations.append("LogP > 5")
    if d.get("num_hdonors") is not None and d["num_hdonors"] > 5:
        violations.append("HBD > 5")
    if d.get("num_hacceptors") is not None and d["num_hacceptors"] > 10:
        violations.append("HBA > 10")
    # Ro5: 위반 ≤ 1이면 통과
    return len(violations) <= 1, violations


def _check_ro3(d: dict[str, Any]) -> bool:
    """Rule of Three (fragment-like). MW≤300, LogP≤3, HBD≤3, HBA≤3."""
    mw = d.get("mw")
    lp = d.get("mol_log_p")
    hd = d.get("num_hdonors")
    ha = d.get("num_hacceptors")
    if None in (mw, lp, hd, ha):
        return False
    return mw <= 300 and lp <= 3 and hd <= 3 and ha <= 3  # type: ignore[operator]


def _predict_solubility(d: dict[str, Any]) -> str:
    """경험적 용해도 등급 (Delaney-inspired 간단 규칙)."""
    lp = d.get("mol_log_p")
    mw = d.get("mw")
    tpsa = d.get("tpsa")
    if None in (lp, mw, tpsa):
        return "Unknown"
    # 친유성 낮고 TPSA 높으면 수용성 높음
    if lp < 1 and tpsa > 80:  # type: ignore[operator]
        return "High"
    if lp > 4 or tpsa < 20:  # type: ignore[operator]
        return "Low"
    return "Moderate"


def _predict_permeability(d: dict[str, Any]) -> str:
    """경험적 Caco-2 투과성 등급 (TPSA + LogP 기반)."""
    lp = d.get("mol_log_p")
    tpsa = d.get("tpsa")
    rot = d.get("num_rotatable_bonds")
    if None in (lp, tpsa, rot):
        return "Unknown"
    # 친유성 적당하고 TPSA 낮으면 투과 용이
    if tpsa < 60 and 0 <= lp <= 5 and rot <= 10:  # type: ignore[operator]
        return "High"
    if tpsa > 120 or lp < 0 or lp > 6:  # type: ignore[operator]
        return "Low"
    return "Moderate"


def _predict_oral_ba(d: dict[str, Any], ro5_pass: bool) -> str:
    """경구생체이용률 간단 예측."""
    sol = _predict_solubility(d)
    perm = _predict_permeability(d)
    if ro5_pass and sol in ("Moderate", "High") and perm in ("Moderate", "High"):
        return tr("Good (Ro5 통과, 적절한 용해도·투과성)",
                  "Good (passes Ro5; adequate solubility and permeability)")
    if not ro5_pass:
        return tr("Poor (Ro5 위반, 경구투여 불리)",
                  "Poor (violates Ro5; unfavourable for oral dosing)")
    if sol == "Low":
        return tr("Limited (낮은 용해도로 흡수 제한 가능)",
                  "Limited (low solubility may restrict absorption)")
    if perm == "Low":
        return tr("Limited (낮은 투과성으로 흡수 제한 가능)",
                  "Limited (low permeability may restrict absorption)")
    return "Moderate"


# ---------------------------------------------------------------------------
# 헬퍼: SMILES 수집
# ---------------------------------------------------------------------------

# SMILES 패턴: 탄소·원소·고리 기호 포함 6자 이상
_SMILES_RE = re.compile(r'[A-Za-z0-9@+\-\[\]()=#$%./\\]{6,}')


def _extract_smiles_from_text(text: str) -> list[str]:
    """텍스트(query 또는 result 필드)에서 SMILES 후보 추출."""
    candidates = _SMILES_RE.findall(text)
    # 순수 영어 단어 제거 (SMILES는 보통 특수문자 포함)
    filtered = [c for c in candidates if any(ch in c for ch in "()=#[]+-@./\\")]
    return list(dict.fromkeys(filtered))  # 순서 유지 중복 제거


def _collect_smiles(input: AgentInput) -> list[str]:
    """
    SMILES 수집 우선순위:
    1. input.parameters["smiles"] (리스트 또는 문자열)
    2. 이전 결과(MolScreen_Agent)의 SMILES 필드 (MolDock 키는 ver.2 재도입 대비로 남김)
    3. query 텍스트에서 SMILES 패턴 추출
    """
    smiles_list: list[str] = []
    seen: set[str] = set()

    def _add(s: str) -> None:
        s = s.strip()
        if s and s not in seen:
            seen.add(s)
            smiles_list.append(s)

    # 1. 명시적 파라미터
    param_smi = input.parameters.get("smiles")
    if param_smi:
        if isinstance(param_smi, list):
            for s in param_smi:
                if isinstance(s, str):
                    _add(s)
        elif isinstance(param_smi, str):
            _add(param_smi)

    # 2. 이전 에이전트 결과에서 SMILES 필드 탐색
    _SMILES_DIRECT_FIELDS = (
        "smiles", "canonical_smiles", "docked_smiles", "ligand_smiles",
        "top_compound",  # MolDock_Agent 단일 최고 후보
    )
    _SMILES_LIST_KEYS = (
        # MolScreen_Agent: ranked_compounds[].smiles
        "ranked_compounds",
        # MolDock_Agent: binding_scores[].smiles
        "binding_scores",
        # 기타 가능한 키
        "smiles_list", "actives", "top_compounds", "compounds",
        "quantum_selection",  # MolScreen quantum 선별 결과 (SMILES 문자열 리스트)
    )
    _SMILES_ITEM_FIELDS = ("smiles", "canonical_smiles", "docked_smiles", "ligand_smiles")
    for prev in input.previous_results:
        result = getattr(prev, "result", None)
        if not isinstance(result, dict):
            continue
        # 직접 문자열 필드
        for field in _SMILES_DIRECT_FIELDS:
            val = result.get(field)
            if val and isinstance(val, str):
                _add(val)
        # 리스트 필드
        for key in _SMILES_LIST_KEYS:
            lst = result.get(key)
            if isinstance(lst, list):
                for item in lst:
                    if isinstance(item, str):
                        _add(item)
                    elif isinstance(item, dict):
                        for field in _SMILES_ITEM_FIELDS:
                            v = item.get(field)
                            if v and isinstance(v, str):
                                _add(v)

    # 3. query 텍스트 패턴 추출
    for s in _extract_smiles_from_text(input.query):
        _add(s)

    return smiles_list



# ---------------------------------------------------------------------------
# 에이전트 본체
# ---------------------------------------------------------------------------

@ToolRegistry.register
class ADMETCalcAgent(BaseAgent):
    """
    RDKit 기반 경험적 ADMET 계산 에이전트 (계산 분석 레이어 4단계)

    - MW, MolLogP, HBD, HBA, TPSA, NumRotatableBonds 계산
    - Lipinski Ro5 / Ro3 판정 및 rule_violations 목록
    - 경험적 용해도·투과성·경구생체이용률 예측 (간단 규칙 기반)
    - RDKit 미설치 → status=partial, SMILES 없음 → status=partial
    """

    agent_name: ClassVar[str] = "ADMET_Calc_Agent"
    description: ClassVar[str] = (
        "RDKit 기반 ADMET 계산 에이전트: MW/LogP/TPSA 등 물성 계산, "
        "Lipinski Ro5/Ro3 판정, 경험적 용해도·투과성·경구생체이용률 예측"
    )
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = [
        "admet",
        "lipinski",
        "ro5",
        "drug_discovery",
        "cheminformatics",
    ]
    llm_model_type: ClassVar = None  # 순수 계산 에이전트

    input_schema: ClassVar = ADMETCalcInput
    output_schema: ClassVar = ADMETCalcOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """ADMET 계산 실행"""
        query = input.query
        logger.info(f"ADMETCalcAgent: run() called, query={query[:60]}...")

        # ----------------------------------------------------------------
        # Progress 1: SMILES 수집
        # ----------------------------------------------------------------
        smiles_list = _collect_smiles(input)
        previous_results = self._collect_previous_results(input)
        sources = list(previous_results.keys())

        await self.emit_progress(
            f"SMILES {len(smiles_list)}개 수집 (이전 결과 {len(sources)}개), ADMET 계산 준비 중…",
            {"phase": "fetch", "smiles_count": len(smiles_list), "sources": sources},
        )

        if not smiles_list:
            await self.emit_progress(
                "입력 SMILES 없음 — MolScreen 결과 또는 직접 SMILES 제공 필요",
                {"phase": "complete", "status": "partial"},
            )
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=ADMETCalcOutput().model_dump(),
                reasoning=(
                    self.tr(
                        "ADMET 계산 건너뜀: 입력 SMILES가 없습니다. "
                    "MolScreen_Agent의 결과를 먼저 실행하거나 "
                    "query에 SMILES를 직접 입력하세요.",
                        "ADMET calculation skipped: no input SMILES. "
                        "Run MolScreen_Agent first, or "
                        "enter a SMILES directly in the query.",
                    )
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={"smiles_count": 0},
            )

        # ----------------------------------------------------------------
        # Progress 2: RDKit 계산
        # ----------------------------------------------------------------
        await self.emit_progress(
            f"RDKit ADMET descriptor 계산 중… ({len(smiles_list)}개 화합물)",
            {"phase": "compute", "smiles_count": len(smiles_list)},
        )

        # RDKit 가용 여부 확인 (지연 import)
        rdkit_available = True
        try:
            from rdkit import Chem  # noqa: F401,PLC0415
        except ImportError:
            rdkit_available = False

        if not rdkit_available:
            await self.emit_progress(
                "RDKit 미설치 — ADMET 계산 불가, 설치 후 재실행 필요",
                {"phase": "complete", "status": "partial"},
            )
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=ADMETCalcOutput().model_dump(),
                reasoning=(
                    self.tr(
                        "RDKit 미설치 — ADMET 계산을 수행할 수 없습니다. "
                    "'pip install rdkit-pypi' 또는 'conda install rdkit'로 설치 후 재실행하세요.",
                        "RDKit not installed — cannot perform ADMET calculation. "
                        "Install with 'pip install rdkit-pypi' or 'conda install rdkit' and re-run.",
                    )
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={"rdkit_available": False, "smiles_count": len(smiles_list)},
            )

        # QAE 약동학 CI 는 SMILES 글자 합을 시드로 쓰던 시연이라 2026-11-03 에 뺐다.
        # 분자 성질과 무관한 값이 신뢰구간으로 보였다. 그 함수가 이 에이전트
        # 양자 경로의 유일한 소비자라 회로도·메타데이터까지 함께 걷어냈다.
        # 양자 경로는 MolScreen(QAOA)·DrugTarget_Score(양자 커널)에 남아 있다 (MolDock 은 ver.1 제외).

        # ----------------------------------------------------------------
        # descriptor 계산 루프
        # ----------------------------------------------------------------
        admet_table: list[ADMETDescriptors] = []
        rule_violations_counter: dict[str, int] = {}

        for smi in smiles_list:
            desc = _compute_descriptors(smi)

            if desc is None:
                # rdkit 계산 중 예외 → 빈 항목
                logger.warning(f"ADMET: descriptor 계산 실패 SMILES={smi[:30]}")
                admet_table.append(ADMETDescriptors(smiles=smi))
                continue

            if not desc:
                # 유효하지 않은 SMILES
                logger.debug(f"ADMET: invalid SMILES={smi[:30]}")
                admet_table.append(
                    ADMETDescriptors(
                        smiles=smi,
                        rule_violations=["Invalid SMILES"],
                        oral_bioavailability_pred="N/A (invalid SMILES)",
                    )
                )
                continue

            ro5_pass, violations = _check_ro5(desc)
            ro3_pass = _check_ro3(desc)
            solubility_class = _predict_solubility(desc)
            permeability_class = _predict_permeability(desc)
            oral_ba = _predict_oral_ba(desc, ro5_pass)

            # 규칙 위반 카운터 누적
            for v in violations:
                rule_violations_counter[v] = rule_violations_counter.get(v, 0) + 1

            admet_table.append(
                ADMETDescriptors(
                    smiles=smi,
                    mw=desc.get("mw"),
                    mol_log_p=desc.get("mol_log_p"),
                    num_hdonors=desc.get("num_hdonors"),
                    num_hacceptors=desc.get("num_hacceptors"),
                    tpsa=desc.get("tpsa"),
                    num_rotatable_bonds=desc.get("num_rotatable_bonds"),
                    ro5_pass=ro5_pass,
                    ro3_pass=ro3_pass,
                    rule_violations=violations,
                    solubility_class=solubility_class,
                    permeability_class=permeability_class,
                    oral_bioavailability_pred=oral_ba,
                )
            )

        # ----------------------------------------------------------------
        # 집계
        # ----------------------------------------------------------------
        n_analyzed = len(admet_table)
        n_ro5 = sum(1 for r in admet_table if r.ro5_pass)
        # 대표 경구생체이용률 (첫 번째 유효 화합물 기준)
        rep_oral_ba = ""
        for r in admet_table:
            if r.oral_bioavailability_pred and r.oral_bioavailability_pred != "N/A (invalid SMILES)":
                rep_oral_ba = r.oral_bioavailability_pred
                break

        output_data = ADMETCalcOutput(
            admet_table=admet_table,
            rule_violations_summary=rule_violations_counter,
            oral_bioavailability_pred=rep_oral_ba,
            compounds_analyzed=n_analyzed,
            compounds_passed_ro5=n_ro5,
        )

        # ----------------------------------------------------------------
        # Progress 3: 완료 보고
        # ----------------------------------------------------------------
        await self.emit_progress(
            f"ADMET 계산 완료: {n_analyzed}개 화합물, Ro5 통과 {n_ro5}개",
            {
                "phase": "complete",
                "compounds_analyzed": n_analyzed,
                "compounds_passed_ro5": n_ro5,
            },
        )

        reasoning = self.tr(
            f"ADMET 계산 완료: {n_analyzed}개 화합물 분석, "
            f"Ro5 통과 {n_ro5}/{n_analyzed}개, "
            f"규칙 위반 유형 {len(rule_violations_counter)}종",
            f"ADMET calculation complete: {n_analyzed} compounds analyzed, "
            f"{n_ro5}/{n_analyzed} passed Ro5, "
            f"{len(rule_violations_counter)} rule violation types",
        )
        return AgentOutput(
            agent_name=self.agent_name,
            status="success",
            result=output_data.model_dump(),
            reasoning=reasoning,
            next_suggested_agents=["Recommendation_Agent"],
            metadata={
                "compounds_analyzed": n_analyzed,
                "compounds_passed_ro5": n_ro5,
                "rdkit_available": True,
            },
        )

    # ------------------------------------------------------------------
    # 헬퍼 메서드 (aging_agent / target_agent 패턴 복사)
    # ------------------------------------------------------------------

    def _collect_previous_results(self, input: AgentInput) -> dict[str, Any]:
        """이전 에이전트 결과 수집"""
        results: dict[str, Any] = {}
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

        parts: list[str] = []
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
                                details: list[str] = []
                                for k in (
                                    "title", "name", "statement", "description",
                                    "finding", "accession", "function",
                                    "smiles", "canonical_smiles",
                                ):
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

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출 (LLM 미사용 에이전트이나 혹시를 위해 보존)"""
        response = response.strip()
        if "```json" in response:
            start = response.find("```json") + 7
            end = response.find("```", start)
            response = response[start:end].strip()
        elif "```" in response:
            start = response.find("```") + 3
            end = response.find("```", start)
            response = response[start:end].strip()
        if not response.startswith("{"):
            start = response.find("{")
            end = response.rfind("}") + 1
            if start != -1 and end > start:
                response = response[start:end]
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            logger.warning("JSON parse failed in ADMETCalcAgent._parse_json_response")
            return {}


# CLI 진입점
if __name__ == "__main__":
    ADMETCalcAgent.cli_main()

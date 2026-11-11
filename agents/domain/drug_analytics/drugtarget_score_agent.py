"""DrugTarget Score Agent — 구조 기반 druggability 정량 점수화 (계산 분석 레이어 Stage 1)

Sequence_Agent / Structure_Agent의 previous_results에서 accession, pLDDT, 구조 정보를
추출하여 druggability_score(0~1)를 합성한다.

Classical 경로:
  - pLDDT 기반 구조 신뢰도 (AlphaFold)
  - 포켓/도메인 카운트 기반 결합 가능성 추정
  - 소수성(hydrophobicity) 추정 (서열의 소수성 아미노산 비율)
  → 가중합으로 druggability_score(0~1) 합성

Quantum 경로 (선택적, wires=4):
  - ZZFeatureMap 기반 quantum kernel 회로로 druggability 보정값 계산
  - PennyLane / quantum_enabled=True 이고 설치됐을 때만 활성화
  - 실패 또는 미가용 시 classical 점수를 그대로 유지

에이전트 다음 단계: MolScreen_Agent
"""
from __future__ import annotations

import json
from typing import Any, ClassVar

from loguru import logger
from agents.base.fact_common import tr
from pydantic import Field

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry
from agents.base.schemas import FlexibleModel
from agents.base.quantum_mixin import QuantumMixin
from agents.base.entity_utils import extract_search_terms


# ============================================================
# Input / Output sub-schemas
# ============================================================

class PocketInfo(FlexibleModel):
    """결합 포켓 / 도메인 요약"""

    pocket_count: int | None = Field(None, description="예측된 결합 포켓 수")
    domain_names: list[str] = Field(default_factory=list, description="확인된 도메인명 리스트")
    active_site_residues: list[str] = Field(
        default_factory=list, description="활성 부위 잔기 (예: ['Asp189', 'Ser195'])"
    )
    notes: str = Field("", description="포켓/도메인 관련 추가 메모")


class DrugTargetScoreInput(FlexibleModel):
    """DrugTargetScoreAgent 입력 스키마"""

    query: str = Field(..., description="druggability 평가 대상 단백질 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class DrugTargetScoreOutput(FlexibleModel):
    """DrugTargetScoreAgent 출력 스키마"""

    druggability_score: float = Field(
        0.0, description="종합 druggability 점수 (0~1, 높을수록 약물 타겟으로 적합)"
    )
    confidence: str = Field(
        "low", description="점수 신뢰도 (high/medium/low) — 입력 데이터 완성도에 따라 결정"
    )
    pocket_info: PocketInfo = Field(
        default_factory=PocketInfo, description="결합 포켓/도메인 요약"
    )
    binding_residues: list[str] = Field(
        default_factory=list, description="예측 결합 잔기 리스트"
    )
    score_breakdown: dict[str, float] = Field(
        default_factory=dict,
        description="점수 구성 요소 {'structure_confidence': ..., 'pocket': ..., 'hydrophobicity': ...}",
    )
    accessions: list[str] = Field(
        default_factory=list, description="분석에 사용된 UniProt accession 리스트"
    )
    quantum_correction: float | None = Field(
        None,
        description="양자 시연값 (quantum_used=True 일 때만 채워짐). "
                    "final_score 에 반영되지 않고 이 칸으로만 보고된다.",
    )


# ============================================================
# Classical 계산 헬퍼
# ============================================================

# 소수성 아미노산 집합 (Kyte-Doolittle 스케일 양수 기준)
_HYDROPHOBIC_AA = frozenset("AVILMFYWC")


def _hydrophobicity_ratio(sequence: str) -> float:
    """서열 내 소수성 아미노산 비율 (0~1)."""
    if not sequence:
        return 0.3  # 데이터 없을 때 보수적 기본값
    seq = sequence.upper()
    count = sum(1 for aa in seq if aa in _HYDROPHOBIC_AA)
    return min(count / max(len(seq), 1), 1.0)


def _plddt_confidence(plddt_mean: float | None) -> float:
    """AlphaFold pLDDT 평균 → 구조 신뢰도 점수 (0~1).

    pLDDT 해석 기준:
      90+ : very high  → 1.0
      70~90: high       → 0.7~1.0 선형
      50~70: low        → 0.3~0.7 선형
      <50  : very low   → 0.1
    """
    if plddt_mean is None:
        return 0.4  # 구조 데이터 없을 때 보수적 기본값
    p = float(plddt_mean)
    if p >= 90:
        return 1.0
    elif p >= 70:
        return 0.7 + (p - 70) / 20 * 0.3
    elif p >= 50:
        return 0.3 + (p - 50) / 20 * 0.4
    else:
        return max(0.1, p / 50 * 0.3)


def _pocket_score(
    pocket_count: int | None,
    domain_count: int,
    site_count: int = 0,
) -> float:
    """포켓 / 도메인 / 결합·활성 부위 수 → 결합 가능성 점수 (0~1).

    site_count 는 UniProt 의 Binding site + Active site 개수다. 이게 빠져
    있어서, 결합 부위 21개가 주석된 CDK2 가 도메인 1개짜리라는 이유로
    0.2 를 받고 도메인 2개인 BRCA1(0.4)보다 낮게 나왔다 — 약물 표적으로
    훨씬 잘 알려진 쪽이 더 낮은 점수를 받는 역전이다.

    부위는 도메인·포켓보다 잘게 쪼개져 수가 많으므로(CDK2 는 18개) 같은
    0.2 를 곱하면 혼자 만점을 만든다. 가중치를 1/4 로 눌러 "부위가 여럿
    주석돼 있다" 는 신호로만 쓴다.
    """
    pocket = 0 if pocket_count is None else pocket_count
    total = pocket + domain_count + 0.25 * site_count
    if total == 0:
        return 0.3  # 정보 없을 때 보수적 기본값
    return min(0.2 * total, 1.0)


def _compute_classical_score(
    plddt_mean: float | None,
    pocket_count: int | None,
    domain_count: int,
    sequence: str,
    site_count: int = 0,
) -> tuple[float, dict[str, float]]:
    """Classical druggability 점수 계산.

    Returns:
        (druggability_score, score_breakdown)
    """
    sc = _plddt_confidence(plddt_mean)       # 가중치 0.50
    sp = _pocket_score(pocket_count, domain_count, site_count)  # 가중치 0.30
    sh = _hydrophobicity_ratio(sequence)     # 가중치 0.20

    score = 0.50 * sc + 0.30 * sp + 0.20 * sh
    breakdown = {
        "structure_confidence": round(sc, 4),
        "pocket": round(sp, 4),
        "hydrophobicity": round(sh, 4),
    }
    return round(min(max(score, 0.0), 1.0), 4), breakdown


# ============================================================
# Quantum 보정 헬퍼 (PennyLane 지연 import)
# ============================================================

def _quantum_druggability_correction(
    sc: float,
    sp: float,
    sh: float,
    wires: int = 4,
    device=None,
) -> float | None:
    """ZZFeatureMap 기반 quantum kernel 회로로 druggability 보정값 계산.

    feature vector = [sc, sp, sh, (sc+sp+sh)/3] (길이=wires=4).
    단일 데이터 포인트의 self-kernel <x|K|x> = 1.0 이므로,
    회로에서 ZZ entanglement 후 기대값 측정으로 feature-dependent 보정값을 추출한다.
    미설치 / 회로 실패 시 None 반환 → caller가 classical 점수를 그대로 사용.

    Args:
        sc: structure_confidence score (0~1)
        sp: pocket score (0~1)
        sh: hydrophobicity score (0~1)
        wires: 큐비트 수 (settings.quantum_wires 에서 전달)

    Returns:
        보정값 float (0~1) 또는 None
    """
    try:
        import pennylane as qml  # noqa: F401 — 지연 import
        import numpy as np

        # feature vector: 4차원
        feature_avg = (sc + sp + sh) / 3.0
        x = np.array([sc, sp, sh, feature_avg], dtype=float)

        dev = device if device is not None else qml.device("default.qubit", wires=wires, shots=None)

        @qml.qnode(dev)
        def circuit(features):
            # ZZFeatureMap 1 rep: H + ZZ entanglement
            for i in range(wires):
                qml.Hadamard(wires=i)
            for i in range(wires):
                qml.RZ(2.0 * features[i % len(features)], wires=i)
            for i in range(wires - 1):
                qml.CNOT(wires=[i, i + 1])
                qml.RZ(
                    2.0 * (np.pi - features[i % len(features)])
                    * (np.pi - features[(i + 1) % len(features)]),
                    wires=i + 1,
                )
                qml.CNOT(wires=[i, i + 1])
            return qml.expval(qml.PauliZ(0))

        raw = float(circuit(x))
        # PauliZ 기대값은 [-1, 1] → [0, 1] 정규화
        correction = (raw + 1.0) / 2.0
        return round(correction, 4)

    except Exception as e:
        logger.warning(f"Quantum druggability correction failed: {e}")
        return None


# ============================================================
# Main Agent
# ============================================================

@ToolRegistry.register
class DrugTargetScoreAgent(QuantumMixin, BaseAgent):
    """
    구조 기반 druggability 정량 점수화 에이전트 (계산 분석 레이어 Stage 1).

    Sequence_Agent / Structure_Agent의 이전 결과에서 accession, pLDDT,
    포켓/도메인 정보, 서열을 추출하여 druggability_score(0~1)를 계산한다.

    - Classical: pLDDT 신뢰도 + 포켓/도메인 점수 + 소수성 추정 가중합
    - Quantum(선택적): ZZFeatureMap 4-qubit 회로로 보정값 추가
    - 구조 데이터 없으면 status="partial"
    - 다음 단계: MolScreen_Agent
    """

    agent_name: ClassVar[str] = "DrugTarget_Score_Agent"
    description: ClassVar[str] = (
        "AlphaFold pLDDT 및 구조 정보를 기반으로 약물 타겟의 druggability 점수(0~1)를 "
        "계산합니다. 양자 시연값은 선택적으로 따로 보고하며 점수에 반영하지 않습니다."
    )
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = [
        "drug_discovery",
        "druggability",
        "structure_based",
        "quantum",
        "target_scoring",
    ]

    # 순수 계산 에이전트 — LLM 미사용
    llm_model_type: ClassVar = None

    input_schema: ClassVar = DrugTargetScoreInput
    output_schema: ClassVar = DrugTargetScoreOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """druggability 점수 계산 실행"""
        query = input.query
        logger.info(f"DrugTarget_Score_Agent: scoring druggability for '{query[:60]}...'")

        previous_results = self._collect_previous_results(input)

        # ── Progress 1: 구조 데이터 수집 ───────────────────────────
        sources = list(previous_results.keys())
        await self.emit_progress(
            f"이전 분석 결과 {len(sources)}개에서 구조/서열 정보 수집 중...",
            {"phase": "fetch", "sources": sources},
        )

        # 데이터 추출
        accessions = self._extract_accessions(input)
        plddt_mean = self._extract_plddt(previous_results)
        sequence = self._extract_sequence(previous_results)
        pocket_count, domain_names, domain_count, active_site_residues = (
            self._extract_pocket_info(previous_results)
        )

        # 구조 데이터 유무 판단
        has_structure = plddt_mean is not None
        has_sequence = bool(sequence)
        has_any_data = has_structure or has_sequence or bool(accessions)

        if not has_any_data:
            logger.warning("DrugTarget_Score_Agent: no structural/sequence data found in previous results")
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=DrugTargetScoreOutput(
                    druggability_score=0.0,
                    confidence="low",
                    pocket_info=PocketInfo(),
                    binding_residues=[],
                    score_breakdown={},
                    accessions=[],
                    quantum_correction=None,
                ).model_dump(),
                reasoning=(
                    self.tr(
                        "구조/서열 데이터 없음 — Sequence_Agent 또는 Structure_Agent 결과가 "
                    "필요합니다. 이전 단계가 완료된 후 재실행하세요.",
                        "No structure/sequence data — results from Sequence_Agent or Structure_Agent are "
                        "required. Re-run after the previous steps complete.",
                    )
                ),
                next_suggested_agents=["MolScreen_Agent"],
                metadata=self.quantum_metadata(used=False),
            )

        # ── Progress 2: Classical 계산 ─────────────────────────────
        await self.emit_progress(
            "Classical druggability 점수 계산 중 (pLDDT / 포켓 / 소수성)...",
            {
                "phase": "compute",
                "has_structure": has_structure,
                "has_sequence": has_sequence,
                "plddt_mean": plddt_mean,
                "pocket_count": pocket_count,
            },
        )

        classical_score, score_breakdown = _compute_classical_score(
            plddt_mean=plddt_mean,
            pocket_count=pocket_count,
            domain_count=domain_count,
            sequence=sequence,
            site_count=len(active_site_residues),
        )

        # ── Quantum 보정 (선택적) ──────────────────────────────────
        quantum_used = False
        quantum_correction: float | None = None
        final_score = classical_score

        if self.quantum_available():
            try:
                from config.settings import get_settings
                wires = get_settings().quantum_wires

                qc = _quantum_druggability_correction(
                    sc=score_breakdown["structure_confidence"],
                    sp=score_breakdown["pocket"],
                    sh=score_breakdown["hydrophobicity"],
                    wires=wires,
                    device=self.build_quantum_device(),
                )
                if qc is not None:
                    quantum_correction = qc
                    # final_score 는 고전 계산 결과 그대로 둔다. 양자 보정값은
                    # quantum_correction 필드로 따로 보고한다 — MolScreen의
                    # quantum_selection 과 같은 방식이다.
                    #
                    # 이전에는 0.90*classical + 0.10*qc 로 혼합해 보고 점수 자체를
                    # 바꿨다. 이 레이어는 wires=4 짜리 NISQ 시연이라 과학적 타당성이
                    # 없고, 그런 값이 druggability 점수를 움직이면 그 점수가 무엇에
                    # 근거하는지 말할 수 없게 된다. QUANTUM_ENABLED=false 인 배포에서는
                    # 이미 final_score == classical_score 였으므로, 이 변경은 양자를
                    # 켠 배포에서만 값이 달라진다.
                    quantum_used = True
                    logger.debug(
                        f"Quantum correction computed (reported separately): "
                        f"classical={classical_score}, qc={qc}"
                    )
            except Exception as e:
                logger.warning(f"Quantum path failed, using classical score: {e}")

        circuit_diagram_b64: str | None = None
        if quantum_used:
            circuit_diagram_b64 = self._create_circuit_diagram()

        # 신뢰도 결정
        confidence = self._determine_confidence(
            has_structure=has_structure,
            has_sequence=has_sequence,
            pocket_count=pocket_count,
        )

        # ── Progress 3: 완료 보고 ─────────────────────────────────
        await self.emit_progress(
            f"Druggability 점수 계산 완료: {final_score:.3f} (신뢰도: {confidence})"
            # 양자 값은 final_score 에 들어가지 않는다 — 진행 메시지도 그렇게 적는다.
            + (" [양자 시연값 별도 보고]" if quantum_used else ""),
            {
                "phase": "complete",
                "druggability_score": final_score,
                "confidence": confidence,
                "quantum_used": quantum_used,
            },
        )

        output_data = DrugTargetScoreOutput(
            druggability_score=final_score,
            confidence=confidence,
            pocket_info=PocketInfo(
                pocket_count=pocket_count,
                domain_names=domain_names,
                active_site_residues=active_site_residues,
                notes=(
                    tr("AlphaFold pLDDT 기반 신뢰도 포함",
                       "includes AlphaFold pLDDT confidence")
                    if has_structure
                    else tr("구조 데이터 없음 — 서열 기반 추정",
                            "no structure data — estimated from sequence")
                ),
            ),
            binding_residues=active_site_residues,
            score_breakdown=score_breakdown,
            accessions=accessions,
            quantum_correction=quantum_correction,
        )

        reasoning_parts = [
            self.tr(
                f"druggability_score={final_score:.3f} (신뢰도: {confidence})",
                f"druggability_score={final_score:.3f} (confidence: {confidence})",
            ),
            self.tr(
                f"구성: 구조신뢰도={score_breakdown.get('structure_confidence', 'N/A')}, "
                f"포켓={score_breakdown.get('pocket', 'N/A')}, "
                f"소수성={score_breakdown.get('hydrophobicity', 'N/A')}",
                f"Breakdown: structure confidence={score_breakdown.get('structure_confidence', 'N/A')}, "
                f"pocket={score_breakdown.get('pocket', 'N/A')}, "
                f"hydrophobicity={score_breakdown.get('hydrophobicity', 'N/A')}",
            ),
        ]
        if plddt_mean is not None:
            reasoning_parts.append(
                self.tr(f"pLDDT 평균={plddt_mean:.1f}", f"mean pLDDT={plddt_mean:.1f}")
            )
        if quantum_used:
            reasoning_parts.append(
                self.tr(
                    # 이 값은 final_score 에 들어가지 않는다 — 설명 문구도 그렇게 적는다.
                    f"양자 시연값={quantum_correction:.4f} (점수 미반영)",
                    f"quantum demonstration value={quantum_correction:.4f} "
                    "(not applied to the score)",
                )
            )
        if not has_structure:
            reasoning_parts.append(
                self.tr(
                    "주의: 구조 데이터 없음 → 서열 기반 보수적 추정",
                    "Note: no structure data → conservative sequence-based estimate",
                )
            )

        return AgentOutput(
            agent_name=self.agent_name,
            status="success" if has_structure or has_sequence else "partial",
            result=output_data.model_dump(),
            reasoning=" | ".join(reasoning_parts),
            next_suggested_agents=["MolScreen_Agent"],
            metadata={
                **self.quantum_metadata(used=quantum_used),
                "accessions": accessions,
                "plddt_mean": plddt_mean,
                "pocket_count": pocket_count,
                "domain_count": domain_count,
                "has_structure": has_structure,
                "has_sequence": has_sequence,
                **({"circuit_diagram_b64": circuit_diagram_b64} if circuit_diagram_b64 else {}),
            },
        )

    # ── Private helpers ──────────────────────────────────────────

    def _collect_previous_results(self, input: AgentInput) -> dict[str, Any]:
        """이전 에이전트 결과 수집 (success / partial 모두 포함)."""
        results: dict[str, Any] = {}
        for prev in input.previous_results:
            if prev.status in ("success", "partial") and prev.result:
                results[prev.agent_name] = prev.result
        for key, val in input.context.items():
            if key not in results and isinstance(val, dict):
                results[key] = val
        return results

    def _extract_accessions(self, input: AgentInput) -> list[str]:
        """Sequence_Agent 결과 및 extract_search_terms에서 accession 추출."""
        accessions: list[str] = []
        seen: set[str] = set()

        for prev in input.previous_results:
            if getattr(prev, "agent_name", None) == "Sequence_Agent":
                result = getattr(prev, "result", None)
                if isinstance(result, dict):
                    for p in result.get("proteins", []):
                        if isinstance(p, dict):
                            acc = p.get("accession") or p.get("id")
                            if acc and isinstance(acc, str) and acc not in seen:
                                seen.add(acc)
                                accessions.append(acc)

        # fallback: entity_utils
        if not accessions:
            terms = extract_search_terms(
                input.query, input.previous_results, term_types=["proteins", "genes"],
                gene_like_only=True,
            )
            for t in terms:
                if t not in seen:
                    seen.add(t)
                    accessions.append(t)

        return accessions

    def _extract_plddt(self, previous_results: dict[str, Any]) -> float | None:
        """Structure_Agent 결과에서 pLDDT 평균값 추출."""
        structure_result = previous_results.get("Structure_Agent")
        if not isinstance(structure_result, dict):
            return None

        # 단일 구조 결과
        #
        # plddt_score 가 먼저다. Structure_Agent 의 StructureResult 가 실제로
        # 쓰는 이름이 그것이고(agents/core/structure_agent.py 의 스키마),
        # plddt_mean / plddt 는 어느 쪽에도 존재하지 않는 이름이었다. 그래서
        # AlphaFold 가 pLDDT 92.5 를 줘도 항상 None 으로 떨어져
        # has_structure=False 가 되고, 가중치 0.50 짜리 구조신뢰도 축이
        # "정보 없음" 기본값 0.4 에 고정됐다 — 어떤 단백질을 넣어도 같은 값.
        # 옛 이름도 남겨 둔다. 다른 호출 경로가 그 이름으로 넘길 수 있다.
        plddt = (
            structure_result.get("plddt_score")
            or structure_result.get("plddt_mean")
            or structure_result.get("plddt")
        )
        if plddt is not None:
            try:
                return float(plddt)
            except (TypeError, ValueError):
                pass

        # structures 리스트에서 평균 계산
        structures = structure_result.get("structures", [])
        if isinstance(structures, list) and structures:
            vals: list[float] = []
            for s in structures:
                if isinstance(s, dict):
                    v = (
                        s.get("plddt_score")
                        or s.get("plddt_mean")
                        or s.get("plddt")
                    )
                    if v is not None:
                        try:
                            vals.append(float(v))
                        except (TypeError, ValueError):
                            pass
            if vals:
                return round(sum(vals) / len(vals), 2)

        return None

    def _extract_sequence(self, previous_results: dict[str, Any]) -> str:
        """Sequence_Agent 결과에서 서열 추출 (가장 긴 서열 사용)."""
        sequence_result = previous_results.get("Sequence_Agent")
        if not isinstance(sequence_result, dict):
            return ""

        best_seq = ""
        proteins = sequence_result.get("proteins", [])
        if isinstance(proteins, list):
            for p in proteins:
                if isinstance(p, dict):
                    seq = p.get("sequence", "")
                    if isinstance(seq, str) and len(seq) > len(best_seq):
                        best_seq = seq

        return best_seq

    def _extract_pocket_info(
        self, previous_results: dict[str, Any]
    ) -> tuple[int | None, list[str], int, list[str]]:
        """Structure_Agent 결과에서 포켓/도메인/활성부위 정보 추출.

        Returns:
            (pocket_count, domain_names, domain_count, active_site_residues)
        """
        # 두 에이전트를 모두 본다.
        #
        # 전에는 "Structure_Agent 가 없을 때만 Sequence_Agent 를 본다" 였다.
        # 그런데 DRG_04 / DRG_06 에서는 Structure_Agent 가 항상 앞서 돌아
        # 결과를 남기므로, 그 분기는 실행될 수 없었다 — Sequence_Agent 의
        # 도메인을 읽는 코드가 쓰여 있는데 도달 불가였다.
        #
        # 게다가 Structure_Agent 는 포켓·도메인·활성부위를 애초에 만들지
        # 않는다. AlphaFold API 응답 44개 필드 어디에도 없다(좌표와 신뢰도만
        # 준다). 반면 Sequence_Agent 는 UniProt 의 ft_domain 을 이미 파싱해
        # 갖고 있다 — BRCA1 이면 BRCT 1 / BRCT 2.
        #
        # 그래서 한쪽을 고르지 말고 합친다. 나중에 Structure_Agent 가 포켓을
        # 갖게 되더라도 이 코드는 그대로 동작한다.
        domain_names: list[str] = []
        active_site_residues_str: list[str] = []
        pocket_count: int | None = None

        def _add_domain(d: Any) -> None:
            dn = d.get("name") if isinstance(d, dict) else d
            dn = str(dn).strip() if dn else ""
            if dn and dn not in domain_names:
                domain_names.append(dn)

        # ── Sequence_Agent (UniProt 주석) ──
        sequence_result = previous_results.get("Sequence_Agent")
        if isinstance(sequence_result, dict):
            for prot in sequence_result.get("proteins", []):
                if not isinstance(prot, dict):
                    continue
                for d in prot.get("domains", []) or []:
                    _add_domain(d)
                # Sequence_Agent 가 활성부위를 내보내게 되면 자동으로 잡힌다.
                for r in prot.get("active_sites", []) or []:
                    rs = str(r).strip()
                    if rs and rs not in active_site_residues_str:
                        active_site_residues_str.append(rs)
                for r in prot.get("binding_sites", []) or []:
                    rs = str(r).strip()
                    if rs and rs not in active_site_residues_str:
                        active_site_residues_str.append(rs)

        structure_result = previous_results.get("Structure_Agent")
        if not isinstance(structure_result, dict):
            return pocket_count, domain_names, len(domain_names), active_site_residues_str

        # Structure_Agent 결과에서 포켓 정보 추출
        pockets = structure_result.get("predicted_pockets", [])
        pocket_count = len(pockets) if isinstance(pockets, list) else None

        # 덮어쓰지 않고 위에서 모은 것에 더한다. 중복은 _add_domain 이 거른다.
        domain_names_raw = structure_result.get("domains", [])
        if isinstance(domain_names_raw, list):
            for d in domain_names_raw:
                _add_domain(d.get("name") or d.get("domain_name") if isinstance(d, dict) else d)

        active_site_residues_raw = structure_result.get("active_site_residues", [])
        if isinstance(active_site_residues_raw, list):
            for r in active_site_residues_raw:
                rs = str(r).strip()
                if rs and rs not in active_site_residues_str:
                    active_site_residues_str.append(rs)

        return (
            pocket_count,
            domain_names,
            len(domain_names),
            active_site_residues_str,
        )

    def _determine_confidence(
        self,
        has_structure: bool,
        has_sequence: bool,
        pocket_count: int | None,
    ) -> str:
        """입력 데이터 완성도에 따라 점수 신뢰도 결정."""
        score = 0
        if has_structure:
            score += 2
        if has_sequence:
            score += 1
        if pocket_count is not None and pocket_count > 0:
            score += 1

        if score >= 3:
            return "high"
        elif score >= 2:
            return "medium"
        return "low"

    def _create_circuit_diagram(self) -> str | None:
        """ZZFeatureMap 회로도를 base64 PNG로 반환 (대표 파라미터 사용)."""
        try:
            import pennylane as qml
            import numpy as np

            wires = 4
            # 시각화 전용 — 항상 로컬 default.qubit 고정 (settings.quantum_backend를 안 따름, 의도적)
            dev = qml.device("default.qubit", wires=wires)

            @qml.qnode(dev)
            def circuit(features):
                for i in range(wires):
                    qml.Hadamard(wires=i)
                for i in range(wires):
                    qml.RZ(2.0 * features[i], wires=i)
                for i in range(wires - 1):
                    qml.CNOT(wires=[i, i + 1])
                    qml.RZ(2.0 * (np.pi - features[i]) * (np.pi - features[i + 1]), wires=i + 1)
                    qml.CNOT(wires=[i, i + 1])
                return qml.expval(qml.PauliZ(0))

            features = np.array([0.5, 0.7, 0.3, 0.6])
            return self.draw_circuit_to_b64(
                circuit,
                (features,),
                title="ZZFeatureMap Circuit — Druggability Quantum Kernel (4 qubits)",
            )
        except Exception as e:
            logger.warning(f"DrugTarget circuit diagram 생성 실패: {e}")
            return None

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출 (향후 확장을 위한 헬퍼 — 현재 미사용)."""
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
            logger.warning("JSON parse failed in DrugTargetScoreAgent._parse_json_response")
            return {}


# CLI 진입점
if __name__ == "__main__":
    DrugTargetScoreAgent.cli_main()

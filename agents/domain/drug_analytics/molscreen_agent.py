"""MolScreen Agent — Hit Discovery via Virtual Screening (Phase 21, Step 2)

ChEMBL에서 활성 화합물 SMILES를 자동 수집하고,
RDKit(classical) + QAOA(quantum optional)로 화합물을 선별·순위화합니다.

Classical 경로:
    Morgan fingerprint(r=2, 2048 bit) → Tanimoto 유사도 행렬 →
    Lipinski Ro5 필터 → 다양성 점수(평균 pairwise distance) → 랭킹

Quantum 경로 (optional, wires=4):
    QAOA로 최대 4개 후보 부분집합 최적 선택 (소규모 시연).
    미가용 시 classical 랭킹 그대로 사용.
"""
from __future__ import annotations

import json
from typing import Any, ClassVar

from loguru import logger
from pydantic import Field

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry
from agents.base.quantum_mixin import QuantumMixin
from agents.base.schemas import FlexibleModel
from agents.base.entity_utils import extract_search_terms
from agents.domain.drug_analytics.chembl_client import ChEMBLClient


# ---------------------------------------------------------------------------
# Output sub-models
# ---------------------------------------------------------------------------

class RankedCompound(FlexibleModel):
    """개별 화합물 랭킹 결과"""

    smiles: str = Field(..., description="SMILES 문자열")
    ro5_pass: bool = Field(True, description="Lipinski Ro5 통과 여부")
    similarity: float = Field(0.0, description="참조 집합 대비 평균 Tanimoto 유사도")
    rank: int = Field(0, description="최종 랭킹 (1 = 최우선)")


class SimilarityMatrixSummary(FlexibleModel):
    """유사도 행렬 요약 (전체 행렬 대신 요약 통계)"""

    n_compounds: int = Field(0, description="화합물 수")
    mean_pairwise: float = Field(0.0, description="평균 pairwise Tanimoto 유사도")
    max_pairwise: float = Field(0.0, description="최대 pairwise Tanimoto 유사도")
    min_pairwise: float = Field(0.0, description="최소 pairwise Tanimoto 유사도")


class MolScreenOutput(FlexibleModel):
    """MolScreen Agent 출력 스키마"""

    target_chembl_id: str = Field("", description="ChEMBL 타겟 ID")
    total_actives_fetched: int = Field(0, description="ChEMBL에서 수집한 활성 화합물 수")
    ro5_pass_count: int = Field(0, description="Ro5 통과 화합물 수")
    ranked_compounds: list[RankedCompound] = Field(
        default_factory=list, description="Ro5 통과 화합물의 유사도 기반 순위 목록"
    )
    similarity_matrix: SimilarityMatrixSummary = Field(
        default_factory=SimilarityMatrixSummary,
        description="pairwise Tanimoto 유사도 행렬 요약 통계",
    )
    diversity_score: float = Field(
        0.0, description="화합물 집합 다양성 점수 (평균 pairwise distance, 높을수록 다양)"
    )
    quantum_selection: list[str] = Field(
        default_factory=list,
        description="QAOA로 선택된 최적 부분집합 SMILES (quantum_used=True 시)",
    )


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

@ToolRegistry.register
class MolScreenAgent(QuantumMixin, BaseAgent):
    """Hit Discovery — ChEMBL 활성 화합물 자동 수집 + 가상 스크리닝 에이전트

    1. ChEMBLClient로 표적을 자동 해석하고 활성 화합물 SMILES를 수집합니다.
    2. RDKit(classical)으로 Morgan fingerprint, Tanimoto 유사도, Lipinski Ro5 필터,
       다양성 점수를 계산합니다.
    3. PennyLane/QAOA(quantum, optional)로 최대 4개 후보 부분집합을 선택합니다.
    4. 다음 에이전트(ADMET_Calc_Agent)에게 결과를 전달합니다.
    """

    agent_name: ClassVar[str] = "MolScreen_Agent"
    description: ClassVar[str] = (
        "ChEMBL에서 활성 화합물을 자동 수집하고 "
        "RDKit 기반 Morgan fingerprint + Tanimoto 유사도 + Lipinski Ro5 필터로 "
        "화합물을 선별·순위화합니다. QAOA 양자 최적화를 선택적으로 지원합니다."
    )
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = [
        "drug_discovery",
        "virtual_screening",
        "hit_discovery",
        "chembl",
        "rdkit",
        "lipinski",
        "tanimoto",
        "qaoa",
    ]

    # 순수 계산 에이전트 — LLM 불필요
    llm_model_type: ClassVar = None

    input_schema: ClassVar = None   # AgentInput 표준 사용
    output_schema: ClassVar = MolScreenOutput

    def __init__(self) -> None:
        super().__init__()
        self._chembl = ChEMBLClient()

    async def close(self) -> None:
        """httpx 클라이언트 및 LLM 클라이언트 종료"""
        await self._chembl.close()
        await super().close()

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    async def run(self, input: AgentInput) -> AgentOutput:
        """가상 스크리닝 실행"""
        query = input.query
        logger.info(f"MolScreen_Agent: virtual screening for '{query[:60]}…'")

        # ── Progress 1: ChEMBL 표적 해석 ──────────────────────────────
        await self.emit_progress(
            "ChEMBL 표적 ID 해석 중…",
            {"phase": "fetch_target"},
        )

        terms = extract_search_terms(query, input.previous_results,
                                     term_types=["genes", "proteins"], gene_like_only=True)
        if not terms:
            # 쿼리에서 직접 영문 단어 사용
            import re
            terms = re.findall(r'\b[A-Za-z][A-Za-z0-9_-]{1,14}\b', query)

        chembl_id = await self._chembl.resolve_target(terms)
        if not chembl_id:
            logger.warning(f"MolScreen: ChEMBL target not resolved for terms={terms}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=MolScreenOutput().model_dump(),
                reasoning=(
                    self.tr(
                        f"ChEMBL 표적 미발견 (검색어: {', '.join(terms[:5])}) — "
                    "de novo 설계를 권장합니다. "
                    "다른 유전자명 또는 UniProt accession으로 재시도하거나 "
                    "Recommendation_Agent를 통해 대안 전략을 수립하세요.",
                        f"ChEMBL target not found (query: {', '.join(terms[:5])}) — "
                        "de novo design is recommended. "
                        "Retry with a different gene name or UniProt accession, or "
                        "build an alternative strategy via Recommendation_Agent.",
                    )
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata=self.quantum_metadata(False),
            )

        # ── Progress 2: 활성 화합물 수집 + 계산 ─────────────────────
        await self.emit_progress(
            f"ChEMBL {chembl_id} 활성 화합물 수집 및 RDKit 계산 중…",
            {"phase": "compute", "target_chembl_id": chembl_id},
        )

        smiles_list = await self._chembl.fetch_actives(chembl_id)
        if not smiles_list:
            logger.warning(f"MolScreen: no active compounds found for {chembl_id}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=MolScreenOutput(target_chembl_id=chembl_id).model_dump(),
                reasoning=(
                    self.tr(
                        f"ChEMBL {chembl_id}에서 활성 화합물을 찾지 못했습니다. "
                    "pChEMBL 기준(≥6.0)에 해당하는 데이터가 없습니다.",
                        f"No active compounds found in ChEMBL {chembl_id}. "
                        "No data meets the pChEMBL threshold (≥6.0).",
                    )
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={**self.quantum_metadata(False), "target_chembl_id": chembl_id},
            )

        # Classical 계산
        try:
            ranked, sim_summary, diversity = self._classical_screen(smiles_list)
        except Exception as e:
            # RDKit 미설치 등 예외 처리
            err_msg = str(e)
            if "rdkit" in err_msg.lower() or "No module named" in err_msg:
                err_msg = self.tr(
                    "RDKit 미설치 — 'pip install rdkit' 설치 후 재실행하세요.",
                    "RDKit not installed — install with 'pip install rdkit' and re-run.",
                )
            logger.warning(f"MolScreen classical compute failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=MolScreenOutput(
                    target_chembl_id=chembl_id,
                    total_actives_fetched=len(smiles_list),
                ).model_dump(),
                reasoning=err_msg,
                next_suggested_agents=["ADMET_Calc_Agent"],
                metadata={**self.quantum_metadata(False), "target_chembl_id": chembl_id},
            )

        # Quantum 보강 (선택적)
        quantum_used = False
        circuit_diagram_b64: str | None = None
        quantum_selection: list[str] = []
        if self.quantum_available() and len(ranked) >= 2:
            try:
                quantum_selection = self._qaoa_subset_select(ranked)
                quantum_used = True
                circuit_diagram_b64 = self._create_circuit_diagram()
                logger.info(
                    f"MolScreen QAOA selected {len(quantum_selection)} compounds "
                    f"from {len(ranked)} candidates"
                )
            except Exception as qe:
                logger.warning(f"MolScreen QAOA failed — using classical ranking: {qe}")

        # ── Progress 3: 완료 ─────────────────────────────────────────
        ro5_pass_count = sum(1 for c in ranked if c.ro5_pass)
        await self.emit_progress(
            f"가상 스크리닝 완료: {len(ranked)}개 Ro5 통과, 다양성 점수={diversity:.3f}"
            + (" (QAOA 양자 선택 포함)" if quantum_used else ""),
            {
                "phase": "complete",
                "ro5_pass_count": ro5_pass_count,
                "diversity_score": diversity,
                "quantum_used": quantum_used,
            },
        )

        output = MolScreenOutput(
            target_chembl_id=chembl_id,
            total_actives_fetched=len(smiles_list),
            ro5_pass_count=ro5_pass_count,
            ranked_compounds=ranked,
            similarity_matrix=sim_summary,
            diversity_score=diversity,
            quantum_selection=quantum_selection,
        )

        return AgentOutput(
            agent_name=self.agent_name,
            status="success",
            result=output.model_dump(),
            reasoning=(
                self.tr(
                    f"가상 스크리닝 완료: ChEMBL {chembl_id}에서 "
                f"{len(smiles_list)}개 활성 화합물 수집, "
                f"Ro5 통과 {ro5_pass_count}개, "
                f"다양성 점수 {diversity:.3f}"
                + (f", QAOA 최적 부분집합 {len(quantum_selection)}개 선택" if quantum_used else ""),
                    f"Virtual screening complete: collected {len(smiles_list)} active compounds "
                    f"from ChEMBL {chembl_id}, "
                    f"{ro5_pass_count} passed Ro5, "
                    f"diversity score {diversity:.3f}"
                    + (f", QAOA optimal subset: {len(quantum_selection)} selected" if quantum_used else ""),
                )
            ),
            next_suggested_agents=["ADMET_Calc_Agent"],
            metadata={
                **self.quantum_metadata(quantum_used),
                "target_chembl_id": chembl_id,
                "total_actives_fetched": len(smiles_list),
                "ro5_pass_count": ro5_pass_count,
                "diversity_score": diversity,
                **({"circuit_diagram_b64": circuit_diagram_b64} if circuit_diagram_b64 else {}),
            },
        )

    # ------------------------------------------------------------------
    # Classical screening helpers
    # ------------------------------------------------------------------

    def _classical_screen(
        self, smiles_list: list[str]
    ) -> tuple[list[RankedCompound], SimilarityMatrixSummary, float]:
        """
        RDKit를 사용한 classical 가상 스크리닝.

        지연 import — 모듈 로드 시점에 rdkit가 없어도 안전.

        Steps:
          1. SMILES → RDKit Mol 변환 (파싱 실패 제거)
          2. Morgan fingerprint 계산 (반경 2, 2048 비트)
          3. pairwise Tanimoto 유사도 행렬 계산
          4. Lipinski Ro5 필터 (MW≤500, logP≤5, HBD≤5, HBA≤10)
          5. 다양성 점수 = 평균 pairwise distance (1 - similarity)
          6. Ro5 통과 화합물을 평균 유사도 기준 내림차순 랭킹

        Returns:
            (ranked_compounds, similarity_summary, diversity_score)
        """
        try:
            from rdkit import Chem
            from rdkit.Chem import Descriptors, rdMolDescriptors
            from rdkit.Chem import AllChem
            from rdkit import DataStructs
        except ImportError as e:
            raise ImportError(f"RDKit 미설치 — 설치 후 재실행하세요. ({e})")

        # Lipinski Ro5 하드코딩 기준
        _MW_MAX = 500.0
        _LOGP_MAX = 5.0
        _HBD_MAX = 5
        _HBA_MAX = 10

        # ── Step 1+2: SMILES → Mol → Fingerprint ────────────────────
        valid_fps = []   # (smiles, mol, fp) 튜플
        for smi in smiles_list:
            mol = Chem.MolFromSmiles(smi)
            if mol is None:
                continue
            fp = AllChem.GetMorganFingerprintAsBitVect(mol, radius=2, nBits=2048)
            valid_fps.append((smi, mol, fp))

        if not valid_fps:
            return [], SimilarityMatrixSummary(), 0.0

        fps_only = [t[2] for t in valid_fps]
        n = len(fps_only)

        # ── Step 3: Pairwise Tanimoto 유사도 행렬 ────────────────────
        sim_matrix: list[list[float]] = [[0.0] * n for _ in range(n)]
        pairwise_values: list[float] = []
        for i in range(n):
            for j in range(i + 1, n):
                sim = DataStructs.TanimotoSimilarity(fps_only[i], fps_only[j])
                sim_matrix[i][j] = sim
                sim_matrix[j][i] = sim
                pairwise_values.append(sim)

        if pairwise_values:
            mean_sim = sum(pairwise_values) / len(pairwise_values)
            max_sim = max(pairwise_values)
            min_sim = min(pairwise_values)
        else:
            mean_sim = max_sim = min_sim = 0.0

        sim_summary = SimilarityMatrixSummary(
            n_compounds=n,
            mean_pairwise=round(mean_sim, 4),
            max_pairwise=round(max_sim, 4),
            min_pairwise=round(min_sim, 4),
        )
        # 다양성 = 평균 pairwise distance
        diversity_score = round(1.0 - mean_sim, 4)

        # ── Step 4: Lipinski Ro5 필터 ────────────────────────────────
        compound_records: list[dict] = []
        for idx, (smi, mol, fp) in enumerate(valid_fps):
            mw = Descriptors.MolWt(mol)
            logp = Descriptors.MolLogP(mol)
            hbd = rdMolDescriptors.CalcNumHBD(mol)
            hba = rdMolDescriptors.CalcNumHBA(mol)
            ro5_pass = (
                mw <= _MW_MAX and logp <= _LOGP_MAX
                and hbd <= _HBD_MAX and hba <= _HBA_MAX
            )

            # 이 화합물의 다른 모든 화합물 대비 평균 유사도
            if n > 1:
                avg_sim = sum(sim_matrix[idx][j] for j in range(n) if j != idx) / (n - 1)
            else:
                avg_sim = 0.0

            compound_records.append({
                "smiles": smi,
                "ro5_pass": ro5_pass,
                "similarity": round(avg_sim, 4),
            })

        # ── Step 5: Ro5 통과 화합물 유사도 기준 내림차순 랭킹 ─────────
        ro5_filtered = [r for r in compound_records if r["ro5_pass"]]
        ro5_filtered.sort(key=lambda r: r["similarity"], reverse=True)

        ranked: list[RankedCompound] = []
        for rank_idx, rec in enumerate(ro5_filtered, start=1):
            ranked.append(
                RankedCompound(
                    smiles=rec["smiles"],
                    ro5_pass=rec["ro5_pass"],
                    similarity=rec["similarity"],
                    rank=rank_idx,
                )
            )

        return ranked, sim_summary, diversity_score

    # ------------------------------------------------------------------
    # Quantum helper
    # ------------------------------------------------------------------

    def _qaoa_subset_select(self, ranked: list[RankedCompound]) -> list[str]:
        """
        QAOA를 사용해 최대 4개 화합물 부분집합을 선택합니다 (소규모 시연).

        상위 min(4, len(ranked)) 개 후보를 wires=4 QAOA 회로에 입력하여
        유사도 가중 조합 최적화를 수행합니다.
        실패 시 빈 리스트를 반환합니다 (호출자가 classical 결과 유지).

        PennyLane 지연 import — quantum_available() True일 때만 호출됩니다.
        """
        import pennylane as qml
        import pennylane.numpy as pnp

        from config.settings import get_settings
        settings = get_settings()

        n_select = min(4, len(ranked))
        candidates = ranked[:n_select]

        # 유사도를 비용 가중치로 사용 (높을수록 우선)
        weights = pnp.array([c.similarity for c in candidates], requires_grad=False)

        wires = list(range(n_select))
        dev = qml.device(settings.quantum_backend, wires=wires, shots=settings.quantum_shots)

        @qml.qnode(dev)
        def circuit(gamma, beta):
            # 초기 superposition
            for w in wires:
                qml.Hadamard(wires=w)
            # QAOA 1 layer (시연용)
            for i, w in enumerate(wires):
                qml.RZ(gamma * weights[i], wires=w)
            for w in wires:
                qml.RX(beta, wires=w)
            return [qml.expval(qml.PauliZ(w)) for w in wires]

        gamma = pnp.array(0.4, requires_grad=True)
        beta = pnp.array(0.8, requires_grad=True)

        opt = qml.GradientDescentOptimizer(stepsize=0.1)
        for _ in range(20):
            (gamma, beta), _ = opt.step_and_cost(
                lambda g, b: -sum(circuit(g, b)), gamma, beta
            )

        expectation = circuit(gamma, beta)
        # PauliZ expectation: +1 = |0⟩(선택 안 함), -1 = |1⟩(선택)
        selected_smiles: list[str] = []
        for i, exp_val in enumerate(expectation):
            # exp_val이 배열/스칼라 모두 대응
            val = float(exp_val) if hasattr(exp_val, '__float__') else float(exp_val.numpy())
            if val < 0:
                selected_smiles.append(candidates[i].smiles)

        # 하나도 선택되지 않으면 최고 유사도 1개 반환
        if not selected_smiles and candidates:
            selected_smiles = [candidates[0].smiles]

        return selected_smiles

    # ------------------------------------------------------------------
    # Helpers (aging_agent.py / target_agent.py 패턴)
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
                                details = []
                                for k in ("title", "name", "statement", "description",
                                          "finding", "accession", "function",
                                          "smiles", "target_gene"):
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

    def _create_circuit_diagram(self) -> str | None:
        """QAOA 회로도를 base64 PNG로 반환 (대표 파라미터 사용)."""
        try:
            import pennylane as qml
            import pennylane.numpy as pnp

            wires = list(range(4))
            # 시각화 전용 — 항상 로컬 default.qubit 고정 (settings.quantum_backend를 안 따름, 의도적)
            dev = qml.device("default.qubit", wires=wires)
            weights = pnp.array([0.9, 0.8, 0.7, 0.6], requires_grad=False)

            @qml.qnode(dev)
            def circuit(gamma, beta):
                for w in wires:
                    qml.Hadamard(wires=w)
                for i, w in enumerate(wires):
                    qml.RZ(gamma * weights[i], wires=w)
                for w in wires:
                    qml.RX(beta, wires=w)
                return [qml.expval(qml.PauliZ(w)) for w in wires]

            gamma = pnp.array(0.4, requires_grad=False)
            beta = pnp.array(0.8, requires_grad=False)
            return self.draw_circuit_to_b64(
                circuit,
                (gamma, beta),
                title="QAOA Circuit — Compound Subset Selection (4 qubits)",
            )
        except Exception as e:
            logger.warning(f"MolScreen circuit diagram 생성 실패: {e}")
            return None

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출 (LLM 미사용이지만 패턴 일관성 유지)"""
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
            logger.warning("MolScreen: JSON parse failed")
            return {}


# CLI 진입점
if __name__ == "__main__":
    MolScreenAgent.cli_main()

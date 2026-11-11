"""[ver.1 제외 — 등록 해제됨, 아래 클래스 주석 참조]

MolDock Agent — Lead Optimisation: 3D conformer generation + MMFF94 docking score
+ optional VQE ΔG (PennyLane, wires=4).

입력: MolScreen_Agent ranked_compounds의 SMILES + 표적 구조 정보
Classical 경로: RDKit MolFromSmiles → AddHs → EmbedMolecule(3D) → MMFFOptimizeMolecule
               → MMFF94 에너지 기반 간이 docking_score
Quantum 경로 (선택): PennyLane VQE 4-qubit 시연 — 소규모 결합에너지 ΔG
미가용 시: vqe_energy=None
"""
from __future__ import annotations

import json
import math
from typing import Any, ClassVar

from loguru import logger
from pydantic import Field

from agents.base import BaseAgent, AgentInput, AgentOutput
from agents.base.quantum_mixin import QuantumMixin
from agents.base.schemas import FlexibleModel


# ---------------------------------------------------------------------------
# Input / Output sub-models
# ---------------------------------------------------------------------------

class BindingScoreEntry(FlexibleModel):
    """화합물 1개의 docking 결과"""

    smiles: str = Field(..., description="SMILES 문자열")
    score: float = Field(0.0, description="간이 docking score (낮을수록 강한 결합)")
    mmff_energy: float | None = Field(None, description="MMFF94 최소화 에너지 (kcal/mol)")
    n_conformers: int = Field(0, description="생성된 3D 형태 수")
    embed_ok: bool = Field(False, description="3D embedding 성공 여부")


class MolDockInput(FlexibleModel):
    """MolDock Agent 입력 스키마"""

    query: str = Field(..., description="도킹 분석 요청 또는 표적 정보")
    context: dict[str, Any] = Field(default_factory=dict, description="추가 컨텍스트")


class MolDockOutput(FlexibleModel):
    """MolDock Agent 출력 스키마"""

    binding_scores: list[BindingScoreEntry] = Field(
        default_factory=list,
        description="화합물별 결합 점수 목록 (score 오름차순 정렬)",
    )
    conformations: int = Field(0, description="3D 형태 생성 성공 화합물 수")
    vqe_energy: float | None = Field(
        None,
        description="VQE로 계산한 소규모 결합에너지 ΔG (kcal/mol 근사). 미가용 시 None.",
    )
    top_compound: str | None = Field(None, description="최고 점수 화합물 SMILES")
    summary: str = Field("", description="분석 종합 요약")


# ---------------------------------------------------------------------------
# Internal helper — classical docking via RDKit (지연 import)
# ---------------------------------------------------------------------------

def _rdkit_dock_one(smiles: str) -> BindingScoreEntry:
    """
    RDKit로 단일 화합물 3D embedding + MMFF94 최적화 수행.

    반환:
        BindingScoreEntry — embed_ok=False이면 score=0.0, mmff_energy=None
    """
    try:
        from rdkit import Chem  # type: ignore
        from rdkit.Chem import AllChem  # type: ignore
    except ImportError:
        # RDKit 미설치 — 호출자가 처리
        raise

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return BindingScoreEntry(
            smiles=smiles, score=0.0, mmff_energy=None, n_conformers=0, embed_ok=False
        )

    mol = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = 42
    params.numThreads = 0  # auto

    n_confs = 1
    result = AllChem.EmbedMolecule(mol, params)
    if result == -1:
        # embedding 실패
        return BindingScoreEntry(
            smiles=smiles, score=0.0, mmff_energy=None, n_conformers=0, embed_ok=False
        )

    # MMFF94 최적화
    try:
        ff_result = AllChem.MMFFOptimizeMolecule(mol, mmffVariant="MMFF94")
        # ff_result: 0=converged, 1=not converged, -1=no FF
        props = AllChem.MMFFGetMoleculeProperties(mol, mmffVariant="MMFF94")
        if props is not None:
            ff = AllChem.MMFFGetMoleculeForceField(mol, props)
            energy = ff.CalcEnergy() if ff else None
        else:
            energy = None
    except Exception as e:
        logger.debug(f"MMFF optimization warning for {smiles[:30]}: {e}")
        energy = None

    # 간이 docking score: 에너지를 분자량 기준으로 정규화 (간이 LE-like score)
    # score < 0이 강한 결합을 의미하도록 부호 반전 후 헤비 원자 수로 나눔
    try:
        heavy_atoms = mol.GetNumHeavyAtoms()
        if energy is not None and heavy_atoms > 0:
            score = -(energy / heavy_atoms)  # 낮을수록(더 음수) 강한 결합
        else:
            score = 0.0
    except Exception:
        score = 0.0

    return BindingScoreEntry(
        smiles=smiles,
        score=round(score, 4),
        mmff_energy=round(energy, 4) if energy is not None else None,
        n_conformers=n_confs,
        embed_ok=True,
    )


# ---------------------------------------------------------------------------
# VQE helper — 4-qubit 결합에너지 시연 (PennyLane)
# ---------------------------------------------------------------------------

def _vqe_binding_energy(wires: int = 4, device=None) -> float | None:
    """
    4-qubit VQE로 소규모 분자 결합에너지 ΔG 시연.

    간단한 Ising-type Hamiltonian으로 ground-state 에너지 근사:
        H = Σ_i Z_i + Σ_{i,j} Z_i ⊗ Z_j
    실제 분자 좌표와 무관한 시연용 계산입니다.

    Returns:
        ΔG 근사값 (kcal/mol), 실패 시 None
    """
    try:
        import pennylane as qml  # type: ignore
        import pennylane.numpy as np  # type: ignore

        dev = device if device is not None else qml.device("default.qubit", wires=wires)

        # Ising Hamiltonian 계수
        coeffs: list[float] = []
        obs: list = []

        for i in range(wires):
            coeffs.append(1.0)
            obs.append(qml.PauliZ(i))

        for i in range(wires - 1):
            coeffs.append(0.5)
            obs.append(qml.PauliZ(i) @ qml.PauliZ(i + 1))

        H = qml.Hamiltonian(coeffs, obs)

        # 변분 앤사츠: Ry 회전 + CNOT 엔탱글링 레이어
        @qml.qnode(dev)
        def circuit(params):
            for i in range(wires):
                qml.RY(params[i], wires=i)
            for i in range(wires - 1):
                qml.CNOT(wires=[i, i + 1])
            return qml.expval(H)

        # Adam optimizer로 VQE 최적화 (20 스텝, 시연용)
        opt = qml.AdamOptimizer(stepsize=0.1)
        params = np.array([0.1 * (i + 1) for i in range(wires)], requires_grad=True)

        for _ in range(20):
            params, _ = opt.step_and_cost(circuit, params)

        ground_state_energy = float(circuit(params))
        # kcal/mol 단위로 스케일링 (시연용: 에너지 × 23.06 ≈ eV → kcal/mol 변환 인수)
        delta_g = round(ground_state_energy * 23.06, 3)
        logger.debug(f"VQE ground-state energy: {ground_state_energy:.4f} → ΔG ≈ {delta_g} kcal/mol")
        return delta_g

    except Exception as e:
        logger.warning(f"VQE 계산 실패: {e}")
        return None


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------

# COPAL ver.1 에서 등록 해제 (2026-11-05). @ToolRegistry.register 를 뺐으므로
# 이 모듈을 import 해도 에이전트 목록·워크플로우에 올라가지 않는다.
# 이유: 단백질을 계산에 넣지 않아 score 가 결합과 무관한 화합물 내부 에너지
# (-MMFF94/무거운 원자 수)였고, VQE 'ΔG' 는 분자를 입력받지 않는 4큐비트 시연이었다.
# ver.2 에서 실제 도킹(Vina + 리간드 결합 PDB 구조, 재도킹 RMSD 검증)으로 다시 만든다.
class MolDockAgent(QuantumMixin, BaseAgent):
    """
    Lead Optimisation 단계: 3D conformer 생성 + MMFF94 간이 docking score 계산.

    MolScreen_Agent의 ranked_compounds SMILES를 받아:
    - RDKit로 3D 형태 생성 (EmbedMolecule ETKDGv3)
    - MMFF94 에너지 최소화 → 간이 docking score (heavy-atom-normalized LE)
    - (선택) PennyLane VQE 4-qubit 결합에너지 ΔG 시연 계산

    RDKit 미설치 시: status="partial", 설치 안내 반환.
    입력 화합물 없을 시: status="partial".
    """

    agent_name: ClassVar[str] = "MolDock_Agent"
    description: ClassVar[str] = (
        "화합물 3D conformer 생성 및 MMFF94 docking score 계산으로 "
        "리드 최적화를 지원합니다. 선택적 VQE 결합에너지 ΔG 시연 포함."
    )
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = [
        "drug_discovery",
        "docking",
        "lead_optimization",
        "conformer",
        "mmff94",
        "vqe",
        "quantum",
    ]

    # 순수 계산 에이전트 — LLM 불필요
    llm_model_type: ClassVar = None

    input_schema: ClassVar = MolDockInput
    output_schema: ClassVar = MolDockOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """3D docking score 계산 메인 로직"""
        query = input.query
        logger.info(f"MolDockAgent: docking analysis for '{query[:60]}...'")

        # ----------------------------------------------------------------
        # Step 1: 이전 결과에서 SMILES 수집
        # ----------------------------------------------------------------
        await self.emit_progress(
            "이전 에이전트 결과에서 화합물 SMILES 수집 중...",
            {"phase": "fetch"},
        )

        previous_results = self._collect_previous_results(input)
        smiles_list = self._extract_smiles(previous_results, input)

        if not smiles_list:
            logger.warning("MolDockAgent: 도킹할 화합물 SMILES가 없습니다.")
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=MolDockOutput(
                    binding_scores=[],
                    conformations=0,
                    vqe_energy=None,
                    top_compound=None,
                    summary=self.tr(
                        "도킹할 화합물이 없습니다. MolScreen_Agent 결과 또는 parameters.smiles를 제공하세요.",
                        "No compounds to dock. Provide MolScreen_Agent results or parameters.smiles."),
                ).model_dump(),
                reasoning=self.tr(
                    "입력 화합물 SMILES 없음 — MolScreen_Agent ranked_compounds 또는 parameters.smiles 필요",
                    "No input compound SMILES — MolScreen_Agent ranked_compounds or parameters.smiles required",
                ),
                next_suggested_agents=["ADMET_Calc_Agent"],
                metadata=self.quantum_metadata(False),
            )

        # ----------------------------------------------------------------
        # Step 2: RDKit classical docking
        # ----------------------------------------------------------------
        await self.emit_progress(
            f"화합물 {len(smiles_list)}개 3D embedding + MMFF94 최적화 계산 중...",
            {"phase": "compute", "n_compounds": len(smiles_list)},
        )

        rdkit_available = True
        binding_scores: list[BindingScoreEntry] = []

        try:
            from rdkit import Chem  # noqa: F401 — 가용 여부 확인
        except ImportError:
            rdkit_available = False
            logger.warning("RDKit 미설치 — 3D docking 불가. 설치 후 재실행하세요.")

        if not rdkit_available:
            return AgentOutput(
                agent_name=self.agent_name,
                status="partial",
                result=MolDockOutput(
                    binding_scores=[],
                    conformations=0,
                    vqe_energy=None,
                    top_compound=None,
                    summary=self.tr("RDKit 미설치 — 설치 후 재실행하세요.",
                                    "RDKit is not installed — install it and run again."),
                ).model_dump(),
                reasoning=(
                    self.tr(
                        "RDKit 미설치 — 3D conformer 생성 및 MMFF94 최적화를 수행할 수 없습니다. "
                    "'pip install rdkit' 로 설치한 후 재실행하세요.",
                        "RDKit not installed — cannot generate 3D conformers or run MMFF94 optimization. "
                        "Install with 'pip install rdkit' and re-run.",
                    )
                ),
                next_suggested_agents=["ADMET_Calc_Agent"],
                metadata=self.quantum_metadata(False),
            )

        # RDKit 사용 가능 — 화합물별 도킹
        for smi in smiles_list:
            try:
                entry = _rdkit_dock_one(smi)
                binding_scores.append(entry)
            except ImportError:
                # 루프 중 ImportError는 이미 위에서 처리됨 — 재발 시 중단
                rdkit_available = False
                break
            except Exception as e:
                logger.debug(f"Docking failed for {smi[:30]}: {e}")
                binding_scores.append(
                    BindingScoreEntry(
                        smiles=smi, score=0.0, mmff_energy=None, n_conformers=0, embed_ok=False
                    )
                )

        # score 오름차순 정렬 (낮을수록 강한 결합 → 음수가 앞)
        binding_scores.sort(key=lambda x: x.score)
        conformations = sum(1 for e in binding_scores if e.embed_ok)

        # ----------------------------------------------------------------
        # Step 3: 선택적 VQE ΔG 계산
        # ----------------------------------------------------------------
        quantum_used = False
        vqe_energy: float | None = None
        circuit_diagram_b64: str | None = None

        if self.quantum_available():
            try:
                from config.settings import get_settings
                wires = get_settings().quantum_wires  # 기본 4
                vqe_energy = _vqe_binding_energy(wires=wires, device=self.build_quantum_device())
                quantum_used = vqe_energy is not None
                if quantum_used:
                    circuit_diagram_b64 = self._create_circuit_diagram()
            except Exception as e:
                logger.warning(f"VQE 보강 실패 (classical 유지): {e}")

        # ----------------------------------------------------------------
        # Step 4: 결과 조립 및 반환
        # ----------------------------------------------------------------
        top = binding_scores[0].smiles if binding_scores else None
        top_score = binding_scores[0].score if binding_scores else None
        embed_rate = (
            f"{conformations}/{len(binding_scores)}" if binding_scores else "0/0"
        )

        vqe_str = f", VQE ΔG={vqe_energy} kcal/mol" if vqe_energy is not None else ""
        summary = (
            f"화합물 {len(binding_scores)}개 도킹 완료 (3D 성공: {embed_rate}). "
            f"최고 후보: score={top_score}{vqe_str}."
        )

        await self.emit_progress(
            f"도킹 완료: {conformations}개 3D 형태 생성, 최고 후보 score={top_score}{vqe_str}",
            {
                "phase": "complete",
                "conformations": conformations,
                "top_score": top_score,
                "quantum_used": quantum_used,
            },
        )

        output = MolDockOutput(
            binding_scores=binding_scores,
            conformations=conformations,
            vqe_energy=vqe_energy,
            top_compound=top,
            summary=summary,
        )

        return AgentOutput(
            agent_name=self.agent_name,
            status="success",
            result=output.model_dump(),
            reasoning=(
                self.tr(
                    f"MMFF94 3D docking 완료: {len(binding_scores)}개 화합물, "
                f"3D embedding 성공 {conformations}개"
                + (f", VQE ΔG={vqe_energy} kcal/mol (4-qubit)" if quantum_used else ""),
                    f"MMFF94 3D docking complete: {len(binding_scores)} compounds, "
                    f"{conformations} successful 3D embeddings"
                    + (f", VQE ΔG={vqe_energy} kcal/mol (4-qubit)" if quantum_used else ""),
                )
            ),
            next_suggested_agents=["ADMET_Calc_Agent"],
            metadata={
                **self.quantum_metadata(quantum_used),
                **({"circuit_diagram_b64": circuit_diagram_b64} if circuit_diagram_b64 else {}),
            },
        )

    # ----------------------------------------------------------------
    # Helpers
    # ----------------------------------------------------------------

    def _collect_previous_results(self, input: AgentInput) -> dict[str, Any]:
        """이전 에이전트 결과 수집 (success/partial 모두)"""
        results: dict[str, Any] = {}
        for prev in input.previous_results:
            if prev.status in ("success", "partial") and prev.result:
                results[prev.agent_name] = prev.result
        for key, val in input.context.items():
            if key not in results and isinstance(val, dict):
                results[key] = val
        return results

    def _extract_smiles(
        self, previous_results: dict[str, Any], input: AgentInput
    ) -> list[str]:
        """
        SMILES 리스트 수집 우선순위:
        1. parameters.smiles (직접 제공 리스트)
        2. MolScreen_Agent → ranked_compounds[].smiles
        3. previous_results의 모든 에이전트에서 smiles 필드 탐색
        """
        seen: set[str] = set()
        smiles: list[str] = []

        def _add(s: str) -> None:
            s = s.strip()
            if s and s not in seen:
                seen.add(s)
                smiles.append(s)

        # 1. parameters에서 직접 제공
        param_smiles = input.parameters.get("smiles", [])
        if isinstance(param_smiles, str):
            _add(param_smiles)
        elif isinstance(param_smiles, list):
            for s in param_smiles:
                if isinstance(s, str):
                    _add(s)

        # 2. MolScreen_Agent ranked_compounds
        mol_screen = previous_results.get("MolScreen_Agent", {})
        if isinstance(mol_screen, dict):
            for entry in mol_screen.get("ranked_compounds", []):
                if isinstance(entry, dict):
                    smi = entry.get("smiles") or entry.get("canonical_smiles")
                    if isinstance(smi, str):
                        _add(smi)
            # top-level smiles 리스트도 확인
            for smi in mol_screen.get("smiles", []):
                if isinstance(smi, str):
                    _add(smi)

        # 3. 기타 이전 에이전트 결과에서 smiles 탐색
        for agent_name, result in previous_results.items():
            if agent_name == "MolScreen_Agent":
                continue
            if not isinstance(result, dict):
                continue
            # 직접 smiles 필드
            for field in ("smiles", "canonical_smiles", "compound_smiles"):
                val = result.get(field)
                if isinstance(val, str):
                    _add(val)
                elif isinstance(val, list):
                    for s in val:
                        if isinstance(s, str):
                            _add(s)
            # 리스트 필드 내 dict에서 smiles 탐색
            for list_field in ("compounds", "ranked_compounds", "hits", "molecules"):
                for entry in result.get(list_field, []):
                    if isinstance(entry, dict):
                        smi = (
                            entry.get("smiles")
                            or entry.get("canonical_smiles")
                            or entry.get("compound_smiles")
                        )
                        if isinstance(smi, str):
                            _add(smi)

        return smiles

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
                                for k in ("title", "name", "smiles", "description",
                                          "finding", "accession", "function"):
                                    if k in item and item[k]:
                                        details.append(f"{k}: {str(item[k])[:80]}")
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
        """VQE 회로도를 base64 PNG로 반환 (대표 파라미터 사용)."""
        try:
            import pennylane as qml
            import pennylane.numpy as np

            wires = 4
            coeffs = [1.0] * wires + [0.5] * (wires - 1)
            obs = [qml.PauliZ(i) for i in range(wires)] + [
                qml.PauliZ(i) @ qml.PauliZ(i + 1) for i in range(wires - 1)
            ]
            H = qml.Hamiltonian(coeffs, obs)
            # 시각화 전용 — 항상 로컬 default.qubit 고정 (settings.quantum_backend를 안 따름, 의도적)
            dev = qml.device("default.qubit", wires=wires)

            @qml.qnode(dev)
            def circuit(params):
                for i in range(wires):
                    qml.RY(params[i], wires=i)
                for i in range(wires - 1):
                    qml.CNOT(wires=[i, i + 1])
                return qml.expval(H)

            params = np.array([0.1, 0.2, 0.3, 0.4])
            return self.draw_circuit_to_b64(
                circuit,
                (params,),
                title="VQE Circuit — Binding Energy ΔG (4 qubits)\nRY Ansatz + CNOT Entangling",
            )
        except Exception as e:
            logger.warning(f"MolDock circuit diagram 생성 실패: {e}")
            return None

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출 (이 에이전트는 LLM 미사용, 호환성 유지용)"""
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
            return {}


# ---------------------------------------------------------------------------
# CLI 진입점
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    MolDockAgent.cli_main()

# Domain-Specific Agents Module
"""
도메인 특화 에이전트 (35개 + 계산 레이어 4개)

- molecular/: 분자생물학 (Cloning, Expression, Purification, Data) ✅
- immunology/: 면역/세포치료 (Immune_Cell, CAR_Design, Cytokine, Cell_Therapy, Flow_Cytometry) ✅
- omics/: 유전체/오믹스 (NGS, Transcriptome, SingleCell, Proteomics, Integration, Biomarker, Survival) ✅
- aging/: 노화/대사 (Aging, Metabolism, Epigenetics) ✅
- microbiome/: 마이크로바이옴 (Microbiome, Taxonomy, Metabolome, Host_Interaction) ✅
- synbio/: 합성생물학 (Circuit, Metabolic_Eng, Parts, DBTL) ✅
- drug/: 신약개발 전략 (Target, Compound, Docking, ADMET) ✅
- drug_analytics/: 신약개발 계산 분석 (DrugTargetScore, MolScreen, ADMETCalc — MolDock 은 ver.1 제외) ✅
- infectious/: 감염병 (Pathogen, Vaccine, Diagnostics) ✅
"""

from .molecular import CloningAgent, ExpressionAgent, PurificationAgent, MolDataAgent
from .immunology import (
    ImmuneCellAgent, CARDesignAgent, CytokineAgent,
    CellTherapyAgent, FlowCytometryAgent,
)
from .omics import (
    NGSAgent, TranscriptomeAgent, SingleCellAgent,
    ProteomicsAgent, IntegrationAgent, BiomarkerAgent, SurvivalAgent,
)
from .aging import AgingAgent, MetabolismAgent, EpigeneticsAgent
from .microbiome import MicrobiomeAgent, TaxonomyAgent, MetabolomeAgent, HostInteractionAgent
from .synbio import CircuitAgent, MetabolicEngAgent, PartsAgent, DBTLAgent
from .drug import TargetAgent, CompoundAgent, DockingAgent, ADMETAgent
from .drug_analytics import DrugTargetScoreAgent, MolScreenAgent, ADMETCalcAgent
from .infectious import PathogenAgent, VaccineAgent, DiagnosticsAgent

__all__ = [
    "CloningAgent",
    "ExpressionAgent",
    "PurificationAgent",
    "MolDataAgent",
    "ImmuneCellAgent",
    "CARDesignAgent",
    "CytokineAgent",
    "CellTherapyAgent",
    "FlowCytometryAgent",
    "NGSAgent",
    "TranscriptomeAgent",
    "SingleCellAgent",
    "ProteomicsAgent",
    "IntegrationAgent",
    "BiomarkerAgent",
    "SurvivalAgent",
    "AgingAgent",
    "MetabolismAgent",
    "EpigeneticsAgent",
    "MicrobiomeAgent",
    "TaxonomyAgent",
    "MetabolomeAgent",
    "HostInteractionAgent",
    "CircuitAgent",
    "MetabolicEngAgent",
    "PartsAgent",
    "DBTLAgent",
    "TargetAgent",
    "CompoundAgent",
    "DockingAgent",
    "ADMETAgent",
    "DrugTargetScoreAgent",
    "MolScreenAgent",
    "ADMETCalcAgent",
    "PathogenAgent",
    "VaccineAgent",
    "DiagnosticsAgent",
]

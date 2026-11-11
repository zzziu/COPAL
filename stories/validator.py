"""Story Template Validator"""
from dataclasses import dataclass, field as dataclass_field
from enum import Enum
from typing import Any

from loguru import logger

from .schemas import StoryTemplate


class ValidationLevel(str, Enum):
    """검증 결과 레벨"""

    ERROR = "error"  # 실행 불가
    WARNING = "warning"  # 실행 가능하지만 주의 필요
    INFO = "info"  # 정보성 메시지


@dataclass
class ValidationResult:
    """검증 결과"""

    template_id: str
    level: ValidationLevel
    code: str
    message: str
    field_name: str = ""
    details: dict[str, Any] = dataclass_field(default_factory=dict)


@dataclass
class ValidationReport:
    """검증 보고서"""

    results: list[ValidationResult] = dataclass_field(default_factory=list)

    @property
    def errors(self) -> list[ValidationResult]:
        """에러 목록"""
        return [r for r in self.results if r.level == ValidationLevel.ERROR]

    @property
    def warnings(self) -> list[ValidationResult]:
        """경고 목록"""
        return [r for r in self.results if r.level == ValidationLevel.WARNING]

    @property
    def is_valid(self) -> bool:
        """에러가 없으면 유효"""
        return len(self.errors) == 0

    @property
    def has_warnings(self) -> bool:
        """경고가 있는지"""
        return len(self.warnings) > 0

    def add(self, result: ValidationResult) -> None:
        """결과 추가"""
        self.results.append(result)

    def to_dict(self) -> dict[str, Any]:
        """dict 변환"""
        return {
            "is_valid": self.is_valid,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "results": [
                {
                    "template_id": r.template_id,
                    "level": r.level.value,
                    "code": r.code,
                    "message": r.message,
                    "field": r.field_name,
                }
                for r in self.results
            ],
        }


class StoryValidator:
    """
    Story Template 검증기

    검증 항목:
        1. 스키마 유효성 (Pydantic에서 처리)
        2. 에이전트 가용성
        3. 워크플로우 종속성
        4. Intent/Entity 일관성
    """

    # 레지스트리를 못 읽을 때만 쓰는 하한선.
    #
    # 예전에는 이 집합이 "구현된 에이전트 목록" 그 자체였다. 손으로 관리하는
    # 사본이라 실제 구현과 어긋나도 아무도 모른다 — 에이전트를 지워도 검증은
    # 통과하고, 새로 추가하면 그 에이전트를 쓰는 템플릿이 UNKNOWN_AGENT 로
    # 거부된다. web/config.py 의 IMPLEMENTED_STORIES 와 같은 구조였다.
    #
    # 지금은 __init__ 에서 ToolRegistry 를 읽어 인스턴스에 덮어쓴다. 이 집합은
    # 레지스트리가 비어 있을 때(에이전트 모듈을 import 하지 않은 부분 import,
    # 주로 테스트) 전부 거부되는 사태를 막는 용도로만 남는다.
    _FALLBACK_AGENTS = {
        # System agents
        "Intent_Analyzer",
        "Story_Matcher",
        "Orchestrator",
        "Story_Generator",
        # Core agents
        "Literature_Agent",
        "Sequence_Agent",
        "Structure_Agent",
        "Knowledge_Agent",
        "Hypothesis_Agent",
        "Inference_Agent",
        "Protocol_Agent",
        "Recommendation_Agent",
        "Coding_Agent",
        # Domain agents - Molecular Biology
        "Cloning_Agent",
        "Expression_Agent",
        "Purification_Agent",
        "Data_Agent",
        # Domain agents - Immunology
        "Immune_Cell_Agent",
        "CAR_Design_Agent",
        "Cytokine_Agent",
        "Cell_Therapy_Agent",
        "Flow_Cytometry_Agent",
        # Domain agents - Omics
        "NGS_Agent",
        "Transcriptome_Agent",
        "SingleCell_Agent",
        "Proteomics_Agent",
        "Integration_Agent",
        "Biomarker_Agent",
        "Survival_Agent",
        # Domain agents - Aging
        "Aging_Agent",
        "Metabolism_Agent",
        "Epigenetics_Agent",
        # Domain agents - Microbiome
        "Microbiome_Agent",
        "Taxonomy_Agent",
        "Metabolome_Agent",
        "Host_Interaction_Agent",
        # Domain agents - Synthetic Biology
        "Circuit_Agent",
        "Metabolic_Eng_Agent",
        "Parts_Agent",
        "DBTL_Agent",
        # Domain agents - Drug Discovery
        "Target_Agent",
        "Compound_Agent",
        "Docking_Agent",
        "ADMET_Agent",
        # Domain agents - Drug Analytics (계산 분석 레이어)
        "DrugTarget_Score_Agent",
        "MolScreen_Agent",
        "ADMET_Calc_Agent",
        # Domain agents - Infectious Disease
        "Pathogen_Agent",
        "Vaccine_Agent",
        "Diagnostics_Agent",
    }

    # 클래스 수준 접근(StoryValidator.AVAILABLE_AGENTS)을 위한 하한선.
    # 실제로 쓰이는 값은 __init__ 이 인스턴스에 덮어쓴다.
    AVAILABLE_AGENTS = _FALLBACK_AGENTS
    KNOWN_AGENTS = _FALLBACK_AGENTS

    # 유효한 Intent 목록
    VALID_INTENTS = {
        "protein_function",
        "sequence_analysis",
        "structure_prediction",
        "gene_expression",
        "pathway_analysis",
        "literature_search",
        "drug_target",
        "disease_association",
        "protein_interaction",
        "mutation_analysis",
        "biomarker_discovery",
        "general_question",
        "experimental_protocol",
        "network_analysis",
        "functional_annotation",
        "protein_structure",
        "domain_analysis",
        "mechanism",
        # IMM intents
        "immune_profiling",
        "car_design",
        "cell_therapy",
        "cytokine_analysis",
        "flow_cytometry",
        "immunotherapy",
        # OMI intents
        "ngs_analysis",
        "transcriptome_analysis",
        "singlecell_analysis",
        "proteomics",
        "multi_omics",
        "biomarker_discovery_omics",
        "survival_analysis",
        "rna_seq",
        "scrna_seq",
        # AGE intents
        "aging_analysis",
        "senescence",
        "metabolism_analysis",
        "epigenetics_analysis",
        # MIC intents
        "microbiome_analysis",
        "metagenomics",
        "diversity_analysis",
        "taxonomic_classification",
        "metabolomics_analysis",
        "metabolite_profiling",
        "host_microbiome_interaction",
        "immune_modulation",
        "gut_barrier",
        # SYN intents
        "gene_circuit_design",
        "metabolic_engineering",
        "bioparts_assembly",
        "dbtl_cycle",
        "synthetic_biology",
        # DRG intents
        "drug_discovery",
        "compound_screening",
        "molecular_docking",
        "admet_prediction",
        "lead_optimization",
        "druggability_scoring",
        "virtual_screening",
        "molecular_docking_calc",
        "admet_calculation",
        # INF intents
        "pathogen_analysis",
        "antimicrobial_resistance",
        "vaccine_design",
        "immunogenicity",
        "diagnostic_development",
        # Sequence discovery intents
        "sequence_discovery",
        "sequence_search",
    }

    # 유효한 Entity 타입
    VALID_ENTITY_TYPES = {
        "proteins",
        "genes",
        "diseases",
        "drugs",
        "pathways",
        "organisms",
        "cell_types",
        "tissues",
        "techniques",
        "chemicals",
        # Microbiome entities
        "microbiome",
        "environment",
        "diversity",
        "metabolite",
        "host",
        "interaction",
        "immune",
        # General entities
        "pathway",
        "keywords",
    }

    def __init__(self) -> None:
        names = self._live_agent_names()
        # KNOWN(이름을 아는가)과 AVAILABLE(구현돼 있는가)의 구분은 전 에이전트가
        # 구현된 시점부터 의미가 없어졌다(둘이 같은 집합을 가리켜 UNAVAILABLE_AGENT
        # 분기는 도달 불가였다). 레지스트리에 있으면 곧 구현된 것이므로 그대로 둔다.
        self.AVAILABLE_AGENTS = names
        self.KNOWN_AGENTS = names

    @classmethod
    def _live_agent_names(cls) -> set[str]:
        """살아 있는 ToolRegistry 에서 에이전트 이름을 읽는다.

        Story_Generator.available_agents() 와 같은 방식이다. 지연 import 인
        이유는 stories 가 agents 를 모듈 수준에서 끌어오지 않게 하기 위해서다
        (agents.system.story_matcher 가 stories 를 import 한다).

        레지스트리는 에이전트 클래스가 정의될 때(@ToolRegistry.register) 채워지므로
        그 모듈들을 먼저 불러야 한다. "비어 있으면 폴백" 만으로는 부족하다 —
        agents.system.story_matcher 하나만 import 된 상태처럼 부분적으로 채워진
        경우가 실제로 있고(테스트), 그때는 비어 있지 않으니 가드를 통과한 뒤
        45개를 전부 UNKNOWN_AGENT 로 거부해 버린다.

        import 자체가 실패하는 경우에만 하드코딩 하한선으로 떨어진다.
        """
        try:
            import importlib
            import pkgutil

            import agents
            from agents.base.registry import ToolRegistry

            for mod in pkgutil.walk_packages(agents.__path__, "agents."):
                try:
                    importlib.import_module(mod.name)
                except Exception as e:
                    logger.debug(f"에이전트 모듈 {mod.name} import 실패: {e}")

            names = set(ToolRegistry.list_agents())
        except Exception as e:  # pragma: no cover - import 실패는 예외적이다
            logger.warning(f"ToolRegistry 를 읽지 못해 하한선 목록을 쓴다: {e}")
            return set(cls._FALLBACK_AGENTS)

        if not names:
            logger.warning(
                "ToolRegistry 가 비어 있다 — 에이전트 모듈을 하나도 불러오지 "
                "못했다. 하드코딩 하한선 목록으로 검증한다."
            )
            return set(cls._FALLBACK_AGENTS)

        missing = set(cls._FALLBACK_AGENTS) - names
        if missing:
            logger.warning(
                f"하한선 목록에는 있으나 레지스트리에 없는 에이전트: {sorted(missing)}"
            )
        return names

    def validate(self, template: StoryTemplate) -> ValidationReport:
        """
        단일 템플릿 검증

        Args:
            template: StoryTemplate

        Returns:
            ValidationReport
        """
        report = ValidationReport()

        # 1. 에이전트 가용성 검증
        self._validate_agents(template, report)

        # 2. 워크플로우 종속성 검증
        self._validate_workflow_dependencies(template, report)

        # 3. Intent 검증
        self._validate_intents(template, report)

        # 4. Entity 타입 검증
        self._validate_entities(template, report)

        # 5. ID-Stream 일관성
        self._validate_id_stream_consistency(template, report)

        return report

    def validate_all(self, templates: list[StoryTemplate]) -> dict[str, ValidationReport]:
        """
        여러 템플릿 검증

        Args:
            templates: 템플릿 목록

        Returns:
            템플릿 ID → ValidationReport 매핑
        """
        reports = {}
        for template in templates:
            reports[template.id] = self.validate(template)
        return reports

    def _validate_agents(self, template: StoryTemplate, report: ValidationReport) -> None:
        """에이전트 가용성 검증"""
        for step in template.workflow:
            agent = step.agent

            if agent not in self.KNOWN_AGENTS:
                report.add(ValidationResult(
                    template_id=template.id,
                    level=ValidationLevel.ERROR,
                    code="UNKNOWN_AGENT",
                    message=f"Unknown agent: {agent}",
                    field_name="workflow",
                    details={"agent": agent},
                ))
            elif agent not in self.AVAILABLE_AGENTS:
                # 알려진 에이전트지만 미구현
                level = ValidationLevel.INFO if step.optional else ValidationLevel.WARNING
                report.add(ValidationResult(
                    template_id=template.id,
                    level=level,
                    code="UNAVAILABLE_AGENT",
                    message=f"Agent not yet implemented: {agent}",
                    field_name="workflow",
                    details={"agent": agent, "optional": step.optional},
                ))

    def _validate_workflow_dependencies(
        self, template: StoryTemplate, report: ValidationReport
    ) -> None:
        """워크플로우 종속성 검증"""
        defined_agents = set()

        for i, step in enumerate(template.workflow):
            # 종속 에이전트가 이전에 정의되었는지 확인
            for dep in step.depends_on:
                if dep not in defined_agents:
                    report.add(ValidationResult(
                        template_id=template.id,
                        level=ValidationLevel.ERROR,
                        code="INVALID_DEPENDENCY",
                        message=f"Step {i+1} depends on '{dep}' which is not defined before",
                        field_name="workflow",
                        details={
                            "step": i + 1,
                            "agent": step.agent,
                            "missing_dependency": dep,
                        },
                    ))

            defined_agents.add(step.agent)

    def _validate_intents(self, template: StoryTemplate, report: ValidationReport) -> None:
        """Intent 검증"""
        all_intents = template.intents.primary + template.intents.secondary

        for intent in all_intents:
            if intent not in self.VALID_INTENTS:
                report.add(ValidationResult(
                    template_id=template.id,
                    level=ValidationLevel.WARNING,
                    code="UNKNOWN_INTENT",
                    message=f"Unknown intent type: {intent}",
                    field_name="intents",
                    details={"intent": intent, "valid_intents": list(self.VALID_INTENTS)},
                ))

    def _validate_entities(self, template: StoryTemplate, report: ValidationReport) -> None:
        """Entity 타입 검증"""
        all_entities = template.entities.required + template.entities.optional

        for entity in all_entities:
            if entity not in self.VALID_ENTITY_TYPES:
                report.add(ValidationResult(
                    template_id=template.id,
                    level=ValidationLevel.WARNING,
                    code="UNKNOWN_ENTITY_TYPE",
                    message=f"Unknown entity type: {entity}",
                    field_name="entities",
                    details={"entity": entity, "valid_types": list(self.VALID_ENTITY_TYPES)},
                ))

    def _validate_id_stream_consistency(
        self, template: StoryTemplate, report: ValidationReport
    ) -> None:
        """ID와 Stream 일관성 검증"""
        expected_prefix = template.stream
        if not template.id.startswith(expected_prefix):
            report.add(ValidationResult(
                template_id=template.id,
                level=ValidationLevel.ERROR,
                code="ID_STREAM_MISMATCH",
                message=f"ID '{template.id}' does not match stream '{template.stream}'",
                field_name="id",
                details={"id": template.id, "stream": template.stream},
            ))


# 기본 인스턴스
_default_validator: StoryValidator | None = None


def get_default_validator() -> StoryValidator:
    """기본 검증기 인스턴스 반환"""
    global _default_validator
    if _default_validator is None:
        _default_validator = StoryValidator()
    return _default_validator

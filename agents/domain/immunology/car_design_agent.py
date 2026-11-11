"""CAR Design Agent - CAR-T 세포치료제 구조 설계, scFv/hinge/TM/signaling 도메인 최적화"""
import json
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_CAR_COMPONENTS: list[dict] | None = None

def _load_car_components() -> list[dict]:
    """car_components.json 로드 (한 번만 읽고 캐싱)"""
    global _CAR_COMPONENTS
    if _CAR_COMPONENTS is not None:
        return _CAR_COMPONENTS

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "imm" / "car_components.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _CAR_COMPONENTS = json.load(f)
        logger.info(f"Loaded {len(_CAR_COMPONENTS)} CAR components from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load CAR components: {e}")
        _CAR_COMPONENTS = []
    return _CAR_COMPONENTS


# === Input/Output Schemas ===

class CARDesignInput(FlexibleModel):
    """CAR Design Agent 입력 스키마"""

    query: str = Field(..., description="CAR-T 설계 대상 또는 연구 질문")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )


class CARDesignOutput(FlexibleModel):
    """CAR Design Agent 출력 스키마"""

    target_antigen: dict[str, Any] = Field(
        default_factory=dict,
        description="항원 정보, 발현 패턴, 종양 특이성",
    )
    car_architecture: list[dict[str, Any]] = Field(
        default_factory=list,
        description="scFv/hinge/TM/signaling 도메인 조합 순위",
    )
    safety_features: dict[str, Any] = Field(
        default_factory=dict,
        description="자살 유전자, on/off 스위치, 안전 메커니즘",
    )
    manufacturing_considerations: dict[str, Any] = Field(
        default_factory=dict,
        description="벡터 시스템, 형질도입 효율",
    )
    clinical_context: str = Field(
        default="",
        description="임상 적용 맥락 요약",
    )

    scope_note: str = Field(
        default_factory=lambda: tr(
            "형질도입 효율은 벡터 역가, 세포 상태, MOI 에 따라 달라집니다. 이 분석은 그 값을 추정하지 않으며, 예비 형질도입으로 확인해야 합니다. "
            "hinge 길이도 아미노산 수로 적지 않습니다 — 구조물마다 잘라 쓰는 범위가 달라 숫자가 달라지므로 도메인 이름으로 지정합니다. "
            "결합 친화도(Kd) 역시 측정 형식에 따라 값이 달라져 수치로 적지 않습니다 — SPR 또는 BLI 로 측정해야 합니다.",
            "Transduction efficiency depends on vector titre, cell state and MOI. This analysis does not estimate it; confirm with a pilot transduction. "
            "Hinge length is not given as an amino-acid count either: the segment used differs between constructs, so the domain is named instead. "
            "Binding affinity (Kd) is likewise omitted as a number, since it varies with the assay format; measure it by SPR or BLI."),
        description="이 분석이 추정하지 않는 값과 그 이유")


_DROP_KEYS = frozenset({"length_aa", "length_AA", "hinge_length_aa", "binding_affinity"})


def drop_hinge_lengths(obj: Any) -> Any:
    """근거 없이 숫자로 적히는 칸을 지운다 — hinge 길이(아미노산 수)와 결합 친화도(Kd).

    프롬프트에서 예시값을 뺐지만 출력 칸이 ``list[dict[str, Any]]`` 라
    칸 선언만으로는 아무것도 막지 못한다 (2026-11-03 인용 작업에서 얻은 교훈).
    LLM 이 그래도 적으면 여기서 지운다. 도메인 이름은 그대로 둔다 —
    "CD8α hinge" 가 어느 서열인지는 이 분야에서 정해져 있어 숫자가
    더 알려주는 것이 없고, 구조물마다 잘라 쓰는 범위가 달라 숫자만 틀린다.

    Kd 도 같은 이유다. 같은 scFv 라도 측정 형식(scFv/IgG, SPR/BLI)에 따라 값이
    달라지므로 조회할 정답이 없다. 기준선 실측(2026-11-04)에서 6회 중 2회
    "Kd ~ 10 nM", "Kd ~ 1 nM" 을 지어냈다. ``car_components.json`` 에
    ``binding_affinity_kd_nm`` 이 있지만 출처 칸이 없어 프롬프트에도 넣지 않는다.

    이름이 같은 진짜 값과 섞이지 않도록 호출자가 ``car_architecture`` 안에서만
    부른다. ``protein_facts`` 의 ``length_aa`` 는 UniProt 서열에서 센 실제
    길이라 같은 이름이지만 지우면 안 된다 (DBTL throughput 과 같은 함정).
    """
    if isinstance(obj, dict):
        return {k: drop_hinge_lengths(v) for k, v in obj.items() if k not in _DROP_KEYS}
    if isinstance(obj, list):
        return [drop_hinge_lengths(v) for v in obj]
    return obj


# === Prompts ===

CAR_DESIGN_PROMPT = """당신은 CAR-T 세포치료제 구조를 설계하는 면역세포치료 전문가입니다.

연구 질문, 이전 분석 결과, 그리고 사용 가능한 CAR 구성요소 레퍼런스를 참고하여
최적의 CAR 구조를 설계하세요.

## 연구 질문 / 설계 대상
{query}

## 이전 분석 결과
{previous_results}

## CAR 구성요소 레퍼런스
{reference_data}

## 설계 가이드라인
1. 표적 항원의 종양 특이성, 발현 패턴, 정상 조직 발현 여부를 분석하세요
2. scFv → hinge → transmembrane → costimulatory → CD3ζ 순서로 도메인을 선택하세요
3. 각 도메인 선택의 과학적 근거를 명확히 기술하세요
4. 최소 2개 이상의 CAR 구조 후보를 순위별로 제안하세요
5. 안전 메커니즘 (자살 유전자, on/off 스위치 등)을 반드시 포함하세요
6. 임상 적용 시 고려사항과 제조 전략을 제시하세요

## 중요: 실제 임상 개발에 활용 가능한 수준의 구체적인 CAR 설계를 작성하세요
- scFv의 클론명, 종 유래, 인간화 여부를 명시하세요
- 결합 친화도(Kd)는 **수치로 적지 마세요.** 같은 scFv 라도 측정 형식(scFv/IgG, SPR/BLI)에
  따라 값이 달라져 측정해야 생깁니다. 필요하면 "고친화도/중간" 처럼 정성으로만 쓰고,
  친화도가 세포독성·지속성에 미치는 영향은 서술로 설명하세요
- hinge/TM 도메인의 스페이서 길이와 유연성이 에피토프 접근성에 미치는 영향을 설명하세요
- 길이는 아미노산 수로 적지 마세요. 구조물마다 잘라 쓰는 범위가 달라 숫자가 달라집니다.
  도메인 이름(예: CD8α hinge)으로 지정하고, 길이는 짧음/중간/긺으로만 표현하세요
- 2세대 vs 3세대 CAR 구조의 장단점을 비교하세요

JSON 형식으로 응답하세요:
{{
    "target_antigen": {{
        "name": "표적 항원 이름",
        "expression_pattern": "종양 및 정상 조직 발현 패턴",
        "tumor_specificity": "높음/중간/낮음",
        "normal_tissue_expression": "정상 조직 발현 여부 및 위치",
        "rationale": "표적 항원 선택 근거 (3문장 이상)"
    }},
    "car_architecture": [
        {{
            "rank": 1,
            "name": "CAR 구조 명칭 (예: 2nd-gen anti-CD19 4-1BB CAR)",
            "scfv": {{
                "clone": "scFv 클론명",
                "target": "표적 항원",
                "origin": "종 유래",
                "humanized": true
            }},
            "hinge": {{
                "domain": "hinge 도메인 (예: CD8α hinge)",
                "spacer_length": "짧음/중간/긺",
                "rationale": "선택 근거"
            }},
            "transmembrane": {{
                "domain": "TM 도메인",
                "rationale": "선택 근거"
            }},
            "costimulatory": {{
                "domain": "공자극 도메인",
                "generation": "2nd/3rd",
                "rationale": "선택 근거"
            }},
            "signaling": "CD3ζ",
            "overall_rationale": "이 구조를 추천하는 종합 근거 (3문장 이상)",
            "advantages": ["장점1", "장점2"],
            "limitations": ["제한점1"]
        }}
    ],
    "safety_features": {{
        "primary_switch": {{
            "name": "자살 유전자/스위치 이름",
            "mechanism": "작동 메커니즘",
            "activation_time": "활성화 소요 시간"
        }},
        "additional_strategies": ["추가 안전 전략1", "추가 안전 전략2"],
        "risk_mitigation": "CRS/ICANS 등 주요 부작용 관리 방안"
    }},
    "manufacturing_considerations": {{
        "vector_system": "렌티바이러스/레트로바이러스/비바이러스 등",
        "cell_source": "T세포 원천 (자가/동종)",
        "expansion_protocol": "T세포 증식 프로토콜 개요",
        "quality_attributes": ["주요 품질 속성1", "주요 품질 속성2"]
    }},
    "clinical_context": "임상 적용 맥락 및 개발 단계 요약 (3문장 이상)"
}}
"""


@ToolRegistry.register
class CARDesignAgent(BaseAgent):
    """
    표적 항원 및 이전 분석 결과를 받아 CAR-T 세포치료제 구조를 LLM으로 설계하는 에이전트

    - scFv/hinge/transmembrane/costimulatory/signaling 도메인 최적 조합 설계
    - 다중 CAR 구조 후보 순위 제안
    - 안전 메커니즘 (자살 유전자, on/off 스위치) 설계
    - 제조 전략 및 임상 적용 맥락 제시
    - CAR 구성요소 레퍼런스 DB 참조
    """

    agent_name: ClassVar[str] = "CAR_Design_Agent"
    description: ClassVar[str] = (
        "CAR-T 세포치료제 구조 설계, scFv/hinge/TM/signaling 도메인 최적화를 수행합니다"
    )
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["car_t", "immunotherapy", "cell_engineering", "scfv_design"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = CARDesignInput
    output_schema: ClassVar = CARDesignOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """CAR-T 세포치료제 구조 설계"""
        query = input.query
        logger.info(f"Designing CAR-T construct for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)

        try:
            # Progress 1: 이전 결과 수집
            sources = list(previous_results.keys())
            await self.emit_progress(
                f"이전 분석 결과 {len(sources)}개 수집, CAR 구조 설계 준비 중...",
                {"phase": "collect", "sources": sources},
            )

            # CAR 구성요소 레퍼런스 로드
            components = _load_car_components()
            reference_text = self._format_reference_data(components)

            prompt = CAR_DESIGN_PROMPT.format(
                query=query,
                previous_results=self._format_previous_results(previous_results),
                reference_data=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                f"CAR 구성요소 {len(components)}개 레퍼런스 참조, LLM 기반 CAR 구조 설계 중...",
                {"phase": "llm_generate", "components_count": len(components)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)
            result_data["car_architecture"] = drop_hinge_lengths(
                result_data.get("car_architecture", []))

            output_data = CARDesignOutput(
                target_antigen=result_data.get("target_antigen", {}),
                car_architecture=result_data.get("car_architecture", []),
                safety_features=result_data.get("safety_features", {}),
                manufacturing_considerations=result_data.get("manufacturing_considerations", {}),
                clinical_context=result_data.get("clinical_context", ""),
            )

            architecture_count = len(output_data.car_architecture)
            antigen_name = output_data.target_antigen.get("name", "N/A")

            # Progress 3: 완료 보고
            await self.emit_progress(
                f"CAR 구조 설계 완료: {architecture_count}개 후보 구조 생성 (표적: {antigen_name})",
                {"phase": "complete", "architecture_count": architecture_count},
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"CAR-T 구조 설계 완료: 표적 항원 {antigen_name}, "
                f"{architecture_count}개 CAR 구조 후보 제안, "
                f"안전 메커니즘 포함",
                    f"CAR-T design complete: target antigen {antigen_name}, "
                    f"{architecture_count} candidate CAR architectures proposed, "
                    f"including safety mechanisms",
                ),
                next_suggested_agents=["Cell_Therapy_Agent"],
                metadata={
                    "architecture_count": architecture_count,
                    "target_antigen": antigen_name,
                    "components_referenced": len(components),
                },
            )

        except Exception as e:
            logger.error(f"CAR-T construct design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"CAR-T 구조 설계 실패: {str(e)}",
                    f"CAR-T design failed: {str(e)}",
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

    def _format_reference_data(self, components: list[dict]) -> str:
        """CAR 구성요소 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not components:
            return "(CAR 구성요소 레퍼런스 없음)"

        grouped: dict[str, list[dict]] = {}
        for comp in components:
            ctype = comp.get("component_type", "unknown")
            grouped.setdefault(ctype, []).append(comp)

        parts = []
        for ctype, items in grouped.items():
            parts.append(f"\n### {ctype.upper()} 도메인")
            for c in items:
                name = c.get("name", "N/A")
                notes = c.get("notes", c.get("mechanism", c.get("signaling_characteristics", "")))
                advantages = ", ".join(c.get("advantages", [])[:3])
                used_in = ", ".join(c.get("used_in", c.get("approved_products", c.get("clinical_trials", [])))[:2])
                parts.append(
                    f"- **{name}**: {notes[:120]}"
                    + (f" | 장점: {advantages}" if advantages else "")
                    + (f" | 사용: {used_in}" if used_in else "")
                )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for CAR design response")
        return {
            "target_antigen": {
                "name": self.tr("JSON 파싱 실패", "JSON parsing failed"),
                "expression_pattern": "",
                "tumor_specificity": "",
                "rationale": "",
            },
            "car_architecture": [],
            "safety_features": {
                "primary_switch": {},
                "additional_strategies": [],
                "risk_mitigation": "",
            },
            "manufacturing_considerations": {
                "vector_system": "",
                "cell_source": "",
                "expansion_protocol": "",
                "quality_attributes": [],
            },
            "clinical_context": self.tr("JSON 파싱 실패로 임상 맥락 생성 불가", "Clinical context unavailable (JSON parsing failed)"),
        }


# CLI 진입점
if __name__ == "__main__":
    CARDesignAgent.cli_main()

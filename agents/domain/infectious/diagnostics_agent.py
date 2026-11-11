"""Diagnostics Agent - 감염병 진단법 설계, 분자진단 프로토콜, 혈청학적 검사, 현장진단(POCT) 전략

LOD·분석적 민감도는 **그 실험실의 시약·장비·검체로 측정해야 생기는 값**이라 어떤
공개 DB 에도 정답이 없다. 그래서 조회해 채우지 않고 세 가지로 다룬다.
  1) 프롬프트에서 수치 작성을 막고 LOD 의 정의를 박는다
  2) 그래도 쓰면 ``mark_measured()`` 가 표시를 붙인다 (값은 지우지 않는다)
  3) 대신 측정 절차 표를 ``db_facts`` 로 첨부한다

**설계 목표·검체 수에는 표시를 붙이지 않는다.** "민감도 98% 이상을 목표로" 는 측정
결과가 아니라 연구자가 정하는 값이고, 프롬프트가 애초에 그것을 요구한다. Flow 의
``viability_threshold_percent`` 를 남긴 판단(2026-11-03)과 같은 규칙이다.
"""
import json
import re
from pathlib import Path
from typing import Any, ClassVar

from pydantic import Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, ToolRegistry, FlexibleModel, parse_json_response
from agents.base.fact_common import db_fact_table, mark_measured, tr


# === Pseudo Data Loader (모듈 레벨 캐싱) ===

_METHODS_CACHE: list[dict] | None = None


def _load_diagnostic_methods() -> list[dict]:
    """diagnostic_methods.json 로드 (한 번만 읽고 캐싱)"""
    global _METHODS_CACHE
    if _METHODS_CACHE is not None:
        return _METHODS_CACHE

    data_path = (
        Path(__file__).parent.parent.parent.parent
        / "data" / "reference" / "inf" / "diagnostic_methods.json"
    )
    try:
        with open(data_path, "r", encoding="utf-8") as f:
            _METHODS_CACHE = json.load(f)
        logger.info(f"Loaded {len(_METHODS_CACHE)} diagnostic methods from {data_path}")
    except Exception as e:
        logger.warning(f"Failed to load diagnostic methods: {e}")
        _METHODS_CACHE = []
    return _METHODS_CACHE


# === 측정해야 나오는 값 표시 ===

# 표시를 붙일 칸. 이름을 바꾸면 조용히 아무 일도 안 하므로 스키마와 함께 고칠 것
# (ADMET 의 `vd` ≠ `volume_of_distribution` 사건 — tests 가 대조한다).
MEASURED_KEYS = frozenset({"sensitivity_analysis", "clinical_validation"})

# 숫자: 소수·범위("95-99.9", "10~100", "10 to 100") 를 한 덩어리로 본다.
_NUM = r"\d+(?:[.,]\d+)?(?:\s*(?:[-~–]|to)\s*\d+(?:[.,]\d+)?)?"

# 연구자가 정하는 값. 이것이 가까이 있으면 측정 결과가 아니다.
# 숫자 앞뒤 어느 쪽에 와도 잡아야 한다 ("≥ 95%", "95% 이상").
# `가정|assum` 은 검체 수 산출의 입력이다 — 검정력 계산은 예상 성능을 가정해야
# 하므로 정상 서술이다 (2026-11-04 실측에서 과잉 표시로 확인).
# `설정`·`확보`·`기준` 은 단독으로 두지 않는다. 너무 흔해서 결과 문장까지 덮었다 —
# "임상 민감도 99.1% 를 확보하였습니다", "98.5%로 측정되었으며 이를 기준으로 판정합니다"
# 가 모두 빠져나갔다(2026-11-04 리뷰). 목표임을 드러내는 말만 남긴다.
_TARGET = re.compile(
    r"이상|이하|미만|초과|목표|≥|≤|>=|<=|"
    r"target|at least|or (?:higher|greater)|minimum|"
    r"신뢰\s*(?:구간|수준|도)|유의\s*수준|confidence (?:interval|level)|significance level|"
    r"가정|assum|power calculation|검정력|표본\s*크기|sample size",
    re.I,
)

# 희석계열 서술 — 프롬프트가 요구한 측정 방법이다. 매치 바로 뒤에서만 본다.
_DILUTION = re.compile(r"로?\s*(?:단계)?희석|희석하|dilut|serial", re.I)

# 규칙을 지켜 쓴 문장을 표시하지 않기 위한 제외. 프롬프트에 정의를 넣은 뒤
# 모델이 실제로 이렇게 쓴다 (2026-11-04 실측). 두 가지 모양이 나왔다.
#   1) 부정형 — "LOD 는 Ct 로 표현하지 않고 copies/mL 로 나타낸다"
#   2) 올바른 관계 — "Ct 값은 해당 농도에서 관측되는 값을 기록한다"
# 2) 는 측정 절차 표에 적은 내용 그대로다. 표시가 붙으면 규칙을 지킬수록
# 결과가 지저분해진다.
# `대신` 은 뺐다 — "Ct 35 로 설정했고 대신 농도 확인은 생략했습니다" 처럼
# 다른 것을 대신한다는 뜻으로도 쓰여 진짜 개념 오류를 가렸다(2026-11-04 리뷰).
# 영어 `instead of`·`rather than` 은 바로 그 자리에서 Ct 를 부정하는 쓰임이라 둔다.
_NEGATED = re.compile(
    r"하지\s*않|이\s*아니|가\s*아니|아닙니다|"
    r"\bnot\b|\bnever\b|rather than|instead of|"
    r"농도에서\s*관측|관측되는\s*값|해당\s*농도의\s*Ct|"
    r"observed at|corresponding (?:Ct|concentration)",
    re.I,
)


# 문장 끝. 처음에는 `[.。\n]` 이었는데 **소수점에서도 문장을 잘랐다** —
# "MBP 융합 시 42.5 + 43.6 = 86.1 kDa" 가 "6 = 86.1 kDa" 로 잘려, 앞쪽의 제외어가
# 보이지 않게 됐다(2026-11-04 계획 리뷰에서 재현).
#   - 마침표는 **앞뒤가 모두 숫자일 때만** 소수점으로 본다. 한쪽만 숫자면 문장 끝이다 —
#     "The LOD is 35. Next…" 처럼 숫자로 끝나는 문장을 다음 문장과 붙이면 안 된다
#   - 한 글자 약어(K. pneumoniae, E. coli, e.g., i.e.)와 ca. vs. cf. approx. Fig. et al.
#     뒤의 마침표는 끊지 않는다
_SENT_END = re.compile(
    r"[。\n]|"
    r"(?<!\b[A-Za-z])(?<!\bca)(?<!\bvs)(?<!\bcf)(?<!approx)(?<!\bFig)(?<!\bal)"
    r"(?:(?<!\d)\.|\.(?!\d))"
)


def _sentence_around(text: str, start: int, end: int) -> str:
    """매치를 품은 문장. 앞뒤 문장 부호까지만 잘라 낸다.

    글자 수로 창을 잡으면 **앞 문장의 단어가 뒤 문장을 가린다.**
    "민감도 목표는 95% 이상으로 설정합니다. 그러나 특이도는 99.8% 였습니다" 에서
    앞 절의 '목표' 가 뒤 절의 지어낸 측정 결과를 덮어 버렸다(2026-11-04 리뷰).
    """
    left = 0
    # finditer 에 endpos 를 주지 않는다 — endpos 를 주면 그 자리를 문자열 끝으로 보아
    # `(?!\d)` 가 실제로는 숫자가 뒤따르는데도 통과한다.
    for m in _SENT_END.finditer(text):
        if m.start() >= start:
            break
        left = m.end()
    right = _SENT_END.search(text, end)
    return text[left: right.end() if right else len(text)]


class _GuardedPattern:
    """정규식이 걸려도 제외 조건이 함께 걸리면 무시한다.

    ``mark_measured()`` 는 ``.search()`` 만 부르므로 compiled regex 자리에 그대로 쓴다.

    제외는 두 가지다.
      - ``exclude_sentence``: 매치를 품은 **문장 안**에서 찾는다. 설계 목표·통계
        설계값처럼 문장 전체의 성격을 바꾸는 말에 쓴다.
      - ``exclude_after``: 매치 **바로 뒤** 짧은 구간에서만 찾는다. 매치 안쪽 글자에
        걸리면 안 되는 말에 쓴다("serial dilution 을 통해 결정하며, 최소 10 copies/mL"
        에서 앞의 dilution 이 뒤의 지어낸 농도를 가리면 안 된다).
    """

    def __init__(self, pattern: re.Pattern,
                 exclude_sentence: re.Pattern | None = None,
                 exclude_after: re.Pattern | None = None,
                 tail: int = 15):
        self.pattern = pattern
        self.exclude_sentence = exclude_sentence
        self.exclude_after = exclude_after
        self.tail = tail

    def search(self, text: str):
        for m in self.pattern.finditer(text):
            if self.exclude_sentence is not None and self.exclude_sentence.search(
                    _sentence_around(text, m.start(), m.end())):
                continue
            if self.exclude_after is not None and self.exclude_after.search(
                    text[m.end(): m.end() + self.tail]):
                continue
            return m
        return None


# LOD 를 Ct 로 정의 — 개념 오류다. LOD 는 농도, Ct 는 사이클 수다.
# 부정문("Ct 로 표현하지 않고 copies/mL 로 적는다")은 제외한다.
_LOD_AS_CT = _GuardedPattern(
    re.compile(
        r"(?:LOD|검출\s*한계|limit of detection)[^.。\n]{0,40}\bCt\b"
        r"|\bCt\b[^.。\n]{0,40}(?:LOD|검출\s*한계|limit of detection)",
        re.I,
    ),
    exclude_sentence=_NEGATED,
)

# LOD 농도 값 — 측정해야 나온다. 단위 표기(μL·µL·uL)는 NFKC 로 이미 합쳐져 있다.
# **핵산증폭 단위만 넣으면 안 된다.** 이 에이전트는 혈청학적 검사·POCT 도 설계한다.
# 기준선이 RT-qPCR 질의 하나였던 탓에 ELISA 의 ng/mL, 바이러스 역가의 TCID50/mL,
# 항체가의 mIU/mL 이 전부 빠져나갔다(2026-11-04 리뷰).
_LOD_UNITS = (r"(?:copies|cp|CFU|PFU|TCID50|genome|mIU|IU|ng|pg|fg|μg|ug|nmol|pmol)"
              r"\s*/\s*[mμu]?L")
_LOD_CONC = _GuardedPattern(
    re.compile(
        r"(?:LOD|검출\s*한계|limit of detection)[^.。\n]{0,50}"
        r"(?:" + _NUM + r"|10\s*\^\s*\d+)\s*" + _LOD_UNITS,
        re.I,
    ),
    exclude_after=_DILUTION,
)

# LOD 정의에 쓰이는 "95% 검출률" 은 성능 수치가 아니다.
_DETECTION_RATE = re.compile(r"\s*(?:검출\s*률|검출\s*율|검출률이|detection rate)", re.I)

# 성능 수치 — 설계 목표가 아니라 결과로 적은 것만.
# 쉼표를 건너뛰지 않는다. 절을 넘어가면 엉뚱한 숫자를 민감도로 읽는다 —
# "민감도는 희석계열을 이용하여 측정하며, 최소 95% 검출률이" 에서 뒤 절의
# 검출률을 성능으로 잡았다(2026-11-04 리뷰 수정 중 발견).
_PERF_RESULT = _GuardedPattern(
    re.compile(
        r"(?:민감도|특이도|양성\s*예측도|음성\s*예측도|정확도|재현성|재현율|일치율|"
        r"sensitivity|specificity|accuracy|precision|PPV|NPV)[^.。\n,、]{0,25}?"
        + _NUM + r"\s*%",
        re.I,
    ),
    exclude_sentence=_TARGET,
    exclude_after=_DETECTION_RATE,
)

MEASURED_PATTERNS: tuple[Any, ...] = (_LOD_AS_CT, _LOD_CONC, _PERF_RESULT)


def measured_params_table() -> dict:
    """측정 절차 표. 행은 호출 때마다 만든다 — ``tr()`` 이 현재 응답 언어를 보기 때문에
    모듈 상수로 미리 만들어 둘 수 없다.

    마지막 Ct 행이 개념 교정을 표 안에 박아 둔다 — 프롬프트가 지켜지지 않아도
    화면에는 남는다.
    """
    rows = [
        (("LOD", "LOD"),
         ("검사법에 따름 — 핵산증폭 copies/mL, 배양 CFU/mL, 면역측정 ng/mL·mIU/mL",
          "depends on the assay — copies/mL (NAAT), CFU/mL (culture), ng/mL or mIU/mL (immunoassay)"),
         ("표준물질 희석계열을 농도별 20회 반복해 95% 이상 검출되는 최저 농도 "
          "(CLSI EP17-A2: LoB → LoD 2단계). 단위는 검사법이 정한다",
          "Serial dilutions of a reference standard, 20 replicates per level; "
          "lowest concentration detected ≥95% of the time (CLSI EP17-A2: LoB → LoD)"),
         ("측정 필요", "must be measured")),
        (("분석적 민감도", "Analytical sensitivity"), ("%", "%"),
         ("LOD 근방 농도에서 반복 측정", "Replicate testing near the LOD"),
         ("측정 필요", "must be measured")),
        (("임상 민감도·특이도", "Clinical sensitivity/specificity"), ("%", "%"),
         ("확진 코호트와 대조군 대비", "Against a confirmed cohort and controls"),
         ("측정 필요", "must be measured")),
        (("검체 수", "Sample size"), ("명", "subjects"),
         ("목표 성능·신뢰수준·허용 하한에서 산출",
          "Derived from target performance, confidence level and lower bound"),
         ("설계 결정", "design decision")),
        (("Ct", "Ct"), ("회", "cycles"),
         ("LOD 농도에서 관측되는 값 — LOD 자체가 아니다",
          "Observed at the LOD concentration — not the LOD itself"),
         ("측정 결과", "measurement output")),
    ]
    return db_fact_table(
        title=tr("측정해야 나오는 값과 결정 방법", "Values that must be measured"),
        source=tr("CLSI EP17-A2 (검출한계 산출 지침)", "CLSI EP17-A2 (limits of detection)"),
        rows=[{tr("항목", "Item"): tr(*item),
               tr("단위", "Unit"): tr(*unit),
               tr("결정 방법", "How it is determined"): tr(*how),
               tr("상태", "Status"): tr(*status)}
              for item, unit, how, status in rows],
        note=tr("이 분석은 이 값들을 산출하지 않는다. 그 검사법에서 측정해야 생긴다.",
                "This analysis does not produce these values; they must be measured for the assay."),
    )


# === Input/Output Schemas ===

class DiagnosticsInput(FlexibleModel):
    """Diagnostics Agent 입력 스키마"""

    query: str = Field(..., description="감염병 진단 관련 연구 질문 또는 진단법 설계 요청")
    context: dict[str, Any] = Field(
        default_factory=dict, description="이전 분석 결과 컨텍스트"
    )
    diagnostic_method: str = Field(
        default="", description="진단 방법 유형 (예: RT_PCR, LAMP, ELISA, lateral_flow, CRISPR_based 등)"
    )
    target_pathogen: str = Field(
        default="", description="표적 병원체 (예: SARS-CoV-2, Mycobacterium tuberculosis, HIV 등)"
    )


class DiagnosticsOutput(FlexibleModel):
    """Diagnostics Agent 출력 스키마"""

    # 측정 절차 표 ({title, source, rows, note}) — LLM 출력과 별개.
    # 결과 화면(_report_section_domain)이 읽는 키는 db_facts 와 protein_facts 뿐이라
    # 다른 이름을 쓰면 화면에 나오지 않는다.
    db_facts: list[dict[str, Any]] = Field(
        default_factory=list, description="측정해야 나오는 값과 결정 방법 표"
    )

    method_selection: str = Field(
        default="", description="최적 진단법 선택 및 근거"
    )
    assay_design: str = Field(
        default="", description="검사법 설계 (프라이머/프로브, 항원/항체, 프로토콜)"
    )
    sensitivity_analysis: str = Field(
        default="", description="민감도/특이도 분석 및 분석적 성능 평가"
    )
    clinical_validation: str = Field(
        default="", description="임상 검증 전략 및 성능 평가 계획"
    )
    implementation_strategy: str = Field(
        default="", description="현장 구현 전략 (POCT, 실험실, 자동화 등)"
    )
    recommendations: str = Field(
        default="", description="종합 추천 사항 및 후속 연구 방향"
    )


# === Prompts ===

DIAGNOSTICS_PROMPT = """당신은 감염병 진단법 설계 및 분자진단 프로토콜 전문가입니다.
RT-PCR, LAMP, CRISPR 기반 검출, ELISA, 측면유동면역분석(lateral flow), 혈청학적 검사,
미세유체 현장진단(POCT), 차세대 시퀀싱(NGS/mNGS), 바이오센서 등 다양한 진단 기술에 대한
깊은 지식을 보유하고 있습니다.

연구 질문, 이전 분석 결과, 그리고 진단법 레퍼런스 데이터를 참고하여
최적의 감염병 진단 전략을 수립하고 검사법을 설계하세요.

## 연구 질문
{query}

## 진단 방법 유형
{diagnostic_method}

## 표적 병원체
{target_pathogen}

## 이전 분석 결과
{previous_results}

## 진단법 레퍼런스 데이터
{reference_data}

## 분석 가이드라인
1. 표적 병원체와 임상 상황에 최적화된 진단법을 선택하고 근거를 제시하세요
2. 검사법 설계 (프라이머/프로브 설계, 항원/항체 선정, 프로토콜)를 구체적으로 작성하세요
3. 분석적 성능 (민감도, 특이도, LOD, 동적 범위)을 **측정하는 방법**을 서술하세요
4. 임상 검증 전략 (검체 수, 비교 검사법, 성능 목표)을 수립하세요
5. 현장 구현 (POCT 적용, 자동화, 품질관리, 규제 요건)을 고려하세요

## 중요
- 진단 목적 (선별, 확진, 모니터링, 역학조사)에 따른 최적 검사법을 구분하세요
- 자원 제한 환경(resource-limited setting)에서의 적용 가능성을 고려하세요
- WHO/KFDA/FDA 등 규제 요건과 IVD 인허가 경로를 포함하세요

## 수치 작성 규칙 (반드시 지킬 것)
- **LOD(검출한계)는 95% 이상 검출되는 최저 "농도"** 이며 copies/mL 또는 CFU/mL 로 적습니다.
  Ct 는 그 농도에서 **관측되는 결과**이지 LOD 가 아닙니다. "LOD 를 Ct 값으로 설정한다" 는
  표현은 틀렸습니다 — 두 값은 단위가 다릅니다.
- **LOD 와 분석적 민감도의 구체적 수치를 쓰지 마십시오.** 이 값들은 그 검사법의 시약·장비·
  검체로 측정해야 비로소 생깁니다. 측정 방법과 판정 기준만 서술하십시오.
- 성능 **목표**(예: "민감도 95% 이상을 목표로 한다")와 검체 수는 연구자가 정하는 값이므로
  적어도 됩니다. 다만 검체 수는 목표 성능·신뢰수준·허용 하한에서 산출한다는 근거를 함께
  쓰십시오.

JSON 형식으로 응답하세요:
{{
    "method_selection": "최적 진단법 선택 근거, 진단 목적별 검사법 조합, 대안 방법 비교 분석 (3문장 이상)",
    "assay_design": "검사법 설계 상세: 타겟 유전자/항원, 프라이머/프로브 설계 전략, 반응 조건, 양/음성 대조, 내부 대조 (3문장 이상)",
    "sensitivity_analysis": "LOD·분석적 민감도를 어떻게 측정하는지(희석계열, 반복 수, 판정 기준), 동적 범위, 교차 반응성, 간섭 물질 분석. 구체적 수치는 쓰지 않는다 (3문장 이상)",
    "clinical_validation": "임상 검증 계획: 대상 검체 수와 그 산출 근거, 비교 검사법(comparator), 통계 분석, 성능 목표, 다기관 검증 (3문장 이상)",
    "implementation_strategy": "현장 구현 전략: POCT vs 중앙실험실, 자동화 수준, 품질관리(QC/QA), 교육 계획, 규제 인허가 경로 (3문장 이상)",
    "recommendations": "종합 추천: 단기/중기/장기 실행 계획, 후속 연구 방향, 기술 개선 사항, 비용-효과 분석 (3문장 이상)"
}}
"""


@ToolRegistry.register
class DiagnosticsAgent(BaseAgent):
    """
    감염병 진단법 설계 및 분자진단 프로토콜 에이전트

    - 최적 진단법 선택 및 근거 분석 (분자진단, 면역진단, 배양, POCT)
    - 검사법 설계 (프라이머/프로브, 항원/항체, 반응 조건)
    - 분석적/임상적 성능 평가 (민감도, 특이도, LOD)
    - 임상 검증 전략 수립
    - 현장 구현 및 규제 인허가 전략
    """

    agent_name: ClassVar[str] = "Diagnostics_Agent"
    description: ClassVar[str] = "감염병 진단법 설계, 분자진단 프로토콜, 혈청학적 검사, 현장진단(POCT) 전략"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "domain"
    tags: ClassVar[list[str]] = ["diagnostics", "molecular_diagnostics", "serology", "POCT", "infectious_disease"]

    llm_model_type: ClassVar[str] = "balanced"

    input_schema: ClassVar = DiagnosticsInput
    output_schema: ClassVar = DiagnosticsOutput

    async def run(self, input: AgentInput) -> AgentOutput:
        """감염병 진단법 설계 및 분석"""
        query = input.query
        logger.info(f"Designing diagnostics for: {query[:50]}...")

        previous_results = self._collect_previous_results(input)
        diagnostic_method = input.parameters.get("diagnostic_method", "")
        target_pathogen = input.parameters.get("target_pathogen", "")

        try:
            # Progress 1: 참조 데이터 조회
            await self.emit_progress(
                "🔍 진단법 참조 데이터 조회 중...",
                {"phase": "collect", "sources": list(previous_results.keys())},
            )

            # 진단법 레퍼런스 로드
            methods = _load_diagnostic_methods()
            relevant_methods = self._find_relevant_methods(
                methods, diagnostic_method, target_pathogen, query
            )
            reference_text = self._format_reference_data(relevant_methods)

            prompt = self._build_prompt(
                query=query,
                diagnostic_method=diagnostic_method,
                target_pathogen=target_pathogen,
                previous_results=previous_results,
                reference_text=reference_text,
            )

            # Progress 2: LLM 생성 시작
            await self.emit_progress(
                "🔬 진단 프로토콜 설계 및 분석 중...",
                {"phase": "llm_generate", "methods_count": len(relevant_methods)},
            )

            llm_client = await self.get_llm_client()
            response = await llm_client.generate(
                prompt=prompt,
                temperature=0.4,
            )

            result_data = self._parse_json_response(response)

            # 측정해야 나오는 값을 LLM 이 적었으면 표시한다. 값은 지우지 않는다.
            measured_fields = mark_measured(
                result_data, MEASURED_KEYS, MEASURED_PATTERNS
            )
            if measured_fields:
                logger.info(
                    f"Diagnostics: 측정값 표시 {len(measured_fields)}칸 {measured_fields}"
                )

            output_data = DiagnosticsOutput(
                db_facts=[measured_params_table()],
                method_selection=result_data.get("method_selection", ""),
                assay_design=result_data.get("assay_design", ""),
                sensitivity_analysis=result_data.get("sensitivity_analysis", ""),
                clinical_validation=result_data.get("clinical_validation", ""),
                implementation_strategy=result_data.get("implementation_strategy", ""),
                recommendations=result_data.get("recommendations", ""),
            )

            # Progress 3: 완료 보고
            await self.emit_progress(
                "✅ 진단법 설계 완료",
                {"phase": "complete", "diagnostic_method": diagnostic_method, "target_pathogen": target_pathogen},
            )

            method_label = diagnostic_method if diagnostic_method else "종합 진단 전략"
            pathogen_label = target_pathogen if target_pathogen else "범용"

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=self.tr(
                    f"감염병 진단법 설계 완료: {method_label} ({pathogen_label}) — "
                f"검사법 설계, 성능 평가, 임상 검증 전략, 구현 전략 포함 "
                f"({len(relevant_methods)}종 레퍼런스 참조)",
                    f"Infectious disease diagnostic designed: {method_label} ({pathogen_label}) — "
                    f"including assay design, performance evaluation, clinical validation strategy, implementation strategy "
                    f"(referencing {len(relevant_methods)} reference methods)",
                ),
                next_suggested_agents=["Recommendation_Agent"],
                metadata={
                    "diagnostic_method": diagnostic_method,
                    "target_pathogen": target_pathogen,
                    "methods_referenced": len(relevant_methods),
                    # 표시가 붙은 칸 이름 — 나중에 빈도를 셀 수 있다
                    # (ADMET 의 unsourced_fields 와 같은 관례)
                    "measured_fields": measured_fields,
                },
            )

        except Exception as e:
            logger.error(f"Diagnostics design failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=self.tr(
                    f"진단법 설계 실패: {str(e)}",
                    f"Diagnostic design failed: {str(e)}",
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

    def _find_relevant_methods(
        self,
        methods: list[dict],
        diagnostic_method: str,
        target_pathogen: str,
        query: str,
    ) -> list[dict]:
        """질문과 관련된 진단법 필터링 (관련성 높은 것 우선, 없으면 전체 반환)"""
        if not methods:
            return []

        if not diagnostic_method and not target_pathogen:
            return methods

        scored: list[tuple[int, dict]] = []
        search_terms = (diagnostic_method + " " + target_pathogen + " " + query).lower()

        for m in methods:
            score = 0
            method_type = m.get("type", "").lower()
            method_name = m.get("name", "").lower()
            method_desc = m.get("description", "").lower()
            method_apps = " ".join(m.get("applications", [])).lower()

            # 타입 직접 매칭
            if diagnostic_method and diagnostic_method.lower() in method_type:
                score += 10
            # 이름/설명에 진단법 키워드 포함
            if diagnostic_method:
                for kw in diagnostic_method.lower().split("_"):
                    if kw in method_name or kw in method_desc:
                        score += 3
            # 병원체 키워드가 applications에 포함
            if target_pathogen:
                for kw in target_pathogen.lower().split():
                    if kw in method_apps or kw in method_desc:
                        score += 5
            # 쿼리 키워드 매칭
            for kw in search_terms.split():
                if len(kw) > 2 and (kw in method_name or kw in method_desc or kw in method_apps):
                    score += 1

            scored.append((score, m))

        scored.sort(key=lambda x: x[0], reverse=True)

        # 점수가 있는 항목만 반환, 없으면 전체
        relevant = [m for s, m in scored if s > 0]
        return relevant if relevant else methods

    def _build_prompt(
        self,
        query: str,
        diagnostic_method: str,
        target_pathogen: str,
        previous_results: dict[str, Any],
        reference_text: str,
    ) -> str:
        """LLM 프롬프트 구성"""
        return DIAGNOSTICS_PROMPT.format(
            query=query,
            diagnostic_method=diagnostic_method if diagnostic_method else "not specified",
            target_pathogen=target_pathogen if target_pathogen else "not specified",
            previous_results=self._format_previous_results(previous_results),
            reference_data=reference_text,
        )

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

    def _format_reference_data(self, methods: list[dict]) -> str:
        """진단법 레퍼런스를 프롬프트용 텍스트로 포맷팅"""
        if not methods:
            return "(진단법 레퍼런스 없음)"

        parts = []
        for m in methods:
            applications = ", ".join(m.get("applications", [])[:3])
            advantages = ", ".join(m.get("advantages", [])[:2])
            sensitivity = m.get("sensitivity_range", "N/A")
            specificity = m.get("specificity_range", "N/A")
            tat = m.get("turnaround_time", "N/A")
            parts.append(
                f"- **{m['name']}** ({m.get('type', 'unknown')}): "
                f"{m.get('description', '')[:80]} | "
                f"민감도={sensitivity} | 특이도={specificity} | "
                f"소요시간={tat} | "
                f"적용={applications} | "
                f"장점={advantages}"
            )
        return "\n".join(parts)

    def _parse_json_response(self, response: str) -> dict[str, Any]:
        """LLM 응답에서 JSON 추출"""
        result = parse_json_response(response)
        if result is not None:
            return result
        logger.warning("JSON parse failed for diagnostics design response")
        return {
            "method_selection": "",
            "assay_design": "",
            "sensitivity_analysis": "",
            "clinical_validation": "",
            "implementation_strategy": "",
            "recommendations": "",
        }


# CLI 진입점
if __name__ == "__main__":
    DiagnosticsAgent.cli_main()

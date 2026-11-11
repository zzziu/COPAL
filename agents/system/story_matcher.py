"""Story Matcher Agent - Intent 기반 Story Template 매칭"""
import json
import re
from typing import Any, ClassVar

from pydantic import BaseModel, Field
from loguru import logger

from agents.base import BaseAgent, AgentInput, AgentOutput, IntentVector, StoryMatch, ToolRegistry
from agents.base.fact_common import tr
from stories import StoryRegistry


# === Input/Output Schemas ===

class StoryMatcherInput(BaseModel):
    """Story Matcher 입력 스키마"""

    intent_vector: dict[str, Any] = Field(
        ..., description="Intent Analyzer의 분석 결과"
    )
    max_matches: int = Field(3, description="최대 매칭 수")


class StoryMatcherOutput(BaseModel):
    """Story Matcher 출력 스키마"""

    matches: list[dict[str, Any]] = Field(
        default_factory=list, description="매칭된 Story Template 목록"
    )
    best_match: dict[str, Any] | None = Field(
        None, description="최적 매칭 (score >= 0.8)"
    )
    action: str = Field(
        ...,
        description="권장 액션: execute (실행), select (사용자 선택), generate (새로 생성)",
    )


# === Story Template 정의 ===
# YAML 파일에서 로드하며, 로드 실패 시 하드코딩된 fallback 사용

FALLBACK_TEMPLATES = [
    {
        "id": "MOL_01",
        "name": "신규 단백질 기능 예측",
        "description": "새로 발견된 단백질의 기능을 문헌, 서열, 구조 분석을 통해 예측합니다",
        "intents": ["protein_function", "sequence_analysis", "structure_prediction"],
        "required_entities": ["proteins", "genes"],
        "workflow": ["Literature_Agent", "Sequence_Agent", "Structure_Agent", "Inference_Agent"],
        "tags": ["protein", "function", "prediction"],
    },
    {
        "id": "MOL_02",
        "name": "유전자 발현 패턴 분석",
        "description": "특정 유전자의 발현 패턴과 조절 메커니즘을 분석합니다",
        "intents": ["gene_expression", "pathway_analysis"],
        "required_entities": ["genes"],
        "workflow": ["Literature_Agent", "Knowledge_Agent", "Inference_Agent"],
        "tags": ["gene", "expression", "regulation"],
    },
    {
        "id": "OMI_01",
        "name": "DEG 분석 및 경로 해석",
        "description": "차별 발현 유전자(DEG) 목록을 분석하고 관련 경로를 해석합니다",
        "intents": ["gene_expression", "pathway_analysis"],
        "required_entities": ["genes"],
        "workflow": ["Knowledge_Agent", "Literature_Agent", "Inference_Agent"],
        "tags": ["deg", "pathway", "enrichment"],
    },
    {
        "id": "LIT_01",
        "name": "문헌 기반 연구 동향 분석",
        "description": "특정 주제에 대한 최신 연구 동향을 문헌에서 분석합니다",
        "intents": ["literature_search"],
        "required_entities": [],
        "workflow": ["Literature_Agent", "Inference_Agent"],
        "tags": ["literature", "review", "trend"],
    },
    {
        "id": "DRG_01",
        "name": "약물 타겟 분석",
        "description": "특정 단백질/유전자의 약물 타겟으로서의 가능성을 분석합니다",
        "intents": ["drug_target", "protein_function"],
        "required_entities": ["proteins", "genes"],
        "workflow": ["Literature_Agent", "Knowledge_Agent", "Structure_Agent", "Inference_Agent"],
        "tags": ["drug", "target", "druggability"],
    },
    {
        "id": "DIS_01",
        "name": "질병-유전자 연관성 분석",
        "description": "특정 유전자와 질병 간의 연관성을 분석합니다",
        "intents": ["disease_association"],
        "required_entities": ["genes", "diseases"],
        "workflow": ["Literature_Agent", "Knowledge_Agent", "Inference_Agent"],
        "tags": ["disease", "association", "genetics"],
    },
]


def _display_name(template: dict, lang: str) -> str:
    """사용자에게 보일 템플릿 이름. 분류기가 보는 카탈로그와는 별개다 —
    카탈로그를 바꾸면 매칭 결과가 흔들리므로 출력에서만 영문을 쓴다."""
    if lang == "en":
        return template.get("name_en") or template.get("name", "")
    return template.get("name", "")


def _display_steps(template: dict, lang: str) -> list[dict]:
    """사용자에게 보일 단계 목록. 영문 모드에서는 각 단계 설명을 영어로 바꾼다.
    영어판이 없는 단계는 설명을 비운다 — 한국어를 그대로 두면 뒤 단계 LLM 프롬프트로도 샌다."""
    steps = template.get("_workflow_details", []) or []
    if lang != "en":
        return steps
    out = []
    for st in steps:
        if isinstance(st, dict):
            st = {**st, "description": st.get("description_en") or ""}
        out.append(st)
    return out


def _display_desc(template: dict, lang: str) -> str:
    """사용자에게 보일 템플릿 설명. 영문판이 없으면 빈 문자열 —
    한국어를 그대로 내보내면 뒤 단계 LLM 프롬프트로도 샌다(2026-12-22 실측)."""
    if lang == "en":
        return template.get("description_en") or ""
    return template.get("description", "")


def _load_story_templates() -> list[dict[str, Any]]:
    """
    StoryRegistry에서 템플릿 로드, 실패 시 fallback 사용

    Returns:
        legacy dict 형식의 템플릿 목록
    """
    try:
        templates = StoryRegistry.get_legacy_templates()
        if templates:
            logger.info(f"Loaded {len(templates)} templates from StoryRegistry")
            return templates
    except Exception as e:
        logger.warning(f"Failed to load templates from StoryRegistry: {e}")

    logger.info(f"Using {len(FALLBACK_TEMPLATES)} fallback templates")
    return FALLBACK_TEMPLATES


@ToolRegistry.register
class StoryMatcherAgent(BaseAgent):
    """
    Intent Vector를 기반으로 최적의 Story Template을 선택하는 시스템 에이전트

    매칭 로직:
    - score >= 0.8: 자동 실행
    - 0.5 <= score < 0.8: 사용자 선택
    - score < 0.5: 새로운 Story 생성
    """

    agent_name: ClassVar[str] = "Story_Matcher"
    description: ClassVar[str] = "Intent Vector를 기반으로 최적의 Story Template을 매칭합니다"
    version: ClassVar[str] = "1.0.0"
    category: ClassVar[str] = "system"
    tags: ClassVar[list[str]] = ["story", "matching", "workflow"]

    input_schema: ClassVar = StoryMatcherInput
    output_schema: ClassVar = StoryMatcherOutput

    # LLM 기반 매칭 (fast 모델), 실패 시 규칙 기반 fallback
    llm_model_type: ClassVar[str] = "fast"
    # 템플릿 ID 를 고르는 분류기다. 언어 지시가 붙으면 측정해 둔 매칭 결과가 흔들린다.
    follow_response_lang: ClassVar[bool] = False

    def __init__(self):
        super().__init__()
        self.templates = _load_story_templates()

    # Stream hint keywords for stream_score axis
    _STREAM_HINTS: ClassVar[dict[str, list[str]]] = {
        "MOL": ["클로닝", "정제", "발현 시스템", "프라이머", "벡터", "코돈 최적화", "단백질 구조",
                "cloning", "purification", "primer", "vector", "codon", "BRCA", "TP53", "UniProt"],
        "IMM": ["면역세포", "면역치료", "CAR-T", "세포치료", "사이토카인", "T세포", "NK세포", "항체", "유세포",
                "immune cell", "immunotherapy", "antibody", "CAR", "checkpoint", "CD19", "PD-1"],
        "OMI": ["RNA-seq", "DEG", "전사체", "오믹스", "시퀀싱", "단일세포", "프로테오믹스", "바이오마커",
                "transcriptome", "NGS", "genomics", "차등발현", "생존분석"],
        "AGE": ["노화", "텔로미어", "후성유전", "세포노화", "메틸화", "에이징",
                "senescence", "aging", "epigenetic", "telomere", "methylation"],
        "MIC": ["마이크로바이옴", "장내", "미생물", "프로바이오틱", "균총", "숙주",
                "microbiome", "gut", "16S", "metagenome", "dysbiosis"],
        "SYN": ["합성생물학", "대사공학", "회로 설계", "DBTL", "바이오파츠", "세포공장", "라이코펜", "대사 경로 엔지니어링",
                "metabolic engineering", "synthetic biology", "lycopene", "biofoundry"],
        "DRG": ["신약", "약물", "도킹", "ADMET", "스크리닝", "화합물", "타겟 발굴", "리드 최적화",
                "drug", "compound", "docking", "pharmacokinetics", "druggability"],
        "INF": ["감염병", "병원체", "백신", "SARS", "바이러스", "항생제", "내성", "면역원성", "항원 설계",
                "vaccine", "pathogen", "virus", "COVID", "AMR"],
    }

    # 1단계(연구 분야 선택)에서 LLM 에 보여줄 설명.
    # _STREAM_HINTS 는 규칙 매처가 문자열 대조에 쓰는 키워드 목록이고, 이쪽은
    # 사람이 읽는 설명이다. 둘을 합치지 않은 이유는 쓰임이 달라서다 — 키워드는
    # 짧고 배타적이어야 하고, 설명은 분야 전체를 포괄해야 한다.
    _STREAM_DESC: ClassVar[dict[str, str]] = {
        "MOL": "분자생물학 — 단백질·유전자의 서열/구조/기능, 클로닝·발현·정제",
        "OMI": "유전체·오믹스 — RNA-seq, 단일세포, 프로테오믹스, 바이오마커, 생존분석",
        "IMM": "면역·세포치료 — 면역세포, CAR-T, 사이토카인, 유세포분석",
        "AGE": "노화·대사 — 노화 바이오마커, 텔로미어, 후성유전, 대사경로",
        "MIC": "마이크로바이옴 — 장내 미생물 군집, 분류학, 미생물 대사체, 숙주 상호작용",
        "SYN": "합성생물학 — 유전자 회로, 대사공학, 바이오파츠, DBTL",
        "DRG": "신약개발 — 타겟 발굴, 화합물 스크리닝, 도킹, ADMET, 드러거빌리티",
        "INF": "감염병 — 병원체 게놈, 항생제 내성, 백신 항원 설계, 진단법",
    }

    # 상호작용 네트워크 질의 신호. PPI 템플릿 INF_01 은 예전 코드(Interaction
    # Network)를 이어받아 감염병(INF) 분야에 들어 있다. 분야 설명 어디에도
    # 상호작용이 없어서 1단계는 PPI 질의를 MOL/OMI 로 보내고, 그러면 INF_01 은
    # 후보에 오르지 못했다(PPI 질의 5개 × 3회 중 Top-3 진입 3/15). 분야를 옮기면
    # ID 접두사 검증이 깨지므로, 신호가 있을 때 고른 분야 후보에 INF_01 만 더한다.
    # "결합 파트너", "상호작용 상대", "interact with" 처럼 돌려 말한 질의도 잡는다.
    # 질의 113개 중 PPI 가 아닌 질의에 걸린 것은 0건, PPI 질의 12개 중 11개가
    # INF_01 을 Top-3 에 올린다(좁은 패턴일 때 7개). "붙는 파트너" 는 못 잡는다.
    _PPI_RE: ClassVar[re.Pattern] = re.compile(
        r"상호작용\s*(네트워크|파트너|상대|단백질)|결합\S*\s*(파트너|상대)|단백질\s*-?\s*단백질|인터랙톰"
        r"|\bPPI\b|\bSTRING\b|interactome|interact(s|ing|ion)?\s+(with|network|partners?)"
        r"|binding\s+partners?|protein[\s-]+protein",
        re.IGNORECASE,
    )

    async def run(self, input: AgentInput) -> AgentOutput:
        """
        Story Template 매칭

        Args:
            input: AgentInput with intent_vector in context or parameters

        Returns:
            AgentOutput with matched stories
        """
        # Intent Vector 추출
        lang = input.parameters.get("lang", "ko") if input.parameters else "ko"

        intent_data = (
            input.parameters.get("intent_vector")
            or input.context.get("intent_vector")
            or {}
        )

        if not intent_data:
            # 이전 결과에서 찾기
            for prev in input.previous_results:
                if prev.agent_name == "Intent_Analyzer" and prev.metadata:
                    intent_data = prev.metadata.get("intent_vector", {})
                    break

        if not intent_data:
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=("No intent vector was provided" if lang == "en"
                           else "Intent Vector가 제공되지 않았습니다"),
            )

        intent_vector = IntentVector.model_validate(intent_data)
        logger.info(f"Matching story for intent: {intent_vector.primary_intent}")


        try:
            # LLM 매칭 우선 시도
            matches = []
            try:
                matches = await self._match_templates_llm(input.query, intent_vector, lang=lang)
                if matches:
                    logger.info(f"LLM matching: {len(matches)} stories matched")
            except Exception as e:
                logger.warning(f"LLM matching failed, falling back to rules: {e}")

            # LLM 실패 시 규칙 기반 fallback
            #
            # 이 폴백은 조용히 일어나면 안 된다. 규칙 기반 점수는 템플릿의
            # intents 라벨과 Intent_Analyzer 가 내놓은 라벨을 직접 대조하는데,
            # 둘이 쓰는 어휘가 어긋나 있다. 분석기는 10종만 내놓고(프롬프트
            # 고정) 템플릿은 40종을 선언해, 45개 중 30개가 가중치 0.35 짜리
            # primary_intent 축에서 영구 0점이다. 실측하면 "CAR-T 세포치료제를
            # 설계하고 싶습니다" 에 IMM_04(정답)가 0.15 로 21위, MOL_10(단백질
            # 생산)이 0.65 로 1위가 된다 — 내용이 아니라 라벨이 우연히 맞는
            # 템플릿이 이긴다.
            #
            # 위의 except 는 로그를 남기지만 "예외 없이 빈 결과" 경로는 아무
            # 흔적도 남기지 않았다. 그래서 이상한 추천이 나와도 원인을 찾을
            # 단서가 없었다. 근본 수정(어휘 정렬) 전까지 최소한 흔적은 남긴다.
            if not matches:
                logger.warning(
                    "LLM matching returned no usable result — falling back to "
                    "rule-based scoring, which is known to mis-rank 30/45 "
                    f"templates (intent vocabulary mismatch). query={input.query[:60]!r}"
                )
                matches = self._match_templates(intent_vector, input.query, lang)

            # 결과 정렬 (점수 내림차순)
            matches.sort(key=lambda x: x["match_score"], reverse=True)

            # 최대 매칭 수 제한
            max_matches = input.parameters.get("max_matches", 3)
            matches = matches[:max_matches]

            # 액션 결정
            best_match = matches[0] if matches else None
            action = self._determine_action(best_match)

            output_data = StoryMatcherOutput(
                matches=matches,
                best_match=best_match if action == "execute" else None,
                action=action,
            )

            return AgentOutput(
                agent_name=self.agent_name,
                status="success",
                result=output_data.model_dump(),
                reasoning=(f"Matched stories: {len(matches)}, recommended action: {action}"
                           if lang == "en" else
                           f"매칭된 Story: {len(matches)}개, 권장 액션: {action}"),
                next_suggested_agents=["Orchestrator"] if action == "execute" else [],
                metadata={
                    "matches": matches,
                    "action": action,
                },
            )

        except Exception as e:
            logger.error(f"Story matching failed: {e}")
            return AgentOutput(
                agent_name=self.agent_name,
                status="error",
                result=None,
                reasoning=f"Story 매칭 실패: {str(e)}",
            )

    async def _pick_stream(self, query: str, lang: str = "ko") -> str | None:
        """1단계 — 45개가 아니라 연구 분야 8개 중 하나를 먼저 고른다.

        45지선다를 그대로 두면 정확도가 떨어진다. 정답을 항상 후보에 넣어 둔 채
        후보 수만 바꿔 실측하면 45개 73% / 15개 98% / 4개 100% 였다. 원인은
        프롬프트가 아니라 선택지 개수였다(프롬프트 조작 5가지는 전부 유의하지
        않았다).

        그래서 분야를 먼저 정해 후보를 3~11개로 줄인다. 실측으로 템플릿 정확도가
        33/45 → 39/45 로 올랐다.

        분야를 2개 고르게 하는 것도 재봤는데 오히려 나빴다(39/45 → 35/45) —
        1단계 적중이 40→39 로 떨어지고 후보도 6.9→12.6 으로 늘어 2단계가
        흐려졌다. 하나만 고르게 한다.

        Returns:
            스트림 코드, 또는 실패 시 None(호출부가 45개 전부로 폴백한다)
        """
        avail = sorted({t.get("_stream") or t["id"][:3] for t in self.templates}
                       & set(self._STREAM_DESC))
        if len(avail) < 2:
            return None

        # 키워드가 한 분야에만 2개 이상 걸리면 그 분야로 정하고 LLM 을 부르지
        # 않는다. 4B 모델은 "후성유전·바이오마커" 가 들어간 노화 질의를 OMI 로
        # 보냈는데(화면의 텔로미어 예시 버튼 ko·en 포함), 키워드로는 AGE 에만
        # 2~3개가 걸린다. 1개만 걸리거나 여러 분야에 걸리면 지금처럼 LLM 에 묻는다.
        # 실측(질의 53개 × 3회): 정답 44 → 48/53, 회귀 0, 159회 중 81회 LLM 생략.
        picked = self._keyword_stream(query, avail)
        if picked:
            logger.info(f"1단계: 연구 분야 {picked} 선택 (키워드)")
            return picked

        listing = "\n".join(f"- {c}: {self._STREAM_DESC[c]}" for c in avail)
        prompt = f"""다음 연구 질문이 어느 연구 분야에 속하는지 고르세요.

## 질문
{query}

## 연구 분야
{listing}

가장 적합한 분야 하나를 고르세요."""

        schema = {
            "type": "object",
            "properties": {"stream": {"type": "string", "enum": avail}},
            "required": ["stream"],
        }
        try:
            llm = await self.get_llm_client()
            raw = await llm.generate(prompt=prompt, temperature=0.3,
                                     max_tokens=120, response_format=schema)
            picked = (json.loads(raw) or {}).get("stream")
        except Exception as e:
            logger.warning(f"1단계(연구 분야 선택) 실패 — 45개 전부로 진행한다: {e}")
            return None

        if picked not in avail:
            # enum 제약이 걸려 있어 거의 일어나지 않지만, 모델·백엔드가 바뀌어
            # 제약이 무시되는 경우를 대비한다.
            logger.warning(f"1단계가 목록에 없는 분야를 냈다: {picked!r}")
            return None
        logger.info(f"1단계: 연구 분야 {picked} 선택")
        return picked

    def _keyword_stream(self, query: str, avail: list[str]) -> str | None:
        """_STREAM_HINTS 적중이 한 분야에만 2개 이상이면 그 분야, 아니면 None."""
        q = query.lower()
        hits = {s: n for s in avail
                if (n := sum(1 for h in self._STREAM_HINTS.get(s, []) if h.lower() in q))}
        if len(hits) == 1:
            (stream, n), = hits.items()
            if n >= 2:
                return stream
        return None

    def _build_story_catalog(
        self, lang: str = "ko", templates: list[dict[str, Any]] | None = None
    ) -> str:
        """스토리 템플릿을 LLM 프롬프트용 마크다운 테이블로 변환

        templates 를 주면 그 부분집합만 표로 만든다(1단계가 고른 분야).
        """
        lines = ["| ID | 이름 | 설명 | 워크플로우 |", "|---|---|---|---|"]
        for t in (self.templates if templates is None else templates):
            name = t.get("name_en", t["name"]) if lang == "en" else t["name"]
            # description 은 YAML 블록 스칼라라 여러 줄이다. 그대로 자르면
            # 줄바꿈이 딸려 들어가 표의 한 행이 두 줄로 쪼개진다(45개 중 43개).
            desc = " ".join(t.get("description", "").split())[:60]
            wf = " → ".join(
                a.replace("_Agent", "") for a in t.get("workflow", [])
            )
            lines.append(f"| {t['id']} | {name} | {desc} | {wf} |")
        return "\n".join(lines)

    async def _match_templates_llm(
        self, query: str, intent: IntentVector, lang: str = "ko"
    ) -> list[dict[str, Any]]:
        """LLM에 스토리 카탈로그를 주고 Top-3 추천받기.

        45개를 한 번에 놓고 고르게 하지 않는다. 먼저 연구 분야를 정해
        후보를 3~11개로 줄인 다음 그 안에서 고르게 한다(_pick_stream 주석 참고).
        분야 선택이 실패하면 예전처럼 45개 전부를 준다 — 회귀가 없도록.
        """
        stream = await self._pick_stream(query, lang=lang)
        subset = [t for t in self.templates
                  if (t.get("_stream") or t["id"][:3]) == stream] if stream else []
        if not subset:
            subset = list(self.templates)
        elif stream != "INF" and self._PPI_RE.search(query):
            # self.templates 는 건드리지 않는다 — 에이전트 인스턴스를 세션들이 같이 쓴다.
            subset += [t for t in self.templates if t["id"] == "INF_01"]
        catalog = self._build_story_catalog(lang=lang, templates=subset)

        # 엔티티 문자열 생성
        entities_parts = []
        for etype, evalues in intent.entities.items():
            if evalues:
                vals = evalues if isinstance(evalues, list) else [evalues]
                entities_parts.append(f"{etype}: {', '.join(str(v) for v in vals)}")
        entities_str = "; ".join(entities_parts) if entities_parts else "없음"

        prompt = f"""당신은 생명과학 연구 워크플로우 매칭 전문가입니다.

## 사용자 연구 질문
{query}

## 의도 분석 결과
- 주요 의도: {intent.primary_intent}
- 엔티티: {entities_str}

## 사용 가능한 연구 워크플로우
{catalog}

## 요청
위 질문에 가장 적합한 워크플로우를 1~3개 선택하세요.
선택 기준:
1. 질문의 연구 도메인과 워크플로우의 스트림이 일치하는지
2. 질문에서 요구하는 분석 유형이 워크플로우에 포함되는지
3. 추출된 엔티티가 워크플로우의 에이전트로 처리 가능한지

반드시 아래 JSON 배열만 응답하세요:
[{{"story_id": "ID", "confidence": 0.0~1.0, "reason": "선택 이유"}}]"""

        # story_id 를 후보 목록으로 제약한다. 이게 없으면 모델이 OMI_06 을
        # 쓰려다 OML_06 같은 없는 ID 를 만들어 내고(운영 로그 27건), 그게 전부
        # 걸러지면 빈 결과가 되어 규칙 폴백으로 떨어진다. "표에 있는 ID 를
        # 그대로 쓰라" 는 지시로도 남던 오타가 제약으로는 사라진다(57건 → 0건).
        subset_ids = sorted(t["id"] for t in subset)
        schema = {
            "type": "object",
            "properties": {
                "matches": {
                    "type": "array", "minItems": 1, "maxItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "story_id": {"type": "string", "enum": subset_ids},
                            "confidence": {"type": "number"},
                            "reason": {"type": "string"},
                        },
                        "required": ["story_id"],
                    },
                }
            },
            "required": ["matches"],
        }

        llm_client = await self.get_llm_client()
        response = await llm_client.generate(
            prompt=prompt,
            temperature=0.3,
            max_tokens=1000,
            response_format=schema,
        )

        # JSON 배열 파싱
        llm_matches = self._parse_llm_matches(response)
        if not llm_matches:
            return []

        # 템플릿 인덱스 빌드 (story_id → template)
        template_index = {t["id"]: t for t in self.templates}

        results = []
        seen: set[str] = set()
        for m in llm_matches:
            story_id = m.get("story_id", "")
            confidence = m.get("confidence", 0.5)
            reason = m.get("reason", "")

            template = template_index.get(story_id)
            if not template:
                logger.warning(f"LLM returned unknown story_id: {story_id}")
                continue
            # 모델이 같은 ID 를 두 번 내는 경우가 있다(159회 중 1~2회,
            # 예: INF_01, MOL_06, INF_01). 앞의 것만 남긴다.
            if story_id in seen:
                continue
            seen.add(story_id)

            # 기존 StoryMatch 포맷으로 변환
            matched_intents = [
                i for i in template.get("intents", [])
                if i == intent.primary_intent or i in intent.secondary_intents
            ]
            missing = self._check_missing_entities(intent, template)

            match = StoryMatch(
                story_id=story_id,
                name=_display_name(template, lang),
                match_score=round(float(confidence), 3),
                matched_intents=matched_intents,
                missing_entities=missing,
            )

            results.append({
                **match.model_dump(),
                "name_en": template.get("name_en", ""),
                "description": _display_desc(template, lang),
                "workflow": template.get("workflow", []),
                "workflow_details": _display_steps(template, lang),
                "llm_reason": reason,
            })

        return results

    def _parse_llm_matches(self, response: str) -> list[dict]:
        """LLM 응답에서 스토리 매칭 목록 파싱.

        구조화 출력(response_format)을 쓰면 {"matches": [...]} 객체가 온다.
        그 경우를 먼저 보고, 아니면 예전처럼 [ ] 블록을 잘라낸다 —
        제약이 걸리지 않는 백엔드나 폴백 경로에서도 동작해야 한다.
        """
        text = response.strip()

        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict) and isinstance(obj.get("matches"), list):
            return obj["matches"]
        if isinstance(obj, list):
            return obj

        # 마크다운 코드블록 제거
        if "```" in text:
            parts = text.split("```")
            if len(parts) >= 2:
                text = parts[1]
                if text.startswith("json"):
                    text = text[4:]

        # [ ] 블록 추출
        start = text.find("[")
        end = text.rfind("]") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end])
            except json.JSONDecodeError as e:
                logger.warning(f"LLM match JSON parse failed: {e}")
                return []

        return []

    def _match_templates(
        self, intent: IntentVector, query: str, lang: str = "ko"
    ) -> list[dict[str, Any]]:
        """템플릿 매칭 수행 (규칙 기반 fallback)

        query 는 반드시 인자로 받는다. 전에는 run() 이 self._current_query 에
        적어두고 여기서 꺼내 썼는데, ToolRegistry 가 에이전트를 한 개만 만들어
        재사용하므로(registry.py) 그 칸은 서버 전체에 하나뿐이었다. run() 안의
        LLM 매칭 await 가 수 초 걸리는 사이 다른 세션이 덮어쓰면, 폴백으로
        내려온 이쪽이 남의 질의로 점수를 매겼다. Orchestrator 에서 고친 것과
        같은 문제다.
        """
        matches = []

        for template in self.templates:
            score = self._calculate_match_score(intent, template, query)

            if score > 0.0:
                # 누락된 엔티티 확인
                missing = self._check_missing_entities(intent, template)

                match = StoryMatch(
                    story_id=template["id"],
                    name=_display_name(template, lang),
                    match_score=score,
                    matched_intents=[
                        i for i in template["intents"]
                        if i == intent.primary_intent or i in intent.secondary_intents
                    ],
                    missing_entities=missing,
                )

                matches.append({
                    **match.model_dump(),
                    "name_en": template.get("name_en", ""),
                    "description": _display_desc(template, lang),
                    "workflow": template["workflow"],
                    "workflow_details": _display_steps(template, lang),
                })

        return matches

    def _calculate_match_score(
        self, intent: IntentVector, template: dict[str, Any], query: str = ""
    ) -> float:
        """
        5-axis 매칭 점수 계산 + stream 감점

        Axes:
          primary_intent   0.35
          secondary_intent 0.15
          entity           0.15
          stream_score     0.20
          tag_score        0.15

        쿼리가 특정 stream에 명확히 매칭되면, 다른 stream 템플릿은 감점.
        """
        score = 0.0

        # 1. 주요 의도 매칭 (가중치 0.35)
        if intent.primary_intent in template["intents"]:
            score += 0.35

        # 2. 보조 의도 매칭 (가중치 0.15)
        secondary_matches = sum(
            1 for i in intent.secondary_intents if i in template["intents"]
        )
        if intent.secondary_intents:
            score += 0.15 * (secondary_matches / len(intent.secondary_intents))

        # 3. 엔티티 완성도 (가중치 0.15)
        if template["required_entities"]:
            entity_score = 0.0
            for entity_type in template["required_entities"]:
                if entity_type in intent.entities and intent.entities[entity_type]:
                    entity_score += 1
            entity_score /= len(template["required_entities"])
            score += 0.15 * entity_score
        else:
            score += 0.15  # 필수 엔티티 없으면 만점

        # 4. 스트림 매칭 (가중치 0.25) + 오매칭 감점
        stream_val = self._calculate_stream_score(query, template)
        score += 0.25 * stream_val
        # stream이 명확히 다른 도메인이면 전체 점수 50% 감점
        if stream_val == 0.0 and self._query_has_clear_stream(query):
            score *= 0.5

        # 5. 태그 매칭 (가중치 0.15)
        score += 0.15 * self._calculate_tag_score(query, intent, template)

        return round(score, 3)

    def _query_has_clear_stream(self, query: str) -> bool:
        """쿼리가 특정 stream에 명확히 속하는지 확인"""
        if not query:
            return False
        query_lower = query.lower()
        for hints in self._STREAM_HINTS.values():
            if any(h.lower() in query_lower for h in hints):
                return True
        return False

    def _calculate_stream_score(self, query: str, template: dict[str, Any]) -> float:
        """
        쿼리 키워드와 템플릿 스트림의 일치도 계산

        Returns:
            1.0 if query keywords match template's stream hints
            0.0 if no match or keywords match a DIFFERENT stream (penalty)
        """
        if not query:
            return 0.0

        query_lower = query.lower()
        # 로더가 YAML 의 stream 을 _stream 으로 옮겨 담는다(loader.py).
        # 예전엔 "stream" 을 찾고 없으면 id[:3] 로 떨어지게 돼 있었는데,
        # 그 키는 한 번도 존재한 적이 없어서 늘 id[:3] 만 돌았다. id 가
        # 전부 XXX_NN 이라 답이 우연히 같았을 뿐, YAML 의 stream 을 고쳐도
        # 점수에는 아무 영향이 없는 상태였다. 실제 필드를 읽는다.
        template_stream = template.get("_stream") or template["id"][:3]

        # Count hits per stream
        stream_hits: dict[str, int] = {}
        for stream_code, hints in self._STREAM_HINTS.items():
            hits = sum(1 for h in hints if h.lower() in query_lower)
            if hits > 0:
                stream_hits[stream_code] = hits

        if not stream_hits:
            return 0.0

        # Find the stream with the most keyword hits
        best_stream = max(stream_hits, key=stream_hits.get)

        if template_stream == best_stream:
            return 1.0

        # Template's stream has some hits but isn't the best match
        if template_stream in stream_hits:
            return 0.5

        # Query clearly belongs to a different stream → penalty
        return 0.0

    def _calculate_tag_score(
        self, query: str, intent: IntentVector, template: dict[str, Any]
    ) -> float:
        """
        쿼리 용어와 템플릿 태그의 오버랩 비율 계산

        Returns:
            0.0 ~ 1.0 overlap ratio
        """
        tags = template.get("tags", [])
        if not tags:
            return 0.0

        # Build query terms from query words + entity values
        query_terms: set[str] = set()

        # Words from query (length >= 2 to skip particles)
        for word in query.lower().split():
            if len(word) >= 2:
                query_terms.add(word)

        # Entity values
        for entity_values in intent.entities.values():
            if isinstance(entity_values, list):
                for v in entity_values:
                    if isinstance(v, str):
                        query_terms.add(v.lower())
            elif isinstance(entity_values, str):
                query_terms.add(entity_values.lower())

        # Count overlapping tags
        tags_lower = [t.lower() for t in tags]
        overlap = 0
        for tag in tags_lower:
            for term in query_terms:
                if tag in term or term in tag:
                    overlap += 1
                    break

        return min(overlap / len(tags), 1.0)

    def _check_missing_entities(
        self, intent: IntentVector, template: dict[str, Any]
    ) -> list[str]:
        """누락된 필수 엔티티 확인"""
        missing = []
        for entity_type in template["required_entities"]:
            if entity_type not in intent.entities or not intent.entities[entity_type]:
                missing.append(entity_type)
        return missing

    def _determine_action(self, best_match: dict[str, Any] | None) -> str:
        """권장 액션 결정"""
        if not best_match:
            return "generate"

        score = best_match.get("match_score", 0)

        if score >= 0.8:
            return "execute"
        elif score >= 0.5:
            return "select"
        else:
            return "generate"


# CLI 진입점
if __name__ == "__main__":
    StoryMatcherAgent.cli_main()

"""Harness for protein-name extraction (영문 질의의 일반 단어가 단백질로 조회되던 문제).

  1. 단백질 조회용(gene_like_only=True)은 질의 단어 중 유전자 기호 모양만 받는다
  2. "BRCA1 protein" 같은 엔티티 꼬리말을 뗀다 ("Spike protein" 은 그대로)
  3. PubMed 검색어(기본 모드)는 예전 그대로다
  4. Knowledge_Agent 는 Intent 엔티티 밖의 후보를 STRING 공식 이름으로 확인한다
  5. 짧은 기호(GP)는 구체적 이름 뒤에 조회하고, 질의에 없는 종의 단백질은 거른다

네트워크·LLM 없이 돈다 (STRING 은 가짜 클라이언트).

Run:
    ./env/bin/python tests/test_entity_extraction.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.base import AgentInput, AgentOutput, ExternalServiceError, extract_search_terms  # noqa: E402
from agents.base.entity_utils import is_gene_symbol_like, _strip_entity_suffix  # noqa: E402
from agents.core.knowledge_agent import KnowledgeAgent  # noqa: E402
from agents.core.sequence_agent import SequenceAgent, _keep_named_organisms  # noqa: E402


def _intent(**entities) -> AgentOutput:
    return AgentOutput(agent_name="Intent_Analyzer", status="success",
                       result={"entities": entities})


def _literature(*titles: str) -> AgentOutput:
    return AgentOutput(agent_name="Literature_Agent", status="success",
                       result={"articles": [{"title": t, "keywords": []} for t in titles]})


EN_DEG = "Perform DEG analysis and pathway interpretation from lung cancer RNA-seq data"
EN_BRCA = "Analyze the DNA repair mechanism of BRCA1 protein"


def test_gene_symbol_shape() -> tuple[bool, str]:
    yes = ["TP53", "BRCA1", "EGFR", "CD19", "IL-6", "PD-1", "KRAS", "SOD1"]
    no = ["Perform", "analysis", "lung", "DEG", "RNA-seq", "G12C", "L858R", "CAR-T",
          "NSCLC", "TCGA", "Analyze", "the", "COVID"]
    bad = [t for t in yes if not is_gene_symbol_like(t)] + [t for t in no if is_gene_symbol_like(t)]
    return not bad, f"misclassified={bad}"


def test_suffix_strip() -> tuple[bool, str]:
    got = [_strip_entity_suffix(v) for v in
           ["BRCA1 protein", "TP53 gene", "BRCA1 단백질", "Spike protein", "KRAS G12C variant protein"]]
    want = ["BRCA1", "TP53", "BRCA1", "Spike protein", "KRAS G12C variant protein"]
    return got == want, f"{got}"


def test_gene_like_drops_common_words() -> tuple[bool, str]:
    terms = extract_search_terms(EN_DEG, [_intent(diseases=["lung cancer"])], gene_like_only=True)
    return terms == [], f"{terms}"


def test_gene_like_keeps_genes() -> tuple[bool, str]:
    prev = [_intent(genes=["BRCA1"], proteins=["BRCA1 protein"]),
            _literature("BRCA1 and BRCA2 in early-onset breast cancer: MRI screening")]
    terms = extract_search_terms(EN_BRCA, prev, gene_like_only=True)
    return terms == ["BRCA1", "BRCA2"], f"{terms}"


def test_pubmed_mode_unchanged() -> tuple[bool, str]:
    terms = extract_search_terms(EN_DEG, [_intent(diseases=["lung cancer"])],
                                 term_types=["genes", "proteins", "diseases"])
    ok = "Perform" in terms and "lung" in terms and "lung cancer" in terms
    return ok, f"{terms[:6]}…"


EN_EBOLA = "Ebola 바이러스 Zaire 형의 GP 단백질 기반해서 Ebola virus 분디분교 GP 에도 반응하는 백신 항원"


async def test_short_symbol_queried_last() -> tuple[bool, str]:
    # 2026-10-28 피드백: "GP" 단독 UniProt 조회가 한타·SFTSV·Heartland GP 를 가져왔다.
    # 짧은 기호는 지우지 않는다("GP 단백질"만 물을 수도 있다) — 구체적 이름 뒤로 미뤄 조회하고
    # (SequenceAgent._prepare_terms), 남는 다른 종은 _keep_named_organisms 가 거른다(아래 테스트).
    prev = [_intent(genes=["GP"], proteins=["Ebola virus Zaire strain GP protein",
                                            "Ebola virus Bundibugyo GP protein"])]
    terms = extract_search_terms(EN_EBOLA, prev, gene_like_only=True)
    ordered = await SequenceAgent()._prepare_terms(terms)
    lone = extract_search_terms("GP 단백질", [_intent(genes=["GP"])], gene_like_only=True)
    ok = (ordered == ["Ebola virus Zaire strain GP", "Ebola virus Bundibugyo GP", "GP"]
          and lone == ["GP"])
    return ok, f"{ordered} / lone={lone}"


def _uniprot(acc: str, organism: str) -> dict:
    return {"primaryAccession": acc, "organism": {"scientificName": organism}}


def test_keep_named_organisms() -> tuple[bool, str]:
    mixed = [_uniprot("Q89905", "Sin Nombre orthohantavirus"),
             _uniprot("A0A0B5A886", "SFTS phlebovirus (isolate SFTSV/Human/China/HB29/2010)"),
             _uniprot("J3WAX0", "Heartland virus"),
             _uniprot("Q05320", "Zaire ebolavirus (strain Mayinga-76)"),
             _uniprot("B8XCN0", "Bundibugyo ebolavirus")]
    kept = [p["primaryAccession"] for p in _keep_named_organisms(mixed, EN_EBOLA)]
    # 질의에 생물종이 없으면(BRCA1) 아무것도 거르지 않는다.
    human = [_uniprot("P38398", "Homo sapiens"), _uniprot("Q95153", "Canis lupus familiaris")]
    untouched = _keep_named_organisms(human, "BRCA1 단백질의 DNA 복구 기능 BRCA1")
    ok = kept == ["Q05320", "B8XCN0"] and untouched == human
    return ok, f"kept={kept} brca1_untouched={untouched == human}"


class _FakeSTRING:
    """get_string_ids 만 흉내 낸다. STRING 처럼 모르는 이름도 추정 매핑한다."""
    MAP = {"BRCA1": "BRCA1", "BRCA2": "BRCA2", "MRI": "CYREN", "IL23": "IL23A",
           "ROS": "ROS1", "MDC1": "MDC1"}

    def __init__(self, fail: bool = False):
        self.fail, self.calls = fail, []

    async def get_string_ids(self, identifiers):
        self.calls.append(list(identifiers))
        if self.fail:
            raise ExternalServiceError("STRING", "시간 초과")
        return [{"queryItem": i, "preferredName": self.MAP[i]} for i in identifiers if i in self.MAP]


async def _knowledge_proteins(prev, fake) -> list[str]:
    agent = KnowledgeAgent()
    agent._client = fake
    return await agent._extract_proteins(EN_BRCA, AgentInput(query=EN_BRCA, previous_results=prev))


async def test_knowledge_verifies_with_string() -> tuple[bool, str]:
    prev = [_intent(genes=["BRCA1"]),
            _literature("BRCA2 and MDC1 at DNA breaks", "MRI follow-up", "IL23 and ROS signaling")]
    got = await _knowledge_proteins(prev, _FakeSTRING())
    # BRCA1 은 Intent 라 확인 없이, BRCA2·MDC1 은 공식 이름 그대로, IL23→IL23A 는
    # 숫자 든 앞부분 일치로 받는다. MRI→CYREN, ROS→ROS1 은 버린다.
    return got == ["BRCA1", "BRCA2", "MDC1", "IL23"], f"{got}"


async def test_knowledge_string_failure_keeps_intent_only() -> tuple[bool, str]:
    prev = [_intent(genes=["BRCA1"]), _literature("BRCA2 and MDC1 at DNA breaks")]
    got = await _knowledge_proteins(prev, _FakeSTRING(fail=True))
    return got == ["BRCA1"], f"{got}"


async def main() -> int:
    tests = [
        test_gene_symbol_shape, test_suffix_strip, test_gene_like_drops_common_words,
        test_gene_like_keeps_genes, test_pubmed_mode_unchanged,
        test_short_symbol_queried_last, test_keep_named_organisms,
        test_knowledge_verifies_with_string, test_knowledge_string_failure_keeps_intent_only,
    ]
    passed = 0
    print("=" * 70)
    print("Protein-name extraction")
    print("=" * 70)
    for fn in tests:
        res = fn()
        ok, msg = await res if asyncio.iscoroutine(res) else res
        passed += ok
        print(f"  {'✓' if ok else '✗'} {fn.__name__}: {msg}")
    print("=" * 70)
    print(f"OVERALL: {passed}/{len(tests)}")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""생물종 사실값 테스트 (네트워크·LLM 불필요 — 외부 조회는 가짜 클라이언트로 바꾼다).

- 질문의 생물종 고르기: 후보 순서, 숙주 건너뛰기, 못 고르면 사유 남기기
- NCBI Taxonomy 분류 계통, NCBI Datasets 참조 게놈, IEDB 에피토프 표
- '조회 안 함'(None) 과 '조회했으나 없음'({} · []) 구분
- Taxonomy·Pathogen·Vaccine 에이전트가 조회값을 프롬프트와 출력에 싣는지
- 영어 화면: 표 문구가 응답 언어를 따르는지

실제 DB 를 부르는 확인은 맨 아래 live_check() — `python tests/test_organism_facts.py --live`.
"""
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.base import AgentInput, AgentOutput
from agents.base import organism_facts as of
from agents.base.exceptions import ExternalServiceError
from agents.base.fact_common import CONFIRMED, CORRECTED
from agents.base.llm_client import reset_response_lang, set_response_lang

# 실제 NCBI 응답 그대로 — kingdom 이 들어 있다. 프롬프트는 이 계급을 요구하지 않아서,
# 두 dict 를 통째로 비교하면 LLM 이 다 맞혀도 어긋난다.
KPNE = {"tax_id": 573, "name": "Klebsiella pneumoniae", "rank": "species",
        "classification": {"domain": "Bacteria", "kingdom": "Pseudomonadati",
                           "phylum": "Pseudomonadota",
                           "class": "Gammaproteobacteria", "order": "Enterobacterales",
                           "family": "Enterobacteriaceae", "genus": "Klebsiella",
                           "species": "Klebsiella pneumoniae"}}
HUMAN = {"tax_id": 9606, "name": "Homo sapiens", "rank": "species",
         "classification": {"domain": "Eukaryota", "genus": "Homo", "species": "Homo sapiens"}}
GENOME = {"accession": "GCF_000240185.1", "organism": "Klebsiella pneumoniae HS11286",
          "assembly_level": "Complete Genome", "genome_size_bp": 5682322, "gc_percent": 57,
          "chromosomes": 7, "genes_total": 5867, "protein_coding": 5779}
EPITOPE = {"structure_id": 1, "linear_sequence": "AEISRNDLI",
           "parent_source_antigen_names": ["Envelope glycoprotein"],
           "source_organism_names": ["Zaire ebolavirus"],
           "mhc_classes": ["I"], "pubmed_ids": ["34025684"]}


class FakeNCBI:
    """NCBIDatasetsClient 대역. 표에 없는 이름은 None, raise_on 은 조회 실패."""

    def __init__(self, taxa=None, genome=None, raise_on=()):
        self.taxa = taxa if taxa is not None else {"klebsiella pneumoniae": KPNE,
                                                   "homo sapiens": HUMAN}
        self.genome, self.raise_on = genome, set(raise_on)
        self.asked = []

    async def taxonomy(self, name_or_id):
        self.asked.append(str(name_or_id))
        if str(name_or_id) in self.raise_on:
            raise ExternalServiceError("NCBI Taxonomy", "HTTP 503")
        return self.taxa.get(str(name_or_id).lower())

    async def reference_genome(self, tax_id):
        if "genome" in self.raise_on:
            raise ExternalServiceError("NCBI Datasets", "HTTP 500")
        return self.genome


class FakeIEDB:
    def __init__(self, eps=(), raise_on=False):
        self.eps, self.raise_on, self.asked = list(eps), raise_on, []

    async def epitopes(self, tax_id, antigen_accessions=None, limit=10):
        self.asked.append((tax_id, antigen_accessions))
        if self.raise_on:
            raise ExternalServiceError("IEDB", "HTTP 500")
        return self.eps


def _collect(ncbi, iedb=None, **kw):
    """collect_organism_facts 를 가짜 클라이언트로 돌린다."""
    saved = (of.NCBIDatasetsClient, of.IEDBClient)
    of.NCBIDatasetsClient = lambda *a, **k: ncbi
    of.IEDBClient = lambda *a, **k: (iedb or FakeIEDB())
    try:
        return asyncio.run(of.collect_organism_facts(
            kw.pop("query", "test"), kw.pop("previous_outputs", []),
            kw.pop("previous_results", {}), **kw))
    finally:
        of.NCBIDatasetsClient, of.IEDBClient = saved


# === 질문의 생물종 고르기 ===

def test_candidates_prefer_previous_lookup_over_query():
    prev_results = {"Sequence_Agent": {"proteins": [
        {"organism": "Zaire ebolavirus (strain Mayinga-76)"}]}}
    intent = AgentOutput(agent_name="Intent_Analyzer", status="success",
                         result={"entities": {"organisms": ["Ebola virus"]}})
    got = of.organism_candidates("Homo sapiens 에서 Zaire ebolavirus 분석",
                                 [intent], prev_results)
    # 앞 단계 UniProt 결과 → Intent 엔티티 → 질문 속 학명 순서. 균주 괄호는 뗀다.
    assert got[0] == "Zaire ebolavirus"
    assert got[1] == "Ebola virus"
    assert "Homo sapiens" in got
    assert len(got) == len(set(g.lower() for g in got))   # 중복 없음


def test_resolve_skips_host_when_asked():
    ncbi = FakeNCBI()
    t, how = asyncio.run(of.resolve_organism(["Homo sapiens", "Klebsiella pneumoniae"],
                                             skip_hosts=True, client=ncbi))
    assert t["tax_id"] == 573 and "573" in how          # 숙주는 건너뛰고 병원체를 고른다
    t2, _ = asyncio.run(of.resolve_organism(["Homo sapiens"], skip_hosts=False, client=ncbi))
    assert t2["tax_id"] == 9606                          # 숙주도 허용하면 사람이 나온다


def test_resolve_reports_reason_when_nothing_found():
    t, how = asyncio.run(of.resolve_organism([], skip_hosts=False, client=FakeNCBI()))
    assert t is None and "생물종을 찾지 못함" in how
    t, how = asyncio.run(of.resolve_organism(["Nonsuch organism"], skip_hosts=False,
                                             client=FakeNCBI()))
    assert t is None and "확정하지 못함" in how and "Nonsuch organism" in how


def test_taxonomy_name_is_escaped_into_the_url_path():
    # 생물종 이름은 LLM 이 뽑은 자유 문자열이다. 그대로 경로에 넣으면 '/' 가 경로를
    # 바꾸고 '?' 는 httpx.InvalidURL(ValueError 아님)을 던져 except 를 빠져나간다.
    asked = {}

    class CaptureNCBI(of.NCBIDatasetsClient):
        async def _get(self, path, params=None):
            asked["path"] = path
            return None

    for name in ("Homo sapiens", "a/b", "x?y", "100%"):
        asyncio.run(CaptureNCBI().taxonomy(name))
        p = asked["path"]
        assert p.startswith("taxonomy/taxon/") and p.endswith("/dataset_report")
        middle = p[len("taxonomy/taxon/"):-len("/dataset_report")]
        assert "/" not in middle and "?" not in middle, (name, middle)


def test_resolve_lookup_failure_is_reported_not_silent():
    ncbi = FakeNCBI(raise_on=["Klebsiella pneumoniae"])
    t, how = asyncio.run(of.resolve_organism(["Klebsiella pneumoniae"],
                                             skip_hosts=False, client=ncbi))
    assert t is None and "조회 실패" in how and "503" in how


# === 표 ===

def test_lineage_keeps_rank_order_and_drops_empty():
    assert list(of.lineage_dict(KPNE)) == ["domain", "kingdom", "phylum", "class",
                                           "order", "family", "genus", "species"]
    assert list(of.lineage_dict(HUMAN)) == ["domain", "genus", "species"]
    assert of.lineage_text(HUMAN) == "Eukaryota > Homo > Homo sapiens"


def test_genome_table_distinguishes_missing_from_values():
    t = of.genome_table(GENOME, KPNE)
    vals = {r[next(iter(r))]: list(r.values())[1] for r in t["rows"]}
    assert vals["GC"] == "57%" and vals["게놈 크기"] == "5,682,322 bp"
    empty = of.genome_table({}, KPNE)
    assert empty["rows"] == [] and "참조 게놈이 NCBI 에 없음" in empty["note"]


def test_epitope_table_lists_only_reported_rows():
    t = of.epitope_table([EPITOPE], KPNE)
    assert len(t["rows"]) == 1
    row = t["rows"][0]
    assert row["서열"] == "AEISRNDLI" and row["길이"] == "9 aa"
    assert row["MHC"] == "I" and "34025684" in row["문헌"]
    assert "NCBITaxon:573" in t["source"]
    empty = of.epitope_table([], KPNE)
    assert empty["rows"] == [] and "에피토프가 없음" in empty["note"]


def test_epitope_table_does_not_claim_organism_wide_absence():
    # 항원으로 좁혀 0건인 것을 '이 생물종에 없다' 로 쓰면, 조회하지도 않은 범위를
    # 사실처럼 말하는 것이 된다.
    narrowed = of.epitope_table([], KPNE, antigens=["Q05320"])
    assert "Q05320" in narrowed["note"] and "생물종 전체는 조회하지 않음" in narrowed["note"]
    assert "Klebsiella pneumoniae 에 대해" not in narrowed["note"]
    whole = of.epitope_table([], KPNE)
    assert "전체" in whole["note"] and "조회하지 않음" not in whole["note"]


def test_epitope_table_states_scope_even_when_rows_exist():
    t = of.epitope_table([EPITOPE], KPNE, antigens=["Q05320"])
    assert len(t["rows"]) == 1 and "Q05320" in t["note"]


def test_block_states_epitope_scope():
    narrowed = of.format_organism_block(KPNE, "how", eps=[], antigens=["Q05320"])
    assert "항원 Q05320 범위 조회에서 0건" in narrowed
    assert "조회하지 않은 범위까지" in narrowed
    whole = of.format_organism_block(KPNE, "how", eps=[])
    assert "생물종 전체 범위 조회에서 0건" in whole


def test_collect_passes_antigen_scope_through_to_table_and_block():
    r = _collect(FakeNCBI(), FakeIEDB(eps=[]), query="Klebsiella pneumoniae",
                 want_epitopes=True, antigen_accessions=["Q05320"])
    assert "Q05320" in r["tables"][-1]["note"]
    assert "Q05320" in r["block"]


def test_epitope_rows_skip_entries_without_sequence():
    assert of.epitope_rows([{"structure_id": 2, "linear_sequence": ""}]) == []


# === 프롬프트 블록 ===

def test_block_is_empty_when_organism_unresolved():
    assert of.format_organism_block(None, "사유") == ""


def test_block_forbids_inventing_what_was_not_found():
    # {} · [] 는 '조회했으나 없음' — 지어내지 말라고 명시한다.
    block = of.format_organism_block(KPNE, "how", genome={}, eps=[])
    assert "게놈 크기·GC%·유전자 수를 쓰지 마라" in block
    assert "에피토프 서열을 지어내지 마라" in block
    # None 은 '조회 안 함' — 금지 문구 줄이 아예 없다 (머리말은 두 항목을 늘 언급한다).
    quiet = of.format_organism_block(KPNE, "how")
    assert "쓰지 마라" not in quiet and "지어내지 마라" not in quiet


def test_block_quotes_looked_up_values():
    block = of.format_organism_block(KPNE, "how", genome=GENOME, eps=[EPITOPE])
    assert "5,682,322 bp" in block and "GC 57%" in block
    assert "NCBI Taxonomy 573" in block and "AEISRNDLI" in block


def test_prepend_keeps_summary_when_no_facts():
    from agents.base.fact_common import prepend_block
    assert prepend_block("", "요약") == "요약"
    assert prepend_block("사실값", "요약") == "사실값\n\n요약"


# === collect_organism_facts ===

def test_collect_returns_tables_and_block():
    ncbi = FakeNCBI(genome=GENOME)
    r = _collect(ncbi, query="Klebsiella pneumoniae", want_genome=True)
    assert r["taxonomy"]["tax_id"] == 573 and r["genome"]["gc_percent"] == 57
    assert [t["title"] for t in r["tables"]] == ["NCBI Taxonomy 분류", "참조 게놈 통계"]
    assert "GC 57%" in r["block"]


def test_collect_marks_genome_checked_but_absent():
    # 참조 게놈이 없는 바이러스: None('조회 안 함') 이 아니라 {} 여야 한다.
    r = _collect(FakeNCBI(genome=None), query="Klebsiella pneumoniae", want_genome=True)
    assert r["genome"] == {} and "쓰지 마라" in r["block"]


def test_collect_narrows_epitopes_to_given_antigens():
    iedb = FakeIEDB(eps=[EPITOPE])
    r = _collect(FakeNCBI(), iedb, query="Klebsiella pneumoniae",
                 want_epitopes=True, antigen_accessions=["Q05320"])
    assert iedb.asked == [(573, ["Q05320"])]
    assert len(r["epitopes"]) == 1 and r["tables"][-1]["rows"][0]["서열"] == "AEISRNDLI"


def test_collect_records_reason_when_organism_unresolved():
    r = _collect(FakeNCBI(taxa={}), query="단백질 정제")
    assert r["taxonomy"] is None and r["block"] == ""
    assert r["tables"][0]["title"] == "대상 생물종 선택" and r["tables"][0]["note"]


def test_collect_survives_lookup_failure():
    r = _collect(FakeNCBI(genome=GENOME, raise_on=["genome"]),
                 query="Klebsiella pneumoniae", want_genome=True)
    # 분류는 받았으니 블록에 남고, 실패는 표의 사유로 남는다.
    assert r["taxonomy"]["tax_id"] == 573
    assert any("조회 실패" in t["note"] for t in r["tables"])


def test_collect_survives_timeout():
    class SlowNCBI(FakeNCBI):
        async def taxonomy(self, name_or_id):
            await asyncio.sleep(0.5)
            return KPNE

    r = _collect(SlowNCBI(), query="Klebsiella pneumoniae", timeout=0.05)
    assert r["taxonomy"] is None
    assert any("응답 지연" in t["note"] for t in r["tables"])


def test_english_labels_follow_response_lang():
    token = set_response_lang("en")
    try:
        t = of.genome_table(GENOME, KPNE)
        assert t["title"] == "Reference genome statistics"
        assert of.epitope_table([], KPNE)["note"].startswith("no experimentally confirmed")
    finally:
        reset_response_lang(token)


# === 에이전트 연결 ===

def _run(agent, llm_json, prev=()):
    class FakeLLM:
        async def generate(self, prompt, **kw):
            FakeLLM.prompt = prompt
            return llm_json
    agent.get_llm_client = AsyncMock(return_value=FakeLLM())
    out = asyncio.run(agent.run(AgentInput(query="Klebsiella pneumoniae",
                                           previous_results=list(prev))))
    return out, getattr(FakeLLM, "prompt", "")


def _fake_facts(**over):
    base = {"taxonomy": KPNE, "how": "test", "genome": None, "epitopes": None,
            "tables": [{"title": "NCBI Taxonomy 분류", "source": "NCBI Taxonomy 573",
                        "rows": [], "note": "test"}],
            "block": "### 조회된 생물종 정보\n- 생물종: Klebsiella pneumoniae"}
    base.update(over)
    return base


def _patched(module, facts):
    async def fake(*a, **k):
        return facts
    saved = module.collect_organism_facts
    module.collect_organism_facts = fake
    return saved


def test_taxonomy_agent_replaces_invented_lineage():
    import agents.domain.microbiome.taxonomy_agent as tm
    facts = _fake_facts()
    saved = _patched(tm, facts)
    try:
        # LLM 이 틀린 계통을 썼으면 조회값으로 바꾸고 '교정됨' 으로 표시한다.
        out, prompt = _run(tm.TaxonomyAgent(),
                           '{"taxonomic_profile": {"current_taxonomy": {"genus": "Escherichia"}}}')
        prof = out.result["taxonomic_profile"]
        assert prof["current_taxonomy"] == of.lineage_dict(KPNE)
        assert prof["taxonomy_status"] == CORRECTED
        assert prof["taxonomy_source"] == "NCBI Taxonomy 573"
        assert prof["target_organism"] == "Klebsiella pneumoniae"
        assert out.result["db_facts"] == facts["tables"]
        assert "조회된 생물종 정보" in prompt        # 프롬프트 앞에 실렸는가
    finally:
        tm.collect_organism_facts = saved


def test_taxonomy_agent_marks_matching_lineage_confirmed():
    import agents.domain.microbiome.taxonomy_agent as tm
    saved = _patched(tm, _fake_facts())
    try:
        import json
        llm = json.dumps({"taxonomic_profile": {"current_taxonomy": of.lineage_dict(KPNE)}},
                         ensure_ascii=False)
        out, _ = _run(tm.TaxonomyAgent(), llm)
        assert out.result["taxonomic_profile"]["taxonomy_status"] == CONFIRMED
    finally:
        tm.collect_organism_facts = saved


def test_lineage_agrees_checks_only_ranks_the_llm_wrote():
    from agents.domain.microbiome.taxonomy_agent import _lineage_agrees
    ncbi = of.lineage_dict(KPNE)
    # 프롬프트는 domain~species 7개만 요구한다. NCBI 는 kingdom 도 준다.
    # 통째로 비교하면 다 맞혀도 '교정됨' 이 된다.
    asked = {k: v for k, v in ncbi.items() if k != "kingdom"}
    assert asked != ncbi and _lineage_agrees(asked, ncbi)
    assert _lineage_agrees({"genus": " klebsiella "}, ncbi)      # 공백·대소문자 무시
    assert not _lineage_agrees({"genus": "Escherichia"}, ncbi)   # 틀리면 교정됨
    assert not _lineage_agrees({"tribe": "Klebsiella"}, ncbi)    # NCBI 에 없는 계급
    assert not _lineage_agrees({}, ncbi)                         # 아무것도 안 썼으면 확인 아님
    assert not _lineage_agrees({"genus": "  "}, ncbi)
    assert not _lineage_agrees("문자열", ncbi)


def test_taxonomy_agent_confirms_when_llm_omits_ranks_ncbi_has():
    import agents.domain.microbiome.taxonomy_agent as tm
    import json
    saved = _patched(tm, _fake_facts())
    try:
        asked = {k: v for k, v in of.lineage_dict(KPNE).items() if k != "kingdom"}
        out, _ = _run(tm.TaxonomyAgent(),
                      json.dumps({"taxonomic_profile": {"current_taxonomy": asked}},
                                 ensure_ascii=False))
        assert out.result["taxonomic_profile"]["taxonomy_status"] == CONFIRMED
    finally:
        tm.collect_organism_facts = saved


def test_taxonomy_agent_leaves_lineage_alone_when_unresolved():
    import agents.domain.microbiome.taxonomy_agent as tm
    saved = _patched(tm, _fake_facts(taxonomy=None, block=""))
    try:
        out, _ = _run(tm.TaxonomyAgent(),
                      '{"taxonomic_profile": {"current_taxonomy": {"genus": "Escherichia"}}}')
        prof = out.result["taxonomic_profile"]
        # 확정하지 못했으면 지우지도 바꾸지도 않는다 (미확인과 '없음' 을 구분).
        assert prof["current_taxonomy"] == {"genus": "Escherichia"}
        assert "taxonomy_status" not in prof
    finally:
        tm.collect_organism_facts = saved


def test_taxonomy_prompt_drops_amplicon_size_estimate():
    import agents.domain.microbiome.taxonomy_agent as tm
    # 근거 없는 추정 칸은 프롬프트에서 뺐다 (계획 부록 D, B2).
    assert "amplicon_size" not in tm.TAXONOMY_ANALYSIS_PROMPT


def test_pathogen_agent_attaches_genome_facts():
    import agents.domain.infectious.pathogen_agent as pm
    facts = _fake_facts(genome=GENOME,
                        block="### 조회된 생물종 정보\n- 참조 게놈 GCF_000240185.1: GC 57%")
    saved = _patched(pm, facts)
    try:
        out, prompt = _run(pm.PathogenAgent(), '{"pathogen_identification": "x"}')
        assert out.result["db_facts"] == facts["tables"]
        assert "GC 57%" in prompt
    finally:
        pm.collect_organism_facts = saved


def test_vaccine_scope_note_says_epitopes_are_cited_not_predicted():
    import agents.domain.infectious.vaccine_agent as vm
    saved = _patched(vm, _fake_facts(epitopes=[EPITOPE]))
    try:
        out, _ = _run(vm.VaccineAgent(), '{"platform_selection": "x"}')
        note = out.result["scope_note"]
        assert "IEDB 에 실험으로 보고된 것을 인용" in note
        assert "예측한 것이 아닙니다" in note
    finally:
        vm.collect_organism_facts = saved


def test_vaccine_scope_note_keeps_no_prediction_claim_without_epitopes():
    import agents.domain.infectious.vaccine_agent as vm
    saved = _patched(vm, _fake_facts(epitopes=[]))
    try:
        out, _ = _run(vm.VaccineAgent(), '{"platform_selection": "x"}')
        assert "에피토프 예측도 수행하지 않았습니다" in out.result["scope_note"]
    finally:
        vm.collect_organism_facts = saved


# === 실제 DB 판정 ===

async def live_check():
    c = of.NCBIDatasetsClient()
    t = await c.taxonomy("Klebsiella pneumoniae")
    g = await c.reference_genome(t["tax_id"])
    print("NCBI Taxonomy:", t["tax_id"], t["name"], of.lineage_text(t))
    print("NCBI Datasets:", g["accession"], g["genome_size_bp"], "bp, GC", g["gc_percent"])
    virus = await c.taxonomy("Zaire ebolavirus")
    eps = await of.IEDBClient().epitopes(virus["tax_id"], limit=3)
    print("IEDB:", len(eps), "건", [e.get("linear_sequence") for e in eps])
    assert t["tax_id"] == 573 and t["classification"]["genus"] == "Klebsiella"
    # 부록 C 에서 LLM 이 53% 로 지어냈던 값. 실제는 57% 근처다.
    assert 55 <= g["gc_percent"] <= 59, g["gc_percent"]
    assert await c.reference_genome(virus["tax_id"]) is None   # 참조 게놈 없음
    assert eps and all(e.get("linear_sequence") for e in eps)
    print("live 판정: NCBI Taxonomy·Datasets·IEDB 통과")


if __name__ == "__main__":
    if "--live" in sys.argv:
        asyncio.run(live_check())
        sys.exit(0)
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t(); print(f"✓ {t.__name__}")
        except Exception as e:
            failed += 1; print(f"✗ {t.__name__}: {e!r}")
    print(f"{len(tests) - failed}/{len(tests)} PASSED")
    sys.exit(1 if failed else 0)

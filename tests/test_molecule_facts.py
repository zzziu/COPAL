"""화합물 사실값 테스트 (네트워크·LLM 불필요 — ChEMBL 조회는 가짜 클라이언트로 바꾼다).

- 화합물 고르기: 앞 단계 ChEMBL ID → Intent 엔티티. 질문에서 영단어를 긁지 않는다.
- ChEMBL 에 없는 값(항체의 SMILES·분자량)은 빈 칸으로 두고 지어내지 않는다.
- 생체이용률·혈장단백결합률 등 ChEMBL 에 없는 칸은 '확인 안 된 값' 으로 표시한다.
- Compound 표에 SMILES 가 붙는지, 추정 칸(hit_rate_expectation)이 빠졌는지

실제 DB 를 부르는 확인은 맨 아래 live_check() — `python tests/test_molecule_facts.py --live`.
"""
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.base import AgentInput, AgentOutput
from agents.base.exceptions import ExternalServiceError
from agents.base.llm_client import reset_response_lang, set_response_lang
from agents.domain.drug import molecule_facts as mf

IBU = {"chembl_id": "CHEMBL521", "name": "IBUPROFEN", "molecule_type": "Small molecule",
       "max_phase": "4.0", "first_approval": 1974, "withdrawn": False,
       "routes": ["oral", "parenteral"], "smiles": "CC(C)Cc1ccc(C(C)C(=O)O)cc1",
       "inchi_key": "HEFNNWSXXWATRW-UHFFFAOYSA-N", "formula": "C13H18O2",
       "mw": 206.28, "alogp": 3.07, "psa": 37.30, "hba": 1, "hbd": 1, "rtb": 4,
       "aromatic_rings": 1, "ro5_violations": 0}
ANTIBODY = {"chembl_id": "CHEMBL1201585", "name": "TRASTUZUMAB", "molecule_type": "Antibody",
            "max_phase": "4.0", "first_approval": 1998, "withdrawn": False,
            "routes": ["parenteral"], "smiles": "", "inchi_key": "", "formula": "",
            "mw": None, "alogp": None, "psa": None, "hba": None, "hbd": None, "rtb": None,
            "aromatic_rings": None, "ro5_violations": None}


class FakeChEMBL:
    def __init__(self, by_id=None, by_name=None, raise_on=()):
        self.by_id = by_id or {}
        self.by_name = {k.lower(): v for k, v in (by_name or {}).items()}
        self.raise_on = set(raise_on)
        self.asked_ids, self.asked_names, self.closed = [], [], False

    async def fetch_molecules(self, ids):
        self.asked_ids.append(list(ids))
        if "fetch" in self.raise_on:
            raise ExternalServiceError("ChEMBL", "HTTP 500")
        return {i: self.by_id[i] for i in ids if i in self.by_id}

    async def resolve_molecule(self, name):
        self.asked_names.append(name)
        if "resolve" in self.raise_on:
            raise ExternalServiceError("ChEMBL", "HTTP 500")
        return self.by_name.get(name.lower())

    async def close(self):
        self.closed = True


def _collect(client, previous_outputs=(), previous_results=None, **kw):
    return asyncio.run(mf.collect_molecule_facts(
        list(previous_outputs), previous_results or {}, client=client, **kw))


def _intent(**entities):
    return AgentOutput(agent_name="Intent_Analyzer", status="success",
                       result={"entities": entities})


# === 화합물 고르기 ===

def test_candidates_prefer_previous_chembl_ids():
    prev = {"Compound_Agent": {"hits": [{"molecule_chembl_id": "CHEMBL521"}]},
            "MolScreen_Agent": {"selected": ["CHEMBL25"]}}
    ids, names = mf.molecule_candidates([_intent(drugs=["aspirin"])], prev)
    assert ids == ["CHEMBL521", "CHEMBL25"]
    assert names == ["aspirin"]


def test_candidates_read_drugs_and_chemicals_entities():
    ids, names = mf.molecule_candidates([_intent(drugs=["ibuprofen"], chemicals=["caffeine"])], {})
    assert ids == [] and names == ["ibuprofen", "caffeine"]


def test_candidates_do_not_scrape_words_from_the_query():
    # 질문에서 영단어를 긁어 조회하면 일반 단어가 약물로 조회된다 (커밋 9fc672c 와 같은 실수).
    ids, names = mf.molecule_candidates([], {})
    assert ids == [] and names == []


def test_candidates_drop_duplicates():
    prev = {"Compound_Agent": {"a": "CHEMBL521", "b": ["chembl521"]}}
    ids, names = mf.molecule_candidates([_intent(drugs=["Aspirin", "aspirin"])], prev)
    assert ids == ["CHEMBL521"] and names == ["Aspirin"]


# === 표 ===

def test_identity_table_lists_structure():
    t = mf.identity_table(IBU, "test")
    vals = {r["항목"]: r["값"] for r in t["rows"]}
    assert vals["SMILES"] == IBU["smiles"] and vals["분자식"] == "C13H18O2"
    assert t["source"] == "ChEMBL CHEMBL521"


def test_identity_table_omits_missing_values_for_antibody():
    t = mf.identity_table(ANTIBODY, "test")
    vals = {r["항목"]: r["값"] for r in t["rows"]}
    # 빈 값을 채우지 않는다. 대신 왜 없는지 사유에 적는다.
    assert "SMILES" not in vals and "분자식" not in vals
    assert vals["이름"] == "TRASTUZUMAB"
    assert "SMILES·분자량이 없다" in t["note"]


def test_properties_table_has_values_and_names_the_gap():
    t = mf.properties_table(IBU)
    vals = {r["항목"]: r["값"] for r in t["rows"]}
    assert vals["분자량"] == "206.28 Da" and vals["ALogP"] == "3.07"
    assert vals["Ro5 위반"] == "0건"
    assert "생체이용률·혈장단백결합률은 ChEMBL 에 없다" in t["note"]
    assert mf.properties_table(ANTIBODY)["rows"] == []


def test_status_table_reads_phase_and_routes():
    vals = {r["항목"]: r["값"] for r in mf.status_table(IBU)["rows"]}
    assert vals["최고 임상 단계"] == "승인"       # max_phase "4.0" → 승인
    assert vals["투여 경로"] == "경구, 주사"
    assert vals["최초 승인"] == "1974"
    assert "시장 철수" not in vals                # False 면 줄을 넣지 않는다


# === 프롬프트 블록 ===

def test_block_is_empty_without_molecule():
    assert mf.format_molecule_block(None, "사유") == ""


def test_block_forbids_inventing_values_chembl_lacks():
    block = mf.format_molecule_block(IBU, "test")
    assert "CC(C)Cc1ccc(C(C)C(=O)O)cc1" in block and "분자량 206.28 Da" in block
    assert "생체이용률(%F), 혈장단백결합률(%)" in block
    assert "도구 이름을 출처처럼 적지 마라" in block


def test_block_warns_when_structure_absent():
    block = mf.format_molecule_block(ANTIBODY, "test")
    assert "구조·분자량이 없다" in block and "지어내지 마라" in block


# === 근거 없는 칸 표시 ===

def test_mark_unsourced_flags_values_without_a_source():
    section = {"bioavailability": "약 30~60%", "bcs_classification": "BCS II",
               "solubility": "낮음"}
    changed = mf.mark_unsourced(section)
    assert set(changed) == {"bioavailability", "bcs_classification"}
    assert section["bioavailability"].endswith("공개 DB 에 없고 이 분석이 계산하지 않았다]")
    # 숫자가 없어도 근거가 없으면 표시한다.
    assert "확인 안 된 값" in section["bcs_classification"]
    # 목록에 없는 칸은 건드리지 않는다.
    assert section["solubility"] == "낮음"


def test_unsourced_field_names_match_the_admet_schema():
    # 이름이 틀리면 mark_unsourced 가 조용히 아무 일도 하지 않는다 ("vd" 가 그랬다).
    import re
    src = open("agents/domain/drug/admet_agent.py", encoding="utf-8").read()
    keys = set(re.findall(r'"([a-z0-9_]+)":\s*"', src))
    missing = [f for f in mf.UNSOURCED_FIELDS if f not in keys]
    assert missing == [], f"ADMET 스키마에 없는 칸 이름: {missing}"


def test_mark_unsourced_marks_volume_of_distribution():
    section = {"volume_of_distribution": "약 0.15 L/kg"}
    assert mf.mark_unsourced(section) == ["volume_of_distribution"]
    assert "확인 안 된 값" in section["volume_of_distribution"]


def test_mark_unsourced_skips_already_unverified_text():
    for text in ("확인되지 않음", "미확인", "N/A", "NA", "not verified"):
        section = {"half_life": text}
        assert mf.mark_unsourced(section) == []
        assert section["half_life"] == text


def test_mark_unsourced_not_disabled_by_llm_hedge_before_a_claim():
    """LLM 이 스스로 얼버무린 뒤 숫자를 지어내면 표시해야 한다 (2026-11-04 실측).

    이부프로펜 실제 혈장 단백결합률은 약 99% 인데 '30-70%' 를 지어냈고, 앞의
    '확인되지 않았습니다' 때문에 표시가 붙지 않았다.
    """
    for text in (
        "혈장 단백 결합률은 확인되지 않았습니다.  분자량과 logP 값을 기반으로 예측하면, "
        "중등도 수준의 혈장 단백 결합(30-70%)을 보일 것으로 예상됩니다.",
        "Not verified in ChEMBL; estimated at roughly 40-60% bound.",
        "미확인. 다만 BCS II 로 보인다.",
    ):
        section = {"plasma_protein_binding": text}
        assert mf.mark_unsourced(section) == ["plasma_protein_binding"], text
        assert "확인 안 된 값" in section["plasma_protein_binding"] \
            or "unverified" in section["plasma_protein_binding"]


def test_mark_unsourced_no_double_mark():
    section = {"half_life": "약 2시간"}
    mf.mark_unsourced(section)
    once = section["half_life"]
    assert mf.mark_unsourced(section) == []
    assert section["half_life"] == once


def test_mark_unsourced_is_not_fooled_by_na_inside_a_word():
    # 'N/?A' 에 단어 경계가 없으면 re.I 때문에 renal·nanomolar·analysis 속의 'na' 가
    # '이미 확인 안 됨 표시가 있다' 로 읽혀 영어 답변을 통째로 그냥 넘긴다.
    for text in ("renal clearance approx 5 L/h", "nanomolar range",
                 "analysis pending", "Canada study"):
        section = {"clearance": text}
        assert mf.mark_unsourced(section) == ["clearance"], text
        assert "unverified" in section["clearance"] or "확인 안 된 값" in section["clearance"]


def test_mark_unsourced_ignores_empty_and_non_dict():
    assert mf.mark_unsourced({"clearance": "   "}) == []
    assert mf.mark_unsourced("문자열") == []


# === collect_molecule_facts ===

def test_collect_reports_reason_when_no_candidate():
    c = FakeChEMBL()
    r = _collect(c)
    assert r["molecule"] is None and r["block"] == ""
    assert r["tables"][0]["note"] == "질문과 앞 단계 결과에서 화합물을 찾지 못함"
    assert c.asked_ids == [] and c.asked_names == []    # 후보가 없으면 조회하지 않는다


def test_collect_uses_previous_chembl_id_first():
    c = FakeChEMBL(by_id={"CHEMBL521": IBU}, by_name={"aspirin": IBU})
    r = _collect(c, [_intent(drugs=["aspirin"])],
                 {"Compound_Agent": {"id": "CHEMBL521"}})
    assert r["molecule"]["chembl_id"] == "CHEMBL521"
    assert "앞 단계 결과의 ChEMBL ID" in r["how"]
    assert c.asked_names == []                          # ID 로 찾았으면 이름 검색은 생략
    assert [t["title"] for t in r["tables"]] == [
        "ChEMBL 화합물 정보", "ChEMBL 계산 물성", "승인·투여 현황"]


def test_collect_falls_back_to_name_search():
    c = FakeChEMBL(by_name={"ibuprofen": IBU})
    r = _collect(c, [_intent(drugs=["ibuprofen"])], {})
    assert r["molecule"]["chembl_id"] == "CHEMBL521" and "이름 검색" in r["how"]
    assert "206.28" in r["block"]


def test_collect_reports_reason_when_nothing_matches():
    c = FakeChEMBL()
    r = _collect(c, [_intent(drugs=["존재하지않는약물"])], {})
    assert r["molecule"] is None
    assert "찾지 못함" in r["tables"][0]["note"] and "존재하지않는약물" in r["tables"][0]["note"]


def test_client_raises_project_error_type_not_httpx():
    # raise_for_status() 는 httpx.HTTPStatusError 를 던지는데 호출자는 그것을 잡지 않는다.
    # 그러면 '예외를 올리지 않는다' 던 collect_molecule_facts 를 뚫고 나가
    # 에이전트의 except Exception 이 분석 전체를 버린다.
    import httpx
    from agents.domain.drug_analytics.chembl_client import ChEMBLClient

    class FakeHTTP:
        async def request(self, *a, **k):
            return httpx.Response(400, request=httpx.Request("GET", "http://x"))

    async def run(fn):
        c = ChEMBLClient()
        c._client = FakeHTTP()
        try:
            return await fn(c)
        finally:
            c._client = None

    for fn in (lambda c: c.fetch_molecules(["CHEMBL25"]),
               lambda c: c.resolve_molecule("ibuprofen")):
        try:
            asyncio.run(run(fn))
        except ExternalServiceError as e:
            assert "400" in str(e)
        except httpx.HTTPStatusError:
            raise AssertionError("httpx 예외가 그대로 새어 나갔다")
        else:
            raise AssertionError("400 인데 예외가 없다")


def test_collect_survives_lookup_failure_and_closes_client():
    c = FakeChEMBL(raise_on=["resolve"])
    r = _collect(c, [_intent(drugs=["ibuprofen"])], {})
    assert r["molecule"] is None
    assert "조회 실패" in r["tables"][0]["note"]
    assert c.closed


def test_collect_survives_timeout():
    class Slow(FakeChEMBL):
        async def resolve_molecule(self, name):
            await asyncio.sleep(0.5)
            return IBU

    r = _collect(Slow(), [_intent(drugs=["ibuprofen"])], {}, timeout=0.05)
    assert r["molecule"] is None and "응답 지연" in r["tables"][0]["note"]


def test_english_labels_follow_response_lang():
    token = set_response_lang("en")
    try:
        assert mf.properties_table(IBU)["title"] == "ChEMBL computed properties"
        section = {"bioavailability": "30-60%"}
        mf.mark_unsourced(section)
        assert "unverified" in section["bioavailability"]
    finally:
        reset_response_lang(token)


# === 에이전트 연결 ===

def _run(agent, llm_json, prev=()):
    class FakeLLM:
        async def generate(self, prompt, **kw):
            FakeLLM.prompt = prompt
            return llm_json
    agent.get_llm_client = AsyncMock(return_value=FakeLLM())
    out = asyncio.run(agent.run(AgentInput(query="ibuprofen ADMET",
                                           previous_results=list(prev))))
    return out, getattr(FakeLLM, "prompt", "")


def test_admet_attaches_facts_and_marks_unsourced_fields():
    import agents.domain.drug.admet_agent as am
    facts = {"molecule": IBU, "how": "test",
             "tables": [{"title": "ChEMBL 화합물 정보", "source": "ChEMBL CHEMBL521",
                         "rows": [], "note": ""}],
             "block": "### 조회된 화합물 정보 (ChEMBL CHEMBL521)\n- SMILES: CC"}

    async def fake(*a, **k):
        return facts

    saved = am.collect_molecule_facts
    am.collect_molecule_facts = fake
    try:
        llm = ('{"absorption": {"bioavailability": "30~60%", "solubility": "낮음"},'
               ' "distribution": {"plasma_protein_binding": "99%"},'
               ' "excretion": {"half_life": "2시간"}}')
        out, prompt = _run(am.ADMETAgent(), llm)
        assert out.status == "success"
        assert out.result["db_facts"] == facts["tables"]
        assert "조회된 화합물 정보" in prompt           # 프롬프트 앞에 실렸는가
        assert "확인 안 된 값" in out.result["absorption"]["bioavailability"]
        assert "확인 안 된 값" in out.result["distribution"]["plasma_protein_binding"]
        assert "확인 안 된 값" in out.result["excretion"]["half_life"]
        assert out.result["absorption"]["solubility"] == "낮음"   # 목록 밖은 그대로
        assert set(out.metadata["unsourced_fields"]) == {
            "bioavailability", "plasma_protein_binding", "half_life"}
        assert out.metadata["chembl_id"] == "CHEMBL521"
    finally:
        am.collect_molecule_facts = saved


def test_compound_prompt_drops_hit_rate_estimate():
    import agents.domain.drug.compound_agent as cm
    # 근거 없는 추정 칸은 프롬프트에서 뺐다 (계획 부록 D, B2).
    assert "hit_rate_expectation" not in cm.COMPOUND_PROMPT


def test_gene_like_rejects_llm_sentences():
    from agents.domain.drug.chembl_facts import gene_like
    # 실서버 실측: Target 이 target_gene 칸에 문장을 써서 표 제목과 ChEMBL 검색어에 들어갔다.
    assert gene_like("N/A (Ibuprofen is a small molecule drug, not a target gene)") == ""
    assert gene_like("해당 없음") == ""
    assert gene_like("") == "" and gene_like(None) == ""
    for ok in ("EGFR", "TP53", "HLA-A", "Nat8l", "CYP2C9"):
        assert gene_like(ok) == ok


def test_resolve_lookup_target_drops_sentence_gene():
    from agents.domain.drug import chembl_facts as cf
    acc, gene, how = asyncio.run(cf.resolve_lookup_target(
        [], "ibuprofen", [], prefer=("P00533", "N/A (not a target gene)")))
    assert acc == "P00533" and gene == ""      # accession 은 쓰되 문장은 버린다


def test_chembl_activity_table_carries_smiles():
    from agents.domain.drug.chembl_facts import _table
    ev = {"target_chembl_id": "CHEMBL203", "activity_count": 2,
          "top_activities": [{"molecule_chembl_id": "CHEMBL521", "standard_type": "IC50"},
                             {"molecule_chembl_id": "CHEMBL999", "standard_type": "Ki"}],
          "structures": {"CHEMBL521": IBU}}
    rows = _table(ev, "EGFR", "test")["rows"]
    assert rows[0]["SMILES"] == IBU["smiles"]
    assert rows[1]["SMILES"] == ""      # 구조를 못 받은 화합물은 빈 칸


# === 실제 DB 판정 ===

async def live_check():
    from agents.domain.drug_analytics.chembl_client import ChEMBLClient
    c = ChEMBLClient()
    try:
        try:
            m = await c.resolve_molecule("ibuprofen")
        except ExternalServiceError as e:
            # ChEMBL 서버는 같은 질의에 1초 성공 / 500 / 시간 초과를 오간다.
            # 서버 상태로 판정을 깨지 않는다 — 에이전트는 이 경우 사유를 표로 남긴다.
            print(f"ChEMBL 응답 없음 ({e}) — live 판정 생략")
            return
        print("ChEMBL ibuprofen:", m["chembl_id"], m["name"], m["mw"], m["alogp"], m["routes"])
        ab = await c.resolve_molecule("trastuzumab")
        print("ChEMBL trastuzumab:", ab["chembl_id"], ab["molecule_type"],
              "SMILES:", repr(ab["smiles"]), "MW:", ab["mw"])
        batch = await c.fetch_molecules(["CHEMBL25", "CHEMBL521", "CHEMBL_NOPE"])
        print("batch:", [(k, v["name"]) for k, v in batch.items()])
        assert m["chembl_id"] == "CHEMBL521" and m["smiles"]
        assert abs(m["mw"] - 206.28) < 0.5 and abs(m["alogp"] - 3.07) < 0.2
        assert ab["molecule_type"] == "Antibody" and not ab["smiles"] and ab["mw"] is None
        assert set(batch) == {"CHEMBL25", "CHEMBL521"}
        print("live 판정: ChEMBL 분자 조회 통과")
    finally:
        await c.close()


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

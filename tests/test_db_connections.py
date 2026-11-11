"""공개 DB 연결 테스트 (네트워크·LLM 불필요 — 외부 조회는 가짜 클라이언트로 바꾼다).

- Cloning: NCBI CDS 로 크기·GC%·프라이머 교정, CDS 를 자르는 효소 경고
- Metabolism: EC 번호를 UniProt·ExPASy 로 확인·교정·삭제
- Parts: iGEM 부품 ID 확인·삭제
- Target·Compound: ChEMBL 근거 표가 LLM 과 동시에 붙는지
- 영어 화면: 표 문구가 응답 언어를 따르는지

실제 DB 를 부르는 확인은 맨 아래 live_check() — `python tests/test_db_connections.py --live`.
"""
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.base import AgentInput, AgentOutput
from agents.base import db_lookups, ncbi_cds
from agents.base.exceptions import ExternalServiceError
from agents.base.fact_common import CONFIRMED, CORRECTED, DELETED, STATUS_KEY, UNVERIFIED, redact_values
from agents.base.llm_client import reset_response_lang, set_response_lang

# 합성 CDS: ATG + 내부에 EcoRI(GAATTC) + 종결코돈. 크기 60, 손으로 센 GC.
CDS = "ATGGCTAGCAAAGGAGAAGAATTCTTCACTGGAGTTGTCCCAATTCTTGTTGAATTATAA"


def _facts():
    rec = {"transcript": "NM_TEST.1", "protein_id": "NP_TEST.1", "gene": "GFPX", "cds": CDS}
    return ncbi_cds.analyze_cds(rec, "Homo sapiens")


class FakeLookup:
    """PublicLookupClient 대역. 표에 없는 값은 '없음', raise_on 은 조회 실패."""

    def __init__(self, uniprot=None, expasy=None, igem=None, raise_on=()):
        self.uniprot, self.expasy, self.igem = uniprot or {}, expasy or {}, igem or {}
        self.raise_on = set(raise_on)

    def _maybe_fail(self, key):
        if key in self.raise_on:
            raise ExternalServiceError("Fake", "HTTP 503")

    async def uniprot_gene(self, gene, organism_id=9606):
        self._maybe_fail(gene)
        return self.uniprot.get(gene, ("", []))

    async def expasy_ec(self, ec):
        self._maybe_fail(ec)
        return self.expasy.get(ec)

    async def igem_part(self, pid):
        self._maybe_fail(pid)
        return self.igem.get(pid)


# === Cloning (NCBI) ===

def test_cds_analysis_basic():
    f = _facts()
    assert f["cds_length_bp"] == 60
    gc = sum(CDS.count(b) for b in "GC") / 60 * 100
    assert abs(f["gc_percent"] - round(gc, 1)) < 0.05
    assert "EcoRI" in f["internal_sites"] and "EcoRI" not in f["non_cutting_enzymes"]
    assert f["forward_gene_specific"]["sequence"] == CDS[:f["forward_gene_specific"]["length"]]


def test_placeholder_primer_is_replaced_not_trusted():
    assert ncbi_cds._as_dna("5'-RE_site-overhang-gene_specific-3'") == ""
    assert ncbi_cds._as_dna("5'-GGATCC ATGGCT-3'") == "GGATCCATGGCT"


def test_apply_to_cloning_output():
    f = _facts()
    gs_fwd = f["forward_gene_specific"]["sequence"]
    result = {
        "target_gene": {"gene_name": "x", "size_bp": 9999, "gc_content_percent": 1.0},
        "primer_design": {"forward_primer": "5'-CGCGGATCC" + gs_fwd + "-3'",
                          "reverse_primer": "5'-RE_site-gene_specific-3'",
                          "tm_forward": 99.0, "tm_reverse": 99.0, "amplicon_size_bp": 1},
        "restriction_sites": {"enzyme_5prime": "EcoRI", "enzyme_3prime": "XhoI"},
    }
    changes = ncbi_cds.apply_to_cloning_output(result, f)
    assert result["target_gene"]["size_bp"] == 60
    pd = result["primer_design"]
    assert pd["tm_forward"] != 99.0 and pd["tm_reverse"] != 99.0
    # 역방향은 서열이 아니어서 계산값으로 교체, 정방향 꼬리 9 nt 만 더해진다
    assert pd["reverse_primer"] == f["reverse_gene_specific"]["sequence"]
    assert pd["amplicon_size_bp"] == 60 + 9
    assert "internal_cut_warning" in result["restriction_sites"]
    assert changes


def test_primer_variants_are_recognized():
    """태그 융합용(시작·종결코돈 제외) 프라이머와 ′ 표기를 맞는 것으로 본다."""
    f = _facts()
    rc = ncbi_cds._revcomp(CDS)
    no_stop_rev = "CCGCTCGAG" + rc[3:23]
    skip_atg_fwd = "CGCGGATCC" + CDS[3:23]
    result = {"target_gene": {}, "primer_design": {
        "forward_primer": "5′-" + skip_atg_fwd + "-3′", "reverse_primer": no_stop_rev,
        "tm_forward": 99, "tm_reverse": 99}}
    ncbi_cds.apply_to_cloning_output(result, f)
    pd = result["primer_design"]
    assert pd["reverse_primer"] == no_stop_rev and pd["forward_primer"].startswith("5′-")
    assert pd["amplicon_size_bp"] == 9 + 54 + 9      # 꼬리 9 + CDS(60-3-3) + 꼬리 9


def test_unmatched_dna_primer_kept_and_tm_removed():
    f = _facts()
    result = {"target_gene": {}, "cloning_strategy": "Tm 61.3°C 프라이머 사용",
              "primer_design": {"forward_primer": "GGGGGGGGGGCCCCCCCCCCAAAAA",
                                "reverse_primer": "x", "tm_forward": 61.3, "tm_reverse": 60}}
    ncbi_cds.apply_to_cloning_output(result, f)
    pd = result["primer_design"]
    assert pd["forward_primer"] == "GGGGGGGGGGCCCCCCCCCCAAAAA" and pd["tm_forward"] is None
    assert pd["amplicon_size_bp"] is None
    assert "61.3°C" in result["cloning_strategy"]   # Tm 숫자는 다른 뜻으로도 쓰여 지우지 않는다


def test_stale_size_removed_from_prose():
    f = _facts()
    result = {"target_gene": {"size_bp": 1500, "notes": "약 1500 bp 크기"},
              "cloning_strategy": "1500 bp 유전자를 21500 bp 와 비교", "primer_design": {}}
    ncbi_cds.apply_to_cloning_output(result, f)
    assert "1500 bp" not in result["target_gene"]["notes"]
    assert "21500 bp" in result["cloning_strategy"] and result["cloning_strategy"].startswith("[확인")


def test_parse_cds_fasta_requires_gene_match():
    text = (">lcl|NM_000546.6_cds_NP_000537.3_1 [gene=TP53] [protein_id=NP_000537.3] [gbkey=CDS]\n"
            "ATGGAG\nGAGCCG\n")
    assert ncbi_cds._parse_cds_fasta(text, "TP53") == {
        "transcript": "NM_000546.6", "protein_id": "NP_000537.3", "gene": "TP53", "cds": "ATGGAGGAGCCG"}
    assert ncbi_cds._parse_cds_fasta(text, "BRCA1") is None


def test_ncbi_failure_is_reported_not_raised():
    class Broken:
        async def fetch_refseq_cds(self, gene, organism):
            raise ExternalServiceError("NCBI", "HTTP 503")
    f, why = asyncio.run(ncbi_cds.collect_cds_facts("TP53", "Homo sapiens", client=Broken()))
    assert f is None and "503" in why


# === Metabolism (UniProt·ExPASy) ===

def test_verify_key_enzymes():
    client = FakeLookup(
        uniprot={"HK1": ("P19367", ["2.7.1.1"]), "HK2": ("P52789", ["2.7.1.1"])},
        expasy={"2.7.1.40": {"ec": "2.7.1.40", "name": "pyruvate kinase", "state": "active"},
                "1.1.1.5": {"ec": "1.1.1.5", "name": "Transferred entry: 1.1.1.303", "state": "transferred"}})
    enz = [
        {"enzyme_name": "Hexokinase", "gene_name": "HK1", "ec_number": "9.9.9.9"},   # 교정
        {"enzyme_name": "HK2", "gene_name": "HK2", "ec_number": "2.7.1.1"},          # 확인
        {"enzyme_name": "PK", "gene_name": "", "ec_number": "EC 2.7.1.40"},          # ExPASy 확인
        {"enzyme_name": "Old", "gene_name": "", "ec_number": "1.1.1.5"},             # 이관 → 삭제
        {"enzyme_name": "Fake", "gene_name": "", "ec_number": "8.8.8.8"},            # 없음 → 삭제
        {"enzyme_name": "Part", "gene_name": "", "ec_number": "2.7.1.-"},            # 부분 → 삭제
    ]
    rows = asyncio.run(db_lookups.verify_key_enzymes(enz, client))
    assert [e["ec_status"] for e in enz] == [CORRECTED, CONFIRMED, CONFIRMED, DELETED, DELETED, DELETED]
    assert enz[0]["ec_number"] == "2.7.1.1" and "UniProt" in enz[0]["ec_source"]
    assert enz[2]["ec_number"] == "2.7.1.40"
    assert all(e["ec_number"] == "" for e in enz[3:])
    assert [r[STATUS_KEY] for r in rows] == [e["ec_status"] for e in enz]


def test_verify_parts():
    client = FakeLookup(igem={"BBa_J23100": {"name": "BBa_J23100",
                                             "title": "constitutive promoter family member",
                                             "role": "Promoter"}})
    parts = [{"name": "J23100", "registry_id": "BBa_J23100"},
             {"name": "made-up", "registry_id": "BBa_Z99999"},
             {"name": "no-format", "registry_id": "pTet strong"}]
    rows = asyncio.run(db_lookups.verify_parts(parts, client))
    assert parts[0]["registry_id"] == "BBa_J23100" and parts[0]["registry_role"] == "Promoter"
    assert parts[1]["registry_id"] == "" and parts[2]["registry_id"] == ""
    assert [p["registry_status"] for p in parts] == [CONFIRMED, DELETED, DELETED]
    assert len(rows) == 3


def test_lookup_failure_is_not_deletion():
    client = FakeLookup(raise_on={"2.7.1.40", "pSB1C3"})
    enz = [{"gene_name": "", "ec_number": "2.7.1.40"}]
    rows = asyncio.run(db_lookups.verify_key_enzymes(enz, client))
    parts = [{"registry_id": "pSB1C3"}]
    prow = asyncio.run(db_lookups.verify_parts(parts, client))
    assert enz[0]["ec_number"] == "2.7.1.40" and enz[0]["ec_status"] == UNVERIFIED
    assert parts[0]["registry_id"] == "pSB1C3" and parts[0]["registry_status"] == UNVERIFIED
    assert db_lookups.values_to_redact(rows) == [] and db_lookups.values_to_redact(prow) == []


def test_redaction_targets_only_id_like_values():
    client = FakeLookup(raise_on={"BBa_K12345"})
    parts = [{"registry_id": "T7"}, {"registry_id": "BBa_Z99999"}, {"registry_id": "BBa_K12345"}]
    rows = asyncio.run(db_lookups.verify_parts(parts, client))
    gone = db_lookups.values_to_redact(rows)
    assert gone == ["BBa_Z99999"]   # T7 은 이름이라 빼고, 조회 실패한 것도 뺀다
    text = redact_values("T7 promoter 와 BBa_Z99999, BBa_K12345", gone)
    assert text.startswith("T7 promoter") and "BBa_Z99999" not in text and "BBa_K12345" in text


def test_corrected_ec_old_value_removed_but_confirmed_kept():
    client = FakeLookup(uniprot={"HK1": ("P19367", ["2.7.1.1"]), "HK2": ("P52789", ["2.7.1.1"])})
    enz = [{"gene_name": "HK1", "ec_number": "1.1.1.1"}, {"gene_name": "HK2", "ec_number": "2.7.1.1"},
           {"gene_name": "", "ec_number": "2.7.1.-"}]
    gone = db_lookups.values_to_redact(asyncio.run(db_lookups.verify_key_enzymes(enz, client)))
    assert "1.1.1.1" in gone and "2.7.1.1" not in gone and "2.7.1.-" in gone


def _mock_client(status, body=""):
    c = db_lookups.PublicLookupClient()
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(status, text=body)))
    return c


def test_http_status_meanings():
    async def go():
        assert await _mock_client(400).igem_part("GFP") is None          # 형식 아님 = 없음
        assert await _mock_client(404).igem_part("BBa_X1") is None
        assert await _mock_client(301).expasy_ec("9.9.9.9") is None     # ExPASy 의 '없음'
        for call in (lambda: _mock_client(403).expasy_ec("1.1.1.1"),
                     lambda: _mock_client(403).igem_part("BBa_X1")):
            try:
                await call()
                raise AssertionError("403 은 조회 실패로 올라와야 함")
            except ExternalServiceError:
                pass
    asyncio.run(go())


# === Target·Compound (ChEMBL) ===

def test_chembl_table_format():
    from agents.domain.drug.chembl_facts import _table
    ev = {"target_chembl_id": "CHEMBL203", "activity_count": 21342,
          "top_activities": [{"molecule_pref_name": "MOBOCERTINIB", "molecule_chembl_id": "CHEMBL4650319",
                              "standard_type": "IC50", "standard_value": "0.01", "standard_units": "nM",
                              "pchembl_value": "11.00", "document_chembl_id": "CHEMBL5257147"}],
          "mechanisms": [{"molecule_chembl_id": "A", "max_phase": 4},
                         {"molecule_chembl_id": "A", "max_phase": 4},
                         {"molecule_chembl_id": "B", "max_phase": 3}]}
    t = _table(ev, "EGFR", "test")
    assert t["rows"][0]["화합물"] == "MOBOCERTINIB" and t["rows"][0]["값"] == "0.01 nM"
    assert "21342건" in t["note"] and "승인 1개" in t["note"] and "임상 3상 1개" in t["note"]


def test_chembl_server_error_reported():
    from agents.domain.drug.chembl_facts import collect_chembl_facts

    class Broken:
        async def resolve_target_strict(self, acc, gene):
            raise ExternalServiceError("ChEMBL", "HTTP 500")

        async def close(self):
            pass
    t = asyncio.run(collect_chembl_facts("P00533", "EGFR", "test", client=Broken()))
    assert t["rows"] == [] and "500" in t["note"] and "찾지 못함" not in t["note"]


def _run(agent, llm_json, prev=()):
    class FakeLLM:
        async def generate(self, prompt, **kw):
            FakeLLM.prompt = prompt
            return llm_json
    agent.get_llm_client = AsyncMock(return_value=FakeLLM())
    out = asyncio.run(agent.run(AgentInput(query="test", previous_results=list(prev))))
    return out, getattr(FakeLLM, "prompt", "")


def test_target_and_compound_attach_chembl():
    import agents.domain.drug.target_agent as tm
    import agents.domain.drug.compound_agent as cm
    table = {"title": "ChEMBL 공개 근거 (EGFR)", "source": "ChEMBL CHEMBL203", "rows": [], "note": "x"}
    calls = []

    async def fake_resolve(pf, q, prev, prefer=("", "")):
        calls.append(prefer)
        return "P00533", "EGFR", "test"

    async def fake_collect(acc, gene, how):
        return table

    saved = [(m, m.resolve_lookup_target, m.collect_chembl_facts) for m in (tm, cm)]
    for m in (tm, cm):
        m.resolve_lookup_target, m.collect_chembl_facts = fake_resolve, fake_collect
    try:
        out, _ = _run(tm.TargetAgent(), '{"target_identification": {"target_gene": "EGFR"}}')
        assert out.status == "success" and out.result["db_facts"] == [table]
        prev = [AgentOutput(agent_name="Target_Agent", status="success", result={
            "target_identification": {"uniprot_id": "P00533", "target_gene": "EGFR",
                                      "uniprot_id_status": "verified"}})]
        out, _ = _run(cm.CompoundAgent(), "{}", prev)
        assert out.status == "success" and out.result["db_facts"] == [table]
        assert calls[-1] == ("P00533", "EGFR")   # Compound 는 Target 이 확인한 ID 를 쓴다
        prev = [AgentOutput(agent_name="Target_Agent", status="success", result={
            "target_identification": {"uniprot_id": "Q99999", "target_gene": "EGFR",
                                      "uniprot_id_status": "unverified"}})]
        _run(cm.CompoundAgent(), "{}", prev)
        assert calls[-1] == ("", "EGFR")         # 미확인 ID 는 버린다
    finally:
        for m, r, c in saved:
            m.resolve_lookup_target, m.collect_chembl_facts = r, c


def test_target_without_sequence_uses_gene_lookup():
    import agents.domain.drug.target_agent as tm

    async def fake_resolve(pf, q, prev, prefer=("", "")):
        return "P00533", "EGFR", "유전자명으로 UniProt 조회(사람 기준)"

    async def fake_collect(acc, gene, how):
        return None

    o = (tm.resolve_lookup_target, tm.collect_chembl_facts)
    tm.resolve_lookup_target, tm.collect_chembl_facts = fake_resolve, fake_collect
    try:
        out, _ = _run(tm.TargetAgent(),
                      '{"target_identification": {"target_gene": "EGFR", "uniprot_id": "P99999"}}')
        tid = out.result["target_identification"]
        assert tid["uniprot_id"] == "P00533" and tid["uniprot_id_status"] == "verified"
        out, _ = _run(tm.TargetAgent(),
                      '{"target_identification": {"target_gene": "KRAS", "uniprot_id": "P01116"}}')
        tid = out.result["target_identification"]
        assert tid["uniprot_id"] == "P01116" and tid["uniprot_id_status"] == "unverified"
    finally:
        tm.resolve_lookup_target, tm.collect_chembl_facts = o


# === 에이전트 연결 ===

def test_cloning_uses_cds_facts():
    import agents.domain.molecular.cloning_agent as clm
    f = _facts()

    async def fake_cds(gene, organism, protein_seq=""):
        assert gene == "UBC" and organism == "Homo sapiens"
        return f, ""

    orig = clm.collect_cds_facts
    clm.collect_cds_facts = fake_cds
    try:
        prev = [AgentOutput(agent_name="Sequence_Agent", status="success", result={"proteins": [{
            "accession": "P0CG48", "gene_names": ["UBC"], "organism": "Homo sapiens",
            "sequence": "MQIFVKTLTG"}]})]
        out, prompt = _run(clm.CloningAgent(), '{"target_gene": {"size_bp": 5}}', prev)
    finally:
        clm.collect_cds_facts = orig
    assert "NCBI 조회·계산된 CDS 정보" in prompt
    assert out.result["target_gene"]["size_bp"] == 60
    assert out.result["db_facts"][0]["title"] == "NCBI CDS 조회·계산"


def test_metabolism_and_parts_attach_tables():
    import agents.domain.aging.metabolism_agent as mm
    import agents.domain.synbio.parts_agent as pm

    async def fake_enz(enzymes, client, *a, **k):
        for e in enzymes:
            e["ec_number"] = "2.7.1.1"
        return [{"효소": "HK", "확정 EC": "2.7.1.1", STATUS_KEY: CORRECTED}]

    async def fake_parts(parts, client):
        return [{"부품": "J23100", "확정 ID": "BBa_J23100", STATUS_KEY: CONFIRMED}]

    o1, o2 = mm.verify_key_enzymes, pm.verify_parts
    mm.verify_key_enzymes, pm.verify_parts = fake_enz, fake_parts
    try:
        out, _ = _run(mm.MetabolismAgent(),
                      '{"key_enzymes": [{"enzyme_name": "HK", "gene_name": "HK1", "ec_number": "1.1.1.1"}]}')
        assert out.result["key_enzymes"][0]["ec_number"] == "2.7.1.1"
        assert out.result["db_facts"][0]["rows"][0]["확정 EC"] == "2.7.1.1"
        out, _ = _run(pm.PartsAgent(),
                      '{"parts_catalog": {"recommended_parts": [{"registry_id": "BBa_J23100"}]}}')
        assert out.result["db_facts"][0]["rows"][0]["확정 ID"] == "BBa_J23100"
    finally:
        mm.verify_key_enzymes, pm.verify_parts = o1, o2


def test_english_labels_follow_response_lang():
    token = set_response_lang("en")
    try:
        client = FakeLookup(uniprot={"HK1": ("P19367", ["2.7.1.1"])})
        rows = asyncio.run(db_lookups.verify_key_enzymes(
            [{"enzyme_name": "HK", "gene_name": "HK1", "ec_number": "1.1.1.1"}], client))
        assert "Final EC" in rows[0] and rows[0]["Status"] == "corrected"
        t = ncbi_cds.cds_fact_table(_facts(), [])
        assert t["title"] == "NCBI CDS lookup and calculation" and "Item" in t["rows"][0]
        assert redact_values("1500 bp", ["1500 bp"]) == "[unverified value]"
    finally:
        reset_response_lang(token)


async def live_check():
    """실제 DB 호출. 기대값은 각 DB 공개 기록: TP53 CDS 1182 bp(NM_000546.6),
    HK1 → EC 2.7.1.1, BBa_J23100 = Promoter, EGFR → CHEMBL203."""
    from agents.domain.drug.chembl_facts import collect_chembl_facts
    f, err = await ncbi_cds.collect_cds_facts("TP53", "Homo sapiens")
    print("NCBI TP53:", f and (f["transcript"], f["cds_length_bp"], f["gc_percent"]), err)
    async with db_lookups.PublicLookupClient() as c:
        enz = [{"gene_name": "HK1", "ec_number": "1.1.1.1"}, {"gene_name": "", "ec_number": "8.8.8.8"}]
        await db_lookups.verify_key_enzymes(enz, c)
        parts = [{"registry_id": "BBa_J23100"}, {"registry_id": "BBa_Z99999"}]
        await db_lookups.verify_parts(parts, c)
    print("EC:", [(e["ec_number"], e["ec_status"], e["ec_source"]) for e in enz])
    print("iGEM:", [(p["registry_id"], p.get("registry_role"), p["registry_status"]) for p in parts])
    t = await collect_chembl_facts("P00533", "EGFR", "live")
    print("ChEMBL:", t["source"], t["note"], t["rows"][:2])
    assert f and f["transcript"].startswith("NM_000546") and f["cds_length_bp"] == 1182
    assert enz[0]["ec_number"] == "2.7.1.1" and enz[1]["ec_number"] == ""
    assert parts[0].get("registry_role") == "Promoter" and parts[1]["registry_id"] == ""
    print("live 판정: NCBI·EC·iGEM 통과 (ChEMBL 은 서버 상태에 따라 생략될 수 있어 판정 제외)")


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

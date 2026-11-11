"""UniProt 조회값 → 도메인 에이전트 전달 테스트 (LLM·네트워크 불필요).

기대값은 코드가 아니라 ExPASy ProtParam 공개 결과에서 가져왔다.
사람 유비퀴틴(UniProt P0CG48 의 1-76): MW 8564.84 Da, pI 6.56, ε280 1490.
"""
import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.base import AgentInput, AgentOutput
from agents.base.protein_facts import (
    collect_protein_facts, compute_protein_facts, format_facts_block, match_accessions,
)

UBIQUITIN = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"


def _seq_result(sequence=UBIQUITIN, accession="P0CG48", gene="UBC"):
    return {
        "proteins": [{
            "accession": accession, "protein_name": "Polyubiquitin-C",
            "gene_names": [gene], "organism": "Homo sapiens",
            "sequence": sequence, "length": len(sequence),
        }],
        "total_found": 1,
    }


def test_compute_matches_expasy():
    f = compute_protein_facts(_seq_result()["proteins"][0])
    assert f["length_aa"] == 76
    assert f["cds_length_bp"] == 231
    assert abs(f["molecular_weight_kda"] - 8.56) < 0.01
    assert abs(f["isoelectric_point"] - 6.56) < 0.1
    assert f["extinction_coeff_reduced"] == 1490
    assert abs(f["abs_0_1_percent"] - 0.174) < 0.002  # ExPASy Abs 0.1% = 0.174
    assert f["computed"] is True


def test_nonstandard_residue_skips_computation():
    f = compute_protein_facts({"accession": "X1", "sequence": "MKXU"})
    assert f["computed"] is False and f["length_aa"] == 4
    assert "molecular_weight_kda" not in f


def test_no_sequence_agent_gives_nothing():
    assert collect_protein_facts({}) == ([], "")
    assert collect_protein_facts({"Sequence_Agent": {"proteins": [{"accession": "A"}]}}) == ([], "")
    assert format_facts_block([]) == ""


def test_block_and_match():
    facts, _ = collect_protein_facts({"Sequence_Agent": _seq_result()})
    block = format_facts_block(facts)
    assert "P0CG48" in block and "8.56 kDa" in block and "pI 6.56" in block
    assert match_accessions(facts, "ubc") == ["P0CG48"]
    assert match_accessions(facts, "TP53") == []


def _prot(acc, gene, org):
    return {"accession": acc, "gene_names": [gene], "organism": org, "sequence": UBIQUITIN}


def _intent(genes=(), organisms=()):
    ents = {"genes": list(genes)}
    if organisms:
        ents["organisms"] = list(organisms)
    return AgentOutput(agent_name="Intent_Analyzer", status="success", result={"entities": ents})


def test_selection_skips_search_order():
    """실서버에서 본 순서: TP53 검색 → TP53TG5, TP53BP1, TP53. 정확히 일치하는 TP53 만."""
    prev = {"Sequence_Agent": {"proteins": [
        _prot("Q9Y2B4", "TP53TG5", "Homo sapiens"), _prot("Q12888", "TP53BP1", "Homo sapiens"),
        _prot("P04637", "TP53", "Homo sapiens")]}}
    facts, note = collect_protein_facts(prev, "인간 TP53 클로닝", [_intent(["TP53"], ["human"])])
    assert [f["accession"] for f in facts] == ["P04637"] and "P04637" in note


def test_selection_prefers_named_or_human_organism():
    """실서버에서 본 순서: EGFR 검색 → 꿀벌, 생쥐, 사람."""
    prots = [_prot("P0CY46", "Egfr", "Apis mellifera"), _prot("Q01279", "Egfr", "Mus musculus"),
             _prot("P00533", "EGFR", "Homo sapiens")]
    prev = {"Sequence_Agent": {"proteins": prots}}
    facts, _ = collect_protein_facts(prev, "EGFR 표적 발굴", [_intent(["EGFR"])])
    assert [f["accession"] for f in facts] == ["P00533"]          # 생물종 언급 없음 → 사람
    facts, _ = collect_protein_facts(prev, "mouse EGFR", [_intent(["EGFR"], ["mouse"])])
    assert [f["accession"] for f in facts] == ["Q01279"]          # 질문이 생쥐를 지정


def test_selection_refuses_when_unsure():
    prev = {"Sequence_Agent": {"proteins": [_prot("Q9Y2B4", "TP53TG5", "Homo sapiens"),
                                             _prot("Q12888", "TP53BP1", "Homo sapiens")]}}
    facts, note = collect_protein_facts(prev, "TP53 발현", [_intent(["TP53"])])
    assert facts == [] and "TP53" in note                          # 일치하는 것이 없음
    prev = {"Sequence_Agent": {"proteins": [_prot("P0CY46", "Egfr", "Apis mellifera")]}}
    facts, note = collect_protein_facts(prev, "EGFR", [_intent(["EGFR"])])
    assert facts == [] and "Apis mellifera" in note                # 사람이 아님
    prev = {"Sequence_Agent": {"proteins": [_prot("A1", "X", "Homo sapiens"),
                                             _prot("A2", "Y", "Homo sapiens")]}}
    facts, note = collect_protein_facts(prev, "단백질 발현", [])
    assert facts == [] and note                                    # 질문에 유전자 없음


def _run_agent(agent_cls, llm_json, seq_result=None, query="ubiquitin 발현·정제", intent=None):
    import agents.domain.drug.target_agent as tm
    agent = agent_cls()
    captured = {}

    class FakeLLM:
        async def generate(self, prompt, **kw):
            captured["prompt"] = prompt
            return llm_json

    async def no_resolve(*a, **k):      # Target 의 UniProt·ChEMBL 조회는 네트워크라 막는다
        return "", "", ""

    async def no_chembl(*a, **k):
        return None

    agent.get_llm_client = AsyncMock(return_value=FakeLLM())
    prev = [intent] if intent else []
    if seq_result is not None:
        prev.append(AgentOutput(agent_name="Sequence_Agent", status="success", result=seq_result))
    saved = (tm.resolve_lookup_target, tm.collect_chembl_facts)
    tm.resolve_lookup_target, tm.collect_chembl_facts = no_resolve, no_chembl
    try:
        out = asyncio.run(agent.run(AgentInput(query=query, previous_results=prev)))
    finally:
        tm.resolve_lookup_target, tm.collect_chembl_facts = saved
    return out, captured["prompt"]


def test_molecular_agents_receive_facts():
    from agents.domain.molecular.cloning_agent import CloningAgent
    from agents.domain.molecular.expression_agent import ExpressionAgent
    from agents.domain.molecular.purification_agent import PurificationAgent
    import agents.domain.molecular.cloning_agent as clm

    async def no_ncbi(*a, **k):
        return None, "test"

    orig = clm.collect_cds_facts
    clm.collect_cds_facts = no_ncbi
    try:
        for cls in (CloningAgent, ExpressionAgent, PurificationAgent):
            out, prompt = _run_agent(cls, "{}", _seq_result())
            assert out.status == "success", cls
            assert "P0CG48" in prompt and "pI 6.56" in prompt, cls
            assert out.result["protein_facts"][0]["accession"] == "P0CG48", cls
    finally:
        clm.collect_cds_facts = orig


def test_wrong_protein_not_used_by_agent():
    """TP53 질문인데 TP53 이 없으면 값을 채우지 않고 사유를 보인다."""
    from agents.domain.molecular.purification_agent import PurificationAgent
    seq = {"proteins": [_prot("Q9Y2B4", "TP53TG5", "Homo sapiens")]}
    out, prompt = _run_agent(PurificationAgent, "{}", seq, query="TP53 정제",
                             intent=_intent(["TP53"]))
    assert out.result["protein_facts"] == []
    assert "Q9Y2B4" not in prompt.split("## 이전 분석 결과")[0]
    assert out.result["db_facts"] and "TP53" in out.result["db_facts"][0]["note"]


def test_molecular_agent_without_sequence_unchanged():
    from agents.domain.molecular.purification_agent import PurificationAgent
    out, prompt = _run_agent(PurificationAgent, "{}")
    assert out.result["protein_facts"] == [] and out.result["db_facts"] == []
    assert "조회·계산된 단백질 정보" not in prompt


def test_target_uniprot_id_corrected():
    from agents.domain.drug.target_agent import TargetAgent
    # LLM 이 틀린 ID 를 쓰면 조회한 accession 으로 바뀐다
    out, _ = _run_agent(TargetAgent,
        '{"target_identification": {"target_gene": "UBC", "uniprot_id": "Q99999"}}',
        _seq_result())
    tid = out.result["target_identification"]
    assert tid["uniprot_id"] == "P0CG48" and tid["uniprot_id_status"] == "verified"
    # 조회 목록에 없는 유전자에 대해 지어낸 ID 는 비운다
    out, _ = _run_agent(TargetAgent,
        '{"target_identification": {"target_gene": "EGFR", "uniprot_id": "P99999"}}',
        _seq_result())
    assert out.result["target_identification"]["uniprot_id"] == ""
    # 앞 단계 조회도, 유전자 조회 결과도 없으면 ID 는 두되 미확인으로 표시한다
    out, _ = _run_agent(TargetAgent,
        '{"target_identification": {"target_gene": "EGFR", "uniprot_id": "P00533"}}')
    tid = out.result["target_identification"]
    assert tid["uniprot_id"] == "P00533" and tid["uniprot_id_status"] == "unverified"


def test_cystine_and_trp_extinction():
    # Pace et al. (1995) 계수, ExPASy 와 같은 공식: Trp 5500, Tyr 1490, 시스틴 1쌍 125
    f = compute_protein_facts({"accession": "T1", "sequence": "MWCYC"})
    assert f["extinction_coeff_reduced"] == 5500 + 1490
    assert f["extinction_coeff_cystine"] == 5500 + 1490 + 125
    assert f["cysteine_count"] == 2


def test_target_gene_as_list_does_not_crash():
    from agents.domain.drug.target_agent import TargetAgent
    out, _ = _run_agent(TargetAgent,
        '{"target_identification": {"target_gene": ["UBC", "X"], "uniprot_id": "Q99999"}}',
        _seq_result())
    assert out.status == "success"
    assert out.result["target_identification"]["uniprot_id"] == "P0CG48"


def test_target_uses_human_among_species():
    """생쥐·사람 EGFR 이 함께 조회되면 사람을 골라 그 ID 로 맞춘다."""
    from agents.domain.drug.target_agent import TargetAgent
    two = {"proteins": [_prot("Q01279", "Egfr", "Mus musculus"),
                        _prot("P00533", "EGFR", "Homo sapiens")]}
    out, _ = _run_agent(TargetAgent,
        '{"target_identification": {"target_gene": "EGFR", "uniprot_id": "P99999"}}', two,
        query="EGFR 표적", intent=_intent(["EGFR"]))
    assert out.result["target_identification"]["uniprot_id"] == "P00533"


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t(); print(f"✓ {t.__name__}")
        except Exception as e:
            failed += 1; print(f"✗ {t.__name__}: {e!r}")
    print(f"{len(tests) - failed}/{len(tests)} PASSED")
    sys.exit(1 if failed else 0)

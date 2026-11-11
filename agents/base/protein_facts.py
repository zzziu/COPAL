"""앞 단계 Sequence_Agent 의 UniProt 조회 결과에서 '질문의 단백질'을 골라 사실값을 만든다.

도메인 에이전트(Cloning, Expression, Purification, Target)는 이전 결과를
`_format_previous_results()` 로 요약해 프롬프트에 넣는데, 그 요약은 키 7개만
골라 150자로 자르므로 UniProt 서열이 LLM 에 닿지 않았다. 그래서 LLM 이
단백질 크기·pI·MW 같은 값을 지어냈다.

단백질 고르기: UniProt 검색 결과의 순서를 믿으면 안 된다. 실서버에서 "TP53" 은
TP53TG5 → TP53BP1 → TP53 순서로, "EGFR" 은 꿀벌 → 생쥐 → 사람 순서로 왔다.
그래서 질문의 유전자명과 '정확히' 일치하는 항목만 쓰고, 생물종은 질문에 나온 것,
없으면 사람을 고른다. 하나로 정하지 못하면 값을 채우지 않고 사유를 남긴다.

계산(Biopython ProtParam)은 UniProt 정규 서열 전체 기준이다. 신호펩타이드·
프로펩타이드 절단이나 발현 태그는 반영하지 않으므로 그 사실을 값과 함께 표시한다.
"""
from __future__ import annotations

import re
from typing import Any

from Bio.SeqUtils.ProtParam import ProteinAnalysis

from .entity_utils import extract_search_terms
from .fact_common import db_fact_table, tr

_STANDARD_AA = frozenset("ACDEFGHIKLMNPQRSTVWY")

DEFAULT_ORGANISM = "homo sapiens"
# 질문·Intent 엔티티에 나오는 흔한 생물종 이름 → 학명(소문자)
_ORGANISM_ALIASES = {
    "human": "homo sapiens", "humans": "homo sapiens", "homo sapiens": "homo sapiens",
    "인간": "homo sapiens", "사람": "homo sapiens",
    "mouse": "mus musculus", "mice": "mus musculus", "murine": "mus musculus",
    "마우스": "mus musculus", "생쥐": "mus musculus",
    "rat": "rattus norvegicus", "랫드": "rattus norvegicus", "랫트": "rattus norvegicus",
    "yeast": "saccharomyces cerevisiae", "효모": "saccharomyces cerevisiae",
    "e. coli": "escherichia coli", "e.coli": "escherichia coli", "ecoli": "escherichia coli",
    "대장균": "escherichia coli",
    "zebrafish": "danio rerio", "제브라피시": "danio rerio",
    "drosophila": "drosophila melanogaster", "fruit fly": "drosophila melanogaster",
    "초파리": "drosophila melanogaster",
    "arabidopsis": "arabidopsis thaliana", "애기장대": "arabidopsis thaliana",
}


def source_note() -> str:
    return tr("UniProt 정규 서열 조회 + Biopython ProtParam 계산",
              "UniProt canonical sequence + Biopython ProtParam calculation")


def basis_note() -> str:
    return tr("전구체 전체 서열 기준 (신호펩타이드·태그 미반영)",
              "full precursor sequence (signal peptide and tags not removed)")


def _clean_sequence(seq: Any) -> str:
    if not isinstance(seq, str):
        return ""
    return re.sub(r"[^A-Za-z]", "", seq).upper()


def proteins_from_results(previous_results: dict[str, Any]) -> list[dict[str, Any]]:
    """Sequence_Agent 결과에서 서열이 있는 단백질 항목만 꺼낸다 (검색 순서 그대로)."""
    seq_result = previous_results.get("Sequence_Agent")
    if not isinstance(seq_result, dict):
        return []
    proteins = seq_result.get("proteins", [])
    if not isinstance(proteins, list):
        return []
    return [p for p in proteins
            if isinstance(p, dict) and _clean_sequence(p.get("sequence"))]


# === 질문의 단백질 고르기 ===

def query_targets(query: str, previous_outputs: list) -> tuple[list[str], list[str]]:
    """(질문의 유전자 목록, 질문의 생물종 학명 목록).

    유전자는 Intent_Analyzer 엔티티와 질문 속 유전자 기호 모양 단어에서만 뽑는다.
    Sequence·Literature 결과에서 뽑으면 검색이 끌어온 TP53TG5 같은 이름이 섞인다.
    """
    intent_only = [p for p in previous_outputs
                   if getattr(p, "agent_name", None) == "Intent_Analyzer"]
    genes = extract_search_terms(query, intent_only, term_types=["genes", "proteins"],
                                 include_raw_query_fallback=True, gene_like_only=True)

    names: list[str] = []
    for p in intent_only:
        ents = (getattr(p, "result", None) or {}).get("entities", {})
        if isinstance(ents, dict):
            names += [o for o in ents.get("organisms", []) if isinstance(o, str)]
    text = " ".join([query.lower()] + [n.lower() for n in names])
    organisms: list[str] = []
    for alias, sci in _ORGANISM_ALIASES.items():
        if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", text) and sci not in organisms:
            organisms.append(sci)
    return genes, organisms


def _organism_matches(protein: dict, wanted: str) -> bool:
    return str(protein.get("organism", "")).lower().startswith(wanted)


def select_target_proteins(
    proteins: list[dict], genes: list[str], organisms: list[str],
) -> tuple[list[dict], str]:
    """(고른 단백질, 사유). 유전자마다 하나. 정하지 못하면 빈 목록과 사유."""
    if not proteins:
        return [], ""
    gene_keys = [g.strip().upper() for g in genes if g.strip()]

    if not gene_keys:
        if len(proteins) == 1:
            return proteins, tr("조회된 단백질이 하나뿐이라 그것을 사용",
                                "only one protein was retrieved, so it was used")
        return [], tr("질문에서 유전자를 찾지 못해 대상 단백질을 정하지 못함",
                      "no gene found in the question, so the target protein was not chosen")

    wanted = organisms or [DEFAULT_ORGANISM]
    selected: list[dict] = []
    problems: list[str] = []
    for key in gene_keys:
        exact = [p for p in proteins
                 if key == str(p.get("accession", "")).upper()
                 or key in {str(n).upper() for n in (p.get("gene_names") or [])}]
        if not exact:
            continue
        in_org = [p for p in exact if any(_organism_matches(p, w) for w in wanted)]
        if in_org:
            if in_org[0] not in selected:
                selected.append(in_org[0])
        else:
            found = sorted({str(p.get("organism", "")) for p in exact})
            problems.append(tr(f"{key}: 원하는 생물종({', '.join(wanted)})이 아님 — 조회된 생물종 {', '.join(found)}",
                               f"{key}: not the wanted organism ({', '.join(wanted)}) — retrieved {', '.join(found)}"))

    org_label = ", ".join(organisms) if organisms else tr("사람(기본값)", "human (default)")
    if selected:
        names = ", ".join(f"{(p.get('gene_names') or ['?'])[0]} {p.get('accession', '')}"
                          for p in selected)
        note = tr(f"질문의 유전자·생물종({org_label}) 기준으로 선택: {names}",
                  f"chosen by the question's gene and organism ({org_label}): {names}")
        if problems:
            note += " · " + " · ".join(problems)
        return selected, note
    if problems:
        return [], " · ".join(problems)
    retrieved = ", ".join(sorted({(p.get("gene_names") or ["?"])[0] for p in proteins}))
    return [], tr(f"조회된 단백질({retrieved}) 중 질문의 유전자({', '.join(gene_keys)})와 "
                  "정확히 일치하는 것이 없어 값을 채우지 않음",
                  f"none of the retrieved proteins ({retrieved}) exactly matches the question's "
                  f"gene ({', '.join(gene_keys)}), so no values were filled")


# === 물성 계산 ===

def compute_protein_facts(protein: dict[str, Any]) -> dict[str, Any] | None:
    """단백질 한 개의 조회값과 계산값. 서열이 없으면 None."""
    seq = _clean_sequence(protein.get("sequence"))
    if not seq:
        return None

    gene_names = protein.get("gene_names") or []
    if isinstance(gene_names, str):
        gene_names = [gene_names]

    facts: dict[str, Any] = {
        "accession": protein.get("accession", ""),
        "gene_names": list(gene_names),
        "protein_name": protein.get("protein_name", ""),
        "organism": protein.get("organism", ""),
        "length_aa": len(seq),
        # 종결코돈 포함 CDS 길이. 서열 길이에서 환산한 값이지 게놈 좌표가 아니다.
        "cds_length_bp": (len(seq) + 1) * 3,
        "source": source_note(),
        "basis": basis_note(),
    }

    nonstandard = sorted(set(seq) - _STANDARD_AA)
    if nonstandard:
        # ProtParam 은 X/U/B/Z 같은 문자가 있으면 MW·pI 를 계산하지 못한다.
        facts["computed"] = False
        facts["note"] = tr(f"비표준 잔기({''.join(nonstandard)}) 포함으로 물성 계산 생략",
                           f"non-standard residues ({''.join(nonstandard)}); properties not computed")
        return facts

    pa = ProteinAnalysis(seq)
    mw = pa.molecular_weight()
    eps_reduced, eps_cystine = pa.molar_extinction_coefficient()
    facts.update({
        "computed": True,
        "molecular_weight_kda": round(mw / 1000, 2),
        "isoelectric_point": round(pa.isoelectric_point(), 2),
        "extinction_coeff_reduced": eps_reduced,
        "extinction_coeff_cystine": eps_cystine,
        # 1 mg/mL 일 때 280 nm 흡광도 (Cys 환원 상태)
        "abs_0_1_percent": round(eps_reduced / mw, 3) if eps_reduced else 0.0,
        "gravy": round(pa.gravy(), 3),
        "instability_index": round(pa.instability_index(), 2),
        "cysteine_count": seq.count("C"),
    })
    return facts


def collect_protein_facts(
    previous_results: dict[str, Any], query: str = "", previous_outputs: list | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """(질문의 단백질 사실값, 고른 사유). 앞 단계 UniProt 결과가 없으면 ([], "")."""
    proteins = proteins_from_results(previous_results)
    if not proteins:
        return [], ""
    genes, organisms = query_targets(query, previous_outputs or [])
    chosen, note = select_target_proteins(proteins, genes, organisms)
    facts = [f for f in (compute_protein_facts(p) for p in chosen) if f]
    return facts, note


def sequence_for(previous_results: dict[str, Any], accession: str) -> str:
    """고른 단백질의 서열 (Cloning 이 NCBI 번역 서열과 대조할 때 쓴다)."""
    for p in proteins_from_results(previous_results):
        if p.get("accession") == accession:
            return _clean_sequence(p.get("sequence"))
    return ""


def selection_table(note: str) -> dict | None:
    """단백질을 고르지 못했을 때 결과 화면에 사유를 보이는 표."""
    if not note:
        return None
    return db_fact_table(tr("대상 단백질 선택", "Target protein selection"), "UniProt", [], note)


# === 프롬프트 ===

def format_facts_block(facts: list[dict[str, Any]]) -> str:
    """프롬프트에 넣을 사실값 블록. 사실값이 없으면 빈 문자열."""
    if not facts:
        return ""
    lines = [
        f"### 조회·계산된 단백질 정보 ({source_note()})",
        "아래 수치는 실제 조회·계산 값이다. 이 단백질의 크기, 분자량, 등전점, "
        "흡광계수를 쓸 때는 반드시 아래 값을 그대로 인용하고 다른 수치를 만들지 마라. "
        f"값은 {basis_note()}이므로, 태그나 절단을 고려해야 하면 그 사실을 함께 밝혀라.",
    ]
    for f in facts:
        genes = ", ".join(f["gene_names"]) or "N/A"
        head = (f"- {f['protein_name'] or genes} (UniProt {f['accession']}, "
                f"유전자 {genes}, {f['organism']}): {f['length_aa']} aa, "
                f"CDS {f['cds_length_bp']} bp(종결코돈 포함)")
        if f.get("computed"):
            head += (f", MW {f['molecular_weight_kda']} kDa, pI {f['isoelectric_point']}, "
                     f"ε280 {f['extinction_coeff_reduced']} M⁻¹cm⁻¹(환원)"
                     f"/{f['extinction_coeff_cystine']}(시스틴), "
                     f"Abs 0.1% {f['abs_0_1_percent']}, GRAVY {f['gravy']}, "
                     f"불안정성 지수 {f['instability_index']}, Cys {f['cysteine_count']}개")
        elif f.get("note"):
            head += f" ({f['note']})"
        lines.append(head)
    return "\n".join(lines)


def prepend_facts_block(facts: list[dict[str, Any]], previous_text: str) -> str:
    """이전 결과 요약 앞에 사실값 블록을 붙인다. 사실값이 없으면 요약 그대로."""
    block = format_facts_block(facts)
    return f"{block}\n\n{previous_text}" if block else previous_text


def match_accessions(facts: list[dict[str, Any]], gene_or_protein: Any) -> list[str]:
    """유전자명(또는 단백질명)과 일치하는 사실값의 accession 목록.

    LLM 이 이름을 리스트로 줄 수도 있어 문자열·리스트를 모두 받는다.
    """
    names_in = gene_or_protein if isinstance(gene_or_protein, list) else [gene_or_protein]
    keys = {str(n).strip().upper() for n in names_in if isinstance(n, str) and n.strip()}
    if not keys:
        return []
    found: list[str] = []
    for f in facts:
        names = {str(g).upper() for g in f.get("gene_names", [])}
        names.add(str(f.get("protein_name", "")).upper())
        acc = f.get("accession", "")
        if acc and keys & names and acc not in found:
            found.append(acc)
    return found

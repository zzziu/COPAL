"""Cloning_Agent 용: NCBI RefSeq 에서 CDS 염기서열을 받아 클로닝 수치를 계산한다.

예전에는 유전자 크기, GC%, 프라이머, Tm 을 전부 LLM 이 지어냈다.
UniProt 은 단백질 서열만 주므로 이 값들은 NCBI 염기서열이 있어야 나온다.

- 조회(NCBIClient): NCBI E-utilities. RefSeq Select(유전자당 대표 전사체 1개) 의 CDS.
  요청 간격은 문헌 검색(PubMed)과 같은 NCBI 한도를 공유한다(http_retry.NCBI_LIMITERS).
- 계산: Biopython — GC%, 유전자 특이 프라이머와 Tm(nearest-neighbor),
  CDS 안을 자르는 흔한 제한효소, 번역 서열과 UniProt 서열 일치 여부.
- 검증: LLM 이 쓴 프라이머가 실제 CDS 끝과 맞는지 확인하고, Tm·증폭 크기를
  다시 계산한다. 서열이 아니면(자리표시) 계산값으로 바꾸고, 서열인데 결합 위치를
  못 찾으면 프라이머는 두고 근거 없는 Tm 만 지운다.
"""
from __future__ import annotations

import re
from typing import Any

import httpx
from Bio.Restriction import RestrictionBatch
from Bio.Seq import Seq
from Bio.SeqUtils import MeltingTemp, gc_fraction
from loguru import logger

from config.settings import get_settings

from .exceptions import ExternalServiceError
from .fact_common import db_fact_table, redact_values, tr
from .http_retry import NCBI_LIMITERS, request_with_retry

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# 발현 벡터 MCS 에 흔히 쓰는 효소
COMMON_ENZYMES = (
    "NdeI", "NcoI", "BamHI", "EcoRI", "HindIII", "XhoI", "NotI", "XbaI",
    "SalI", "KpnI", "SacI", "PstI", "NheI", "BglII",
)

MIN_PRIMER, MAX_PRIMER, TARGET_TM = 18, 30, 58.0
MIN_ANNEAL = 15
# 결합 시작 위치 허용 범위. 시작코돈·종결코돈을 빼거나(태그 융합), NcoI 설계처럼
# 앞쪽 몇 염기를 바꾼 프라이머도 맞는 것으로 본다.
MAX_ANNEAL_OFFSET = 12


def tm_note() -> str:
    return tr("Tm: Biopython Tm_NN (nearest-neighbor, Na⁺ 50 mM, 프라이머 25 nM 기본 조건)",
              "Tm: Biopython Tm_NN (nearest-neighbor, default Na⁺ 50 mM, primer 25 nM)")


def size_note() -> str:
    return tr("크기는 CDS 길이(시작~종결코돈)이며 게놈상 유전자 길이가 아님",
              "size is the CDS length (start to stop codon), not the genomic gene length")


class NCBIClient:
    """NCBI E-utilities 클라이언트 (nuccore CDS). 비정상 응답은 ExternalServiceError."""

    def __init__(self, timeout: float = 10.0):
        s = get_settings()
        self.api_key = s.ncbi_api_key or s.pubmed_api_key
        self._limiter = NCBI_LIMITERS[bool(self.api_key)]
        self.timeout = timeout

    async def fetch_refseq_cds(self, gene: str, organism: str) -> dict | None:
        """RefSeq Select 전사체의 CDS. 없으면 None."""
        if not gene or not organism:
            return None
        base: dict[str, Any] = {"api_key": self.api_key} if self.api_key else {}
        term = f'{gene}[Gene Name] AND "{organism}"[Organism] AND refseq_select[filter]'
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await request_with_retry(
                client, "GET", f"{EUTILS}/esearch.fcgi", service="NCBI", limiter=self._limiter,
                params={**base, "db": "nuccore", "term": term, "retmode": "json", "retmax": 5})
            if r.status_code != 200:
                raise ExternalServiceError("NCBI", f"HTTP {r.status_code}", url=str(r.url))
            ids = r.json().get("esearchresult", {}).get("idlist", [])
            if not ids:
                return None
            r = await request_with_retry(
                client, "GET", f"{EUTILS}/efetch.fcgi", service="NCBI", limiter=self._limiter,
                params={**base, "db": "nuccore", "id": ids[0],
                        "rettype": "fasta_cds_na", "retmode": "text"})
            if r.status_code != 200:
                raise ExternalServiceError("NCBI", f"HTTP {r.status_code}", url=str(r.url))
        return _parse_cds_fasta(r.text, gene)


def _parse_cds_fasta(text: str, gene: str) -> dict | None:
    """요청한 유전자의 CDS. 유전자명이 맞는 레코드가 없으면 다른 것으로 대신하지 않는다."""
    records = []
    for block in text.split(">")[1:]:
        header, _, body = block.partition("\n")
        seq = re.sub(r"[^ACGTNacgtn]", "", body).upper()
        if seq:
            records.append((header, seq))
    pick = next((r for r in records if f"[gene={gene}]".lower() in r[0].lower()), None)
    if pick is None:
        return None
    header, seq = pick
    m = re.match(r"lcl\|([A-Z]{2}_\d+\.\d+)", header)

    def tag(k: str) -> str:
        found = re.search(rf"\[{k}=([^\]]+)\]", header)
        return found.group(1) if found else ""

    return {"transcript": m.group(1) if m else "", "protein_id": tag("protein_id"),
            "gene": tag("gene") or gene, "cds": seq}


def _tm(seq: str) -> float:
    return round(MeltingTemp.Tm_NN(seq), 1)


def _revcomp(seq: str) -> str:
    return str(Seq(seq).reverse_complement())


def _end_primer(template: str) -> dict:
    """template 5' 끝에서 시작하는 유전자 특이 프라이머. Tm≥58℃ 인 가장 짧은 것,
    가능하면 3' 끝이 G/C(GC clamp)인 길이를 고른다."""
    candidates = []
    for n in range(MIN_PRIMER, min(MAX_PRIMER, len(template)) + 1):
        s = template[:n]
        t = _tm(s)
        if t >= TARGET_TM:
            candidates.append((s, t))
            if s[-1] in "GC":
                return {"sequence": s, "length": n, "tm": t}
    s, t = candidates[0] if candidates else (template[:MAX_PRIMER], _tm(template[:MAX_PRIMER]))
    return {"sequence": s, "length": len(s), "tm": t}


def _internal_sites(cds: str) -> dict[str, list[int]]:
    hits = RestrictionBatch(list(COMMON_ENZYMES)).search(Seq(cds), linear=True)
    return {str(e): sorted(pos) for e, pos in hits.items() if pos}


def analyze_cds(cds_record: dict, organism: str, protein_seq: str = "") -> dict:
    """CDS 로 계산한 클로닝 수치. '_' 로 시작하는 키는 내부용(결과 화면에 안 씀)."""
    cds = cds_record["cds"]
    translation = str(Seq(cds).translate(to_stop=True)) if len(cds) >= 3 else ""
    sites = _internal_sites(cds)
    facts = {
        "gene": cds_record["gene"],
        "organism": organism,
        "transcript": cds_record["transcript"],
        "protein_id": cds_record["protein_id"],
        "cds_length_bp": len(cds),
        "gc_percent": round(gc_fraction(cds) * 100, 1),
        "starts_with_atg": cds.startswith("ATG"),
        "forward_gene_specific": _end_primer(cds),
        "reverse_gene_specific": _end_primer(_revcomp(cds)),
        "internal_sites": sites,
        "non_cutting_enzymes": [e for e in COMMON_ENZYMES if e not in sites],
        "source": tr(f"NCBI RefSeq Select {cds_record['transcript']} CDS + Biopython 계산",
                     f"NCBI RefSeq Select {cds_record['transcript']} CDS + Biopython calculation"),
        # 프라이머 검증용 템플릿 끝 서열
        "_fwd_template": cds[:60],
        "_rev_template": _revcomp(cds)[:60],
    }
    if protein_seq:
        facts["matches_uniprot"] = translation == protein_seq.upper()
    return facts


def format_cds_block(f: dict) -> str:
    """프롬프트용 (LLM 지시는 다른 프롬프트처럼 한국어)."""
    sites = ", ".join(f"{e}({len(p)}곳)" for e, p in f["internal_sites"].items()) or "없음"
    fwd, rev = f["forward_gene_specific"], f["reverse_gene_specific"]
    lines = [
        f"### NCBI 조회·계산된 CDS 정보 ({f['source']})",
        "아래 값은 실제 조회·계산 값이다. 유전자 크기, GC%, 프라이머의 유전자 특이 부분과 "
        "Tm 은 반드시 이 값을 써라. 프라이머는 아래 유전자 특이 서열의 5' 쪽에 제한효소 "
        "자리와 보호 염기만 덧붙여 만들고, 유전자 특이 부분을 바꾸지 마라. "
        "CDS 안을 자르는 효소는 클로닝 자리로 고르지 마라.",
        f"- {f['gene']} ({f['organism']}), {f['transcript']}: CDS {f['cds_length_bp']} bp, "
        f"GC {f['gc_percent']}%",
        f"- 정방향 유전자 특이 프라이머: 5'-{fwd['sequence']}-3' ({fwd['length']} nt, Tm {fwd['tm']}℃)",
        f"- 역방향 유전자 특이 프라이머: 5'-{rev['sequence']}-3' ({rev['length']} nt, Tm {rev['tm']}℃, "
        "종결코돈 포함)",
        f"- CDS 안을 자르는 효소: {sites}",
        f"- CDS 를 자르지 않는 효소: {', '.join(f['non_cutting_enzymes']) or '없음'}",
        f"- {tm_note()}",
    ]
    if "matches_uniprot" in f:
        lines.append(f"- 번역 서열과 UniProt 서열 일치: {'예' if f['matches_uniprot'] else '아니오'}")
    return "\n".join(lines)


def _as_dna(text: Any) -> str:
    """LLM 이 쓴 프라이머 문자열에서 서열만. 서열이 아니면 빈 문자열."""
    if not isinstance(text, str):
        return ""
    s = re.sub(r"[53]\s*['’′`]|[\s\-–—_]", "", text)
    return s.upper() if s and re.fullmatch(r"[ACGTacgt]+", s) else ""


def _anneal(primer: str, template_start: str) -> tuple[int, int]:
    """(결합 길이 k, 템플릿에서의 시작 위치). primer 의 3' 끝 k nt 가 템플릿 앞쪽
    MAX_ANNEAL_OFFSET 안에서 시작해 그대로 겹치는 가장 긴 경우. 없으면 (0, 0)."""
    for k in range(len(primer), MIN_ANNEAL - 1, -1):
        off = template_start.find(primer[-k:])
        if 0 <= off <= MAX_ANNEAL_OFFSET:
            return k, off
    return 0, 0


def _enzyme_names(text: Any) -> list[str]:
    if not isinstance(text, str):
        return []
    return [e for e in COMMON_ENZYMES if re.search(rf"\b{e}\b", text)]


def apply_to_cloning_output(result: dict, f: dict) -> list[str]:
    """LLM 출력의 수치를 조회·계산 값으로 맞춘다. 바꾼 내용을 문장으로 돌려준다."""
    changes: list[str] = []
    stale: list[str] = []   # 서술 칸에서 지울 LLM 의 옛 값

    tg = result.get("target_gene")
    if isinstance(tg, dict):
        old = tg.get("size_bp")
        if old not in (None, "", 0, f["cds_length_bp"]):
            stale += [f"{old} bp", f"{old}bp"]
        tg.update({"gene_name": f["gene"], "organism": f["organism"],
                   "size_bp": f["cds_length_bp"], "gc_content_percent": f["gc_percent"]})
        changes.append(tr("유전자 크기·GC% 를 NCBI CDS 값으로 설정",
                          "gene size and GC% set from the NCBI CDS"))

    pd = result.get("primer_design")
    if isinstance(pd, dict):
        checks = []
        spans = {}   # key -> (primer 길이, 결합 길이, 시작 위치)
        for side, key, tm_key, tpl, gs_key in (
            (tr("정방향", "Forward"), "forward_primer", "tm_forward", f["_fwd_template"], "forward_gene_specific"),
            (tr("역방향", "Reverse"), "reverse_primer", "tm_reverse", f["_rev_template"], "reverse_gene_specific"),
        ):
            raw = pd.get(key)
            seq = _as_dna(raw)
            if seq:
                k, off = _anneal(seq, tpl)
                if k:
                    pd[tm_key] = _tm(seq[-k:])
                    spans[key] = (len(seq), k, off)
                    checks.append(tr(f"{side}: 3' 쪽 {k} nt 가 CDS 끝" + ("" if off == 0 else f"에서 {off} nt 안쪽") +
                                     "과 일치, 결합부 Tm 재계산",
                                     f"{side}: 3' {k} nt match the CDS end" + ("" if off == 0 else f" ({off} nt inside)") +
                                     ", annealing Tm recalculated"))
                else:
                    pd[tm_key] = None
                    checks.append(tr(f"{side}: CDS 양 끝 근처에서 결합 위치를 찾지 못함 — 확인 필요 (Tm 삭제)",
                                     f"{side}: no binding site found near the CDS ends — check needed (Tm removed)"))
            else:
                gs = f[gs_key]
                pd[key] = gs["sequence"]
                pd[tm_key] = gs["tm"]
                spans[key] = (gs["length"], gs["length"], 0)
                checks.append(tr(f"{side}: LLM 값이 서열이 아니어서(자리표시 등) 계산한 유전자 특이 서열로 교체 "
                                 "— 제한효소 꼬리는 직접 붙여야 함",
                                 f"{side}: LLM value was not a sequence (placeholder); replaced with the computed "
                                 "gene-specific sequence — add restriction-site tails yourself"))
                if isinstance(raw, str) and raw.strip():
                    stale.append(raw.strip())
        if len(spans) == 2:
            (lf, kf, of), (lr, kr, orr) = spans["forward_primer"], spans["reverse_primer"]
            # 증폭 크기 = 정방향 꼬리 + CDS 중 두 결합 시작점 사이 + 역방향 꼬리
            pd["amplicon_size_bp"] = (lf - kf) + (f["cds_length_bp"] - of - orr) + (lr - kr)
        else:
            pd["amplicon_size_bp"] = None
            checks.append(tr("결합 위치를 확인하지 못한 프라이머가 있어 증폭 크기를 계산하지 않음",
                             "amplicon size not computed because a primer's binding site is unconfirmed"))
        pd["verification"] = checks
        pd["tm_note"] = tm_note()
        changes.extend(checks)

    rs = result.get("restriction_sites")
    if isinstance(rs, dict):
        chosen = _enzyme_names(rs.get("enzyme_5prime")) + _enzyme_names(rs.get("enzyme_3prime"))
        cutting = [e for e in chosen if e in f["internal_sites"]]
        if cutting:
            where = ", ".join(str(f["internal_sites"][e]) for e in cutting)
            ok = ", ".join(f["non_cutting_enzymes"])
            rs["internal_cut_warning"] = tr(
                f"{', '.join(cutting)} 은(는) CDS 안을 자릅니다 (위치: {where}). 자르지 않는 효소: {ok}",
                f"{', '.join(cutting)} cuts inside the CDS (positions: {where}). Non-cutting enzymes: {ok}")
            changes.append(tr(f"선택된 효소 {', '.join(cutting)} 가 CDS 안을 자른다는 경고 추가",
                              f"warning added: chosen enzyme {', '.join(cutting)} cuts inside the CDS"))

    if stale:
        for key in ("cloning_strategy", "target_gene", "restriction_sites"):
            if key in result:
                result[key] = redact_values(result[key], stale)
        if isinstance(pd, dict) and "notes" in pd:
            pd["notes"] = redact_values(pd["notes"], stale)
        changes.append(tr("서술 칸에 남은 LLM 의 옛 값 삭제", "stale LLM values removed from the text"))
    return changes


async def collect_cds_facts(gene: str, organism: str, protein_seq: str = "",
                            client: NCBIClient | None = None) -> tuple[dict | None, str]:
    """(사실값, 사유). 조회 실패는 사유로 돌려준다 (에이전트는 사실값 없이 진행)."""
    client = client or NCBIClient()
    try:
        rec = await client.fetch_refseq_cds(gene, organism)
    except (ExternalServiceError, ValueError) as e:   # ValueError: 응답 JSON 이 깨짐
        logger.warning(f"NCBI CDS 조회 실패 ({gene}, {organism}): {e}")
        return None, tr(f"NCBI 조회 실패: {e}", f"NCBI lookup failed: {e}")
    if not rec:
        return None, tr(f"NCBI RefSeq Select 에서 {gene} ({organism}) CDS 를 찾지 못함",
                        f"no RefSeq Select CDS found in NCBI for {gene} ({organism})")
    return analyze_cds(rec, organism, protein_seq), ""


def cds_fact_table(f: dict, changes: list[str]) -> dict:
    """결과 화면용 표."""
    fwd, rev = f["forward_gene_specific"], f["reverse_gene_specific"]
    item, val = tr("항목", "Item"), tr("값", "Value")
    rows = [
        {item: tr("전사체 / 단백질", "Transcript / protein"), val: f"{f['transcript']} / {f['protein_id']}"},
        {item: tr("CDS 길이", "CDS length"), val: f"{f['cds_length_bp']} bp"},
        {item: tr("GC 함량", "GC content"), val: f"{f['gc_percent']}%"},
        {item: tr("정방향 유전자 특이 프라이머", "Forward gene-specific primer"),
         val: f"{fwd['sequence']} ({fwd['length']} nt, Tm {fwd['tm']}℃)"},
        {item: tr("역방향 유전자 특이 프라이머", "Reverse gene-specific primer"),
         val: f"{rev['sequence']} ({rev['length']} nt, Tm {rev['tm']}℃)"},
        {item: tr("CDS 안을 자르는 효소", "Enzymes cutting inside the CDS"),
         val: ", ".join(f"{e} {p}" for e, p in f["internal_sites"].items()) or tr("없음", "none")},
    ]
    if "matches_uniprot" in f:
        rows.append({item: tr("번역 서열 = UniProt 서열", "Translation = UniProt sequence"),
                     val: tr("일치", "match") if f["matches_uniprot"] else tr("불일치", "mismatch")})
    note = f"{size_note()} · {tm_note()}"
    if changes:
        note += tr(" · LLM 출력 교정: ", " · LLM output corrected: ") + " / ".join(changes)
    return db_fact_table(tr("NCBI CDS 조회·계산", "NCBI CDS lookup and calculation"), f["source"], rows, note)

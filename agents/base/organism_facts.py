"""생물종 사실값 — NCBI Taxonomy·참조 게놈(NCBI Datasets), IEDB 에피토프.

Pathogen·Vaccine·Taxonomy 에이전트는 분류 계통, 게놈 크기·GC%, 에피토프를 전부
LLM 이 지어냈다. 이 모듈은 질문의 생물종을 NCBI Taxonomy 에서 확정하고,
그 taxid 로 참조 게놈 통계와 IEDB 의 실험 확인 에피토프를 가져온다.

- 생물종 고르기: 앞 단계 UniProt 결과의 생물종(학명) → Intent 엔티티 organisms →
  질문 속 학명 순으로 NCBI Taxonomy 에 조회해 처음 확정되는 것을 쓴다. 병원체·백신
  질문에서는 숙주(사람·생쥐·랫드)를 건너뛴다.
- 조회 실패는 사유로 남기고(미확인), '없음'과 구분한다.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import quote

import httpx
from loguru import logger

from .exceptions import ExternalServiceError
from .fact_common import db_fact_table, tr
from .http_retry import NCBI_LIMITERS, RateLimiter, request_with_retry

DATASETS = "https://api.ncbi.nlm.nih.gov/datasets/v2"
IEDB = "https://query-api.iedb.org/epitope_search"
_IEDB_LIMIT = RateLimiter(3)
# IEDB 는 느리다. 재시도(1초·3초 대기) 한 벌이 끝나기 전에 25초로 끊으면 에피토프를
# 받고도 버리게 된다(실측 약 35초). 오케스트레이터가 에이전트별 상한을 쓰지 않으므로
# 여기서만 묶는다.
ORGANISM_TIMEOUT = 45.0
HOST_TAXA = {9606, 10090, 10116}      # 사람, 생쥐, 랫드
_RANKS = ("domain", "realm", "kingdom", "phylum", "class", "order", "family", "genus", "species")


class NCBIDatasetsClient:
    """NCBI Datasets v2 — 분류 계통과 참조 게놈 통계. 비정상 응답은 ExternalServiceError."""

    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self._limiter = NCBI_LIMITERS[False]

    async def _get(self, path: str, params: dict | None = None) -> dict | None:
        url = f"{DATASETS}/{path}"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await request_with_retry(client, "GET", url, service="NCBI Datasets",
                                         limiter=self._limiter, params=params or {})
        if r.status_code in (400, 404):
            return None
        if r.status_code != 200:
            raise ExternalServiceError("NCBI Datasets", f"HTTP {r.status_code}", url=url)
        return r.json()

    async def taxonomy(self, name_or_id: str) -> dict | None:
        """{tax_id, name, rank, classification{rank: name}}. 없으면 None."""
        # 생물종 이름은 LLM 이 뽑은 자유 문자열이라 경로에 그대로 넣을 수 없다.
        # httpx.URL(path=...) 은 아무것도 이스케이프하지 않고, '?' 가 들어오면
        # ValueError 가 아닌 httpx.InvalidURL 을 던져 호출자의 except 를 빠져나간다.
        d = await self._get(f"taxonomy/taxon/{quote(str(name_or_id), safe='')}/dataset_report")
        reports = (d or {}).get("reports") or []
        t = (reports[0] if reports else {}).get("taxonomy") or {}
        if not t.get("tax_id"):
            return None
        cls = {k: v.get("name", "") for k, v in (t.get("classification") or {}).items()
               if isinstance(v, dict) and k in _RANKS}
        return {"tax_id": t["tax_id"], "name": (t.get("current_scientific_name") or {}).get("name", ""),
                "rank": str(t.get("rank") or "").lower(), "classification": cls}

    async def reference_genome(self, tax_id: int) -> dict | None:
        """참조 게놈 1개의 통계. 없으면 None (바이러스 등은 참조 게놈이 없을 수 있다)."""
        d = await self._get(f"genome/taxon/{tax_id}/dataset_report",
                            {"filters.reference_only": "true", "page_size": 1})
        reports = (d or {}).get("reports") or []
        if not reports:
            return None
        g = reports[0]
        st = g.get("assembly_stats") or {}
        genes = (((g.get("annotation_info") or {}).get("stats") or {}).get("gene_counts") or {})
        return {
            "accession": g.get("accession", ""),
            "organism": (g.get("organism") or {}).get("organism_name", ""),
            "assembly_level": (g.get("assembly_info") or {}).get("assembly_level", ""),
            "genome_size_bp": int(st["total_sequence_length"]) if st.get("total_sequence_length") else None,
            "gc_percent": st.get("gc_percent"),
            "chromosomes": st.get("total_number_of_chromosomes"),
            "genes_total": genes.get("total"),
            "protein_coding": genes.get("protein_coding"),
        }


class IEDBClient:
    """IEDB Query API — 실험으로 확인된(Positive) 에피토프."""

    def __init__(self, timeout: float = 15.0):
        self.timeout = timeout

    async def epitopes(self, tax_id: int, antigen_accessions: list[str] | None = None,
                       limit: int = 10) -> list[dict]:
        params: dict[str, Any] = {
            "source_organism_iri_search": f"cs.{{NCBITaxon:{tax_id}}}",
            "qualitative_measures": "cs.{Positive}",
            "linear_sequence": "not.is.null",
            "limit": limit,
            "select": "structure_id,linear_sequence,parent_source_antigen_names,"
                      "source_organism_names,mhc_classes,pubmed_ids",
        }
        if antigen_accessions:
            params["parent_source_antigen_iri_search"] = (
                "ov.{" + ",".join(f"UNIPROT:{a}" for a in antigen_accessions) + "}")
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await request_with_retry(client, "GET", IEDB, service="IEDB",
                                         limiter=_IEDB_LIMIT, params=params)
        if r.status_code != 200:
            raise ExternalServiceError("IEDB", f"HTTP {r.status_code}", url=IEDB)
        return [e for e in r.json() if isinstance(e, dict)]


# === 질문의 생물종 고르기 ===

def organism_candidates(query: str, previous_outputs: list,
                        previous_results: dict, extra: list[str] | None = None) -> list[str]:
    """NCBI Taxonomy 에 물어볼 생물종 이름 후보 (앞쪽일수록 믿을 만함)."""
    cands: list[str] = [e for e in (extra or []) if isinstance(e, str) and e.strip()]
    seq = previous_results.get("Sequence_Agent") or {}
    for p in seq.get("proteins", []) if isinstance(seq, dict) else []:
        if isinstance(p, dict) and p.get("organism"):
            # "Zaire ebolavirus (strain Mayinga-76)" → 괄호 앞 학명만
            cands.append(re.sub(r"\s*\(.*$", "", str(p["organism"])).strip())
    for prev in previous_outputs:
        if getattr(prev, "agent_name", None) == "Intent_Analyzer":
            ents = (getattr(prev, "result", None) or {}).get("entities", {})
            if isinstance(ents, dict):
                cands += [o for o in ents.get("organisms", []) if isinstance(o, str)]
    cands += re.findall(r"\b([A-Z][a-z]{2,} [a-z]{3,})\b", query)    # 질문 속 학명(이명법)
    out, seen = [], set()
    for c in cands:
        c = c.strip()
        if c and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


async def resolve_organism(candidates: list[str], skip_hosts: bool,
                           client: NCBIDatasetsClient | None = None) -> tuple[dict | None, str]:
    """(분류 정보, 사유). 후보를 차례로 조회해 처음 확정되는 생물종."""
    client = client or NCBIDatasetsClient()
    if not candidates:
        return None, tr("질문에서 생물종을 찾지 못함", "no organism found in the question")
    errors = []
    for name in candidates[:5]:
        try:
            t = await client.taxonomy(name)
        except ExternalServiceError as e:
            errors.append(e.reason)
            continue
        if t and not (skip_hosts and t["tax_id"] in HOST_TAXA):
            return t, tr(f"'{name}' → NCBI Taxonomy {t['tax_id']}", f"'{name}' → NCBI Taxonomy {t['tax_id']}")
    if errors:
        return None, tr(f"NCBI Taxonomy 조회 실패: {errors[0]}", f"NCBI Taxonomy lookup failed: {errors[0]}")
    return None, tr(f"NCBI Taxonomy 에서 생물종을 확정하지 못함 (후보: {', '.join(candidates[:5])})",
                    f"organism not resolved in NCBI Taxonomy (candidates: {', '.join(candidates[:5])})")


# === 표·프롬프트 ===

def lineage_dict(t: dict) -> dict[str, str]:
    """확정된 계급만 담은 {계급: 이름}. 계급 순서(상위→하위)를 유지한다.

    바이러스는 domain 대신 realm 이 오고, 일부 계급은 비어 있다.
    """
    c = t.get("classification", {})
    return {r: c[r] for r in _RANKS if c.get(r)}


def lineage_text(t: dict) -> str:
    return " > ".join(lineage_dict(t).values())


def taxonomy_table(t: dict, how: str) -> dict:
    item, val = tr("계급", "Rank"), tr("이름", "Name")
    rows = [{item: r, val: name} for r, name in lineage_dict(t).items()]
    return db_fact_table(tr("NCBI Taxonomy 분류", "NCBI Taxonomy classification"),
                         f"NCBI Taxonomy {t['tax_id']} ({t['name']})", rows, how)


def genome_table(g: dict | None, t: dict) -> dict:
    item, val = tr("항목", "Item"), tr("값", "Value")
    if not g:
        return db_fact_table(tr("참조 게놈", "Reference genome"), "NCBI Datasets", [],
                             tr(f"{t['name']} 의 참조 게놈이 NCBI 에 없음",
                                f"no reference genome in NCBI for {t['name']}"))
    rows = [
        {item: tr("어셈블리", "Assembly"), val: f"{g['accession']} ({g['assembly_level']})"},
        {item: tr("균주/생물", "Organism"), val: g["organism"]},
        {item: tr("게놈 크기", "Genome size"), val: f"{g['genome_size_bp']:,} bp" if g["genome_size_bp"] else ""},
        {item: "GC", val: f"{g['gc_percent']}%" if g["gc_percent"] is not None else ""},
        {item: tr("염색체 수", "Chromosomes"), val: str(g["chromosomes"] or "")},
        {item: tr("유전자 수 (단백질 암호화)", "Genes (protein-coding)"),
         val: f"{g['genes_total'] or ''} ({g['protein_coding'] or ''})" if g["genes_total"] else ""},
    ]
    return db_fact_table(tr("참조 게놈 통계", "Reference genome statistics"),
                         f"NCBI Datasets {g['accession']}", rows, "")


def _as_list(v: Any) -> list[str]:
    """IEDB 는 값이 하나면 문자열로, 여럿이면 리스트로 준다."""
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v if x not in (None, "")]
    return [str(v)] if str(v).strip() else []


def epitope_rows(eps: list[dict]) -> list[dict]:
    seq, ln = tr("서열", "Sequence"), tr("길이", "Length")
    ag, ref = tr("항원", "Antigen"), tr("문헌", "Reference")
    rows = []
    for e in eps:
        s = str(e.get("linear_sequence") or "")
        if not s:
            continue
        rows.append({
            seq: s,
            ln: f"{len(s)} aa",
            ag: ", ".join(_as_list(e.get("parent_source_antigen_names"))[:2]),
            "MHC": ", ".join(_as_list(e.get("mhc_classes"))),
            ref: ", ".join(f"PMID {p}" for p in _as_list(e.get("pubmed_ids"))[:2]),
        })
    return rows


def _scope_note(t: dict, antigens: list[str] | None) -> str:
    """조회 범위. 항원으로 좁혔으면 그 사실을 밝힌다.

    좁혀서 0건인 것을 생물종 전체에 없다고 쓰면 확인되지 않은 '없음' 을 사실처럼
    말하는 것이 된다 — 생물종 전체는 조회조차 하지 않았다.
    """
    if antigens:
        names = ", ".join(antigens)
        return tr(f"조회 범위: {t['name']} 의 항원 {names} (생물종 전체는 조회하지 않음)",
                  f"scope: antigen(s) {names} of {t['name']} "
                  f"(the whole organism was not queried)")
    return tr(f"조회 범위: {t['name']} 전체", f"scope: all of {t['name']}")


def epitope_table(eps: list[dict], t: dict,
                  antigens: list[str] | None = None) -> dict:
    """실험에서 양성으로 확인된 에피토프 표. 없으면 빈 표와 사유."""
    rows = epitope_rows(eps)
    scope = _scope_note(t, antigens)
    if not rows:
        return db_fact_table(
            tr("확인된 에피토프", "Confirmed epitopes"), "IEDB", [],
            tr("IEDB 에 실험 확인 에피토프가 없음 · ",
                       "no experimentally confirmed epitopes in IEDB · ") + scope)
    return db_fact_table(
        tr("IEDB 확인 에피토프", "IEDB confirmed epitopes"),
        f"IEDB (NCBITaxon:{t['tax_id']})", rows,
        tr(f"실험에서 양성으로 보고된 선형 에피토프 {len(rows)}건 · ",
                   f"{len(rows)} linear epitopes reported positive in experiments · ") + scope)


def format_organism_block(t: dict | None, how: str, genome: dict | None = None,
                          eps: list[dict] | None = None,
                          antigens: list[str] | None = None) -> str:
    """프롬프트에 넣을 생물종 사실값. 생물종을 확정하지 못했으면 빈 문자열.

    genome·eps 는 None 이면 '조회하지 않음', 빈 값({} · [])이면 '조회했으나 없음'이다.
    없을 때는 LLM 이 수치를 지어내지 않도록 금지 문구를 넣는다.
    """
    if not t:
        return ""
    lines = [
        "### 조회된 생물종 정보 (NCBI Taxonomy / NCBI Datasets / IEDB)",
        "아래는 실제 조회 값이다. 분류 계통, 게놈 크기, GC%, 에피토프를 쓸 때는 아래 값을 "
        "그대로 인용하고 다른 수치를 만들지 마라. 아래에 없는 항목은 수치를 지어내지 말고 "
        "확인되지 않았다고 밝혀라.",
        f"- 생물종: {t['name']} (NCBI Taxonomy {t['tax_id']}, 계급 {t['rank'] or 'N/A'}) — {how}",
    ]
    if lin := lineage_text(t):
        lines.append(f"- 분류 계통: {lin}")
    if genome:
        size = f"{genome['genome_size_bp']:,} bp" if genome.get("genome_size_bp") else "N/A"
        gc = f"{genome['gc_percent']}%" if genome.get("gc_percent") is not None else "N/A"
        lines.append(
            f"- 참조 게놈 {genome['accession']} ({genome['assembly_level']}): 크기 {size}, GC {gc}, "
            f"유전자 {genome.get('genes_total') or 'N/A'}개"
            f"(단백질 암호화 {genome.get('protein_coding') or 'N/A'}개)")
    elif genome is not None:
        lines.append("- 참조 게놈: NCBI 에 없음 — 게놈 크기·GC%·유전자 수를 쓰지 마라")
    scope = (f"항원 {', '.join(antigens)} 범위" if antigens else "생물종 전체 범위")
    if eps:
        shown = [s for s in (str(e.get("linear_sequence") or "") for e in eps[:10]) if s]
        lines.append(f"- IEDB 실험 확인 에피토프({scope}) {len(eps)}건 중 상위: "
                     + ", ".join(shown))
    elif eps is not None:
        # 좁혀서 0건인 것을 '이 생물종에는 없다' 로 말하지 않는다.
        lines.append(f"- IEDB 확인 에피토프: {scope} 조회에서 0건 — 에피토프 서열을 "
                     "지어내지 마라. 조회하지 않은 범위까지 '없다' 고 쓰지도 마라.")
    return "\n".join(lines)


async def collect_organism_facts(
    query: str, previous_outputs: list, previous_results: dict, *,
    skip_hosts: bool = False, want_genome: bool = False, want_epitopes: bool = False,
    antigen_accessions: list[str] | None = None, extra: list[str] | None = None,
    timeout: float = ORGANISM_TIMEOUT,
) -> dict:
    """생물종 사실값 한 묶음. 예외를 올리지 않는다 — 실패는 표의 사유로 남긴다.

    돌려주는 값: {"taxonomy", "how", "genome", "epitopes", "tables", "block"}.
    - taxonomy 가 None 이면 생물종을 확정하지 못한 것이다 ('없음' 과 구분해 사유를 남긴다).
    - genome 이 None 이면 참조 게놈이 없거나 조회하지 않은 것이다.
    - epitopes 가 None 이면 조회하지 않은 것, [] 이면 조회했으나 없는 것이다.
    """
    out: dict[str, Any] = {"taxonomy": None, "how": "", "genome": None,
                           "epitopes": None, "tables": [], "block": ""}
    client = NCBIDatasetsClient()
    try:
        async with asyncio.timeout(timeout):
            t, how = await resolve_organism(
                organism_candidates(query, previous_outputs, previous_results, extra),
                skip_hosts, client)
            out["how"] = how
            if not t:
                out["tables"].append(db_fact_table(
                    tr("대상 생물종 선택", "Target organism selection"), "NCBI Taxonomy", [], how))
                return out
            out["taxonomy"] = t
            out["tables"].append(taxonomy_table(t, how))
            if want_genome:
                # {} = 조회했으나 참조 게놈이 없음. None('조회 안 함')과 구분한다.
                out["genome"] = await client.reference_genome(t["tax_id"]) or {}
                out["tables"].append(genome_table(out["genome"], t))
            if want_epitopes:
                out["epitopes"] = await IEDBClient().epitopes(t["tax_id"], antigen_accessions)
                out["tables"].append(
                    epitope_table(out["epitopes"], t, antigens=antigen_accessions))
    except TimeoutError:
        out["tables"].append(db_fact_table(
            tr("생물종 조회", "Organism lookup"), "NCBI / IEDB", [],
            tr(f"응답 지연({timeout:.0f}초 초과)으로 생략", f"skipped: slower than {timeout:.0f} s")))
    except (ExternalServiceError, ValueError) as e:   # ValueError: 응답 JSON 이 깨짐
        logger.warning(f"생물종 사실값 조회 실패: {e}")
        out["tables"].append(db_fact_table(
            tr("생물종 조회", "Organism lookup"), "NCBI / IEDB", [],
            tr(f"조회 실패: {e}", f"lookup failed: {e}")))
    out["block"] = format_organism_block(out["taxonomy"], out["how"], out["genome"],
                                         out["epitopes"], antigen_accessions)
    return out

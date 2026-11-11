"""Target·Compound 에이전트용 ChEMBL 공개 근거 — 결합 활성 상위 화합물, 등록 약물 수.

ChEMBL 응답은 수 초~수십 초 걸린다(실측 4~60초). 그래서 LLM 호출과 동시에
돌리고, 결과는 프롬프트가 아니라 출력에 별도 표로 붙인다. 정해진 시간 안에 못
받으면 '응답 지연으로 생략'이라고 남긴다.

ChEMBL 클라이언트는 drug_analytics(MolScreen)의 것을 같이 쓴다 — 같은 신약 흐름이고,
클라이언트를 둘로 나누면 요청 처리 규칙이 갈라진다.
"""
from __future__ import annotations

import asyncio
import re
from collections import Counter
from typing import Any

from loguru import logger

from agents.base.db_lookups import uniprot_accession_for_gene
from agents.base.entity_utils import extract_search_terms
from agents.base.exceptions import ExternalServiceError
from agents.base.fact_common import db_fact_table, tr
from agents.domain.drug_analytics.chembl_client import ChEMBLClient

CHEMBL_TIMEOUT = 35.0
PHASE_LABEL = {4: ("승인", "approved"), 3: ("임상 3상", "phase 3"),
                2: ("임상 2상", "phase 2"), 1: ("임상 1상", "phase 1")}


# 유전자 기호로 볼 수 있는 모양. LLM 이 target_gene 칸에 문장을 쓰는 일이 있어
# (실측: "N/A (Ibuprofen is a small molecule drug, not a target gene)") 그대로 두면
# ChEMBL 검색어와 표 제목에 그 문장이 들어간다.
_GENE_LIKE = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,14}")


def gene_like(value: Any) -> str:
    """유전자 기호로 쓸 수 있으면 그대로, 아니면 빈 문자열."""
    v = str(value or "").strip()
    return v if _GENE_LIKE.fullmatch(v) else ""


async def resolve_lookup_target(
    protein_facts: list[dict], query: str, previous_outputs: list,
    prefer: tuple[str, str] = ("", ""),
) -> tuple[str, str, str]:
    """(UniProt accession, 유전자, 어떻게 정했는지 — 화면용 문구).

    prefer: 앞 단계 Target 이 확인한 (accession, 유전자). accession 이 비면 유전자로 조회.
    protein_facts 는 질문의 단백질로 이미 골라진 것이다(protein_facts.collect_protein_facts).
    """
    acc, gene = prefer[0], gene_like(prefer[1])
    if acc:
        return acc, gene, tr("앞 단계 Target 이 확인한 UniProt ID", "UniProt ID confirmed by Target")
    if protein_facts:
        f = protein_facts[0]
        return (f.get("accession", ""), (f.get("gene_names") or [""])[0],
                tr("앞 단계 UniProt 조회에서 고른 단백질", "protein chosen from the UniProt lookup"))
    if not gene:
        terms = extract_search_terms(query, previous_outputs, gene_like_only=True,
                                     include_raw_query_fallback=False)
        gene = terms[0] if terms else ""
    if not gene:
        return "", "", ""
    try:
        acc = await uniprot_accession_for_gene(gene)
    except ExternalServiceError as e:
        logger.warning(f"UniProt accession 조회 실패 ({gene}): {e}")
        return "", gene, tr(f"UniProt 조회 실패({e.reason}) — 유전자명으로만 검색",
                            f"UniProt lookup failed ({e.reason}) — searching by gene name only")
    return acc, gene, tr("유전자명으로 UniProt 조회(사람 기준)", "UniProt lookup by gene name (human)")


def _table(ev: dict, gene: str, how: str) -> dict:
    tid = ev["target_chembl_id"]
    structures = ev.get("structures") or {}
    rows = []
    for a in ev.get("top_activities", []) or []:
        cid = a.get("molecule_chembl_id", "")
        rows.append({
            tr("화합물", "Compound"): a.get("molecule_pref_name") or cid,
            "ChEMBL ID": cid,
            tr("측정", "Measure"): a.get("standard_type", ""),
            tr("값", "Value"): f"{a.get('standard_value', '')} {a.get('standard_units') or ''}".strip(),
            "pChEMBL": a.get("pchembl_value", ""),
            # 구조 조회가 실패하거나 항체면 빈 칸으로 둔다 — 지어내지 않는다.
            "SMILES": (structures.get(cid) or {}).get("smiles", ""),
            tr("문헌", "Document"): a.get("document_chembl_id", ""),
        })
    notes = []
    if "activity_count" in ev:
        notes.append(tr(f"pChEMBL 이 있는 활성 기록 {ev['activity_count']}건 중 상위 {len(rows)}건",
                        f"top {len(rows)} of {ev['activity_count']} activity records with pChEMBL"))
    elif ev.get("activity_error"):
        notes.append(tr("활성 기록 조회 실패", "activity lookup failed"))
    mechs = ev.get("mechanisms")
    if mechs is not None:
        best: dict[str, int] = {}
        for m in mechs:
            mid, ph = m.get("molecule_chembl_id"), m.get("max_phase")
            if mid and isinstance(ph, (int, float)):
                best[mid] = max(best.get(mid, 0), int(ph))
        counts = Counter(best.values())
        parts = [f"{tr(*PHASE_LABEL[p])} {counts[p]}" + tr("개", "")
                 for p in sorted(counts, reverse=True) if p in PHASE_LABEL]
        notes.append(tr("작용기전 등록 약물: ", "drugs with a registered mechanism: ") + ", ".join(parts)
                     if parts else tr("작용기전이 등록된 약물 없음", "no drugs with a registered mechanism"))
    elif ev.get("mechanism_error"):
        notes.append(tr("약물 기전 조회 실패", "mechanism lookup failed"))
    notes.append(tr("타겟 결정: ", "target chosen by: ") + how)
    return db_fact_table(tr("ChEMBL 공개 근거", "ChEMBL public evidence") + f" ({gene or tid})",
                         f"ChEMBL {tid}", rows, " · ".join(notes))


# SMILES 는 표의 부가 정보다. 느리거나 실패해도 표 전체를 잃지 않도록 짧게 끊는다
# (바깥 CHEMBL_TIMEOUT 을 다 쓰면 활성·기전 결과까지 함께 사라진다).
_STRUCTURE_TIMEOUT = 6.0


async def _structures(client: ChEMBLClient, ev: dict) -> dict[str, dict]:
    """상위 활성 화합물의 구조. 못 받으면 빈 dict — 표는 그대로 낸다."""
    ids = [a.get("molecule_chembl_id", "") for a in ev.get("top_activities") or []]
    ids = [i for i in ids if i]
    if not ids:
        return {}
    try:
        async with asyncio.timeout(_STRUCTURE_TIMEOUT):
            return await client.fetch_molecules(ids, timeout=_STRUCTURE_TIMEOUT)
    except (TimeoutError, ExternalServiceError, ValueError) as e:
        logger.warning(f"ChEMBL 화합물 구조 조회 생략 ({ev.get('target_chembl_id')}): {e}")
        return {}


def _empty(gene: str, accession: str, note: str) -> dict:
    return db_fact_table(tr("ChEMBL 공개 근거", "ChEMBL public evidence") + f" ({gene or accession})",
                         "ChEMBL", [], note)


async def collect_chembl_facts(accession: str, gene: str, how: str,
                               timeout: float = CHEMBL_TIMEOUT,
                               client: ChEMBLClient | None = None) -> dict | None:
    """ChEMBL 근거 표. 조회할 대상이 없으면 None. 예외를 올리지 않는다."""
    if not accession and not gene:
        return None
    client = client or ChEMBLClient()
    try:
        async with asyncio.timeout(timeout):
            tid, path = await client.resolve_target_strict(accession, gene)
            if path == "gene":
                how += tr(" → ChEMBL 유전자명 검색(사람 단일 단백질)",
                          " → ChEMBL gene search (human single protein)")
            if not tid:
                return _empty(gene, accession, tr("ChEMBL 에서 타겟을 찾지 못함", "target not found in ChEMBL")
                              + tr(" · 타겟 결정: ", " · target chosen by: ") + how)
            ev = await client.fetch_target_evidence(tid)
            ev["structures"] = await _structures(client, ev)
            return _table(ev, gene, how)
    except TimeoutError:
        return _empty(gene, accession, tr(f"ChEMBL 응답 지연({timeout:.0f}초 초과)으로 생략",
                                          f"skipped: ChEMBL slower than {timeout:.0f} s"))
    except (ExternalServiceError, ValueError) as e:   # ValueError: 응답 JSON 이 깨짐
        logger.warning(f"ChEMBL 근거 조회 실패 ({accession}/{gene}): {e}")
        return _empty(gene, accession, tr(f"ChEMBL 조회 실패: {e}", f"ChEMBL lookup failed: {e}"))
    finally:
        await client.close()


async def generate_with_chembl(llm_client: Any, prompt: str, chembl_coro) -> tuple[str, dict | None]:
    """LLM 생성과 ChEMBL 조회를 동시에. LLM 이 실패하면 조회도 취소한다."""
    task = asyncio.create_task(chembl_coro)
    try:
        response = await llm_client.generate(prompt=prompt, temperature=0.4)
    except BaseException:
        task.cancel()
        raise
    return response, await task

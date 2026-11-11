"""작은 공개 DB 조회 — UniProt(EC 번호·accession), ExPASy ENZYME, iGEM Registry.

Metabolism_Agent 의 EC 번호와 Parts_Agent 의 부품 ID 는 LLM 이 지어내던 칸이다.
LLM 출력이 나온 뒤 각 값을 DB 에서 확인해, 확인되면 출처를 붙이고(확인·교정),
DB 에 없으면 근거가 없으므로 지운다(삭제). 조회 자체가 실패하면 판단하지 않고
미확인으로 남긴다 — '없음'과 '조회 실패'를 섞지 않는다.

구성 (외부 API 는 클라이언트 클래스로 분리해 테스트에서 가짜로 바꿔 끼운다):
- PublicLookupClient: HTTP 조회만. 응답이 비정상이면 ExternalServiceError.
- verify_key_enzymes / verify_parts: 판단 로직. 클라이언트를 받아 테스트에서 바꿔 끼운다.
"""
from __future__ import annotations

import asyncio
import re

import httpx
from loguru import logger

from .exceptions import ExternalServiceError
from .fact_common import (
    CONFIRMED, CORRECTED, DELETED, FINAL_KEY, LLM_VALUE_KEY, STATUS_KEY, UNVERIFIED,
    status_label, tr,
)
from .http_retry import RateLimiter, request_with_retry

UNIPROT = "https://rest.uniprot.org/uniprotkb/search"
EXPASY = "https://enzyme.expasy.org/EC"
IGEM = "https://api.registry.igem.org/v1/parts/slugs"

_UNIPROT_LIMIT = RateLimiter(5)
_EXPASY_LIMIT = RateLimiter(3)
_IGEM_LIMIT = RateLimiter(3)

_EC_FULL = re.compile(r"^\d+\.\d+\.\d+\.n?\d+$")
_EC_ANY = re.compile(r"\d+\.(?:\d+|-)\.(?:\d+|-)\.(?:n?\d+|-)")
# iGEM 부품 이름: BBa_… 외에 pSB1C3 같은 벡터 이름도 있다
_IGEM_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,30}$")
# 서술 칸에서 지워도 다른 낱말을 건드리지 않을 만큼 ID 처럼 생긴 값 ("T7" 은 제외)
_ID_LIKE = re.compile(r"^(?:\d+\.(?:\d+|-)\.(?:\d+|-)\.(?:n?\d+|-)|BBa_\w+|pSB\w+)$")

HUMAN_TAX = 9606


class PublicLookupClient:
    """UniProt·ExPASy·iGEM 조회 클라이언트. 비정상 응답은 ExternalServiceError."""

    def __init__(self, timeout: float = 8.0):
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> "PublicLookupClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def uniprot_gene(self, gene: str, organism_id: int = HUMAN_TAX) -> tuple[str, list[str]]:
        """(accession, EC 목록). 리뷰된(Swiss-Prot) 항목만. 없으면 ("", [])."""
        q = f"gene_exact:{gene} AND organism_id:{organism_id} AND reviewed:true"
        r = await request_with_retry(await self._http(), "GET", UNIPROT, service="UniProt",
                                     limiter=_UNIPROT_LIMIT,
                                     params={"query": q, "fields": "accession,ec",
                                             "format": "tsv", "size": 1})
        if r.status_code == 400:      # 유전자명 형식이 UniProt 질의에 맞지 않음 = 없음
            return "", []
        if r.status_code != 200:
            raise ExternalServiceError("UniProt", f"HTTP {r.status_code}", url=UNIPROT)
        rows = [ln.split("\t") for ln in r.text.strip().splitlines()[1:]]
        if not rows:
            return "", []
        acc = rows[0][0]
        ecs = _EC_ANY.findall(rows[0][1]) if len(rows[0]) > 1 else []
        return acc, ecs

    async def expasy_ec(self, ec: str) -> dict | None:
        """EC 항목. 없으면 None. 이관·삭제된 번호도 그 상태로 돌려준다."""
        url = f"{EXPASY}/{ec}.txt"
        r = await request_with_retry(await self._http(), "GET", url, service="ExPASy",
                                     limiter=_EXPASY_LIMIT, follow_redirects=False)
        if r.status_code in (301, 302, 404):     # ExPASy 는 없는 번호에 301 을 준다
            return None
        if r.status_code != 200 or not r.text.startswith("ID"):
            raise ExternalServiceError("ExPASy", f"HTTP {r.status_code}", url=url)
        de = " ".join(ln[5:].strip() for ln in r.text.splitlines() if ln.startswith("DE"))
        state = "active"
        if de.startswith("Transferred entry"):
            state = "transferred"
        elif de.startswith("Deleted entry"):
            state = "deleted"
        return {"ec": ec, "name": de.rstrip("."), "state": state}

    async def igem_part(self, part_id: str) -> dict | None:
        slug = part_id.strip().lower().replace("_", "-")
        url = f"{IGEM}/{slug}"
        r = await request_with_retry(await self._http(), "GET", url, service="iGEM",
                                     limiter=_IGEM_LIMIT)
        if r.status_code in (400, 404):   # 400: iGEM 이 받지 않는 형식(GFP, ptet 등) = 없음
            return None
        if r.status_code != 200:
            raise ExternalServiceError("iGEM", f"HTTP {r.status_code}", url=url)
        d = r.json()
        role = d.get("role") or {}
        return {"name": d.get("name", part_id), "title": d.get("title", ""),
                "role": role.get("label", "") if isinstance(role, dict) else ""}


def _ec_row(enz: dict, gene: str, llm_ec: str, status: str, final: str, source: str) -> dict:
    return {
        tr("효소", "Enzyme"): enz.get("enzyme_name", ""),
        tr("유전자", "Gene"): gene,
        tr("LLM이 쓴 EC", "EC written by LLM"): llm_ec,
        tr("확정 EC", "Final EC"): final,
        tr("상태", "Status"): status_label(status),
        tr("출처", "Source"): source,
        STATUS_KEY: status,
        LLM_VALUE_KEY: llm_ec,
        FINAL_KEY: final,
    }


async def verify_key_enzymes(enzymes: list, client: PublicLookupClient,
                             organism_id: int = HUMAN_TAX) -> list[dict]:
    """key_enzymes 의 ec_number 를 확인·교정·삭제한다(제자리 수정). 표의 행을 돌려준다.

    1) 유전자명이 있으면 UniProt 에서 그 유전자의 EC 를 가져와 쓴다(사람 기준).
    2) 없거나 못 찾으면 LLM 이 쓴 EC 를 ExPASy 에서 확인한다. 현행 번호면 두고,
       없거나 이관·삭제된 번호, 부분 번호(2.7.1.-)는 확인할 수 없어 지운다.
    각 효소에 ec_status(기계용)와 ec_source(화면용)를 남긴다.
    """
    targets = [e for e in enzymes if isinstance(e, dict)][:10]
    org = tr("사람", "human")

    async def one(enz: dict) -> dict:
        gene = str(enz.get("gene_name") or "").strip().split("/")[0].split(",")[0].strip()
        llm_ec = str(enz.get("ec_number") or "").strip()

        def done(status: str, final: str, source: str) -> dict:
            enz["ec_number"] = final if status != UNVERIFIED else llm_ec
            enz["ec_status"] = status
            enz["ec_source"] = source
            return _ec_row(enz, gene, llm_ec, status, final, source)

        try:
            if re.fullmatch(r"[A-Za-z0-9-]{2,15}", gene or ""):
                acc, ecs = await client.uniprot_gene(gene, organism_id)
                if ecs:
                    final = "; ".join(ecs)
                    same = set(_EC_ANY.findall(llm_ec)) == set(ecs)
                    return done(CONFIRMED if same else CORRECTED, final, f"UniProt {acc} ({org})")
            m = _EC_ANY.search(llm_ec)
            if m and _EC_FULL.match(m.group(0)):
                entry = await client.expasy_ec(m.group(0))
                if entry and entry["state"] == "active":
                    return done(CONFIRMED, m.group(0), f"ExPASy ENZYME ({entry['name']})")
                reason = (tr("ExPASy 에 없는 번호", "not in ExPASy") if not entry
                          else f"ExPASy: {entry['name']}")
            elif m:
                reason = tr("부분 번호라 확인 불가", "partial number, cannot be verified")
            else:
                reason = tr("EC 번호가 아님", "not an EC number") if llm_ec else tr("EC 없음", "no EC")
            return done(DELETED, "", tr(f"근거 없음 ({reason})", f"no evidence ({reason})"))
        except ExternalServiceError as e:
            logger.warning(f"EC 확인 실패 ({gene}/{llm_ec}): {e}")
            return done(UNVERIFIED, "", tr(f"조회 실패: {e.reason}", f"lookup failed: {e.reason}"))

    return list(await asyncio.gather(*(one(e) for e in targets)))


def _part_row(part: dict, pid: str, status: str, final: str, source: str,
              info: dict | None = None) -> dict:
    return {
        tr("부품", "Part"): part.get("name", ""),
        tr("LLM이 쓴 ID", "ID written by LLM"): pid,
        tr("확정 ID", "Final ID"): final,
        tr("iGEM 분류", "iGEM role"): (info or {}).get("role", ""),
        tr("iGEM 설명", "iGEM title"): (info or {}).get("title", ""),
        tr("상태", "Status"): status_label(status),
        tr("출처", "Source"): source,
        STATUS_KEY: status,
        LLM_VALUE_KEY: pid,
        FINAL_KEY: final,
    }


async def verify_parts(parts: list, client: PublicLookupClient) -> list[dict]:
    """recommended_parts 의 registry_id 를 iGEM 에서 확인한다(제자리 수정).

    있으면 공식 이름·분류를 붙이고, 없거나 형식이 틀리면 ID 를 지운다.
    각 부품에 registry_status(기계용)와 registry_source(화면용)를 남긴다.
    """
    targets = [p for p in parts if isinstance(p, dict)][:15]

    async def one(part: dict) -> dict:
        pid = str(part.get("registry_id") or "").strip()

        def done(status: str, final: str, source: str, info: dict | None = None) -> dict:
            part["registry_id"] = final if status != UNVERIFIED else pid
            part["registry_status"] = status
            part["registry_source"] = source
            if info:
                part["registry_title"], part["registry_role"] = info["title"], info["role"]
            return _part_row(part, pid, status, final, source, info)

        if not _IGEM_ID.match(pid):
            return done(DELETED, "", tr("근거 없음 (iGEM 형식 아님)", "no evidence (not an iGEM ID)")
                        if pid else tr("ID 없음", "no ID"))
        try:
            info = await client.igem_part(pid)
        except ExternalServiceError as e:
            return done(UNVERIFIED, "", tr(f"조회 실패: {e.reason}", f"lookup failed: {e.reason}"))
        if info:
            return done(CONFIRMED, info["name"], "iGEM Registry", info)
        return done(DELETED, "", tr("근거 없음 (iGEM 에 없는 ID)", "no evidence (not in iGEM)"))

    return list(await asyncio.gather(*(one(p) for p in targets)))


async def uniprot_accession_for_gene(gene: str, organism_id: int = HUMAN_TAX,
                                     client: PublicLookupClient | None = None) -> str:
    """유전자 → 리뷰된 UniProt accession. 없으면 "". 조회 실패는 ExternalServiceError."""
    own = client is None
    client = client or PublicLookupClient()
    try:
        acc, _ = await client.uniprot_gene(gene, organism_id)
        return acc
    finally:
        if own:
            await client.close()


def values_to_redact(rows: list[dict]) -> list[str]:
    """서술 칸에서 지울 LLM 값 — 삭제된 값과, DB 값으로 교정된 옛 값.

    미확인(조회 실패)은 넣지 않는다. 어느 행에서든 확정된 값은 빼서 맞는 번호를
    지우지 않게 한다. ID 처럼 생긴 값만 대상으로 한다.
    """
    confirmed: set[str] = set()
    for r in rows:
        c = str(r.get(FINAL_KEY) or "")
        confirmed.update(_EC_ANY.findall(c) or ([c] if c else []))
    out: list[str] = []
    for r in rows:
        if r.get(STATUS_KEY) not in (DELETED, CORRECTED):
            continue
        v = str(r.get(LLM_VALUE_KEY) or "").strip()
        for tok in (_EC_ANY.findall(v) or [v]):
            if tok and tok not in confirmed and _ID_LIKE.match(tok) and tok not in out:
                out.append(tok)
    return out

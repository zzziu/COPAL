"""ChEMBL API Client — knowledge_agent.py 의 STRINGClient 패턴을 그대로 미러링

lazy httpx 초기화, timeout=30, verify=False, follow_redirects=True,
per-method try/except → []/None, 404 처리, async close()
"""
from __future__ import annotations

import asyncio
import re

import httpx
from loguru import logger

from agents.base.exceptions import ExternalServiceError
from agents.base.http_retry import request_with_retry

# ChEMBL 서버는 같은 질의에도 1~2초 성공 / 500 / 시간 초과가 번갈아 난다(실측).
# 근거 조회용 요청은 짧은 제한 시간을 두고 일시적 실패는 재시도한다.
_PER_REQUEST = 8.0
# 텍스트 검색(/molecule/search)은 ID 조회보다 느리다 — 8초로는 자주 시간을 넘긴다(실측).
# 바깥 MOLECULE_TIMEOUT 이 전체를 끊으므로 여기선 넉넉히 준다.
_SEARCH_TIMEOUT = 20.0


# UniProt accession 패턴: 대문자 1자 + 숫자 또는 대문자 5자 + 숫자
# 예: P00533, Q9Y243, O15393
_UNIPROT_ACCESSION_RE = re.compile(r'^[A-Z][0-9A-Z]{5,9}$')


class ChEMBLClient:
    """ChEMBL REST API Client

    STRINGClient(knowledge_agent.py)와 동일한 패턴을 따릅니다.
    - lazy httpx.AsyncClient (첫 호출 시 생성)
    - timeout=30.0, verify=False, follow_redirects=True
    - 모든 API 응답에 format=json 파라미터
    - 각 메서드 독립 try/except → 빈 리스트 또는 None 반환
    - 404 응답은 에러가 아닌 "결과 없음"으로 처리
    """

    BASE_URL = "https://www.ebi.ac.uk/chembl/api/data"

    def __init__(self, timeout: float = 30.0):
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        """lazy 초기화 — 첫 호출 시 httpx.AsyncClient 생성"""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                verify=False,
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        """httpx 클라이언트 종료"""
        if self._client:
            await self._client.aclose()
            self._client = None

    async def resolve_target(self, terms: list[str]) -> str | None:
        """
        유전자명 또는 UniProt accession → ChEMBL target_chembl_id 반환.

        - UniProt accession 패턴(대문자+숫자 6~10자)이면:
            /target?target_components__accession={acc}&format=json
        - 그 외(유전자명 등):
            /target/search?q={gene}&format=json
        첫 번째 결과의 target_chembl_id를 반환. 없으면 None.

        Args:
            terms: 검색할 유전자명 또는 UniProt accession 리스트

        Returns:
            target_chembl_id 문자열, 없으면 None
        """
        client = await self._get_client()

        for term in terms:
            term = term.strip()
            if not term:
                continue

            try:
                if _UNIPROT_ACCESSION_RE.match(term.upper()):
                    # UniProt accession 검색
                    url = f"{self.BASE_URL}/target"
                    params = {
                        "target_components__accession": term.upper(),
                        "format": "json",
                    }
                else:
                    # 유전자명/키워드 검색
                    url = f"{self.BASE_URL}/target/search"
                    params = {
                        "q": term,
                        "format": "json",
                    }

                response = await client.get(url, params=params)

                # 404 = 결과 없음, 에러 아님
                if response.status_code == 404:
                    logger.debug(f"ChEMBL target not found for term: {term}")
                    continue

                response.raise_for_status()
                data = response.json()

                # 응답 구조: {"targets": [...]} 또는 {"targets": {"objects": [...]}}
                targets = data.get("targets", [])
                if isinstance(targets, dict):
                    targets = targets.get("objects", [])

                if targets and isinstance(targets, list) and len(targets) > 0:
                    chembl_id = targets[0].get("target_chembl_id")
                    if chembl_id:
                        logger.debug(f"Resolved '{term}' → {chembl_id}")
                        return chembl_id

            except Exception as e:
                logger.error(f"ChEMBL resolve_target error for term '{term}': {e}")

        return None

    async def fetch_actives(
        self,
        target_chembl_id: str,
        pchembl_gte: float = 6.0,
        limit: int = 50,
    ) -> list[str]:
        """
        특정 타겟의 활성 화합물 SMILES 리스트 반환.

        /activity?target_chembl_id={id}&pchembl_value__gte={n}&limit={limit}&format=json
        → canonical_smiles 리스트 (중복 제거, None/빈 문자열 제거).

        Args:
            target_chembl_id: ChEMBL 타겟 ID (예: "CHEMBL203")
            pchembl_gte: pChEMBL 최소값 (기본 6.0 = IC50 1 μM)
            limit: 최대 반환 개수

        Returns:
            SMILES 문자열 리스트 (중복 제거)
        """
        client = await self._get_client()

        try:
            url = f"{self.BASE_URL}/activity"
            params = {
                "target_chembl_id": target_chembl_id,
                "pchembl_value__gte": pchembl_gte,
                "limit": limit,
                "format": "json",
            }

            response = await client.get(url, params=params)

            if response.status_code == 404:
                logger.debug(f"ChEMBL activity not found for target: {target_chembl_id}")
                return []

            response.raise_for_status()
            data = response.json()

            # 응답 구조: {"activities": [...]} 또는 {"activities": {"objects": [...]}}
            activities = data.get("activities", [])
            if isinstance(activities, dict):
                activities = activities.get("objects", [])

            # canonical_smiles 추출, None/빈 문자열 제거, 중복 제거
            seen: set[str] = set()
            smiles_list: list[str] = []
            for act in activities:
                if not isinstance(act, dict):
                    continue
                smi = act.get("canonical_smiles")
                if smi and isinstance(smi, str) and smi.strip():
                    smi = smi.strip()
                    if smi not in seen:
                        seen.add(smi)
                        smiles_list.append(smi)

            logger.debug(
                f"ChEMBL fetch_actives: {target_chembl_id} → "
                f"{len(smiles_list)} unique SMILES (pChEMBL >= {pchembl_gte})"
            )
            return smiles_list

        except Exception as e:
            logger.error(f"ChEMBL fetch_actives error for '{target_chembl_id}': {e}")
            return []

    async def fetch_target_evidence(self, target_chembl_id: str, top_n: int = 5) -> dict:
        """타겟의 공개 근거: 결합 활성 상위 화합물과 작용기전이 등록된 약물.

        Target·Compound 에이전트가 LLM 과 나란히 호출해 결과에 붙인다.
        두 요청을 동시에 보내고, 실패한 쪽은 빈 값으로 둔다.
        """
        client = await self._get_client()
        per_request = _PER_REQUEST

        async def activities() -> tuple[int, list[dict]]:
            r = await request_with_retry(client, "GET", f"{self.BASE_URL}/activity",
                                         service="ChEMBL", timeout=per_request, params={
                "target_chembl_id": target_chembl_id, "pchembl_value__isnull": "false",
                "order_by": "-pchembl_value", "limit": top_n, "format": "json",
                "only": "molecule_chembl_id,molecule_pref_name,standard_type,"
                        "standard_value,standard_units,pchembl_value,document_chembl_id",
            })
            r.raise_for_status()
            d = r.json()
            return d.get("page_meta", {}).get("total_count", 0), d.get("activities", [])

        async def mechanisms() -> list[dict]:
            r = await request_with_retry(client, "GET", f"{self.BASE_URL}/mechanism",
                                         service="ChEMBL", timeout=per_request, params={
                "target_chembl_id": target_chembl_id, "limit": 100, "format": "json",
                "only": "molecule_chembl_id,mechanism_of_action,action_type,max_phase",
            })
            r.raise_for_status()
            return r.json().get("mechanisms", [])

        act, mech = await asyncio.gather(activities(), mechanisms(), return_exceptions=True)
        out: dict = {"target_chembl_id": target_chembl_id}
        if isinstance(act, Exception):
            logger.warning(f"ChEMBL activity 조회 실패 ({target_chembl_id}): {act}")
            out["activity_error"] = f"{type(act).__name__}: {act}"
        else:
            out["activity_count"], out["top_activities"] = act
        if isinstance(mech, Exception):
            logger.warning(f"ChEMBL mechanism 조회 실패 ({target_chembl_id}): {mech}")
            out["mechanism_error"] = f"{type(mech).__name__}: {mech}"
        else:
            out["mechanisms"] = mech
        return out


    _MOLECULE_FIELDS = ("molecule_chembl_id,pref_name,molecule_type,max_phase,first_approval,"
                        "withdrawn_flag,oral,parenteral,topical,"
                        "molecule_structures,molecule_properties")

    @staticmethod
    def _molecule_record(m: dict) -> dict:
        """ChEMBL molecule 응답 1건에서 쓰는 값만. 없는 값은 None 으로 둔다.

        항체·단백질 의약품은 SMILES·분자량이 없다 — 빈 값을 채우지 않는다.
        """
        st = m.get("molecule_structures") or {}
        pr = m.get("molecule_properties") or {}

        def num(key):
            v = pr.get(key)
            return None if v in (None, "") else float(v)

        return {
            "chembl_id": m.get("molecule_chembl_id", ""),
            "name": m.get("pref_name") or "",
            "molecule_type": m.get("molecule_type") or "",
            "max_phase": m.get("max_phase"),
            "first_approval": m.get("first_approval"),
            "withdrawn": bool(m.get("withdrawn_flag")),
            "routes": [r for r in ("oral", "parenteral", "topical") if m.get(r)],
            "smiles": st.get("canonical_smiles") or "",
            "inchi_key": st.get("standard_inchi_key") or "",
            "formula": pr.get("full_molformula") or "",
            "mw": num("full_mwt"),
            "alogp": num("alogp"),
            "psa": num("psa"),
            "hba": pr.get("hba"),
            "hbd": pr.get("hbd"),
            "rtb": pr.get("rtb"),
            "aromatic_rings": pr.get("aromatic_rings"),
            "ro5_violations": pr.get("num_ro5_violations"),
        }

    async def fetch_molecules(self, chembl_ids: list[str],
                              timeout: float = _SEARCH_TIMEOUT) -> dict[str, dict]:
        """{chembl_id: 분자 정보}. 한 번에 받고, 없는 ID 는 빠진 채로 돌려준다.

        `molecule_chembl_id__in` 은 필터 질의라 ID 하나 조회보다 느리다(실측 8초 초과).
        부가 정보로 쓸 때는 timeout 을 짧게 줘서 본 작업을 막지 않게 한다.
        """
        ids = [i for i in dict.fromkeys(chembl_ids) if i]
        if not ids:
            return {}
        client = await self._get_client()
        r = await request_with_retry(client, "GET", f"{self.BASE_URL}/molecule",
                                     service="ChEMBL", timeout=timeout, params={
            "molecule_chembl_id__in": ",".join(ids[:50]), "limit": 50,
            "format": "json", "only": self._MOLECULE_FIELDS,
        })
        # 이 패키지의 관례대로 비정상 응답은 ExternalServiceError 로 올린다.
        # raise_for_status() 는 httpx.HTTPStatusError 를 던지는데, 호출자는 그것을
        # 잡지 않아서 '예외를 올리지 않는다' 던 함수가 분석 전체를 날린다.
        if r.status_code != 200:
            raise ExternalServiceError("ChEMBL", f"HTTP {r.status_code}", url=str(r.url))
        recs = [self._molecule_record(m) for m in r.json().get("molecules", [])]
        return {m["chembl_id"]: m for m in recs if m["chembl_id"]}

    async def resolve_molecule(self, name: str) -> dict | None:
        """이름으로 찾은 화합물 1건. 못 찾으면 None.

        `/molecule/search` 만 쓴다 — `pref_name__iexact` 는 색인이 없어 자주 시간을
        넘긴다(실측 8초 초과). 검색 결과 중 이름이 정확히 같은 것을 먼저 고르고,
        없으면 순위 1위를 쓴다.
        """
        want = name.strip()
        if not want:
            return None
        client = await self._get_client()
        r = await request_with_retry(client, "GET", f"{self.BASE_URL}/molecule/search",
                                     service="ChEMBL", timeout=_SEARCH_TIMEOUT,
                                     params={"q": want, "limit": 5, "format": "json"})
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise ExternalServiceError("ChEMBL", f"HTTP {r.status_code}", url=str(r.url))
        hits = [self._molecule_record(m) for m in r.json().get("molecules", [])]
        if not hits:
            return None
        return next((h for h in hits if h["name"].lower() == want.lower()), hits[0])

    async def resolve_target_strict(self, accession: str, gene: str) -> tuple[str | None, str]:
        """(target_chembl_id, 어떻게 찾았는지 'accession'|'gene'). 없으면 (None, "").

        resolve_target 과 달리 서버 오류를 ExternalServiceError 로 올려 '없음'과
        구분하고, 일시적 실패는 재시도한다. 유전자명 검색은 사람 단일 단백질만 받는다.
        (resolve_target 은 MolScreen 이 쓰므로 동작을 바꾸지 않는다.)
        """
        client = await self._get_client()
        if accession:
            r = await request_with_retry(client, "GET", f"{self.BASE_URL}/target", service="ChEMBL",
                                         timeout=_PER_REQUEST, params={
                "target_components__accession": accession, "format": "json", "limit": 5,
                "only": "target_chembl_id,target_type,organism"})
            if r.status_code != 200:
                raise ExternalServiceError("ChEMBL", f"HTTP {r.status_code}", url=str(r.url))
            targets = r.json().get("targets", [])
            single = [t for t in targets if t.get("target_type") == "SINGLE PROTEIN"]
            if single or targets:
                return (single or targets)[0]["target_chembl_id"], "accession"
        if gene:
            r = await request_with_retry(client, "GET", f"{self.BASE_URL}/target/search",
                                         service="ChEMBL", timeout=_PER_REQUEST,
                                         params={"q": gene, "format": "json", "limit": 20})
            if r.status_code != 200:
                raise ExternalServiceError("ChEMBL", f"HTTP {r.status_code}", url=str(r.url))
            human = [t for t in r.json().get("targets", [])
                     if t.get("organism") == "Homo sapiens" and t.get("target_type") == "SINGLE PROTEIN"]
            if human:
                return human[0]["target_chembl_id"], "gene"
        return None, ""

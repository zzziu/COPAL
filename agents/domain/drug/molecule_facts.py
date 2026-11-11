"""Compound·ADMET 에이전트용 화합물 사실값 — ChEMBL 구조·계산 물성·승인 현황.

ADMET 은 생체이용률·혈장단백결합률을 LLM 이 지어냈다(부록 C: 이부프로펜 생체이용률을
30~60% 로 썼으나 실제는 약 80~100%, 출처로 적은 SwissADME 등 4개 도구는 실행되지 않았다).
이 모듈은 ChEMBL 에 **구조화된 값으로 들어 있는 것만** 가져온다 — SMILES, 분자식,
분자량, ALogP, TPSA, HBA/HBD, 회전결합, Ro5 위반, 투여 경로, 임상 단계.

**생체이용률과 혈장단백결합률은 ChEMBL 에 없다.** 라벨 본문에서 숫자를 긁어오면 틀린
값을 새로 만들 뿐이므로 그렇게 하지 않는다. 대신 프롬프트에서 이 두 값을 쓰지 말라고
막고, LLM 이 그래도 쓰면 에이전트가 미확인으로 표시한다.

화합물 고르기: 앞 단계 약물 에이전트가 확정한 ChEMBL ID → Intent 엔티티(drugs·chemicals)
순서로만 찾는다. 질문에서 영단어를 긁어 조회하지 않는다 — 일반 단어를 단백질로 조회하던
문제(커밋 9fc672c)와 같은 실수를 되풀이하지 않기 위해서다.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from loguru import logger

from agents.base.exceptions import ExternalServiceError
from agents.base.fact_common import db_fact_table, tr
from agents.domain.drug.chembl_facts import PHASE_LABEL
from agents.domain.drug_analytics.chembl_client import ChEMBLClient

MOLECULE_TIMEOUT = 35.0
_CHEMBL_ID = re.compile(r"^CHEMBL\d+$", re.I)
# ChEMBL 에 구조화된 값이 없는 칸. LLM 이 수치를 쓰면 미확인으로 표시한다.
#  이름은 ADMET_Agent 의 출력 스키마 키와 정확히 같아야 한다 — mark_unsourced() 가
#  정확히 일치하는 키만 보기 때문에, 틀린 이름은 조용히 아무 일도 하지 않는다.
UNSOURCED_FIELDS = ("bioavailability", "plasma_protein_binding", "bcs_classification",
                    "clearance", "renal_clearance", "half_life", "caco2_permeability",
                    "volume_of_distribution")


def _walk_ids(obj: Any, out: list[str]) -> None:
    """중첩된 결과에서 ChEMBL ID 를 모은다 (키 이름이 에이전트마다 다르다)."""
    if isinstance(obj, str):
        if _CHEMBL_ID.match(obj.strip()):
            out.append(obj.strip().upper())
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_ids(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_ids(v, out)


def molecule_candidates(previous_outputs: list, previous_results: dict,
                        extra: list[str] | None = None) -> tuple[list[str], list[str]]:
    """(ChEMBL ID 목록, 이름 목록). 앞쪽일수록 믿을 만하다."""
    ids: list[str] = []
    for agent in ("Compound_Agent", "MolScreen_Agent", "Target_Agent", "ADMET_Calc_Agent"):
        _walk_ids(previous_results.get(agent), ids)
    names: list[str] = [n for n in (extra or []) if isinstance(n, str) and n.strip()]
    for prev in previous_outputs:
        if getattr(prev, "agent_name", None) == "Intent_Analyzer":
            ents = (getattr(prev, "result", None) or {}).get("entities", {})
            if isinstance(ents, dict):
                for key in ("drugs", "chemicals"):
                    names += [d for d in ents.get(key, []) if isinstance(d, str)]
    # 이름은 대소문자를 무시하고 중복을 없앤다 — 같은 약물을 두 번 조회하지 않기 위해서.
    # 처음 나온 표기를 그대로 쓴다(ChEMBL 검색은 대소문자를 가리지 않는다).
    seen, uniq = set(), []
    for n in (n.strip() for n in names):
        if n and n.lower() not in seen:
            seen.add(n.lower())
            uniq.append(n)
    return list(dict.fromkeys(ids)), uniq


# === 표 ===

def identity_table(m: dict, how: str) -> dict:
    item, val = tr("항목", "Item"), tr("값", "Value")
    rows = [
        {item: tr("이름", "Name"), val: m["name"] or m["chembl_id"]},
        {item: "ChEMBL ID", val: m["chembl_id"]},
        {item: tr("종류", "Type"), val: m["molecule_type"]},
        {item: tr("분자식", "Formula"), val: m["formula"]},
        {item: "SMILES", val: m["smiles"]},
        {item: "InChIKey", val: m["inchi_key"]},
    ]
    note = tr("화합물 결정: ", "compound chosen by: ") + how
    if not m["smiles"]:
        note += tr(" · 이 종류는 ChEMBL 에 SMILES·분자량이 없다",
                   " · ChEMBL has no SMILES or molecular weight for this type")
    return db_fact_table(tr("ChEMBL 화합물 정보", "ChEMBL compound record"),
                         f"ChEMBL {m['chembl_id']}",
                         [r for r in rows if r[val]], note)


def properties_table(m: dict) -> dict:
    item, val = tr("항목", "Item"), tr("값", "Value")
    spec = [
        (tr("분자량", "Molecular weight"), m["mw"], " Da"),
        ("ALogP", m["alogp"], ""),
        (tr("극성 표면적 (TPSA)", "Polar surface area (TPSA)"), m["psa"], " Å²"),
        (tr("수소결합 받개 (HBA)", "H-bond acceptors (HBA)"), m["hba"], ""),
        (tr("수소결합 주개 (HBD)", "H-bond donors (HBD)"), m["hbd"], ""),
        (tr("회전 가능 결합", "Rotatable bonds"), m["rtb"], ""),
        (tr("방향족 고리", "Aromatic rings"), m["aromatic_rings"], ""),
        (tr("Ro5 위반", "Ro5 violations"), m["ro5_violations"], tr("건", "")),
    ]
    rows = [{item: k, val: f"{v}{unit}"} for k, v, unit in spec if v is not None]
    note = tr("ChEMBL 이 구조에서 계산해 둔 값이다. 생체이용률·혈장단백결합률은 ChEMBL 에 없다.",
              "computed by ChEMBL from the structure; ChEMBL carries no bioavailability "
              "or plasma protein binding value")
    return db_fact_table(tr("ChEMBL 계산 물성", "ChEMBL computed properties"),
                         f"ChEMBL {m['chembl_id']}", rows, note)


def status_table(m: dict) -> dict:
    item, val = tr("항목", "Item"), tr("값", "Value")
    phase = m["max_phase"]
    try:
        phase_label = tr(*PHASE_LABEL[int(float(phase))]) if phase is not None else ""
    except (ValueError, KeyError, TypeError):
        phase_label = str(phase or "")
    routes = {"oral": tr("경구", "oral"), "parenteral": tr("주사", "parenteral"),
              "topical": tr("국소", "topical")}
    rows = [
        {item: tr("최고 임상 단계", "Max phase"), val: phase_label},
        {item: tr("최초 승인", "First approval"), val: str(m["first_approval"] or "")},
        {item: tr("투여 경로", "Routes"), val: ", ".join(routes[r] for r in m["routes"])},
        {item: tr("시장 철수", "Withdrawn"), val: tr("예", "yes") if m["withdrawn"] else ""},
    ]
    return db_fact_table(tr("승인·투여 현황", "Approval and administration"),
                         f"ChEMBL {m['chembl_id']}", [r for r in rows if r[val]], "")


def _empty(note: str) -> dict:
    return db_fact_table(tr("대상 화합물 선택", "Target compound selection"), "ChEMBL", [], note)


# === 프롬프트 ===

def format_molecule_block(m: dict | None, how: str) -> str:
    """프롬프트에 넣을 화합물 사실값. 화합물을 못 정했으면 빈 문자열."""
    if not m:
        return ""
    lines = [
        f"### 조회된 화합물 정보 (ChEMBL {m['chembl_id']})",
        "아래는 실제 조회·계산 값이다. 구조, 분자량, logP, TPSA, 수소결합, Ro5, 투여 경로, "
        "임상 단계를 쓸 때는 아래 값을 그대로 인용하고 다른 수치를 만들지 마라.",
        f"- 화합물: {m['name'] or m['chembl_id']} ({m['molecule_type']}) — {how}",
    ]
    if m["smiles"]:
        lines.append(f"- SMILES: {m['smiles']}")
    if m["formula"]:
        lines.append(f"- 분자식: {m['formula']}")
    props = [(k, v) for k, v in (("분자량", f"{m['mw']} Da" if m["mw"] is not None else None),
                                 ("ALogP", m["alogp"]), ("TPSA", f"{m['psa']} Å²" if m["psa"] is not None else None),
                                 ("HBA", m["hba"]), ("HBD", m["hbd"]),
                                 ("회전결합", m["rtb"]), ("Ro5 위반", m["ro5_violations"]))
             if v is not None]
    if props:
        lines.append("- 계산 물성: " + ", ".join(f"{k} {v}" for k, v in props))
    if m["routes"]:
        lines.append(f"- 등록된 투여 경로: {', '.join(m['routes'])}")
    if not m["smiles"]:
        lines.append("- 이 종류(항체·단백질 등)는 ChEMBL 에 구조·분자량이 없다 — "
                     "그 값들을 지어내지 마라.")
    lines.append(
        "- **ChEMBL 에는 생체이용률(%F), 혈장단백결합률(%), BCS 분류, 클리어런스, 반감기, "
        "Caco-2 투과도, 분포용적이 없다. 이 값들은 수치를 쓰지 말고 '확인되지 않음'이라고 "
        "밝히고, 어떤 실험·계산으로 구해야 하는지만 적어라. 도구 이름을 출처처럼 적지 마라 "
        "— 이 분석은 그 도구들을 실행하지 않았다.**")
    return "\n".join(lines)


#  표시를 건너뛰는 경우는 둘뿐이다.
#   1) 이 함수가 이미 붙인 표시가 있다
#   2) 칸 **전체가** 얼버무림뿐이다 ("확인되지 않음", "N/A") — 표시할 값이 없다
#
#  처음에는 얼버무림 단어가 칸 **어디에든** 있으면 건너뛰었다. 그러자 LLM 이
#  "혈장 단백 결합률은 확인되지 않았습니다. … 중등도 수준(30-70%)을 보일 것으로
#  예상됩니다" 처럼 **스스로 얼버무린 뒤 숫자를 지어내면** 표시가 붙지 않았다
#  (이부프로펜 실제 결합률은 약 99%. 2026-11-04 실측에서 발견). LLM 의 얼버무림이
#  안전장치를 끄면 안 된다.
#
#  N/A 에는 단어 경계가 반드시 있어야 한다 — 없으면 re.I 때문에 renal·nanomolar·
#  analysis 속의 'na' 까지 걸린다(2026-11-02 리뷰).
_OUR_MARK = re.compile(r"확인 안 된 값 — 공개 DB|unverified — not in the public DB")
_PURE_HEDGE = re.compile(
    r"^\s*(?:확인\s*(?:되지\s*않(?:음|았습니다|습니다|았음)?|안\s*됨|안\s*된\s*값|불가)"
    r"|미확인|unverified|not\s+(?:verified|confirmed|available)|\bN/?A\b)"
    r"\s*[.。]?\s*$",
    re.I)


def _already_marked(text: str) -> bool:
    return bool(_OUR_MARK.search(text) or _PURE_HEDGE.match(text))


def mark_unsourced(section: dict, fields: tuple[str, ...] = UNSOURCED_FIELDS) -> list[str]:
    """근거 없는 칸에 '확인 안 된 값' 표시. 바뀐 칸 이름을 돌려준다.

    UNSOURCED_FIELDS 는 ChEMBL 에 구조화된 값이 아예 없는 칸이다. 그래서 숫자가
    있는지 보지 않고 값이 있으면 표시한다 — "BCS II" 처럼 숫자 없는 값도 근거가 없다.

    값을 지우지는 않는다 — LLM 의 서술이 통째로 비면 사용자가 더 혼란스럽다.
    대신 출처 없음을 칸 안에 적어 다른 조회값과 구분되게 한다.
    """
    changed = []
    if not isinstance(section, dict):
        return changed
    for key in fields:
        v = section.get(key)
        if isinstance(v, str) and v.strip() and not _already_marked(v):
            section[key] = v.rstrip() + tr(
                " [확인 안 된 값 — 공개 DB 에 없고 이 분석이 계산하지 않았다]",
                " [unverified — not in the public DB and not computed by this analysis]")
            changed.append(key)
    return changed


# === 수집 ===

async def collect_molecule_facts(
    previous_outputs: list, previous_results: dict, *, extra: list[str] | None = None,
    timeout: float = MOLECULE_TIMEOUT, client: ChEMBLClient | None = None,
) -> dict:
    """화합물 사실값 한 묶음. 예외를 올리지 않는다 — 실패는 표의 사유로 남긴다.

    돌려주는 값: {"molecule", "how", "tables", "block"}.
    molecule 이 None 이면 화합물을 정하지 못한 것이다.
    """
    ids, names = molecule_candidates(previous_outputs, previous_results, extra)
    out: dict[str, Any] = {"molecule": None, "how": "", "tables": [], "block": ""}
    if not ids and not names:
        out["how"] = tr("질문과 앞 단계 결과에서 화합물을 찾지 못함",
                        "no compound found in the question or previous results")
        out["tables"].append(_empty(out["how"]))
        return out
    client = client or ChEMBLClient()
    try:
        async with asyncio.timeout(timeout):
            m, how = None, ""
            if ids:
                found = await client.fetch_molecules(ids)
                for cid in ids:
                    if cid in found:
                        m, how = found[cid], tr(f"앞 단계 결과의 ChEMBL ID {cid}",
                                                f"ChEMBL ID {cid} from a previous step")
                        break
            for name in names[:3]:
                if m:
                    break
                m = await client.resolve_molecule(name)
                if m:
                    how = tr(f"'{name}' → ChEMBL 이름 검색", f"'{name}' → ChEMBL name search")
            if not m:
                out["how"] = tr(
                    f"ChEMBL 에서 화합물을 찾지 못함 (후보: {', '.join(ids + names)})",
                    f"compound not found in ChEMBL (candidates: {', '.join(ids + names)})")
                out["tables"].append(_empty(out["how"]))
                return out
            out["molecule"], out["how"] = m, how
            out["tables"] = [identity_table(m, how), properties_table(m), status_table(m)]
    except TimeoutError:
        out["tables"].append(_empty(tr(f"ChEMBL 응답 지연({timeout:.0f}초 초과)으로 생략",
                                       f"skipped: ChEMBL slower than {timeout:.0f} s")))
    except (ExternalServiceError, ValueError) as e:   # ValueError: 응답 JSON 이 깨짐
        logger.warning(f"ChEMBL 화합물 조회 실패: {e}")
        out["tables"].append(_empty(tr(f"ChEMBL 조회 실패: {e}", f"ChEMBL lookup failed: {e}")))
    finally:
        await client.close()
    out["block"] = format_molecule_block(out["molecule"], out["how"])
    return out

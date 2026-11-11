"""Reference Manager - PMID 기반 중복제거 + Vancouver 전역 번호 부여 (순수 Python, LLM 미사용).

각 페르소나 에이전트는 자기 섹션 안에서 로컬 인덱스([0], [1] ...)로 인용을 남긴다.
merge_and_number_references가 전역 Vancouver 번호를 부여하고 로컬→전역 리매핑을 제공하므로,
최종 텍스트의 인용 번호를 전역 번호로 치환할 수 있다.

Article 스키마 필드(agents/core/literature_agent.py 기준):
    pmid, title, authors(list[str], "ForeName LastName" 형식), journal, year, abstract, doi, keywords
"""
from typing import Any


def _to_vancouver_author(full_name: str) -> str:
    """"ForeName LastName" → "LastName Initials" (Vancouver 저자 형식).

    예: "John Smith" -> "Smith J", "Jane A Doe" -> "Doe JA".
    미들네임/이니셜은 최선 노력으로 이니셜 결합. 명확히 파싱 불가하면 원본 반환.
    """
    if not full_name:
        return ""
    tokens = full_name.split()
    if len(tokens) < 2:
        return full_name.strip()

    last = tokens[-1]
    forenames = tokens[:-1]
    initials = "".join(t[0].upper() for t in forenames if t)
    if not initials:
        return full_name.strip()
    return f"{last} {initials}"


def format_vancouver(article: dict) -> str:
    """Vancouver 스타일 참고문헌 문자열 생성.

    형식: 저자(Last FM, 콤마 구분, 6명 초과 시 첫 6명 + "et al."). 제목. 저널. 연도. PMID: 12345.
    권/호/페이지는 Article 스키마에 없어 생략(있는 필드만으로 최선 구성).
    """
    parts: list[str] = []

    authors = article.get("authors") or []
    vancouver_authors = [_to_vancouver_author(a) for a in authors if a]
    vancouver_authors = [a for a in vancouver_authors if a]
    if vancouver_authors:
        if len(vancouver_authors) > 6:
            author_str = ", ".join(vancouver_authors[:6]) + ", et al."
        else:
            author_str = ", ".join(vancouver_authors)
        parts.append(author_str if author_str.endswith(".") else f"{author_str}.")

    title = (article.get("title") or "").strip()
    if title:
        parts.append(title if title.endswith(".") else f"{title}.")

    journal = (article.get("journal") or "").strip()
    if journal:
        parts.append(journal if journal.endswith(".") else f"{journal}.")

    year = article.get("year")
    if year:
        parts.append(f"{year}.")

    pmid = str(article.get("pmid") or "").strip()
    if pmid:
        parts.append(f"PMID: {pmid}.")

    doi = (article.get("doi") or "").strip() if article.get("doi") else ""
    if doi:
        parts.append(f"doi: {doi}.")

    return " ".join(parts)


def merge_and_number_references(
    articles_by_section: dict[str, list[dict]],
) -> tuple[list[dict], dict[str, dict[int, int]]]:
    """섹션별 문헌 리스트를 PMID로 중복제거하고 전역 Vancouver 번호(1..N)를 부여한다.

    Args:
        articles_by_section: 예 {"introduction": [article_dict, ...], "discussion": [...]}.
            각 리스트는 그 섹션이 자체 검색한 문헌(로컬 인덱스 0-based).

    Returns:
        (global_refs, remap)
        - global_refs: [{"number": 1, "pmid": ..., "title": ..., ...}, ...]
          (처음 등장 순서대로 번호 부여, PMID 중복은 한 번만 포함)
        - remap: {"introduction": {0: 1, 1: 3}, "discussion": {0: 3, 1: 2}}
          각 섹션 로컬 인덱스 → 전역 번호. 인용 번호 치환에 사용.
    """
    global_refs: list[dict] = []
    remap: dict[str, dict[int, int]] = {}
    pmid_to_number: dict[str, int] = {}
    next_number = 1

    for section, articles in articles_by_section.items():
        section_map: dict[int, int] = {}
        for local_idx, art in enumerate(articles or []):
            pmid = str(art.get("pmid") or "").strip()
            if pmid and pmid in pmid_to_number:
                number = pmid_to_number[pmid]
            else:
                number = next_number
                next_number += 1
                global_refs.append({"number": number, **art})
                if pmid:
                    pmid_to_number[pmid] = number
            section_map[local_idx] = number
        remap[section] = section_map

    return global_refs, remap

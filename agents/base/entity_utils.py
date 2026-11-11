"""Entity Extraction Utilities - Intent_Analyzer 결과에서 검색 키워드 추출"""
import re
from typing import Any

# 논문 제목에서 유전자명 추출 시 제외할 일반 영단어
_TITLE_COMMON_WORDS = frozenset({
    "THE", "AND", "FOR", "WITH", "FROM", "THAT", "THIS",
    "ARE", "WAS", "NOT", "BUT", "HAS", "HAD", "ITS",
    "RNA", "DNA", "DEG", "NGS", "PCR", "VIA", "NEW",
})

# 단백질 조회(gene_like_only=True)에서 질의 단어로 받아 줄 유전자 기호 모양.
# 대문자·숫자로만 된 2~10자, 하이픈 뒤 꼬리 허용: TP53, BRCA1, EGFR, CD19, IL-6, PD-1.
# "Perform", "analysis", "lung" 같은 일반 단어는 여기서 걸러진다 — STRING 은
# 모르는 이름도 추정 매핑해서(Perform→POLN, lung→SCGB3A2) 엉뚱한 단백질을 분석했다.
_GENE_SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9]{1,9}(?:-[A-Z0-9]{1,4})?$")
# 모양은 유전자 기호지만 아닌 것: 기술·질환 약어, 변이 표기(G12C, L858R)
_NOT_GENE_SYMBOLS = frozenset({
    "DNA", "RNA", "MRNA", "DEG", "DEGS", "NGS", "PCR", "QPCR", "GO", "KEGG",
    "CRISPR", "ADMET", "QC", "GMP", "FACS", "ELISA", "WGS", "WES", "STRING",
    "PPI", "CAR", "CAR-T", "NK", "NSCLC", "SCLC", "TCGA", "GEO", "AI", "ML",
    "UMAP", "PCA", "TPM", "FPKM", "DBTL", "FBA", "PDB", "USA", "UK",
    # 논문 제목에 흔한 질환·임상·기술 약어 (유전자가 아님)
    "LUAD", "LUSC", "PDAC", "HCC", "CRC", "AML", "ALL", "CLL", "ALS", "IBD", "CNS",
    "COVID", "COVID-19", "HIV", "ROS", "EMT", "TKI", "PROTAC", "ASO", "LNP", "MRI",
    "VUS", "RBD", "ON", "OFF", "BA",
})
_MUTATION_RE = re.compile(r"^[A-Z]\d{1,4}[A-Z]$")
# "BRCA1 protein" 처럼 꼬리말이 붙은 엔티티 — STRING 이 BARD1 로 매핑했다.
_ENTITY_SUFFIX_RE = re.compile(r"\s+(?:protein|gene|mrna|단백질|유전자)$", re.IGNORECASE)


def is_gene_symbol_like(token: str) -> bool:
    t = token.strip()
    return (bool(_GENE_SYMBOL_RE.match(t)) and t.upper() not in _NOT_GENE_SYMBOLS
            and not _MUTATION_RE.match(t))


def _strip_entity_suffix(value: str) -> str:
    """"BRCA1 protein" → "BRCA1". 남는 것이 유전자 기호 모양일 때만 뗀다
    ("Spike protein" 은 그대로)."""
    stripped = _ENTITY_SUFFIX_RE.sub("", value.strip())
    return stripped if stripped != value.strip() and is_gene_symbol_like(stripped) else value


def extract_search_terms(
    query: str,
    previous_results: list,
    term_types: list[str] | None = None,
    include_raw_query_fallback: bool = True,
    gene_like_only: bool = False,
) -> list[str]:
    """
    Intent_Analyzer 결과 + 쿼리에서 검색 키워드 추출

    우선순위:
    1. Intent_Analyzer가 추출한 엔티티 (genes, proteins 등)
    2. Sequence_Agent 결과의 accession/gene
    3. 쿼리에서 영문 키워드 추출 (한국어 제외)

    Args:
        query: 원본 사용자 질의
        previous_results: 이전 에이전트 결과 (AgentOutput 리스트)
        term_types: 추출할 엔티티 유형 (기본: genes, proteins)
        include_raw_query_fallback: Source 3(원본 쿼리의 영단어 전부 추가)을
            수행할지 여부. 기본 True로 기존 호출부의 동작을 그대로 유지한다.
            False로 주면 term_types로 지정한 엔티티(+이전 결과)만 반환하므로,
            "영어로 입력된 쿼리를 좁은 엔티티로 재검색"하는 용도에 쓸 수 있다.
            (True일 때는 raw_query가 영어면 원본의 모든 영단어가 다시 들어와
            term_types를 좁힌 효과가 사라진다.)
        gene_like_only: 단백질 DB(STRING·UniProt·AlphaFold·ChEMBL) 조회용.
            질의 단어는 유전자 기호 모양(TP53, EGFR …)만 받고, 엔티티의
            "protein/gene" 꼬리말을 뗀다. PubMed 검색어(build_pubmed_query)는
            기존처럼 모든 영단어를 쓴다.

    Returns:
        검색에 사용할 영문 키워드 리스트 (중복 제거)
    """
    if term_types is None:
        term_types = ["genes", "proteins"]

    terms: list[str] = []
    seen: set[str] = set()

    def _add(t: str) -> None:
        upper = t.strip().upper()
        if upper and upper not in seen:
            seen.add(upper)
            terms.append(t.strip())

    # 1. Intent_Analyzer 엔티티에서 추출
    for prev in previous_results:
        if getattr(prev, "agent_name", None) == "Intent_Analyzer":
            result = getattr(prev, "result", None)
            if isinstance(result, dict):
                entities = result.get("entities", {})
                if isinstance(entities, dict):
                    for ttype in term_types:
                        vals = entities.get(ttype, [])
                        if isinstance(vals, list):
                            for v in vals:
                                if isinstance(v, str) and v.strip():
                                    _add(_strip_entity_suffix(v) if gene_like_only else v)

    # 2. Sequence_Agent 결과에서 accession/gene 추출
    for prev in previous_results:
        if getattr(prev, "agent_name", None) == "Sequence_Agent":
            result = getattr(prev, "result", None)
            if isinstance(result, dict):
                for p in result.get("proteins", []):
                    if isinstance(p, dict):
                        for key in ("gene", "accession"):
                            val = p.get(key)
                            if val and isinstance(val, str):
                                _add(val)

    # 2.5 Literature_Agent 결과에서 유전자/단백질명 추출
    #     논문 제목, 키워드에서 대문자 유전자명 패턴 추출 (예: EGFR, TP53, KRAS)
    for prev in previous_results:
        if getattr(prev, "agent_name", None) == "Literature_Agent":
            result = getattr(prev, "result", None)
            if isinstance(result, dict):
                for article in result.get("articles", []):
                    if isinstance(article, dict):
                        # 키워드에서 추출
                        for kw in article.get("keywords", []):
                            if isinstance(kw, str) and re.match(r'^[A-Z][A-Z0-9]{1,10}$', kw.strip()):
                                if gene_like_only and not is_gene_symbol_like(kw):
                                    continue
                                _add(kw.strip())
                        # 제목에서 대문자 유전자명 패턴 추출
                        title = article.get("title", "")
                        if title:
                            gene_patterns = re.findall(r'\b([A-Z][A-Z0-9]{1,10}(?:-[A-Z0-9]+)?)\b', title)
                            for g in gene_patterns:
                                if g not in _TITLE_COMMON_WORDS and len(g) >= 2:
                                    if gene_like_only and not is_gene_symbol_like(g):
                                        continue
                                    _add(g)

    # 3. 쿼리에서 영문 키워드 추출 (한국어/일본어/중국어 제외)
    # ASCII 알파벳+숫자 조합만 (2-15자, 첫 글자가 영문)
    # include_raw_query_fallback=False면 이 단계를 건너뛴다 — 원본 쿼리가 영어일 때
    # 여기서 모든 영단어가 다시 들어와 term_types 좁힘이 무효화되는 것을 막기 위함.
    if include_raw_query_fallback:
        english_words = re.findall(r'\b([A-Za-z][A-Za-z0-9_-]{1,14})\b', query)
        for word in english_words:
            if gene_like_only and not is_gene_symbol_like(word):
                continue
            _add(word)

    return terms


def build_pubmed_query(
    query: str,
    previous_results: list,
) -> str:
    """
    PubMed 검색에 적합한 영문 쿼리 생성

    한국어 질문에서 영문 키워드를 추출하여 PubMed 검색 쿼리로 변환.
    Intent_Analyzer 엔티티 + 쿼리의 영문 단어 조합.

    Args:
        query: 원본 사용자 질의
        previous_results: 이전 에이전트 결과

    Returns:
        PubMed 검색 쿼리 (영문)
    """
    # 모든 유형의 엔티티 추출
    all_types = ["genes", "proteins", "diseases", "pathways", "chemicals", "techniques"]
    terms = extract_search_terms(query, previous_results, term_types=all_types)

    if terms:
        return " ".join(terms)

    # 엔티티 없으면 쿼리에서 영문 단어만 추출
    english_words = re.findall(r'\b[A-Za-z][A-Za-z0-9_-]{1,14}\b', query)
    if english_words:
        return " ".join(english_words)

    # 영문 단어도 없으면 원본 쿼리 반환
    return query


def detect_language(text: str) -> str:
    """Detect query language. Korean if hangul present, else English."""
    if re.search(r'[\uAC00-\uD7AF]', text):
        return "ko"
    return "en"


def get_lang_instruction(lang: str) -> str:
    """Get language instruction for LLM prompts."""
    if lang == "ko":
        return "한국어로 작성하고, 전문적이면서도 명확하게 설명하세요."
    return "Write in English. Be professional and clear."

"""분석 결과의 쉬운 말 요약.

기본은 template() — 결과 표의 값으로 만든 고정 문장이라 정확하다. 화면은 이것을 늘 먼저 보여 준다.
summarize() 는 사용자가 원할 때만 쓰는 LLM 풀어 쓰기다. 아래 검사는 숫자·이름·인과 표현만 잡고
문장 속 관계(예: "99개 변화" ↔ 실제 증가 99·감소 97)는 잡지 못한다 — 그래서 기본 요약이 아니다.

1. summary.json 에서 사실(개수·상위 유전자와 값·GO 용어 등)만 뽑아 LLM 에 준다.
2. LLM 이 쓴 문장을 검사한다:
   - 숫자: 사실에 있는 숫자(반올림 형태 포함)와 10 이하의 작은 수만 허용
   - 유전자·단백질 이름처럼 보이는 낱말: 사실에 있는 이름과 흔한 용어만 허용
   - 인과·임상 표현(유발한다, 치료, 진단, causes, treat …) 금지
3. 하나라도 걸리면 LLM 문장을 버리고 사실만으로 만든 고정 문장을 쓴다.
"""
from __future__ import annotations

import re
from typing import Any

CHECKER_VERSION = 2  # 검사 규칙을 바꾸면 올린다 — 옛 검사를 통과한 캐시를 다시 쓰지 않게
# 인과·임상·과장 표현. 영어는 낱말 단위로 찾는다(Treated 의 treat, because 의 cause 에 걸리지 않게).
FORBIDDEN_EN = re.compile(r"\b(cause[sd]?|causing|causal|leads? to|led to|results? in|drives?|drove|induces?|"
                          r"induced|reduces?|reduced|suppress\w*|inhibit\w*|promotes?|promoted|treat(s|ment|ments)?|"
                          r"therap\w*|cure[sd]?|diagnos\w*|proves?|proven|definitely|twice|double[sd]?|half|"
                          r"dozens?|hundreds?|thousands?)\b", re.I | re.ASCII)
FORBIDDEN_KO = ["유발", "일으", "원인", "때문", "촉진", "억제", "치료", "진단", "효과가 있", "증명", "확실",
                "두 배", "세 배", "몇 배", "절반", "수십", "수백", "수천"]
COMMON_TOKENS = {
    "DEG", "DEGs", "DEP", "DEPs", "GO", "RNA", "RNA-seq", "DNA", "PCA", "FDR", "HIGH", "MODERATE", "LOW",
    "MODIFIER", "SNV", "SNVs", "VCF", "ClinVar", "DESeq2", "limma", "SnpEff", "MinProb", "LFQ", "MaxQuant",
    "MANE", "Ts", "Tv", "BP", "COPAL", "Ensembl", "GRCh38", "GRCm39", "MT", "MS", "BH", "log2FC", "indel",
    "indels", "fold", "change", "seq", "p", "padj", "germline", "somatic", "Pathogenic", "Likely",
    "pathogenic", "benign", "imputation", "imputation-driven",
}
# re.ASCII: 한글을 낱말 문자로 보지 않게 — "BRCA1이", "총999개" 처럼 조사·단위가 붙어도 잡는다
GENE_RE = re.compile(r"\b[A-Z][A-Z0-9]{1,}(?:-[A-Z0-9]+)?\b|\bENS[A-Z]*[GTP]\d{6,}\b|\b[A-Z][a-z]{1,3}\d+[a-z]?\b",
                     re.ASCII)
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[.\-][A-Za-z0-9]+)*", re.ASCII)  # 끝 마침표는 빼고
NUM_RE = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?:[eE]-?\d+)?", re.ASCII)
COUNT_UNIT_RE = re.compile(r"\s*(개|명|그룹|반복|samples?|groups?|replicates?|genes?|proteins?|variants?)", re.I)


def _num_forms(x: float) -> set[str]:
    forms = {str(x)}
    if float(x).is_integer():
        n = int(x)
        forms |= {str(n), f"{n:,}"}
    for d in (0, 1, 2, 3):
        forms.add(f"{x:.{d}f}")  # 부호를 지킨다 — +3.21 을 -3.21 로 쓰면 통과하지 못하게
    forms.add(f"{x:.2e}")
    forms.add(f"{x:.1e}")
    return {f.replace(",", "") for f in forms}


def facts(pipeline: str, sm: dict) -> dict[str, Any]:
    """LLM 에 줄 사실과 검사용 허용 목록."""
    nums: set[float] = set()
    names: set[str] = set()
    lines: list[str] = []

    def add_num(v):
        if isinstance(v, (int, float)) and v == v:
            nums.add(float(v))

    if pipeline in ("rnaseq_deg", "protein_dep"):
        unit = "genes" if pipeline == "rnaseq_deg" else "proteins"
        add_num(len(sm.get("groups") or {}))         # 그룹 수
        add_num(len(sm.get("comparisons") or []))    # 비교 수
        for g, members in (sm.get("groups") or {}).items():
            names.add(g)
            add_num(len(members))
            lines.append(f"group {g}: {len(members)} samples")
        for c in sm.get("comparisons", []):
            names |= {c["treat"], c["control"]}
            for k in ("n_up", "n_down", "n_tested", "n_up_measured", "n_down_measured", "n_sig_imputation_driven"):
                if k in c:
                    add_num(c[k])
            lines.append(f"comparison {c['treat']} vs {c['control']}: {c['n_up']} {unit} higher in {c['treat']}, "
                         f"{c['n_down']} lower, {c['n_tested']} tested")
            if "n_sig_imputation_driven" in c:
                lines.append(f"  of these, {c['n_sig_imputation_driven']} are imputation-driven "
                             f"(mostly unmeasured in one group)")
            if c.get("normalization_skew"):
                add_num(c["logfc_mode"])
                lines.append(f"  normalization check: log2FC of fully measured proteins peaks at {c['logfc_mode']:.2f} "
                             f"instead of 0; unchanged proteins may be called "
                             f"{'lower' if c['logfc_mode'] < 0 else 'higher'} (many proteins change in one direction)")
            for key, word in (("top_up", "higher"), ("top_down", "lower")):
                for r in (c.get(key) or [])[:5]:
                    gname = str(r.get("gene") or r.get("protein") or "")
                    names.add(gname)
                    lfc = r.get("log2FC_shrunk", r.get("logFC", r.get("log2FoldChange")))
                    add_num(lfc)
                    add_num(r.get("padj", r.get("adj.P.Val")))
                    lines.append(f"  {word} in {c['treat']}: {gname} (log2FC {lfc:.2f})"
                                 if isinstance(lfc, (int, float)) else f"  {word}: {gname}")
            for t in (c.get("go_top") or [])[:5]:
                lines.append(f"  GO term enriched: {t.get('Description')}")
                names.update(GENE_RE.findall(str(t.get("Description", ""))))
    elif pipeline == "vcf_annotate":
        for k in ("n_variants", "snps", "indels", "n_high", "clinvar_matched", "clinvar_pathogenic", "tstv"):
            add_num(sm.get(k))
        lines.append(f"{sm.get('n_variants')} variants ({sm.get('snps')} SNVs, {sm.get('indels')} indels), "
                     f"{sm.get('n_high')} with HIGH predicted impact")
        if sm.get("clinvar_used"):
            lines.append(f"{sm.get('clinvar_matched')} matched ClinVar; {sm.get('clinvar_pathogenic')} have a "
                         f"pathogenic/likely pathogenic germline classification")
        for g in (sm.get("top_genes") or [])[:8]:
            names.add(g["gene"])
            add_num(g["n_high"])
            add_num(g["n_moderate"])
            lines.append(f"gene {g['gene']}: {g['n_high']} HIGH, {g['n_moderate']} MODERATE variants")
        lines.append(f"mode: {sm.get('mode')}; research use only")
    forms: set[str] = set()
    for x in nums:
        forms |= _num_forms(x)
    return {"text": "\n".join(lines), "numbers": forms, "names": {n for n in names if n}}


def check(text: str, f: dict, lang: str) -> list[str]:
    """문제 목록 (비면 통과). 숫자·이름·금지 표현만 본다 — 문장 속 관계는 보지 못한다."""
    problems = []
    for m in NUM_RE.finditer(text):
        n = m.group(0)
        v = n.replace(",", "")
        try:
            small = abs(float(v)) <= 10 and float(v).is_integer()
        except ValueError:
            small = False
        # 10 이하 정수는 "2 그룹"·"log2" 같은 표현에 흔하다. 다만 세는 단위가 붙으면(7개, 3 samples) 사실과 대조한다
        if small and not COUNT_UNIT_RE.match(text, m.end()):
            continue
        if v not in f["numbers"]:
            problems.append(f"number:{n}")
    allowed = {a.upper() for a in (f["names"] | COMMON_TOKENS)}
    for tok in GENE_RE.findall(text):
        if tok.upper() not in allowed:
            problems.append(f"name:{tok}")
    if lang == "ko":
        # 한국어 문장 안의 로마자 낱말은 거의 모두 이름이다 — Tnf·knockout·interleukin 같은 풀어 쓰기도 잡는다
        for tok in LATIN_WORD_RE.findall(text):
            if tok.upper() not in allowed and not tok.upper().startswith("ENS") and f"name:{tok}" not in problems:
                problems.append(f"name:{tok}")
    # 금지 표현: 그룹·유전자 이름을 지운 뒤에 찾는다 (그룹 이름 Treated 등에 걸리지 않게)
    scrubbed = text
    for name in sorted(f["names"], key=len, reverse=True):
        scrubbed = scrubbed.replace(name, " ")
    for m in FORBIDDEN_EN.finditer(scrubbed):
        problems.append(f"forbidden:{m.group(0).lower()}")
    for w in FORBIDDEN_KO:
        if w in scrubbed:
            problems.append(f"forbidden:{w}")
    return problems


def template(pipeline: str, sm: dict, lang: str) -> str:
    """사실만으로 만든 고정 문장. 필요한 값이 없으면 빈 문자열 (지어낸 'None' 을 보이지 않게)."""
    ko = lang == "ko"
    if pipeline in ("rnaseq_deg", "protein_dep"):
        comps = sm.get("comparisons") or []
        need = ("treat", "control", "n_up", "n_down", "n_tested")
        if not comps or any(k not in c for c in comps for k in need):
            return ""
        prot = pipeline == "protein_dep"
        unit = ("단백질" if prot else "유전자") if ko else ("proteins" if prot else "genes")
        out = []
        for c in comps:
            tops = [str(r.get("gene") or r.get("protein")) for r in (c.get("top_up") or [])[:3]]
            if ko:
                s = (f"{c['control']} 에 비해 {c['treat']} 에서 {unit} {c['n_up']}개가 증가하고 {c['n_down']}개가 "
                     f"감소했습니다 (검정한 {unit} {c['n_tested']}개).")
                if c.get("n_sig_imputation_driven"):
                    s += f" 이 중 {c['n_sig_imputation_driven']}개는 한쪽 그룹에서 대부분 측정되지 않은 대체값 의존입니다."
                if tops:
                    s += f" 많이 증가한 것{' (측정값 기준)' if prot else ''}: {', '.join(tops)}."
                if c.get("normalization_skew"):
                    s += (f" 측정값의 log2FC 가 0 이 아닌 {c['logfc_mode']:.2f} 근처에 몰려 있어, 변하지 않은 단백질이 "
                          f"{'감소' if c['logfc_mode'] < 0 else '증가'}로 판정됐을 수 있습니다.")
            else:
                s = (f"Relative to {c['control']}, {c['n_up']} {unit} were higher and {c['n_down']} lower in "
                     f"{c['treat']} ({c['n_tested']} tested).")
                if c.get("n_sig_imputation_driven"):
                    s += f" {c['n_sig_imputation_driven']} of these are imputation-driven."
                if tops:
                    s += f" Most increased{' (measured values)' if prot else ''}: {', '.join(tops)}."
                if c.get("normalization_skew"):
                    s += (f" Measured log2FC values peak at {c['logfc_mode']:.2f} rather than 0, so unchanged proteins may "
                          f"have been called {'decreased' if c['logfc_mode'] < 0 else 'increased'}.")
            out.append(s)
        return " ".join(out)
    if pipeline != "vcf_annotate" or any(sm.get(k) is None for k in ("n_variants", "snps", "indels", "n_high")):
        return ""
    if ko:
        s = (f"변이 {sm['n_variants']}개(SNV {sm['snps']}, indel {sm['indels']}) 중 영향이 큰(HIGH) 것으로 "
             f"예측된 변이는 {sm['n_high']}개입니다.")
        if sm.get("clinvar_used"):
            s += f" ClinVar germline 분류가 병원성 또는 병원성 가능(Pathogenic/Likely pathogenic)인 변이는 {sm.get('clinvar_pathogenic')}개입니다."
        return s + " 연구용 결과이며 임상 판정이 아닙니다."
    s = (f"Of {sm['n_variants']} variants ({sm['snps']} SNVs, {sm['indels']} indels), "
         f"{sm['n_high']} are predicted HIGH impact.")
    if sm.get("clinvar_used"):
        s += f" {sm.get('clinvar_pathogenic')} have a pathogenic or likely pathogenic germline classification in ClinVar."
    return s + " Research use only; not a clinical interpretation."


SYSTEM = {
    "ko": ("너는 실험 결과를 연구자에게 쉬운 한국어로 요약한다. 규칙: "
           "(1) 주어진 사실에 있는 숫자와 이름만 쓴다. 사실에 없는 숫자·유전자·기능 설명을 만들지 않는다. "
           "(2) 그룹 이름은 주어진 그대로 쓴다. 뜻을 짐작해 풀어 쓰지 않는다(예: KO 를 '유전자 제거군'으로 바꾸지 않는다). "
           "(3) 숫자가 무엇을 세는지 사실에 적힌 그대로 쓴다. 증가 수와 감소 수를 합치거나 바꾸지 않는다. "
           "(4) 인과관계나 치료·진단을 말하지 않는다. 3~4문장, 목록 없이 문단 하나로 쓴다."),
    "en": ("You summarize an experiment's results for researchers in plain English. Rules: "
           "(1) Use only numbers and names that appear in the facts; do not invent numbers, genes or functions. "
           "(2) Use group names exactly as given; do not guess what they stand for (e.g. do not expand KO). "
           "(3) Keep what each number counts exactly as stated; never merge or swap the up and down counts. "
           "(4) Do not claim causation, treatment or diagnosis. Write 3-4 sentences as one paragraph, no lists."),
}


async def summarize(llm, model: str, pipeline: str, sm: dict, lang: str) -> dict:
    """{"text", "source": "llm"|"template", "problems"} — LLM 이 없거나 검사를 못 넘으면 고정 문장."""
    lang = "en" if lang == "en" else "ko"
    f = facts(pipeline, sm)
    if not template(pipeline, sm, lang):
        return {"text": "", "source": "none", "problems": ["no_summary"]}
    prompt = ("Facts:\n" + f["text"] + "\n\n" +
              ("위 사실만 써서 요약하세요." if lang == "ko" else "Summarize using only these facts."))
    try:
        text = (await llm.generate(prompt, model=model, system=SYSTEM[lang], temperature=0.2,
                                   max_tokens=400)).strip()
    except Exception as e:  # LLM 이 없거나 실패해도 결과 화면은 고정 문장으로 계속된다
        return {"text": template(pipeline, sm, lang), "source": "template", "problems": [f"llm_error:{type(e).__name__}"]}
    problems = check(text, f, lang) if text else ["empty"]
    if problems:
        return {"text": template(pipeline, sm, lang), "source": "template", "problems": problems[:10]}
    return {"text": text, "source": "llm", "problems": []}

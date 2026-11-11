"""데이터 분석 — VCF 변이 주석 설정 화면과 결과 화면.

비전문가가 오해하기 쉬운 것을 화면에서 먼저 알린다:
  - 연구용이며 임상 판정이 아니다
  - germline 은 인구 빈도(gnomAD)로 거르지 않아 흔한 다형성이 섞여 있다
  - ClinVar 대조가 0건이면 "병원성 변이 없음"이 아니라 대조가 안 된 것일 수 있다
"""
from __future__ import annotations

import json
from typing import Any, Callable

import pandas as pd
import streamlit as st

T = {
    "ko": {
        "check": "3. 자동 확인",
        "checked_ok": "변이 {n}, 샘플 {s}개를 읽었습니다. 염색체 이름: {style}",
        "n_capped": "{n:,}개 이상", "n_exact": "{n:,}개",
        "style_chr": "chr1 형식 (분석에서 1 형식으로 맞춥니다)", "style_plain": "1 형식",
        "build_found": "참조 유전체: **{b}** ({sp}) — 파일 헤더에서 확인",
        "human": "사람", "mouse": "마우스",
        "build_choose": "파일에 참조 유전체 정보가 없습니다. 이 VCF 를 만들 때 쓴 참조 유전체를 고르세요. 틀리면 분석 단계에서 멈춥니다.",
        "build": "참조 유전체",
        "build_GRCh38": "GRCh38 / hg38 (사람)", "build_GRCm39": "GRCm39 / mm39 (마우스)",
        "build_not_installed": "이 장비에 {b} 참조 데이터가 없습니다. 관리자가 다음을 실행해야 합니다: ./scripts/fetch_annotation_db.sh {b}",
        "settings": "4. 설정",
        "mode": "변이 종류",
        "mode_somatic": "체세포 변이 (종양 등, somatic)", "mode_germline": "생식세포 변이 (개인 유전체, germline)",
        "mode_help": "germline 을 고르면 결과에 '인구 빈도로 거르지 않음' 안내가 붙습니다 — 흔한 다형성이 많이 섞여 있습니다.",
        "advanced": "고급 설정 (보통은 바꾸지 않아도 됩니다)",
        "pass_only": "FILTER 가 PASS 이거나 비어 있는(.) 변이만 분석",
        "start": "분석 시작", "started": "분석을 시작했습니다. 아래 목록에서 진행을 볼 수 있습니다.",
        "warn_build_unknown": "파일에 참조 유전체 정보가 없습니다.",
        "warn_no_samples": "샘플(유전형) 열이 없는 VCF 입니다. 변이 목록만 주석합니다.",
        # 결과
        "research_only": "⚠️ 연구용 결과입니다. 임상 판정이 아닙니다.",
        "res_summary": "변이 **{n:,}개** (SNV {snv:,} · indel {indel:,}) · Ts/Tv {tstv} · 영향 큼(HIGH) **{high:,}개**",
        "warn_germline_no_population_filter": "인구 빈도(gnomAD)로 거르지 않았습니다. germline 결과에는 흔한 다형성이 많이 섞여 있어, '영향 큼' 목록이 곧 원인 변이라는 뜻은 아닙니다.",
        "warn_clinvar_no_match": "ClinVar 와 일치한 변이가 하나도 없습니다. '병원성 변이가 없다'가 아니라, 참조 유전체가 다르거나 변이 표기가 맞지 않아 대조되지 않았을 수 있습니다.",
        "warn_clinvar_human_only": "ClinVar 는 사람 데이터라 마우스에서는 대조하지 않았습니다.",
        "warn_chrom_renamed": "염색체 이름을 chr1 → 1 형식으로 맞춰 분석했습니다.",
        "warn_plots_failed": "일부 그림을 만들지 못했습니다 (표는 정상).",
        "tab_impact": "영향 크기", "tab_effects": "변이 결과 종류", "tab_genes": "유전자", "tab_samples": "샘플별",
        "read_impact": "읽는 법: SnpEff 가 예측한 영향 크기입니다. HIGH(단백질이 잘리거나 크게 바뀜) → MODERATE(아미노산 하나 바뀜) → LOW(아미노산 그대로) → MODIFIER(유전자 밖·인트론 등) 순입니다. 예측일 뿐 실제 기능 영향은 실험으로 확인해야 합니다.",
        "read_effects": "읽는 법: 변이마다 가장 영향이 큰 결과 하나로 셌습니다 (missense = 아미노산 변화, stop_gained = 단백질이 일찍 끝남, frameshift = 읽는 틀이 어긋남).",
        "read_genes": "읽는 법: 영향 큼·중간 변이가 많은 유전자입니다. 샘플이 여럿이면 그런 변이를 가진 샘플 수 순입니다. 긴 유전자는 우연히 변이가 많을 수 있습니다.",
        "read_samples": "읽는 법: 샘플마다 가진 변이 수입니다. 한 샘플만 크게 다르면 품질이나 처리 과정을 확인하세요.",
        "warn_dropped_nonprimary_contigs": "주 염색체가 아닌 조각 서열(chrUn·_random·alt 등)에 있는 변이 {n:,}개를 뺐습니다.",
        "warn_dropped_symbolic_alleles": "구조 변이 표기(<DEL>·<DUP> 등) {n:,}개는 주석 대상이 아니라 뺐습니다.",
        "warn_filtered_not_pass": "FILTER 가 PASS 가 아닌 변이 {n:,}개를 뺐습니다 (고급 설정에서 끌 수 있습니다).",
        "warn_ref_mismatch_removed": "REF 염기가 참조 서열과 다른 변이 {n:,}개를 뺐습니다.",
        "warn_mt_not_annotated": "미토콘드리아(MT) 변이 {n:,}개는 사람 주석 DB(MANE)에 MT 유전자가 없어 유전자·영향이 비어 있습니다 (ClinVar 대조는 했습니다).",
        "warn_high_table_truncated": "영향 큼 변이가 {n:,}개라 표에는 앞의 50,000개만 넣었습니다 (전체는 variants.tsv.gz).",
        "warn_added_header_definitions": "헤더에 정의되지 않은 태그 {n}개의 정의를 넣고 분석했습니다.",
        "warn_no_genotypes": "샘플 열은 있지만 유전형(GT)이 없어 샘플별 집계를 하지 않았습니다.",
        "build_override": "헤더의 참조 유전체가 틀렸다면 직접 고르기",
        "res_clinvar": "ClinVar 와 일치한 변이 {m:,}개 · 그중 germline 분류가 병원성(Pathogenic/Likely pathogenic)인 것 **{p:,}개**",
        "res_clinvar_somatic": "somatic 모드: 표에 ClinVar 의 종양 관련 분류(oncogenicity·somatic clinical impact)도 함께 넣었습니다. 위 병원성 수는 germline 분류 기준입니다.",
        "tbl_clinvar": "ClinVar 병원성 변이 (최대 50개)", "tbl_high": "영향 큼(HIGH) 변이 (최대 50개)",
        "res_methods": "논문용 Methods 문단", "res_download": "전체 결과 (Excel)",
        "tstv_hint": "Ts/Tv 참고: 사람 전장 유전체 germline 은 보통 2.0–2.1, 엑솜은 2.8–3.0 근처입니다. 크게 벗어나면 변이 품질을 확인하세요.",
    },
    "en": {
        "check": "3. Automatic check",
        "checked_ok": "Read {n} variants and {s} samples. Chromosome names: {style}",
        "n_capped": "{n:,}+", "n_exact": "{n:,}",
        "style_chr": "chr1 style (harmonized to 1 for analysis)", "style_plain": "1 style",
        "build_found": "Reference genome: **{b}** ({sp}) — from the file header",
        "human": "human", "mouse": "mouse",
        "build_choose": "The file does not state its reference genome. Choose the one used to make this VCF. A wrong choice stops the analysis.",
        "build": "Reference genome",
        "build_GRCh38": "GRCh38 / hg38 (human)", "build_GRCm39": "GRCm39 / mm39 (mouse)",
        "build_not_installed": "Reference data for {b} is not installed. An administrator must run: ./scripts/fetch_annotation_db.sh {b}",
        "settings": "4. Settings",
        "mode": "Variant type",
        "mode_somatic": "Somatic (e.g. tumour)", "mode_germline": "Germline (individual genome)",
        "mode_help": "With germline, results note that no population-frequency filter was applied — common polymorphisms remain.",
        "advanced": "Advanced settings (usually no need to change)",
        "pass_only": "Analyse only variants with FILTER PASS or empty (.)",
        "start": "Start analysis", "started": "Analysis started. Follow its progress in the list below.",
        "warn_build_unknown": "The file does not state its reference genome.",
        "warn_no_samples": "This VCF has no sample (genotype) columns. Only the variant list is annotated.",
        "research_only": "⚠️ Research use only. Not a clinical interpretation.",
        "res_summary": "**{n:,} variants** (SNV {snv:,} · indel {indel:,}) · Ts/Tv {tstv} · HIGH impact **{high:,}**",
        "warn_germline_no_population_filter": "No population-frequency (gnomAD) filter was applied. Germline results contain many common polymorphisms, so HIGH impact does not mean causal.",
        "warn_clinvar_no_match": "No variant matched ClinVar. This may mean the reference genome or variant representation does not match, not that there are no pathogenic variants.",
        "warn_clinvar_human_only": "ClinVar is human data, so it was not used for mouse.",
        "warn_chrom_renamed": "Chromosome names were harmonized from chr1 to 1 style.",
        "warn_plots_failed": "Some plots could not be drawn (tables are fine).",
        "tab_impact": "Impact", "tab_effects": "Consequences", "tab_genes": "Genes", "tab_samples": "Per sample",
        "read_impact": "How to read: SnpEff-predicted impact: HIGH (truncating or major change) → MODERATE (amino-acid change) → LOW (synonymous) → MODIFIER (non-coding). These are predictions; function must be confirmed experimentally.",
        "read_effects": "How to read: each variant is counted once by its most severe consequence (missense = amino-acid change, stop_gained = early stop, frameshift = reading-frame shift).",
        "read_genes": "How to read: genes with many HIGH/MODERATE variants; with several samples, ordered by the number of samples carrying them. Long genes can collect variants by chance.",
        "read_samples": "How to read: variants carried per sample. A sample far from the others may have a quality or processing issue.",
        "warn_dropped_nonprimary_contigs": "{n:,} variants on non-primary contigs (chrUn, _random, alt …) were dropped.",
        "warn_dropped_symbolic_alleles": "{n:,} symbolic structural-variant records (<DEL>, <DUP> …) were dropped; they are not annotated.",
        "warn_filtered_not_pass": "{n:,} variants without FILTER PASS were dropped (can be turned off in advanced settings).",
        "warn_ref_mismatch_removed": "{n:,} variants whose REF base differs from the reference were dropped.",
        "warn_mt_not_annotated": "{n:,} mitochondrial (MT) variants have no gene/impact because the human MANE database has no MT genes (ClinVar matching was still done).",
        "warn_high_table_truncated": "There are {n:,} HIGH impact variants; the table keeps the first 50,000 (all are in variants.tsv.gz).",
        "warn_added_header_definitions": "Definitions for {n} tags missing from the header were added before analysis.",
        "warn_no_genotypes": "Sample columns exist but there is no genotype (GT), so per-sample counts were skipped.",
        "build_override": "Choose manually if the header's reference genome is wrong",
        "res_clinvar": "{m:,} variants matched ClinVar · **{p:,}** with a pathogenic/likely pathogenic germline classification",
        "res_clinvar_somatic": "Somatic mode: the tables also include ClinVar oncogenicity and somatic clinical impact classifications. The pathogenic count above uses the germline classification.",
        "tbl_clinvar": "ClinVar pathogenic variants (up to 50)", "tbl_high": "HIGH impact variants (up to 50)",
        "res_methods": "Methods paragraph for a paper", "res_download": "All results (Excel)",
        "tstv_hint": "Ts/Tv reference: human whole-genome germline is usually 2.0–2.1, exomes around 2.8–3.0. Large deviations suggest variant-quality issues.",
    },
}


def _t(key: str, **kw) -> str:
    lang = st.session_state.get("ui_lang", "ko")
    text = T.get(lang, T["ko"]).get(key, T["ko"].get(key, key))
    return text.format(**kw) if kw else text


def render_setup(api: Callable[..., Any], err_text: Callable[[str], str], builds: list[str]) -> None:
    input_id = st.session_state.get("an_input_id")
    if st.session_state.get("an_vcf_inspect_key") != input_id:
        res = api("POST", "/inspect", {"pipeline": "vcf_annotate", "input_id": input_id})
        if res is None:
            return
        st.session_state.an_vcf_inspect = res
        st.session_state.an_vcf_inspect_key = input_id
        for k in ("an_vcf_build", "an_vcf_mode", "an_vcf_override"):
            st.session_state.pop(k, None)
    ins = st.session_state.an_vcf_inspect

    st.markdown(f"#### {_t('check')}")
    if not ins["ok"]:
        st.error(err_text(ins["errors"][0]))
        return
    info = ins["info"]
    n = _t("n_capped" if info["n_variants_capped"] else "n_exact", n=info["n_variants"])
    st.success(_t("checked_ok", n=n, s=info["n_samples"], style=_t(f"style_{info['chrom_style']}")))
    for w in ins.get("warnings", []):
        if w != "build_unknown":
            st.caption("⚠️ " + _t(f"warn_{w}"))

    guess = info.get("build_guess")
    if guess and not st.session_state.get("an_vcf_override"):
        st.markdown(_t("build_found", b=guess, sp=_t(info["species_guess"])))
        st.checkbox(_t("build_override"), key="an_vcf_override")
        build = guess
    else:
        st.info(_t("build_choose"))
        build = st.radio(_t("build"), ["GRCh38", "GRCm39"], index=None, horizontal=True,
                         format_func=lambda b: _t(f"build_{b}"), key="an_vcf_build")
    if build and build not in builds:
        st.error(_t("build_not_installed", b=build))
        return

    st.markdown(f"#### {_t('settings')}")
    mode = st.radio(_t("mode"), ["somatic", "germline"], index=None, horizontal=True,
                    format_func=lambda m: _t(f"mode_{m}"), key="an_vcf_mode")
    st.caption(_t("mode_help"))
    with st.expander(_t("advanced")):
        pass_only = st.checkbox(_t("pass_only"), value=True, key="an_vcf_pass")
    if st.button(_t("start"), type="primary", disabled=build is None or mode is None, key="an_vcf_start"):
        params = {"build": build, "mode": mode, "pass_only": bool(pass_only)}
        if api("POST", "/jobs", {"pipeline": "vcf_annotate", "input_id": input_id, "params": params}) is not None:
            st.success(_t("started"))
            st.rerun()


def _table(raw: bytes | None, cols_keep: list[str]) -> pd.DataFrame | None:
    if not raw:
        return None
    import io
    df = pd.read_csv(io.BytesIO(raw), sep="\t", dtype=str, keep_default_na=False, nrows=50)
    return df[[c for c in cols_keep if c in df.columns]] if len(df) else None


def render_result(jid: str, files: list[str], fetch: Callable[[str], bytes | None]) -> None:
    raw = fetch("summary.json") if "summary.json" in files else None
    if not raw:
        return
    sm = json.loads(raw)
    st.warning(_t("research_only"))
    counts = sm.get("warning_counts", {})
    for w in sm.get("warnings", []):
        text = _t(f"warn_{w}", n=counts[w]) if w in counts else _t(f"warn_{w}")
        (st.warning if w in ("germline_no_population_filter", "clinvar_no_match", "mt_not_annotated")
         else st.caption)(text)
    tstv = f"{sm['tstv']:.2f}" if sm.get("tstv") else "-"
    st.markdown(_t("res_summary", n=sm["n_variants"], snv=sm["snps"], indel=sm["indels"], tstv=tstv,
                   high=sm["n_high"]))
    if sm.get("species") == "human" and sm.get("mode") == "germline":
        st.caption(_t("tstv_hint"))  # 참고 범위는 사람 germline 기준
    if sm.get("clinvar_used"):
        st.markdown(_t("res_clinvar", m=sm["clinvar_matched"], p=sm["clinvar_pathogenic"]))
        if sm.get("mode") == "somatic":
            st.caption(_t("res_clinvar_somatic"))

    tabs = st.tabs([_t("tab_impact"), _t("tab_effects"), _t("tab_genes"), _t("tab_samples")])
    for tab, (fname, read) in zip(tabs, [("impact.png", "read_impact"), ("effects.png", "read_effects"),
                                         ("top_genes.png", "read_genes"), ("per_sample.png", "read_samples")]):
        with tab:
            if fname in files and (img := fetch(fname)):
                st.image(img, width="stretch")
                st.caption(_t(read))
    keep = ["chrom", "pos", "ref", "alt", "gene", "effect", "hgvs_p", "hgvs_c", "clinvar_germline_classification",
            "clinvar_condition", "clinvar_allele_id", "clinvar_oncogenicity", "clinvar_somatic_impact"]
    if sm.get("clinvar_used") and sm.get("clinvar_pathogenic"):
        if (df := _table(fetch("clinvar_pathogenic.tsv"), keep)) is not None:
            st.caption(_t("tbl_clinvar"))
            st.dataframe(df, hide_index=True, width="stretch")
    if sm.get("n_high") and (df := _table(fetch("high_impact.tsv"), keep)) is not None:
        st.caption(_t("tbl_high"))
        st.dataframe(df, hide_index=True, width="stretch")
    with st.expander(_t("res_methods")):
        st.write(sm.get("methods", ""))
    if "results.xlsx" in files and (x := fetch("results.xlsx")):
        st.download_button("📊 " + _t("res_download"), x, file_name=f"copal_variants_{jid[:8]}.xlsx",
                           type="primary", key=f"an_xlsx_{jid}")

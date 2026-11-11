"""데이터 분석 — 단백질 exp/DEP 설정 화면과 결과 화면.

RNA 화면과 같은 흐름(자동 확인 → 그룹 → 비교 → 시작)이다. 그룹·비교 부분은 analysis_rna 의 공용 함수를 쓴다.
단백질에서 다른 점: 결측(측정 안 된 값)이 많고, 한쪽 그룹에서만 검출된 단백질은 "대체값 의존"으로 따로 보여 준다.
"""
from __future__ import annotations

import json
from typing import Any, Callable

import pandas as pd
import streamlit as st

from web.components.analysis_rna import format_p_values, groups_and_comparison

T = {
    "ko": {
        "check": "3. 자동 확인",
        "checked_ok": "단백질 {n:,}개, 샘플 {samples}개를 읽었습니다. 형식: {fmt} · 값: {kind} · 측정 안 된 값 {miss:.0%}",
        "fmt_maxquant": "MaxQuant", "fmt_matrix": "일반 표",
        "removed": "뺀 행 — 역서열 {r}, 오염 단백질 {c}, 수식 부위로만 검출 {s}",
        "groups": "4. 샘플 그룹",
        "advanced": "고급 설정 (보통은 바꾸지 않아도 됩니다)",
        "use_batch": "batch(실험 날짜·묶음) 보정 사용",
        "padj": "유의 기준: 보정 p 값 미만", "lfc": "유의 기준: |log2 fold change| 이상",
        "min_valid": "측정 비율 기준: 어느 한 그룹에서 이 비율 이상 측정된 단백질만",
        "start": "분석 시작", "started": "분석을 시작했습니다. 아래 목록에서 진행을 볼 수 있습니다.",
        "warn_intensity_not_lfq": "LFQ intensity 열이 없어 Intensity 값으로 분석합니다 (샘플 간 보정이 덜 된 값).",
        "warn_already_log2": "값이 이미 log2 로 보여 변환하지 않고 씁니다. 원래 값이라면 원본 파일을 올려 주세요.",
        "warn_blank_ids_dropped": "ID 가 빈 행을 뺐습니다.",
        "warn_duplicate_ids_renamed": "같은 ID 가 여러 줄 있어 이름 뒤에 #번호를 붙였습니다.",
        # 결과
        "res_title": "{t} vs {c}",
        "res_counts": "{c} 에 비해 {t} 에서 **증가 {up}개 · 감소 {down}개** (검정한 단백질 {n:,}개)",
        "res_drv": "이 중 **{k}개는 대체값 의존**입니다 — 한쪽 그룹에서 대부분 측정되지 않아 빈 값을 낮은 값으로 채운 단백질입니다. "
                   "\"한쪽에서만 검출됨\"에 가깝고 fold change·p 값이 과장되기 쉬우니 따로 확인하세요 (그림의 × 표시).",
        "res_none": "유의한 차이가 있는 단백질이 없었습니다. 오류가 아니라 이 기준에서의 정상 결과입니다.",
        "res_top_up": "많이 증가한 단백질 (측정 기반)", "res_top_down": "많이 감소한 단백질 (측정 기반)",
        "res_methods": "논문용 Methods 문단", "res_download": "전체 결과 (Excel)",
        "read_volcano": "읽는 법: 오른쪽 빨강은 증가, 왼쪽 파랑은 감소한 단백질입니다. 위로 갈수록 통계적으로 확실합니다. × 는 대체값 의존 단백질입니다.",
        "read_pca": "읽는 법: 점 하나가 샘플 하나입니다. 같은 그룹끼리 모이고 그룹끼리 떨어져 있으면 그룹 차이가 뚜렷합니다.",
        "read_heatmap": "읽는 법: 유의한 단백질(최대 50개)의 샘플별 양입니다. 빨강은 평균보다 많고 파랑은 적습니다.",
        "read_missing": "읽는 법: 샘플마다 측정되지 않은 단백질의 비율입니다. 한 샘플만 유난히 높으면 그 샘플의 품질을 확인하세요.",
        "read_norm": "읽는 법: 정규화 전(위)과 후(아래)의 샘플별 분포입니다. 정규화 뒤 가운데 선(중앙값)이 나란해야 합니다.",
        "warn_contaminant_filter_unavailable": "MaxQuant 의 Reverse·Potential contaminant·Only identified by site 열이 없어 오염·역서열 단백질을 거르지 못했습니다. 가공된 표라면 이미 걸렀는지 확인하세요.",
        "warn_looks_like_counts": "값이 작은 정수뿐이라 intensity 가 아니라 count 처럼 보입니다. RNA-seq count 라면 RNA-seq 분석을 쓰세요.",
        "res_counts2": "{c} 에 비해 {t} 에서 **증가 {up}개 · 감소 {down}개** (검정한 단백질 {n:,}개) — 측정 기반 증가 {mu}·감소 {md}, 대체값 의존 {k}",
        "res_drv_table": "대체값 의존 단백질 (한쪽 그룹에서 대부분 측정되지 않음)",
        "res_skew": "정규화 점검: 양쪽 그룹 모두 측정된 단백질의 log2 fold change 가 0 이 아니라 **{m}** 근처에 가장 많이 몰려 있습니다. "
                    "한 방향으로 변한 단백질이 많으면(IP·pulldown 같은 농축, 분획, 아주 다른 조직 비교) 중앙값 정규화의 기준이 밀려, "
                    "실제로는 변하지 않은 단백질이 **{d}**로 판정될 수 있습니다. 실험이 이런 경우라면 {d} 쪽 결과를 조심해서 보세요.",
        "dir_up": "증가", "dir_down": "감소",
        "res_skew_skipped": "정규화 점검을 하지 못했습니다: 양쪽 그룹 모두 측정된 단백질이 {n}개뿐입니다(100개 이상 필요).",
        "res_no_heatmap": "유의한 단백질이 2개 미만이라 heatmap 을 그리지 않았습니다.",
        "tab_missing": "결측", "tab_norm": "정규화",
        "col_protein": "단백질", "col_gene": "유전자", "col_logFC": "log2 fold change", "col_adj.P.Val": "보정 p",
        "col_imputation_driven": "대체값 의존",
        "col_Description": "생물학적 과정", "col_p.adjust": "보정 p", "col_Count": "유전자 수",
        "species": "생물 종 (GO 분석에 씁니다)", "human": "사람", "mouse": "마우스", "none": "기타 · GO 안 함",
        "species_guessed": "파일에서 {sp}(으)로 보입니다. 다르면 바꿔 주세요.",
        "species_needed": "파일에서 종을 알 수 없습니다. GO 분석을 하려면 골라 주세요.",
        "res_go": "관련 생물학적 과정 (GO)",
        "read_go": "읽는 법: 유의한 단백질에 많이 나온 생물학적 과정입니다. 점이 클수록 해당 단백질이 많고, 색이 진할수록 통계적으로 확실합니다. 배경은 이 실험에서 검정한 단백질입니다.",
        "go_done": "", "go_skipped_no_species": "종을 고르지 않아 GO 분석을 하지 않았습니다.",
        "go_skipped_too_few_genes": "유의한 단백질 중 GO 데이터베이스에 연결되는 유전자가 10개 미만이라 GO 분석을 하지 않았습니다.",
        "go_no_terms": "유의하게 많이 나온 GO 과정이 없었습니다.", "go_failed": "GO 분석에 실패했습니다 (실행 기록 참고).",
        "go_id_unmapped": "단백질 ID·유전자 이름이 고른 종의 데이터베이스에 절반도 연결되지 않아 GO 분석을 하지 않았습니다. 종 선택이나 유전자 이름 열을 확인하세요.",
        "detail": "해당 열: {d}",
    },
    "en": {
        "check": "3. Automatic check",
        "checked_ok": "Read {n:,} proteins and {samples} samples. Format: {fmt} · values: {kind} · missing {miss:.0%}",
        "fmt_maxquant": "MaxQuant", "fmt_matrix": "plain table",
        "removed": "Rows removed — reverse {r}, contaminants {c}, only identified by site {s}",
        "groups": "4. Sample groups",
        "advanced": "Advanced settings (usually no need to change)",
        "use_batch": "Correct for batch (run date / lot)",
        "padj": "Significance: adjusted p below", "lfc": "Significance: |log2 fold change| at least",
        "min_valid": "Valid-value filter: keep proteins measured in at least this fraction of one group",
        "start": "Start analysis", "started": "Analysis started. Follow its progress in the list below.",
        "warn_intensity_not_lfq": "No LFQ intensity columns; analysing Intensity values (less normalized across samples).",
        "warn_already_log2": "Values already look log2, so they are used as is. Upload the original file if they are not.",
        "warn_blank_ids_dropped": "Rows with an empty ID were dropped.",
        "warn_duplicate_ids_renamed": "Duplicate IDs were suffixed with #number.",
        "res_title": "{t} vs {c}",
        "res_counts": "Relative to {c}, in {t}: **{up} up · {down} down** ({n:,} proteins tested)",
        "res_drv": "Of these, **{k} are imputation-driven** — mostly unmeasured in one group, so missing values were filled "
                   "with low values. They are closer to \"detected in one group only\"; fold changes and p-values are easily "
                   "exaggerated, so check them separately (× in the plot).",
        "res_none": "No proteins were significantly different. This is a valid result, not an error.",
        "res_top_up": "Most increased proteins (measured)", "res_top_down": "Most decreased proteins (measured)",
        "res_methods": "Methods paragraph for a paper", "res_download": "All results (Excel)",
        "read_volcano": "How to read: red on the right are increased, blue on the left decreased. Higher is more certain. × marks imputation-driven proteins.",
        "read_pca": "How to read: each dot is a sample. Groups that cluster apart indicate a clear difference.",
        "read_heatmap": "How to read: abundance of significant proteins (up to 50) per sample. Red is above average, blue below.",
        "read_missing": "How to read: fraction of proteins not measured in each sample. A sample much higher than others may have a quality problem.",
        "read_norm": "How to read: per-sample distributions before (top) and after (bottom) normalization. Medians should line up after.",
        "warn_contaminant_filter_unavailable": "MaxQuant Reverse / Potential contaminant / Only identified by site columns are missing, so those entries were not filtered. If this is a processed table, check that they were removed.",
        "warn_looks_like_counts": "Values are small integers, which look like counts rather than intensities. For RNA-seq counts use the RNA-seq analysis.",
        "res_counts2": "Relative to {c}, in {t}: **{up} up · {down} down** ({n:,} proteins tested) — measured-based {mu} up · {md} down, imputation-driven {k}",
        "res_drv_table": "Imputation-driven proteins (mostly unmeasured in one group)",
        "res_skew": "Normalization check: log2 fold changes of proteins measured in both groups peak at **{m}** instead of 0. "
                    "When many proteins change in one direction (enrichment such as IP or pulldown, fractionation, very different tissues), "
                    "the median normalization shifts, and unchanged proteins can be called **{d}**. If this applies to your experiment, "
                    "treat the {d} results with care.",
        "dir_up": "increased", "dir_down": "decreased",
        "res_skew_skipped": "Normalization check not run: only {n} proteins were measured in both groups (100 or more needed).",
        "res_no_heatmap": "Fewer than 2 significant proteins, so no heatmap was drawn.",
        "tab_missing": "Missing", "tab_norm": "Normalization",
        "col_protein": "protein", "col_gene": "gene", "col_logFC": "log2 fold change", "col_adj.P.Val": "adj. p",
        "col_imputation_driven": "imputation-driven",
        "col_Description": "biological process", "col_p.adjust": "adj. p", "col_Count": "genes",
        "species": "Species (used for GO analysis)", "human": "Human", "mouse": "Mouse", "none": "Other · no GO",
        "species_guessed": "The file looks {sp}. Change it if not.",
        "species_needed": "The species cannot be told from the file. Choose one to run GO analysis.",
        "res_go": "Related biological processes (GO)",
        "read_go": "How to read: biological processes over-represented among significant proteins. Larger dots mean more proteins, darker colour more certain. The background is the proteins tested in this experiment.",
        "go_done": "", "go_skipped_no_species": "No species chosen, so GO analysis was skipped.",
        "go_skipped_too_few_genes": "Fewer than 10 significant proteins matched a gene in the GO database, so GO analysis was skipped.",
        "go_no_terms": "No GO process was significantly over-represented.", "go_failed": "GO analysis failed (see the run log).",
        "go_id_unmapped": "Fewer than half of the protein IDs / gene names matched the chosen species' database, so GO analysis was skipped. Check the species or the gene-name column.",
        "detail": "Columns: {d}",
    },
}


def _t(key: str, **kw) -> str:
    lang = st.session_state.get("ui_lang", "ko")
    text = T.get(lang, T["ko"]).get(key, T["ko"].get(key, key))
    return text.format(**kw) if kw else text


def _localize(rows: list[dict]) -> pd.DataFrame:
    df = format_p_values(rows)
    return df.rename(columns={c: _t(f"col_{c}") for c in df.columns})


def render_setup(api: Callable[..., Any], err_text: Callable[[str], str]) -> None:
    input_id = st.session_state.get("an_input_id")
    if st.session_state.get("an_prot_inspect_key") != input_id:
        res = api("POST", "/inspect", {"pipeline": "protein_dep", "input_id": input_id})
        if res is None:
            return
        st.session_state.an_prot_inspect = res
        st.session_state.an_prot_inspect_key = input_id
        st.session_state.pop("an_prot_groups_df", None)
    ins = st.session_state.an_prot_inspect

    st.markdown(f"#### {_t('check')}")
    if not ins["ok"]:
        st.error(err_text(ins["errors"][0]))
        if (ins.get("info") or {}).get("detail"):
            st.caption(_t("detail", d=ins["info"]["detail"]))
        return
    info = ins["info"]
    st.success(_t("checked_ok", n=info["n_proteins"], samples=info["n_samples"],
                  fmt=_t(f"fmt_{info['format']}"), kind=info["value_kind"], miss=info["missing_fraction"]))
    if info.get("removed") and not info.get("missing_filters"):
        rm = info["removed"]
        st.caption(_t("removed", r=rm.get("Reverse", 0), c=rm.get("Potential contaminant", 0),
                      s=rm.get("Only identified by site", 0)))
    for w in ins.get("warnings", []):
        st.warning(_t(f"warn_{w}"))

    st.markdown(f"#### {_t('groups')}")
    with st.expander(_t("advanced")):
        use_batch = st.checkbox(_t("use_batch"), key="an_prot_use_batch")
        c1, c2, c3 = st.columns(3)
        padj = c1.number_input(_t("padj"), 0.001, 0.25, 0.05, 0.01, key="an_prot_padj")
        lfc = c2.number_input(_t("lfc"), 0.0, 10.0, 1.0, 0.5, key="an_prot_lfc")
        min_valid = c3.number_input(_t("min_valid"), 0.3, 1.0, 0.7, 0.05, key="an_prot_min_valid")
    design = groups_and_comparison(ins, input_id, "an_prot", use_batch, err_text)
    if design is None:
        return
    groups, batch, comparisons, problem = design
    guess = info.get("species_guess")
    opts = ["human", "mouse", "none"]
    st.caption(_t("species_guessed", sp=_t(guess)) if guess else _t("species_needed"))
    sp = st.radio(_t("species"), opts, index=opts.index(guess) if guess in opts else None, horizontal=True,
                  format_func=_t, key=f"an_prot_species_{input_id}")
    if st.button(_t("start"), type="primary", disabled=bool(problem) or sp is None, key="an_prot_start"):
        params = {"groups": groups, "batch": batch, "comparisons": comparisons,
                  "padj": float(padj), "lfc": float(lfc), "min_valid_frac": float(min_valid),
                  "species": None if sp == "none" else sp}
        if api("POST", "/jobs", {"pipeline": "protein_dep", "input_id": input_id, "params": params}) is not None:
            st.success(_t("started"))
            st.rerun()


def render_result(jid: str, files: list[str], fetch: Callable[[str], bytes | None]) -> None:
    raw = fetch("summary.json") if "summary.json" in files else None
    if not raw:
        return
    sm = json.loads(raw)
    for w in sm.get("warnings", []):
        st.caption("⚠️ " + _t(f"warn_{w}"))
    for c in sm.get("comparisons", []):
        tag, tr, ct = c["tag"], c["treat"], c["control"]
        st.markdown(f"##### {_t('res_title', t=tr, c=ct)}")
        if c["n_up"] + c["n_down"] == 0:
            st.info(_t("res_none"))
        else:
            st.markdown(_t("res_counts2", t=tr, c=ct, up=c["n_up"], down=c["n_down"], n=c["n_tested"],
                           mu=c.get("n_up_measured", c["n_up"]), md=c.get("n_down_measured", c["n_down"]),
                           k=c.get("n_sig_imputation_driven", 0)))
            if c.get("n_sig_imputation_driven"):
                st.warning(_t("res_drv", k=c["n_sig_imputation_driven"]))
        if c.get("normalization_check") == "skipped":
            st.caption("ℹ️ " + _t("res_skew_skipped", n=c.get("n_mode_proteins", 0)))
        if c.get("normalization_skew"):
            st.warning(_t("res_skew", m=f"{c['logfc_mode']:.2f}",
                          d=_t("dir_down" if c["logfc_mode"] < 0 else "dir_up")))
        plots = [("Volcano", f"volcano_{tag}.png", "read_volcano"), ("PCA", "pca.png", "read_pca"),
                 ("Heatmap", f"heatmap_{tag}.png", "read_heatmap"), ("GO", f"go_{tag}.png", "read_go"),
                 (_t("tab_missing"), "missing_values.png", "read_missing"),
                 (_t("tab_norm"), "normalization.png", "read_norm")]
        if "go_status" not in c:  # GO 기능 이전에 끝난 작업
            plots = [x for x in plots if x[0] != "GO"]
        tabs = st.tabs([x[0] for x in plots])
        for tab, (_, fname, read) in zip(tabs, plots):
            with tab:
                if fname in files and (img := fetch(fname)):
                    st.image(img, width="stretch")
                    st.caption(_t(read))
                elif fname.startswith("heatmap_"):
                    st.caption(_t("res_no_heatmap"))
                elif fname.startswith("go_"):
                    st.caption(_t(f"go_{c['go_status']}"))
        cu, cd = st.columns(2)
        for col, key, rows in ((cu, "res_top_up", c["top_up"]), (cd, "res_top_down", c["top_down"])):
            if rows:
                col.caption(_t(key))
                col.dataframe(_localize(rows), hide_index=True, width="stretch")
        if c.get("go_top"):
            st.caption(_t("res_go"))
            st.dataframe(_localize(c["go_top"]), hide_index=True, width="stretch")
        if c.get("imputation_driven"):
            with st.expander(_t("res_drv_table")):
                st.dataframe(_localize(c["imputation_driven"]), hide_index=True, width="stretch")
    with st.expander(_t("res_methods")):
        st.write(sm.get("methods", ""))
    first = (sm.get("comparisons") or [{}])[0]
    fname = f"dep_{first.get('tag')}.tsv"
    if first and fname in files:
        from web.components.analysis_view import _t as vt, send_to_insight
        if st.button(vt("to_insight"), key=f"an_insight_{jid}"):
            data = fetch(fname)
            if data:
                send_to_insight(data, fname.replace(".tsv", ".csv"), sm.get("methods", ""),
                                f"DEP {first['treat']} vs {first['control']} (log2FC > 0 = higher in "
                                f"{first['treat']})")
    if "results.xlsx" in files and (x := fetch("results.xlsx")):
        st.download_button("📊 " + _t("res_download"), x, file_name=f"copal_protein_{jid[:8]}.xlsx",
                           type="primary", key=f"an_xlsx_{jid}")

"""데이터 분석 — RNA-seq DEG 설정 화면과 결과 화면.

분석을 모르는 사람도 쓸 수 있게: 자동 확인 결과를 쉬운 말로, 그룹은 표에서 고치기만,
비교 방향은 문장으로 고정, 기준값은 "고급 설정"에 접어 둔다.
"""
from __future__ import annotations

import json
from typing import Any, Callable

import pandas as pd
import streamlit as st

from analysis.pipelines.rnaseq import detect

P_VALUE_COLUMNS = ("padj", "adj.P.Val", "p.adjust", "pvalue", "P.Value")


def format_p_values(rows: list[dict] | pd.DataFrame) -> pd.DataFrame:
    """화면 표의 p 값: 0.001 미만은 "<0.001", 나머지는 소수 셋째 자리. 파일(TSV·Excel)은 원값 그대로다."""
    df = pd.DataFrame(rows)
    for col in [c for c in df.columns if c in P_VALUE_COLUMNS]:
        df[col] = [
            "" if pd.isna(v) else ("<0.001" if float(v) < 0.001 else f"{float(v):.3f}")
            for v in pd.to_numeric(df[col], errors="coerce")
        ]
    return df

T = {
    "ko": {
        "check": "3. 자동 확인",
        "checked_ok": "유전자 {genes:,}개, 샘플 {samples}개를 읽었습니다. ID: {id_type}{species}",
        "species_human": " (사람으로 보입니다)", "species_mouse": " (마우스로 보입니다)",
        "id_ensembl": "Ensembl", "id_symbol": "유전자 기호",
        "dropped": "분석에 쓰지 않는 컬럼: {cols}",
        "expected_counts": "Salmon·RSEM 같은 정량 도구의 추정 count(expected count) 파일입니다 — 반올림해서 분석합니다 (FPKM·TPM 은 해당하지 않습니다)",
        "groups": "4. 샘플 그룹",
        "groups_help": "각 샘플이 어느 그룹인지 적어 주세요. 분석에서 뺄 샘플은 칸을 비워 두세요.",
        "groups_blank": "샘플 이름만으로는 그룹을 알 수 없어 비워 두었습니다. 직접 적어 주세요.",
        "group_counts": "그룹별 샘플 수: {txt}",
        "compare": "5. 비교",
        "treat": "비교할 그룹", "control": "기준 그룹",
        "compare_sentence": "**{t}** 를 **{c}** 과 비교합니다. 결과의 \"증가\"는 {c} 보다 {t} 에서 높다는 뜻입니다.",
        "species": "생물 종", "human": "사람", "mouse": "마우스",
        "species_needed": "유전자 ID 로 종을 알 수 없습니다. 골라 주세요.",
        "advanced": "고급 설정 (보통은 바꾸지 않아도 됩니다)",
        "padj": "유의 기준: 보정 p 값 미만", "lfc": "유의 기준: |log2 fold change| 이상",
        "min_count": "저발현 제거: count 최소값", "use_batch": "batch(실험 날짜·묶음) 보정 사용",
        "batch_col": "batch",
        "start": "분석 시작", "started": "분석을 시작했습니다. 아래 목록에서 진행을 볼 수 있습니다.",
        # 결과
        "res_title": "{t} vs {c}",
        "res_counts": "{c} 에 비해 {t} 에서 **증가 {up}개 · 감소 {down}개** (검정한 유전자 {n:,}개)",
        "res_none": "유의한 차이가 있는 유전자가 없었습니다. 오류가 아니라 이 기준에서의 정상 결과입니다.",
        "res_top_up": "많이 증가한 유전자 (유의한 것 중 축소 fold change 순)", "res_top_down": "많이 감소한 유전자 (유의한 것 중 축소 fold change 순)",
        "res_go": "관련 생물학적 과정 (GO)", "go_skipped_too_few_genes": "유의 유전자가 10개 미만이라 GO 분석을 하지 않았습니다.",
        "go_no_terms": "유의하게 많이 나온 GO 과정이 없었습니다.", "go_failed": "GO 분석에 실패했습니다 (실행 기록 참고).",
        "go_id_unmapped": "유전자 ID 가 고른 종의 데이터베이스에 거의 연결되지 않아 GO 분석을 하지 않았습니다. 종 선택이나 ID 형식을 확인하세요.",
        "res_methods": "논문용 Methods 문단", "res_download": "전체 결과 (Excel)", "res_files": "개별 파일",
        "read_volcano": "읽는 법: 오른쪽 빨간 점은 증가, 왼쪽 파란 점은 감소한 유전자입니다. 위로 갈수록 통계적으로 확실합니다. 점선은 fold change 기준선입니다.",
        "read_pca": "읽는 법: 점 하나가 샘플 하나입니다. 같은 그룹끼리 모이고 그룹끼리 떨어져 있으면 그룹 차이가 뚜렷하다는 뜻입니다. batch 보정을 켰다면 batch 효과를 뺀 값으로 그렸습니다.",
        "read_heatmap": "읽는 법: 유의한 유전자(최대 50개)의 샘플별 발현입니다. 빨강은 평균보다 높고 파랑은 낮습니다.",
        "read_ma": "읽는 법: 가로축은 평균 발현량, 세로축은 변화 크기입니다. 빨간 점이 유의한 유전자입니다.",
        "read_go": "읽는 법: 유의 유전자에 많이 들어 있는 생물학적 과정입니다. 원이 클수록 해당 유전자가 많습니다. 인과관계를 뜻하지는 않습니다.",
        "warn_rounded_expected_counts": "소수 count 를 반올림해서 분석했습니다.",
        "warn_excel_dates": "Excel 이 날짜로 바꾼 것으로 보이는 유전자 이름이 있습니다 (예: 1-Mar). 원본 파일을 확인하세요.",
        "warn_duplicates_summed": "같은 유전자 ID 가 여러 줄 있어 합쳤습니다.",
        "warn_blank_ids_dropped": "유전자 ID 가 빈 줄을 뺐습니다.",
        "warn_names_look_normalized": "샘플 이름에 FPKM·TPM·log 같은 말이 있지만 값이 정수라 raw count 로 보고 진행합니다. 정규화된 값이라면 분석하지 마세요.",
    },
    "en": {
        "check": "3. Automatic check",
        "checked_ok": "Read {genes:,} genes and {samples} samples. IDs: {id_type}{species}",
        "species_human": " (looks human)", "species_mouse": " (looks mouse)",
        "id_ensembl": "Ensembl", "id_symbol": "gene symbols",
        "dropped": "Columns not used: {cols}",
        "expected_counts": "This is an estimated-count file from Salmon/RSEM (expected counts) — round and analyze (FPKM/TPM do not qualify)",
        "groups": "4. Sample groups",
        "groups_help": "Enter the group of each sample. Leave blank to exclude a sample.",
        "groups_blank": "Groups could not be inferred from sample names, so they are blank. Please fill them in.",
        "group_counts": "Samples per group: {txt}",
        "compare": "5. Comparison",
        "treat": "Group to test", "control": "Reference group",
        "compare_sentence": "Comparing **{t}** against **{c}**. \"Up\" in the results means higher in {t} than in {c}.",
        "species": "Species", "human": "Human", "mouse": "Mouse",
        "species_needed": "The species cannot be told from the gene IDs. Please choose.",
        "advanced": "Advanced settings (usually no need to change)",
        "padj": "Significance: adjusted p below", "lfc": "Significance: |log2 fold change| at least",
        "min_count": "Low-count filter: minimum count", "use_batch": "Correct for batch (run date / lot)",
        "batch_col": "batch",
        "start": "Start analysis", "started": "Analysis started. Follow its progress in the list below.",
        "res_title": "{t} vs {c}",
        "res_counts": "Relative to {c}, in {t}: **{up} up · {down} down** ({n:,} genes tested)",
        "res_none": "No genes were significantly different. This is a valid result, not an error.",
        "res_top_up": "Most increased genes (significant, by shrunken fold change)", "res_top_down": "Most decreased genes (significant, by shrunken fold change)",
        "res_go": "Related biological processes (GO)", "go_skipped_too_few_genes": "Fewer than 10 significant genes, so GO analysis was skipped.",
        "go_no_terms": "No GO process was significantly over-represented.", "go_failed": "GO analysis failed (see the run log).",
        "go_id_unmapped": "Gene IDs barely matched the chosen species' database, so GO analysis was skipped. Check the species or ID format.",
        "res_methods": "Methods paragraph for a paper", "res_download": "All results (Excel)", "res_files": "Individual files",
        "read_volcano": "How to read: red dots on the right are increased genes, blue dots on the left decreased. Higher means more statistically certain. Dashed lines mark the fold-change cutoff.",
        "read_pca": "How to read: each dot is a sample. Groups that cluster apart indicate a clear difference between groups. With batch correction on, the batch effect was removed for this plot.",
        "read_heatmap": "How to read: expression of significant genes (up to 50) per sample. Red is above average, blue below.",
        "read_ma": "How to read: x is average expression, y is the size of change. Red dots are significant genes.",
        "read_go": "How to read: biological processes enriched among significant genes. Larger circles mean more genes. This does not imply causation.",
        "warn_rounded_expected_counts": "Fractional counts were rounded before analysis.",
        "warn_excel_dates": "Some gene names look like Excel converted them to dates (e.g. 1-Mar). Check the original file.",
        "warn_duplicates_summed": "Duplicate gene IDs were summed.",
        "warn_blank_ids_dropped": "Rows with an empty gene ID were dropped.",
        "warn_names_look_normalized": "Sample names mention FPKM/TPM/log, but values are integers, so they are treated as raw counts. Do not proceed if they are normalized.",
    },
}


def _t(key: str, **kw) -> str:
    lang = st.session_state.get("ui_lang", "ko")
    text = T.get(lang, T["ko"]).get(key, T["ko"].get(key, key))
    return text.format(**kw) if kw else text


def render_setup(api: Callable[..., Any], err_text: Callable[[str], str]) -> None:
    """입력이 준비된 뒤의 설정 화면 (3~5단계와 시작)."""
    input_id = st.session_state.get("an_input_id")
    exp = st.session_state.get("an_rna_expected", False)
    key = (input_id, exp)
    if st.session_state.get("an_rna_inspect_key") != key:
        res = api("POST", "/inspect", {"pipeline": "rnaseq_deg", "input_id": input_id,
                                       "expected_counts": exp})
        if res is None:
            return
        st.session_state.an_rna_inspect = res
        st.session_state.an_rna_inspect_key = key
        st.session_state.pop("an_rna_groups_df", None)
    ins = st.session_state.an_rna_inspect

    st.markdown(f"#### {_t('check')}")
    if not ins["ok"]:
        code = ins["errors"][0]
        st.error(err_text(code))
        if code == "not_integer" or exp:
            st.checkbox(_t("expected_counts"), key="an_rna_expected")
        return
    info = ins["info"]
    species = info.get("species_guess")
    st.success(_t("checked_ok", genes=info["n_genes"], samples=info["n_samples"],
                  id_type=_t(f"id_{info['id_type']}"),
                  species=_t(f"species_{species}") if species else ""))
    if exp:
        st.checkbox(_t("expected_counts"), key="an_rna_expected")
    for w in ins.get("warnings", []):
        st.warning(_t(f"warn_{w}"))
    if info.get("dropped_columns"):
        st.caption(_t("dropped", cols=", ".join(info["dropped_columns"][:10])))

    # 4. 그룹 표 · 고급 설정
    st.markdown(f"#### {_t('groups')}")
    with st.expander(_t("advanced")):
        use_batch = st.checkbox(_t("use_batch"), key="an_rna_use_batch")
        c1, c2, c3 = st.columns(3)
        padj = c1.number_input(_t("padj"), 0.001, 0.25, 0.05, 0.01, key="an_rna_padj")
        lfc = c2.number_input(_t("lfc"), 0.0, 10.0, 1.0, 0.5, key="an_rna_lfc")
        min_count = c3.number_input(_t("min_count"), 1, 1000, 10, 1, key="an_rna_min_count")
    design = groups_and_comparison(ins, input_id, "an_rna", use_batch, err_text)
    if design is None:
        return
    groups, batch, comparisons, problem = design
    if species:
        sp = species
    else:
        st.caption(_t("species_needed"))
        sp = st.radio(_t("species"), ["human", "mouse"], index=None, horizontal=True,
                      format_func=_t, key="an_rna_species")
    if st.button(_t("start"), type="primary", disabled=bool(problem) or sp is None, key="an_rna_start"):
        params = {"groups": groups, "batch": batch, "comparisons": comparisons, "species": sp,
                  "padj": float(padj), "lfc": float(lfc), "min_count": int(min_count),
                  "expected_counts": bool(exp)}
        if api("POST", "/jobs", {"pipeline": "rnaseq_deg", "input_id": input_id, "params": params}) is not None:
            st.success(_t("started"))
            st.rerun()


def groups_and_comparison(ins: dict, input_id: str, kp: str, use_batch: bool,
                          err_text: Callable[[str], str]) -> tuple | None:
    """그룹 표와 비교 선택 (RNA·단백질 공용). (groups, batch, comparisons, problem) 또는 None."""
    sugg = ins["group_suggestion"]
    if not any(sugg.values()):
        st.info(_t("groups_blank"))
    df_key = f"{kp}_groups_df"
    if df_key not in st.session_state:
        st.session_state[df_key] = pd.DataFrame(
            {"sample": list(sugg), "group": [g or "" for g in sugg.values()], "batch": [""] * len(sugg)})
    cols = ["sample", "group"] + (["batch"] if use_batch else [])
    st.caption(_t("groups_help"))
    # 컬럼은 늘 3개를 넘기고 batch 는 column_order 로만 숨긴다 — 컬럼 구성이 바뀌면 편집기가 초기화된다.
    # key 에 입력 id 를 넣어 다른 파일의 편집 내용이 새 표에 붙지 않게 한다.
    edited = st.data_editor(st.session_state[df_key], key=f"{kp}_editor_{input_id}",
                            column_order=cols, hide_index=True, width="stretch",
                            disabled=["sample"], num_rows="fixed")
    groups = {r["sample"]: str(r["group"] or "").strip() for _, r in edited.iterrows()}
    batch = ({r["sample"]: str(r.get("batch") or "").strip() for _, r in edited.iterrows()}
             if use_batch else None)
    counts = pd.Series([g for g in groups.values() if g]).value_counts()
    if len(counts):
        st.caption(_t("group_counts", txt=", ".join(f"{g} {n}" for g, n in counts.items())))
    names = sorted(counts.index)
    if len(names) < 2:
        st.warning(err_text("need_two_groups"))
        return None

    st.markdown(f"#### {_t('compare')}")
    c1, c2 = st.columns(2)
    ctrl_default = ins.get("control_suggestion")
    control = c2.selectbox(_t("control"), names,
                           index=names.index(ctrl_default) if ctrl_default in names else 0, key=f"{kp}_control")
    others = [g for g in names if g != control]
    treat = c1.selectbox(_t("treat"), others, key=f"{kp}_treat")
    st.markdown(_t("compare_sentence", t=treat, c=control))
    comparisons = [{"treat": treat, "control": control}]
    try:
        detect.validate_design(list(groups), groups, batch, comparisons)
        problem = None
    except detect.CountTableError as e:
        problem = e.code
    if problem:
        st.warning(err_text(problem))
    return groups, batch, comparisons, problem


def render_result(jid: str, files: list[str], fetch: Callable[[str], bytes | None]) -> None:
    """끝난 RNA 작업의 결과: 요약 카드 → 그림(읽는 법) → 표 → Methods → 내려받기."""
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
            st.markdown(_t("res_counts", t=tr, c=ct, up=c["n_up"], down=c["n_down"], n=c["n_tested"]))
        tabs = st.tabs(["Volcano", "PCA", "Heatmap", "MA", "GO"])
        for tab, (fname, read) in zip(tabs, [(f"volcano_{tag}.png", "read_volcano"), ("pca.png", "read_pca"),
                                             (f"heatmap_{tag}.png", "read_heatmap"), (f"ma_{tag}.png", "read_ma"),
                                             (f"go_{tag}.png", "read_go")]):
            with tab:
                if fname in files and (img := fetch(fname)):
                    st.image(img, width="stretch")
                    st.caption(_t(read))
                elif fname.startswith("go_"):
                    st.caption(_t(f"go_{c['go_status']}") if c["go_status"] != "done" else "")
        cu, cd = st.columns(2)
        for col, key, rows in ((cu, "res_top_up", c["top_up"]), (cd, "res_top_down", c["top_down"])):
            if rows:
                col.caption(_t(key))
                col.dataframe(format_p_values(rows), hide_index=True, width="stretch")
        if c.get("go_top"):
            st.caption(_t("res_go"))
            st.dataframe(format_p_values(c["go_top"]), hide_index=True, width="stretch")
    with st.expander(_t("res_methods")):
        st.write(sm.get("methods", ""))
    first = (sm.get("comparisons") or [{}])[0]
    fname = f"deg_{first.get('tag')}.tsv"
    if first and fname in files:
        from web.components.analysis_view import _t as vt, send_to_insight
        if st.button(vt("to_insight"), key=f"an_insight_{jid}"):
            data = fetch(fname)
            if data:
                send_to_insight(data, fname.replace(".tsv", ".csv"), sm.get("methods", ""),
                                f"DEG {first['treat']} vs {first['control']} (log2FC > 0 = higher in "
                                f"{first['treat']})")
    if "results.xlsx" in files and (x := fetch("results.xlsx")):
        st.download_button("📊 " + _t("res_download"), x, file_name=f"copal_rnaseq_{jid[:8]}.xlsx",
                           type="primary", key=f"an_xlsx_{jid}")

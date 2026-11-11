"""Builder 의 "데이터 분석" 모드 (local 설치 전용).

사용자는 코드를 다루지 않는다: 데이터 종류 고르기 → 파일 올리기/고르기 → (설정) → 시작 → 결과.
작업은 API(/analysis/*)가 실행·관리하므로 새로고침해도 목록에서 다시 찾을 수 있다.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import requests
from loguru import logger
import streamlit as st

from analysis import inputs
from analysis import token as analysis_token
from web.config import get_web_settings

_I18N = {
    "ko": {
        "mode_code": "🧩 코드 만들기",
        "mode_analysis": "🧪 데이터 분석",
        "intro": "데이터 파일을 올리면 COPAL 이 정해진 방법으로 분석합니다. 코드를 다룰 필요가 없습니다.",
        "disabled": "이 설치에서는 데이터 분석을 쓸 수 없습니다.",
        "reason_global_mode": "외부 공개(global) 설치에서는 데이터 분석이 꺼져 있습니다.",
        "reason_landlock_unavailable": "이 서버 커널이 분석 격리(Landlock)를 지원하지 않습니다.",
        "reason_api": "분석 서버(API)에 연결하지 못했습니다.",
        "reason_analysis_env_missing": "분석 환경이 설치되지 않았습니다: ./scripts/install.sh --with-analysis",
        "reason_landlock_too_old": "이 서버 커널의 격리 기능이 오래되어 네트워크를 막을 수 없습니다 (Linux 6.7 이상 필요).",
        "reason_pipeline_missing": "분석 스크립트가 없습니다. 저장소를 다시 받으세요.",
        "reason_refdb_missing": "변이 주석용 참조 데이터가 없습니다: ./scripts/fetch_annotation_db.sh GRCh38 (마우스는 GRCm39)",
        "get_files": "결과 보기",
        "step1": "1. 데이터 종류",
        "type_rna": "RNA-seq (count 표 → DEG)",
        "type_protein": "단백질 (intensity 표 → DEP)",
        "type_vcf": "변이 (VCF → 주석)",
        "coming_soon": "준비 중",
        "step2": "2. 데이터",
        "src_upload": "파일 올리기 (200MB 이하)",
        "src_local": "이 장비의 폴더에서 고르기",
        "src_example": "예제로 체험하기",
        "example_note": "예제 데이터로 흐름을 먼저 익혀 보세요. 합성·공개 데이터라 결과를 연구에 쓰면 안 됩니다.",
        "local_empty": "{dirs} 에 파일이 없습니다. 큰 파일은 이 폴더에 복사한 뒤 고르세요.",
        "local_pick": "파일",
        "input_ready": "준비된 입력: {name} ({size})",
        "step3": "3. 시작",
        "start": "분석 시작",
        "selftest": "실행기 점검 (개발용)",
        "jobs": "분석 작업",
        "no_jobs": "아직 실행한 분석이 없습니다.",
        "cancel": "취소",
        "delete": "삭제",
        "state_running": "실행 중",
        "state_done": "완료",
        "state_failed": "실패",
        "state_cancelled": "취소됨",
        "state_interrupted": "중단됨 (서버 재시작)",
        "files": "결과 파일",
        "prepare": "받기",
        "plain": "💬 LLM 으로 자연스럽게 풀어 쓰기",
        "plain_llm": "LLM 이 풀어 쓴 문장입니다. 숫자·이름·일부 인과 표현만 자동으로 검사했습니다. 문장 속 관계(무엇이 늘고 줄었는지, 그룹이 무엇인지)는 위 기본 요약과 직접 비교해 확인하세요.",
        "plain_template": "LLM 문장이 검사를 통과하지 못했거나 LLM 을 쓸 수 없어 위 기본 요약만 보여 줍니다.",
        "insight_provenance": "이 표의 수치는 COPAL 데이터 분석의 결과다. 수치는 표에 있는 값만 쓴다. 분석 방법:",
        "to_insight": "📄 이 결과로 논문 초안 만들기 (COPAL Insight, 첫 번째 비교)",
        "insight_busy": "COPAL Insight 에서 논문을 만들고 있습니다. 끝나거나 취소한 뒤 다시 누르세요.",
        "log": "실행 기록",
        "memory_weak": "이 장비에서는 작업별 메모리 상한을 걸 수 없어 보호가 약합니다.",
        "err": "오류: {msg}",
    },
    "en": {
        "mode_code": "🧩 Generate code",
        "mode_analysis": "🧪 Analyze data",
        "intro": "Upload a data file and COPAL analyzes it with a fixed, validated method. No code needed.",
        "disabled": "Data analysis is not available on this installation.",
        "reason_global_mode": "Data analysis is turned off on public (global) installations.",
        "reason_landlock_unavailable": "This server's kernel does not support analysis isolation (Landlock).",
        "reason_api": "Could not reach the analysis server (API).",
        "reason_analysis_env_missing": "Analysis environment not installed: ./scripts/install.sh --with-analysis",
        "reason_landlock_too_old": "This server's kernel isolation is too old to block network access (Linux 6.7+ required).",
        "reason_pipeline_missing": "Analysis script missing. Update the repository.",
        "reason_refdb_missing": "Variant-annotation reference data is missing: ./scripts/fetch_annotation_db.sh GRCh38 (GRCm39 for mouse)",
        "get_files": "Show results",
        "step1": "1. Data type",
        "type_rna": "RNA-seq (count table → DEG)",
        "type_protein": "Protein (intensity table → DEP)",
        "type_vcf": "Variants (VCF → annotation)",
        "coming_soon": "Coming soon",
        "step2": "2. Data",
        "src_upload": "Upload a file (up to 200MB)",
        "src_local": "Pick from a folder on this machine",
        "src_example": "Try with example data",
        "example_note": "Learn the flow with example data first. It is synthetic/public data — do not use the results for research.",
        "local_empty": "No files in {dirs}. Copy large files there, then pick them here.",
        "local_pick": "File",
        "input_ready": "Input ready: {name} ({size})",
        "step3": "3. Start",
        "start": "Start analysis",
        "selftest": "Runner self-test (developers)",
        "jobs": "Analysis jobs",
        "no_jobs": "No analyses yet.",
        "cancel": "Cancel",
        "delete": "Delete",
        "state_running": "Running",
        "state_done": "Done",
        "state_failed": "Failed",
        "state_cancelled": "Cancelled",
        "state_interrupted": "Interrupted (server restart)",
        "files": "Result files",
        "prepare": "Get",
        "plain": "💬 Rephrase naturally with an LLM",
        "plain_llm": "Rephrased by an LLM. Only numbers, names and some causal wording were checked automatically; verify relations (what went up or down, what each group is) against the basic summary above.",
        "plain_template": "The LLM text failed the check or no LLM is available, so only the basic summary above is shown.",
        "insight_provenance": "The values in this table are results of COPAL data analysis; use only values in the table. Methods:",
        "to_insight": "📄 Draft a paper from this result (COPAL Insight, first comparison)",
        "insight_busy": "COPAL Insight is drafting a paper. Press again after it finishes or is cancelled.",
        "log": "Run log",
        "memory_weak": "Per-job memory limits are unavailable on this machine; protection is weaker.",
        "err": "Error: {msg}",
    },
}

# API 오류 코드 → 사람이 읽을 문장
_ERRORS = {
    "ko": {
        "another_job_running": "다른 분석이 실행 중입니다. 끝난 뒤 다시 시작하세요.",
        "not_enough_memory": "남은 메모리가 부족합니다. LLM 질의가 끝난 뒤 다시 시도하세요.",
        "not_enough_disk": "디스크 공간이 부족합니다.",
        "outside_allowed_dirs": "허용된 폴더 밖의 파일입니다.",
        "file_not_found": "파일을 찾지 못했습니다.",
        "timeout": "시간 한도를 넘겨 중단했습니다.",
        "killed_memory_suspected": "메모리 한도를 넘겨 중단된 것으로 보입니다.",
        "server_restarted": "서버가 다시 시작되어 중단되었습니다.",
        "upload_quota": "올린 파일이 보관 한도를 넘었습니다. 오래된 작업을 지우거나 나중에 다시 시도하세요.",
        "input_not_found": "입력 파일을 찾지 못했습니다. 다시 올려 주세요.",
        "bad_input_id": "입력 정보가 올바르지 않습니다. 다시 올려 주세요.",
        "bad_params": "설정 값이 올바르지 않습니다.",
        "unknown_pipeline": "알 수 없는 분석 종류입니다.",
        "analysis_disabled": "이 설치에서는 데이터 분석을 쓸 수 없습니다.",
        "spawn_failed": "분석을 시작하지 못했습니다.",
        "sandbox_setup_failed": "분석 격리 환경을 준비하지 못했습니다. 실행 기록을 확인하세요.",
        "job_running": "실행 중인 작업은 지울 수 없습니다.",
        "job_not_found": "작업을 찾지 못했습니다.",
        "bad_token": "분석 서버 인증에 실패했습니다. 서버를 다시 시작하세요.",
        "no_example": "이 분석 종류에는 예제가 없습니다.",
        "exit": "분석이 오류로 끝났습니다 (코드 {code}). 실행 기록을 확인하세요.",
        "unreadable": "파일을 읽을 수 없습니다. CSV·TSV·Excel(xlsx) 표인지 확인하세요.",
        "too_few_columns": "열이 너무 적습니다. 첫 열은 유전자·단백질 ID, 나머지 열은 샘플별 값이어야 합니다.",
        "no_gene_column": "첫 열이 유전자 ID 가 아닙니다. 첫 열에 유전자 ID 를 두세요.",
        "too_few_samples": "샘플이 4개 미만입니다. 그룹마다 반복이 2개 이상 필요합니다.",
        "too_many_samples": "샘플이 너무 많습니다 (최대 200).",
        "normalized_values": "정규화된 값(FPKM·TPM·CPM·log 등)으로 보입니다. DEG 분석에는 raw count 가 필요합니다 — featureCounts·HTSeq·STAR 의 count 파일을 올려 주세요.",
        "missing_values": "빈 칸이 있습니다. count 표에는 빈 값이 없어야 합니다.",
        "negative_values": "음수가 있습니다. count·intensity 같은 원래 값은 0 이상이어야 합니다.",
        "log_scale": "값이 너무 작아 log 변환된 값으로 보입니다. 변환 전 raw count 를 올려 주세요.",
        "tpm_like": "샘플마다 합이 100만이라 TPM·CPM 으로 보입니다. raw count 파일을 올려 주세요.",
        "not_integer": "정수가 아닌 값이 있습니다. raw count 가 아니라면 분석할 수 없습니다. Salmon·RSEM 의 추정 count 라면 아래에 체크하세요.",
        "need_two_groups": "그룹이 2개 이상 필요합니다.",
        "need_replicates": "그룹마다 샘플이 2개 이상 필요합니다.",
        "no_comparison": "비교할 그룹을 고르세요.",
        "bad_comparison": "비교할 두 그룹을 다시 고르세요.",
        "bad_group_name": "그룹 이름은 영문·숫자로 시작하고 40자 이내여야 합니다 (영문·숫자·공백·_ . - 만).",
        "unknown_samples": "표에 없는 샘플이 설정에 있습니다.",
        "batch_incomplete": "batch 를 쓰려면 분석하는 모든 샘플에 batch 를 적어야 합니다.",
        "batch_single_level": "batch 가 하나뿐이면 보정할 수 없습니다.",
        "batch_confounded": "batch 와 그룹이 완전히 겹쳐 두 효과를 나눌 수 없습니다. batch 보정을 끄거나 batch 를 확인하세요.",
        "species_mismatch": "고른 종과 유전자 ID 의 종이 다릅니다.",
        "deseq2_failed": "DESeq2 분석 중 오류가 났습니다. 실행 기록을 확인하세요.",
        "no_intensity_columns": "MaxQuant 표에 Intensity·LFQ intensity 열이 없습니다.",
        "no_id_column": "첫 열이 단백질·유전자 ID 가 아닙니다. 첫 열에 ID 를 두세요.",
        "no_values": "측정된 값이 하나도 없습니다.",
        "too_few_proteins": "정리하고 나니 단백질이 50개 미만입니다. 표를 확인하세요.",
        "limma_failed": "limma 분석 중 오류가 났습니다. 실행 기록을 확인하세요.",
        "not_vcf": "VCF 파일이 아닙니다 (##fileformat=VCF 와 #CHROM 머리줄이 있어야 합니다).",
        "no_variants": "변이가 하나도 없습니다.",
        "unsupported_build": "GRCh37/hg19·GRCm38/mm10 은 아직 지원하지 않습니다. GRCh38·GRCm39 로 만든 VCF 를 올려 주세요.",
        "build_mismatch": "고른 참조 유전체와 파일이 맞지 않습니다 (헤더 정보나 염색체 위치가 다름).",
        "refdb_missing": "이 참조 유전체의 주석 데이터가 설치되지 않았습니다.",
        "ref_mismatch": "변이의 REF 염기가 참조 서열과 많이 다릅니다. 참조 유전체(빌드)가 틀렸을 수 있습니다.",
        "normalize_failed": "변이 정규화(bcftools) 중 오류가 났습니다. 실행 기록을 확인하세요.",
        "no_variants_after_filter": "거르고 나니 남은 변이가 없습니다 (FILTER 가 PASS 인 변이가 없거나 염색체 이름이 다름). 고급 설정에서 PASS 만 분석을 끄고 다시 해 보세요.",
        "snpeff_failed": "SnpEff 주석 중 오류가 났습니다. 실행 기록을 확인하세요.",
        "clinvar_failed": "ClinVar 대조 중 오류가 났습니다. 실행 기록을 확인하세요.",
        "query_failed": "주석 결과를 읽는 중 오류가 났습니다.",
        "gvcf_not_supported": "gVCF(참조 블록 <NON_REF> 포함)는 지원하지 않습니다. 변이만 뽑은 VCF(예: GATK GenotypeGVCFs 결과)를 올려 주세요.",
        "chrom_names_unrecognized": "염색체 이름을 알아볼 수 없습니다 (예: NC_000017.11). chr1 또는 1 형식의 VCF 를 올려 주세요.",
        "sort_failed": "VCF 정렬 중 오류가 났습니다. 실행 기록을 확인하세요.",
        "file_too_big": "파일이 커서({size}) 화면으로 받지 않습니다. 이 장비의 다음 위치에 있습니다: {path}",
        "unsupported_labeling": "SILAC·TMT 같은 표지 정량 표는 아직 지원하지 않습니다. label-free(LFQ) 결과를 올려 주세요.",
        "ambiguous_scale": "값의 척도를 판단할 수 없습니다 (비율·log10 등으로 보임). 원래 intensity 나 log2 intensity 를 올려 주세요.",
        "mixed_scales": "어떤 샘플은 log2 값이고 어떤 샘플은 원래 값입니다. 한 가지 척도로 맞춘 표를 올려 주세요.",
        "too_few_after_filter": "측정 비율 기준을 통과한 단백질이 10개 미만입니다. 고급 설정에서 기준을 낮추거나 결측이 적은 데이터를 쓰세요.",
        "non_numeric_sample": "숫자 사이에 글자가 섞인 샘플 열이 있습니다 (예: \"1,234\", \"#VALUE!\"). 해당 칸을 숫자로 고쳐 주세요.",
        "too_many_rows": "줄이 너무 많습니다 (최대 20만 줄). 유전자 단위 count 표인지 확인하세요.",
        "looks_normalized_small_sums": "샘플별 합이 너무 작아 추정 count 가 아니라 FPKM·TPM 같은 정규화 값으로 보입니다. raw count 를 올려 주세요.",
    },
    "en": {
        "another_job_running": "Another analysis is running. Start again when it finishes.",
        "not_enough_memory": "Not enough free memory. Try again after LLM queries finish.",
        "not_enough_disk": "Not enough disk space.",
        "outside_allowed_dirs": "The file is outside the allowed folders.",
        "file_not_found": "File not found.",
        "timeout": "Stopped: time limit exceeded.",
        "killed_memory_suspected": "Stopped: probably exceeded the memory limit.",
        "server_restarted": "Interrupted because the server restarted.",
        "upload_quota": "Uploaded files exceed the storage limit. Delete old jobs or try later.",
        "input_not_found": "Input file not found. Please upload it again.",
        "bad_input_id": "Invalid input. Please upload it again.",
        "bad_params": "Invalid settings.",
        "unknown_pipeline": "Unknown analysis type.",
        "analysis_disabled": "Data analysis is not available on this installation.",
        "spawn_failed": "Could not start the analysis.",
        "sandbox_setup_failed": "Could not prepare the isolated environment. See the run log.",
        "job_running": "A running job cannot be deleted.",
        "job_not_found": "Job not found.",
        "bad_token": "Authentication with the analysis server failed. Restart the server.",
        "no_example": "There is no example for this analysis type.",
        "exit": "The analysis ended with an error (code {code}). See the run log.",
        "unreadable": "The file could not be read. Check that it is a CSV, TSV or Excel (xlsx) table.",
        "too_few_columns": "Too few columns. The first column must be gene/protein IDs and the rest per-sample values.",
        "no_gene_column": "The first column is not gene IDs. Put gene IDs in the first column.",
        "too_few_samples": "Fewer than 4 samples. Each group needs at least 2 replicates.",
        "too_many_samples": "Too many samples (maximum 200).",
        "normalized_values": "These look like normalized values (FPKM, TPM, CPM, log...). DEG analysis needs raw counts — upload the count file from featureCounts, HTSeq or STAR.",
        "missing_values": "There are empty cells. A count table must not have missing values.",
        "negative_values": "There are negative values. Original values such as counts or intensities must be 0 or more.",
        "log_scale": "Values are too small; they look log-transformed. Upload the raw counts before transformation.",
        "tpm_like": "Each sample sums to one million, so these look like TPM/CPM. Upload raw counts.",
        "not_integer": "Some values are not integers, so these are not raw counts. If they are Salmon/RSEM estimated counts, tick the box below.",
        "need_two_groups": "At least two groups are needed.",
        "need_replicates": "Each group needs at least two samples.",
        "no_comparison": "Choose the groups to compare.",
        "bad_comparison": "Choose two different groups to compare.",
        "bad_group_name": "Group names must start with a letter or digit, up to 40 characters (letters, digits, space, _ . -).",
        "unknown_samples": "The settings mention samples that are not in the table.",
        "batch_incomplete": "To use batch, every analyzed sample needs a batch.",
        "batch_single_level": "Batch correction needs at least two batches.",
        "batch_confounded": "Batch and group overlap completely, so their effects cannot be separated. Turn off batch correction or check the batches.",
        "species_mismatch": "The chosen species does not match the gene IDs.",
        "deseq2_failed": "DESeq2 failed. See the run log.",
        "no_intensity_columns": "The MaxQuant table has no Intensity or LFQ intensity columns.",
        "no_id_column": "The first column is not protein/gene IDs. Put IDs in the first column.",
        "no_values": "There are no measured values.",
        "too_few_proteins": "Fewer than 50 proteins remain after cleaning. Check the table.",
        "limma_failed": "limma failed. See the run log.",
        "not_vcf": "Not a VCF file (needs ##fileformat=VCF and a #CHROM header line).",
        "no_variants": "There are no variants.",
        "unsupported_build": "GRCh37/hg19 and GRCm38/mm10 are not supported yet. Upload a VCF made on GRCh38 or GRCm39.",
        "build_mismatch": "The chosen reference genome does not match the file (header or chromosome positions differ).",
        "refdb_missing": "Annotation data for this reference genome is not installed.",
        "ref_mismatch": "Many REF bases differ from the reference sequence. The reference genome (build) may be wrong.",
        "normalize_failed": "Variant normalization (bcftools) failed. See the run log.",
        "no_variants_after_filter": "No variants remain after filtering (none with FILTER PASS, or chromosome names differ). Try turning off PASS-only in advanced settings.",
        "snpeff_failed": "SnpEff annotation failed. See the run log.",
        "clinvar_failed": "ClinVar matching failed. See the run log.",
        "query_failed": "Reading the annotation results failed.",
        "gvcf_not_supported": "gVCF (with <NON_REF> reference blocks) is not supported. Upload a variants-only VCF (e.g. GATK GenotypeGVCFs output).",
        "chrom_names_unrecognized": "Chromosome names are not recognized (e.g. NC_000017.11). Upload a VCF using chr1 or 1 style names.",
        "sort_failed": "Sorting the VCF failed. See the run log.",
        "file_too_big": "This file is large ({size}), so it is not served through the browser. It is on this machine at: {path}",
        "unsupported_labeling": "Labeled quantification (SILAC, TMT) is not supported yet. Upload label-free (LFQ) results.",
        "ambiguous_scale": "The value scale cannot be determined (looks like ratios or log10). Upload raw or log2 intensities.",
        "mixed_scales": "Some samples are log2 and others are raw values. Upload a table with one scale.",
        "too_few_after_filter": "Fewer than 10 proteins pass the valid-value filter. Lower it in advanced settings or use data with fewer missing values.",
        "non_numeric_sample": "Some sample columns mix text into numbers (e.g. \"1,234\", \"#VALUE!\"). Fix those cells to plain numbers.",
        "too_many_rows": "Too many rows (maximum 200,000). Check that this is a gene-level count table.",
        "looks_normalized_small_sums": "Per-sample sums are too small for estimated counts; these look like normalized values (FPKM/TPM). Upload raw counts.",
    },
}


def _lang() -> str:
    return st.session_state.get("ui_lang", "ko")


def _t(key: str, **kw) -> str:
    text = _I18N.get(_lang(), _I18N["ko"]).get(key, _I18N["ko"].get(key, key))
    return text.format(**kw) if kw else text


def _err_text(code: str | None) -> str:
    if not code:
        return ""
    table = _ERRORS.get(_lang(), _ERRORS["ko"])
    if code.startswith("exit_"):
        return table["exit"].format(code=code[5:])
    return table.get(code, code)


def _md_escape(text: str) -> str:
    """그룹·유전자 이름 같은 사용자 값이 markdown 으로 해석되지 않게."""
    return re.sub(r"([\\`*_{}\[\]()#+\-!|>~])", r"\\\1", text)


def _safe_api(*args, timeout: int = 30, **kw) -> Any:
    """화면 동작용 API 호출: 실패하면 문구를 보여 주고 None."""
    try:
        return _api(*args, timeout=timeout, **kw)
    except (requests.RequestException, RuntimeError) as e:
        st.error(_t("err", msg=e))
        return None


def _size(n: int | None) -> str:
    n = n or 0
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return str(n)


# ── API ───────────────────────────────────────────────────

def _api(method: str, path: str, json_body: dict | None = None, raw: bool = False, timeout: int = 30) -> Any:
    base = get_web_settings().api_base_url.rstrip("/")
    headers = {analysis_token.HEADER: analysis_token.read_token()}
    resp = requests.request(method, f"{base}/analysis{path}", json=json_body,
                            headers=headers, timeout=300 if raw else timeout)  # 파일 받기는 더 오래
    if raw:
        return resp
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail")
        except ValueError:
            detail = resp.text
        code = detail.get("code") if isinstance(detail, dict) else detail
        raise RuntimeError(_err_text(code) or str(code))
    return resp.json()


# ── 화면 ──────────────────────────────────────────────────

def render_mode_switch() -> str:
    """Builder 상단 모드 선택. 'code' | 'analysis'."""
    return st.radio(" ", ["code", "analysis"], horizontal=True, key="builder_mode_radio",
                    format_func=lambda k: _t(f"mode_{k}"), label_visibility="collapsed")


def render_analysis_view() -> None:
    st.caption(_t("intro"))
    try:
        status = _api("GET", "/status")
    except (requests.RequestException, RuntimeError):
        st.warning(f"{_t('disabled')} {_t('reason_api')}")
        return
    if not status.get("enabled"):
        reasons = " ".join(_t(f"reason_{r}") for r in status.get("reasons", []))
        st.warning(f"{_t('disabled')} {reasons}")
        _render_jobs()
        return
    if status.get("memory_guard") == "rlimit":
        st.caption(f"⚠️ {_t('memory_weak')}")

    st.session_state.an_labels = {k: (v["label_ko"] if _lang() == "ko" else v["label_en"])
                                  for k, v in status.get("pipelines", {}).items()}
    pipes = status.get("pipelines", {})
    st.markdown(f"#### {_t('step1')}")
    cols = st.columns(3)
    chosen = st.session_state.get("an_type")
    for col, (pipe, key) in zip(cols, (("rnaseq_deg", "type_rna"), ("protein_dep", "type_protein"),
                                       ("vcf_annotate", "type_vcf"))):
        if col.button(_t(key), width="stretch", key=f"an_type_{pipe}",
                      type="primary" if chosen == pipe else "secondary",
                      disabled=not pipes.get(pipe, {}).get("available", False)):
            st.session_state.an_type = chosen = pipe
    reasons = {pipes[p].get("reason") for p in ("rnaseq_deg", "protein_dep", "vcf_annotate")
               if p in pipes and not pipes[p].get("available")}
    for why in sorted(r for r in reasons if r):
        st.caption(_t(f"reason_{why}"))

    if chosen:
        st.markdown(f"#### {_t('step2')}")
        _render_input_picker()
        if st.session_state.get("an_input_id"):
            if chosen == "rnaseq_deg":
                from web.components import analysis_rna
                analysis_rna.render_setup(_safe_api, _err_text)
            elif chosen == "protein_dep":
                from web.components import analysis_protein
                analysis_protein.render_setup(_safe_api, _err_text)
            elif chosen == "vcf_annotate":
                from web.components import analysis_vcf
                analysis_vcf.render_setup(_safe_api, _err_text, pipes.get("vcf_annotate", {}).get("builds", []))

    with st.expander(_t("selftest")):
        if st.button(_t("start"), key="an_selftest"):
            body = {"pipeline": "selftest", "params": {"seconds": 5},
                    "input_id": st.session_state.get("an_input_id")}
            if _safe_api("POST", "/jobs", body) is not None:
                st.rerun()

    _render_jobs()


def _clear_input() -> None:
    for k in ("an_input_id", "an_input_label", "an_upload_key", "an_local_key"):
        st.session_state.pop(k, None)


def _render_input_picker() -> None:
    chosen = st.session_state.get("an_type")
    src = st.radio(" ", ["upload", "local", "example"], horizontal=True, key="an_src",
                   format_func=lambda k: _t(f"src_{k}"), label_visibility="collapsed")
    if st.session_state.get("an_src_prev") != (src, chosen):
        st.session_state.an_src_prev = (src, chosen)
        _clear_input()
        st.session_state.pop("an_example_for", None)
    if src == "example":
        st.caption(_t("example_note"))
        if st.session_state.get("an_example_for") != chosen:
            try:
                iid, name, size = inputs.save_example(chosen)
            except inputs.InputError as e:
                st.error(_err_text(str(e)))
                return
            st.session_state.an_input_id = iid
            st.session_state.an_input_label = (name, size)
            st.session_state.an_example_for = chosen
    elif src == "upload":
        up = st.file_uploader(_t("src_upload"), key="an_upload", label_visibility="collapsed")
        if up is None:
            if st.session_state.get("an_upload_key"):
                _clear_input()
        elif st.session_state.get("an_upload_key") != up.file_id:
            # 다시 실행될 때마다(출처를 바꿨다 돌아와도) 같은 파일을 또 저장하지 않게 file_id 로 기억한다
            saved = st.session_state.setdefault("an_upload_ids", {})
            if up.file_id not in saved:
                try:
                    saved[up.file_id] = inputs.save_upload(up.name, up.getvalue())
                except inputs.InputError as e:
                    st.error(_err_text(str(e)))
                    return
            st.session_state.an_input_id = saved[up.file_id]
            st.session_state.an_upload_key = up.file_id
            st.session_state.an_input_label = (up.name, up.size)
    else:
        try:
            files = _api("GET", "/inputs").get("files", [])
        except (requests.RequestException, RuntimeError) as e:
            st.error(_t("err", msg=e))
            return
        if not files:
            from analysis.config import get_analysis_settings
            dirs = ", ".join(str(d) for d in get_analysis_settings().input_dirs)
            st.info(_t("local_empty", dirs=dirs))
            return
        labels = [f"{f['rel']}  ({_size(f['size'])})" for f in files]
        idx = st.selectbox(_t("local_pick"), range(len(files)), format_func=lambda i: labels[i],
                           key="an_local_pick")
        chosen = files[idx]
        if st.session_state.get("an_local_key") != chosen["path"]:
            res = _safe_api("POST", "/inputs/link", {"path": chosen["path"]})
            if res:
                st.session_state.an_input_id = res["input_id"]
                st.session_state.an_local_key = chosen["path"]
                st.session_state.an_input_label = (chosen["rel"], chosen["size"])
    label = st.session_state.get("an_input_label")
    if st.session_state.get("an_input_id") and label:
        st.success(_t("input_ready", name=label[0], size=_size(label[1])))


def _render_jobs() -> None:
    try:
        jobs = _api("GET", "/jobs").get("jobs", [])
    except (requests.RequestException, RuntimeError) as e:
        st.markdown(f"#### {_t('jobs')}")
        st.error(_t("err", msg=e))
        return
    if any(j.get("state") == "running" for j in jobs):
        _jobs_live()
    else:
        _jobs_static(jobs)


@st.fragment(run_every=2.0)
def _jobs_live() -> None:
    """실행 중인 작업이 있을 때만 쓰는 갱신 영역. 모두 끝나면 화면 전체를 다시 그려 갱신을 멈춘다."""
    try:
        jobs = _api("GET", "/jobs").get("jobs", [])
    except (requests.RequestException, RuntimeError) as e:
        st.error(_t("err", msg=e))
        return
    if not any(j.get("state") == "running" for j in jobs):
        st.rerun()
    _jobs_body(jobs)


def _jobs_static(jobs: list[dict]) -> None:
    _jobs_body(jobs)


def _jobs_body(jobs: list[dict]) -> None:
    st.markdown(f"#### {_t('jobs')}")
    if not jobs:
        st.caption(_t("no_jobs"))
        return
    for j in jobs[:10]:
        _render_job(j)


_BROWSER_MAX = 200 * 1024 * 1024


def send_to_insight(table_tsv: bytes, name: str, methods: str, intent: str) -> None:
    """분석 결과 표를 COPAL Insight 로 넘긴다 (CSV 로 바꿔 Insight 입력 화면에 미리 올려 둔다).

    Insight 는 이 표를 해석·작문에 쓴다. 표의 수치가 COPAL 분석 결과라는 점과 분석 방법을
    분석 의도 칸에 적어 두어, 논문 초안의 Methods 가 그 방법을 근거로 쓰게 한다.
    """
    import io

    import pandas as pd
    if st.session_state.get("insight_status") in ("running", "plan_ready", "needs_clarification"):
        st.warning(_t("insight_busy"))  # 진행 중인 Insight 작업을 화면에서 잃지 않게
        return
    df = pd.read_csv(io.BytesIO(table_tsv), sep="\t", dtype=str, keep_default_na=False)
    csv = df.to_csv(index=False).encode("utf-8")
    text = f"{intent}\n\n" + _t("insight_provenance") + "\n" + methods
    from web.components.insight_progress import INSIGHT_STATE_KEYS
    for k in INSIGHT_STATE_KEYS:
        st.session_state.pop(k, None)
    st.session_state.insight_prefill = {"name": name, "bytes": csv, "intent": text}
    st.session_state.insight_analysis_intent = text
    st.switch_page("pages/3_📄_COPAL_Insight.py")


def _file_buttons(jid: str, files: list[str], fetch, sizes: dict | None = None) -> None:
    """개별 파일: 누른 파일만 받는다. 200MB 넘는 파일은 화면으로 받지 않고 장비 안 위치를 알려 준다
    (브라우저·Streamlit 메모리에 통째로 올라가기 때문)."""
    sizes = sizes or {}
    for name in files:
        c1, c2 = st.columns([4, 1])
        c1.write(f"{name}  ({_size(sizes[name])})" if name in sizes else name)
        if sizes.get(name, 0) > _BROWSER_MAX:
            from analysis.config import get_analysis_settings
            path = get_analysis_settings().jobs_dir / jid / "work" / "results" / name
            c1.caption(_t("file_too_big", size=_size(sizes[name]), path=path))
            continue
        if st.session_state.get(f"an_want_{jid}_{name}") or c2.button(_t("prepare"), key=f"an_prep_{jid}_{name}"):
            st.session_state[f"an_want_{jid}_{name}"] = True
            if (data := fetch(name)) is not None:
                c2.download_button("⬇", data, file_name=name, key=f"an_dl_{jid}_{name}")


def _render_job(j: dict) -> None:
    state = j.get("state", "")
    jid = j["id"]
    when = time.strftime("%m-%d %H:%M", time.localtime(j.get("created") or 0))
    icon = {"running": "⏳", "done": "✅", "failed": "❌", "cancelled": "⏹", "interrupted": "⚠️"}.get(state, "•")
    with st.container(border=True):
        top = st.columns([6, 1, 1])
        label = st.session_state.get("an_labels", {}).get(j.get("pipeline"), j.get("pipeline"))
        top[0].markdown(f"{icon} **{label}** · {when} · {_t('state_' + state)}")
        if state == "running":
            d = _safe_api("GET", f"/jobs/{jid}") or {}
            prog = d.get("progress") or {}
            st.progress(min(max(float(prog.get("frac") or 0), 0.0), 1.0),
                        text=str(prog.get("step") or ""))
            if top[1].button(_t("cancel"), key=f"an_cancel_{jid}"):
                _safe_api("POST", f"/jobs/{jid}/cancel", {})
                st.rerun()
            return
        if j.get("error"):
            st.caption(_err_text(j["error"]))
        if top[2].button(_t("delete"), key=f"an_del_{jid}"):
            if _safe_api("DELETE", f"/jobs/{jid}") is not None:
                if st.session_state.get("an_open_job") == jid:
                    st.session_state.pop("an_open_job", None)
                st.rerun()
        # 결과 파일은 사용자가 연 작업 하나만 받는다 (목록을 그릴 때마다 받지 않는다)
        if st.session_state.get("an_open_job") != jid:
            if top[1].button(_t("get_files"), key=f"an_open_{jid}"):
                st.session_state.an_open_job = jid
                st.rerun()
            return
        d = _safe_api("GET", f"/jobs/{jid}")
        if not d:
            return
        st.caption(_t("files"))
        # 받은 파일은 이 세션에 보관한다 — 다른 작업이 실행 중이면 이 영역이 2초마다 다시 그려진다
        cache = st.session_state.setdefault("an_file_cache", {})
        for k in [k for k in cache if k[0] != jid]:
            cache.pop(k)

        def fetch(name: str) -> bytes | None:
            if (jid, name) not in cache:
                r = _safe_api("GET", f"/jobs/{jid}/files/{name}", raw=True)
                if r is None or r.status_code != 200:
                    return None
                cache[(jid, name)] = r.content
            return cache[(jid, name)]

        files = d.get("files", [])
        if state == "done" and j.get("pipeline") != "selftest" and "summary.json" in files:
            # 기본 요약: 결과 표의 값으로 만든 고정 문장 (정확). LLM 풀어 쓰기는 원할 때만.
            from analysis import interpret
            basic = ""
            try:
                basic = interpret.template(j["pipeline"], json.loads(fetch("summary.json") or b"{}"), _lang())
            except (ValueError, KeyError, TypeError) as e:
                logger.warning(f"plain summary: {e}")
            if basic:  # 요약 파일을 못 읽으면 문장을 지어 보이지 않는다
                st.info(_md_escape(basic))
                pk = f"an_plain_{jid}_{_lang()}"
                if not st.session_state.get(pk) and st.button(_t("plain"), key=f"an_plain_btn_{jid}"):
                    with st.spinner("…"):
                        res = _safe_api("POST", f"/jobs/{jid}/summarize", {"lang": _lang()}, timeout=180)
                    if res:  # 실패는 저장하지 않는다 — 다시 누를 수 있게
                        st.session_state[pk] = res
                res = st.session_state.get(pk)
                if res:
                    if res.get("source") == "llm":
                        st.text(res["text"])  # LLM 출력은 markdown 으로 해석하지 않는다
                        st.caption(_t("plain_llm"))
                    else:
                        st.caption(_t("plain_template"))
        mods = {"rnaseq_deg": "analysis_rna", "protein_dep": "analysis_protein", "vcf_annotate": "analysis_vcf"}
        if j.get("pipeline") in mods and state == "done":
            import importlib
            importlib.import_module(f"web.components.{mods[j['pipeline']]}").render_result(jid, files, fetch)
            with st.expander(_t("files")):
                _file_buttons(jid, files, fetch, d.get("file_sizes"))
        else:
            _file_buttons(jid, files, fetch, d.get("file_sizes"))
        if d.get("log_tail"):
            with st.expander(_t("log")):
                st.code(d["log_tail"][-2000:], language="text")

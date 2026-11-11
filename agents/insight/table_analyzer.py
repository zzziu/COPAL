"""Table Analyzer - 업로드된 분석 결과 테이블의 구조/통계 요약 (순수 pandas, LLM 미사용).

hallucination 방지 설계의 일부: LLM 프롬프트에는 원본 데이터 전체가 아니라
이 모듈이 만든 스키마 요약(head_str + 통계)만 흘러간다.
"""
import zipfile
from pathlib import Path
from typing import Any, IO

import pandas as pd

from agents.base.fact_common import tr

MAX_FILE_BYTES = 50 * 1024 * 1024  # 50MB
# xlsx 는 XML 을 zip 으로 묶은 것이라 파일 크기만 보면 안 된다. 같은 셀을 반복한 1.3MB 파일이
# 300MB 로 풀리고, read_excel 은 풀린 크기의 약 2.6배 메모리를 API 프로세스 안에서 쓴다.
# 정상 표는 4~11배로 풀린다(2026-11-12 실측: 50MB 결과 표 196~232MB, 0 이 많은 count 행렬 11배).
# 50MB 정상 파일이 넘지 않는 선으로 잡았다 — 이 한도에서 읽기 메모리는 약 1.6GB 다.
MAX_EXCEL_UNZIPPED_BYTES = 600 * 1024 * 1024


class TableAnalysisError(Exception):
    """테이블 분석 실패 (호출자가 잡아 사용자에게 보여줄 수 있는 명시적 예외)."""


class TableTooLargeError(TableAnalysisError):
    """파일 크기가 50MB 한도를 초과."""


def _resolve_file_type(source: Any, file_type: str | None) -> str:
    """'csv' 또는 'excel' 반환. 명시적 file_type 우선, 없으면 경로 확장자로 추론."""
    if file_type:
        ft = file_type.lower().lstrip(".")
        return "excel" if ft in ("xlsx", "xls", "excel") else "csv"
    if isinstance(source, (str, Path)):
        ext = Path(source).suffix.lower().lstrip(".")
        return "excel" if ext in ("xlsx", "xls") else "csv"
    return "csv"  # 확장자 없는 버퍼는 CSV로 가정


def _check_size(source: Any) -> None:
    """로드 전에 크기를 확인, 초과 시 TableTooLargeError."""
    if isinstance(source, (str, Path)):
        try:
            size = Path(source).stat().st_size
        except OSError as exc:
            raise TableAnalysisError(f"파일을 읽을 수 없습니다: {exc}") from exc
    elif hasattr(source, "seek") and hasattr(source, "tell"):
        pos = source.tell()
        source.seek(0, 2)  # end
        size = source.tell()
        source.seek(pos)  # 원위치 복원
    else:
        return  # 크기를 알 수 없는 입력은 스킵 (pandas가 처리)

    if size > MAX_FILE_BYTES:
        mb = size / (1024 * 1024)
        raise TableTooLargeError(
            tr(f"파일 크기가 {mb:.1f}MB로 한도(50MB)를 초과합니다. "
               "더 작은 테이블로 분할하거나 필요한 컬럼만 남겨 업로드해 주세요.",
               f"The file is {mb:.1f} MB, over the 50 MB limit. Split the table or keep "
               "only the columns you need.")
        )


def _check_excel_expansion(source: Any) -> None:
    """xlsx(zip)의 풀린 크기 합계를 열기 전에 확인, 초과 시 TableTooLargeError.

    zip 목차의 크기만 읽고 내용은 풀지 않는다. zip 이 아니면(옛 .xls 등) 건너뛴다 —
    그런 형식은 압축이 없어 파일 크기 한도로 충분하고, 깨진 파일은 pandas 가 알린다.
    """
    pos = source.tell() if hasattr(source, "tell") else None
    try:
        if not zipfile.is_zipfile(source):
            return
        if pos is not None:
            source.seek(0)
        with zipfile.ZipFile(source) as z:
            unzipped = sum(i.file_size for i in z.infolist())
    except (OSError, zipfile.BadZipFile) as exc:
        raise TableAnalysisError(tr(f"Excel 파일을 읽을 수 없습니다: {exc}",
                                    f"Cannot read the Excel file: {exc}")) from exc
    finally:
        if pos is not None:
            source.seek(pos)
    if unzipped > MAX_EXCEL_UNZIPPED_BYTES:
        mb = unzipped / (1024 * 1024)
        raise TableTooLargeError(
            tr(f"Excel 파일이 풀면 {mb:,.0f}MB 로, 한도(600MB)를 넘습니다. "
               "CSV 로 저장해 올리거나 필요한 열만 남겨 주세요.",
               f"The Excel file expands to {mb:,.0f} MB, over the 600 MB limit. "
               "Save it as CSV or keep only the columns you need.")
        )


def _to_python_number(value: Any) -> float:
    """numpy 스칼라를 파이썬 float로 변환 (JSON 직렬화 안전)."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


def _summarize_dataframe(df: pd.DataFrame, group_column: str | None) -> dict:
    """파싱된 DataFrame에서 구조/통계 요약 dict를 만든다 (analyze_table의 본체)."""
    if df.shape[1] == 0:
        raise TableAnalysisError(tr("컬럼이 하나도 없습니다. 파일 형식을 확인해 주세요.",
                                    "The table has no columns. Check the file format."))
    if df.shape[0] == 0:
        raise TableAnalysisError(tr("데이터 행이 없습니다 (헤더만 존재).",
                                    "The table has no data rows (header only)."))

    columns = [str(c) for c in df.columns]

    if group_column is not None and group_column not in df.columns:
        raise TableAnalysisError(
            tr(f"group_column '{group_column}'이(가) 테이블에 없습니다. "
               f"사용 가능한 컬럼: {columns}",
               f"The group column '{group_column}' is not in the table. "
               f"Available columns: {columns}")
        )

    dtypes = {str(c): str(df[c].dtype) for c in df.columns}
    nan_counts = {str(c): int(df[c].isna().sum()) for c in df.columns}

    numeric_df = df.select_dtypes(include="number")
    if not numeric_df.empty:
        raw_describe = numeric_df.describe().to_dict()
        describe = {
            str(col): {str(stat): _to_python_number(v) for stat, v in stats.items()}
            for col, stats in raw_describe.items()
        }
    else:
        describe = {}

    group_value_counts: dict[str, int] | None = None
    if group_column is not None:
        counts = df[group_column].value_counts(dropna=False)
        group_value_counts = {str(k): int(v) for k, v in counts.items()}

    head_str = df.head(10).to_string()

    return {
        "n_rows": int(df.shape[0]),
        "n_cols": int(df.shape[1]),
        "columns": columns,
        "dtypes": dtypes,
        "describe": describe,
        "nan_counts": nan_counts,
        "group_column": group_column,
        "group_value_counts": group_value_counts,
        "head_str": head_str,
    }


def load_and_analyze(
    file_path_or_buffer: str | Path | IO,
    group_column: str | None = None,
    file_type: str | None = None,
) -> tuple[pd.DataFrame, dict]:
    """테이블을 로드해 (DataFrame, 요약 dict) 둘 다 반환한다.

    analyze_table()은 요약만 필요한 호출자용이고, 이 함수는 파싱된 DataFrame
    자체가 필요한 호출자용이다 (예: COPAL Insight가 실제 업로드 테이블을
    영속화해 Results_Agent의 실제 분석에 쓰기 위해).

    Args/Returns/Raises: analyze_table()과 동일 (반환값이 (df, summary) 튜플인 점만 다름).
    """
    _check_size(file_path_or_buffer)
    kind = _resolve_file_type(file_path_or_buffer, file_type)
    if kind == "excel":
        _check_excel_expansion(file_path_or_buffer)

    try:
        if kind == "excel":
            df = pd.read_excel(file_path_or_buffer)
        else:
            df = pd.read_csv(file_path_or_buffer)
    except pd.errors.EmptyDataError as exc:
        raise TableAnalysisError(tr("빈 파일이거나 파싱할 데이터가 없습니다.",
                                    "The file is empty or has no parsable data.")) from exc
    except Exception as exc:
        raise TableAnalysisError(tr(f"테이블을 읽는 데 실패했습니다: {exc}",
                                    f"Failed to read the table: {exc}")) from exc

    summary = _summarize_dataframe(df, group_column)
    return df, summary


def analyze_table(
    file_path_or_buffer: str | Path | IO,
    group_column: str | None = None,
    file_type: str | None = None,
) -> dict:
    """분석 결과 테이블을 로드해 구조/통계 요약 dict를 반환한다.

    Args:
        file_path_or_buffer: CSV/Excel 파일 경로 또는 파일 유사 버퍼(BytesIO 등).
        group_column: 지정 시 해당 컬럼의 그룹값별 행 수를 요약에 포함.
        file_type: "csv"/"excel"/"xlsx"/"xls" — 확장자로 추론 불가한 버퍼용 명시 인자.

    Returns:
        {
            "n_rows", "n_cols", "columns", "dtypes", "describe", "nan_counts",
            "group_column", "group_value_counts", "head_str"
        }

    Raises:
        TableTooLargeError: 50MB 초과.
        TableAnalysisError: 읽기 실패, 빈 파일, 컬럼 0개, group_column 부재 등.
    """
    _, summary = load_and_analyze(file_path_or_buffer, group_column, file_type)
    return summary

"""Harness for COPAL Insight 업로드 한도 — xlsx 압축 폭탄이 API 프로세스 메모리를 채우던 문제.

  1. 정상 xlsx(경로·버퍼 모두)는 그대로 읽힌다
  2. 풀린 크기가 한도를 넘는 xlsx 는 내용을 풀기 전에 거부된다(TableTooLargeError, 한국어·영어)
  3. 검사 뒤 버퍼 위치는 원래대로 돌아간다
  4. CSV 는 이 검사를 거치지 않는다
  5. zip 머리만 있고 깨진 xlsx 는 분석 오류로 알린다

폭탄 파일을 빨리 만들도록 한도를 작게 바꿔 시험한다. LLM·네트워크 불필요.

Run:
    ./env/bin/python tests/test_insight_upload_limits.py
"""
import io
import sys
import tempfile
import time
import unittest.mock as mock
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from agents.insight import table_analyzer as ta  # noqa: E402

_ROW = "<row>" + "<c><v>1</v></c>" * 20 + "</row>"


def _normal_xlsx() -> bytes:
    buf = io.BytesIO()
    pd.DataFrame({"gene": [f"G{i}" for i in range(200)],
                  "log2FC": [(i % 7) - 3.0 for i in range(200)],
                  "padj": [0.001 * (i % 50) for i in range(200)]}).to_excel(buf, index=False)
    return buf.getvalue()


def _bomb_xlsx(unzipped_mb: int) -> bytes:
    """같은 셀만 반복한 시트 — 압축률이 수백 배다."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        with z.open("xl/worksheets/sheet1.xml", "w", force_zip64=True) as w:
            chunk, total = (_ROW * 1000).encode(), 0
            while total < unzipped_mb * 2**20:
                w.write(chunk)
                total += len(chunk)
    return buf.getvalue()


def test_normal_xlsx_buffer_ok() -> tuple[bool, str]:
    df, summary = ta.load_and_analyze(io.BytesIO(_normal_xlsx()), None, ".xlsx")
    return len(df) == 200 and summary.get("n_rows") == 200, f"rows={len(df)}"


def test_normal_xlsx_path_ok() -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile(suffix=".xlsx") as f:
        f.write(_normal_xlsx())
        f.flush()
        df, _ = ta.load_and_analyze(f.name)
    return len(df) == 200, f"rows={len(df)}"


def test_bomb_rejected_before_parsing() -> tuple[bool, str]:
    data = _bomb_xlsx(8)
    with mock.patch.object(ta, "MAX_EXCEL_UNZIPPED_BYTES", 4 * 2**20), \
         mock.patch.object(pd, "read_excel", side_effect=AssertionError("parsed")):
        t = time.time()
        try:
            ta.load_and_analyze(io.BytesIO(data), None, ".xlsx")
        except ta.TableTooLargeError as e:
            msg = str(e)
            ok = "600MB" in msg and "600 MB" in msg and time.time() - t < 2
            return ok, f"file={len(data)//1024}KB rejected in {time.time()-t:.2f}s"
        except AssertionError:
            return False, "read_excel was called"
    return False, "not rejected"


def test_buffer_position_restored() -> tuple[bool, str]:
    buf = io.BytesIO(_normal_xlsx())
    buf.seek(7)
    ta._check_excel_expansion(buf)
    return buf.tell() == 7, f"pos={buf.tell()}"


def test_csv_not_checked() -> tuple[bool, str]:
    with mock.patch.object(ta, "_check_excel_expansion", side_effect=AssertionError("checked")):
        df, _ = ta.load_and_analyze(io.BytesIO(b"a,b\n1,2\n3,4\n"), None, ".csv")
    return len(df) == 2, f"rows={len(df)}"


def test_corrupt_xlsx_reported() -> tuple[bool, str]:
    data = bytearray(_normal_xlsx())
    data[-30:] = b"\0" * 30  # zip 끝 목차를 깨뜨린다
    try:
        ta.load_and_analyze(io.BytesIO(bytes(data)), None, ".xlsx")
    except ta.TableTooLargeError:
        return False, "reported as too large"
    except ta.TableAnalysisError as e:
        return True, str(e)[:60]
    return False, "accepted"


def main() -> int:
    tests = [test_normal_xlsx_buffer_ok, test_normal_xlsx_path_ok, test_bomb_rejected_before_parsing,
             test_buffer_position_restored, test_csv_not_checked, test_corrupt_xlsx_reported]
    passed = 0
    print("=" * 70)
    print("Insight upload limits")
    print("=" * 70)
    for fn in tests:
        try:
            ok, msg = fn()
        except Exception as e:  # 테스트 자체가 터져도 나머지는 돈다
            ok, msg = False, f"{type(e).__name__}: {e}"
        passed += ok
        print(f"  {'✓' if ok else '✗'} {fn.__name__}: {msg}")
    print("=" * 70)
    print(f"OVERALL: {passed}/{len(tests)}")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())

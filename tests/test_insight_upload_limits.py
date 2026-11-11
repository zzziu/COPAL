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

from agents.base.llm_client import reset_response_lang, set_response_lang  # noqa: E402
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
    """풀린 크기 한도를 파싱 전에 적용하고, 문구가 사용자 언어로 나오는지.

    2026-12-21: 문구를 한 문장 안의 KO+EN 에서 tr() 언어 분기로 바꿨다.
    그래서 한 번에 한 언어만 나온다 — 언어별로 따로 확인한다.
    """
    data = _bomb_xlsx(8)
    for lang, want, avoid in (("ko", "600MB", "600 MB"), ("en", "600 MB", "600MB")):
        token = set_response_lang(lang)
        try:
            with mock.patch.object(ta, "MAX_EXCEL_UNZIPPED_BYTES", 4 * 2**20), \
                 mock.patch.object(pd, "read_excel", side_effect=AssertionError("parsed")):
                t = time.time()
                try:
                    ta.load_and_analyze(io.BytesIO(data), None, ".xlsx")
                except ta.TableTooLargeError as e:
                    msg = str(e)
                    if want not in msg or avoid in msg or time.time() - t >= 2:
                        return False, f"{lang}: {msg[:70]}"
                except AssertionError:
                    return False, f"{lang}: read_excel was called"
                else:
                    return False, f"{lang}: not rejected"
        finally:
            reset_response_lang(token)
    return True, f"file={len(data)//1024}KB rejected in both languages before parsing"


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


def test_accepted_formats_are_readable() -> tuple[bool, str]:
    """업로드 창이 받는 확장자는 서버가 실제로 읽을 수 있어야 한다(.xls 는 읽개가 없어 뺐다)."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "web/components/insight_form.py").read_text(encoding="utf-8")
    m = re.search(r"type=\[([^\]]*)\]", src)
    if not m:
        return False, "upload type list not found"
    exts = re.findall(r'"(\w+)"', m.group(1))
    if not exts or "xls" in exts:
        return False, f"accepted: {exts}"
    frame = pd.DataFrame({"gene": ["A", "B"], "padj": [0.01, 0.5]})
    for ext in exts:
        buf = io.BytesIO()
        if ext == "csv":
            buf.write(frame.to_csv(index=False).encode())
        else:
            frame.to_excel(buf, index=False)
        buf.seek(0)
        df, _ = ta.load_and_analyze(buf, None, "." + ext)
        if df.shape != (2, 2):
            return False, f"{ext}: {df.shape}"
    return True, ", ".join(exts)


def test_widget_limit_matches_server() -> tuple[bool, str]:
    """업로드 창의 한도(화면 표시)와 서버 검사 한도가 같아야 한다."""
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "web/components/insight_form.py").read_text(encoding="utf-8")
    m = re.search(r"^_MAX_UPLOAD_BYTES = (.+)$", src, flags=re.M)
    if not m or "max_upload_size=_MAX_UPLOAD_BYTES // (1024 * 1024)" not in src:
        return False, "widget limit is not tied to _MAX_UPLOAD_BYTES"
    ui = eval(m.group(1), {"__builtins__": {}})
    mb = ui // 2**20
    ok = ui == ta.MAX_FILE_BYTES and f"≤{mb}MB" in src
    return ok, f"widget {mb}MB, server {ta.MAX_FILE_BYTES // 2**20}MB"


def test_old_uploads_are_swept() -> tuple[bool, str]:
    """기준보다 오래된 표만 지워지고, 훑는 간격을 더해도 24시간을 넘지 않는다."""
    import os
    import time
    from pathlib import Path
    from gateway.routers import insight
    if (insight.UPLOAD_MAX_AGE_HOURS * 3600 + insight.UPLOAD_SWEEP_SECONDS) > 24 * 3600:
        return False, "max age + sweep interval exceeds 24 h"
    with tempfile.TemporaryDirectory() as d:
        old, fresh, other = Path(d) / "old.csv", Path(d) / "fresh.csv", Path(d) / "keep.txt"
        for f in (old, fresh, other):
            f.write_text("a,b\n1,2\n")
        now = time.time()
        os.utime(old, (now, now - (insight.UPLOAD_MAX_AGE_HOURS * 3600 + 60)))
        os.utime(other, (now, now - 10 * 24 * 3600))
        os.utime(fresh, (now, now - (insight.UPLOAD_MAX_AGE_HOURS * 3600 - 600)))
        with mock.patch.object(insight, "_INSIGHT_UPLOADS_DIR", Path(d)):
            removed = insight._cleanup_old_uploads()
        left = sorted(p.name for p in Path(d).iterdir())
    return removed == 1 and left == ["fresh.csv", "keep.txt"], f"removed={removed}, left={left}"


def test_sweep_runs_without_an_upload() -> tuple[bool, str]:
    """업로드가 없어도 훑는다 — 시작하자마자 한 번, 그 뒤 주기마다."""
    import asyncio
    from gateway.routers import insight
    calls = []

    async def run() -> None:
        with mock.patch.object(insight, "_cleanup_old_uploads", side_effect=lambda: calls.append(1) or 0), \
             mock.patch.object(insight, "UPLOAD_SWEEP_SECONDS", 0.01):
            task = asyncio.create_task(insight.sweep_uploads_forever())
            await asyncio.sleep(0.2)
            task.cancel()

    asyncio.run(run())
    src = (Path(__file__).resolve().parents[1] / "gateway/main.py").read_text(encoding="utf-8")
    started = "asyncio.create_task(sweep_uploads_forever())" in src
    return len(calls) >= 3 and started, f"sweeps={len(calls)}, started_in_lifespan={started}"


def main() -> int:
    tests = [test_normal_xlsx_buffer_ok, test_normal_xlsx_path_ok, test_bomb_rejected_before_parsing,
             test_buffer_position_restored, test_csv_not_checked, test_corrupt_xlsx_reported,
             test_accepted_formats_are_readable, test_widget_limit_matches_server,
             test_old_uploads_are_swept, test_sweep_runs_without_an_upload]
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

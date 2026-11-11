#!/usr/bin/env python
"""Notion 으로 못 간 피드백을 다시 보낸다.

data/feedback/feedback.jsonl 에서 notion_synced=false 인 줄만 골라 보낸다.
보내기 전에 같은 ID 행이 Notion 에 이미 있는지 확인하므로 여러 번 돌려도
중복이 생기지 않는다(보낸 뒤 파일 표시만 실패한 경우를 위해서다).

사용법:
    ./env/bin/python scripts/feedback_sync.py          # 미전송분 전송
    ./env/bin/python scripts/feedback_sync.py --dry    # 몇 건인지만 본다
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from gateway import feedback_store, notion_feedback  # noqa: E402


async def main(dry: bool) -> int:
    todo = feedback_store.pending()
    print(f"미전송 {len(todo)}건")
    if dry or not todo:
        return 0
    if not notion_feedback.configured():
        print("NOTION_TOKEN / NOTION_FEEDBACK_PARENT(또는 _DB) 가 .env 에 없다", file=sys.stderr)
        return 2
    done: set[str] = set()
    sent = skipped = failed = 0
    async with httpx.AsyncClient() as client:
        for rec in todo:
            try:
                if await notion_feedback.send(rec, client=client, check_duplicate=True):
                    sent += 1
                else:
                    skipped += 1   # Notion 에는 이미 있고 파일 표시만 빠졌던 것
                done.add(rec["id"])
            except notion_feedback.NotionError as e:
                failed += 1
                print(f"  실패 {rec['id'][:8]}: {e}", file=sys.stderr)
    feedback_store.mark_synced(done)
    print(f"전송 {sent}건, 이미 있음 {skipped}건, 실패 {failed}건")
    return 1 if failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().dry)))

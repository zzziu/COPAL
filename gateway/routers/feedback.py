"""랜딩 피드백 접수 — POST /feedback (밖에서는 nginx 의 /api/feedback).

게이트웨이에서 바깥에 열린 경로는 이것 하나다. 그래서 여기서 받는 값은
모두 길이·형식을 막고, 실패해도 다른 기능에 닿지 않게 한다.
  - 속도 제한과 본문 크기 상한은 nginx 가 맡는다 (deploy/config/nginx.conf.in)
  - 숨김 칸(website)이 채워지면 봇으로 보고 저장하지 않는다
  - 파일에 먼저 쓰고 응답한 뒤 Notion 은 백그라운드로 보낸다. Notion 이
    실패해도 사용자는 접수 완료를 받고, 줄은 notion_synced=false 로 남는다
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, field_validator

from gateway import feedback_store, notion_feedback

router = APIRouter(prefix="/feedback", tags=["Feedback"])

MAX_MESSAGE = 2000


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: str = Field(..., max_length=MAX_MESSAGE)
    lang: Literal["ko", "en"] = "ko"
    page: str = Field("landing", pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    website: str = Field("", max_length=200)   # 숨김 칸 — 사람은 비워 둔다

    @field_validator("message")
    @classmethod
    def _strip_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("message is empty")
        return v


async def _push(rec: dict) -> None:
    if not notion_feedback.configured():
        return
    try:
        await notion_feedback.send(rec)
        feedback_store.mark_synced({rec["id"]})
    except notion_feedback.NotionError as e:
        logger.warning(f"feedback {rec['id'][:8]} Notion 전송 실패 (파일에 남김): {e}")
    except Exception as e:  # 백그라운드라 여기서 막지 않으면 조용히 사라진다
        logger.exception(f"feedback {rec['id'][:8]} Notion 전송 중 예외: {e}")


@router.post("")
async def submit_feedback(body: FeedbackIn, tasks: BackgroundTasks) -> dict:
    if body.website:
        raise HTTPException(status_code=400, detail="rejected")
    rec = feedback_store.make_record(body.message, body.lang, body.page)
    try:
        feedback_store.append(rec)
    except OSError as e:
        logger.error(f"feedback 저장 실패: {e}")
        raise HTTPException(status_code=503, detail="storage unavailable")
    tasks.add_task(_push, rec)
    return {"ok": True}

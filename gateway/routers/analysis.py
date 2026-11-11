"""데이터 분석 API (local 설치 전용).

- global 모드에서는 main.py 가 이 라우터를 등록하지 않는다. 등록돼 있더라도 모든 요청을 403 으로 막는다.
- 모든 요청은 X-COPAL-Token 이 필요하다(analysis/token.py).
- POST 는 application/json 만 받는다 — 브라우저의 단순 교차 출처 요청(form)을 막는다.
- 핸들러는 모두 동기 함수다. 파일 탐색·프로세스 시작·종료 대기가 있어 FastAPI 가 threadpool 에서 돌린다
  (async 로 두면 그동안 LLM 세션까지 이벤트 루프 전체가 멈춘다).
- 경로를 받지 않는다. 입력은 input_id(uuid), 결과 파일은 이름(basename)만 받는다.
  예외는 /inputs/link 하나로, 받은 경로를 허용 폴더 안인지 확인한 뒤 id 로 바꾼다.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
import os
import re
from urllib.parse import quote

from fastapi.responses import StreamingResponse
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from analysis import inputs, runner
from analysis import token as tok

router = APIRouter(prefix="/analysis", tags=["Analysis"])


def _guard(request: Request, x_copal_token: str | None = Header(default=None)) -> None:
    from config.settings import is_global_mode
    if is_global_mode():
        raise HTTPException(403, "analysis_disabled_in_global_mode")
    if not tok.check(x_copal_token):
        raise HTTPException(403, "bad_token")
    if request.method == "POST":
        ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise HTTPException(415, "json_only")


guarded = [Depends(_guard)]


def _err(e: runner.JobError) -> HTTPException:
    return HTTPException(e.status, {"code": e.code, "detail": e.detail})


class JobIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,39}$")
    input_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    params: dict[str, Any] = Field(default_factory=dict)


class InspectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,39}$")
    input_id: str = Field(..., pattern=r"^[0-9a-f]{32}$")
    expected_counts: bool = False


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., max_length=4096)


@router.get("/status", dependencies=guarded, summary="사용 가능 여부와 이유")
def status() -> dict:
    return runner.availability()


@router.get("/inputs", dependencies=guarded, summary="허용 폴더 안 파일 목록")
def list_inputs() -> dict:
    return {"files": inputs.list_local()}


@router.post("/inputs/link", dependencies=guarded, summary="허용 폴더 안 파일을 입력으로 등록")
def link_input(body: LinkIn) -> dict:
    try:
        return {"input_id": inputs.link_local(body.path)}
    except inputs.InputError as e:
        raise HTTPException(400, {"code": str(e)}) from e


@router.post("/inspect", dependencies=guarded, summary="입력 판정 (실행 없음)")
def inspect_input(body: InspectIn) -> dict:
    try:
        path, _meta = inputs.resolve(body.input_id)
    except inputs.InputError as e:
        raise HTTPException(400, {"code": str(e)}) from e
    if body.pipeline == "rnaseq_deg":
        from analysis.pipelines.rnaseq import detect
        return detect.inspect(path, expected_counts=body.expected_counts)
    if body.pipeline == "protein_dep":
        from analysis.pipelines.protein import detect as pdetect
        return pdetect.inspect(path)
    if body.pipeline == "vcf_annotate":
        from analysis.pipelines.vcf import detect as vdetect
        return vdetect.inspect(path)
    raise HTTPException(400, {"code": "unknown_pipeline"})


@router.post("/jobs", dependencies=guarded, summary="분석 시작")
def start_job(body: JobIn) -> dict:
    try:
        job_id = runner.get_runner().start(body.pipeline, body.input_id, body.params)
    except runner.JobError as e:
        raise _err(e) from e
    return {"job_id": job_id}


@router.get("/jobs", dependencies=guarded, summary="작업 목록")
def jobs() -> dict:
    return {"jobs": [{k: v for k, v in j.items() if k not in ("pid", "pgid", "start_ticks")}
                     for j in runner.list_jobs()]}


@router.get("/jobs/{job_id}", dependencies=guarded, summary="작업 상태·진행률·로그")
def job(job_id: str) -> dict:
    try:
        return runner.job_detail(job_id)
    except runner.JobError as e:
        raise _err(e) from e


@router.get("/jobs/{job_id}/files/{name}", dependencies=guarded, summary="결과 파일")
def job_file(job_id: str, name: str):
    try:
        fd = runner.open_result(job_id, name)
    except runner.JobError as e:
        raise _err(e) from e
    size = os.fstat(fd).st_size
    f = os.fdopen(fd, "rb")

    def chunks():
        with f:
            while data := f.read(1 << 20):
                yield data

    return StreamingResponse(chunks(), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "Content-Length": str(size)})


class SummarizeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lang: str = Field("ko", pattern=r"^(ko|en)$")


@router.post("/jobs/{job_id}/summarize", dependencies=guarded, summary="쉬운 말 요약 (LLM + 사후 검사)")
async def summarize(job_id: str, body: SummarizeIn) -> dict:
    import asyncio
    import json as _json

    from analysis import interpret
    try:
        st = runner.read_status(job_id)
        if st.get("state") != "done":
            raise runner.JobError("job_not_done", 409)
        if st.get("pipeline") not in ("rnaseq_deg", "protein_dep", "vcf_annotate"):
            raise runner.JobError("unknown_pipeline", 400)
        fd = await asyncio.to_thread(runner.open_result, job_id, "summary.json")
    except runner.JobError as e:
        raise _err(e) from e
    with os.fdopen(fd, "rb") as f:
        sm = _json.loads(f.read())
    from agents.base.llm_client import OllamaClient
    from config.settings import get_settings
    model = get_settings().llm_model_balanced
    # 캐시는 runner 쪽 폴더(작업이 쓸 수 없다)에, 모델·검사기 판마다 따로. LLM 문장이 검사를 통과했을 때만 남긴다
    # — LLM 이 잠시 내려가 고정 문장이 나온 결과를 굳히지 않게.
    tag = re.sub(r"[^A-Za-z0-9._-]", "_", model)
    cache = runner._job_dir(job_id) / f"plain_summary_{body.lang}_{tag}_v{interpret.CHECKER_VERSION}.json"
    if cache.is_file():
        try:
            return _json.loads(cache.read_text(encoding="utf-8"))
        except ValueError:
            logger.warning(f"analysis summary cache unreadable: {cache.name}")
    llm = OllamaClient()
    try:
        out = await interpret.summarize(llm, model, st["pipeline"], sm, body.lang)
    finally:
        await llm.close()
    if out.get("source") == "llm":
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(_json.dumps(out, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, cache)
    return out


@router.post("/jobs/{job_id}/cancel", dependencies=guarded, summary="취소")
def cancel(job_id: str) -> dict:
    try:
        st = runner.get_runner().cancel(job_id)
    except runner.JobError as e:
        raise _err(e) from e
    return {"state": st.get("state")}


@router.delete("/jobs/{job_id}", dependencies=guarded, summary="끝난 작업 삭제")
def delete(job_id: str) -> dict:
    try:
        runner.delete_job(job_id)
    except runner.JobError as e:
        raise _err(e) from e
    return {"deleted": job_id}

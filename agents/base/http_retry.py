"""외부 DB 호출 공통 처리 — 요청 간격 제한 + 일시적 실패 재시도

PubMed, UniProt, STRING, AlphaFold 는 가끔 요청 한도 초과(429), 서버 오류(5xx),
시간 초과, 연결 실패를 낸다. 예전에는 클라이언트가 이걸 잡아 빈 목록을
돌려줬고, 에이전트는 그걸 "검색 결과 0건"으로 보고했다(2차 점검 ①).

- 일시적 실패는 몇 초 쉬었다 다시 보낸다 (RETRY_DELAYS).
- 그래도 실패하면 ExternalServiceError 를 던진다. 빈 결과로 바꾸지 않는다.
- 429/5xx 가 아닌 4xx(잘못된 검색어, 없는 ID 등)는 재시도하지 않고 응답을
  그대로 돌려준다 — 기존처럼 호출한 쪽이 판단한다.
"""
import asyncio
import time

import httpx
from loguru import logger

from .exceptions import ExternalServiceError

# 재시도 전 대기(초). 길이가 곧 재시도 횟수다.
RETRY_DELAYS: tuple[float, ...] = (1.0, 3.0)
# 서버가 Retry-After 로 더 길게 기다리라고 해도 이 이상은 기다리지 않는다.
MAX_RETRY_AFTER = 10.0


class RateLimiter:
    """초당 요청 수 제한. 같은 인스턴스를 쓰는 요청은 순서대로 간격을 두고 나간다.

    asyncio 는 한 스레드에서 돌기 때문에 슬롯 예약(_reserve)은 중간에 끊기지
    않는다 — 락 없이도 두 요청이 같은 슬롯을 받지 않는다.
    """

    def __init__(self, per_second: float):
        self.interval = 1.0 / per_second
        self._next = 0.0

    def _reserve(self) -> float:
        now = time.monotonic()
        slot = max(now, self._next)
        self._next = slot + self.interval
        return slot - now

    async def wait(self) -> None:
        delay = self._reserve()
        if delay > 0:
            await asyncio.sleep(delay)


def _retry_after(response: httpx.Response) -> float:
    try:
        return min(float(response.headers.get("Retry-After", 0)), MAX_RETRY_AFTER)
    except ValueError:
        return 0.0


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    service: str,
    limiter: RateLimiter | None = None,
    **kwargs,
) -> httpx.Response:
    """요청을 보내고, 일시적 실패면 재시도한다. 끝내 실패하면 ExternalServiceError."""
    attempts = len(RETRY_DELAYS) + 1
    for attempt in range(attempts):
        if limiter is not None:
            await limiter.wait()

        wait = 0.0
        try:
            response = await client.request(method, url, **kwargs)
        except httpx.TimeoutException:
            reason = "시간 초과"
        except httpx.TransportError:
            reason = "연결 실패"
        else:
            if response.status_code == 429:
                reason = "요청 한도 초과(429)"
                wait = _retry_after(response)
            elif response.status_code >= 500:
                reason = f"서버 오류(HTTP {response.status_code})"
            else:
                return response

        if attempt + 1 < attempts:
            delay = max(RETRY_DELAYS[attempt], wait)
            logger.warning(
                f"{service} {reason} — {delay:.0f}초 후 재시도 "
                f"({attempt + 1}/{attempts - 1})"
            )
            await asyncio.sleep(delay)

    logger.error(f"{service} {reason} — 재시도 {attempts - 1}회 후에도 실패")
    raise ExternalServiceError(service, reason, url=url)


# NCBI E-utilities 요청 간격. 문헌 검색(PubMed)과 Cloning 의 염기서열 조회(nuccore)가
# 같은 NCBI 한도(키 있으면 초당 10회, 없으면 3회)를 나눠 쓰므로 하나를 공유한다.
NCBI_LIMITERS = {True: RateLimiter(8), False: RateLimiter(2.5)}

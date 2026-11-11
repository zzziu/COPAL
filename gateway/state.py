"""Session State Management with Redis (with in-memory fallback)"""
import asyncio
import json
import time
from datetime import datetime
from typing import Any

import redis.asyncio as redis
from loguru import logger
from pydantic import BaseModel, Field

from config.settings import get_settings


# In-memory storage (Redis fallback)
_memory_sessions: dict[str, str] = {}

# Active jobs counter — directly measures concurrent in-flight workflows.
# Incremented when /query starts processing, decremented on terminal status
# (completed/partial/failed) via try/finally to prevent leaks.
_active_jobs: int = 0
_active_jobs_lock = asyncio.Lock()
_memory_events: dict[str, list[str]] = {}
_memory_ttls: dict[str, float] = {}  # key -> expiry timestamp
_memory_lock = asyncio.Lock()


class SessionEvent(BaseModel):
    """세션 이벤트 모델"""

    session_id: str = Field(..., description="세션 ID")
    event_type: str = Field(..., description="이벤트 타입")
    agent_name: str | None = Field(None, description="에이전트 이름")
    data: dict[str, Any] = Field(default_factory=dict, description="이벤트 데이터")
    timestamp: float = Field(default_factory=lambda: datetime.now().timestamp(), description="타임스탬프")


class SessionState(BaseModel):
    """세션 상태 모델"""

    session_id: str = Field(..., description="세션 ID")
    user_query: str = Field("", description="사용자 질문")
    current_story: str | None = Field(None, description="현재 실행 중인 Story ID")
    current_step: int = Field(0, description="현재 스텝 인덱스")
    total_steps: int = Field(0, description="전체 스텝 수")
    status: str = Field("idle", description="세션 상태 (idle, pending, running, plan_ready, completed, error)")
    plan: dict[str, Any] = Field(default_factory=dict, description="매칭된 플랜 (승인 대기용)")
    current_agent: str | None = Field(None, description="현재 실행 중인 에이전트")
    agent_results: dict[str, Any] = Field(
        default_factory=dict, description="에이전트별 실행 결과"
    )
    metadata: dict[str, Any] = Field(default_factory=dict, description="추가 메타데이터")
    created_at: datetime = Field(default_factory=datetime.now, description="생성 시각")
    updated_at: datetime = Field(default_factory=datetime.now, description="수정 시각")

    def model_dump_json_str(self) -> str:
        """JSON 문자열로 직렬화 (datetime 처리)"""
        return self.model_dump_json()


class SessionStateManager:
    """Redis 기반 세션 상태 관리자 (in-memory fallback 지원)"""

    KEY_PREFIX = "kribb:session:state:"
    EVENT_PREFIX = "kribb:session:events:"
    DEFAULT_TTL = 7200  # 2시간 (긴 피드백 세션 대응)
    MAX_EVENTS = 500  # 세션당 최대 이벤트 수 (8에이전트 워크플로우 대응)

    def __init__(
        self,
        redis_url: str | None = None,
        ttl: int | None = None,
    ):
        """
        세션 상태 관리자 초기화

        Args:
            redis_url: Redis 연결 URL
            ttl: 세션 TTL (초)
        """
        settings = get_settings()
        self.redis_url = redis_url or settings.redis_url
        self.ttl = ttl or self.DEFAULT_TTL
        self._redis: redis.Redis | None = None
        self._use_memory = False  # Redis 실패 시 True

    async def _get_redis(self) -> redis.Redis | None:
        """Redis 연결 반환 (지연 초기화, 실패 시 None)"""
        if self._use_memory:
            return None

        if self._redis is None:
            if not self.redis_url:
                logger.info("REDIS_URL not set, using in-memory storage")
                self._use_memory = True
                return None
            try:
                self._redis = redis.from_url(
                    self.redis_url,
                    encoding="utf-8",
                    decode_responses=True,
                )
                # 연결 테스트
                await self._redis.ping()
                logger.info("Redis connected successfully")
            except Exception as e:
                logger.warning(f"Redis connection failed, using in-memory storage: {e}")
                self._use_memory = True
                self._redis = None
                return None
        return self._redis

    async def close(self) -> None:
        """Redis 연결 종료"""
        if self._redis:
            await self._redis.close()
            self._redis = None

    def _key(self, session_id: str) -> str:
        """Redis 키 생성"""
        return f"{self.KEY_PREFIX}{session_id}"

    def _event_key(self, session_id: str) -> str:
        """이벤트 Redis 키 생성"""
        return f"{self.EVENT_PREFIX}{session_id}"

    async def create(self, session_id: str, **kwargs) -> SessionState:
        """
        새 세션 상태 생성

        Args:
            session_id: 세션 ID
            **kwargs: SessionState 필드

        Returns:
            생성된 SessionState
        """
        state = SessionState(session_id=session_id, **kwargs)
        r = await self._get_redis()
        key = self._key(session_id)

        if r:
            # Redis 사용
            await r.setex(
                key,
                self.ttl,
                state.model_dump_json_str(),
            )
        else:
            # In-memory fallback
            async with _memory_lock:
                _memory_sessions[key] = state.model_dump_json_str()
                _memory_ttls[key] = time.time() + self.ttl
                self._cleanup_expired()

        logger.debug(f"Created session state: {session_id}")
        return state

    async def get(self, session_id: str) -> SessionState | None:
        """
        세션 상태 조회

        Args:
            session_id: 세션 ID

        Returns:
            SessionState 또는 None
        """
        r = await self._get_redis()
        key = self._key(session_id)

        if r:
            data = await r.get(key)
        else:
            async with _memory_lock:
                # TTL 만료 체크
                if key in _memory_ttls and time.time() > _memory_ttls[key]:
                    _memory_sessions.pop(key, None)
                    _memory_ttls.pop(key, None)
                    _memory_events.pop(self._event_key(session_id), None)
                    return None
                data = _memory_sessions.get(key)

        if data:
            return SessionState.model_validate_json(data)
        return None

    async def update(self, session_id: str, **kwargs) -> SessionState | None:
        """
        세션 상태 업데이트

        Args:
            session_id: 세션 ID
            **kwargs: 업데이트할 필드

        Returns:
            업데이트된 SessionState 또는 None
        """
        state = await self.get(session_id)

        if state is None:
            logger.warning(f"Session not found: {session_id}")
            return None

        # 필드 업데이트
        update_data = state.model_dump()
        update_data.update(kwargs)
        update_data["updated_at"] = datetime.now()

        updated_state = SessionState.model_validate(update_data)

        r = await self._get_redis()
        key = self._key(session_id)

        if r:
            await r.setex(key, self.ttl, updated_state.model_dump_json_str())
        else:
            async with _memory_lock:
                _memory_sessions[key] = updated_state.model_dump_json_str()
                _memory_ttls[key] = time.time() + self.ttl

        logger.debug(f"Updated session state: {session_id}")
        return updated_state

    async def add_agent_result(
        self,
        session_id: str,
        agent_name: str,
        result: Any,
    ) -> SessionState | None:
        """
        에이전트 결과 추가

        Args:
            session_id: 세션 ID
            agent_name: 에이전트 이름
            result: 실행 결과

        Returns:
            업데이트된 SessionState
        """
        state = await self.get(session_id)
        if state is None:
            return None

        state.agent_results[agent_name] = result
        return await self.update(
            session_id,
            agent_results=state.agent_results,
        )

    async def delete(self, session_id: str) -> bool:
        """
        세션 상태 삭제

        Args:
            session_id: 세션 ID

        Returns:
            삭제 성공 여부
        """
        r = await self._get_redis()
        key = self._key(session_id)
        event_key = self._event_key(session_id)

        if r:
            deleted = await r.delete(key)
            await r.delete(event_key)
        else:
            async with _memory_lock:
                deleted = 1 if _memory_sessions.pop(key, None) else 0
                _memory_ttls.pop(key, None)
                _memory_events.pop(event_key, None)

        logger.debug(f"Deleted session state: {session_id}, success={deleted > 0}")
        return deleted > 0

    async def exists(self, session_id: str) -> bool:
        """
        세션 존재 여부 확인

        Args:
            session_id: 세션 ID

        Returns:
            존재 여부
        """
        r = await self._get_redis()
        key = self._key(session_id)

        if r:
            return await r.exists(key) > 0
        else:
            async with _memory_lock:
                if key in _memory_ttls and time.time() > _memory_ttls[key]:
                    return False
                return key in _memory_sessions

    async def extend_ttl(self, session_id: str, ttl: int | None = None) -> bool:
        """
        세션 TTL 연장

        Args:
            session_id: 세션 ID
            ttl: 새로운 TTL (기본값: 기존 TTL)

        Returns:
            성공 여부
        """
        r = await self._get_redis()
        if r:
            return await r.expire(self._key(session_id), ttl or self.ttl)
        # In-memory fallback: TTL 갱신
        async with _memory_lock:
            key = self._key(session_id)
            if key in _memory_ttls:
                _memory_ttls[key] = time.time() + (ttl or self.ttl)
                return True
            return False

    async def list_sessions(self, pattern: str = "*") -> list[str]:
        """
        세션 ID 목록 조회

        Args:
            pattern: 검색 패턴

        Returns:
            세션 ID 리스트
        """
        r = await self._get_redis()
        prefix = f"{self.KEY_PREFIX}"

        if r:
            keys = await r.keys(f"{prefix}{pattern}")
        else:
            async with _memory_lock:
                now = time.time()
                keys = [
                    k for k in _memory_sessions.keys()
                    if k.startswith(prefix) and _memory_ttls.get(k, float("inf")) > now
                ]

        return [k.replace(prefix, "") for k in keys]

    async def session_count(self) -> int:
        """Return number of active (non-expired) sessions."""
        return len(await self.list_sessions())

    # === Active Jobs (concurrency gate signal) ===

    async def increment_active_jobs(self) -> int:
        """Increment in-flight workflow counter. Call when /query starts."""
        global _active_jobs
        async with _active_jobs_lock:
            _active_jobs += 1
            return _active_jobs

    async def decrement_active_jobs(self) -> int:
        """Decrement on terminal status. Floor at 0 to absorb double-decrement
        from edge cases (re-entrancy, retries)."""
        global _active_jobs
        async with _active_jobs_lock:
            _active_jobs = max(0, _active_jobs - 1)
            return _active_jobs

    async def get_active_jobs(self) -> int:
        """Read the current in-flight workflow count."""
        async with _active_jobs_lock:
            return _active_jobs

    async def reset_active_jobs(self) -> None:
        """Reset to 0. Called on lifespan startup so a crash doesn't leave
        a stale counter stuck high."""
        global _active_jobs
        async with _active_jobs_lock:
            _active_jobs = 0

    # === Event Management ===

    async def add_event(
        self,
        session_id: str,
        event_type: str,
        agent_name: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> SessionEvent:
        """
        세션 이벤트 추가

        Args:
            session_id: 세션 ID
            event_type: 이벤트 타입
            agent_name: 에이전트 이름
            data: 이벤트 데이터

        Returns:
            생성된 SessionEvent
        """
        event = SessionEvent(
            session_id=session_id,
            event_type=event_type,
            agent_name=agent_name,
            data=data or {},
        )

        r = await self._get_redis()
        key = self._event_key(session_id)

        if r:
            # Redis 사용
            await r.rpush(key, event.model_dump_json())
            await r.ltrim(key, -self.MAX_EVENTS, -1)
            await r.expire(key, self.ttl)
        else:
            # In-memory fallback
            async with _memory_lock:
                if key not in _memory_events:
                    _memory_events[key] = []
                _memory_events[key].append(event.model_dump_json())
                # 최대 이벤트 수 제한
                if len(_memory_events[key]) > self.MAX_EVENTS:
                    _memory_events[key] = _memory_events[key][-self.MAX_EVENTS:]

        logger.debug(f"Added event: {session_id}/{event_type}")
        return event

    async def get_events(
        self,
        session_id: str,
        since: float = 0,
    ) -> list[SessionEvent]:
        """
        세션 이벤트 조회

        Args:
            session_id: 세션 ID
            since: 이 timestamp 이후의 이벤트만 (0이면 전체)

        Returns:
            이벤트 리스트
        """
        r = await self._get_redis()
        key = self._event_key(session_id)

        if r:
            raw_events = await r.lrange(key, 0, -1)
        else:
            async with _memory_lock:
                raw_events = list(_memory_events.get(key, []))

        events = []
        for raw in raw_events:
            try:
                event = SessionEvent.model_validate_json(raw)
                if since <= 0 or event.timestamp > since:
                    events.append(event)
            except Exception as e:
                logger.warning(f"Event parse error: {e}")

        return events

    async def clear_events(self, session_id: str) -> bool:
        """
        세션 이벤트 삭제

        Args:
            session_id: 세션 ID

        Returns:
            삭제 성공 여부
        """
        r = await self._get_redis()
        key = self._event_key(session_id)

        if r:
            deleted = await r.delete(key)
            return deleted > 0
        else:
            # In-memory fallback
            async with _memory_lock:
                return _memory_events.pop(key, None) is not None

    def _cleanup_expired(self) -> None:
        """만료된 in-memory 세션 정리 (Lock 내부에서 호출)"""
        now = time.time()
        expired_keys = [k for k, t in _memory_ttls.items() if now > t]
        for key in expired_keys:
            _memory_sessions.pop(key, None)
            _memory_ttls.pop(key, None)
            # 세션 키에서 이벤트 키 유도
            event_key = key.replace(self.KEY_PREFIX, self.EVENT_PREFIX)
            _memory_events.pop(event_key, None)

    async def health_check(self) -> dict[str, Any]:
        """
        Redis 상태 확인

        Returns:
            상태 정보
        """
        try:
            r = await self._get_redis()
            if r:
                await r.ping()
                return {
                    "status": "healthy",
                    "backend": "redis",
                    "redis_url": self.redis_url,
                }
            else:
                # In-memory mode
                return {
                    "status": "healthy",
                    "backend": "memory",
                    "sessions": len(_memory_sessions),
                    "events": len(_memory_events),
                }
        except Exception as e:
            return {
                "status": "unhealthy",
                "redis_url": self.redis_url,
                "error": str(e),
            }

    async def __aenter__(self) -> "SessionStateManager":
        """Context manager 진입"""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        """Context manager 종료"""
        await self.close()

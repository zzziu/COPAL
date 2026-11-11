"""FastAPI HTTP Client for Streamlit"""
from typing import Any

import requests
from loguru import logger

from web.config import get_web_settings


def _ui_lang() -> str:
    """화면 언어. 세션 밖(테스트 등)에서는 ko 로 둔다."""
    try:
        import streamlit as st
        return st.session_state.get("ui_lang", "ko")
    except Exception:
        return "ko"


class CopalApiClient:
    """COPAL FastAPI Gateway 클라이언트"""

    def __init__(self, base_url: str | None = None, timeout: int | None = None):
        """
        클라이언트 초기화

        Args:
            base_url: API 베이스 URL
            timeout: 요청 타임아웃 (초)
        """
        settings = get_web_settings()
        self.base_url = base_url or settings.api_base_url
        self.timeout = timeout or settings.api_timeout

    def _request(
        self,
        method: str,
        endpoint: str,
        **kwargs,
    ) -> dict[str, Any]:
        """
        HTTP 요청 실행

        Args:
            method: HTTP 메서드
            endpoint: API 엔드포인트
            **kwargs: requests 추가 인자

        Returns:
            응답 JSON
        """
        url = f"{self.base_url}{endpoint}"
        kwargs.setdefault("timeout", self.timeout)

        try:
            response = requests.request(method, url, **kwargs)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.ConnectionError:
            logger.error(f"Connection error: {url}")
            msg = ("API 서버에 연결할 수 없습니다" if _ui_lang() == "ko"
                   else "Cannot reach the API server")
            return {"error": msg, "status": "error"}
        except requests.exceptions.Timeout:
            logger.error(f"Request timeout: {url}")
            msg = ("요청 시간이 초과되었습니다" if _ui_lang() == "ko"
                   else "The request timed out")
            return {"error": msg, "status": "error"}
        except requests.exceptions.HTTPError as e:
            logger.error(f"HTTP error: {e}")
            return {"error": str(e), "status": "error"}
        except Exception as e:
            logger.error(f"Request error: {e}")
            return {"error": str(e), "status": "error"}

    # === Health & Status ===

    def health_check(self) -> dict[str, Any]:
        """
        서버 헬스체크

        Returns:
            헬스 상태
        """
        return self._request("GET", "/health")

    def get_root(self) -> dict[str, Any]:
        """
        루트 엔드포인트 조회

        Returns:
            서버 정보
        """
        return self._request("GET", "/")

    # === Query ===

    def check_capacity(self) -> dict[str, Any]:
        """Pre-flight capacity check before submitting a query.

        Returns dict with shape:
            {"status": "ok" | "warn" | "block",
             "reason": str | None,
             "active_jobs": int,
             "gpu_temp_c": int | None,
             "gpu_percent": int | None}

        On API failure returns {"status": "ok"} so a network blip doesn't
        block real submissions — server-side enforcement is still authoritative.
        """
        try:
            r = requests.get(f"{self.base_url}/system/capacity", timeout=2)
            if r.status_code == 200:
                return r.json()
        except Exception as e:
            logger.warning(f"check_capacity failed: {e}")
        return {"status": "ok", "reason": None, "active_jobs": 0,
                "gpu_temp_c": None, "gpu_percent": None}

    def submit_query(
        self,
        query: str,
        session_id: str | None = None,
        parameters: dict | None = None,
    ) -> dict[str, Any]:
        """
        질의 제출

        Args:
            query: 사용자 질문
            session_id: 세션 ID (선택)
            parameters: 추가 파라미터

        Returns:
            {session_id, status, message}
        """
        payload = {
            "query": query,
            "parameters": parameters or {},
        }
        if session_id:
            payload["session_id"] = session_id

        return self._request("POST", "/query", json=payload)

    # === Session ===

    def get_session(self, session_id: str) -> dict[str, Any]:
        """
        세션 상태 조회

        Args:
            session_id: 세션 ID

        Returns:
            세션 상태
        """
        return self._request("GET", f"/session/{session_id}")

    def delete_session(self, session_id: str) -> dict[str, Any]:
        """
        세션 삭제

        Args:
            session_id: 세션 ID

        Returns:
            삭제 결과
        """
        return self._request("DELETE", f"/session/{session_id}")

    def cancel_session(self, session_id: str) -> dict[str, Any]:
        """
        세션 취소 — 백엔드 asyncio Task(Ollama 추론 포함) 즉시 중단

        Args:
            session_id: 세션 ID

        Returns:
            취소 결과
        """
        return self._request("POST", f"/session/{session_id}/cancel")

    def submit_feedback(self, message: str, lang: str, page: str) -> dict[str, Any]:
        """피드백 한 건. 게이트웨이가 파일에 먼저 저장하고 Notion 에는 뒤에서 보낸다.

        성공이면 {"ok": True}, 실패면 _request 가 {"status": "error", ...} 를 돌려준다.
        """
        return self._request("POST", "/feedback",
                             json={"message": message, "lang": lang, "page": page})

    def get_events(
        self,
        session_id: str,
        since: float = 0,
    ) -> list[dict[str, Any]]:
        """
        세션 이벤트 조회 (폴링용)

        Args:
            session_id: 세션 ID
            since: Unix timestamp (이후 이벤트만)

        Returns:
            이벤트 목록
        """
        result = self._request(
            "GET",
            f"/session/{session_id}/events",
            params={"since": since},
        )
        if isinstance(result, list):
            return result
        if "events" in result:
            return result["events"]
        if "error" in result:
            logger.warning(f"Events fetch error for session {session_id}: {result['error']}")
        return []

    # === Plan Approval ===

    def approve_plan(self, session_id: str, story_id: str | None = None) -> dict[str, Any]:
        """
        플랜 승인 - 워크플로우 실행 시작

        Args:
            session_id: 세션 ID
            story_id: 대안 Story ID (선택)

        Returns:
            승인 결과
        """
        try:
            body = {"story_id": story_id} if story_id else {}
            response = requests.post(
                f"{self.base_url}/session/{session_id}/approve",
                json=body,
                timeout=10,
            )
            return response.json()
        except Exception as e:
            logger.error(f"Plan approve error: {e}")
            return {"error": str(e)}

    # === COPAL Insight ===

    @staticmethod
    def _http_detail(resp: "requests.Response") -> str:
        """FastAPI HTTPException 응답에서 detail 문자열을 안전하게 추출."""
        try:
            body = resp.json()
            if isinstance(body, dict) and "detail" in body:
                return str(body["detail"])
        except Exception:
            pass
        return resp.text or f"HTTP {resp.status_code}"

    def upload_insight_table(
        self,
        file_name: str,
        file_bytes: bytes,
        mime: str,
        group_column: str | None = None,
        lang: str | None = None,
    ) -> dict[str, Any]:
        """POST /insight/upload (multipart/form-data).

        Returns {"session_id", "df_summary"} on success, or
        {"error": str, "status_code": int|None} on failure (413 크기초과 / 400 파싱오류).
        """
        files = {"file": (file_name, file_bytes, mime)}
        data: dict[str, str] = {"lang": lang or _ui_lang()}
        if group_column:
            data["group_column"] = group_column
        try:
            resp = requests.post(
                f"{self.base_url}/insight/upload",
                files=files,
                data=data,
                timeout=120,
            )
            if resp.status_code == 200:
                return resp.json()
            return {"error": self._http_detail(resp), "status_code": resp.status_code}
        except Exception as e:
            logger.error(f"Insight upload error: {e}")
            return {"error": str(e), "status_code": None}

    def _insight_post(self, endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
        """Insight POST helper — 상태코드를 보존해 503/409/404/400 구분 가능."""
        try:
            resp = requests.post(f"{self.base_url}{endpoint}", json=body, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            return {"error": self._http_detail(resp), "status_code": resp.status_code}
        except Exception as e:
            logger.error(f"Insight POST {endpoint} error: {e}")
            return {"error": str(e), "status_code": None}

    def generate_insight_paper(
        self,
        session_id: str,
        structured_input: dict[str, Any],
    ) -> dict[str, Any]:
        """POST /insight/generate — 논문 생성 백그라운드 시작."""
        body = {"session_id": session_id, **structured_input}
        return self._insight_post("/insight/generate", body)

    def clarify_insight(
        self,
        session_id: str,
        answers: Any,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """POST /insight/{id}/clarify — clarifying 답변 제출 후 재실행."""
        body: dict[str, Any] = {"answers": answers}
        if overrides:
            body.update(overrides)
        return self._insight_post(f"/insight/{session_id}/clarify", body)

    def approve_insight_plan(
        self,
        session_id: str,
        action: str | None = None,
        message: str | None = None,
    ) -> dict[str, Any]:
        """POST /insight/{id}/approve_plan — plan_ready 상태의 플랜 응답 처리.

        Args:
            session_id: Insight 세션 ID
            action: "approve" (승인 버튼). message와 둘 중 최소 하나 필요.
            message: 자유 텍스트 (수정 요청 / 질문 / 승인 표현)

        Returns (백엔드 계약 그대로, action에 따라 4가지):
            approve  → {"session_id", "action": "approve", "status": "running"}
                       (이후 기존 GET /insight/{id} 폴링 흐름으로 이어짐)
            revise   → {..., "action": "revise", "status": "plan_ready",
                        "plan_summary": <새 플랜>, "context_schema": {...}}
            question → {..., "action": "question", "status": "plan_ready",
                        "answer": <답변>, "plan_summary": <현재 플랜 그대로>}
            unclear  → {..., "action": "unclear", "status": "plan_ready",
                        "message": <안내 문구>, "plan_summary": <현재 플랜 그대로>}
            실패 시 {"error": str, "status_code": int | None}
            (400 body없음/plan_ready아님, 404 세션없음, 409 실행중, 503 캐패시티)

        `_insight_post`와 동일한 오류 형태를 쓰지만 타임아웃만 길게 잡는다 —
        revise/question은 서버에서 LLM을 동기 호출(분류 + 재작성, 각 최대 180s)하므로
        30s 기본값으로는 정상 응답이 타임아웃으로 잘릴 수 있다.
        """
        body: dict[str, Any] = {}
        if action:
            body["action"] = action
        if message:
            body["message"] = message
        endpoint = f"/insight/{session_id}/approve_plan"
        try:
            resp = requests.post(
                f"{self.base_url}{endpoint}", json=body, timeout=420
            )
            if resp.status_code == 200:
                return resp.json()
            logger.warning(
                f"Insight approve_plan failed ({resp.status_code}): "
                f"{self._http_detail(resp)}"
            )
            return {"error": self._http_detail(resp), "status_code": resp.status_code}
        except Exception as e:
            logger.error(f"Insight POST {endpoint} error: {e}")
            return {"error": str(e), "status_code": None}

    def get_insight_session(self, session_id: str) -> dict[str, Any]:
        """GET /insight/{id} — 세션 상태 + (완료 시) 결과 조회."""
        return self._request("GET", f"/insight/{session_id}")

    def get_insight_events(
        self,
        session_id: str,
        since: float = 0,
    ) -> list[dict[str, Any]]:
        """GET /insight/{id}/events — 진행률 이벤트 폴링."""
        result = self._request(
            "GET",
            f"/insight/{session_id}/events",
            params={"since": since},
        )
        if isinstance(result, list):
            return result
        if isinstance(result, dict) and "error" in result:
            logger.warning(
                f"Insight events fetch error for {session_id}: {result['error']}"
            )
        return []

    def cancel_insight(self, session_id: str) -> dict[str, Any]:
        """POST /insight/{id}/cancel — 논문 생성 취소."""
        return self._request("POST", f"/insight/{session_id}/cancel")

    def get_insight_pdf(self, session_id: str) -> bytes | None:
        """GET /insight/{id}/pdf — PDF bytes (실패 시 None)."""
        try:
            resp = requests.get(
                f"{self.base_url}/insight/{session_id}/pdf", timeout=60
            )
            if resp.status_code == 200:
                return resp.content
            logger.warning(f"Insight PDF fetch failed: {self._http_detail(resp)}")
        except Exception as e:
            logger.error(f"Insight PDF error: {e}")
        return None

    def get_insight_markdown(self, session_id: str) -> str | None:
        """GET /insight/{id}/markdown — Markdown 텍스트 (실패 시 None)."""
        try:
            resp = requests.get(
                f"{self.base_url}/insight/{session_id}/markdown", timeout=60
            )
            if resp.status_code == 200:
                return resp.text
            logger.warning(f"Insight Markdown fetch failed: {self._http_detail(resp)}")
        except Exception as e:
            logger.error(f"Insight Markdown error: {e}")
        return None

    def get_insight_docx(self, session_id: str) -> bytes | None:
        """GET /insight/{id}/docx — 편집 가능한 Word 문서 bytes (실패 시 None)."""
        try:
            resp = requests.get(
                f"{self.base_url}/insight/{session_id}/docx", timeout=60
            )
            if resp.status_code == 200:
                return resp.content
            logger.warning(f"Insight DOCX fetch failed: {self._http_detail(resp)}")
        except Exception as e:
            logger.error(f"Insight DOCX error: {e}")
        return None

    # === Tools ===

    def list_tools(self) -> list[dict[str, Any]]:
        """
        등록된 Tool 목록 조회

        Returns:
            Tool 목록
        """
        result = self._request("GET", "/tools")
        if isinstance(result, list):
            return result
        if "tools" in result:
            return result["tools"]
        return []

    def get_tool_schema(self, format: str = "openai") -> list[dict[str, Any]]:
        """
        Tool 스키마 조회

        Args:
            format: 스키마 형식 (openai, anthropic)

        Returns:
            Tool 스키마 목록
        """
        result = self._request("GET", f"/tools/schema/{format}")
        if isinstance(result, list):
            return result
        return []

    def call_tool(
        self,
        tool_name: str,
        query: str,
        parameters: dict | None = None,
    ) -> dict[str, Any]:
        """
        Tool 직접 호출

        Args:
            tool_name: Tool/에이전트 이름
            query: 질의
            parameters: 추가 파라미터

        Returns:
            실행 결과
        """
        payload = {
            "query": query,
            "parameters": parameters or {},
        }
        return self._request("POST", f"/tools/{tool_name}", json=payload)

    # === Convenience Methods ===

    def is_available(self) -> bool:
        """
        API 서버 가용성 확인

        Returns:
            서버 가용 여부
        """
        try:
            result = self.get_root()
            return "error" not in result
        except Exception:
            return False

# 싱글톤 인스턴스
_client: CopalApiClient | None = None


def get_api_client() -> CopalApiClient:
    """API 클라이언트 싱글톤 반환"""
    global _client
    if _client is None:
        _client = CopalApiClient()
    return _client

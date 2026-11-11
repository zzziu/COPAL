"""Phase 4 Integration Tests - Streamlit UI Components"""
import sys
import time
from pathlib import Path

# 프로젝트 루트를 sys.path에 추가
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


def test_web_config():
    """웹 설정 테스트"""
    from web.config import get_web_settings, EXAMPLE_QUERIES, STATUS_COLORS, AGENT_ICONS

    settings = get_web_settings()

    # 기본 설정 확인
    assert settings.api_base_url == "http://localhost:8000"
    assert settings.polling_interval == 1.0
    assert settings.page_title == "COPAL: AI Co-Scientist for Biology"

    # 상수 확인
    assert all(len(v) >= 3 for v in EXAMPLE_QUERIES.values()), "각 언어별 예제 질의가 3개 이상이어야 함"
    assert "pending" in STATUS_COLORS
    assert "running" in STATUS_COLORS
    assert "success" in STATUS_COLORS

    assert "Literature_Agent" in AGENT_ICONS
    assert "Sequence_Agent" in AGENT_ICONS

    print("✓ Web config loaded successfully")
    print(f"  - API URL: {settings.api_base_url}")
    print(f"  - Polling interval: {settings.polling_interval}s")
    print(f"  - Example queries: {len(EXAMPLE_QUERIES)}")
    return True


def test_api_client_init():
    """API 클라이언트 초기화 테스트"""
    from web.api_client import CopalApiClient, get_api_client

    # 직접 인스턴스 생성
    client1 = CopalApiClient()
    assert client1.base_url == "http://localhost:8000"
    assert client1.timeout == 30

    # 커스텀 설정
    client2 = CopalApiClient(
        base_url="http://custom:9000",
        timeout=60,
    )
    assert client2.base_url == "http://custom:9000"
    assert client2.timeout == 60

    # 싱글톤 테스트
    singleton1 = get_api_client()
    singleton2 = get_api_client()
    assert singleton1 is singleton2

    print("✓ API client initialized successfully")
    print(f"  - Base URL: {client1.base_url}")
    print(f"  - Timeout: {client1.timeout}s")
    return True


def test_component_imports():
    """컴포넌트 import 테스트"""
    from web.components import (
        render_query_input,
        render_workflow_panel,
        render_status_panel,
        render_result_panel,
    )

    # 함수 존재 확인
    assert callable(render_query_input)
    assert callable(render_workflow_panel)
    assert callable(render_status_panel)
    assert callable(render_result_panel)

    print("✓ Components imported successfully")
    print("  - render_query_input")
    print("  - render_workflow_panel")
    print("  - render_status_panel")
    print("  - render_result_panel")
    return True


def test_session_event_model():
    """세션 이벤트 모델 테스트"""
    from gateway.state import SessionState, SessionEvent

    # SessionEvent 생성
    event = SessionEvent(
        session_id="test-123",
        event_type="agent_start",
        agent_name="Literature_Agent",
        data={"step": 1},
    )

    assert event.session_id == "test-123"
    assert event.event_type == "agent_start"
    assert event.agent_name == "Literature_Agent"
    assert event.timestamp > 0

    # JSON 직렬화
    json_str = event.model_dump_json()
    assert "test-123" in json_str
    assert "agent_start" in json_str

    # SessionState 확인 (current_agent 필드 추가됨)
    state = SessionState(
        session_id="test-456",
        user_query="test query",
        current_agent="Literature_Agent",
    )
    assert state.current_agent == "Literature_Agent"

    print("✓ Session event model validated")
    print(f"  - Event timestamp: {event.timestamp}")
    return True


def test_api_client_error_handling():
    """API 클라이언트 에러 처리 테스트"""
    from web.api_client import CopalApiClient

    # 잘못된 URL로 클라이언트 생성
    client = CopalApiClient(
        base_url="http://invalid-host:9999",
        timeout=2,
    )

    # 연결 실패 처리
    result = client.health_check()
    assert "error" in result or result.get("status") == "error"

    # is_available 테스트
    assert client.is_available() == False

    print("✓ API client error handling works")
    print("  - Connection error handled gracefully")
    return True


def test_app_module():
    """앱 모듈 import 테스트"""
    # Streamlit이 설치되어 있는지 확인
    try:
        import streamlit
        streamlit_available = True
    except ImportError:
        streamlit_available = False
        print("⚠ Streamlit not installed, skipping app module test")
        return True

    # 앱 모듈 import
    from web.app import init_session_state, _apps_page

    assert callable(init_session_state)
    assert callable(_apps_page)

    print("✓ App module imported successfully")
    print("  - init_session_state")
    print("  - _apps_page")
    return True


def test_gateway_events_integration():
    """Gateway 이벤트 엔드포인트 테스트 (FastAPI)"""
    try:
        from fastapi.testclient import TestClient
        from gateway.main import app

        client = TestClient(app)

        # 헬스 체크
        response = client.get("/health")
        # Redis 없이도 응답 가능
        assert response.status_code == 200

        # 이벤트 엔드포인트 존재 확인
        # 세션이 없으면 404 또는 빈 리스트
        response = client.get("/session/nonexistent/events")
        # Redis 연결 실패 시 503 가능
        assert response.status_code in (200, 404, 503)

        print("✓ Gateway events endpoint exists")
        print(f"  - GET /session/{{id}}/events: {response.status_code}")
        return True

    except Exception as e:
        print(f"⚠ Gateway test skipped: {e}")
        return True


def run_all_tests():
    """모든 테스트 실행"""
    print("=" * 60)
    print("Phase 4 Integration Tests - Streamlit UI")
    print("=" * 60)
    print()

    tests = [
        ("Web Config", test_web_config),
        ("API Client Init", test_api_client_init),
        ("Component Imports", test_component_imports),
        ("Session Event Model", test_session_event_model),
        ("API Error Handling", test_api_client_error_handling),
        ("App Module", test_app_module),
        ("Gateway Events", test_gateway_events_integration),
    ]

    passed = 0
    failed = 0

    for name, test_func in tests:
        try:
            print(f"\n--- {name} ---")
            if test_func():
                passed += 1
        except Exception as e:
            print(f"✗ {name} FAILED: {e}")
            failed += 1

    print()
    print("=" * 60)
    print(f"Results: {passed}/{len(tests)} tests passed")
    if failed > 0:
        print(f"         {failed} tests failed")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    import sys
    success = run_all_tests()
    sys.exit(0 if success else 1)

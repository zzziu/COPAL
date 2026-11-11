#!/bin/bash
#
# COPAL - 서버 상태 확인 스크립트
#
# 사용법:
#   ./scripts/status.sh
#

# === 설정 ===
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PID_DIR="$PROJECT_ROOT/logs"

# shellcheck source=_systemd_guard.sh
. "$SCRIPT_DIR/_systemd_guard.sh"

# shellcheck source=_env.sh
. "$SCRIPT_DIR/_env.sh"
API_PORT=${API_PORT:-$(env_get API_PORT)}
API_PORT=${API_PORT:-8000}
UI_PORT=${UI_PORT:-$(env_get STREAMLIT_PORT)}
UI_PORT=${UI_PORT:-8501}

API_PID_FILE="$PID_DIR/api.pid"
UI_PID_FILE="$PID_DIR/ui.pid"

# === 함수 ===
check_service() {
    local name=$1
    local pid_file=$2
    local port=$3
    local url=$4

    echo ""
    echo "=== $name ==="

    # PID 확인
    if [ -f "$pid_file" ]; then
        local pid=$(cat "$pid_file")
        if kill -0 "$pid" 2>/dev/null; then
            echo "  PID: $pid (running)"
        else
            echo "  PID: $pid (not running - stale)"
        fi
    else
        echo "  PID: not found"
    fi

    # 포트 확인
    if lsof -i :$port > /dev/null 2>&1; then
        echo "  Port $port: in use"
        local port_pid=$(lsof -ti :$port 2>/dev/null | head -1)
        if [ -n "$port_pid" ]; then
            echo "  Port PID: $port_pid"
        fi
    else
        echo "  Port $port: available"
    fi

    # HTTP 헬스체크
    if command -v curl > /dev/null 2>&1; then
        local http_status=$(curl -s -o /dev/null -w "%{http_code}" "$url" 2>/dev/null || echo "000")
        if [ "$http_status" = "200" ]; then
            echo "  HTTP: OK (200)"
        elif [ "$http_status" = "000" ]; then
            echo "  HTTP: Connection refused"
        else
            echo "  HTTP: $http_status"
        fi
    fi
}

check_port_only() {
    local name=$1 port=$2 url=$3
    echo ""
    echo "=== $name ==="
    if lsof -i ":$port" >/dev/null 2>&1; then
        echo "  Port $port: in use (pid $(lsof -ti ":$port" 2>/dev/null | head -1))"
    else
        echo "  Port $port: free"
    fi
    if [ -n "$url" ]; then
        local code
        code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" 2>/dev/null || echo 000)
        echo "  HTTP: $code"
    fi
}

show_logs() {
    echo ""
    echo "=== Recent Logs ==="

    local api_log="$PROJECT_ROOT/logs/api.log"
    local ui_log="$PROJECT_ROOT/logs/ui.log"

    if [ -f "$api_log" ]; then
        echo ""
        echo "--- FastAPI (last 5 lines) ---"
        tail -5 "$api_log" 2>/dev/null || echo "  (empty)"
    fi

    if [ -f "$ui_log" ]; then
        echo ""
        echo "--- Streamlit (last 5 lines) ---"
        tail -5 "$ui_log" 2>/dev/null || echo "  (empty)"
    fi
}

# === 메인 ===
echo "=========================================="
echo "COPAL - Server Status"
echo "=========================================="

# PID 파일은 start.sh 가 직접 띄웠을 때만 생긴다. systemd 유닛으로 돌고 있으면
# logs/api.pid 는 죽은 PID 이거나 아예 없어서, 멀쩡한 스택을 "죽었다" 고 보고한다.
# 실제로 2026-09-15 에 그렇게 나왔다. 관리 주체를 먼저 보고 그쪽 상태를 읽는다.
if copal_units_installed; then
    echo ""
    echo "관리 주체: systemd (user 유닛)"
    copal_unit_report
    echo ""
    echo "  자동 기동: copal.target $(systemctl --user is-enabled copal.target 2>/dev/null || echo unknown)"
    echo "  linger:    $(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null || echo unknown)"
    RESTARTS="$(systemctl --user show copal-api -p NRestarts --value 2>/dev/null || echo '?')"
    echo "  copal-api 재시작 누적: ${RESTARTS}"
    if [ "${RESTARTS:-0}" != "?" ] && [ "${RESTARTS:-0}" -gt 100 ] 2>/dev/null; then
        echo "  ⚠ 재시작이 비정상적으로 많다 — 포트를 다투는 프로세스가 있는지 확인할 것:"
        echo "     ss -lntp | grep -E ':$API_PORT|:$UI_PORT'"
    fi
    echo ""
    check_port_only "FastAPI" "$API_PORT" "http://localhost:$API_PORT/health"
    check_port_only "Streamlit" "$UI_PORT" "http://localhost:$UI_PORT/app/"
else
    check_service "FastAPI" "$API_PID_FILE" "$API_PORT" "http://localhost:$API_PORT/health"
    check_service "Streamlit" "$UI_PID_FILE" "$UI_PORT" "http://localhost:$UI_PORT/app/"
fi

if [ "${1:-}" = "-l" ] || [ "${1:-}" = "--logs" ]; then
    show_logs
fi

echo ""
echo "=========================================="
echo "Commands:"
echo "  ./scripts/start.sh   - Start servers"
echo "  ./scripts/stop.sh    - Stop servers"
echo "  ./scripts/status.sh -l - Show with logs"
echo "=========================================="

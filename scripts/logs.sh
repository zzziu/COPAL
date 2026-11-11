#!/bin/bash
#
# COPAL - 로그 보기 스크립트
#
# 사용법:
#   ./scripts/logs.sh           # API + UI 로그 실시간 보기
#   ./scripts/logs.sh api       # API 로그만
#   ./scripts/logs.sh ui        # UI 로그만
#   ./scripts/logs.sh -n 100    # 최근 100줄만
#

# === 설정 ===
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$PROJECT_ROOT/logs"

API_LOG="$LOG_DIR/api.log"
UI_LOG="$LOG_DIR/ui.log"

# === 함수 ===
show_logs() {
    local target="${1:-all}"
    local lines="${2:-50}"

    case "$target" in
        api)
            if [ -f "$API_LOG" ]; then
                echo "=== FastAPI Log ($API_LOG) ==="
                tail -f -n "$lines" "$API_LOG"
            else
                echo "API log not found: $API_LOG"
            fi
            ;;
        ui)
            if [ -f "$UI_LOG" ]; then
                echo "=== Streamlit Log ($UI_LOG) ==="
                tail -f -n "$lines" "$UI_LOG"
            else
                echo "UI log not found: $UI_LOG"
            fi
            ;;
        all|"")
            echo "Showing logs (Ctrl+C to exit)..."
            echo ""
            # 두 로그를 동시에 보기
            tail -f -n "$lines" "$API_LOG" "$UI_LOG" 2>/dev/null || {
                echo "No log files found. Start servers first:"
                echo "  ./scripts/start.sh"
            }
            ;;
    esac
}

clean_logs() {
    echo "Cleaning old log files..."

    # 7일 이상 된 로그 파일 삭제
    find "$LOG_DIR" -name "*.log.*" -mtime +7 -delete 2>/dev/null

    # 현재 로그 파일 목록
    echo ""
    echo "Current log files:"
    ls -lh "$LOG_DIR"/*.log* 2>/dev/null || echo "  (none)"
}

# === 메인 ===
case "$1" in
    api|ui)
        show_logs "$1" "${2:-50}"
        ;;
    -n)
        show_logs "all" "${2:-50}"
        ;;
    clean)
        clean_logs
        ;;
    -h|--help)
        echo "Usage: $0 [api|ui|all] [-n lines] [clean]"
        echo ""
        echo "Commands:"
        echo "  api       Show API logs"
        echo "  ui        Show UI logs"
        echo "  all       Show all logs (default)"
        echo "  clean     Remove old log files"
        echo ""
        echo "Options:"
        echo "  -n NUM    Show last NUM lines (default: 50)"
        ;;
    *)
        show_logs "all" "50"
        ;;
esac

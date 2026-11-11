#!/bin/bash
#
# COPAL - 서버 종료 스크립트
#
# 사용법:
#   ./scripts/stop.sh           # FastAPI + Streamlit 모두 종료
#   ./scripts/stop.sh api       # FastAPI만 종료
#   ./scripts/stop.sh ui        # Streamlit만 종료
#

set -e

# === 설정 ===
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PID_DIR="$PROJECT_ROOT/logs"

# shellcheck source=_systemd_guard.sh
. "$SCRIPT_DIR/_systemd_guard.sh"
# shellcheck source=_analysis_busy.sh
. "$SCRIPT_DIR/_analysis_busy.sh"

API_PID_FILE="$PID_DIR/api.pid"
UI_PID_FILE="$PID_DIR/ui.pid"

# === 함수 ===
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"
}

stop_process() {
    local name=$1
    local pid_file=$2

    if [ ! -f "$pid_file" ]; then
        log "$name: PID file not found"
        return 0
    fi

    local pid=$(cat "$pid_file")

    if ! kill -0 "$pid" 2>/dev/null; then
        log "$name: Process not running (stale PID: $pid)"
        rm -f "$pid_file"
        return 0
    fi

    log "$name: Stopping (PID: $pid)..."

    # SIGTERM 전송
    kill -TERM "$pid" 2>/dev/null || true

    # 종료 대기 (최대 10초)
    local count=0
    while kill -0 "$pid" 2>/dev/null && [ $count -lt 10 ]; do
        sleep 1
        count=$((count + 1))
    done

    # 아직 실행 중이면 SIGKILL
    if kill -0 "$pid" 2>/dev/null; then
        log "$name: Force killing..."
        kill -9 "$pid" 2>/dev/null || true
        sleep 1
    fi

    rm -f "$pid_file"
    log "$name: Stopped"
}

# 이 폴더에서 띄운 프로세스만 끈다. 같은 호스트에 사본이 여럿 있으면
# (운영·개발·설치 시험) 명령줄만으로는 구별이 안 돼, 다른 사본의 서버까지 끄게 된다.
# start.sh 는 프로젝트 폴더로 cd 한 뒤 띄우므로 작업 폴더(/proc/PID/cwd)로 가린다.
kill_own() {
    local pattern=$1 here pid
    here="$(cd "$PROJECT_ROOT" && pwd -P)"
    for pid in $(pgrep -f "$pattern" 2>/dev/null); do
        [ "$pid" = "$$" ] && continue
        # 명령줄에 같은 문자열이 든 셸(bash -c "...")까지 잡지 않도록 파이썬만.
        case "$(tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline" | cut -d' ' -f1)" in
            *python*) ;;
            *) continue ;;
        esac
        [ "$(readlink "/proc/$pid/cwd" 2>/dev/null)" = "$here" ] && kill "$pid" 2>/dev/null
    done
    return 0
}

stop_api() {
    stop_process "FastAPI" "$API_PID_FILE"

    # uvicorn 자식 프로세스도 정리
    kill_own "uvicorn gateway.main:app"
}

stop_ui() {
    stop_process "Streamlit" "$UI_PID_FILE"

    # streamlit 자식 프로세스도 정리
    kill_own "streamlit run web/app.py"
}

# === 메인 ===
case "${1:-all}" in
    ui) ;;
    *) copal_analysis_guard || exit 1 ;;
esac
# systemd 유닛이 설치돼 있으면 pkill 을 쓰지 않는다.
# pkill 로 죽이면 Restart=always 가 5초 뒤 되살려서 "멈췄다" 는 보고가 거짓이 되고,
# 그 사이 다른 프로세스가 포트를 잡으면 무한 재시작 루프가 된다.
if copal_units_installed; then
    UNIT="$(copal_unit_for "${1:-all}")"
    log "systemd 유닛이 설치돼 있다 — systemctl --user stop $UNIT 에 위임한다."
    systemctl --user stop "$UNIT"
    sleep 2
    copal_unit_report
    exit 0
fi

case "${1:-all}" in
    api)
        stop_api
        ;;
    ui)
        stop_ui
        ;;
    all|"")
        log "=========================================="
        log "COPAL - Stopping servers"
        log "=========================================="
        stop_api
        stop_ui
        log "=========================================="
        log "All servers stopped"
        log "=========================================="
        ;;
    *)
        echo "Usage: $0 [api|ui|all]"
        exit 1
        ;;
esac

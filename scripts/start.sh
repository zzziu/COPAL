#!/bin/bash
#
# COPAL - 서버 시작 스크립트
#
# 사용법:
#   ./scripts/start.sh          # FastAPI + Streamlit 모두 시작
#   ./scripts/start.sh api      # FastAPI만 시작
#   ./scripts/start.sh ui       # Streamlit만 시작
#

set -e

# === 설정 ===
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
LOG_DIR="$PROJECT_ROOT/logs"
PID_DIR="$PROJECT_ROOT/logs"

# shellcheck source=_systemd_guard.sh
. "$SCRIPT_DIR/_systemd_guard.sh"

# shellcheck source=_env.sh
. "$SCRIPT_DIR/_env.sh"

# Ports. .env 의 API_PORT 와 STREAMLIT_PORT(.env.example 에 적힌 이름)를 읽는다.
# 같은 호스트에 개발용 사본을 다른 포트로 띄울 때 .env 만 고치면 되게 한다.
API_PORT=${API_PORT:-$(env_get API_PORT)}
API_PORT=${API_PORT:-8000}
UI_PORT=${UI_PORT:-$(env_get STREAMLIT_PORT)}
UI_PORT=${UI_PORT:-8501}
# 화면(Streamlit)이 부를 API 주소. 직접 정하지 않았으면 위 API_PORT 를 따른다.
KRIBB_WEB_API_BASE_URL=${KRIBB_WEB_API_BASE_URL:-$(env_get KRIBB_WEB_API_BASE_URL)}
KRIBB_WEB_API_BASE_URL=${KRIBB_WEB_API_BASE_URL:-http://localhost:$API_PORT}

# 코드가 프로세스 환경변수에서 직접 읽는 키(os.environ.get). pydantic 설정과 달리
# .env 를 스스로 읽지 않으므로 여기서 넘긴다. systemd 유닛은 EnvironmentFile=.env 로
# 이미 받는다. 이게 없으면 R 을 ./renv 에 설치한 호스트(sudo 없음)에서 Builder 의
# R 미리보기가 Rscript 를 찾지 못한다.
for _k in COPAL_R_BIN COPAL_FONT_DIR COPAL_FEEDBACK_DIR; do
    if [ -z "${!_k:-}" ]; then
        _v="$(env_get "$_k")"
        [ -n "$_v" ] && export "$_k=$_v"
    fi
done
unset _k _v

# Bind addresses. The default keeps the historical behaviour (all interfaces) so
# that upgrading cannot break a deployment whose reverse proxy targets this
# machine's own IP rather than the loopback address. To keep COPAL off the
# network, set BIND_HOST=127.0.0.1 in .env (or per-service API_BIND/UI_BIND).
BIND_HOST=${BIND_HOST:-$(env_get BIND_HOST)}
BIND_HOST=${BIND_HOST:-0.0.0.0}
API_BIND=${API_BIND:-$(env_get API_BIND)}
API_BIND=${API_BIND:-$BIND_HOST}
UI_BIND=${UI_BIND:-$(env_get UI_BIND)}
UI_BIND=${UI_BIND:-$BIND_HOST}

API_PID_FILE="$PID_DIR/api.pid"
UI_PID_FILE="$PID_DIR/ui.pid"

API_LOG="$LOG_DIR/api.log"
UI_LOG="$LOG_DIR/ui.log"

# === Conda 환경 Python ===
PYTHON="$PROJECT_ROOT/env/bin/python"
if [ ! -f "$PYTHON" ]; then
    PYTHON="$(which python)"
fi

# === 함수 ===
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"
}

check_port() {
    local port=$1
    if lsof -i :$port > /dev/null 2>&1; then
        return 0  # 포트 사용 중
    else
        return 1  # 포트 사용 가능
    fi
}

warmup_models() {
    log "Warming up Ollama models..."

    # Ollama 준비 대기 (최대 10초)
    local retries=0
    while [ $retries -lt 10 ]; do
        if curl -sf http://localhost:11434/api/tags > /dev/null 2>&1; then
            break
        fi
        retries=$((retries + 1))
        sleep 1
    done

    if [ $retries -ge 10 ]; then
        log "WARNING: Ollama not responding, skipping model warmup"
        return 0
    fi

    # 설치된 모델 목록 확인
    local installed
    installed=$(curl -sf http://localhost:11434/api/tags 2>/dev/null \
        | "$PYTHON" -c "import sys,json; [print(m['name']) for m in json.load(sys.stdin).get('models',[])]" 2>/dev/null)

    if [ -z "$installed" ]; then
        log "WARNING: No models found, skipping warmup"
        return 0
    fi

    # COPAL 우선순위 3개만 순서대로 로드 (MAX_LOADED_MODELS=3)
    # 1. gemma3:latest  — fast   (Intent_Analyzer, Story_Matcher)
    # 2. gemma3:12b     — balanced (Protocol, Recommendation)
    # 3. gemma3:27b     — reasoning (Hypothesis, Inference, Synthesis)
    local priority_models=("gemma3:latest" "gemma3:12b" "gemma3:27b")
    local pids=()
    for model in "${priority_models[@]}"; do
        if echo "$installed" | grep -qF "$model"; then
            log "  Loading $model..."
            curl -s http://localhost:11434/api/generate \
                -d "{\"model\":\"$model\",\"prompt\":\"hi\",\"options\":{\"num_predict\":1,\"num_ctx\":16384}}" \
                > /dev/null 2>&1 &
            pids+=($!)
        else
            log "  Skipping $model (not installed)"
        fi
    done

    # 모든 프리로딩 완료 대기
    for pid in "${pids[@]}"; do
        wait "$pid" 2>/dev/null || true
    done

    log "Model warmup complete"
}

wait_for_api() {
    log "Waiting for FastAPI to be ready..."
    local retries=0
    while [ $retries -lt 15 ]; do
        if curl -sf "http://localhost:$API_PORT/health" > /dev/null 2>&1; then
            log "FastAPI is ready"
            return 0
        fi
        retries=$((retries + 1))
        sleep 1
    done
    log "WARNING: FastAPI health check timed out after 15s"
    return 0
}

wait_for_ui() {
    log "Waiting for Streamlit UI to be ready..."
    local retries=0
    while [ $retries -lt 15 ]; do
        # baseUrlPath=app 이므로 헬스체크도 /app 아래다. 이 경로를 안 고치면
        # 준비됐는데도 계속 실패로 보여 기동이 안 끝난 것처럼 보인다.
        if curl -sf "http://localhost:$UI_PORT/app/_stcore/health" > /dev/null 2>&1; then
            log "Streamlit UI is ready"
            return 0
        fi
        retries=$((retries + 1))
        sleep 1
    done
    log "WARNING: Streamlit UI health check timed out after 15s"
    return 0
}

start_api() {
    log "Starting FastAPI server on port $API_PORT..."

    if [ -f "$API_PID_FILE" ]; then
        local old_pid=$(cat "$API_PID_FILE")
        if kill -0 "$old_pid" 2>/dev/null; then
            log "FastAPI already running (PID: $old_pid)"
            return 0
        fi
    fi

    if check_port $API_PORT; then
        log "ERROR: Port $API_PORT is already in use"
        return 1
    fi

    cd "$PROJECT_ROOT"

    # 로그 파일 로테이션
    if [ -f "$API_LOG" ]; then
        mv "$API_LOG" "$API_LOG.$(date '+%Y%m%d_%H%M%S')"
    fi

    # uvicorn 백그라운드 실행 (프로덕션 모드)
    nohup "$PYTHON" -m uvicorn gateway.main:app \
        --host "$API_BIND" \
        --port $API_PORT \
        --limit-concurrency 50 \
        --timeout-keep-alive 30 \
        --access-log \
        >> "$API_LOG" 2>&1 &

    local pid=$!
    echo $pid > "$API_PID_FILE"

    # 시작 대기
    sleep 2

    if kill -0 "$pid" 2>/dev/null; then
        log "FastAPI started (PID: $pid)"
        log "  - URL: http://localhost:$API_PORT"
        log "  - Docs: http://localhost:$API_PORT/docs"
        log "  - Log: $API_LOG"
        if [ "$API_BIND" = "0.0.0.0" ]; then
            log "  - WARNING: bound to 0.0.0.0 — reachable from the network."
            log "             Set BIND_HOST=127.0.0.1 in .env to restrict it."
        fi
    else
        log "ERROR: FastAPI failed to start. Check $API_LOG"
        return 1
    fi
}

start_ui() {
    log "Starting Streamlit UI on port $UI_PORT..."

    if [ -f "$UI_PID_FILE" ]; then
        local old_pid=$(cat "$UI_PID_FILE")
        if kill -0 "$old_pid" 2>/dev/null; then
            log "Streamlit already running (PID: $old_pid)"
            return 0
        fi
    fi

    if check_port $UI_PORT; then
        log "ERROR: Port $UI_PORT is already in use"
        return 1
    fi

    cd "$PROJECT_ROOT"

    # 로그 파일 로테이션
    if [ -f "$UI_LOG" ]; then
        mv "$UI_LOG" "$UI_LOG.$(date '+%Y%m%d_%H%M%S')"
    fi

    # streamlit 백그라운드 실행 (PYTHONPATH에 프로젝트 루트 포함)
    # baseUrlPath=app — 랜딩이 / 를 쓰고 앱은 /app/ 아래로 내려간다.
    # nginx(config/nginx.conf)의 location /app/ 과 반드시 같은 값이어야 한다.
    KRIBB_WEB_API_BASE_URL="$KRIBB_WEB_API_BASE_URL" \
    PYTHONPATH="$PROJECT_ROOT:$PYTHONPATH" nohup "$PYTHON" -m streamlit run web/app.py \
        --server.port $UI_PORT \
        --server.address "$UI_BIND" \
        --server.baseUrlPath app \
        --server.headless true \
        --browser.gatherUsageStats false \
        >> "$UI_LOG" 2>&1 &

    local pid=$!
    echo $pid > "$UI_PID_FILE"

    # 시작 대기
    sleep 3

    if kill -0 "$pid" 2>/dev/null; then
        log "Streamlit started (PID: $pid)"
        log "  - URL: http://localhost:$UI_PORT"
        log "  - Log: $UI_LOG"
        if [ "$UI_BIND" = "0.0.0.0" ]; then
            log "  - WARNING: bound to 0.0.0.0 — reachable from the network."
            log "             Set BIND_HOST=127.0.0.1 in .env to restrict it."
        fi
    else
        log "ERROR: Streamlit failed to start. Check $UI_LOG"
        return 1
    fi
}

# === Cache cleanup ===
# Streamlit 1.54 multipage(_mpa_v1) has a known regression where stale
# Python bytecode and ~/.streamlit state can produce
# "Cannot infer page title for Callable" on session reconnect.
# Clearing caches at every start eliminates the issue.
#
# 범위:
# 1. 프로젝트 코드의 __pycache__ 만 지운다. env/ · renv/ · svc/ 는 수 GB 라
#    훑지 않고, 거기 캐시를 지우면 다음 import 때 전부 재컴파일된다.
# 2. 홈의 ~/.streamlit 은 건드리지 않는다. 계정 전역 설정이라 같은 계정의
#    다른 Streamlit 앱 설정까지 지우게 된다.
clean_caches() {
    log "Clearing Python bytecode caches (project code only)..."
    find "$PROJECT_ROOT" \
        \( -path "$PROJECT_ROOT/env" -o -path "$PROJECT_ROOT/renv" \
           -o -path "$PROJECT_ROOT/svc" -o -path "$PROJECT_ROOT/data" \
           -o -path "$PROJECT_ROOT/logs" -o -path "$PROJECT_ROOT/.git" \) -prune \
        -o -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null || true
    find "$PROJECT_ROOT" \
        \( -path "$PROJECT_ROOT/env" -o -path "$PROJECT_ROOT/renv" \
           -o -path "$PROJECT_ROOT/svc" -o -path "$PROJECT_ROOT/data" \
           -o -path "$PROJECT_ROOT/logs" -o -path "$PROJECT_ROOT/.git" \) -prune \
        -o -name "*.pyc" -delete 2>/dev/null || true
    # NOTE (2026-08-11): 이전에는 `/tmp/streamlit*`를 통째로 지웠으나, 공유 서버에서는
    # 같은 호스트의 다른 사용자가 띄운 Streamlit의 런타임 상태까지 건드릴 수 있다.
    # 우리 소유(uid)인 항목만 삭제한다.
    find /tmp -maxdepth 1 -name 'streamlit*' -user "$(id -u)" -exec rm -rf {} + 2>/dev/null || true
}

# === 메인 ===
mkdir -p "$LOG_DIR"

# systemd 유닛이 설치돼 있으면 직접 띄우지 않고 systemctl 에 맡긴다.
# 자세한 이유는 scripts/_systemd_guard.sh 참고.
if copal_units_installed; then
    UNIT="$(copal_unit_for "${1:-all}")"
    log "systemd 유닛이 설치돼 있다 — systemctl --user start $UNIT 에 위임한다."
    log "  (직접 띄우면 유닛의 Restart=always 와 포트를 다퉈 재시작 루프가 생긴다)"
    systemctl --user start "$UNIT"
    sleep 2
    copal_unit_report
    log "로그: journalctl --user -u copal-api -f"
    exit 0
fi

case "${1:-all}" in
    api)
        start_api
        ;;
    ui)
        clean_caches
        start_ui
        wait_for_ui
        ;;
    all|"")
        log "=========================================="
        log "COPAL - Starting servers"
        log "=========================================="
        clean_caches
        warmup_models
        echo ""
        start_api
        wait_for_api
        echo ""
        start_ui
        wait_for_ui
        echo ""
        log "=========================================="
        log "All servers started!"
        log "  - API: http://localhost:$API_PORT"
        log "  - UI:  http://localhost:$UI_PORT"
        log "=========================================="
        ;;
    *)
        echo "Usage: $0 [api|ui|all]"
        exit 1
        ;;
esac

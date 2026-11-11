#!/bin/bash
#
# COPAL 전용 Redis 기동/종료 (사용자 권한, sudo 불필요)
#
#   ./scripts/redis.sh start|stop|status
#
# 시스템 redis-server 를 쓰지 않고 conda prefix(svc/)의 바이너리를 쓴다.
# 공유 호스트에서 다른 서비스의 Redis(6379)와 충돌하지 않도록 6390 포트 사용.
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

REDIS_BIN="$PROJECT_ROOT/svc/bin/redis-server"
REDIS_CLI="$PROJECT_ROOT/svc/bin/redis-cli"
REDIS_CONF="$PROJECT_ROOT/config/redis.conf"

# 설정 파일은 deploy/config/redis.conf.in 을 렌더링해서 만든다. 템플릿에는
# @PROJECT_ROOT@ 자리표시자만 있고 절대경로가 없어서 어느 경로에 설치하든
# 그대로 쓸 수 있다. 렌더 결과(config/redis.conf)는 .gitignore 대상이다.
render_conf() {
    local tmpl="$PROJECT_ROOT/deploy/config/redis.conf.in"
    local out="$PROJECT_ROOT/config/redis.conf"
    [ -f "$tmpl" ] || { echo "템플릿 없음: $tmpl" >&2; return 1; }
    mkdir -p "$PROJECT_ROOT/config"
    # 사용자가 직접 고친 설정을 매번 덮어쓰지 않는다. 다시 만들려면 지우면 된다.
    if [ ! -f "$out" ] || [ "$tmpl" -nt "$out" ]; then
        sed "s|@PROJECT_ROOT@|$PROJECT_ROOT|g" "$tmpl" > "$out"
    fi
}
PID_FILE="$PROJECT_ROOT/logs/redis.pid"
LOG_FILE="$PROJECT_ROOT/logs/redis.log"
PORT=6390

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"; }

start_redis() {
    if [ ! -x "$REDIS_BIN" ]; then
        echo "ERROR: $REDIS_BIN 없음. 먼저 설치하세요:"
        echo "  mamba create --prefix $PROJECT_ROOT/svc -y -c conda-forge redis-server"
        exit 1
    fi
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        log "Redis already running (PID: $(cat "$PID_FILE"))"
        return 0
    fi
    mkdir -p "$PROJECT_ROOT/logs" "$PROJECT_ROOT/data"
    log "Starting Redis on 127.0.0.1:$PORT..."
    render_conf
    nohup "$REDIS_BIN" "$REDIS_CONF" >> "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"
    sleep 1
    if "$REDIS_CLI" -p $PORT ping > /dev/null 2>&1; then
        log "Redis ready (PID: $(cat "$PID_FILE"))"
    else
        log "ERROR: Redis failed to start — see $LOG_FILE"
        return 1
    fi
}

stop_redis() {
    if [ -f "$PID_FILE" ]; then
        local pid
        pid="$(cat "$PID_FILE")"
        if kill -0 "$pid" 2>/dev/null; then
            log "Stopping Redis (PID: $pid)..."
            "$REDIS_CLI" -p $PORT shutdown nosave 2>/dev/null || kill "$pid" 2>/dev/null || true
            sleep 1
        fi
        rm -f "$PID_FILE"
    fi
    log "Redis stopped"
}

status_redis() {
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        echo "Redis: running (PID $(cat "$PID_FILE"), port $PORT)"
        "$REDIS_CLI" -p $PORT info keyspace 2>/dev/null | head -5
    else
        echo "Redis: not running"
    fi
}

case "${1:-status}" in
    start)  start_redis ;;
    stop)   stop_redis ;;
    status) status_redis ;;
    restart) stop_redis; start_redis ;;
    render) render_conf ;;   # config/redis.conf 만 만든다 (install.sh·install_units.sh 가 쓴다)
    *) echo "Usage: $0 [start|stop|status|restart|render]"; exit 1 ;;
esac

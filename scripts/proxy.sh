#!/bin/bash
#
# COPAL 외부 공개용 리버스 프록시 (사용자 권한 nginx, sudo 불필요)
#
#   ./scripts/proxy.sh start|stop|status|reload|test
#
# 이걸 켜야 비로소 COPAL이 외부에서 접속 가능해진다.
# COPAL 자체(API·UI)는 계속 루프백에만 바인드된 상태로 둔다. 포트는 .env 의
# PROXY_PORT(기본 8088)·API_PORT·STREAMLIT_PORT 를 따른다.
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

NGINX_BIN="$PROJECT_ROOT/svc/sbin/nginx"
NGINX_CONF="$PROJECT_ROOT/config/nginx.conf"
# shellcheck source=_env.sh
. "$SCRIPT_DIR/_env.sh"

# 설정 파일은 deploy/config/nginx.conf.in 을 렌더링해서 만든다. 템플릿에는
# @PROJECT_ROOT@ 자리표시자만 있고 절대경로가 없어서 어느 경로에 설치하든
# 그대로 쓸 수 있다. 렌더 결과(config/nginx.conf)는 .gitignore 대상이다.
render_conf() {
    local tmpl="$PROJECT_ROOT/deploy/config/nginx.conf.in"
    [ -f "$tmpl" ] || { echo "템플릿 없음: $tmpl" >&2; return 1; }
    mkdir -p "$PROJECT_ROOT/config"
    # 사용자가 직접 고친 설정을 매번 덮어쓰지 않는다. 다시 만들려면 지우면 된다.
    # 업로드 상한은 배포 모드에 따른다 — local 은 데이터 분석 파일을 받는다.
    local mode upload stamp
    load_ports || return 1
    mode="$(echo "${DEPLOYMENT_MODE:-$(env_get DEPLOYMENT_MODE)}" | tr '[:upper:]' '[:lower:]')"
    if [ "$mode" = "global" ]; then upload=64m; else upload=256m; fi
    # 모드·포트가 바뀐 경우에도 다시 만든다(렌더 결과 첫 줄에 기록해 둔 값과 비교).
    stamp="# app_upload_max=$upload listen=$PROXY_PORT api=$API_PORT ui=$UI_PORT"
    if [ ! -f "$NGINX_CONF" ] || [ "$tmpl" -nt "$NGINX_CONF" ] \
       || ! head -n 1 "$NGINX_CONF" | grep -qxF "$stamp"; then
        # 새 설정은 옆 파일에 만들고 검사를 통과해야 바꾼다 — 실패하면 쓰던 설정이 그대로 남는다.
        local new="$NGINX_CONF.new"
        { echo "$stamp"
          sed -e "s|@PROJECT_ROOT@|$PROJECT_ROOT|g" -e "s|@APP_UPLOAD_MAX@|$upload|g" \
              -e "s|@PROXY_PORT@|$PROXY_PORT|g" -e "s|@API_PORT@|$API_PORT|g" -e "s|@UI_PORT@|$UI_PORT|g" "$tmpl"
        } > "$new"
        if [ -x "$NGINX_BIN" ] && ! "$NGINX_BIN" -e "$PROJECT_ROOT/logs/nginx_error.log" -c "$new" -t >/dev/null 2>&1; then
            echo "새 프록시 설정이 검사를 통과하지 못했다 — 쓰던 설정을 유지한다: $new (nginx -t -c 로 확인)" >&2
            return 1
        fi
        mv -f "$new" "$NGINX_CONF"
    fi
}

# 안내 메시지에 쓸 포트. 설정 파일의 listen 이 단일 진실 원천이라 거기서 읽는다 —
# 설정을 고쳤는데 메시지만 옛 포트를 말하는 일을 막는다.
current_port() {
    local p=""
    [ -f "$NGINX_CONF" ] && p=$(sed -n 's/^[[:space:]]*listen[[:space:]]\+[0-9.]*:\([0-9]\+\).*/\1/p' "$NGINX_CONF" | head -1)
    echo "${p:-8088}"
}

# 외부에서 접속할 주소. 호스트마다 다르므로 실행 시점에 조회한다.
host_addr() { hostname -I 2>/dev/null | awk '{print $1}'; }
PID_FILE="$PROJECT_ROOT/logs/nginx.pid"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"; }

prepare() {
    mkdir -p "$PROJECT_ROOT/logs/nginx_tmp"/{client,proxy,fastcgi,uwsgi,scgi}
}

case "${1:-status}" in
    test)
        prepare
        render_conf
        "$NGINX_BIN" -e "$PROJECT_ROOT/logs/nginx_error.log" -c "$NGINX_CONF" -t
        ;;
    start)
        if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
            log "Proxy already running (PID: $(cat "$PID_FILE"))"
            exit 0
        fi
        prepare
        render_conf
        "$NGINX_BIN" -e "$PROJECT_ROOT/logs/nginx_error.log" -c "$NGINX_CONF" -t
        log "Starting reverse proxy on 0.0.0.0:$(current_port)..."
        nohup "$NGINX_BIN" -e "$PROJECT_ROOT/logs/nginx_error.log" -c "$NGINX_CONF" > /dev/null 2>&1 &
        sleep 1
        if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
            log "Proxy started (PID: $(cat "$PID_FILE"))"
            log "  외부 접속: http://$(host_addr):$(current_port)"
        else
            log "ERROR: 기동 실패 — $PROJECT_ROOT/logs/nginx_error.log 확인"
            exit 1
        fi
        ;;
    stop)
        if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
            log "Stopping proxy (PID: $(cat "$PID_FILE"))..."
            "$NGINX_BIN" -e "$PROJECT_ROOT/logs/nginx_error.log" -c "$NGINX_CONF" -s quit 2>/dev/null || kill "$(cat "$PID_FILE")"
            sleep 1
        fi
        rm -f "$PID_FILE"
        log "Proxy stopped — 외부 접속이 차단되었습니다."
        ;;
    reload)
        render_conf
        "$NGINX_BIN" -e "$PROJECT_ROOT/logs/nginx_error.log" -c "$NGINX_CONF" -t
        "$NGINX_BIN" -e "$PROJECT_ROOT/logs/nginx_error.log" -c "$NGINX_CONF" -s reload
        log "Proxy reloaded"
        ;;
    status)
        if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
            echo "Proxy: running (PID $(cat "$PID_FILE"), port $(current_port))"
            echo "  외부 접속: http://$(host_addr):$(current_port)"
        else
            echo "Proxy: not running (외부 접속 불가 — COPAL은 루프백 전용)"
        fi
        ;;
    *)
        echo "Usage: $0 [start|stop|status|reload|test]"
        exit 1
        ;;
esac

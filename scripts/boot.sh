#!/bin/bash
#
# COPAL 부팅 자동 시작 — cron @reboot 에서 호출된다.
#
#   ./scripts/boot.sh          # 전체 기동 (Redis → COPAL → 프록시)
#   ./scripts/boot.sh --check  # 무엇이 떠 있는지만 확인 (변경 없음)
#
# 왜 start.sh 를 직접 @reboot 에 걸지 않는가:
#   1. 부팅 직후에는 Ollama(systemd)와 네트워크가 아직 안 떠 있을 수 있다.
#      COPAL 은 Ollama 없이도 기동은 되지만 모델 워밍업이 조용히 스킵돼
#      첫 질의가 매우 느려진다. → 여기서 Ollama 를 먼저 기다린다.
#   2. Redis(세션 저장소)와 리버스 프록시(외부 공개 창구)도 함께 올려야
#      재부팅 후 서비스가 완전한 상태가 된다.
#   3. cron 은 PATH 가 최소라 명령을 못 찾을 수 있다. → 아래에서 명시.
#
# 이 스크립트는 멱등하다 — 이미 떠 있는 구성요소는 각 스크립트가 스스로 감지해
# 건너뛰므로, 수동으로 다시 실행해도 안전하다.
#

set -u

export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
# shellcheck source=_env.sh
. "$SCRIPT_DIR/_env.sh"
LOG="$PROJECT_ROOT/logs/boot.log"

mkdir -p "$PROJECT_ROOT/logs"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

# 포트 값이 틀리면(.env) 아무것도 띄우지 않는다 — 틀린 포트로 반쯤 뜨는 것보다 낫다. 이유는 boot.log 에 남긴다.
if ! _port_err="$(load_ports 2>&1)"; then
    log "$_port_err"
    exit 1
fi
load_ports

# Ollama 가 응답할 때까지 대기. 부팅 직후 systemd 가 ollama.service 를 올리는
# 데 시간이 걸리므로, 여기서 기다려야 start.sh 의 모델 워밍업이 실제로 동작한다.
wait_for_ollama() {
    local host="${OLLAMA_HOST:-http://localhost:11434}"
    local max="${1:-120}" waited=0
    log "Ollama 대기 중 ($host, 최대 ${max}초)..."
    while [ "$waited" -lt "$max" ]; do
        if curl -sf "${host}/api/version" >/dev/null 2>&1; then
            log "  Ollama 응답 확인 (${waited}초 경과)"
            return 0
        fi
        sleep 3
        waited=$((waited + 3))
    done
    log "  WARNING: Ollama 무응답 — 워밍업 없이 계속 진행합니다"
    return 0
}

check_state() {
    echo "=== COPAL 구성요소 상태 ==="
    "$SCRIPT_DIR/redis.sh" status 2>&1 | head -1 | sed 's/^/  /'
    "$SCRIPT_DIR/proxy.sh" status 2>&1 | head -1 | sed 's/^/  /'
    printf "  FastAPI  : "; curl -s -o /dev/null -m 3 -w "%{http_code}\n" http://127.0.0.1:$API_PORT/health || echo "무응답"
    printf "  Streamlit: "; curl -s -o /dev/null -m 3 -w "%{http_code}\n" http://127.0.0.1:$UI_PORT/app/_stcore/health || echo "무응답"
}

if [ "${1:-}" = "--check" ]; then
    check_state
    exit 0
fi

log "=================================================="
log "COPAL 부팅 시퀀스 시작 (uptime: $(cut -d' ' -f1 /proc/uptime)s)"
log "=================================================="

# 샌드박스의 cgroup 상한(systemd-run --user --scope)은 사용자 매니저가 있어야 걸린다. cron @reboot
# 로 띄우고 linger 가 꺼져 있으면 로그인 전까지 매니저가 없어 프로세스 수를 RLIMIT_NPROC 로만
# 제한한다(미리보기 화면에 경고가 뜬다). loginctl 이 없거나 답이 없어도 같은 상태로 본다.
if [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" != "yes" ]; then  # cron 에는 $USER 가 없을 수 있다
    log "WARNING: linger 가 꺼져 있습니다 — 샌드박스가 cgroup 상한 없이 돕니다 (RLIMIT_NPROC 만)."
    log "         켜려면 (root 필요, 1회):  sudo loginctl enable-linger $(id -un)   (또는 ./scripts/install_units.sh)"
fi

# .env 를 읽어 OLLAMA_HOST 등을 반영 (없어도 기본값으로 동작)
if [ -f "$PROJECT_ROOT/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$PROJECT_ROOT/.env"
    set +a
fi

# 1) 세션 저장소
log "[1/4] Redis 기동..."
"$SCRIPT_DIR/redis.sh" start >>"$LOG" 2>&1 || log "  WARNING: Redis 기동 실패 — 인메모리 폴백으로 동작합니다"

# 2) LLM 백엔드 대기
log "[2/4] Ollama 준비 대기..."
wait_for_ollama 120

# 3) COPAL 본체 (모델 워밍업 → FastAPI → Streamlit)
log "[3/4] COPAL 기동 (start.sh)..."
"$SCRIPT_DIR/start.sh" >>"$LOG" 2>&1 || log "  ERROR: start.sh 실패 — logs/api.log, logs/ui.log 확인"

# 4) 외부 공개 창구
#    이걸 켜야 앞단 리버스 프록시(도커 등)가 호스트의 PROXY_PORT(기본 8088)로 프록시할 수 있다.
log "[4/4] 리버스 프록시 기동..."
"$SCRIPT_DIR/proxy.sh" start >>"$LOG" 2>&1 || log "  ERROR: 프록시 기동 실패 — logs/nginx_error.log 확인"

log "--------------------------------------------------"
check_state 2>&1 | tee -a "$LOG"
log "COPAL 부팅 시퀀스 완료"
log "=================================================="

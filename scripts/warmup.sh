#!/bin/bash
#
# Ollama 준비 대기 + COPAL 우선순위 모델 프리로딩
#
# systemd 유닛 copal-warmup.service (Type=oneshot) 에서 호출된다.
# start.sh 의 warmup_models() 와 같은 일을 하지만, systemd 가 "이 단계가 끝난 뒤에
# API를 띄운다"는 순서를 보장할 수 있도록 독립 스크립트로 분리했다.
#
# 부팅 직후에는 ollama.service 가 아직 안 떠 있을 수 있어 먼저 기다린다.
# 기다리지 않으면 워밍업이 조용히 스킵되고 첫 질의가 매우 느려진다.
#

set -u
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHON="$PROJECT_ROOT/env/bin/python"
OLLAMA_HOST="${OLLAMA_HOST:-http://localhost:11434}"

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] warmup: $*"; }

# --- 1. Ollama 대기 (최대 120초) ---
waited=0
log "Ollama 대기 ($OLLAMA_HOST)..."
while [ "$waited" -lt 120 ]; do
    if curl -sf "${OLLAMA_HOST}/api/version" >/dev/null 2>&1; then
        log "  응답 확인 (${waited}초)"
        break
    fi
    sleep 3
    waited=$((waited + 3))
done
if [ "$waited" -ge 120 ]; then
    log "  WARNING: Ollama 무응답 — 워밍업 건너뜀 (서비스는 계속 기동)"
    exit 0
fi

# --- 2. 설치된 모델 확인 ---
installed="$(curl -sf "${OLLAMA_HOST}/api/tags" 2>/dev/null \
    | "$PYTHON" -c "import sys,json;[print(m['name']) for m in json.load(sys.stdin).get('models',[])]" 2>/dev/null)"
if [ -z "$installed" ]; then
    log "  WARNING: 모델 목록 조회 실패 — 워밍업 건너뜀"
    exit 0
fi

# --- 3. COPAL 우선순위 3개 프리로딩 ---
# num_ctx 를 명시하지 않으면 Ollama 가 모델 기본 context(131072)의 KV 캐시를
# 통째로 할당해 RAM 을 잡아먹는다.
for model in gemma3:latest gemma3:12b gemma3:27b; do
    if echo "$installed" | grep -qF "$model"; then
        log "  로딩 $model"
        curl -s "${OLLAMA_HOST}/api/generate" \
            -d "{\"model\":\"$model\",\"prompt\":\"hi\",\"options\":{\"num_predict\":1,\"num_ctx\":16384}}" \
            >/dev/null 2>&1 || true
    else
        log "  건너뜀 $model (미설치)"
    fi
done

log "완료"
exit 0

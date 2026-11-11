#!/bin/bash
#
# Ollama systemd 튜닝 — sudo 필요
#
#   sudo ./scripts/tune_ollama.sh          # 적용
#   sudo ./scripts/tune_ollama.sh --revert # 원복
#   ./scripts/tune_ollama.sh --show        # 현재 설정만 확인 (sudo 불필요)
#
# 주의: Ollama는 이 호스트의 공유 systemd 서비스다. 아래 설정은 COPAL 모델을
# 상주시키므로 VRAM 점유가 늘어난다. 다른 사용자와 공유 중이라면 사전 협의할 것.
#

set -e

OVERRIDE_DIR="/etc/systemd/system/ollama.service.d"
OVERRIDE_FILE="$OVERRIDE_DIR/copal-override.conf"

# install.sh 도 같은 파일에 쓴다. systemd 는 drop-in 을 파일명 사전순으로
# 병합하므로 이름이 다르면 한쪽 설정이 늘 이긴다. 같은 파일이라 나중에 실행한
# 쪽이 이긴다.
#
# 값이 다른 것은 의도한 것이다. install.sh 는 detect_resources.sh 의 자동
# 판정(보수적인 출발값)을 쓰고, 이 스크립트는 운영자가 실제 하드웨어를 보고
# 정한 값을 쓴다. 설치 후 이 스크립트를 돌리면 운영자 값이 적용된다.
#
# 참고: detect_resources.sh 의 임계값 표는 통합 메모리(DGX Spark 119GB)에서
# 검증된 것이라 전용 VRAM 에는 보수적이다. 예를 들어 전용 VRAM 이 약 96GB 인
# 호스트에서는 2를 내놓지만 모델 4개 합계가 약 47GB 라 4가 들어간다.

# --- 기본값의 근거 (예시 하드웨어) ------------------------------------------
# GPU : 전용 VRAM 약 96GB (예: 48GB GPU 2장)
# 모델: gemma3:latest 3GB + gemma3:12b 8.4GB + gemma3:27b 17GB
#       + qwen3-coder:30b 19GB = 약 47GB → 4개 전부 상주 가능 (49GB 여유)
# NUM_PARALLEL=4 는 임의값이 아니라 agents/base/llm_client.py 의
# asyncio.Semaphore(4) 와 맞춘 값이다. 이 둘은 항상 같이 움직여야 한다.
NUM_PARALLEL="${OLLAMA_NUM_PARALLEL:-4}"
#
# MAX_LOADED_MODELS 가 셋 중 가장 중요하다. COPAL은 질의 하나를 처리하면서
# fast/balanced/reasoning 티어를 오가기 때문에, 이 값이 1이면 모든 질의마다
# 모델 교체(교체당 10~20초)가 반복된다. 유휴 여부와 무관하게 항상 손해다.
MAX_LOADED="${OLLAMA_MAX_LOADED_MODELS:-4}"
#
# KEEP_ALIVE 는 "유휴 구간 직후 첫 요청"에만 영향을 준다 — 요청이 올 때마다
# 타이머가 초기화되므로 실사용 중에는 값이 커도 이득이 없다. 상류 COPAL 은
# 24h 를 쓰지만 그건 전용 장비에서 예정된 시연을 대비한 값이었다. 공유 서버에서는
# 오래 붙들고 있는 만큼 다른 사용자의 VRAM을 잠그게 되므로 1시간으로 잡는다.
# 전용 장비이거나 시연이 예정돼 있으면 OLLAMA_KEEP_ALIVE=24h 로 덮어쓸 것.
KEEP_ALIVE="${OLLAMA_KEEP_ALIVE:-1h}"

show() {
    echo "=== 현재 Ollama 환경변수 ==="
    systemctl show ollama --property=Environment 2>/dev/null || echo "(조회 실패)"
    echo
    echo "=== override 파일 ==="
    if [ -f "$OVERRIDE_FILE" ]; then
        cat "$OVERRIDE_FILE"
    else
        echo "(없음 — 기본값 사용 중: NUM_PARALLEL=1, MAX_LOADED_MODELS=1, KEEP_ALIVE=5m)"
    fi
    echo
    echo "=== 로드된 모델 ==="
    ollama ps 2>/dev/null || true
}

case "${1:-apply}" in
    --show|show)
        show
        exit 0
        ;;
    --revert|revert)
        [ "$(id -u)" -ne 0 ] && { echo "ERROR: sudo 로 실행하세요"; exit 1; }
        rm -f "$OVERRIDE_FILE"
        systemctl daemon-reload
        systemctl restart ollama
        echo "원복 완료 — Ollama 기본값으로 되돌렸습니다."
        exit 0
        ;;
esac

[ "$(id -u)" -ne 0 ] && { echo "ERROR: sudo 로 실행하세요: sudo $0"; exit 1; }

echo "적용할 설정:"
echo "  OLLAMA_NUM_PARALLEL      = $NUM_PARALLEL   (동시 추론 요청)"
echo "  OLLAMA_MAX_LOADED_MODELS = $MAX_LOADED   (동시 상주 모델)"
echo "  OLLAMA_KEEP_ALIVE        = $KEEP_ALIVE  (콜드스타트 제거)"
echo

mkdir -p "$OVERRIDE_DIR"
cat > "$OVERRIDE_FILE" <<EOF
# COPAL 튜닝 (scripts/tune_ollama.sh 가 생성) — 원복: sudo scripts/tune_ollama.sh --revert
[Service]
Environment="OLLAMA_NUM_PARALLEL=$NUM_PARALLEL"
Environment="OLLAMA_MAX_LOADED_MODELS=$MAX_LOADED"
Environment="OLLAMA_KEEP_ALIVE=$KEEP_ALIVE"
EOF

systemctl daemon-reload
systemctl restart ollama

# 서버가 다시 응답할 때까지 대기 (최대 30초)
for _ in $(seq 1 30); do
    curl -sf http://127.0.0.1:11434/api/version > /dev/null 2>&1 && break
    sleep 1
done

echo "적용 완료."
echo
show

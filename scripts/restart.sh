#!/bin/bash
#
# COPAL - 서버 재시작 스크립트
#
# 사용법:
#   ./scripts/restart.sh        # FastAPI + Streamlit 모두 재시작
#   ./scripts/restart.sh api    # FastAPI만 재시작
#   ./scripts/restart.sh ui     # Streamlit만 재시작
#

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Stopping servers..."
"$SCRIPT_DIR/stop.sh" "${1:-all}" || { echo "Restart aborted."; exit 1; }

echo ""
echo "Waiting for cleanup..."
sleep 2

echo ""
echo "Starting servers..."
"$SCRIPT_DIR/start.sh" "${1:-all}"

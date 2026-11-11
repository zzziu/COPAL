#!/bin/bash
#
# COPAL 배포 모드 전환
#
#   ./scripts/set_mode.sh local     # 전 기능 (Builder 코드 실행 포함)
#   ./scripts/set_mode.sh global    # 공개용 (사용자가 쓴 코드의 서버 실행·데이터 분석 차단)
#   ./scripts/set_mode.sh           # 현재 모드 확인
#
# 모드를 바꾼 뒤에는 반드시 ./scripts/restart.sh 를 실행해야 반영된다
# (설정은 프로세스가 시작할 때 한 번 읽기 때문).
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
ENV_FILE="$PROJECT_ROOT/.env"

if [ ! -f "$ENV_FILE" ]; then
    echo "ERROR: $ENV_FILE 이 없습니다. .env.example 을 복사해서 만드세요."
    exit 1
fi

current() {
    grep -E '^DEPLOYMENT_MODE=' "$ENV_FILE" | head -1 | cut -d= -f2 | tr -d ' '
}

show() {
    local m
    m="$(current)"
    echo "현재 모드: ${m:-local (미설정)}"
    if [ "$m" = "global" ]; then
        echo "  - Builder 코드 샌드박스 실행           : 차단 (코드는 내려받아 로컬에서 실행)"
        echo "  - Builder 데이터 분석(RNA·단백질·VCF)  : 차단"
        echo "  - COPAL Apps / Insight / Builder 코드 생성 : 사용 가능"
    else
        echo "  - 전 기능 사용 가능 (Builder 샌드박스 실행·데이터 분석 포함)"
    fi
}

case "${1:-}" in
    local|global)
        if grep -qE '^DEPLOYMENT_MODE=' "$ENV_FILE"; then
            sed -i "s/^DEPLOYMENT_MODE=.*/DEPLOYMENT_MODE=$1/" "$ENV_FILE"
        else
            printf '\nDEPLOYMENT_MODE=%s\n' "$1" >> "$ENV_FILE"
        fi
        echo "모드를 '$1' 로 설정했습니다."
        show
        echo
        echo "반영하려면: ./scripts/restart.sh"
        ;;
    ""|status)
        show
        ;;
    *)
        echo "Usage: $0 [local|global|status]"
        exit 1
        ;;
esac

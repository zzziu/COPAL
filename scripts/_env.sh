# shellcheck shell=bash
#
# .env 값 읽기 — start.sh·status.sh·update.sh 가 함께 쓴다. 호출 전에 PROJECT_ROOT 가
# 정해져 있어야 한다.
#
# .env is where COPAL is configured, but Python reads it (pydantic-settings) and
# this script runs before Python. So read the two or three keys it needs itself.
# Deliberately not `set -a; source .env`: that would export every key into the
# server environment and would break on any unquoted value containing spaces.
# Precedence: shell environment > .env > default.
env_get() {
    [ -f "$PROJECT_ROOT/.env" ] || return 0
    sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$PROJECT_ROOT/.env" \
        | tail -n 1 \
        | sed -e 's/[[:space:]]*#.*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/" \
              -e 's/[[:space:]]*$//'
}

# 포트 — start.sh·proxy.sh·install_units.sh·boot.sh 가 같은 값을 쓰게 한 곳에서 정한다.
# API_PORT / STREAMLIT_PORT / PROXY_PORT (.env) → API_PORT / UI_PORT / PROXY_PORT.
# 설정 파일(nginx·systemd)에 그대로 들어가므로 숫자만 받는다.
load_ports() {
    API_PORT=${API_PORT:-$(env_get API_PORT)}
    API_PORT=${API_PORT:-8000}
    UI_PORT=${UI_PORT:-$(env_get STREAMLIT_PORT)}
    UI_PORT=${UI_PORT:-8501}
    PROXY_PORT=${PROXY_PORT:-$(env_get PROXY_PORT)}
    PROXY_PORT=${PROXY_PORT:-8088}
    local _p
    for _p in "$API_PORT" "$UI_PORT" "$PROXY_PORT"; do
        case "$_p" in
            ''|*[!0-9]*) echo "ERROR: 포트 값이 숫자가 아니다: '$_p' (.env 의 API_PORT·STREAMLIT_PORT·PROXY_PORT)" >&2
                         return 1 ;;
        esac
        if [ "$_p" -lt 1 ] || [ "$_p" -gt 65535 ]; then
            echo "ERROR: 포트 범위 밖: $_p" >&2
            return 1
        fi
    done
}

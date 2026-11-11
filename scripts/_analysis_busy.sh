# shellcheck shell=bash
#
# 실행 중인 데이터 분석이 있으면 API 를 내리지 않게 막는 도우미.
# API 가 내려가면 그 분석은 끝까지 가지 못하고, 다시 뜬 API 가 "중단됨"으로 정리한다.
# COPAL_FORCE=1 이면 확인하지 않는다.

copal_analysis_guard() {
    [ "${COPAL_FORCE:-0}" = "1" ] && return 0
    local py="$PROJECT_ROOT/env/bin/python" n
    [ -x "$py" ] || return 0
    n="$(cd "$PROJECT_ROOT" && "$py" -m analysis.busy 2>/dev/null)" || return 0
    if [ -n "$n" ] && [ "$n" -gt 0 ] 2>/dev/null; then
        echo "실행 중인 데이터 분석이 ${n}건 있다. 끝난 뒤 다시 실행하거나 COPAL_FORCE=1 을 붙이세요 (그 분석은 중단된다)." >&2
        return 1
    fi
    return 0
}

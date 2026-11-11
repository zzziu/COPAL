# shellcheck shell=bash
#
# systemd 유닛과 이 스크립트들이 서로 싸우지 않게 하는 판별 도우미.
#
# COPAL 을 띄우는 경로는 두 가지다 — 이 스크립트들과 systemd user 유닛
# (scripts/install_units.sh 가 설치). 유닛은 Restart=always 라 프로세스가 죽으면
# 5초 뒤 되살린다. 스크립트가 유닛이 관리하는 프로세스를 직접 죽이면 systemd 가
# 다시 띄우려다 포트가 겹쳐 재시작 루프에 빠진다.
#
# 그래서 이 폴더를 띄우는 유닛이 설치돼 있으면 스크립트는 systemctl 에 맡기고,
# 유닛이 없으면(새 설치, systemd 없는 호스트) 프로세스를 직접 다룬다.

COPAL_UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

# 유닛이 "이 폴더"를 띄우는 것일 때만 참이다. 같은 사용자가 사본을 여럿 두면
# (운영 폴더 + 개발 폴더, 설치 시험 폴더) 유닛은 그중 하나만 가리킨다. 파일이
# 있다는 것만 보면 다른 사본에서 stop.sh·restart.sh 를 실행했을 때
# `systemctl --user stop copal.target` 이 운영 서비스를 내린다.
copal_units_installed() {
    command -v systemctl >/dev/null 2>&1 || return 1
    local unit wd here
    for unit in copal-api copal-ui; do
        [ -f "$COPAL_UNIT_DIR/$unit.service" ] || continue
        wd="$(sed -n 's/^WorkingDirectory=//p' "$COPAL_UNIT_DIR/$unit.service" | head -n 1)"
        [ -n "$wd" ] || continue
        here="$(cd "${PROJECT_ROOT:?}" && pwd -P)"
        wd="$(cd "$wd" 2>/dev/null && pwd -P)" || continue
        [ "$wd" = "$here" ] && return 0
    done
    return 1
}

# 스크립트 인자(api|ui|all)를 systemd 단위 이름으로 옮긴다.
# all 은 copal.target — install_units.sh 가 Wants= 로 전체를 묶어 둔 것이다.
copal_unit_for() {
    case "${1:-all}" in
        api) echo "copal-api.service" ;;
        ui)  echo "copal-ui.service" ;;
        *)   echo "copal.target" ;;
    esac
}

copal_unit_report() {
    local unit
    for unit in copal-redis copal-api copal-ui copal-proxy; do
        [ -f "$COPAL_UNIT_DIR/$unit.service" ] || continue
        # is-active 는 inactive 일 때 문자열을 출력하면서 종료 코드도 0이 아니다.
        # `|| echo unknown` 을 붙이면 두 줄이 겹쳐 나오므로 exit code 는 무시한다.
        local state
        state="$(systemctl --user is-active "$unit.service" 2>/dev/null)" || true
        printf '  %-14s %s\n' "$unit" "${state:-unknown}"
    done
}

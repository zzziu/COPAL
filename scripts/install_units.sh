#!/bin/bash
#
# COPAL systemd user 유닛 설치 — 부팅 시 자동 기동 + 죽으면 자동 재시작
#
#   ./scripts/install_units.sh              # 무엇이 설치될지만 보여준다 (기본)
#   ./scripts/install_units.sh --apply      # 실제로 설치한다
#   ./scripts/install_units.sh --uninstall  # 설치했던 유닛을 지운다
#
# root 가 필요 없다. systemd 의 user 인스턴스에 설치되므로 이 계정에만 영향이
# 있고, 같은 호스트의 다른 사용자 서비스는 건드리지 않는다.
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
TEMPLATE_DIR="$PROJECT_ROOT/deploy/systemd"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
# shellcheck source=_env.sh
. "$SCRIPT_DIR/_env.sh"

MODE="dry-run"
case "${1:-}" in
    --apply)     MODE="apply" ;;
    --uninstall) MODE="uninstall" ;;
    ""|--dry-run) MODE="dry-run" ;;
    *) echo "Usage: $0 [--apply|--uninstall]" >&2; exit 1 ;;
esac

info() { printf '  %s\n' "$*"; }
warn() { printf '  [!] %s\n' "$*"; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

# 유닛에 넣을 주소·포트 (.env). start.sh 와 달리 BIND_HOST 가 없으면 루프백(127.0.0.1)으로 둔다 —
# 유닛은 예전부터 루프백에만 떴다.
if [ "$MODE" != "uninstall" ]; then  # 지울 때는 포트가 필요 없다 — .env 가 틀려도 지울 수 있게
load_ports || die "포트 설정을 확인하세요."
BIND_HOST=${BIND_HOST:-$(env_get BIND_HOST)}
BIND_HOST=${BIND_HOST:-127.0.0.1}
API_BIND=${API_BIND:-$(env_get API_BIND)}
API_BIND=${API_BIND:-$BIND_HOST}
UI_BIND=${UI_BIND:-$(env_get UI_BIND)}
UI_BIND=${UI_BIND:-$BIND_HOST}
for _b in "$API_BIND" "$UI_BIND"; do
    case "$_b" in ''|*[!0-9A-Fa-f.:]*) die "바인드 주소가 IP 형식이 아니다: '$_b' (.env 의 BIND_HOST·API_BIND·UI_BIND)" ;; esac
done
fi
render_unit() {
    sed -e "s|@PROJECT_ROOT@|$PROJECT_ROOT|g" -e "s|@API_PORT@|$API_PORT|g" -e "s|@UI_PORT@|$UI_PORT|g" \
        -e "s|@API_BIND@|$API_BIND|g" -e "s|@UI_BIND@|$UI_BIND|g" "$1"
}

# 각 유닛이 실제로 실행할 수 있는지. 없는 것은 설치하지 않는다 — 설치해봐야
# systemd 가 5초마다 재시작을 시도하며 실패 로그만 쌓인다.
unit_prereq() {
    case "$1" in
        copal-redis) [ -x "$PROJECT_ROOT/svc/bin/redis-server" ] \
                     && [ -f "$PROJECT_ROOT/config/redis.conf" ] ;;
        copal-proxy) [ -x "$PROJECT_ROOT/svc/sbin/nginx" ] \
                     && [ -f "$PROJECT_ROOT/config/nginx.conf" ] ;;
        copal-warmup) [ -x "$PROJECT_ROOT/scripts/warmup.sh" ] ;;
        copal-api|copal-ui) [ -x "$PROJECT_ROOT/env/bin/python" ] ;;
        *) return 0 ;;
    esac
}

prereq_hint() {
    case "$1" in
        copal-redis) echo "svc/bin/redis-server 또는 config/redis.conf 없음 — ./scripts/install.sh 를 다시 실행 (svc 와 설정을 만든다)" ;;
        copal-proxy) echo "svc/sbin/nginx 또는 config/nginx.conf 없음 — ./scripts/install.sh 를 다시 실행, 설정 오류면 ./scripts/proxy.sh test" ;;
        copal-warmup) echo "scripts/warmup.sh 가 실행 가능하지 않음" ;;
        copal-api|copal-ui) echo "env/bin/python 없음 — ./scripts/install.sh 를 먼저 실행" ;;
    esac
}

UNITS=(copal-redis copal-warmup copal-api copal-ui copal-proxy)

echo "=========================================="
echo "COPAL systemd user units — $MODE"
echo "=========================================="
info "프로젝트 경로: $PROJECT_ROOT"
info "설치 대상    : $UNIT_DIR"
echo ""

if [ "$MODE" = "uninstall" ]; then
    # systemctl --user 는 XDG_CONFIG_HOME 을 바꿔도 항상 이 계정의 실제 user
    # manager 에 붙는다. 즉 UNIT_DIR 만 다른 곳으로 돌려놓고 실행하면 파일은
    # 엉뚱한 데서 지우면서 서비스는 진짜로 멈춘다. 실제 경로가 아니면 거부한다.
    REAL_UNIT_DIR="$HOME/.config/systemd/user"
    if [ "$UNIT_DIR" != "$REAL_UNIT_DIR" ]; then
        die "UNIT_DIR 이 $UNIT_DIR 로 잡혔습니다 (실제: $REAL_UNIT_DIR).
       systemctl --user 는 XDG_CONFIG_HOME 을 무시하고 실제 서비스를 멈추므로
       중단했습니다. XDG_CONFIG_HOME 을 지정하지 않은 채 다시 실행하세요."
    fi

    RUNNING=()
    for u in "${UNITS[@]}"; do
        systemctl --user is-active --quiet "$u.service" 2>/dev/null && RUNNING+=("$u")
    done
    if [ ${#RUNNING[@]} -gt 0 ]; then
        echo ""
        warn "지금 실행 중인 서비스를 멈춥니다: ${RUNNING[*]}"
        warn "    COPAL 이 잠시 중단됩니다. 계속하려면 Enter, 취소하려면 Ctrl-C."
        read -r _ || die "취소했습니다."
    fi

    systemctl --user disable --now copal.target 2>/dev/null || true
    for u in "${UNITS[@]}"; do
        systemctl --user stop "$u.service" 2>/dev/null || true
        rm -f "$UNIT_DIR/$u.service" && info "제거: $u.service"
    done
    rm -f "$UNIT_DIR/copal.target" && info "제거: copal.target"
    systemctl --user daemon-reload
    echo ""
    info "완료. .env / logs / 프로젝트 파일은 건드리지 않았습니다."
    info "다시 띄우려면: ./scripts/start.sh"
    exit 0
fi

[ -d "$TEMPLATE_DIR" ] || die "$TEMPLATE_DIR 가 없습니다."

# 유닛은 config/redis.conf·config/nginx.conf 를 읽는다. 이 파일들은 redis.sh·proxy.sh 가
# 처음 실행될 때 만들어지므로, 한 번도 띄운 적 없는 설치에서는 아직 없다. 여기서 만든다.
[ -x "$PROJECT_ROOT/svc/bin/redis-server" ] && "$PROJECT_ROOT/scripts/redis.sh" render >/dev/null 2>&1
[ -x "$PROJECT_ROOT/svc/sbin/nginx" ] && "$PROJECT_ROOT/scripts/proxy.sh" test >/dev/null 2>&1

SELECTED=()
for u in "${UNITS[@]}"; do
    [ -f "$TEMPLATE_DIR/$u.service.in" ] || die "템플릿 없음: $u.service.in"
    if unit_prereq "$u"; then
        SELECTED+=("$u")
        info "설치함  $u.service"
    else
        warn "건너뜀  $u.service — $(prereq_hint "$u")"
    fi
done

[ ${#SELECTED[@]} -gt 0 ] || die "설치할 수 있는 유닛이 없습니다. 위 안내를 먼저 처리하세요."

if [ ! -f "$PROJECT_ROOT/.env" ]; then
    echo ""
    warn ".env 가 없습니다. copal-api / copal-ui 는 EnvironmentFile 을 읽지 못해"
    warn "    기동에 실패합니다. cp .env.example .env 후 값을 채우세요."
fi

if [ "$MODE" = "dry-run" ]; then
    echo ""
    echo "── 치환 결과 미리보기 (copal-api.service) ──"
    render_unit "$TEMPLATE_DIR/copal-api.service.in" | sed 's/^/  /'
    echo ""
    info "실제로 설치하려면: ./scripts/install_units.sh --apply"
    exit 0
fi

mkdir -p "$UNIT_DIR"
for u in "${SELECTED[@]}"; do
    render_unit "$TEMPLATE_DIR/$u.service.in" > "$UNIT_DIR/$u.service"
done
cp "$TEMPLATE_DIR/copal.target" "$UNIT_DIR/copal.target"

# copal.target 은 Wants= 로 유닛을 끌어온다. 사전 조건이 안 맞아 설치하지 않은
# 유닛이 목록에 남아 있으면 target 시작 시 "not found" 경고가 뜨므로 정리한다.
WANTS="$(printf '%s.service ' "${SELECTED[@]}")"
sed -i "s|^Wants=.*|Wants=${WANTS% }|" "$UNIT_DIR/copal.target"

systemctl --user daemon-reload
echo ""
info "설치 완료 (${#SELECTED[@]}개 + copal.target)"

if ! systemctl --user is-enabled copal.target >/dev/null 2>&1; then
    systemctl --user enable copal.target >/dev/null 2>&1 \
        && info "copal.target enable — 로그인 세션에서 자동 기동"
fi

# 로그인하지 않은 상태에서도 부팅과 함께 뜨게 하려면 linger 가 필요하다.
if [ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]; then
    echo ""
    warn "linger 가 꺼져 있어 재부팅하면 서비스가 올라오지 않습니다."
    warn "    켜려면 (root 필요, 1회):  sudo loginctl enable-linger $USER"
fi

echo ""
info "시작:  systemctl --user start copal.target"
info "상태:  systemctl --user status 'copal-*'"
info "중지:  systemctl --user stop copal.target"

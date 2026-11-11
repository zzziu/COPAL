#!/bin/bash
#
# COPAL 업데이트 — 저장소의 새 판을 받아 다시 띄운다.
#
#   ./scripts/update.sh            # 받을 것이 있으면 받고 재시작
#   ./scripts/update.sh --check    # 무엇이 바뀌는지만 보여 준다 (변경 없음)
#   ./scripts/update.sh --force    # 실행 중인 분석이 있어도 진행
#
# 순서: 실행 중 분석 확인 → git pull --ff-only → (requirements.txt 가 바뀌었으면)
#       pip install → 랜딩 재생성 → API·UI 재시작 → 프록시 설정 다시 읽기
#
# 되돌리기: 출력 마지막 줄의 "이전 판" 해시로
#       git checkout <해시> && ./scripts/restart.sh
#

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

CHECK=false
FORCE=false
for arg in "$@"; do
    case "$arg" in
        --check) CHECK=true ;;
        --force) FORCE=true ;;
        -h|--help) grep "^#" "$0" | tail -n +2 | head -14; exit 0 ;;
        *) echo "알 수 없는 옵션: $arg" >&2; exit 2 ;;
    esac
done

log()  { echo "[update] $*"; }
# shellcheck source=_env.sh
. "$SCRIPT_DIR/_env.sh"
fail() { echo "[update] 중단: $*" >&2; exit 1; }

git rev-parse --git-dir >/dev/null 2>&1 || fail "git 저장소가 아니다 — git clone 으로 설치한 폴더에서 실행하세요."

# 손으로 고친 추적 파일이 있으면 pull 이 섞이거나 실패한다. 먼저 알린다.
if ! git diff --quiet || ! git diff --cached --quiet; then
    git status --short --untracked-files=no
    fail "위 파일이 수정돼 있다. 커밋하거나 'git stash' 로 치운 뒤 다시 실행하세요."
fi

branch="$(git rev-parse --abbrev-ref HEAD)"
[ "$branch" != "HEAD" ] || fail "특정 커밋에 고정돼 있다(detached). 'git checkout main' 뒤 다시 실행하세요."

log "원격 확인 중 ($(git remote get-url origin 2>/dev/null || echo origin), $branch)..."
git fetch --quiet origin "$branch"

old="$(git rev-parse HEAD)"
new="$(git rev-parse "origin/$branch")"

if [ "$old" = "$new" ]; then
    log "이미 최신이다 ($(git log -1 --format='%h %s' HEAD))."
    exit 0
fi

git merge-base --is-ancestor "$old" "$new" \
    || fail "로컬에 원격에 없는 커밋이 있다. 'git log origin/$branch..HEAD' 로 확인하세요."

log "받을 변경:"
git log --format='  %h %s' "$old..$new"
changed="$(git diff --name-only "$old" "$new")"

if $CHECK; then
    echo "$changed" | sed 's/^/    /'
    exit 0
fi

# 분석 도중 재시작하면 그 결과를 잃는다.
if ! $FORCE; then
    api_port="${API_PORT:-$(env_get API_PORT)}"
    # 포트가 닫혀 있으면 API 가 꺼져 있으니 돌고 있는 분석도 없다. 포트는 열렸는데
    # 답이 없거나(바쁨) 숫자를 못 읽으면 모르는 채로 재시작하지 않고 멈춘다.
    if (exec 3<>"/dev/tcp/127.0.0.1/${api_port:-8000}") 2>/dev/null; then
        body="$(curl -sf --max-time 10 "http://127.0.0.1:${api_port:-8000}/system/capacity" 2>/dev/null || true)"
        jobs="$(echo "$body" | sed -n 's/.*"active_jobs":[[:space:]]*\([0-9][0-9]*\).*/\1/p')"
        [ -n "$jobs" ] || fail "API(:${api_port:-8000})에서 실행 중 분석 수를 읽지 못했다. 확인 후 --force 로 다시 실행하세요."
        [ "$jobs" -eq 0 ] || fail "실행 중인 분석이 ${jobs}건 있다. 끝난 뒤 다시 실행하거나 --force 를 쓰세요."
    fi
    # 데이터 분석 작업은 상태 파일로 확인한다 (API 가 꺼져 있어도 판단 가능)
    # shellcheck source=_analysis_busy.sh
    . "$SCRIPT_DIR/_analysis_busy.sh"
    copal_analysis_guard || fail "데이터 분석이 실행 중이다. 끝난 뒤 다시 실행하거나 --force 를 쓰세요."
fi

git merge --ff-only --quiet "$new"
# 여기서부터 실패하면 코드만 바뀌고 서버는 옛 판으로 남을 수 있다. 되돌릴 해시를 남긴다.
trap 'echo "[update] 실패 — 되돌리기: git checkout ${old:0:7} && ./scripts/restart.sh" >&2' ERR
log "코드 갱신: ${old:0:7} → ${new:0:7}"

if echo "$changed" | grep -qx 'requirements.txt'; then
    log "requirements.txt 가 바뀌어 패키지를 설치한다..."
    ./env/bin/python -m pip install -q -r requirements.txt
fi

if ./env/bin/python scripts/generate_landing.py >/dev/null; then
    log "랜딩 페이지 재생성"
else
    log "경고: 랜딩 생성 실패 — 앱(/app/)은 영향 없음"
fi

# 프록시 설정(config/nginx.conf)을 재시작 전에 다시 만든다 — systemd 의 copal-proxy 는 재시작 때
# 이 파일을 그대로 읽는다. 재시작 직후의 reload(아래)만으로는 nginx 가 아직 뜨는 중이라 건너뛸 수 있다.
if [ -x "$PROJECT_ROOT/svc/sbin/nginx" ]; then
    "$SCRIPT_DIR/proxy.sh" test >/dev/null 2>&1 \
        || log "경고: 프록시 설정 검사 실패 — ./scripts/proxy.sh test 로 확인 (프록시가 뜨지 않을 수 있다)"
fi

COPAL_FORCE=1 "$SCRIPT_DIR/restart.sh"  # 실행 중 작업은 위에서 이미 확인했다

# 프록시가 떠 있으면 설정을 다시 읽는다(reload 는 접속을 끊지 않는다).
# status 는 꺼져 있어도 0 으로 끝나고 "not running" 을 출력하므로 줄 머리로 가린다.
if "$SCRIPT_DIR/proxy.sh" status 2>/dev/null | grep -q '^Proxy: running'; then
    "$SCRIPT_DIR/proxy.sh" reload || log "경고: 프록시 reload 실패 — ./scripts/proxy.sh test 로 확인"
fi

# 시스템 패키지·R 패키지·svc 처럼 update.sh 가 다루지 않는 설치 단계가 바뀌었으면 알린다.
if echo "$changed" | grep -qE '^scripts/(install\.sh|install_r_packages\.R|analysis_env\.yml)$'; then
    log "알림: 설치 스크립트가 바뀌었다 — ./scripts/install.sh --no-models 를 실행하세요 (설치된 것은 건너뜀)"
fi

log "완료. 이전 판: ${old:0:7} (되돌리기: git checkout ${old:0:7} && ./scripts/restart.sh)"

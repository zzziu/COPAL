#!/bin/bash
#
# setup_cluster.sh — COPAL Ollama 로드밸런서 클러스터 설정 (dry-run 기본)
#
# 사용법:
#   ./scripts/setup_cluster.sh                    # dry-run — 무엇을 할지 출력만, 아무것도 안 바꿈
#   ./scripts/setup_cluster.sh --apply            # 실제 적용 (nginx 쓰기/reload + 원격 노드 설치)
#   ./scripts/setup_cluster.sh --config PATH      # 다른 설정 파일 사용 (기본: scripts/cluster.conf)
#
# 흐름:
#   1. Pre-flight 체크 (dry-run에서도 실행 — 문제를 미리 알려주는 게 목적)
#   2. nginx upstream 블록 생성 (dry-run: 출력만 / apply: 관리 파일에 쓰기 + reload)
#   3. 각 워커 노드 Ollama 설치 계획 (dry-run: 명령 출력만 / apply: SSH 실행)
#   4. cluster_capacity.conf 생성 (Phase B capacity gate가 읽음)
#
# 안전 원칙:
#   - dry-run이 기본. --apply 없이는 라이브 시스템을 절대 변경하지 않음.
#   - 라이브 nginx 파일(sites-available/coscientist)은 절대 직접 수정하지 않음.
#     새 관리 파일(sites-available/copal-ollama-lb)에만 쓰고, coscientist 안에
#     레거시 인라인 ollama 블록이 남아 있으면 --apply를 거부하고 안내(중복 upstream 방지).
#   - 원격 detect_resources.sh 실행은 시스템 변경이 없는 read-only라 dry-run에서도 실제 실행.
#
# 이 파일은 cluster_add_node.sh / cluster_remove_node.sh 에서 함수 라이브러리로 source 됩니다.
# (하단 실행 가드로 인해 source 시 main은 실행되지 않습니다.)

# === 경로/상수 ===
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

CLUSTER_CONF_DEFAULT="$SCRIPT_DIR/cluster.conf"
CAPACITY_CONF_DEFAULT="$SCRIPT_DIR/cluster_capacity.conf"
DETECT_SCRIPT="$SCRIPT_DIR/detect_resources.sh"

NGINX_MANAGED="/etc/nginx/sites-available/copal-ollama-lb"
NGINX_ENABLED_LINK="/etc/nginx/sites-enabled/copal-ollama-lb"

# 로드밸런서는 마스터 위의 COPAL 만 쓴다 — 루프백에만 띄운다(관리망 노출 없음). 11434 는 마스터의
# 로컬 Ollama 가 쓰므로 한 칸 위. COPAL 은 .env 의 OLLAMA_HOST 를 이 주소로 바꿔야 LB 를 탄다.
LB_ADDR="127.0.0.1"
LB_PORT="11435"
LB_URL="http://${LB_ADDR}:${LB_PORT}"
# LB 가 통과시키는 Ollama 경로 — 추론·조회만. 모델 pull/delete/create/copy/push 같은 관리 호출은
# 403 으로 막는다(각 노드에서 ollama CLI 로 한다). COPAL 이 쓰는 건 generate·tags·version·embeddings.
LB_ALLOWED_PATHS=(/api/generate /api/chat /api/embeddings /api/embed /api/tags /api/show /api/version /api/ps)

SSH_OPTS=(-o ConnectTimeout=5 -o BatchMode=yes)

# === 로그 헬퍼 (install.sh 스타일과 일관) ===
log()  { echo -e "\033[0;36m[cluster]\033[0m $*"; }
step() { echo ""; echo -e "\033[1;33m==>\033[0m \033[1m$*\033[0m"; }
warn() { echo -e "\033[0;33m[warn]\033[0m $*"; }
err()  { echo -e "\033[0;31m[error]\033[0m $*" >&2; }
plan() { echo -e "\033[0;35m[plan]\033[0m $*"; }   # dry-run에서 "실행될 예정"인 명령 표시

# === OS/아키텍처 가드 (함수로만 정의 — 이 파일은 다른 스크립트가 source하므로
# top-level에서 exit 하면 소싱하는 스크립트까지 죽는다. main()/main_diag()
# 내부에서만 호출한다) ===
require_linux_platform() {
    local os arch
    os="$(uname -s)"
    arch="$(uname -m)"
    if [ "$os" != "Linux" ]; then
        err "COPAL 클러스터 도구는 Linux 전용입니다. 감지된 OS: '$os'"
        err "  macOS/Windows는 지원하지 않습니다. Ubuntu/Debian Linux(x86_64 또는 aarch64)에서 실행하세요."
        exit 1
    fi
    case "$arch" in
        x86_64|aarch64) : ;;
        *)
            err "지원하지 않는 CPU 아키텍처: '$arch' (x86_64 또는 aarch64만 지원)"
            exit 1
            ;;
    esac
}

# === 파싱된 노드 (parse_conf가 채움) ===
ROLES=(); MGMT=(); FAST=(); PORT=()

_valid_ip() { [[ "$1" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; }

# cluster.conf 파싱 → 전역 배열 ROLES/MGMT/FAST/PORT 채움. 형식 검증 포함.
parse_conf() {
    local file="$1"
    ROLES=(); MGMT=(); FAST=(); PORT=()

    if [ ! -f "$file" ]; then
        err "설정 파일이 없습니다: $file"
        err "  예시를 복사해서 시작하세요:"
        err "    cp $SCRIPT_DIR/cluster.conf.example $CLUSTER_CONF_DEFAULT"
        return 1
    fi

    local lineno=0 rawline line role mgmt fast port rest
    while IFS= read -r rawline || [ -n "$rawline" ]; do
        lineno=$((lineno + 1))
        line="${rawline%%#*}"                       # 인라인 주석 제거
        line="$(echo "$line" | xargs 2>/dev/null)"  # 앞뒤 공백 정리
        [ -z "$line" ] && continue

        read -r role mgmt fast port rest <<< "$line"
        if [ -z "$role" ] || [ -z "$mgmt" ] || [ -z "$fast" ] || [ -z "$port" ] || [ -n "$rest" ]; then
            err "형식 오류 ($file:$lineno): '$rawline'"
            err "  기대 형식: <역할> <관리망IP> <고속망IP> <SSH포트>"
            return 1
        fi
        if [ "$role" != "master" ] && [ "$role" != "worker" ]; then
            err "역할 오류 ($file:$lineno): '$role' — 'master' 또는 'worker'만 허용"
            return 1
        fi
        if ! _valid_ip "$mgmt"; then err "관리망IP 형식 오류 ($file:$lineno): '$mgmt'"; return 1; fi
        if ! _valid_ip "$fast"; then err "고속망IP 형식 오류 ($file:$lineno): '$fast'"; return 1; fi
        if ! [[ "$port" =~ ^[0-9]+$ ]]; then err "SSH포트 오류 ($file:$lineno): '$port'"; return 1; fi

        ROLES+=("$role"); MGMT+=("$mgmt"); FAST+=("$fast"); PORT+=("$port")
    done < "$file"

    if [ "${#ROLES[@]}" -eq 0 ]; then
        err "노드가 하나도 없습니다: $file"
        return 1
    fi
    local mcount=0 r
    for r in "${ROLES[@]}"; do [ "$r" = "master" ] && mcount=$((mcount + 1)); done
    if [ "$mcount" -ne 1 ]; then
        err "master 노드는 정확히 1개여야 합니다 (현재 ${mcount}개)"
        return 1
    fi
    return 0
}

get_master_mgmt() {
    local i
    for i in "${!ROLES[@]}"; do
        [ "${ROLES[$i]}" = "master" ] && { echo "${MGMT[$i]}"; return 0; }
    done
    return 1
}

# 마스터의 로컬 Ollama 모델 목록 (이름만). 워커에 동일 셋을 pull하기 위한 기준.
get_master_models() {
    ollama list 2>/dev/null | awk 'NR>1 && $1 != "" {print $1}'
}

# 허용 경로 하나의 location 블록. 공통 proxy 설정을 경로마다 반복한다(include 없이 한 파일로).
_lb_location() {
    echo "    location = $1 {"
    echo "        proxy_pass http://ollama_backend;"
    echo "        proxy_http_version 1.1;"
    echo '        proxy_set_header Host $host;'
    echo '        proxy_set_header X-Real-IP $remote_addr;'
    echo "        proxy_buffering off;"
    echo "        proxy_read_timeout 600s;"
    echo "    }"
}

# nginx upstream + server 블록 생성 (마커 포함). listen 은 루프백 LB_ADDR:LB_PORT 고정.
generate_ollama_block() {
    echo "# >>> COPAL-CLUSTER-OLLAMA-LB (managed by setup_cluster.sh — do not edit inside markers) >>>"
    echo "upstream ollama_backend {"
    echo "    zone ollama_backend_zone 64k;"
    echo "    least_conn;"
    local i role mgmt fast
    for i in "${!ROLES[@]}"; do
        role="${ROLES[$i]}"; mgmt="${MGMT[$i]}"; fast="${FAST[$i]}"
        if [ "$role" = "master" ]; then
            printf '    server 127.0.0.1:11434 max_fails=2 fail_timeout=10s;      # %s (%s, 로컬)\n' "$role" "$mgmt"
        else
            printf '    server %s:11434 max_fails=2 fail_timeout=10s;  # %s (%s)\n' "$fast" "$role" "$mgmt"
        fi
    done
    echo "}"
    echo "server {"
    echo "    # 루프백 전용 — 마스터의 COPAL(.env OLLAMA_HOST=${LB_URL})만 쓴다. 관리망에는 열지 않는다."
    echo "    listen ${LB_ADDR}:${LB_PORT};"
    echo "    server_name _;"
    echo ""
    local p
    for p in "${LB_ALLOWED_PATHS[@]}"; do
        _lb_location "$p"
    done
    echo "    # 그 밖의 경로(모델 pull/delete/create/copy/push 등 관리 호출)는 거부"
    echo "    location / { return 403; }"
    echo "}"
    echo "# <<< COPAL-CLUSTER-OLLAMA-LB <<<"
}

# .env 의 OLLAMA_HOST 가 어디를 가리키는가. 출력 한 단어:
#   ok    = LB_URL (클러스터를 실제로 쓴다)
#   local = 미설정·localhost·127.0.0.1:11434 (마스터 로컬 Ollama 만 쓴다 — 클러스터가 적용돼도 분산 안 됨)
#   stale = 옛 버전 LB 주소(관리망 IP) — 이번 적용으로 사라지는 리스너라 그대로 두면 LLM 호출이 전부 끊긴다
#   other = 그 밖의 주소(다른 서버의 Ollama 등)
env_ollama_host_state() {
    local env_file="$1" master_mgmt="$2" host h
    # COPAL 이 .env 를 읽는 python-dotenv 가 받는 형태를 그대로 받는다: 앞 공백, export, 따옴표,
    # 값 뒤 주석(" # ..."), CRLF. 마지막 줄이 이긴다(dotenv 와 같음).
    host="$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?OLLAMA_HOST[[:space:]]*=[[:space:]]*//p' "$env_file" 2>/dev/null \
            | tail -1 | sed -E 's/[[:space:]]+#.*$//; s/\r$//; s/[[:space:]]+$//' | tr -d '"'"'"'')"
    host="${host%/}"
    case "$host" in
        "$LB_URL") echo ok; return ;;
        ""|http://localhost:11434|http://127.0.0.1:11434) echo local; return ;;
    esac
    h="${host#*://}"; h="${h%%[:/]*}"   # 호스트 부분만 — 정확히 비교한다(10.0.0.1 ≠ 10.0.0.11)
    if [ -n "$master_mgmt" ] && [ "$h" = "$master_mgmt" ]; then
        echo stale
    else
        echo other   # 관리망 IP 로 풀리는 호스트명은 잡지 못한다 — 안내 문구에 적어 둔다
    fi
}

get_master_fast() {
    local i
    for i in "${!ROLES[@]}"; do
        [ "${ROLES[$i]}" = "master" ] && { echo "${FAST[$i]}"; return 0; }
    done
    return 1
}

# 적용 뒤 운영자가 할 일 안내(스크립트는 .env 를 고치지 않는다).
print_env_guidance() {
    local state="$1" master_fast="$2"
    case "$state" in
        ok)
            log "  .env 의 OLLAMA_HOST 가 이미 ${LB_URL} 를 가리킵니다 — ./scripts/restart.sh (전체) 로 반영하세요." ;;
        *)
            warn "  COPAL 은 아직 로드밸런서를 쓰지 않습니다(.env OLLAMA_HOST 상태: $state). 분산을 켜려면:"
            warn "    1) .env 에  OLLAMA_HOST=${LB_URL}"
            warn "    2) ./scripts/restart.sh   (인자 없이 전체 — api 만 재시작하면 Builder 가 도는 UI 프로세스가 옛 주소를 계속 쓴다)"
            warn "  이걸 안 하면 클러스터를 적용해도 요청은 마스터 로컬 Ollama 로만 간다." ;;
    esac
    warn "  모델은 모든 노드에 있어야 합니다 — 마스터에만 pull 한 모델은 워커로 간 요청이 404 가 됩니다"
    warn "  (이후 모델 추가 시 각 노드에서 pull 하거나 cluster_add_node.sh 를 다시 실행). 워커 모델은 첫 요청에서 콜드 로드됩니다."
    if [ -n "$master_fast" ]; then
        warn "  워커 고속망이 직결이 아니면 워커에서 마스터만 허용하세요(ufw 가 켜져 있고 기본 정책이 deny 일 때만 효과):"
        warn "    sudo ufw allow from ${master_fast} to any port 11434 proto tcp"
    fi
}

# 관리 파일(copal-ollama-lb) 외의 enabled/conf.d 파일에 남아 있는 레거시 인라인 ollama 블록 탐지.
# 있으면 그 파일 경로들을 출력 (중복 upstream 방지용).
detect_legacy_inline() {
    # -R (대문자): sites-enabled의 심볼릭 링크(예: coscientist -> sites-available/...)까지 따라감.
    # -r(소문자)는 링크를 안 따라가 인라인 블록을 놓치므로 반드시 -R 사용.
    grep -Rl "upstream ollama_backend" \
        /etc/nginx/sites-enabled/ /etc/nginx/conf.d/ 2>/dev/null \
        | grep -v "copal-ollama-lb" || true
}

# 노드 1개 pre-flight 체크. 반환: 0=정상, 1=치명적(진행 불가), 2=경고(진행 가능하나 주의)
preflight_node() {
    local role="$1" mgmt="$2" fast="$3" port="$4"
    local rc=0

    if [ "$role" = "master" ]; then
        log "[$mgmt] master (로컬 노드 — SSH 불필요)"
        if curl -sf http://localhost:11434/api/version >/dev/null 2>&1; then
            log "  ✓ 로컬 Ollama 응답 정상 (localhost:11434)"
        else
            warn "  로컬 Ollama가 localhost:11434에서 응답하지 않음 — Ollama 서비스/ start.sh 확인"
            rc=2
        fi
        return $rc
    fi

    # --- worker: SSH (관리망 경유) ---
    log "[$mgmt] worker (고속망 $fast, SSH 포트 $port)"
    if ! timeout 8 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" 'echo ok' >/dev/null 2>&1; then
        err "  ✗ SSH 접속 실패 ($mgmt:$port)"
        err "    다음을 확인하세요:"
        err "      1) 노드 전원이 켜져 있는지"
        err "      2) 방화벽에서 포트 $port 가 열려 있는지"
        err "      3) SSH 키가 등록돼 있는지:  ssh-copy-id -p $port $mgmt"
        return 1
    fi
    log "  ✓ SSH 접속 성공"

    if timeout 8 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" 'sudo -n true' >/dev/null 2>&1; then
        log "  ✓ passwordless sudo 사용 가능"
    else
        warn "  passwordless sudo 불가 — Ollama systemd 설치에 필요합니다"
        warn "    원격 노드에서 1회 설정:"
        warn "      echo \"\$USER ALL=(ALL) NOPASSWD:ALL\" | sudo tee /etc/sudoers.d/copal-cluster"
        rc=2
    fi

    # 포트 11434 상태 (마스터에서 고속망으로 read-only 프로브)
    if curl -sf "http://$fast:11434/api/version" >/dev/null 2>&1; then
        log "  ✓ Ollama가 이미 $fast:11434 에서 서빙 중 (재설치는 멱등적으로 스킵)"
    elif timeout 8 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" "ss -ltn 2>/dev/null | grep -q ':11434'"; then
        warn "  포트 11434가 사용 중이나 Ollama API 응답 없음 — 다른 프로세스와 충돌 가능"
        rc=2
    else
        log "  · Ollama 미설치/미기동 ($fast:11434) — 설치 예정"
    fi
    return $rc
}

# 노드의 capacity 감지 (read-only). master는 로컬, worker는 SSH로 detect_resources.sh 실행.
# 출력: "NUM_PARALLEL MAX_LOADED_MODELS" 두 값 (실패 시 빈 문자열)
remote_detect() {
    local role="$1" mgmt="$2" port="$3"
    local out np ml
    if [ "$role" = "master" ]; then
        out="$(bash "$DETECT_SCRIPT" 2>/dev/null)"
    else
        out="$(timeout 15 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" 'bash -s' < "$DETECT_SCRIPT" 2>/dev/null)"
    fi
    np="$(echo "$out" | sed -n 's/^OLLAMA_NUM_PARALLEL=//p')"
    ml="$(echo "$out" | sed -n 's/^OLLAMA_MAX_LOADED_MODELS=//p')"
    [ -n "$np" ] && [ -n "$ml" ] && echo "$np $ml"
}

# 원격 워커에 Ollama 설치 + systemd override + 모델 pull.
# DRY_RUN=true 이면 실행될 명령을 출력만 하고 실제로는 아무것도 안 함.
node_install() {
    local role="$1" mgmt="$2" fast="$3" port="$4"
    local np="$5" ml="$6"
    shift 6
    local models=("$@")

    if [ "$role" = "master" ]; then
        log "  master 노드는 install.sh 로 이미 구성됨 — 원격 설치 스킵"
        return 0
    fi

    : "${np:=4}"; : "${ml:=3}"

    # 원격에서 실행할 스크립트 본문 (systemd override는 감지값 반영)
    local remote_script
    remote_script="$(cat <<REMOTE
set -e
if ! command -v ollama >/dev/null 2>&1; then
    curl -fsSL https://ollama.com/install.sh | sh
fi
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf >/dev/null <<CONF
[Service]
Environment="OLLAMA_HOST=${fast}:11434"
Environment="OLLAMA_NUM_PARALLEL=${np}"
Environment="OLLAMA_MAX_LOADED_MODELS=${ml}"
Environment="OLLAMA_KEEP_ALIVE=24h"
CONF
sudo systemctl daemon-reload
sudo systemctl restart ollama
REMOTE
)"

    if [ "$DRY_RUN" = true ]; then
        plan "  [$mgmt] SSH 로 다음을 실행할 예정:"
        echo "----- (원격 실행 스크립트) -----"
        echo "$remote_script" | sed 's/^/      /'
        echo "----- (모델 pull, 마스터와 동일 셋) -----"
        if [ "${#models[@]}" -eq 0 ]; then
            warn "      마스터 모델 목록이 비어 있음 (ollama list 확인 필요) — pull 계획 없음"
        else
            local m
            for m in "${models[@]}"; do
                plan "      ssh -p $port $mgmt 'OLLAMA_HOST=$fast:11434 ollama pull $m'"
            done
        fi
        return 0
    fi

    # --- 실제 적용 ---
    log "  [$mgmt] Ollama 설치 + systemd override 적용 중..."
    if ! timeout 600 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" "bash -s" <<< "$remote_script"; then
        err "  ✗ [$mgmt] Ollama 설치/설정 실패 — 이 노드만 건너뜁니다 (다른 노드는 유지)"
        err "    개별 재시도:  ./scripts/cluster_add_node.sh $role $mgmt $fast $port --apply"
        return 1
    fi

    # 재시작 직후 완전히 뜰 때까지 대기 (모델 캐시 hydration 등에 몇 초 소요됨 —
    # 곧바로 pull 시도하면 "could not connect to ollama server"로 실패할 수 있음.
    # 2026-07-03 실제 적용 중 발견: 이 대기가 없어서 5개 모델 pull이 전부
    # 실패로 표시됐음, 서버 자체는 몇 초 뒤 정상 기동함).
    log "  [$mgmt] Ollama 기동 대기 중..."
    local ready=false retries=0
    while [ $retries -lt 15 ]; do
        if timeout 5 curl -sf "http://${fast}:11434/api/version" >/dev/null 2>&1; then
            ready=true
            break
        fi
        retries=$((retries + 1))
        sleep 1
    done
    if [ "$ready" != true ]; then
        warn "  [$mgmt] Ollama 기동 확인 타임아웃(15s) — pull은 계속 시도합니다"
    fi

    local m
    for m in "${models[@]}"; do
        log "  [$mgmt] ollama pull $m ..."
        # OLLAMA_HOST 지정 필수 — 원격 CLI 기본값(127.0.0.1)은 이 노드의 Ollama가
        # 바인딩된 주소(고속망 IP)와 다르다. 이 환경변수 없이 실행하면 서버가
        # 멀쩡히 떠있어도 "could not connect to ollama server"로 매번 실패한다
        # (2026-07-03 실제 적용 중 발견).
        timeout 3600 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" "OLLAMA_HOST=${fast}:11434 ollama pull $m" \
            || warn "  [$mgmt] '$m' pull 실패 — 계속 진행"
    done
    return 0
}

# 생성된 nginx 블록을 관리 파일에 적용 (--apply 전용). 레거시 인라인 블록 있으면 거부.
apply_nginx() {
    local block="$1"

    local legacy
    legacy="$(detect_legacy_inline)"
    if [ -n "$legacy" ]; then
        err "레거시 인라인 'upstream ollama_backend' 블록이 다음 파일에 남아 있습니다:"
        echo "$legacy" | sed 's/^/      /' >&2
        err "  관리 파일과 중복되면 nginx가 \"duplicate upstream\" 오류로 기동 실패합니다."
        err "  안전을 위해 라이브 파일은 자동 수정하지 않습니다. 최초 1회 수동 이행이 필요합니다:"
        err "    1) 백업:   sudo cp $legacy ${legacy}.bak.\$(date +%Y%m%d-%H%M%S)"
        err "    2) 위 파일에서 'upstream ollama_backend {...}' 와 그에 대응하는"
        err "       'server { listen ...:11434; ... }' 블록을 삭제(또는 주석 처리)"
        err "    3) sudo nginx -t 로 문법 확인 후 다시 --apply 실행"
        return 1
    fi

    local backup=""
    if [ -f "$NGINX_MANAGED" ]; then
        backup="${NGINX_MANAGED}.bak.$(date +%Y%m%d-%H%M%S)"
        sudo cp "$NGINX_MANAGED" "$backup"
        log "  기존 관리 파일 백업: $backup"
    fi

    printf '%s\n' "$block" | sudo tee "$NGINX_MANAGED" >/dev/null
    if [ ! -e "$NGINX_ENABLED_LINK" ]; then
        sudo ln -s "$NGINX_MANAGED" "$NGINX_ENABLED_LINK"
        log "  sites-enabled 심볼릭 링크 생성"
    fi

    if sudo nginx -t >/dev/null 2>&1; then
        sudo systemctl reload nginx
        log "  ✓ nginx 문법 확인 통과 + reload 완료"
    else
        err "  ✗ nginx 문법 확인 실패 — 변경을 롤백합니다"
        if [ -n "$backup" ]; then
            sudo cp "$backup" "$NGINX_MANAGED"
        else
            sudo rm -f "$NGINX_MANAGED" "$NGINX_ENABLED_LINK"
        fi
        sudo nginx -t >&2 || true
        return 1
    fi
    return 0
}

# capacity conf 생성 (Phase B가 읽음). DRY_RUN이면 미리보기만.
write_capacity_conf() {
    local outfile="$1"
    local content
    content="# cluster_capacity.conf — setup_cluster.sh 가 자동 생성 (직접 편집 금지)
# 형식: <역할> <관리망IP> <NUM_PARALLEL> <MAX_LOADED_MODELS>
# 생성 시각: $(date '+%Y-%m-%d %H:%M:%S')"
    local i role mgmt port det np ml
    for i in "${!ROLES[@]}"; do
        role="${ROLES[$i]}"; mgmt="${MGMT[$i]}"; port="${PORT[$i]}"
        det="$(remote_detect "$role" "$mgmt" "$port")"
        if [ -n "$det" ]; then
            np="${det% *}"; ml="${det#* }"
        else
            np="?"; ml="?"
            warn "  [$mgmt] capacity 감지 실패 (SSH/detect 확인) — '?'로 기록"
        fi
        content+=$'\n'"$(printf '%-7s %-16s %-3s %s' "$role" "$mgmt" "$np" "$ml")"
    done

    if [ "$DRY_RUN" = true ]; then
        plan "  다음 내용으로 $outfile 를 생성할 예정:"
        echo "$content" | sed 's/^/      /'
    else
        printf '%s\n' "$content" > "$outfile"
        log "  ✓ $outfile 기록 완료"
    fi
}

# === 메인 ===
main() {
    require_linux_platform
    DRY_RUN=true
    local conf="$CLUSTER_CONF_DEFAULT"
    while [ $# -gt 0 ]; do
        case "$1" in
            --apply)  DRY_RUN=false ;;
            --config) shift; conf="$1" ;;
            -h|--help) grep "^#" "$0" | head -30; exit 0 ;;
            *) err "알 수 없는 인자: $1"; exit 1 ;;
        esac
        shift
    done

    if [ "$DRY_RUN" = true ]; then
        echo -e "\033[1;32m[DRY-RUN 모드]\033[0m 아무것도 변경하지 않습니다. 실제 적용은 --apply 를 붙이세요."
    else
        echo -e "\033[1;31m[APPLY 모드]\033[0m 라이브 시스템(nginx, 원격 Ollama)을 실제로 변경합니다."
    fi

    parse_conf "$conf" || exit 1
    local master_mgmt; master_mgmt="$(get_master_mgmt)"

    step "설정 요약 ($conf)"
    log "노드 ${#ROLES[@]}개, 로드밸런서 listen 주소: ${LB_ADDR}:${LB_PORT} (루프백 전용, 추론·조회 경로만)"
    local i
    for i in "${!ROLES[@]}"; do
        printf '      %-7s mgmt=%-16s fast=%-16s port=%s\n' \
            "${ROLES[$i]}" "${MGMT[$i]}" "${FAST[$i]}" "${PORT[$i]}"
    done

    # --- 1. Pre-flight (dry-run에서도 실제 실행) ---
    step "Step 1/4: Pre-flight 체크"
    local fatal=0
    # .env 가 옛 버전 LB(관리망 IP:11434)를 가리키면 적용 순간 모든 LLM 호출이 끊긴다 — 먼저 바꾸게 한다.
    local env_state; env_state="$(env_ollama_host_state "$PROJECT_ROOT/.env" "$master_mgmt")"
    if [ "$env_state" = stale ]; then
        err ".env 의 OLLAMA_HOST 가 옛 로드밸런서 주소(${master_mgmt}:11434)를 가리킵니다."
        err "  이번 적용으로 그 리스너는 사라지고 LB 는 ${LB_URL} 에만 뜹니다 — 그대로 적용하면 LLM 호출이 전부 끊깁니다."
        err "  순서: 1) .env 를 OLLAMA_HOST=${LB_URL} 로 수정  2) 다시 --apply  3) 바로 ./scripts/restart.sh"
        err "  (2~3 사이에는 LLM 호출이 실패하므로 active_jobs 가 0 일 때 진행:  curl -s localhost:8000/system/capacity)"
        if [ "$DRY_RUN" != true ]; then
            exit 1
        fi
        warn "dry-run이므로 계속 진행합니다."
    elif [ "$env_state" = other ]; then
        warn ".env 의 OLLAMA_HOST 가 LB 도 로컬도 아닌 주소입니다. 옛 LB(관리망 IP:11434)를 호스트명으로 가리키고 있다면"
        warn "  이번 적용으로 그 리스너가 사라집니다 — 먼저 OLLAMA_HOST=${LB_URL} 로 바꾸세요."
        [ "$DRY_RUN" != true ] && warn "적용 중 워커 Ollama 가 재시작되고 nginx 가 reload 됩니다 — active_jobs 가 0 일 때 실행하세요."
    elif [ "$DRY_RUN" != true ]; then
        warn "적용 중 워커 Ollama 가 재시작되고 nginx 가 reload 됩니다 — 진행 중 작업이 없을 때(active_jobs 0) 실행하세요."
    fi
    for i in "${!ROLES[@]}"; do
        preflight_node "${ROLES[$i]}" "${MGMT[$i]}" "${FAST[$i]}" "${PORT[$i]}"
        [ $? -eq 1 ] && fatal=1
    done
    if [ "$fatal" -eq 1 ]; then
        err "치명적 pre-flight 실패가 있습니다. 위 안내를 따라 해결 후 다시 실행하세요."
        if [ "$DRY_RUN" != true ]; then
            err "APPLY 모드에서는 접속 불가 노드가 있으면 중단합니다."
            exit 1
        fi
        warn "dry-run이므로 계속 진행하여 나머지 계획을 보여줍니다."
    fi

    # --- 2. nginx 블록 ---
    step "Step 2/4: nginx upstream 블록 생성"
    local block; block="$(generate_ollama_block)"
    if [ "$DRY_RUN" = true ]; then
        plan "관리 파일 $NGINX_MANAGED 에 다음을 쓸 예정 (라이브 coscientist는 안 건드림):"
        echo "$block" | sed 's/^/      /'
        local legacy; legacy="$(detect_legacy_inline)"
        if [ -n "$legacy" ]; then
            warn "레거시 인라인 ollama 블록 감지 — --apply 시 중복 방지를 위해 수동 이행 안내가 나옵니다:"
            echo "$legacy" | sed 's/^/        /'
        fi
    else
        apply_nginx "$block" || { err "nginx 적용 실패 — 위 안내 참고"; exit 1; }
    fi

    # --- 3. 워커 설치 ---
    step "Step 3/4: 워커 노드 Ollama 설치"
    local models; mapfile -t models < <(get_master_models)
    log "마스터 모델 셋 (${#models[@]}개): ${models[*]:-<없음>}"
    for i in "${!ROLES[@]}"; do
        [ "${ROLES[$i]}" = "master" ] && continue
        local det np ml
        det="$(remote_detect "${ROLES[$i]}" "${MGMT[$i]}" "${PORT[$i]}")"
        np="${det% *}"; ml="${det#* }"
        node_install "${ROLES[$i]}" "${MGMT[$i]}" "${FAST[$i]}" "${PORT[$i]}" \
            "$np" "$ml" "${models[@]}"
    done

    # --- 4. capacity conf ---
    step "Step 4/4: cluster_capacity.conf 생성"
    write_capacity_conf "$CAPACITY_CONF_DEFAULT"

    step "완료"
    local master_fast; master_fast="$(get_master_fast)"
    if [ "$DRY_RUN" = true ]; then
        log "dry-run 종료 — 변경된 것 없음. 실제 적용: ./scripts/setup_cluster.sh --apply"
        log "적용 뒤 할 일(미리 보기):"
    else
        log "클러스터 설정 적용 완료. 검증: curl ${LB_URL}/api/tags   (이전 버전이 관리망 IP:11434 를 열었다면 이번 적용으로 닫힘)"
    fi
    print_env_guidance "$env_state" "$master_fast"
}

# source 될 때는 main을 실행하지 않음 (add/remove가 함수만 재사용)
if [ "${BASH_SOURCE[0]}" = "${0}" ]; then
    main "$@"
fi

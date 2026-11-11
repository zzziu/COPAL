#!/bin/bash
#
# cluster_diagnose.sh — COPAL Ollama 클러스터 상태 진단 (읽기 전용)
#
# 사용법:
#   ./scripts/cluster_diagnose.sh                     # 기본 진단 (라운드로빈 요청 20개)
#   ./scripts/cluster_diagnose.sh --requests 40       # 분산 확인 요청 개수 조절
#   ./scripts/cluster_diagnose.sh -n 40               # 위와 동일 (짧은 옵션)
#   ./scripts/cluster_diagnose.sh --config PATH       # 다른 설정 파일 사용
#   ./scripts/cluster_diagnose.sh --no-loadtest       # 라운드로빈 실제 요청 전송 생략
#
# 이 스크립트는 **아무것도 변경하지 않습니다** — 오직 상태를 점검만 합니다.
# (dry-run 개념 자체가 불필요 — 항상 안전. nginx reload / ollama 재시작 / 파일 쓰기 없음)
#
# 점검 항목 (전부 읽기 전용):
#   1. cluster.conf 유효성 (setup_cluster.sh 의 parse_conf 재사용)
#   2. 각 노드 SSH 연결 (master는 로컬이라 스킵)
#   3. 각 노드 Ollama 서비스 상태 (systemctl is-active + api/version 응답)
#   4. nginx 문법(nginx -t) + 관리 파일 심볼릭 링크 + 레거시 인라인 블록 탐지
#   5. COPAL 연결 — .env 의 OLLAMA_HOST 가 로드밸런서(127.0.0.1:11435)를 가리키는지
#   6. 로드밸런서 응답 + 관리 호출(/api/delete) 403 차단 + 실제 라운드로빈 분산 확인
#      — 양쪽 노드를 '동일한 절대 시각' 기준으로 journalctl 조회 (상대시간 금지)
#
# 종료 코드: FAIL 항목이 하나라도 있으면 1, 아니면 0 (WARN은 실패로 치지 않음).

# 함수 라이브러리 로드 (source 시 setup_cluster.sh 의 main은 실행 안 됨 — 하단 실행 가드).
# parse_conf / get_master_mgmt / detect_legacy_inline / SSH_OPTS / NGINX_* / 로그 헬퍼 재사용.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/setup_cluster.sh"

# === 결과 카운터 ===
N_OK=0; N_WARN=0; N_FAIL=0

ck_ok()   { echo -e "  \033[0;32m✓\033[0m $*"; N_OK=$((N_OK + 1)); }
ck_warn() { echo -e "  \033[0;33m⚠\033[0m $*"; N_WARN=$((N_WARN + 1)); }
ck_fail() { echo -e "  \033[0;31m✗\033[0m $*"; N_FAIL=$((N_FAIL + 1)); }
ck_info() { echo -e "  \033[0;36m·\033[0m $*"; }             # 상태 참고 (합/불 아님)
fix()     { echo -e "      \033[0;90m→ $*\033[0m"; }         # 해결법 안내

# === 1. cluster.conf 유효성 =================================================
check_conf() {
    step "1) cluster.conf 유효성"
    if parse_conf "$CONF" 2>/tmp/.cluster_diag_parse_err; then
        ck_ok "설정 파싱 성공: ${#ROLES[@]}개 노드 (master 1 + worker $(( ${#ROLES[@]} - 1 )))"
        local i
        for i in "${!ROLES[@]}"; do
            ck_info "$(printf '%-7s mgmt=%-16s fast=%-16s port=%s' \
                "${ROLES[$i]}" "${MGMT[$i]}" "${FAST[$i]}" "${PORT[$i]}")"
        done
        rm -f /tmp/.cluster_diag_parse_err
        return 0
    else
        ck_fail "설정 파싱 실패"
        sed 's/^/      /' /tmp/.cluster_diag_parse_err 2>/dev/null
        rm -f /tmp/.cluster_diag_parse_err
        fix "위 오류를 수정하거나, 예시로 새로 시작: cp $SCRIPT_DIR/cluster.conf.example $CONF"
        return 1
    fi
}

# === 2. 각 노드 SSH 연결 =====================================================
check_ssh() {
    step "2) 노드 SSH 연결"
    local i role mgmt port
    for i in "${!ROLES[@]}"; do
        role="${ROLES[$i]}"; mgmt="${MGMT[$i]}"; port="${PORT[$i]}"
        if [ "$role" = "master" ]; then
            ck_info "[$mgmt] master — 로컬 노드라 SSH 점검 생략"
            continue
        fi
        if timeout 8 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" 'echo ok' >/dev/null 2>&1; then
            ck_ok "[$mgmt] SSH 접속 정상 (포트 $port)"
        else
            ck_fail "[$mgmt] SSH 접속 실패 (포트 $port)"
            fix "노드 전원 확인 / 방화벽에서 포트 $port 개방 / SSH 키 등록: ssh-copy-id -p $port $mgmt"
        fi
    done
}

# === 3. 각 노드 Ollama 서비스 ================================================
check_ollama() {
    step "3) 노드 Ollama 서비스"
    local i role mgmt fast port active ver
    for i in "${!ROLES[@]}"; do
        role="${ROLES[$i]}"; mgmt="${MGMT[$i]}"; fast="${FAST[$i]}"; port="${PORT[$i]}"

        if [ "$role" = "master" ]; then
            active="$(systemctl is-active ollama 2>/dev/null)"
            ver="$(curl -sf http://localhost:11434/api/version 2>/dev/null)"
            if [ "$active" = "active" ] && [ -n "$ver" ]; then
                ck_ok "[$mgmt] master Ollama active + 응답 정상 (localhost:11434) $ver"
            elif [ "$active" = "active" ]; then
                ck_warn "[$mgmt] systemd active 이나 localhost:11434 API 무응답"
                fix "start.sh 로 워밍업했는지 확인: ./scripts/start.sh"
            else
                ck_fail "[$mgmt] master Ollama 비활성 (systemctl is-active=$active)"
                fix "서비스 시작: sudo systemctl start ollama"
            fi
            continue
        fi

        # --- worker: 고속망으로 API 프로브 + SSH 로 systemd 상태 ---
        ver="$(curl -sf "http://$fast:11434/api/version" 2>/dev/null)"
        active="$(timeout 8 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" 'systemctl is-active ollama' 2>/dev/null)"
        if [ -n "$ver" ] && [ "$active" = "active" ]; then
            ck_ok "[$mgmt] worker Ollama active + 응답 정상 ($fast:11434) $ver"
        elif [ -n "$ver" ]; then
            ck_warn "[$mgmt] $fast:11434 응답하나 systemd 상태 미확인 (SSH? is-active=$active)"
        elif [ "$active" = "active" ]; then
            ck_fail "[$mgmt] systemd active 이나 $fast:11434 API 무응답"
            fix "OLLAMA_HOST 바인딩 확인 — 127.0.0.1 이면 LB가 접근 불가. override.conf 에서 ${fast}:11434 로 설정"
        else
            ck_fail "[$mgmt] worker Ollama 비활성 또는 접근 불가 (is-active=$active)"
            fix "원격 노드에서: sudo systemctl start ollama  (또는 ./scripts/cluster_add_node.sh 로 재설치)"
        fi
    done
}

# === 4. nginx 문법 + 구성 상태 ===============================================
check_nginx() {
    step "4) nginx 문법 + 로드밸런서 구성"

    # 4a. 문법
    if command -v nginx >/dev/null 2>&1; then
        if sudo -n nginx -t >/dev/null 2>&1 || nginx -t >/dev/null 2>&1; then
            ck_ok "nginx 문법 정상 (nginx -t)"
        else
            ck_fail "nginx 문법 오류"
            fix "상세 오류 확인 후 수정: sudo nginx -t"
        fi
    else
        ck_warn "nginx 미설치 — 로드밸런서 구성 점검 생략"
        return
    fi

    # 4b. 관리 파일(copal-ollama-lb) 존재 + 심볼릭 링크
    if [ -f "$NGINX_MANAGED" ]; then
        if [ -L "$NGINX_ENABLED_LINK" ] && [ -e "$NGINX_ENABLED_LINK" ]; then
            ck_ok "관리 파일 활성화됨 ($NGINX_MANAGED → sites-enabled 링크 정상)"
        else
            ck_warn "관리 파일은 있으나 sites-enabled 링크 없음 — 비활성 상태"
            fix "링크 생성: sudo ln -s $NGINX_MANAGED $NGINX_ENABLED_LINK && sudo nginx -t && sudo systemctl reload nginx"
        fi
    else
        ck_info "관리 파일 미설정 ($NGINX_MANAGED 없음) — setup_cluster.sh --apply 전이면 정상"
    fi

    # 4c. 레거시 인라인 블록 탐지 (관리 파일 외의 곳에 upstream ollama_backend 가 있는지)
    local legacy
    legacy="$(detect_legacy_inline)"
    if [ -n "$legacy" ]; then
        if [ -f "$NGINX_MANAGED" ]; then
            # 관리 파일 + 레거시 둘 다 있으면 중복 upstream 위험
            ck_fail "레거시 인라인 블록과 관리 파일이 공존 — 'duplicate upstream' 위험:"
            echo "$legacy" | sed 's/^/        /'
            fix "레거시 파일에서 upstream ollama_backend {...} + listen ...:11434 server 블록 삭제 후 nginx -t"
        else
            # 관리 파일 없음 → 레거시가 현재 라이브 LB (정상 동작 중일 수 있음)
            ck_info "레거시 인라인 블록이 라이브 LB 로 동작 중 (관리 파일 미이행 상태):"
            echo "$legacy" | sed 's/^/        /'
            ck_info "setup_cluster.sh --apply 로 이행하면 이 블록을 관리 파일로 옮기라고 안내됩니다."
        fi
    else
        ck_ok "레거시 인라인 블록 없음 (중복 upstream 위험 없음)"
    fi
}

# === 5. 라운드로빈 분산 확인 (핵심 — 절대시각 기준) ==========================
#
# 교훈(2026-07-03): 여러 SSH 호출을 순차 실행하는 동안 'journalctl --since "N min ago"'
#   같은 상대시간을 쓰면 매 호출마다 기준점이 다시 계산돼 조회 창이 어긋난다
#   (→ B가 요청을 못 받았다고 오판). 반드시 양쪽을 '동일한 절대 시각' 문자열로 조회한다.
check_roundrobin() {
    step "6) 로드밸런서 + 라운드로빈 분산 확인"

    local n_workers=0 i
    for i in "${!ROLES[@]}"; do
        [ "${ROLES[$i]}" = "worker" ] && n_workers=$((n_workers + 1))
    done
    if [ "$n_workers" -eq 0 ]; then
        ck_info "단일 노드(워커 없음) — 분산 확인 불필요"
        return
    fi

    local lb="${LB_ADDR}:${LB_PORT}"
    if ! curl -sf "${LB_URL}/api/version" >/dev/null 2>&1; then
        ck_fail "로드밸런서 미응답 ($lb) — 분산 확인 불가"
        fix "master nginx 가 $lb 를 listen 하는지 확인: sudo nginx -T | grep -A2 'listen.*${LB_PORT}'"
        fix "이전 버전(관리망 IP:11434)으로 설치했다면 ./scripts/setup_cluster.sh --apply 로 다시 적용"
        return
    fi
    # 관리 호출 차단 확인 — 존재하지 않는 모델 이름이라 통과하더라도 지워지는 것은 없다(404).
    local code
    code="$(curl -s -o /dev/null -w '%{http_code}' -X DELETE "${LB_URL}/api/delete" \
            -H 'Content-Type: application/json' -d '{"name":"copal-diag-nonexistent"}' 2>/dev/null)"
    if [ "$code" = "403" ]; then
        ck_ok "LB 가 관리 호출(/api/delete)을 403 으로 막음"
    else
        ck_fail "LB 가 관리 호출을 막지 않음 (/api/delete → HTTP $code)"
        fix "관리 파일 $NGINX_MANAGED 를 현재 버전으로 다시 생성: ./scripts/setup_cluster.sh --apply"
    fi

    if [ "$LOADTEST" != true ]; then
        ck_info "--no-loadtest 지정 — 실제 요청 전송/분산 확인 생략"
        return
    fi

    # --- 로컬 journalctl 접근 방식 결정 (adm 그룹이면 sudo 불필요) ---
    local JCTL_LOCAL=""
    if journalctl -u ollama --no-pager -n1 >/dev/null 2>&1; then
        JCTL_LOCAL="journalctl"
    elif sudo -n journalctl -u ollama --no-pager -n1 >/dev/null 2>&1; then
        JCTL_LOCAL="sudo -n journalctl"
    fi
    if [ -z "$JCTL_LOCAL" ]; then
        ck_warn "로컬 journalctl 로그 접근 불가 (adm 그룹/ sudo 권한 없음) — 분산 카운트 생략"
        fix "adm 그룹 추가: sudo usermod -aG adm \$USER  (재로그인 필요)"
        return
    fi

    # (1) 시작 절대시각을 딱 한 번만 기록 — 모든 노드가 이 '동일한' 값을 공유.
    #     2초 backward 마진: A/B 시계 미세 skew 대비 (NTP 동기 가정하 소량 노이즈만 포함).
    local start_ts
    start_ts="$(date -d '2 seconds ago' '+%Y-%m-%d %H:%M:%S' 2>/dev/null)" \
        || start_ts="$(date '+%Y-%m-%d %H:%M:%S')"

    # (2) LB 로 테스트 요청 N개 전송.
    log "로드밸런서 $lb 로 테스트 요청 ${N_REQ}개 전송 중..."
    for ((i = 1; i <= N_REQ; i++)); do
        curl -s -o /dev/null "${LB_URL}/api/tags"
    done

    # (3) 로그 flush 대기.
    sleep 2

    # (4) 각 노드를 '동일한 start_ts' 절대시각 기준으로 카운트.
    local total=0 zero_nodes=() max_count=0 idx
    declare -a NODE_LABEL NODE_COUNT
    for idx in "${!ROLES[@]}"; do
        local role="${ROLES[$idx]}" mgmt="${MGMT[$idx]}" port="${PORT[$idx]}" cnt=0
        if [ "$role" = "master" ]; then
            cnt="$($JCTL_LOCAL -u ollama --since "$start_ts" --no-pager 2>/dev/null \
                    | grep -c 'GET.*api/tags')"
        else
            # 원격도 plain→sudo 폴백. start_ts 는 로컬에서 확장돼 '동일 리터럴 절대시각'으로 전달됨.
            local rcmd
            rcmd="if journalctl -u ollama --no-pager -n1 >/dev/null 2>&1; then J='journalctl'; "
            rcmd+="elif sudo -n journalctl -u ollama --no-pager -n1 >/dev/null 2>&1; then J='sudo -n journalctl'; "
            rcmd+="else echo __NOLOG__; exit 0; fi; "
            rcmd+="\$J -u ollama --since '$start_ts' --no-pager 2>/dev/null | grep -c 'GET.*api/tags'"
            cnt="$(timeout 15 ssh -p "$port" "${SSH_OPTS[@]}" "$mgmt" "$rcmd" 2>/dev/null)"
        fi
        [[ "$cnt" =~ ^[0-9]+$ ]] || cnt=0   # __NOLOG__ 등 비수치 방어
        NODE_LABEL+=("$role $mgmt"); NODE_COUNT+=("$cnt")
        total=$((total + cnt))
        [ "$cnt" -eq 0 ] && zero_nodes+=("$role $mgmt")
        [ "$cnt" -gt "$max_count" ] && max_count="$cnt"
    done

    # (5) 결과 출력 + 판정.
    for idx in "${!NODE_LABEL[@]}"; do
        ck_info "$(printf '%-24s api/tags 요청 %s건' "${NODE_LABEL[$idx]}" "${NODE_COUNT[$idx]}")"
    done
    log "합계 ${total}건 (전송 ${N_REQ}건 + 배경 노이즈 포함 가능)"

    if [ "$total" -eq 0 ]; then
        ck_fail "어떤 노드에서도 api/tags 로그가 안 잡힘 — LB/로그 경로 확인 필요"
        fix "LB가 실제로 요청을 라우팅하는지: curl -v ${LB_URL}/api/tags"
    elif [ "${#zero_nodes[@]}" -gt 0 ]; then
        ck_fail "요청을 하나도 못 받은 노드: ${zero_nodes[*]}"
        fix "해당 노드가 upstream 에 있는지 + 해당 Ollama 가 응답하는지 확인 (위 3번 항목 참고)"
    else
        # 쏠림 판정: 최다 노드가 전체의 90% 초과면 경고 (노드 2개 이상일 때만 의미)
        local max_pct=$(( max_count * 100 / total ))
        if [ "${#NODE_LABEL[@]}" -gt 1 ] && [ "$max_pct" -gt 90 ]; then
            ck_warn "분산 편중 — 한 노드가 전체의 ${max_pct}% 처리 (라운드로빈 zone 공유 확인 권장)"
            fix "nginx upstream 에 'zone ollama_backend_zone 64k;' 있는지 확인 (워커 프로세스간 상태 공유)"
        else
            ck_ok "모든 노드가 요청 수신 — 라운드로빈 분산 정상 (최다 노드 ${max_pct}%)"
        fi
    fi
}

# === 5. COPAL 이 LB 를 쓰는가 (.env) — 6) 보다 먼저 ============================
check_env() {
    step "5) COPAL 연결 (.env OLLAMA_HOST)"
    local n_workers=0 i
    for i in "${!ROLES[@]}"; do
        [ "${ROLES[$i]}" = "worker" ] && n_workers=$((n_workers + 1))
    done
    local state; state="$(env_ollama_host_state "$PROJECT_ROOT/.env" "$(get_master_mgmt)")"
    case "$state" in
        ok)    ck_ok "OLLAMA_HOST=${LB_URL} — COPAL 이 로드밸런서를 쓴다" ;;
        stale) ck_fail "OLLAMA_HOST 가 옛 LB(관리망 IP:11434)를 가리킴 — 현재 버전은 ${LB_URL} 에만 뜬다"
               fix ".env 를 OLLAMA_HOST=${LB_URL} 로 바꾸고 ./scripts/restart.sh" ;;
        local) if [ "$n_workers" -gt 0 ]; then
                   ck_warn "OLLAMA_HOST 가 localhost:11434 — 클러스터가 있어도 요청은 마스터 로컬 Ollama 로만 간다"
                   fix ".env 에 OLLAMA_HOST=${LB_URL} 를 넣고 ./scripts/restart.sh (전체)"
               else
                   ck_info "단일 노드 — localhost:11434 그대로 사용 중"
               fi ;;
        *)     ck_warn "OLLAMA_HOST 가 LB 도 로컬도 아닌 주소 — 의도한 설정인지 확인" ;;
    esac
}

# === 메인 ===================================================================
main_diag() {
    require_linux_platform
    CONF="$CLUSTER_CONF_DEFAULT"
    N_REQ=20
    LOADTEST=true
    while [ $# -gt 0 ]; do
        case "$1" in
            --config)          shift; CONF="$1" ;;
            -n|--requests)     shift; N_REQ="$1" ;;
            --no-loadtest)     LOADTEST=false ;;
            -h|--help)         grep "^#" "$0" | head -30; exit 0 ;;
            *) err "알 수 없는 인자: $1"; exit 1 ;;
        esac
        shift
    done
    if ! [[ "$N_REQ" =~ ^[0-9]+$ ]] || [ "$N_REQ" -lt 1 ]; then
        err "--requests 값은 1 이상의 정수여야 합니다: '$N_REQ'"; exit 1
    fi

    echo -e "\033[1;36m╔══════════════════════════════════════════════════╗\033[0m"
    echo -e "\033[1;36m║  COPAL 클러스터 진단 (읽기 전용 — 변경 없음)     ║\033[0m"
    echo -e "\033[1;36m╚══════════════════════════════════════════════════╝\033[0m"

    # 1번은 실패 시 이후 점검이 무의미하므로 여기서 중단.
    if ! check_conf; then
        echo ""
        err "cluster.conf 문제로 이후 점검을 진행할 수 없습니다."
        echo -e "\n요약: \033[0;32m${N_OK} 정상\033[0m / \033[0;33m${N_WARN} 경고\033[0m / \033[0;31m${N_FAIL} 실패\033[0m"
        exit 1
    fi
    check_ssh
    check_ollama
    check_nginx
    check_env
    check_roundrobin

    # === 요약 ===
    echo ""
    step "진단 요약"
    local total=$((N_OK + N_FAIL))   # 합/불 판정 항목 (info/warn 제외한 명확한 항목 수)
    echo -e "  \033[0;32m${N_OK}\033[0m/\033[1m${total}\033[0m 항목 정상"
    [ "$N_WARN" -gt 0 ] && echo -e "  \033[0;33m${N_WARN}\033[0m 항목 경고 (동작은 가능하나 주의)"
    if [ "$N_FAIL" -gt 0 ]; then
        echo -e "  \033[0;31m${N_FAIL}\033[0m 항목 실패 — 위 → 안내를 따라 해결하세요."
        exit 1
    fi
    echo -e "  \033[0;32m클러스터 정상\033[0m"
    exit 0
}

if [ "${BASH_SOURCE[0]}" = "${0}" ]; then
    main_diag "$@"
fi

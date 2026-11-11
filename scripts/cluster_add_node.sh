#!/bin/bash
#
# cluster_add_node.sh — 기존 클러스터에 워커 노드 1개 추가 (dry-run 기본)
#
# 사용법:
#   ./scripts/cluster_add_node.sh <역할> <관리망IP> <고속망IP> <SSH포트>            # dry-run
#   ./scripts/cluster_add_node.sh worker 10.0.0.13 10.0.100.3 22 --apply
#   ./scripts/cluster_add_node.sh worker <mgmt> <fast> <port> --config PATH
#
# 동작:
#   - cluster.conf 에 새 노드 줄을 추가하고, 그 노드에 대해서만 setup의 2~4단계 수행.
#   - 기존 노드는 건드리지 않음 — nginx upstream에 새 server 줄만 추가되도록 전체 블록 재생성.
#   - dry-run 기본. --apply 없이는 아무것도 바꾸지 않음.
#   - 새 노드가 이미 존재하면 멱등적으로 거부(중복 추가 방지).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# 함수 라이브러리 로드 (source 시 main 미실행)
# shellcheck source=/dev/null
source "$SCRIPT_DIR/setup_cluster.sh"

main_add() {
    require_linux_platform
    DRY_RUN=true
    local conf="$CLUSTER_CONF_DEFAULT"
    local pos=()
    while [ $# -gt 0 ]; do
        case "$1" in
            --apply)  DRY_RUN=false ;;
            --config) shift; conf="$1" ;;
            -h|--help) grep "^#" "$0" | head -20; exit 0 ;;
            -*) err "알 수 없는 옵션: $1"; exit 1 ;;
            *) pos+=("$1") ;;
        esac
        shift
    done

    if [ "${#pos[@]}" -ne 4 ]; then
        err "인자 4개 필요: <역할> <관리망IP> <고속망IP> <SSH포트>"
        err "  예: ./scripts/cluster_add_node.sh worker 10.0.0.13 10.0.100.3 22"
        exit 1
    fi
    local n_role="${pos[0]}" n_mgmt="${pos[1]}" n_fast="${pos[2]}" n_port="${pos[3]}"

    if [ "$n_role" != "worker" ]; then
        err "추가할 수 있는 역할은 'worker' 뿐입니다 (master는 정확히 1개여야 함)."
        exit 1
    fi
    _valid_ip "$n_mgmt" || { err "관리망IP 형식 오류: '$n_mgmt'"; exit 1; }
    _valid_ip "$n_fast" || { err "고속망IP 형식 오류: '$n_fast'"; exit 1; }
    [[ "$n_port" =~ ^[0-9]+$ ]] || { err "SSH포트 오류: '$n_port'"; exit 1; }

    if [ "$DRY_RUN" = true ]; then
        echo -e "\033[1;32m[DRY-RUN 모드]\033[0m 아무것도 변경하지 않습니다. 실제 적용은 --apply."
    else
        echo -e "\033[1;31m[APPLY 모드]\033[0m 노드 추가를 실제로 적용합니다."
    fi

    parse_conf "$conf" || exit 1

    # 중복 검사 (관리망 또는 고속망 IP 겹침)
    local i
    for i in "${!ROLES[@]}"; do
        if [ "${MGMT[$i]}" = "$n_mgmt" ] || [ "${FAST[$i]}" = "$n_fast" ]; then
            err "이미 존재하는 노드입니다 (mgmt=${MGMT[$i]} fast=${FAST[$i]}). 추가 취소."
            err "  capacity/설정만 갱신하려면 setup_cluster.sh 를 다시 실행하세요."
            exit 1
        fi
    done

    step "새 노드 pre-flight 체크"
    preflight_node "$n_role" "$n_mgmt" "$n_fast" "$n_port"
    local pf=$?
    if [ "$pf" -eq 1 ]; then
        err "새 노드 접속 불가 — 위 안내 해결 후 다시 시도하세요."
        [ "$DRY_RUN" != true ] && exit 1
        warn "dry-run이므로 계획만 계속 표시합니다."
    fi

    # 새 줄을 반영한 임시 설정으로 전체 노드 파싱 → nginx 블록 재생성
    local tmpconf; tmpconf="$(mktemp)"
    cat "$conf" > "$tmpconf"
    printf '%s  %s  %s  %s\n' "$n_role" "$n_mgmt" "$n_fast" "$n_port" >> "$tmpconf"
    parse_conf "$tmpconf" || { rm -f "$tmpconf"; exit 1; }
    rm -f "$tmpconf"

    step "nginx upstream 재생성 (전체 ${#ROLES[@]}개 노드, 새 노드 포함)"
    local block; block="$(generate_ollama_block)"
    if [ "$DRY_RUN" = true ]; then
        plan "cluster.conf 에 추가할 줄:"
        plan "  $n_role  $n_mgmt  $n_fast  $n_port"
        plan "$NGINX_MANAGED 에 쓸 전체 블록:"
        echo "$block" | sed 's/^/      /'
    else
        printf '%s  %s  %s  %s\n' "$n_role" "$n_mgmt" "$n_fast" "$n_port" >> "$conf"
        log "cluster.conf 에 새 노드 기록"
        apply_nginx "$block" || { err "nginx 적용 실패"; exit 1; }
    fi

    step "새 노드 Ollama 설치"
    local det np ml models
    det="$(remote_detect "$n_role" "$n_mgmt" "$n_port")"
    np="${det% *}"; ml="${det#* }"
    mapfile -t models < <(get_master_models)
    node_install "$n_role" "$n_mgmt" "$n_fast" "$n_port" "$np" "$ml" "${models[@]}"

    step "cluster_capacity.conf 갱신"
    write_capacity_conf "$CAPACITY_CONF_DEFAULT"

    step "완료"
    if [ "$DRY_RUN" = true ]; then
        log "dry-run 종료 — 변경 없음. 실제 적용: 위 명령에 --apply 추가"
    else
        log "노드 추가 완료: $n_mgmt (고속망 $n_fast)"
    fi
}

if [ "${BASH_SOURCE[0]}" = "${0}" ]; then
    main_add "$@"
fi

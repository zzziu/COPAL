#!/bin/bash
#
# cluster_remove_node.sh — 클러스터에서 워커 노드 1개 제거 (dry-run 기본)
#
# 사용법:
#   ./scripts/cluster_remove_node.sh <관리망IP>              # dry-run
#   ./scripts/cluster_remove_node.sh 10.0.0.12 --apply
#   ./scripts/cluster_remove_node.sh <mgmt> --config PATH
#
# 동작:
#   - cluster.conf 에서 해당 노드 줄을 제거하고 nginx upstream을 재생성(그 server 줄만 빠짐).
#   - master는 제거 불가 (COPAL 본체가 도는 노드).
#   - 제거된 노드의 Ollama는 중단/삭제하지 않음 — 로드밸런서에서만 제외 (필요 시 수동 정리 안내).
#   - dry-run 기본. --apply 없이는 아무것도 바꾸지 않음.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/setup_cluster.sh"

main_remove() {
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

    if [ "${#pos[@]}" -ne 1 ]; then
        err "인자 1개 필요: <관리망IP> (제거할 노드)"
        err "  예: ./scripts/cluster_remove_node.sh 10.0.0.12"
        exit 1
    fi
    local target="${pos[0]}"

    if [ "$DRY_RUN" = true ]; then
        echo -e "\033[1;32m[DRY-RUN 모드]\033[0m 아무것도 변경하지 않습니다. 실제 적용은 --apply."
    else
        echo -e "\033[1;31m[APPLY 모드]\033[0m 노드 제거를 실제로 적용합니다."
    fi

    parse_conf "$conf" || exit 1

    # 대상 노드 탐색
    local i idx=-1
    for i in "${!ROLES[@]}"; do
        [ "${MGMT[$i]}" = "$target" ] && idx=$i
    done
    if [ "$idx" -lt 0 ]; then
        err "설정에 없는 노드입니다: $target"
        err "  현재 노드:"
        for i in "${!ROLES[@]}"; do err "    ${ROLES[$i]}  ${MGMT[$i]}"; done
        exit 1
    fi
    if [ "${ROLES[$idx]}" = "master" ]; then
        err "master 노드($target)는 제거할 수 없습니다 — COPAL 본체가 도는 노드입니다."
        exit 1
    fi
    local r_fast="${FAST[$idx]}" r_port="${PORT[$idx]}"

    # 남은 노드로 임시 설정 구성 → nginx 블록 재생성
    local tmpconf; tmpconf="$(mktemp)"
    for i in "${!ROLES[@]}"; do
        [ "$i" -eq "$idx" ] && continue
        printf '%s  %s  %s  %s\n' "${ROLES[$i]}" "${MGMT[$i]}" "${FAST[$i]}" "${PORT[$i]}" >> "$tmpconf"
    done
    parse_conf "$tmpconf" || { rm -f "$tmpconf"; exit 1; }

    step "nginx upstream 재생성 (제거 후 ${#ROLES[@]}개 노드)"
    local block; block="$(generate_ollama_block)"
    if [ "$DRY_RUN" = true ]; then
        plan "cluster.conf 에서 제거할 노드: ${target} (고속망 ${r_fast})"
        plan "$NGINX_MANAGED 에 쓸 블록 (해당 server 줄 제외됨):"
        echo "$block" | sed 's/^/      /'
        rm -f "$tmpconf"
    else
        # 원자적으로 conf 교체
        cp "$tmpconf" "$conf"
        rm -f "$tmpconf"
        log "cluster.conf 에서 노드 제거"
        apply_nginx "$block" || { err "nginx 적용 실패"; exit 1; }
        write_capacity_conf "$CAPACITY_CONF_DEFAULT"
    fi

    step "완료"
    log "로드밸런서에서 제외됨: $target"
    if [ "${#ROLES[@]}" -eq 1 ]; then
        log "워커가 없는 단일 노드가 됩니다$([ "$DRY_RUN" = true ] && echo '(적용 시)'). .env 의 OLLAMA_HOST 는 ${LB_URL} 그대로 둬도 되고(마스터만 거침),"
        log "  http://localhost:11434 로 되돌려도 됩니다 — 바꾸면 ./scripts/restart.sh 로 반영."
    fi
    warn "이 노드의 Ollama 서비스는 자동으로 중단하지 않았습니다."
    warn "  완전히 정리하려면 원격 노드에서 수동 실행:"
    warn "    ssh -p $r_port $target 'sudo systemctl stop ollama'"
    if [ "$DRY_RUN" = true ]; then
        log "dry-run 종료 — 변경 없음. 실제 적용: 위 명령에 --apply 추가"
    fi
}

if [ "${BASH_SOURCE[0]}" = "${0}" ]; then
    main_remove "$@"
fi

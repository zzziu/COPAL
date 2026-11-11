#!/bin/bash
#
# COPAL — One-command installer for local lab deployment
#
# Usage:
#   ./scripts/install.sh             # Full install (Python + Ollama + models + R for Builder)
#   ./scripts/install.sh --no-r      # Skip R/Bioconductor (COPAL Apps only, no Builder preview)
#   ./scripts/install.sh --no-models # Skip Ollama model downloads
#   ./scripts/install.sh --with-media # Also download the promo video (GitHub Release asset)
#   ./scripts/install.sh --with-analysis # Also install the data-analysis environment (./aenv, ~3.5GB)
#
# Requirements:
#   - Ubuntu/Debian Linux (amd64 or arm64)
#   - sudo is optional: without it R, pandoc and fonts come from conda-forge into the project
#     and your home directory; only installing Ollama itself needs root (without it the
#     install continues and prints what to ask an administrator for)
#   - --with-analysis needs Linux kernel 6.7+ (Landlock ABI 4); on older kernels it is skipped
#   - conda is optional: Miniforge is installed into $HOME/miniforge3 if conda/mamba is missing
#   - ~60 GB free disk (mostly for Ollama models)
#   - R annotation data (org.Hs.eg.db etc.) is fetched from the galaxyproject mirror when it is
#     reachable, because bioconductor.org can be very slow from some networks; md5 checks are
#     unchanged. COPAL_BIOC_MIRROR=off keeps the original bioconductor.org-first order.
#

set -e

# === Args ===
SKIP_R=false
SKIP_MODELS=false
WITH_MEDIA=false
WITH_ANALYSIS=false
for arg in "$@"; do
    case "$arg" in
        --no-r)      SKIP_R=true ;;
        --no-models) SKIP_MODELS=true ;;
        --with-media) WITH_MEDIA=true ;;
        --with-analysis) WITH_ANALYSIS=true ;;
        -h|--help)
            grep "^#" "$0" | head -20
            exit 0
            ;;
    esac
done

# === Paths ===
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

log() {
    echo -e "\033[0;36m[install]\033[0m $*"
}

step() {
    echo ""
    echo -e "\033[1;33m==>\033[0m \033[1m$*\033[0m"
}

warn() {
    echo -e "\033[0;33m[warn]\033[0m $*"
}

err() {
    echo -e "\033[0;31m[error]\033[0m $*" >&2
}

# R 주석 데이터(org.*.eg.db, GO.db …)를 bioconductor.org 대신 galaxyproject 미러에서 받게 한다.
# $1 = conda prefix, 나머지 = 그 환경이 쓸 판 고정(r-base=… 등). 자세한 이유는 scripts/bioc_mirror.py.
# 미러에 접속되지 않거나 COPAL_BIOC_MIRROR=off 이면 bioconductor.org 우선으로 둔다 — 이전 실행이 바꿔 둔
# 파일이 있으면 되돌린다. post-link 는 첫 주소 연결에 실패하면 다음 주소로 넘어가지 못하고 죽기 때문이다.
prefer_bioc_mirror() {
    local p="$1" verb=create; shift
    local j="$p/share/bioconductor-data-packages/dataURLs.json"
    if [ "${COPAL_BIOC_MIRROR:-on}" = off ]; then
        [ -f "$j" ] && ./env/bin/python scripts/bioc_mirror.py --restore "$j"
        return 0
    fi
    if ! curl -sfI --max-time 10 -o /dev/null https://depot.galaxyproject.org/software/; then
        warn "galaxyproject 미러에 접속되지 않는다 — R 주석 데이터를 bioconductor.org 에서 받는다 (느릴 수 있다)"
        [ -f "$j" ] && ./env/bin/python scripts/bioc_mirror.py --restore "$j"
        return 0
    fi
    # 주소 목록 패키지(bioconductor-data-packages)를 본 설치보다 먼저 최신으로 둔다. 재실행이면 `update` —
    # `install` 은 이미 있으면 올리지 않아서, 본 설치가 새 판을 깔며 고친 파일을 원래 순서로 덮는다.
    if [ -f "$j" ]; then verb=update
    elif [ -d "$p/conda-meta" ]; then verb=install
    fi
    "$CONDA_BIN" "$verb" --prefix "$p" -y -c conda-forge -c bioconda bioconductor-data-packages "$@" \
        || { warn "미러 준비 실패 — 원래 주소로 진행한다"; return 0; }
    if ./env/bin/python scripts/bioc_mirror.py "$j"; then
        log "R 주석 데이터는 galaxyproject 미러에서 받는다 (md5 검증은 그대로)"
    else
        warn "미러 준비 실패 — 원래 주소로 진행한다"
    fi
}

# === 0. OS / architecture guard ===
# COPAL targets NVIDIA DGX Spark and standard Linux servers only. Windows and
# macOS are not supported and there are no plans to add support — this check
# fails fast with a clear message instead of limping through apt/systemd steps
# that don't exist on those platforms.
OS="$(uname -s)"
ARCH="$(uname -m)"
if [ "$OS" != "Linux" ]; then
    err "COPAL is Linux-only. Detected OS: '$OS'."
    err "  macOS and Windows are not supported — no support is planned."
    err "  Please run this on Ubuntu/Debian Linux (x86_64 or aarch64),"
    err "  e.g. an NVIDIA DGX Spark. Windows users: install via WSL2 with"
    err "  an Ubuntu distro, then run this script inside WSL2."
    exit 1
fi
case "$ARCH" in
    x86_64|aarch64) : ;;
    *)
        err "Unsupported CPU architecture: '$ARCH'."
        err "  COPAL supports only x86_64 (amd64) and aarch64 (arm64, incl. DGX Spark)."
        exit 1
        ;;
esac
log "Platform OK: $OS / $ARCH"

# === 1. Sanity checks ===
step "Step 1/7: Sanity checks"

# Do we have usable sudo? Everything below degrades gracefully when we don't,
# so COPAL can be installed on a machine where the user is not an admin.
HAVE_SUDO=false
if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    HAVE_SUDO=true
    log "passwordless sudo available"
elif command -v sudo >/dev/null 2>&1; then
    # sudo exists but will prompt. Non-interactive steps must not hang on it.
    if [ -t 0 ]; then
        HAVE_SUDO=true
        log "sudo available (will prompt for password)"
    else
        warn "sudo needs a password but this is not an interactive shell — using no-sudo path"
    fi
else
    warn "sudo not found — using no-sudo path (conda-provided R/pandoc/fonts)"
fi

# conda/mamba. If absent, install Miniforge into the user's home — no root
# needed. Previously this was a hard error, which made COPAL uninstallable for
# anyone who did not already run a conda distribution.
CONDA_BIN=""
for c in mamba conda; do
    if command -v "$c" >/dev/null 2>&1; then CONDA_BIN="$(command -v "$c")"; break; fi
done

if [ -z "$CONDA_BIN" ]; then
    for p in "$HOME/miniforge3" "$HOME/mambaforge" "$HOME/miniconda3" "$HOME/anaconda3" /opt/conda; do
        if [ -x "$p/bin/conda" ]; then
            CONDA_BIN="$p/bin/$( [ -x "$p/bin/mamba" ] && echo mamba || echo conda )"
            break
        fi
    done
fi

if [ -z "$CONDA_BIN" ]; then
    warn "conda/mamba not found — installing Miniforge to \$HOME/miniforge3 (no root required)"
    MF_ARCH="$(uname -m)"
    MF_URL="https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-${MF_ARCH}.sh"
    MF_TMP="$(mktemp -d)"
    if ! curl -fsSL -o "$MF_TMP/miniforge.sh" "$MF_URL"; then
        err "Miniforge download failed: $MF_URL"
        err "Install Miniforge manually, then re-run: https://github.com/conda-forge/miniforge"
        rm -rf "$MF_TMP"
        exit 1
    fi
    # -b: batch, does not touch the user's shell rc files.
    bash "$MF_TMP/miniforge.sh" -b -p "$HOME/miniforge3"
    rm -rf "$MF_TMP"
    CONDA_BIN="$HOME/miniforge3/bin/mamba"
    log "Miniforge installed at \$HOME/miniforge3"
    log "  (shell rc untouched — this installer calls it by absolute path)"
fi

log "conda/mamba: $CONDA_BIN ($("$CONDA_BIN" --version 2>&1 | head -1))"

# === 2. Conda environment ===
step "Step 2/7: Create Python 3.11 conda environment at ./env"

if [ -d "./env" ]; then
    log "./env already exists — reusing"
else
    "$CONDA_BIN" create --prefix ./env python=3.11 -y
fi

# === 3. Python dependencies ===
step "Step 3/7: Install Python dependencies"

PYTHON="./env/bin/python"
"$PYTHON" -m pip install --upgrade pip
"$PYTHON" -m pip install -r requirements.txt
# Builder extras
"$PYTHON" -m pip install psutil python-docx

# === 4. System packages ===
step "Step 4/7: System packages (pandoc, R deps)"

if [ "$HAVE_SUDO" = true ] && command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -qq || warn "apt-get update failed — continuing"
    sudo apt-get install -y pandoc curl fonts-nanum || warn "apt install failed — will fall back to conda"
    if [ "$SKIP_R" = false ]; then
        # R + headers for common Bioconductor deps
        sudo apt-get install -y \
            r-base r-base-dev \
            libcurl4-openssl-dev libxml2-dev \
            libfontconfig1-dev libharfbuzz-dev libfribidi-dev \
            libpng-dev libtiff5-dev libjpeg-dev \
            libssl-dev || warn "R apt install failed — will fall back to conda"
    fi
fi

# --- No-sudo fallbacks -------------------------------------------------------
# Everything below installs into the project or the user's home, so a plain
# unprivileged account can complete the install. Each block is a no-op when the
# apt path above already provided the tool.

# pandoc — needed by htmlwidgets::saveWidget(selfcontained=TRUE) for Plotly HTML
# R 단계(Step 6)가 conda 로 ./renv 를 만들 때는 pandoc 도 함께 넣는다. 그 경로가
# 아니면(R 을 건너뛰거나 시스템 R 이 있으면) 여기서 따로 설치한다 — ./renv 가 아직
# 없으면 install 이 아니라 create 를 불러야 한다.
if ! command -v pandoc >/dev/null 2>&1 && [ ! -x ./renv/bin/pandoc ]; then
    if [ "$SKIP_R" = false ] && ! command -v Rscript >/dev/null 2>&1; then
        # Step 6 이 conda 로 R 을 설치하는 경로(시스템 R 없음)에서만 pandoc 이 함께 들어온다.
        log "pandoc not on PATH — will be installed with the R stack into ./renv (Step 6)"
    else
        log "pandoc not on PATH — installing via conda into ./renv"
        if [ -d ./renv ]; then
            "$CONDA_BIN" install --prefix ./renv -y -c conda-forge pandoc \
                || warn "pandoc install failed — Plotly HTML preview will be degraded"
        else
            "$CONDA_BIN" create --prefix ./renv -y -c conda-forge pandoc \
                || warn "pandoc install failed — Plotly HTML preview will be degraded"
        fi
    fi
fi

# Korean fonts for PDF export. `apt-get download` needs no root: it only fetches
# the .deb, which we then unpack into the user's font dir.
NANUM_USER_DIR="$HOME/.local/share/fonts"
if [ ! -f /usr/share/fonts/truetype/nanum/NanumGothic.ttf ] \
   && [ ! -f "$NANUM_USER_DIR/NanumGothic.ttf" ]; then
    if command -v apt-get >/dev/null 2>&1 && command -v dpkg-deb >/dev/null 2>&1; then
        log "Installing NanumGothic fonts into $NANUM_USER_DIR (no root)"
        FONT_TMP="$(mktemp -d)"
        (
            cd "$FONT_TMP" || exit 1
            apt-get download fonts-nanum >/dev/null 2>&1 || exit 1
            dpkg-deb -x fonts-nanum_*.deb x || exit 1
            mkdir -p "$NANUM_USER_DIR"
            find x -name 'NanumGothic.ttf' -o -name 'NanumGothicBold.ttf' \
                | xargs -I{} cp {} "$NANUM_USER_DIR/"
        ) || warn "Nanum font install failed — Korean PDF export will be degraded"
        rm -rf "$FONT_TMP"
    else
        warn "Cannot fetch Nanum fonts — Korean PDF export will be degraded"
    fi
fi

# === 5. Ollama ===
step "Step 5/7: Install Ollama + pull models"
log "Gemma 3 is provided under and subject to the Gemma Terms of Use: https://gemma.ai/resources/terms/"
log "By downloading it you accept those terms, including the Gemma Prohibited Use Policy."

# Ollama 설치만 root 가 필요하다. 설치하지 못해도 여기서 끝내지 않는다 — 뒤의 R·.env 단계는
# root 없이 되고, Ollama 는 관리자가 나중에 넣거나 OLLAMA_HOST 로 다른 서버를 가리키면 된다.
OLLAMA_MISSING_HINT=""
if ! command -v ollama >/dev/null 2>&1; then
    if [ "$HAVE_SUDO" = true ] || [ "$(id -u)" -eq 0 ]; then
        log "Installing Ollama..."
        curl -fsSL https://ollama.com/install.sh | sh || true
    else
        warn "Ollama is not installed and installing it needs root — skipping."
    fi
    # `curl | sh` can succeed (exit 0) even when the download failed partway
    # or the installer itself errored — the shell only sees its own exit code,
    # not curl's. Re-check that ollama actually landed on PATH before moving on.
    if command -v ollama >/dev/null 2>&1; then
        log "Ollama installed: $(ollama --version 2>&1 | head -1)"
    else
        warn "Ollama is not available — install continues without it (models are not pulled)."
        OLLAMA_MISSING_HINT="1"
    fi
else
    log "Ollama already installed: $(ollama --version 2>&1 | head -1)"
fi

# Apply performance tuning (systemd override)
#
# 이 블록은 세 가지가 어긋나 있었다.
#
# 1. 위에서 HAVE_SUDO 를 판별해 놓고 여기만 게이트가 없었다. sudo 가 없거나
#    거부되면 `set -e` 때문에 설치가 여기서 죽는데, .env 생성(Step 7)이 그
#    뒤에 있다. .env 가 없으면 systemd 유닛의 EnvironmentFile= 이 실패해
#    재부팅 후 아무것도 뜨지 않는다. 모델 pull 과 같은 방식으로 실패를 모은다.
#
# 2. `sudo systemctl restart ollama` 는 공유 호스트에서 남의 작업을 끊는다.
#    설치 스크립트가 말없이 할 일이 아니다. 안내만 하고 실행하지 않는다.
#
# 3. OLLAMA_ORIGINS=* 는 브라우저 CORS 설정인데 COPAL 은 Ollama 를 서버에서
#    httpx 로만 부른다(agents/base/llm_client.py). 브라우저에서 부르는 코드가
#    한 줄도 없으므로 필요 없고, 공유 호스트에서는 근거 없는 완화다. 넣지 않는다.
#
# 파일명은 tune_ollama.sh 와 맞춘다 — 자세한 이유는 그 스크립트 주석 참고.
OLLAMA_TUNE_HINT=""
if [ -d /etc/systemd/system ] && [ -f /etc/systemd/system/ollama.service ]; then
    OVERRIDE_DIR="/etc/systemd/system/ollama.service.d"
    OVERRIDE_FILE="$OVERRIDE_DIR/copal-override.conf"
    LEGACY_OVERRIDE="$OVERRIDE_DIR/override.conf"

    if [ -f "$LEGACY_OVERRIDE" ]; then
        warn "옛 설치가 남긴 $LEGACY_OVERRIDE 가 있다."
        warn "  systemd 는 drop-in 을 파일명 사전순으로 병합하므로 그 파일이"
        warn "  copal-override.conf 보다 나중에 적용돼 이긴다. 확인 후 지울 것:"
        warn "    sudo rm $LEGACY_OVERRIDE && sudo systemctl daemon-reload"
    fi

    if [ "$HAVE_SUDO" != true ]; then
        warn "sudo 권한이 없어 Ollama 성능 튜닝을 건너뛴다 (설치는 계속한다)."
        OLLAMA_TUNE_HINT="sudo ./scripts/tune_ollama.sh"
    elif [ -f "$OVERRIDE_FILE" ]; then
        log "Ollama override already present — skipping"
    else
        # Auto-detect concurrency settings from hardware (no DGX Spark hardcoding).
        # detect_resources.sh emits KEY=VALUE on stdout, diagnostics on stderr.
        eval "$(bash "$SCRIPT_DIR/detect_resources.sh" 2>/dev/null)"
        : "${OLLAMA_NUM_PARALLEL:=4}"       # fallback if detect failed
        : "${OLLAMA_MAX_LOADED_MODELS:=3}"
        log "Writing Ollama systemd override (NUM_PARALLEL=${OLLAMA_NUM_PARALLEL}, MAX_LOADED_MODELS=${OLLAMA_MAX_LOADED_MODELS}, KEEP_ALIVE=24h)"

        # `|| true` 가 아니라 실패를 모아 경고로 바꾼다 — set -e 아래에서
        # sudo 한 번 실패가 설치 전체를 끝내지 않게.
        if sudo mkdir -p "$OVERRIDE_DIR" 2>/dev/null \
           && sudo tee "$OVERRIDE_FILE" >/dev/null 2>&1 <<EOF
# COPAL 튜닝 (scripts/install.sh 가 생성) — 원복: sudo scripts/tune_ollama.sh --revert
[Service]
Environment="OLLAMA_NUM_PARALLEL=${OLLAMA_NUM_PARALLEL}"
Environment="OLLAMA_MAX_LOADED_MODELS=${OLLAMA_MAX_LOADED_MODELS}"
Environment="OLLAMA_KEEP_ALIVE=24h"
EOF
        then
            sudo systemctl daemon-reload 2>/dev/null || true
            log "Ollama override 작성 완료."
            # 재시작은 하지 않는다. 같은 호스트의 다른 사용자가 Ollama 를 쓰고
            # 있을 수 있고, 설치 스크립트가 말없이 끊을 일이 아니다.
            OLLAMA_TUNE_HINT="sudo systemctl restart ollama"
        else
            warn "Ollama override 작성 실패 — 설치는 계속한다."
            OLLAMA_TUNE_HINT="sudo ./scripts/tune_ollama.sh"
        fi
    fi
fi

pull_model_with_retry() {
    # Transient network blips shouldn't permanently skip a ~20 GB model with
    # just a warning — retry a couple of times before giving up.
    local model="$1" attempt=1 max_attempts=3
    while [ "$attempt" -le "$max_attempts" ]; do
        if ollama pull "$model"; then
            return 0
        fi
        warn "$model pull failed (attempt $attempt/$max_attempts)"
        attempt=$((attempt + 1))
        [ "$attempt" -le "$max_attempts" ] && sleep 5
    done
    warn "$model pull failed after $max_attempts attempts — skipping (pull it later with 'ollama pull $model')"
    return 1
}

if [ -n "$OLLAMA_MISSING_HINT" ]; then
    warn "Ollama missing: skipping model downloads"
elif [ "$SKIP_MODELS" = false ]; then
    log "Pulling LLM models (this may take 20-60 minutes, ~58 GB total)..."
    # NOTE: `|| true` is required. The script runs under `set -e`, so a bare
    # call to a function returning non-zero would abort the whole install —
    # skipping Step 6 (R packages) and the .env setup — which contradicts the
    # "skipping (pull it later)" message the helper prints. Failures are
    # collected and reported together at the end instead.
    FAILED_MODELS=()
    log "  - gemma3:latest (fast, ~5 GB)"
    pull_model_with_retry gemma3:latest   || FAILED_MODELS+=("gemma3:latest")
    log "  - gemma3:12b (balanced, ~12 GB)"
    pull_model_with_retry gemma3:12b      || FAILED_MODELS+=("gemma3:12b")
    log "  - gemma3:27b (reasoning, ~22 GB)"
    pull_model_with_retry gemma3:27b      || FAILED_MODELS+=("gemma3:27b")
    log "  - qwen3-coder:30b (COPAL Builder, ~19 GB)"
    pull_model_with_retry qwen3-coder:30b || FAILED_MODELS+=("qwen3-coder:30b")

    if [ ${#FAILED_MODELS[@]} -gt 0 ]; then
        warn "${#FAILED_MODELS[@]} model(s) could not be pulled — install continues."
        warn "  Retry them later with:"
        for m in "${FAILED_MODELS[@]}"; do
            warn "    ollama pull $m"
        done
    fi
else
    warn "--no-models: skipping Ollama model downloads"
fi

# === 6. R packages (for COPAL Builder sandbox) ===
step "Step 6/7: R + Bioconductor packages for COPAL Builder"

if [ "$SKIP_R" = true ]; then
    warn "--no-r: skipping R package install (Builder preview will be Python-only)"
elif command -v Rscript >/dev/null 2>&1; then
    # System R (apt) is present — use the source-install script as before.
    log "Installing R packages via install_r_packages.R — this takes 15-40 minutes..."
    Rscript scripts/install_r_packages.R || warn "Some R packages failed — check output"
else
    # No system R. Install R + the bioinformatics stack from conda-forge/bioconda
    # into a SEPARATE prefix (./renv). Two reasons:
    #   1. no root needed — works on any account
    #   2. mixing r-base/Bioconductor with the Python scientific stack in one
    #      prefix makes the solver fight over shared libs; separating them is
    #      markedly more reliable
    # These are prebuilt binaries, so this is minutes rather than the 30-60 the
    # source route takes.
    log "Rscript not found — installing R + Bioconductor via conda into ./renv (no root)"
    # Keep this list in sync with scripts/install_r_packages.R — the
    # --verify-only run below fails the step if the two ever drift apart.
    prefer_bioc_mirror ./renv r-base=4.4
    if "$CONDA_BIN" "$([ -d ./renv/conda-meta ] && echo install || echo create)" --prefix ./renv -y -c conda-forge -c bioconda \
        r-base=4.4 pandoc \
        r-ggplot2 r-dplyr r-tidyr r-readr r-tibble r-plotly r-htmlwidgets \
        r-pheatmap r-survival r-survminer r-ggrepel r-viridis r-cowplot \
        r-patchwork r-ggsignif r-ggridges r-upsetr r-broom r-scales r-circlize \
        r-rcolorbrewer r-corrplot r-ggtext r-ggalluvial r-ggvenn r-venndiagram \
        r-seurat r-wgcna \
        bioconductor-deseq2 bioconductor-edger bioconductor-limma \
        bioconductor-clusterprofiler bioconductor-enhancedvolcano \
        bioconductor-complexheatmap bioconductor-fgsea bioconductor-gsva \
        bioconductor-org.hs.eg.db
    then
        RENV_OK=true   # 사전 단계가 r-base 를 먼저 넣으므로 Rscript 존재만으로는 성공을 알 수 없다
        log "R stack installed at ./renv"
        log "  COPAL_R_BIN will be written to .env so the sandbox finds Rscript"
        # The source-install branch above ends with a presence check; this
        # branch needs the same one, or a package silently missing from the
        # conda list shows up only when generated R code gets rejected.
        if ! ./renv/bin/Rscript scripts/install_r_packages.R --verify-only; then
            warn "Some R packages expected by COPAL Builder are missing from ./renv"
            warn "  Generated code importing them will be rejected by _check_imports()."
        fi
    else
        warn "conda R install failed — Builder R preview will be unavailable"
        warn "  (COPAL Apps and Python previews are unaffected)"
    fi
fi

# === 7. Session store + reverse proxy + landing page ===
# 랜딩(/)·앱(/app/)·피드백(/api/feedback)을 한 주소로 내보내는 사용자 권한 nginx 와
# 세션 저장소 Redis 를 ./svc 에 둔다. 둘 다 sudo 없이 돌고, 시스템의 nginx·redis 와
# 포트가 겹치지 않는다(8088, 6390). 설정은 deploy/config/*.in 을 실행 시점에
# 렌더링하므로(scripts/proxy.sh, scripts/redis.sh) 저장소에 호스트 고유 값이 없다.
step "Step 7/7: Session store, reverse proxy, landing page"

if [ -x "./svc/sbin/nginx" ] && [ -x "./svc/bin/redis-server" ]; then
    log "./svc already has nginx + redis-server — reusing"
elif [ -d "./svc" ]; then
    "$CONDA_BIN" install --prefix ./svc -y -c conda-forge nginx redis-server \
        || warn "svc install failed — the app still works at :8501/app/ without them"
else
    "$CONDA_BIN" create --prefix ./svc -y -c conda-forge nginx redis-server \
        || warn "svc install failed — the app still works at :8501/app/ without them"
fi

if "$PYTHON" scripts/generate_landing.py; then
    log "  web/landing/index.html generated"
else
    warn "  landing generation failed — the app still works at /app/"
fi

if [ -x "./svc/bin/redis-server" ]; then
    ./scripts/redis.sh render && log "  config/redis.conf rendered"
fi

if [ -x "./svc/sbin/nginx" ]; then
    ./scripts/proxy.sh test >/dev/null 2>&1 \
        && log "  config/nginx.conf rendered and checked" \
        || warn "  nginx config test failed — run ./scripts/proxy.sh test to see why"
fi

# 홍보 영상 — 100MB 라 git 에 넣지 않고 GitHub Release 첨부 파일로 둔다. 없으면 랜딩의
# Intro 버튼과 About 영상 섹션이 저절로 숨으므로 선택 사항이다. 저장소가 private 이면
# 인증 없이 받을 수 없다 — 그때는 media/ 에 직접 복사한다.
# 한국어·영어 두 편을 받는다. 영어 영상이 없으면 영어 화면도 한국어 영상을 쓴다.
# COPAL_MEDIA_BASE 로 받을 곳을 바꿀 수 있다(COPAL_MEDIA_URL 은 한국어 영상 주소 — 이전 판과 호환).
if [ "$WITH_MEDIA" = true ]; then
    MEDIA_BASE="${COPAL_MEDIA_BASE:-https://github.com/zzziu/COPAL/releases/latest/download}"
    for MEDIA_LANG in ko en; do
        MEDIA_FILE="copal_promo_${MEDIA_LANG}.mp4"
        MEDIA_URL="$MEDIA_BASE/$MEDIA_FILE"
        if [ "$MEDIA_LANG" = ko ] && [ -n "${COPAL_MEDIA_URL:-}" ]; then
            MEDIA_URL="$COPAL_MEDIA_URL"
        fi
        if [ -f "media/$MEDIA_FILE" ]; then
            log "  media/$MEDIA_FILE already present — skipping download"
            continue
        fi
        mkdir -p media
        if curl -fL --retry 2 -o "media/$MEDIA_FILE.part" "$MEDIA_URL"; then
            mv "media/$MEDIA_FILE.part" "media/$MEDIA_FILE"
            log "  promo video ($MEDIA_LANG) downloaded to media/"
        else
            rm -f "media/$MEDIA_FILE.part"
            warn "  promo video ($MEDIA_LANG) download failed ($MEDIA_URL)"
            if [ "$MEDIA_LANG" = ko ]; then
                warn "  private repository? copy the file into media/ by hand — the app works without it"
            else
                warn "  the English interface falls back to the Korean video"
            fi
        fi
    done
fi

# 데이터 분석(local 전용) — RNA·단백질·VCF 고정 파이프라인용 R·bcftools·SnpEff 환경.
# 시스템 R 이 있어도 항상 ./aenv 를 쓴다. 이미 있으면 목록에 맞춰 갱신한다.
# 분석 작업 격리는 Landlock ABI 4 이상(리눅스 6.7+)이 필요하다. 낮으면 분석은 꺼진 채로 남으므로
# ~3.5GB 환경을 받지 않는다. 판정은 실행 때와 같은 함수(analysis/_launch.py)로 한다.
ANALYSIS_ABI=""
if [ "$WITH_ANALYSIS" = true ]; then
    ANALYSIS_ABI="$(./env/bin/python -I -c 'import sys; sys.path.insert(0, "analysis"); from _launch import landlock_abi; print(landlock_abi())' 2>/dev/null || echo 0)"
fi
if [ "$WITH_ANALYSIS" = true ] && [ "${ANALYSIS_ABI:-0}" -lt 4 ]; then
    step "Optional: data analysis environment (./aenv)"
    warn "Data analysis needs Linux kernel 6.7+ (Landlock ABI 4); this kernel is $(uname -r) (ABI ${ANALYSIS_ABI:-0})."
    warn "  Skipping ./aenv (~3.5GB). Re-run with --with-analysis after a kernel upgrade (e.g. Ubuntu 24.04)."
elif [ "$WITH_ANALYSIS" = true ]; then
    step "Optional: data analysis environment (./aenv)"
    prefer_bioc_mirror ./aenv r-base=4.4.3 python=3.11
    if [ -d "./aenv/conda-meta" ]; then
        # mamba 의 env update 는 확인을 물을 수 있어 -y 가 필요하지만, conda 의 env update 는
        # -y 를 모르고(unrecognized arguments) 묻지도 않는다. 받는 쪽만 붙인다. 배열이라 비어 있으면
        # 인자가 하나도 안 들어간다(문자열 ""을 넘기면 conda 가 빈 인자로 받아 실패한다).
        _yes=()
        "$CONDA_BIN" env update --help 2>&1 | grep -q -- '--yes' && _yes=(-y)
        "$CONDA_BIN" env update "${_yes[@]}" --prefix ./aenv -f scripts/analysis_env.yml \
            && log "  ./aenv updated" || warn "  ./aenv update failed — data analysis stays disabled"
    else
        "$CONDA_BIN" env create --prefix ./aenv -f scripts/analysis_env.yml \
            && log "  ./aenv created" || warn "  ./aenv install failed — data analysis stays disabled"
    fi
    # conda 는 post-link(주석 데이터 받기)가 실패해도 0 으로 끝날 수 있고, 사전 단계가 r-base 를 먼저
    # 넣어서 Rscript 는 본 설치가 실패해도 남는다 — 실제로 불러 봐야 쓸 수 있는지 안다.
    if ./aenv/bin/Rscript -e 'suppressMessages({library(DESeq2); library(limma); library(clusterProfiler); library(org.Hs.eg.db); library(org.Mm.eg.db); library(GO.db)})' \
        >/dev/null 2>&1; then
        AENV_OK=true
        log "  ./aenv R packages load"
        log "  VCF annotation also needs reference data (~3.6GB human, ~3.1GB mouse; run when convenient):"
        log "      ./scripts/fetch_annotation_db.sh GRCh38          # human"
        log "      ./scripts/fetch_annotation_db.sh GRCm39          # mouse"
    else
        warn "  ./aenv 의 R 패키지가 불러와지지 않는다 — 데이터 분석이 동작하지 않는다 (rm -rf ./aenv 후 다시 실행)"
    fi
fi

# === 8. .env file ===
step "Finalize: create .env if missing"

if [ ! -f .env ] && [ -f .env.example ]; then
    cp .env.example .env
    log "Created .env from .env.example"
fi

# Record host-specific paths the code cannot derive on its own. Written only
# when the fallback locations were actually used, and only if not already set,
# so re-running the installer never clobbers a hand-edited .env.
append_env_once() {
    local key="$1" value="$2"
    if [ -f .env ] && ! grep -qE "^${key}=" .env; then
        printf '\n# added by install.sh\n%s=%s\n' "$key" "$value" >> .env
        log "  .env: ${key}=${value}"
    fi
}

if [ "${RENV_OK:-false}" = true ] && [ -x "./renv/bin/Rscript" ]; then
    append_env_once COPAL_R_BIN "$(cd ./renv/bin && pwd)"
fi
if [ -f "$HOME/.local/share/fonts/NanumGothic.ttf" ] \
   && [ ! -f /usr/share/fonts/truetype/nanum/NanumGothic.ttf ]; then
    append_env_once COPAL_FONT_DIR "$HOME/.local/share/fonts"
fi
append_env_once DEPLOYMENT_MODE local

# === Done ===
step "Installation complete"
echo ""
echo "Next steps:"
echo "  1. Start everything:    ./scripts/boot.sh      (Redis → API/UI → proxy)"
_proxy_port="$(sed -n 's/^[[:space:]]*PROXY_PORT[[:space:]]*=[[:space:]]*\([0-9]*\).*/\1/p' .env 2>/dev/null | tail -n 1)"
echo "  2. Open browser:        http://localhost:${_proxy_port:-8088}/"
echo "  3. Run tests:           ./env/bin/python tests/test_phase2.py"
if [ "${AENV_OK:-false}" = true ]; then
echo "  4. VCF reference data:  ./scripts/fetch_annotation_db.sh GRCh38   (human, ~3.6GB; GRCm39 for mouse)"
fi
echo "  Update later:           ./scripts/update.sh"
echo ""
# 재부팅 후에도 뜨게 하려면 systemd 유닛을 따로 설치해야 한다.
echo "  (선택) 재부팅 후 자동 기동:  ./scripts/install_units.sh"
echo "         → 이후로는 start.sh/stop.sh 가 systemd 에 위임한다."
if [ -n "${OLLAMA_MISSING_HINT:-}" ]; then
    echo ""
    echo "  남은 작업 — Ollama 가 없습니다. 관리자에게 설치를 요청한 뒤 모델을 받으세요:"
    echo "      curl -fsSL https://ollama.com/install.sh | sh      (root 필요)"
    echo "      ollama pull gemma3:latest && ollama pull gemma3:12b && ollama pull gemma3:27b && ollama pull qwen3-coder:30b"
    echo "      (다른 서버의 Ollama 를 쓰려면 .env 의 OLLAMA_HOST 를 그 주소로 바꾸세요)"
fi
if [ -n "${OLLAMA_TUNE_HINT:-}" ]; then
    echo ""
    echo "  남은 작업 — Ollama 성능 설정을 적용하려면 편할 때 실행하세요:"
    echo "      ${OLLAMA_TUNE_HINT}"
    echo "      (공유 호스트일 수 있어 설치 스크립트가 임의로 재시작하지 않았습니다)"
fi
echo ""
echo "See README.md and docs/ for usage, configuration and operations."

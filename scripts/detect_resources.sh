#!/bin/bash
#
# detect_resources.sh — Detect hardware and derive Ollama concurrency settings.
#
# Usage:
#   ./scripts/detect_resources.sh          # print KEY=VALUE lines to stdout
#   eval "$(./scripts/detect_resources.sh)" # inject OLLAMA_* vars into caller
#
# Output (stdout, KEY=VALUE — one per line, nothing else):
#   OLLAMA_NUM_PARALLEL=N
#   OLLAMA_MAX_LOADED_MODELS=M
#
# Diagnostic detail goes to stderr only, so stdout stays safe for eval/source.
#
# Why not `free`?
#   `free` output is localized (e.g. Korean "메모리:" instead of "Mem:"), so
#   parsing it breaks. /proc/meminfo MemTotal is always ASCII/English.
#
# Why the GPU branching?
#   DGX Spark's GB10 (Grace Blackwell) uses unified memory — nvidia-smi reports
#   memory.total as "[N/A]" because there is no discrete VRAM. In that case we
#   size against system RAM, which the GPU shares.

# --- CPU ---
CPU_CORES=$(nproc)

# --- RAM (locale-safe via /proc/meminfo) ---
MEM_TOTAL_KB=$(grep MemTotal /proc/meminfo | awk '{print $2}')
MEM_TOTAL_GB=$((MEM_TOTAL_KB / 1024 / 1024))

# --- GPU detection ---
GPU_PRESENT=false
GPU_VRAM_GB=0
GPU_UNIFIED=false

GPU_COUNT=0

if command -v nvidia-smi >/dev/null 2>&1; then
    GPU_QUERY=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null)
    if [ -n "$GPU_QUERY" ]; then
        GPU_PRESENT=true
        # Sum VRAM across ALL GPUs, not just the first. Ollama distributes
        # models across every visible device, so a 2x48GB host has a 96GB pool
        # — reading only card 0 halves it and under-provisions the settings.
        GPU_VRAM_MB_TOTAL=0
        while IFS= read -r line; do
            v="$(echo "$line" | tr -d ' ')"
            [ -z "$v" ] && continue
            GPU_COUNT=$((GPU_COUNT + 1))
            if [[ "$v" =~ ^[0-9]+$ ]]; then
                GPU_VRAM_MB_TOTAL=$((GPU_VRAM_MB_TOTAL + v))
            else
                # "[N/A]" — unified memory GPU (GB10-class). Sizing falls back
                # to system RAM below, so stop summing VRAM.
                GPU_UNIFIED=true
            fi
        done <<< "$GPU_QUERY"
        GPU_VRAM_GB=$((GPU_VRAM_MB_TOTAL / 1024))
    fi
fi

# --- Effective memory pool used for the sizing decision ---
# unified-memory GPU  -> system RAM (GPU shares it)
# discrete GPU        -> VRAM
# no GPU              -> system RAM (conservative CPU-only lookup below still caps to 1)
if [ "$GPU_UNIFIED" = true ] || [ "$GPU_PRESENT" = false ]; then
    EFFECTIVE_POOL_GB=$MEM_TOTAL_GB
else
    EFFECTIVE_POOL_GB=$GPU_VRAM_GB
fi

# --- Lookup table (verified on DGX Spark: 119GB pool -> 4 / 3) ---
if [ "$GPU_PRESENT" = false ]; then
    # No GPU — CPU-only inference, keep it very conservative.
    NUM_PARALLEL=1
    MAX_LOADED_MODELS=1
elif [ "$EFFECTIVE_POOL_GB" -ge 100 ]; then
    NUM_PARALLEL=4
    MAX_LOADED_MODELS=3
elif [ "$EFFECTIVE_POOL_GB" -ge 64 ]; then
    NUM_PARALLEL=4
    MAX_LOADED_MODELS=2
elif [ "$EFFECTIVE_POOL_GB" -ge 32 ]; then
    NUM_PARALLEL=2
    MAX_LOADED_MODELS=1
else
    NUM_PARALLEL=1
    MAX_LOADED_MODELS=1
fi

# --- Output (stdout: KEY=VALUE only) ---
echo "OLLAMA_NUM_PARALLEL=$NUM_PARALLEL"
echo "OLLAMA_MAX_LOADED_MODELS=$MAX_LOADED_MODELS"

# --- Diagnostics (stderr only) ---
echo "# detect_resources: CPU=${CPU_CORES} cores, RAM=${MEM_TOTAL_GB}GB, GPU=${GPU_PRESENT} (count=${GPU_COUNT}, unified=${GPU_UNIFIED}, VRAM_total=${GPU_VRAM_GB}GB), decision_pool=${EFFECTIVE_POOL_GB}GB" >&2

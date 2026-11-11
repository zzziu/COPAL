# COPAL: AI Co-Scientist for Biology

**Multi-Agent Virtual Research Lab + Integrated Bioinformatics Code Generator**

A locally deployed AI research platform for the Korea Research Institute of Bioscience and Biotechnology (KRIBB). 54 registered agents collaborate across 8 research domains to answer biological questions, while the companion **COPAL Builder** generates and previews bioinformatics R/Python code — all running on your own hardware, with no data leaving the institute.

한국생명공학연구원(KRIBB) 연구자들을 위한 로컬 배포형 다중 에이전트 AI 연구 플랫폼. 54개 에이전트가 8개 연구 분야에서 협력하여 생물학적 질문에 답하고, 동반 도구인 Builder가 R/Python 코드를 생성·미리보기합니다. 모든 연산은 자체 서버에서 수행되며 데이터가 외부로 나가지 않습니다.

---

## Highlights

- **54 registered agents** across 8 KRIBB research streams (System 4 + Core 9 + Domain 37 + Insight 4)
- **45 validated story templates** (reproducible workflows)
- **Quantum demonstration layer (on by default)** — PennyLane 0.45 + lightning.qubit, four simulated qubits; QAOA in MolScreen and a quantum kernel in DrugTarget\_Score. Each circuit's output is reported in a field of its own and changes no score or ranking. Turn off with `QUANTUM_ENABLED=false`
- **COPAL Builder** — Qwen3-Coder:30B powered R/Python code generator with 3-layer sandboxed preview
- **Plan-approval step** — no external API is called until you approve the chosen workflow
- **Local deployment** on Ollama — no cloud, no data egress
- **OpenAPI Tool Registry** — every agent callable from OpenAI or Anthropic clients over HTTP
- **COPAL Insight** — turns your own analysis results (tables, figures) into an English manuscript draft
- **Landing page + in-app feedback** — feedback is stored on the server (optionally copied to Notion)
- **KO/EN bilingual UI**
- **Live resource monitor** (Sessions / CPU / Memory / GPU with warning tooltips)

---

## Quick Install (one command)

```bash
git clone https://github.com/zzziu/COPAL.git
cd COPAL
./scripts/install.sh
./scripts/boot.sh          # Redis → API/UI → reverse proxy
```

Then open **http://localhost:8088/** (landing) — the app is at **/app/**.

The installer handles everything: Python env, dependencies, system packages (pandoc + R headers), Ollama, LLM model pulls, Ollama systemd tuning, and a curated set of R/Bioconductor packages (DESeq2, edgeR, limma, ComplexHeatmap, ggridges, UpSetR, plotly, survival, etc. — ~30 covering common bioinformatics needs) plus the Python scientific stack (scipy, scikit-learn, scanpy, lifelines, biopython, ...) for the Builder sandbox. It also installs an unprivileged nginx and Redis into `./svc` and generates the landing page.

**Options:**
```bash
./scripts/install.sh --no-r        # Skip R (COPAL Apps works; Builder preview disabled for R)
./scripts/install.sh --no-models   # Skip Ollama model pulls (do them later with `ollama pull`)
./scripts/install.sh --with-media  # Also download the promo videos (Korean, English) from the GitHub Release (public repo only)
./scripts/install.sh --with-analysis  # Also install the data-analysis environment (./aenv, ~3.5 GB) — see Data analysis
```

**Requirements:**
- **Linux only** — Ubuntu or Debian, x86_64 or aarch64 (including NVIDIA DGX Spark). **Windows and macOS are not supported and there are no plans to add support.** Windows users: install [WSL2](https://learn.microsoft.com/windows/wsl/install) with an Ubuntu distro, then run the installer inside WSL2. `install.sh` checks the platform and exits with a clear message if run anywhere else.
- ~60 GB free disk (Ollama models are the bulk)
- 32 GB+ RAM; a GPU is strongly recommended for the 27B model
- Builder **Run Preview** and the Insight sandbox: Linux kernel 5.13+ with Landlock enabled (any Ubuntu 22.04+/Debian 12+). Without it the sandbox refuses to run; code generation and download still work
- Data analysis (`--with-analysis`) only: Linux kernel 6.7+ (Landlock ABI 4, e.g. Ubuntu 24.04). On older kernels the installer skips the ~3.5 GB analysis environment and the app shows why analysis is unavailable
- 30–60 minutes total (mostly downloads)

**Not required** (the installer handles their absence):
- *conda* — if `conda`/`mamba` is not found, Miniforge is installed into `$HOME/miniforge3` automatically. Your shell rc files are not modified.
- *root / sudo* — without it, R, pandoc and the Korean PDF fonts are installed from conda-forge and `apt-get download` into the project and your home directory instead of system paths. The one step that genuinely needs root is installing **Ollama** itself; if it is already present, no root is needed at all. If Ollama is missing and cannot be installed, the installer skips it and the model downloads, finishes the remaining steps, and prints what to ask an administrator for (or point `OLLAMA_HOST` in `.env` at another server's Ollama).

---

## Cluster / multi-node install (optional)

COPAL runs standalone on a single machine by default. If you have **2 or more Linux machines** (e.g. two NVIDIA DGX Spark units on a fast direct-attach or LAN link), you can extend a working single-node install into a load-balanced cluster — Ollama requests round-robin (load-aware, via nginx `least_conn`) across every node, and the capacity gate scales its thresholds with the number of nodes.

This is a **deliberate, separate, explicit step** — `install.sh` never auto-detects or silently sets up a cluster. You opt in only when you're ready:

```bash
# 1. On the master node (where COPAL itself runs), after a normal ./scripts/install.sh:
cp scripts/cluster.conf.example scripts/cluster.conf
# 2. Edit scripts/cluster.conf — one line per node: <role> <mgmt-ip> <fast-ip> <ssh-port>
#    Exactly one "master" line, any number of "worker" lines.

# 3. Preview the change (dry-run is the default — nothing is touched yet)
./scripts/setup_cluster.sh

# 4. Apply for real
./scripts/setup_cluster.sh --apply

# 5. Point COPAL at the load balancer (the script does not edit .env for you) and restart everything
#    — without this step COPAL keeps using the master's local Ollama and nothing is spread
echo 'OLLAMA_HOST=http://127.0.0.1:11435' >> .env   # or edit the existing line
./scripts/restart.sh                                 # all of it: the Builder UI holds its own LLM client

# 6. Verify the cluster end-to-end (read-only, safe to re-run anytime)
./scripts/cluster_diagnose.sh
```

- **Exposure:** the load balancer listens on the master's loopback only (`127.0.0.1:11435`) and proxies just the inference and read-only endpoints (`/api/generate`, `/api/chat`, `/api/embeddings`, `/api/tags`, `/api/show`, `/api/version`, ...). Model management calls (`/api/pull`, `/api/delete`, ...) get 403 and are done on each node with the `ollama` CLI. Nothing on the LAN can reach it. Workers bind Ollama to their fast-network address; if that link is a shared switch rather than a direct cable, allow only the master there (`sudo ufw allow from <master-fast-ip> to any port 11434 proto tcp`).
- **Models:** every model must be present on every node — a model pulled only on the master returns 404 when a request lands on a worker (re-run `cluster_add_node.sh` or pull on each node), and worker models load cold on their first request.
- **Upgrading** from a release whose balancer listened on the management IP: set `.env` to the loopback address first — `setup_cluster.sh --apply` refuses to run while `.env` still points at the old listener.

**Prerequisites for worker nodes:** passwordless SSH from the master (`ssh-copy-id`) and passwordless `sudo` on the worker, since the script installs Ollama and configures systemd remotely over SSH.

**Scaling in/out:** `./scripts/cluster_add_node.sh` / `./scripts/cluster_remove_node.sh` add or remove a node from an existing cluster (same dry-run-by-default / `--apply` convention). All cluster scripts are Linux-only, same as `install.sh`.

---

## Start, stop, update

```bash
./scripts/boot.sh           # everything: Redis → FastAPI + Streamlit (with model warmup) → proxy
./scripts/status.sh         # check API and UI
./scripts/restart.sh        # restart API + UI (with systemd units: the whole copal.target)
./scripts/stop.sh           # stop API + UI
./scripts/logs.sh ui        # tail UI log  (api for the API log)
./scripts/update.sh         # git pull + dependencies + landing + restart (see docs/OPERATIONS.md)
```

Then open **http://localhost:8088/**.

Ports come from `.env` (`API_PORT`, `STREAMLIT_PORT`, `PROXY_PORT`; defaults above), and the proxy and systemd units follow them — after changing them run `./scripts/proxy.sh reload`, or `./scripts/install_units.sh --apply` if you use the units.

The `.env` created from `.env.example` sets `BIND_HOST=127.0.0.1`, so API and UI are reachable only through the proxy on port 8088. If `BIND_HOST` is missing from `.env` (for example an `.env` carried over from an older install), `start.sh` falls back to `0.0.0.0` and both ports are open on every interface — add the line. Set `BIND_HOST=0.0.0.0` only behind a firewall.

If you installed the systemd units (`./scripts/install_units.sh`), `start.sh`/`stop.sh`/`restart.sh` hand over to `systemctl --user` and act on the whole `copal.target`, so a restart also briefly stops the proxy and Redis.

To start automatically after a reboot, install the systemd units with `./scripts/install_units.sh` (recommended), or add `@reboot /path/to/COPAL/scripts/boot.sh` to your crontab. With cron, enable `loginctl enable-linger` so the systemd user manager exists at boot: without it the Builder sandbox has no cgroup and caps its process count with `RLIMIT_NPROC` only (the preview shows a warning).

### Optional services

None of these need root.

```bash
./scripts/redis.sh start        # session store on 127.0.0.1:6390
                                #   without it, sessions live in process memory
                                #   and are lost on restart
./scripts/proxy.sh start        # reverse proxy — the only thing that makes
                                #   COPAL reachable from outside the host
./scripts/proxy.sh stop         #   ...and the off switch
sudo ./scripts/tune_ollama.sh   # NUM_PARALLEL / MAX_LOADED_MODELS / KEEP_ALIVE
                                #   (needs root; --revert to undo)
```

`scripts/proxy.sh` runs an unprivileged nginx on port 8088: `/` serves the landing page, `/app/` the Streamlit UI and `/api/feedback` the feedback endpoint (rate-limited to 5 per minute per address). COPAL itself stays on the loopback interface. Both scripts render their config from `deploy/config/*.in` on first run, substituting the install path, and leave the result in `config/`. The file is rendered again whenever the template is newer than it — which happens after an update that changes the template — so keep local edits small and note them; `update.sh` will overwrite them in that case. A general rate limit is present but commented out in the nginx template; uncomment two lines and `./scripts/proxy.sh reload` if a single client starts monopolising the GPU.

---

## Deployment modes

COPAL runs from a single codebase in two modes. The mode is set in `.env` and
decides **whether the server runs user-supplied code or user-supplied raw data
through long computations**.

| | `local` (default) | `global` |
|---|---|---|
| COPAL Apps — research assistant | yes | yes |
| COPAL Insight — upload results, draft a paper | yes | yes |
| COPAL Builder — generate and download code | yes | yes |
| COPAL Builder — **Run Preview** (sandbox) | yes | **blocked** |
| COPAL Builder — **Data analysis** (RNA-seq · proteomics · VCF) | yes | **blocked** |

```bash
./scripts/set_mode.sh local     # or: global
./scripts/set_mode.sh           # show the current mode
./scripts/restart.sh            # required — router registration happens at startup
```

`local` is for installing on your own hardware and analysing your own data.
`global` is for serving one public instance on the web.

### Why these two are gated

The sandbox's static checks are a blocklist with documented bypasses (see the
KNOWN LIMITATION note in `gateway/code_executor.py`), so running arbitrary
user-authored code on a public host is the part worth refusing.

Insight's analysis still runs in `global`: that code is generated by COPAL from
a fixed prompt and executed immediately, never shown to the user for editing
first. `execute_code()` distinguishes the two through an `origin` parameter —
and its default is `"user"`, so a new call site stays gated unless someone
deliberately opts into `origin="internal"`.

Because the request text that steers that code comes from the user, every run is
isolated regardless of origin (`gateway/_sandbox_launch.py`): Landlock limits files to
the run's own temp folder and blocks TCP; seccomp blocks sockets, signals or `ptrace`
aimed outside the run's own process group, reading or changing another process's resource limits,
priority or scheduling, and `setsid`; a `systemd-run --user --scope`
cgroup caps the whole run at 64 processes, 4 GB of memory and two CPU cores; the work
folder is capped at 200 MB plus the input; on timeout the whole process group is killed.
Without Landlock or the seccomp filter the sandbox refuses to run in every mode (Run Preview
needs Linux 5.13+ with Landlock enabled). Without the user scope it refuses in `global`;
in `local` it runs with `RLIMIT_NPROC` as the process cap and the preview shows a warning.

Data analysis accepts raw data files and runs jobs of up to hours and tens of GB on
the host, which a public instance should not offer; the analysis API is not even
registered in `global`.

The gate lives in the server, not the UI. Setting `DEPLOYMENT_MODE=global`
does not merely hide a button.

> **Not set = unchanged.** With no `DEPLOYMENT_MODE` in `.env`, the mode is
> `local` and behaviour is identical to before this feature existed.

## Architecture

```
┌───────────────────────────────────────────────────────────────┐
│  nginx :8088  /  landing · /app/ UI · /api/feedback           │
├───────────────────────────────────────────────────────────────┤
│  Streamlit UI (port 8501, path /app/)                         │
│    ├── COPAL Apps (research assistant)                        │
│    ├── COPAL Builder (Qwen3-Coder R/Python generator)         │
│    ├── COPAL Insight (results → manuscript draft)             │
│    └── About                                                  │
├───────────────────────────────────────────────────────────────┤
│  FastAPI Gateway (port 8000)                                  │
│    ├── /tools/*  — OpenAPI-compatible tool registry           │
│    ├── /query, /session/{id}/approve  — research pipeline     │
│    ├── /feedback  — feedback store (+ optional Notion copy)   │
│    └── /system/resources  — CPU/MEM/GPU/sessions monitor      │
├───────────────────────────────────────────────────────────────┤
│  Orchestration                                                │
│    Intent → Story Match → Plan Approval → Execute → Synthesis │
├───────────────────────────────────────────────────────────────┤
│  Agents                                                       │
│    System 4 + Core 9 (incl. Coding) + Domain 37 + Insight 4   │
├───────────────────────────────────────────────────────────────┤
│  External                                                     │
│    Ollama (Gemma3 fast/balanced/reasoning + Qwen3-Coder)      │
│    PubMed · UniProt · AlphaFold · STRING                      │
│    Redis (optional — in-memory fallback is active)            │
└───────────────────────────────────────────────────────────────┘
```

---

## Manual installation (step-by-step)

If `install.sh` does not fit your environment, run this sequence manually.

### 1. Python environment
```bash
conda create --prefix ./env python=3.11 -y
./env/bin/pip install --upgrade pip
./env/bin/pip install -r requirements.txt
./env/bin/pip install psutil python-docx   # resource monitor + paper generator
```

### 2. System packages (Ubuntu/Debian)
```bash
sudo apt-get update
sudo apt-get install -y pandoc curl
# For COPAL Builder R sandbox:
sudo apt-get install -y r-base r-base-dev \
  libcurl4-openssl-dev libxml2-dev \
  libfontconfig1-dev libharfbuzz-dev libfribidi-dev \
  libpng-dev libtiff5-dev libjpeg-dev libssl-dev
```

### 3. Ollama + LLM models
```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull gemma3:latest      # fast — Intent, Story matching   (~5 GB)
ollama pull gemma3:12b         # balanced — Protocol, Recommendation (~12 GB)
ollama pull gemma3:27b         # reasoning — Hypothesis, Synthesis (~22 GB)
ollama pull qwen3-coder:30b    # Builder (~19 GB)
```

### 4. Ollama performance tuning (recommended)
```bash
sudo ./scripts/tune_ollama.sh          # writes /etc/systemd/system/ollama.service.d/copal-override.conf
./scripts/tune_ollama.sh --show        # show the current values (no sudo)
sudo ./scripts/tune_ollama.sh --revert # undo
```
The file it writes (the same one `install.sh` writes) looks like:
```ini
[Service]
Environment="OLLAMA_NUM_PARALLEL=4"
Environment="OLLAMA_MAX_LOADED_MODELS=3"
Environment="OLLAMA_KEEP_ALIVE=24h"
```
Then restart Ollama when nobody else is using it: `sudo systemctl daemon-reload && sudo systemctl restart ollama`.
This keeps up to three models resident, avoids cold-start latency and allows four concurrent LLM requests.
Use the file name `copal-override.conf`: an older `override.conf` sorts after it and wins, so remove that one if it exists.
`OLLAMA_ORIGINS` is not needed — COPAL calls Ollama from the server, never from the browser.

### 5. R packages for COPAL Builder sandbox
```bash
Rscript scripts/install_r_packages.R
```
Installs 37 packages (CRAN 25 + Bioconductor 12), e.g. DESeq2, edgeR, limma, clusterProfiler, fgsea, ComplexHeatmap, Seurat, ggplot2, EnhancedVolcano, plotly, survival, survminer, pheatmap, dplyr, plus their dependencies (list: `scripts/install_r_packages.R`). Takes 15–40 minutes on first install.

### 6. Environment file
```bash
cp .env.example .env
# Edit .env to set Ollama host, optional Redis URL, API keys
```

---

## Verify the install

```bash
# 1. Regression tests (no LLM, no network)
./env/bin/python tests/test_phase2.py       # Tool Registry, OpenAPI schema
./env/bin/python tests/test_phase6.py       # LLM-only agents (mocked)
./env/bin/python tests/test_phase7.py       # Molecular domain agents

# 2. Live LLM harness (Builder) — requires Ollama + qwen3-coder:30b
./env/bin/python tests/test_coding_clarification.py    # 4 scenarios
./env/bin/python tests/test_coding_followup.py         # 8 scenarios
./env/bin/python tests/test_builder_scenarios.py       # 5 scenario flows
./env/bin/python tests/test_builder_50_scenarios.py    # 50-scenario stress test
./env/bin/python tests/test_package_validation.py      # 35 package checks

# 3. External API integration (optional; hits PubMed + UniProt)
./env/bin/python tests/test_api_calls.py
```

All phase tests should pass immediately after install. Harness tests take 30–60 seconds each because they hit the local LLM.

---

## Usage

### COPAL Apps — Research Assistant
1. Open http://localhost:8088/app/
2. Click an example query or type your own (Korean or English)
3. Review the **plan card** that appears — approve, pick a different story, or re-query
4. Watch agents execute in real time
5. Read the synthesized conclusion and the per-agent tabs
6. Export a full PDF report

### COPAL Builder — Code Generator
1. Open **COPAL Builder** in the sidebar
2. Optionally paste a header + 5–10 sample rows in the **Data Paste** expander (most accurate)
   — or let Builder ask you about data structure
3. Type a code request (e.g. "DESeq2 volcano plot R code")
4. View the generated R/Python code with syntax highlighting
5. Click **Run Preview** for a sandboxed chart in under 30 seconds
6. Toggle **Edit** to tweak the code, or **Download** `.R` / `.py` to run locally
7. Follow-up messages are classified automatically: code modification, result explanation, casual chat, or unclear

### COPAL Builder — Data analysis (local installs)
Upload a data file and COPAL runs a fixed, validated analysis — no code to write or run.

| Data | Input | Output |
|---|---|---|
| RNA-seq | raw count table (CSV/TSV/Excel, featureCounts output; Salmon/RSEM estimated counts after confirmation) | DESeq2 DEGs, normalized counts, PCA, volcano, MA, heatmap, GO enrichment |
| Proteomics | MaxQuant `proteinGroups.txt`, DIA-NN `pg_matrix`, or a plain intensity matrix (label-free) | normalized/imputed expression, limma DEPs with an *imputation-driven* flag, missing-value and normalization plots, GO enrichment (human/mouse; background = tested proteins) |
| Variants | VCF on GRCh38 or GRCm39 | normalized variants, SnpEff consequences (human: MANE transcripts), ClinVar matches (human), gene table |

1. Builder → **🧪 Analyze data** → pick a data type
2. Upload a file (≤200 MB), pick one from `~/copal-data` (`ANALYSIS_INPUT_DIRS`, for large files), or **try the example data**
3. The automatic check explains problems in plain words (e.g. TPM/FPKM given instead of raw counts)
4. Confirm sample groups and the comparison ("Treated vs Control: *up* means higher in Treated"); thresholds sit under *Advanced*
5. Results: summary sentence, plots with "how to read" notes, tables, Methods paragraph, Excel; RNA/protein results can be sent to **COPAL Insight** to draft a paper

Setup (once per host; needs Linux kernel 6.7+):
```bash
./scripts/install.sh --with-analysis          # R/Bioconductor, bcftools, SnpEff in ./aenv
./scripts/fetch_annotation_db.sh GRCh38       # VCF only: ~3.6 GB (GRCm39 for mouse, ~3.1 GB)
```
Jobs run in an isolated process (Landlock filesystem rules, no network or sockets, per-job memory cap via
`systemd-run --user` when available, wall-clock time limit). Variant results are for research use only.

---

## Agent catalogue

### System (4)
| Agent | Role |
|-------|------|
| Intent_Analyzer | Parse query intent and extract entities |
| Story_Matcher | LLM-based template matching (Top-3 with scores) |
| Story_Generator | Synthesize a new workflow when no template matches |
| Orchestrator | Run the workflow and produce the final synthesis |

### Core (9, including Coding_Agent)
| Agent | Method |
|-------|--------|
| Literature_Agent | PubMed API (last 10 years by default) |
| Sequence_Agent | UniProt API (standard + advanced filtering) |
| Structure_Agent | AlphaFold DB |
| Knowledge_Agent | STRING PPI + GO/KEGG enrichment |
| Hypothesis_Agent | LLM-only |
| Inference_Agent | LLM-only |
| Protocol_Agent | LLM-only |
| Recommendation_Agent | LLM-only |

### Domain (37) across 8 Research Streams
| Stream | Code | Agents | Templates |
|--------|------|--------|-----------|
| Molecular Biology | MOL | Cloning, Expression, Purification, Data | 11 |
| Immunology / Cell Therapy | IMM | Immune Cell, CAR Design, Cytokine, Cell Therapy, Flow Cytometry | 7 |
| Omics | OMI | NGS, Transcriptome, SingleCell, Proteomics, Integration, Biomarker, Survival | 8 |
| Aging / Metabolism | AGE | Aging, Metabolism, Epigenetics | 3 |
| Microbiome | MIC | Microbiome, Taxonomy, Metabolome, Host Interaction | 3 |
| Synthetic Biology | SYN | Circuit, Metabolic Eng, Parts, DBTL | 3 |
| Drug Discovery | DRG | Target, Compound, Docking, ADMET (strategy) + **DrugTarget Score, MolScreen, ADMET Calc** (analytics) | 6 |
| Infectious Disease | INF | Pathogen, Vaccine, Diagnostics | 4 |

> **Drug Discovery analytics agents** (DrugTarget\_Score, MolScreen, ADMET\_Calc) use RDKit cheminformatics. An optional PennyLane demonstration layer (QAOA in MolScreen, a quantum kernel in DrugTarget Score) is enabled by default (`QUANTUM_ENABLED=false` turns it off); both circuits use four simulated qubits, report their output in a field of its own and enter no score, ranking or later step, so they demonstrate an integration path rather than improve a result. Circuit diagrams are rendered in the results panel when the layer is enabled. MolDock was removed from ver.1: it scored compounds without the protein, so its "docking score" did not measure binding. Two demonstrations were removed rather than kept: QAE in ADMET\_Calc, seeded from the SMILES character codes and so unrelated to the molecule, and VQE in MolDock, which took no molecular input.

### Builder
- **Coding_Agent** (counted under Core) — Qwen3-Coder:30B, 3-level scope classification + multi-turn dialogue + 3-layer sandbox

### Insight (4)
- Agents that turn uploaded analysis results into an English manuscript draft (COPAL Insight page)

---

## Project structure

```
COPAL/
├── agents/
│   ├── base/               # BaseAgent, schemas, LLM client, ToolRegistry
│   ├── core/               # 9 common agents incl. Coding (Builder)
│   ├── domain/             # 37 domain agents across 8 streams (MolDock excluded in ver.1)
│   ├── insight/            # COPAL Insight (results → manuscript draft)
│   └── system/             # Intent, Story Matcher, Orchestrator, Story Generator
├── gateway/
│   ├── main.py             # FastAPI entry + /query, /approve, /system/resources
│   ├── feedback_store.py   # feedback → data/feedback/ (+ notion_feedback.py)
│   ├── state.py            # Session state with TTL + event log
│   ├── code_executor.py    # R/Python sandbox (Builder preview, Insight analysis)
│   ├── _sandbox_launch.py  # sandbox isolation: rlimits, Landlock, seccomp, then exec
│   ├── system_monitor.py   # CPU/GPU/memory snapshot
│   └── routers/            # tools (OpenAPI), insight, feedback
├── stories/
│   ├── schemas.py, loader.py, registry.py, validator.py
│   └── templates/          # 45 YAML templates across 8 streams
├── web/
│   ├── app.py              # COPAL Apps main page
│   ├── pages/              # COPAL Builder, About, COPAL Insight
│   ├── landing/            # static landing page (generated by scripts/generate_landing.py)
│   └── components/         # Top nav, resource bar, hero, workflow panel,
│                           #   query input, status/result panels, PDF report,
│                           #   COPAL Builder timeline, text scramble
├── data/reference/         # Curated pseudo-data JSON per domain
├── scripts/
│   ├── install.sh          # One-command installer (single node, Linux only)
│   ├── boot.sh             # start everything (Redis → API/UI → proxy); cron @reboot target
│   ├── update.sh           # git pull + deps + landing + restart
│   ├── set_mode.sh         # local <-> global deployment mode
│   ├── redis.sh            # session store on 127.0.0.1:6390 (no root)
│   ├── proxy.sh            # nginx on :8088 — landing, /app/, /api/feedback (no root)
│   ├── tune_ollama.sh      # Ollama concurrency/keep-alive tuning (root)
│   ├── detect_resources.sh # derive Ollama settings from CPU/RAM/GPU
│   ├── setup_cluster.sh    # Opt-in multi-node cluster setup (dry-run by default)
│   ├── cluster_add_node.sh cluster_remove_node.sh cluster_diagnose.sh
│   ├── cluster.conf.example
│   ├── start.sh stop.sh status.sh restart.sh logs.sh
│   ├── install_r_packages.R
│   ├── generate_landing.py # web/config.py → web/landing/index.html
│   └── feedback_sync.py    # resend feedback to Notion
├── tests/                  # regression tests + Builder harnesses
├── deploy/                 # nginx / redis templates (*.in), systemd units
├── docs/OPERATIONS.md      # update, backup, rollback, migration
├── config/settings.py
├── requirements.txt
├── .env.example
├── README.md
└── CLAUDE.md               # conventions for AI coding assistants
```

---

## Environment variables

See `.env.example`. Key variables:

| Variable | Default | Purpose |
|----------|---------|---------|
| `DEPLOYMENT_MODE` | `local` | `local` = full features; `global` = user-authored code execution blocked |
| `BIND_HOST` | `127.0.0.1` in `.env.example` (`0.0.0.0` if unset) | Interface both servers bind to; `API_BIND` / `UI_BIND` override per service |
| `COPAL_R_BIN` | auto | bin dir holding `Rscript` when R came from conda rather than apt |
| `COPAL_FONT_DIR` | auto | NanumGothic location when installed per-user rather than system-wide |
| `OLLAMA_HOST` | `http://localhost:11434` | Ollama endpoint |
| `OLLAMA_MODEL` | `gemma3:27b` | Default reasoning model |
| `REDIS_URL` | `redis://127.0.0.1:6390` | Session store started by `scripts/redis.sh` (comment out for in-memory sessions) |
| `PUBMED_API_KEY` | empty | NCBI API key (optional; raises rate limit) |
| `COPAL_PROJECT_ROOT` | auto | Override sandbox root (only for non-standard layouts) |
| `COPAL_PYTHON_BIN` | `./env/bin/python` | Override sandbox Python |
| `API_PORT` | `8000` | FastAPI port |
| `STREAMLIT_PORT` | `8501` | Streamlit port |
| `QUANTUM_ENABLED` | `true` | PennyLane demonstration layer (`false` turns it off) |
| `ANALYSIS_TIMEOUT_MIN`, `ANALYSIS_MEM_GB`, `ANALYSIS_THREADS` | `120`, `32`, `8` | Data analysis: wall-clock limit, memory cap and threads per job |
| `ANALYSIS_INPUT_DIRS` | `~/copal-data` | Folders offered by "pick from this machine" (`:`-separated) |
| `ANALYSIS_UPLOAD_MAX_GB`, `ANALYSIS_INPUT_KEEP_DAYS` | `20`, `7` | Total size of kept uploads; days before unused inputs are removed |
| `ANALYSIS_ENV`, `ANALYSIS_REFDB` | `./aenv`, `~/.local/share/copal/refdb` | Analysis conda env and reference data location |
| `NOTION_TOKEN`, `NOTION_FEEDBACK_PARENT` | empty | Also copy feedback into a Notion database (optional) |

---

## REST API examples

```bash
# List registered agents
curl http://localhost:8000/tools

# OpenAI Functions schema (consume from any GPT client)
curl http://localhost:8000/tools/schema/openai

# Anthropic Tools schema
curl http://localhost:8000/tools/schema/anthropic

# Call a specific agent
curl -X POST http://localhost:8000/tools/Literature_Agent \
  -H "Content-Type: application/json" \
  -d '{"query": "BRCA1 DNA repair"}'

# Live system resources
curl http://localhost:8000/system/resources
```

---

## Documentation

- **`docs/OPERATIONS.md`** — updating, backups, rolling back, moving an existing install
- **`docs/ANALYSIS_VALIDATION.md`** — how the data-analysis pipelines were checked (public data, ClinVar)
- **[Releases](https://github.com/zzziu/COPAL/releases)** — what changed in each release
- **`.env.example`** — every setting with an explanation
- **`/docs`** (FastAPI) — live API documentation at http://localhost:8000/docs

---

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `ModuleNotFoundError: config.settings` | Run from project root; ensure `PYTHONPATH=.` via `./scripts/start.sh` |
| Ollama first query is very slow | Check `OLLAMA_KEEP_ALIVE=24h` applied; restart Ollama |
| R package install fails on `libcurl` | `sudo apt install libcurl4-openssl-dev libxml2-dev` |
| Plotly HTML preview shows "pandoc required" | `sudo apt install pandoc` (installer does this) |
| Streamlit sidebar shows "app" not "COPAL Apps" | Hard-refresh (Ctrl+Shift+R); CSS override ships in `web/components/footer.py` |
| Resource monitor badges show dashes | Check FastAPI (port 8000) reachable from UI process |
| `RLIMIT_AS` error in sandbox | Already raised to 2 GB; if still failing, tune `MEM_LIMIT_BYTES` in `gateway/code_executor.py` |

| Landing at :8088 shows 502 | API/UI still starting — wait a few seconds; check `./scripts/status.sh` |
| `:8088` refuses connections | `./scripts/proxy.sh start` (or `./scripts/boot.sh`) |

---

## Working agreement (for AI coding assistants / maintainers)

- Get explicit approval before changing code or configuration — no unannounced modifications.
- Announce high-impact operations (server restarts, live infra changes) before running them.
- Only `git push` when explicitly requested.

## License

COPAL is released under the [Apache License 2.0](LICENSE). Copyright 2026 COPAL Team.

### Terms of use and model terms

The public server has [Terms of Use](web/components/terms.py), shown on the **Terms** tab of the About page. COPAL runs Gemma 3, which is provided under and subject to the [Gemma Terms of Use](https://gemma.ai/resources/terms/) and the [Gemma Prohibited Use Policy](https://gemma.ai/resources/prohibited-use/). Qwen3-Coder is provided under the Apache License 2.0. If you install COPAL yourself, you download the models yourself and must follow their terms.

### Scope

The license covers the COPAL source code in this repository. Language models, the public databases COPAL queries, and the R packages and command-line tools that the install script downloads keep their own terms. Third-party files in this repository are listed in [NOTICE](NOTICE).

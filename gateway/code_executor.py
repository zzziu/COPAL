"""COPAL Code Executor - Safe R/Python execution sandbox.

3-Layer security model:
  Layer 1: Static code inspection (block dangerous patterns)
  Layer 2: OS isolation (tempdir + subprocess + minimal env)
  Layer 2b: Landlock — child can read only system dirs + the interpreters,
            write only its tempdir, and open no TCP connections
  Layer 2c: seccomp — no sockets, no signals/ptrace outside its own process
            group, no setsid/setpgid, no reading or changing another process's
            resource limits, priority or scheduling (gateway/_sandbox_launch.py)
  Layer 3: Resource limits — per process (rlimits) and per run (cgroup scope:
           processes, memory, CPU), wall time, work-folder size

Standalone module — does not import from gateway/main.py.

KNOWN LIMITATION (2026-07-02 hardening pass): Layer 1 is substring matching,
not AST analysis, so runtime string-assembled dispatch still bypasses it —
e.g. R `do.call("system", list("id"))` or `get(paste0("sys","tem"))("id")`
never contain the literal blocked substring. `do.call(`/`get(` are not
blocked because both are used pervasively in legitimate R analysis code
(do.call(rbind, ...), get(varname)), so blocking them would be a high
false-positive cost for a bypass that a determined adversary could still
reach other ways. Closing this fully needs AST-based inspection or OS-level
sandboxing (namespaces/seccomp), which is out of scope for this pass.

Layer 2b (2026-10-28) bounds what such a bypass can reach: under Landlock the
child cannot open .env, the home directory, or /proc/<pid>/environ of the API
server (which holds the API keys via systemd EnvironmentFile), and cannot
connect over TCP. bubblewrap was the first plan but needs user namespaces,
which Ubuntu 24.04 AppArmor denies to unprivileged processes; Landlock needs
no privileges. Without Landlock (kernel < 5.13 or LSM disabled) the sandbox
refuses to run (since 2026-11-17; before that local installs ran unconfined).

Layer 2c and the per-run limits (2026-11-12) close what Landlock left open to
injected code: kill(-1, SIGKILL) took down the API, UI, nginx and redis (same
user), a fork escaped the timeout, and per-process limits multiplied with the
process count. Public (global) installs refuse to run when any layer is missing.

2026-11-17 (v1.0.0 review): seccomp also denies pid-targeting resource/scheduling
calls aimed at other processes (they could freeze same-user services); the
Insight agent runs the sandbox off the event loop with a cancel_event; and the
isolation gate is split into hard gaps (Landlock, seccomp — refused in every
mode) and the soft gap (user scope — refused in global or as root; local runs
with RLIMIT_NPROC as the process cap and reports `isolation_gaps`).
"""
import ctypes
import json
import os
import glob
import signal
import uuid
import re
import time
import tempfile
import subprocess
import threading
from typing import Any

from loguru import logger

from config.settings import is_global_mode


# === Layer 1: Blocked Patterns ===

BLOCKED_R_PATTERNS = [
    # System commands
    "system(", "system2(", "shell(", "shell.exec(",
    "pipe(",  # opens connection to a shell command (e.g. pipe("id"))
    # File modification
    "file.remove(", "file.rename(", "unlink(",
    "dir.create(", "file.create(",
    # Network access
    "download.file(", "url(", "file(",
    "httr::", "curl::", "RCurl::", "httr2::",
    # Environment manipulation
    "setwd(", "Sys.setenv(", "Sys.chmod(",
    # Dynamic code execution
    "eval(", "parse(text=",
    "source(",       # sources/executes an external R file
    ".Internal(", ".Primitive(",  # direct access to R internals
    "dyn.load(",     # loads arbitrary shared library
    # Process / parallel spawning (fork vectors; sandbox is single-shot)
    "parallel::", "processx::", "callr::",
    "mcparallel(", "mcfork(",
    # Other processes' scheduling (tools::psnice takes a pid; pskill is caught by seccomp)
    "psnice(",
]

BLOCKED_PY_PATTERNS = [
    # System commands
    "os.system", "os.popen", "os.exec", "os.spawn",
    "subprocess", "commands", "pty.",
    "os.fork", "os.posix_spawn", "multiprocessing",
    # Dynamic code
    "eval(", "exec(", "compile(", "__import__",
    "importlib",  # dynamic module import
    # Introspection-based sandbox escape (never used in normal analysis code)
    "__builtins__", "__subclasses__", "__globals__", "__bases__", "__mro__",
    # File I/O (writing arbitrary paths)
    "shutil.", "pathlib.Path(",
    "tempfile.NamedTemporaryFile",
    # Network
    "socket.", "requests.", "urllib",
    "http.client", "ftplib",
    # Low-level
    "ctypes", "cffi", "mmap",
    # Other processes' resource limits / scheduling (seccomp also filters these
    # by target pid; the pattern is the early, friendlier message). The bare
    # module import is not matched: `importlib.resources` is legitimate.
    "prlimit", "setpriority", "sched_set", "ioprio",
]

# Paths outside the sandbox's working directory (both languages).
# The sandbox runs as the service user, so code could otherwise read the
# project's .env (API keys) or anything else in the home directory — e.g.
# pd.read_csv("/home/.../.env") slips past the patterns above. Analysis code
# only ever needs files in its own working directory (read.csv("data.csv")).
# This is a blocklist like the rest of Layer 1 — the real boundary is the
# Landlock confinement in _run_sandboxed (Layer 2b) when the kernel has it.
BLOCKED_PATH_PATTERNS = [
    "/.env", "'.env", '".env',
    "/home", "/root", "/etc/", "/proc/", "/sys/", "/var/", "/opt/", "/mnt/", "/srv/",
    "~/", "../", "..\\",
    "expanduser", "path.expand(", "normalizePath(",
    "Sys.getenv(", "os.environ", "getenv(",
]


# === Config ===

DEFAULT_TIMEOUT = 30
MEM_LIMIT_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB (R/numpy needs virtual address space for shared libs)
FILE_LIMIT_BYTES = 10 * 1024 * 1024     # 10 MB
CPU_LIMIT_SEC = 60
# 실행 묶음 전체(자식 프로세스 포함)에 거는 상한 — systemd-run --user --scope 의 cgroup.
# 위의 RLIMIT 은 프로세스마다 따로 걸려서, 프로세스를 늘리면 합계가 커진다.
SCOPE_TASKS_MAX = 64                       # 프로세스·스레드 수 (R 이 띄우는 셸까지 여유)
SCOPE_MEM_BYTES = 4 * 1024 * 1024 * 1024   # 4 GB 합계, 스왑 없음
SCOPE_CPU_QUOTA = "200%"                   # 코어 2개
# 작업 폴더에 쓸 수 있는 총량(입력 파일 크기에 더해). 파일 하나는 FILE_LIMIT_BYTES 로 막지만
# 개수는 막지 못한다. 실행 중 주기적으로 재서 넘으면 그룹째 끝낸다.
WORK_DIR_LIMIT_BYTES = 200 * 1024 * 1024
_WATCH_INTERVAL_SEC = 0.25

import os as _os
import sys as _sys

# Derive PROJECT_ROOT from this file's location (portable across installs).
# Allow override via env var for non-standard layouts.
PROJECT_ROOT = _os.environ.get(
    "COPAL_PROJECT_ROOT",
    _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
)
# Sandbox Python: prefer project-local conda env, then current interpreter.
_CANDIDATE_PY = _os.path.join(PROJECT_ROOT, "env", "bin", "python")
PYTHON_BIN = _os.environ.get(
    "COPAL_PYTHON_BIN",
    _CANDIDATE_PY if _os.path.isfile(_CANDIDATE_PY) else _sys.executable,
)


# === Public API ===

def execute_code(
    code: str,
    language: str = "r",
    timeout: int = DEFAULT_TIMEOUT,
    input_files: dict[str, bytes] | None = None,
    origin: str = "user",
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """
    Execute user code in a 3-layer sandbox.

    Args:
        code: Source code string
        language: "r" or "python"
        timeout: Max execution time in seconds (default 30)
        input_files: optional {filename: bytes} written into the sandbox's
            working directory before execution (e.g. a real uploaded data
            table), so the code can load it via a plain relative path like
            read.csv("data.csv"). Not subject to the static safety filters —
            these are files WE write, not code the model can path-inject with.
        cancel_event: set it from another thread to stop the run early. The
            watcher thread sees it within _WATCH_INTERVAL_SEC and kills the
            sandbox process group itself — callers must not kill the group
            from outside (racing the watcher's own kill + wait could hit a
            reused pgid). Lets an async caller (asyncio.to_thread) honour
            task cancellation.

    Returns:
        dict with:
            status: "success" | "error" | "blocked" | "timeout" | "cancelled"
            stdout: str
            stderr: str
            outputs: {"png": [bytes, ...], "html": [str, ...], "svg": [bytes, ...]}
            execution_time: float (seconds)
            message: str (optional, for blocked/error cases)
            isolation_gaps: list[str] — on a run that executed, the layers it went
                without (only the systemd user scope can be missing: the process
                count is then capped by RLIMIT_NPROC instead of the cgroup). On a
                "blocked" result from the isolation gate, every missing layer
                (Landlock / seccomp / scope). Empty when fully isolated or when the
                static checks blocked the code before the gate.
    """
    # Layer 0: Deployment gate.
    #
    # In "global" (public web) mode we block code the USER authored or edited,
    # because that is arbitrary remote code execution and the static filters
    # below are a blocklist with documented bypasses (see KNOWN LIMITATION).
    #
    # We do NOT block origin="internal": analysis code that COPAL itself
    # generated from a fixed prompt and runs immediately, never showing it to
    # the user for editing first (COPAL Insight). The attack surface there is
    # far narrower — a user cannot hand us a payload, only influence a prompt.
    # Callers must opt into "internal" explicitly; the default stays "user" so
    # a new call site is locked down unless someone deliberately loosens it.
    if origin != "internal" and is_global_mode():
        return _error_result(
            "blocked",
            "이 배포판(global)에서는 사용자 코드 실행이 비활성화되어 있습니다. "
            "생성된 코드를 내려받아 로컬에서 실행하세요.\n"
            "User code execution is disabled in this (global) deployment. "
            "Download the generated code and run it locally.",
        )

    lang = language.lower()
    if lang not in ("r", "python"):
        return _error_result("blocked", f"Unsupported language: {language}")

    # Layer 1: Static check (security)
    block_msg = _check_code_safety(code, lang)
    if block_msg:
        return _error_result("blocked", block_msg)

    # Layer 1b: Import validation — catch missing packages BEFORE the long
    # subprocess startup so the user gets an immediate, friendly message.
    missing_msg = _check_imports(code, lang)
    if missing_msg:
        return _error_result("blocked", missing_msg)

    # Layer 1c: Auto-inject save call. Web preview MUST see a file on disk —
    # `print(p)` / `plt.show()` produce nothing in a headless sandbox.
    # If LLM produced a plot without a save call, we append one before exec.
    code = _ensure_save_call(code, lang)

    # Layer 2 + 3: Run in sandbox
    return _run_sandboxed(code, lang, timeout, input_files=input_files, cancel_event=cancel_event)


# === Layer 1c: Auto-save injection ===

# R: did the code create a ggplot object?
_R_PLOT_VAR_RE = re.compile(
    r"^\s*(\w+)\s*(?:<-|=)\s*ggplot\s*\(", re.MULTILINE
)
_R_SAVE_TOKENS = (
    "ggsave(", "saveWidget(", "png(", "pdf(", "svg(",
    "jpeg(", "tiff(", "bmp(",
)
# Strip a trailing `print(<var>)` line so we don't have stray output.
_R_TRAILING_PRINT_RE = re.compile(
    r"\n\s*print\s*\(\s*\w+\s*\)\s*\n*\s*$"
)

# Python: created a matplotlib/plotly/seaborn plot object?
_PY_PLOT_RE = re.compile(
    r"\b(?:plt\.subplots|plt\.figure|sns\.\w+|px\.\w+|go\.Figure|"
    r"fig\s*[,=]|figure\s*[,=])"
)
_PY_SAVE_TOKENS = (
    ".savefig(", ".write_html(", ".write_image(", "plt.savefig(",
    "fig.write_html(", "fig.write_image(", "fig.savefig(",
)
_PY_TRAILING_SHOW_RE = re.compile(
    r"\n\s*(?:plt\.show\(\)|fig\.show\(\)|\w+\.show\(\))\s*\n*\s*$"
)


def _ensure_save_call(code: str, language: str) -> str:
    """Auto-append a save-to-file call if the code creates a plot but
    doesn't save it. This guarantees the web preview sees a chart even
    when the LLM forgets the save step.
    """
    if language == "r":
        if any(tok in code for tok in _R_SAVE_TOKENS):
            return code
        m = _R_PLOT_VAR_RE.search(code)
        if not m:
            return code  # No ggplot creation, nothing to save
        plot_var = m.group(1)
        # Strip trailing `print(<var>)` — adds noise + does nothing useful
        code = _R_TRAILING_PRINT_RE.sub("\n", code)
        injection = (
            "\n\n# [Auto-injected by COPAL] Save plot to file — required for\n"
            "# the headless sandbox preview. The original code missed this.\n"
            "tryCatch({\n"
            "  if (requireNamespace('plotly', quietly = TRUE) && "
            "      requireNamespace('htmlwidgets', quietly = TRUE)) {\n"
            f"    htmlwidgets::saveWidget(plotly::ggplotly({plot_var}), "
            "'plot.html', selfcontained = TRUE)\n"
            "    cat('Saved interactive plot.html\\n')\n"
            "  } else {\n"
            f"    ggplot2::ggsave('plot.png', {plot_var}, "
            "width = 8, height = 6, dpi = 150)\n"
            "    cat('Saved static plot.png\\n')\n"
            "  }\n"
            "}, error = function(e) {\n"
            f"  ggplot2::ggsave('plot.png', {plot_var}, "
            "width = 8, height = 6, dpi = 150)\n"
            "  cat('Saved static plot.png (fallback)\\n')\n"
            "})\n"
        )
        return code.rstrip() + injection

    if language == "python":
        if any(tok in code for tok in _PY_SAVE_TOKENS):
            return code
        if not _PY_PLOT_RE.search(code):
            return code
        # Strip trailing show() — adds nothing in headless
        code = _PY_TRAILING_SHOW_RE.sub("\n", code)
        # Decide at RUN time what was actually drawn, not from the source text.
        # The old injection assumed the figure was named `fig` and otherwise
        # fell back to plt.savefig() — which writes a blank canvas when no
        # matplotlib figure exists. Result: `fig = 42` produced a "successful"
        # empty PNG, and a plotly chart named `p` was dropped and replaced by
        # that blank PNG (2nd full review, 2026-10-14). Now: save every plotly
        # figure regardless of its name, save matplotlib figures only if they
        # contain something, and save nothing (with a note) otherwise.
        injection = (
            "\n\n# [Auto-injected by COPAL] Save plot to file — required for\n"
            "# the headless sandbox preview. The original code missed this.\n"
            "def _copal_autosave(_ns):\n"
            "    import sys\n"
            "    _saved = 0\n"
            "    _base = sys.modules.get('plotly.basedatatypes')\n"
            "    if _base is not None:\n"
            "        _seen = set()\n"
            "        for _v in list(_ns.values()):\n"
            "            if isinstance(_v, _base.BaseFigure) and id(_v) not in _seen:\n"
            "                _seen.add(id(_v))\n"
            "                _name = 'plot.html' if len(_seen) == 1 else f'plot_{len(_seen)}.html'\n"
            "                _v.write_html(_name)\n"
            "                print(f'Saved interactive {_name}')\n"
            "                _saved += 1\n"
            "    _plt = sys.modules.get('matplotlib.pyplot')\n"
            "    if _plt is not None:\n"
            "        _n = 0\n"
            "        for _num in _plt.get_fignums():\n"
            "            _f = _plt.figure(_num)\n"
            "            if not any(_a.has_data() or _a.texts or _a.tables for _a in _f.axes):\n"
            "                continue  # empty canvas — saving it would fake a result\n"
            "            _n += 1\n"
            "            _name = 'plot.png' if _n == 1 else f'plot_{_n}.png'\n"
            "            _f.savefig(_name, dpi=150, bbox_inches='tight')\n"
            "            print(f'Saved static {_name}')\n"
            "            _saved += 1\n"
            "    if not _saved:\n"
            "        print('No chart was produced — nothing to preview.')\n"
            "try:\n"
            "    _copal_autosave(globals())\n"
            "except Exception as _e:\n"
            "    print(f'Could not save plot: {_e}')\n"
        )
        return code.rstrip() + injection

    return code


# === Layer 1: Static Inspection ===

def _check_code_safety(code: str, language: str) -> str | None:
    """Scan code for blocked patterns. Returns error msg or None."""
    patterns = BLOCKED_R_PATTERNS if language == "r" else BLOCKED_PY_PATTERNS
    for pattern in [*patterns, *BLOCKED_PATH_PATTERNS]:
        if pattern in code:
            return f"Blocked pattern detected: '{pattern}' (security policy)"
    return None


# === Layer 1b: Import / library validation ===

# Python stdlib modules — never need pip install
_PY_STDLIB = frozenset({
    "abc", "argparse", "array", "ast", "asyncio", "base64", "bisect", "calendar",
    "collections", "concurrent", "contextlib", "copy", "csv", "dataclasses",
    "datetime", "decimal", "difflib", "enum", "errno", "fnmatch", "functools",
    "gc", "glob", "gzip", "hashlib", "heapq", "html", "http", "importlib",
    "inspect", "io", "ipaddress", "itertools", "json", "logging", "math",
    "operator", "os", "pathlib", "pickle", "pprint", "queue", "random", "re",
    "secrets", "shlex", "signal", "sqlite3", "stat", "statistics", "string",
    "struct", "subprocess", "sys", "tempfile", "textwrap", "threading", "time",
    "timeit", "tomllib", "traceback", "types", "typing", "unicodedata", "uuid",
    "warnings", "weakref", "xml", "zipfile", "zlib",
}) | frozenset(getattr(_sys, "stdlib_module_names", ()))  # 3.10+: 전체 표준 라이브러리

# Caches — populated on first use, never re-queried
_R_PACKAGES_CACHE: set[str] | None = None
_PY_PACKAGES_CACHE: set[str] | None = None


def _rscript_bin() -> str:
    """Resolve the Rscript executable.

    Returns an absolute path when COPAL_R_BIN points at a conda prefix's bin
    dir (host without root access to `apt install r-base`), otherwise the bare
    name so the normal PATH lookup applies — identical to prior behaviour on a
    stock install.
    """
    r_bin = os.environ.get("COPAL_R_BIN", "").strip()
    if r_bin:
        candidate = os.path.join(r_bin, "Rscript")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return "Rscript"


def _get_r_packages() -> set[str]:
    """Return the set of installed R package names (cached)."""
    global _R_PACKAGES_CACHE
    if _R_PACKAGES_CACHE is not None:
        return _R_PACKAGES_CACHE
    try:
        out = subprocess.run(
            [_rscript_bin(), "-e",
             'cat(rownames(installed.packages()), sep="\\n")'],
            capture_output=True, text=True, timeout=10,
        )
        if out.returncode == 0:
            _R_PACKAGES_CACHE = {
                line.strip() for line in out.stdout.splitlines()
                if line.strip()
            }
        else:
            _R_PACKAGES_CACHE = set()
    except (subprocess.SubprocessError, OSError, FileNotFoundError):
        _R_PACKAGES_CACHE = set()
    return _R_PACKAGES_CACHE


def _get_python_packages() -> set[str]:
    """Return the set of installed Python package names (cached)."""
    global _PY_PACKAGES_CACHE
    if _PY_PACKAGES_CACHE is not None:
        return _PY_PACKAGES_CACHE
    try:
        out = subprocess.run(
            [PYTHON_BIN, "-m", "pip", "list", "--format=freeze",
             "--disable-pip-version-check"],
            capture_output=True, text=True, timeout=15,
        )
        if out.returncode == 0:
            names: set[str] = set()
            for line in out.stdout.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                # "package==version" → "package"
                pkg = line.split("==")[0].split(">=")[0].split("<=")[0].strip()
                # Normalize: lowercase, replace hyphens with underscores so
                # e.g. "scikit-learn" matches `import sklearn` (we also store
                # the raw name; lookup tries both forms).
                names.add(pkg.lower())
                names.add(pkg.lower().replace("-", "_"))
            _PY_PACKAGES_CACHE = names
        else:
            _PY_PACKAGES_CACHE = set()
    except (subprocess.SubprocessError, OSError, FileNotFoundError):
        _PY_PACKAGES_CACHE = set()
    return _PY_PACKAGES_CACHE


# Python pip → import name aliases (where they differ)
_PY_PIP_TO_IMPORT = {
    "scikit-learn": "sklearn",
    "scikit_learn": "sklearn",
    "biopython": "bio",
    "pillow": "pil",
    "beautifulsoup4": "bs4",
    "pyyaml": "yaml",
    "opencv-python": "cv2",
    "opencv_python": "cv2",
}

# Reverse: import name → likely pip name
_PY_IMPORT_TO_PIP = {v: k for k, v in _PY_PIP_TO_IMPORT.items()}


def _check_imports(code: str, language: str) -> str | None:
    """Return a human-readable error if any imported library is not installed.

    For R: detects library(X) and require(X) calls and base-namespace
    references like `pkg::fun()`. Compares against installed.packages().
    For Python: detects `import X` and `from X import Y` (top-level package
    only). Excludes stdlib. Uses pip list cached.
    """
    if language == "r":
        # library(X) / require(X) — quoted or unquoted name
        lib_re = re.compile(
            r"\b(?:library|require)\s*\(\s*['\"]?([A-Za-z][\w\.]*)['\"]?\s*[,\)]"
        )
        # pkg::fun — namespace operator
        ns_re = re.compile(r"\b([A-Za-z][\w\.]*)\s*::\s*[A-Za-z]")
        imports = set(lib_re.findall(code)) | set(ns_re.findall(code))
        # Strip a few false-positives that aren't packages
        imports.discard("base")
        imports.discard("stats")
        imports.discard("utils")
        imports.discard("graphics")
        imports.discard("methods")
        imports.discard("grDevices")
        imports.discard("datasets")

        installed = _get_r_packages()
        if not installed:
            return None  # graceful: skip check if we couldn't enumerate
        missing = sorted(p for p in imports if p not in installed)
        if missing:
            return (
                f"R 패키지가 서버에 설치되지 않았습니다: "
                f"{', '.join(missing)}. "
                f"설치된 대안 패키지로 다시 생성해 주세요. "
                f"(자주 쓰는 대안: ggplot2 + ggrepel, pheatmap, plotly, "
                f"survival/survminer, DESeq2/edgeR/limma, clusterProfiler, "
                f"EnhancedVolcano, ComplexHeatmap, ggridges, UpSetR)"
            )

    elif language == "python":
        # import X / import X.y / from X import ... / from X.y import ...
        # `import a, b as c, d` lists every module on the line.
        imp_re = re.compile(
            r"^\s*(?:from\s+([\w\.]+)\s+import\s+|import\s+([\w\.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w\.]+(?:\s+as\s+\w+)?)*))",
            re.MULTILINE,
        )
        imports: set[str] = set()
        for m in imp_re.finditer(code):
            names = [m.group(1)] if m.group(1) else [
                re.split(r"\s+as\s+", part.strip())[0] for part in m.group(2).split(",")]
            for name in names:
                mod = (name or "").split(".")[0].strip()
                if mod and mod not in _PY_STDLIB:
                    imports.add(mod.lower())

        installed = _get_python_packages()
        if not installed:
            return None
        missing = []
        for imp in sorted(imports):
            # Try direct match
            if imp in installed:
                continue
            # Try via pip → import alias mapping (e.g. import sklearn → pip
            # name scikit-learn)
            pip_name = _PY_IMPORT_TO_PIP.get(imp, imp)
            if pip_name.lower() in installed:
                continue
            if pip_name.lower().replace("-", "_") in installed:
                continue
            missing.append(imp)
        if missing:
            return (
                f"Python 패키지가 서버에 설치되지 않았습니다: "
                f"{', '.join(missing)}. "
                f"설치된 대안 패키지로 다시 생성해 주세요. "
                f"(자주 쓰는 대안: pandas, numpy, scipy, statsmodels, "
                f"scikit-learn, matplotlib, seaborn, plotly, scanpy, "
                f"pydeseq2, biopython, lifelines)"
            )

    return None


# === Layer 2 + 3: Sandboxed Execution ===

def _run_sandboxed(
    code: str, language: str, timeout: int,
    input_files: dict[str, bytes] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Run code in a temp dir with subprocess + resource limits."""
    start = time.time()

    with tempfile.TemporaryDirectory(prefix="copal_") as tmpdir:
        # Write script
        ext = ".R" if language == "r" else ".py"
        script_path = os.path.join(tmpdir, f"script{ext}")
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(code)

        # Write any input data files (e.g. the real uploaded table for COPAL
        # Insight) so the generated code can read them via a relative path.
        # basename() defends against a stray "../" even though today's only
        # caller (Results_Agent) supplies trusted, fixed filenames.
        if input_files:
            for name, content in input_files.items():
                safe_name = os.path.basename(name)
                if not safe_name:
                    continue
                with open(os.path.join(tmpdir, safe_name), "wb") as f:
                    f.write(content)

        # Build command
        if language == "r":
            cmd = [_rscript_bin(), "--no-site-file", "--no-environ", script_path]
        else:
            cmd = [PYTHON_BIN, script_path]

        # Minimal environment.
        # R/pandoc may live in a conda prefix rather than a system path (e.g. when
        # the host has no root access to `apt install r-base`). COPAL_R_BIN points
        # at that prefix's bin dir and is prepended when set; the minimal system
        # path is kept as the fallback so nothing changes on a stock install.
        _path = "/usr/bin:/bin:/usr/local/bin"
        _r_bin = os.environ.get("COPAL_R_BIN", "").strip()
        if _r_bin and os.path.isdir(_r_bin):
            _path = f"{_r_bin}:{_path}"

        env = {
            "HOME": tmpdir,
            "TMPDIR": tmpdir,
            "PATH": _path,
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            # Pin BLAS/OpenMP to a single thread. These libraries size their
            # per-thread scratch buffers by CPU count, so on a many-core host
            # (48 cores here) they blow past the sandbox's RLIMIT_AS before any
            # user code runs — OpenBLAS aborts with "Memory allocation still
            # failed after 10 retries". Sandbox previews are small plots, so
            # single-threaded is the right trade regardless of core count.
            "OPENBLAS_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
        }

        input_bytes = sum(len(c) for c in (input_files or {}).values())
        try:
            return _launch_and_watch(cmd, env, tmpdir, timeout, start,
                                     WORK_DIR_LIMIT_BYTES + input_bytes, cancel_event)
        except Exception as e:
            logger.error(f"Sandbox execution error: {e}")
            return _error_result("error", f"Execution failed: {e}")


# === Layer 2b: isolation (gateway/_sandbox_launch.py) ===
#
# The child is gateway/_sandbox_launch.py. It sets the rlimits, restricts itself with
# Landlock (read-only system dirs and the Python/R prefixes, full access to its tempdir
# only, and at ABI >= 4 no TCP bind/connect — localhost included, so code can't reach
# Ollama, Redis or the API), installs a seccomp filter (no sockets or io_uring, no
# signals or ptrace aimed outside its own process group, no setsid/setpgid), then execs
# R or Python. /proc is deliberately absent: /proc/<api pid>/environ holds the API keys.
#
# It runs inside `systemd-run --user --scope`, so the whole process tree shares one
# cgroup: SCOPE_TASKS_MAX, SCOPE_MEM_BYTES and SCOPE_CPU_QUOTA cap the total, which
# per-process rlimits cannot (a fork bomb multiplies them). The scope's first process
# keeps our PID and leads a new session, so killpg() on timeout ends every descendant.
#
# Isolation gate (_isolation_gaps / _launch_and_watch): without Landlock or the seccomp
# filter every install refuses to run. Without the scope, global installs and root
# refuse; local installs run with RLIMIT_NPROC (uid tasks + SCOPE_TASKS_MAX, set by the
# launcher) as the process cap and report the gap in the result's `isolation_gaps`.

_LAUNCHER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_sandbox_launch.py")
_LL_READ_ONLY_DIRS = ["/usr", "/lib", "/lib32", "/lib64", "/bin", "/sbin", "/etc", "/dev"]
# Writable device files: R's system() wrappers (e.g. pandoc for
# htmlwidgets::saveWidget) redirect to /dev/null via the shell.
_LL_WRITABLE_DEVICES = ["/dev/null", "/dev/zero"]
_SECCOMP_MACHINES = ("x86_64", "aarch64")

_libc = ctypes.CDLL(None, use_errno=True)
_LANDLOCK_ABI: int | None = None


def _landlock_abi() -> int:
    """Landlock ABI version of the running kernel, 0 if unavailable (cached)."""
    global _LANDLOCK_ABI
    if _LANDLOCK_ABI is None:
        abi = _libc.syscall(444, None, 0, 1)
        _LANDLOCK_ABI = max(abi, 0)
        if not _LANDLOCK_ABI:
            logger.warning(
                "Landlock unavailable — sandbox runs will be refused "
                f"({os.strerror(ctypes.get_errno())}; needs Linux 5.13+ with Landlock enabled)"
            )
    return _LANDLOCK_ABI


def _sandbox_read_dirs() -> list[str]:
    """Directories the child may read: system dirs + interpreter prefixes."""
    dirs = list(_LL_READ_ONLY_DIRS)
    # <prefix>/bin/python → <prefix>; covers the conda env and its site-packages.
    dirs.append(os.path.dirname(os.path.dirname(os.path.realpath(PYTHON_BIN))))
    r_bin = os.environ.get("COPAL_R_BIN", "").strip()
    if r_bin:
        dirs.append(os.path.dirname(os.path.realpath(r_bin)))
    return [d for d in dict.fromkeys(dirs) if os.path.isdir(d)]


def _isolation_gaps(use_scope: bool) -> tuple[list[str], list[str]]:
    """What this host cannot enforce, as (hard, soft). Both empty = full isolation.

    hard — Landlock or the seccomp table: without them generated code can read .env /
           $HOME or open sockets, so the run is refused in every mode.
    soft — the systemd user scope (cgroup): local mode runs anyway with RLIMIT_NPROC as
           the process cap and reports the gap; global still refuses.
    """
    import platform
    hard, soft = [], []
    if not _landlock_abi():
        hard.append("Landlock (Linux 5.13+)")
    if platform.machine() not in _SECCOMP_MACHINES:
        hard.append(f"seccomp filter ({platform.machine()})")
    if not use_scope:
        soft.append("systemd-run --user --scope")
    return hard, soft


def _dir_bytes(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue  # removed between walk and stat
    return total


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        logger.debug(f"sandbox group {pgid} already gone")


def _launch_and_watch(cmd: list[str], env: dict[str, str], tmpdir: str,
                      timeout: int, start: float, dir_limit: int,
                      cancel_event: threading.Event | None = None) -> dict[str, Any]:
    """Isolation gate, then run cmd through the launcher (see _run_launcher).

    hard gap (Landlock / seccomp) → blocked in every mode; soft gap (user scope) → blocked
    in global and for root, otherwise run with RLIMIT_NPROC as the process cap.
    """
    from analysis.runner import systemd_scope_ok
    use_scope = systemd_scope_ok()
    hard, soft = _isolation_gaps(use_scope)
    gaps = hard + soft
    if hard or (soft and is_global_mode()):
        logger.error(f"Sandbox refused: isolation unavailable ({', '.join(gaps)})")
        return _error_result(
            "blocked",
            "이 서버에서는 코드 격리를 쓸 수 없어 실행하지 않습니다 "
            f"(Code isolation unavailable on this server: {', '.join(gaps)}).",
            isolation_gaps=gaps,
        )
    if soft and os.getuid() == 0:
        # RLIMIT_NPROC is not enforced for root, so there would be no process cap at all.
        logger.error("Sandbox refused: running as root without a systemd user scope")
        return _error_result(
            "blocked",
            "root 계정으로는 cgroup scope 없이 샌드박스를 실행하지 않습니다 "
            "(Refusing to run the sandbox as root without a systemd user scope).",
            isolation_gaps=gaps,
        )
    if soft:
        logger.warning(f"Sandbox runs with reduced isolation: missing {', '.join(soft)} "
                       f"— process count capped by RLIMIT_NPROC (+{SCOPE_TASKS_MAX})")

    spec = {
        "rlimits": {"RLIMIT_AS": MEM_LIMIT_BYTES, "RLIMIT_FSIZE": FILE_LIMIT_BYTES,
                    "RLIMIT_CPU": CPU_LIMIT_SEC},
        # Without the cgroup, RLIMIT_NPROC (uid-wide tasks + headroom, computed in the
        # launcher from the real uid) is the only process cap.
        "nproc_headroom": None if use_scope else SCOPE_TASKS_MAX,
        "landlock": {"read_dirs": _sandbox_read_dirs(),
                     "rw_files": [f for f in _LL_WRITABLE_DEVICES if os.path.exists(f)],
                     "write_dir": tmpdir, "require": True},
        "require_seccomp": True,  # hard gaps are refused above; this is defence in depth
        "cwd": tmpdir, "cmd": cmd, "env": env,
    }
    res = _run_launcher(spec, use_scope, tmpdir, timeout, start, dir_limit, cancel_event)
    res["isolation_gaps"] = soft
    return res


def _run_launcher(spec: dict, use_scope: bool, tmpdir: str, timeout: int, start: float,
                  dir_limit: int, cancel_event: threading.Event | None) -> dict[str, Any]:
    """Start the launcher (inside a scope when available); enforce wall time, work-dir size
    and cancellation."""
    full = [PYTHON_BIN, "-I", _LAUNCHER, json.dumps(spec)]
    if use_scope:
        full = ["systemd-run", "--user", "--scope", "-q", "--collect",
                f"--unit=copal-sandbox-{uuid.uuid4().hex[:12]}",
                "-p", f"TasksMax={SCOPE_TASKS_MAX}",
                "-p", f"MemoryMax={SCOPE_MEM_BYTES}", "-p", "MemorySwapMax=0",
                "-p", f"CPUQuota={SCOPE_CPU_QUOTA}", "--"] + full
    # systemd-run talks to the user manager over D-Bus; the sandboxed command itself
    # gets only `env` (the launcher execs with it).
    outer_env = {"PATH": "/usr/bin:/bin",
                 "XDG_RUNTIME_DIR": os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"),
                 "DBUS_SESSION_BUS_ADDRESS": os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")}

    # stdout/stderr go to unlinked temp files, not pipes: RLIMIT_FSIZE caps them at
    # FILE_LIMIT_BYTES, so a print loop cannot grow this process's memory.
    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        try:
            proc = subprocess.Popen(full, cwd=tmpdir, env=outer_env, stdin=subprocess.DEVNULL,
                                    stdout=out_f, stderr=err_f, start_new_session=True)
        except FileNotFoundError as e:
            return _error_result("error", f"Interpreter not found: {e}")
        status, message = None, None
        try:
            while True:
                try:
                    proc.wait(timeout=_WATCH_INTERVAL_SEC)
                    break
                except subprocess.TimeoutExpired:
                    pass  # still running — check the limits below
                if time.time() - start > timeout:
                    status, message = "timeout", f"Code execution timed out after {timeout} seconds"
                    break
                if cancel_event is not None and cancel_event.is_set():
                    status, message = "cancelled", "Code execution cancelled"
                    break
                if _dir_bytes(tmpdir) > dir_limit:
                    status = "error"
                    message = (f"작업 폴더가 {dir_limit // (1024 * 1024)}MB 를 넘어 실행을 멈췄습니다 "
                               f"(Work directory exceeded {dir_limit // (1024 * 1024)} MB).")
                    break
        finally:
            # Always end the whole group: a finished parent can leave children behind.
            _kill_group(proc.pid)
            proc.wait()

        out_f.seek(0)
        err_f.seek(0)
        stdout = out_f.read().decode("utf-8", errors="replace")
        stderr = err_f.read().decode("utf-8", errors="replace")

    execution_time = time.time() - start
    if status in ("timeout", "cancelled"):
        return {
            "status": status,
            "stdout": stdout,
            "stderr": f"Execution exceeded {timeout}s limit" if status == "timeout" else message,
            "outputs": {"png": [], "html": [], "svg": []},
            "execution_time": execution_time,
            "message": message,
        }
    if status == "error":
        return {
            "status": "error",
            "stdout": stdout,
            "stderr": (stderr + "\n" + message).strip(),
            "outputs": {"png": [], "html": [], "svg": []},
            "execution_time": execution_time,
            "returncode": proc.returncode,
            "message": message,
        }
    return {
        "status": "success" if proc.returncode == 0 else "error",
        "stdout": stdout,
        "stderr": stderr,
        "outputs": _collect_outputs(tmpdir),
        "execution_time": execution_time,
        "returncode": proc.returncode,
    }


# === Output Collection ===

def _collect_outputs(tmpdir: str) -> dict[str, list]:
    """Collect PNG/SVG/HTML outputs from tmpdir."""
    outputs: dict[str, list] = {"png": [], "html": [], "svg": []}

    # Binary formats
    for ext_key in [("*.png", "png"), ("*.svg", "svg")]:
        pattern, key = ext_key
        for path in sorted(glob.glob(os.path.join(tmpdir, pattern))):
            try:
                with open(path, "rb") as f:
                    outputs[key].append(f.read())
            except (OSError, IOError) as e:
                logger.warning(f"Failed to read {path}: {e}")

    # Plotly HTML
    for path in sorted(glob.glob(os.path.join(tmpdir, "*.html"))):
        try:
            with open(path, "r", encoding="utf-8") as f:
                outputs["html"].append(f.read())
        except (OSError, IOError) as e:
            logger.warning(f"Failed to read {path}: {e}")

    return outputs


# === Error Helpers ===

def _error_result(status: str, message: str,
                  isolation_gaps: list[str] | None = None) -> dict[str, Any]:
    return {
        "status": status,
        "stdout": "",
        "stderr": message,
        "outputs": {"png": [], "html": [], "svg": []},
        "execution_time": 0.0,
        "message": message,
        "isolation_gaps": list(isolation_gaps or []),
    }


# === CLI Test ===

if __name__ == "__main__":
    # Simple smoke test
    test_r = '''
    x <- 1:10
    y <- x^2
    cat("Sum:", sum(y), "\\n")
    '''
    print("--- R test ---")
    r = execute_code(test_r, language="r")
    print(f"Status: {r['status']}")
    print(f"Stdout: {r['stdout']}")

    test_py = '''
import numpy as np
x = np.arange(10)
print("Sum:", x.sum())
'''
    print("\n--- Python test ---")
    r = execute_code(test_py, language="python")
    print(f"Status: {r['status']}")
    print(f"Stdout: {r['stdout']}")

    # Blocked pattern test
    print("\n--- Blocked test ---")
    r = execute_code('system("ls")', language="r")
    print(f"Status: {r['status']}, Message: {r.get('message')}")

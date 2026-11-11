# COPAL Builder - R Package Installation Script
# Installs core CRAN + Bioconductor packages for bioinformatics analysis
#
# --verify-only: skip installing, just check this list against
# installed.packages() and exit non-zero if anything is missing. install.sh's
# conda branch (which installs the same set as conda binaries, not from source)
# calls it this way so both install paths are checked against ONE package list.

verify_only <- "--verify-only" %in% commandArgs(trailingOnly = TRUE)

options(repos = c(CRAN = "https://cran.rstudio.com/"))

# CRAN packages
cran_packages <- c(
    # Core data wrangling
    "ggplot2", "dplyr", "tidyr", "readr", "tibble",
    # Survival
    "survival", "survminer",
    # Interactive + static plotting
    "plotly", "htmlwidgets",
    "pheatmap", "RColorBrewer", "viridis",
    # Composition + annotations
    "cowplot", "patchwork", "ggrepel", "ggsignif", "ggridges",
    "ggalluvial", "ggtext",
    # Set / correlation viz
    "UpSetR", "VennDiagram", "ggvenn", "corrplot",
    # Additional modeling utilities
    "broom", "scales"
)

# Install CRAN packages
for (pkg in if (verify_only) character(0) else cran_packages) {
    if (!requireNamespace(pkg, quietly = TRUE)) {
        cat(sprintf("Installing CRAN: %s\n", pkg))
        tryCatch(
            install.packages(pkg, quiet = TRUE),
            error = function(e) cat(sprintf("  Failed: %s - %s\n", pkg, e$message))
        )
    } else {
        cat(sprintf("Already installed: %s\n", pkg))
    }
}

# Bioconductor packages
if (!verify_only && !requireNamespace("BiocManager", quietly = TRUE)) {
    install.packages("BiocManager")
}

bioc_packages <- c(
    # Differential expression
    "DESeq2", "edgeR", "limma",
    # Pathway / enrichment
    "clusterProfiler", "EnhancedVolcano", "fgsea", "GSVA",
    # Annotation
    "org.Hs.eg.db",
    # Advanced visualization
    "ComplexHeatmap", "circlize",
    # Co-expression network analysis
    "WGCNA",
    # Single-cell analysis (heavy — 45+ transitive deps, ~20-60min on ARM64)
    "Seurat"
)

for (pkg in if (verify_only) character(0) else bioc_packages) {
    if (!requireNamespace(pkg, quietly = TRUE)) {
        cat(sprintf("Installing Bioconductor: %s\n", pkg))
        tryCatch(
            BiocManager::install(pkg, update = FALSE, ask = FALSE, quiet = TRUE),
            error = function(e) cat(sprintf("  Failed: %s - %s\n", pkg, e$message))
        )
    } else {
        cat(sprintf("Already installed: %s\n", pkg))
    }
}

# === 최종 검증 ===
# 이전에는 "시도한 패키지 수"만 찍고 끝나서, tryCatch 가 삼킨 설치 실패가
# 아무 신호도 남기지 않았다(종료 코드도 항상 0). 그 결과 프롬프트의
# "설치됨" 목록(agents/core/coding_agent.py)과 서버 실제 상태가 조용히
# 어긋났다 — WGCNA 와 Seurat 이 실제로 이렇게 빠져 있었다.
# 이제 installed.packages() 로 대조하고, 누락이 있으면 non-zero 로 끝낸다.
all_packages <- c(cran_packages, bioc_packages)
installed <- rownames(installed.packages())
missing <- setdiff(all_packages, installed)

cat(sprintf("\n=== %s ===\n", if (verify_only) "Verification" else "Installation Complete"))
cat(sprintf("Requested: %d  ·  Installed: %d  ·  Missing: %d\n",
            length(all_packages), length(all_packages) - length(missing), length(missing)))

if (length(missing) > 0) {
    cat("\nMISSING PACKAGES — these are advertised as installed in\n")
    cat("agents/core/coding_agent.py but are NOT on this server:\n")
    for (pkg in missing) cat(sprintf("  - %s\n", pkg))
    cat("\nGenerated code using these will be rejected by _check_imports().\n")
    quit(status = 1)
}

cat("All requested packages verified present.\n")

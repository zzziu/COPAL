# 단백질 exp/DEP — limma (run.py 가 부른다)
#
#   Rscript limma.R <작업 폴더>
#
# 입력: <작업 폴더>/params.json, work/intensity.tsv(log2, 결측은 NA), work/protein_info.tsv(protein, gene),
#       work/coldata.tsv(group[, batch]), work/comparisons.json(treat, control, tag)
# 출력: work/results/ 아래 표·그림, work/versions.json
#
# 고정 절차 (값은 모두 params.json 에서 온다)
#   1. 유효값 필터: 어느 한 그룹에서라도 ceil(min_valid_frac × 그룹 크기) 개 이상 측정된 단백질만
#   2. 정규화: 샘플별 중앙값을 맞춘다(median centering, 전체 중앙값 수준 유지)
#   3. 결측 대체: imputeLCMD::impute.MinProb(q, tune.sigma = 1), set.seed(seed) — 같은 입력이면 같은 값
#   4. limma: lmFit(~0 + group [+ batch]) → 비교별 contrasts.fit → eBayes(trend = TRUE), BH
#   5. 유의: adj.P < padj & |logFC| >= lfc. 비교한 두 그룹 중 한쪽에서 절반 이상이 대체값이면
#      imputation_driven = TRUE (한쪽에서만 검출된 단백질 — 통계값이 과장되기 쉽다)
#   6. 점검: 실측 단백질 log2FC 의 최빈값(versions.json 의 logfc_mode). 정규화를 바꾸지는 않는다
#   7. GO BP 과대표현 (params.species 가 있을 때만): 유의 단백질의 유전자 vs 배경 = 검정한 단백질의 유전자
#      (전체 유전체가 아니다 — 단백질체는 검출 자체가 고발현 쪽으로 치우친다). BH, RNA 와 같은 기준.
#      ID 는 유전자 이름의 첫 기호(SYMBOL)와 단백질 ID 의 첫 UniProt accession 중 OrgDb 에 더 많이 연결되는 쪽
#      (UniProt 은 Entrez ID 로 바꿔 넘긴다 — keyType UNIPROT 은 메모리를 7GB 넘게 쓴다).
#      연결률 < 50% 면 하지 않고 "id_unmapped", 유의 유전자 < 10 이면 "skipped_too_few_genes"
# 네트워크는 쓸 수 없다(샌드박스). 병렬은 쓰지 않는다.

suppressPackageStartupMessages({
  library(jsonlite)
  library(limma)
  library(imputeLCMD)
  library(ggplot2)
  library(ComplexHeatmap)
})

args <- commandArgs(trailingOnly = TRUE)
job <- args[1]
P <- fromJSON(file.path(job, "params.json"), simplifyVector = TRUE)
p <- P$params
work <- P$work_dir
out <- file.path(work, "results")

prog <- function(step, frac) {
  cat(toJSON(list(step = step, frac = frac, t = as.numeric(Sys.time())), auto_unbox = TRUE), "\n",
      file = file.path(work, "progress.jsonl"), append = TRUE, sep = "")
}
save_png <- function(file, expr, w = 7, h = 6) {
  png(file.path(out, file), width = w, height = h, units = "in", res = 150, type = "cairo")
  on.exit(dev.off())
  force(expr)
}
wtsv <- function(df, file) write.table(df, file.path(out, file), sep = "\t", quote = FALSE,
                                       row.names = FALSE, na = "")

# ID 는 글자 그대로 쓴다 ("NA" 같은 ID 도 결측으로 바꾸지 않는다). 빈 칸만 결측이다.
tab <- read.delim(file.path(work, "intensity.tsv"), check.names = FALSE, na.strings = "",
                  colClasses = c("character", rep("numeric", length(strsplit(readLines(
                    file.path(work, "intensity.tsv"), n = 1), "\t")[[1]]) - 1)))
raw <- as.matrix(tab[, -1, drop = FALSE]); rownames(raw) <- tab[[1]]
info <- read.delim(file.path(work, "protein_info.tsv"), check.names = FALSE, colClasses = "character",
                   na.strings = character(0))
gene_of <- setNames(info$gene, info$protein)
coldata <- read.delim(file.path(work, "coldata.tsv"), row.names = 1, check.names = FALSE,
                      colClasses = "character")
raw <- raw[, rownames(coldata), drop = FALSE]
grp <- factor(coldata$group)
has_batch <- "batch" %in% colnames(coldata)

# 1. 유효값 필터
prog("filter", 0.2)
need <- sapply(levels(grp), function(g) ceiling(p$min_valid_frac * sum(grp == g) - 1e-9))
valid <- sapply(levels(grp), function(g) rowSums(!is.na(raw[, grp == g, drop = FALSE])))
if (is.null(dim(valid))) valid <- matrix(valid, nrow = 1, dimnames = list(rownames(raw), levels(grp)))
keep <- apply(sweep(valid, 2, need, ">="), 1, any)
mat <- raw[keep, , drop = FALSE]
n_input <- nrow(raw); n_kept <- nrow(mat)
if (n_kept < 10) {  # 입력 탓 실패는 화면 문구가 있는 코드로 알린다
  cat("[pipeline-error] too_few_after_filter\n", file = stderr()); quit(status = 2)
}

# 결측 분포 (필터 전·후)
miss <- data.frame(sample = factor(colnames(raw), levels = colnames(raw)), group = grp,
                   missing = 100 * colMeans(is.na(raw)), missing_after_filter = 100 * colMeans(is.na(mat)))
g <- ggplot(miss, aes(sample, missing, fill = group)) + geom_col() + theme_bw() +
  ylab("% missing (all proteins)") + xlab(NULL) + ggtitle("Missing values per sample") +
  theme(axis.text.x = element_text(angle = 45, hjust = 1))
ggsave(file.path(out, "missing_values.png"), g, width = 7, height = 4.5, dpi = 150)

# 2. 정규화
prog("normalize", 0.35)
med <- apply(mat, 2, median, na.rm = TRUE)
norm <- sweep(mat, 2, med - median(med), "-")
bx <- rbind(data.frame(sample = rep(colnames(mat), each = nrow(mat)), value = as.vector(mat), stage = "before"),
            data.frame(sample = rep(colnames(norm), each = nrow(norm)), value = as.vector(norm), stage = "after"))
bx$stage <- factor(bx$stage, levels = c("before", "after"))
bx$sample <- factor(bx$sample, levels = colnames(mat))
g <- ggplot(bx[!is.na(bx$value), ], aes(sample, value)) + geom_boxplot(outlier.size = 0.3) +
  facet_wrap(~stage, ncol = 1) + theme_bw() + ylab("log2 intensity") + xlab(NULL) +
  ggtitle("Median normalization") + theme(axis.text.x = element_text(angle = 45, hjust = 1))
ggsave(file.path(out, "normalization.png"), g, width = 7, height = 6, dpi = 150)

# 3. 결측 대체
prog("impute", 0.5)
imputed <- is.na(norm)
set.seed(p$seed)
imp <- impute.MinProb(norm, q = p$impute_q, tune.sigma = 1)
imp <- as.matrix(imp)
dimnames(imp) <- dimnames(norm)

genes <- unname(gene_of[rownames(imp)])
wtsv(data.frame(protein = rownames(norm), gene = genes, round(norm, 5), check.names = FALSE),
     "expression_normalized.tsv")
wtsv(data.frame(protein = rownames(imp), gene = genes, round(imp, 5), check.names = FALSE),
     "expression_imputed.tsv")
wtsv(data.frame(protein = rownames(imputed), gene = genes, imputed * 1L, check.names = FALSE),
     "imputed_mask.tsv")

# PCA·샘플 그림 (batch 를 쓰면 그림용으로만 batch 효과를 뺀다)
pmat <- imp
if (has_batch) pmat <- removeBatchEffect(imp, batch = coldata$batch, design = model.matrix(~ grp))
pc <- prcomp(t(pmat), center = TRUE, scale. = FALSE)
pv <- round(100 * pc$sdev^2 / sum(pc$sdev^2))
pd <- data.frame(PC1 = pc$x[, 1], PC2 = pc$x[, 2], group = grp)
g <- ggplot(pd, aes(PC1, PC2, color = group)) + geom_point(size = 3) +
  xlab(paste0("PC1 (", pv[1], "%)")) + ylab(paste0("PC2 (", pv[2], "%)")) + theme_bw() +
  ggtitle(if (has_batch) "PCA (imputed, batch removed for display)" else "PCA (imputed log2 intensity)")
ggsave(file.path(out, "pca.png"), g, width = 6, height = 5, dpi = 150)

# 4. limma — 그룹 이름은 그대로 쓰지 않고 g1, g2… 로 바꿔 design 열 이름 문제를 피한다
prog("limma", 0.65)
codes <- setNames(paste0("g", seq_along(levels(grp))), levels(grp))
gc <- factor(codes[as.character(grp)], levels = codes)
design <- if (has_batch) model.matrix(~ 0 + gc + factor(coldata$batch)) else model.matrix(~ 0 + gc)
colnames(design)[seq_along(codes)] <- codes
colnames(design) <- make.names(colnames(design))
fit <- lmFit(imp, design)

comparisons <- fromJSON(file.path(work, "comparisons.json"), simplifyVector = TRUE)
if (is.data.frame(comparisons)) comparisons <- split(comparisons, seq_len(nrow(comparisons)))

# 7. GO 준비 — 검정한 단백질마다 OrgDb 키 하나. 결과는 list(...) 또는 상태 문자열
species <- if (is.null(p$species) || identical(p$species, "")) NA_character_ else p$species
orgdb_name <- if (identical(species, "mouse")) "org.Mm.eg.db" else "org.Hs.eg.db"
first_tok <- function(x) trimws(sub(";.*$", "", x))
acc_of <- function(x) {  # "sp|P12345|ACTB_HUMAN;…" · "P12345-2" → "P12345"
  x <- sub("#\\d+$", "", first_tok(x))
  x <- ifelse(grepl("^(sp|tr)\\|", x), sub("^(sp|tr)\\|([^|]+)\\|.*$", "\\2", x), x)
  sub("-\\d+$", "", x)
}
go_prep <- if (is.na(species)) "skipped_no_species" else tryCatch({
  suppressPackageStartupMessages({ library(clusterProfiler); library(orgdb_name, character.only = TRUE) })
  db <- get(orgdb_name)
  tested <- rownames(imp)
  sym <- first_tok(unname(gene_of[tested])); acc <- acc_of(tested)
  sym[!(sym %in% AnnotationDbi::keys(db, keytype = "SYMBOL"))] <- ""  # 유전자 이름 없음(ID 로 대신)·옛 이름은 빼고 센다
  r_sym <- mean(nzchar(sym))
  r_acc <- mean(acc %in% AnnotationDbi::keys(db, keytype = "UNIPROT"))
  if (r_acc > r_sym) {
    # enrichGO(keyType = "UNIPROT") 는 GO 주석 전체를 UniProt 로 펼쳐 메모리를 7GB 넘게 쓴다 —
    # accession 을 먼저 Entrez ID 로 바꿔 넘긴다 (1.8GB 수준, 결과는 같은 유전자 단위)
    ent <- suppressMessages(AnnotationDbi::mapIds(db, keys = unique(acc[nzchar(acc)]), column = "ENTREZID",
                                                  keytype = "UNIPROT", multiVals = "first"))
    eid <- unname(ent[acc]); eid[is.na(eid)] <- ""
    list(db = db, key = "UNIPROT", go_key = "ENTREZID", id = setNames(eid, tested), rate = mean(nzchar(eid)))
  } else list(db = db, key = "SYMBOL", go_key = "SYMBOL", id = setNames(sym, tested), rate = r_sym)
}, error = function(e) { message("GO setup failed: ", conditionMessage(e)); "failed" })
summary <- list()
for (cmp in comparisons) {
  tr <- as.character(cmp$treat); ct <- as.character(cmp$control); tag <- as.character(cmp$tag)
  cv <- setNames(rep(0, ncol(design)), colnames(design))
  cv[codes[[tr]]] <- 1; cv[codes[[ct]]] <- -1
  f2 <- eBayes(contrasts.fit(fit, matrix(cv, ncol = 1, dimnames = list(colnames(design), "c"))), trend = TRUE)
  tt <- topTable(f2, coef = 1, number = Inf, sort.by = "none", adjust.method = "BH")
  ft <- imputed[rownames(tt), grp == tr, drop = FALSE]
  fc <- imputed[rownames(tt), grp == ct, drop = FALSE]
  df <- data.frame(protein = rownames(tt), gene = unname(gene_of[rownames(tt)]),
                   logFC = tt$logFC, AveExpr = tt$AveExpr, t = tt$t, P.Value = tt$P.Value,
                   adj.P.Val = tt$adj.P.Val,
                   n_valid_treat = rowSums(!ft), n_valid_control = rowSums(!fc),
                   imputed_frac_treat = round(rowMeans(ft), 3), imputed_frac_control = round(rowMeans(fc), 3),
                   check.names = FALSE)
  df$imputation_driven <- pmax(df$imputed_frac_treat, df$imputed_frac_control) >= 0.5
  df$significant <- !is.na(df$adj.P.Val) & df$adj.P.Val < p$padj & abs(df$logFC) >= p$lfc
  df$direction <- ifelse(df$significant, ifelse(df$logFC > 0, "up", "down"), "")
  df <- df[order(df$adj.P.Val), ]
  wtsv(df, paste0("dep_", tag, ".tsv"))

  df$class <- factor(ifelse(df$direction == "", "n.s.", df$direction), levels = c("up", "down", "n.s."))
  df$basis <- factor(ifelse(df$imputation_driven, "imputation-driven", "measured in both"),
                     levels = c("measured in both", "imputation-driven"))
  g <- ggplot(df, aes(logFC, -log10(P.Value), color = class, shape = basis)) +
    geom_point(size = 1.2, alpha = 0.75) +
    scale_color_manual(values = c(up = "#d7301f", down = "#2b8cbe", n.s. = "grey70"), drop = FALSE) +
    scale_shape_manual(values = c(`measured in both` = 16, `imputation-driven` = 4), drop = FALSE) +
    geom_vline(xintercept = c(-p$lfc, p$lfc), linetype = "dashed", color = "grey40") +
    theme_bw() + ggtitle(paste0(tr, " vs ", ct)) + labs(color = NULL, shape = NULL)
  ggsave(file.path(out, paste0("volcano_", tag, ".png")), g, width = 6.5, height = 5, dpi = 150)

  sig <- df$protein[df$significant]
  if (length(sig) >= 2) {
    top <- head(sig, 50)
    cols <- rownames(coldata)[coldata$group %in% c(tr, ct)]
    z <- t(scale(t(pmat[top, cols, drop = FALSE])))
    z[is.na(z)] <- 0
    rn <- unname(gene_of[top]); rn[is.na(rn) | rn == ""] <- top[is.na(rn) | rn == ""]
    rownames(z) <- make.unique(rn)
    save_png(paste0("heatmap_", tag, ".png"), draw(Heatmap(z, name = "z-score",
      row_names_gp = gpar(fontsize = 6),
      top_annotation = HeatmapAnnotation(group = droplevels(grp[match(cols, rownames(coldata))])))), w = 7, h = 9)
  }
  # 정규화 점검: 양쪽 그룹 모두 실측인 단백질의 log2FC 가 가장 많이 몰린 지점(최빈값).
  # 대부분이 변하지 않으면 0 근처다. 한 방향으로 변한 단백질이 많으면 중앙값 정규화가 밀려 여기서 드러난다.
  lf <- df$logFC[df$imputed_frac_treat == 0 & df$imputed_frac_control == 0 & is.finite(df$logFC)]
  lfc_mode <- NA
  if (length(lf) >= 100) {
    lo <- quantile(lf, 0.01); hi <- quantile(lf, 0.99)
    dn <- density(lf[lf >= lo & lf <= hi], n = 2048)
    lfc_mode <- round(dn$x[which.max(dn$y)], 3)
  }

  go_status <- if (is.character(go_prep)) go_prep else "skipped_too_few_genes"
  map_rate <- if (is.list(go_prep)) round(go_prep$rate, 3) else NA
  n_go_sig <- NA; n_go_universe <- NA
  if (is.list(go_prep)) {
    ids <- go_prep$id
    univ <- unique(ids[nzchar(ids)])
    sg <- unique(ids[sig]); sg <- sg[nzchar(sg)]
    n_go_sig <- length(sg); n_go_universe <- length(univ)
    if (go_prep$rate < 0.5) {
      go_status <- "id_unmapped"
    } else if (length(sg) >= 10) {
      go_status <- tryCatch({
        ego <- enrichGO(gene = sg, universe = univ, OrgDb = go_prep$db, keyType = go_prep$go_key, ont = "BP",
                        pAdjustMethod = "BH", pvalueCutoff = 0.05, qvalueCutoff = 0.2,
                        readable = identical(go_prep$go_key, "ENTREZID"))
        if (is.null(ego)) stop("no_annotated")  # 유의 유전자에 GO BP 주석이 하나도 없음
        gt <- as.data.frame(ego)
        wtsv(gt, paste0("go_", tag, ".tsv"))
        if (nrow(gt) > 0) {
          ggsave(file.path(out, paste0("go_", tag, ".png")),
                 enrichplot::dotplot(ego, showCategory = 15) + ggtitle(paste0("GO BP: ", tr, " vs ", ct)),
                 width = 8, height = 7, dpi = 150)
          "done"
        } else "no_terms"
      }, error = function(e) {
        if (identical(conditionMessage(e), "no_annotated")) return("skipped_too_few_genes")
        message("GO failed: ", conditionMessage(e)); "failed"
      })
    }
  }
  summary[[tag]] <- list(treat = tr, control = ct, n_up = sum(df$direction == "up"),
                         n_down = sum(df$direction == "down"),
                         n_sig_imputation_driven = sum(df$significant & df$imputation_driven),
                         logfc_mode = lfc_mode, n_mode = length(lf),
                         go = go_status, go_id_map_rate = map_rate,
                         go_keytype = if (is.list(go_prep)) go_prep$key else NA,
                         go_n_genes = n_go_sig, go_n_universe = n_go_universe)
}

prog("versions", 0.9)
ver <- function(x) tryCatch(as.character(packageVersion(x)), error = function(e) NA)
writeLines(toJSON(list(R = R.version.string, limma = ver("limma"), imputeLCMD = ver("imputeLCMD"),
                       clusterProfiler = if (is.na(species)) NA else ver("clusterProfiler"),
                       OrgDb = if (is.na(species)) NA else ver(orgdb_name),
                       n_input = n_input, n_tested = n_kept, comparisons = summary),
                  auto_unbox = TRUE, pretty = TRUE), file.path(work, "versions.json"))

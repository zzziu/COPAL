# RNA-seq DEG — DESeq2 (run.py 가 부른다)
#
#   Rscript deseq2.R <작업 폴더>
#
# 입력: <작업 폴더>/params.json, work/counts.tsv(정수, 유전자 × 샘플), work/coldata.tsv(group[, batch]),
#       work/analysis.json(id_type, species)
# 출력: work/results/ 아래 표·그림, work/versions.json
#
# 고정 절차 (값은 모두 params.json 에서 온다 — 이 파일에 사용자 값을 끼워 넣지 않는다)
#   1. 저발현 제거: 가장 작은 그룹 크기만큼의 샘플에서 count >= min_count
#   2. DESeq(~ [batch +] group)
#   3. 비교마다 results(contrast, alpha=padj) — 유의 판정과 volcano 는 MLE log2FC
#      lfcShrink(type="ashr") 는 순위·MA 그림용 별도 컬럼
#   4. VST → PCA, 샘플 거리, 상위 50 heatmap
#   5. GO BP 과대표현(유의 유전자 10개 이상일 때): universe = 필터 후 검정한 유전자, BH.
#      검정한 유전자 ID 가 OrgDb 에 절반도 연결되지 않으면 GO 를 하지 않고 "id_unmapped" 로 알린다
#      (종을 잘못 골랐거나 ID 형식이 다를 때 — "GO 결과 없음"과 구분한다)
#   batch 를 쓰면 PCA·샘플 거리·heatmap 은 limma::removeBatchEffect 를 거친 VST 로 그린다(검정에는 영향 없음)
# 네트워크는 쓸 수 없다(샌드박스). 병렬은 쓰지 않는다.

suppressPackageStartupMessages({
  library(jsonlite)
  library(DESeq2)
  library(ggplot2)
  library(ComplexHeatmap)
})

args <- commandArgs(trailingOnly = TRUE)
job <- args[1]
P <- fromJSON(file.path(job, "params.json"), simplifyVector = TRUE)
p <- P$params
work <- P$work_dir
out <- file.path(work, "results")
A <- fromJSON(file.path(work, "analysis.json"), simplifyVector = TRUE)

prog <- function(step, frac) {
  cat(toJSON(list(step = step, frac = frac, t = as.numeric(Sys.time())), auto_unbox = TRUE), "\n",
      file = file.path(work, "progress.jsonl"), append = TRUE, sep = "")
}
safe <- function(x) gsub("[^A-Za-z0-9._-]", "_", x)
save_png <- function(file, expr, w = 7, h = 6) {
  png(file.path(out, file), width = w, height = h, units = "in", res = 150, type = "cairo")
  on.exit(dev.off())
  force(expr)
}

counts <- as.matrix(read.delim(file.path(work, "counts.tsv"), row.names = 1, check.names = FALSE))
coldata <- read.delim(file.path(work, "coldata.tsv"), row.names = 1, check.names = FALSE,
                      stringsAsFactors = FALSE, colClasses = "character")
coldata$group <- factor(coldata$group)
has_batch <- "batch" %in% colnames(coldata)
if (has_batch) coldata$batch <- factor(coldata$batch)
design <- if (has_batch) ~ batch + group else ~ group

prog("filter", 0.2)
dds <- DESeqDataSetFromMatrix(countData = counts[, rownames(coldata)], colData = coldata, design = design)
min_n <- min(table(coldata$group))
keep <- rowSums(counts(dds) >= p$min_count) >= min_n
dds <- dds[keep, ]
n_tested <- nrow(dds)

prog("deseq2", 0.35)
dds <- DESeq(dds, quiet = TRUE)

prog("normalize", 0.55)
# vst() 는 평균 정규화 count > 5 인 유전자가 1000개 이상이어야 한다 — 모자라면 전체 변환으로
vsd <- tryCatch(vst(dds, blind = TRUE),
                error = function(e) varianceStabilizingTransformation(dds, blind = TRUE))
norm <- counts(dds, normalized = TRUE)
write.table(data.frame(gene = rownames(norm), round(norm, 3), check.names = FALSE),
            file.path(out, "normalized_counts.tsv"), sep = "\t", quote = FALSE, row.names = FALSE)
vmat <- assay(vsd)
write.table(data.frame(gene = rownames(vmat), round(vmat, 4), check.names = FALSE),
            file.path(out, "vst.tsv"), sep = "\t", quote = FALSE, row.names = FALSE)
if (has_batch) {
  # 그림용으로만 batch 효과를 뺀다 (그룹 효과는 보존)
  vmat <- limma::removeBatchEffect(vmat, batch = coldata$batch,
                                   design = model.matrix(~ group, data = coldata))
  assay(vsd) <- vmat
}

pca <- plotPCA(vsd, intgroup = "group", returnData = TRUE)
pv <- round(100 * attr(pca, "percentVar"))
g <- ggplot(pca, aes(PC1, PC2, color = group)) + geom_point(size = 3) +
  xlab(paste0("PC1 (", pv[1], "%)")) + ylab(paste0("PC2 (", pv[2], "%)")) +
  theme_bw() + ggtitle(if (has_batch) "PCA (VST, batch removed for display)" else "PCA (VST)")
ggsave(file.path(out, "pca.png"), g, width = 6, height = 5, dpi = 150)

d <- as.matrix(dist(t(vmat)))
save_png("sample_distance.png", draw(Heatmap(d, name = "distance",
  top_annotation = HeatmapAnnotation(group = coldata$group))), w = 7, h = 6)

prog("compare", 0.65)
comparisons <- fromJSON(file.path(work, "comparisons.json"), simplifyVector = TRUE)  # treat, control, tag
if (is.data.frame(comparisons)) comparisons <- split(comparisons, seq_len(nrow(comparisons)))
summary <- list()
for (cmp in comparisons) {
  tr <- as.character(cmp$treat); ct <- as.character(cmp$control)
  tag <- as.character(cmp$tag)  # run.py 가 정한 이름 (비교끼리 겹치지 않게)
  res <- results(dds, contrast = c("group", tr, ct), alpha = p$padj)
  shr <- lfcShrink(dds, contrast = c("group", tr, ct), res = res, type = "ashr", quiet = TRUE)
  df <- data.frame(gene = rownames(res), baseMean = res$baseMean,
                   log2FoldChange = res$log2FoldChange, lfcSE = res$lfcSE, stat = res$stat,
                   pvalue = res$pvalue, padj = res$padj, log2FC_shrunk = shr$log2FoldChange,
                   check.names = FALSE)
  df$significant <- !is.na(df$padj) & df$padj < p$padj & abs(df$log2FoldChange) >= p$lfc
  df$direction <- ifelse(df$significant, ifelse(df$log2FoldChange > 0, "up", "down"), "")
  df <- df[order(df$padj, na.last = TRUE), ]
  write.table(df, file.path(out, paste0("deg_", tag, ".tsv")), sep = "\t", quote = FALSE,
              row.names = FALSE, na = "")

  vd <- df[!is.na(df$pvalue), ]
  vd$class <- factor(ifelse(vd$direction == "", "n.s.", vd$direction), levels = c("up", "down", "n.s."))
  g <- ggplot(vd, aes(log2FoldChange, -log10(pvalue), color = class)) +
    geom_point(size = 0.8, alpha = 0.7) +
    scale_color_manual(values = c(up = "#d7301f", down = "#2b8cbe", n.s. = "grey70"), drop = FALSE) +
    geom_vline(xintercept = c(-p$lfc, p$lfc), linetype = "dashed", color = "grey40") +
    theme_bw() + ggtitle(paste0(tr, " vs ", ct)) + labs(color = NULL)
  ggsave(file.path(out, paste0("volcano_", tag, ".png")), g, width = 6, height = 5, dpi = 150)

  md <- df[!is.na(df$log2FC_shrunk) & df$baseMean > 0, ]
  g <- ggplot(md, aes(log10(baseMean), log2FC_shrunk, color = significant)) +
    geom_point(size = 0.6, alpha = 0.6) +
    scale_color_manual(values = c(`TRUE` = "#d7301f", `FALSE` = "grey70")) +
    geom_hline(yintercept = 0) + theme_bw() + ggtitle(paste0("MA: ", tr, " vs ", ct)) +
    ylab("log2 fold change (shrunken, ashr)") + labs(color = "significant")
  ggsave(file.path(out, paste0("ma_", tag, ".png")), g, width = 6, height = 5, dpi = 150)

  sig <- df$gene[df$significant]
  if (length(sig) >= 2) {
    top <- head(sig, 50)
    cols <- rownames(coldata)[coldata$group %in% c(tr, ct)]
    z <- t(scale(t(vmat[top, cols, drop = FALSE])))
    z[is.na(z)] <- 0
    save_png(paste0("heatmap_", tag, ".png"), draw(Heatmap(z, name = "z-score",
      show_row_names = length(top) <= 50, row_names_gp = gpar(fontsize = 6),
      top_annotation = HeatmapAnnotation(group = droplevels(coldata[cols, "group"])))), w = 7, h = 9)
  }

  go_status <- "skipped_too_few_genes"
  map_rate <- NA
  if (length(sig) >= 10) {
    orgdb <- if (identical(A$species, "mouse")) "org.Mm.eg.db" else "org.Hs.eg.db"
    key <- if (identical(A$id_type, "ensembl")) "ENSEMBL" else "SYMBOL"
    go_status <- tryCatch({
      suppressPackageStartupMessages({ library(clusterProfiler); library(orgdb, character.only = TRUE) })
      known <- AnnotationDbi::keys(get(orgdb), keytype = key)
      map_rate <- mean(df$gene %in% known)
      if (map_rate < 0.5) stop("id_unmapped")
      ego <- enrichGO(gene = sig, universe = df$gene, OrgDb = get(orgdb), keyType = key, ont = "BP",
                      pAdjustMethod = "BH", pvalueCutoff = 0.05, qvalueCutoff = 0.2,
                      readable = identical(key, "ENSEMBL"))
      if (is.null(ego)) stop("id_unmapped")  # 유의 유전자가 하나도 연결되지 않음
      gt <- as.data.frame(ego)
      write.table(gt, file.path(out, paste0("go_", tag, ".tsv")), sep = "\t", quote = FALSE, row.names = FALSE)
      if (nrow(gt) > 0) {
        ggsave(file.path(out, paste0("go_", tag, ".png")),
               enrichplot::dotplot(ego, showCategory = 15) + ggtitle(paste0("GO BP: ", tr, " vs ", ct)),
               width = 8, height = 7, dpi = 150)
        "done"
      } else "no_terms"
    }, error = function(e) {
      if (identical(conditionMessage(e), "id_unmapped")) return("id_unmapped")
      message("GO failed: ", conditionMessage(e)); "failed"
    })
  }
  summary[[tag]] <- list(treat = tr, control = ct, n_up = sum(df$direction == "up"),
                         n_down = sum(df$direction == "down"), go = go_status,
                         go_id_map_rate = map_rate)
}

prog("versions", 0.9)
ver <- function(x) tryCatch(as.character(packageVersion(x)), error = function(e) NA)
writeLines(toJSON(list(
  R = R.version.string, DESeq2 = ver("DESeq2"), ashr = ver("ashr"),
  clusterProfiler = ver("clusterProfiler"),
  OrgDb = ver(if (identical(A$species, "mouse")) "org.Mm.eg.db" else "org.Hs.eg.db"),
  n_tested = n_tested, n_input = nrow(counts), comparisons = summary
), auto_unbox = TRUE, pretty = TRUE), file.path(work, "versions.json"))

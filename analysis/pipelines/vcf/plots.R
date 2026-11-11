# VCF 주석 결과 그림 (run.py 가 만든 작은 표 work/plot_*.tsv 를 읽는다)
suppressPackageStartupMessages({ library(jsonlite); library(ggplot2) })
num <- scales::label_comma()  # 3e+05 같은 지수 표기 대신 300,000
job <- commandArgs(trailingOnly = TRUE)[1]
P <- fromJSON(file.path(job, "params.json"))
work <- P$work_dir
out <- file.path(work, "results")
rd <- function(f) read.delim(file.path(work, f), check.names = FALSE, stringsAsFactors = FALSE)

eff <- rd("plot_effects.tsv")
if (nrow(eff)) {
  eff$effect <- factor(eff$effect, levels = rev(eff$effect))
  g <- ggplot(eff, aes(effect, n)) + geom_col(fill = "#4c72b0") + coord_flip() + theme_bw() +
    scale_y_continuous(labels = num) +
    xlab(NULL) + ylab("variants") + ggtitle("Consequence types (most severe per variant)")
  ggsave(file.path(out, "effects.png"), g, width = 7, height = 5, dpi = 150)
}
imp <- rd("plot_impact.tsv")
imp$impact <- factor(imp$impact, levels = c("HIGH", "MODERATE", "LOW", "MODIFIER"))
g <- ggplot(imp, aes(impact, n, fill = impact)) + geom_col(show.legend = FALSE) + theme_bw() +
  scale_fill_manual(values = c(HIGH = "#d7301f", MODERATE = "#fc8d59", LOW = "#fdcc8a", MODIFIER = "grey70")) +
  scale_y_continuous(labels = num) +
  xlab(NULL) + ylab("variants") + ggtitle("Predicted impact (SnpEff)")
ggsave(file.path(out, "impact.png"), g, width = 6, height = 4, dpi = 150)

gn <- rd("plot_genes.tsv")
if (nrow(gn)) {
  multi <- length(P$params) && nrow(rd("plot_samples.tsv")) >= 2
  gl <- rbind(data.frame(gene = gn$gene, impact = "HIGH", n = gn$n_high),
              data.frame(gene = gn$gene, impact = "MODERATE", n = gn$n_moderate))
  gl$gene <- factor(gl$gene, levels = rev(gn$gene))
  g <- ggplot(gl, aes(gene, n, fill = impact)) + geom_col() + coord_flip() + theme_bw() +
    scale_fill_manual(values = c(HIGH = "#d7301f", MODERATE = "#fc8d59")) + xlab(NULL) +
    scale_y_continuous(labels = num) +
    ylab("variants") + ggtitle(if (multi) "Genes with HIGH/MODERATE variants (ordered by samples affected)"
                               else "Genes with HIGH/MODERATE variants")
  ggsave(file.path(out, "top_genes.png"), g, width = 7, height = 6, dpi = 150)
}
sm <- rd("plot_samples.tsv")
if (nrow(sm) >= 2) {
  sm$sample <- factor(sm$sample, levels = sm$sample)
  g <- ggplot(sm, aes(sample, n)) + geom_col(fill = "#55a868") + theme_bw() + xlab(NULL) +
    scale_y_continuous(labels = num) +
    ylab("variants carried") + ggtitle("Variants per sample") +
    theme(axis.text.x = element_text(angle = 45, hjust = 1))
  ggsave(file.path(out, "per_sample.png"), g, width = 7, height = 4.5, dpi = 150)
}

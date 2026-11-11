"""합성 MaxQuant proteinGroups.txt (테스트용). 값은 고정 시드로 매번 같다.

- 단백질 1500개, 그룹 Ctrl·KO 각 3개, log2 존재량 ~ N(26, 2.5), 측정 잡음 sd 0.3, 샘플별 적재량 차이 sd 0.3
- 150개에 log2FC ±1.5 (75 증가, 75 감소)
- 결측: 낮은 값일수록 잘 빠짐(MNAR, 로지스틱, 문턱 23) + 무작위 2%
- KO 에만 있는 단백질 10개 (Ctrl 전부 결측) — 이것만 imputation_driven 이어야 한다
- 오염 20·역서열 15·site 5 행 추가 (빼져야 한다)
- one_sided=True 면 심은 단백질이 모두 증가 (정규화 기준이 밀리는 경우 — 공개 벤치마크 PXD000279 와 같은 꼴)
- genes·ids 를 주면 그 이름을 쓰고(GO 검사용 실제 기호·UniProt), planted_pool 을 주면 심은 단백질의
  절반을 그 위치들에서 고른다(한 GO 과정에 변화가 몰리게). 주지 않으면 예전과 같은 값이 나온다.
"""
import numpy as np
import pandas as pd

SAMPLES = ["Ctrl_1", "Ctrl_2", "Ctrl_3", "KO_1", "KO_2", "KO_3"]


def make(seed: int = 1, n: int = 1500, planted: int = 150, only_ko: int = 10, effect: float = 1.5,
         one_sided: bool = False, genes: list[str] | None = None, ids: list[str] | None = None,
         planted_pool: list[int] | None = None):
    rng = np.random.default_rng(seed)
    base = rng.normal(26, 2.5, n)
    lfc = np.zeros(n)
    if planted_pool is None:
        idx = rng.choice(n, planted + only_ko, replace=False)
    else:
        k = min(planted // 2, len(planted_pool))
        from_pool = rng.choice(np.asarray(planted_pool), k, replace=False)
        rest = rng.choice(np.setdiff1d(np.arange(n), from_pool), planted - k + only_ko, replace=False)
        idx = np.concatenate([from_pool, rest])
    pl, ko_only = idx[:planted], idx[planted:]
    lfc[pl[: planted // 2]], lfc[pl[planted // 2:]] = effect, (effect if one_sided else -effect)
    load = rng.normal(0, 0.3, 6)
    vals = np.empty((n, 6))
    for j in range(6):
        mu = base + (lfc if j >= 3 else 0)
        vals[:, j] = mu + load[j] + rng.normal(0, 0.3, n)
    miss = rng.random((n, 6)) < 1 / (1 + np.exp((vals - 23) * 2))
    miss |= rng.random((n, 6)) < 0.02
    vals[ko_only, 3:] = rng.normal(27, 0.3, (only_ko, 3))
    miss[ko_only, 3:] = False
    miss[ko_only, :3] = True
    inten = np.where(miss, 0.0, np.round(2 ** vals))
    ids = list(ids) if ids is not None else [f"P{i:05d}" for i in range(n)]
    genes = list(genes) if genes is not None else [f"GENE{i}" for i in range(n)]
    df = pd.DataFrame({"Protein IDs": ids, "Majority protein IDs": ids, "Gene names": genes})
    for j, s in enumerate(SAMPLES):
        df[f"Intensity {s}"] = inten[:, j] * 1.1
    for j, s in enumerate(SAMPLES):
        df[f"LFQ intensity {s}"] = inten[:, j]
    df["Reverse"] = ""
    df["Potential contaminant"] = ""
    df["Only identified by site"] = ""
    extra = []
    for k, (col, cnt) in enumerate([("Potential contaminant", 20), ("Reverse", 15), ("Only identified by site", 5)]):
        for m in range(cnt):
            row = {c: (2 ** 30 if "intensity" in c.lower() else "") for c in df.columns}
            row.update({"Protein IDs": f"X{k}_{m}", "Majority protein IDs": f"X{k}_{m}", "Gene names": "", col: "+"})
            extra.append(row)
    df = pd.concat([df, pd.DataFrame(extra)], ignore_index=True)
    return df, {ids[i] for i in pl}, {ids[i] for i in ko_only}


def real_names(rscript: str, n: int = 1500, term: str = "GO:0006955", k: int = 120, species: str = "human",
               seed: int = 11) -> tuple[list[str], list[str], list[int]]:
    """실제 유전자 기호·UniProt accession n 개 (분석 환경의 OrgDb 에서, 고정 시드).

    앞 k 개는 GO 과정 term 에 속한 유전자다 — make(planted_pool=range(k)) 로 변화를 그쪽에 몰 수 있다.
    돌려주는 값: (genes, ids, pool)
    """
    import subprocess
    db = "org.Mm.eg.db" if species == "mouse" else "org.Hs.eg.db"
    code = (
        f"suppressMessages(library({db})); set.seed({seed});"
        f"m <- suppressMessages(AnnotationDbi::select({db}, keys = keys({db}, 'SYMBOL'), keytype = 'SYMBOL',"
        f"  columns = c('UNIPROT', 'ENTREZID'))); m <- m[!is.na(m$UNIPROT), ]; m <- m[!duplicated(m$SYMBOL), ];"
        f"m <- m[!duplicated(m$UNIPROT), ];"
        f"go <- unique(suppressMessages(AnnotationDbi::select({db}, keys = '{term}', keytype = 'GOALL',"
        f"  columns = 'SYMBOL'))$SYMBOL);"
        f"a <- m[m$SYMBOL %in% go, ]; b <- m[!(m$SYMBOL %in% go), ];"
        f"a <- a[sample(nrow(a), {k}), ]; b <- b[sample(nrow(b), {n - k}), ];"
        f"x <- rbind(a, b); cat(paste(x$SYMBOL, x$UNIPROT, sep = '\\t'), sep = '\\n')"
    )
    out = subprocess.run([rscript, "-e", code], capture_output=True, text=True, check=True).stdout
    rows = [ln.split("\t") for ln in out.strip().splitlines()]
    assert len(rows) == n, len(rows)
    return [r[0] for r in rows], [r[1] for r in rows], list(range(k))

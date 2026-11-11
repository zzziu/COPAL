"""VCF 입력 판정 — 표준 라이브러리만 쓴다(API 프로세스에는 bcftools 가 없다).

API(화면의 "자동 확인")와 분석 작업(run.py) 양쪽이 이 파일을 쓴다.

판정
  1. VCF 형식인지 (##fileformat=VCF, #CHROM 머리줄)
  2. 참조 유전체 빌드: ##reference 나 ##contig 의 chr1 길이로 판별
       GRCh38 248956422 · GRCh37/hg19 249250621 · GRCm39 195154279 · GRCm38/mm10 195471971
     GRCh37·GRCm38 은 v1 에서 지원하지 않는다(거부). 헤더로 알 수 없으면 사용자가 고르고,
     작업에서 chr1 의 최대 위치가 그 빌드의 chr1 길이를 넘으면 거부한다.
  3. 염색체 이름 형식(chr1 / 1), 샘플 수·이름, 변이 줄 수(최대 MAX_SCAN 줄까지 센다)
"""
from __future__ import annotations

import gzip
import re
from pathlib import Path

CHR1_LEN = {"GRCh38": 248956422, "GRCh37": 249250621, "GRCm39": 195154279, "GRCm38": 195471971}
SUPPORTED = ("GRCh38", "GRCm39")
REF_HINTS = [("GRCh38", r"grch38|hg38|hs38"), ("GRCh37", r"grch37|hg19|hs37|b37"),
             ("GRCm39", r"grcm39|mm39"), ("GRCm38", r"grcm38|mm10")]
MAX_SCAN = 300_000  # 화면 확인용 (작업은 끝까지 읽는다)
STD_CHROM = re.compile(r"^(chr)?([0-9]{1,2}|X|Y|M|MT)$")
SPECIES = {"GRCh38": "human", "GRCm39": "mouse", "GRCh37": "human", "GRCm38": "mouse"}


class CheckError(ValueError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


def _open(path: Path):
    with open(path, "rb") as f:
        magic = f.read(2)
    if magic == b"\x1f\x8b":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def _chr1_key(name: str) -> bool:
    return name in ("1", "chr1")


def scan(path: str | Path, max_lines: int = MAX_SCAN) -> dict:
    """헤더와 앞부분을 읽어 정보를 모은다. 형식이 아니면 CheckError."""
    path = Path(path)
    info: dict = {"build_header": None, "contig_chr1": None, "samples": [], "chrom_style": None,
                  "n_variants": 0, "n_variants_capped": False, "chrom_max_pos": {}, "has_format": False,
                  "gvcf": False}
    try:
        f = _open(path)
    except OSError as e:
        raise CheckError("unreadable", str(e)[:200]) from e
    with f:
        first = f.readline()
        if not first.startswith("##fileformat=VCF"):
            raise CheckError("not_vcf")
        header_seen = False
        chroms: dict[str, int] = {}
        for line in f:
            if line.startswith("##"):
                low = line.lower()
                if low.startswith("##reference") or low.startswith("##assembly"):
                    for build, pat in REF_HINTS:
                        if re.search(pat, low):
                            info["build_header"] = info["build_header"] or build
                            break
                elif low.startswith("##contig"):
                    m = re.search(r"ID=([^,>]+).*?length=(\d+)", line)
                    if m and _chr1_key(m.group(1)):
                        info["contig_chr1"] = int(m.group(2))
                    a = re.search(r"assembly=([^,>]+)", line)
                    if a and not info["build_header"]:
                        for build, pat in REF_HINTS:
                            if re.search(pat, a.group(1).lower()):
                                info["build_header"] = build
                                break
                continue
            if line.startswith("#CHROM"):
                cols = line.rstrip("\n").split("\t")
                if cols[:8] != ["#CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO"]:
                    raise CheckError("not_vcf", "bad #CHROM line")
                info["has_format"] = len(cols) > 8
                info["samples"] = cols[9:]
                header_seen = True
                continue
            if not header_seen:
                raise CheckError("not_vcf", "no #CHROM line")
            if not line.strip():
                continue
            parts = line.split("\t", 5)
            if len(parts) < 5:
                raise CheckError("not_vcf", "short data line")
            if "<NON_REF>" in parts[4] or "<*>" in parts[4]:
                info["gvcf"] = True
            chrom = parts[0]
            try:
                pos = int(parts[1])
            except ValueError as e:
                raise CheckError("not_vcf", "bad POS") from e
            if pos > chroms.get(chrom, 0):
                chroms[chrom] = pos
            info["n_variants"] += 1
            if info["n_variants"] >= max_lines:
                info["n_variants_capped"] = True
                break
        if not header_seen:
            raise CheckError("not_vcf", "no #CHROM line")
    if info["n_variants"] == 0:
        raise CheckError("no_variants")
    if info["gvcf"]:
        raise CheckError("gvcf_not_supported")  # 참조 블록이 섞인 gVCF — 변이만 뽑은 VCF 가 필요하다
    if not any(STD_CHROM.match(c) for c in chroms):
        raise CheckError("chrom_names_unrecognized", ", ".join(list(chroms)[:5]))
    info["chrom_max_pos"] = chroms
    names = list(chroms)
    info["chrom_style"] = "chr" if sum(n.startswith("chr") for n in names) > len(names) / 2 else "plain"
    return info


def guess_build(info: dict) -> str | None:
    if info.get("contig_chr1"):
        for build, n in CHR1_LEN.items():
            if info["contig_chr1"] == n:
                return build
    return info.get("build_header")


def check_build(info: dict, build: str) -> None:
    """고른 빌드가 파일과 맞는지. 헤더 빌드와 다르거나 chr1 위치가 빌드 길이를 넘으면 거부."""
    hdr = guess_build(info)
    if hdr and hdr != build:
        raise CheckError("build_mismatch", f"header {hdr}, chosen {build}")
    chr1 = max((p for c, p in info["chrom_max_pos"].items() if _chr1_key(c)), default=0)
    if chr1 > CHR1_LEN[build]:
        raise CheckError("build_mismatch", f"chr1 position {chr1} > {CHR1_LEN[build]}")


def inspect(path: str | Path) -> dict:
    try:
        info = scan(path)
    except CheckError as e:
        return {"ok": False, "errors": [e.code], "warnings": [], "info": {"detail": e.detail}}
    build = guess_build(info)
    warnings = []
    if build and build not in SUPPORTED:
        return {"ok": False, "errors": ["unsupported_build"], "warnings": [], "info": {"detail": build}}
    if not build:
        warnings.append("build_unknown")
    if not info["samples"]:
        warnings.append("no_samples")
    out = {k: info[k] for k in ("samples", "chrom_style", "n_variants", "n_variants_capped", "has_format")}
    out.update({"build_guess": build, "species_guess": SPECIES.get(build) if build else None,
                "n_samples": len(info["samples"]), "chromosomes": sorted(info["chrom_max_pos"])[:40]})
    return {"ok": True, "errors": [], "warnings": warnings, "info": out}

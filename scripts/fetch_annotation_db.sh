#!/bin/bash
#
# 변이 주석(VCF 분석)용 참조 데이터를 받는다. 데이터 분석 환경(./aenv)이 있어야 한다.
#
#   ./scripts/fetch_annotation_db.sh GRCh38            # 사람 (SnpEff MANE, 참조 서열, ClinVar)
#   ./scripts/fetch_annotation_db.sh GRCm39            # 마우스 (SnpEff Ensembl, 참조 서열)
#   ./scripts/fetch_annotation_db.sh GRCh38 GRCm39     # 둘 다
#
# 받는 곳: ANALYSIS_REFDB (기본 ~/.local/share/copal/refdb)/<빌드>/
#   snpeff/          SnpEff 데이터베이스 (이름·판 고정)
#   genome.fa(.fai)  참조 서열 — UCSC hg38·mm39 (Ensembl GRCh38·GRCm39 와 같은 서열)에서 주 염색체만
#                    남기고 이름을 Ensembl 식(1..22·19, X, Y, MT)으로 바꾼 것. UCSC 서버가 훨씬 빠르다
#   clinvar.vcf.gz   ClinVar (사람만) — 같은 참조 서열로 정규화(left-align, 다중 대립유전자 분리)해 둔 것
#   manifest.json    판·날짜·SHA256 (분석 결과의 Methods 에 그대로 적힌다)
# 크기: 다 받은 뒤 사람 약 3.6GB, 마우스 약 3.1GB (받는 동안은 압축 파일까지 잠깐 약 1GB 더).
# 이미 받은 파일은 건너뛴다(다시 받으려면 그 빌드 폴더를 지운다).
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
# shellcheck source=_env.sh
. "$SCRIPT_DIR/_env.sh"

AENV="${ANALYSIS_ENV:-$(env_get ANALYSIS_ENV)}"; AENV="${AENV:-./aenv}"
case "$AENV" in /*) ;; *) AENV="$PROJECT_ROOT/${AENV#./}" ;; esac
REFDB="${ANALYSIS_REFDB:-$(env_get ANALYSIS_REFDB)}"; REFDB="${REFDB:-$HOME/.local/share/copal/refdb}"
REFDB="${REFDB/#\~/$HOME}"
SNPEFF_HUMAN=GRCh38.mane.1.5.ensembl
SNPEFF_MOUSE=GRCm39.115

log() { echo "[refdb] $*"; }
die() { echo "[refdb] 중단: $*" >&2; exit 1; }

[ $# -ge 1 ] || { grep '^#' "$0" | sed -n '2,16p'; exit 2; }
for t in snpEff bcftools samtools bgzip tabix java; do
    [ -x "$AENV/bin/$t" ] || die "$AENV/bin/$t 이 없다 — ./scripts/install.sh --with-analysis 를 먼저 실행하세요."
done
export PATH="$AENV/bin:$PATH"

# conda 의 curl 과 Java 는 시스템 인증서 목록을 보지 않는다. TLS 를 검사하는 기관망(인증서를
# 다시 서명하는 장비)에서는 UCSC·NCBI 연결이 "self-signed certificate in certificate chain" 으로
# 끝난다. 시스템 목록이 있으면 그것을 쓰게 한다 — 검증은 그대로 하고, 이미 지정돼 있으면 건드리지 않는다.
for _ca in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt; do
    if [ -r "$_ca" ]; then
        export CURL_CA_BUNDLE="${CURL_CA_BUNDLE:-$_ca}" SSL_CERT_FILE="${SSL_CERT_FILE:-$_ca}"
        break
    fi
done
# Java 는 신뢰 저장소를 따로 본다(Debian · RHEL 경로). 비밀번호는 공개 기본값 changeit — 형식에 따라
# 비밀번호 없이 열면 비어 보일 수 있다. 사용자가 이미 trustStore 를 지정했으면 그대로 둔다.
case "${JAVA_TOOL_OPTIONS:-}" in *javax.net.ssl.trustStore*) ;; *)
    for _ks in /etc/ssl/certs/java/cacerts /etc/pki/ca-trust/extracted/java/cacerts; do
        if [ -r "$_ks" ]; then
            export JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:+$JAVA_TOOL_OPTIONS }-Djavax.net.ssl.trustStore=$_ks -Djavax.net.ssl.trustStorePassword=changeit"
            break
        fi
    done ;;
esac

fetch() {  # URL 대상 — 중간에 끊기면 .part 에서 이어 받는다
    [ -s "$2" ] && { log "  있음: $(basename "$2")"; return 0; }
    log "  받는 중: $1"
    curl -fL --retry 3 -C - -o "$2.part" "$1"
    mv "$2.part" "$2"
}

fasta() {  # 빌드폴더 URL
    local d=$1 url=$2
    if [ ! -s "$d/genome.fa.fai" ]; then
        fetch "$url" "$d/genome.fa.gz"
        log "  참조 서열: 주 염색체만 남기고 이름 바꾸기 (chr1 → 1, chrM → MT), 색인"
        gzip -dc "$d/genome.fa.gz" | awk '
            /^>/ { name = substr($1, 2); keep = (name ~ /^chr([0-9]+|X|Y|M)$/)
                   if (keep) { sub(/^chr/, "", name); if (name == "M") name = "MT"; print ">" name } ; next }
            keep { print }' > "$d/genome.fa.tmp"
        mv "$d/genome.fa.tmp" "$d/genome.fa"
        samtools faidx "$d/genome.fa"
        rm -f "$d/genome.fa.gz"
    else
        log "  있음: genome.fa"
    fi
}

snpeff_db() {  # 빌드폴더 DB이름
    local d=$1 db=$2
    # 디렉터리만 있고 예측 DB 가 비었으면(받다 끊김) 다시 받는다
    if [ ! -s "$d/snpeff/$db/snpEffectPredictor.bin" ]; then
        rm -rf "${d:?}/snpeff/$db"
        log "  SnpEff $db 받는 중"
        mkdir -p "$d/snpeff"
        snpEff download -dataDir "$d/snpeff" "$db" >/dev/null
    else
        log "  있음: SnpEff $db"
    fi
}

clinvar() {
    local d=$1
    if [ ! -s "$d/clinvar.vcf.gz.tbi" ]; then
        fetch "https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar.vcf.gz" "$d/clinvar.raw.vcf.gz"
        local want got
        want="$(curl -fsL https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar.vcf.gz.md5 | cut -d' ' -f1)"
        got="$(md5sum "$d/clinvar.raw.vcf.gz" | cut -d' ' -f1)"
        if [ -n "$want" ] && [ "$want" != "$got" ]; then
            rm -f "$d/clinvar.raw.vcf.gz"
            die "ClinVar 파일이 손상되었다 (md5 불일치) — 다시 실행하세요."
        fi
        log "  ClinVar 정규화 (참조 서열로 left-align, 다중 대립유전자 분리)"
        # ClinVar 는 염색체 이름이 1..22,X,Y,MT 로 참조 서열과 같지만 ##contig 헤더가 없다 — 참조 색인으로
        # 넣고, 참조에 없는 조각 서열은 뺀다. REF 가 참조와 맞지 않는 줄은 버린다(--check-ref x).
        bcftools reheader --fai "$d/genome.fa.fai" -o "$d/clinvar.hdr.vcf.gz" "$d/clinvar.raw.vcf.gz"
        # --no-version: bcftools 가 헤더에 실행 시각을 적으면 같은 ClinVar 판인데 SHA256 이 실행마다 달라진다
        bcftools view --no-version -t "$(cut -f1 "$d/genome.fa.fai" | paste -sd,)" -Ou "$d/clinvar.hdr.vcf.gz" \
            | bcftools norm --no-version -m -any -f "$d/genome.fa" --check-ref x -Oz -o "$d/clinvar.vcf.gz.tmp" \
            2> "$d/clinvar.norm.log"
        rm -f "$d/clinvar.hdr.vcf.gz"
        mv "$d/clinvar.vcf.gz.tmp" "$d/clinvar.vcf.gz"
        tabix -f -p vcf "$d/clinvar.vcf.gz"
        rm -f "$d/clinvar.raw.vcf.gz"
    else
        log "  있음: ClinVar"
    fi
}

manifest() {  # 빌드폴더 빌드 SnpEffDB
    local d=$1 build=$2 db=$3 cv_date="" cv_sha=""
    if [ -s "$d/clinvar.vcf.gz" ]; then
        cv_date="$(bcftools view -h "$d/clinvar.vcf.gz" | sed -n 's/^##fileDate=//p' | head -1)"
        cv_sha="$(sha256sum "$d/clinvar.vcf.gz" | cut -d' ' -f1)"
    fi
    # Java 는 JAVA_TOOL_OPTIONS 가 있으면 "Picked up ..." 을 먼저 찍는다 — SnpEff 로 시작하는 줄만 쓴다
    python3 - "$d" "$build" "$db" "-" "$cv_date" "$cv_sha" "$(snpEff -version 2>&1 | grep -m1 '^SnpEff' || true)" <<'PY'
import hashlib, json, sys, time
d, build, db, rel, cv_date, cv_sha, snpeff = sys.argv[1:]
try:
    prev = json.load(open(f"{d}/manifest.json"))
except (OSError, ValueError):
    prev = {}
h = hashlib.sha256()
with open(f"{d}/genome.fa.fai", "rb") as f:
    h.update(f.read())
json.dump({"build": build, "snpeff_db": db, "snpeff_version": " ".join(snpeff.split()),
           "fasta": ("UCSC hg38" if build == "GRCh38" else "UCSC mm39") + " primary chromosomes (renamed to Ensembl style)",
           "fasta_fai_sha256": h.hexdigest(), "chrom_names": "Ensembl style (1, 2, ..., X, Y, MT)",
           "clinvar": ({"file_date": cv_date, "sha256": cv_sha} if cv_sha else None),
           "fetched": prev.get("fetched") or time.strftime("%Y-%m-%d")}, open(f"{d}/manifest.json", "w"), indent=1)
PY
    log "  manifest.json 기록"
}

for build in "$@"; do
    d="$REFDB/$build"
    mkdir -p "$d"
    case "$build" in
        GRCh38)
            log "GRCh38 (사람) → $d"
            fasta "$d" "https://hgdownload.soe.ucsc.edu/goldenPath/hg38/bigZips/hg38.fa.gz"
            snpeff_db "$d" "$SNPEFF_HUMAN"
            clinvar "$d"
            manifest "$d" GRCh38 "$SNPEFF_HUMAN" ;;
        GRCm39)
            log "GRCm39 (마우스) → $d"
            fasta "$d" "https://hgdownload.soe.ucsc.edu/goldenPath/mm39/bigZips/mm39.fa.gz"
            snpeff_db "$d" "$SNPEFF_MOUSE"
            manifest "$d" GRCm39 "$SNPEFF_MOUSE" ;;
        *) die "지원하지 않는 빌드: $build (GRCh38, GRCm39)" ;;
    esac
done
log "완료: $REFDB ($(du -sh "$REFDB" | cut -f1))"

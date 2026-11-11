# 데이터 분석 예제 (Builder → 데이터 분석 → "예제로 체험하기")

| 파일 | 내용 |
|---|---|
| `rnaseq_counts_example.csv` | **합성 데이터.** 실제 사람 Ensembl 유전자 ID 3,000개에 음이항 분포로 만든 count (Control 3 · Treated 3). 면역 반응(GO:0006955) 유전자 일부와 그 밖의 유전자에 변화를 심어 두어 DEG·GO 결과가 나온다. |
| `proteinGroups_example.txt` | **합성 데이터.** MaxQuant proteinGroups 형식 (LFQ intensity, 오염·역서열·site 행 포함, 낮은 값일수록 결측). 실제 사람 유전자 기호·UniProt ID 1,500개를 쓰고, 면역 반응(GO:0006955) 단백질 일부에 증가를 심어 두어 DEP·GO 결과가 나온다. Treated 에서만 검출되는 단백질 10개가 있다. |
| `variants_example.vcf` | ClinVar(공개 데이터)에 등록된 GRCh38 변이 27개(병원성·양성 섞음)에 임의 유전형을 붙인 것. 실제 사람 시료가 아니다. |

실제 연구 데이터가 아니므로 결과를 해석에 쓰지 않는다.

만든 방법
- RNA: org.Hs.eg.db 3.20 에서 GO:0006955(immune response) 유전자 120개와 그 밖의 유전자 2,880개를 고르고(R `set.seed(11)`),
  numpy `default_rng(2026)` 으로 평균 count ~ exp(N(5, 1.5)), dispersion 0.1 인 음이항 값을 만들었다.
  면역 유전자 80개 log2FC +2, 40개 −1.5, 그 밖의 120개 ±1.5.
- 단백질: `tests/_proteomics_fixture.py` 의 `real_names(seed=11)` 로 org.Hs.eg.db 3.20 에서 GO:0006955 유전자 120개와
  그 밖의 유전자 1,380개(기호마다 UniProt accession 하나)를 고르고, `make(seed=1, genes=…, ids=…, planted_pool=앞 120개)`
  결과에서 그룹 이름만 Control/Treated 로 바꿨다. 심은 150개 중 75개(증가)가 면역 반응 유전자다.
- VCF: ClinVar GRCh38 (file date 2026-11-08) 에서 BRCA1 주변(17:43,000,000–43,200,000) 등의 Pathogenic SNV 와
  Benign 변이를 일정 간격으로 고르고, 임의 유전형(Sample_A·Sample_B)을 붙였다. ClinVar 는 공개(public domain) 데이터다.

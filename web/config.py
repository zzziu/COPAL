"""Streamlit UI Configuration"""
from pathlib import Path
from functools import lru_cache

from pydantic_settings import BaseSettings


class WebSettings(BaseSettings):
    """Streamlit UI 설정"""

    # === API Configuration ===
    api_base_url: str = "http://localhost:8000"
    api_timeout: int = 30  # 초

    # === Polling Configuration ===
    polling_interval: float = 1.0  # 초
    max_polling_time: int = 300  # 최대 폴링 시간 (초)

    # === UI Configuration ===
    page_title: str = "COPAL: AI Co-Scientist for Biology"
    page_icon: str = ":microscope:"
    layout: str = "wide"

    # 좌상단 로고를 눌렀을 때 갈 곳. 기본은 랜딩 페이지(/) 인데, 이건
    # 리버스 프록시(config/nginx.conf)가 앞에 있을 때만 존재한다.
    # start.sh 만 띄워 :8501/app/ 로 직접 쓰는 경우엔 / 가 404 이므로
    # .env 에 KRIBB_WEB_LANDING_URL=/app/ 로 덮어쓴다.
    landing_url: str = "/"

    # === Debug ===
    debug: bool = False

    class Config:
        env_prefix = "KRIBB_WEB_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


@lru_cache()
def get_web_settings() -> WebSettings:
    """설정 싱글톤 반환"""
    return WebSettings()


# === Example Queries ===
EXAMPLE_QUERIES = {
    "ko": [
        {"label": "BRCA1 DNA 수리", "query": "BRCA1 단백질의 DNA 수리 메커니즘에 대해 분석해주세요", "stream": "MOL"},
        {"label": "CAR-T 세포치료 설계", "query": "CD19 타겟 CAR-T 세포치료제의 구조 설계와 제조 프로토콜을 분석해주세요", "stream": "IMM"},
        {"label": "RNA-seq DEG 분석", "query": "폐암 환자 RNA-seq 데이터에서 차등발현유전자(DEG) 분석과 경로 해석을 해주세요", "stream": "OMI"},
        {"label": "SARS-CoV-2 백신 설계", "query": "SARS-CoV-2 Spike 단백질 기반 백신 후보 항원 설계와 면역원성을 분석해주세요", "stream": "INF"},
        {"label": "장내 미생물 분석", "query": "크론병 환자의 장내 마이크로바이옴 조성 변화와 숙주 면역 상호작용을 분석해주세요", "stream": "MIC"},
        {"label": "텔로미어 노화 연구", "query": "텔로미어 단축과 세포 노화의 후성유전학적 메커니즘을 분석해주세요", "stream": "AGE"},
        {"label": "합성생물학 회로 설계", "query": "대장균에서 라이코펜 생산을 위한 대사 경로 엔지니어링 전략을 설계해주세요", "stream": "SYN"},
        {"label": "신약 타겟 발굴", "query": "EGFR 변이 비소세포폐암에 대한 신약 타겟 발굴과 화합물 스크리닝 전략을 분석해주세요", "stream": "DRG"},
        {"label": "드러거빌리티 점수화", "query": "KRAS G12C 변이 단백질의 구조 기반 드러거빌리티 점수화와 가상 스크리닝 및 ADMET 계산을 수행해주세요", "stream": "DRG"},
    ],
    "en": [
        {"label": "BRCA1 DNA Repair", "query": "Analyze the DNA repair mechanism of BRCA1 protein", "stream": "MOL"},
        {"label": "CAR-T Cell Therapy", "query": "Analyze the structural design and manufacturing protocol of CD19-targeted CAR-T cell therapy", "stream": "IMM"},
        {"label": "RNA-seq DEG Analysis", "query": "Perform DEG analysis and pathway interpretation from lung cancer RNA-seq data", "stream": "OMI"},
        {"label": "SARS-CoV-2 Vaccine", "query": "Design vaccine candidate antigens based on SARS-CoV-2 Spike protein and analyze immunogenicity", "stream": "INF"},
        {"label": "Gut Microbiome", "query": "Analyze gut microbiome composition changes and host immune interactions in Crohn's disease", "stream": "MIC"},
        {"label": "Telomere Aging", "query": "Analyze the epigenetic mechanisms of telomere shortening and cellular senescence", "stream": "AGE"},
        {"label": "Synthetic Biology", "query": "Design metabolic pathway engineering strategy for lycopene production in E. coli", "stream": "SYN"},
        {"label": "Drug Target Discovery", "query": "Analyze drug target discovery and compound screening strategy for EGFR-mutant NSCLC", "stream": "DRG"},
        {"label": "Druggability Scoring", "query": "Perform structure-based druggability scoring, virtual screening, and ADMET calculation for KRAS G12C mutant protein", "stream": "DRG"},
    ],
}

# === Status Colors (Grayscale palette) ===
STATUS_COLORS = {
    "pending": "gray",
    "running": "gray",
    "success": "gray",
    "completed": "gray",
    "error": "gray",
    "partial": "gray",
    "skipped": "gray",
}

# === Agent Icons ===
AGENT_ICONS = {
    "Intent_Analyzer": ":brain:",
    "Story_Matcher": ":books:",
    "Orchestrator": ":gear:",
    "Literature_Agent": ":page_facing_up:",
    "Sequence_Agent": ":dna:",
    "Structure_Agent": ":building_construction:",
    "Knowledge_Agent": ":card_index:",
    "Hypothesis_Agent": ":bulb:",
    "Inference_Agent": ":chart_with_upwards_trend:",
    "Protocol_Agent": ":clipboard:",
    "Recommendation_Agent": ":star:",
    "Coding_Agent": ":computer:",
    # Domain agents - Molecular Biology
    "Cloning_Agent": ":scissors:",
    "Expression_Agent": ":test_tube:",
    "Purification_Agent": ":droplet:",
    "Data_Agent": ":bar_chart:",
    # Domain agents - Immunology
    "Immune_Cell_Agent": ":microscope:",
    "CAR_Design_Agent": ":dart:",
    "Cytokine_Agent": ":zap:",
    "Cell_Therapy_Agent": ":syringe:",
    "Flow_Cytometry_Agent": ":mag:",
    # Domain agents - Omics
    "NGS_Agent": ":dna:",
    "Transcriptome_Agent": ":bar_chart:",
    "SingleCell_Agent": ":petri_dish:",
    "Proteomics_Agent": ":test_tube:",
    "Integration_Agent": ":link:",
    "Biomarker_Agent": ":triangular_flag_on_post:",
    "Survival_Agent": ":chart_with_upwards_trend:",
    # Domain agents - Aging
    "Aging_Agent": ":hourglass:",
    "Metabolism_Agent": ":fire:",
    "Epigenetics_Agent": ":lock:",
    # Domain agents - Microbiome
    "Microbiome_Agent": ":microbe:",
    "Taxonomy_Agent": ":deciduous_tree:",
    "Metabolome_Agent": ":alembic:",
    "Host_Interaction_Agent": ":handshake:",
    # Domain agents - Synthetic Biology
    "Circuit_Agent": ":electric_plug:",
    "Metabolic_Eng_Agent": ":factory:",
    "Parts_Agent": ":jigsaw:",
    "DBTL_Agent": ":arrows_counterclockwise:",
    # Domain agents - Drug Discovery
    "Target_Agent": ":dart:",
    "Compound_Agent": ":pill:",
    "Docking_Agent": ":link:",
    "ADMET_Agent": ":shield:",
    # Domain agents - Drug Analytics (계산 분석 레이어)
    "DrugTarget_Score_Agent": ":bar_chart:",
    "MolScreen_Agent": ":mag_right:",
    "ADMET_Calc_Agent": ":scales:",
    # Domain agents - Infectious Disease
    "Pathogen_Agent": ":microbe:",
    "Vaccine_Agent": ":syringe:",
    "Diagnostics_Agent": ":test_tube:",
}

# === Workflow Visualization (n8n-style) ===

# 에이전트 유니코드 아이콘 (HTML 렌더링용)
AGENT_ICONS_UNICODE = {
    "Intent_Analyzer": "\U0001f9e0",        # 🧠
    "Story_Matcher": "\U0001f4da",          # 📚
    "Orchestrator": "\u2699\ufe0f",         # ⚙️
    "Literature_Agent": "\U0001f4c4",       # 📄
    "Sequence_Agent": "\U0001f9ec",         # 🧬
    "Structure_Agent": "\U0001f3d7\ufe0f",  # 🏗️
    "Knowledge_Agent": "\U0001f5c2\ufe0f",  # 🗂️
    "Hypothesis_Agent": "\U0001f4a1",       # 💡
    "Inference_Agent": "\U0001f4c8",        # 📈
    "Protocol_Agent": "\U0001f4cb",         # 📋
    "Recommendation_Agent": "\u2b50",       # ⭐
    "Coding_Agent": "\U0001f4bb",           # 💻
    # Domain agents - Molecular Biology
    "Cloning_Agent": "\u2702\ufe0f",          # ✂️
    "Expression_Agent": "\U0001f9ea",         # 🧪
    "Purification_Agent": "\U0001f4a7",       # 💧
    "Data_Agent": "\U0001f4ca",               # 📊
    # Domain agents - Immunology
    "Immune_Cell_Agent": "\U0001f52c",        # 🔬
    "CAR_Design_Agent": "\U0001f3af",         # 🎯
    "Cytokine_Agent": "\u26a1",               # ⚡
    "Cell_Therapy_Agent": "\U0001f489",       # 💉
    "Flow_Cytometry_Agent": "\U0001f50d",     # 🔍
    # Domain agents - Omics
    "NGS_Agent": "\U0001f9ec",               # 🧬
    "Transcriptome_Agent": "\U0001f4ca",     # 📊
    "SingleCell_Agent": "\U0001f9eb",        # 🧫
    "Proteomics_Agent": "\U0001f9ea",        # 🧪
    "Integration_Agent": "\U0001f517",       # 🔗
    "Biomarker_Agent": "\U0001f6a9",         # 🚩
    "Survival_Agent": "\U0001f4c8",          # 📈
    # Domain agents - Aging
    "Aging_Agent": "\u231b",                 # ⌛
    "Metabolism_Agent": "\U0001f525",        # 🔥
    "Epigenetics_Agent": "\U0001f512",       # 🔒
    # Domain agents - Microbiome
    "Microbiome_Agent": "\U0001f9a0",        # 🦠
    "Taxonomy_Agent": "\U0001f333",          # 🌳
    "Metabolome_Agent": "\u2697\ufe0f",      # ⚗️
    "Host_Interaction_Agent": "\U0001f91d",  # 🤝
    # Domain agents - Synthetic Biology
    "Circuit_Agent": "\U0001f50c",             # 🔌
    "Metabolic_Eng_Agent": "\U0001f3ed",       # 🏭
    "Parts_Agent": "\U0001f9e9",               # 🧩
    "DBTL_Agent": "\U0001f504",                # 🔄
    # Domain agents - Drug Discovery
    "Target_Agent": "\U0001f3af",              # 🎯
    "Compound_Agent": "\U0001f48a",            # 💊
    "Docking_Agent": "\U0001f517",             # 🔗
    "ADMET_Agent": "\U0001f6e1\ufe0f",         # 🛡️
    # Domain agents - Drug Analytics (계산 분석 레이어)
    "DrugTarget_Score_Agent": "\U0001f4ca",      # 📊
    "MolScreen_Agent": "\U0001f50e",             # 🔎
    "ADMET_Calc_Agent": "⚖️",          # ⚖️
    # Domain agents - Infectious Disease
    "Pathogen_Agent": "\U0001f9a0",              # 🦠
    "Vaccine_Agent": "\U0001f489",               # 💉
    "Diagnostics_Agent": "\U0001f9ea",           # 🧪
}

# 노드 상태별 시각 설정 (Grayscale palette)
WORKFLOW_STATUS_CONFIG = {
    "pending": {
        "bg": "#f5f5f5",
        "border": "#ddd",
        "text": "#999",
        "icon": "\u23f3",
        "badge_bg": "#eee",
        "badge_text": "#999",
        "label": "Pending",
    },
    "running": {
        "bg": "#f0f0f0",
        "border": "#555",
        "text": "#1a1a1a",
        "icon": "\u2699\ufe0f",
        "badge_bg": "#555",
        "badge_text": "#ffffff",
        "label": "Running",
    },
    "success": {
        "bg": "#f0f0f0",
        "border": "#333",
        "text": "#1a1a1a",
        "icon": "\u2713",
        "badge_bg": "#333",
        "badge_text": "#ffffff",
        "label": "Done",
    },
    "completed": {
        "bg": "#f0f0f0",
        "border": "#333",
        "text": "#1a1a1a",
        "icon": "\u2713",
        "badge_bg": "#333",
        "badge_text": "#ffffff",
        "label": "Done",
    },
    "error": {
        "bg": "#f0f0f0",
        "border": "#999",
        "text": "#666",
        "icon": "\u2717",
        "badge_bg": "#999",
        "badge_text": "#ffffff",
        "label": "Error",
    },
    "partial": {
        "bg": "#f5f5f5",
        "border": "#999",
        "text": "#666",
        "icon": "\u2022",
        "badge_bg": "#aaa",
        "badge_text": "#ffffff",
        "label": "Partial",
    },
    "skipped": {
        "bg": "#f5f5f5",
        "border": "#ddd",
        "text": "#bbb",
        "icon": "\u23ed\ufe0f",
        "badge_bg": "#ddd",
        "badge_text": "#999",
        "label": "Skipped",
    },
}

# === About Page Data ===

RESEARCH_STREAMS = {
    "MOL": {
        "name_ko": "분자생물학",
        "name_en": "Molecular Biology",
        "icon": "\U0001f9ec",
        "color": "#333",
        "description_ko": "단백질 기능 예측, 서열 분석, 3D 구조 예측, 클로닝 및 발현 최적화",
        "description_en": "Protein function, sequencing, structure prediction, cloning & expression",
        "domain_agents": ["Cloning", "Expression", "Purification", "Data"],
        "template_count": 11,
    },
    "OMI": {
        "name_ko": "유전체/오믹스",
        "name_en": "Genomics & Omics",
        "icon": "\U0001f4ca",
        "color": "#444",
        "description_ko": "NGS, 전사체, 단일세포, 프로테오믹스, 다중오믹스 통합 분석",
        "description_en": "NGS, transcriptomics, single-cell, proteomics, multi-omics integration",
        "domain_agents": ["NGS", "Transcriptome", "SingleCell", "Proteomics", "Integration", "Biomarker", "Survival"],
        "template_count": 8,
    },
    "IMM": {
        "name_ko": "면역/세포치료",
        "name_en": "Immunology & Cell Therapy",
        "icon": "\U0001f9eb",
        "color": "#555",
        "description_ko": "CAR-T 디자인, 면역세포 프로파일링, 사이토카인 분석, 유세포 분석",
        "description_en": "CAR-T design, immune cell profiling, cytokine analysis, flow cytometry",
        "domain_agents": ["Immune_Cell", "CAR_Design", "Cytokine", "Cell_Therapy", "Flow_Cytometry"],
        "template_count": 7,
    },
    "AGE": {
        "name_ko": "노화/대사",
        "name_en": "Aging & Metabolism",
        "icon": "\u23f3",
        "color": "#666",
        "description_ko": "노화 메커니즘, 대사 경로 분석, 후성유전학적 변화 추적",
        "description_en": "Aging mechanisms, metabolic pathway analysis, epigenetic changes",
        "domain_agents": ["Aging", "Metabolism", "Epigenetics"],
        "template_count": 3,
    },
    "MIC": {
        "name_ko": "마이크로바이옴",
        "name_en": "Microbiome",
        "icon": "\U0001f9a0",
        "color": "#777",
        "description_ko": "미생물 분류학, 대사체 프로파일링, 숙주-미생물 상호작용",
        "description_en": "Microbial taxonomy, metabolite profiling, host-microbe interaction",
        "domain_agents": ["Microbiome", "Taxonomy", "Metabolome", "Host_Interaction"],
        "template_count": 3,
    },
    "SYN": {
        "name_ko": "합성생물학",
        "name_en": "Synthetic Biology",
        "icon": "\U0001f527",
        "color": "#888",
        "description_ko": "유전자 회로 설계, 대사공학, 바이오파츠, DBTL 사이클",
        "description_en": "Gene circuit design, metabolic engineering, bioparts, DBTL cycle",
        "domain_agents": ["Circuit_Agent", "Metabolic_Eng_Agent", "Parts_Agent", "DBTL_Agent"],
        "template_count": 3,
    },
    "DRG": {
        "name_ko": "신약개발",
        "name_en": "Drug Discovery",
        "icon": "\U0001f48a",
        "color": "#999",
        "description_ko": "타겟 발굴, 화합물 스크리닝, 분자 도킹, ADMET 예측, 계산 분석 레이어",
        "description_en": "Target discovery, compound screening, molecular docking, ADMET, analytics layer",
        "domain_agents": ["Target", "Compound", "Docking", "ADMET", "DrugTarget_Score", "MolScreen", "ADMET_Calc"],
        "template_count": 6,
    },
    "INF": {
        "name_ko": "감염병",
        "name_en": "Infectious Diseases",
        "icon": "\U0001f9ea",
        "color": "#aaa",
        "description_ko": "병원체 게놈 분석, 백신 후보 설계, 진단 바이오마커 탐색",
        "description_en": "Pathogen genomics, vaccine candidate design, diagnostic biomarkers",
        "domain_agents": ["Pathogen", "Vaccine", "Diagnostics"],
        "template_count": 4,
    },
}

# AGENT_CATEGORIES 에 없는 Insight 전용 에이전트 수. 이 4개
# (Introduction / Results / Methods / Discussion)는 사용자가 직접 호출하지
# 않아 UI 목록에는 안 담기지만 레지스트리에는 등록돼 있다.
INSIGHT_ONLY_AGENTS = 4

AGENT_CATEGORIES = {
    "system": {
        "label": "System Agents",
        "label_ko": "시스템 에이전트",
        "color": "#444",
        "icon": "\U0001f3db\ufe0f",
        "agents": [
            {"name": "Intent_Analyzer", "icon": "\U0001f9e0", "desc": "질문 의도 분석 및 엔티티 추출", "desc_en": "Question intent analysis and entity extraction", "implemented": True},
            {"name": "Story_Matcher", "icon": "\U0001f4da", "desc": "최적 워크플로우 템플릿 매칭", "desc_en": "Matching the best workflow template", "implemented": True},
            {"name": "Story_Generator", "icon": "\U0001f3ad", "desc": "새로운 워크플로우 동적 생성", "desc_en": "Dynamic generation of new workflows", "implemented": True},
            {"name": "Orchestrator", "icon": "\u2699\ufe0f", "desc": "에이전트 실행 순서 조율", "desc_en": "Coordinating agent execution order", "implemented": True},
        ],
    },
    "common": {
        "label": "Common Agents",
        "label_ko": "공통 에이전트",
        "color": "#333",
        "icon": "\U0001f310",
        "agents": [
            {"name": "Literature_Agent", "icon": "\U0001f4c4", "desc": "PubMed 문헌 검색 및 요약", "desc_en": "PubMed literature search and summarisation", "implemented": True},
            {"name": "Sequence_Agent", "icon": "\U0001f9ec", "desc": "UniProt 단백질 서열 분석", "desc_en": "UniProt protein sequence analysis", "implemented": True},
            {"name": "Structure_Agent", "icon": "\U0001f3d7\ufe0f", "desc": "AlphaFold 3D 구조 예측", "desc_en": "AlphaFold 3D structure prediction", "implemented": True},
            {"name": "Knowledge_Agent", "icon": "\U0001f5c2\ufe0f", "desc": "STRING PPI 네트워크 조회", "desc_en": "STRING PPI network lookup", "implemented": True},
            {"name": "Hypothesis_Agent", "icon": "\U0001f4a1", "desc": "연구 가설 수립 및 정제", "desc_en": "Research hypothesis generation and refinement", "implemented": True},
            {"name": "Inference_Agent", "icon": "\U0001f4c8", "desc": "데이터 기반 추론 분석", "desc_en": "Data-driven inference analysis", "implemented": True},
            {"name": "Protocol_Agent", "icon": "\U0001f4cb", "desc": "실험 프로토콜 자동 생성", "desc_en": "Automated experimental protocol drafting", "implemented": True},
            {"name": "Recommendation_Agent", "icon": "\u2b50", "desc": "후속 연구 방향 제안", "desc_en": "Suggesting follow-up research directions", "implemented": True},
            {"name": "Coding_Agent", "icon": "\U0001f4bb", "desc": "R/Python 코드 생성 (COPAL Builder)", "desc_en": "R/Python code generation (COPAL Builder)", "implemented": True},
        ],
    },
    "domain_mol": {
        "label": "Molecular Biology Agents",
        "label_ko": "분자생물학 에이전트",
        "color": "#555",
        "icon": "\U0001f9ec",
        "agents": [
            {"name": "Cloning_Agent", "icon": "\u2702\ufe0f", "desc": "유전자 클로닝 전략 설계 및 벡터 선택", "desc_en": "Gene cloning strategy and vector selection", "implemented": True},
            {"name": "Expression_Agent", "icon": "\U0001f9ea", "desc": "단백질 발현 시스템 최적화", "desc_en": "Protein expression system optimisation", "implemented": True},
            {"name": "Purification_Agent", "icon": "\U0001f4a7", "desc": "다단계 정제 전략 설계", "desc_en": "Multi-step purification strategy design", "implemented": True},
            {"name": "Data_Agent", "icon": "\U0001f4ca", "desc": "단백질 특성화 실험 설계", "desc_en": "Protein characterisation experiment design", "implemented": True},
        ],
    },
    "domain_imm": {
        "label": "Immunology Agents",
        "label_ko": "면역/세포치료 에이전트",
        "color": "#555",
        "icon": "\U0001f9eb",
        "agents": [
            {"name": "Immune_Cell_Agent", "icon": "\U0001f52c", "desc": "면역세포 특성화 및 표현형 분석", "desc_en": "Immune cell characterisation and phenotyping", "implemented": True},
            {"name": "CAR_Design_Agent", "icon": "\U0001f3af", "desc": "CAR-T 세포치료제 구조 설계", "desc_en": "CAR-T cell therapy construct design", "implemented": True},
            {"name": "Cytokine_Agent", "icon": "\u26a1", "desc": "사이토카인 프로파일링 및 시그널링 분석", "desc_en": "Cytokine profiling and signalling analysis", "implemented": True},
            {"name": "Cell_Therapy_Agent", "icon": "\U0001f489", "desc": "세포치료 제조 프로토콜 및 QC", "desc_en": "Cell therapy manufacturing protocols and QC", "implemented": True},
            {"name": "Flow_Cytometry_Agent", "icon": "\U0001f50d", "desc": "유세포분석 패널 설계 및 데이터 분석", "desc_en": "Flow cytometry panel design and data analysis", "implemented": True},
        ],
    },
    "domain_omi": {
        "label": "Omics Agents",
        "label_ko": "유전체/오믹스 에이전트",
        "color": "#555",
        "icon": "\U0001f9ec",
        "agents": [
            {"name": "NGS_Agent", "icon": "\U0001f9ec", "desc": "NGS 데이터 품질관리 및 시퀀싱 전략 설계", "desc_en": "NGS quality control and sequencing strategy design", "implemented": True},
            {"name": "Transcriptome_Agent", "icon": "\U0001f4ca", "desc": "RNA-seq 분석 파이프라인 설계", "desc_en": "RNA-seq analysis pipeline design", "implemented": True},
            {"name": "SingleCell_Agent", "icon": "\U0001f9eb", "desc": "단일세포 RNA-seq 분석 전략", "desc_en": "Single-cell RNA-seq analysis strategy", "implemented": True},
            {"name": "Proteomics_Agent", "icon": "\U0001f9ea", "desc": "질량분석 프로테오믹스 전략 설계", "desc_en": "Mass spectrometry proteomics strategy design", "implemented": True},
            {"name": "Integration_Agent", "icon": "\U0001f517", "desc": "멀티오믹스 데이터 통합 분석", "desc_en": "Multi-omics data integration analysis", "implemented": True},
            {"name": "Biomarker_Agent", "icon": "\U0001f6a9", "desc": "바이오마커 발굴 및 검증 전략", "desc_en": "Biomarker discovery and validation strategy", "implemented": True},
            {"name": "Survival_Agent", "icon": "\U0001f4c8", "desc": "생존 분석 및 예후 모델링", "desc_en": "Survival analysis and prognostic modelling", "implemented": True},
        ],
    },
    "domain_age": {
        "label": "Aging & Metabolism Agents",
        "label_ko": "노화/대사 에이전트",
        "color": "#555",
        "icon": "\u231b",
        "agents": [
            {"name": "Aging_Agent", "icon": "\u231b", "desc": "노화 바이오마커 분석 및 세포 노화 경로 해석", "desc_en": "Ageing biomarker analysis and senescence pathways", "implemented": True},
            {"name": "Metabolism_Agent", "icon": "\U0001f525", "desc": "대사 경로 분석 및 대사체 프로파일링 전략", "desc_en": "Metabolic pathway analysis and metabolomics strategy", "implemented": True},
            {"name": "Epigenetics_Agent", "icon": "\U0001f512", "desc": "후성유전체 분석 및 에이징 시계 해석", "desc_en": "Epigenome analysis and ageing clock interpretation", "implemented": True},
        ],
    },
    "domain_mic": {
        "label": "Microbiome Agents",
        "label_ko": "마이크로바이옴 에이전트",
        "color": "#555",
        "icon": "\U0001f9a0",
        "agents": [
            {"name": "Microbiome_Agent", "icon": "\U0001f9a0", "desc": "마이크로바이옴 군집 분석 전략 설계", "desc_en": "Microbiome community analysis strategy design", "implemented": True},
            {"name": "Taxonomy_Agent", "icon": "\U0001f333", "desc": "미생물 분류학적 분석 및 계통 분류", "desc_en": "Microbial taxonomic and phylogenetic analysis", "implemented": True},
            {"name": "Metabolome_Agent", "icon": "\u2697\ufe0f", "desc": "미생물 대사체 분석 및 대사 경로 해석", "desc_en": "Microbial metabolome and pathway analysis", "implemented": True},
            {"name": "Host_Interaction_Agent", "icon": "\U0001f91d", "desc": "숙주-미생물 상호작용 분석", "desc_en": "Host-microbe interaction analysis", "implemented": True},
        ],
    },
    "domain_syn": {
        "label": "Synthetic Biology Agents",
        "label_ko": "합성생물학 에이전트",
        "color": "#888",
        "icon": "\U0001f527",
        "agents": [
            {"name": "Circuit_Agent", "icon": "\U0001f50c", "desc": "유전자 회로 설계 및 시뮬레이션", "desc_en": "Genetic circuit design and simulation", "implemented": True},
            {"name": "Metabolic_Eng_Agent", "icon": "\U0001f3ed", "desc": "대사공학 기반 세포공장 설계", "desc_en": "Metabolic engineering for cell factory design", "implemented": True},
            {"name": "Parts_Agent", "icon": "\U0001f9e9", "desc": "표준 바이오파츠 라이브러리 검색", "desc_en": "Standard biopart library search", "implemented": True},
            {"name": "DBTL_Agent", "icon": "\U0001f504", "desc": "DBTL 사이클 관리 및 자동화", "desc_en": "DBTL cycle management and automation", "implemented": True},
        ],
    },
    "domain_drg": {
        "label": "Drug Discovery Agents",
        "label_ko": "신약개발 에이전트",
        "color": "#999",
        "icon": "\U0001f48a",
        "agents": [
            {"name": "Target_Agent", "icon": "\U0001f3af", "desc": "약물 타겟 발굴 및 드러거빌리티 평가", "desc_en": "Drug target discovery and druggability assessment", "implemented": True},
            {"name": "Compound_Agent", "icon": "\U0001f48a", "desc": "화합물 스크리닝 및 SAR 분석", "desc_en": "Compound screening and SAR analysis", "implemented": True},
            {"name": "Docking_Agent", "icon": "\U0001f517", "desc": "분자 도킹 및 결합 에너지 예측", "desc_en": "Molecular docking and binding energy prediction", "implemented": True},
            {"name": "ADMET_Agent", "icon": "\U0001f6e1\ufe0f", "desc": "ADMET 특성 예측 및 안전성 평가", "desc_en": "ADMET property prediction and safety assessment", "implemented": True},
            {"name": "DrugTarget_Score_Agent", "icon": "\U0001f4ca", "desc": "pLDDT·결합부위·소수성 통합 druggability_score 산출", "desc_en": "Druggability score from pLDDT, pocket and hydrophobicity", "implemented": True},
            {"name": "MolScreen_Agent", "icon": "\U0001f50e", "desc": "ChEMBL 가상 스크리닝 및 Morgan fingerprint 유사도 순위", "desc_en": "ChEMBL virtual screening and Morgan fingerprint ranking", "implemented": True},
            {"name": "ADMET_Calc_Agent", "icon": "⚖️", "desc": "리드 화합물 ADMET 기술자 예측 및 Lipinski 필터", "desc_en": "Lead compound ADMET descriptors and Lipinski filter", "implemented": True},
        ],
    },
    "domain_inf": {
        "label": "Infectious Disease Agents",
        "label_ko": "감염병 에이전트",
        "color": "#aaa",
        "icon": "\U0001f9a0",
        "agents": [
            {"name": "Pathogen_Agent", "icon": "\U0001f9a0", "desc": "병원체 게놈 분석 및 내성 프로파일링", "desc_en": "Pathogen genome analysis and resistance profiling", "implemented": True},
            {"name": "Vaccine_Agent", "icon": "\U0001f489", "desc": "백신 플랫폼 선택 및 항원 설계", "desc_en": "Vaccine platform selection and antigen design", "implemented": True},
            {"name": "Diagnostics_Agent", "icon": "\U0001f9ea", "desc": "감염병 진단법 설계 및 임상 검증", "desc_en": "Infectious disease assay design and clinical validation", "implemented": True},
        ],
    },
}

# 화면에 표시하는 에이전트 총계. 하드코딩하면 에이전트를 추가할 때마다
# 히어로 / 스크램블 / 랜딩이 따로 놀아 실제로 51 과 55 가 한 화면에 같이
# 뜬 적이 있다. 여기서 한 번만 센다. /tools 레지스트리 총계와 일치한다.
TOTAL_AGENTS = sum(len(c["agents"]) for c in AGENT_CATEGORIES.values()) + INSIGHT_ONLY_AGENTS

def _load_story_index() -> list[dict]:
    """stories/templates 의 YAML 을 읽어 About 페이지용 목록을 만든다.

    전에는 이 목록이 손으로 옮겨 적은 사본이었다(2026-02-14, 템플릿이
    6개이던 시절). 45개가 되면서 7개가 어긋났다 — 전부 YAML 쪽에
    Literature_Agent 를 앞에 추가한 변경이 반영되지 않은 것이라, About
    페이지가 실행되지 않는 워크플로우를 보여주고 있었다.

    YAML 이 살아 있는 원본이므로 거기서 읽는다. 읽기에 실패하면 빈
    목록을 돌려준다 — 소개 페이지 하나 때문에 앱이 죽으면 안 된다.
    """
    try:
        import yaml

        out: list[dict] = []
        root = Path(__file__).resolve().parents[1] / "stories" / "templates"
        for f in sorted(root.rglob("*.yaml")):
            try:
                d = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            except Exception:
                continue
            if not d.get("id") or not d.get("enabled", True):
                continue
            out.append({
                "id": d["id"],
                "name": d.get("name", d["id"]),
                "name_en": d.get("name_en") or d.get("name", d["id"]),
                "stream": d.get("stream", ""),
                "workflow": [x["agent"] for x in (d.get("workflow") or [])
                             if isinstance(x, dict) and x.get("agent")],
            })
        # 페이지의 다른 절(연구 분야 목록 등)이 RESEARCH_STREAMS 순서를
        # 쓰므로 여기도 맞춘다. 파일시스템 glob 순서(알파벳)로 두면
        # AGE 가 먼저 나와 화면 안에서 순서가 어긋난다.
        order = {code: i for i, code in enumerate(RESEARCH_STREAMS)}
        out.sort(key=lambda x: (order.get(x["stream"], 99), x["id"]))
        return out
    except Exception:
        return []


IMPLEMENTED_STORIES = _load_story_index()

# === UI Locale Texts ===
UI_TEXTS = {
    "ko": {
        "start_analysis": "분석 시작",
        "analyzing": "⏳ 분석 중…",
        "reset": "초기화",
        "stop_analysis": "분석 중단하고 처음으로",
        "approve_plan": "▶  이 플랜으로 실행",
        "change_story": "↻  변경",
        "retry_query": "🔄  다시 질문",
        "try_example": "TRY AN EXAMPLE",
        "query_placeholder": "예: BRCA1 단백질의 DNA 수리 메커니즘에 대해 분석해주세요…",
        "workflow_viz": "Workflow Visualization",
        "results": "Results",
        "exec_status": "Execution Status",
        "current_query": "CURRENT QUERY",
        "plan_title": "Analysis Plan",
        "plan_match": "Match",
        "plan_workflow": "Workflow",
        "pdf_download": "📥 PDF 리포트 다운로드",
        "pdf_fail": "PDF 생성 실패",
        "alt_story": "대안 Story 선택",
        "completed_agents": "완료된 에이전트 결과",
        # Result Panel
        "tab_report": "📋 종합 리포트",
        "tab_agents": "📝 에이전트별 결과",
        "tab_literature": "📚 문헌",
        "tab_sequence": "🧬 서열",
        "tab_raw": "📊 Raw JSON",
        "agents_count": "분석 에이전트",
        "count_suffix": "개",
        "follow_up": "후속 연구 방향",
        "recommended_exp": "추천 실험",
        "lit_analysis": "문헌 분석",
        "seq_structure": "서열 & 구조",
        "no_lit_results": "문헌 검색 결과가 없습니다.",
        "no_agent_results": "에이전트 결과 없음",
        "agent_results_label": "에이전트 결과:",
        "more_articles": "외 {n}편 (문헌 탭에서 전체 확인)",
        "rec_summary": "추천 연구방향 {recs}개, 추천 실험 {exps}개",
        "collab_label": "추천 공동 연구",
        "rp_success": "성공",
        "rp_no_results": "분석 결과가 없습니다.",
        "rp_synthesis": "종합 결론",
        "rp_key_summary": "핵심 발견 요약",
        "rp_detailed": "상세 분석 결과",
        "rp_conclusion_rec": "결론 및 추천",
        "rp_one_lit": "'{q}' 검색 결과 {total}건의 논문 발견",
        "rp_one_seq": "{count}개 단백질 조회 ({names}{more})",
        "rp_one_struct": "구조 예측 완료",
        "rp_one_interactions": "상호작용 {n}건",
        "rp_one_go": "GO term {n}건",
        "rp_one_inference": "핵심 발견 {findings}개, 결론 {conclusions}개",
        "rp_one_protocol": "'{title}' — {steps}단계 프로토콜",
        "rp_struct_pred": "구조 예측: {text}",
        "rp_knowledge_label": "🔗 상호작용 & 기능 분석 ({n}건)",
        "rp_main_interactions": "**주요 상호작용:**",
        "rp_go_enrich_n": "**GO Term 농축:** {n}건",
        "rp_hyp_expander": "🧠 가설 & 추론",
        "rp_primary_hyp": "**주요 가설:**",
        "rp_alt_hyp": "**대안 가설:** {n}개",
        "rp_key_findings_n": "**핵심 발견 ({n}개):**",
        "rp_conclusions_n": "**결론 ({n}개):**",
        "rp_protocol_expander": "🧪 실험 프로토콜: {title} ({n}단계)",
        "rp_circuit_title": "⚛️ {circuit_type} 회로도 — 양자 시연 ({wires} qubits · {backend})",
        "rp_circuit_fail": "회로도 이미지 로드 실패",
        "rp_query_label": "**질의:**",
        "rp_status_label": "**상태:**",
        "rp_no_lit_data": "문헌 결과 데이터가 없습니다.",
        "rp_total_results": "총 결과",
        "rp_returned_articles": "반환된 논문",
        "rp_search_query": "검색어: {q}",
        "rp_no_articles": "검색된 논문이 없습니다.",
        "rp_no_seq_results": "서열 검색 결과가 없습니다.",
        "rp_no_seq_data": "서열 결과 데이터가 없습니다.",
        "rp_result_count": "결과 수",
        "rp_summary_cap": "요약: {summary}",
        "rp_no_proteins": "검색된 단백질이 없습니다.",
        "rp_session_state": "**세션 상태:**",
        "rp_no_session": "세션 상태 없음",
        "rp_paper_count": "논문 수",
        "rp_main_papers": "**주요 논문:**",
        "rp_summary_md": "**요약:**",
        "rp_protein_count": "단백질 수",
        "rp_function_cap": "  기능: {func}",
        "rp_pf_title": "**단백질 정보 (UniProt 조회 · Biopython 계산)**",
        "rp_pf_cols": ("UniProt", "유전자", "생물종", "길이(aa)", "CDS(bp)", "분자량(kDa)", "pI",
                       "흡광계수 ε280(환원)", "1 mg/mL 흡광도(환원)"),
        "rp_plddt_high": "높음",
        "rp_plddt_mid": "중간",
        "rp_plddt_low": "낮음",
        "rp_ppi_n": "**단백질-단백질 상호작용: {n}건**",
        "rp_go_enrich_bold": "**GO Term 농축: {n}건**",
        "rp_func_enrich": "**기능 농축: {n}건**",
        "rp_progress": "**진행:**",
        "rp_hyp_item": "**가설 {id} ({type}):**",
        "rp_evidence_ind": "  근거:",
        "rp_predictions_ind": "  예측:",
        "rp_testable": "**검증 가능한 예측:**",
        "rp_overall_analysis": "**종합 분석:**",
        "rp_patterns_n": "**패턴 ({n}개):**",
        "rp_concl_item": "- [{ctype}] {statement}",
        "rp_evidence_cap": "  근거: {e}",
        "rp_limitations": "**한계점:**",
        "rp_protocol_default": "실험 프로토콜",
        "rp_objective": "**목적:**",
        "rp_materials_n": "**재료/시약 ({n}종):**",
        "rp_equipment": "**장비:**",
        "rp_steps_n": "**실험 단계 ({n}단계):**",
        "rp_expected": "**예상 결과:**",
        "rp_safety": "**안전 주의사항:**",
        "rp_references": "**참고 문헌:**",
        "rp_total_time": "**총 소요 시간:**",
        "rp_followup_n": "**후속 연구 방향 ({n}개):**",
        "rp_priority_feas": "(우선순위: {pri}, 실현가능성: {feas})",
        "rp_rationale_cap": "근거: {rationale}",
        "rp_required_res": "필요 리소스: {res}",
        "rp_rec_exp_n": "**추천 실험 ({n}개):**",
        "rp_objective_cap": "  목적: {obj}",
        "rp_rec_resources_n": "**추천 리소스 ({n}개):**",
        "rp_confidence_label": "**신뢰도:**",
        "rp_qk_corr": "**Quantum Kernel 값** (양자 시연, 위 점수에 반영되지 않음)**:**",
        "rp_analysis_summary": "**분석 요약:**",
        "rp_collected": "수집 화합물",
        "rp_ro5_pass": "Ro5 통과",
        "rp_diversity": "다양성 점수",
        "rp_top_candidates": "**상위 후보 화합물 (Top {n}):**",
        "rp_sim_line": "- {smiles} | 유사도:{sim:.3f} | Ro5:{ro5}",
        "rp_qaoa_n": "**QAOA 선택 부분집합 ({n}개)** — 양자 시연 결과이며 위 순위에는 쓰이지 않습니다:",
        "rp_compounds_analyzed": "분석 화합물",
        "rp_oral_ba": "**경구 생체이용률 예측:**",
        "rp_rule_viol": "**규칙 위반 유형:**",
        "rp_viol_count": "- {k}: {v}건",
        "rp_admet_detail": "**ADMET 상세 (Top {n}):**",
        "rp_generic_count": "**{key}:** {n}건",
        "rp_analyzing_progress": "분석 진행 중...",
    },
    "en": {
        "start_analysis": "Start Analysis",
        "analyzing": "⏳ Analyzing…",
        "reset": "Reset",
        "stop_analysis": "Stop and Return",
        "approve_plan": "▶  Run This Plan",
        "change_story": "↻  Switch",
        "retry_query": "🔄  New Query",
        "try_example": "TRY AN EXAMPLE",
        "query_placeholder": "e.g. Analyze the DNA repair mechanism of BRCA1 protein…",
        "workflow_viz": "Workflow Visualization",
        "results": "Results",
        "exec_status": "Execution Status",
        "current_query": "CURRENT QUERY",
        "plan_title": "Analysis Plan",
        "plan_match": "Match",
        "plan_workflow": "Workflow",
        "pdf_download": "📥 Download PDF Report",
        "pdf_fail": "PDF generation failed",
        "alt_story": "Select Alternative Story",
        "completed_agents": "Completed Agent Results",
        # Result Panel
        "tab_report": "📋 Summary Report",
        "tab_agents": "📝 Agent Results",
        "tab_literature": "📚 Literature",
        "tab_sequence": "🧬 Sequences",
        "tab_raw": "📊 Raw JSON",
        "agents_count": "Agents",
        "count_suffix": "",
        "follow_up": "Follow-up Research Directions",
        "recommended_exp": "Recommended Experiments",
        "lit_analysis": "Literature Analysis",
        "seq_structure": "Sequence & Structure",
        "no_lit_results": "No literature search results found.",
        "no_agent_results": "No agent results",
        "agent_results_label": "Agent Results:",
        "more_articles": "{n} more (see Literature tab)",
        "rec_summary": "{recs} research directions, {exps} experiments",
        "collab_label": "Recommended Collaborations",
        "rp_success": "Succeeded",
        "rp_no_results": "No analysis results.",
        "rp_synthesis": "Overall Conclusion",
        "rp_key_summary": "Key Findings Summary",
        "rp_detailed": "Detailed Analysis Results",
        "rp_conclusion_rec": "Conclusions & Recommendations",
        "rp_one_lit": "{total} papers found for '{q}'",
        "rp_one_seq": "{count} proteins retrieved ({names}{more})",
        "rp_one_struct": "Structure prediction complete",
        "rp_one_interactions": "{n} interactions",
        "rp_one_go": "{n} GO terms",
        "rp_one_inference": "{findings} key findings, {conclusions} conclusions",
        "rp_one_protocol": "'{title}' — {steps}-step protocol",
        "rp_struct_pred": "Structure prediction: {text}",
        "rp_knowledge_label": "🔗 Interactions & Function Analysis ({n})",
        "rp_main_interactions": "**Key Interactions:**",
        "rp_go_enrich_n": "**GO Term Enrichment:** {n}",
        "rp_hyp_expander": "🧠 Hypotheses & Inference",
        "rp_primary_hyp": "**Primary Hypothesis:**",
        "rp_alt_hyp": "**Alternative Hypotheses:** {n}",
        "rp_key_findings_n": "**Key Findings ({n}):**",
        "rp_conclusions_n": "**Conclusions ({n}):**",
        "rp_protocol_expander": "🧪 Experimental Protocol: {title} ({n} steps)",
        "rp_circuit_title": "⚛️ {circuit_type} Circuit Diagram — quantum demonstration ({wires} qubits · {backend})",
        "rp_circuit_fail": "Failed to load circuit diagram image",
        "rp_query_label": "**Query:**",
        "rp_status_label": "**Status:**",
        "rp_no_lit_data": "No literature result data.",
        "rp_total_results": "Total Results",
        "rp_returned_articles": "Articles Returned",
        "rp_search_query": "Search query: {q}",
        "rp_no_articles": "No articles found.",
        "rp_no_seq_results": "No sequence search results.",
        "rp_no_seq_data": "No sequence result data.",
        "rp_result_count": "Results",
        "rp_summary_cap": "Summary: {summary}",
        "rp_no_proteins": "No proteins found.",
        "rp_session_state": "**Session State:**",
        "rp_no_session": "No session state",
        "rp_paper_count": "Papers",
        "rp_main_papers": "**Key Papers:**",
        "rp_summary_md": "**Summary:**",
        "rp_protein_count": "Proteins",
        "rp_function_cap": "  Function: {func}",
        "rp_pf_title": "**Protein facts (UniProt lookup · Biopython calculation)**",
        "rp_pf_cols": ("UniProt", "Gene", "Organism", "Length (aa)", "CDS (bp)", "MW (kDa)", "pI",
                       "ε280 (reduced)", "Abs 0.1% (reduced)"),
        "rp_plddt_high": "High",
        "rp_plddt_mid": "Medium",
        "rp_plddt_low": "Low",
        "rp_ppi_n": "**Protein-Protein Interactions: {n}**",
        "rp_go_enrich_bold": "**GO Term Enrichment: {n}**",
        "rp_func_enrich": "**Functional Enrichment: {n}**",
        "rp_progress": "**Progress:**",
        "rp_hyp_item": "**Hypothesis {id} ({type}):**",
        "rp_evidence_ind": "  Evidence:",
        "rp_predictions_ind": "  Predictions:",
        "rp_testable": "**Testable Predictions:**",
        "rp_overall_analysis": "**Overall Analysis:**",
        "rp_patterns_n": "**Patterns ({n}):**",
        "rp_concl_item": "- [{ctype}] {statement}",
        "rp_evidence_cap": "  Evidence: {e}",
        "rp_limitations": "**Limitations:**",
        "rp_protocol_default": "Experimental Protocol",
        "rp_objective": "**Objective:**",
        "rp_materials_n": "**Materials/Reagents ({n}):**",
        "rp_equipment": "**Equipment:**",
        "rp_steps_n": "**Experimental Steps ({n}):**",
        "rp_expected": "**Expected Results:**",
        "rp_safety": "**Safety Notes:**",
        "rp_references": "**References:**",
        "rp_total_time": "**Total Duration:**",
        "rp_followup_n": "**Follow-up Research Directions ({n}):**",
        "rp_priority_feas": "(Priority: {pri}, Feasibility: {feas})",
        "rp_rationale_cap": "Rationale: {rationale}",
        "rp_required_res": "Required resources: {res}",
        "rp_rec_exp_n": "**Recommended Experiments ({n}):**",
        "rp_objective_cap": "  Objective: {obj}",
        "rp_rec_resources_n": "**Recommended Resources ({n}):**",
        "rp_confidence_label": "**Confidence:**",
        "rp_qk_corr": "**Quantum Kernel value** (quantum demonstration; not applied to the score above)**:**",
        "rp_analysis_summary": "**Analysis Summary:**",
        "rp_collected": "Compounds Collected",
        "rp_ro5_pass": "Passed Ro5",
        "rp_diversity": "Diversity Score",
        "rp_top_candidates": "**Top Candidate Compounds (Top {n}):**",
        "rp_sim_line": "- {smiles} | Similarity:{sim:.3f} | Ro5:{ro5}",
        "rp_qaoa_n": "**QAOA Selected Subset ({n})** — a quantum demonstration; not used in the ranking above:",
        "rp_compounds_analyzed": "Compounds Analyzed",
        "rp_oral_ba": "**Predicted Oral Bioavailability:**",
        "rp_rule_viol": "**Rule Violation Types:**",
        "rp_viol_count": "- {k}: {v}",
        "rp_admet_detail": "**ADMET Details (Top {n}):**",
        "rp_generic_count": "**{key}:** {n}",
        "rp_analyzing_progress": "Analyzing...",
    },
}

TECH_STACK = [
    {"layer": "Frontend", "tech": "Streamlit", "desc": "인터랙티브 웹 UI", "desc_en": "Interactive web UI", "icon": "\U0001f4bb", "color": "#333"},
    {"layer": "API Gateway", "tech": "FastAPI", "desc": "비동기 REST API + Tool Registry", "desc_en": "Async REST API + Tool Registry", "icon": "\u26a1", "color": "#444"},
    {"layer": "Message Queue", "tech": "Redis", "desc": "Pub/Sub 실시간 이벤트", "desc_en": "Pub/Sub real-time events", "icon": "\U0001f4e8", "color": "#555"},
    {"layer": "LLM Serving", "tech": "Ollama (Gemma3)", "desc": "로컬 LLM 서빙", "desc_en": "Local LLM serving", "icon": "\U0001f916", "color": "#666"},
    {"layer": "Vector DB", "tech": "ChromaDB", "desc": "RAG 벡터 검색", "desc_en": "RAG vector search", "icon": "\U0001f4be", "color": "#777"},
    {"layer": "External APIs", "tech": "PubMed · UniProt · STRING · AlphaFold", "desc": "생물학 데이터베이스 연동", "desc_en": "Biology database integration", "icon": "\U0001f310", "color": "#888"},
]

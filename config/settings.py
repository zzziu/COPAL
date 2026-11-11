"""Application Settings"""
from functools import lru_cache
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """애플리케이션 설정"""

    # === Application ===
    app_name: str = "COPAL: AI Co-Scientist for Biology"
    debug: bool = False
    log_level: str = "INFO"

    # === Deployment mode ===
    # "local"  — 각자 자기 장비에 설치해 쓰는 판. 전 기능 사용.
    # "global" — 외부에 웹으로 제공하는 판. 차이는 딱 하나:
    #            **사용자가 직접 작성/편집한 코드의 서버 실행(Builder 미리보기)만 차단.**
    #            COPAL Apps, COPAL Insight(분석 결과 테이블 업로드 → 논문),
    #            Builder 코드 생성·다운로드는 전부 그대로 동작한다.
    #            Insight의 분석 실행은 COPAL이 생성한 코드라 계속 허용된다
    #            (gateway/code_executor.py 의 origin="internal" 참고).
    deployment_mode: str = "local"

    # === LLM Configuration ===
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "gemma3:27b"  # 기본 모델 (복잡한 추론용)
    ollama_timeout: int = 120

    # === 에이전트별 모델 설정 (DGX Spark 최적화) ===
    # 빠른 분류/추출용 (Intent, Entity)
    llm_model_fast: str = "gemma3"           # 4B - 빠른 응답
    # 요약/분석용 (Literature, Sequence)
    llm_model_balanced: str = "gemma3:12b"   # 12B - 균형
    # 복잡한 추론용 (Hypothesis, Inference)
    llm_model_reasoning: str = "gemma3:27b"  # 27B - 최고 성능
    # 초경량 (COPAL Insight Methods 등, 신규 티어)
    llm_model_micro: str = "gemma3:1b"       # 1B - 초경량
    # 코딩용 (Coding_Agent)
    llm_model_coding: str = "qwen3-coder:30b"
    # 임베딩용
    llm_model_embed: str = "nomic-embed-text"

    # === Redis ===
    # 비어 있으면 인메모리 세션으로 간다. 기본값을 6379 로 두면 .env 에서 REDIS_URL 을
    # 지웠을 때 같은 호스트의 남의 Redis 에 조용히 붙는다.
    redis_url: str = ""
    redis_password: str = ""

    # === Database ===
    chromadb_path: str = "./data/chromadb"

    # === External APIs ===
    pubmed_api_key: str = ""
    ncbi_api_key: str = ""

    # === Feedback → Notion (2026-11-03) ===
    # 랜딩 피드백을 Notion 데이터베이스에 한 행씩 넣는다. 토큰이 비어 있으면
    # 서버 파일(data/feedback/feedback.jsonl)에만 쌓고 Notion 은 건너뛴다.
    # parent 는 데이터베이스를 만들 페이지, db 는 이미 만든 데이터베이스 ID
    # (비우면 처음 보낼 때 parent 아래에 만들고 data/feedback/notion_db_id 에 적는다).
    notion_token: str = ""
    notion_feedback_parent: str = ""
    notion_feedback_db: str = ""

    # === FastAPI ===
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # === Streamlit ===
    streamlit_port: int = 8501

    # === Quantum Computing (Phase 21 — Drug Analytics) ===
    quantum_enabled: bool = True
    quantum_backend: str = "default.qubit"
    quantum_shots: int = 1024
    quantum_wires: int = 4

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        # Settings와 WebSettings가 같은 .env를 공유하므로, 한쪽에만
        # 필요한 키(COPAL_R_BIN, COPAL_FONT_DIR 등)가 다른 쪽에서
        # extra_forbidden ValidationError를 내지 않도록 양쪽 다 ignore.
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    """설정 싱글톤 반환"""
    return Settings()


def is_global_mode() -> bool:
    """외부 공개(global) 배포인지 여부.

    True면 사용자가 쓰거나 고친 코드(Builder)의 샌드박스 실행이 금지된다.
    COPAL 이 만든 코드(origin="internal", Insight)는 계속 실행된다.
    알 수 없는 값이 들어오면 안전한 쪽(global=차단)으로 판단하지 않고,
    명시적으로 "global"일 때만 제한한다 — 오타로 내부 설치가 불구가 되는 것을 막기 위함.
    """
    return get_settings().deployment_mode.strip().lower() == "global"

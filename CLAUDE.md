# COPAL — 개발 지침

AI 코딩 도우미(Claude Code 등)와 유지보수자를 위한 규칙이다. 사용법은 `README.md`,
운영은 `docs/OPERATIONS.md` 를 본다.

## 일하는 방식

- 코드·설정을 바꾸기 전에 확인받는다. 요청 범위 밖은 고치지 않는다.
- 서버 재시작처럼 서비스에 닿는 작업은 실행 전에 알린다. 실행 중 분석이 있으면
  (`curl -s localhost:8000/system/capacity` 의 `active_jobs`) 기다린다.
- `git push` 는 요청받았을 때만 한다.
- 저장소에 넣지 않는 것: `.env`·토큰·API 키, 특정 기관의 도메인·IP·홈 경로,
  개인 작업 파일·내부 문서, 100MB 넘는 파일(영상은 Release 첨부).

## 구조

| 경로 | 내용 |
|---|---|
| `agents/base/` | `BaseAgent`, `AgentInput/AgentOutput`, `FlexibleModel`, `ToolRegistry`, LLM 클라이언트, 공개 DB 조회(`db_lookups.py`, `*_facts.py`) |
| `agents/{core,domain,system,insight}/` | 에이전트 54개 (System 4 · Core 9 · Domain 37 · Insight 4) |
| `stories/templates/` | 워크플로우 템플릿 45개 (YAML), `stories/validator.py` 가 검증 |
| `gateway/` | FastAPI. `/query`·승인·세션, `/tools`(OpenAPI), `/feedback`, `/system/*`, 샌드박스(`code_executor.py`) |
| `web/` | Streamlit (`app.py` + `pages/`), 랜딩(`landing/`, `scripts/generate_landing.py` 가 생성) |
| `analysis/` | 데이터 분석(local 전용): 작업 실행기(`runner.py`, Landlock·메모리 상한), 입력 등록, 고정 파이프라인(`pipelines/`). API 는 `gateway/routers/analysis.py`, 화면은 `web/components/analysis_view.py` |
| `deploy/config/*.in` | nginx·redis 설정 템플릿. `proxy.sh`·`redis.sh` 가 `config/` 로 렌더링(추적 안 함) |
| `scripts/` | `install.sh` · `boot.sh` · `start/stop/restart/status.sh` · `update.sh` · `proxy.sh` · `redis.sh` · 클러스터 스크립트 |

## 실행·테스트

```bash
./scripts/boot.sh                       # Redis → API(8000)·UI(8501, /app/) → 프록시(8088)
./scripts/restart.sh [api|ui]           # 파이썬 코드를 고쳤으면 반드시 재시작
./env/bin/python tests/test_phase2.py   # 테스트는 파일별로 직접 실행 (pytest 없이도 돈다)
```

- LLM·네트워크 없이 도는 회귀 테스트: `test_phase2/3/4/6/7/8/10~15/21`, `test_capacity_gate`,
  `test_feedback*`, `test_*_facts`, `test_groundless_scores`, `test_kegg_ids`, `test_hinge_length`,
  `test_quantum_circuit_diagrams`, `test_entity_extraction`, `test_response_lang`, `test_external_service_errors`,
  `test_cancel_flow`, `test_sandbox_isolation`, `test_cluster_scripts`, `test_insight_upload_limits`, `test_help_sample`, `test_license`, `test_terms`, `test_analysis_p0`(약 2분), `test_analysis_rna`·`test_analysis_protein`·`test_analysis_vcf`·`test_analysis_p4`(분석 환경·참조 데이터가 있으면 실제 분석까지)
- 실제 LLM·외부 API 가 필요한 것: `test_builder_*`, `test_coding_*`, `test_package_validation`(1부는 LLM 없이 돈다), `test_api_calls`, `test_db_connections`

## 코드 규칙

- 에이전트는 `BaseAgent` 를 상속하고 `@ToolRegistry.register` 로 등록한다. import 만으로 등록된다.
- 외부 데이터(API 응답·LLM 출력)를 받는 Pydantic 모델은 `BaseModel` 대신 `FlexibleModel` 을 쓴다
  (Pydantic v2 는 `1.0 → int` 를 거부한다).
- 외부 API 는 클라이언트 클래스로 분리해 테스트에서 가짜로 바꿀 수 있게 한다.
- **값을 지어내지 않는다.** 숫자·ID·서열·점수는 공개 DB 조회나 계산 결과만 낸다.
  근거가 없으면 칸을 비우고 사유를 남긴다. 인용은 앞 단계가 실제로 조회한 문헌 안에서만 한다.
- 실패를 "결과 0건"으로 보고하지 않는다. 외부 API 실패는 `status="error"` 와 원인을 남긴다.
- `try/except: pass` 금지. 일부러 무시할 때도 로그를 남긴다.
- 화면 문구는 KO/EN 둘 다 넣는다(`st.session_state.ui_lang`). 영문 질의 결과에 한국어가 섞이면 버그다.
- 모든 Pydantic Settings 클래스는 `extra="ignore"` (같은 `.env` 를 여러 클래스가 읽는다).
- 설정을 `.env` 에 노출했으면 모든 계산 경로가 실제로 그 값을 읽는지 확인한다.

## Streamlit 주의

- 서버를 띄운 채 소스를 고치면 다음 실행에서 옛 모듈과 새 모듈이 섞여 엉뚱한 오류가 난다.
  고친 뒤에는 `./scripts/restart.sh ui`.
- 스크립트는 상호작용마다 처음부터 다시 실행된다. 대화창·확인창의 열림 상태는
  `st.session_state` 에 두고 매 실행 다시 연다(버튼 클릭 한 번에 기대면 바로 닫힌다).
- `st.html()`·`components.html()` 은 iframe 이라 전역 CSS 가 닿지 않는다.
- CSS 안전망 selector 는 가장 좁은 범위로 쓴다.
- Pydantic 모델에 문자열 forward ref(`list["X"]`)를 쓰지 않는다.

## 보안

- 샌드박스(`gateway/code_executor.py` → `gateway/_sandbox_launch.py`): 패턴 차단 + 리소스 제한 +
  Landlock 파일 격리 + seccomp(소켓, 자기 그룹 밖으로 보내는 신호, ptrace, setsid, 다른 프로세스의
  자원 한도·우선순위·스케줄링 조회·변경 차단) +
  `systemd-run --user --scope` cgroup(프로세스 64개·메모리 4GB·CPU 2코어 합계) + 작업 폴더 총량 감시.
  Landlock·seccomp 를 못 걸면 모든 모드에서(Run Preview 는 커널 5.13+), scope 를 못 걸면 global 과
  root 에서 실행하지 않는다. local 은 RLIMIT_NPROC 로 프로세스 수만 제한하고 결과의 `isolation_gaps` 로
  알린다. 패턴 차단은 블랙리스트라 완전하지 않다 —
  새 우회를 막더라도 안전하다고 단정하지 않는다.
- `DEPLOYMENT_MODE=global` 이면 사용자가 쓴 코드 실행을 서버에서 막는다.
- 데이터 분석은 저장소 안의 파이프라인만 실행한다. 사용자 설정은 `params.json` 데이터로만 넘기고
  스크립트 소스에 끼워 넣지 않는다. 분석 API 는 global 에서 등록하지 않고, 토큰(`data/analysis/.token`)과
  JSON 요청만 받는다. 작업 격리에 `/proc` 을 열지 않는다(다른 프로세스의 API 키가 보인다).
- API·UI 는 `.env.example` 의 `BIND_HOST=127.0.0.1` 로 루프백에만 바인드한다. `.env` 에 이 줄이 없으면
  `start.sh` 는 `0.0.0.0` 으로 떨어진다. 외부 공개는 `proxy.sh`(8088)로만 한다.

## 릴리스

- `main` 은 언제나 설치·실행되는 상태로 둔다. 운영 서버는 `./scripts/update.sh` 로 받는다.
- 릴리스는 `vX.Y.Z` 태그와 GitHub Release 로 남기고, 사용자에게 보이는 변경은 Release 노트에 적는다.
- `requirements.txt` 를 바꾸면 `update.sh` 가 다시 설치한다. 시스템 패키지·R 패키지를
  새로 요구하면 `install.sh` 에 넣고 Release 노트에 "install.sh 다시 실행" 을 적는다.
  `update.sh` 도 `install.sh`·R 패키지 목록이 바뀐 업데이트에서 같은 안내를 출력한다.

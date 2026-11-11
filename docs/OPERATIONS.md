# COPAL 운영 안내

설치는 `README.md` 의 Quick Install 을 따른다. 이 문서는 설치한 뒤의 일을 다룬다:
업데이트, 백업, 되돌리기, 다른 설치에서 옮기기.

## 구성 요소와 포트

| 구성 요소 | 주소 | 띄우는 스크립트 | 없으면 |
|---|---|---|---|
| Redis (세션 저장소) | `127.0.0.1:6390` | `scripts/redis.sh` | 세션이 프로세스 메모리에만 남아 재시작 때 사라진다 |
| FastAPI (API) | `127.0.0.1:8000` | `scripts/start.sh` | 화면이 결과를 받지 못한다 |
| Streamlit (앱) | `127.0.0.1:8501/app/` | `scripts/start.sh` | 앱이 없다 |
| nginx (공개 창구) | `0.0.0.0:8088` | `scripts/proxy.sh` | 외부에서 접속할 수 없다 |
| Ollama (LLM) | `OLLAMA_HOST` (클러스터면 로드밸런서 `http://127.0.0.1:11435`) | systemd (`install.sh` 가 설치) | 질의가 실패한다 |

API·앱·nginx 포트는 `.env` 의 `API_PORT`·`STREAMLIT_PORT`·`PROXY_PORT` 로 바꾼다(위는 기본값).

클러스터(`scripts/setup_cluster.sh --apply`)를 쓰면 마스터의 로드밸런서가 `127.0.0.1:11435` 에만 뜨고
추론·조회 경로만 통과시킨다(모델 pull·delete 는 각 노드에서 `ollama` CLI 로). COPAL 이 분산을 타려면
`.env` 에 `OLLAMA_HOST=http://127.0.0.1:11435` 를 넣고 `./scripts/restart.sh`(인자 없이 전체 — Builder 의
UI 프로세스도 LLM 을 직접 부른다). 모델은 모든 노드에 있어야 하고, 옛 버전(관리망 IP:11434)에서 올릴 때는
`.env` 를 먼저 바꿔야 `--apply` 가 진행된다. 점검은 `./scripts/cluster_diagnose.sh`.
`start.sh`·`proxy.sh`·`boot.sh` 가 같은 값을 읽는다. systemd 유닛을 쓰면 바꾼 뒤
`./scripts/install_units.sh --apply` 를 다시 실행해야 유닛에 들어간다. 프록시는 `./scripts/proxy.sh reload`.

systemd 유닛(`./scripts/install_units.sh`)을 설치했다면 `start.sh`·`stop.sh`·`restart.sh` 는
`systemctl --user` 에 맡기고 `copal.target` 전체를 다룬다 — 재시작하면 프록시와 Redis 도 잠깐 내려간다.

`./scripts/boot.sh` 가 위 순서대로 모두 띄운다. 이미 떠 있는 것은 건너뛰므로 여러 번
실행해도 된다. `./scripts/boot.sh --check` 는 무엇이 떠 있는지만 보여 준다.

nginx 경로: `/` 랜딩 · `/app/` 앱 · `/api/feedback` 피드백(POST, 주소당 1분 5건) ·
`/media/` 홍보 영상(있을 때만).

앞단에 다른 웹 서버(도메인·HTTPS)가 있으면 그 서버가 `http://<이 호스트>:8088` 로
모든 경로를 넘기게 한다. WebSocket(`/app/_stcore/stream`)도 넘겨야 앱이 동작한다.

## 업데이트

```bash
./scripts/update.sh --check   # 받을 변경만 보기
./scripts/update.sh           # 받고 재시작
```

`update.sh` 가 하는 일:
1. 손으로 고친 추적 파일이 있으면 멈춘다.
2. 실행 중인 분석이 있으면 멈춘다. `--force` 로 무시할 수 있지만 그 분석은 잃는다.
3. `git pull --ff-only` 를 한다.
4. `requirements.txt` 가 바뀌었으면 pip 로 다시 설치한다.
5. 랜딩을 다시 만든다.
6. API·UI 를 재시작하고 프록시 설정을 다시 읽는다.

`update.sh` 가 "install.sh 를 다시 실행하세요" 라고 알리면(설치 스크립트·R 패키지 목록이 바뀐 판)
`./scripts/install.sh --no-models` 도 실행한다. 이미 설치된 것은 건너뛴다.
바뀐 내용은 GitHub Releases 페이지의 릴리스 노트에서 본다.

## 되돌리기

`update.sh` 는 마지막 줄에 이전 판 해시를 출력한다.

```bash
git checkout <이전 해시>
./scripts/restart.sh
./scripts/proxy.sh reload
```

다시 최신으로 가려면 `git checkout main && ./scripts/update.sh`.

## 백업할 것

저장소 밖에 있어 `git` 으로 되살릴 수 없는 것들이다.

| 경로 | 내용 |
|---|---|
| `.env` | 이 호스트의 설정·API 키 |
| `data/feedback/` | 받은 피드백 (`feedback.jsonl`, Notion 데이터베이스 ID) |
| `data/` 의 나머지 | 세션·업로드 등 실행 중 생긴 파일 |
| `data/analysis/` | 데이터 분석 작업 결과와 올린 파일 (`jobs/<id>/work/results/`). 결과 화면에서 지울 수 있다 |
| `media/` | 홍보 영상. 저장소가 public 이면 `./scripts/install.sh --with-media` 로 다시 받는다. private 이면 Release 페이지에서 받아 `media/` 에 둔다 |
| `config/nginx.conf`, `config/redis.conf` | 손으로 고쳤다면. 템플릿(`deploy/config/*.in`)이 이 파일보다 새로우면 다시 만들어져 고친 내용이 사라진다 — 업데이트로 템플릿이 바뀌면 그렇다 |

`env/`, `renv/`, `svc/` 는 `install.sh` 로 다시 만들 수 있어 백업하지 않아도 된다.

## 다른 설치에서 옮기기

이 저장소의 clone 이 아닌 설치(다른 저장소나 압축본에서 받은 폴더)는 `git pull` 로 갱신할 수 없다.
새 폴더에 설치하고 데이터를 옮긴다. 옛 폴더는 지우지 말고 되돌릴 때 쓴다.

```bash
# 1. 새 폴더에 받기 (옛 폴더는 그대로 둔다)
git clone <이 저장소 주소> ~/copal-new
cd ~/copal-new

# 2. 설정·데이터 옮기기
cp ~/OLD/.env .env
cp -a ~/OLD/data/. data/
[ -d ~/OLD/media ] && cp -a ~/OLD/media .

# 3. .env.example 과 비교해 새로 생긴 키를 채운다 (BIND_HOST, NOTION_*, QUANTUM_*, REDIS_URL 등)
#    BIND_HOST 가 없으면 API·UI 가 모든 인터페이스(0.0.0.0)에 열린다.
#    PUBMED_API_KEY 등에 your_... 자리표시자가 남아 있으면 지운다(PubMed 검색이 실패한다).
diff <(grep -oE '^[A-Z_]+=' .env.example | sort) <(grep -oE '^[A-Z_]+=' .env | sort)

# 4. 설치 — env/·renv/ 를 새로 만든다 (모델은 Ollama 에 이미 있으면 건너뜀)
./scripts/install.sh

# 5. 실행 중 분석이 없는지 확인한 뒤 옛 서비스를 내리고 새 서비스를 띄운다
(cd ~/OLD && ./scripts/stop.sh; ./scripts/proxy.sh stop; ./scripts/redis.sh stop) 2>/dev/null
./scripts/boot.sh

# 6. 확인
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8088/        # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8088/app/    # 200
```

부팅 자동 시작(cron `@reboot`, systemd 유닛)이 옛 폴더를 가리키면 새 폴더로 바꾼다.
앞단 웹 서버가 Streamlit(8501)으로 바로 넘기고 있다면 8088 로 넘기게 바꾼다.

**되돌리기**: 새 서비스를 내리고(`./scripts/stop.sh; ./scripts/proxy.sh stop`) 옛 폴더에서
원래 방식대로 다시 띄운다.

## 개발 폴더를 따로 둘 때

운영 폴더에서 소스를 고치면 실행 중인 서버가 옛 모듈과 새 모듈을 섞어 오류를 낼 수 있다.
개발은 다른 폴더(같은 저장소의 다른 clone)에서 하고, 확인용 서버는 다른 포트로 띄운다.
`.env` 에서 `API_PORT`, `STREAMLIT_PORT` 를 바꾸면 `start.sh` 가 그 포트로 띄우고, 화면이 부를
API 주소도 따라간다. Redis 는 다른 DB 번호를 쓴다(예: `REDIS_URL=redis://127.0.0.1:6390/1`).
개발 사본에서는 `redis.sh` 를 띄우지 않는다 — 운영 사본의 Redis 를 같이 쓴다. 프록시(랜딩)까지 보려면
`PROXY_PORT` 도 바꾸고 `proxy.sh start` 를 따로 띄운다. `boot.sh` 는 Redis 까지 띄우므로 쓰지 않는다.
운영 폴더는 `update.sh` 로만 갱신한다.

## 데이터 분석 (local 설치)

Builder 의 "데이터 분석"(RNA-seq·단백질·VCF)은 `DEPLOYMENT_MODE=local` 에서만 켜진다.

```bash
./scripts/install.sh --with-analysis        # 분석 환경 ./aenv (R·Bioconductor·bcftools·SnpEff, 약 3.5GB)
./scripts/fetch_annotation_db.sh GRCh38     # VCF 주석용 참조 데이터 (사람 약 3.6GB, 마우스 GRCm39 약 3.1GB)
./scripts/restart.sh api                    # 분석 환경을 새로 깔았으면
```

- **한도**(`.env`): `ANALYSIS_TIMEOUT_MIN`(실제 경과 시간), `ANALYSIS_MEM_GB`(작업별 메모리 — systemd user 세션이
  있으면 cgroup MemoryMax, 없으면 RLIMIT_AS), `ANALYSIS_THREADS`. 동시에 한 작업만 돈다.
  남은 메모리가 `ANALYSIS_MEM_GB` 보다 적으면 시작하지 않는다 — Ollama 가 모델을 올려 둔 동안에는 낮춰 잡는다.
- **격리**: 작업은 자기 `work/` 폴더에만 쓰고, `.env`·`/proc`·다른 작업·`data/` 를 읽지 못하며, 소켓을 열 수 없다.
  커널이 Landlock ABI 4(Linux 6.7+) 미만이면 분석 기능이 꺼지고 화면에 이유가 나온다.
- **큰 파일**: 200MB 넘는 입력은 `ANALYSIS_INPUT_DIRS`(기본 `~/copal-data`)에 두고 화면의 "이 장비의 폴더에서 고르기"로 고른다.
  200MB 넘는 결과 파일은 화면으로 받지 않고 `data/analysis/jobs/<id>/work/results/` 위치를 알려 준다.
- **실행 중 분석이 있으면** `stop.sh`·`restart.sh`·`update.sh` 가 멈춘다. `stop.sh`·`restart.sh` 는 `COPAL_FORCE=1`,
  `update.sh` 는 `--force` 를 붙이면 넘어가지만 그 분석은 "중단됨"이 된다. API 가 다시 뜨면 끝나지 않은 작업을 정리한다.
- **정리**: 올린 파일은 `ANALYSIS_INPUT_KEEP_DAYS`(기본 7일) 동안 쓰이지 않으면 지운다. 작업 결과는 화면의 "삭제"로 지운다.
- **업데이트**: `analysis_env.yml` 이 바뀐 판이면 `update.sh` 가 `install.sh` 를 다시 실행하라고 알린다
  (`./scripts/install.sh --with-analysis --no-models`). 참조 데이터 판은 `refdb/<빌드>/manifest.json` 에 적혀 있고
  분석 결과의 Methods 에 그대로 들어간다.
- **Insight 로 넘기기**: RNA·단백질 결과의 첫 번째 비교 표가 넘어간다. Insight 는 그 표를 근거로 글을 쓰지만
  자체 분석을 다시 할 수 있으므로, 논문 초안의 수치는 넘긴 표와 대조해 확인한다.
- **쉬운 말 요약**: 화면의 기본 요약은 결과 표 값으로 만든 고정 문장이다. "LLM 으로 풀어 쓰기"는 숫자·이름·일부 인과
  표현만 자동 검사하므로 문장 관계는 기본 요약과 비교해 확인한다.

# colorgrade-rag (DeliveryConfirmationRag)

후반작업 스튜디오의 **컬러 납품 규격·QC Knowledge Agent**. 고객사·플랫폼별 납품 규격을 물으면 문서 근거와 함께 답하고, 근거가 없으면 정보 부족을 안내한다.

| 문서 | 내용 |
| --- | --- |
| [`docs/problem.md`](docs/problem.md) | 사용자·문제·오답 영향·RAG 이유·사전 성공 기준 |
| [`docs/sources.md`](docs/sources.md) | 문서 목록·이용 조건·가상 문서 설계 |
| [`eval/README.md`](eval/README.md) | 평가셋 구성·스키마·고정 절차 |
| [`report.md`](report.md) | 최종 보고서 (템플릿) |
| [`contributions.md`](contributions.md) | 역할·기여·재현 기록 (템플릿) |

## 전체 흐름

```
질문 ─┬─ (CR만) 쿼리 리라이트: 한국어 약칭 → 한·영 검색 질의, 실패 시 원질문
      ├─ A  Vector top5
      ├─ B  BM25 top20 + Vector top20 → RRF 결합 → top5
      └─ C  B의 후보 20 → cross-encoder 재정렬 → top5
            ↓
      근거 5개로 답변 생성 (구조화 출력: answerable / answer / citations)
            ↓
      인용 검증: 검색 결과에 없는 ID 제거, 유효 인용 0개면 '정보 부족'으로 전환
            ↓
      실행 기록 (질문·질의·단계별 후보·점수·순위·답변·출처·시간·상태·버전)
```

| 구성 | 설명 | 주요 설정 (`config.yaml`) |
| --- | --- | --- |
| A | Vector Baseline | `embedding.model` |
| B | Hybrid: BM25 + Vector, RRF(k=60) | `retrieval.*`, `bm25.*` |
| C | Hybrid + re-ranking (`bge-reranker-v2-m3`) | `rerank.*` |
| CR | C + 쿼리 리라이트 (선택 최적화) | `rewrite.*` |

- BM25 점수(0~∞, 클수록 관련)와 코사인 거리(0~2, 작을수록 관련)는 척도가 달라 더하지 않고 **순위 기반 RRF**로 결합한다.
- A/B/C/CR 모두 같은 생성 모델·프롬프트·컨텍스트 한도를 쓴다.
- CR은 **검색 질의만** 바꾼다. 재정렬과 답변에는 원질문을 쓴다.
- 상태: `ok_answer` / `ok_insufficient`(정상적인 근거 없음) / `generation_error` / `parse_error` / `retrieval_error`. 오류는 올바른 거절로 세지 않는다.

## 실행 환경

- Python 3.10 이상 (macOS Apple Silicon에서는 reranker가 MPS를 자동 사용)
- OpenAI API: 생성 `gpt-6-luna`, 임베딩 `text-embedding-3-small`
- reranker `BAAI/bge-reranker-v2-m3`: 첫 실행 때 Hugging Face에서 약 2GB 내려받음

## 설치

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium          # Netflix 문서(P03) 수집에 필요
cp .env.example .env                 # OPENAI_API_KEY 채우기
```

## 실행 순서

### 1) 점검과 색인

```bash
python scripts/smoke_test.py         # 생성·임베딩 호출 1건씩 → results/smoke_test.json
python scripts/fetch_sources.py      # 공개 문서 수집 → data/public/raw/, data/public/manifest.json
python scripts/build_chunks.py       # 정제·청킹 → data/processed/chunks.jsonl, data/chunk_manifest.json
python scripts/build_index.py        # BM25 + Chroma 색인 → data/index/
python scripts/search_debug.py "스트림원 HDR MaxFALL 상한"   # BM25·Vector 결과 따로 보기
python -m pytest tests/ -q           # 오프라인 흐름 점검 (가짜 모델, API 불필요)
```

### 2) 질문해 보기

```bash
python scripts/ask.py "스트림원 HDR MaxFALL 상한은?" --config all   # A/B/C/CR 비교
streamlit run app.py                                               # 화면
```

### 3) 개발셋으로 조정 (dev 10문항)

```bash
python scripts/run_eval.py --split dev
python scripts/score.py results/runs/<run_id>
python scripts/failure_analysis.py results/runs/<run_id>
```

dev 결과를 보고 청킹·후보 수·프롬프트·근거 부족 판정을 조정한다. **test는 이 단계에서 쓰지 않는다.**

### 4) 평가셋 고정

```bash
python scripts/map_evidence.py --write     # 허용 근거 → 청크 ID
python scripts/freeze_eval.py --check      # verified·청크 ID·유형 구성 점검
python scripts/freeze_eval.py --version 1.0
git add eval data/chunk_manifest.json config.yaml && git commit -m "freeze eval v1.0" && git tag eval-v1.0
```

### 5) 최종 평가 (본 평가 60건 + 리라이트 20건)

```bash
python scripts/run_eval.py --split test --configs A,B,C --label final      # 60건
python scripts/run_eval.py --split test --configs CR --label rewrite       # 20건 (별도 run)
python scripts/score.py results/runs/<final>        # → grading.csv 생성
python scripts/llm_judge.py results/runs/<final>    # LLM 판정 → llm_grades.csv
python scripts/llm_judge.py results/runs/<rewrite>
python scripts/score.py results/runs/<final> --source llm      # → metrics_llm.md
python scripts/score.py results/runs/<rewrite> --source llm
python scripts/failure_analysis.py results/runs/<final> --source llm
#   사람 채점을 하는 경우: grading.csv를 채운 뒤 --source 없이 실행 (이 프로젝트는 LLM 판정만 사용, docs/problem.md v0.3)
python scripts/score.py results/runs/<rewrite>
python scripts/failure_analysis.py results/runs/<final>
python scripts/compare_runs.py results/runs/<final> B results/runs/<final> C
python scripts/compare_runs.py results/runs/<final> C results/runs/<rewrite> CR
```

규칙: 실패한 기록을 지우거나 좋은 재실행만 고르지 않는다. 최종 결과를 본 뒤 바꾼 실험은 `--label extra`로 따로 돌리고 report.md 8장에만 적는다.

## 폴더 구조

```
app.py                 Streamlit 화면
config.yaml            실험 설정 (청킹·검색·재정렬·생성·리라이트·색인 버전)
src/colorrag/
  chunking.py          정제·절 나누기·청크 ID·원문 위치
  tokenizer.py         BM25 토크나이저 (Kiwi + 규격 표기 보존)
  index.py             BM25·Chroma 색인 생성/로딩
  retrieval.py         구성 A/B/C, RRF 결합
  reranker.py          cross-encoder 재정렬
  rewrite.py           쿼리 리라이트 (fallback·고객사명 보존)
  generate.py          근거 기반 답변·인용 검증·상태 구분
  pipeline.py          전체 흐름 + 실행 기록 1건
scripts/               실행 스크립트 (위 실행 순서 참고)
tests/test_offline.py  가짜 임베딩·reranker·LLM으로 흐름 점검
data/virtual/          가상 문서 V01~V07 (저장소 포함)
data/public/manifest.json  공개 문서 수집 시각·URL·해시 (저장소 포함)
data/chunk_manifest.json   청크 ID·위치·해시, 본문 없음 (저장소 포함)
data/public/raw/, data/processed/, data/index/   재생성 가능, git 제외
eval/                  평가셋 dev 10 / test 20
results/               실행 기록 (smoke_test, runs/<run_id>/, adhoc/)
```

## 청크 ID 규칙

`{doc_id}#{section_id}-{seq}` (예: `V04#3-001`)

- 번호가 붙은 제목(`## 3. HDR 마스터`)은 그 번호를 `section_id`로 쓴다.
- 번호 없는 제목은 등장 순서대로 `s01`, `s02` …를 쓴다. 공개 문서 구조가 바뀌어 다시 수집하면 ID가 달라질 수 있다. 그때는 `map_evidence.py --write`로 다시 매핑하고 평가셋 버전을 올린다.
- PDF는 페이지 번호를 쓴다(`P04#p3-001`).

## 실행 기록 형식 (`results/runs/<run_id>/records.jsonl`, 한 줄 = 질문 × 구성 1건)

| 필드 | 내용 |
| --- | --- |
| `record_id`, `run_id`, `question_id`, `config` | 식별자 |
| `question`, `query_used`, `rewrite` | 원질문, 실제 검색 질의, 리라이트 상세 |
| `versions` | 색인·청크 해시, 임베딩·reranker·생성·리라이트 모델, 프롬프트 버전, 설정 해시 |
| `retrieval` | vector / bm25 / fused / reranked 단계별 후보·점수·순위, 단계별 시간 |
| `retrieved_top_ids` | 최종 근거 top5 |
| `generation` | 컨텍스트 청크, 원본 출력, 모델 판단, 제거된 인용, flags, 토큰 사용량, 생성 시간 |
| `answer`, `citations` | 최종 답변, 인용(문서·위치·발췌·URL) |
| `status`, `total_ms` | 상태, 전체 응답 시간(리라이트+검색+재정렬+생성) |

## 보안·데이터

- `.env`는 커밋하지 않는다. 키는 `.env.example` 형식만 공유한다.
- 재배포가 제한된 공개 문서 원문(`data/public/raw/`)과 그 본문이 들어간 청크(`data/processed/`)는 커밋하지 않는다.
- 문서 안의 지시문은 데이터로만 다룬다(V06 6장에 시험 문장이 있음).
- 평가 정답표(`eval/`)는 색인·프롬프트·리라이터 입력에 넣지 않는다.

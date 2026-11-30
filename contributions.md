# 기여·재현 기록

> **1인 프로젝트**다. 모든 역할(문제·평가 설계, 문서·색인, 검색·재정렬, 응답·최적화, 실험·분석, 통합·재현)을 본인이 맡았다.
> 팀원 교차 검토와 다른 팀원의 재실행이 불가능해서, 아래 방법으로 대신했다.

## 역할

| 역할 | 담당 | 대표 결과물 |
| --- | --- | --- |
| 문제·평가 설계 | 본인 | `docs/problem.md`, `eval/` (태그 `eval-v1.0`) |
| 문서·색인 | 본인 | `data/virtual/`, `scripts/fetch_sources.py`, `src/colorrag/chunking.py`, `index.py` |
| 검색·재정렬 | 본인 | `src/colorrag/retrieval.py`, `reranker.py` |
| 응답·최적화 | 본인 | `src/colorrag/generate.py`, `rewrite.py` |
| 실험·분석 | 본인 | `results/runs/`, `scripts/score.py`, `failure_analysis.py`, `compare_runs.py` |
| 통합·재현 | 본인 | `README.md`, `app.py`, 아래 재현 기록 |

## 교차 검토를 대신한 방법

| 원래 요구 | 1인 대체 방법 | 근거 파일 |
| --- | --- | --- |
| 팀원 간 채점 교차 검토 | (계획) 본인 선채점 → LLM 독립 채점 → 불일치 재확인. **(실제) LLM 판정만 사용, 사람 검토 없음** | `llm_grades.csv`, `metrics_llm.md` |
| PR 리뷰 | 기능 단위 브랜치·커밋 후 본인 셀프 리뷰, 오프라인 테스트(`pytest tests/`) 통과 확인 | git log, PR 링크 |
| 다른 팀원의 재실행 | 새 폴더에 저장소를 clone하고 새 가상환경으로 README만 보고 처음부터 재실행 | 아래 재현 기록 |

AI 도구 사용: 코드·문서 초안 작성에 Claude를 사용했다. 실행, 결과 확인, 채점, 최종 판단은 본인이 했다.

## 채점 검토 기록

| run | 사람 채점 일시 | LLM 판정 모델·프롬프트 | 일치 / 비교 항목 수 | 불일치 재확인 후 바꾼 판정 수 |
| --- | --- | --- | --- | --- |
| `<final run_id>` | | gpt-6-luna / judge-______ | __ / __ | __ |
| `<rewrite run_id>` | | | | |

**절차 이탈 기록 (2026-11-30)**
- 계획은 '사람 선채점 → LLM 판정'이었지만, 사람 채점 전에 `llm_judge.py`를 먼저 실행해 LLM 판정 요약을 터미널에서 봤다.
- 첫 판정 프롬프트(judge-v1)는 "답변 본문에 인용 표시가 없다"는 이유로 근거 적합을 0으로 준 오류가 있었다(T05 B, T07 A/C, T09 A, T13 A/C/CR, T03 CR). 인용은 별도 목록으로 제공되므로 판정 기준 오류다.
- 판정 프롬프트를 고쳐 다시 실행했지만(judge-v2), 첫 판정(judge-v1) 파일은 보관되지 않았다. judge-v2에도 같은 유형의 오판이 6건 남았다(T07 CR, T08 CR, T13 A/B/CR, T16 B).
- 판정기를 다시 설계했다(judge-v3): 규칙으로 정할 수 있는 항목은 규칙으로, 정답 판정과 근거 판정은 별도 호출로 분리. judge-v2 결과는 `llm_grades_<버전>.csv`로 보관된다.
- judge-v3 첫 실행(judge-cf5fd12e1a)에서 인용 청크 본문만 주고 문서 제목·절 경로를 주지 않아, "이 청크가 블루프레임 TV 광고 규정인지 확인되지 않는다"는 이유로 근거 적합 0을 준 판정이 나왔다(T12 A/B/C/CR, T13 CR). 답변 생성 때는 제목·절 경로를 함께 줬으므로 판정 입력도 같게 맞췄다(judge 입력 v2). 이전 판정 파일은 `llm_grades_judge-cf5fd12e1a.csv`로 보관된다.
- **최종 결정: 사람 채점·검토 없이 LLM 판정(judge-v3)만으로 지표를 집계한다.** 과제의 '수동 채점·교차 검토' 요구를 충족하지 못하며, 이 한계를 보고서 3장·7장에 적는다.

## 재현 기록 (clean clone)

```bash
git clone <repo> ~/tmp/colorgrade-rag-repro && cd ~/tmp/colorgrade-rag-repro
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && playwright install chromium
cp <원래 폴더>/.env .env
python scripts/fetch_sources.py
python scripts/build_chunks.py
python scripts/build_index.py
python scripts/ask.py "스트림원 HDR 마스터의 MaxFALL 상한은 얼마야?" --config C
python scripts/ask.py "KBN UHD 채널에 HDR10으로 납품하면 MaxFALL 상한은 얼마야?" --config C
```

| 날짜 | 환경 (OS / Python) | 단계 | 결과 | 원래 결과와 차이 |
| --- | --- | --- | --- | --- |
| | | 청킹 | 청크 __개, chunks sha ______ | |
| | | 정상 질문 (C) | 상태 ____, 인용 ____ | |
| | | 근거 없음 질문 (C) | 상태 ____ | |

## 제출

- 평가셋 태그: `eval-v1.0`
- 제출 태그: `ax1-project3-submit` (커밋 ______)


**리라이트 run 중복 기록 (2026-11-30)**
- 리라이트 분기(CR × test 20)가 같은 커밋(3e0c821)·같은 평가셋으로 두 번 실행됐다: `20261130-150554-test-rewrite`(06:05~06:07 UTC), `20261130-150753-test-rewrite`(06:07~06:09 UTC).
- 좋은 결과를 고르지 않도록 **먼저 끝난 `150554`를 공식 결과**로 쓰고, `150753`은 재실행 기록으로 함께 보존한다. 두 run의 Hit@5는 모두 16/17이었다(실행 간 안정성 참고 자료).
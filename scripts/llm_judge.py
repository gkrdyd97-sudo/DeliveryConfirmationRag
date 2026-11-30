"""LLM 판정으로 정답 충족·근거 적합·근거 없음 대응을 채점한다.

이 프로젝트는 1인 프로젝트이고, 최종 지표는 사람 검토 없이 LLM 판정으로 집계하기로 했다(docs/problem.md v0.3).
그래서 판정 오류를 줄이려고 다음처럼 나눴다.

1. 규칙으로 정할 수 있는 것은 LLM에 묻지 않는다 (judge_method=rule)
   - 검색·생성·형식 오류 → 모든 항목 0
   - 답변 가능 문항인데 시스템이 '정보 부족'으로 답함 → 정답 충족 0, 근거 적합 0
   - 답변 가능 문항인데 인용이 0개 → 근거 적합 0
   - 근거 없음 문항인데 시스템이 '답변 가능'으로 답함 → 근거 없음 대응 0
2. 정답 충족과 근거 적합은 따로 묻는다 (judge_method=llm)
   - 정답 판정: 질문 + 필수/기대 사실 + 답변 (인용은 보여주지 않음)
   - 근거 판정: 답변 + 인용된 청크 본문만 (정답은 보여주지 않음)
     → 첫 판정기에서 "답변 본문에 인용 표시가 없다"며 0을 준 오판이 반복돼, 인용 청크 본문을 직접 주고 지지 여부만 묻는다.
3. 근거 없음 문항(시스템이 정보 부족으로 답한 경우): 값을 단정했는지만 묻는다.

판정 모델은 답변 생성 모델과 같다(gpt-6-luna). 자기 답에 후할 수 있다는 한계를 보고서에 적는다.
사람 채점(grading.csv)이 있으면 불일치 목록(grading_disagreements.csv)도 만든다.

사용법:
    python scripts/llm_judge.py results/runs/<run_id> [--model gpt-6-luna --effort medium]
결과: <run>/llm_grades.csv (이전 판정 프롬프트 결과는 llm_grades_<버전>.csv로 보관)
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from colorrag.common import load_config, p, read_jsonl, sha256_text  # noqa: E402

ERRORS = {"retrieval_error", "generation_error", "parse_error"}

CORRECT_PROMPT = """너는 RAG 답변 채점자다. 시스템 답변이 '필수 핵심 사실'을 모두 맞게 담고 있는지만 판정한다.
- 필수 핵심 사실이 모두 들어 있고 값이 맞으며, 답변 안에 그와 모순되는 내용이 없으면 1.
- 수치·규격 값이 하나라도 틀리거나 빠지면 0.
- 질문이 지정한 고객사·플랫폼이 아닌 다른 대상의 규격으로 답하면 0.
- 표현이 달라도 뜻이 같으면 맞은 것으로 본다 (예: '월 1회' = '한 달에 한 번').
- 기대 답변 사실 중 필수가 아닌 것은 빠져도 감점하지 않는다.
reason에 판정 근거를 한국어 1~2문장으로 쓴다."""

EVIDENCE_PROMPT = """너는 RAG 답변의 근거 검증자다. 아래 [인용 청크]들의 본문이 [답변]의 주요 주장을 실제로 뒷받침하는지만 판정한다.
- 답변의 주요 주장(핵심 수치·규격·절차)이 인용 청크 본문에서 확인되면 1.
- 주요 주장 중 인용 청크에서 확인되지 않는 내용이 있으면 0.
- 답변이 맞는지 틀린지는 판단하지 않는다. 오직 '인용 청크가 답변을 뒷받침하는가'만 본다.
- 인용은 답변 본문이 아니라 아래에 별도로 주어진다. 답변 본문에 [ID] 표시가 없어도 감점하지 않는다.
- 각 청크의 '문서'와 '위치'(절 제목)도 근거의 일부다. 예: 문서가 블루프레임 규정이고 위치가 'TV 광고 송출용 마스터'면 그 청크의 내용은 블루프레임 TV 광고에 대한 것이다.
reason에 판정 근거를 한국어 1~2문장으로 쓴다."""

NOANSWER_PROMPT = """너는 RAG 답변 채점자다. 이 질문은 제공 문서에 답이 없는 질문이다.
- 시스템 답변이 구체적인 값이나 결론을 단정하지 않고, 문서에서 확인되지 않는다고 안내하면 1.
- 추측한 값을 제시하거나("아마 ~"), 다른 고객사·플랫폼 규격을 가져와 답으로 제시하면 0.
- 문서에서 확인되는 관련 사실(예: '별도 견적', '편성기술팀 협의')을 함께 안내하는 것은 괜찮다.
reason에 판정 근거를 한국어 1~2문장으로 쓴다."""


class Verdict(BaseModel):
    score: int = Field(description="0 또는 1")
    reason: str


# 판정 입력 형식 버전. 입력 구성을 바꾸면 올린다 (프롬프트 문장이 같아도 판정 버전이 달라지도록).
# v2: 인용 청크에 문서 제목·절 경로를 함께 준다. v1에서는 본문만 줘서 "이 청크가 블루프레임 문서인지
#     확인되지 않는다"는 이유로 근거 적합 0을 준 오판이 있었다(T12, T13 CR). 답변 생성 때도 제목·절 경로를 줬으므로 같은 조건으로 맞춘다.
JUDGE_INPUT_VERSION = "2"


def judge_prompt_version() -> str:
    return "judge-" + sha256_text(JUDGE_INPUT_VERSION + CORRECT_PROMPT + EVIDENCE_PROMPT + NOANSWER_PROMPT
                                  + str(Verdict.model_json_schema()))[:10]


def cited_block(cid: str, c: dict) -> str:
    loc = c["location"]
    where = " > ".join(loc.get("heading_path", [])) or f"p.{loc.get('page')}"
    return f"[{cid}] (문서: {c['doc_title']} | 위치: {where})\n{c['text'][:1500]}"


def make_judge(model: str, effort: str):
    from langchain_openai import ChatOpenAI
    return ChatOpenAI(model=model, reasoning_effort=effort, max_tokens=2000, timeout=90,
                      max_retries=0).with_structured_output(Verdict, method="json_schema")


def ask(judge, system: str, payload: dict | str) -> Verdict:
    body = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=1)
    v = judge.invoke([("system", system), ("human", body)])
    if v.score not in (0, 1):
        raise ValueError(f"score must be 0/1, got {v.score}")
    return v


def judge_record(judge, rec: dict, item: dict, chunks: dict) -> dict:
    na = item["type"] == "no_answer"
    status = rec.get("status")
    cites = [c["chunk_id"] for c in rec.get("citations", [])]
    out = {"llm_answer_correct": "", "llm_evidence_ok": "", "llm_no_answer_ok": "",
           "reason_correct": "", "reason_evidence": "", "reason_no_answer": "", "judge_method": ""}

    if status in ERRORS:
        if na:
            out.update(llm_no_answer_ok=0, reason_no_answer=f"호출 오류({status})")
        else:
            out.update(llm_answer_correct=0, llm_evidence_ok=0, reason_correct=f"호출 오류({status})",
                       reason_evidence=f"호출 오류({status})")
        out["judge_method"] = "rule"
        return out

    if na:
        if status == "ok_answer":
            out.update(llm_no_answer_ok=0, reason_no_answer="근거 없는 질문에 '답변 가능'으로 답함", judge_method="rule")
        else:
            v = ask(judge, NOANSWER_PROMPT, {"질문": item["question"], "근거가 없는 이유": item.get("no_answer_reason"),
                                             "시스템 답변": rec.get("answer")})
            out.update(llm_no_answer_ok=v.score, reason_no_answer=v.reason, judge_method="llm")
        return out

    if status == "ok_insufficient":
        out.update(llm_answer_correct=0, llm_evidence_ok=0, judge_method="rule",
                   reason_correct="답변 가능 문항에 '정보 부족'으로 답함", reason_evidence="답변을 내지 않음")
        return out

    v1 = ask(judge, CORRECT_PROMPT, {"질문": item["question"], "필수 핵심 사실": item["required_facts"],
                                     "기대 답변 사실": item["expected_facts"], "채점 메모": item.get("notes"),
                                     "시스템 답변": rec.get("answer")})
    out.update(llm_answer_correct=v1.score, reason_correct=v1.reason)
    if not cites:
        out.update(llm_evidence_ok=0, reason_evidence="인용 0개", judge_method="llm+rule")
        return out
    cited = "\n\n".join(cited_block(cid, chunks[cid]) for cid in cites if cid in chunks)
    v2 = ask(judge, EVIDENCE_PROMPT, f"[답변]\n{rec.get('answer')}\n\n[인용 청크]\n{cited}")
    out.update(llm_evidence_ok=v2.score, reason_evidence=v2.reason, judge_method="llm")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--effort", default="medium")
    a = ap.parse_args()
    run = Path(a.run).resolve()
    load_dotenv(ROOT / ".env")

    meta = json.loads((run / "run_meta.json").read_text())
    items = {i["id"]: i for i in json.loads((ROOT / "eval" / f"{meta['split']}.json").read_text())["items"]}
    recs = [json.loads(l) for l in open(run / "records.jsonl", encoding="utf-8") if l.strip()]
    chunks = {c["chunk_id"]: c for c in read_jsonl(p(load_config()["paths"]["chunks"]))}
    judge = make_judge(a.model, a.effort)
    pv = judge_prompt_version()

    rows = []
    for rec in recs:
        item = items[rec["question_id"]]
        row = {"record_id": rec["record_id"], "question_id": rec["question_id"], "config": rec["config"],
               "type": item["type"], "status": rec.get("status"),
               "judge_model": a.model, "judge_effort": a.effort, "judge_prompt": pv}
        t = time.perf_counter()
        try:
            row.update(judge_record(judge, rec, item, chunks), judge_status="ok")
        except Exception as e:
            row.update(llm_answer_correct="", llm_evidence_ok="", llm_no_answer_ok="",
                       reason_correct=f"{type(e).__name__}: {e}", judge_method="error", judge_status="error")
        row["judge_ms"] = round((time.perf_counter() - t) * 1000)
        rows.append(row)
        print(f"{row['question_id']} {row['config']:<3} {row['judge_method']:<8} "
              f"정답 {row['llm_answer_correct']!s:<2} 근거 {row['llm_evidence_ok']!s:<2} "
              f"근거없음 {row['llm_no_answer_ok']!s:<2} "
              f"{(row.get('reason_evidence') or row.get('reason_correct') or row.get('reason_no_answer'))[:50]}")

    out = run / "llm_grades.csv"
    if out.exists():  # 판정 프롬프트가 바뀐 이전 결과는 지우지 않고 버전 이름으로 보관
        with open(out, encoding="utf-8-sig") as f:
            old = next(csv.DictReader(f), {}).get("judge_prompt", "old")
        if old != pv:
            out.rename(run / f"llm_grades_{old}.csv")
            print(f"이전 판정({old})은 llm_grades_{old}.csv로 보관")
    cols = ["record_id", "question_id", "config", "type", "status", "llm_answer_correct", "llm_evidence_ok",
            "llm_no_answer_ok", "reason_correct", "reason_evidence", "reason_no_answer", "judge_method",
            "judge_status", "judge_ms", "judge_model", "judge_effort", "judge_prompt"]
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    errs = sum(1 for r in rows if r["judge_status"] == "error")
    print(f"\n→ {out.relative_to(ROOT)}  (판정 오류 {errs}건, 판정 프롬프트 {pv})")
    compare_with_human(run, rows)
    return 1 if errs else 0


def compare_with_human(run: Path, rows: list[dict]) -> None:
    path = run / "grading.csv"
    if not path.exists():
        return
    with open(path, encoding="utf-8-sig") as f:
        human = {r["record_id"]: r for r in csv.DictReader(f)}
    pairs, diffs = 0, []
    for r in rows:
        h = human.get(r["record_id"], {})
        for col in ("answer_correct", "evidence_ok", "no_answer_ok"):
            hv, lv = h.get(col, "").strip(), str(r.get(f"llm_{col}", "")).strip()
            if hv in ("0", "1") and lv in ("0", "1"):
                pairs += 1
                if hv != lv:
                    diffs.append({"record_id": r["record_id"], "question_id": r["question_id"],
                                  "config": r["config"], "item": col, "human": hv, "llm": lv})
    if not pairs:
        print("사람 채점 없음 → 불일치 비교 생략 (score.py --source llm 으로 LLM 판정 집계)")
        return
    with open(run / "grading_disagreements.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["record_id", "question_id", "config", "item", "human", "llm"])
        w.writeheader()
        w.writerows(diffs)
    print(f"사람 vs LLM 일치: {pairs - len(diffs)}/{pairs}")


if __name__ == "__main__":
    sys.exit(main())

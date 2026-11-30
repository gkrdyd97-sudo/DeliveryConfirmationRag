"""실행 기록을 실패 유형별로 분류한다.

사용법:
    python scripts/failure_analysis.py results/runs/<run_id>               # 사람 채점 기준
    python scripts/failure_analysis.py results/runs/<run_id> --source llm  # LLM 판정 기준

분류 (답변 가능 문항)
    error             검색·생성·형식 오류
    retrieval_miss    허용 근거가 BM25·Vector 후보(각 top_k_each) 어디에도 없음 → 검색 누락
    ranking_miss      후보에는 있었지만 최종 top5에서 밀림 → 순위 실패 (결합·재정렬)
    false_refusal     top5에 근거가 있는데 '근거 부족'으로 답함
    wrong_answer      답했지만 정답 충족 0 (grading.csv 필요)
    bad_citation      답했지만 근거 적합 0 (grading.csv 필요)
    ok                위 어디에도 해당하지 않음
분류 (근거 없음 문항)
    error / no_answer_fail (단정해서 답함, 또는 no_answer_ok=0) / ok

결과: <run>/failures.csv, 화면에 구성별 집계. 대표 사례는 사람이 골라 report.md에 쓴다.
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ERRORS = {"retrieval_error", "generation_error", "parse_error"}
USE_LLM = "--source" in sys.argv and "llm" in sys.argv

def load_llm_grades(run: Path) -> dict:
    """llm_grades.csv를 grading.csv와 같은 열 이름으로 읽는다 (--source llm)."""
    p = run / "llm_grades.csv"
    if not p.exists():
        return {}
    with open(p, encoding="utf-8-sig") as f:
        return {r["record_id"]: {c: r.get(f"llm_{c}", "") for c in ("answer_correct", "evidence_ok", "no_answer_ok")}
                for r in csv.DictReader(f)}



def classify(rec: dict, item: dict, grade: dict) -> str:
    if rec.get("status") in ERRORS:
        return "error"
    if item["type"] == "no_answer":
        if rec["status"] == "ok_answer" or grade.get("no_answer_ok") == "0":
            return "no_answer_fail"
        return "ok"
    allowed = set(item["allowed_chunk_ids"])
    r = rec.get("retrieval", {})
    pool = {h["chunk_id"] for st in ("bm25", "vector") for h in r.get(st, [])}
    top = set(rec.get("retrieved_top_ids", [])[:5])
    if not (allowed & pool):
        return "retrieval_miss"
    if not (allowed & top):
        return "ranking_miss"
    if rec["status"] == "ok_insufficient":
        return "false_refusal"
    if grade.get("answer_correct") == "0":
        return "wrong_answer"
    if grade.get("evidence_ok") == "0":
        return "bad_citation"
    return "ok"


def main(run: Path) -> int:
    run = run.resolve()
    meta = json.loads((run / "run_meta.json").read_text())
    items = {i["id"]: i for i in json.loads((ROOT / "eval" / f"{meta['split']}.json").read_text())["items"]}
    recs = [json.loads(l) for l in open(run / "records.jsonl", encoding="utf-8") if l.strip()]
    grades = {}
    if USE_LLM:
        grades = load_llm_grades(run)
    elif (run / "grading.csv").exists():
        with open(run / "grading.csv", encoding="utf-8-sig") as f:
            grades = {row["record_id"]: row for row in csv.DictReader(f)}

    rows, summary = [], defaultdict(Counter)
    for rec in recs:
        it = items[rec["question_id"]]
        g = grades.get(rec["record_id"], {})
        kind = classify(rec, it, g)
        summary[rec["config"]][kind] += 1
        r = rec.get("retrieval", {})
        allowed = set(it["allowed_chunk_ids"])
        best = lambda st, key: min((h[key] for h in r.get(st, []) if h["chunk_id"] in allowed), default=None)  # noqa: E731
        rows.append({
            "record_id": rec["record_id"], "question_id": rec["question_id"], "config": rec["config"],
            "type": it["type"], "failure": kind, "status": rec.get("status"),
            "allowed": " ".join(it["allowed_chunk_ids"]), "top5": " ".join(rec.get("retrieved_top_ids", [])[:5]),
            "best_bm25_rank": best("bm25", "rank"), "best_vector_rank": best("vector", "rank"),
            "best_fused_rank": best("fused", "fused_rank"), "best_rerank_rank": best("reranked", "rerank_rank"),
            "query_used": rec.get("query_used"), "answer": (rec.get("answer") or "")[:200],
            "error": rec.get("error") or rec.get("generation", {}).get("error", ""),
        })

    out_name = "failures_llm.csv" if USE_LLM else "failures.csv"
    with open(run / out_name, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    kinds = ["ok", "retrieval_miss", "ranking_miss", "false_refusal", "wrong_answer", "bad_citation",
             "no_answer_fail", "error"]
    print("| 구성 | " + " | ".join(kinds) + " |")
    print("| --- " * (len(kinds) + 1) + "|")
    for cfg in sorted(summary):
        print(f"| {cfg} | " + " | ".join(str(summary[cfg][k]) for k in kinds) + " |")
    if not grades or all(not v.get("answer_correct") for v in grades.values()):
        print("\n※ grading.csv 미채점: wrong_answer / bad_citation은 채점 후 다시 실행하면 분류됩니다.")
    print(f"→ {(run / out_name).relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path([a for a in sys.argv[1:] if not a.startswith("--") and a != "llm"][0])))

"""두 실행(또는 한 실행 안의 두 구성)을 문항별로 비교한다. 주 용도: C vs C+리라이트(CR).

사용법:
    python scripts/compare_runs.py results/runs/<본평가> C results/runs/<리라이트> CR
    python scripts/compare_runs.py results/runs/<본평가> B results/runs/<본평가> C
    ... --source llm   # 채점 기준을 LLM 판정으로

출력: 문항별 Hit@5·상태·응답시간 변화와 리라이트 질의, 요약(개선/악화/동일).
결과: <두 번째 run>/compare_<cfg1>_vs_<cfg2>.csv
"""
import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
USE_LLM = "--source" in sys.argv and "llm" in sys.argv


def load_llm_grades(run: Path) -> dict:
    """llm_grades.csv를 grading.csv와 같은 열 이름으로 읽는다 (--source llm)."""
    p = run / "llm_grades.csv"
    if not p.exists():
        return {}
    with open(p, encoding="utf-8-sig") as f:
        return {r["record_id"]: {c: r.get(f"llm_{c}", "") for c in ("answer_correct", "evidence_ok", "no_answer_ok")}
                for r in csv.DictReader(f)}


def load(run: Path, cfg: str):
    meta = json.loads((run / "run_meta.json").read_text())
    recs = {r["question_id"]: r for r in map(json.loads, open(run / "records.jsonl", encoding="utf-8"))
            if r["config"] == cfg}
    return meta, recs


def grades(run: Path) -> dict:
    if USE_LLM:
        return load_llm_grades(run)
    p = run / "grading.csv"
    if not p.exists():
        return {}
    with open(p, encoding="utf-8-sig") as f:
        return {r["record_id"]: r for r in csv.DictReader(f)}


def main(run1: Path, cfg1: str, run2: Path, cfg2: str) -> int:
    run1, run2 = run1.resolve(), run2.resolve()
    m1, r1 = load(run1, cfg1)
    m2, r2 = load(run2, cfg2)
    if m1["eval_sha256"] != m2["eval_sha256"]:
        print("⚠ 두 실행의 평가셋 버전이 다릅니다. 비교 결과를 그대로 쓰지 마세요.")
    if m1["versions"]["chunks_file_sha256"] != m2["versions"]["chunks_file_sha256"]:
        print("⚠ 두 실행의 청크(색인) 버전이 다릅니다.")
    items = {i["id"]: i for i in json.loads((ROOT / "eval" / f"{m1['split']}.json").read_text())["items"]}
    g1, g2 = grades(run1), grades(run2)

    rows, tally = [], {"개선": 0, "악화": 0, "동일": 0}
    for qid, it in items.items():
        a, b = r1.get(qid), r2.get(qid)
        if not a or not b:
            continue
        is_na = it["type"] == "no_answer"
        col = "no_answer_ok" if is_na else "answer_correct"
        ca = g1.get(a["record_id"], {}).get(col, "").strip()
        cb = g2.get(b["record_id"], {}).get(col, "").strip()

        def hit(r):
            return int(bool(set(r.get("retrieved_top_ids", [])[:5]) & set(it["allowed_chunk_ids"])))

        def auto(r):  # 채점 전 임시 기준: 답변 가능=Hit@5, 근거 없음=정보 부족 안내 여부
            return int(r["status"] == "ok_insufficient") if is_na else hit(r)

        h1, h2 = (None, None) if is_na else (hit(a), hit(b))
        score1 = int(ca) if ca in ("0", "1") else auto(a)
        score2 = int(cb) if cb in ("0", "1") else auto(b)
        verdict = "동일" if score1 == score2 else ("개선" if score2 > score1 else "악화")
        tally[verdict] += 1
        rows.append({"question_id": qid, "type": it["type"], f"hit5_{cfg1}": h1, f"hit5_{cfg2}": h2,
                     f"graded_{cfg1}": ca, f"graded_{cfg2}": cb,
                     f"status_{cfg1}": a["status"], f"status_{cfg2}": b["status"],
                     f"ms_{cfg1}": a.get("total_ms"), f"ms_{cfg2}": b.get("total_ms"),
                     "verdict": verdict, "question": it["question"],
                     "rewritten_query": (b.get("rewrite") or {}).get("query", ""),
                     "rewrite_flags": " ".join((b.get("rewrite") or {}).get("flags", []))})

    out = run2 / f"compare_{cfg1}_vs_{cfg2}.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(f"{r['question_id']:<4} {r['verdict']}  hit5 {r[f'hit5_{cfg1}']}→{r[f'hit5_{cfg2}']}  "
              f"{r[f'status_{cfg1}']}→{r[f'status_{cfg2}']}  {r['rewritten_query'][:60]}")
    ms = lambda rs: statistics.median([x["total_ms"] for x in rs.values() if x.get("status", "").startswith("ok")] or [0])  # noqa: E731
    print(f"\n요약 {cfg1}→{cfg2}: {tally}  (채점 전 문항은 Hit@5 / 정보 부족 안내 여부 기준)")
    print(f"응답시간 중앙값: {cfg1} {ms(r1):.0f} ms → {cfg2} {ms(r2):.0f} ms")
    print(f"→ {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if x not in ("--source", "llm")]
    sys.exit(main(Path(a[0]), a[1], Path(a[2]), a[3]))

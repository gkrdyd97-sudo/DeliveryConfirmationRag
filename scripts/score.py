"""실행 기록을 채점·집계한다.

사용법:
    python scripts/score.py results/runs/<run_id>                 # 사람 채점(grading.csv) 기준
    python scripts/score.py results/runs/<run_id> --source llm    # LLM 판정(llm_grades.csv) 기준

자동 계산:
    - Hit@5 (답변 가능 문항): 허용 근거 청크가 최종 상위 5개 안에 1개 이상 → 1. 검색 실패 → 0.
    - 호출 성공 수 / 시도 수 (검색, 생성 각각), 오류·timeout 수
    - 성공 호출의 전체 응답 시간 평균·중앙값과 n
수동 채점 (사람):
    - grading.csv의 answer_correct / evidence_ok / no_answer_ok 칸을 0/1로 채운다.
    - 채점자(grader)와 교차 검토자(reviewer)를 적는다.
    - 다시 score.py를 실행하면 정답 충족·근거 적합·근거 없음 대응이 집계된다.
결과: <run>/metrics.json, <run>/metrics.md, <run>/grading.csv (없을 때만 새로 만든다)
"""
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRADE_COLS = ["answer_correct", "evidence_ok", "no_answer_ok"]


def load(run: Path):
    meta = json.loads((run / "run_meta.json").read_text())
    recs = [json.loads(l) for l in open(run / "records.jsonl", encoding="utf-8") if l.strip()]
    items = {i["id"]: i for i in json.loads((ROOT / "eval" / f"{meta['split']}.json").read_text())["items"]}
    return meta, recs, items


def hit5(rec: dict, item: dict) -> int:
    if rec.get("status") == "retrieval_error":
        return 0
    return int(bool(set(rec.get("retrieved_top_ids", [])[:5]) & set(item["allowed_chunk_ids"])))


def write_grading(run: Path, recs: list[dict], items: dict) -> Path:
    path = run / "grading.csv"
    if path.exists():
        filled = any(row.get(c, "").strip() for row in read_grades(path).values() for c in GRADE_COLS)
        if filled:  # 사람이 채점을 시작했으면 절대 덮어쓰지 않는다
            return path
        # 아직 아무도 채점하지 않았으면 최신 평가셋(근거 매핑)으로 다시 만든다
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["record_id", "question_id", "config", "type", "question", "required_facts",
                    "expected_facts", "status", "answer", "citations", "allowed_chunk_ids", "hit5",
                    *GRADE_COLS, "grader", "reviewer", "note"])
        for r in recs:
            it = items[r["question_id"]]
            cites = "; ".join(f"{c['chunk_id']} \"{c['location'].get('excerpt', '')[:40]}\"" for c in r.get("citations", []))
            w.writerow([r["record_id"], r["question_id"], r["config"], it["type"], it["question"],
                        " / ".join(it["required_facts"]), " / ".join(it["expected_facts"]),
                        r.get("status"), r.get("answer") or "", cites, " ".join(it["allowed_chunk_ids"]),
                        "" if it["type"] == "no_answer" else hit5(r, it), "", "", "", "", "", ""])
    return path


def read_grades(path: Path) -> dict[str, dict]:
    with open(path, encoding="utf-8-sig") as f:
        return {row["record_id"]: row for row in csv.DictReader(f)}


def frac(vals: list[int]) -> dict:
    return {"sum": sum(vals), "n": len(vals), "rate": round(sum(vals) / len(vals), 3) if vals else None}


def llm_grades(run: Path) -> tuple[dict, str]:
    path = run / "llm_grades.csv"
    if not path.exists():
        raise SystemExit("llm_grades.csv 없음 → python scripts/llm_judge.py <run> 먼저 실행")
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if any(r.get("judge_status") == "error" for r in rows):
        raise SystemExit("llm_grades.csv에 판정 오류가 있습니다. llm_judge.py를 다시 실행하세요.")
    g = {r["record_id"]: {c: r.get(f"llm_{c}", "") for c in GRADE_COLS} for r in rows}
    src = f"LLM 판정만 사용 (사람 검토 없음): {rows[0]['judge_model']} / {rows[0]['judge_prompt']}"
    return g, src


def main(run: Path, source: str = "human") -> int:
    run = run.resolve()
    meta, recs, items = load(run)
    grades = read_grades(write_grading(run, recs, items))
    grade_source = "사람 채점 (grading.csv)"
    if source == "llm":
        grades, grade_source = llm_grades(run)
    by_cfg: dict[str, list[dict]] = defaultdict(list)
    for r in recs:
        by_cfg[r["config"]].append(r)

    metrics = {"run_id": meta["run_id"], "split": meta["split"], "final_eligible": meta["final_eligible"],
               "grade_source": grade_source, "configs": {}}
    for cfg, rs in by_cfg.items():
        ans = [r for r in rs if items[r["question_id"]]["type"] != "no_answer"]
        noans = [r for r in rs if items[r["question_id"]]["type"] == "no_answer"]
        ok = [r for r in rs if r.get("status") in ("ok_answer", "ok_insufficient")]
        lat = [r["total_ms"] for r in ok]
        gen_tried = [r for r in rs if r.get("generation", {}).get("llm_called")]
        m = {
            "hit@5": frac([hit5(r, items[r["question_id"]]) for r in ans]),
            "retrieval_calls": {"ok": sum(1 for r in rs if r.get("retrieval_ok")), "attempts": len(rs)},
            "generation_calls": {"ok": sum(1 for r in gen_tried if r["generation"]["status"] in ("ok_answer", "ok_insufficient")),
                                 "attempts": len(gen_tried)},
            "status_counts": dict(sorted(_count(r.get("status") for r in rs).items())),
            "timeouts": sum(1 for r in rs if "timeout" in str(r.get("error", r.get("generation", {}).get("error", ""))).lower()),
            "latency_ms_success": {"n": len(lat), "mean": round(statistics.mean(lat), 1) if lat else None,
                                   "median": round(statistics.median(lat), 1) if lat else None},
        }
        rws = [r["rewrite"] for r in rs if r.get("rewrite")]
        if rws:  # 리라이트 구성: 추가 지연·fallback·의도 보존 보정 횟수
            rms = [w["rewrite_ms"] for w in rws if w.get("rewrite_ms") is not None]
            m["rewrite"] = {
                "status_counts": dict(_count(w["status"] for w in rws)),
                "entity_restored": sum(1 for w in rws if any(f.startswith("entity_restored") for f in w["flags"])),
                "rewrite_ms_median": round(statistics.median(rms), 1) if rms else None,
            }
        for col, subset in (("answer_correct", ans), ("evidence_ok", ans), ("no_answer_ok", noans)):
            vals = [grades.get(r["record_id"], {}).get(col, "").strip() for r in subset]
            m[col] = frac([int(v) for v in vals]) if vals and all(v in ("0", "1") for v in vals) else "미채점"
        metrics["configs"][cfg] = m

    sfx = "_llm" if source == "llm" else ""
    (run / f"metrics{sfx}.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"# {meta['run_id']} ({meta['split']}, final_eligible={meta['final_eligible']})", "",
             f"채점 출처: {grade_source}", "",
             "| 구성 | Hit@5 | 정답 충족 | 근거 적합 | 근거 없음 대응 | 검색 성공/시도 | 생성 성공/시도 | 응답시간 평균/중앙값 (n) |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for cfg, m in sorted(metrics["configs"].items()):
        f = lambda x: x if isinstance(x, str) else f"{x['sum']}/{x['n']}"  # noqa: E731
        L = m["latency_ms_success"]
        lines.append(f"| {cfg} | {f(m['hit@5'])} | {f(m['answer_correct'])} | {f(m['evidence_ok'])} | "
                     f"{f(m['no_answer_ok'])} | {m['retrieval_calls']['ok']}/{m['retrieval_calls']['attempts']} | "
                     f"{m['generation_calls']['ok']}/{m['generation_calls']['attempts']} | "
                     f"{L['mean']}/{L['median']} ms ({L['n']}) |")
    (run / f"metrics{sfx}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def _count(it):
    d: dict = defaultdict(int)
    for x in it:
        d[x] += 1
    return d


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    src = "llm" if "--source=llm" in sys.argv or ("--source" in sys.argv and "llm" in sys.argv) else "human"
    sys.exit(main(Path(args[0]), src))

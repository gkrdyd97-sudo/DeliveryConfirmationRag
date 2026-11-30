"""질문 하나를 지정한 구성으로 실행하고 답·근거·순위를 보여준다.

사용법:
    python scripts/ask.py "스트림원 HDR MaxFALL 상한은?"            # 기본 C
    python scripts/ask.py "..." --config B
    python scripts/ask.py "..." --config CR                         # C + 쿼리 리라이트
    python scripts/ask.py "..." --config all                        # A/B/C/CR 모두
기록: results/adhoc/YYYYMMDD.jsonl (평가 기록과 분리)
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from colorrag.pipeline import Pipeline  # noqa: E402


def show(rec: dict) -> None:
    print(f"\n===== 구성 {rec['config']} | {rec['status']} | {rec.get('total_ms')} ms =====")
    if rec.get("error"):
        print("오류:", rec["error"])
    if rec.get("rewrite"):
        rw = rec["rewrite"]
        print(f"  리라이트 [{rw['status']}] {rw.get('rewrite_ms')}ms: {rw['query']}  {rw['flags'] or ''}")
    r = rec.get("retrieval", {})
    for stage in ("vector", "bm25", "fused", "reranked"):
        if stage in r:
            ids = [h["chunk_id"] for h in r[stage][:5]]
            print(f"  {stage:<9} top5: {ids}")
    print(f"  최종 근거 : {rec.get('retrieved_top_ids')}")
    print(f"\n답변: {rec.get('answer')}")
    for c in rec.get("citations", []):
        loc = c["location"]
        where = " > ".join(loc.get("heading_path", [])) or f"p.{loc.get('page')}"
        print(f"  - [{c['chunk_id']}] {c['doc_title']} | {where} | \"{loc.get('excerpt', '')[:50]}…\"")
    flags = rec.get("generation", {}).get("flags")
    if flags:
        print("  flags:", flags)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--config", default="C", choices=["A", "B", "C", "CR", "all"])
    a = ap.parse_args()
    load_dotenv(ROOT / ".env")
    pipe = Pipeline()
    out = ROOT / "results" / "adhoc" / f"{datetime.now():%Y%m%d}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    for cfg in (["A", "B", "C", "CR"] if a.config == "all" else [a.config]):
        rec = pipe.run(a.question, cfg, tags={"kind": "adhoc"})
        show(rec)
        with open(out, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"\n기록: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

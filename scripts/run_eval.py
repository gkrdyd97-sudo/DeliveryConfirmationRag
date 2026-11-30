"""평가셋을 구성별로 1회씩 실행하고 원본 기록을 남긴다. 채점은 score.py.

사용법:
    python scripts/run_eval.py --split dev                     # 개발용 10문항 × A/B/C
    python scripts/run_eval.py --split test --label final      # 최종 평가 (평가셋 frozen=true 필요)
    python scripts/run_eval.py --split test --configs CR --label rewrite   # 리라이트 분기 20건 (본 평가와 별도 run)
    python scripts/run_eval.py --split test --allow-unfrozen   # 고정 전 시험 실행 (최종 결과로 쓰지 않음)

결과: results/runs/{run_id}/
    run_meta.json    버전·설정·평가셋 해시·시작/종료 시각·건수
    records.jsonl    본 실행 기록 (질문 × 구성 1건씩)
    warmup.jsonl     워밍업 기록 (집계에서 제외)

규칙:
- 실패도 지우지 않는다. 재시도는 하지 않고, 필요하면 새 run으로 따로 실행해 구분한다.
- 질문 순서대로, 각 질문에서 A→B→C 순으로 번갈아 실행해 시간대 차이를 줄인다.
- 워밍업은 dev 첫 문항으로 구성마다 1회 (모델 로딩 시간이 측정에 섞이지 않게).
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from colorrag.common import sha256_text  # noqa: E402
from colorrag.pipeline import Pipeline  # noqa: E402


def git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--configs", default="A,B,C")
    ap.add_argument("--label", default="")
    ap.add_argument("--allow-unfrozen", action="store_true")
    ap.add_argument("--no-warmup", action="store_true")
    a = ap.parse_args()

    eval_path = ROOT / "eval" / f"{a.split}.json"
    eval_text = eval_path.read_text(encoding="utf-8")
    ev = json.loads(eval_text)
    if a.split == "test" and not ev.get("frozen") and not a.allow_unfrozen:
        print("평가셋이 아직 고정(frozen=true)되지 않았습니다. 최종 평가 전 고정하거나 --allow-unfrozen을 쓰세요.")
        return 2
    configs = a.configs.split(",")

    load_dotenv(ROOT / ".env")
    pipe = Pipeline()
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{a.split}" + (f"-{a.label}" if a.label else "")
    out = ROOT / "results" / "runs" / run_id
    out.mkdir(parents=True)
    meta = {
        "run_id": run_id, "split": a.split, "configs": configs, "label": a.label,
        "final_eligible": a.split == "test" and bool(ev.get("frozen")),
        "eval_version": ev.get("eval_version"), "eval_frozen": ev.get("frozen"),
        "eval_sha256": sha256_text(eval_text)[:16], "git_commit": git_commit(),
        "versions": pipe.versions, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    if not a.no_warmup:
        warm_q = json.loads((ROOT / "eval" / "dev.json").read_text())["items"][0]
        with open(out / "warmup.jsonl", "w", encoding="utf-8") as f:
            for c in configs:
                rec = pipe.run(warm_q["question"], c, warm_q["id"], run_id, tags={"kind": "warmup"})
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                print(f"[warmup] {c} {rec['status']} {rec.get('total_ms')}ms")

    n = 0
    with open(out / "records.jsonl", "w", encoding="utf-8") as f:
        for item in ev["items"]:
            for c in configs:
                rec = pipe.run(item["question"], c, item["id"], run_id, tags={"kind": "main"})
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                n += 1
                print(f"{item['id']} {c} {rec['status']:<17} {rec.get('total_ms')}ms  top={rec.get('retrieved_top_ids', [])[:3]}")

    meta.update(finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), n_records=n)
    (out / "run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{n}건 기록 → {out.relative_to(ROOT)}\n다음: python scripts/score.py {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

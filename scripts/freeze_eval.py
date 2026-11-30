"""최종 평가 전에 평가셋을 고정한다.

사용법:
    python scripts/freeze_eval.py --check            # 고정 가능한지 점검만
    python scripts/freeze_eval.py --version 1.0      # 점검 통과 시 frozen=true로 저장

점검 항목:
- 문항 수·유형 구성 (dev: 답변 가능 8 + 근거 없음 2, test: 직접 10 + 변형 7 + 근거 없음 3)
- 모든 문항 verified=true
- 답변 가능 문항은 allowed_chunk_ids가 비어 있지 않고, 모두 현재 chunk_manifest에 존재
- 근거 없음 문항은 allowed_chunk_ids가 비어 있고 no_answer_reason이 있음
- dev/test 질문 ID·질문 문장이 겹치지 않음
고정 후: git add eval && git commit && git tag eval-v<version>
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {"dev": {"direct+paraphrase": 8, "no_answer": 2},
            "test": {"direct": 10, "paraphrase_confusable": 7, "no_answer": 3}}


def check() -> list[str]:
    errs = []
    cm = ROOT / "data" / "chunk_manifest.json"
    known = {c["chunk_id"] for c in json.loads(cm.read_text())["chunks"]} if cm.exists() else set()
    if not known:
        errs.append("data/chunk_manifest.json 없음 → build_chunks.py 먼저 실행")
    seen_ids, seen_q = {}, {}
    for split in ("dev", "test"):
        items = json.loads((ROOT / "eval" / f"{split}.json").read_text())["items"]
        c = Counter(i["type"] for i in items)
        if split == "dev":
            got = {"direct+paraphrase": c["direct"] + c["paraphrase_confusable"], "no_answer": c["no_answer"]}
        else:
            got = {k: c[k] for k in EXPECTED["test"]}
        if got != EXPECTED[split]:
            errs.append(f"{split}: 유형 구성 {got} ≠ {EXPECTED[split]}")
        for i in items:
            tag = f"{split}/{i['id']}"
            if not i.get("verified"):
                errs.append(f"{tag}: verified=false (원문 대조 필요)")
            if i["type"] == "no_answer":
                if i["allowed_chunk_ids"] or not i.get("no_answer_reason"):
                    errs.append(f"{tag}: 근거 없음 문항은 allowed_chunk_ids 비우고 no_answer_reason 필요")
            else:
                if not i["allowed_chunk_ids"]:
                    errs.append(f"{tag}: allowed_chunk_ids 비어 있음 (map_evidence.py --write)")
                missing = [x for x in i["allowed_chunk_ids"] if x not in known]
                if missing:
                    errs.append(f"{tag}: 현재 청크에 없는 ID {missing}")
            for key, store in ((i["id"], seen_ids), (i["question"], seen_q)):
                if key in store:
                    errs.append(f"{tag}: {store[key]}와 중복")
                store[key] = tag
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--version")
    a = ap.parse_args()
    errs = check()
    for e in errs:
        print("✗", e)
    if errs:
        print(f"\n고정 불가: {len(errs)}건")
        return 1
    print("✓ 점검 통과")
    if a.check or not a.version:
        return 0
    for split in ("dev", "test"):
        path = ROOT / "eval" / f"{split}.json"
        d = json.loads(path.read_text())
        d.update(frozen=True, eval_version=a.version)
        path.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"frozen=true, eval_version={a.version}\n다음: git add eval data/chunk_manifest.json && "
          f"git commit -m 'freeze eval v{a.version}' && git tag eval-v{a.version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

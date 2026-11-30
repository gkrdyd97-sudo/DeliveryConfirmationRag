"""평가셋의 허용 근거(문서 ID·절·원문 발췌)를 청크 ID로 매핑한다.

사용법:
    python scripts/map_evidence.py            # 미리보기만
    python scripts/map_evidence.py --write    # eval/*.json의 allowed_chunk_ids를 채운다

매핑 규칙:
1. quote가 있으면 같은 문서 청크 중 quote를 포함하는 청크 (공백·강조 표시 무시)
2. quote가 없거나 못 찾으면 절 번호로 찾는다: "3.1" → clauses에 3.1이 있는 청크, "4" → section_id가 4인 청크
3. 그래도 못 찾으면 UNMATCHED로 표시하고 사람이 확인한다.

frozen=true인 평가셋은 수정하지 않는다.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from colorrag.common import load_config, p, read_jsonl  # noqa: E402


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("**", "")).strip()


def match(ev: dict, chunks: list[dict]) -> tuple[list[str], str]:
    same_doc = [c for c in chunks if c["doc_id"] == ev["doc_id"]]
    if not same_doc:
        return [], "doc_not_indexed"
    q = norm(ev.get("quote", ""))
    if q:
        hit = [c["chunk_id"] for c in same_doc if q in norm(c["text"])]
        if hit:
            return hit, "quote"
    sec = str(ev.get("section", ""))
    if re.fullmatch(r"\d+\.\d+", sec):
        hit = [c["chunk_id"] for c in same_doc if sec in c["clauses"]]
    elif re.fullmatch(r"\d+", sec):
        hit = [c["chunk_id"] for c in same_doc if c["section_id"] == sec]
    else:
        hit = []
    return (hit, "section") if hit else ([], "unmatched")


def main(write: bool) -> int:
    cfg = load_config()
    chunks = read_jsonl(p(cfg["paths"]["chunks"]))
    problems = 0
    for name in ["dev", "test"]:
        path = ROOT / "eval" / f"{name}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("frozen") and write:
            print(f"[skip] {name}: frozen=true라 수정하지 않음")
            continue
        for item in data["items"]:
            ids: list[str] = []
            for ev in item["allowed_evidence"]:
                hit, how = match(ev, chunks)
                ev["matched_chunk_ids"], ev["match_method"] = hit, how
                ids += hit
                if how in ("unmatched", "doc_not_indexed"):
                    problems += 1
                flag = "" if how == "quote" else f"  <- {how}"
                print(f"{item['id']}  {ev['doc_id']} §{ev.get('section','')}: {hit}{flag}")
            item["allowed_chunk_ids"] = sorted(set(ids))
            if item["type"] == "no_answer":
                print(f"{item['id']}  (근거 없음 문항)")
        if write:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"→ {path.relative_to(ROOT)} 갱신")
    print(f"\n확인 필요: {problems}건 (unmatched / doc_not_indexed)")
    return 0


if __name__ == "__main__":
    sys.exit(main("--write" in sys.argv))

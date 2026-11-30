"""BM25 결과와 Vector 결과를 따로 출력해 비교한다 (결합 전 확인용).

사용법:
    python scripts/search_debug.py "스트림원 HDR MaxFALL 상한"
    python scripts/search_debug.py "..." --bm25-only

BM25 점수는 0 이상 상한 없는 값(질의·문서 길이에 따라 크기가 달라짐),
Vector 점수는 코사인 거리(0에 가까울수록 유사, Chroma 기본 반환값)라 척도가 다르다.
그래서 두 점수를 그대로 더하지 않고 순위 기반 결합(RRF)을 쓴다.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from colorrag.common import load_config, p, read_jsonl  # noqa: E402
from colorrag.index import load_bm25, load_vector  # noqa: E402
from colorrag.tokenizer import tokenize  # noqa: E402


def main(q: str, bm25_only: bool, k: int = 5) -> None:
    cfg = load_config()
    text = {c["chunk_id"]: c["text"] for c in read_jsonl(p(cfg["paths"]["chunks"]))}

    bm25, ids = load_bm25(cfg)
    toks = tokenize(q)
    scores = bm25.get_scores(toks)
    print(f"질의 토큰: {toks}\n\n== BM25 top{k} (score: 클수록 관련) ==")
    for i in sorted(range(len(ids)), key=lambda i: -scores[i])[:k]:
        print(f"{scores[i]:7.3f}  {ids[i]:<14} {text[ids[i]][:60]!r}")

    if bm25_only:
        return
    load_dotenv(ROOT / ".env")
    print(f"\n== Vector top{k} (cosine distance: 작을수록 관련) ==")
    for doc, dist in load_vector(cfg).similarity_search_with_score(q, k=k):
        cid = doc.metadata["chunk_id"]
        print(f"{dist:7.3f}  {cid:<14} {text[cid][:60]!r}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(" ".join(args), "--bm25-only" in sys.argv)

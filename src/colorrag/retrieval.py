"""검색 구성 A/B/C.

A  Vector Baseline      : 벡터 검색 top final_k
B  Hybrid (RRF)         : BM25 top_k_each + Vector top_k_each → RRF 결합 → top final_k
C  Hybrid + re-ranking  : B의 결합 후보 상위 rerank.candidates개 → cross-encoder 재정렬 → top output_k
CR C + 쿼리 리라이트    : 검색 질의만 변환 질의로 바꾼 C (pipeline.py에서 처리)

모든 단계의 후보·점수·순위를 그대로 돌려줘 실행 기록에 남긴다.
"""
from __future__ import annotations

import time
from typing import Any, Protocol

from .common import load_config, p, read_jsonl
from .tokenizer import tokenize

CONFIGS = ("A", "B", "C")


class Reranker(Protocol):
    def score(self, query: str, passages: list[str]) -> list[float]: ...
    def info(self) -> dict: ...


def rrf_fuse(ranked_lists: dict[str, list[str]], k: int = 60) -> list[dict]:
    """Reciprocal Rank Fusion. 점수 척도가 다른 검색기를 순위만으로 결합한다.

    score(d) = Σ 1 / (k + rank_i(d)),  rank는 1부터.
    같은 청크는 한 번만 남는다(중복 제거). 동점이면 가장 좋은 순위 → chunk_id 순으로 정렬해 결정적으로 만든다.
    """
    fused: dict[str, dict] = {}
    for name, ids in ranked_lists.items():
        for rank, cid in enumerate(ids, start=1):
            row = fused.setdefault(cid, {"chunk_id": cid, "rrf_score": 0.0})
            row["rrf_score"] += 1.0 / (k + rank)
            row[f"{name}_rank"] = rank
    rows = list(fused.values())
    for r in rows:
        r["best_rank"] = min(v for kk, v in r.items() if kk.endswith("_rank"))
    rows.sort(key=lambda r: (-r["rrf_score"], r["best_rank"], r["chunk_id"]))
    for i, r in enumerate(rows, start=1):
        r["fused_rank"] = i
    return rows


class Retriever:
    def __init__(self, cfg: dict | None = None, vector_store: Any = None,
                 reranker: Reranker | None = None):
        self.cfg = cfg or load_config()
        self.chunks = {c["chunk_id"]: c for c in read_jsonl(p(self.cfg["paths"]["chunks"]))}
        self._vector = vector_store
        self._reranker = reranker
        self._bm25 = None

    # ---------------------------------------------------------- 개별 검색기
    @property
    def bm25(self):
        if self._bm25 is None:
            from .index import load_bm25
            self._bm25 = load_bm25(self.cfg)
        return self._bm25

    @property
    def vector(self):
        if self._vector is None:
            from .index import load_vector
            self._vector = load_vector(self.cfg)
        return self._vector

    @property
    def reranker(self) -> Reranker:
        if self._reranker is None:
            from .reranker import CrossEncoderReranker
            self._reranker = CrossEncoderReranker(self.cfg["rerank"]["model"])
        return self._reranker

    def bm25_search(self, query: str, k: int) -> list[dict]:
        model, ids = self.bm25
        scores = model.get_scores(tokenize(query))
        order = sorted(range(len(ids)), key=lambda i: (-scores[i], ids[i]))[:k]
        return [{"chunk_id": ids[i], "bm25_score": round(float(scores[i]), 4), "rank": r}
                for r, i in enumerate(order, start=1) if scores[i] > 0]

    def vector_search(self, query: str, k: int) -> list[dict]:
        hits = self.vector.similarity_search_with_score(query, k=k)
        return [{"chunk_id": d.metadata["chunk_id"], "cosine_distance": round(float(dist), 4),
                 "rank": r} for r, (d, dist) in enumerate(hits, start=1)]

    # ---------------------------------------------------------- 구성별 검색
    def search(self, query: str, config: str, rerank_query: str | None = None) -> dict:
        """query: BM25·Vector에 쓰는 질의. rerank_query: 재정렬에 쓰는 질의(기본은 query).

        리라이트 구성(CR)에서는 query=변환 질의, rerank_query=원질문으로 호출한다.
        재정렬은 사용자의 원래 의도와의 관련도를 보도록 원질문을 쓴다.
        """
        if config not in CONFIGS:
            raise ValueError(f"config는 {CONFIGS} 중 하나: {config}")
        rc, rr = self.cfg["retrieval"], self.cfg["rerank"]
        out: dict[str, Any] = {"config": config, "query": query, "timings_ms": {}}

        t = time.perf_counter()
        vec = self.vector_search(query, rc["final_k"] if config == "A" else rc["top_k_each"])
        out["timings_ms"]["vector"] = _ms(t)
        out["vector"] = vec

        if config == "A":
            out["final"] = [{"chunk_id": h["chunk_id"], "final_rank": h["rank"],
                             "cosine_distance": h["cosine_distance"]} for h in vec]
            return out

        t = time.perf_counter()
        bm = self.bm25_search(query, rc["top_k_each"])
        out["timings_ms"]["bm25"] = _ms(t)
        out["bm25"] = bm

        fused = rrf_fuse({"bm25": [h["chunk_id"] for h in bm], "vector": [h["chunk_id"] for h in vec]},
                         k=rc["rrf_k"])
        bm_s = {h["chunk_id"]: h["bm25_score"] for h in bm}
        vec_s = {h["chunk_id"]: h["cosine_distance"] for h in vec}
        for f in fused:  # 원래 점수도 함께 남긴다 (결합에는 쓰지 않음)
            f["bm25_score"], f["cosine_distance"] = bm_s.get(f["chunk_id"]), vec_s.get(f["chunk_id"])
        out["fused"] = fused

        if config == "B":
            out["final"] = [{**f, "final_rank": f["fused_rank"]} for f in fused[: rc["final_k"]]]
            return out

        cands = fused[: rr["candidates"]]
        t = time.perf_counter()
        scores = self.reranker.score(rerank_query or query,
                                     [self.chunks[c["chunk_id"]]["content"] for c in cands])
        out["timings_ms"]["rerank"] = _ms(t)
        reranked = sorted(({**c, "rerank_score": round(s, 5)} for c, s in zip(cands, scores)),
                          key=lambda r: (-r["rerank_score"], r["fused_rank"]))
        for i, r in enumerate(reranked, start=1):
            r["rerank_rank"] = i
        out["reranked"] = reranked
        out["final"] = [{**r, "final_rank": r["rerank_rank"]} for r in reranked[: rr["output_k"]]]
        return out


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)

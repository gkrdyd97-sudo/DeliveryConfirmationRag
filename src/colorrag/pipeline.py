"""질문 → 검색(A/B/C) → 근거 선택 → 답변/정보 부족 안내 → 실행 기록 1건."""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from .common import ROOT, load_config, p, sha256_text
from .generate import generate, prompt_version
from .retrieval import Retriever
from .rewrite import prompt_version as rewrite_prompt_version
from .rewrite import rewrite


def versions(cfg: dict) -> dict:
    """실행 기록에 남길 문서·색인·모델·프롬프트·설정 버전."""
    idx_path = p(cfg["paths"]["index_dir"]) / "index_manifest.json"
    idx = json.loads(idx_path.read_text()) if idx_path.exists() else {}
    cm_path = ROOT / "data" / "chunk_manifest.json"
    docs = json.loads(cm_path.read_text()).get("docs", {}) if cm_path.exists() else {}
    return {
        "index_version": cfg["index_version"],
        "chunks_file_sha256": idx.get("chunks_file_sha256"),
        "docs_sha256": sha256_text(json.dumps(docs, sort_keys=True, ensure_ascii=False))[:16],
        "embedding_model": cfg["embedding"]["model"],
        "reranker_model": cfg["rerank"]["model"],
        "generation_model": cfg["generation"]["model"],
        "reasoning_effort": cfg["generation"].get("reasoning_effort"),
        "prompt_version": prompt_version(),
        "rewrite_model": cfg.get("rewrite", {}).get("model"),
        "rewrite_prompt_version": rewrite_prompt_version(),
        "config_sha256": sha256_text(json.dumps(cfg, sort_keys=True, ensure_ascii=False))[:16],
    }


class Pipeline:
    CONFIGS = ("A", "B", "C", "CR")

    def __init__(self, cfg: dict | None = None, retriever: Retriever | None = None, llm: Any = None,
                 rewriter: Any = None):
        self.cfg = cfg or load_config()
        self.retriever = retriever or Retriever(self.cfg)
        self.llm = llm
        self.rewriter = rewriter
        self.versions = versions(self.cfg)

    def run(self, question: str, config: str, question_id: str | None = None,
            run_id: str | None = None, tags: dict | None = None) -> dict:
        rec: dict[str, Any] = {
            "record_id": uuid.uuid4().hex[:12], "run_id": run_id, "question_id": question_id,
            "config": config, "question": question, "query_used": question,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versions": self.versions, "tags": tags or {},
        }
        if config not in self.CONFIGS:
            raise ValueError(f"config는 {self.CONFIGS} 중 하나: {config}")
        t0 = time.perf_counter()
        search_cfg, query, rerank_query = config, question, None
        if config == "CR":  # 검색 질의만 바꾸고, 재정렬·답변에는 원질문을 쓴다
            rw = rewrite(question, self.cfg["rewrite"], llm=self.rewriter)
            rec["rewrite"] = rw
            search_cfg, query, rerank_query = "C", rw["query"], question
            rec["query_used"] = query
        try:
            r = self.retriever.search(query, search_cfg, rerank_query=rerank_query)
        except Exception as e:
            rec.update(status="retrieval_error", error=f"{type(e).__name__}: {e}",
                       total_ms=_ms(t0), retrieval_ok=False, generation_ok=None)
            return rec
        rec["retrieval_ok"] = True
        rec["retrieval"] = {k: v for k, v in r.items() if k not in ("query", "config")}
        final_ids = [f["chunk_id"] for f in r["final"]]
        rec["retrieved_top_ids"] = final_ids

        chunks = [self.retriever.chunks[c] for c in final_ids]
        g = generate(question, chunks, self.cfg["generation"], llm=self.llm)
        rec["generation"] = g
        rec["status"] = g["status"]
        rec["generation_ok"] = g["status"] in ("ok_answer", "ok_insufficient") if g.get("llm_called") else None
        rec["answer"] = g.get("answer")
        rec["citations"] = [self._cite(c) for c in g.get("citations", [])]
        rec["total_ms"] = _ms(t0)
        return rec

    def _cite(self, cid: str) -> dict:
        c = self.retriever.chunks[cid]
        return {"chunk_id": cid, "doc_id": c["doc_id"], "doc_title": c["doc_title"], "url": c["url"],
                "location": c["location"], "doc_version": c["doc_version"]}


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)

"""BM25 색인과 벡터 색인(Chroma) 생성·로딩."""
from __future__ import annotations

import json
import pickle
from datetime import datetime, timezone
from pathlib import Path

from rank_bm25 import BM25Okapi

from .common import ROOT, load_config, p, read_jsonl, sha256_text
from .tokenizer import tokenize

META_KEYS = ["chunk_id", "doc_id", "doc_title", "section_id", "source", "lang", "doc_version"]


def _collection_name(cfg: dict) -> str:
    return f"colorrag_{cfg['index_version'].replace('.', '_').replace('-', '_')}"


def build_bm25(chunks: list[dict], cfg: dict) -> Path:
    corpus = [tokenize(c["content"]) for c in chunks]
    out = p(cfg["paths"]["index_dir"]) / "bm25.pkl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as f:
        pickle.dump({"ids": [c["chunk_id"] for c in chunks], "corpus": corpus,
                     "k1": cfg["bm25"]["k1"], "b": cfg["bm25"]["b"]}, f)
    return out


def load_bm25(cfg: dict) -> tuple[BM25Okapi, list[str]]:
    with open(p(cfg["paths"]["index_dir"]) / "bm25.pkl", "rb") as f:
        d = pickle.load(f)
    return BM25Okapi(d["corpus"], k1=d["k1"], b=d["b"]), d["ids"]


def embeddings(cfg: dict):
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model=cfg["embedding"]["model"])


def build_vector(chunks: list[dict], cfg: dict) -> str:
    from langchain_chroma import Chroma

    name = _collection_name(cfg)
    persist = str(p(cfg["paths"]["index_dir"]) / "chroma")
    store = Chroma(collection_name=name, embedding_function=embeddings(cfg),
                   persist_directory=persist, collection_metadata={"hnsw:space": "cosine"})
    store.reset_collection()  # 같은 버전으로 다시 만들면 기존 내용을 지운다
    metas = [{k: (c[k] if c[k] is not None else "") for k in META_KEYS} for c in chunks]
    for i in range(0, len(chunks), 100):
        store.add_texts(texts=[c["content"] for c in chunks[i:i+100]],
                        metadatas=metas[i:i+100], ids=[c["chunk_id"] for c in chunks[i:i+100]])
    return name


def load_vector(cfg: dict):
    from langchain_chroma import Chroma
    return Chroma(collection_name=_collection_name(cfg), embedding_function=embeddings(cfg),
                  persist_directory=str(p(cfg["paths"]["index_dir"]) / "chroma"))


def build_all(cfg: dict | None = None, vector: bool = True) -> dict:
    cfg = cfg or load_config()
    chunks_path = p(cfg["paths"]["chunks"])
    chunks = read_jsonl(chunks_path)
    info = {
        "index_version": cfg["index_version"],
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "chunks_file_sha256": sha256_text(chunks_path.read_text(encoding="utf-8")),
        "n_chunks": len(chunks),
        "bm25": {"tokenizer": cfg["bm25"]["tokenizer"], "k1": cfg["bm25"]["k1"], "b": cfg["bm25"]["b"],
                 "path": str(build_bm25(chunks, cfg).relative_to(ROOT))},
    }
    if vector:
        info["vector"] = {"store": "chroma", "space": "cosine",
                          "embedding_model": cfg["embedding"]["model"],
                          "collection": build_vector(chunks, cfg)}
    out = p(cfg["paths"]["index_dir"]) / "index_manifest.json"
    out.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return info

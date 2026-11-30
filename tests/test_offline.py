"""API·모델 다운로드 없이 파이프라인 흐름을 점검하는 테스트.

가짜 임베딩(DeterministicFakeEmbedding), 가짜 reranker(토큰 겹침), 가짜 LLM을 써서
A/B/C 검색 → 답변 → 인용 검증 → 상태 구분이 동작하는지만 본다. 품질 측정용이 아니다.

실행: python -m pytest tests/ -q   (먼저 scripts/build_chunks.py, build_index.py --bm25-only)
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pytest  # noqa: E402

from colorrag.common import load_config  # noqa: E402
from colorrag.generate import GroundedAnswer  # noqa: E402
from colorrag.pipeline import Pipeline  # noqa: E402
from colorrag.retrieval import Retriever, rrf_fuse  # noqa: E402
from colorrag.tokenizer import tokenize  # noqa: E402


class OverlapReranker:
    def info(self):
        return {"model": "fake-overlap"}

    def score(self, q, passages):
        qs = set(tokenize(q))
        return [len(qs & set(tokenize(p))) / (1 + len(qs)) for p in passages]


class FakeLLM:
    """첫 번째 context 청크를 인용하거나, 지정한 동작을 흉내 낸다."""

    def __init__(self, mode="cite_first"):
        self.mode = mode

    def invoke(self, messages):
        human = messages[1][1]
        first = human.split("[chunk_id: ", 1)[1].split("]", 1)[0]
        if self.mode == "error":
            raise TimeoutError("Request timed out")
        if self.mode == "fake_citation":
            return {"raw": None, "parsed": GroundedAnswer(answerable=True, answer="값은 X", citations=["ZZZ#1-001"], missing_info=""), "parsing_error": None}
        if self.mode == "refuse":
            return {"raw": None, "parsed": GroundedAnswer(answerable=False, answer="문서에 없음", citations=[], missing_info="값"), "parsing_error": None}
        if self.mode == "parse_fail":
            return {"raw": None, "parsed": None, "parsing_error": "bad json"}
        return {"raw": None, "parsed": GroundedAnswer(answerable=True, answer="답", citations=[first], missing_info=""), "parsing_error": None}


@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    from langchain_chroma import Chroma
    from langchain_core.embeddings import DeterministicFakeEmbedding

    cfg = load_config()
    r = Retriever(cfg, reranker=OverlapReranker())
    store = Chroma(collection_name="test", embedding_function=DeterministicFakeEmbedding(size=64),
                   persist_directory=str(tmp_path_factory.mktemp("chroma")),
                   collection_metadata={"hnsw:space": "cosine"})
    cs = list(r.chunks.values())
    store.add_texts([c["content"] for c in cs], metadatas=[{"chunk_id": c["chunk_id"]} for c in cs],
                    ids=[c["chunk_id"] for c in cs])
    r._vector = store
    return r


def test_rrf_dedup_and_order():
    fused = rrf_fuse({"bm25": ["a", "b", "c"], "vector": ["b", "d"]}, k=60)
    ids = [f["chunk_id"] for f in fused]
    assert ids[0] == "b"                      # 두 검색기 모두에 있는 후보가 1위
    assert len(ids) == len(set(ids)) == 4     # 중복 제거
    assert fused[0]["bm25_rank"] == 2 and fused[0]["vector_rank"] == 1


@pytest.mark.parametrize("config", ["A", "B", "C"])
def test_search_shapes(retriever, config):
    r = retriever.search("스트림원 HDR MaxFALL 상한", config)
    assert 1 <= len(r["final"]) <= 5
    assert ("fused" in r) == (config in "BC")
    assert ("reranked" in r) == (config == "C")
    if config == "C":  # 재정렬 결과는 결합 순위와 별개로 rerank_score 순서여야 한다
        s = [x["rerank_score"] for x in r["reranked"]]
        assert s == sorted(s, reverse=True)


def test_bm25_finds_virtual_doc(retriever):
    top = [h["chunk_id"] for h in retriever.bm25_search("스트림원 HDR MaxFALL 상한", 5)]
    assert "V04#3-001" in top


@pytest.mark.parametrize("mode,status", [
    ("cite_first", "ok_answer"),
    ("refuse", "ok_insufficient"),
    ("fake_citation", "ok_insufficient"),   # 검색 결과에 없는 인용 → 강제 정보 부족
    ("error", "generation_error"),           # 오류는 정상 거절과 구분
    ("parse_fail", "parse_error"),
])
def test_generation_status(retriever, mode, status):
    pipe = Pipeline(retriever.cfg, retriever=retriever, llm=FakeLLM(mode))
    rec = pipe.run("스트림원 HDR MaxFALL 상한은?", "C", question_id="X")
    assert rec["status"] == status
    if status == "ok_answer":
        assert rec["citations"] and rec["citations"][0]["chunk_id"] in rec["retrieved_top_ids"]
    if mode == "fake_citation":
        assert "guard_no_valid_citation" in rec["generation"]["flags"]
    if mode == "error":
        assert rec["generation_ok"] is False


# ------------------------------------------------------------------ 쿼리 리라이트
from colorrag.rewrite import RewriteOut, entities_in, rewrite  # noqa: E402


class FakeRewriter:
    def __init__(self, out=None, exc=None):
        self.out, self.exc = out, exc

    def invoke(self, messages):
        assert "정답" not in messages[1][1]  # 리라이터 입력은 원질문뿐
        if self.exc:
            raise self.exc
        return RewriteOut(query=self.out)


RCFG = {"model": "x", "timeout_s": 1}


def test_rewrite_ok():
    rw = rewrite("돌비비전 메타데이터 버전?", RCFG, llm=FakeRewriter("돌비비전 Dolby Vision metadata version"))
    assert rw["status"] == "ok" and "Dolby Vision" in rw["query"] and rw["original"] == "돌비비전 메타데이터 버전?"


def test_rewrite_restores_dropped_client():
    rw = rewrite("스트림원 리걸 레인지야?", RCFG, llm=FakeRewriter("legal range video level"))
    assert "스트림원" in rw["query"]
    assert any(f.startswith("entity_restored") for f in rw["flags"])


@pytest.mark.parametrize("llm,status", [
    (FakeRewriter(exc=TimeoutError("timed out")), "fallback_error"),
    (FakeRewriter(out="   "), "fallback_empty"),
])
def test_rewrite_fallback(llm, status):
    rw = rewrite("KBN 감마?", RCFG, llm=llm)
    assert rw["status"] == status and rw["query"] == "KBN 감마?" and "fallback_original" in rw["flags"]


def test_entities():
    assert entities_in("아마존 프라임 돌비비전") == {"Prime Video"}
    assert entities_in("KBN이랑 블루프레임") == {"KBN", "블루프레임"}


def test_pipeline_cr_uses_rewritten_query_for_search_only(retriever):
    pipe = Pipeline(retriever.cfg, retriever=retriever, llm=FakeLLM(),
                    rewriter=FakeRewriter("스트림원 HDR MaxFALL limit nit"))
    rec = pipe.run("스트림원 HDR 맥스폴 상한?", "CR", question_id="X")
    assert rec["query_used"] == "스트림원 HDR MaxFALL limit nit"
    assert rec["question"] == "스트림원 HDR 맥스폴 상한?"
    assert "reranked" in rec["retrieval"] and rec["status"] == "ok_answer"

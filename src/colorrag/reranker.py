"""Cross-encoder reranker: (질의, 청크)를 함께 읽고 관련도를 다시 매긴다.

RRF 결합 점수는 순위만 보고 매긴 값이라 질의와 청크의 실제 관련도를 보지 않는다.
reranker는 질의와 청크 본문을 한 입력으로 넣어 관련도를 다시 계산한다.
"""
from __future__ import annotations

from functools import lru_cache


def _device() -> str:
    try:
        import torch
        if torch.backends.mps.is_available():
            return "mps"
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "cpu"


@lru_cache(maxsize=2)
def _load(model_name: str, max_length: int):
    from sentence_transformers import CrossEncoder
    return CrossEncoder(model_name, max_length=max_length, device=_device())


class CrossEncoderReranker:
    def __init__(self, model_name: str, max_length: int = 512, batch_size: int = 8):
        self.model_name = model_name
        self.max_length = max_length
        self.batch_size = batch_size

    def info(self) -> dict:
        import sentence_transformers
        return {"model": self.model_name, "max_length": self.max_length, "device": _device(),
                "sentence_transformers": sentence_transformers.__version__}

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        model = _load(self.model_name, self.max_length)
        scores = model.predict([(query, p) for p in passages], batch_size=self.batch_size,
                               show_progress_bar=False)
        return [float(s) for s in scores]

"""쿼리 리라이트: 한국어 구어체·약칭 질문을 검색에 맞는 질의로 바꾼다.

왜 필요한가: 공개 규격 문서(Prime, Paramount, ITU)는 영어인데 질문은 한국어 약칭이다
("돌비비전", "리걸 레인지", "캘"). BM25는 언어가 다르면 거의 못 찾는다.

지키는 조건
- 리라이터 입력은 원질문뿐이다. 평가 정답·허용 근거·검색 결과를 넣지 않는다.
- 원질문과 변환 질의를 모두 기록한다.
- 고객사·플랫폼 이름이 빠지면 다시 붙인다(의도 보존). 붙인 사실을 flags에 남긴다.
- 호출 오류·timeout·빈 결과면 원질문으로 검색한다(fallback).
- 생성(답변) 단계에는 항상 원질문을 쓴다.
"""
from __future__ import annotations

import re
import time
from typing import Any

from pydantic import BaseModel, Field

from .common import sha256_text

REWRITE_PROMPT = """너는 컬러 후반작업 문서 검색용 질의 변환기다. 사용자의 질문에 답하지 말고, 검색 질의만 만든다.

규칙:
1. 원래 질문의 한국어 핵심어를 유지하고, 같은 뜻의 영어 정식 용어를 덧붙인다.
   예: 돌비비전 → Dolby Vision, 리걸 레인지 → legal range, 피크 휘도 → peak luminance, 캘 → calibration
2. 고객사·플랫폼·용도 이름(예: 스트림원, KBN, 블루프레임, Netflix, Prime Video, Paramount, 웹, TV 광고, 극장)은 반드시 그대로 남긴다.
3. 질문에 없는 수치·규격 값·결론을 추가하지 않는다. 답을 추측하지 않는다.
4. 한 줄로, 50단어 이내로 쓴다."""


class RewriteOut(BaseModel):
    query: str = Field(description="검색용 질의 (한국어 핵심어 + 영어 정식 용어)")


# 의도 보존 점검용: 원질문에 나오면 변환 질의에도 있어야 하는 이름 (별칭 → 표준명)
ENTITY_ALIASES = {
    "스트림원": ["스트림원", "streamone"],
    "KBN": ["kbn"],
    "블루프레임": ["블루프레임", "blueframe"],
    "루멘포스트": ["루멘포스트", "lumenpost"],
    "Netflix": ["넷플릭스", "netflix"],
    "Prime Video": ["프라임", "아마존", "prime", "amazon"],
    "Paramount": ["파라마운트", "paramount"],
}


def prompt_version() -> str:
    return "rw-" + sha256_text(REWRITE_PROMPT + str(RewriteOut.model_json_schema()))[:10]


def entities_in(text: str) -> set[str]:
    t = text.lower()
    return {name for name, aliases in ENTITY_ALIASES.items() if any(a in t for a in aliases)}


def make_rewriter(rcfg: dict):
    from langchain_openai import ChatOpenAI
    kw: dict[str, Any] = {"model": rcfg["model"], "max_tokens": rcfg.get("max_output_tokens", 300),
                          "timeout": rcfg.get("timeout_s", 15), "max_retries": 0}
    if rcfg.get("reasoning_effort"):
        kw["reasoning_effort"] = rcfg["reasoning_effort"]
    return ChatOpenAI(**kw).with_structured_output(RewriteOut, method="json_schema")


def rewrite(question: str, rcfg: dict, llm: Any = None) -> dict:
    rec: dict[str, Any] = {"original": question, "rewrite_prompt_version": prompt_version(), "flags": []}
    t = time.perf_counter()
    try:
        out = (llm or make_rewriter(rcfg)).invoke([("system", REWRITE_PROMPT), ("human", question)])
        q = re.sub(r"\s+", " ", (out.query if out else "") or "").strip()
    except Exception as e:
        rec.update(status="fallback_error", error=f"{type(e).__name__}: {e}", query=question,
                   rewrite_ms=_ms(t))
        rec["flags"].append("fallback_original")
        return rec
    rec["rewrite_ms"] = _ms(t)
    rec["raw_query"] = q
    if not q:
        rec.update(status="fallback_empty", query=question)
        rec["flags"].append("fallback_original")
        return rec

    missing = entities_in(question) - entities_in(q)
    if missing:  # 고객사·플랫폼이 빠지면 검색 대상이 바뀌므로 다시 붙인다
        q = q + " " + " ".join(sorted(missing))
        rec["flags"].append("entity_restored:" + ",".join(sorted(missing)))
    rec.update(status="ok", query=q)
    return rec


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)

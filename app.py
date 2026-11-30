"""Streamlit 실행 화면: 질문 → 답변·근거·단계별 검색 순위·오류 확인.

실행: streamlit run app.py
기록: results/adhoc/YYYYMMDD.jsonl (평가 기록과 분리)
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402
from dotenv import load_dotenv  # noqa: E402

from colorrag.pipeline import Pipeline  # noqa: E402

load_dotenv(ROOT / ".env")
st.set_page_config(page_title="컬러 납품 규격 Knowledge Agent", layout="wide")

STATUS_LABEL = {
    "ok_answer": ("답변", "green"),
    "ok_insufficient": ("근거 부족 안내", "orange"),
    "generation_error": ("생성 오류", "red"),
    "parse_error": ("응답 형식 오류", "red"),
    "retrieval_error": ("검색 오류", "red"),
}
CONFIG_HELP = {
    "A": "Vector만",
    "B": "BM25 + Vector (RRF)",
    "C": "B + reranker",
    "CR": "C + 쿼리 리라이트",
}
EXAMPLES = [
    "스트림원 HDR 마스터의 MaxFALL 상한은 얼마야?",
    "블루프레임 TV 광고용은 감마 몇으로 그레이딩해?",
    "넷플릭스에 Dolby Vision CM v4로 납품하면 XML 버전은 뭘 써야 해?",
    "KBN UHD 채널에 HDR10으로 납품하면 MaxFALL 상한은 얼마야?",
]


@st.cache_resource(show_spinner="색인·모델 불러오는 중…")
def get_pipeline() -> Pipeline:
    return Pipeline()


def log(rec: dict) -> None:
    out = ROOT / "results" / "adhoc" / f"{datetime.now():%Y%m%d}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a", encoding="utf-8") as f:
        f.write(json.dumps({**rec, "tags": {"kind": "ui"}}, ensure_ascii=False) + "\n")


def stage_table(rows: list[dict], cols: list[str]) -> pd.DataFrame:
    return pd.DataFrame([{c: r.get(c) for c in cols} for r in rows])


# ------------------------------------------------------------------ 화면
st.title("🎨 컬러 납품 규격·QC Knowledge Agent")
st.caption("가상 스튜디오 루멘포스트 사내 문서 + 공개 납품 규격 문서 기반. 문서에 근거가 없으면 답하지 않습니다.")

with st.sidebar:
    config = st.radio("검색 구성", list(CONFIG_HELP), index=2,
                      format_func=lambda c: f"{c} — {CONFIG_HELP[c]}")
    compare = st.checkbox("A/B/C/CR 모두 실행해 비교")
    st.divider()
    st.markdown("**예시 질문**")
    for ex in EXAMPLES:
        if st.button(ex, use_container_width=True):
            st.session_state["q"] = ex

q = st.text_input("질문", key="q", placeholder="예: 스트림원 SDR 마스터 코덱이랑 비트심도?")
if st.button("실행", type="primary", disabled=not q):
    try:
        pipe = get_pipeline()
    except Exception as e:
        st.error(f"파이프라인을 불러오지 못했습니다: {type(e).__name__}: {e}\n\n"
                 "build_chunks.py / build_index.py를 먼저 실행했는지, .env에 키가 있는지 확인하세요.")
        st.stop()

    configs = list(CONFIG_HELP) if compare else [config]
    cols = st.columns(len(configs))
    for col, cfg in zip(cols, configs):
        with col:
            with st.spinner(f"{cfg} 실행 중…"):
                rec = pipe.run(q, cfg, tags={"kind": "ui"})
            log(rec)
            label, color = STATUS_LABEL.get(rec["status"], (rec["status"], "gray"))
            st.subheader(f"{cfg} · :{color}[{label}]")
            st.caption(f"전체 {rec.get('total_ms')} ms")

            if rec.get("error") or rec.get("generation", {}).get("error"):
                st.error(rec.get("error") or rec["generation"]["error"])
            if rec.get("rewrite"):
                rw = rec["rewrite"]
                st.info(f"**리라이트** ({rw['status']}, {rw.get('rewrite_ms')} ms)\n\n{rw['query']}"
                        + (f"\n\nflags: {rw['flags']}" if rw["flags"] else ""))

            st.markdown(rec.get("answer") or "_답변 없음_")
            flags = rec.get("generation", {}).get("flags")
            if flags:
                st.warning(f"flags: {flags}")

            st.markdown("**근거**")
            if not rec.get("citations"):
                st.caption("인용 없음")
            for c in rec.get("citations", []):
                loc = c["location"]
                where = " > ".join(loc.get("heading_path", [])) or f"p.{loc.get('page')}"
                link = f" · [원문]({c['url']})" if c.get("url") else ""
                st.markdown(f"- `{c['chunk_id']}` **{c['doc_title']}** · {where}{link}\n\n  > {loc.get('excerpt', '')}…")

            r = rec.get("retrieval", {})
            with st.expander("단계별 검색 결과"):
                if "vector" in r:
                    st.markdown("Vector (cosine distance, 작을수록 관련)")
                    st.dataframe(stage_table(r["vector"][:10], ["rank", "chunk_id", "cosine_distance"]), hide_index=True)
                if "bm25" in r:
                    st.markdown("BM25 (score, 클수록 관련)")
                    st.dataframe(stage_table(r["bm25"][:10], ["rank", "chunk_id", "bm25_score"]), hide_index=True)
                if "fused" in r:
                    st.markdown("RRF 결합")
                    st.dataframe(stage_table(r["fused"][:10], ["fused_rank", "chunk_id", "rrf_score", "bm25_rank", "vector_rank"]), hide_index=True)
                if "reranked" in r:
                    st.markdown("재정렬 (rerank 전 순위 → 후 순위)")
                    st.dataframe(stage_table(r["reranked"][:10], ["rerank_rank", "fused_rank", "chunk_id", "rerank_score"]), hide_index=True)
                st.json(r.get("timings_ms", {}))
            with st.expander("원본 기록 (JSON)"):
                st.json(rec)

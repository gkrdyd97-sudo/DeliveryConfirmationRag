"""생성 모델 1건, 임베딩 1건을 호출해 모델명·응답·오류를 기록한다 (프로젝트 시작 전 점검).

사용법:
    python scripts/smoke_test.py
결과:
    results/smoke_test.json
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from colorrag.common import load_config  # noqa: E402


def run(name, fn):
    t = time.time()
    try:
        out = fn()
        return {"name": name, "status": "ok", "latency_s": round(time.time() - t, 3), **out}
    except Exception as e:
        return {"name": name, "status": "error", "latency_s": round(time.time() - t, 3),
                "error": f"{type(e).__name__}: {e}"}


def main() -> int:
    load_dotenv(ROOT / ".env")
    cfg = load_config()
    from langchain_openai import ChatOpenAI, OpenAIEmbeddings

    g = cfg["generation"]
    prompt = "한 문장으로 답해: Rec.709 SDR 레퍼런스 모니터의 감마 표준 이름은?"

    def chat_with(**extra):
        def _call():
            llm = ChatOpenAI(model=g["model"], reasoning_effort=g.get("reasoning_effort"),
                             max_tokens=g["max_output_tokens"], **extra)
            r = llm.invoke(prompt)
            usage = r.response_metadata.get("token_usage") or {}
            return {"requested_model": g["model"], "reasoning_effort": g.get("reasoning_effort"),
                    "extra_params": extra, "response_model": r.response_metadata.get("model_name"),
                    "finish_reason": r.response_metadata.get("finish_reason"),
                    "output": r.content, "usage": usage}
        return _call

    chat = chat_with()
    chat_temp0 = chat_with(temperature=0)   # 추론 모델이 temperature를 받는지 확인용

    def embed():
        v = OpenAIEmbeddings(model=cfg["embedding"]["model"]).embed_query("HDR 마스터링 모니터 피크 휘도")
        return {"requested_model": cfg["embedding"]["model"], "dim": len(v)}

    results = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "python": sys.version.split()[0],
               "calls": [run("chat", chat), run("embedding", embed),
                         run("probe_chat_temperature0", chat_temp0)]}
    # probe는 실패해도 괜찮다 (temperature 지원 여부만 기록). 필수 호출 2건만 성공 여부를 따진다.
    required = [c for c in results["calls"] if not c["name"].startswith("probe_")]
    out = ROOT / "results" / "smoke_test.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(c["status"] == "ok" for c in required) else 1


if __name__ == "__main__":
    sys.exit(main())

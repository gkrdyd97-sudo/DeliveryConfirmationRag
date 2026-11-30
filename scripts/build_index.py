"""chunks.jsonl로 BM25 색인과 Chroma 벡터 색인을 만든다.

사용법:
    python scripts/build_index.py            # BM25 + Vector (OPENAI_API_KEY 필요)
    python scripts/build_index.py --bm25-only
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from colorrag.index import build_all  # noqa: E402

if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    info = build_all(vector="--bm25-only" not in sys.argv)
    print(json.dumps(info, ensure_ascii=False, indent=2))

"""가상 문서 + 수집한 공개 문서를 정제·청킹해 chunks.jsonl을 만든다.

사용법:
    python scripts/build_chunks.py

결과:
    data/processed/chunks.jsonl   청크 본문 포함 (git 제외: 공개 문서 원문이 들어감)
    data/chunk_manifest.json      청크 ID·위치·해시만 (git 포함: 근거 매핑·재현 확인용)
"""
from __future__ import annotations

import collections
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from colorrag.chunking import chunk_doc, load_public_markdown, load_public_pdf, load_virtual_doc  # noqa: E402
from colorrag.common import load_config, p, sha256_text, write_jsonl  # noqa: E402


def main() -> int:
    cfg = load_config()
    ck = cfg["chunking"]
    docs = [load_virtual_doc(f) for f in sorted(p(cfg["paths"]["virtual_dir"]).glob("V*.md"))]

    manifest_path = p(cfg["paths"]["public_manifest"])
    fetched = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    raw_dir = p(cfg["paths"]["public_raw_dir"])
    for doc_id, src in cfg["sources"].items():
        if not src.get("enabled"):
            continue
        m = fetched.get(doc_id, {})
        version = f"fetched:{m.get('fetched_at', '?')}|sha:{m.get('content_sha256', '?')[:12]}"
        md, pdf = raw_dir / f"{doc_id}.md", raw_dir / f"{doc_id}.pdf"
        if md.exists():
            docs.append(load_public_markdown(doc_id, md, src, version))
        elif pdf.exists():
            docs.append(load_public_pdf(doc_id, pdf, src, version))
        else:
            print(f"[skip] {doc_id}: 수집본 없음 → scripts/fetch_sources.py {doc_id} 먼저 실행")

    chunks = []
    for d in docs:
        chunks.extend(chunk_doc(d, ck["chunk_size"], ck["chunk_overlap"], ck["add_heading_prefix"]))

    ids = [c.chunk_id for c in chunks]
    dup = [i for i, n in collections.Counter(ids).items() if n > 1]
    if dup:
        print(f"[error] 중복 청크 ID: {dup[:5]}")
        return 1

    write_jsonl(p(cfg["paths"]["chunks"]), [c.to_dict() for c in chunks])
    manifest = {
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "chunking": ck,
        "docs": {d.doc_id: {"title": d.title, "version": d.version, "source": d.source,
                            "text_sha256": sha256_text(d.text)} for d in docs},
        "chunks": [{"chunk_id": c.chunk_id, "doc_id": c.doc_id, "section_id": c.section_id,
                    "clauses": c.clauses, "location": c.location, "chars": len(c.text),
                    "text_sha256": sha256_text(c.text)} for c in chunks],
    }
    out = ROOT / "data" / "chunk_manifest.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    per_doc = collections.Counter(c.doc_id for c in chunks)
    lens = sorted(len(c.text) for c in chunks)
    print(f"문서 {len(docs)}개, 청크 {len(chunks)}개  (길이 중앙값 {lens[len(lens)//2]}자, 최대 {lens[-1]}자)")
    print("문서별:", dict(sorted(per_doc.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())

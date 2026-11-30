"""공개 문서(P01~P07)를 다시 수집한다.

사용법:
    python scripts/fetch_sources.py            # config에서 enabled인 문서 전부
    python scripts/fetch_sources.py P01 P03    # 지정한 문서만

결과:
    data/public/raw/{doc_id}.md      HTML 문서를 마크다운으로 정리한 본문
    data/public/raw/{doc_id}.pdf     PDF 원본
    data/public/manifest.json        수집 시각, URL, 본문 해시, 상태

원문은 재배포 제한이 있을 수 있어 git에 올리지 않는다 (.gitignore).
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import requests  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402
from markdownify import markdownify  # noqa: E402

from colorrag.common import load_config, p, sha256_text  # noqa: E402

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) colorrag-research/0.1"
DROP_TAGS = ["script", "style", "nav", "header", "footer", "noscript", "svg", "form", "button"]


def html_to_markdown(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    root = soup.find("main") or soup.find("article") or soup.body or soup
    for t in root.find_all(DROP_TAGS):
        t.decompose()
    md = markdownify(str(root), heading_style="ATX", strip=["a", "img"])
    return clean_markdown(md)


def clean_markdown(md: str) -> str:
    lines = []
    for line in md.splitlines():
        s = line.rstrip()
        if s.strip() in {"#", "¶"}:  # 앵커 기호만 있는 줄 제거
            continue
        s = re.sub(r"\s*#\s*$", "", s) if s.startswith("#") else s
        lines.append(s)
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def fetch_html(url: str) -> str:
    r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"
    return html_to_markdown(r.text)


TOGGLE_TO_HEADING_JS = """() => {
  const ts = [...document.querySelectorAll('main [aria-expanded]')];
  const depth = e => { let d = 0; while (e) { d++; e = e.parentElement; } return d; };
  const levels = [...new Set(ts.map(depth))].sort((a, b) => a - b);
  ts.forEach(t => {
    const text = (t.innerText || '').replace(/#/g, '').trim();
    if (!text) return;
    const h = document.createElement('h' + Math.min(2 + levels.indexOf(depth(t)), 6));
    h.textContent = text;
    t.replaceWith(h);
  });
  return ts.length;
}"""


def fetch_html_js(url: str) -> str:
    """JS로 렌더링되고 본문이 접이식 섹션인 페이지(Netflix Knowledge Hub)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(locale="ko-KR", user_agent=UA)
        page.goto(url, wait_until="networkidle", timeout=60_000)
        page.wait_for_selector("main", timeout=30_000)
        # 접힌 섹션을 여러 번 펼친다 (섹션 안에 하위 섹션이 있음)
        for _ in range(5):
            n = page.evaluate(
                """() => { const els=[...document.querySelectorAll('main [aria-expanded="false"]')];
                           els.forEach(e=>e.click()); return els.length; }"""
            )
            page.wait_for_timeout(1500)
            if n == 0:
                break
        # 접이식 섹션 제목은 h 태그가 아니라 버튼이라 마크다운 변환 때 제목 정보가 사라진다.
        # 펼친 뒤 제목 요소를 <h2>/<h3>…로 바꿔 청크의 절 경로(heading_path)가 남게 한다.
        # 중첩 깊이는 DOM 조상 수로 판단: 얕은 것부터 h2, h3, …
        n_heads = page.evaluate(TOGGLE_TO_HEADING_JS)
        print(f"       {n_heads}개 접이식 제목을 절 제목으로 변환")
        html = page.inner_html("main")
        browser.close()
    return html_to_markdown(f"<main>{html}</main>")


def fetch_pdf(url: str, out: Path) -> str:
    r = requests.get(url, headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    if not r.content.startswith(b"%PDF"):
        raise ValueError("PDF가 아닌 응답입니다. URL을 확인하세요.")
    out.write_bytes(r.content)
    import pymupdf

    with pymupdf.open(out) as doc:
        return "\n".join(page.get_text() for page in doc)


def main(only: list[str]) -> int:
    cfg = load_config()
    raw_dir = p(cfg["paths"]["public_raw_dir"])
    raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = p(cfg["paths"]["public_manifest"])
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}

    failed, attempted = 0, 0
    print(f"대상: {only or '전체(enabled)'}")
    for doc_id, src in cfg["sources"].items():
        if only and doc_id not in only:
            continue
        if not src.get("enabled") or src["kind"] == "markdown":
            print(f"[skip] {doc_id}: enabled={src.get('enabled')} kind={src['kind']}")
            continue
        attempted += 1
        started = time.time()
        entry = {"doc_id": doc_id, "title": src["title"], "url": src["url"], "kind": src["kind"],
                 "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            if src["kind"] == "html":
                text = fetch_html(src["url"])
                (raw_dir / f"{doc_id}.md").write_text(text, encoding="utf-8")
            elif src["kind"] == "html_js":
                text = fetch_html_js(src["url"])
                (raw_dir / f"{doc_id}.md").write_text(text, encoding="utf-8")
            elif src["kind"] == "pdf":
                text = fetch_pdf(src["url"], raw_dir / f"{doc_id}.pdf")
            else:
                raise ValueError(f"알 수 없는 kind: {src['kind']}")
            entry.update(status="ok", chars=len(text), content_sha256=sha256_text(text))
            print(f"[ok]   {doc_id} {len(text):>7,}자  {time.time()-started:.1f}s")
        except Exception as e:  # 수집 실패도 기록에 남긴다
            failed += 1
            entry.update(status="error", error=f"{type(e).__name__}: {e}")
            print(f"[fail] {doc_id} {entry['error']}")
        manifest[doc_id] = entry

    if attempted == 0:
        print("[warn] 수집을 시도한 문서가 없습니다. 인자(doc_id)와 config.yaml의 sources.enabled를 확인하세요.")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"manifest → {manifest_path.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

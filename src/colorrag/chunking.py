"""문서 정제와 청킹.

- 마크다운 문서(가상 문서, 수집한 HTML)는 제목(#) 단위로 절을 나눈 뒤, 절이 길면 다시 나눈다.
- PDF는 페이지 단위로 나눈 뒤, 페이지가 길면 다시 나눈다.
- 모든 청크는 안정적인 ID `{doc_id}#{section_id}-{seq:03d}`와 원문 위치를 가진다.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml
from langchain_text_splitters import RecursiveCharacterTextSplitter

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
NUMBERED_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)*)\.?\s")
CLAUSE_RE = re.compile(r"^(\d+\.\d+)\s", re.M)
TABLE_SEP_RE = re.compile(r"^\|\s*:?-{3,}")


@dataclass
class Doc:
    doc_id: str
    title: str
    source: str          # "virtual" | "public"
    url: str | None
    lang: str
    version: str | None
    text: str            # 정제된 본문 (마크다운) 또는 PDF 페이지 텍스트를 \f로 이은 것
    kind: str            # "markdown" | "pdf"
    pages: list[str] = field(default_factory=list)


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    doc_title: str
    source: str
    url: str | None
    lang: str
    doc_version: str | None
    section_id: str
    heading_path: list[str]
    clauses: list[str]
    location: dict
    text: str      # 원문 조각 (인용·근거 표시에 사용)
    content: str   # 검색·임베딩에 쓰는 텍스트 (제목 경로 접두어 포함)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- 정제

def clean_markdown_body(body: str) -> str:
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)      # 작성자 주석 제거
    lines = [ln for ln in body.splitlines() if not ln.startswith("> ※")]  # 가상 문서 안내문 제거
    text = "\n".join(lines)
    text = text.replace("**", "")                             # 강조 표시 제거 (BM25 토큰 방해)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def load_virtual_doc(path: Path) -> Doc:
    raw = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, flags=re.S)
    meta, body = (yaml.safe_load(m.group(1)), m.group(2)) if m else ({}, raw)
    return Doc(
        doc_id=meta.get("doc_id", path.stem[:3]),
        title=meta.get("title", path.stem),
        source="virtual",
        url=None,
        lang="ko",
        version=str(meta.get("version")) if meta.get("version") is not None else None,
        text=clean_markdown_body(body),
        kind="markdown",
    )


def load_public_markdown(doc_id: str, path: Path, src: dict, version: str | None) -> Doc:
    return Doc(doc_id=doc_id, title=src["title"], source="public", url=src["url"],
               lang=src.get("lang", "en"), version=version,
               text=clean_markdown_body(path.read_text(encoding="utf-8")), kind="markdown")


def load_public_pdf(doc_id: str, path: Path, src: dict, version: str | None) -> Doc:
    import pymupdf

    with pymupdf.open(path) as pdf:
        pages = [re.sub(r"[ \t]+\n", "\n", pg.get_text()).strip() for pg in pdf]
    return Doc(doc_id=doc_id, title=src["title"], source="public", url=src["url"],
               lang=src.get("lang", "en"), version=version, text="\f".join(pages),
               kind="pdf", pages=pages)


# ---------------------------------------------------------------- 절 나누기

def split_sections(text: str) -> list[dict]:
    """마크다운을 제목 기준으로 나눈다. 각 절: section_id, heading_path, body, start."""
    sections: list[dict] = []
    path: list[tuple[int, str]] = []
    cur = {"heading_path": [], "lines": [], "start": 0, "num": None}
    offset = 0
    auto = 0

    def flush():
        body = "\n".join(cur["lines"]).strip()
        if body:
            sections.append({**cur, "body": body})

    for line in text.splitlines(keepends=True):
        m = HEADING_RE.match(line.rstrip("\n"))
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            path = [(lv, t) for lv, t in path if lv < level] + [(level, title)]
            num = NUMBERED_HEADING_RE.match(title)
            cur = {"heading_path": [t for _, t in path], "lines": [], "start": offset + len(line),
                   "num": num.group(1) if num else None}
        else:
            cur["lines"].append(line.rstrip("\n"))
        offset += len(line)
    flush()

    used: set[str] = set()
    for s in sections:
        if s["num"]:
            sid = s["num"]
        else:
            auto += 1
            sid = f"s{auto:02d}"
        while sid in used:            # 같은 번호가 두 번 나오면 구분
            sid += "b"
        used.add(sid)
        s["section_id"] = sid
    return sections


# ---------------------------------------------------------------- 청크 만들기

def _table_header(body: str) -> str | None:
    lines = body.splitlines()
    for i in range(len(lines) - 1):
        if lines[i].startswith("|") and TABLE_SEP_RE.match(lines[i + 1]):
            return lines[i] + "\n" + lines[i + 1]
    return None


def _pieces(body: str, splitter: RecursiveCharacterTextSplitter, size: int) -> list[tuple[str, str]]:
    """(원문 조각, 표시용 조각) 목록. 표가 잘리면 표시용 조각에 머리행을 다시 붙인다."""
    if len(body) <= size:
        return [(body, body)]
    header = _table_header(body)
    out = []
    for pc in splitter.split_text(body):
        shown = pc
        if header and pc.lstrip().startswith("|") and header.splitlines()[0] not in pc:
            shown = header + "\n" + pc
        out.append((pc, shown))
    return out


def chunk_doc(doc: Doc, chunk_size: int, overlap: int, heading_prefix: bool = True) -> list[Chunk]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size, chunk_overlap=overlap,
        separators=["\n\n", "\n", ". ", "다. ", " ", ""], keep_separator="end",
    )
    chunks: list[Chunk] = []

    if doc.kind == "pdf":
        units = [{"section_id": f"p{i+1}", "heading_path": [f"p.{i+1}"], "body": pg, "page": i + 1}
                 for i, pg in enumerate(doc.pages) if pg.strip()]
    else:
        units = split_sections(doc.text)

    for u in units:
        cursor = 0  # 같은 문장이 반복돼도 앞에서부터 차례로 위치를 찾는다
        for seq, (raw, piece) in enumerate(_pieces(u["body"], splitter, chunk_size), start=1):
            raw, piece = raw.strip(), piece.strip()
            if not piece:
                continue
            rel = u["body"].find(raw[:40], cursor)
            if rel >= 0:
                cursor = rel + 1
            if doc.kind == "pdf":
                loc = {"page": u["page"]}
            else:
                loc = {"section_id": u["section_id"], "heading_path": u["heading_path"],
                       "char_start": u["start"] + max(rel, 0)}
            loc["excerpt"] = re.sub(r"\s+", " ", raw)[:80]
            hp = [h for h in u["heading_path"] if h != doc.title]
            prefix = f"[{doc.title}" + (f" > {' > '.join(hp)}" if hp else "") + "]\n"
            chunks.append(Chunk(
                chunk_id=f"{doc.doc_id}#{u['section_id']}-{seq:03d}",
                doc_id=doc.doc_id, doc_title=doc.title, source=doc.source, url=doc.url,
                lang=doc.lang, doc_version=doc.version, section_id=u["section_id"],
                heading_path=u["heading_path"], clauses=CLAUSE_RE.findall(piece),
                location=loc, text=piece, content=(prefix + piece) if heading_prefix else piece,
            ))
    return chunks

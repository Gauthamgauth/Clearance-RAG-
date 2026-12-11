"""
Chunk handbook + private docs -> data/processed/chunks.jsonl

- Cleans markdown (links -> text, images/HTML/shortcodes removed)
- Splits on headings (#, ##, ###), never inside ``` code blocks
- Packs paragraphs up to MAX_TOKENS, with OVERLAP_TOKENS between pieces of one section
- Merges tiny sections into the previous chunk
- Each chunk: chunk_id, doc_id, chunk_index, title, heading, section, url, source,
  allowed_roles, text, embed_text, tokens, content_hash

Usage (from project root):
  pip install tiktoken
  python ingest/chunk_docs.py
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import tiktoken

MAX_TOKENS = 500
OVERLAP_TOKENS = 60
MIN_TOKENS = 60          # smaller sections are merged into the previous chunk

ENC = tiktoken.get_encoding("cl100k_base")   # tokenizer used by text-embedding-3-*

INPUTS = [Path("data/processed/handbook.jsonl"), Path("data/processed/private.jsonl")]
OUT = Path("data/processed/chunks.jsonl")

# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
REF_LINK_RE = re.compile(r"\[([^\]]+)\]\[[^\]]*\]")
SHORTCODE_RE = re.compile(r"\{\{[<%].*?[%>]\}\}", re.DOTALL)
HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
BLANKS_RE = re.compile(r"\n{3,}")
HEADING_RE = re.compile(r"^(#{1,3})\s+(.*\S)\s*$")


def clean(text: str) -> str:
    text = IMAGE_RE.sub("", text)
    text = LINK_RE.sub(r"\1", text)
    text = REF_LINK_RE.sub(r"\1", text)
    text = SHORTCODE_RE.sub("", text)
    text = HTML_TAG_RE.sub("", text)
    text = BLANKS_RE.sub("\n\n", text)
    return text.strip()


def n_tokens(text: str) -> int:
    return len(ENC.encode(text))


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------
def split_sections(text: str, title: str) -> list[tuple[str, str]]:
    """Return [(heading_path, section_text)]. Ignores '#' lines inside code blocks."""
    sections, buf = [], []
    path = {1: "", 2: "", 3: ""}
    current = title
    in_code = False

    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
        m = None if in_code else HEADING_RE.match(line)
        if m:
            if "\n".join(buf).strip():
                sections.append((current, "\n".join(buf).strip()))
            buf = []
            level, name = len(m.group(1)), m.group(2).strip("# ").strip()
            path[level] = name
            for deeper in range(level + 1, 4):
                path[deeper] = ""
            parts = [p for p in (path[1], path[2], path[3]) if p and p != title]
            current = " > ".join(parts) if parts else title
        else:
            buf.append(line)

    if "\n".join(buf).strip():
        sections.append((current, "\n".join(buf).strip()))
    return sections


def split_long(text: str) -> list[str]:
    """Pack paragraphs into <= MAX_TOKENS pieces with token overlap."""
    if n_tokens(text) <= MAX_TOKENS:
        return [text]

    # break oversized paragraphs into token windows first
    paras = []
    for p in text.split("\n\n"):
        toks = ENC.encode(p)
        if len(toks) <= MAX_TOKENS:
            paras.append(p)
        else:
            step = MAX_TOKENS - OVERLAP_TOKENS
            paras += [ENC.decode(toks[i:i + MAX_TOKENS]) for i in range(0, len(toks), step)]

    pieces, cur = [], ""
    for p in paras:
        candidate = f"{cur}\n\n{p}" if cur else p
        if n_tokens(candidate) <= MAX_TOKENS:
            cur = candidate
        else:
            if cur:
                pieces.append(cur)
                tail = ENC.decode(ENC.encode(cur)[-OVERLAP_TOKENS:])
                cur = f"{tail}\n\n{p}"
                if n_tokens(cur) > MAX_TOKENS:      # overlap would overflow -> drop it
                    cur = p
            else:
                cur = p
    if cur:
        pieces.append(cur)
    return pieces


def chunk_doc(doc: dict) -> list[dict]:
    title = doc["title"]
    text = clean(doc["text"])

    # 1) heading sections -> 2) long ones split -> list of (heading, text)
    raw = []
    for heading, body in split_sections(text, title):
        for piece in split_long(body):
            raw.append([heading, piece])

    # 3) merge tiny pieces into the previous one (if it still fits)
    merged = []
    for heading, piece in raw:
        if merged and n_tokens(piece) < MIN_TOKENS \
                and n_tokens(merged[-1][1]) + n_tokens(piece) <= MAX_TOKENS:
            merged[-1][1] += f"\n\n{heading}\n{piece}"
        else:
            merged.append([heading, piece])

    # 4) build records
    doc_key = hashlib.sha1(doc["doc_id"].encode()).hexdigest()[:16]
    roles = sorted(doc["allowed_roles"])
    chunks = []
    for i, (heading, piece) in enumerate(merged):
        # embed_text carries context so the vector knows what the chunk is about
        embed_text = f"{title}\n{heading}\n\n{piece}" if heading != title else f"{title}\n\n{piece}"
        chunks.append({
            "chunk_id": f"{doc_key}-{i:04d}",       # Azure Search key: letters, digits, - _ =
            "doc_id": doc["doc_id"],
            "chunk_index": i,
            "title": title,
            "heading": heading,
            "section": doc["section"],
            "url": doc["url"],
            "source": doc["source"],
            "allowed_roles": roles,
            "text": piece,
            "embed_text": embed_text,
            "tokens": n_tokens(embed_text),
            # changes if text OR permissions change -> triggers re-index
            "content_hash": hashlib.sha256(
                (embed_text + "|" + ",".join(roles)).encode("utf-8")).hexdigest(),
        })
    return chunks


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    all_chunks = []
    for path in INPUTS:
        for line in path.open(encoding="utf-8"):
            all_chunks += chunk_doc(json.loads(line))

    with out.open("w", encoding="utf-8") as f:
        for c in all_chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    # ---- report ----
    toks = sorted(c["tokens"] for c in all_chunks)
    pct = lambda p: toks[int(len(toks) * p) - 1]
    print(f"\nWrote {len(all_chunks)} chunks -> {out}")
    print(f"tokens  p50={pct(0.5)}  p95={pct(0.95)}  max={toks[-1]}  total={sum(toks):,}")
    print(f"est. embedding cost (text-embedding-3-small @ $0.02/1M): ${sum(toks)/1e6*0.02:.2f}")

    print("\nchunks per source:", dict(Counter(c["source"] for c in all_chunks)))
    per_role = Counter(r for c in all_chunks for r in c["allowed_roles"])
    print("chunks visible per role:", dict(per_role))
    print("duplicate chunk_ids:", len(all_chunks) - len({c["chunk_id"] for c in all_chunks}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    main(Path(ap.parse_args().out))
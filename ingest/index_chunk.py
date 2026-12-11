"""
Incremental indexer: chunks.jsonl -> embeddings cache -> vector store.

- Compares content_hash per chunk_id with what's already in the store
  -> upserts new/changed, deletes removed, skips unchanged.
- Embeddings cached by content_hash in data/processed/embeddings.npz,
  so re-indexing or migrating to Azure never pays for the same embedding twice.

Usage (from project root):
  pip install chromadb numpy openai python-dotenv
  python -m ingest.index_chunks --dry-run     # show what would change
  python -m ingest.index_chunks               # do it
"""
import argparse
import json
from pathlib import Path

import numpy as np

from core.embeddings import embed_query, embed_texts
from core.vector_store import get_store

CHUNKS = Path("data/processed/chunks.jsonl")
CACHE = Path("data/processed/embeddings.npz")
EMBED_BATCH = 256
UPSERT_BATCH = 500


def load_cache() -> dict[str, np.ndarray]:
    if not CACHE.exists():
        return {}
    data = np.load(CACHE)
    return dict(zip(data["hashes"].tolist(), data["vectors"]))


def save_cache(cache: dict, keep: set[str] | None = None) -> None:
    items = [(h, v) for h, v in cache.items() if keep is None or h in keep]
    if not items:
        return
    np.savez(CACHE, hashes=np.array([h for h, _ in items]),
             vectors=np.array([v for _, v in items], dtype=np.float32))


def main(dry_run: bool) -> None:
    chunks = [json.loads(l) for l in CHUNKS.open(encoding="utf-8")]
    current = {c["chunk_id"]: c for c in chunks}
    store = get_store()
    existing = store.get_hashes()

    to_upsert = [c for cid, c in current.items() if existing.get(cid) != c["content_hash"]]
    to_delete = [cid for cid in existing if cid not in current]
    unchanged = len(current) - len(to_upsert)
    print(f"chunks: {len(current)} | in store: {len(existing)}")
    print(f"upsert: {len(to_upsert)} | delete: {len(to_delete)} | unchanged: {unchanged}")
    if dry_run:
        return

    # 1) embed only hashes we've never embedded
    cache = load_cache()
    by_hash = {c["content_hash"]: c["embed_text"] for c in to_upsert}
    missing = [h for h in by_hash if h not in cache]
    print(f"embedding {len(missing)} new texts ({len(by_hash) - len(missing)} from cache)")
    for i in range(0, len(missing), EMBED_BATCH):
        batch = missing[i:i + EMBED_BATCH]
        for h, v in zip(batch, embed_texts([by_hash[h] for h in batch])):
            cache[h] = np.asarray(v, dtype=np.float32)
        done = min(i + EMBED_BATCH, len(missing))
        print(f"  embedded {done}/{len(missing)}")
        if (i // EMBED_BATCH) % 10 == 9:
            save_cache(cache)          # checkpoint: a crash won't lose paid work

    # 2) upsert + delete
    for i in range(0, len(to_upsert), UPSERT_BATCH):
        batch = to_upsert[i:i + UPSERT_BATCH]
        store.upsert(batch, [cache[c["content_hash"]].tolist() for c in batch])
        print(f"  upserted {min(i + UPSERT_BATCH, len(to_upsert))}/{len(to_upsert)}")
    for i in range(0, len(to_delete), UPSERT_BATCH):
        store.delete(to_delete[i:i + UPSERT_BATCH])
    save_cache(cache, keep={c["content_hash"] for c in chunks})   # prune stale vectors
    print(f"\nstore now holds {store.count()} chunks")

    # 3) smoke test: same question, two roles
    q = "What is the salary band for an L4 engineer?"
    qv = embed_query(q)
    for roles in (["employee"], ["hr"]):
        print(f"\n[{','.join(roles)}] {q}")
        for h in store.search(qv, roles, k=3):
            print(f"  {h['score']:.3f}  {h['title'][:60]:<60}  roles={h['allowed_roles']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    main(ap.parse_args().dry_run)
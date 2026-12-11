"""
Vector store interface + Chroma implementation.
Every search REQUIRES roles. There is no code path without a role filter.
"""
import os
from abc import ABC, abstractmethod

ALL_ROLES = ("employee", "manager", "hr", "engineering")


def validate_roles(roles) -> list[str]:
    roles = sorted({r.strip().lower() for r in (roles or [])})
    if not roles:
        raise PermissionError("No roles given: refusing to search.")
    unknown = [r for r in roles if r not in ALL_ROLES]
    if unknown:
        raise ValueError(f"Unknown roles: {unknown}")
    return roles


class VectorStore(ABC):
    @abstractmethod
    def get_hashes(self) -> dict[str, str]: ...          # chunk_id -> content_hash
    @abstractmethod
    def upsert(self, chunks: list[dict], vectors: list[list[float]]) -> None: ...
    @abstractmethod
    def delete(self, ids: list[str]) -> None: ...
    @abstractmethod
    def search(self, query_vector: list[float], roles: list[str], k: int = 5,
               contains: str | None = None) -> list[dict]: ...
    @abstractmethod
    def count(self) -> int: ...


class ChromaStore(VectorStore):
    def __init__(self, path: str = "data/chroma", name: str = "clearance"):
        import chromadb
        # OpenAI embeddings are unit-length, so the default L2 distance ranks
        # exactly like cosine similarity: no extra config needed.
        self.col = chromadb.PersistentClient(path=path).get_or_create_collection(name)

    def get_hashes(self) -> dict[str, str]:
        res = self.col.get(include=["metadatas"])
        return {i: m["content_hash"] for i, m in zip(res["ids"], res["metadatas"])}

    @staticmethod
    def _metadata(c: dict) -> dict:
        md = {
            "doc_id": c["doc_id"], "chunk_index": c["chunk_index"],
            "title": c["title"], "heading": c["heading"], "section": c["section"],
            "url": c["url"], "source": c["source"], "content_hash": c["content_hash"],
            "allowed_roles": ",".join(c["allowed_roles"]),   # for display
        }
        for r in c["allowed_roles"]:                         # for filtering
            md[f"role_{r}"] = True
        return md

    def upsert(self, chunks, vectors):
        self.col.upsert(
            ids=[c["chunk_id"] for c in chunks],
            embeddings=vectors,
            documents=[c["text"] for c in chunks],
            metadatas=[self._metadata(c) for c in chunks],
        )

    def delete(self, ids):
        if ids:
            self.col.delete(ids=ids)

    def search(self, query_vector, roles, k=5, contains=None):
        roles = validate_roles(roles)
        clauses = [{f"role_{r}": True} for r in roles]
        where = clauses[0] if len(clauses) == 1 else {"$or": clauses}
        kwargs = {"where_document": {"$contains": contains}} if contains else {}

        res = self.col.query(query_embeddings=[query_vector], n_results=k, where=where,
                             include=["documents", "metadatas", "distances"], **kwargs)
        hits = []
        for cid, doc, md, dist in zip(res["ids"][0], res["documents"][0],
                                      res["metadatas"][0], res["distances"][0]):
            allowed = md["allowed_roles"].split(",")
            # defence in depth: never return a chunk the caller can't see
            if not set(allowed) & set(roles):
                raise RuntimeError(f"Permission filter failure on {cid}")
            hits.append({"chunk_id": cid, "text": doc, "score": 1 - dist / 2,  # L2² -> cosine
                         **{k_: md[k_] for k_ in ("doc_id", "title", "heading", "section", "url", "source")},
                         "allowed_roles": allowed})
        return hits

    def count(self):
        return self.col.count()


def get_store() -> VectorStore:
    kind = os.getenv("VECTOR_STORE", "chroma")
    if kind == "chroma":
        return ChromaStore()
    if kind == "azure":
        raise NotImplementedError("AzureSearchStore comes later")
    raise ValueError(f"Unknown VECTOR_STORE={kind}")
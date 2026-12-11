"""Embedding helper. Today: OpenAI. Later: swap to AzureOpenAI here only."""
import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
_client = OpenAI(max_retries=5)  # retries 429/5xx with backoff


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed one batch (keep batches <= ~256 texts)."""
    resp = _client.embeddings.create(model=EMBED_MODEL, input=texts)
    return [d.embedding for d in resp.data]


def embed_query(text: str) -> list[float]:
    return embed_texts([text])[0]
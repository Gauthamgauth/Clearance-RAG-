"""Chat-model helper. Today: OpenAI. Later: swap to AzureOpenAI here only."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from core.tracing import ENABLED as TRACING, TracedOpenAI as OpenAI

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

CHAT_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
_client = OpenAI(max_retries=5)


def chat_json(system: str, user: str, temperature: float = 0.0,
              name: str | None = None) -> tuple[dict, dict]:
    extra = {"name": name} if TRACING and name else {}      # names the generation in Langfuse
    resp = _client.chat.completions.create(
        model=CHAT_MODEL, temperature=temperature, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        **extra)
    try:
        data = json.loads(resp.choices[0].message.content or "{}")
    except json.JSONDecodeError:
        data = {}
    usage = {"prompt_tokens": resp.usage.prompt_tokens,
             "completion_tokens": resp.usage.completion_tokens}
    return data, usage

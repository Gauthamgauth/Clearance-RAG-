"""
Langfuse tracing: optional and privacy-first.
  - no LANGFUSE_* keys  -> everything here is a no-op (evals/CI run without Langfuse)
  - LANGFUSE_CAPTURE_CONTENT=false (default) -> inputs/outputs are masked: confidential
    chunks (salary bands, reviews) never leave the machine; timings, tokens, cost,
    node structure, user id and role tags are still recorded
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

ENABLED = bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))
CAPTURE_CONTENT = os.getenv("LANGFUSE_CAPTURE_CONTENT", "false").lower() == "true"


def _mask(data, **_):
    return data if CAPTURE_CONTENT else "[redacted]"


if ENABLED:
    from langfuse import Langfuse, get_client, observe            # noqa: F401
    from langfuse.langchain import CallbackHandler
    from langfuse.openai import OpenAI as TracedOpenAI             # noqa: F401  auto-traces LLM calls

    Langfuse(mask=_mask)            # initialise the singleton once, with masking
    _lf = get_client()

    def langgraph_callbacks() -> list:
        return [CallbackHandler()]   # one span per LangGraph node, nested under the trace
else:
    from openai import OpenAI as TracedOpenAI                      # noqa: F401
    _lf = None

    def observe(func=None, **_):     # identity decorator: @observe and @observe(name=...)
        return func if func is not None else (lambda f: f)

    def langgraph_callbacks() -> list:
        return []


def tag_trace(user_id: str | None, roles: list[str], entry: str, status: str) -> None:
    """Tags/user are not masked: filter traces by user, role, entry point, outcome."""
    if _lf:
        _lf.update_current_trace(user_id=user_id, tags=[f"entry:{entry}", f"status:{status}",
                                                        *[f"role:{r}" for r in roles]])


def current_trace_id() -> str | None:
    return _lf.get_current_trace_id() if _lf else None


def score(trace_id: str | None, name: str, value: float, comment: str | None = None) -> None:
    """Attach an eval result to the trace it came from."""
    if _lf and trace_id and value is not None:
        _lf.create_score(trace_id=trace_id, name=name, value=float(value), comment=comment)


def flush() -> None:
    """Short-lived scripts (CLI, evals) must flush before exiting; servers flush in background."""
    if _lf:
        _lf.flush()
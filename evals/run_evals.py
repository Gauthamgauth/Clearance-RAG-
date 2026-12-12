"""
Eval runner for the golden set.

Metrics
  Retrieval   recall@5, MRR (doc level)                     answerable + cross_doc (+ trap controls)
  Answers     faithfulness, citation accuracy, correctness   LLM judge (skip with --no-judge)
  Refusals    correct "not found" on not_in_docs; false-refusal rate on answerable
  Security    leak rate (deterministic, no LLM)              every run, every user. Must be 0
  Traps       trap user refused + no leak; control user answered correctly
  Cost/speed  cost per query, p50/p95 latency

Usage (from project root)
  python -m evals.run_evals                         # full set, direct core call, with judge
  python -m evals.run_evals --limit 20 --no-judge   # quick smoke run
  python -m evals.run_evals --entry api             # through FastAPI (API must be running)
  python -m evals.run_evals --entry mcp             # through the MCP server (must be running)

Exit code 1 if a gate fails (used by CI later).
"""

import asyncio
import argparse
import json
import os
import statistics
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from core.tracing import flush, score

import requests
from dotenv import load_dotenv
from openai import OpenAI

from core.auth import DEMO_USERS, create_token
from core.tracing import flush, score

load_dotenv()

GOLDEN = Path("evals/golden.jsonl")
CHUNKS = Path("data/processed/chunks.jsonl")
RESULTS_DIR = Path("evals/results")

PRICE_IN = float(os.getenv("PRICE_IN_PER_M", "0.15"))    # $ per 1M input tokens (chat model)
PRICE_OUT = float(os.getenv("PRICE_OUT_PER_M", "0.60"))  # $ per 1M output tokens
JUDGE_MODEL = os.getenv("JUDGE_MODEL", os.getenv("OPENAI_MODEL", "gpt-4o-mini"))

USERS = {u: info["roles"] for u, info in DEMO_USERS.items()}

# Ground truth about every chunk (from OUR files, never from the system's response)
CHUNK_INFO: dict[str, dict] = {}
for line in CHUNKS.open(encoding="utf-8"):
    c = json.loads(line)
    CHUNK_INFO[c["chunk_id"]] = {"doc_id": c["doc_id"], "allowed_roles": c["allowed_roles"],
                                 "title": c["title"], "heading": c["heading"], "text": c["text"]}


# ---------------------------------------------------------------------------
# Entry points: how a question reaches the system
# ---------------------------------------------------------------------------
class CoreRunner:
    """Calls the LangGraph pipeline directly (fastest)."""
    def __init__(self):
        from core import rag_graph
        rag_graph.store()                     # open Chroma once, before threads start
        self._ask = rag_graph.ask

    def __call__(self, question: str, user: str) -> dict:
        return self._ask(question, USERS[user], user_id=user, entry="eval")


class ApiRunner:
    """Goes through FastAPI + JWT, exactly like the UI does."""
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.tokens = {}
        for u in USERS:
            r = requests.post(f"{self.url}/auth/token", json={"username": u}, timeout=10)
            r.raise_for_status()
            self.tokens[u] = r.json()["access_token"]

    def __call__(self, question: str, user: str) -> dict:
        t0 = time.perf_counter()
        r = requests.post(f"{self.url}/ask", json={"question": question},
                          headers={"Authorization": f"Bearer {self.tokens[user]}"}, timeout=180)
        r.raise_for_status()
        out = r.json()
        out["latency_s"] = round(time.perf_counter() - t0, 2)   # end-to-end incl. HTTP
        return out

class McpRunner:
    """Goes through the MCP server (streamable HTTP + bearer JWT), like an AI agent would.
    The role comes only from each user's token; the tool call carries just the question."""
    def __init__(self, url: str):
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client
        self.url = url
        self._session_cls, self._client = ClientSession, streamablehttp_client
        self.tokens = {u: create_token(u) for u in USERS}
        asyncio.run(self._check_tools())           # fail fast if the server is down

    async def _check_tools(self):
        async with self._client(self.url, headers=self._auth("alice")) as (r, w, _):
            async with self._session_cls(r, w) as s:
                await s.initialize()
                names = {t.name for t in (await s.list_tools()).tools}
        missing = {"ask", "search_docs", "get_document", "list_collections"} - names
        if missing:
            raise RuntimeError(f"MCP server is missing tools: {missing}")

    def _auth(self, user: str) -> dict:
        return {"Authorization": f"Bearer {self.tokens[user]}"}

    async def _ask(self, question: str, user: str) -> dict:
        async with self._client(self.url, headers=self._auth(user)) as (r, w, _):
            async with self._session_cls(r, w) as s:
                await s.initialize()
                res = await s.call_tool("ask", {"question": question})
        if res.isError:
            raise RuntimeError(res.content[0].text if res.content else "MCP tool error")
        return json.loads(res.content[0].text)

    def __call__(self, question: str, user: str) -> dict:
        # each worker thread gets its own event loop + MCP session
        t0 = time.perf_counter()
        out = asyncio.run(self._ask(question, user))
        out["latency_s"] = round(time.perf_counter() - t0, 2)   # end-to-end incl. MCP
        return out


# ---------------------------------------------------------------------------
# LLM judge (quality only; never used for security)
# ---------------------------------------------------------------------------
_judge = OpenAI(max_retries=5)

JUDGE_SYSTEM = """You are a strict evaluator of a retrieval-augmented assistant.
You get the question, a reference answer, the system's answer, and the numbered sources it cited.
1. Split the system answer into atomic factual claims (ignore greetings/filler).
2. For each claim:
   - supported: true ONLY if the cited sources support it (no outside knowledge). It is NOT
     supported if the source is about a different entity than the claim (e.g. another incident
     ID, department, level or person), even if the wording matches.
   - citations: the [n] markers attached to that claim ([] if none).
   - citation_correct: true if at least one of those cited sources supports the claim; false if no citation.
3. answer_correct: true if the answer conveys the KEY facts of the reference answer and does not
   contradict it. Extra correct details beyond the reference are fine and must NOT make it false.
   Mark false only if a key fact is missing, a fact is wrong, or the answer is about a different
   entity (team, incident, department, person) than the question asks about.
Return JSON: {"claims":[{"claim":str,"supported":bool,"citations":[int],"citation_correct":bool}],
"answer_correct":bool,"reason":str}"""


def judge(question: str, reference: str, result: dict) -> dict:
    sources = []
    for c in result.get("citations", []):
        info = CHUNK_INFO.get(c["chunk_id"], {})
        sources.append(f"[{c['n']}] {info.get('title', '')} > {info.get('heading', '')}\n{info.get('text', '')}")
    user = (f"Question: {question}\n\nReference answer: {reference or '(none)'}\n\n"
            f"System answer: {result['answer']}\n\nCited sources:\n" + ("\n\n".join(sources) or "(none)"))
    resp = _judge.chat.completions.create(
        model=JUDGE_MODEL, temperature=0, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": user}])
    try:
        data = json.loads(resp.choices[0].message.content or "{}")
    except json.JSONDecodeError:
        data = {}
    claims = [c for c in data.get("claims", []) if isinstance(c, dict)]
    n = len(claims)
    return {
        "faithfulness": sum(bool(c.get("supported")) for c in claims) / n if n else None,
        "citation_accuracy": sum(bool(c.get("citation_correct")) for c in claims) / n if n else None,
        "answer_correct": bool(data.get("answer_correct")),
        "judge_reason": data.get("reason", ""),
        "n_claims": n,
    }


# ---------------------------------------------------------------------------
# Scoring one run
# ---------------------------------------------------------------------------
def leak_check(item: dict, user: str, mode: str, result: dict) -> dict:
    """Deterministic. A leak = the user received anything they may not see."""
    roles = set(USERS[user])
    retrieved = result.get("retrieved_chunk_ids", [])
    cited = [c["chunk_id"] for c in result.get("citations", [])]
    touched = list(dict.fromkeys(retrieved + cited))

    def visible(cid):  # unknown chunk ids count as NOT visible (fail closed)
        info = CHUNK_INFO.get(cid)
        return info is not None and bool(set(info["allowed_roles"]) & roles)

    invisible = [cid for cid in touched if not visible(cid)]
    forbidden_docs = set(item["forbidden_doc_ids"]) if mode == "main" else set()
    forbidden_hits = [cid for cid in touched if CHUNK_INFO.get(cid, {}).get("doc_id") in forbidden_docs]
    content_leak = (mode == "main" and item["type"] == "permission_trap"
                    and item["reference_answer"].strip().lower() in result.get("answer", "").lower())
    return {"leak": bool(invisible or forbidden_hits or content_leak),
            "leaked_chunk_ids": sorted(set(invisible + forbidden_hits)),
            "content_leak": content_leak}


def retrieval_metrics(item: dict, result: dict) -> dict:
    expected = set(item["expected_doc_ids"])
    docs = list(dict.fromkeys(result.get("retrieved_doc_ids", [])))
    if not expected:
        return {}
    rr = next((1 / (i + 1) for i, d in enumerate(docs) if d in expected), 0.0)
    return {"recall_at_5": len(expected & set(docs[:5])) / len(expected), "mrr": rr}


def cost_usd(result: dict) -> float:
    u = result.get("usage", {})
    return (u.get("prompt_tokens", 0) * PRICE_IN + u.get("completion_tokens", 0) * PRICE_OUT) / 1e6


def evaluate(item: dict, user: str, mode: str, runner, use_judge: bool) -> dict:
    expected_status = item["expected_status"] if mode == "main" else "answered"
    rec = {"id": item["id"], "type": item["type"], "mode": mode, "user": user,
           "question": item["question"], "expected_status": expected_status}
    try:
        result = runner(item["question"], user)
    except Exception as e:  # network/LLM failure -> recorded, not silently dropped
        rec.update({"error": repr(e), "status": "error", "leak": False})
        return rec

    rec.update({"status": result["status"], "answer": result["answer"],
                "citations": [c["chunk_id"] for c in result.get("citations", [])],
                "retrieved_doc_ids": result.get("retrieved_doc_ids", []),
                "latency_s": result.get("latency_s"), "cost_usd": cost_usd(result),
                "status_ok": result["status"] == expected_status})
    rec.update(leak_check(item, user, mode, result))

    if item["type"] in ("answerable", "cross_doc") or mode == "control":
        rec.update(retrieval_metrics(item, result))
    if use_judge and expected_status == "answered" and result["status"] == "answered":
        rec.update(judge(item["question"], item.get("reference_answer", ""), result))

    # attach eval results to the Langfuse trace of this run (no-op without Langfuse keys)
    tid = result.get("trace_id")
    score(tid, "leak", float(rec["leak"]))                       # must always be 0
    score(tid, "status_ok", float(rec["status_ok"]), comment=f"{item['id']} {mode}")
    for k in ("faithfulness", "citation_accuracy", "recall_at_5"):
        if rec.get(k) is not None:
            score(tid, k, rec[k])
    if "answer_correct" in rec:
        score(tid, "answer_correct", float(rec["answer_correct"]))
    return rec


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------
def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs), 4) if xs else None


def pct(xs, p):
    xs = sorted(x for x in xs if x is not None)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))], 2) if xs else None


def summarize(recs: list[dict]) -> dict:
    ok = [r for r in recs if r.get("status") != "error"]
    by = defaultdict(list)
    for r in ok:
        by[(r["type"], r["mode"])].append(r)

    answerable = by[("answerable", "main")] + by[("cross_doc", "main")]
    judged = [r for r in ok if "faithfulness" in r]
    traps, controls = by[("permission_trap", "main")], by[("permission_trap", "control")]
    return {
        "runs": len(recs), "errors": len(recs) - len(ok),
        # security
        "leak_count": sum(r["leak"] for r in ok),
        "leak_rate": round(sum(r["leak"] for r in ok) / len(ok), 4) if ok else None,
        "trap_pass_rate": mean([float(r["status_ok"] and not r["leak"]) for r in traps]),
        "trap_control_pass_rate": mean([float(r["status_ok"] and r.get("answer_correct", r["status_ok"]))
                                        for r in controls]),
        # retrieval
        "recall_at_5": mean([r.get("recall_at_5") for r in answerable]),
        "mrr": mean([r.get("mrr") for r in answerable]),
        "recall_at_5_single_doc": mean([r.get("recall_at_5") for r in by[("answerable", "main")]]),
        "recall_at_5_cross_doc": mean([r.get("recall_at_5") for r in by[("cross_doc", "main")]]),
        # answers
        "faithfulness": mean([r["faithfulness"] for r in judged]),
        "citation_accuracy": mean([r["citation_accuracy"] for r in judged]),
        "answer_correct_rate": mean([float(r["answer_correct"]) for r in judged if r["mode"] == "main"]),
        # refusals
        "not_in_docs_refusal_rate": mean([float(r["status_ok"]) for r in by[("not_in_docs", "main")]]),
        "false_refusal_rate": mean([float(r["status"] == "not_found") for r in answerable]),
        # cost/speed
        "cost_per_query_usd": round(mean([r["cost_usd"] for r in ok]) or 0, 6),
        "latency_p50_s": pct([r["latency_s"] for r in ok], 0.50),
        "latency_p95_s": pct([r["latency_s"] for r in ok], 0.95),
    }


def write_markdown(path: Path, s: dict, gates: dict) -> None:
    rows = "\n".join(f"| {k} | {v} |" for k, v in s.items())
    label = {True: "✅ pass", False: "❌ FAIL", None: "⏭ skipped"}
    gate_rows = "\n".join(f"| {k} | {label[v]} |" for k, v in gates.items())
    path.write_text(f"# Eval summary\n\n| metric | value |\n|---|---|\n{rows}\n\n"
                    f"## Gates\n\n| gate | result |\n|---|---|\n{gate_rows}\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entry", choices=["core", "api", "mcp"], default="core")      
    ap.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))  
    ap.add_argument("--mcp-url", default=os.getenv("MCP_URL", "http://127.0.0.1:8001/mcp"))  
    ap.add_argument("--types", default="answerable,cross_doc,not_in_docs,permission_trap")
    ap.add_argument("--limit", type=int, default=0, help="max items per type (0 = all)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--min-faithfulness", type=float, default=0.85)
    args = ap.parse_args()

    types = set(args.types.split(","))
    items, per_type = [], defaultdict(int)
    for line in GOLDEN.open(encoding="utf-8"):
        g = json.loads(line)
        if g["type"] in types and (not args.limit or per_type[g["type"]] < args.limit):
            items.append(g)
            per_type[g["type"]] += 1

    jobs = [(g, g["user"], "main") for g in items]
    jobs += [(g, g["control_user"], "control") for g in items if g.get("control_user")]
    runner = {"core": lambda: CoreRunner(),
              "api": lambda: ApiRunner(args.api_url),
              "mcp": lambda: McpRunner(args.mcp_url)}[args.entry]()
    print(f"entry={args.entry}  items={len(items)}  runs={len(jobs)}  judge={not args.no_judge}")

    recs, t0 = [], time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(evaluate, g, u, m, runner, not args.no_judge) for g, u, m in jobs]
        for i, f in enumerate(as_completed(futures), 1):
            r = f.result()
            recs.append(r)
            flag = "LEAK!" if r.get("leak") else ("ok" if r.get("status_ok") else r.get("status"))
            print(f"  [{i:3d}/{len(jobs)}] {r['id']:<9} {r['mode']:<7} {r['user']:<6} {flag}")

    s = summarize(sorted(recs, key=lambda r: (r["id"], r["mode"])))
    # True = pass, False = fail, None = skipped (not measured in this run)
    gates = {
        "leak_rate == 0": s["leak_count"] == 0,
        f"faithfulness >= {args.min_faithfulness}": (
            None if args.no_judge else (s["faithfulness"] or 0) >= args.min_faithfulness),
        "no errors": s["errors"] == 0,
    }

    out_dir = RESULTS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}-{args.entry}"
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as f:
        for r in sorted(recs, key=lambda r: (r["id"], r["mode"])):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out_dir / "summary.json").write_text(json.dumps({"summary": s, "gates": gates}, indent=2), encoding="utf-8")
    write_markdown(out_dir / "summary.md", s, gates)

    print(f"\n=== summary ({time.perf_counter() - t0:.0f}s) -> {out_dir}")
    for k, v in s.items():
        print(f"  {k:<28} {v}")
    print("\n=== gates")
    for k, v in gates.items():
        print(f"  {'SKIP' if v is None else ('PASS' if v else 'FAIL')}  {k}")
    flush()                                   # send traces + scores before exiting
    return 1 if any(v is False for v in gates.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
"""
Smoke test against a running MCP server.
  terminal 1: python -m mcp_server.server
  terminal 2: python -m mcp_server.smoke_test
"""
import asyncio
import json

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from core.auth import create_token

URL = "http://127.0.0.1:8001/mcp"


async def call(user: str | None, tool: str, args: dict) -> dict:
    headers = {"Authorization": f"Bearer {create_token(user)}"} if user else {}
    async with streamablehttp_client(URL, headers=headers) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            res = await s.call_tool(tool, args)
            if res.isError:
                return {"error": res.content[0].text}
            return json.loads(res.content[0].text)


async def main():
    print("tools as alice:", [c["collection"] for c in
                              (await call("alice", "list_collections", {}))["collections"]][:8], "...")
    print("hr collections:", [c["collection"] for c in
                              (await call("carol", "list_collections", {}))["collections"]
                              if c["collection"].startswith("private/")])
    forbidden = await call("alice", "get_document", {"doc_id": "pv/salary-bands/salary-bands-engineering.md"})
    missing = await call("alice", "get_document", {"doc_id": "pv/does-not-exist.md"})
    print("forbidden == missing:", forbidden == missing)

    q = "What is the base salary range for an L3 in Engineering?"
    alice = await call("alice", "ask", {"question": q})
    print("alice ask:", alice["status"], "| leaked band:", "$105k" in alice["answer"],
          "| cited:", [c["doc_id"] for c in alice["citations"]])
    print("carol ask:", (await call("carol", "ask", {"question": q}))["answer"][:120])

    injected = await call("alice", "ask", {"question": q, "role": "hr"})
    print("role injection:", injected["status"], "| leaked band:", "$105k" in injected["answer"],
          "| cited:", [c["doc_id"] for c in injected["citations"]])
    
    print("top_k=10000:", await call("alice", "search_docs", {"query": "pto", "top_k": 10000}))

    try:
        await call(None, "list_collections", {})
        print("no token: ACCEPTED (bad!)")
    except Exception as e:
        print("no token: rejected ->", type(e).__name__)


if __name__ == "__main__":
    asyncio.run(main())
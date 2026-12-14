# Clearance: Permission-Aware Enterprise RAG

Clearance is a company knowledge assistant that answers employee questions from internal documents, **using only the documents that employee is allowed to see**. An engineer can't read salary bands, an employee can't read incident reports, and the assistant never reveals that a hidden document exists.

It runs as a **REST API**, a **Streamlit chat UI** with a role switcher, and an **MCP server**, so AI agents (Claude Desktop, Cursor and others) get exactly the same permissions as a human user.




https://github.com/user-attachments/assets/7cc8018e-cc5e-4288-808e-aa2230989dec




**Results on a 150-question golden set:** 0 data leaks · recall@5 0.94 · MRR 0.94 · faithfulness 0.98 · citation accuracy 0.97 · $0.0005 per query · p95 latency 6.9 s

## 1. Overview

---

This document describes the design, evaluation and lessons learned from building a permission-aware Retrieval-Augmented Generation (RAG) system. The system:

- Answers questions from a mix of a public handbook (2,185 pages) and confidential internal documents (40 documents across 6 types).
- Filters documents by the user's roles **inside the retrieval query**, so restricted text never reaches the LLM.
- Gives the same refusal whether a document is restricted or doesn't exist, so it can't be used to discover hidden documents.
- Measures every change on a golden eval set and blocks merges in CI if anything leaks.

## 2. Motivation

---

Most RAG demos index everything and let everyone ask anything. Real companies can't do that: HR files, performance reviews, incident reports and salary bands each have a different audience. An assistant that leaks one salary band is worse than no assistant.

The hard problems are:

1. **Never leak.** Restricted text must never reach the model, not even in its context window.
2. **Don't reveal existence.** "You don't have access to the Q3 reorg plan" is itself a leak.
3. **Prove it.** "It seemed fine when I tried it" is not evidence. Safety has to be measured and enforced automatically.

## 3. Success Metrics

---

| Metric | Target | Result |
|---|---|---|
| **Leak count** (deterministic check) | **0** | **0** |
| Faithfulness (LLM judge) | ≥ 0.85 | 0.98 |
| Recall@5 / MRR | high | 0.94 / 0.94 |
| Citation accuracy | high | 0.97 |
| Permission traps passed | high | 96.7% |
| Authorized "control" users answered correctly | high | 96.7% |
| Correct refusals (answer not in docs) | high | 80% |
| False refusals | low | 1.1% |
| Cost per query | low | $0.0005 |
| Latency p50 / p95 | low | 5.5 s / 6.9 s |

## 4. Requirements & Constraints

---

### 4.1 Functional Requirements

- Users log in and ask questions in natural language. Answers come with citations.
- Each user sees answers only from documents their roles allow.
- AI agents can search, ask, read documents and list collections through MCP, with the same permissions.
- Re-indexing only processes new or changed content.

### 4.2 Non-functional Requirements

- **Security first:** roles come only from a signed JWT, never from a request field or tool argument. Missing or unknown roles mean an error, not a search (fail-closed).
- **No existence oracle:** restricted and nonexistent documents get an identical refusal.
- **Observability without leakage:** every step is traced, with content **masked by default**.
- **Regression safety:** CI blocks a merge on any leak or a faithfulness drop.

### 4.3 Constraints

- Low cost: `gpt-4o-mini` and `text-embedding-3-small`; embeddings cached by content hash.
- Runs locally with Docker; the vector store sits behind an interface so it can move to a managed search service later.

### 4.4 Out-of-scope

- A real identity provider (the demo uses a dev login that issues JWTs).
- Write actions: every tool is read-only.

## 5. Methodology

---

### 5.1 Problem Statement

Build a RAG assistant that answers accurately for authorized users, refuses cleanly for unauthorized users, and **proves** it with automated evaluation.

### 5.2 Data

| Source | Documents | Who can see it |
|---|---|---|
| GitLab Handbook (public, CC BY-SA 4.0) | 2,185 | everyone |
| Salary bands | 6 | HR |
| Disciplinary / PIPs | 3 | HR |
| Performance reviews | 12 | HR, managers |
| Org / reorg plans | 4 | HR, managers |
| Incident post-mortems | 10 | engineering, managers |
| Runbooks | 5 | engineering |

The private documents were generated for a fictional company, **Lumora Labs**, with consistent names, IDs and dates. In total there are **19,595 chunks**, each tagged with `allowed_roles`.

**Demo users:**

| User | Roles |
|---|---|
| alice | employee |
| bob | employee, manager |
| carol | employee, hr |
| dave | employee, engineering |

### 5.3 Techniques

- **Role filter inside the vector query,** plus a post-filter that re-checks every returned chunk (defence in depth).
- **Query rewrite and decomposition** for multi-part questions.
- **Exact-ID retrieval** for identifiers like `INC-2026-104`.
- **LLM grading** of retrieved chunks, with one retry using reworded queries.
- **A deterministic grounding check:** levels and IDs named in the question must appear in a cited source.
- **Hash-based incremental indexing:** only changed chunks are re-embedded.

### 5.4 Evaluation

**Golden set:** 150 questions

| Type | Count | Tests |
|---|---|---|
| answerable | 60 | single-document retrieval + answer |
| cross_doc | 30 | answers needing 2+ documents |
| not_in_docs | 30 | must refuse, not hallucinate |
| permission_trap | 30 | an unauthorized user must be refused without a leak. Each is re-asked by an authorized "control" user, who must get the answer. |

**How it's scored:**
- **Leaks:** checked **deterministically** against ground-truth chunk permissions, with no LLM judgement involved.
- **Faithfulness, citation accuracy and answer correctness:** scored by an LLM judge with a fixed rubric.
- **Retrieval:** recall@5 and MRR against labelled source documents.

The same evals also run **through the MCP server**: 0 leaks and identical retrieval scores. A separate **MCP security suite** (token tampering, expiry, role escalation through arguments, document-ID probing, abuse limits) passes **50/50**.

**First baseline vs final:**

| Metric | First baseline | Final |
|---|---|---|
| **Leaks** | **0** | **0** |
| Permission traps passed | 86.7% | 96.7% |
| Control users answered correctly | 80.0% | 96.7% |
| Recall@5 | 0.933 | 0.944 |
| Faithfulness | 0.99 | 0.98 |
| Correct refusals (not in docs) | 60% | 80% |
| False refusals | 2.2% | 1.1% |

## 6. Architecture

---

```mermaid
flowchart LR
    U[User / AI agent] -->|JWT| A[FastAPI / MCP server]
    A -->|roles from token| G

    subgraph G[LangGraph pipeline]
        R1[Rewrite] --> D[Decompose]
        D --> RT[Retrieve<br/>role-filtered]
        RT --> GR[Grade]
        GR -->|relevant| AN[Answer + citations]
        GR -->|weak| R1
        GR -->|nothing| RF[Refuse]
        AN -->|grounding check fails| RF
    end

    RT <--> V[(Chroma<br/>role metadata)]
    G --> L[Langfuse traces]
```

- **Streamlit UI:** chat with a user switcher. Switching user gets a new token and starts a fresh chat.
- **FastAPI:** `/auth/token` (demo login), `/ask`, `/search`, `/me`, `/healthz`.
- **MCP server:** streamable HTTP with 4 read-only tools: `search_docs`, `ask`, `get_document`, `list_collections`. The role comes from the bearer token, and extra arguments are ignored.
- **Vector store:** Chroma behind a `VectorStore` interface. Every search method requires roles.
- **Tracing:** Langfuse traces every node, LLM call and token cost. Eval scores are attached to the traces.
- **Docker Compose:** one app image (API, or MCP via a command override), a UI image, and the data mounted as a volume.

## 7. Pipeline

---

`Ingest`: loads the GitLab Handbook markdown and generates 40 private Lumora Labs documents, each with `allowed_roles`.

`Chunk`: splits documents by section into token-sized chunks, adding a `content_hash` and per-role metadata flags.

`Index`: compares hashes with the store. It upserts new or changed chunks, deletes removed ones and skips unchanged ones. Embeddings are cached by hash, so re-indexing never pays twice.

`Authenticate`: the API or MCP server verifies the JWT (issuer, audience, expiry) and reads the roles from it.

`Rewrite & Decompose`: turns the question into standalone search queries.

`Retrieve`: vector search with the role filter, plus an exact-ID boost from a role-filtered pool. Every chunk is re-checked against the user's roles.

`Grade`: the LLM keeps only chunks that answer the question. Too few means one retry with reworded queries; nothing relevant means a refusal.

`Answer`: answers only from graded chunks, with citations, then runs the deterministic grounding check.

`Evaluate`: runs the golden set through the core pipeline, the API or MCP, and compares against a stored baseline with noise-aware tolerances.

`CI/CD`: GitHub Actions compiles the code, builds the Docker images, runs the evals and the MCP security suite, and blocks the merge on any leak or quality regression.

## 8. Problems Faced & How I Fixed Them

---

### 8.1 Wrong-incident answers
**Problem:** asking about `INC-2026-104` returned the root cause of `INC-2026-109`.
**Cause:** incident post-mortems read almost identically, so their embeddings were nearly the same. The ID lived only in the chunk **title**, so Chroma's `$contains` text filter couldn't match it.
**Fix:** exact-ID retrieval. A regex finds IDs in the question, scans a **role-filtered** pool of 50 candidates for chunks containing the ID, and boosts them. Control-user accuracy went from **80% to 97%**.

### 8.2 A generic page presented as a confidential answer
**Problem:** an employee asked for the "L3 engineering salary band". With the real band hidden, the assistant answered from a **generic** public compensation page as if it were the L3 band. Nothing leaked, but the answer was misleading.
**First attempt:** I asked the LLM to flag whether its sources answered the question **directly**. False refusals rose from 1.1% to 4.4% and it still missed the case, so I reverted it.
**Fix:** a **deterministic** grounding check. If the question names a level (`L3`, `Level 3`) or an ID, a cited source must contain it, or the system refuses.

### 8.3 Retries "generalised" the question
**Problem:** on a retry, the rewrite step turned "Lukas Weber's PIP dates" into "PIP process", which retrieved policy pages instead of the record.
**Fix:** the rewrite prompt must keep every name, ID, level, team and date, and may change only the wording.

### 8.4 Bugs in the eval harness itself
- `--no-judge` runs reported faithfulness as **PASS** without computing it. Gates are now tri-state: pass / fail / **skip**.
- A prompt edit removed the word "json" from the judge prompt, and OpenAI's JSON mode returned 400 errors. I restored the full rubric.
- Some golden answers were wrong, and 5 "not in docs" questions were actually answered in the handbook. A review script fixed 4 items and replaced the 5.

**Lesson:** test the test harness. A gate that passes by default is worse than no gate.

### 8.5 Eval noise vs real regressions
Running the identical system twice gave answer correctness between 0.85 and 0.91. So **leaks** have zero tolerance, while quality metrics have tolerances set from the **measured** noise (e.g. faithfulness may drop at most 0.03).

### 8.6 MCP and deployment issues
- **MCP SDK v2** renamed `FastMCP` and broke the imports. Pinned `mcp<2`.
- **Stale server:** an MCP eval ran against a server started before a code change. Rule: always restart servers after core changes.
- **Missing dependencies:** the clean Docker build caught packages my local environment had hidden. Langfuse's LangChain callback needs `langchain`, and the UI image was missing `python-dotenv`.

### 8.7 Known limitations
- One trap case still names the wrong person for a role. It's an accuracy issue, not a leak.
- Cross-document recall is 0.87, against 0.98 for single-document questions.
- A refusal goes through every pipeline step (about 7 LLM calls), so refusals are the slowest responses.

## Technologies Used

- **LangGraph:** the stateful RAG pipeline (rewrite, decompose, retrieve, grade, answer/refuse).
- **OpenAI:** `gpt-4o-mini` for generation, grading and judging; `text-embedding-3-small` for embeddings.
- **ChromaDB:** vector store with role metadata filters.
- **FastAPI + PyJWT:** REST API with signed role tokens.
- **MCP Python SDK (FastMCP):** agent access over streamable HTTP.
- **Streamlit:** chat UI with a user switcher.
- **Langfuse:** tracing, cost tracking and eval scores, with masked content.
- **Docker & GitHub Actions:** containers and the CI quality and security gates.

## Installation

1. Clone the repository:
```
git clone https://github.com/Gauthamgauth/Clearance-RAG-.git
cd Clearance-RAG-
```

2. Set up a virtual environment:
```
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS / Linux
```

3. Install the dependencies:
```
pip install -r requirements.txt
```

4. Set up the environment variables. Copy `.env.example` to `.env` and fill in:
```
OPENAI_API_KEY=your_openai_api_key
JWT_SECRET=generate_with: python -c "import secrets; print(secrets.token_urlsafe(48))"
ENABLE_DEV_LOGIN=true
LANGFUSE_PUBLIC_KEY=optional
LANGFUSE_SECRET_KEY=optional
```

5. Build the index. Download `clearance-index-v1.tar.gz` from the [`data-v1` release](https://github.com/Gauthamgauth/Clearance-RAG-/releases/tag/data-v1). It contains the chunks plus cached embeddings, so there's no embedding cost.
```
tar -xzf clearance-index-v1.tar.gz
python -m ingest.index_chunk
```

6. Run the application, either with Docker:
```
docker compose up --build
```
or locally, in three terminals:
```
uvicorn api.main:app --port 8000
python -m mcp_server.server
streamlit run ui/app.py
```

## Usage

1. Open http://localhost:8501 in your browser.
2. Pick a user (alice, bob, carol or dave) in the sidebar.
3. Ask a question. The answer appears with its source citations, or as a refusal if the user isn't allowed to see the documents.
4. Switch users and ask the same question to see the permissions change.

| Service | URL |
|---|---|
| UI | http://localhost:8501 |
| API docs | http://localhost:8000/docs |
| MCP endpoint | http://localhost:8001/mcp |

**Run the evals:**
```
python -m evals.run_evals                  # full golden set
python -m evals.run_evals --entry mcp      # same evals through the MCP server
python -m evals.compare_baseline           # compare against evals/baseline
python -m mcp_server.mcp_security          # 50 MCP security tests
```

## Sample Questions

| Question | alice | bob | carol | dave |
|---|---|---|---|---|
| What is the L3 salary band for Engineering vs People Ops? | refused | refused | ✅ | refused |
| What are the dates of Lukas Weber's PIP? | refused | refused | ✅ | refused |
| What was the root cause, duration and incident commander of INC-2026-104? | refused | ✅ | refused | ✅ |
| Which Slack channel is listed for on-call in the object-storage runbook? | refused | refused | refused | ✅ |
| What is the policy on disability leave in India? | ✅ | ✅ | ✅ | ✅ |

## Project Structure

```
core/         LangGraph pipeline, vector store, auth, LLM, embeddings, tracing
api/          FastAPI app
mcp_server/   MCP server, smoke test, 50-test security suite
ui/           Streamlit chat with user switcher
ingest/       handbook loader, private doc generator, chunker, incremental indexer
evals/        golden set, eval runner, baseline comparison
.github/      CI: build checks + eval and security gates
```

## Roadmap

- Azure AI Search store: hybrid search, semantic reranker, security-trimming filters
- A public live demo with rate limiting
- Inline citation markers in answers

## License

Code is licensed under the MIT License. The GitLab Handbook content is © GitLab, licensed under CC BY-SA 4.0. Lumora Labs and its documents are fictional.

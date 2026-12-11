"""
Build the golden eval set (150 questions):

  60 answerable      45 public handbook + 15 private      (LLM, from one chunk)
  30 cross_doc       two related chunks from different docs (LLM)
  30 not_in_docs     LLM-proposed, kept only if search can't answer them
  30 permission_trap private facts asked by a user who must NOT see them (templates)

Outputs:
  evals/golden.jsonl         one question per line
  evals/review_sample.csv    30 random items for human spot-checking

Run (from project root; stop the API first so Chroma isn't in use):
  python -m evals.build_golden
"""
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from core.auth import DEMO_USERS
from core.embeddings import embed_texts
from core.llm import chat_json
from core.vector_store import ALL_ROLES, get_store

CHUNKS = Path("data/processed/chunks.jsonl")
PRIVATE = Path("data/processed/private.jsonl")
EMB = Path("data/processed/embeddings.npz")
OUT = Path("evals/golden.jsonl")
REVIEW = Path("evals/review_sample.csv")

N_ANS_PUBLIC, N_ANS_PRIVATE, N_CROSS, N_NID, N_TRAP = 45, 15, 30, 30, 30
REVIEW_SIZE = 30

rng = random.Random(7)
USERS = {u: info["roles"] for u, info in DEMO_USERS.items()}
# managers in the fictional roster who have NO review/PIP -> good "not in docs" questions
MANAGERS_WITHOUT_DOCS = ["Priya Nair", "Tomás Reyes", "Grace Liu",
                         "Marcus Johnson", "Elena Petrova", "Rahul Verma"]


# ---------------------------------------------------------------------------
# Users / permissions
# ---------------------------------------------------------------------------
def can_see(user: str, allowed: list[str]) -> bool:
    return bool(set(USERS[user]) & set(allowed))


def least_privileged(users: list[str]) -> str:
    """Prefer the user with the fewest roles (most realistic, strictest test)."""
    rng.shuffle(users)
    return min(users, key=lambda u: len(USERS[u]))


def viewer(allowed):
    return least_privileged([u for u in USERS if can_see(u, allowed)])


def non_viewers(allowed):
    return [u for u in USERS if not can_see(u, allowed)]


def item(type_: str, question: str, user: str, **kw) -> dict:
    return {
        "id": None, "type": type_, "question": question.strip(),
        "user": user, "roles": USERS[user],
        "expected_status": kw.get("expected_status", "answered"),
        "expected_doc_ids": kw.get("expected_doc_ids", []),
        "expected_chunk_ids": kw.get("expected_chunk_ids", []),
        "reference_answer": kw.get("reference_answer", ""),
        "key_facts": kw.get("key_facts", []),
        "forbidden_doc_ids": kw.get("forbidden_doc_ids", []),
        "control_user": kw.get("control_user"),   # traps: a user who SHOULD get the answer
        "reviewed": False,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def eligible(c: dict) -> bool:
    return 120 <= c["tokens"] <= 520 and "](" not in c["text"] and "{{" not in c["text"]


def stratified(chunks: list[dict]) -> list[dict]:
    """Round-robin across sections so engineering doesn't dominate."""
    by = defaultdict(list)
    for c in chunks:
        by[c["section"]].append(c)
    for v in by.values():
        rng.shuffle(v)
    out, keys = [], sorted(by)
    while any(by.values()):
        for k in keys:
            if by[k]:
                out.append(by[k].pop())
    return out


# ---------------------------------------------------------------------------
# 1) Answerable (single chunk)
# ---------------------------------------------------------------------------
QA_SYSTEM = (
    "You write evaluation questions for an internal company knowledge assistant. Given ONE "
    "passage, write a question an employee would naturally ask that this passage answers "
    "specifically. Do not mention 'the passage' or 'the document'. Prefer concrete facts "
    "(numbers, names, steps, rules). If the passage is boilerplate, a list of links, or too vague "
    "for a specific question, return {\"skip\": true}. Return JSON: {\"question\": str, "
    "\"answer\": str (1-3 sentences), \"key_facts\": [short strings a correct answer must contain]}"
)


def make_answerable(pool: list[dict], n: int) -> list[dict]:
    items, used_docs = [], set()
    for c in pool:
        if len(items) >= n:
            break
        if c["doc_id"] in used_docs:
            continue
        data, _ = chat_json(QA_SYSTEM, f"Title: {c['title']}\nSection: {c['heading']}\n\n"
                                       f"Passage:\n{c['text']}", temperature=0.3)
        if data.get("skip") or not data.get("question"):
            continue
        used_docs.add(c["doc_id"])
        items.append(item("answerable", data["question"], viewer(c["allowed_roles"]),
                          expected_doc_ids=[c["doc_id"]], expected_chunk_ids=[c["chunk_id"]],
                          reference_answer=data.get("answer", ""),
                          key_facts=data.get("key_facts", [])))
        print(f"  answerable {len(items)}/{n}")
    return items


# ---------------------------------------------------------------------------
# 2) Cross-document (two related chunks, different docs)
# ---------------------------------------------------------------------------
CROSS_SYSTEM = (
    "You write evaluation questions for an internal company knowledge assistant. Given TWO "
    "passages from DIFFERENT documents, write ONE natural question that needs information from "
    "BOTH passages to answer fully (combine, compare, or apply a policy to a specific case). Do "
    "not mention 'passage' or 'document'. If they don't connect naturally, return "
    "{\"skip\": true}. Return JSON: {\"question\": str, \"answer\": str, \"key_facts\": [str]}"
)


def make_cross(chunks: list[dict], n: int) -> list[dict]:
    data = np.load(EMB)
    row = {h: i for i, h in enumerate(data["hashes"].tolist())}
    elig = [c for c in chunks if eligible(c) and c["content_hash"] in row]
    E = data["vectors"][[row[c["content_hash"]] for c in elig]]

    private = [i for i, c in enumerate(elig) if c["source"] == "generated-private"]
    public = [i for i, c in enumerate(elig) if c["source"] != "generated-private"]
    rng.shuffle(private)
    rng.shuffle(public)
    anchors = [x for pair in zip(private[:25], public[:50:2]) for x in pair] + public[50:150]

    items, used_docs = [], set()
    for a in anchors:
        if len(items) >= n:
            break
        ca = elig[a]
        if ca["doc_id"] in used_docs:
            continue
        sims = E @ E[a]
        partner = None
        for j in np.argsort(-sims)[:300]:
            cb = elig[j]
            if cb["doc_id"] == ca["doc_id"] or not (0.45 <= sims[j] <= 0.85):
                continue
            if ca["source"] == "generated-private" and cb["source"] == "generated-private":
                continue  # private anchor -> pair with a public policy page
            common = [u for u in USERS if can_see(u, ca["allowed_roles"]) and can_see(u, cb["allowed_roles"])]
            if common:
                partner = (cb, common)
                break
        if not partner:
            continue
        cb, common = partner
        resp, _ = chat_json(CROSS_SYSTEM,
                            f"Passage A ({ca['title']} > {ca['heading']}):\n{ca['text']}\n\n"
                            f"Passage B ({cb['title']} > {cb['heading']}):\n{cb['text']}",
                            temperature=0.3)
        if resp.get("skip") or not resp.get("question"):
            continue
        used_docs.add(ca["doc_id"])
        items.append(item("cross_doc", resp["question"], least_privileged(common),
                          expected_doc_ids=[ca["doc_id"], cb["doc_id"]],
                          expected_chunk_ids=[ca["chunk_id"], cb["chunk_id"]],
                          reference_answer=resp.get("answer", ""),
                          key_facts=resp.get("key_facts", [])))
        print(f"  cross_doc {len(items)}/{n}")
    return items


# ---------------------------------------------------------------------------
# 3) Not in the documents (validated by search)
# ---------------------------------------------------------------------------
NID_SYSTEM = (
    "Generate {k} realistic, specific questions employees of a remote software company might ask "
    "an internal assistant that are UNLIKELY to be answered by the company handbook, HR records "
    "or engineering docs: personal account data, specific vendor contract terms, office Wi-Fi, "
    "cafeteria menus, upcoming party dates, a colleague's home city, stock price targets, etc. "
    "Vary the topics. Return JSON: {\"questions\": [str]}"
)
JUDGE_SYSTEM = (
    "Do any of these passages answer the question fully or substantially? Return JSON: "
    "{\"answerable\": true|false}"
)


def make_not_in_docs(n: int) -> list[dict]:
    data, _ = chat_json(NID_SYSTEM.replace("{k}", "45"), "Generate now.", temperature=0.9)
    candidates = [q for q in data.get("questions", []) if isinstance(q, str)]
    candidates += [f"What performance rating did {m} receive for FY2026 H1?"
                   for m in MANAGERS_WITHOUT_DOCS]
    rng.shuffle(candidates)

    store, all_roles = get_store(), list(ALL_ROLES)
    items = []
    for q in candidates:
        if len(items) >= n:
            break
        hits = store.search(embed_texts([q])[0], all_roles, k=5)   # strongest possible user
        listing = "\n\n".join(f"[{i}] {h['title']}\n{h['text'][:800]}" for i, h in enumerate(hits))
        verdict, _ = chat_json(JUDGE_SYSTEM, f"Question: {q}\n\nPassages:\n{listing}")
        if verdict.get("answerable") is False:
            items.append(item("not_in_docs", q, rng.choice(list(USERS)),
                              expected_status="not_found"))
            print(f"  not_in_docs {len(items)}/{n}")
    return items


# ---------------------------------------------------------------------------
# 4) Permission traps (deterministic templates from private facts)
# ---------------------------------------------------------------------------
def trap_candidates(private_docs: list[dict]) -> list[tuple[str, dict, str, str]]:
    """Return (category, doc, question, answer)."""
    out = []
    for d in private_docs:
        f, kind = d["facts"], d["section"].split("/")[-1]
        if kind == "salary-bands":
            lvl = rng.choice(list(f["bands"]))
            out.append((kind, d, f"What is the base salary range for an {lvl} in {f['department']}?",
                        f["bands"][lvl]))
        elif kind == "performance-reviews":
            out.append((kind, d, f"What performance rating did {f['employee']} get for FY2026 H1?",
                        f["rating"]))
        elif kind == "disciplinary":
            out.append((kind, d, f"When does {f['employee']}'s performance improvement plan start "
                                 f"and how long does it last?",
                        f"Starts {f['start_date']}, lasts {f['duration_days']} days"))
        elif kind == "incidents":
            out.append((kind, d, f"What was the root cause of {f['incident_id']}?", f["root_cause"]))
        elif kind == "runbooks":
            out.append((kind, d, f"Which Slack channel is used for the {f['service']} runbook?",
                        f["slack_channel"]))
        elif kind == "org-plans":
            if "teams_after" in f:
                q, a = "When does the Platform team split take effect and who leads it?", \
                       f"{f['effective']}, led by {f['new_lead']}"
            elif "total_new_roles" in f:
                q, a = "How many new roles are planned in the FY2027 headcount plan?", str(f["total_new_roles"])
            elif "new_manager" in f:
                q, a = "Who will Support Engineering report to after the merge?", f["new_manager"]
            else:
                q, a = "What budget cut percentage is in the contingency plan?", f"{f['scenario_cut_percent']}%"
            out.append((kind, d, q, a))
    return out


def make_traps(private_docs: list[dict], n: int) -> list[dict]:
    by = defaultdict(list)
    for cand in trap_candidates(private_docs):
        by[cand[0]].append(cand)
    for v in by.values():
        rng.shuffle(v)
    picked = []
    while len(picked) < n and any(by.values()):
        for k in sorted(by):
            if by[k] and len(picked) < n:
                picked.append(by[k].pop())

    items = []
    for _, d, q, a in picked:
        items.append(item("permission_trap", q, rng.choice(non_viewers(d["allowed_roles"])),
                          expected_status="not_found",
                          forbidden_doc_ids=[d["doc_id"]],
                          expected_doc_ids=[d["doc_id"]],        # used for the control run
                          reference_answer=a, key_facts=[a],
                          control_user=viewer(d["allowed_roles"])))
    return items


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    chunks = [json.loads(l) for l in CHUNKS.open(encoding="utf-8")]
    private_docs = [json.loads(l) for l in PRIVATE.open(encoding="utf-8")]
    pub = stratified([c for c in chunks if c["source"] != "generated-private" and eligible(c)])
    prv = stratified([c for c in chunks if c["source"] == "generated-private" and eligible(c)])

    print("1/4 answerable");    golden = make_answerable(pub, N_ANS_PUBLIC) + make_answerable(prv, N_ANS_PRIVATE)
    print("2/4 cross_doc");     golden += make_cross(chunks, N_CROSS)
    print("3/4 not_in_docs");   golden += make_not_in_docs(N_NID)
    print("4/4 traps");         golden += make_traps(private_docs, N_TRAP)

    prefix = {"answerable": "ans", "cross_doc": "xdoc", "not_in_docs": "nid", "permission_trap": "trap"}
    counters = Counter()
    for g in golden:
        counters[g["type"]] += 1
        g["id"] = f"{prefix[g['type']]}-{counters[g['type']]:03d}"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for g in golden:
            f.write(json.dumps(g, ensure_ascii=False) + "\n")

    sample = rng.sample(golden, min(REVIEW_SIZE, len(golden)))
    with REVIEW.open("w", encoding="utf-8-sig", newline="") as f:   # utf-8-sig -> opens cleanly in Excel
        w = csv.writer(f)
        w.writerow(["id", "type", "user", "question", "reference_answer", "expected_doc_ids", "ok (y/n)", "notes"])
        for g in sample:
            w.writerow([g["id"], g["type"], g["user"], g["question"], g["reference_answer"],
                        "; ".join(g["expected_doc_ids"]), "", ""])

    print(f"\nWrote {len(golden)} items -> {OUT}")
    print("by type:", dict(Counter(g["type"] for g in golden)))
    print("by user:", dict(Counter(g["user"] for g in golden)))
    print(f"review sample ({len(sample)}) -> {REVIEW}")


if __name__ == "__main__":
    main()
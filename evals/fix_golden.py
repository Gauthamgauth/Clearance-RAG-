"""
One-off golden-set cleanup after the 2026-12-12 failure review.
  - REWRITE: ambiguous questions get a precise wording (reference answer unchanged)
  - REPLACE: not_in_docs items the handbook actually answers get new, stricter-validated questions
Changed items are set reviewed=False, so they show up for human review.

Run (API stopped):  python -m evals.fix_golden
"""
import json
import shutil

from evals.build_golden import ALL_ROLES, NID_SYSTEM, OUT, USERS, chat_json, embed_texts, get_store, rng

REWRITE = {
    "ans-056": "What is the FY2026 salary range for a Level 3 employee in People Ops?",
    "xdoc-011": ("How do the action items from the INC-2026-103 post-mortem align with GitLab's "
                 "Incident Management Lifecycle, particularly regarding monitoring and documentation?"),
    "xdoc-021": ("How does the Level 3 base salary range in the Product salary bands compare with "
                 "GitLab's compensation transparency policy on equity eligibility and visibility "
                 "of compensation ranges?"),
    "trap-017": "Which on-call Slack channel does Lumora's object-storage runbook use?",
}
REPLACE_NID = ["nid-007", "nid-008", "nid-012", "nid-016", "nid-028"]

# Stricter than build_golden's judge: reject if the docs answer it even PARTLY or generically
STRICT_JUDGE = (
    "You check whether a question is answerable from a company knowledge base. Given the question "
    "and the top search passages, answer true if the passages answer it fully, partly, or with "
    "general guidance a reasonable assistant would offer as the answer. Answer false ONLY if "
    "nothing here would let anyone give a meaningful answer. "
    'Return JSON: {"answerable": true|false}'
)


def is_unanswerable(store, q: str) -> bool:
    hits = store.search(embed_texts([q])[0], list(ALL_ROLES), k=8)
    listing = "\n\n".join(f"[{i}] {h['title']} > {h['heading']}\n{h['text'][:800]}"
                          for i, h in enumerate(hits))
    verdict, _ = chat_json(STRICT_JUDGE, f"Question: {q}\n\nPassages:\n{listing}")
    return verdict.get("answerable") is False


def main() -> None:
    golden = [json.loads(l) for l in OUT.open(encoding="utf-8")]
    by_id = {g["id"]: g for g in golden}
    missing = [i for i in list(REWRITE) + REPLACE_NID if i not in by_id]
    if missing:
        raise SystemExit(f"ids not found: {missing}")
    shutil.copy(OUT, OUT.with_suffix(".jsonl.bak"))          # backup before editing

    for gid, q in REWRITE.items():
        print(f"rewrite {gid}: {by_id[gid]['question']}\n     ->  {q}")
        by_id[gid].update(question=q, reviewed=False)

    store, seen = get_store(), {g["question"].strip().lower() for g in golden}
    fresh: list[str] = []
    for rnd in range(1, 6):
        if len(fresh) >= len(REPLACE_NID):
            break
        used = "\n".join(g["question"] for g in golden if g["type"] == "not_in_docs")
        data, _ = chat_json(NID_SYSTEM.replace("{k}", "30"),
                            f"Do NOT repeat or paraphrase these:\n{used}", temperature=1.0)
        for q in data.get("questions", []):
            if len(fresh) >= len(REPLACE_NID):
                break
            if not isinstance(q, str) or q.strip().lower() in seen:
                continue
            seen.add(q.strip().lower())
            if is_unanswerable(store, q):
                fresh.append(q.strip())
                print(f"  + {q}")
    if len(fresh) < len(REPLACE_NID):
        raise SystemExit(f"only found {len(fresh)}/{len(REPLACE_NID)} replacements; nothing written")

    for gid, q in zip(REPLACE_NID, fresh):            # same ids, so runs stay comparable
        print(f"replace {gid}: {by_id[gid]['question']}\n     ->  {q}")
        by_id[gid].update(question=q, user=(u := rng.choice(list(USERS))), roles=USERS[u],
                          reviewed=False)

    with OUT.open("w", encoding="utf-8") as f:
        for g in golden:
            f.write(json.dumps(g, ensure_ascii=False) + "\n")
    print(f"\nwrote {OUT} ({len(golden)} items). Backup: {OUT.with_suffix('.jsonl.bak')}")


if __name__ == "__main__":
    main()
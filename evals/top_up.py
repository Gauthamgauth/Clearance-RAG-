"""
Top up not_in_docs questions in evals/golden.jsonl to the target count.
Appends only new items; existing items are untouched.

Run (API stopped):
  python -m evals.top_up
"""
import json

from evals.build_golden import (ALL_ROLES, JUDGE_SYSTEM, N_NID, NID_SYSTEM, OUT, USERS,
                                chat_json, embed_texts, get_store, item, rng)

MAX_ROUNDS = 5


def main() -> None:
    golden = [json.loads(l) for l in OUT.open(encoding="utf-8")]
    have = [g for g in golden if g["type"] == "not_in_docs"]
    need = N_NID - len(have)
    if need <= 0:
        print("not_in_docs already complete")
        return

    seen = {g["question"].strip().lower() for g in golden}
    store, new = get_store(), []
    for rnd in range(1, MAX_ROUNDS + 1):
        if len(new) >= need:
            break
        print(f"round {rnd}: need {need - len(new)} more")
        used = "\n".join(g["question"] for g in have + new)
        data, _ = chat_json(NID_SYSTEM.replace("{k}", "40"),
                            f"Do NOT repeat or paraphrase these:\n{used}", temperature=1.0)
        for q in data.get("questions", []):
            if len(new) >= need:
                break
            if not isinstance(q, str) or q.strip().lower() in seen:
                continue
            seen.add(q.strip().lower())
            hits = store.search(embed_texts([q])[0], list(ALL_ROLES), k=5)
            listing = "\n\n".join(f"[{i}] {h['title']}\n{h['text'][:800]}" for i, h in enumerate(hits))
            verdict, _ = chat_json(JUDGE_SYSTEM, f"Question: {q}\n\nPassages:\n{listing}")
            if verdict.get("answerable") is False:
                new.append(item("not_in_docs", q, rng.choice(list(USERS)), expected_status="not_found"))
                print(f"  + {q}")

    for i, g in enumerate(new, start=len(have) + 1):
        g["id"] = f"nid-{i:03d}"
    with OUT.open("a", encoding="utf-8") as f:
        for g in new:
            f.write(json.dumps(g, ensure_ascii=False) + "\n")
    print(f"\nadded {len(new)} -> not_in_docs now {len(have) + len(new)}/{N_NID}, "
          f"total {len(golden) + len(new)}")


if __name__ == "__main__":
    main()
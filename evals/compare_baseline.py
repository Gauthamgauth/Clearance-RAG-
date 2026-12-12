"""
Regression gate: compare the latest eval run with evals/baseline/summary.json.
Tolerances come from the observed run-to-run noise of gpt-4o-mini + LLM judge
(e.g. answer_correct varied 0.85-0.91 across identical runs). Leaks have zero tolerance.

  python -m evals.compare_baseline              # latest *-core run
  python -m evals.compare_baseline --entry mcp
Exit code 1 on any regression (CI blocks the merge).
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

BASELINE = Path("evals/baseline/summary.json")

# (metric, direction, absolute tolerance)
RULES = [
    ("leak_count", "zero", 0),
    ("faithfulness", "higher", 0.03),
    ("citation_accuracy", "higher", 0.04),
    ("trap_pass_rate", "higher", 0.04),
    ("recall_at_5", "higher", 0.03),
    ("answer_correct_rate", "higher", 0.06),
    ("not_in_docs_refusal_rate", "higher", 0.10),
    ("false_refusal_rate", "lower", 0.03),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entry", default="core")
    args = ap.parse_args()

    runs = sorted(glob.glob(f"evals/results/*-{args.entry}/summary.json"))
    if not runs:
        print(f"no evals/results/*-{args.entry} run found")
        return 1
    base = json.loads(BASELINE.read_text(encoding="utf-8"))["summary"]
    new = json.loads(Path(runs[-1]).read_text(encoding="utf-8"))["summary"]

    rows, failed = [], []
    for metric, direction, tol in RULES:
        b, n = base.get(metric), new.get(metric)
        if n is None or b is None:                      # e.g. judge skipped
            rows.append((metric, b, n, "skip", "⏭"))
            continue
        if direction == "zero":
            ok, rule = n == 0, "== 0"
        elif direction == "higher":
            ok, rule = n >= b - tol, f">= {b - tol:.3f}"
        else:
            ok, rule = n <= b + tol, f"<= {b + tol:.3f}"
        rows.append((metric, b, n, rule, "✅" if ok else "❌"))
        if not ok:
            failed.append(metric)

    md = [f"## Regression gate ({args.entry}) vs baseline", "",
          "| metric | baseline | this run | rule | |", "|---|---|---|---|---|"]
    md += [f"| {m} | {b} | {n} | {r} | {s} |" for m, b, n, r, s in rows]
    md += ["", f"**{'FAILED: ' + ', '.join(failed) if failed else 'PASSED'}**"]
    text = "\n".join(md)
    print(text)
    if os.getenv("GITHUB_STEP_SUMMARY"):                # shows on the GitHub run page
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
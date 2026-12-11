"""
Generate ~40 fictional PRIVATE documents for the fictional company "Lumora Labs".

Writes:
  data/raw/private/<type>/<slug>.md      (human-readable source of truth, with front-matter)
  data/processed/private.jsonl           (same schema as handbook.jsonl)

Key facts (salaries, ratings, incident numbers) are decided HERE in code and given
to the LLM, so we know the ground truth for evals later. They are also saved in
each record's "facts" field.

Usage (from project root):
  pip install openai python-dotenv pyyaml
  python ingest/generate_private.py            # skips docs that already exist
  python ingest/generate_private.py --force     # regenerate everything
"""

import argparse
import hashlib
import json
import os
import random
from pathlib import Path

import yaml
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()  # reads .env in project root
client = OpenAI()  # uses OPENAI_API_KEY
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

COMPANY = "Lumora Labs"
RAW_DIR = Path("data/raw/private")
OUT = Path("data/processed/private.jsonl")
random.seed(42)  # same facts every run

# ---------------------------------------------------------------------------
# Fictional roster (shared across docs so cross-document questions work)
# ---------------------------------------------------------------------------
PEOPLE = [
    # name,               team,           level, manager
    ("Aarav Mehta",       "Platform",     "L4", "Priya Nair"),
    ("Sofia Alvarez",     "Platform",     "L3", "Priya Nair"),
    ("Daniel Okafor",     "Platform",     "L5", "Priya Nair"),
    ("Mei Chen",          "Security",     "L4", "Tomás Reyes"),
    ("Lukas Weber",       "Security",     "L3", "Tomás Reyes"),
    ("Hannah Kim",        "Data",         "L4", "Grace Liu"),
    ("Omar Haddad",       "Data",         "L2", "Grace Liu"),
    ("Isabella Rossi",    "Frontend",     "L3", "Marcus Johnson"),
    ("Kenji Tanaka",      "Frontend",     "L5", "Marcus Johnson"),
    ("Fatima Zahra",      "People Ops",   "L3", "Elena Petrova"),
    ("Noah Williams",     "Finance",      "L4", "Rahul Verma"),
    ("Chloe Martin",      "Support Eng",  "L2", "Marcus Johnson"),
]
RATINGS = ["Exceeds expectations", "Meets expectations", "Meets expectations",
           "Exceeds expectations", "Below expectations", "Meets expectations",
           "Below expectations", "Meets expectations", "Exceeds expectations",
           "Meets expectations", "Meets expectations", "Below expectations"]
HANDBOOK_VALUES = ["Collaboration", "Results", "Efficiency", "Diversity, Inclusion & Belonging",
                   "Iteration", "Transparency"]

# ---------------------------------------------------------------------------
# Document specs: (doc_type, slug, title, allowed_roles, facts, instructions)
# ---------------------------------------------------------------------------
def salary_band_specs():
    depts = {"Engineering": 1.00, "Security": 1.05, "Data": 0.98,
             "Product": 0.97, "People Ops": 0.85, "Finance": 0.90}
    base = {"L1": (70, 90), "L2": (85, 110), "L3": (105, 135),
            "L4": (130, 165), "L5": (160, 205), "L6": (195, 250)}  # $k USD
    specs = []
    for dept, mult in depts.items():
        bands = {lvl: f"${round(lo*mult)}k - ${round(hi*mult)}k" for lvl, (lo, hi) in base.items()}
        facts = {"department": dept, "currency": "USD", "bands": bands,
                 "equity_eligible_from": "L3", "review_cycle": "annual, effective April 1"}
        specs.append(("salary-bands", f"salary-bands-{dept.lower().replace(' ', '-')}",
                      f"{dept} Salary Bands FY2026", ["hr"], facts,
                      "Write a confidential HR compensation document: a markdown table of levels and "
                      "base salary ranges, notes on equity eligibility, how offers are positioned "
                      "within a band, and who to contact. Mark it CONFIDENTIAL - HR ONLY."))
    return specs


def review_specs():
    specs = []
    for (name, team, level, mgr), rating in zip(PEOPLE, RATINGS):
        facts = {"employee": name, "team": team, "level": level, "manager": mgr,
                 "period": "FY2026 H1", "rating": rating,
                 "values_highlighted": random.sample(HANDBOOK_VALUES, 2),
                 "promotion_recommended": rating == "Exceeds expectations" and level != "L6"}
        slug = "review-" + name.lower().replace(" ", "-")
        specs.append(("performance-reviews", slug, f"Performance Review - {name} (FY2026 H1)",
                      ["hr", "manager"], facts,
                        "Start with an '### Employee Information' bullet list stating EVERY fact: "
                        "name, team, level, manager, period, rating. Then write a confidential "
                        "performance review: summary, strengths, growth areas, examples tied to the "
                        "listed company values, goals for next half, and the final rating. Refer to "
                        "the values as described in the company handbook."))
    return specs


def pip_specs():
    specs = []
    for name, team, level, mgr in [p for p, r in zip(PEOPLE, RATINGS) if r == "Below expectations"]:
        facts = {"employee": name, "team": team, "level": level, "manager": mgr,
                 "start_date": "2026-08-04", "duration_days": 60,
                 "checkpoints": ["2026-08-25", "2026-09-15", "2026-10-03"]}
        slug = "pip-" + name.lower().replace(" ", "-")
        specs.append(("disciplinary", slug, f"Performance Improvement Plan - {name}",
                      ["hr"], facts,
                      "Write a confidential Performance Improvement Plan: concerns, measurable "
                      "expectations, support provided, checkpoint dates, and possible outcomes. "
                      "Mark it CONFIDENTIAL - HR ONLY."))
    return specs


def incident_specs():
    services = [("payments-api", "SEV1", 94, "expired TLS certificate on internal load balancer"),
                ("auth-service", "SEV2", 41, "bad config push disabled token refresh"),
                ("search-indexer", "SEV3", 180, "disk full on indexing nodes"),
                ("ci-runners", "SEV2", 75, "autoscaler hit cloud quota limit"),
                ("web-frontend", "SEV3", 22, "CDN cache purge removed static assets"),
                ("postgres-primary", "SEV1", 58, "long-running migration locked the orders table"),
                ("notifications", "SEV3", 130, "third-party email provider rate limiting"),
                ("data-pipeline", "SEV2", 240, "schema change broke nightly ETL job"),
                ("auth-service", "SEV1", 33, "secret rotation script deleted active signing key"),
                ("object-storage", "SEV2", 66, "misconfigured lifecycle policy deleted recent backups")]
    specs = []
    for i, (svc, sev, mins, cause) in enumerate(services, start=1):
        oncall = random.choice([p[0] for p in PEOPLE if p[1] in ("Platform", "Security", "Data")])
        facts = {"incident_id": f"INC-2026-{100 + i}", "service": svc, "severity": sev,
                 "duration_minutes": mins, "root_cause": cause, "incident_commander": oncall,
                 "date": f"2026-{(i % 9) + 1:02d}-{(i * 3) % 27 + 1:02d}"}
        specs.append(("incidents", f"inc-2026-{100 + i}", f"Post-mortem {facts['incident_id']}: {svc} outage",
                      ["engineering", "manager"], facts,
                      "Write a blameless incident post-mortem: summary, impact, timeline (UTC), "
                      "root cause, what went well, what went wrong, and action items with owners. "
                      "Mention that the team followed the on-call and incident management process "
                      "from the company handbook."))
    return specs


def reorg_specs():
    items = [("reorg-platform-split", "Platform team split into Core Infra and Developer Experience",
              {"effective": "2026-10-01", "teams_after": ["Core Infra", "Developer Experience"],
               "new_lead": "Daniel Okafor", "headcount_change": "+2"}),
             ("headcount-plan-fy2027", "FY2027 Headcount Plan",
              {"total_new_roles": 18, "engineering": 11, "security": 3, "people_ops": 2, "finance": 2,
               "hiring_freeze_teams": ["Support Eng"]}),
             ("reorg-support-merge", "Support Engineering merges into Frontend org",
              {"effective": "2026-11-15", "affected": ["Chloe Martin"], "new_manager": "Marcus Johnson"}),
             ("layoff-contingency-plan", "Contingency Plan: Budget Reduction Scenario",
              {"scenario_cut_percent": 8, "status": "draft, not approved", "owner": "Elena Petrova"})]
    return [("org-plans", slug, title, ["hr", "manager"], facts,
             "Write a confidential internal planning document: context, decision, details, "
             "timeline, communication plan, and FAQ for managers. Mark it CONFIDENTIAL.")
            for slug, title, facts in items]


def runbook_specs():
    items = [("payments-api", "restart and failover procedure", "#oncall-payments"),
             ("auth-service", "rotating signing keys safely", "#oncall-identity"),
             ("postgres-primary", "promoting a replica to primary", "#oncall-db"),
             ("ci-runners", "raising cloud quota and draining runners", "#oncall-ci"),
             ("object-storage", "restoring from backup", "#oncall-storage")]
    return [("runbooks", f"runbook-{svc}", f"Runbook: {svc} - {topic}", ["engineering"],
             {"service": svc, "topic": topic, "slack_channel": chan, "escalation": "page the secondary after 15 minutes"},
             "Write an internal engineering runbook: when to use it, prerequisites, numbered "
             "step-by-step commands (fictional CLI commands are fine), verification, rollback, "
             "and escalation. Note that it extends the on-call guidance in the company handbook.")
            for svc, topic, chan in items]


ALL_SPECS = (salary_band_specs() + review_specs() + pip_specs()
             + incident_specs() + reorg_specs() + runbook_specs())

# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------
SYSTEM = (f"You write realistic internal documents for {COMPANY}, a fictional remote-first software "
          "company. All people, numbers and events are fictional. Output GitHub markdown only, using "
          "## and ### headings, no front-matter, no code fences around the whole document. "
          "Use EXACTLY the facts provided and do not invent numbers that contradict them. "
          "Length: 400-900 words.")


def generate(title: str, facts: dict, instructions: str) -> str:
    user = (f"Document title: {title}\n\nFacts (must be used exactly):\n"
            f"{json.dumps(facts, indent=2)}\n\nInstructions: {instructions}")
    resp = client.chat.completions.create(
        model=MODEL,
        temperature=0.7,
        messages=[{"role": "system", "content": SYSTEM},
                  {"role": "user", "content": user}],
    )
    return resp.choices[0].message.content.strip()


def main(force: bool) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    records = []
    for i, (doc_type, slug, title, roles, facts, instructions) in enumerate(ALL_SPECS, 1):
        md_path = RAW_DIR / doc_type / f"{slug}.md"
        md_path.parent.mkdir(parents=True, exist_ok=True)

        if md_path.exists() and not force:
            raw = md_path.read_text(encoding="utf-8")
            body = raw.split("\n---\n", 1)[1].strip()
            print(f"[{i:02d}/{len(ALL_SPECS)}] skip (exists) {md_path}")
        else:
            print(f"[{i:02d}/{len(ALL_SPECS)}] generating {md_path}")
            body = generate(title, facts, instructions)
            front = {"title": title, "doc_type": doc_type, "allowed_roles": roles, "facts": facts}
            md_path.write_text("---\n" + yaml.safe_dump(front, sort_keys=False, allow_unicode=True)
                               + "---\n\n" + body + "\n", encoding="utf-8")

        records.append({
            "doc_id": f"pv/{doc_type}/{slug}.md",
            "title": title,
            "description": f"Confidential {doc_type.replace('-', ' ')} document",
            "section": f"private/{doc_type}",
            "url": f"internal://{doc_type}/{slug}",
            "allowed_roles": roles,
            "source": "generated-private",
            "text": body,
            "char_count": len(body),
            "facts": facts,
            "doc_hash": hashlib.sha256((body + "|" + ",".join(sorted(roles))).encode("utf-8")).hexdigest(),
        })

    with OUT.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    from collections import Counter
    print(f"\nWrote {len(records)} docs -> {OUT}")
    for (t, roles), n in Counter((r["section"], ",".join(r["allowed_roles"])) for r in records).items():
        print(f"  {t:<30}{n:>3}  {roles}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="regenerate even if files exist")
    main(ap.parse_args().force)
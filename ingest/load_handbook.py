"""
Load GitLab Handbook markdown -> data/processed/handbook.jsonl

One JSON record per page:
  doc_id, title, description, section, url, allowed_roles, text, char_count, doc_hash

Usage (from project root):
  pip install pyyaml
  python ingest/load_handbook.py
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import yaml

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

BASE_URL = "https://handbook.gitlab.com/handbook"
ALL_ROLES = ["employee", "manager", "hr", "engineering"]

# Which roles can read each section (public handbook content)
SECTION_ROLES = {
    # everyone
    "people-group":    ALL_ROLES,
    "people-policies": ALL_ROLES,
    "total-rewards":   ALL_ROLES,
    "hiring":          ALL_ROLES,
    "company":         ALL_ROLES,
    "communication":   ALL_ROLES,
    "tools-and-tips":  ALL_ROLES,
    # management
    "leadership":      ["manager", "hr"],
    "legal":           ["manager", "hr"],
    "finance":         ["manager", "hr"],
    # technical
    "engineering":     ["engineering"],
    "security":        ["engineering"],
}

MIN_BODY_CHARS = 200  # pages shorter than this (after cleaning) are skipped

# Hugo shortcodes like {{< note >}} / {{% panel %}} -> removed (inner text kept)
SHORTCODE_RE = re.compile(r"\{\{[<%].*?[%>]\}\}", re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
MANY_BLANK_LINES_RE = re.compile(r"\n{3,}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def split_front_matter(raw: str) -> tuple[dict, str]:
    """Return (front_matter_dict, body). Handles YAML '---' front matter."""
    if raw.startswith("---"):
        end = raw.find("\n---", 3)
        if end != -1:
            fm_text = raw[3:end]
            body = raw[end + 4:]
            try:
                fm = yaml.safe_load(fm_text) or {}
                if not isinstance(fm, dict):
                    fm = {}
            except yaml.YAMLError:
                fm = {}
            return fm, body
    return {}, raw


def clean_body(body: str) -> str:
    body = HTML_COMMENT_RE.sub("", body)
    body = SHORTCODE_RE.sub("", body)
    body = MANY_BLANK_LINES_RE.sub("\n\n", body)
    return body.strip()


def path_to_url(rel: Path) -> str:
    """
    engineering/on-call/_index.md -> .../handbook/engineering/on-call/
    engineering/on-call/index.md  -> .../handbook/engineering/on-call/
    engineering/on-call/pager.md  -> .../handbook/engineering/on-call/pager/
    """
    parts = list(rel.with_suffix("").parts)
    if parts[-1] in ("_index", "index"):
        parts = parts[:-1]
    return f"{BASE_URL}/{'/'.join(parts)}/"


def fallback_title(body: str, rel: Path) -> str:
    m = re.search(r"^#{1,2}\s+(.+)$", body, re.MULTILINE)
    if m:
        return m.group(1).strip()
    name = rel.parent.name if rel.stem in ("_index", "index") else rel.stem
    return name.replace("-", " ").title()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def load(src: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    kept = Counter()
    skipped = Counter()

    with out.open("w", encoding="utf-8") as f:
        for md in sorted(src.rglob("*.md")):
            rel = md.relative_to(src)
            if rel.name == "SOURCE.md":
                continue

            section = rel.parts[0]
            roles = SECTION_ROLES.get(section)
            if roles is None:
                skipped["unmapped_section"] += 1
                continue

            raw = md.read_text(encoding="utf-8", errors="replace")
            fm, body = split_front_matter(raw)

            if fm.get("draft") is True:
                skipped["draft"] += 1
                continue
            if fm.get("redirect_to") or fm.get("redirect"):
                skipped["redirect"] += 1
                continue

            text = clean_body(body)
            if len(text) < MIN_BODY_CHARS:
                skipped["too_short"] += 1
                continue

            title = str(fm.get("title") or fallback_title(text, rel)).strip()
            description = str(fm.get("description") or "").strip()
            doc_id = "hb/" + rel.as_posix()

            record = {
                "doc_id": doc_id,
                "title": title,
                "description": description,
                "section": section,
                "url": path_to_url(rel),
                "allowed_roles": roles,
                "source": "gitlab-handbook",
                "text": text,
                "char_count": len(text),
                # hash of content + permissions: if either changes, doc is re-indexed
                "doc_hash": hashlib.sha256(
                    (text + "|" + ",".join(sorted(roles))).encode("utf-8")
                ).hexdigest(),
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            kept[section] += 1

    # ---- report ----
    print(f"\nWrote {sum(kept.values())} docs -> {out}\n")
    print(f"{'section':<18}{'docs':>6}  roles")
    for section, n in sorted(kept.items(), key=lambda x: -x[1]):
        print(f"{section:<18}{n:>6}  {', '.join(SECTION_ROLES[section])}")
    print("\nSkipped:", dict(skipped) or "none")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="data/raw/handbook")
    ap.add_argument("--out", default="data/processed/handbook.jsonl")
    args = ap.parse_args()
    load(Path(args.src), Path(args.out))
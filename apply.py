#!/usr/bin/env python3
"""
AI Edu-Tools — Apply Approved Candidates
=========================================
Reads updater/candidates.json and splices every APPROVED tool into the
TOOLS array inside index.html. A tool is "approved" when its integrity flag
has been changed by a human from "PENDING_REVIEW" to one of:
allowed / restricted / prohibited.

Anything still PENDING_REVIEW is skipped (and left in candidates.json so it
stays in the queue). Internal helper fields (_confidence, _missing, sources)
are stripped before writing into the live catalog.

Run locally after editing candidates.json, or let CI run it on merge.
"""

import re
import json
import sys
import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "index.html"
CANDIDATES_JSON = ROOT / "updater" / "candidates.json"

VALID_INTEGRITY = {"allowed", "restricted", "prohibited"}
VALID_CATEGORIES = {"content", "assessment", "research", "presentation", "learning"}
VALID_PRICES = {"free", "freemium", "paid"}

# Keys written into the live catalog, in display order. (Note: index.html
# entries don't carry a sources/last_verified field today; we add lastVerified
# as a comment so the freshness metric has a hook without breaking the render.)
CATALOG_KEYS = [
    "name", "url", "category", "desc", "price",
    "strengths", "limits", "integrity", "integrityNote", "disciplines",
]


def js_str(s: str) -> str:
    """Escape a Python string for single-quoted JS."""
    s = (s or "").replace("\\", "\\\\").replace("'", "\\'")
    s = s.replace("\n", " ").replace("\r", " ")
    return s


def tool_to_js(tool: dict) -> str:
    today = datetime.date.today().isoformat()
    disciplines = tool.get("disciplines") or []
    disc_js = ", ".join(f"'{js_str(d)}'" for d in disciplines)
    return (
        "  {\n"
        f"    name: '{js_str(tool.get('name',''))}',\n"
        f"    url: '{js_str(tool.get('url',''))}',\n"
        f"    category: '{js_str(tool.get('category',''))}',\n"
        f"    desc: '{js_str(tool.get('desc',''))}',\n"
        f"    price: '{js_str(tool.get('price',''))}',\n"
        f"    strengths: '{js_str(tool.get('strengths',''))}',\n"
        f"    limits: '{js_str(tool.get('limits',''))}',\n"
        f"    integrity: '{js_str(tool.get('integrity',''))}',\n"
        f"    integrityNote: '{js_str(tool.get('integrityNote',''))}',\n"
        f"    disciplines: [{disc_js}]\n"
        f"  }} /* added {today} */"
    )


def validate(tool: dict) -> list[str]:
    errs = []
    if tool.get("integrity") not in VALID_INTEGRITY:
        errs.append(f"integrity must be one of {VALID_INTEGRITY}")
    if tool.get("category") not in VALID_CATEGORIES:
        errs.append(f"category invalid: {tool.get('category')}")
    if tool.get("price") not in VALID_PRICES:
        errs.append(f"price invalid: {tool.get('price')}")
    for f in ("name", "url", "desc"):
        if not tool.get(f):
            errs.append(f"missing required field: {f}")
    if not tool.get("integrityNote"):
        errs.append("integrityNote is empty — add a short justification")
    return errs


def main():
    if not CANDIDATES_JSON.exists():
        sys.exit("No candidates.json found.")
    candidates = json.loads(CANDIDATES_JSON.read_text(encoding="utf-8"))

    approved, pending, rejected_log = [], [], []
    for c in candidates:
        integ = c.get("integrity", "PENDING_REVIEW")
        if integ == "PENDING_REVIEW":
            pending.append(c)
            continue
        errs = validate(c)
        if errs:
            rejected_log.append((c.get("name", "?"), errs))
            pending.append(c)  # keep in queue until fixed
            continue
        approved.append(c)

    if rejected_log:
        print("⚠️  Some approved-but-invalid tools were kept in the queue:")
        for name, errs in rejected_log:
            print(f"   - {name}: {'; '.join(errs)}")

    if not approved:
        print("No valid approved candidates to apply. Nothing changed.")
        # Still rewrite candidates.json (unchanged) so CI is a no-op.
        return

    html = INDEX_HTML.read_text(encoding="utf-8")
    m = re.search(r"(const TOOLS = \[)(.*)(\n\];)", html, re.DOTALL)
    if not m:
        sys.exit("Could not locate TOOLS array in index.html.")

    head, body, tail = m.group(1), m.group(2), m.group(3)
    new_block = "\n\n".join(tool_to_js(t) for t in approved)
    # Append approved tools to the end of the existing array.
    new_body = body.rstrip() + ",\n\n" + new_block
    new_html = html[:m.start()] + head + new_body + tail + html[m.end():]
    INDEX_HTML.write_text(new_html, encoding="utf-8")
    print(f"✅ Applied {len(approved)} approved tool(s) to index.html.")

    # Leave only still-pending tools in the queue.
    CANDIDATES_JSON.write_text(
        json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"   {len(pending)} candidate(s) remain pending in candidates.json.")


if __name__ == "__main__":
    main()

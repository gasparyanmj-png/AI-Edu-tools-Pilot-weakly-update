#!/usr/bin/env python3
"""
AI Edu-Tools — Weekly Catalog Updater  (Gemini edition)
========================================================
Discovers new AI/education tools via the Google Gemini API (with Google
Search grounding), extracts them into the catalog schema, de-duplicates
against the live catalog, and writes two artifacts:

  - updater/candidates.json   (machine-editable review queue)
  - updater/digest.md         (human-readable review digest)

It does NOT publish. A GitHub Action opens a PR with these files; a human
curator reviews the digest, sets the integrity flag in candidates.json,
and apply.py splices approved tools into index.html.

Integrity flags are NEVER assigned by the model. Every candidate enters as
"PENDING_REVIEW" and is filtered out of any catalog write until a human
changes it to allowed / restricted / prohibited.

Requires:  pip install google-genai
Env var:   GEMINI_API_KEY   (free key from https://aistudio.google.com/apikey)
"""

import os
import re
import json
import sys
import datetime
from pathlib import Path

try:
    from google import genai
    from google.genai import types
except ImportError:
    sys.exit("Missing dependency: pip install google-genai")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "index.html"
CANDIDATES_JSON = ROOT / "updater" / "candidates.json"
DIGEST_MD = ROOT / "updater" / "digest.md"

# Free-tier friendly. gemini-2.5-flash has a generous free quota and supports
# Google Search grounding. Swap to gemini-2.5-pro for higher quality if needed.
MODEL = "gemini-2.5-flash"
MAX_CANDIDATES = 15          # cap to prevent reviewer fatigue

VALID_CATEGORIES = {"content", "assessment", "research", "presentation", "learning"}
VALID_PRICES = {"free", "freemium", "paid"}

SEARCH_FOCUS = """
- Content creation & enrichment (note-taking, summarization, flashcard generation, explanation)
- Assessment & self-testing (quiz generation, practice problems, spaced repetition)
- Research & source analysis (literature search, paper summarization, citation tools)
- Presentations & visualization (slide generation, academic posters)
- Personalized learning (adaptive tutoring, study planning, language practice)
""".strip()


# ---------------------------------------------------------------------------
# Read the existing catalog (for de-duplication)
# ---------------------------------------------------------------------------
def load_existing_tools() -> list:
    if not INDEX_HTML.exists():
        print(f"WARNING: {INDEX_HTML} not found; treating catalog as empty.")
        return []

    html = INDEX_HTML.read_text(encoding="utf-8")
    m = re.search(r"const TOOLS = \[(.*?)\n\];", html, re.DOTALL)
    if not m:
        print("WARNING: could not locate TOOLS array; treating catalog as empty.")
        return []

    block = m.group(1)
    names = re.findall(r"name:\s*'([^']*)'", block)
    urls = re.findall(r"url:\s*'([^']*)'", block)
    tools = []
    for i, name in enumerate(names):
        tools.append({"name": name, "url": urls[i] if i < len(urls) else ""})
    return tools


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# ---------------------------------------------------------------------------
# Discovery + extraction via Gemini with Google Search grounding
# ---------------------------------------------------------------------------
def discover_candidates(existing: list) -> list:
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    existing_names = ", ".join(sorted(t["name"] for t in existing)) or "(none)"

    # NOTE: when Google Search grounding is enabled, the API does not allow a
    # forced JSON response schema at the same time. So we instruct the model to
    # output JSON in the prompt and parse it ourselves (parse_json_array).
    prompt = (
        "You are a curation assistant for an academic AI-tools catalog used by "
        "university students. Find NEW, currently-available AI tools or "
        "educational resources relevant to the five functional areas below, and "
        "return them as a strict JSON array.\n\n"
        f"FUNCTIONAL AREAS:\n{SEARCH_FOCUS}\n\n"
        f"ALREADY IN CATALOG - exclude these and close variants:\n{existing_names}\n\n"
        "HARD RULES:\n"
        "1. Use ONLY information you actually found via Google Search. Do not "
        "invent features, pricing, or URLs. If you cannot verify a field, set it "
        "to an empty string \"\".\n"
        "2. NEVER assign the academic-integrity flag. Always output "
        "\"integrity\": \"PENDING_REVIEW\". A human decides this.\n"
        "3. Do NOT return tools already in the catalog (by name or domain).\n"
        "4. For every tool include the source URL(s) you used in \"sources\".\n"
        "5. category MUST be one of: content, assessment, research, "
        "presentation, learning.\n"
        "6. price MUST be one of: free, freemium, paid.\n"
        "7. Write desc/strengths/limits in Armenian (hy), keeping English "
        "technical terms (e.g. 'flashcard', 'freemium', 'peer-reviewed') and "
        "tool names in their original form.\n"
        f"8. Return at most {MAX_CANDIDATES} tools.\n"
        "9. Output ONLY a JSON array - no prose, no markdown code fences.\n\n"
        "Each array element must have EXACTLY these keys:\n"
        "{\n"
        '  "name": "string",\n'
        '  "url": "domain.com (no https://)",\n'
        '  "category": "content|assessment|research|presentation|learning",\n'
        '  "desc": "Armenian description, 1-2 sentences",\n'
        '  "price": "free|freemium|paid",\n'
        '  "strengths": "Armenian, what it does well",\n'
        '  "limits": "Armenian, limitations",\n'
        '  "integrity": "PENDING_REVIEW",\n'
        '  "integrityNote": "",\n'
        '  "disciplines": ["..."],\n'
        '  "sources": ["https://..."]\n'
        "}"
    )

    print(f"Querying {MODEL} with Google Search grounding...")
    resp = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.3,
        ),
    )

    return parse_json_array(resp.text or "")


def parse_json_array(text: str) -> list:
    """Pull the first JSON array out of the model's text output, robustly."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end < start:
        print("ERROR: no JSON array found in model output.")
        print("---- raw output ----\n", text[:2000])
        return []
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        print(f"ERROR: JSON parse failed: {e}")
        print("---- raw output ----\n", text[start:end + 1][:2000])
        return []


# ---------------------------------------------------------------------------
# Validate + de-duplicate
# ---------------------------------------------------------------------------
def clean_candidates(raw: list, existing: list):
    existing_names = {norm(t["name"]) for t in existing}
    existing_domains = {norm(t["url"]) for t in existing}

    kept, notes = [], []
    seen = set()

    for c in raw:
        name = (c.get("name") or "").strip()
        if not name:
            notes.append("Dropped a candidate with no name.")
            continue

        key = norm(name)
        if key in seen:
            notes.append(f"Dropped duplicate within batch: {name}")
            continue
        if key in existing_names:
            notes.append(f"Dropped (already in catalog by name): {name}")
            continue

        domain = norm(c.get("url", ""))
        if domain and domain in existing_domains:
            notes.append(f"Dropped (already in catalog by domain): {name}")
            continue

        # Force the integrity field - never trust the model here.
        c["integrity"] = "PENDING_REVIEW"
        c.setdefault("integrityNote", "")
        c.setdefault("sources", [])
        c.setdefault("disciplines", [])

        thin = [f for f in ("desc", "strengths", "limits", "url") if not c.get(f)]
        c["_confidence"] = "low" if thin else "ok"
        c["_missing"] = thin

        if c.get("category") not in VALID_CATEGORIES:
            c["_missing"] = c.get("_missing", []) + ["category(invalid)"]
            c["_confidence"] = "low"
        if c.get("price") not in VALID_PRICES:
            c["_missing"] = c.get("_missing", []) + ["price(invalid)"]
            c["_confidence"] = "low"

        seen.add(key)
        kept.append(c)

        if len(kept) >= MAX_CANDIDATES:
            break

    return kept, notes


# ---------------------------------------------------------------------------
# Write artifacts
# ---------------------------------------------------------------------------
def write_candidates(candidates: list):
    CANDIDATES_JSON.write_text(
        json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Wrote {len(candidates)} candidates -> {CANDIDATES_JSON}")


def write_digest(candidates: list, notes: list, existing_count: int):
    today = datetime.date.today().isoformat()
    cat_names = {
        "content": "01 - Bovandakutyun",
        "assessment": "02 - Gnahatum",
        "research": "03 - Hetazotutyun",
        "presentation": "04 - Prezentacia",
        "learning": "05 - Usucum",
    }

    lines = [
        f"# Weekly Catalog Digest - {today}",
        "",
        f"- **New candidates:** {len(candidates)}",
        f"- **Existing catalog size:** {existing_count} tools",
        f"- **Low-confidence candidates:** "
        f"{sum(1 for c in candidates if c.get('_confidence') == 'low')}",
        "",
        "## Curator action required",
        "",
        "Every tool below has `integrity: PENDING_REVIEW`. **Nothing is "
        "published until you set this flag** in `updater/candidates.json` to one "
        "of `allowed` / `restricted` / `prohibited` and add an `integrityNote`. "
        "Candidates left as `PENDING_REVIEW` are skipped on apply.",
        "",
        "Verify each tool against its **sources** before approving - do not "
        "trust the auto-drafted text.",
        "",
        "---",
        "",
    ]

    if not candidates:
        lines.append("_No new candidates found this week._")
    for i, c in enumerate(candidates, 1):
        flag = "[LOW CONFIDENCE]" if c.get("_confidence") == "low" else "[ok]"
        lines += [
            f"### {i}. {c.get('name', '(no name)')} {flag}",
            "",
            f"- **Category:** {cat_names.get(c.get('category'), c.get('category', '?'))}",
            f"- **Price:** {c.get('price', '?')}",
            f"- **URL:** {c.get('url', '-') or '-'}",
            f"- **Disciplines:** {', '.join(c.get('disciplines') or []) or '-'}",
            "",
            f"**Desc:** {c.get('desc', '-') or '-'}",
            "",
            f"**Strengths:** {c.get('strengths', '-') or '-'}",
            "",
            f"**Limits:** {c.get('limits', '-') or '-'}",
            "",
        ]
        if c.get("_missing"):
            lines.append(f"> Missing/invalid: {', '.join(c['_missing'])}")
            lines.append("")
        srcs = c.get("sources") or []
        if srcs:
            lines.append("**Sources to verify:**")
            lines += [f"- {s}" for s in srcs]
        else:
            lines.append("> No sources provided - verify manually before approving.")
        lines += ["", "---", ""]

    if notes:
        lines += ["## Pipeline notes", ""]
        lines += [f"- {n}" for n in notes]
        lines.append("")

    DIGEST_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote digest -> {DIGEST_MD}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    if "GEMINI_API_KEY" not in os.environ:
        sys.exit("GEMINI_API_KEY not set. Get a free key at "
                 "https://aistudio.google.com/apikey")

    existing = load_existing_tools()
    print(f"Loaded {len(existing)} existing tools.")

    raw = discover_candidates(existing)
    print(f"Model returned {len(raw)} raw candidates.")

    candidates, notes = clean_candidates(raw, existing)
    print(f"{len(candidates)} candidates after dedup/validate.")

    write_candidates(candidates)
    write_digest(candidates, notes, len(existing))

    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"candidate_count={len(candidates)}\n")


if __name__ == "__main__":
    main()

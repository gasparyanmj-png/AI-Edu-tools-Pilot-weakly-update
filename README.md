# Weekly Catalog Updater (Gemini edition)

Automated **discovery** of new AI/education tools for the AI Edu-Tools catalog,
with a **human review gate** before anything goes live. Uses Google Gemini
(free tier) with Google Search grounding — no paid API needed.

> **Design principle:** the robot finds and drafts; a human verifies and
> publishes. The academic-integrity flag is *never* set by the model.

---

## How it works

```
Monday 09:00 UTC (cron)
        │
        ▼
  updater/run.py ──► Gemini + Google Search ──► candidates.json + digest.md
        │
        ▼
  Pull Request opened automatically  ◄── you review here
        │
   (curator edits integrity flags in candidates.json, merges)
        │
        ▼
  updater/apply.py ──► splices APPROVED tools into index.html ──► GitHub Pages
```

1. **Discover** — `run.py` asks Gemini (with Google Search grounding) to find
   new tools across the five functional areas, excluding ones already in the
   catalog. Output is strict JSON in the catalog schema.
2. **Review** — A PR is opened with `candidates.json` (editable) and
   `digest.md` (readable). Every tool enters as `integrity: PENDING_REVIEW`.
3. **Approve** — In `candidates.json`, change `integrity` to
   `allowed` / `restricted` / `prohibited` and add an `integrityNote`.
4. **Apply** — On merge, `apply.py` splices only the approved tools into the
   `TOOLS` array in `index.html`. Pending tools stay in the queue.

---

## Setup (one time)

1. Copy `updater/` and `.github/workflows/weekly-update.yml` into your repo
   (the one serving GitHub Pages, alongside `index.html`).

2. **Get a free Gemini API key.** Go to https://aistudio.google.com/apikey,
   sign in with a Google account, click "Create API key." The free tier is
   more than enough for a once-a-week job.

3. **Add the key as a repo secret.**
   Settings → Secrets and variables → Actions → New repository secret
   - Name: `GEMINI_API_KEY`
   - Value: your key

4. **Let Actions open PRs.**
   Settings → Actions → General → Workflow permissions →
   "Read and write permissions" + "Allow GitHub Actions to create and approve
   pull requests."

5. Done. It runs every Monday, or trigger manually from the **Actions** tab
   (**Run workflow**).

---

## Running locally

```bash
pip install -r updater/requirements.txt
export GEMINI_API_KEY=...
python updater/run.py        # writes candidates.json + digest.md
# ...edit candidates.json: set integrity flags...
python updater/apply.py      # writes approved tools into index.html
```

---

## The review checklist (for the curator)

For each candidate in the digest:

- [ ] Open its **sources** and confirm the tool exists and the facts are right.
- [ ] Fix any low-confidence / missing fields in `candidates.json`.
- [ ] Decide the **integrity flag**:
  - `allowed` — self-study / learning tool, safe to use freely
  - `restricted` — thought-assistant only; cite it; no direct output generation
  - `prohibited` — must not be used for graded work
- [ ] Write a one-line `integrityNote` in Armenian, matching catalog style.
- [ ] Reject by leaving it `PENDING_REVIEW` or deleting the entry.

A tool with no `integrityNote`, or an invalid category/price, is **kept in the
queue** by `apply.py` rather than published — so a half-finished review can't
leak a bad entry onto the site.

---

## Tuning

- **Volume:** `MAX_CANDIDATES` in `run.py` (default 15).
- **Schedule:** the `cron` line in the workflow.
- **What it searches for:** `SEARCH_FOCUS` in `run.py`.
- **Model:** `MODEL` in `run.py` — `gemini-2.5-flash` (fast, free-friendly) or
  `gemini-2.5-pro` for higher quality.

---

## Notes specific to Gemini

- When Google Search grounding is on, the API can't also force a JSON schema,
  so the script asks for JSON in the prompt and parses it defensively
  (handles markdown fences, extra prose, etc.).
- Free-tier rate limits are per-minute and per-day; a weekly single call is
  nowhere near them. If you raise `MAX_CANDIDATES` a lot or run frequently,
  check your AI Studio quota.

---

## One honest note on the model name

The model is set to `gemini-2.5-flash` and the grounding tool name is based on
the current SDK (verified against `google-genai` version 2.8.0, which has it).
Google occasionally renames models, so if the first run errors on the model
name, that's the likely culprit — and it's a one-line fix in `run.py` (the
`MODEL` constant near the top).

---

## Why not fully automatic publishing?

The project's entire value proposition is *curation* and *integrity*. An
unreviewed tool with a wrong integrity flag is exactly the failure this project
exists to prevent. So discovery (the tedious part) is automated; the publishing
decision stays with a human. The PR *is* the audit trail.

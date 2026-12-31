# Graduate-Student Natural Workflow Demo (Synthetic Corpus)

All files in this folder are **100% synthetic** and require **zero CSV setup** or external API keys.
They illustrate the 4 connected graduate-student workflows in PaperRigor v0.9.2:

1. **Read & Synthesize (`papers/*.pdf` + `zotero_notes/*.md`)**
   ```bash
   paperrigor read synthesize papers/chen2024_hydrogel.pdf papers/patel2025_sensor.pdf --bib references.bib --output literature_review_outline.md --strength-out citation_strength.csv
   ```
   Generates an evidence-anchored `literature_review_outline.md` (with embedded Synthesis Matrix) and 3-column `citation_strength.csv`.

2. **Check a Word Draft (`draft_v2_revised.docx`)**
   ```bash
   paperrigor check draft_v2_revised.docx --bib references.bib --reading-notes zotero_notes/ --focus ai_risks
   ```
   Parses Word headings, Track Changes (`w:ins` kept / `w:del` excluded), Zotero CSL citations, and flags `CON-001` (`n = 15` vs `n = 18`) and `CIT-005` (`suggests` -> `conclusively proved`).
   Compare against `draft_v2_clean.docx` (0 P0/P1 findings under `--focus ai_risks`; only two P2 BibTeX hygiene reminders on the intentionally uncited `unused2020` entry in `references.bib`).

3. **Compare Draft Revisions (`draft_v1.docx` -> `draft_v2_revised.docx`)**
   ```bash
   paperrigor diff draft_v1.docx draft_v2_revised.docx --output summary_of_revisions.md
   ```
   Produces a copy-ready Advisor Revision Summary highlighting changed `n`, `mean +/- SD`, `p`-values, added `@patel2025`, and the silent epistemic tone upgrade on `@chen2024`.

4. **Extract Advisor Word Comments & Scaffold Replies (`draft_v2_revised.docx`)**
   ```bash
   paperrigor rebuttal scaffold draft_v2_revised.docx --output response_to_advisor.md
   paperrigor rebuttal check response_to_advisor.md --comments draft_v2_revised.docx
   ```
   Extracts `R1.1`–`R1.3` directly from `word/comments.xml` with exact section, paragraph, and highlighted text spans.

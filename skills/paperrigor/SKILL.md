---
name: paperrigor
description: Local-first scientific reading, literature synthesis, Word (.docx)/Markdown/LaTeX draft auditing, v1-to-v2 draft diffing, Word advisor comment rebuttal checking, honest BibTeX DOI verification, and decoupled recman bridge auditing via 20 MCP tools or CLI.
---

# PaperRigor v0.9.2 — Agent Skill

PaperRigor (`https://github.com/Kralie/PaperRigor`, maintained by **Kralie**; PolyForm Noncommercial 1.0.0 for code, CC BY-NC-SA 4.0 for original docs/examples) is a zero-dependency Python 3.10+ verification harness for graduate-student and AI-assisted research workflows.

**Division of labor**: Let the LLM draft and discuss; delegate deterministic PDF/Zotero multi-paper synthesis (`synthesize_reading_notes`), native `.docx`/`.md`/`.tex` cross-section drift (`CON-001`–`CON-003`), citation tone-shift checks (`CIT-005`), cross-format `v1→v2` draft diffing (`compare_manuscript_drafts`), Word advisor margin comment extraction & rebuttal coverage (`REB-001`–`REB-006`), honest DOI verification (`BIB-013`–`BIB-017` + `verification_coverage`), tiered numerical checks (L0 `audit-sheet` / L1 `metrics.json` / L2 `data_claims.csv`), and decoupled `recman` checks (`BRG-001`–`BRG-004`) to PaperRigor.

## High-Value Graduate Workflows (Start Here — Zero CSV Required)

1. **Read Papers (`.pdf` / Zotero `.md`) → Synthesis Matrix, Outline & `citation_strength.csv`**:
   - CLI: `paperrigor read synthesize paper1.pdf paper2.pdf --bib refs.bib -o outline.md --matrix-csv matrix.csv --strength-out citation_strength.csv`
   - MCP: `synthesize_reading_notes(notes_paths=[...], bib_path=..., lang="en"|"zh")`
   - Extracts page-anchored `L1`–`L5` cards (`p. N`), aligns PDF stems to `.bib` citekeys automatically, and emits a 3-column `citation_strength.csv` for Step 2.
2. **Audit a Word (`.docx`), Markdown, or LaTeX Draft (`ai_risks` Focus)**:
   - CLI: `paperrigor check draft.docx --profile ai_draft --focus ai_risks [--bib refs.bib] [--reading-notes citation_strength.csv] [--metrics metrics.json] [--recman-bridge evidence_bridge.csv]`
   - MCP: `audit_manuscript(manuscript_path="draft.docx", profile="ai_draft", focus="ai_risks", ...)`
   - Natively parses `.docx` headings, tables, Track Changes (`w:ins` kept, `w:del` excluded), and Zotero/Mendeley CSL citations; folds 13 surface-polish rules into `metrics.folded_surface_findings`.
3. **Compare Draft `v1` vs. `v2` & Export Advisor Revision Summary**:
   - CLI: `paperrigor diff draft_v1.docx draft_v2.docx --lang en|zh --summary-output advisor_summary.md`
   - MCP: `compare_manuscript_drafts(old_path=..., new_path=..., lang="en"|"zh")`
   - Tracks numeric shifts, added/removed citations, and citation tone upgrades (`L3→L1`) across `.docx`/`.md`/`.tex`.
4. **Word Advisor Margin Comments & Peer-Review Rebuttal**:
   - CLI: `paperrigor rebuttal scaffold commented_draft.docx --lang en -o reply.md` then `paperrigor rebuttal check reply.md --comments commented_draft.docx`
   - MCP: `rebuttal_studio(action="scaffold"|"check", comments_path="commented_draft.docx", ...)`
   - Parses `word/comments.xml` (`R1.1`–`R1.N`, author-grouped, section, anchor text) and audits 100% coverage (`REB-001`–`REB-006`).
5. **Honest Online DOI Verification (Explicit Opt-In) & Tiered Quantitative Checks**:
   - CLI: `paperrigor bib refs.bib --verify-online [--mailto you@org]` / MCP: `verify_bibtex_online(bib_path=...)` (`openWorldHint: true` — sole online tool). Missing DOIs on `@article`/`@inproceedings` report `BIB-017` (`P2` blind spot, never fake literature); always inspect `verification_coverage`.
   - L0 (no CSV): `paperrigor data audit-sheet draft.docx` / MCP `audit_data_claims(mode="audit_sheet", manuscript_path=...)`; L1 `metrics.json`; L2 `data_claims.csv` (never write a custom `.xlsx` parser).
   - `recman` bridge (read-only): `paperrigor bridge check evidence_bridge.csv --manuscript draft.md --scope auto [--recman-root /path]`.

## MCP Server & Tool Surface (Exact 20 Tools, 6 Resources, 5 Prompts)

- **Connect**: `codex mcp add paperrigor -- paperrigor mcp`, or `.mcp.json` / `.cursor/mcp.json` with `{"command": "paperrigor", "args": ["mcp"]}` (zero-install fallback: `PYTHONPATH=src python3 -m paperrigor mcp`).
- **Protocol**: MCP `2024-11-05`–`2026-07-28` (default `2025-11-25`), dual `content` + `structuredContent`. **19/20 tools are strictly local (`openWorldHint: false`)**; ONLY `verify_bibtex_online` sets `openWorldHint: true`.

| Tool | Mode | Purpose |
| :--- | :---: | :--- |
| `synthesize_reading_notes` | Local | Multi-paper `.pdf`/`.md`/`.csv` Synthesis Matrix, Review Outline & `citation_strength.csv` |
| `compare_manuscript_drafts` | Local | Cross-format `.docx`/`.md`/`.tex` `v1→v2` diff (numbers, citations, tone shifts, Advisor Summary) |
| `audit_manuscript` | Local | Full `.docx`/`.tex`/`.md` audit (72 rules, 8 profiles, `focus`, `CON-001..003`, `CIT-005`, L1/L2 data, `BRG-001..004`) |
| `audit_data_claims` | Local | L0 `mode="audit_sheet"` (`.docx`/`.md`/`.tex`), L1 `metrics.json`, or L2 `data_claims.csv` (`DAT-001`–`DAT-006`) |
| `scaffold_data_claims` | Local | Scaffold `kind="data_claims_csv"` (from CSV/TSV/JSON) or `kind="metrics_json"` |
| `audit_bibtex` | Local | Local BibTeX hygiene (`BIB-001`–`BIB-012`), `CIT-001`/`CIT-002`, optional `fix=true` |
| `verify_bibtex_online` | **Online** | Opt-in Crossref/OpenAlex DOI check (`BIB-013`–`BIB-017`, `verification_coverage`, `network_audit`; DOIs only) |
| `decode_academic_text` | Local | L1–L5 epistemic classifier + `RDG-001`–`RDG-006` reading traps |
| `scaffold_reading_note` | Local | 3-layer Zotero/Obsidian note template keyed by `citekey` |
| `import_reading_notes` | Local | Parse Zotero/Obsidian Markdown or 3-col `citation_strength.csv`; safe-append to ledger |
| `query_reading_bank` | Local | 24-sentence curated reading bank & L1–L5 scale |
| `query_phrasebank` | Local | Bilingual (EN/ZH) academic phrasebank (`category="all"` supported) |
| `audit_evidence_ledger` | Local | Audit 9-column `evidence_ledger.csv` (`EVD-001`–`EVD-007`) |
| `init_evidence_ledger` | Local | Create canonical `evidence_ledger.csv` (`empty=true` for header-only) |
| `audit_terminology` | Local | Standalone `terminology.csv` consistency check (`TRM-001`) |
| `rebuttal_studio` | Local | `action="scaffold"|"check"` from Word `.docx` margin comments or plain-text reports (`REB-001`–`REB-006`) |
| `generate_checklist` | Local | Profile-aware pre-submission checklist (Markdown/CSV) |
| `list_rules_and_profiles` | Local | Live catalog of all 72 rules, 8 profiles, and focus allowlist |
| `init_workspace` | Local | Scaffold `paperrigor.toml`, starter files, and multi-client agent configs |
| `get_agent_config` | Local | Render MCP/skill configs for `codex`, `claude`, `cursor`, `agents-md`, `zero-install`, `all` |

**Resources**: `paperrigor://rules`, `paperrigor://profiles`, `paperrigor://reading/bank`, `paperrigor://reading/scale`, `paperrigor://phrasebank`, `paperrigor://schemas`.
**Prompts**: `deep_read_excerpt`, `audit_and_fix_manuscript`, `calibrate_citation_strength`, `draft_rebuttal_response`, `verify_quantitative_claims`.

## Compact Canonical Schemas

- **`citation_strength.csv` (3-col light `CIT-005`)**: `citekey,max_strength,source_quote_or_note` (`max_strength`: `L1`–`L5`; auto-generated by `synthesize_reading_notes`).
- **`metrics.json` (L1 minimal)**: flat `{"sample_n": {"value": 8, "unit": "", "op": "count", "anchor": "valid samples"}}` or `{"schema_version": "1.0", "metrics": {...}}` (`op`: `count|value|mean_sd|median_iqr|range|pct`).
- **`data_claims.csv` (L2, 13 cols)**: `claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes` (`pct` evaluates `filter` within `denominator_filter`).
- **`evidence_ledger.csv` (9 cols)**: `claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes` (`source_ref`: `bib:<key>`, `file:<rel>`, `recman:<id>`).
- **`evidence_bridge.csv` (`recman v0.6+`, 12 or 17 cols)**: `file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256_12,supersedes,record_status,sync_status,superseded_by` (+ optional full 64-hex `sha256`, `manuscript_scope`, `exported_at_utc`).
- **`terminology.csv`**: `preferred_term,forbidden_aliases,note` (`forbidden_variants`/`aliases` also accepted).

## Privacy & Boundary Contract

- 19/20 MCP tools and all default CLI commands run 100% locally (`paperrigor.registry` is lazy-imported). All file reads are root-confined; `.docx`/`.pdf` parsers enforce `25 MiB` / `200`-page limits and reject XML `DOCTYPE`/`ENTITY`.
- Only explicit `verify_bibtex_online` / `bib --verify-online` contacts Crossref/OpenAlex, sending **DOI strings only**—never manuscript text, `.docx`/`.pdf` files, tables, notes, or paths.

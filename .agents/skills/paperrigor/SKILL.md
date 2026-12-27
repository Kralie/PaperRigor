---
name: paperrigor
description: Deterministic local-first scientific reading-to-writing verification workbench for graduate researchers (epistemic L1-L5 decoding, Zotero/Obsidian note bridge, LaTeX/Markdown rigor auditing, opt-in quantitative claim vs. CSV/TSV/JSON source verification, BibTeX hygiene & opt-in Crossref/OpenAlex DOI verification, claim-evidence ledger auditing, terminology checks, phrasebank, and peer-review rebuttal checking) via 18 MCP tools or CLI.
---

# PaperRigor v0.7.1 — Scientific Reading-to-Writing & Quantitative Verification Skill

PaperRigor (maintained by **Kralie** at `https://github.com/Kralie/PaperRigor`; PolyForm Noncommercial 1.0.0 for code, CC BY-NC-SA 4.0 for original docs/examples) complements LLM coding and writing agents (OpenAI Codex CLI, Claude Code, Cursor, Gemini CLI) with **deterministic, reproducible, local-first verification** across the graduate research lifecycle: **Read → Evidence → Data → Write → Revise**.

> **Division of Labor**: Let the LLM handle drafting, brainstorming, and prose fluency; delegate exact line-numbered rule enforcement, opt-in prose-to-source quantitative checking (`DAT-001`–`DAT-006`, e.g., catching `n=7` vs. source `n=8` or `pp` vs. `%`), LaTeX/Markdown cross-reference checking, BibTeX syntax/macro preservation, claim-evidence ledger validation, reading-to-writing epistemic calibration (`CIT-005`), and explicit opt-in Crossref/OpenAlex DOI existence & retraction checks (`BIB-013`–`BIB-016`) to PaperRigor.

## Interface Options (Three Ways In)

1. **Stdio MCP Server (18 Direct Tools, 6 Resources, 5 Prompts)**:
   - **Codex CLI**: `codex mcp add paperrigor -- paperrigor mcp` (or `.codex/config.toml` + `.agents/skills/paperrigor/SKILL.md` + `AGENTS.md`)
   - **Claude Code**: `.mcp.json` (`{"mcpServers": {"paperrigor": {"command": "paperrigor", "args": ["mcp"]}}}`) + `.claude/skills/paperrigor/SKILL.md` + `CLAUDE.md`
   - **Cursor**: `.cursor/mcp.json` (`{"mcpServers": {"paperrigor": {"command": "paperrigor", "args": ["mcp"]}}}`) + `.agents/skills/paperrigor/SKILL.md`
   - **Zero-install fallback**: `python3 -m paperrigor mcp` with `PYTHONPATH=/path/to/paperrigor/src`
2. **CLI (Shell / Makefile / GitHub Actions SARIF)**:
   - `paperrigor read decode excerpt.txt --format json` (or `--text "..."`)
   - `paperrigor read note <citekey> --title "..." --layer 2 --lang en`
   - `paperrigor read import notes/literature --to-ledger evidence_ledger.csv --append`
   - `paperrigor read bank --module all --format json`
   - `paperrigor data init data_claims.csv --empty`
   - `paperrigor data scaffold data/trials.csv --filter "status==valid" -o data_claims.csv`
   - `paperrigor data check data_claims.csv --manuscript manuscript.md --format json`
   - `paperrigor check manuscript.tex --bib references.bib --ledger evidence_ledger.csv --data-claims data_claims.csv --terminology terminology.csv --reading-notes notes/literature --profile optica --format json`
   - `paperrigor bib references.bib --fix --strip-internal-notes -o references_clean.bib`
   - `paperrigor bib references.bib --verify-online --cache .paperrigor_doi_cache.json --format json`
   - `paperrigor evidence --init evidence_ledger.csv` / `paperrigor evidence evidence_ledger.csv --bib references.bib --format json`
   - `paperrigor rebuttal scaffold reviewer_comments.txt --lang en -o rebuttal.md`
   - `paperrigor rebuttal check rebuttal.md --comments reviewer_comments.txt --manuscript manuscript.tex --format json`
   - `paperrigor checklist --profile optica --manuscript manuscript.tex --bib references.bib --data-claims data_claims.csv --rebuttal rebuttal.md`
   - `paperrigor phrasebank --format json` / `paperrigor rules --format json` / `paperrigor profiles --format json`
3. **Local Loopback Browser Workbench**:
   - `paperrigor serve` (binds to `127.0.0.1:8765`, zero outbound HTTP)

## Complete MCP Tool Catalog (18 Directly Callable Tools)

All MCP tools negotiate MCP `2024-11-05`–`2026-07-28` (default `2025-11-25`) and return **both** JSON text (`content`) and typed `structuredContent`, plus `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`). **17 of 18 tools are strictly local (`openWorldHint: false`)**; ONLY `verify_bibtex_online` sets `openWorldHint: true`.

| Tool Name | Mode | Key Purpose |
| :--- | :---: | :--- |
| `decode_academic_text` | Local | Classify sentences on `L1`–`L5` epistemic scale + flag `RDG-001`–`RDG-006` |
| `scaffold_reading_note` | Local | Generate a 3-layer Zotero/Obsidian Markdown note keyed by `citekey` |
| `import_reading_notes` | Local | Parse Zotero/Obsidian Markdown notes into `ReadingCard`s; optional safe `--append` export to `evidence_ledger.csv` |
| `query_reading_bank` | Local | Query the 24-sentence curated reading bank (`syntax`/`hedge`/`result`/`equation`) & `L1`–`L5` scale |
| `query_phrasebank` | Local | Query the bilingual (EN/ZH) academic phrasebank (`PHR-01`..`PHR-06`; omit `category` or pass `"all"` for all) |
| `audit_manuscript` | Local | Audit `.tex`/`.md` manuscripts (auto-discovers `paperrigor.toml` & companions including optional `data_claims_file` unless `no_config=true`; supports `CIT-005`, `TRM-001`, and `DAT-001`–`DAT-006`) |
| `audit_data_claims` | Local | Opt-in deterministic verification of quantitative claims in `data_claims.csv` against local CSV/TSV/JSON tables and explicitly tagged/anchored manuscript spans (`DAT-001`–`DAT-006`) |
| `scaffold_data_claims` | Local | Generate a starter or source-derived `data_claims.csv` from a local CSV/TSV/JSON table (supports `row_filter`, `empty`, and optional `output_path`) |
| `audit_bibtex` | Local | Run local BibTeX hygiene (`BIB-001`–`BIB-012`), manuscript cross-check (`CIT-001`/`CIT-002`), or `fix=true` normalization |
| `verify_bibtex_online` | **Opt-In Online** | Online-only DOI check via Crossref & OpenAlex (`BIB-013`–`BIB-016`, separated from local `audit_bibtex`); sends DOI strings only; returns `network_audit` |
| `audit_evidence_ledger` | Local | Audit a Claim–Evidence Provenance Ledger CSV (`EVD-001`–`EVD-007`) |
| `init_evidence_ledger` | Local | Return or write a canonical `evidence_ledger.csv` (pass `empty=true` / CLI `--empty` for a clean header-only CSV before importing notes) |
| `audit_terminology` | Local | Standalone terminology consistency audit (`TRM-001`) from `terminology.csv` or inline rows |
| `rebuttal_studio` | Local | `action="scaffold"` (point-by-point response template) or `action="check"` (`REB-001`–`REB-006`, supports `Comment 1.1` / `R1.1` headings) |
| `generate_checklist` | Local | Generate profile-aware pre-submission checklist (Markdown or CSV) |
| `list_rules_and_profiles` | Local | List all 64 built-in rules (`ABS`/`INT`/`CLM`/`PRV`/`FIG`/`CIT`/`TRM`/`BIB`/`EVD`/`RDG`/`REB`/`DAT`) and 7 venue profiles |
| `init_workspace` | Local | Scaffold a PaperRigor project workspace (`paperrigor.toml`, starter ledger/terminology/bib/note, and optional multi-client agent configs) |
| `get_agent_config` | Local | Render ready-to-paste MCP/skill configuration for `codex`, `claude`, `cursor`, `agents-md`, `zero-install`, or `all` |

**MCP Resources (6)**: `paperrigor://rules`, `paperrigor://profiles`, `paperrigor://reading/bank`, `paperrigor://reading/scale`, `paperrigor://phrasebank`, `paperrigor://schemas`.
**MCP Prompts (5)**: `deep_read_excerpt`, `audit_and_fix_manuscript`, `calibrate_citation_strength`, `draft_rebuttal_response`, `verify_quantitative_claims`.

## Required File Schemas (Avoid Schema Surprises)

- **`data_claims.csv` (opt-in quantitative verification manifest, 13 canonical columns)**:
  `claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes`
  - Required columns: `claim_id`, `source_file` (relative path confined inside workspace), `op` (`count`, `n`, `nunique`, `cell`, `sum`, `mean`, `sd`, `sd_pop`, `se`, `median`, `iqr`, `min`, `max`, `range`, `mean_sd`, `median_iqr`, `pct`). For `op=pct`, `filter` is evaluated strictly within `denominator_filter` (`denominator_filter AND filter`).
  - `rounding_mode`: `standard` (default: accepts IEEE half-even or half-up at the reported decimal precision), `half_up`, `half_even`, `half_down`, `truncate`, `exact` (default for integer counts), `abs:<tol>`, or `rel:<tol>`.
  - Explicit manuscript binding (zero unconstrained prose guessing): add an invisible comment tag on each manuscript sentence (`% pr:claim=ID` in LaTeX or `<!-- pr:claim=ID -->` in Markdown; supports repeated occurrences such as Abstract + Methods), or set a unique clause-level `manuscript_anchor`. Custom `manuscript_pattern` on composite ops (`mean_sd`, `range`, `median_iqr`) must capture all required numeric components (positional/named groups or a span containing the full expression) or PaperRigor emits `DAT-002`. Unbound prose numbers (e.g., cited prior work `n = 7` or untagged subgroups) are never force-matched; ambiguous spans abstain cleanly (`DAT-005`).
- **`evidence_ledger.csv` (9 canonical columns)**:
  `claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes`
  - `evidence_tier`: `MEASURED` | `CALIBRATED_SIM` | `LITERATURE` | `DATASHEET` | `UNVERIFIED_DESIGN`
  - `reading_depth`: `PRIMARY_DATA` | `MODEL_RUN` | `FULL_TEXT` | `ABSTRACT_ONLY` | `DATASHEET_SPEC` | `DESIGN_DOC`
  - `verification_status`: `VERIFIED` | `PENDING_EXPERIMENT` | `NEEDS_FULLTEXT` | `CONFLICT`
  - Tip: initialize a clean header-only ledger with `init_evidence_ledger(output_path="evidence_ledger.csv", empty=true)` or `paperrigor evidence --init evidence_ledger.csv --empty` before importing your own notes.
  - Safe-append guard: `import_reading_notes` / `read import --to-ledger --append` refuses to append into a CSV whose headers do not match the canonical schema (preventing silent column loss).
- **`terminology.csv` (canonical columns)**:
  `preferred_term,forbidden_aliases,note` (aliases pipe-separated, e.g., `relative humidity|RH drift`; synonym headers `forbidden_variants` / `aliases` are also accepted).
- **`paperrigor.toml`**:
  Put keys under `[paperrigor]` (top-level keys are also accepted for compatibility; optional `data_claims_file = "data_claims.csv"`) and custom rules under `[[custom_rules]]`.

## Privacy & Network Contract

- All 17 local MCP tools and all default CLI commands run **100% locally** (`paperrigor.registry` is never imported in default execution). All `data_claims.csv` `source_file` paths are strictly confined within the workspace base directory (`DAT-001` blocks absolute paths and `..` traversal).
- Only explicit opt-in `verify_bibtex_online` / `paperrigor bib --verify-online` performs HTTPS GET requests to public Crossref (`api.crossref.org`) and OpenAlex (`api.openalex.org`) endpoints, sending **only public DOI strings**—never unpublished manuscript text, local tables, file paths, or reading notes.
- When registries are unreachable (offline/sandboxed or transient failure), PaperRigor emits `BIB-016` (`P2`) and explicit `network_audit` metadata (`network_status`, `domains_contacted`, `dois_queried_online`) instead of silently reporting a clean verification.

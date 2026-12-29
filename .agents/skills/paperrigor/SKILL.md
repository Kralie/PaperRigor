---
name: paperrigor
description: Deterministic local-first scientific rigor workbench for AI-assisted drafting: honest BibTeX DOI verification & coverage, citation tone-shift checks (CIT-005), zero-CSV cross-section consistency (CON-001..003), 5-min manual audit sheets (L0), optional metrics.json (L1) / data_claims.csv (L2), decoupled recman bridge (BRG-001..004), and rebuttal auditing via 18 MCP tools or CLI.
---

# PaperRigor v0.8.1 — Agent Skill

PaperRigor (`https://github.com/Kralie/PaperRigor`, maintained by **Kralie**; PolyForm Noncommercial 1.0.0 for code, CC BY-NC-SA 4.0 for original docs/examples) is a zero-dependency Python 3.10+ verification harness for LLM writing/coding agents.

**Division of labor**: Let the LLM draft and edit; delegate deterministic citation verification (`BIB-013`–`BIB-017` + `verification_coverage`), epistemic tone-shift checks (`CIT-005`), zero-CSV cross-section revision consistency (`CON-001`–`CON-003`), tiered numerical verification (L0 `audit-sheet` / L1 `metrics.json` / L2 `data_claims.csv`), decoupled `recman` snapshot checks (`BRG-001`–`BRG-004`), and rebuttal coverage (`REB-001`–`REB-006`) to PaperRigor.

## High-Value Workflows (Start Here)

1. **AI-Draft High-Risk Audit (zero CSV required)**:
   - CLI: `paperrigor check manuscript.md --profile ai_draft --focus ai_risks [--bib refs.bib] [--reading-notes citation_strength.csv] [--metrics metrics.json] [--recman-bridge evidence_bridge.csv]`
   - MCP: `audit_manuscript(manuscript_path=..., profile="ai_draft", focus="ai_risks", ...)`
   - Folds 13 surface-polish rules into `metrics.folded_surface_findings` so real citation, tone-shift, consistency, and evidence risks stand out.
2. **Honest Online Citation Verification (explicit opt-in)**:
   - CLI: `paperrigor bib refs.bib --verify-online [--mailto you@org]`
   - MCP: `verify_bibtex_online(bib_path=...)` (`openWorldHint: true` — sole online tool)
   - Never treats missing DOI as fake literature (`BIB-017` `P2` blind spot for `@article`/`@inproceedings`; non-DOI types like `@book`/`@phdthesis`/`@misc` & `submitted`/`in prep` cleanly exempt). Always inspect `verification_coverage` — never treat unverified entries as `PASS`.
3. **Zero-CSV 5-Minute Manual Number Checklist (L0) & Optional L1/L2 Checks**:
   - L0 (no CSV): `paperrigor data audit-sheet manuscript.md` or MCP `audit_data_claims(mode="audit_sheet", manuscript_path=...)`
   - L1 (minimal key-value): `paperrigor data init metrics.json --metrics` / `paperrigor check manuscript.md --metrics metrics.json` or MCP `audit_data_claims(metrics_path=..., manuscript_path=...)`
   - L2 (CSV/TSV/JSON tables): `paperrigor data check data_claims.csv --manuscript manuscript.md` or MCP `audit_data_claims(data_claims_path=..., manuscript_path=...)`
   - Never build a custom `.xlsx` parser; route non-CSV users to L0 `audit-sheet` or L1 `metrics.json`.
4. **Decoupled `recman` Evidence Bridge (read-only)**:
   - CLI: `paperrigor bridge check evidence_bridge.csv --manuscript manuscript.md --scope auto [--recman-root /path]`
   - MCP: pass `recman_bridge_path` (or `recman_bridge_text`), `recman_bridge_scope`, `recman_bridge_max_age_hours`, optional `recman_root` to `audit_manuscript`.
   - Join keys: `recman:<id>` / `claim_id` / `file:<rel_path>` / `data_claims.csv` `source_file` / `% pr:recman=<ID>` / `cite_keys`.

## MCP Server & Tool Surface (Exact 18 Tools, 6 Resources, 5 Prompts)

- **Connect**: `codex mcp add paperrigor -- paperrigor mcp`, or `.mcp.json` / `.cursor/mcp.json` with `{"command": "paperrigor", "args": ["mcp"]}` (zero-install fallback: `PYTHONPATH=src python3 -m paperrigor mcp`).
- **Protocol**: MCP `2024-11-05`–`2026-07-28` (default `2025-11-25`), dual `content` + `structuredContent`. **17/18 tools are strictly local (`openWorldHint: false`)**; ONLY `verify_bibtex_online` sets `openWorldHint: true`.

| Tool | Mode | Purpose |
| :--- | :---: | :--- |
| `audit_manuscript` | Local | Full `.tex`/`.md` audit (72 rules, 8 profiles, `focus`, `CON-001..003`, `CIT-005`, L1 `metrics.json`, L2 `data_claims.csv`, `BRG-001..004`, auto-discovers `paperrigor.toml`) |
| `audit_data_claims` | Local | L0 `mode="audit_sheet"`, L1 `metrics_path`/`metrics_text`, or L2 `data_claims_path`/`data_claims_text` (`DAT-001`–`DAT-006`) |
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
| `rebuttal_studio` | Local | `action="scaffold"` or `action="check"` (`REB-001`–`REB-006`) |
| `generate_checklist` | Local | Profile-aware pre-submission checklist (Markdown/CSV) |
| `list_rules_and_profiles` | Local | Live catalog of all 72 rules, 8 profiles, and focus allowlist |
| `init_workspace` | Local | Scaffold `paperrigor.toml`, starter files, and multi-client agent configs |
| `get_agent_config` | Local | Render MCP/skill configs for `codex`, `claude`, `cursor`, `agents-md`, `zero-install`, `all` |

**Resources**: `paperrigor://rules`, `paperrigor://profiles`, `paperrigor://reading/bank`, `paperrigor://reading/scale`, `paperrigor://phrasebank`, `paperrigor://schemas`.
**Prompts**: `deep_read_excerpt`, `audit_and_fix_manuscript`, `calibrate_citation_strength`, `draft_rebuttal_response`, `verify_quantitative_claims`.

## Compact Canonical Schemas

- **`citation_strength.csv` (3-col light `CIT-005`)**: `citekey,max_strength,source_quote_or_note` (`max_strength`: `L1`–`L5`).
- **`metrics.json` (L1 minimal)**: flat `{"sample_n": {"value": 8, "unit": "", "op": "count", "anchor": "valid samples"}}` or `{"schema_version": "1.0", "metrics": {...}}` (`op`: `count|value|mean_sd|median_iqr|range|pct`); bind with paired `<!-- pr:metric=KEY -->val<!-- /pr:metric -->`, trailing `% pr:metric=KEY` / `<!-- pr:metric=KEY -->` on the metric's own sentence/line, or `anchor`.
- **`data_claims.csv` (L2, 13 cols)**: `claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes` (bind with `% pr:claim=ID` / `<!-- pr:claim=ID -->`; `pct` evaluates `filter` within `denominator_filter`).
- **`evidence_ledger.csv` (9 cols)**: `claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes` (`source_ref` accepts `bib:<key>`, `file:<rel>`, `recman:<id>`).
- **`evidence_bridge.csv` (`recman v0.6+`, 12 cols + optional `sha256`, `manuscript_scope`, `exported_at_utc`)**: `file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256_12,supersedes,record_status,sync_status,superseded_by` (full 64-hex `sha256` prioritized when present; contradictions vs `sha256_12` flagged as `BRG-003`).
- **`terminology.csv`**: `preferred_term,forbidden_aliases,note` (`forbidden_variants`/`aliases` also accepted).

## Privacy & Boundary Contract

- 17/18 MCP tools and all default CLI commands run 100% locally (`paperrigor.registry` is lazy-imported). All file reads (`\input`, `file:`, `source_file`, `--recman-root`) are root-confined.
- Only explicit `verify_bibtex_online` / `bib --verify-online` contacts Crossref/OpenAlex, sending **DOI strings only**—never manuscript text, tables, notes, or paths.

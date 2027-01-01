---
name: paperrigor
description: Local-first full-lifecycle scientific evidence & quality workbench: pre-writing Claim Graphs, PDF/Zotero synthesis, .docx/.md/.tex statistical/table/citation auditing, v1-to-v2 diff, 3-way peer-review closure, and edit-resilient multi-agent review ledger via 24 MCP tools or CLI.
---

# PaperRigor v0.10.0 — Agent Skill

PaperRigor (`https://github.com/Kralie/PaperRigor`, maintained by **Kralie**; PolyForm Noncommercial 1.0.0 for code, CC BY-NC-SA 4.0 for original docs/examples) is a zero-dependency Python 3.10+ verification harness across the full scientific paper lifecycle.

**Division of labor**: Let LLMs draft, critique, and reason semantically; delegate deterministic PDF/Zotero synthesis (`synthesize_reading_notes`), pre-writing Claim Graph verification (`CGH-001`–`CGH-005`), native `.docx`/`.md`/`.tex` statistical recalculation (`STT-001`–`STT-003`), table consistency (`TBL-001`–`TBL-002`), cross-section drift (`CON-001`–`CON-004`), citation tone alignment (`CIT-005`), 3-way peer-review closure (`REV-001`–`REV-004`), edit-resilient multi-agent ledger coordination (`review_ledger.json`), honest DOI checks (`BIB-013`–`BIB-017`), and decoupled `recman` bridge verification (`BRG-001`–`BRG-004`) to PaperRigor.

## Full-Lifecycle Workflows (4 Pillars)

1. **Pre-Writing — Read Papers & Build Claim Graph (`CGH-001`–`CGH-005`)**:
   - Synthesize PDFs/Zotero notes: `paperrigor read synthesize p1.pdf p2.pdf --bib refs.bib -o outline.md --strength-out citation_strength.csv` (MCP: `synthesize_reading_notes`).
   - Scaffold & verify pre-writing evidence graph: `paperrigor claim-graph scaffold --cards notes/ --bib refs.bib -o claim_graph.json`, then `paperrigor claim-graph check claim_graph.json --bib refs.bib` (MCP: `scaffold_claim_graph` [RW] / `audit_claim_graph` [RO]). Export Markdown outline, Mermaid, or `citation_strength.csv`.
2. **In-Writing — Audit Draft, Stats & Tables (`STT`, `TBL`, `CON-001`–`CON-004`, `CIT-005`)**:
   - CLI: `paperrigor check draft.docx --focus ai_risks [--bib refs.bib] [--reading-notes citation_strength.csv] [--claim-graph claim_graph.json] [--metrics metrics.json] [--recman-bridge evidence_bridge.csv]`
   - MCP: `audit_manuscript(manuscript_path="draft.docx", profile="ai_draft", focus="ai_risks", ...)`
   - Automatically checks pure-stdlib `t`/`F`/`chi2`/`r`/`z` p-values, Markdown/LaTeX/Word tables, cross-section `n`/metric drift, and non-significant spin advisories (`CON-004`); L0 zero-CSV checklist via `paperrigor data audit-sheet` / `audit_data_claims(mode="audit_sheet")`.
3. **Revision Closure — Diff `v1→v2` & Verify 3-Way Closure (`REV-001`–`REV-004`, `REB-001`–`REB-006`)**:
   - Diff: `paperrigor diff v1.docx v2.docx --summary-output summary.md` (MCP: `compare_manuscript_drafts`).
   - Rebuttal & 3-way closure: `paperrigor rebuttal scaffold commented.docx -o reply.md`, then `paperrigor closure commented.docx reply.md --v1 v1.docx --v2 v2.docx --bib refs.bib --ledger .paperrigor/review_ledger.json` (MCP: `rebuttal_studio` + read-only `audit_revision_closure`). Catches phantom edits, unchanged-`v1` quotes, quote drift, unsubstantiated disagreements, and `v2` regressions.
4. **Multi-Agent Continuous Review — Persistent Ledger & Honest DOI Check**:
   - Sync/adjudicate/handoff: `paperrigor ledger sync draft.md --rev v2`, `paperrigor ledger handoff --role stats_agent`, `paperrigor ledger adjudicate <id> waived --rationale "..."` (MCP: `collaborate_review_ledger`).
   - Agent findings require Tier 1–3 verbatim manuscript quote grounding and are isolated from `P0` (`origin="agent"` capped at `P1` until human promotion).
   - Opt-in online DOI check: `paperrigor bib refs.bib --verify-online` / MCP `verify_bibtex_online` (`openWorldHint: true` — sole online tool; sends DOIs only; inspect `verification_coverage`).

## MCP Server & Tool Surface (24 Tools, 6 Resources, 5 Prompts)

- **Connect**: `codex mcp add paperrigor -- paperrigor mcp`, or `.mcp.json` / `.cursor/mcp.json` (`{"command": "paperrigor", "args": ["mcp"]}`).
- **Protocol**: MCP `2024-11-05`–`2026-07-28` (default `2025-11-25`), dual `content` + `structuredContent`. **23/24 tools are strictly local (`openWorldHint: false`)**; ONLY `verify_bibtex_online` sets `openWorldHint: true`.

| Tool | Mode | Purpose |
| :--- | :---: | :--- |
| `synthesize_reading_notes` | Local | Multi-paper `.pdf`/`.md`/`.csv` Synthesis Matrix, Outline & `citation_strength.csv` |
| `scaffold_claim_graph` | Local (RW) | Build starter `claim_graph.json` from reading cards, BibTeX, data claims, or bridge |
| `audit_claim_graph` | Local (RO) | Audit pre-writing Claim Graph (`CGH-001`–`CGH-005`) + Markdown/Mermaid export |
| `audit_manuscript` | Local (RO) | Full `.docx`/`.tex`/`.md` audit (87 rules, 8 profiles, `STT`/`TBL`/`CON`/`CIT-005`/`BRG`) |
| `compare_manuscript_drafts` | Local (RO) | Cross-format `v1→v2` diff (numbers, citations, tone shifts, Advisor Summary) |
| `audit_revision_closure` | Local (RO) | 3-way `comments + response + v1 + v2` closure check (`REV-001`–`REV-004`) |
| `collaborate_review_ledger` | Local (RW) | Persistent `.paperrigor/review_ledger.json` (`sync`, `status`, `submit_agent_findings`, `adjudicate`, `handoff`, `record_closure`) |
| `audit_data_claims` | Local (RO) | L0 `mode="audit_sheet"`, L1 `metrics.json`, or L2 `data_claims.csv` (`DAT-001`–`DAT-006`) |
| `scaffold_data_claims` | Local (RW) | Scaffold `data_claims.csv` or `metrics.json` from local CSV/TSV/JSON |
| `audit_bibtex` | Local | Local BibTeX hygiene (`BIB-001`–`BIB-012`), `CIT-001`/`002`, optional `fix=true` |
| `verify_bibtex_online` | **Online** | Opt-in Crossref/OpenAlex DOI check (`BIB-013`–`BIB-017`, `verification_coverage`; DOIs only) |
| `decode_academic_text` | Local (RO) | L1–L5 epistemic classifier + `RDG-001`–`RDG-006` reading traps |
| `scaffold_reading_note` | Local (RW) | 3-layer Zotero/Obsidian note template keyed by `citekey` |
| `import_reading_notes` | Local | Parse Zotero/Obsidian notes or `citation_strength.csv`; safe-append to ledger |
| `query_reading_bank` | Local (RO) | 24-sentence curated reading bank & L1–L5 scale |
| `query_phrasebank` | Local (RO) | Bilingual (EN/ZH) academic phrasebank (`category="all"` supported) |
| `audit_evidence_ledger` | Local (RO) | Audit 9-column `evidence_ledger.csv` (`EVD-001`–`EVD-007`) |
| `init_evidence_ledger` | Local (RW) | Create canonical `evidence_ledger.csv` (`empty=true` for header-only) |
| `audit_terminology` | Local (RO) | Standalone `terminology.csv` consistency check (`TRM-001`) |
| `rebuttal_studio` | Local | `scaffold` / `check` from Word `.docx` margin comments or text (`REB-001`–`REB-006`) |
| `generate_checklist` | Local (RO) | Profile-aware pre-submission checklist (Markdown/CSV) |
| `list_rules_and_profiles` | Local (RO) | Live catalog of all 87 rules, 8 profiles, and canonical schemas |
| `init_workspace` | Local (RW) | Scaffold `paperrigor.toml`, starter files, and multi-client agent configs |
| `get_agent_config` | Local (RO) | Render MCP/skill configs for `codex`, `claude`, `cursor`, `agents-md`, `zero-install`, `all` |

**Resources**: `paperrigor://rules`, `paperrigor://profiles`, `paperrigor://reading/bank`, `paperrigor://reading/scale`, `paperrigor://phrasebank`, `paperrigor://schemas`.
**Prompts**: `deep_read_excerpt`, `audit_and_fix_manuscript`, `calibrate_citation_strength`, `draft_rebuttal_response`, `verify_quantitative_claims`.

## Compact Canonical Schemas

- **`claim_graph.json`**: `{"schema_version": "1.0", "manuscript_id": "...", "research_questions": [...], "claims": [{"id", "question_id", "statement", "target_section", "epistemic_level", "requires_data", "manuscript_anchor"}], "evidence_nodes": [{"id", "kind", "source_ref", "source_epistemic_level"}], "edges": [{"from", "to", "relation", "addressed_in_claim"}]}`.
- **`review_ledger.json`** (`.paperrigor/review_ledger.json`): `schema_version`, `manuscript_id`, `revisions`, `revision_rounds`, `entries` (each with `finding_id`, `origin`, `rule_id`, `severity`, `status`, `anchor`, `fingerprint`, `evidence_sha12`, `adjudication`, `history`).
- **`citation_strength.csv`**: `citekey,max_strength,source_quote_or_note` (`L1`–`L5`).
- **`metrics.json` (L1)**: `{"metric_key": {"value": 8, "unit": "", "op": "count", "anchor": "..."}}`.
- **`data_claims.csv` (L2, 13 cols)**: `claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes`.
- **`evidence_bridge.csv` (`recman v0.6+`, 12/17 cols)**: read-only snapshot (`file_id,evidence_id,cite_keys,...,sha256_12,...` + optional 64-hex `sha256`).

## Privacy & Boundary Contract

- **23/24 MCP tools** and all default CLI commands run 100% locally (`paperrigor.registry` is lazy-imported). All file reads are workspace-confined; `.docx`/`.pdf` parsers enforce `25 MiB` / `200`-page limits and reject XML `DOCTYPE`/`ENTITY`.
- Only `verify_bibtex_online` / `bib --verify-online` contacts Crossref/OpenAlex, sending **DOI strings only**—never manuscript text, `.docx`/`.pdf` files, tables, notes, or paths.

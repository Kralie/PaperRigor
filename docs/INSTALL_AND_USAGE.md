# Installation & Usage Guide (v0.7.1)

## 1. Requirements & Installation (Offline or Online)

PaperRigor is maintained by **Kralie** (`https://github.com/Kralie/PaperRigor`). Original software is licensed under PolyForm Noncommercial License 1.0.0 (`LICENSE`), and original documentation/examples are licensed under CC BY-NC-SA 4.0 (`LICENSE-DOCS`). PaperRigor requires **Python 3.10+** and has **zero external runtime dependencies** (Python Standard Library only).

### Path A — Prebuilt Universal Wheel (Recommended for Offline End Users)

Download the companion `paperrigor-0.7.1-py3-none-any.whl` release artifact (distributed alongside the `.zip`/`.tar.gz` source archives) and install without internet access or any `setuptools` upgrade:

```bash
pip install --no-index paperrigor-0.7.1-py3-none-any.whl
paperrigor --version
```

### Path B — Source Archive Installation (`.zip` / `.tar.gz` or Git Clone)

Source builds declare PEP 639 license metadata (`setuptools>=77.0`):

```bash
# Offline source install (requires setuptools>=77.0 already present in your environment)
pip install --no-build-isolation --no-deps .

# Standard editable install with pytest for development (online or local wheelhouse)
pip install -e ".[dev]"
```

> If your offline environment has an older `setuptools < 77.0`, use **Path A** (prebuilt `.whl`) or **Path C** (zero-install direct execution).

### Path C — Zero-Install Direct Execution (No `pip` or `setuptools` Required)

Unpack the release `.zip` or `.tar.gz` and run straight from `src/`:

```bash
# macOS / Linux
PYTHONPATH=src python3 -m paperrigor --help
PYTHONPATH=src python3 -m paperrigor mcp
PYTHONPATH=src python3 -m paperrigor serve

# Windows PowerShell
$env:PYTHONPATH="src"; python -m paperrigor --help
$env:PYTHONPATH="src"; python -m paperrigor mcp
$env:PYTHONPATH="src"; python -m paperrigor serve
```

> **Windows UTF-8 BOM resilience**: All PaperRigor parsers (`.tex`, `.md`, `.bib`, `.csv`, `.tsv`, `.json`, `.toml`, reading notes, and rebuttal files) automatically strip UTF-8 BOM (`utf-8-sig`) saved by Excel or Windows editors.

---

## 2. Subcommand Reference

### `paperrigor read` — Academic Reading Decoder & Zotero/Obsidian Bridge

```bash
# Decode an English or bilingual academic excerpt on the L1-L5 epistemic scale + RDG-001..006
paperrigor read decode --text "Photoluminescence dropped by 40%, confirming that traps dominate."
paperrigor read decode excerpt.txt --format json

# Generate a 3-layer Zotero/Obsidian Markdown reading note keyed by citekey
paperrigor read note patel2021 --title "Low-power MEMS flow sensors" --lang en -o notes/patel2021.md
paperrigor read note wang2022 --title "固态电解质界面稳定性" --lang zh -o notes/wang2022.md

# Import Zotero/Obsidian Markdown notes (single file, multi-paper file, or directory) into evidence_ledger.csv
paperrigor read import notes/literature --to-ledger evidence_ledger.csv [--append] [--format json]

# Browse the built-in 24-sentence synthetic reading bank & L1-L5 scale
paperrigor read bank --module all|syntax|hedge|result|equation [--format text|json]
```

> **Safe-append protection (`--append`)**: When `--to-ledger <csv> --append` targets an existing CSV file, PaperRigor strictly validates that its headers match the canonical 9-column `evidence_ledger.csv` schema (`claim_id, section, claim_summary, evidence_tier, source_ref, reading_depth, condition_scope, verification_status, notes`). If the file uses a custom schema, PaperRigor raises a clear error instead of overwriting or dropping custom columns.

### `paperrigor data` — Opt-In Quantitative Claim vs. Source-Data Verification (v0.7.x)

```bash
# 1. Initialize a canonical starter or header-only data_claims.csv manifest
paperrigor data init data_claims.csv [--empty]

# 2. Scaffold candidate count/mean_sd/range rows directly from a local CSV, TSV, or JSON table
paperrigor data scaffold data/classroom_trials.csv --filter "status==valid" -o data_claims.csv

# 3. Verify bound quantitative claims against local source tables and an optional manuscript
paperrigor data check data_claims.csv \
  --manuscript manuscript.md \
  [--base-dir .] \
  [--config paperrigor.toml] [--no-config] \
  [--format text|markdown|html|json|sarif] \
  [--fail-on P0|P1|P2|none]
```

**Canonical `data_claims.csv` schema (13 columns)**:
`claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes`

- **Supported `op` values (17)**: `count`, `n`, `nunique`, `cell`, `sum`, `mean`, `sd`, `sd_pop`, `se`, `median`, `iqr`, `min`, `max`, `range`, `mean_sd`, `median_iqr`, `pct`.
- **Percentage subset scoping (`op=pct`)**: Numerator `filter` is evaluated strictly within the subset selected by `denominator_filter` (`denominator_filter AND filter`), so out-of-group matches are never counted in the numerator.
- **Supported `rounding_mode` values**: `standard` (default: accepts exact IEEE `ROUND_HALF_EVEN` or `ROUND_HALF_UP` at the reported decimal precision), `half_up`, `half_even`, `half_down`, `truncate`, `exact` (enforced for integer counts), `abs:<tol>`, `rel:<tol>`.
- **Explicit manuscript binding**: Tag manuscript sentences with invisible comments (`% pr:claim=DC-01` in LaTeX or `<!-- pr:claim=DC-01 -->` in Markdown; multiple occurrences such as Abstract + Methods are all checked) or specify a unique clause-level `manuscript_anchor`. When supplying a custom `manuscript_pattern` for composite ops (`mean_sd`, `range`, `median_iqr`), capture all required components via positional/named groups or match a span containing the full expression (incomplete patterns emit `DAT-002`). Unbound numbers (e.g., cited prior work `n = 7` or untagged subgroups) are never force-matched; ambiguous spans emit `DAT-005` instead of guessing.

### `paperrigor check` — Manuscript Audit (with `CIT-005` & Optional `DAT-001`–`DAT-006`)

```bash
paperrigor check <manuscript.tex|md> \
  [--bib references.bib] \
  [--ledger evidence_ledger.csv] \
  [--data-claims data_claims.csv] \
  [--terminology terminology.csv] \
  [--reading-notes notes/literature] \
  [--profile general|optica|aps|aps_prl|ieee|nature|thesis] \
  [--config paperrigor.toml] [--no-config] \
  [--format text|markdown|html|json|sarif] \
  [-o report.html] \
  [--fail-on P0|P1|P2|none]
```

- Automatically discovers `paperrigor.toml` in the manuscript's directory or current working directory unless `--no-config` is passed, resolving relative `bib_file`, `terminology_file`, `evidence_ledger_file`, `data_claims_file`, and `reading_notes_path` relative to the config file's directory first.
- Passing `--reading-notes` (or configuring `reading_notes_path`) activates **`CIT-005`** to catch citation epistemic inflation where a cited study's recorded L4/L5 hypothesis is rewritten as an L1/L2 assertion.
- Passing `--data-claims` (or configuring `data_claims_file`) activates **`DAT-001`–`DAT-006`** to cross-check explicitly bound numbers in the manuscript against local CSV/TSV/JSON source tables.
- Exits `0` if clean under `--fail-on`, `1` if threshold findings exist (CI gate), and `2` on invalid paths, conflicting flags, or malformed config/CSV/regex.

### `paperrigor bib` — Local BibTeX Hygiene, Auto-Fix & Opt-In Online DOI Verification

```bash
# 1. Local deterministic audit (100% offline, cross-checked against a manuscript)
paperrigor bib references.bib --manuscript paper.tex

# 2. Safely normalize locally without modifying the original file
paperrigor bib references.bib --fix --strip-internal-notes -o references_clean.bib

# 3. Atomically update in-place (cannot be combined with -o or --verify-online)
paperrigor bib references.bib --fix --strip-internal-notes --in-place

# 4. Explicit opt-in online DOI & retraction verification (sends DOI strings only; caches locally)
paperrigor bib references.bib \
  --verify-online \
  --cache .paperrigor_registry_cache.json \
  --mailto <your-email> \
  --timeout 15 \
  --format json
```

- Default runs (`paperrigor bib` without `--verify-online`) never import `paperrigor.registry` or access the network.
- `--verify-online` cannot be combined with `--fix` or `--in-place` (exits `2`), preventing unexpected file rewrites during network verification.
- If Crossref and OpenAlex cannot be reached (offline/sandboxed environment or transient error), PaperRigor emits **`BIB-016`** (`P2`), prints an explicit stderr warning, omits unconfirmed `BIB-013`/`BIB-014`/`BIB-015` from `executed_rules`, and records full provenance under `metrics.network_audit`.

### `paperrigor evidence` — Claim–Evidence Provenance Ledger

```bash
paperrigor evidence --init evidence_ledger.csv [--empty]
paperrigor evidence evidence_ledger.csv --bib references.bib [--config paperrigor.toml] [--no-config] [--format json]
```

**Canonical `evidence_ledger.csv` schema (9 columns)**:
`claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes`

- `evidence_tier`: `MEASURED` | `CALIBRATED_SIM` | `LITERATURE` | `DATASHEET` | `UNVERIFIED_DESIGN`
- `reading_depth`: `PRIMARY_DATA` | `MODEL_RUN` | `FULL_TEXT` | `ABSTRACT_ONLY` | `DATASHEET_SPEC` | `DESIGN_DOC`
- `verification_status`: `VERIFIED` | `PENDING_EXPERIMENT` | `NEEDS_FULLTEXT` | `CONFLICT`

**Canonical `terminology.csv` schema (used by `--terminology` / `TRM-001`)**:
`preferred_term,forbidden_aliases,note`

```csv
preferred_term,forbidden_aliases,note
capacitive humidity sensor,moisture detector|RH gadget,Use standard device name across all sections
relative humidity,RH level|humidity degree,Specify % RH with temperature condition
```

(Aliases are pipe-separated `|`; synonym header names `forbidden_variants` or `aliases` are also accepted.)

### `paperrigor rebuttal` — Peer-Review Response Studio

```bash
paperrigor rebuttal scaffold reviewer_comments.txt --lang en -o rebuttal.md
paperrigor rebuttal scaffold reviewer_comments_zh.txt --lang zh -o rebuttal_zh.md
paperrigor rebuttal check rebuttal.md \
  --comments reviewer_comments.txt \
  --manuscript revised_paper.tex \
  [--max-line 420] [--config paperrigor.toml] [--no-config] [--format json]
```

Supports numbered lists (`1.`, `1)`), reviewer-prefixed items (`R1.1`, `Q1.2`, `C2.1`), and Markdown comment headings (`### Comment 1.1`, `Comment 1.1:`).

### `paperrigor phrasebank`, `paperrigor rules`, `paperrigor profiles`, `paperrigor checklist` & `paperrigor serve`

```bash
# Browse bilingual (EN/ZH) academic phrasebank (weak vs. grounded phrasing)
paperrigor phrasebank [--category Title] [--search "percentage"] [--format text|json]

# Inspect all 64 built-in rules and 7 venue profiles (text or machine-readable JSON)
paperrigor rules [--category DAT] [--format text|json]
paperrigor profiles [--format text|json]

# Pre-submission checklist (AUTO-PASS only when all linked rules executed cleanly)
paperrigor checklist --profile thesis --lang zh --manuscript thesis.md --bib references.bib --data-claims data_claims.csv --rebuttal rebuttal_zh.md -o pre_submit_checklist.md

# Bilingual 6-tab local loopback browser workbench
paperrigor serve --host 127.0.0.1 --port 8765 [--no-open]
```

---

## 3. Agent-Native Interoperability (`paperrigor mcp` & `paperrigor agent`)

```bash
# Scaffold an agent-ready manuscript workspace:
#   .codex/config.toml, .mcp.json, .cursor/mcp.json, AGENTS.md, CLAUDE.md,
#   .agents/skills/paperrigor/SKILL.md, .claude/skills/paperrigor/SKILL.md, skills/paperrigor/SKILL.md
paperrigor init ./my_manuscript --profile optica --with-agent

# Print copy-paste MCP client configuration snippets
paperrigor agent --client codex
paperrigor agent --client claude
paperrigor agent --client cursor
paperrigor agent --client zero-install
paperrigor agent --client all

# Run the zero-dependency JSON-RPC 2.0 stdio MCP server (invoked by Codex / Claude Code / Cursor)
paperrigor mcp
```

### Complete MCP Tool Surface (18 Directly Callable Tools)

Every user-facing PaperRigor capability is directly callable via MCP `tools/call` (negotiating MCP `2024-11-05`–`2026-07-28`, defaulting to `2025-11-25` when omitted), returning both JSON text (`content`) and typed `structuredContent` with explicit `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`):

1. `decode_academic_text` (local, read-only)
2. `scaffold_reading_note` (local; writes file only when `output_path` is passed)
3. `import_reading_notes` (local; writes ledger only when `export_ledger_path` is passed)
4. `query_reading_bank` (local, read-only)
5. `query_phrasebank` (local, read-only; omit `category` or pass `"all"` for all categories)
6. `audit_manuscript` (local, read-only; auto-discovers `paperrigor.toml` & companions including optional `data_claims_file` just like CLI `paperrigor check`)
7. `audit_data_claims` (local, read-only; opt-in deterministic prose-to-table quantitative verification `DAT-001`–`DAT-006`)
8. `scaffold_data_claims` (local; generates starter or source-derived `data_claims.csv` from local CSV/TSV/JSON tables; writes file only when `output_path` is passed)
9. `audit_bibtex` (local; runs `BIB-001`–`BIB-012` + optional `fix=true`)
10. `verify_bibtex_online` (**explicit opt-in online**, `openWorldHint: true`, sends DOI strings only; isolated to online `BIB-013`–`BIB-016` so hosts can gate network access separately from local `audit_bibtex`—whereas CLI `paperrigor bib --verify-online` runs local `BIB-001`–`BIB-012` + online `BIB-013`–`BIB-016` together)
11. `audit_evidence_ledger` (local, read-only)
12. `init_evidence_ledger` (local; writes file only when `output_path` is passed; pass `empty=true` / CLI `--empty` for a clean header-only CSV before importing your own notes)
13. `audit_terminology` (local, read-only)
14. `rebuttal_studio` (local, read-only; `scaffold` or `check`)
15. `generate_checklist` (local, read-only)
16. `list_rules_and_profiles` (local, read-only)
17. `init_workspace` (local; creates starter workspace files)
18. `get_agent_config` (local, read-only)

**MCP Resources (6)**: `paperrigor://rules`, `paperrigor://profiles`, `paperrigor://reading/bank`, `paperrigor://reading/scale`, `paperrigor://phrasebank`, `paperrigor://schemas`.
**MCP Prompts (5)**: `deep_read_excerpt`, `audit_and_fix_manuscript`, `calibrate_citation_strength`, `draft_rebuttal_response`, `verify_quantitative_claims`.

---

## 4. Configuration (`paperrigor.toml`)

```toml
[paperrigor]
profile = "optica"
fail_on = "P0"
bib_file = "references.bib"
terminology_file = "terminology.csv"
evidence_ledger_file = "evidence_ledger.csv"
# data_claims_file = "data_claims.csv"  # Opt-in quantitative prose-to-table verification
reading_notes_path = "notes/literature"
disabled_rules = []
ignored_acronyms = ["MYLAB"]
protected_bib_terms = ["MEMS", "PTFE", "CO2", "GaAs"]

[[custom_rules]]
rule_id = "LAB-001"
severity = "P2"
category = "Lab Style"
pattern = "\\bpretty much\\b"
message = "Avoid colloquial phrasing in formal manuscript prose."
suggestion = "Replace with an explicit quantitative qualifier."
```

(Top-level flat keys without `[paperrigor]` are also accepted for backwards compatibility.)

## 5. Recommended Graduate & Agent-Assisted Workflow

1. Initialize a repository with `paperrigor init . --profile <venue> --with-agent`.
2. While reading literature in Zotero/Obsidian, store 3-layer notes keyed by `citekey` under `notes/literature/` (or decode tricky sentences with `paperrigor read decode`).
3. Sync notes into `evidence_ledger.csv` via `paperrigor read import notes/literature --to-ledger evidence_ledger.csv --append`.
4. (Optional) For key numerical claims (sample counts `n`, summary statistics, percentages, units), run `paperrigor data scaffold data/results.csv -o data_claims.csv` and place invisible `% pr:claim=ID` / `<!-- pr:claim=ID -->` tags on the corresponding Abstract/Methods/Results sentences.
5. While drafting (manually or with Codex / Claude Code / Cursor via `paperrigor mcp`), run `paperrigor check` (or MCP `audit_manuscript`) with `--reading-notes` and optional `--data-claims` to guard provenance, quantitative accuracy (`DAT-001`–`DAT-006`), journal rules, terminology, and citation epistemic continuity (`CIT-005`).
6. Before submission, run `paperrigor bib references.bib --fix --strip-internal-notes` and optionally `paperrigor bib references.bib --verify-online` to catch broken or retracted DOIs.
7. During peer review, scaffold and audit your response letter with `paperrigor rebuttal scaffold` and `paperrigor rebuttal check`.

# Installation & Usage Guide (v0.8.1)

## 1. Requirements & Installation (Offline or Online)

PaperRigor is maintained by **Kralie** (`https://github.com/Kralie/PaperRigor`). Original software is licensed under PolyForm Noncommercial License 1.0.0 (`LICENSE`), and original documentation/examples are licensed under CC BY-NC-SA 4.0 (`LICENSE-DOCS`). PaperRigor requires **Python 3.10+** and has **zero external runtime dependencies** (Python Standard Library only).

### Path A — Prebuilt Universal Wheel (Recommended for Offline End Users)

Download the companion `paperrigor-0.8.1-py3-none-any.whl` release artifact (distributed alongside the `.zip`/`.tar.gz` source archives) and install without internet access or any `setuptools` upgrade:

```bash
pip install --no-index --no-deps paperrigor-0.8.1-py3-none-any.whl
paperrigor --version
```

### Path B — Source Archive Installation (`.zip` / `.tar.gz` or Git Clone)

Source builds declare PEP 639 license metadata (`setuptools>=77.0`):

```bash
# Offline source install (requires setuptools>=77.0 already present in your environment)
pip install --no-build-isolation --no-deps .

# Standard editable install with pytest for development
pip install -e ".[dev]"
```

### Path C — Zero-Install Direct Execution (No `pip` or `setuptools` Required)

```bash
# macOS / Linux
PYTHONPATH=src python3 -m paperrigor --help
PYTHONPATH=src python3 -m paperrigor mcp
PYTHONPATH=src python3 -m paperrigor serve

# Windows PowerShell
$env:PYTHONPATH="src"; python -m paperrigor --help
```

> **Windows UTF-8 BOM resilience**: All PaperRigor parsers (`.tex`, `.md`, `.bib`, `.csv`, `.tsv`, `.json`, `.toml`, reading notes, and rebuttal files) automatically strip UTF-8 BOM (`utf-8-sig`).

---

## 2. Subcommand Reference

### `paperrigor check` — Manuscript Audit (Focus Mode, `CON-001`–`CON-003`, `CIT-005`, L1/L2 Data & `recman` Bridge)

```bash
paperrigor check <manuscript.tex|md> \
  [--profile general|optica|aps|aps_prl|ieee|nature|thesis|ai_draft] \
  [--focus full|ai_risks] \
  [--bib references.bib] \
  [--ledger evidence_ledger.csv] \
  [--metrics metrics.json] \
  [--data-claims data_claims.csv] \
  [--terminology terminology.csv] \
  [--reading-notes notes/literature_or_citation_strength.csv] \
  [--recman-bridge evidence_bridge.csv] \
  [--recman-root /path/to/recman_project] \
  [--bridge-scope auto|manuscript|project] \
  [--bridge-max-age-hours 168] \
  [--config paperrigor.toml] [--no-config] \
  [--format text|markdown|html|json|sarif] \
  [-o report.html] \
  [--fail-on P0|P1|P2|none]
```

- Automatically runs **zero-CSV intra-manuscript consistency (`CON-001`–`CON-003`)** on every manuscript audit.
- Passing `--focus ai_risks` (or `--profile ai_draft`) folds 13 allowlisted surface-polish rules into `metrics.folded_surface_findings` so high-risk citation, tone-shift, consistency, and evidence issues surface first.
- Passing `--reading-notes` accepts either Zotero/Obsidian Markdown notes OR a minimal 3-column `citation_strength.csv` (`citekey,max_strength,source_quote_or_note`) to run **`CIT-005`**.
- Automatically discovers `paperrigor.toml` unless `--no-config` is passed, resolving companion paths relative to the config directory first.

### `paperrigor data` — Tiered Quantitative Verification (L0 Audit Sheet / L1 `metrics.json` / L2 `data_claims.csv`)

```bash
# L0 (Zero CSV): extract high-risk numbers (n, mean +/- SD, %, pp, p-values, SI units) into a 5-min manual checklist
paperrigor data audit-sheet manuscript.md [--format markdown|csv|json] [-o audit_sheet.md]

# L1 (Minimal key-value metrics.json): initialize and verify bound % pr:metric=KEY / <!-- pr:metric=KEY --> / anchor entries
paperrigor data init metrics.json --metrics [--empty]
paperrigor data check --metrics metrics.json --manuscript manuscript.md [--format json]

# L2 (Full source tables: CSV/TSV/JSON, 13-column data_claims.csv; no handwritten .xlsx parser)
paperrigor data init data_claims.csv [--empty]
paperrigor data scaffold data/classroom_trials.csv --filter "status==valid" -o data_claims.csv
paperrigor data check data_claims.csv --manuscript manuscript.md [--base-dir .] [--format json]
```

- For `op=pct`, numerator `filter` is evaluated strictly within `denominator_filter` (`denominator_filter AND filter`).
- Unbound prose numbers (prior work, untagged subgroups) are never force-matched; ambiguous spans abstain cleanly (`DAT-005`).

### `paperrigor bridge` — Lightweight Decoupled `recman` Bridge Check (Read-Only)

```bash
paperrigor bridge check evidence_bridge.csv \
  [--manuscript manuscript.md] \
  [--ledger evidence_ledger.csv] \
  [--data-claims data_claims.csv] \
  [--recman-root /path/to/recman_project] \
  [--bridge-scope auto|manuscript|project] \
  [--bridge-max-age-hours 168] \
  [--format text|markdown|html|json|sarif] \
  [--fail-on P0|P1|P2|none]
```

Read-only verification of `recman v0.6+` 12-column `evidence_bridge.csv` snapshots (`BRG-001`–`BRG-004`). Never imports or executes `recman.py`. See [RECMAN_BRIDGE_CONTRACT.md](RECMAN_BRIDGE_CONTRACT.md).

### `paperrigor bib` — Local BibTeX Hygiene, Auto-Fix & Honest Opt-In Online DOI Verification

```bash
# Local deterministic audit (100% offline)
paperrigor bib references.bib --manuscript paper.tex
paperrigor bib references.bib --fix --strip-internal-notes -o references_clean.bib

# Explicit opt-in online DOI & retraction verification (DOIs only; cached locally)
paperrigor bib references.bib --verify-online --cache .paperrigor_registry_cache.json --mailto <your-email> --format json
```

- Missing DOIs on `@article`/`@inproceedings` emit **`BIB-017` (`P2` blind spot, never P0 fake literature)**. Non-DOI entry types (`@book`, `@phdthesis`, `@techreport`, `@misc`, `@unpublished`, `submitted`/`in prep`) are cleanly exempted (`SKIPPED_NON_DOI_TYPE`, 0 findings).
- Always inspect `verification_coverage` (`verified / doi_eligible_entries`, `missing_doi_blind_spot`, `unverified_network`)—unverified entries never report as a blanket `PASS`.

### `paperrigor read`, `evidence`, `rebuttal`, `checklist`, `phrasebank`, `rules`, `profiles` & `serve`

```bash
paperrigor read decode --text "Photoluminescence dropped by 40%, confirming that traps dominate."
paperrigor read note patel2021 --title "Low-power MEMS flow sensors" --lang en -o notes/patel2021.md
paperrigor read import notes/literature --to-ledger evidence_ledger.csv --append
paperrigor evidence --init evidence_ledger.csv --empty
paperrigor evidence evidence_ledger.csv --bib references.bib --format json
paperrigor rebuttal scaffold reviewer_comments.txt --lang en -o rebuttal.md
paperrigor rebuttal check rebuttal.md --comments reviewer_comments.txt --manuscript revised_paper.tex
paperrigor checklist --profile ai_draft --manuscript manuscript.md --bib references.bib --metrics metrics.json --recman-bridge evidence_bridge.csv
paperrigor phrasebank --format json
paperrigor rules --format json      # 72 rules
paperrigor profiles --format json   # 8 profiles
paperrigor serve --host 127.0.0.1 --port 8765 [--no-open]
```

---

## 3. Agent-Native Interoperability (`paperrigor mcp` & `paperrigor agent`)

```bash
paperrigor init ./my_manuscript --profile ai_draft --with-agent
paperrigor agent --client codex   # or claude | cursor | zero-install | all
paperrigor mcp                    # 18 tools (17 local, 1 opt-in online), 6 resources, 5 prompts
```

Exact 18 MCP tools: `decode_academic_text`, `scaffold_reading_note`, `import_reading_notes`, `query_reading_bank`, `query_phrasebank`, `audit_manuscript` (supports `focus`, `CON-001..003`, `CIT-005`, `metrics_path/text`, `data_claims_path/text`, `recman_bridge_path/text`), `audit_data_claims` (supports L0 `mode="audit_sheet"`, L1 `metrics_path/text`, L2 `data_claims_path/text`), `scaffold_data_claims` (`kind="data_claims_csv"|"metrics_json"`), `audit_bibtex`, `verify_bibtex_online` (`openWorldHint: true`, returns `verification_coverage` & `network_audit`), `audit_evidence_ledger`, `init_evidence_ledger`, `audit_terminology`, `rebuttal_studio`, `generate_checklist`, `list_rules_and_profiles`, `init_workspace`, `get_agent_config`.

---

## 4. Configuration (`paperrigor.toml`)

```toml
[paperrigor]
profile = "ai_draft"
focus = "ai_risks"
fail_on = "P0"
bib_file = "references.bib"
terminology_file = "terminology.csv"
evidence_ledger_file = "evidence_ledger.csv"
# metrics_file = "metrics.json"                # Opt-in L1 minimal key-value verification
# data_claims_file = "data_claims.csv"         # Opt-in L2 CSV/TSV/JSON table verification
reading_notes_path = "citation_strength.csv"   # 3-column CSV or Zotero/Obsidian Markdown folder
# recman_bridge_file = "evidence_bridge.csv"   # Opt-in decoupled recman snapshot
# recman_bridge_scope = "auto"                 # auto | manuscript | project
# recman_bridge_max_age_hours = 168
disabled_rules = []
ignored_acronyms = ["MYLAB"]
protected_bib_terms = ["MEMS", "PTFE", "CO2", "GaAs"]
```

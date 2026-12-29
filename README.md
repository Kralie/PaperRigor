# PaperRigor v0.8.1

**A Local-First, Agent-Native Scientific Rigor Workbench Focused on Real AI-Assisted Writing Risks: Citation Verification & Tone-Shift Detection, Zero-CSV Revision Consistency, 5-Minute Manual Audit Sheets, Optional Quantitative Verification, and a Lightweight `recman` Bridge**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [Rules & Profiles](docs/RULES_AND_PROFILES.md) · [Install & Usage](docs/INSTALL_AND_USAGE.md) · [recman Bridge Contract](docs/RECMAN_BRIDGE_CONTRACT.md) · [Licensing & Compliance](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](#1-installation-offline-or-online)
[![Zero Runtime Dependencies](https://img.shields.io/badge/runtime%20deps-0%20(stdlib%20only)-brightgreen.svg)](#3-verified-local-first--opt-in-network-boundary)
[![MCP 18 Tools](https://img.shields.io/badge/MCP-18%20tools%20%7C%206%20resources-blueviolet.svg)](#b-connect-to-modern-coding-agents-codex-cli--claude-code--cursor)

---

## Why PaperRigor?

When researchers draft and revise manuscripts with modern AI assistants, spelling or style polish is rarely the primary risk. The failures that actually damage a submission are subtler:

- **Silent citation hallucination or epistemic tone inflation**: a cautious `may partially account for` (L4) hypothesis in a cited paper gets upgraded into `"Smith et al. proved..."` (L1/L2), or a BibTeX entry lacks a DOI and silently slips through as "passed".
- **Cross-section drift across AI editing rounds (even with zero CSV files)**: revising Results from `n = 8` to `n = 12` or `12.4 ms` to `13.8 ms` while leaving stale numbers in Abstract/Methods, or flipping a simulated metric into "measured" wording.
- **Heavy data-table barriers**: most graduate students do not maintain clean CSVs for every paper, yet still need a fast way to verify key manuscript numbers—or bind a lightweight `metrics.json` without writing a custom spreadsheet parser.
- **Stale or superseded source artifacts**: citing a superseded figure or data file from a multi-paper workspace without realizing a newer revision exists.

**PaperRigor v0.8.1** follows a **subtraction-first** design: keep the core pure-stdlib, local-first, and backward-compatible with v0.7.1, keep the exact **18-tool** MCP surface, and focus on the highest-value checks for real manuscript workflows:

1. **Citation Verification & Honest Coverage (`paperrigor bib --verify-online`)**: Local hygiene (`BIB-001`–`BIB-012`) plus explicit opt-in Crossref/OpenAlex DOI verification (`BIB-013`–`BIB-017`). Missing DOIs on `@article`/`@inproceedings` are reported honestly as **`BIB-017` (`P2` blind spot, never fake literature)**; books, theses, tech reports, software, and `submitted`/`in prep` entries are cleanly exempted (`SKIPPED_NON_DOI_TYPE`); and structured **`verification_coverage`** ensures unverified entries never display as a blanket `PASS`.
2. **Light Citation Tone-Shift Calibration (`CIT-005` + `paperrigor read`)**: Use either full Zotero/Obsidian Markdown notes OR a minimal 3-column **`citation_strength.csv`** (`citekey,max_strength,source_quote_or_note`) to catch `L3 -> L1` and unhedged `L4/L5 -> L2` epistemic upgrades while respecting negation, hedging, and self-subject (`we`/`our study`) guards.
3. **Zero-CSV Intra-Manuscript Revision Consistency (`CON-001`–`CON-003`)**: Automatically checks cross-section overall `n=` sample-size drift (`CON-001`, guarding subgroups/attrition/prior-work citations), Figure/Table caption-vs-text `n` and `mean ± SD` conflicts (`CON-002`), and repeated `pr:metric=`/`pr:claim=` tag or headline metric (`accuracy`, `AUROC`, `F1`, `sensitivity`, `RMSE`, `MAE`, `R²`, `efficiency`) drift with SI unit conversion & bidirectional coarser-precision rounding (`CON-003`, so Abstract `12.4 ms` vs. Results `12.42 ms` passes cleanly)—plus `--focus ai_risks` / `--profile ai_draft` to fold 13 surface-polish rules out of your way.
4. **Tiered Quantitative Verification — L0 / L1 / L2 (`paperrigor data`)**:
   - **L0 (Zero CSV)**: `paperrigor data audit-sheet manuscript.md` extracts high-risk numbers (`n`, `mean ± SD`, `%`/`pp`, `p`-values, SI metrics) into a 5-minute manual checklist (Markdown/CSV/JSON).
   - **L1 (Minimal Key-Value)**: Optional `metrics.json` bound by `% pr:metric=KEY`, `<!-- pr:metric=KEY -->`, or `manuscript_anchor` (`paperrigor data init --metrics` / `paperrigor check --metrics`).
   - **L2 (Full Source Tables)**: Existing opt-in `data_claims.csv` against local CSV/TSV/JSON tables (`DAT-001`–`DAT-006`) with exact `Decimal` arithmetic.
5. **Lightweight Decoupled `recman` Bridge (`paperrigor bridge check` / `--recman-bridge`)**: Read-only verification of `recman v0.6+` 12-column and 17-column `evidence_bridge.csv` snapshots (`BRG-001`–`BRG-004`) with explicit join keys, manuscript scoping (`auto`/`manuscript`/`project`), snapshot freshness checks, multi-hop `superseded_by` resolution, digest contradiction detection (`sha256` vs. `sha256_12`), and optional read-only `--recman-root` SHA-256 verification (prioritizing full 64-hex `sha256` when present)—without ever importing or executing `recman.py`. See [docs/RECMAN_BRIDGE_CONTRACT.md](docs/RECMAN_BRIDGE_CONTRACT.md).
6. **Full Agent & Rebuttal Parity (`paperrigor mcp`, `rebuttal`, `serve`)**: **18 directly callable stdio MCP tools** (`17` local `openWorldHint: false`, `1` opt-in online `verify_bibtex_online`), **6 resources**, **5 prompts**, **72 rules**, **8 profiles**, bilingual rebuttal studio (`REB-001`–`REB-006`), and a hardened local 6-tab browser workbench (`paperrigor serve`).

---

## What PaperRigor Does — and Explicitly Does Not Do

| PaperRigor **Does** | PaperRigor **Does Not Do** |
| :--- | :--- |
| Audit citation existence/retraction/mismatch (`BIB-013`–`BIB-017`) with honest `verification_coverage` | Treat missing DOIs as fake literature, treat unverified items as `PASS`, or fuzzy-guess papers by title online |
| Detect zero-CSV cross-section sample/metric/mode drift (`CON-001`–`CON-003`) and tone inflation (`CIT-005`) | Flood AI-draft reviews with style nitpicks when `--focus ai_risks` or `--profile ai_draft` is active |
| Provide L0 5-min manual `audit-sheet`, L1 `metrics.json`, and L2 `data_claims.csv` (`DAT-001`–`DAT-006`) | Ship a handwritten `.xlsx` parser or force-match arbitrary unbound prose numbers |
| Verify decoupled `recman` `evidence_bridge.csv` snapshots with explicit scope & freshness (`BRG-001`–`BRG-004`) | Import, execute, or mutate `recman.py`, or upload manuscript prose/tables/notes to any server |
| Expose all 18 deterministic tools to Codex CLI, Claude Code, and Cursor via stdio MCP, CLI, and `SKILL.md` | Replace domain peer review or guarantee manuscript acceptance |

---

## 1. Installation (Offline or Online)

Requires **Python 3.10+**. **Zero third-party runtime dependencies** (Python Standard Library only).

```bash
# Option A (Recommended for offline installs): Install the companion prebuilt universal wheel
pip install --no-index --no-deps paperrigor-0.8.1-py3-none-any.whl
paperrigor --version

# Option B: Clone or unpack the source archive and install locally
git clone https://github.com/Kralie/PaperRigor.git
cd PaperRigor
pip install --no-build-isolation --no-deps .
# Or editable install with pytest for development:
pip install -e ".[dev]"

# Option C: Zero-install direct run from the unpacked source archive
PYTHONPATH=src python3 -m paperrigor --help
```

Windows PowerShell (Option C):
```powershell
$env:PYTHONPATH="src"; python -m paperrigor --help
```

---

## 2. Quick Start

### A. AI-Assisted Draft Workflow (Zero-CSV → L0/L1 → Citation & Bridge)

```bash
# 1. Focus directly on real AI-writing risks (CON-001..003, CIT-005, L1 metrics.json, recman bridge)
paperrigor check examples/ai_draft_revision/manuscript_ai_drift.md \
  --profile ai_draft --focus ai_risks \
  --bib examples/ai_draft_revision/references.bib \
  --reading-notes examples/ai_draft_revision/citation_strength.csv \
  --metrics examples/ai_draft_revision/metrics.json \
  --recman-bridge examples/ai_draft_revision/evidence_bridge.csv

# 2. Zero-CSV 5-minute manual audit sheet (L0) for manuscripts without CSV tables
paperrigor data audit-sheet examples/ai_draft_revision/manuscript_clean.md --format markdown

# 3. Optional L1 minimal metrics.json or L2 full data_claims.csv verification
paperrigor data init metrics.json --metrics
paperrigor data check --metrics examples/ai_draft_revision/metrics.json \
  --manuscript examples/ai_draft_revision/manuscript_clean.md
paperrigor data check examples/classroom_data_claims/data_claims.csv \
  --manuscript examples/classroom_data_claims/manuscript_clean.md

# 4. Opt-in online BibTeX DOI verification with honest verification_coverage & BIB-017 blind spots
paperrigor bib examples/ai_draft_revision/references.bib --verify-online --mailto <your-email>

# 5. Standalone decoupled recman bridge check (read-only)
paperrigor bridge check examples/ai_draft_revision/evidence_bridge.csv \
  --manuscript examples/ai_draft_revision/manuscript_clean.md --bridge-scope manuscript

# 6. Full Read -> Evidence -> Write -> Revise commands (backward-compatible with v0.7.1)
paperrigor read decode --text "Photoluminescence intensity dropped by 40%, confirming that traps dominate."
paperrigor check examples/en_thermal_sensor/manuscript_draft.tex \
  --bib examples/en_thermal_sensor/references.bib \
  --ledger examples/en_thermal_sensor/evidence_ledger.csv \
  --terminology examples/en_thermal_sensor/terminology.csv \
  --reading-notes examples/en_thermal_sensor/reading_notes \
  --profile optica
paperrigor rebuttal check examples/en_thermal_sensor/rebuttal_clean.md \
  --comments examples/en_thermal_sensor/reviewer_comments.txt \
  --manuscript examples/en_thermal_sensor/manuscript_clean.tex
```

### B. Connect to Modern Coding Agents (Codex CLI / Claude Code / Cursor)

```bash
# Scaffold an agent-ready manuscript workspace (Codex, Claude Code, Cursor)
paperrigor init ./my_paper --profile ai_draft --with-agent

# Print ready-to-paste client configuration snippets
paperrigor agent --client codex   # or claude | cursor | zero-install

# Start the zero-dependency stdio MCP server (18 tools, 6 resources, 5 prompts)
paperrigor mcp
```

### C. Launch the Bilingual Local Browser Workbench (6 Tabs)

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# Pass --no-open in headless / SSH environments
```

---

## 3. Verified Local-First & Opt-In Network Boundary

1. **Default Local-First Execution**: Standard CLI commands (`check`, `data`, `bridge`, `read`, `bib`, `evidence`, `rebuttal`, `checklist`, `phrasebank`, `init`, `serve`, `mcp`) and **17 of 18 MCP tools** (`openWorldHint: false`) run 100% locally. `paperrigor.registry` is strictly lazy-imported; an automated AST guard (`tests/test_v030_regressions.py`) verifies zero network/socket/subprocess/dynamic-import statements across all runtime modules other than `registry.py`.
2. **Explicit Opt-In Online Verification (`--verify-online` / MCP `verify_bibtex_online`)**: Transmits **public DOI strings only** to Crossref (`api.crossref.org`) and OpenAlex (`api.openalex.org`), caches locally, reports `BIB-016` (unreachable) and `BIB-017` (missing DOI blind spot) alongside `verification_coverage`, and **never uploads manuscript prose, tables, notes, or file paths**.
3. **Root-Confined Local File Reads & Hardened Loopback Web UI**: LaTeX `\input`/`\include`/`\subfile`, ledger `file:`, `data_claims.csv` `source_file`, and optional read-only `--recman-root` hash checks are strictly root-confined (`PRV-003`, `EVD-006`, `DAT-001`, `BRG-001`). `paperrigor serve` binds IPv4 `127.0.0.1`, validates `Host`/`Origin`/`Sec-Fetch-Site`, caps POST bodies at 2 MiB, and loads zero external assets.

---

## 4. Repository Structure & Verification

```text
PaperRigor/
├── pyproject.toml                       # PEP 621/639 metadata (Python 3.10+, 0 runtime deps)
├── LICENSE / LICENSE-DOCS / NOTICE      # PolyForm Noncommercial 1.0.0 & CC BY-NC-SA 4.0
├── THIRD_PARTY_NOTICES.md               # Upstream licenses, APIs, specs & scholarly references
├── CITATION.cff / SECURITY.md / CONTRIBUTING.md / CHANGELOG.md
├── docs/                                # Rules & Profiles, Install & Usage, recman Bridge Contract, Licensing
├── .agents/skills/paperrigor/SKILL.md   # Auto-discovered concise Agent Skill (Codex CLI & Cursor)
├── skills/paperrigor/SKILL.md           # Portable concise Agent Skill (byte-identical)
├── src/paperrigor/                      # Pure-stdlib Python package (23 modules, 72 rules, 8 profiles, 18 MCP tools)
│   ├── consistency.py                   # Zero-CSV intra-manuscript revision consistency (CON-001..003)
│   ├── bridge.py                        # Decoupled read-only recman evidence_bridge.csv verifier (BRG-001..004)
│   ├── data_claims.py                   # L0 audit-sheet, L1 metrics.json, L2 data_claims.csv (DAT-001..006)
│   ├── reading.py & reading_bank.py     # L1-L5 decoder, 3-col citation_strength.csv, Zotero/Obsidian, CIT-005
│   ├── registry.py                      # Strictly lazy-imported opt-in Crossref/OpenAlex verifier (BIB-013..017)
│   ├── mcp_server.py                    # Zero-dep JSON-RPC 2.0 stdio MCP server (18 tools, 6 resources, 5 prompts)
│   └── rules.py, profiles.py, parsers.py, bibtex.py, evidence.py, rebuttal.py, cli.py, webapp.py, ...
├── examples/                            # 100% synthetic EN, ZH, classroom & ai_draft_revision corpora
└── tests/                               # Automated unit, regression, AI-workflow, security, AST & compliance suite
```

Run the test suite locally:
```bash
PYTHONPATH=src python3 -m pytest -q tests
```

---

## 5. License

- **Maintainer & Repository**: Kralie (`https://github.com/Kralie/PaperRigor`)
- **Software**: [PolyForm Noncommercial License 1.0.0](LICENSE) (`https://polyformproject.org/licenses/noncommercial/1.0.0`)
- **Documentation & Original Educational Materials**: [CC BY-NC-SA 4.0](LICENSE-DOCS) (`https://creativecommons.org/licenses/by-nc-sa/4.0/`)
- **Required Notice**: See [NOTICE](NOTICE) (`Required Notice: Copyright 2026 Kralie (https://github.com/Kralie/PaperRigor)`)
- **Scope & Third-Party Materials**: PaperRigor is distributed on a source-available, noncommercial basis (not OSI-approved open source); commercial use requires a separate license from the maintainer. All included demo corpora and reading examples are original synthetic data, and external dependencies, public APIs, specifications, and cited works retain their original licenses and attributions—see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/LICENSING_AND_COMPLIANCE.md](docs/LICENSING_AND_COMPLIANCE.md).

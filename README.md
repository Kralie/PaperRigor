# PaperRigor v0.7.1

**A Local-First, Agent-Native Scientific Rigor Workbench Connecting Paper Reading, Claim–Evidence Ledgers, Opt-In Quantitative Source Verification, Manuscript Auditing, BibTeX Verification, and Peer-Review Rebuttals**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [Rules & Profiles](docs/RULES_AND_PROFILES.md) · [Install & Usage](docs/INSTALL_AND_USAGE.md) · [Licensing & Compliance](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](#1-installation-offline-or-online)
[![Zero Runtime Dependencies](https://img.shields.io/badge/runtime%20deps-0%20(stdlib%20only)-brightgreen.svg)](#3-verified-local-first--opt-in-network-boundary)
[![MCP 18 Tools](https://img.shields.io/badge/MCP-18%20tools%20%7C%206%20resources-blueviolet.svg)](#b-connect-to-modern-coding-agents-codex-cli--claude-code--cursor)

---

## Why PaperRigor?

Most graduate-student writing problems start **months before the manuscript is drafted**—when a paper is skimmed, a tentative `may partially account for` (L4) hypothesis in a cited study gets misremembered as `"X conclusively proved..."` (L1), a sample size (`n = 8` in the source CSV) gets miswritten as `n = 7` in the Abstract after an edit, or an AI coding/writing assistant silently introduces an unverified DOI or inflates a simulation result into an experimental claim.

Traditional tools split this lifecycle into disconnected silos:
- **Reference managers & note vaults** (Zotero, Obsidian) organize PDFs and highlights, but stop at passive notes.
- **General prose linters** (Vale, Grammarly, ChkTeX) check grammar or LaTeX syntax, not whether your citation inflated a source paper's epistemic strength, mixed simulation with measurement, or transcribed `n = 7` from an `n = 8` data table.
- **Coding & writing agents** (OpenAI Codex CLI, Claude Code, Cursor) can edit LaTeX/Markdown rapidly, but lack a deterministic scientific verification harness to guard provenance, prose-to-table numerical consistency, citation fidelity, BibTeX integrity, and rebuttal completeness.

**PaperRigor v0.7.1** unifies the full **Read → Evidence → Data → Write → Revise** workflow around **epistemic & numerical continuity** with **100% Agent-Callable Tool Parity** across CLI and MCP:

1. **Read & Decode (`paperrigor read`)**: Decode academic English/bilingual excerpts on an explicit **L1–L5 epistemic strength scale**, catch 6 reading-to-writing boundary traps (`RDG-001`–`RDG-006`, such as comma-participle mechanism smuggling and conflating `p > 0.05` with proof of no effect), and safely parse single- or multi-paper Zotero/Obsidian Markdown notes keyed by durable **`citekey`** into a schema-validated `evidence_ledger.csv` (refusing destructive appends on custom CSV schemas).
2. **Opt-In Quantitative Claim vs. Source Verification (`paperrigor data` / `--data-claims`, v0.7.x)**: Deterministically check explicitly bound manuscript numbers (`% pr:claim=ID` in LaTeX, `<!-- pr:claim=ID -->` in Markdown, or unique clause `manuscript_anchor`) against local CSV/TSV/JSON tables using exact `Decimal` arithmetic (`DAT-001`–`DAT-006`). Supports 17 operators (`count`/`n`, `nunique`, `cell`, `sum`, `mean`, `sd`/`sd_pop`/`se`, `median`/`iqr`, `min`/`max`/`range`, `mean_sd`, `median_iqr`, `pct`), exact rounding semantics (`standard` accepting IEEE half-even or half-up, `truncate`, `exact`, `abs:<tol>`, `rel:<tol>`), SI/temperature unit conversion, strict `pp` vs. `%` separation, and conservative abstention (`DAT-005`) so unbound numbers (cited prior work or untagged subgroups) never trigger false positives.
3. **Audit Manuscripts with Citation-Fidelity Checks (`paperrigor check`)**: Enforce 7 journal/thesis profiles (`general`, `optica`, `aps`, `aps_prl`, `ieee`, `nature`, `thesis`), claim–evidence provenance (`PRV-*`, `EVD-*`), optional quantitative data claims (`DAT-*`), accessible captions (`FIG-*`), terminology (`TRM-001`), and **cross-checked citation epistemic inflation (`CIT-005`)**—with full `paperrigor.toml` auto-discovery parity across both CLI and MCP.
4. **Clean & Optionally Verify BibTeX (`paperrigor bib`)**: Run local deterministic hygiene checks (`BIB-001`–`BIB-012`, including polymer/characterization acronyms like `PTFE`/`PDMS`/`XPS`/`XRD`) and idempotent `--fix` formatting, plus **explicit opt-in online verification (`--verify-online`)** against public Crossref and OpenAlex registries (sending **DOI strings only**, cached locally) to detect nonexistent/AI-hallucinated DOIs (`BIB-013`), retracted works (`BIB-014`), title/year mismatches (`BIB-015`), and unreachable-registry conditions (`BIB-016` + explicit `network_audit` provenance).
5. **Scaffold & Gate Peer-Review Rebuttals (`paperrigor rebuttal`)**: Generate bilingual point-by-point response letters from raw reviewer emails (including `### Comment 1.1` / `R1.1` / numbered styles) and verify 100% comment coverage, valid line bounds, and constructive tone (`REB-001`–`REB-006`).
6. **Collaborate Natively with Modern Agents ("Three Ways In")**:
   - **Zero-Dependency stdio MCP Server (`paperrigor mcp`)**: **18 directly callable JSON-RPC 2.0 tools** (full CLI + quantitative verification + phrasebank parity, negotiating MCP `2024-11-05` through `2026-07-28` [default `2025-11-25`] with `title`, `annotations`, and dual `content` + `structuredContent`), **6 read-only resources**, and **5 workflow prompts** for Codex CLI, Claude Code, Cursor, or any MCP client.
   - **Deterministic CLI + Machine-Readable Outputs**: JSON (including `rules`, `profiles`, `phrasebank`, `data check`), SARIF 2.1.0, Markdown, and standalone HTML reports with CI-ready exit codes (`0` / `1` / `2`).
   - **Multi-Client Agent Skills & Workspace Scaffold**: `paperrigor init . --with-agent` scaffolds official auto-discovery files for Codex CLI (`.codex/config.toml`, `.agents/skills/paperrigor/SKILL.md`, `AGENTS.md`), Claude Code (`.mcp.json`, `.claude/skills/paperrigor/SKILL.md`, `CLAUDE.md`), and Cursor (`.cursor/mcp.json`, `.agents/skills/paperrigor/SKILL.md`), plus portable `skills/paperrigor/SKILL.md`.

---

## What PaperRigor Does — and Does Not Do

| PaperRigor **Does** | PaperRigor **Does Not Do** |
| :--- | :--- |
| Decode academic sentences on an L1–L5 epistemic scale and flag result-vs-inference boundary traps (`RDG-001`–`RDG-006`) | Replace deep domain reading or act as an AI paper summarizer |
| Deterministically verify explicitly bound prose counts, units, percentages, ranges, and summary stats against local CSV/TSV/JSON tables (`DAT-001`–`DAT-006`, opt-in) | Force-match arbitrary unbound prose numbers against tables (avoiding noisy false positives) or execute complex statistical notebooks (use Quarto/R Markdown or export a JSON summary artifact) |
| Bridge `citekey`-linked Zotero/Obsidian reading notes into `evidence_ledger.csv` and audit citation inflation (`CIT-005`) | Lock you into a proprietary database or replace Zotero/Obsidian |
| Audit LaTeX (`.tex`, recursive `\input`/`\include`/`\subfile`) & Markdown (`.md`) across 7 journal/thesis profiles | Compile LaTeX to PDF or rewrite prose automatically via cloud LLMs |
| Clean `.bib` locally and (only when `--verify-online` is explicitly requested) verify DOIs against Crossref/OpenAlex | Upload your unpublished manuscript prose, local tables, figures, or notes to any external server |
| Expose all 18 deterministic verification tools directly to Codex / Claude Code / Cursor via stdio MCP, CLI, and `SKILL.md` | Guarantee manuscript acceptance or replace advisor/peer review |

---

## 1. Installation (Offline or Online)

Requires **Python 3.10+**. **Zero third-party runtime dependencies** (Python Standard Library only).

```bash
# Option A (Recommended for offline installs): Install the companion prebuilt universal wheel
# (distributed alongside the .zip/.tar.gz release archive on https://github.com/Kralie/PaperRigor)
pip install --no-index --no-deps paperrigor-0.7.1-py3-none-any.whl
paperrigor --version

# Option B: Clone or unpack the source archive and install locally
git clone https://github.com/Kralie/PaperRigor.git
cd PaperRigor
pip install --no-build-isolation --no-deps .
# Or editable install with pytest for development:
pip install -e ".[dev]"

# Option C: Zero-install direct run from the unpacked source archive (no pip or setuptools needed)
PYTHONPATH=src python3 -m paperrigor --help
```

Windows PowerShell (Option C):
```powershell
$env:PYTHONPATH="src"; python -m paperrigor --help
```

---

## 2. Quick Start

### A. Unified Read → Evidence → Data → Write → Revise Pipeline

```bash
# 1. Decode an academic excerpt for epistemic strength (L1-L5) & boundary traps (RDG-001..006)
paperrigor read decode --text "Photoluminescence intensity dropped by 40%, confirming that traps dominate."

# 2. Scaffold a 3-layer Zotero/Obsidian reading note keyed by citekey
paperrigor read note patel2021 --title "Low-power MEMS flow sensors" -o notes/patel2021.md

# 3. Initialize a clean header-only ledger and import Zotero/Obsidian notes safely
paperrigor evidence --init /tmp/imported_ledger.csv --empty
paperrigor read import examples/en_thermal_sensor/reading_notes --to-ledger /tmp/imported_ledger.csv --append

# 4. Opt-in quantitative claim verification (reproduces classroom n=7 vs. n=8 & pp vs. % catch)
paperrigor data scaffold examples/classroom_data_claims/data/classroom_trials.csv --filter "status==valid"
paperrigor data check examples/classroom_data_claims/data_claims.csv \
  --manuscript examples/classroom_data_claims/manuscript_clean.md
paperrigor check examples/classroom_data_claims/manuscript_n7_bug.md \
  --data-claims examples/classroom_data_claims/data_claims.csv --profile general

# 5. Audit a manuscript with BibTeX, evidence ledger, terminology, AND reading notes (enables CIT-005)
paperrigor check examples/en_thermal_sensor/manuscript_draft.tex \
  --bib examples/en_thermal_sensor/references.bib \
  --ledger examples/en_thermal_sensor/evidence_ledger.csv \
  --terminology examples/en_thermal_sensor/terminology.csv \
  --reading-notes examples/en_thermal_sensor/reading_notes \
  --profile optica

# 6. Audit a Chinese graduate thesis draft + reading notes
paperrigor check examples/zh_battery_thesis/thesis_excerpt_draft.md \
  --bib examples/zh_battery_thesis/references.bib \
  --ledger examples/zh_battery_thesis/evidence_ledger.csv \
  --reading-notes examples/zh_battery_thesis/reading_notes \
  --profile thesis

# 7. Clean BibTeX locally (idempotent) or opt-in verify DOIs online (Crossref + OpenAlex)
paperrigor bib examples/en_thermal_sensor/references.bib --fix --strip-internal-notes -o /tmp/refs_clean.bib
paperrigor bib references.bib --verify-online --mailto <your-email>

# 8. Scaffold & audit a peer-review rebuttal letter, or query the bilingual academic phrasebank
paperrigor rebuttal scaffold examples/en_thermal_sensor/reviewer_comments.txt --lang en -o /tmp/rebuttal.md
paperrigor rebuttal check examples/en_thermal_sensor/rebuttal_clean.md \
  --comments examples/en_thermal_sensor/reviewer_comments.txt \
  --manuscript examples/en_thermal_sensor/manuscript_clean.tex
paperrigor phrasebank --format text
```

### B. Connect to Modern Coding Agents (Codex CLI / Claude Code / Cursor)

```bash
# Scaffold an agent-ready manuscript repository for Codex, Claude Code, and Cursor
paperrigor init ./my_paper --profile optica --with-agent

# Print ready-to-paste client configuration snippets
paperrigor agent --client codex
paperrigor agent --client claude
paperrigor agent --client cursor
paperrigor agent --client zero-install

# Start the zero-dependency stdio MCP server (18 annotated tools, 6 resources, 5 prompts)
paperrigor mcp
```

### C. Launch the Bilingual Local Browser Workbench (6 Tabs)

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# Pass --no-open in headless / SSH environments
```

Includes live English / 简体中文 switching across **Read & Decode**, **Manuscript Audit** (with Reading Notes for live `CIT-005`), **BibTeX Hygiene**, **Evidence Ledger**, **Rebuttal Studio**, and **Reading Bank (24 Synthetic Examples) & Phrasebank**.

---

## 3. Verified Local-First & Opt-In Network Boundary

PaperRigor does not claim "absolute zero privacy risk" (overall privacy also depends on your OS, browser extensions, sync clients, and any external AI assistant you choose to connect). Instead, it enforces and tests concrete data-flow boundaries:

1. **Default Local-First Execution**: Standard CLI commands (`check`, `data`, `read`, `bib`, `evidence`, `rebuttal`, `checklist`, `phrasebank`, `init`, `serve`, `mcp`) and **17 of 18 MCP tools** (`openWorldHint: false`) run 100% locally. `paperrigor.registry` is **never imported** at package startup or during default operations; an automated AST test (`tests/test_v030_regressions.py`) verifies zero network/socket/subprocess/dynamic-import statements across all runtime modules other than the strictly isolated `registry.py`.
2. **Explicit Opt-In Online Verification (`--verify-online` / MCP `verify_bibtex_online`)**: Only invoked when you explicitly request DOI verification (`openWorldHint: true`). Transmits **DOI strings only** via HTTPS GET to public Crossref (`api.crossref.org`) and OpenAlex (`api.openalex.org`) endpoints, caches responses locally (default `.paperrigor_registry_cache.json`), emits `BIB-016` + `network_audit` if registries are unreachable, and **never uploads unpublished manuscript prose, local data tables, notes, or local file paths**.
3. **Hardened Local Loopback Server (`paperrigor serve`)**: Binds to IPv4 `127.0.0.1` by default, validates `Host`/`Origin`/`Sec-Fetch-Site` and `Content-Type: application/json`, caps POST bodies at 2 MiB (`HTTP 413`), rejects chunked encoding (`HTTP 501`), escapes rendered HTML, and serves a strict `Content-Security-Policy` with zero external CDN assets.
4. **Root-Confined Local File Reads**: LaTeX `\input`/`\include`/`\subfile`, ledger `file:` references, and `data_claims.csv` `source_file` tables are confined to their respective root directories (`PRV-003`, `EVD-006`, `DAT-001`), preventing path-traversal reads.

---

## 4. Repository Structure & Verification

```text
PaperRigor/
├── pyproject.toml                       # PEP 621/639 metadata (Python 3.10+, 0 runtime deps)
├── LICENSE                              # PolyForm Noncommercial License 1.0.0 (software)
├── LICENSE-DOCS                         # CC BY-NC-SA 4.0 (original educational/non-code content)
├── NOTICE                               # PolyForm Required Notice & license scope map
├── THIRD_PARTY_NOTICES.md               # Build deps, APIs, specs, publisher policies & refs (never relicensed)
├── CITATION.cff                         # Standard academic citation metadata
├── SECURITY.md                          # Security & data-flow boundary policy
├── CONTRIBUTING.md                      # Noncommercial contribution guidelines
├── README.md / README.zh-CN.md          # Bilingual overview & quickstart
├── CHANGELOG.md                         # Full version history
├── docs/                                # Rules & Profiles, Install & Usage, Licensing & Compliance
├── .agents/skills/paperrigor/SKILL.md   # Auto-discovered Agent Skill (Codex CLI & Cursor)
├── skills/paperrigor/SKILL.md           # Portable Agent Skill (agentskills.io)
├── src/paperrigor/                      # Pure-stdlib Python package
│   ├── data_claims.py                   # Opt-in quantitative claim vs. CSV/TSV/JSON verifier (DAT-001..006)
│   ├── reading.py & reading_bank.py     # L1-L5 decoder, RDG-001..006, Zotero/Obsidian bridge, CIT-005
│   ├── registry.py                      # Strictly lazy-imported opt-in Crossref/OpenAlex verifier (BIB-013..016)
│   ├── mcp_server.py                    # Zero-dep JSON-RPC 2.0 stdio MCP server (18 tools, 6 resources, 5 prompts)
│   ├── rules.py & profiles.py           # 7 profiles + 64 deterministic rules + terminology & centralized catalog
│   ├── parsers.py & bibtex.py           # LaTeX/Markdown parsers & BibTeX hygiene/auto-fixer
│   ├── evidence.py & rebuttal.py        # Claim-evidence ledger & peer-review rebuttal studio
│   ├── cli.py & webapp.py               # Full-parity CLI entry point & 6-tab bilingual loopback Web UI
│   └── config.py, scaffold.py, checklist.py, reporters.py, models.py, phrasebank.py
├── examples/                            # 100% synthetic EN, ZH & classroom data-claim demo corpora
└── tests/                               # Automated unit, regression, data-claims, security, AST-guard, MCP & compliance suite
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

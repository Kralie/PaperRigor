# PaperRigor v0.10.0

**A Local-First, Agent-Native Full-Lifecycle Scientific Paper Evidence & Quality Workbench — From Pre-Writing Claim Graphs and Literature Synthesis to Statistical/Table Auditing, 3-Way Peer-Review Revision Closure, and Edit-Resilient Multi-Agent Review**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [Rules & Profiles](docs/RULES_AND_PROFILES.md) · [Install & Usage](docs/INSTALL_AND_USAGE.md) · [recman Bridge Contract](docs/RECMAN_BRIDGE_CONTRACT.md) · [Licensing & Compliance](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](#1-installation-offline-or-online)
[![Zero Runtime Dependencies](https://img.shields.io/badge/runtime%20deps-0%20(stdlib%20only)-brightgreen.svg)](#3-verified-local-first--opt-in-network-boundary)
[![MCP 24 Tools](https://img.shields.io/badge/MCP-24%20tools%20%7C%206%20resources-blueviolet.svg)](#c-connect-to-modern-coding-agents-codex-cli--claude-code--cursor)

---

## Independently verified v0.10.0 release

- Windows Python 3.12: all 176 tests passed, including the optional SciPy numerical oracle and 15 browser closure state mappings.
- Microsoft Edge: 16 viewport/page combinations, four-step workbench, and conservative same-paper PDF/Zotero synthesis passed. Actual closure checks distinguish verified, warning, and manual review states.
- Independent release QA corrected a closure presentation bug in the Lab candidate: real success, warning, and abstention now receive matching badges; non-textual revisions never display an all-verified banner.
- Synthetic functional checks only; no comprehensive security audit or real-paper scientific review is claimed.

[Changelog](CHANGELOG.md#0100---2026-12-31) · [Downloads](https://github.com/Kralie/PaperRigor/releases/tag/v0.10.0)

---


## Why PaperRigor v0.10.0?

PaperRigor is not a ghostwriter, style polisher, or one-shot linter. It is a deterministic, local-first verification and evidence workbench spanning the **entire research paper lifecycle**, built on zero third-party runtime dependencies (`dependencies = []`) and starting directly from your everyday `.pdf`, `.docx`, `.md`, `.tex`, `.bib`, and Zotero files:

1. **Pre-Writing Argument–Literature–Data Evidence Chain (`claim_graph.py`, `synthesis.py`, `CGH-001`–`CGH-005`)**:
   - Read local PDFs or Zotero/Obsidian notes into page-anchored `L1`–`L5` cards, a multi-paper **Synthesis Matrix**, a **Literature Review Outline**, and a 3-column `citation_strength.csv`.
   - Scaffold and audit a pre-writing **`claim_graph.json`** (`ResearchQuestion -> Claim -> EvidenceNode`) catching provenance gaps, dangling `bib:`/`file:`/`recman:`/`data_claim:` links, pre-writing epistemic overclaiming, unaddressed contradicting studies, and unsupported research questions—and export to Markdown outlines or Mermaid diagrams.
2. **In-Writing Citation, Statistical & Table Consistency (`stats_table.py`, `consistency.py`, `STT-001`–`STT-003`, `TBL-001`–`TBL-002`, `CON-001`–`CON-004`)**:
   - Pure-stdlib numerical recalculation (`math.lgamma` log-space incomplete gamma/beta) of reported `t`, `F`, `chi2`, `r`, and `z` test statistics with rounding-interval propagation, both-direction one-tailed checks, and two-tier multiple-comparison/robust-SE abstention.
   - Structured table parsing across Markdown, LaTeX (`\multicolumn`/`\multirow`), and Word `.docx` (`w:gridSpan`/`w:vMerge`) to catch prose-vs-table mismatches (`TBL-001`) and column/Total sum errors (`TBL-002`), alongside zero-CSV cross-section drift (`CON-001`–`CON-003`), calibrated non-significant spin advisories (`CON-004`), citation tone-shift checks (`CIT-005`), and the automatic **5-Minute Number Audit Sheet (L0)**.
3. **3-Way Peer-Review & Advisor Revision Closure Loop (`revision_loop.py`, `diff_engine.py`, `REV-001`–`REV-004`, `REB-001`–`REB-006`)**:
   - Parse Word advisor margin comments (`word/comments.xml`) or journal reviewer reports, compare `v1 → v2` across `.docx`/`.md`/`.tex`, and run **3-way revision closure** (`comments + response letter + v1 + v2`) to catch phantom edits, unchanged-`v1` quotes (`REV-001`), quote wording drift (`REV-002`), unsubstantiated disagreements (`REV-003`), and newly introduced `v2` regressions (`REV-004`).
4. **Edit-Resilient Multi-Agent Continuous Review (`review_ledger.py`, `reporters.py`)**:
   - Every finding carries a W3C `TextQuoteSelector`-style anchor and section-independent fingerprint re-anchored across edits via a 4-tier matcher.
   - Consolidates deterministic findings, expiring composite-evidence human waivers (`waived | resolved | open`), closure rounds, and strictly gated external AI-agent findings (anti-hallucination Tier 1–3 quote verification + P0 isolation) in `.paperrigor/review_ledger.json`, with role-partitioned handoff packets and upgraded SARIF 2.1.0 output.

**PaperRigor v0.10.0** remains **100% pure Python stdlib (`dependencies = []`)**, **local-first**, and **backward-compatible with v0.9.2**:

- **Calm Bilingual Local Browser Workbench (`paperrigor serve`)**: 4-step workflow with optional Claim Graph drawer, `[Deterministic]`/`[AI Agent]` origin badges, 3-way Revision Closure verification in Step 4, narrow-viewport (`320px`/`390px`) overflow-free layout, and zero external URLs/CDNs.
- **Honest Citation Verification (`paperrigor bib --verify-online`)**: Explicit opt-in Crossref/OpenAlex DOI checks (`BIB-013`–`BIB-017`) with structured `verification_coverage` (`BIB-017` reports missing DOIs as a `P2` blind spot—never fake literature).
- **Lightweight Decoupled `recman` Bridge (`paperrigor bridge check` / `--recman-bridge`)**: Read-only verification of `recman v0.6+` 12- and 17-column `evidence_bridge.csv` snapshots (`BRG-001`–`BRG-004`), prioritizing full 64-hex `sha256` and never importing or executing `recman.py`. See [docs/RECMAN_BRIDGE_CONTRACT.md](docs/RECMAN_BRIDGE_CONTRACT.md).
- **Full Agent Parity (`paperrigor mcp`)**: **24 stdio MCP tools** (**23 local** `openWorldHint: false` + **1 opt-in online** `verify_bibtex_online`), **6 resources**, **5 prompts**, **87 rules**, and **8 profiles**.

---

## What PaperRigor Does — and Explicitly Does Not Do

| PaperRigor **Does** | PaperRigor **Does Not Do** |
| :--- | :--- |
| Link pre-writing claims, PDF/Zotero evidence, tables, stats, `v1→v2` diffs, and reviewer responses end-to-end | Auto-rewrite your manuscript prose, ghostwrite sections, or fabricate citations |
| Recalculate `t`/`F`/`chi2`/`r`/`z` p-values, verify Markdown/LaTeX/Word tables, and detect `v1→v2` phantom edits (`REV-001`) | Run black-box LLM grading as deterministic `P0` errors or silently pass unverified entries |
| Re-anchor findings across edits via `TextQuoteAnchor` and coordinate multiple agents through `.paperrigor/review_ledger.json` | Replace Zotero/Mendeley as a reference library, replace `recman` as an experiment ledger, or upload private drafts |
| Expose all 24 deterministic tools (23 local, 1 opt-in DOI check) to Codex CLI, Claude Code, and Cursor via stdio MCP & CLI | Ship a handwritten `.xlsx` parser, emit W3C PROV JSON-LD bloat, or replace advisor/peer judgment |

---

## 1. Installation (Offline or Online)

Requires **Python 3.10+**. **Zero third-party runtime dependencies** (Python Standard Library only).

```bash
# Option A (Recommended for offline installs): Install the companion prebuilt universal wheel
pip install --no-index --no-deps paperrigor-0.10.0-py3-none-any.whl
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

## 2. Quick Start — Full-Lifecycle Workflows

### A. Launch the Local Browser Workbench (Zero CLI Required)

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# Pass --no-open in headless / SSH environments
```

Open `http://127.0.0.1:8765` and drop your `.pdf`, `.docx`, `.md`, `.tex`, `.bib`, or `claim_graph.json` files directly.

### B. CLI End-to-End Walkthrough

```bash
# Pillar 1: Synthesize PDFs/notes & scaffold/audit a pre-writing Claim Graph
paperrigor read synthesize paper1.pdf paper2.pdf --bib refs.bib -o outline.md --strength-out citation_strength.csv
paperrigor claim-graph scaffold --cards notes/ --bib refs.bib -o claim_graph.json
paperrigor claim-graph check claim_graph.json --bib refs.bib
paperrigor claim-graph export claim_graph.json --format mermaid -o claim_graph.mmd

# Pillar 2: Audit Word/Markdown/LaTeX draft (stats STT-001..003, tables TBL-001..002, CON-001..004, CIT-005)
paperrigor check draft_v2.docx --focus ai_risks --bib refs.bib --reading-notes citation_strength.csv --claim-graph claim_graph.json
paperrigor data audit-sheet draft_v2.docx --format markdown

# Pillar 3: Compare v1 -> v2 & verify 3-way peer-review/advisor revision closure (REV-001..004)
paperrigor diff draft_v1.docx draft_v2.docx --lang en --summary-output advisor_summary.md
paperrigor closure reviewer_comments.txt response_to_reviewers.md --v1 draft_v1.md --v2 draft_v2.md --bib refs.bib --ledger .paperrigor/review_ledger.json

# Pillar 4: Persistent edit-resilient multi-agent review ledger
paperrigor ledger sync draft_v2.md --bib refs.bib --rev v2
paperrigor ledger handoff --role stats_agent
paperrigor ledger adjudicate <FINDING_ID> waived --rationale "Bonferroni-adjusted p reported in Methods"

# Opt-in online BibTeX DOI verification (sends DOI strings only; honest verification_coverage)
paperrigor bib refs.bib --verify-online --mailto <your-email>
```

> All v0.9.2 commands (`read`, `check`, `diff`, `rebuttal`, `data`, `bridge`, `bib`, `evidence`, `checklist`, `phrasebank`, `init`, `serve`, `mcp`) remain 100% backward-compatible.

### C. Connect to Modern Coding Agents (Codex CLI / Claude Code / Cursor)

```bash
# Scaffold an agent-ready manuscript workspace (Codex, Claude Code, Cursor)
paperrigor init ./my_paper --profile ai_draft --with-agent

# Print ready-to-paste client configuration snippets
paperrigor agent --client codex   # or claude | cursor | zero-install

# Start the zero-dependency stdio MCP server (24 tools, 6 resources, 5 prompts)
paperrigor mcp
```

---

## 3. Verified Local-First & Opt-In Network Boundary

1. **Default Local-First Execution**: All standard CLI commands (`read`, `claim-graph`, `check`, `diff`, `rebuttal`, `closure`, `ledger`, `data`, `bridge`, `bib`, `evidence`, `checklist`, `phrasebank`, `init`, `serve`, `mcp`) and **23 of 24 MCP tools** (`openWorldHint: false`) run 100% locally. `paperrigor.registry` is strictly lazy-imported; an automated AST guard (`tests/test_v030_regressions.py`) verifies zero network/socket/subprocess/dynamic-import statements across all runtime modules other than `registry.py`.
2. **Explicit Opt-In Online Verification (`--verify-online` / MCP `verify_bibtex_online`)**: Transmits **public DOI strings only** to Crossref (`api.crossref.org`) and OpenAlex (`api.openalex.org`), caches locally, reports `BIB-016` (unreachable) and `BIB-017` (missing DOI blind spot) alongside `verification_coverage`, and **never uploads manuscript prose, PDFs, `.docx` files, tables, notes, or file paths**.
3. **Root-Confined Local File Reads & Hardened Loopback Web UI**: LaTeX `\input`/`\include`/`\subfile`, Claim Graph `file:` links, ledger `file:`, `data_claims.csv` `source_file`, and optional read-only `--recman-root` hash checks are strictly root-confined (`PRV-003`, `CGH-002`, `EVD-006`, `DAT-001`, `BRG-001`). `.docx` and `.pdf` parsers enforce strict size/page limits (`25 MiB` file cap, `200`-page PDF cap) and reject XML `DOCTYPE`/`ENTITY` payloads. `paperrigor serve` binds IPv4 `127.0.0.1`, validates `Host`/`Origin`/`Sec-Fetch-Site`, caps POST bodies at `16 MiB`, and loads zero external assets.

---

## 4. Repository Structure & Verification

```text
PaperRigor/
├── pyproject.toml                       # PEP 621/639 metadata (Python 3.10+, 0 runtime deps)
├── LICENSE / LICENSE-DOCS / NOTICE      # PolyForm Noncommercial 1.0.0 & CC BY-NC-SA 4.0
├── THIRD_PARTY_NOTICES.md               # Upstream licenses, APIs, specs & scholarly references
├── CITATION.cff / SECURITY.md / CONTRIBUTING.md / CHANGELOG.md / .gitattributes
├── docs/                                # Rules & Profiles, Install & Usage, recman Bridge Contract, Licensing
├── .agents/skills/paperrigor/SKILL.md   # Auto-discovered concise Agent Skill (Codex CLI & Cursor)
├── skills/paperrigor/SKILL.md           # Portable concise Agent Skill (byte-identical)
├── src/paperrigor/                      # Pure-stdlib Python package (27 modules, 72 rules, 8 profiles, 20 MCP tools)
│   ├── docx_parser.py                   # Pure-stdlib OOXML .docx parser (headings, tables, Track Changes, comments)
│   ├── pdf_extract.py                   # Pure-stdlib page-aware PDF text & ReadingCard extractor (optional pypdf)
│   ├── synthesis.py                     # Multi-paper Synthesis Matrix, Review Outline & citation_strength.csv
│   ├── diff_engine.py                   # Cross-format v1->v2 diff & bilingual Advisor Revision Summary
│   ├── consistency.py                   # Zero-CSV intra-manuscript revision consistency (CON-001..003)
│   ├── bridge.py                        # Decoupled read-only recman evidence_bridge.csv verifier (BRG-001..004)
│   ├── data_claims.py                   # L0 audit-sheet, L1 metrics.json, L2 data_claims.csv (DAT-001..006)
│   ├── reading.py & reading_bank.py     # L1-L5 decoder, 3-col citation_strength.csv, Zotero/Obsidian, CIT-005
│   ├── registry.py                      # Strictly lazy-imported opt-in Crossref/OpenAlex verifier (BIB-013..017)
│   ├── mcp_server.py                    # Zero-dep JSON-RPC 2.0 stdio MCP server (20 tools, 6 resources, 5 prompts)
│   └── rules.py, profiles.py, parsers.py, bibtex.py, evidence.py, rebuttal.py, cli.py, webapp.py, ...
├── examples/                            # 100% synthetic grad_workflow_demo, ai_draft_revision, classroom, EN & ZH corpora
└── tests/                               # Automated unit, graduate-workflow, regression, security, AST & compliance suite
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

# PaperRigor v0.9.2

**A Local-First, Graduate-Student-Ready Scientific Reading, Synthesis, Revision & Rebuttal Workbench — Start Directly from Your Existing PDFs, Word (`.docx`) / Markdown / LaTeX Drafts, and Zotero/BibTeX Files with Zero Manifests Required**

[English README](README.md) · [简体中文说明](README.zh-CN.md) · [Rules & Profiles](docs/RULES_AND_PROFILES.md) · [Install & Usage](docs/INSTALL_AND_USAGE.md) · [recman Bridge Contract](docs/RECMAN_BRIDGE_CONTRACT.md) · [Licensing & Compliance](docs/LICENSING_AND_COMPLIANCE.md) · [Agent Skill](skills/paperrigor/SKILL.md)

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](#1-installation-offline-or-online)
[![Zero Runtime Dependencies](https://img.shields.io/badge/runtime%20deps-0%20(stdlib%20only)-brightgreen.svg)](#3-verified-local-first--opt-in-network-boundary)
[![MCP 20 Tools](https://img.shields.io/badge/MCP-20%20tools%20%7C%206%20resources-blueviolet.svg)](#b-connect-to-modern-coding-agents-codex-cli--claude-code--cursor)

---

## What's new in v0.9.2

- Responsive reading workbench on narrow screens: wide synthesis tables scroll internally, without widening the entire page.
- Matching PDF and Zotero/Obsidian notes can be linked without BibTeX; duplicate quotes preserve their source files, page anchors, caveats and links.
- Uncertain or conflicting matches remain separate for explicit review; the existing 20-tool MCP surface is retained.
- Includes the v0.9.0 graduate workflow and v0.9.1 fixes since the preceding public v0.8.1.

Independently checked on Windows 11 with Python 3.12 and Microsoft Edge: 166 automated tests passed; actual browser checks loaded two synthetic PDFs and two notes as two papers and nine claims, with and without BibTeX; all four workbench steps fit at 320, 390, 768 and 1366 px. These checks use synthetic examples, not an independent scientific or comprehensive security audit.

[Release notes](CHANGELOG.md#092---2026-12-30) · [Downloads](https://github.com/Kralie/PaperRigor/releases/tag/v0.9.2)

---


## Why PaperRigor v0.9.2?

Most graduate students do not write papers starting from 13-column CSV manifests or LaTeX-only pipelines. Real graduate workflows move through four continuous stages using files already on disk:

1. **Read papers (PDFs or Zotero/Obsidian notes) and build a literature review outline**: extract verifiable claim-strength cards (`L1`–`L5`) with page anchors (`p. N`), assemble a multi-paper **Synthesis Matrix** + **Literature Review Outline**, and export a 3-column `citation_strength.csv` automatically.
2. **Check a Word (`.docx`), Markdown, or LaTeX draft before sending it to your advisor**: catch cross-section sample-size or metric drift (`CON-001`–`CON-003`), citation tone inflation (`CIT-005`), and unresolved citations without writing any CSV—plus get an automatic **5-Minute Number Audit Sheet (L0)**.
3. **Compare draft `v1` vs. `v2` after a round of revisions**: track numeric changes, added/removed citations, and epistemic tone upgrades across `.docx`, `.md`, or `.tex`, and export a copy-ready bilingual **Advisor Revision Summary** (`Summary of Manuscript Revisions` / `稿件修改说明`).
4. **Reply to Word advisor margin comments or journal reviewer reports**: parse `word/comments.xml` directly from a commented `.docx` (preserving author, section, paragraph, and quoted anchor text as `R1.1`–`R1.N`), scaffold a point-by-point response letter, and audit 100% coverage (`REB-001`–`REB-006`).

**PaperRigor v0.9.2** keeps the core **100% pure Python stdlib (`dependencies = []`)**, **local-first**, and **backward-compatible with v0.8.1**:

- **Zero-dependency native `.docx` & `.pdf` intake (`docx_parser.py`, `pdf_extract.py`)**: Reads Word headings (`Heading 1–6` / `标题 1–6`), tables, Track Changes (`w:ins` kept, `w:del` excluded), Zotero/Mendeley CSL fields, margin comments (`word/comments.xml`), and text-selectable PDFs with page numbers (`p. N`), with graceful diagnostics for encrypted or scanned PDFs (optional `pypdf` enhancement when installed).
- **Calm Bilingual 4-Step Browser Workbench (`paperrigor serve`)**: Redesigned around **1. Read & Synthesize → 2. Check My Draft → 3. Compare Drafts (v1→v2) → 4. Advisor Comments & Rebuttal**, defaulting to `--focus ai_risks` with one-click copy/download exports and collapsing advanced developer artifacts (`evidence_ledger.csv`, `metrics.json`, `data_claims.csv`, `recman` bridge) into a progressive-disclosure drawer.
- **Honest Citation Verification (`paperrigor bib --verify-online`)**: Explicit opt-in Crossref/OpenAlex DOI checks (`BIB-013`–`BIB-017`) with structured `verification_coverage` (`BIB-017` reports missing DOIs on `@article`/`@inproceedings` as a `P2` blind spot—never fake literature—and cleanly exempts books, theses, reports, software, and `submitted`/`in prep`).
- **Lightweight Decoupled `recman` Bridge (`paperrigor bridge check` / `--recman-bridge`)**: Read-only verification of `recman v0.6+` 12- and 17-column `evidence_bridge.csv` snapshots (`BRG-001`–`BRG-004`), prioritizing full 64-hex `sha256` when present and never importing or executing `recman.py`. See [docs/RECMAN_BRIDGE_CONTRACT.md](docs/RECMAN_BRIDGE_CONTRACT.md).
- **Full Agent Parity (`paperrigor mcp`)**: **20 stdio MCP tools** (**19 local** `openWorldHint: false` + **1 opt-in online** `verify_bibtex_online`), **6 resources**, **5 prompts**, **72 rules**, and **8 profiles**.

---

## What PaperRigor Does — and Explicitly Does Not Do

| PaperRigor **Does** | PaperRigor **Does Not Do** |
| :--- | :--- |
| Accept everyday `.docx`, `.pdf`, `.md`, `.tex`, `.bib`, and Zotero notes with zero manifests required | Replace Zotero/Mendeley as a full reference library or replace `recman` as an experiment ledger |
| Extract page-anchored reading cards, Synthesis Matrices, review outlines, and `v1→v2` diffs | Auto-rewrite your manuscript prose, fabricate citations, or flood you with style nitpicks |
| Audit citation DOIs (`BIB-013`–`BIB-017`), tone shifts (`CIT-005`), and zero-CSV drift (`CON-001`–`CON-003`) | Treat missing DOIs as fake literature, mark unverified entries as `PASS`, or upload private manuscripts |
| Parse Word advisor margin comments (`word/comments.xml`) and audit 100% rebuttal coverage (`REB-001`–`REB-006`) | Ship a handwritten `.xlsx` parser or run cloud OCR on scanned PDFs |
| Expose all 20 deterministic tools to Codex CLI, Claude Code, and Cursor via stdio MCP, CLI, and `SKILL.md` | Replace advisor judgment, domain peer review, or experimental replication |

---

## 1. Installation (Offline or Online)

Requires **Python 3.10+**. **Zero third-party runtime dependencies** (Python Standard Library only).

```bash
# Option A (Recommended for offline installs): Install the companion prebuilt universal wheel
pip install --no-index --no-deps paperrigor-0.9.2-py3-none-any.whl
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

## 2. Quick Start — 4 Graduate-Student Scenarios (`examples/grad_workflow_demo/`)

### A. Launch the 4-Step Local Browser Workbench (Zero CLI Required)

```bash
paperrigor serve --host 127.0.0.1 --port 8765
# Pass --no-open in headless / SSH environments
```

Open `http://127.0.0.1:8765` and drop your own `.pdf`, `.docx`, `.md`, `.tex`, or `.bib` files directly into Steps 1–4.

### B. CLI End-to-End Walkthrough (Using the Included Synthetic Graduate Demo)

```bash
# Step 1 (S1): Read 2 PDFs (or Zotero .md notes) -> Synthesis Matrix + Review Outline + citation_strength.csv
paperrigor read synthesize \
  examples/grad_workflow_demo/papers/chen2024_hydrogel.pdf \
  examples/grad_workflow_demo/papers/patel2025_sensor.pdf \
  --bib examples/grad_workflow_demo/references.bib \
  --output outline.md --matrix-csv matrix.csv --strength-csv citation_strength.csv

# Step 2 (S2): Check a Word (.docx) draft with Track Changes (no CSV required)
paperrigor check examples/grad_workflow_demo/draft_v2_revised.docx \
  --focus ai_risks \
  --bib examples/grad_workflow_demo/references.bib \
  --reading-notes citation_strength.csv

# Optional L0 5-minute manual number checklist directly from Word (.docx) or Markdown
paperrigor data audit-sheet examples/grad_workflow_demo/draft_v2_revised.docx --format markdown

# Step 3 (S3): Compare draft v1 vs. v2 (.docx / .md / .tex) -> Advisor Revision Summary
paperrigor diff examples/grad_workflow_demo/draft_v1.docx \
  examples/grad_workflow_demo/draft_v2_revised.docx \
  --lang en --summary-output advisor_summary.md

# Step 4 (S4): Extract Word advisor margin comments -> Point-by-Point Response Letter -> Audit coverage
paperrigor rebuttal scaffold examples/grad_workflow_demo/draft_v2_revised.docx --lang en -o advisor_reply.md
paperrigor rebuttal check advisor_reply.md --comments examples/grad_workflow_demo/draft_v2_revised.docx

# Opt-in online BibTeX DOI verification (sends DOI strings only; honest verification_coverage)
paperrigor bib examples/grad_workflow_demo/references.bib --verify-online --mailto <your-email>
```

> All existing v0.8.1 commands (`data check`, `bridge check`, `read decode`, `evidence`, `checklist`, `phrasebank`, `init`) remain 100% backward-compatible.

### C. Connect to Modern Coding Agents (Codex CLI / Claude Code / Cursor)

```bash
# Scaffold an agent-ready manuscript workspace (Codex, Claude Code, Cursor)
paperrigor init ./my_paper --profile ai_draft --with-agent

# Print ready-to-paste client configuration snippets
paperrigor agent --client codex   # or claude | cursor | zero-install

# Start the zero-dependency stdio MCP server (20 tools, 6 resources, 5 prompts)
paperrigor mcp
```

---

## 3. Verified Local-First & Opt-In Network Boundary

1. **Default Local-First Execution**: All standard CLI commands (`read`, `check`, `diff`, `rebuttal`, `data`, `bridge`, `bib`, `evidence`, `checklist`, `phrasebank`, `init`, `serve`, `mcp`) and **19 of 20 MCP tools** (`openWorldHint: false`) run 100% locally. `paperrigor.registry` is strictly lazy-imported; an automated AST guard (`tests/test_v030_regressions.py`) verifies zero network/socket/subprocess/dynamic-import statements across all runtime modules other than `registry.py`.
2. **Explicit Opt-In Online Verification (`--verify-online` / MCP `verify_bibtex_online`)**: Transmits **public DOI strings only** to Crossref (`api.crossref.org`) and OpenAlex (`api.openalex.org`), caches locally, reports `BIB-016` (unreachable) and `BIB-017` (missing DOI blind spot) alongside `verification_coverage`, and **never uploads manuscript prose, PDFs, `.docx` files, tables, notes, or file paths**.
3. **Root-Confined Local File Reads & Hardened Loopback Web UI**: LaTeX `\input`/`\include`/`\subfile`, ledger `file:`, `data_claims.csv` `source_file`, and optional read-only `--recman-root` hash checks are strictly root-confined (`PRV-003`, `EVD-006`, `DAT-001`, `BRG-001`). `.docx` and `.pdf` parsers enforce strict size/page limits (`25 MiB` file cap, `200`-page PDF cap) and reject XML `DOCTYPE`/`ENTITY` payloads. `paperrigor serve` binds IPv4 `127.0.0.1`, validates `Host`/`Origin`/`Sec-Fetch-Site`, caps POST bodies at `16 MiB`, and loads zero external assets.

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

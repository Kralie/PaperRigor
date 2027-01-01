"""Workspace initializer (`paperrigor init`) creating a reproducible read-to-write manuscript kit."""

from __future__ import annotations

import csv
from pathlib import Path

from .checklist import render_checklist_markdown
from .evidence import write_starter_ledger
from .reading import render_reading_note_template

STARTER_CONFIG = """# PaperRigor configuration file
# Run: paperrigor check manuscript.tex --config paperrigor.toml

[paperrigor]
profile = "optica"            # general | ai_draft | optica | aps | aps_prl | ieee | nature | thesis
# focus = "ai_risks"          # all | ai_risks (default for ai_draft; folds low-value surface alerts)
fail_on = "P0"                # P0 | P1 | P2 | none
disabled_rules = []
ignored_acronyms = ["RMS", "SNR"]
protected_bib_terms = ["SiO2", "MEMS"]
terminology_file = "terminology.csv"
evidence_ledger_file = "evidence_ledger.csv"
# metrics_file = "metrics.json"             # Optional L1 minimal key-value metrics without CSV
# data_claims_file = "data_claims.csv"      # Optional L2 CSV/TSV/JSON table verification (DAT-001..006)
# recman_bridge_file = "evidence_bridge.csv" # Optional decoupled recman bridge snapshot (BRG-001..004)
# recman_bridge_scope = "auto"              # auto | manuscript | project
# recman_bridge_max_age_hours = 168         # Warn via BRG-004 if bridge snapshot is older than this
bib_file = "references.bib"
reading_notes_path = "notes/literature"     # Accepts Markdown notes dir/file OR 3-column citation_strength.csv

# Example lab-specific custom rule (optional)
[[custom_rules]]
rule_id = "USR-001"
severity = "P2"
category = "Lab Style"
pattern = "\\\\bvery\\\\s+(?:good|high|low|important)\\\\b"
message = "Avoid vague intensifiers such as 'very good/high'; report the quantitative metric."
suggestion = "Replace with the measured value, unit, and comparison baseline."
"""

STARTER_BIB = """% PaperRigor starter bibliography — replace or extend with your manuscript references.
@article{smith2023sensors,
  author  = {Smith, Alice and Chen, Wei},
  title   = {Thermal flow sensing on suspended {SiO2} {MEMS} membranes},
  journal = {Journal of Microsensor Engineering},
  year    = {2023},
  volume  = {14},
  pages   = {101--112},
  doi     = {10.1000/jme.2023.101}
}
"""

STARTER_DATA_AVAILABILITY = """# Data and Code Availability Statement Template

## Option A — Open Archival Repository (Recommended)
All raw measurement tables, processed datasets, and analysis/plotting scripts supporting the figures and tables of this study are openly available in [Zenodo / Figshare / OSF] at `https://doi.org/10.5281/zenodo.XXXXXXX` (Ref. [X]).

## Option B — Tiered Sharing (When Raw Hardware / Privacy Assets Are Restricted)
Processed numerical datasets and plotting scripts required to reproduce all figures and statistical tests are publicly archived at `https://doi.org/10.5281/zenodo.XXXXXXX`. Raw proprietary CAD/clinical files are restricted due to [licensing/privacy policy] and are available from the corresponding author upon reasonable request.
"""

STARTER_GH_ACTION = """name: PaperRigor Manuscript Audit

on:
  push:
  pull_request:

jobs:
  manuscript-rigor:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install PaperRigor
        # Offline/pre-PyPI: install from a release wheel or vendored source checkout.
        # Once published to PyPI, you may switch to: pip install paperrigor
        run: pip install --no-index --find-links ./wheels paperrigor
      - name: Run Manuscript Audit (SARIF)
        run: |
          paperrigor check manuscript.tex \\
            --config paperrigor.toml \\
            --format sarif \\
            --output paperrigor-results.sarif \\
            --fail-on P0
      - name: Upload SARIF to GitHub Code Scanning
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: paperrigor-results.sarif
"""

STARTER_CODEX_TOML = """# OpenAI Codex CLI project MCP configuration
[mcp_servers.paperrigor]
command = "paperrigor"
args = ["mcp"]
"""

STARTER_MCP_JSON = """{
  "mcpServers": {
    "paperrigor": {
      "command": "paperrigor",
      "args": ["mcp"]
    }
  }
}
"""

STARTER_AGENTS_MD = """# Research Writing & Verification Rules (PaperRigor — 24 MCP Tools)

1. **Pre-Writing Claim Graph (`CGH-001..005`)**: Before drafting, scaffold and verify `claim_graph.json` (`scaffold_claim_graph` / `audit_claim_graph` or `paperrigor claim-graph scaffold|check`) to link research questions, claims, reading cards, BibTeX keys, data claims, and `recman` records.
2. **High-Signal AI-Draft, Statistical & Table Checks First**: After editing any `.tex`, `.md`, or `.docx` manuscript, run `audit_manuscript` (`focus="ai_risks"` or `profile="ai_draft"`) or `paperrigor check manuscript.tex --focus ai_risks` to catch zero-CSV revision drift (`CON-001..004`), statistical inconsistencies (`STT-001..003`), table-to-prose mismatches (`TBL-001..002`), dangling keys, and provenance issues without surface noise.
3. **Citation Existence & Tone Shift**: Verify DOIs with explicit opt-in `verify_bibtex_online` / `paperrigor bib references.bib --verify-online` (never treat missing DOI as fake literature or unverified as passed). Check epistemic inflation (`CIT-005`) using reading notes or a 3-column `citation_strength.csv` (`citekey,epistemic_level,scope_note`).
4. **Zero-CSV to CSV Quantitative Verification & recman Bridge**:
   - **L0 (No CSV)**: `audit_data_claims(mode="audit_sheet")` / `paperrigor data audit-sheet manuscript.md` (5-minute manual checklist).
   - **L1 (Minimal JSON)**: Bind `pr:metric=KEY` against `metrics.json` (`--metrics`).
   - **L2 (CSV/TSV/JSON tables)**: Opt-in `data_claims.csv` (`DAT-001..006`).
   - **Bridge**: Pass `--recman-bridge` (`evidence_bridge.csv`, scoped to current manuscript) for `BRG-001..004`.
5. **Advisor & Peer-Review Closure Loop (`REV-001..004`)**: Use `audit_revision_closure` / `paperrigor closure` to 3-way verify reviewer/advisor comments + response letter + `v1`/`v2` drafts (catching phantom edits, unchanged `v1` quotes, missing responses, and newly introduced `v2` regressions).
6. **Multi-Agent Continuous Review Ledger**: Use `collaborate_review_ledger` / `paperrigor ledger sync|status|submit-agent|adjudicate|handoff` for edit-resilient `TextQuoteAnchor` tracking, anti-hallucination agent critique gating (AI findings capped at `<= P1`), expiring waivers, and role-partitioned handoffs.
"""

STARTER_CLAUDE_MD = """# PaperRigor Instructions for Claude Code

See `AGENTS.md` and `.claude/skills/paperrigor/SKILL.md` for full verification rules.

- Run `audit_manuscript` (or `paperrigor check --focus ai_risks`) after editing `.tex`/`.md`/`.bib`/rebuttal files.
- Never report unverified DOIs or missing source tables as passed; check `verification_coverage`.
- Keep `verify_bibtex_online` / `--verify-online` strictly opt-in (transmits public DOIs only).
"""

STARTER_AGENT_SKILL_MD = """---
name: paperrigor
description: Local-first scientific verification for AI-assisted drafts via CLI or stdio MCP: real citation & tone-shift checks (opt-in DOI check + 3-column CSV CIT-005), zero-CSV revision consistency (CON-001..003), zero-CSV 5-min data audit sheets (L0), minimal metrics.json (L1), CSV/TSV/JSON data_claims (L2), decoupled recman bridge (BRG-001..004), and rebuttal checks.
---

# PaperRigor Agent Skill

Use PaperRigor as a deterministic verifier—never report unchecked items as passed.

## Core Workflows (MCP Tools / CLI Parity — 24 Tools)
1. **Pre-Writing Claim Graph (`CGH-001..005`)**: `scaffold_claim_graph` / `audit_claim_graph` (`paperrigor claim-graph scaffold|check|export`) — links research questions, claims, reading cards, BibTeX, data claims, and recman snapshots before drafting.
2. **In-Writing Manuscript, Statistical & Table Audit (Zero CSV)**: `audit_manuscript(focus="ai_risks")` / `paperrigor check paper.md --focus ai_risks` — checks `CON-001..004` (cross-section `n`, caption vs body, headline drift, directional spin), `STT-001..003` (test-statistic vs `p`-value & bounds), `TBL-001..002` (table-to-prose & cross-ref integrity), citations, and provenance.
3. **Real Citations & Tone Shift**:
   - Opt-in online DOI check (`openWorldHint: true`, sends ONLY public DOIs): `verify_bibtex_online` / `paperrigor bib refs.bib --verify-online`. Missing DOI yields `BIB-017` (P2 blind spot, never fake); inspect `verification_coverage`.
   - Tone inflation (`CIT-005`): pass reading notes OR 3-column `citation_strength.csv` to `reading_notes_path`.
4. **Quantitative Check Ladder (L0–L2) & recman Bridge**:
   - **L0**: `audit_data_claims(mode="audit_sheet")` | **L1**: `metrics.json` | **L2**: `data_claims.csv` (`DAT-001..006`) | **Bridge**: `evidence_bridge.csv` (`BRG-001..004`).
5. **Advisor & Peer-Review Closure Loop (`REV-001..004`)**: `audit_revision_closure` / `paperrigor closure check` — 3-way checks reviewer/advisor comments + response letter + `v1`/`v2` drafts for phantom edits, unchanged `v1` quotes, missing responses, and new `v2` regressions.
6. **Multi-Agent Persistent Review Ledger**: `collaborate_review_ledger` / `paperrigor ledger sync|status|submit-agent|adjudicate|handoff` — edit-resilient `TextQuoteAnchor` tracking, anti-hallucination agent submission gate, expiring composite-evidence waivers, and role-partitioned handoffs.

## Boundaries
- 23/24 MCP tools (`openWorldHint: false`) run 100% locally with zero network imports.
- Only `verify_bibtex_online` / `--verify-online` contacts Crossref/OpenAlex (DOIs only).
"""


def init_workspace(
    target_dir: str | Path,
    profile: str = "general",
    force: bool = False,
    with_agent: bool = False,
) -> list[str]:
    """Create starter configuration, reading note, provenance ledger, terminology CSV, bibliography, checklist, CI, and optional multi-client agent files."""
    root = Path(target_dir)
    root.mkdir(parents=True, exist_ok=True)
    created: list[str] = []

    def _write_if_needed(rel_path: str, content: str) -> None:
        dest = root / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and not force:
            return
        dest.write_text(content, encoding="utf-8")
        created.append(str(dest))

    cfg_content = STARTER_CONFIG.replace('profile = "optica"', f'profile = "{profile}"')
    _write_if_needed("paperrigor.toml", cfg_content)
    _write_if_needed("references.bib", STARTER_BIB)
    _write_if_needed("DATA_AVAILABILITY.md", STARTER_DATA_AVAILABILITY)
    _write_if_needed("pre_submission_checklist.md", render_checklist_markdown(profile_name=profile))
    _write_if_needed(".github/workflows/paperrigor.yml", STARTER_GH_ACTION)
    _write_if_needed(
        "notes/literature/smith2023sensors.md",
        render_reading_note_template(
            citekey="smith2023sensors",
            title="Thermal flow sensing on suspended SiO2 MEMS membranes",
            layer=2,
            lang="en",
        ),
    )

    if with_agent:
        # Official discovery paths across Codex CLI, Claude Code, Cursor, and portable agentskills.io
        _write_if_needed(".codex/config.toml", STARTER_CODEX_TOML)
        _write_if_needed(".mcp.json", STARTER_MCP_JSON)
        _write_if_needed(".cursor/mcp.json", STARTER_MCP_JSON)
        _write_if_needed("AGENTS.md", STARTER_AGENTS_MD)
        _write_if_needed("CLAUDE.md", STARTER_CLAUDE_MD)
        _write_if_needed(".agents/skills/paperrigor/SKILL.md", STARTER_AGENT_SKILL_MD)
        _write_if_needed(".claude/skills/paperrigor/SKILL.md", STARTER_AGENT_SKILL_MD)
        _write_if_needed("skills/paperrigor/SKILL.md", STARTER_AGENT_SKILL_MD)

    ledger_path = root / "evidence_ledger.csv"
    if not ledger_path.exists() or force:
        write_starter_ledger(ledger_path)
        created.append(str(ledger_path))

    term_path = root / "terminology.csv"
    if not term_path.exists() or force:
        with term_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["preferred_term", "forbidden_aliases", "note"])
            writer.writerow(["thermal flow sensor", "heat flow meter; flow detector", "Use canonical device term across abstract and body"])
            writer.writerow(["percentage points (pp)", "percent points", "Distinguish absolute pp from relative %"])
        created.append(str(term_path))

    return created

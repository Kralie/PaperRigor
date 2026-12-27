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
profile = "optica"            # general | optica | aps | aps_prl | ieee | nature | thesis
fail_on = "P0"                # P0 | P1 | P2 | none
disabled_rules = []
ignored_acronyms = ["RMS", "SNR"]
protected_bib_terms = ["SiO2", "MEMS"]
terminology_file = "terminology.csv"
evidence_ledger_file = "evidence_ledger.csv"
# data_claims_file = "data_claims.csv"  # Opt-in: machine-verify bound prose numbers against CSV/TSV/JSON (DAT-001..006)
bib_file = "references.bib"
reading_notes_path = "notes/literature"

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

STARTER_AGENTS_MD = """# Research Writing & Verification Rules (PaperRigor)

1. **Deterministic Verification Before Finishing**: After editing any `.tex` or `.md` manuscript file, run PaperRigor (`audit_manuscript` via MCP or `paperrigor check` via CLI) and resolve every `P0` blocking finding.
2. **Epistemic Continuity (Read -> Write)**: When reading papers or Zotero/Obsidian highlights, classify epistemic strength (`L1`–`L5`) via `decode_academic_text` / `paperrigor read decode` and record scope caveats in `notes/literature/<citekey>.md`. Do not inflate `L4`/`L5` hedged literature findings into `L1` assertions (`CIT-005`).
3. **Opt-In Quantitative Claim-vs-Source Verification**: Whenever the project maintains a `data_claims.csv` manifest (or you want to verify key `n=`, `%`, `mean +/- SD`, or range numbers against local CSV/TSV/JSON tables), run `audit_data_claims` / `paperrigor data check` (or bind lines with `% pr:claim=ID` / `<!-- pr:claim=ID -->`). Never guess or force-match unbound numbers.
4. **Zero Fabricated Citations or Metrics**: Never invent DOIs, sample sizes, or experimental results. Before submitting or citing new external entries, verify DOIs via `verify_bibtex_online` or `paperrigor bib references.bib --verify-online` (explicit opt-in; transmits only public DOIs, never manuscript text).
5. **Peer-Review Rebuttal Discipline**: Use `rebuttal_studio` or `paperrigor rebuttal check` to guarantee 100% reviewer comment coverage, zero unresolved placeholders, neutral scholarly tone, and valid revised manuscript line bounds.
"""

STARTER_CLAUDE_MD = """# PaperRigor Instructions for Claude Code

See `AGENTS.md` and `.claude/skills/paperrigor/SKILL.md` for full verification rules.

- Use PaperRigor MCP tools (`.mcp.json`) or CLI (`paperrigor`) after editing `.tex`/`.md`/`.bib`/rebuttal files.
- Resolve all `P0` findings before declaring a manuscript or rebuttal ready.
- Keep `verify_bibtex_online` / `--verify-online` strictly opt-in (transmits public DOIs only).
"""

STARTER_AGENT_SKILL_MD = """---
name: paperrigor
description: Deterministic local-first scientific reading-to-writing verification workbench (epistemic decoding, Zotero/Obsidian note import, reading/phrasebank lookup, LaTeX/Markdown rigor audit, terminology check, BibTeX hygiene & opt-in Crossref/OpenAlex DOI check, claim-evidence ledger, opt-in quantitative data-claim verification against CSV/TSV/JSON tables, pre-submission checklist, and peer-review rebuttal auditing) via CLI or stdio MCP.
---

# PaperRigor Agent Skill

Use PaperRigor as the deterministic verification backbone when helping a researcher read papers, manage citations, verify quantitative claims against source tables, draft or polish a LaTeX/Markdown manuscript, or respond to peer reviewers.

## Direct Agent-Callable MCP Tools (18 Tools — Full CLI Parity)
- **Reading & Knowledge**: `decode_academic_text`, `scaffold_reading_note`, `import_reading_notes`, `query_reading_bank`, `query_phrasebank`
- **Manuscript & Terminology**: `audit_manuscript` (auto-discovers `paperrigor.toml` and companion files, including optional `data_claims.csv`), `audit_terminology`
- **Bibliography**: `audit_bibtex` (local hygiene + safe `--fix`), `verify_bibtex_online` (**ONLY** tool with `openWorldHint: true`; explicit opt-in Crossref/OpenAlex DOI & retraction check)
- **Evidence Provenance**: `init_evidence_ledger`, `audit_evidence_ledger`
- **Quantitative Source Verification (Opt-In)**: `scaffold_data_claims` (inspect CSV/TSV/JSON or emit starter `data_claims.csv`), `audit_data_claims` (verify bound `n`/`N`/`nunique`, `%`, `mean +/- SD`, `median [Q1, Q3]`, ranges, SI units, rounding `DAT-001..006`)
- **Rebuttal & Checklist**: `rebuttal_studio` (`scaffold` | `check`), `generate_checklist` (`markdown` | `csv`)
- **Discovery & Setup**: `list_rules_and_profiles` (all rules, profiles & canonical CSV schemas), `init_workspace`, `get_agent_config`

## Canonical Companion CSV Schemas
- `evidence_ledger.csv`: `claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes`
- `data_claims.csv` (opt-in): `claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes`
- `terminology.csv`: `preferred_term,forbidden_aliases,note` (`forbidden_variants` also accepted as alias)

## Preferred Tool Sequence (MCP or CLI)
1. **Inspect Rules/Schemas**: `list_rules_and_profiles` / `paperrigor rules` & `paperrigor profiles`.
2. **Read -> Evidence**: `decode_academic_text` -> `scaffold_reading_note` -> `import_reading_notes` (`paperrigor read decode|note|import --to-ledger evidence_ledger.csv --append`).
3. **Data -> Quantitative Claims (Opt-In)**: `scaffold_data_claims` -> bind manuscript lines with `% pr:claim=ID` (LaTeX) or `<!-- pr:claim=ID -->` (Markdown) or unique `manuscript_anchor` -> `audit_data_claims` (`paperrigor data check data_claims.csv --manuscript paper.md`).
4. **Write -> Audit**: `audit_manuscript` / `paperrigor check manuscript.tex` (auto-discovers `paperrigor.toml`).
5. **BibTeX Hygiene**: `audit_bibtex` (`fix=true`) / `paperrigor bib references.bib --fix`, plus explicit opt-in `verify_bibtex_online` / `paperrigor bib references.bib --verify-online`.
6. **Revise -> Rebuttal**: `rebuttal_studio(action="scaffold"|"check")` / `paperrigor rebuttal check`, followed by `generate_checklist`.

## Privacy & Network Boundary
- 17 of 18 MCP tools (`openWorldHint: false`) and all default CLI commands run 100% locally with zero outbound HTTP calls.
- Only `verify_bibtex_online` (`openWorldHint: true`) / `--verify-online` contacts public registries (`api.crossref.org`, `api.openalex.org`), transmitting ONLY public DOIs and never unpublished manuscript prose or local data tables.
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

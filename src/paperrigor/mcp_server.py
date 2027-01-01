"""Zero-dependency Model Context Protocol (MCP) stdio server and Agent config generator.

Implements JSON-RPC 2.0 over stdio compatible with OpenAI Codex CLI, Claude Code,
Cursor, Gemini CLI, and other MCP hosts (supporting protocol versions 2026-07-28,
2025-11-25, 2025-03-26, and 2024-11-05, tool annotations, structuredContent alongside
backwards-compatible TextContent, and both stateful `initialize` and stateless calls).

All diagnostic logging is routed strictly to stderr so stdout remains clean
newline-delimited JSON-RPC frames at all times.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Any, TextIO

from . import __version__
from .bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_file, parse_bibtex_text
from .bridge import RECMAN_BRIDGE_HEADERS, VALID_BRIDGE_SCOPES, load_recman_bridge
from .checklist import render_checklist_csv, render_checklist_markdown
from .claim_graph import (
    CLAIM_GRAPH_SCHEMA_VERSION,
    audit_claim_graph,
    export_citation_strength_rows,
    load_claim_graph,
    render_claim_graph_markdown,
    render_claim_graph_mermaid,
    save_claim_graph,
    scaffold_claim_graph,
)
from .config import VALID_FOCUS, PaperRigorConfig, load_config
from .data_claims import (
    DATA_CLAIMS_HEADERS,
    VALID_DATA_OPS,
    VALID_ROUNDING_MODES,
    audit_data_claims,
    audit_metrics_json,
    build_data_audit_sheet,
    load_data_claims,
    load_metrics_json,
    parse_data_claims_text,
    parse_metrics_json_text,
    render_data_audit_sheet,
    render_starter_data_claims_csv,
    scaffold_data_claims_from_source,
    write_starter_data_claims,
    write_starter_metrics_json,
)
from .diff_engine import compare_manuscripts, render_diff_text
from .evidence import (
    LEDGER_HEADERS,
    VALID_READING_DEPTHS,
    VALID_STATUSES,
    VALID_TIERS,
    audit_evidence_ledger,
    load_evidence_ledger,
    parse_evidence_ledger_text,
    write_starter_ledger,
)
from .models import AuditReport
from .parsers import parse_latex_text, parse_manuscript, parse_markdown_text
from .pdf_extract import extract_pdf_file, extract_pdf_reading_cards
from .phrasebank import PHRASEBANK
from .profiles import PROFILES
from .reading import (
    CITATION_STRENGTH_CSV_HEADERS,
    audit_reading_text,
    decode_academic_text,
    export_cards_to_ledger_csv,
    load_reading_cards,
    parse_zotero_or_obsidian_notes,
    render_reading_note_template,
)
from .reading_bank import EPISTEMIC_SCALE, READING_EXAMPLES_BANK
from .rebuttal import (
    audit_rebuttal,
    parse_docx_advisor_comments,
    parse_reviewer_comments,
    scaffold_response_letter,
)
from .reporters import render_report
from .review_ledger import (
    ALLOWED_ADJUDICATION_DECISIONS,
    ALLOWED_AGENT_ROLES,
    DEFAULT_LEDGER_REL,
    LEDGER_SCHEMA_VERSION,
    adjudicate_finding,
    export_handoff,
    infer_ledger_workspace,
    load_review_ledger,
    record_closure_round_in_ledger,
    save_review_ledger,
    submit_agent_findings,
    summarize_ledger,
    sync_ledger,
)
from .revision_loop import render_closure_markdown, verify_revision_closure
from .rules import (
    audit_manuscript,
    get_all_rules_catalog,
    run_terminology_audit,
    run_terminology_audit_text,
)
from .scaffold import init_workspace
from .synthesis import synthesize_reading_cards

SUPPORTED_PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-11-25"

CANONICAL_SCHEMAS: dict[str, Any] = {
    "evidence_ledger_csv": {
        "headers": list(LEDGER_HEADERS),
        "required_columns": ["claim_id", "evidence_tier"],
        "valid_evidence_tiers": sorted(VALID_TIERS),
        "valid_reading_depths": sorted(VALID_READING_DEPTHS),
        "valid_verification_statuses": sorted(VALID_STATUSES),
        "source_ref_conventions": [
            "bib:<citekey> (verified against references.bib when provided)",
            "file:<relative/path> (confined inside ledger workspace directory)",
            "recman:<evidence_id|file_id> (joined against optional recman evidence_bridge.csv)",
            "DOI or dataset accession",
        ],
    },
    "citation_strength_csv": {
        "headers": list(CITATION_STRENGTH_CSV_HEADERS),
        "required_columns": ["citekey", "epistemic_level"],
        "valid_epistemic_levels": ["L1", "L2", "L3", "L4", "L5"],
        "usage": "Lightweight 3-column alternative to full reading notes for CIT-005 citation tone-shift checks.",
    },
    "metrics_json": {
        "schema_version": "paperrigor.metrics.v1",
        "supported_ops": ["count", "value", "mean_sd", "median_iqr", "range", "pct"],
        "binding_conventions": [
            "Inline comment tags: '% pr:metric=KEY' (LaTeX) or '<!-- pr:metric=KEY -->' (Markdown).",
            "Optional unique 'manuscript_anchor' and/or 'manuscript_pattern' on metric spec objects.",
            "Minimal L1 zero-CSV alternative when raw data stays in Excel/Origin/Prism.",
        ],
    },
    "data_claims_csv": {
        "headers": list(DATA_CLAIMS_HEADERS),
        "required_columns": ["claim_id", "source_file", "op"],
        "valid_ops": sorted(VALID_DATA_OPS),
        "valid_rounding_modes": sorted(VALID_ROUNDING_MODES) + ["abs:<tol>", "rel:<tol>"],
        "binding_conventions": [
            "Inline comment tags: '% pr:claim=ID' (LaTeX) or '<!-- pr:claim=ID -->' (Markdown); comma-separated multi-tags and repeated occurrences (Abstract + Results) supported.",
            "Optional unique clause-level 'manuscript_anchor' and/or 'manuscript_pattern' (regex capturing scalar group 1, or for composite ops mean_sd/range/median_iqr: positional/named groups or a span containing the full composite expression).",
            "For op='pct', numerator 'filter' is evaluated strictly within the subset matched by 'denominator_filter' (denominator_filter AND filter).",
            "Optional 'reported_value' checks the manifest directly even without a manuscript.",
            "Strictly opt-in: unbound prose numbers are never force-matched; ambiguous spans abstain via DAT-005.",
        ],
    },
    "recman_bridge_csv": {
        "headers": list(RECMAN_BRIDGE_HEADERS),
        "optional_columns": ["manuscript_scope", "exported_at_utc"],
        "valid_scopes": sorted(VALID_BRIDGE_SCOPES),
        "join_keys": [
            "evidence_ledger.csv source_ref=recman:<evidence_id|file_id>, claim_id==evidence_id, or file:<rel_path>==rel_path",
            "data_claims.csv source_file==rel_path",
            "Manuscript inline tags '% pr:recman=<ID>' or '<!-- pr:recman=<ID> -->'",
            "Manuscript citations matching cite_keys (filtered by optional manuscript_scope)",
        ],
    },
    "claim_graph_json": {
        "schema_version": CLAIM_GRAPH_SCHEMA_VERSION,
        "top_level_keys": ["schema_version", "manuscript_id", "questions", "claims", "evidence", "edges"],
        "edge_relations": ["supports", "contradicts", "qualifies", "requires_data", "derived_from"],
        "rules": ["CGH-001", "CGH-002", "CGH-003", "CGH-004", "CGH-005"],
    },
    "review_ledger_json": {
        "schema_version": LEDGER_SCHEMA_VERSION,
        "default_path": DEFAULT_LEDGER_REL,
        "allowed_agent_roles": sorted(ALLOWED_AGENT_ROLES),
        "allowed_adjudication_decisions": sorted(ALLOWED_ADJUDICATION_DECISIONS),
        "anchor_type": "TextQuoteSelector",
    },
    "terminology_csv": {
        "headers": ["preferred_term", "forbidden_aliases", "note"],
        "accepted_alias_columns": ["forbidden_aliases", "forbidden_variants", "aliases"],
        "accepted_note_columns": ["note", "notes"],
        "alias_delimiters": [";", "|", ","],
    },
}


def _annotations(
    *,
    read_only: bool = True,
    destructive: bool = False,
    idempotent: bool = True,
    open_world: bool = False,
) -> dict[str, bool]:
    return {
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }


MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "audit_manuscript",
        "title": "Audit Word (.docx), LaTeX, or Markdown Manuscript",
        "description": (
            "Audit a Word (.docx), LaTeX (.tex), or Markdown (.md) academic manuscript (by file path or inline text) "
            "against journal/thesis/ai_draft profiles, zero-CSV revision consistency (CON-001..004), "
            "statistical consistency (STT-001..003), structured table-to-prose & cross-ref integrity (TBL-001..002), "
            "BibTeX keys, Claim-Evidence Provenance Ledger, optional Claim Graph (CGH-001..005), optional L1 metrics.json "
            "or L2 data_claims.csv (DAT-001..006), optional decoupled recman evidence_bridge.csv (BRG-001..004), "
            "terminology CSV, and reading-note / 3-column citation_strength.csv epistemic alignment (CIT-005). "
            "Supports focus='ai_risks' to fold low-value surface alerts and always reports verification_coverage. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "manuscript_path": {"type": "string", "description": "Path to .docx, .tex, or .md manuscript file."},
                "manuscript_text": {"type": "string", "description": "Inline manuscript content (used if manuscript_path is omitted)."},
                "format": {"type": "string", "enum": ["latex", "markdown"], "description": "Format hint when passing inline manuscript_text."},
                "profile": {"type": "string", "enum": sorted(PROFILES.keys()), "description": "Journal/thesis/ai_draft profile override (defaults to config profile or 'general')."},
                "focus": {"type": "string", "enum": sorted(VALID_FOCUS), "description": "Output focus: 'all' or 'ai_risks' (folds low-value surface alerts into metrics; default for profile='ai_draft')."},
                "bib_path": {"type": "string", "description": "Optional path to .bib file."},
                "bib_text": {"type": "string", "description": "Optional inline BibTeX text (used if bib_path is omitted)."},
                "ledger_path": {"type": "string", "description": "Optional path to canonical evidence_ledger.csv."},
                "ledger_text": {"type": "string", "description": "Optional inline canonical evidence_ledger.csv text."},
                "claim_graph_path": {"type": "string", "description": "Optional path to pre-writing claim_graph.json (CGH-001..005)."},
                "claim_graph_json": {"type": "object", "description": "Optional inline Claim Graph JSON object (CGH-001..005)."},
                "metrics_path": {"type": "string", "description": "Optional path to minimal L1 metrics.json for zero-CSV pr:metric=KEY verification."},
                "metrics_text": {"type": "string", "description": "Optional inline L1 metrics.json content."},
                "data_claims_path": {"type": "string", "description": "Optional opt-in path to data_claims.csv for DAT-001..006 quantitative source verification."},
                "data_claims_text": {"type": "string", "description": "Optional inline data_claims.csv text."},
                "data_base_dir": {"type": "string", "description": "Optional workspace base directory for resolving relative source_file paths when data_claims_text is passed inline."},
                "recman_bridge_path": {"type": "string", "description": "Optional path to decoupled recman evidence_bridge.csv snapshot (BRG-001..004)."},
                "recman_bridge_text": {"type": "string", "description": "Optional inline recman evidence_bridge.csv text."},
                "recman_root": {"type": "string", "description": "Optional read-only recman workspace root for live SHA-256 verification of joined artifacts."},
                "recman_bridge_scope": {"type": "string", "enum": sorted(VALID_BRIDGE_SCOPES), "description": "Bridge audit scope: 'auto' (manuscript-scoped when manuscript/ledger present), 'manuscript', or 'project'."},
                "recman_bridge_max_age_hours": {"type": "number", "description": "Maximum allowed bridge snapshot age in hours before BRG-004 warning (default: 168)."},
                "terminology_path": {"type": "string", "description": "Optional path to terminology.csv."},
                "terminology_text": {"type": "string", "description": "Optional inline terminology CSV text."},
                "reading_notes_path": {"type": "string", "description": "Optional path to reading notes (.md file/dir) OR lightweight 3-column citation_strength.csv for CIT-005."},
                "reading_notes_text": {"type": "string", "description": "Optional inline reading notes Markdown OR 3-column citation_strength.csv text for CIT-005."},
                "citation_strength_path": {"type": "string", "description": "Alias for reading_notes_path targeting a 3-column citation_strength.csv file (CIT-005)."},
                "citation_strength_text": {"type": "string", "description": "Alias for reading_notes_text targeting inline 3-column citation_strength.csv content (CIT-005)."},
                "config_path": {"type": "string", "description": "Optional explicit path to paperrigor.toml or JSON config."},
                "no_config": {"type": "boolean", "default": False, "description": "Disable paperrigor.toml auto-discovery."},
                "output_format": {"type": "string", "enum": ["json", "text", "markdown", "html", "sarif"], "default": "json", "description": "Optional formatted report string included as 'rendered_report' when not 'json'."},
            },
            "anyOf": [{"required": ["manuscript_path"]}, {"required": ["manuscript_text"]}],
        },
    },
    {
        "name": "decode_academic_text",
        "title": "Decode Academic Text (L1-L5 Epistemic Scale)",
        "description": (
            "Decode English/bilingual academic sentences, paper excerpts, or figure captions "
            "(inline text or file path) into L1-L5 epistemic strength, observation vs. inference "
            "boundary flags (RDG-001..006), partial negation, equation conditions, and caption caveats. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Inline academic sentence, paragraph, abstract, or caption to decode."},
                "file_path": {"type": "string", "description": "Optional path to a text/Markdown excerpt file (used if text is omitted)."},
                "target_name": {"type": "string", "default": "<excerpt>"},
                "output_format": {"type": "string", "enum": ["json", "text", "markdown", "html", "sarif"], "default": "json"},
            },
            "anyOf": [{"required": ["text"]}, {"required": ["file_path"]}],
        },
    },
    {
        "name": "scaffold_reading_note",
        "title": "Scaffold 3-Layer Reading Note",
        "description": (
            "Generate a durable plain-text 3-layer PhD reading note template (EN or ZH) keyed by "
            "BibTeX citekey, and optionally write it to disk (never overwriting unless overwrite=true). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "citekey": {"type": "string", "description": "BibTeX citation key (e.g., chen2022polyimide)."},
                "title": {"type": "string", "default": "", "description": "Optional paper title."},
                "layer": {"type": "integer", "enum": [1, 2, 3], "default": 2, "description": "1=Survey, 2=Argument, 3=Machinery/Code."},
                "lang": {"type": "string", "enum": ["en", "zh"], "default": "en"},
                "zotero_uri": {"type": "string", "default": "", "description": "Optional zotero://select/items/... URI."},
                "output_path": {"type": "string", "description": "Optional file path to save the note Markdown."},
                "overwrite": {"type": "boolean", "default": False, "description": "Allow overwriting an existing output_path."},
            },
            "required": ["citekey"],
        },
    },
    {
        "name": "import_reading_notes",
        "title": "Import Zotero/Obsidian Reading Notes",
        "description": (
            "Parse Zotero Markdown annotation exports or Obsidian literature notes into structured "
            "ReadingCards (citekey, page, L1-L5 epistemic level, scope caveats) and optionally "
            "export/append them into a canonical evidence_ledger.csv (safely rejecting non-canonical CSVs on append). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "notes_path": {"type": "string", "description": "Path to a Markdown reading note or directory of notes."},
                "notes_text": {"type": "string", "description": "Inline Zotero/Obsidian Markdown text (if notes_path omitted)."},
                "default_citekey": {"type": "string", "description": "Fallback BibTeX citekey if not present in frontmatter/headings."},
                "export_ledger_path": {"type": "string", "description": "Optional canonical evidence_ledger.csv path to write or append rows."},
                "append": {"type": "boolean", "default": True, "description": "Append/deduplicate when export_ledger_path already exists (validates headers first)."},
            },
            "anyOf": [{"required": ["notes_path"]}, {"required": ["notes_text"]}],
        },
    },
    {
        "name": "query_reading_bank",
        "title": "Query Curated Reading Examples Bank & L1-L5 Scale",
        "description": (
            "Browse or filter PaperRigor's 24 cross-disciplinary synthetic reading examples "
            "(syntax, hedge, result, equation) and L1-L5 epistemic calibration scale directly via tool call. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "module": {"type": "string", "enum": ["all", "syntax", "hedge", "result", "equation"], "default": "all"},
                "epistemic_level": {"type": "string", "enum": ["L1", "L2", "L3", "L4", "L5"], "description": "Optional epistemic level filter."},
                "keyword": {"type": "string", "description": "Optional case-insensitive keyword filter across discipline, pattern, sentence, and takeaway."},
                "include_scale": {"type": "boolean", "default": True, "description": "Include the L1-L5 epistemic calibration rubric."},
            },
        },
    },
    {
        "name": "query_phrasebank",
        "title": "Query Bilingual Academic Phrasebank",
        "description": (
            "Retrieve curated EN/ZH overclaimed-vs-grounded academic writing contrast pairs "
            "(title novelty, CARS gap, pp vs %, simulation vs experiment, figure captions, peer-review disagreement). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "description": "Optional category substring filter (EN or ZH); omit or pass 'all' for all categories."},
                "keyword": {"type": "string", "description": "Optional keyword filter across examples and rationale."},
            },
        },
    },
    {
        "name": "audit_bibtex",
        "title": "Audit & Normalize BibTeX Locally",
        "description": (
            "Audit a BibTeX/BibLaTeX file locally (BIB-001..012, CIT-001/002) with optional "
            "paperrigor.toml protected_bib_terms/disabled_rules, and optionally return or write "
            "safely normalized, macro-preserving BibTeX. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "bib_path": {"type": "string", "description": "Path to .bib file."},
                "bib_text": {"type": "string", "description": "Inline BibTeX text (if bib_path omitted)."},
                "manuscript_path": {"type": "string", "description": "Optional manuscript path for bidirectional citation checks."},
                "config_path": {"type": "string", "description": "Optional path to paperrigor.toml."},
                "no_config": {"type": "boolean", "default": False},
                "fix": {"type": "boolean", "default": False, "description": "If true, also compute safely normalized BibTeX."},
                "strip_internal_notes": {"type": "boolean", "default": False, "description": "With fix=true, strip internal TODO/draft notes from note/annote fields."},
                "write_path": {"type": "string", "description": "With fix=true, optionally write normalized BibTeX atomically to this path."},
                "in_place": {"type": "boolean", "default": False, "description": "With fix=true and bib_path, atomically overwrite bib_path."},
                "output_format": {"type": "string", "enum": ["json", "text", "markdown", "html", "sarif"], "default": "json"},
            },
            "anyOf": [{"required": ["bib_path"]}, {"required": ["bib_text"]}],
        },
    },
    {
        "name": "verify_bibtex_online",
        "title": "Verify BibTeX DOIs Online (Explicit Opt-In)",
        "description": (
            "EXPLICIT OPT-IN NETWORK TOOL: Verify BibTeX DOIs against public Crossref and OpenAlex "
            "registries to catch hallucinated/invalid DOIs (BIB-013), retracted papers (BIB-014), "
            "title/year mismatches (BIB-015), unreachable registries (BIB-016), and missing-DOI blind spots "
            "(BIB-017 P2 on @article/@inproceedings; never flags missing DOI as fake and cleanly skips non-DOI types). "
            "Always returns verification_coverage. Transmits ONLY public DOIs, never manuscript prose."
        ),
        "annotations": _annotations(read_only=True, open_world=True),
        "inputSchema": {
            "type": "object",
            "properties": {
                "bib_path": {"type": "string", "description": "Path to .bib file."},
                "bib_text": {"type": "string", "description": "Inline BibTeX text (if bib_path omitted)."},
                "cache_path": {"type": "string", "description": "Optional JSON cache path."},
                "mailto": {"type": "string", "default": "", "description": "Optional polite-pool contact email for Crossref User-Agent."},
                "timeout": {"type": "number", "default": 15.0, "description": "HTTP timeout in seconds."},
                "config_path": {"type": "string", "description": "Optional paperrigor.toml path (for disabled_rules)."},
                "no_config": {"type": "boolean", "default": False},
            },
            "anyOf": [{"required": ["bib_path"]}, {"required": ["bib_text"]}],
        },
    },
    {
        "name": "audit_evidence_ledger",
        "title": "Audit Claim-Evidence Provenance Ledger",
        "description": (
            "Audit a canonical Claim-Evidence Provenance Ledger CSV (EVD-001..007) checking evidence "
            "tiers, local file paths (confined to project root), BibTeX key existence, and verification status. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ledger_path": {"type": "string", "description": "Path to evidence_ledger.csv."},
                "ledger_text": {"type": "string", "description": "Inline canonical CSV text (if ledger_path omitted)."},
                "bib_path": {"type": "string", "description": "Optional .bib file to verify bib:<key> references."},
                "config_path": {"type": "string", "description": "Optional paperrigor.toml path."},
                "no_config": {"type": "boolean", "default": False},
                "output_format": {"type": "string", "enum": ["json", "text", "markdown", "html", "sarif"], "default": "json"},
            },
            "anyOf": [{"required": ["ledger_path"]}, {"required": ["ledger_text"]}],
        },
    },
    {
        "name": "init_evidence_ledger",
        "title": "Initialize Canonical Claim-Evidence Ledger",
        "description": (
            "Return the canonical Claim-Evidence Provenance Ledger CSV and schema enums (either 3 demo starter rows "
            "or a clean header-only CSV when empty=true—recommended before import_reading_notes), "
            "optionally writing it to output_path (without overwriting unless overwrite=true). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string", "description": "Optional path to write canonical evidence_ledger.csv."},
                "empty": {"type": "boolean", "default": False, "description": "If true, write only the canonical 9-column CSV header without sample rows (recommended before import_reading_notes)."},
                "overwrite": {"type": "boolean", "default": False, "description": "Allow overwriting an existing output_path."},
            },
        },
    },
    {
        "name": "audit_data_claims",
        "title": "Audit Quantitative Claims (L0 Audit Sheet / L1 metrics.json / L2 data_claims.csv)",
        "description": (
            "Three-level deterministic quantitative verification without Excel parsers (DAT-001..006): "
            "(1) L0 zero-CSV mode='audit_sheet' extracts high-risk numbers (n, mean +/- SD, %, p-values, units) from a manuscript into a 5-min manual checklist (markdown/csv/json); "
            "(2) L1 minimal metrics_path/metrics_text checks pr:metric=KEY tags against a small metrics.json; "
            "(3) L2 opt-in data_claims_path/data_claims_text recomputes stats from local CSV/TSV/JSON tables. "
            "Never force-matches unbound numbers; abstains conservatively (DAT-005) on ambiguity. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["check", "audit_sheet"], "default": "check", "description": "'check' verifies L1 metrics.json or L2 data_claims.csv; 'audit_sheet' generates an L0 zero-CSV 5-min manual checklist from manuscript."},
                "data_claims_path": {"type": "string", "description": "Path to L2 data_claims.csv manifest."},
                "data_claims_text": {"type": "string", "description": "Inline L2 data_claims.csv content."},
                "metrics_path": {"type": "string", "description": "Path to L1 minimal metrics.json file."},
                "metrics_text": {"type": "string", "description": "Inline L1 minimal metrics.json content."},
                "manuscript_path": {"type": "string", "description": "Path to .tex or .md manuscript (required for mode='audit_sheet' and L1 metrics.json)."},
                "manuscript_text": {"type": "string", "description": "Optional inline manuscript text."},
                "format": {"type": "string", "enum": ["latex", "markdown"], "default": "markdown", "description": "Format hint when passing inline manuscript_text."},
                "sheet_format": {"type": "string", "enum": ["markdown", "csv", "json"], "default": "markdown", "description": "Rendered format when mode='audit_sheet'."},
                "base_dir": {"type": "string", "description": "Workspace root for resolving relative source_file paths (defaults to data_claims_path parent or manuscript_path parent)."},
                "config_path": {"type": "string", "description": "Optional paperrigor.toml path (for disabled_rules)."},
                "no_config": {"type": "boolean", "default": False},
                "output_format": {"type": "string", "enum": ["json", "text", "markdown", "html", "sarif"], "default": "json"},
            },
            "anyOf": [
                {"required": ["data_claims_path"]},
                {"required": ["data_claims_text"]},
                {"required": ["metrics_path"]},
                {"required": ["metrics_text"]},
                {"required": ["manuscript_path"]},
                {"required": ["manuscript_text"]},
            ],
        },
    },
    {
        "name": "scaffold_data_claims",
        "title": "Scaffold Quantitative Data Claims or Minimal metrics.json (Opt-In)",
        "description": (
            "Inspect a local CSV, TSV, or JSON data table and generate a ready-to-bind data_claims.csv "
            "manifest, emit a starter/empty data_claims.csv template, or emit a minimal L1 metrics.json "
            "template when kind='metrics_json'. Optionally writes to output_path (refusing overwrite "
            "unless overwrite=true). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["data_claims_csv", "metrics_json"], "default": "data_claims_csv", "description": "Choose 'data_claims_csv' (L2) or 'metrics_json' (L1 minimal zero-CSV template)."},
                "source_path": {"type": "string", "description": "Optional path to a local CSV, TSV, or JSON table to inspect and scaffold rows from."},
                "source_rel": {"type": "string", "default": "", "description": "Relative source_file path to record in data_claims.csv (defaults to basename or relative to output_path)."},
                "row_filter": {"type": "string", "default": "", "description": "Optional filter expression (e.g., 'status==valid') applied when scaffolding summary rows."},
                "prefix": {"type": "string", "default": "DAT", "description": "Claim ID prefix (default: DAT)."},
                "empty": {"type": "boolean", "default": False, "description": "When source_path is omitted, emit only the 13-column header without starter rows."},
                "output_path": {"type": "string", "description": "Optional path to write output file."},
                "overwrite": {"type": "boolean", "default": False, "description": "Allow overwriting an existing output_path."},
            },
        },
    },
    {
        "name": "audit_terminology",
        "title": "Audit Manuscript Terminology Consistency",
        "description": (
            "Run standalone terminology consistency checks (TRM-001) on a LaTeX/Markdown manuscript "
            "(path or inline text) against a terminology CSV (preferred_term, forbidden_aliases, note). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "manuscript_path": {"type": "string", "description": "Path to .tex or .md manuscript."},
                "manuscript_text": {"type": "string", "description": "Inline manuscript content."},
                "format": {"type": "string", "enum": ["latex", "markdown"], "default": "markdown"},
                "terminology_path": {"type": "string", "description": "Path to terminology.csv."},
                "terminology_text": {"type": "string", "description": "Inline terminology CSV content."},
            },
            "anyOf": [{"required": ["manuscript_path"]}, {"required": ["manuscript_text"]}],
        },
    },
    {
        "name": "rebuttal_studio",
        "title": "Peer-Review Rebuttal Scaffolder & Auditor",
        "description": (
            "Scaffold a bilingual point-by-point rebuttal template ('scaffold') from reviewer comments (.txt/.md) "
            "or Word advisor margin comments (.docx) or audit an existing rebuttal letter ('check') for 100% comment coverage, "
            "placeholders, defensive/dismissive tone, tracked-changes declaration, and line bounds (REB-001..006). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["scaffold", "check"], "default": "check"},
                "comments_path": {"type": "string", "description": "Path to reviewer comments (.txt/.md) or commented Word draft (.docx)."},
                "comments_text": {"type": "string", "description": "Inline reviewer comments."},
                "response_path": {"type": "string", "description": "Path to rebuttal response file (for action='check')."},
                "response_text": {"type": "string", "description": "Inline rebuttal text (for action='check')."},
                "manuscript_path": {"type": "string", "description": "Optional revised manuscript (.docx/.tex/.md) for line-bound checking."},
                "max_line": {"type": "integer", "description": "Optional explicit maximum line number (>= 1)."},
                "lang": {"type": "string", "enum": ["en", "zh"], "default": "en"},
                "config_path": {"type": "string", "description": "Optional paperrigor.toml path."},
                "no_config": {"type": "boolean", "default": False},
                "output_format": {"type": "string", "enum": ["json", "text", "markdown", "html", "sarif"], "default": "json"},
            },
        },
    },
    {
        "name": "generate_checklist",
        "title": "Generate Profile-Aware Pre-Submission Checklist",
        "description": (
            "Generate an execution-aware pre-submission checklist (Markdown or CSV, EN or ZH) for a "
            "journal/thesis profile, optionally populated from manuscript, BibTeX, ledger, data_claims, "
            "terminology, reading notes, and rebuttal files (with paperrigor.toml auto-discovery). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {"type": "string", "enum": sorted(PROFILES.keys()), "description": "Target journal/thesis profile (defaults to config or 'general')."},
                "lang": {"type": "string", "enum": ["en", "zh"], "default": "en"},
                "format": {"type": "string", "enum": ["markdown", "csv"], "default": "markdown"},
                "manuscript_path": {"type": "string"},
                "manuscript_text": {"type": "string"},
                "manuscript_format": {"type": "string", "enum": ["latex", "markdown"], "default": "markdown"},
                "bib_path": {"type": "string"},
                "ledger_path": {"type": "string"},
                "data_claims_path": {"type": "string"},
                "terminology_path": {"type": "string"},
                "reading_notes_path": {"type": "string"},
                "rebuttal_path": {"type": "string"},
                "comments_path": {"type": "string"},
                "config_path": {"type": "string"},
                "no_config": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "list_rules_and_profiles",
        "title": "List All Audit Rules, Journal Profiles & Companion Schemas",
        "description": (
            "List all 72 built-in PaperRigor audit rules (manuscript, revision consistency CON-001..003, "
            "terminology, BibTeX, online BIB-013..017, evidence ledger, quantitative data claims / metrics.json, "
            "recman bridge BRG-001..004, reading boundary, rebuttal), all 8 profiles (including ai_draft), "
            "and canonical companion schemas. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "description": "Optional category or rule-ID prefix filter (e.g., 'BIB', 'CON', 'BRG', 'DAT', 'RDG', 'Rebuttal')."},
                "include_profiles": {"type": "boolean", "default": True},
                "include_schemas": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "init_workspace",
        "title": "Initialize PaperRigor Manuscript & Agent Workspace",
        "description": (
            "Scaffold a reproducible PaperRigor manuscript workspace (paperrigor.toml, starter "
            "references.bib, evidence_ledger.csv, terminology.csv, reading note, checklist, CI, and "
            "optional Codex/Claude Code/Cursor agent configs & SKILL.md). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_dir": {"type": "string", "description": "Directory path to initialize."},
                "profile": {"type": "string", "enum": sorted(PROFILES.keys()), "default": "general"},
                "with_agent": {"type": "boolean", "default": True, "description": "Also create .codex/config.toml, .mcp.json, .cursor/mcp.json, AGENTS.md, CLAUDE.md, and SKILL.md in .agents/skills, .claude/skills, and skills."},
                "force": {"type": "boolean", "default": False, "description": "Overwrite existing files if true."},
            },
            "required": ["target_dir"],
        },
    },
    {
        "name": "get_agent_config",
        "title": "Generate Agent Integration Config Snippets",
        "description": (
            "Generate copy-pasteable official MCP, SKILL.md, and AGENTS.md/CLAUDE.md configuration "
            "snippets for OpenAI Codex CLI, Claude Code, Cursor, or zero-install Python invocation. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "client": {"type": "string", "enum": ["all", "codex", "claude", "cursor", "agents-md", "zero-install"], "default": "all"},
                "command": {"type": "string", "default": "paperrigor", "description": "Executable name or absolute venv path to paperrigor."},
            },
        },
    },
    {
        "name": "synthesize_reading_notes",
        "title": "Synthesize Multi-Paper Reading Notes & PDFs into Review Matrix & Outline",
        "description": (
            "Organize one or more local PDF papers, Zotero 7 Markdown exports, Obsidian literature notes, "
            "or folders into a verbatim Literature Synthesis Matrix (Markdown + CSV), an evidence-anchored "
            "Literature Review Outline preserving exact page numbers and L1-L5 epistemic framing, and a "
            "ready-to-use 3-column citation_strength.csv for downstream CIT-005 checks. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "notes_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of local .pdf files, .md reading notes, or directories.",
                },
                "notes_path": {"type": "string", "description": "Single local .pdf, .md file, or directory."},
                "notes_texts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of inline Zotero/Obsidian Markdown note strings.",
                },
                "bib_path": {"type": "string", "description": "Optional local .bib file to enrich authors, years, titles, and DOIs."},
                "bib_text": {"type": "string", "description": "Optional inline BibTeX text."},
                "paper_links": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "Optional explicit map of raw key or filename -> target citekey (or ''/'__SEPARATE__' to keep separate).",
                },
                "allow_auto_link": {
                    "type": "boolean",
                    "default": True,
                    "description": "Conservatively link PDFs and matching notes without .bib when unambiguous (default: true).",
                },
                "lang": {"type": "string", "enum": ["en", "zh"], "default": "en"},
                "output_outline_path": {"type": "string", "description": "Optional file path to save the Literature Review Outline Markdown."},
                "output_strength_path": {"type": "string", "description": "Optional file path to save 3-column citation_strength.csv."},
                "overwrite": {"type": "boolean", "default": False, "description": "Allow overwriting output paths if they exist."},
            },
            "anyOf": [
                {"required": ["notes_paths"]},
                {"required": ["notes_path"]},
                {"required": ["notes_texts"]},
            ],
        },
    },
    {
        "name": "compare_manuscript_drafts",
        "title": "Compare Manuscript Revisions (v1 vs v2 across .docx / .md / .tex)",
        "description": (
            "Compare two manuscript revisions (v1 vs v2 across .docx, .md, and .tex, including cross-format pairs) "
            "to surface section/word deltas, quantitative value changes (n, %, mean +/- SD, p-values, units), "
            "citation additions/removals, epistemic tone upgrades on retained citations, and a copy-ready bilingual "
            "Summary of Revisions for advisors. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "old_path": {"type": "string", "description": "Path to earlier draft (.docx, .md, or .tex)."},
                "new_path": {"type": "string", "description": "Path to revised draft (.docx, .md, or .tex)."},
                "old_text": {"type": "string", "description": "Inline earlier draft text (used if old_path is omitted)."},
                "new_text": {"type": "string", "description": "Inline revised draft text (used if new_path is omitted)."},
                "old_format": {"type": "string", "enum": ["markdown", "latex"], "default": "markdown"},
                "new_format": {"type": "string", "enum": ["markdown", "latex"], "default": "markdown"},
                "old_label": {"type": "string", "default": ""},
                "new_label": {"type": "string", "default": ""},
                "lang": {"type": "string", "enum": ["en", "zh"], "default": "en"},
            },
        },
    },
    {
        "name": "audit_claim_graph",
        "title": "Audit Pre-Writing Claim Graph (CGH-001..005) & Export Outline",
        "description": (
            "Deterministically audit a pre-writing Argument–Literature–Data Claim Graph (claim_graph.json) "
            "against optional BibTeX, data_claims.csv, recman evidence_bridge.csv, and drafted manuscript "
            "(CGH-001..005: unsupported claims, broken refs/anchors, epistemic overclaim with primary-data bypass, "
            "unresolved contradictions, pending data gaps), and optionally render Markdown/Mermaid/citation_strength.csv. "
            "Strictly read-only; runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "graph_path": {"type": "string", "description": "Path to claim_graph.json."},
                "graph_json": {"type": "object", "description": "Inline Claim Graph JSON object (used if graph_path is omitted)."},
                "bib_path": {"type": "string", "description": "Optional path to .bib file for bib:<key> verification."},
                "bib_text": {"type": "string", "description": "Optional inline BibTeX text."},
                "data_claims_path": {"type": "string", "description": "Optional path to data_claims.csv for data:<id> verification."},
                "recman_bridge_path": {"type": "string", "description": "Optional path to recman evidence_bridge.csv for recman:<id> verification."},
                "manuscript_path": {"type": "string", "description": "Optional path to manuscript for verifying claim manuscript_anchor links."},
                "manuscript_text": {"type": "string", "description": "Optional inline manuscript text."},
                "workspace_root": {"type": "string", "description": "Workspace root for strictly confined file:<rel_path> verification."},
                "export_format": {"type": "string", "enum": ["none", "markdown", "mermaid", "citation_strength"], "default": "none"},
                "lang": {"type": "string", "enum": ["en", "zh"], "default": "en"},
            },
            "anyOf": [{"required": ["graph_path"]}, {"required": ["graph_json"]}],
        },
    },
    {
        "name": "scaffold_claim_graph",
        "title": "Scaffold Pre-Writing Claim Graph from Reading Cards & Data",
        "description": (
            "Deterministically scaffold a starter claim_graph.json from existing reading cards, BibTeX entries, "
            "data_claims.csv, recman evidence_bridge.csv, or manuscript headings without fabricating facts, "
            "and optionally write it to disk (never overwriting unless overwrite=true). Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "manuscript_id": {"type": "string", "default": "paper_draft"},
                "questions": {"type": "array", "items": {"type": "string"}, "description": "Optional research questions (Q1..Qn)."},
                "reading_notes_path": {"type": "string", "description": "Optional reading notes file/folder to convert into evidence nodes."},
                "bib_path": {"type": "string", "description": "Optional .bib file."},
                "data_claims_path": {"type": "string", "description": "Optional data_claims.csv."},
                "recman_bridge_path": {"type": "string", "description": "Optional recman evidence_bridge.csv."},
                "manuscript_path": {"type": "string", "description": "Optional manuscript for section hints."},
                "output_path": {"type": "string", "description": "Optional path to save claim_graph.json."},
                "overwrite": {"type": "boolean", "default": False, "description": "Allow overwriting existing output_path."},
            },
        },
    },
    {
        "name": "audit_revision_closure",
        "title": "Verify 3-Way Peer-Review & Advisor Revision Closure (REV-001..004)",
        "description": (
            "Cross-verify reviewer/advisor comments (.txt/.md/.docx) + point-by-point response letter + "
            "v1 and v2 manuscripts to detect phantom edits, unchanged-v1 quotes, wording drift, missing responses, "
            "unsubstantiated rebuttals, and newly introduced v2 regressions (REV-001..004). Strictly read-only; runs 100% locally."
        ),
        "annotations": _annotations(read_only=True, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "comments_path": {"type": "string", "description": "Path to reviewer/advisor comments (.txt, .md, or .docx)."},
                "comments_text": {"type": "string", "description": "Inline reviewer/advisor comments text."},
                "response_path": {"type": "string", "description": "Path to point-by-point response letter."},
                "response_text": {"type": "string", "description": "Inline response letter text."},
                "v1_path": {"type": "string", "description": "Path to prior v1 manuscript (.docx, .md, .tex)."},
                "v1_text": {"type": "string", "description": "Inline v1 manuscript text."},
                "v2_path": {"type": "string", "description": "Path to revised v2 manuscript (.docx, .md, .tex)."},
                "v2_text": {"type": "string", "description": "Inline v2 manuscript text."},
                "v1_format": {"type": "string", "enum": ["markdown", "latex"], "default": "markdown"},
                "v2_format": {"type": "string", "enum": ["markdown", "latex"], "default": "markdown"},
                "bib_path": {"type": "string", "description": "Optional shared .bib file for symmetric v1/v2 audit."},
                "v1_bib_path": {"type": "string", "description": "Optional v1-specific .bib file."},
                "v2_bib_path": {"type": "string", "description": "Optional v2-specific .bib file."},
                "profile": {"type": "string", "enum": sorted(PROFILES.keys()), "default": "general"},
                "round_id": {"type": "string", "default": "R1"},
                "lang": {"type": "string", "enum": ["en", "zh"], "default": "en"},
            },
        },
    },
    {
        "name": "collaborate_review_ledger",
        "title": "Collaborate on Persistent Multi-Agent Review Ledger",
        "description": (
            "Manage the persistent edit-resilient multi-agent review ledger (.paperrigor/review_ledger.json): "
            "sync deterministic audits with 4-tier TextQuoteAnchor re-anchoring and expiring composite-evidence waivers, "
            "submit verified external agent findings (strict anti-hallucination Tier 1-3 quote gate & P0 isolation), "
            "record human adjudications (waived/resolved/open), record closure rounds, or export role-partitioned "
            "handoff packets with untrusted-data framing. Runs 100% locally."
        ),
        "annotations": _annotations(read_only=False, destructive=False, idempotent=False, open_world=False),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["sync", "status", "submit_agent_findings", "adjudicate", "handoff", "record_closure"],
                    "description": "Ledger operation to perform.",
                },
                "ledger_path": {"type": "string", "default": DEFAULT_LEDGER_REL, "description": "Path to review_ledger.json."},
                "manuscript_path": {"type": "string", "description": "Path to manuscript (for sync or submit_agent_findings)."},
                "manuscript_text": {"type": "string", "description": "Inline manuscript text (for sync or submit_agent_findings)."},
                "format": {"type": "string", "enum": ["markdown", "latex"], "default": "markdown"},
                "profile": {"type": "string", "enum": sorted(PROFILES.keys()), "default": "general"},
                "bib_path": {"type": "string", "description": "Optional .bib file."},
                "claim_graph_path": {"type": "string", "description": "Optional claim_graph.json."},
                "rev_id": {"type": "string", "default": ""},
                "agent_findings": {"type": "array", "items": {"type": "object"}, "description": "List of agent findings for submit_agent_findings."},
                "finding_id": {"type": "string", "description": "Target finding_id for adjudicate."},
                "decision": {"type": "string", "enum": sorted(ALLOWED_ADJUDICATION_DECISIONS), "description": "Decision for adjudicate."},
                "actor": {"type": "string", "default": "researcher"},
                "rationale": {"type": "string", "default": ""},
                "note": {"type": "string", "default": ""},
                "promote_severity": {"type": "string", "enum": ["", "P0", "P1", "P2"], "default": ""},
                "role": {"type": "string", "default": "all", "description": "Role filter for handoff."},
                "include_resolved": {"type": "boolean", "default": False},
                "round_id": {"type": "string", "default": "R1"},
                "owner": {"type": "string", "default": ""},
                "closure_summary": {"type": "object", "description": "Closure summary object for record_closure."},
            },
            "required": ["action"],
        },
    },
]


MCP_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "paperrigor://profiles",
        "name": "Journal and Thesis Profiles",
        "description": "Built-in PaperRigor profile limits (abstract caps, citation rules, data availability).",
        "mimeType": "application/json",
    },
    {
        "uri": "paperrigor://rules",
        "name": "Complete Audit Rule Catalog",
        "description": "Full catalog of PaperRigor manuscript, terminology, reading, citation, BibTeX, online, ledger, quantitative data-claims, and rebuttal rules.",
        "mimeType": "application/json",
    },
    {
        "uri": "paperrigor://reading/scale",
        "name": "L1-L5 Epistemic Strength Scale",
        "description": "Five-level academic hedging and epistemic strength calibration rubric (EN/ZH).",
        "mimeType": "application/json",
    },
    {
        "uri": "paperrigor://reading/bank",
        "name": "Curated Reading Examples Bank (24 Examples)",
        "description": "24 cross-disciplinary synthetic examples covering syntax, L1-L5 hedging, result-inference boundaries, and equations/captions.",
        "mimeType": "application/json",
    },
    {
        "uri": "paperrigor://phrasebank",
        "name": "Bilingual Academic Phrasebank",
        "description": "Curated EN/ZH overclaimed-vs-grounded academic phrasing contrasts across title, intro, metrics, simulation, captions, and rebuttals.",
        "mimeType": "application/json",
    },
    {
        "uri": "paperrigor://schemas",
        "name": "Canonical Companion CSV Schemas",
        "description": "Required headers and valid enum values for evidence_ledger.csv, data_claims.csv, and terminology.csv.",
        "mimeType": "application/json",
    },
]


MCP_PROMPTS: list[dict[str, Any]] = [
    {
        "name": "deep_read_excerpt",
        "description": "Guide the agent to decode a paper excerpt using PaperRigor and produce a 3-layer reading card.",
        "arguments": [
            {"name": "citekey", "description": "BibTeX citekey for the paper", "required": True},
            {"name": "excerpt", "description": "Key English paragraph or highlight from the paper", "required": True},
        ],
    },
    {
        "name": "audit_and_fix_manuscript",
        "description": "Run PaperRigor manuscript + BibTeX + reading-note + optional quantitative data-claim audits and fix P0/P1 findings iteratively.",
        "arguments": [
            {"name": "manuscript_path", "description": "Path to .tex or .md manuscript", "required": True},
            {"name": "profile", "description": "Target journal/thesis profile", "required": False},
        ],
    },
    {
        "name": "verify_quantitative_claims",
        "description": "Scaffold or audit an opt-in data_claims.csv manifest against local CSV/TSV/JSON tables and explicitly bound manuscript lines.",
        "arguments": [
            {"name": "data_claims_path", "description": "Path to data_claims.csv", "required": True},
            {"name": "manuscript_path", "description": "Optional path to .tex or .md manuscript", "required": False},
        ],
    },
    {
        "name": "calibrate_citation_strength",
        "description": "Cross-check manuscript citations against reading notes to eliminate epistemic inflation (CIT-005).",
        "arguments": [
            {"name": "manuscript_path", "description": "Path to manuscript", "required": True},
            {"name": "reading_notes_path", "description": "Path to literature notes file or folder", "required": True},
        ],
    },
    {
        "name": "draft_rebuttal_response",
        "description": "Scaffold a point-by-point peer-review response and verify 100% coverage and line bounds.",
        "arguments": [
            {"name": "comments_path", "description": "Path to reviewer comments", "required": True},
            {"name": "manuscript_path", "description": "Path to revised manuscript", "required": False},
        ],
    },
]


def _atomic_write_text(path: Path, content: str) -> None:
    orig_mode: int | None = None
    try:
        if path.exists():
            orig_mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        orig_mode = None
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_name = tf.name
            tf.write(content)
            tf.flush()
            os.fsync(tf.fileno())
        if orig_mode is not None:
            try:
                os.chmod(tmp_name, orig_mode)
            except OSError:
                pass
        os.replace(tmp_name, path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _discover_config_for_mcp(
    config_path: str | None,
    base_dir: Path | None,
    no_config: bool = False,
) -> tuple[PaperRigorConfig, Path | None]:
    if config_path and no_config:
        raise ValueError("Cannot combine 'config_path' with 'no_config=true'.")
    if no_config:
        return PaperRigorConfig(), None
    if config_path:
        p = Path(config_path)
        if not p.is_file():
            raise FileNotFoundError(f"Configuration file not found: {p}")
        return load_config(p), p
    candidates: list[Path] = []
    if base_dir is not None:
        candidates.append(base_dir / "paperrigor.toml")
    candidates.append(Path.cwd() / "paperrigor.toml")
    for cand in candidates:
        if cand.is_file():
            return load_config(cand), cand
    return PaperRigorConfig(), None


def _resolve_rel(raw_path: str, cfg_path: Path | None, fallback_dir: Path | None, *, allow_dir: bool = False) -> Path | None:
    if not raw_path:
        return None
    p = Path(raw_path)
    if p.is_absolute():
        return p if (p.exists() if allow_dir else p.is_file()) else None
    bases: list[Path] = []
    if cfg_path is not None:
        bases.append(cfg_path.parent)
    if fallback_dir is not None and fallback_dir not in bases:
        bases.append(fallback_dir)
    for b in bases:
        cand = b / p
        if cand.exists() if allow_dir else cand.is_file():
            return cand
    return None


def _tool_ok(payload: Any) -> dict[str, Any]:
    structured = payload if isinstance(payload, dict) else {"result": payload}
    text = payload if isinstance(payload, str) else json.dumps(payload, indent=2, ensure_ascii=False)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": structured,
        "isError": False,
    }


def _tool_err(message: str, *, hint: str = "") -> dict[str, Any]:
    err_obj: dict[str, Any] = {"error": message}
    if hint:
        err_obj["hint"] = hint
    return {
        "content": [{"type": "text", "text": json.dumps(err_obj, ensure_ascii=False)}],
        "structuredContent": err_obj,
        "isError": True,
    }


def _execute_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    try:
        if name == "audit_manuscript":
            mpath = args.get("manuscript_path")
            mtext = args.get("manuscript_text")
            if not mpath and not mtext:
                return _tool_err("Provide either 'manuscript_path' or 'manuscript_text'.")

            base_dir: Path | None = None
            if mpath:
                mp = Path(str(mpath))
                ms = parse_manuscript(mp)
                base_dir = mp.parent
            else:
                fmt = args.get("format", "markdown")
                ms = parse_latex_text(str(mtext), "<inline.tex>") if fmt == "latex" else parse_markdown_text(str(mtext), "<inline.md>")

            cfg, cfg_path = _discover_config_for_mcp(
                args.get("config_path"),
                base_dir,
                bool(args.get("no_config", False)),
            )

            companions_resolved: dict[str, str] = {}
            companion_warnings: list[str] = []

            bib_entries = None
            if args.get("bib_path"):
                bib_entries = parse_bibtex_file(args["bib_path"])
                companions_resolved["bib"] = str(args["bib_path"])
            elif args.get("bib_text"):
                bib_entries = parse_bibtex_text(str(args["bib_text"]), "<inline.bib>")
                companions_resolved["bib"] = "<inline>"
            elif cfg.bib_file:
                rb = _resolve_rel(cfg.bib_file, cfg_path, base_dir)
                if rb is not None:
                    bib_entries = parse_bibtex_file(rb)
                    companions_resolved["bib"] = str(rb)
                else:
                    companion_warnings.append(f"Configured bib_file '{cfg.bib_file}' not found; skipped.")

            term_path: str | None = None
            term_text: str | None = None
            if args.get("terminology_path"):
                term_path = str(args["terminology_path"])
                companions_resolved["terminology"] = term_path
            elif args.get("terminology_text"):
                term_text = str(args["terminology_text"])
                companions_resolved["terminology"] = "<inline>"
            elif cfg.terminology_file:
                rt = _resolve_rel(cfg.terminology_file, cfg_path, base_dir)
                if rt is not None:
                    term_path = str(rt)
                    companions_resolved["terminology"] = term_path
                else:
                    companion_warnings.append(f"Configured terminology_file '{cfg.terminology_file}' not found; skipped.")

            ledger_path: str | None = None
            ledger_text: str | None = None
            if args.get("ledger_path"):
                ledger_path = str(args["ledger_path"])
                companions_resolved["evidence_ledger"] = ledger_path
            elif args.get("ledger_text"):
                ledger_text = str(args["ledger_text"])
                companions_resolved["evidence_ledger"] = "<inline>"
            elif cfg.evidence_ledger_file:
                rl = _resolve_rel(cfg.evidence_ledger_file, cfg_path, base_dir)
                if rl is not None:
                    ledger_path = str(rl)
                    companions_resolved["evidence_ledger"] = ledger_path
                else:
                    companion_warnings.append(f"Configured evidence_ledger_file '{cfg.evidence_ledger_file}' not found; skipped.")

            notes_path: str | None = None
            notes_text: str | None = None
            if args.get("reading_notes_path") or args.get("citation_strength_path"):
                notes_path = str(args.get("reading_notes_path") or args.get("citation_strength_path"))
                companions_resolved["reading_notes"] = notes_path
            elif args.get("reading_notes_text") or args.get("citation_strength_text"):
                notes_text = str(args.get("reading_notes_text") or args.get("citation_strength_text"))
                companions_resolved["reading_notes"] = "<inline>"
            elif cfg.reading_notes_path:
                rn = _resolve_rel(cfg.reading_notes_path, cfg_path, base_dir, allow_dir=True)
                if rn is not None:
                    notes_path = str(rn)
                    companions_resolved["reading_notes"] = notes_path
                else:
                    companion_warnings.append(f"Configured reading_notes_path '{cfg.reading_notes_path}' not found; skipped.")

            dc_path: str | None = None
            dc_text: str | None = None
            if args.get("data_claims_path"):
                dc_path = str(args["data_claims_path"])
                companions_resolved["data_claims"] = dc_path
            elif args.get("data_claims_text"):
                dc_text = str(args["data_claims_text"])
                companions_resolved["data_claims"] = "<inline>"
            elif cfg.data_claims_file:
                rdc = _resolve_rel(cfg.data_claims_file, cfg_path, base_dir)
                if rdc is not None:
                    dc_path = str(rdc)
                    companions_resolved["data_claims"] = dc_path
                else:
                    companion_warnings.append(f"Configured data_claims_file '{cfg.data_claims_file}' not found; skipped.")

            dc_base = args.get("data_base_dir") or (str(Path(dc_path).parent) if dc_path else (str(base_dir) if base_dir else None))

            metrics_path: str | None = None
            metrics_text: str | None = None
            if args.get("metrics_path"):
                metrics_path = str(args["metrics_path"])
                companions_resolved["metrics_json"] = metrics_path
            elif args.get("metrics_text"):
                metrics_text = str(args["metrics_text"])
                companions_resolved["metrics_json"] = "<inline>"
            elif cfg.metrics_file:
                rm = _resolve_rel(cfg.metrics_file, cfg_path, base_dir)
                if rm is not None:
                    metrics_path = str(rm)
                    companions_resolved["metrics_json"] = metrics_path
                else:
                    companion_warnings.append(f"Configured metrics_file '{cfg.metrics_file}' not found; skipped.")

            brg_path: str | None = None
            brg_text: str | None = None
            if args.get("recman_bridge_path"):
                brg_path = str(args["recman_bridge_path"])
                companions_resolved["recman_bridge"] = brg_path
            elif args.get("recman_bridge_text"):
                brg_text = str(args["recman_bridge_text"])
                companions_resolved["recman_bridge"] = "<inline>"
            elif cfg.recman_bridge_file:
                rbrg = _resolve_rel(cfg.recman_bridge_file, cfg_path, base_dir)
                if rbrg is not None:
                    brg_path = str(rbrg)
                    companions_resolved["recman_bridge"] = brg_path
                else:
                    companion_warnings.append(f"Configured recman_bridge_file '{cfg.recman_bridge_file}' not found; skipped.")

            recman_root_val: str | None = None
            if args.get("recman_root"):
                recman_root_val = str(args["recman_root"])
                companions_resolved["recman_root"] = recman_root_val
            elif cfg.recman_root:
                rrr = _resolve_rel(cfg.recman_root, cfg_path, base_dir, allow_dir=True)
                if rrr is not None:
                    recman_root_val = str(rrr)
                    companions_resolved["recman_root"] = recman_root_val
                else:
                    companion_warnings.append(f"Configured recman_root '{cfg.recman_root}' not found; skipped.")

            cg_path: str | None = None
            cg_data: dict[str, Any] | None = None
            if args.get("claim_graph_path"):
                cg_path = str(args["claim_graph_path"])
                companions_resolved["claim_graph"] = cg_path
            elif args.get("claim_graph_json"):
                raw_cg = args["claim_graph_json"]
                cg_data = json.loads(raw_cg) if isinstance(raw_cg, str) else raw_cg
                companions_resolved["claim_graph"] = "<inline>"

            profile_name = args.get("profile") or cfg.profile or "general"
            report = audit_manuscript(
                ms,
                profile_name=profile_name,
                config=cfg,
                bib_entries=bib_entries,
                terminology_path=term_path,
                ledger_path=ledger_path,
                reading_notes_path=notes_path,
                terminology_text=term_text,
                ledger_text=ledger_text,
                reading_notes_text=notes_text,
                data_claims_path=dc_path,
                data_claims_text=dc_text,
                data_claims_base_dir=dc_base,
                focus=args.get("focus"),
                metrics_path=metrics_path,
                metrics_text=metrics_text,
                recman_bridge_path=brg_path,
                recman_bridge_text=brg_text,
                recman_root=recman_root_val,
                recman_bridge_scope=args.get("recman_bridge_scope"),
                recman_bridge_max_age_hours=(
                    float(args["recman_bridge_max_age_hours"])
                    if args.get("recman_bridge_max_age_hours") is not None
                    else None
                ),
                claim_graph_path=cg_path,
                claim_graph_data=cg_data,
            )
            payload = report.to_dict()
            payload["config_used"] = str(cfg_path) if cfg_path else None
            payload["companions_resolved"] = companions_resolved
            if companion_warnings:
                payload["warnings"] = companion_warnings
            out_fmt = str(args.get("output_format") or "json").lower()
            if out_fmt != "json":
                payload["rendered_report"] = render_report(report, out_fmt)
            return _tool_ok(payload)

        if name == "decode_academic_text":
            raw_text = str(args.get("text") or "")
            fpath = args.get("file_path")
            target = str(args.get("target_name") or "<excerpt>")
            if not raw_text.strip() and fpath:
                fp = Path(str(fpath))
                if not fp.is_file():
                    return _tool_err(f"Excerpt file not found: {fp}")
                raw_text = fp.read_text(encoding="utf-8-sig", errors="replace")
                if target == "<excerpt>":
                    target = str(fp)
            if not raw_text.strip():
                return _tool_err("Provide non-empty 'text' or 'file_path'.")
            res = decode_academic_text(raw_text, target_name=target)
            out_fmt = str(args.get("output_format") or "json").lower()
            if out_fmt in ("markdown", "html", "sarif", "text"):
                rep = audit_reading_text(raw_text, target_name=target)
                res["rendered_report"] = render_report(rep, out_fmt)
            return _tool_ok(res)

        if name == "scaffold_reading_note":
            citekey = str(args.get("citekey") or "").strip()
            if not citekey:
                return _tool_err("'citekey' is required and must be non-empty.")
            note_md = render_reading_note_template(
                citekey=citekey,
                title=str(args.get("title") or ""),
                layer=int(args.get("layer", 2)),
                lang=str(args.get("lang", "en")),
                zotero_uri=str(args.get("zotero_uri") or ""),
            )
            out_payload: dict[str, Any] = {
                "citekey": citekey,
                "layer": int(args.get("layer", 2)),
                "lang": str(args.get("lang", "en")),
                "markdown": note_md,
            }
            if args.get("output_path"):
                dest = Path(str(args["output_path"]))
                if dest.exists() and not bool(args.get("overwrite", False)):
                    return _tool_err(
                        f"Refusing to overwrite existing file '{dest}'. Pass overwrite=true to replace it."
                    )
                _atomic_write_text(dest, note_md)
                out_payload["written_path"] = str(dest)
            return _tool_ok(out_payload)

        if name == "import_reading_notes":
            npath = args.get("notes_path")
            ntext = args.get("notes_text")
            if not npath and not ntext:
                return _tool_err("Provide either 'notes_path' or 'notes_text'.")
            if npath:
                cards = load_reading_cards(npath)
                if args.get("default_citekey"):
                    for c in cards:
                        if not c.citekey or c.citekey == "unknown_citekey":
                            c.citekey = str(args["default_citekey"])
            else:
                cards = parse_zotero_or_obsidian_notes(
                    str(ntext),
                    source_file="<inline_notes.md>",
                    default_citekey=str(args.get("default_citekey", "")),
                )
            out: dict[str, Any] = {
                "cards_extracted": len(cards),
                "cards": [c.to_dict() for c in cards],
            }
            if args.get("export_ledger_path"):
                added = export_cards_to_ledger_csv(
                    cards,
                    args["export_ledger_path"],
                    append=bool(args.get("append", True)),
                )
                out["exported_ledger_path"] = str(args["export_ledger_path"])
                out["rows_added"] = added
            return _tool_ok(out)

        if name == "query_reading_bank":
            mod = str(args.get("module") or "all").lower()
            lvl = str(args.get("epistemic_level") or "").upper()
            kw = str(args.get("keyword") or "").strip().lower()
            items = list(READING_EXAMPLES_BANK)
            if mod != "all":
                items = [ex for ex in items if ex["module"] == mod]
            if lvl:
                items = [ex for ex in items if ex["epistemic_level"] == lvl]
            if kw:
                items = [
                    ex
                    for ex in items
                    if kw in json.dumps(ex, ensure_ascii=False).lower()
                ]
            res_bank: dict[str, Any] = {
                "module": mod,
                "count": len(items),
                "examples": items,
            }
            if bool(args.get("include_scale", True)):
                res_bank["epistemic_scale"] = EPISTEMIC_SCALE
            return _tool_ok(res_bank)

        if name == "query_phrasebank":
            cat = str(args.get("category") or "").strip().lower()
            if cat == "all":
                cat = ""
            kw = str(args.get("keyword") or "").strip().lower()
            items = list(PHRASEBANK)
            if cat:
                items = [
                    p
                    for p in items
                    if cat in p["category"].lower() or cat in p["category_zh"].lower()
                ]
            if kw:
                items = [
                    p
                    for p in items
                    if kw in json.dumps(p, ensure_ascii=False).lower()
                ]
            return _tool_ok({"count": len(items), "phrases": items})

        if name == "audit_bibtex":
            bpath = args.get("bib_path")
            btext = args.get("bib_text")
            if not bpath and not btext:
                return _tool_err("Provide either 'bib_path' or 'bib_text'.")
            if args.get("in_place") and not args.get("fix"):
                return _tool_err("'in_place=true' requires 'fix=true'.")
            if args.get("write_path") and not args.get("fix"):
                return _tool_err("'write_path' requires 'fix=true'.")
            if args.get("in_place") and not bpath:
                return _tool_err("'in_place=true' requires 'bib_path'.")

            base_dir = Path(str(bpath)).parent if bpath else None
            cfg, cfg_path = _discover_config_for_mcp(
                args.get("config_path"),
                base_dir,
                bool(args.get("no_config", False)),
            )
            raw_bib = Path(str(bpath)).read_text(encoding="utf-8-sig") if bpath else str(btext)
            entries = parse_bibtex_text(raw_bib, str(bpath or "<inline.bib>"))
            ms = parse_manuscript(args["manuscript_path"]) if args.get("manuscript_path") else None
            report = audit_bibtex(
                entries,
                manuscript=ms,
                extra_protected_terms=cfg.protected_bib_terms,
                target_name=str(bpath or "<inline.bib>"),
                disabled_rules=cfg.disabled_rules,
            )
            payload: dict[str, Any] = {
                "config_used": str(cfg_path) if cfg_path else None,
                "report": report.to_dict(),
            }
            out_fmt = str(args.get("output_format") or "json").lower()
            if out_fmt != "json":
                payload["rendered_report"] = render_report(report, out_fmt)
            if args.get("fix"):
                fixed_text, changes = format_and_fix_bibtex(
                    entries,
                    extra_protected_terms=cfg.protected_bib_terms,
                    strip_internal_notes=bool(args.get("strip_internal_notes", False)),
                    raw_text=raw_bib,
                )
                payload["fixed_bibtex"] = fixed_text
                payload["changes"] = changes
                if args.get("in_place"):
                    _atomic_write_text(Path(str(bpath)), fixed_text)
                    payload["written_path"] = str(bpath)
                elif args.get("write_path"):
                    dest = Path(str(args["write_path"]))
                    _atomic_write_text(dest, fixed_text)
                    payload["written_path"] = str(dest)
            return _tool_ok(payload)

        if name == "verify_bibtex_online":
            # Lazy import so paperrigor.registry / urllib is never loaded unless explicitly called
            from .registry import verify_bibtex_entries_online

            bpath = args.get("bib_path")
            btext = args.get("bib_text")
            if not bpath and not btext:
                return _tool_err("Provide either 'bib_path' or 'bib_text'.")
            base_dir = Path(str(bpath)).parent if bpath else None
            cfg, _ = _discover_config_for_mcp(
                args.get("config_path"),
                base_dir,
                bool(args.get("no_config", False)),
            )
            disabled = set(cfg.disabled_rules)
            entries = parse_bibtex_file(bpath) if bpath else parse_bibtex_text(str(btext), "<inline.bib>")
            findings, summary = verify_bibtex_entries_online(
                entries,
                cache_path=args.get("cache_path"),
                timeout=float(args.get("timeout", 15.0)),
                mailto=str(args.get("mailto") or ""),
            )
            filtered = [f for f in findings if f.rule_id not in disabled]
            return _tool_ok(
                {
                    "summary": summary["counts"],
                    "verification_coverage": summary.get("verification_coverage", {}),
                    "network_audit": summary["network_audit"],
                    "executed_rules": [r for r in summary["executed_rules"] if r not in disabled],
                    "findings": [f.to_dict() for f in filtered],
                    "results": summary["results"],
                }
            )

        if name == "audit_evidence_ledger":
            lpath = args.get("ledger_path")
            ltext = args.get("ledger_text")
            if not lpath and not ltext:
                return _tool_err("Provide either 'ledger_path' or 'ledger_text'.")
            base_dir = Path(str(lpath)).parent if lpath else None
            cfg, cfg_path = _discover_config_for_mcp(
                args.get("config_path"),
                base_dir,
                bool(args.get("no_config", False)),
            )
            rows = load_evidence_ledger(lpath) if lpath else parse_evidence_ledger_text(str(ltext))
            bib_entries = None
            if args.get("bib_path"):
                bib_entries = parse_bibtex_file(args["bib_path"])
            elif cfg.bib_file:
                rb = _resolve_rel(cfg.bib_file, cfg_path, base_dir)
                if rb is not None:
                    bib_entries = parse_bibtex_file(rb)
            report = audit_evidence_ledger(
                rows,
                bib_entries=bib_entries,
                base_dir=base_dir,
                target_name=str(lpath or "<inline.csv>"),
                disabled_rules=cfg.disabled_rules,
            )
            out_ev = report.to_dict()
            out_fmt = str(args.get("output_format") or "json").lower()
            if out_fmt != "json":
                out_ev["rendered_report"] = render_report(report, out_fmt)
            return _tool_ok(out_ev)

        if name == "init_evidence_ledger":
            out_path = args.get("output_path")
            is_empty = bool(args.get("empty", False))
            if out_path:
                dest = Path(str(out_path))
                if dest.exists() and not bool(args.get("overwrite", False)):
                    return _tool_err(
                        f"Refusing to overwrite existing file '{dest}'. Pass overwrite=true to replace it."
                    )
                write_starter_ledger(dest, empty=is_empty)
                csv_text = dest.read_text(encoding="utf-8")
                written = str(dest)
            else:
                with tempfile.TemporaryDirectory() as td:
                    tmp_csv = Path(td) / "evidence_ledger.csv"
                    write_starter_ledger(tmp_csv, empty=is_empty)
                    csv_text = tmp_csv.read_text(encoding="utf-8")
                written = None
            return _tool_ok(
                {
                    "written_path": written,
                    "empty": is_empty,
                    "schema": CANONICAL_SCHEMAS["evidence_ledger_csv"],
                    "csv_text": csv_text,
                }
            )

        if name == "audit_data_claims":
            mode = str(args.get("mode") or "check").strip().lower()
            ms = None
            mpath = args.get("manuscript_path")
            mtext = args.get("manuscript_text")
            if mpath:
                ms = parse_manuscript(mpath)
            elif mtext:
                mfmt = str(args.get("format", "markdown"))
                ms = parse_latex_text(str(mtext), "<inline.tex>") if mfmt == "latex" else parse_markdown_text(str(mtext), "<inline.md>")

            if mode == "audit_sheet":
                if ms is None:
                    return _tool_err("mode='audit_sheet' requires 'manuscript_path' or 'manuscript_text'.")
                sheet = build_data_audit_sheet(ms, target_name=str(mpath or "<inline>"))
                sfmt = str(args.get("sheet_format") or "markdown").strip().lower()
                out_sheet = dict(sheet)
                out_sheet["mode"] = "audit_sheet"
                out_sheet["sheet_format"] = sfmt
                out_sheet["rendered_sheet"] = render_data_audit_sheet(sheet, fmt=sfmt)
                return _tool_ok(out_sheet)

            # L1 minimal metrics.json path
            met_path = args.get("metrics_path")
            met_text = args.get("metrics_text")
            if met_path or met_text:
                if ms is None:
                    return _tool_err("L1 metrics.json verification requires 'manuscript_path' or 'manuscript_text'.")
                base_dir_m = Path(str(met_path)).parent if met_path else (Path(str(mpath)).parent if mpath else None)
                cfg, cfg_path = _discover_config_for_mcp(
                    args.get("config_path"),
                    base_dir_m,
                    bool(args.get("no_config", False)),
                )
                specs = load_metrics_json(met_path) if met_path else parse_metrics_json_text(str(met_text))
                report = audit_metrics_json(
                    specs,
                    ms,
                    target_name=str(met_path or "<inline_metrics.json>"),
                    disabled_rules=cfg.disabled_rules,
                )
                out_m = report.to_dict()
                out_m["config_used"] = str(cfg_path) if cfg_path else None
                out_m["schema"] = CANONICAL_SCHEMAS["metrics_json"]
                out_fmt = str(args.get("output_format") or "json").lower()
                if out_fmt != "json":
                    out_m["rendered_report"] = render_report(report, out_fmt)
                return _tool_ok(out_m)

            # L2 data_claims.csv path
            dc_path = args.get("data_claims_path")
            dc_text = args.get("data_claims_text")
            if not dc_path and not dc_text:
                return _tool_err(
                    "Provide 'data_claims_path'/'data_claims_text' (L2), 'metrics_path'/'metrics_text' + manuscript (L1), or mode='audit_sheet' + manuscript (L0)."
                )

            if args.get("base_dir"):
                base_dir: Path | None = Path(str(args["base_dir"]))
            elif dc_path:
                base_dir = Path(str(dc_path)).parent
            elif mpath:
                base_dir = Path(str(mpath)).parent
            else:
                base_dir = None

            cfg, cfg_path = _discover_config_for_mcp(
                args.get("config_path"),
                base_dir,
                bool(args.get("no_config", False)),
            )
            rows = load_data_claims(dc_path) if dc_path else parse_data_claims_text(str(dc_text))
            report = audit_data_claims(
                rows,
                base_dir=base_dir,
                manuscript=ms,
                target_name=str(dc_path or "<inline_data_claims.csv>"),
                disabled_rules=cfg.disabled_rules,
            )
            out_dc = report.to_dict()
            out_dc["config_used"] = str(cfg_path) if cfg_path else None
            out_dc["schema"] = CANONICAL_SCHEMAS["data_claims_csv"]
            out_fmt = str(args.get("output_format") or "json").lower()
            if out_fmt != "json":
                out_dc["rendered_report"] = render_report(report, out_fmt)
            return _tool_ok(out_dc)

        if name == "scaffold_data_claims":
            kind = str(args.get("kind") or "data_claims_csv").strip().lower()
            out_path = args.get("output_path")
            if kind == "metrics_json":
                if out_path:
                    dest = Path(str(out_path))
                    if dest.exists() and not bool(args.get("overwrite", False)):
                        return _tool_err(
                            f"Refusing to overwrite existing file '{dest}'. Pass overwrite=true to replace it."
                        )
                    write_starter_metrics_json(dest)
                    m_text = dest.read_text(encoding="utf-8")
                    written_m: str | None = str(dest)
                else:
                    with tempfile.TemporaryDirectory() as td:
                        tmp_m = Path(td) / "metrics.json"
                        write_starter_metrics_json(tmp_m)
                        m_text = tmp_m.read_text(encoding="utf-8")
                    written_m = None
                return _tool_ok(
                    {
                        "kind": "metrics_json",
                        "written_path": written_m,
                        "schema": CANONICAL_SCHEMAS["metrics_json"],
                        "metrics_json_text": m_text,
                    }
                )

            src_path = args.get("source_path")
            is_empty = bool(args.get("empty", False))
            rows_generated: list[dict[str, str]] = []
            if src_path:
                sp = Path(str(src_path))
                source_rel = str(args.get("source_rel") or "").strip()
                if not source_rel and out_path:
                    try:
                        source_rel = str(sp.resolve().relative_to(Path(str(out_path)).resolve().parent)).replace("\\", "/")
                    except ValueError:
                        source_rel = sp.name
                csv_text, rows_generated = scaffold_data_claims_from_source(
                    sp,
                    source_rel=source_rel,
                    row_filter=str(args.get("row_filter") or ""),
                    prefix=str(args.get("prefix") or "DAT"),
                )
            else:
                csv_text = render_starter_data_claims_csv(empty=is_empty)

            written: str | None = None
            if out_path:
                dest = Path(str(out_path))
                if dest.exists() and not bool(args.get("overwrite", False)):
                    return _tool_err(
                        f"Refusing to overwrite existing file '{dest}'. Pass overwrite=true to replace it."
                    )
                _atomic_write_text(dest, csv_text)
                written = str(dest)

            return _tool_ok(
                {
                    "kind": "data_claims_csv",
                    "written_path": written,
                    "source_path": str(src_path) if src_path else None,
                    "row_count": len(rows_generated) if src_path else (0 if is_empty else 2),
                    "schema": CANONICAL_SCHEMAS["data_claims_csv"],
                    "csv_text": csv_text,
                }
            )

        if name == "audit_terminology":
            mpath = args.get("manuscript_path")
            mtext = args.get("manuscript_text")
            if not mpath and not mtext:
                return _tool_err("Provide either 'manuscript_path' or 'manuscript_text'.")
            tpath = args.get("terminology_path")
            ttext = args.get("terminology_text")
            if not tpath and not ttext:
                return _tool_err(
                    "Provide either 'terminology_path' or 'terminology_text'.",
                    hint="Expected CSV headers: preferred_term, forbidden_aliases, note",
                )
            if mpath:
                ms = parse_manuscript(mpath)
            else:
                fmt = args.get("format", "markdown")
                ms = parse_latex_text(str(mtext), "<inline.tex>") if fmt == "latex" else parse_markdown_text(str(mtext), "<inline.md>")
            findings = run_terminology_audit(ms, tpath) if tpath else run_terminology_audit_text(ms, str(ttext))
            rep = AuditReport(
                target=ms.path,
                profile="terminology",
                findings=findings,
                metrics={"lines_scanned": len(ms.lines), "terminology_hits": len(findings)},
                executed_rules=["TRM-001"],
            )
            out_t = rep.to_dict()
            out_t["schema"] = CANONICAL_SCHEMAS["terminology_csv"]
            return _tool_ok(out_t)

        if name == "rebuttal_studio":
            action = args.get("action", "check")
            comments_raw = ""
            docx_expected = None
            docx_raw_comments = None
            docx_meta = None
            if args.get("comments_path"):
                cp = Path(str(args["comments_path"]))
                if cp.suffix.lower() == ".docx":
                    docx_expected, docx_raw_comments, docx_meta = parse_docx_advisor_comments(cp)
                else:
                    comments_raw = cp.read_text(encoding="utf-8-sig")
            elif args.get("comments_text"):
                comments_raw = str(args["comments_text"])

            if action == "scaffold":
                if docx_expected is not None:
                    tpl = scaffold_response_letter(docx_expected, lang=str(args.get("lang", "en")))
                    return _tool_ok(
                        {
                            "source_type": "docx_advisor_comments",
                            "comments_parsed": len(docx_expected),
                            "comment_ids": [c.comment_id for c in docx_expected],
                            "docx_comments": [c.to_dict() for c in (docx_raw_comments or [])],
                            "docx_meta": docx_meta or {},
                            "template_markdown": tpl,
                        }
                    )
                if not comments_raw:
                    return _tool_err("Provide 'comments_path' (.txt/.md/.docx) or 'comments_text' for scaffold action.")
                comments = parse_reviewer_comments(comments_raw)
                tpl = scaffold_response_letter(comments, lang=str(args.get("lang", "en")))
                return _tool_ok(
                    {
                        "source_type": "text_reviewer_comments",
                        "comments_parsed": len(comments),
                        "comment_ids": [c.comment_id for c in comments],
                        "template_markdown": tpl,
                    }
                )

            resp_raw = ""
            resp_name = "<inline_rebuttal.md>"
            base_dir = None
            if args.get("response_path"):
                resp_name = str(args["response_path"])
                rp = Path(resp_name)
                resp_raw = rp.read_text(encoding="utf-8-sig")
                base_dir = rp.parent
            elif args.get("response_text"):
                resp_raw = str(args["response_text"])
            else:
                return _tool_err("Provide 'response_path' or 'response_text' for check action.")

            cfg, _ = _discover_config_for_mcp(
                args.get("config_path"),
                base_dir,
                bool(args.get("no_config", False)),
            )
            ms = parse_manuscript(args["manuscript_path"]) if args.get("manuscript_path") else None
            max_line = args.get("max_line")
            if max_line is not None and int(max_line) <= 0:
                return _tool_err("'max_line' must be a positive integer.")
            report = audit_rebuttal(
                resp_raw,
                response_file=resp_name,
                comments_text=comments_raw or None,
                expected_comments=docx_expected,
                revised_manuscript=ms,
                max_line_override=int(max_line) if max_line is not None else None,
                disabled_rules=cfg.disabled_rules,
            )
            out_r = report.to_dict()
            out_fmt = str(args.get("output_format") or "json").lower()
            if out_fmt != "json":
                out_r["rendered_report"] = render_report(report, out_fmt)
            return _tool_ok(out_r)

        if name == "generate_checklist":
            mpath = args.get("manuscript_path")
            mtext = args.get("manuscript_text")
            base_dir = Path(str(mpath)).parent if mpath else None
            cfg, cfg_path = _discover_config_for_mcp(
                args.get("config_path"),
                base_dir,
                bool(args.get("no_config", False)),
            )
            profile_name = str(args.get("profile") or cfg.profile or "general")
            lang = str(args.get("lang", "en"))
            fmt = str(args.get("format", "markdown")).lower()
            report = None
            ms = None
            if mpath or mtext:
                if mpath:
                    ms = parse_manuscript(mpath)
                else:
                    mfmt = str(args.get("manuscript_format", "markdown"))
                    ms = parse_latex_text(str(mtext), "<inline.tex>") if mfmt == "latex" else parse_markdown_text(str(mtext), "<inline.md>")
                bib_entries = None
                if args.get("bib_path"):
                    bib_entries = parse_bibtex_file(args["bib_path"])
                elif cfg.bib_file:
                    rb = _resolve_rel(cfg.bib_file, cfg_path, base_dir)
                    if rb is not None:
                        bib_entries = parse_bibtex_file(rb)
                term_p = args.get("terminology_path") or (
                    str(_resolve_rel(cfg.terminology_file, cfg_path, base_dir))
                    if cfg.terminology_file and _resolve_rel(cfg.terminology_file, cfg_path, base_dir)
                    else None
                )
                led_p = args.get("ledger_path") or (
                    str(_resolve_rel(cfg.evidence_ledger_file, cfg_path, base_dir))
                    if cfg.evidence_ledger_file and _resolve_rel(cfg.evidence_ledger_file, cfg_path, base_dir)
                    else None
                )
                dc_p = args.get("data_claims_path") or (
                    str(_resolve_rel(cfg.data_claims_file, cfg_path, base_dir))
                    if cfg.data_claims_file and _resolve_rel(cfg.data_claims_file, cfg_path, base_dir)
                    else None
                )
                rn_p = args.get("reading_notes_path") or (
                    str(_resolve_rel(cfg.reading_notes_path, cfg_path, base_dir, allow_dir=True))
                    if cfg.reading_notes_path and _resolve_rel(cfg.reading_notes_path, cfg_path, base_dir, allow_dir=True)
                    else None
                )
                report = audit_manuscript(
                    ms,
                    profile_name=profile_name,
                    config=cfg,
                    bib_entries=bib_entries,
                    terminology_path=term_p,
                    ledger_path=led_p,
                    reading_notes_path=rn_p,
                    data_claims_path=dc_p,
                )
            if args.get("rebuttal_path"):
                reb_raw = Path(str(args["rebuttal_path"])).read_text(encoding="utf-8-sig")
                comm_raw = None
                exp_comm = None
                if args.get("comments_path"):
                    cp = Path(str(args["comments_path"]))
                    if cp.suffix.lower() == ".docx":
                        exp_comm, _, _ = parse_docx_advisor_comments(cp)
                    else:
                        comm_raw = cp.read_text(encoding="utf-8-sig")
                reb_rep = audit_rebuttal(
                    reb_raw,
                    response_file=str(args["rebuttal_path"]),
                    comments_text=comm_raw,
                    expected_comments=exp_comm,
                    revised_manuscript=ms,
                    disabled_rules=cfg.disabled_rules,
                )
                if report is None:
                    report = reb_rep
                else:
                    report.findings.extend(reb_rep.findings)
                    report.executed_rules = sorted(set(report.executed_rules + reb_rep.executed_rules))
            rendered = (
                render_checklist_csv(profile_name=profile_name, report=report)
                if fmt == "csv"
                else render_checklist_markdown(profile_name=profile_name, lang=lang, report=report)
            )
            return _tool_ok(
                {
                    "profile": profile_name,
                    "lang": lang,
                    "format": fmt,
                    "checklist": rendered,
                }
            )

        if name == "list_rules_and_profiles":
            cat = str(args.get("category") or "")
            rules = get_all_rules_catalog(category_filter=cat)
            out_rp: dict[str, Any] = {
                "rule_count": len(rules),
                "rules": rules,
            }
            if bool(args.get("include_profiles", True)):
                out_rp["profiles"] = {k: v.__dict__ for k, v in sorted(PROFILES.items())}
            if bool(args.get("include_schemas", True)):
                out_rp["schemas"] = CANONICAL_SCHEMAS
            return _tool_ok(out_rp)

        if name == "init_workspace":
            tdir = str(args.get("target_dir") or "").strip()
            if not tdir:
                return _tool_err("'target_dir' is required.")
            created = init_workspace(
                tdir,
                profile=str(args.get("profile", "general")),
                force=bool(args.get("force", False)),
                with_agent=bool(args.get("with_agent", True)),
            )
            return _tool_ok({"target_dir": tdir, "created_count": len(created), "created_files": created})

        if name == "get_agent_config":
            client = str(args.get("client", "all"))
            cmd = str(args.get("command", "paperrigor"))
            snippet = render_agent_config(client=client, command=cmd)
            return _tool_ok({"client": client, "command": cmd, "snippet": snippet})

        if name == "synthesize_reading_notes":
            paths_in: list[str] = []
            if args.get("notes_paths"):
                paths_in.extend(str(p) for p in args["notes_paths"])
            if args.get("notes_path"):
                paths_in.append(str(args["notes_path"]))
            texts_in: list[str] = [str(t) for t in (args.get("notes_texts") or []) if str(t).strip()]
            if not paths_in and not texts_in:
                return _tool_err("Provide 'notes_paths', 'notes_path', or 'notes_texts'.")

            cards = []
            pdf_diags: list[dict[str, Any]] = []
            for raw_p in paths_in:
                p = Path(raw_p)
                if not p.exists():
                    return _tool_err(f"Reading input path not found: {p}")
                if p.is_file() and p.suffix.lower() == ".pdf":
                    pdoc = extract_pdf_file(p)
                    pdf_diags.append(
                        {
                            "file": str(p),
                            "backend": pdoc.backend,
                            "extraction_quality": pdoc.extraction_quality,
                            "total_pages": pdoc.total_pages,
                            "warnings": pdoc.warnings,
                        }
                    )
                    cards.extend(extract_pdf_reading_cards(pdoc))
                else:
                    cards.extend(load_reading_cards(p))
            for idx, txt in enumerate(texts_in, start=1):
                cards.extend(parse_zotero_or_obsidian_notes(txt, source_file=f"<inline_note_{idx}.md>"))

            bib_entries = None
            if args.get("bib_path"):
                bib_entries = parse_bibtex_file(args["bib_path"])
            elif args.get("bib_text"):
                bib_entries = parse_bibtex_text(str(args["bib_text"]), "<inline.bib>")

            lang = str(args.get("lang") or "en")
            raw_links = args.get("paper_links")
            paper_links = (
                {str(k): str(v) for k, v in raw_links.items()}
                if isinstance(raw_links, dict)
                else None
            )
            allow_auto_link = bool(args.get("allow_auto_link", True))
            syn = synthesize_reading_cards(
                cards,
                bib_entries=bib_entries,
                lang=lang,
                paper_links=paper_links,
                allow_auto_link=allow_auto_link,
            )
            if pdf_diags:
                syn["pdf_diagnostics"] = pdf_diags

            overwrite = bool(args.get("overwrite", False))
            if args.get("output_outline_path"):
                dest = Path(str(args["output_outline_path"]))
                if dest.exists() and not overwrite:
                    return _tool_err(f"Refusing to overwrite '{dest}'. Pass overwrite=true to replace it.")
                _atomic_write_text(dest, syn["outline_markdown"])
                syn["written_outline_path"] = str(dest)
            if args.get("output_strength_path"):
                dest_s = Path(str(args["output_strength_path"]))
                if dest_s.exists() and not overwrite:
                    return _tool_err(f"Refusing to overwrite '{dest_s}'. Pass overwrite=true to replace it.")
                _atomic_write_text(dest_s, syn["citation_strength_csv"])
                syn["written_strength_path"] = str(dest_s)
            return _tool_ok(syn)

        if name == "compare_manuscript_drafts":
            old_path = args.get("old_path")
            new_path = args.get("new_path")
            old_text = args.get("old_text")
            new_text = args.get("new_text")
            if not old_path and not old_text:
                return _tool_err("Provide either 'old_path' or 'old_text'.")
            if not new_path and not new_text:
                return _tool_err("Provide either 'new_path' or 'new_text'.")

            if old_path:
                old_ms = parse_manuscript(old_path)
                old_lbl = str(args.get("old_label") or Path(str(old_path)).name)
            else:
                ofmt = str(args.get("old_format") or "markdown").lower()
                old_ms = (
                    parse_latex_text(str(old_text), "draft_v1.tex")
                    if ofmt == "latex"
                    else parse_markdown_text(str(old_text), "draft_v1.md")
                )
                old_lbl = str(args.get("old_label") or "draft_v1")

            if new_path:
                new_ms = parse_manuscript(new_path)
                new_lbl = str(args.get("new_label") or Path(str(new_path)).name)
            else:
                nfmt = str(args.get("new_format") or "markdown").lower()
                new_ms = (
                    parse_latex_text(str(new_text), "draft_v2.tex")
                    if nfmt == "latex"
                    else parse_markdown_text(str(new_text), "draft_v2.md")
                )
                new_lbl = str(args.get("new_label") or "draft_v2")

            diff_res = compare_manuscripts(
                old_ms,
                new_ms,
                old_label=old_lbl,
                new_label=new_lbl,
                lang=str(args.get("lang") or "en"),
            )
            diff_res["text_summary"] = render_diff_text(diff_res)
            return _tool_ok(diff_res)

        if name == "audit_claim_graph":
            gpath = args.get("graph_path")
            gjson = args.get("graph_json")
            if not gpath and gjson is None:
                return _tool_err("Provide either 'graph_path' or 'graph_json'.")
            if gpath:
                gp = Path(str(gpath))
                graph = load_claim_graph(gp)
                ws_root = Path(str(args["workspace_root"])) if args.get("workspace_root") else gp.parent
                tlabel = str(gp)
            else:
                graph = json.loads(gjson) if isinstance(gjson, str) else gjson
                ws_root = Path(str(args["workspace_root"])) if args.get("workspace_root") else None
                tlabel = "<inline_claim_graph.json>"
            bib_entries = parse_bibtex_file(args["bib_path"]) if args.get("bib_path") else None
            dc_rows = load_data_claims(args["data_claims_path"]) if args.get("data_claims_path") else None
            brg_rows = None
            if args.get("recman_bridge_path"):
                brg_rows, _ = load_recman_bridge(args["recman_bridge_path"])
            ms = parse_manuscript(args["manuscript_path"]) if args.get("manuscript_path") else None
            rep = audit_claim_graph(
                graph,
                bib_entries=bib_entries,
                data_claims=dc_rows,
                bridge_rows=brg_rows,
                manuscript=ms,
                workspace_root=ws_root,
                target_label=tlabel,
            )
            out_cg = rep.to_dict()
            out_fmt = str(args.get("output_format") or "json").lower()
            lang = str(args.get("lang") or "en")
            if out_fmt == "markdown":
                out_cg["rendered_outline"] = render_claim_graph_markdown(graph, rep, lang=lang)
            elif out_fmt == "mermaid":
                out_cg["rendered_mermaid"] = render_claim_graph_mermaid(graph)
            elif out_fmt == "citation_strength":
                out_cg["citation_strength_rows"] = export_citation_strength_rows(graph)
            elif out_fmt in ("html", "sarif", "text"):
                out_cg["rendered_report"] = render_report(rep, out_fmt)
            return _tool_ok(out_cg)

        if name == "scaffold_claim_graph":
            cards = load_reading_cards(args["reading_notes_path"]) if args.get("reading_notes_path") else None
            bib_entries = parse_bibtex_file(args["bib_path"]) if args.get("bib_path") else None
            dc_rows = load_data_claims(args["data_claims_path"]) if args.get("data_claims_path") else None
            brg_rows = None
            if args.get("recman_bridge_path"):
                brg_rows, _ = load_recman_bridge(args["recman_bridge_path"])
            ms = parse_manuscript(args["manuscript_path"]) if args.get("manuscript_path") else None
            graph = scaffold_claim_graph(
                manuscript_id=str(args.get("manuscript_id") or "paper_draft"),
                questions=args.get("questions") or None,
                reading_cards=cards,
                bib_entries=bib_entries,
                data_claims=dc_rows,
                bridge_rows=brg_rows,
                manuscript=ms,
            )
            out_scaf: dict[str, Any] = {"claim_graph": graph}
            if args.get("output_path"):
                dest = Path(str(args["output_path"]))
                if dest.exists() and not bool(args.get("overwrite", False)):
                    return _tool_err(f"Refusing to overwrite '{dest}'. Pass overwrite=true to replace it.")
                save_claim_graph(graph, dest)
                out_scaf["written_path"] = str(dest)
            return _tool_ok(out_scaf)

        if name == "audit_revision_closure":
            cpath = args.get("comments_path")
            ctext = args.get("comments_text")
            rpath = args.get("response_path")
            rtext = args.get("response_text")
            v1_path = args.get("v1_path")
            v1_text = args.get("v1_text")
            v2_path = args.get("v2_path")
            v2_text = args.get("v2_text")
            if not cpath and not ctext:
                return _tool_err("Provide either 'comments_path' or 'comments_text'.")
            if not rpath and not rtext:
                return _tool_err("Provide either 'response_path' or 'response_text'.")
            if not v1_path and not v1_text:
                return _tool_err("Provide either 'v1_path' or 'v1_text'.")
            if not v2_path and not v2_text:
                return _tool_err("Provide either 'v2_path' or 'v2_text'.")

            if cpath:
                cp = Path(str(cpath))
                if cp.suffix.lower() == ".docx":
                    comments_obj, _, _ = parse_docx_advisor_comments(cp)
                else:
                    comments_obj = parse_reviewer_comments(cp.read_text(encoding="utf-8-sig"))
            else:
                comments_obj = parse_reviewer_comments(str(ctext))

            resp_str = Path(str(rpath)).read_text(encoding="utf-8-sig") if rpath else str(rtext)
            if v1_path:
                v1_ms = parse_manuscript(v1_path)
            else:
                v1_fmt = str(args.get("v1_format") or "markdown").lower()
                v1_ms = parse_latex_text(str(v1_text), "v1.tex") if v1_fmt == "latex" else parse_markdown_text(str(v1_text), "v1.md")
            if v2_path:
                v2_ms = parse_manuscript(v2_path)
            else:
                v2_fmt = str(args.get("v2_format") or "markdown").lower()
                v2_ms = parse_latex_text(str(v2_text), "v2.tex") if v2_fmt == "latex" else parse_markdown_text(str(v2_text), "v2.md")

            v1_aux: dict[str, Any] = {}
            v2_aux: dict[str, Any] = {}
            if args.get("bib_path"):
                be = parse_bibtex_file(args["bib_path"])
                v1_aux["bib_entries"] = be
                v2_aux["bib_entries"] = be
            if args.get("v1_bib_path"):
                v1_aux["bib_entries"] = parse_bibtex_file(args["v1_bib_path"])
            if args.get("v2_bib_path"):
                v2_aux["bib_entries"] = parse_bibtex_file(args["v2_bib_path"])

            res = verify_revision_closure(
                comments_obj,
                resp_str,
                v1_ms,
                v2_ms,
                profile=str(args.get("profile") or "general"),
                v1_aux=v1_aux or None,
                v2_aux=v2_aux or None,
                ledger=None,  # Strictly read-only MCP tool
                round_id=str(args.get("round_id") or "R1"),
                target_label=str(rpath or "<inline_response.md>"),
            )
            return _tool_ok(
                {
                    "round_id": res["round_id"],
                    "summary": res["summary"],
                    "comment_states": res["comment_states"],
                    "regression_fingerprints": res["regression_fingerprints"],
                    "report": res["report"].to_dict(),
                    "markdown_summary": render_closure_markdown(res, lang=str(args.get("lang") or "en")),
                }
            )

        if name == "collaborate_review_ledger":
            action = str(args.get("action") or "").strip().lower()
            raw_lpath = Path(str(args.get("ledger_path") or DEFAULT_LEDGER_REL))
            ws_dir, lpath = infer_ledger_workspace(raw_lpath)

            if action == "status":
                ledger = load_review_ledger(ws_dir, lpath)
                return _tool_ok({"ledger_path": str(lpath), "summary": summarize_ledger(ledger)})

            if action == "handoff":
                ledger = load_review_ledger(ws_dir, lpath)
                pkt = export_handoff(
                    ledger,
                    role=str(args.get("role") or "all"),
                    include_resolved=bool(args.get("include_resolved", False)),
                )
                return _tool_ok(pkt)

            if action == "sync":
                mpath = args.get("manuscript_path")
                mtext = args.get("manuscript_text")
                if not mpath and not mtext:
                    return _tool_err("action='sync' requires 'manuscript_path' or 'manuscript_text'.")
                if mpath:
                    ms = parse_manuscript(mpath)
                    ms_id = Path(str(mpath)).stem
                else:
                    fmt = str(args.get("format") or "markdown").lower()
                    ms = parse_latex_text(str(mtext), "<inline.tex>") if fmt == "latex" else parse_markdown_text(str(mtext), "<inline.md>")
                    ms_id = "inline_manuscript"
                bib_entries = parse_bibtex_file(args["bib_path"]) if args.get("bib_path") else None
                rep = audit_manuscript(
                    ms,
                    profile_name=str(args.get("profile") or "general"),
                    bib_entries=bib_entries,
                    claim_graph_path=str(args["claim_graph_path"]) if args.get("claim_graph_path") else None,
                )
                ledger = load_review_ledger(ws_dir, lpath, manuscript_id=ms_id)
                sync_res = sync_ledger(ledger, rep, ms, rev_id=str(args.get("rev_id") or ""))
                save_review_ledger(ledger, ws_dir, lpath)
                return _tool_ok({"ledger_path": str(lpath), "sync": sync_res, "summary": summarize_ledger(ledger)})

            if action == "submit_agent_findings":
                mpath = args.get("manuscript_path")
                mtext = args.get("manuscript_text")
                if not mpath and not mtext:
                    return _tool_err("action='submit_agent_findings' requires 'manuscript_path' or 'manuscript_text'.")
                items = args.get("agent_findings")
                if not isinstance(items, list):
                    return _tool_err("action='submit_agent_findings' requires an 'agent_findings' list.")
                if mpath:
                    ms = parse_manuscript(mpath)
                    ms_id = Path(str(mpath)).stem
                else:
                    fmt = str(args.get("format") or "markdown").lower()
                    ms = parse_latex_text(str(mtext), "<inline.tex>") if fmt == "latex" else parse_markdown_text(str(mtext), "<inline.md>")
                    ms_id = "inline_manuscript"
                bib_entries = parse_bibtex_file(args["bib_path"]) if args.get("bib_path") else None
                cg_obj = load_claim_graph(args["claim_graph_path"]) if args.get("claim_graph_path") else None
                ledger = load_review_ledger(ws_dir, lpath, manuscript_id=ms_id)
                sub_res = submit_agent_findings(
                    ledger,
                    items,
                    ms,
                    bib_keys=({e.key for e in bib_entries} if isinstance(bib_entries, list) else set(bib_entries.keys())) if bib_entries else None,
                    claim_ids={str(c.get("id")) for c in (cg_obj.get("claims") or [])} if cg_obj else None,
                )
                save_review_ledger(ledger, ws_dir, lpath)
                return _tool_ok({"ledger_path": str(lpath), **sub_res, "summary": summarize_ledger(ledger)})

            if action == "adjudicate":
                fid = str(args.get("finding_id") or "").strip()
                dec = str(args.get("decision") or "").strip().lower()
                if not fid or not dec:
                    return _tool_err("action='adjudicate' requires 'finding_id' and 'decision'.")
                ledger = load_review_ledger(ws_dir, lpath)
                adj_res = adjudicate_finding(
                    ledger,
                    fid,
                    dec,
                    actor=str(args.get("actor") or "researcher"),
                    rationale=str(args.get("rationale") or ""),
                    note=str(args.get("note") or ""),
                    promote_severity=str(args.get("promote_severity") or ""),
                )
                save_review_ledger(ledger, ws_dir, lpath)
                return _tool_ok({"ledger_path": str(lpath), **adj_res})

            if action == "record_closure":
                csum = args.get("closure_summary")
                if not isinstance(csum, dict):
                    return _tool_err("action='record_closure' requires a 'closure_summary' object.")
                ledger = load_review_ledger(ws_dir, lpath)
                rec = record_closure_round_in_ledger(
                    ledger,
                    str(args.get("round_id") or "R1"),
                    csum,
                    owner=str(args.get("owner") or ""),
                )
                save_review_ledger(ledger, ws_dir, lpath)
                return _tool_ok({"ledger_path": str(lpath), "recorded_round": rec, "summary": summarize_ledger(ledger)})

            return _tool_err(f"Unknown collaborate_review_ledger action: {action}")

        return _tool_err(f"Unknown tool: {name}")
    except (ValueError, FileNotFoundError, IsADirectoryError, PermissionError, OSError, KeyError) as exc:
        return _tool_err(str(exc))


def _read_resource(uri: str) -> dict[str, Any]:
    if uri == "paperrigor://profiles":
        data: Any = {k: v.__dict__ for k, v in sorted(PROFILES.items())}
    elif uri == "paperrigor://rules":
        data = get_all_rules_catalog()
    elif uri == "paperrigor://reading/scale":
        data = EPISTEMIC_SCALE
    elif uri == "paperrigor://reading/bank":
        data = READING_EXAMPLES_BANK
    elif uri == "paperrigor://phrasebank":
        data = PHRASEBANK
    elif uri == "paperrigor://schemas":
        data = CANONICAL_SCHEMAS
    else:
        raise KeyError(f"Unknown resource URI: {uri}")
    return {
        "contents": [
            {
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(data, indent=2, ensure_ascii=False),
            }
        ]
    }


def _get_prompt(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "deep_read_excerpt":
        ck = arguments.get("citekey", "<citekey>")
        ex = arguments.get("excerpt", "")
        msg = (
            f"Call `decode_academic_text` on the excerpt below from `{ck}`, inspect its L1-L5 "
            f"epistemic strength, observation-vs-inference boundary flags, and scope caveats, then "
            f"use `scaffold_reading_note` to draft a concise 3-layer literature note:\n\n{ex}"
        )
    elif name == "audit_and_fix_manuscript":
        mp = arguments.get("manuscript_path", "manuscript.tex")
        prof = arguments.get("profile", "general")
        msg = (
            f"Run `audit_manuscript` on `{mp}` with profile `{prof}` (auto-discovering `paperrigor.toml` "
            f"and companion .bib, evidence_ledger.csv, optional data_claims.csv, terminology.csv, and reading_notes). "
            f"Summarize P0/P1 findings and propose minimal, evidence-grounded edits without fabricating numbers or citations."
        )
    elif name == "verify_quantitative_claims":
        dc = arguments.get("data_claims_path", "data_claims.csv")
        mp = arguments.get("manuscript_path", "")
        msg = (
            f"Run `audit_data_claims` with `data_claims_path='{dc}'`"
            + (f" and `manuscript_path='{mp}'`" if mp else "")
            + " to verify explicitly bound sample sizes, percentages, units, and summary statistics against local source tables "
            "(DAT-001..006). Report any P0 mismatches with source values and never force-match unbound numbers."
        )
    elif name == "calibrate_citation_strength":
        mp = arguments.get("manuscript_path", "manuscript.tex")
        rn = arguments.get("reading_notes_path", "notes/literature")
        msg = (
            f"Run `audit_manuscript` on `{mp}` with `reading_notes_path='{rn}'` to detect CIT-005 "
            f"citation epistemic inflation. For every flagged citation, align manuscript wording to "
            f"the epistemic level (L1-L5) recorded in the source reading note."
        )
    elif name == "draft_rebuttal_response":
        cp = arguments.get("comments_path", "reviewer_comments.txt")
        mp = arguments.get("manuscript_path", "")
        msg = (
            f"Use `rebuttal_studio(action='scaffold', comments_path='{cp}')` to generate a "
            f"point-by-point response template, populate evidence-grounded answers, and verify with "
            f"`rebuttal_studio(action='check', manuscript_path='{mp}')`."
        )
    else:
        raise KeyError(f"Unknown prompt: {name}")
    return {
        "description": f"PaperRigor workflow prompt: {name}",
        "messages": [{"role": "user", "content": {"type": "text", "text": msg}}],
    }


def handle_mcp_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 MCP message and return the response dict (or None for notifications)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return {
            "jsonrpc": "2.0",
            "id": msg.get("id") if isinstance(msg, dict) else None,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON-RPC 2.0 object."},
        }

    method = msg.get("method")
    has_id = "id" in msg
    req_id = msg.get("id")
    params = msg.get("params") or {}

    # JSON-RPC 2.0 notifications omit 'id' and receive no response
    if not has_id and isinstance(method, str):
        return None

    if not isinstance(method, str):
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32600, "message": "Invalid Request: missing method."},
        }

    try:
        if method == "initialize":
            client_ver = str(params.get("protocolVersion", DEFAULT_PROTOCOL_VERSION))
            negotiated = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            result = {
                "protocolVersion": negotiated,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                    "prompts": {"listChanged": False},
                },
                "serverInfo": {"name": "paperrigor", "version": __version__},
                "instructions": (
                    f"PaperRigor provides {len(MCP_TOOLS)} deterministic local-first tools across the full paper lifecycle: "
                    "PDF/Zotero reading decoding & multi-paper synthesis, pre-writing Claim Graph scaffolding/auditing (CGH-001..005), "
                    "Word (.docx)/LaTeX/Markdown manuscript, terminology, statistical & table consistency auditing (STT/TBL/CON-004), "
                    "cross-format v1-to-v2 draft diffing, quantitative verification (L0/L1/L2), decoupled recman bridge checks, "
                    "BibTeX hygiene, 3-way peer-review/advisor revision closure (REV-001..004), and persistent edit-resilient "
                    "multi-agent review ledger collaboration. "
                    "Only `verify_bibtex_online` (openWorldHint=true) contacts external registries (Crossref/OpenAlex, DOIs only)."
                ),
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": MCP_TOOLS}
        elif method == "tools/call":
            tool_name = params.get("name")
            if not isinstance(tool_name, str) or tool_name not in {t["name"] for t in MCP_TOOLS}:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
                }
            tool_args = params.get("arguments") or {}
            if not isinstance(tool_args, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Tool arguments must be a JSON object."},
                }
            result = _execute_tool(tool_name, tool_args)
        elif method == "resources/list":
            result = {"resources": MCP_RESOURCES}
        elif method == "resources/read":
            uri = str(params.get("uri", ""))
            result = _read_resource(uri)
        elif method == "prompts/list":
            result = {"prompts": MCP_PROMPTS}
        elif method == "prompts/get":
            pname = str(params.get("name", ""))
            pargs = params.get("arguments") or {}
            result = _get_prompt(pname, pargs if isinstance(pargs, dict) else {})
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
    except KeyError as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32602, "message": str(exc)},
        }
    except Exception as exc:  # pragma: no cover
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32603, "message": f"Internal error: {exc}"},
        }

    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def run_stdio_server(stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    """Run the PaperRigor MCP server over newline-delimited JSON-RPC 2.0 stdio."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    err_stream = stderr or sys.stderr

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        # Gracefully ignore Content-Length header lines if a legacy LSP-framed client connects
        if line.lower().startswith("content-length:"):
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            out_stream.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            out_stream.flush()
            continue

        resp = handle_mcp_request(msg)
        if resp is not None:
            out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out_stream.flush()

    err_stream.flush()
    return 0


# ---------------------------------------------------------------------------
# Ready-to-use Agent Integration Config Generator (Codex / Claude / Cursor)
# ---------------------------------------------------------------------------


def render_agent_config(client: str = "all", command: str = "paperrigor") -> str:
    """Generate copy-pasteable official MCP + AGENTS.md + Skill integration snippets."""
    c = client.strip().lower()
    sections: list[str] = []

    if c in {"codex", "all"}:
        sections.append(
            "## OpenAI Codex CLI (`.codex/config.toml` + `.agents/skills/paperrigor/SKILL.md`)\n\n"
            "One-line registration (if `paperrigor` is inside a venv, pass its full path e.g. `/path/to/.venv/bin/paperrigor`):\n"
            "```bash\n"
            f"codex mcp add paperrigor -- {command} mcp\n"
            "```\n\n"
            "Or add to `.codex/config.toml` (or `~/.codex/config.toml`):\n"
            "```toml\n"
            "[mcp_servers.paperrigor]\n"
            f'command = "{command}"\n'
            'args = ["mcp"]\n'
            "```\n\n"
            "Project skill discovery path: `.agents/skills/paperrigor/SKILL.md` (created automatically by `paperrigor init --with-agent`).\n"
        )

    if c in {"claude", "all"}:
        sections.append(
            "## Claude Code (`.mcp.json` + `.claude/skills/paperrigor/SKILL.md` + `CLAUDE.md`)\n\n"
            "CLI registration:\n"
            "```bash\n"
            f"claude mcp add paperrigor -- {command} mcp\n"
            "```\n\n"
            "Or commit project-scoped `.mcp.json`:\n"
            "```json\n"
            "{\n"
            '  "mcpServers": {\n'
            '    "paperrigor": {\n'
            f'      "command": "{command}",\n'
            '      "args": ["mcp"]\n'
            "    }\n"
            "  }\n"
            "}\n"
            "```\n\n"
            "Project skill discovery path: `.claude/skills/paperrigor/SKILL.md`.\n"
        )

    if c in {"cursor", "all"}:
        sections.append(
            "## Cursor (`.cursor/mcp.json` + `.agents/skills/paperrigor/SKILL.md`)\n\n"
            "Create `.cursor/mcp.json` in your manuscript workspace (replace `command` with the absolute venv path if not on global PATH):\n"
            "```json\n"
            "{\n"
            '  "mcpServers": {\n'
            '    "paperrigor": {\n'
            f'      "command": "{command}",\n'
            '      "args": ["mcp"]\n'
            "    }\n"
            "  }\n"
            "}\n"
            "```\n\n"
            "Project skill discovery path: `.agents/skills/paperrigor/SKILL.md` (or `.cursor/skills/paperrigor/SKILL.md`).\n"
        )

    if c in {"agents-md", "all"}:
        sections.append(
            "## Project `AGENTS.md` / `CLAUDE.md` Guardrail Snippet\n\n"
            "```markdown\n"
            "## Academic Writing & Citation Rigor (PaperRigor)\n"
            "- Call `list_rules_and_profiles` if you need exact rule IDs, profile caps, or canonical CSV headers (`evidence_ledger.csv`, `data_claims.csv`, `terminology.csv`).\n"
            "- Before finalizing any LaTeX/Markdown manuscript edit, run `audit_manuscript` (MCP) or `paperrigor check` (CLI) and resolve all P0 findings.\n"
            "- When verifying key reported numbers (n, %, mean +/- SD, ranges, units) against local CSV/TSV/JSON tables, use opt-in `scaffold_data_claims` + `audit_data_claims` (`DAT-001..006`) with explicit `% pr:claim=ID` / `<!-- pr:claim=ID -->` bindings.\n"
            "- Never fabricate DOIs, citations, or experimental values. When adding external citations, verify DOIs via `verify_bibtex_online` (explicit opt-in; sends only DOIs, never manuscript prose).\n"
            "- When reading papers or Zotero highlights, decode epistemic strength (L1-L5) with `decode_academic_text` and preserve scope caveats via `import_reading_notes` so manuscript citations do not trigger `CIT-005` epistemic inflation.\n"
            "- Before finishing a peer-review revision, verify 100% comment coverage and revised line bounds with `rebuttal_studio(action='check')`.\n"
            "```\n"
        )

    if c in {"zero-install", "all"}:
        sections.append(
            "## Zero-Install / Isolated Venv MCP Invocation\n\n"
            "Without `pip install` (direct source checkout):\n"
            "```toml\n"
            "[mcp_servers.paperrigor]\n"
            'command = "python3"\n'
            'args = ["-m", "paperrigor", "mcp"]\n'
            'env = { PYTHONPATH = "/path/to/paperrigor/src" }\n'
            "```\n\n"
            "From an isolated virtual environment (when `paperrigor` is not on global PATH):\n"
            "```toml\n"
            "[mcp_servers.paperrigor]\n"
            'command = "/path/to/.venv/bin/paperrigor"\n'
            'args = ["mcp"]\n'
            "```\n"
        )

    if not sections:
        raise ValueError(f"Unknown agent client '{client}'. Choose: codex, claude, cursor, agents-md, zero-install, all.")
    return "\n".join(sections)

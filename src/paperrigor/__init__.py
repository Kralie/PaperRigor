"""PaperRigor: Local-first, agent-native reading-to-writing scientific rigor workbench."""

from __future__ import annotations

__version__ = "0.7.1"

from .bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_file, parse_bibtex_text
from .checklist import render_checklist_csv, render_checklist_markdown
from .config import CustomRuleConfig, PaperRigorConfig, load_config
from .data_claims import (
    DATA_CLAIMS_HEADERS,
    VALID_DATA_OPS,
    VALID_ROUNDING_MODES,
    DataClaimRow,
    audit_data_claims,
    check_rounding_match,
    compute_from_source,
    convert_unit,
    load_data_claims,
    parse_data_claims_text,
    render_starter_data_claims_csv,
    scaffold_data_claims_from_source,
    write_starter_data_claims,
)
from .evidence import (
    audit_evidence_ledger,
    load_evidence_ledger,
    parse_evidence_ledger_text,
    write_starter_ledger,
)
from .models import (
    AuditReport,
    BibEntry,
    CaptionItem,
    CitationOccurrence,
    Finding,
    LedgerRow,
    ParsedManuscript,
    SectionSpan,
    Severity,
    SourceLine,
)
from .parsers import parse_latex_file, parse_latex_text, parse_manuscript, parse_markdown_text
from .phrasebank import PHRASEBANK
from .profiles import PROFILES, JournalProfile, get_profile
from .reading import (
    EPISTEMIC_LABELS,
    EPISTEMIC_RANK,
    ReadingCard,
    SentenceDecode,
    audit_citation_epistemic_alignment,
    audit_reading_text,
    classify_epistemic_level,
    decode_academic_text,
    export_cards_to_ledger_csv,
    load_reading_cards,
    parse_zotero_or_obsidian_notes,
    reading_cards_to_ledger_rows,
    render_reading_note_template,
)
from .reading_bank import EPISTEMIC_SCALE, READING_EXAMPLES_BANK
from .rebuttal import audit_rebuttal, parse_reviewer_comments, scaffold_response_letter
from .reporters import (
    render_html,
    render_json,
    render_markdown,
    render_report,
    render_sarif,
    render_text,
)
from .rules import (
    REGISTRY,
    RuleMeta,
    RuleRegistry,
    audit_manuscript,
    run_terminology_audit,
    run_terminology_audit_text,
)
from .scaffold import init_workspace
from .mcp_server import handle_mcp_request, render_agent_config, run_stdio_server

# Note: paperrigor.registry (opt-in Crossref/OpenAlex DOI verification) is intentionally
# NOT imported at package startup so default local workflows never import urllib.

__all__ = [
    "__version__",
    "AuditReport",
    "BibEntry",
    "CaptionItem",
    "CitationOccurrence",
    "CustomRuleConfig",
    "DATA_CLAIMS_HEADERS",
    "DataClaimRow",
    "EPISTEMIC_LABELS",
    "EPISTEMIC_RANK",
    "EPISTEMIC_SCALE",
    "Finding",
    "JournalProfile",
    "LedgerRow",
    "PHRASEBANK",
    "PROFILES",
    "PaperRigorConfig",
    "ParsedManuscript",
    "READING_EXAMPLES_BANK",
    "REGISTRY",
    "ReadingCard",
    "RuleMeta",
    "RuleRegistry",
    "SectionSpan",
    "SentenceDecode",
    "Severity",
    "SourceLine",
    "VALID_DATA_OPS",
    "VALID_ROUNDING_MODES",
    "audit_bibtex",
    "audit_citation_epistemic_alignment",
    "audit_data_claims",
    "audit_evidence_ledger",
    "audit_manuscript",
    "audit_reading_text",
    "audit_rebuttal",
    "check_rounding_match",
    "classify_epistemic_level",
    "compute_from_source",
    "convert_unit",
    "decode_academic_text",
    "export_cards_to_ledger_csv",
    "format_and_fix_bibtex",
    "get_profile",
    "handle_mcp_request",
    "init_workspace",
    "load_config",
    "load_data_claims",
    "load_evidence_ledger",
    "load_reading_cards",
    "parse_bibtex_file",
    "parse_bibtex_text",
    "parse_data_claims_text",
    "parse_evidence_ledger_text",
    "parse_latex_file",
    "parse_latex_text",
    "parse_manuscript",
    "parse_markdown_text",
    "parse_reviewer_comments",
    "parse_zotero_or_obsidian_notes",
    "reading_cards_to_ledger_rows",
    "render_agent_config",
    "render_checklist_csv",
    "render_checklist_markdown",
    "render_html",
    "render_json",
    "render_markdown",
    "render_reading_note_template",
    "render_report",
    "render_sarif",
    "render_starter_data_claims_csv",
    "render_text",
    "run_stdio_server",
    "run_terminology_audit",
    "run_terminology_audit_text",
    "scaffold_data_claims_from_source",
    "scaffold_response_letter",
    "write_starter_data_claims",
    "write_starter_ledger",
]

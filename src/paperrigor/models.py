"""Core data models for PaperRigor."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Issue severity aligned with pre-submission blocking priority."""

    P0 = "P0"  # Blocking: integrity, dangling citation, provenance conflict
    P1 = "P1"  # Major: overclaim, missing gap, accessibility, missing boundary
    P2 = "P2"  # Advisory: style hygiene, orphan bib entry, metadata polish

    @property
    def rank(self) -> int:
        return {"P0": 3, "P1": 2, "P2": 1}[self.value]

    @property
    def sarif_level(self) -> str:
        return {"P0": "error", "P1": "warning", "P2": "note"}[self.value]


@dataclass
class Finding:
    """A single verifiable diagnostic item produced by any auditor."""

    rule_id: str
    severity: Severity
    category: str
    message: str
    file: str = ""
    line: int = 0
    excerpt: str = ""
    suggestion: str = ""
    reference: str = ""
    anchor: dict[str, Any] | None = None
    fingerprint: str = ""
    origin: str = "deterministic"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "rule_id": self.rule_id,
            "severity": self.severity.value,
            "category": self.category,
            "message": self.message,
            "file": self.file,
            "line": self.line,
            "excerpt": self.excerpt,
            "suggestion": self.suggestion,
            "reference": self.reference,
        }
        if self.anchor is not None:
            out["anchor"] = self.anchor
        if self.fingerprint:
            out["fingerprint"] = self.fingerprint
        if self.origin and self.origin != "deterministic":
            out["origin"] = self.origin
        return out


@dataclass
class SourceLine:
    """A logical line mapped back to its exact origin file and 1-based line number."""

    text: str
    raw_text: str
    file: str
    line_no: int
    in_code: bool = False
    in_math: bool = False


@dataclass
class SectionSpan:
    """A parsed document section (Abstract, Introduction, Methods, Discussion, etc.)."""

    title: str
    normalized: str
    level: int
    file: str
    start_line: int
    end_line: int
    lines: list[SourceLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(sl.text for sl in self.lines if not sl.in_code)


@dataclass
class CaptionItem:
    """A parsed figure or table caption."""

    kind: str  # "figure" or "table"
    text: str
    file: str
    line_no: int
    label: str = ""
    number: str = ""


@dataclass
class ParsedTable:
    """A structured table parsed from Markdown, LaTeX, or Word (.docx)."""

    table_id: str
    number: str = ""
    label: str = ""
    caption: str = ""
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    row_spans: list[int] = field(default_factory=list)
    has_merged_cells: bool = False
    file: str = ""
    line_start: int = 0
    line_end: int = 0
    source_format: str = ""


@dataclass
class CitationOccurrence:
    """A single citation key occurrence in the manuscript."""

    key: str
    file: str
    line_no: int
    raw: str


@dataclass
class ParsedManuscript:
    """Structured representation of a LaTeX, Markdown, or Word (.docx) manuscript."""

    path: str
    format: str  # "latex", "markdown", or "docx"
    title: str = ""
    title_line: int = 0
    abstract: str = ""
    abstract_file: str = ""
    abstract_start_line: int = 0
    abstract_lines: list[SourceLine] = field(default_factory=list)
    lines: list[SourceLine] = field(default_factory=list)
    sections: list[SectionSpan] = field(default_factory=list)
    captions: list[CaptionItem] = field(default_factory=list)
    tables: list[ParsedTable] = field(default_factory=list)
    citations: list[CitationOccurrence] = field(default_factory=list)
    defined_labels: dict[str, list[tuple[str, int]]] = field(default_factory=dict)
    referenced_labels: list[tuple[str, str, int]] = field(default_factory=list)
    included_files: list[str] = field(default_factory=list)
    blocked_includes: list[tuple[str, int, str]] = field(default_factory=list)


@dataclass
class BibEntry:
    """A parsed BibTeX entry."""

    entry_type: str
    key: str
    fields: dict[str, str]
    file: str
    line_no: int
    raw: str = ""
    raw_fields: dict[str, str] = field(default_factory=dict)


@dataclass
class LedgerRow:
    """A row in the Claim-Evidence Provenance Ledger."""

    claim_id: str
    section: str
    claim_summary: str
    evidence_tier: str
    source_ref: str
    reading_depth: str
    condition_scope: str
    verification_status: str
    notes: str = ""
    line_no: int = 0


@dataclass
class AuditReport:
    """Unified report emitted by manuscript, BibTeX, ledger, reading, or rebuttal audits."""

    tool: str = "PaperRigor"
    version: str = "0.10.0"
    target: str = ""
    profile: str = "general"
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    executed_rules: list[str] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        out = {"P0": 0, "P1": 0, "P2": 0}
        for f in self.findings:
            out[f.severity.value] = out.get(f.severity.value, 0) + 1
        return out

    @property
    def score(self) -> int:
        """Transparent heuristic readiness score (0-100): P0=-15, P1=-5, P2=-2."""
        c = self.counts
        penalty = c["P0"] * 15 + c["P1"] * 5 + c["P2"] * 2
        return max(0, 100 - penalty)

    def sorted_findings(self) -> list[Finding]:
        return sorted(
            self.findings,
            key=lambda f: (-f.severity.rank, f.file, f.line, f.rule_id),
        )

    def exceeds_threshold(self, fail_on: str) -> bool:
        if fail_on == "none":
            return False
        threshold_rank = Severity(fail_on).rank
        return any(f.severity.rank >= threshold_rank for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "tool": self.tool,
            "version": self.version,
            "target": self.target,
            "profile": self.profile,
            "readiness_score": self.score,
            "summary": {
                "total": len(self.findings),
                **self.counts,
            },
            "metrics": self.metrics,
            "findings": [f.to_dict() for f in self.sorted_findings()],
        }
        if self.executed_rules:
            out["executed_rules"] = sorted(set(self.executed_rules))
        return out

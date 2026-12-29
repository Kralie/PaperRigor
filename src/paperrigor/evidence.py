"""Claim-Evidence Provenance Ledger manager and validator."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from .models import AuditReport, BibEntry, Finding, LedgerRow, Severity

VALID_TIERS: set[str] = {
    "MEASURED",
    "CALIBRATED_SIM",
    "LITERATURE",
    "DATASHEET",
    "UNVERIFIED_DESIGN",
}

VALID_READING_DEPTHS: set[str] = {
    "PRIMARY_DATA",
    "MODEL_RUN",
    "FULL_TEXT",
    "ABSTRACT_ONLY",
    "DATASHEET_SPEC",
    "DESIGN_DOC",
}

VALID_STATUSES: set[str] = {
    "VERIFIED",
    "PENDING_EXPERIMENT",
    "NEEDS_FULLTEXT",
    "CONFLICT",
}

LEDGER_HEADERS: list[str] = [
    "claim_id",
    "section",
    "claim_summary",
    "evidence_tier",
    "source_ref",
    "reading_depth",
    "condition_scope",
    "verification_status",
    "notes",
]


def parse_evidence_ledger_text(text: str) -> list[LedgerRow]:
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    reader.fieldnames = [f.strip().lower() if f is not None else "" for f in (reader.fieldnames or [])]
    fieldnames = [f for f in reader.fieldnames if f]
    if not fieldnames:
        raise ValueError("Evidence ledger CSV is missing a header row.")
    required_core = {"claim_id", "evidence_tier"}
    missing_core = sorted(required_core - set(fieldnames))
    if missing_core:
        first_line = cleaned.splitlines()[0] if cleaned.splitlines() else ""
        hint = (
            " (semicolon ';' delimiter detected; re-export as standard comma-separated CSV)"
            if ";" in first_line and "," not in first_line
            else ""
        )
        raise ValueError(
            f"Evidence ledger CSV is missing required column(s): {', '.join(missing_core)}{hint}. "
            f"Expected headers: {', '.join(LEDGER_HEADERS)}."
        )
    rows: list[LedgerRow] = []
    for idx, r in enumerate(reader, start=2):
        cid = (r.get("claim_id") or "").strip()
        if not cid and not (r.get("claim_summary") or "").strip():
            continue
        rows.append(
            LedgerRow(
                claim_id=cid,
                section=(r.get("section") or "").strip(),
                claim_summary=(r.get("claim_summary") or "").strip(),
                evidence_tier=(r.get("evidence_tier") or "").strip().upper(),
                source_ref=(r.get("source_ref") or "").strip(),
                reading_depth=(r.get("reading_depth") or "").strip().upper(),
                condition_scope=(r.get("condition_scope") or "").strip(),
                verification_status=(r.get("verification_status") or "").strip().upper(),
                notes=(r.get("notes") or "").strip(),
                line_no=idx,
            )
        )
    return rows


def load_evidence_ledger(path: str | Path) -> list[LedgerRow]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Evidence ledger not found: {p}")
    return parse_evidence_ledger_text(p.read_text(encoding="utf-8-sig", errors="replace"))


def write_starter_ledger(path: str | Path, *, empty: bool = False) -> None:
    """Write a canonical Claim-Evidence Provenance Ledger CSV (starter rows or header-only when empty=True)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    sample_rows = [
        {
            "claim_id": "CLM-01",
            "section": "Section 3.1 / Fig. 2",
            "claim_summary": "Benchtop sensitivity reaches 4.2 +/- 0.1 mV/(m/s) across 0.1-5.0 m/s",
            "evidence_tier": "MEASURED",
            "source_ref": "data/calibration_run_01.csv",
            "reading_depth": "PRIMARY_DATA",
            "condition_scope": "25 +/- 1 C, dry N2 flow, n=5 repeats",
            "verification_status": "VERIFIED",
            "notes": "Raw CSV and plotting script archived",
        },
        {
            "claim_id": "CLM-02",
            "section": "Section 3.2 / Fig. 3",
            "claim_summary": "Calibrated FEM model predicts 12% lower thermal crosstalk with trench isolation",
            "evidence_tier": "CALIBRATED_SIM",
            "source_ref": "sim/fem_crosstalk_v2.py",
            "reading_depth": "MODEL_RUN",
            "condition_scope": "Blindly validated against baseline run within 1.8% RMSE",
            "verification_status": "VERIFIED",
            "notes": "Explicitly labeled as calibrated simulation in figure caption",
        },
        {
            "claim_id": "CLM-03",
            "section": "Section 1 / Table 1",
            "claim_summary": "Prior platinum thin-film device achieved 1.8 ms response time in air",
            "evidence_tier": "LITERATURE",
            "source_ref": "bib:smith2023sensors",
            "reading_depth": "FULL_TEXT",
            "condition_scope": "Air flow 1-10 m/s, 300 K, Table II p. 4",
            "verification_status": "VERIFIED",
            "notes": "Checked full-text PDF Table II",
        },
    ]
    with p.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LEDGER_HEADERS)
        writer.writeheader()
        if not empty:
            writer.writerows(sample_rows)


_EVD004_FIG_TABLE_RE = re.compile(
    r"\b(?:fig|figure|curve|plot|table)\b|"
    r"(?:图\s*[0-9一二三四五六七八九十]|表\s*[0-9一二三四五六七八九十]|插图|附图|表格|数据表|曲线|作图|绘图)",
    re.IGNORECASE,
)


def audit_evidence_ledger(
    rows: list[LedgerRow],
    bib_entries: list[BibEntry] | None = None,
    base_dir: Path | None = None,
    target_name: str = "<evidence_ledger.csv>",
    disabled_rules: set[str] | list[str] | None = None,
) -> AuditReport:
    """Validate Claim-Evidence Provenance Ledger for epistemic discipline and traceability."""
    findings: list[Finding] = []
    disabled = set(disabled_rules or ())
    bib_keys = {e.key for e in bib_entries} if bib_entries is not None else None
    seen_ids: set[str] = set()
    base_resolved = base_dir.resolve() if base_dir is not None else None

    for row in rows:
        # 1. Unique claim_id
        if not row.claim_id:
            findings.append(
                Finding(
                    rule_id="EVD-001",
                    severity=Severity.P0,
                    category="Evidence Provenance",
                    message="Ledger row is missing a 'claim_id'.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Assign a unique ID such as CLM-01, CLM-02.",
                )
            )
        elif row.claim_id in seen_ids:
            findings.append(
                Finding(
                    rule_id="EVD-001",
                    severity=Severity.P0,
                    category="Evidence Provenance",
                    message=f"Duplicate claim_id '{row.claim_id}' in evidence ledger.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Give every claim row a unique identifier.",
                )
            )
        seen_ids.add(row.claim_id)

        # 2. Valid evidence tier
        if row.evidence_tier not in VALID_TIERS:
            findings.append(
                Finding(
                    rule_id="EVD-002",
                    severity=Severity.P0,
                    category="Evidence Provenance",
                    message=f"Claim {row.claim_id} has invalid evidence_tier '{row.evidence_tier}'.",
                    file=target_name,
                    line=row.line_no,
                    suggestion=f"Use one of: {', '.join(sorted(VALID_TIERS))}.",
                )
            )

        # 3. Valid reading depth & status
        if row.reading_depth not in VALID_READING_DEPTHS:
            findings.append(
                Finding(
                    rule_id="EVD-002",
                    severity=Severity.P1,
                    category="Evidence Provenance",
                    message=f"Claim {row.claim_id} has invalid reading_depth '{row.reading_depth}'.",
                    file=target_name,
                    line=row.line_no,
                    suggestion=f"Use one of: {', '.join(sorted(VALID_READING_DEPTHS))}.",
                )
            )
        if row.verification_status not in VALID_STATUSES:
            findings.append(
                Finding(
                    rule_id="EVD-002",
                    severity=Severity.P1,
                    category="Evidence Provenance",
                    message=f"Claim {row.claim_id} has invalid verification_status '{row.verification_status}'.",
                    file=target_name,
                    line=row.line_no,
                    suggestion=f"Use one of: {', '.join(sorted(VALID_STATUSES))}.",
                )
            )

        # 4. Unverified design cannot be marked VERIFIED as measured fact
        if row.evidence_tier == "UNVERIFIED_DESIGN" and row.verification_status == "VERIFIED":
            findings.append(
                Finding(
                    rule_id="EVD-003",
                    severity=Severity.P0,
                    category="Evidence Provenance",
                    message=f"Claim {row.claim_id} is tier UNVERIFIED_DESIGN but marked VERIFIED.",
                    file=target_name,
                    line=row.line_no,
                    excerpt=row.claim_summary[:100],
                    suggestion="Change status to PENDING_EXPERIMENT until hardware fabrication and testing complete.",
                )
            )

        # 5. ABSTRACT_ONLY literature cannot support figure plotting / detailed multi-point claims or be marked VERIFIED blindly
        if row.reading_depth == "ABSTRACT_ONLY":
            if _EVD004_FIG_TABLE_RE.search(row.section + " " + row.claim_summary):
                findings.append(
                    Finding(
                        rule_id="EVD-004",
                        severity=Severity.P0,
                        category="Evidence Provenance",
                        message=f"Claim {row.claim_id} is ABSTRACT_ONLY yet feeds a figure/curve/table ({row.section}).",
                        file=target_name,
                        line=row.line_no,
                        excerpt=row.claim_summary[:100],
                        suggestion="Verify the full text before plotting/tabulating data points, or drop unverified points and label abstract-only.",
                    )
                )
            elif row.verification_status == "VERIFIED":
                findings.append(
                    Finding(
                        rule_id="EVD-004",
                        severity=Severity.P1,
                        category="Evidence Provenance",
                        message=f"Claim {row.claim_id} is ABSTRACT_ONLY; verify full-text conditions or mark status NEEDS_FULLTEXT.",
                        file=target_name,
                        line=row.line_no,
                        suggestion="Obtain full-text confirmation of sample size, experimental regime, and definitions.",
                    )
                )

        # 6. Missing condition scope on quantitative claim
        if re.search(r"\d", row.claim_summary) and len(row.condition_scope) < 5:
            findings.append(
                Finding(
                    rule_id="EVD-005",
                    severity=Severity.P1,
                    category="Evidence Provenance",
                    message=f"Quantitative claim {row.claim_id} lacks a condition_scope (temperature, wavelength, sample size, or regime).",
                    file=target_name,
                    line=row.line_no,
                    excerpt=row.claim_summary[:100],
                    suggestion="Record exact experimental/simulation operating conditions so cross-study extrapolation boundaries stay explicit.",
                )
            )

        # 7. Missing or broken source_ref (with workspace boundary containment on file: refs)
        if not row.source_ref:
            findings.append(
                Finding(
                    rule_id="EVD-006",
                    severity=Severity.P0,
                    category="Evidence Provenance",
                    message=f"Claim {row.claim_id} has an empty source_ref.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Link to a BibTeX key (bib:key), dataset file path, or DOI.",
                )
            )
        elif row.source_ref.startswith("bib:"):
            bkey = row.source_ref[4:].strip()
            if not bkey:
                findings.append(
                    Finding(
                        rule_id="EVD-006",
                        severity=Severity.P0,
                        category="Evidence Provenance",
                        message=f"Claim {row.claim_id} has an empty BibTeX key in 'bib:'.",
                        file=target_name,
                        line=row.line_no,
                        suggestion="Provide a valid BibTeX key after 'bib:'.",
                    )
                )
            elif bib_keys is not None and bkey not in bib_keys:
                findings.append(
                    Finding(
                        rule_id="EVD-006",
                        severity=Severity.P0,
                        category="Evidence Provenance",
                        message=f"Claim {row.claim_id} references 'bib:{bkey}', which does not exist in the provided .bib file.",
                        file=target_name,
                        line=row.line_no,
                        suggestion=f"Add '{bkey}' to your BibTeX file or fix the key spelling.",
                    )
                )
        elif row.source_ref.startswith("file:"):
            rel_raw = row.source_ref[5:].strip()
            rel_norm = rel_raw.replace("\\", "/")
            rel_path = Path(rel_norm) if rel_norm else None
            if not rel_norm or rel_path is None:
                findings.append(
                    Finding(
                        rule_id="EVD-006",
                        severity=Severity.P0,
                        category="Evidence Provenance",
                        message=f"Claim {row.claim_id} has an empty 'file:' artifact path.",
                        file=target_name,
                        line=row.line_no,
                        suggestion="Provide a workspace-relative artifact path such as 'file:data/results.csv'.",
                    )
                )
            elif (
                rel_norm.startswith("/")
                or rel_path.is_absolute()
                or bool(re.match(r"^[A-Za-z]:", rel_raw))
                or ".." in rel_path.parts
                or "\x00" in rel_raw
            ):
                findings.append(
                    Finding(
                        rule_id="EVD-006",
                        severity=Severity.P0,
                        category="Evidence Provenance",
                        message=f"Claim {row.claim_id} uses an absolute or out-of-workspace 'file:' path ('{rel_raw}').",
                        file=target_name,
                        line=row.line_no,
                        suggestion="Use a relative path inside the manuscript workspace directory (no leading '/' or '..').",
                    )
                )
            elif base_resolved is not None:
                try:
                    candidate = (base_resolved / rel_path).resolve()
                    is_inside = candidate.is_relative_to(base_resolved)
                    is_valid_file = candidate.is_file() if is_inside else False
                except (OSError, RuntimeError, ValueError) as exc:
                    findings.append(
                        Finding(
                            rule_id="EVD-006",
                            severity=Severity.P0,
                            category="Evidence Provenance",
                            message=f"Claim {row.claim_id} 'file:' path ('{rel_raw}') could not be safely resolved ({exc}).",
                            file=target_name,
                            line=row.line_no,
                            suggestion="Provide a valid workspace-relative file path without broken/cyclic symlinks or illegal characters.",
                        )
                    )
                else:
                    if not is_inside:
                        findings.append(
                            Finding(
                                rule_id="EVD-006",
                                severity=Severity.P0,
                                category="Evidence Provenance",
                                message=f"Claim {row.claim_id} 'file:' path ('{rel_raw}') escapes the ledger workspace directory.",
                                file=target_name,
                                line=row.line_no,
                                suggestion="Keep referenced data artifacts inside the ledger workspace directory.",
                            )
                        )
                    elif not is_valid_file:
                        findings.append(
                            Finding(
                                rule_id="EVD-006",
                                severity=Severity.P1,
                                category="Evidence Provenance",
                                message=f"Claim {row.claim_id} points to local artifact '{rel_raw}', which was not found as a file relative to ledger directory.",
                                file=target_name,
                                line=row.line_no,
                                suggestion="Verify the relative file path (pointing to a file, not a directory) or archive the artifact in the repository.",
                            )
                        )
        elif row.source_ref.startswith("recman:"):
            rid = row.source_ref[7:].strip()
            if not rid:
                findings.append(
                    Finding(
                        rule_id="EVD-006",
                        severity=Severity.P0,
                        category="Evidence Provenance",
                        message=f"Claim {row.claim_id} has an empty recman identifier in 'recman:'.",
                        file=target_name,
                        line=row.line_no,
                        suggestion="Provide a valid recman evidence_id or file_id after 'recman:' (e.g., 'recman:EV-001').",
                    )
                )

        # 8. Conflict status reminder
        if row.verification_status == "CONFLICT":
            findings.append(
                Finding(
                    rule_id="EVD-007",
                    severity=Severity.P0,
                    category="Evidence Provenance",
                    message=f"Claim {row.claim_id} is flagged as CONFLICT and must be resolved before submission.",
                    file=target_name,
                    line=row.line_no,
                    excerpt=row.claim_summary[:100],
                    suggestion="Reconcile the discrepancy against primary raw data or original publication.",
                )
            )

    tier_counts: dict[str, int] = {}
    for r in rows:
        tier_counts[r.evidence_tier] = tier_counts.get(r.evidence_tier, 0) + 1

    executed_rules = [f"EVD-00{i}" for i in range(1, 8) if f"EVD-00{i}" not in disabled]
    if disabled:
        findings = [f for f in findings if f.rule_id not in disabled]

    return AuditReport(
        target=target_name,
        profile="evidence_ledger",
        findings=findings,
        metrics={
            "total_claims": len(rows),
            "tier_breakdown": tier_counts,
        },
        executed_rules=executed_rules,
    )

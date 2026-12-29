r"""Decoupled lightweight recman evidence-bridge verifier (BRG-001..BRG-004).

Reads an exported `evidence_bridge.csv` snapshot (compatible with recman v0.6+
12-column schema as well as 17-column recman exports carrying full `sha256`)
without ever importing or executing `recman.py`.

Explicit bridge contract (see docs/RECMAN_BRIDGE_CONTRACT.md):
- Join keys (priority order):
  1. `evidence_ledger.csv`: `source_ref` = `recman:<evidence_id|file_id>`,
     `claim_id == evidence_id`, `file:<rel_path>` == `rel_path`, or `bib:<key>` in `cite_keys`.
  2. `data_claims.csv`: normalized `source_file` == `rel_path`.
  3. Manuscript inline tags: `% pr:recman=<ID>` (LaTeX) or `<!-- pr:recman=<ID> -->` (Markdown).
  4. Manuscript citations: `\cite{key}` / `[@key]` matching tokens in `cite_keys`.
- Manuscript scoping (`bridge_scope`: `auto` | `manuscript` | `project`):
  - `manuscript` (and `auto` when manuscript/ledger/data_claims are supplied):
    only audits bridge rows joined to the current manuscript, preventing cross-paper
    false positives when one recman project spans multiple papers.
  - `project`: audits every row in `evidence_bridge.csv`.
- Snapshot freshness:
  - Compares `exported_at_utc` (column or leading `# exported_at_utc:` comment) or
    bridge file mtime against manuscript mtime and `max_age_hours` (BRG-004).
- Digest consistency & optional read-only live hash check (`--recman-root`):
  - Always validates `sha256` (64 hex) and `sha256_12` (12 hex) format and flags
    any contradiction where `sha256[:12] != sha256_12` (BRG-003 P0), even without `--recman-root`.
  - When `--recman-root` is provided (strictly workspace-contained inside `recman_root.resolve()`),
    prioritizes full 64-hex `sha256` verification when available and falls back to 12-hex
    `sha256_12` for 12-column snapshots without modifying any file.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .data_claims import DataClaimRow
from .models import AuditReport, Finding, LedgerRow, ParsedManuscript, Severity

RECMAN_BRIDGE_HEADERS: list[str] = [
    "file_id",
    "evidence_id",
    "cite_keys",
    "title",
    "version",
    "record_date",
    "rel_path",
    "sha256_12",
    "supersedes",
    "record_status",
    "sync_status",
    "superseded_by",
]

VALID_BRIDGE_SCOPES: set[str] = {"auto", "manuscript", "project"}

_ACTIVE_RECORD_STATUSES = {"", "active", "verified", "published", "current", "ok"}
_MISSING_SYNC_STATUSES = {"missing", "not_found", "deleted", "absent", "untracked_missing"}
_DRIFT_SYNC_STATUSES = {"modified", "drifted", "hash_mismatch", "dirty", "conflict", "stale", "out_of_sync", "changed"}

_RECMAN_INLINE_TAG_RE = re.compile(
    r"(?:%|<!--)\s*(?:pr|paperrigor):(?:recman|evidence)\s*=\s*([A-Za-z0-9_.\-,\s]+?)(?:-->|$)"
)
_COMMENT_EXPORTED_RE = re.compile(r"^#\s*(?:exported_at_utc|snapshot_utc|exported_at)\s*[:=]\s*(.+)$", re.IGNORECASE)
_SHA256_FULL_RE = re.compile(r"^[0-9a-f]{64}$")
_SHA256_12_RE = re.compile(r"^[0-9a-f]{12}$")


@dataclass
class BridgeRow:
    """One record from a recman `evidence_bridge.csv` snapshot."""

    file_id: str
    evidence_id: str
    cite_keys: list[str]
    title: str
    version: str
    record_date: str
    rel_path: str
    sha256_12: str
    supersedes: str
    record_status: str
    sync_status: str
    superseded_by: str
    sha256: str = ""
    manuscript_scope: str = ""
    exported_at_utc: str = ""
    line_no: int = 0

    @property
    def primary_id(self) -> str:
        return self.evidence_id or self.file_id or f"row:{self.line_no}"


def _norm_rel_path(raw: str) -> str:
    s = raw.strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def _split_cite_keys(raw: str) -> list[str]:
    if not raw.strip():
        return []
    return [tok.strip() for tok in re.split(r"[;|,\s]+", raw.strip()) if tok.strip()]


def _parse_iso_utc(raw: str) -> datetime | None:
    s = raw.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def parse_recman_bridge_text(text: str) -> tuple[list[BridgeRow], dict[str, str]]:
    """Parse recman `evidence_bridge.csv` text into BridgeRows + optional comment metadata."""
    cleaned = text.lstrip("\ufeff")
    meta: dict[str, str] = {}
    csv_lines: list[str] = []
    header_seen = False
    skipped_prefix = 0

    for raw_line in cleaned.splitlines():
        stripped = raw_line.strip()
        if not header_seen and stripped.startswith("#"):
            skipped_prefix += 1
            m = _COMMENT_EXPORTED_RE.match(stripped)
            if m:
                meta["exported_at_utc"] = m.group(1).strip()
            continue
        if not header_seen and not stripped:
            skipped_prefix += 1
            continue
        header_seen = True
        csv_lines.append(raw_line)

    if not csv_lines:
        return [], meta

    reader = csv.DictReader(io.StringIO("\n".join(csv_lines)))
    reader.fieldnames = [f.strip().lower() if f is not None else "" for f in (reader.fieldnames or [])]
    field_set = {f for f in reader.fieldnames if f}
    if not field_set:
        raise ValueError("recman evidence_bridge.csv is missing a header row.")
    if "evidence_id" not in field_set and "file_id" not in field_set:
        raise ValueError(
            "recman evidence_bridge.csv is missing required identifier column ('evidence_id' or 'file_id'). "
            f"Expected headers: {', '.join(RECMAN_BRIDGE_HEADERS)}."
        )

    rows: list[BridgeRow] = []
    for idx, r in enumerate(reader, start=skipped_prefix + 2):
        fid = (r.get("file_id") or "").strip()
        eid = (r.get("evidence_id") or "").strip()
        rpath = _norm_rel_path(r.get("rel_path") or "")
        if not fid and not eid and not rpath:
            continue
        exp_ts = (
            (r.get("exported_at_utc") or r.get("snapshot_utc") or r.get("exported_at") or "").strip()
        )
        if exp_ts and "exported_at_utc" not in meta:
            meta["exported_at_utc"] = exp_ts
        rows.append(
            BridgeRow(
                file_id=fid,
                evidence_id=eid,
                cite_keys=_split_cite_keys(r.get("cite_keys") or ""),
                title=(r.get("title") or "").strip(),
                version=(r.get("version") or "").strip(),
                record_date=(r.get("record_date") or "").strip(),
                rel_path=rpath,
                sha256_12=(r.get("sha256_12") or "").strip().lower(),
                supersedes=(r.get("supersedes") or "").strip(),
                record_status=(r.get("record_status") or "").strip().lower(),
                sync_status=(r.get("sync_status") or "").strip().lower(),
                superseded_by=(r.get("superseded_by") or "").strip(),
                sha256=(r.get("sha256") or r.get("file_sha256") or "").strip().lower(),
                manuscript_scope=(r.get("manuscript_scope") or r.get("scope") or "").strip(),
                exported_at_utc=exp_ts,
                line_no=idx,
            )
        )
    return rows, meta


def load_recman_bridge(path: str | Path) -> tuple[list[BridgeRow], dict[str, str]]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"recman bridge file not found: {p}")
    if p.is_dir():
        raise ValueError(f"recman bridge path is a directory, not a file: {p}")
    return parse_recman_bridge_text(p.read_text(encoding="utf-8-sig", errors="replace"))


def _resolve_superseded_chain(start_id: str, by_id: dict[str, BridgeRow]) -> list[str]:
    """Follow multi-hop superseded_by links safely with cycle detection."""
    chain: list[str] = []
    visited: set[str] = set()
    cur = start_id.strip()
    while cur and cur not in visited and len(chain) < 16:
        visited.add(cur)
        chain.append(cur)
        nxt_row = by_id.get(cur)
        if nxt_row is None or not nxt_row.superseded_by:
            break
        cur = nxt_row.superseded_by.strip()
    return chain


def _extract_manuscript_recman_tags(ms: ParsedManuscript) -> list[tuple[str, str, int, str]]:
    """Return list of (recman_id, file, line_no, raw_line) from `% pr:recman=` / `<!-- pr:recman= -->` tags."""
    out: list[tuple[str, str, int, str]] = []
    for sl in ms.lines:
        if sl.in_code:
            continue
        for m in _RECMAN_INLINE_TAG_RE.finditer(sl.raw_text):
            for tok in re.split(r"[,\s]+", m.group(1).strip()):
                if tok:
                    out.append((tok, sl.file, sl.line_no, sl.text))
    return out


def _compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _compute_file_sha256_12(path: Path) -> str:
    return _compute_file_sha256(path)[:12]


def audit_recman_bridge(
    rows: list[BridgeRow],
    *,
    bridge_meta: dict[str, str] | None = None,
    bridge_path: str | Path | None = None,
    manuscript: ParsedManuscript | None = None,
    manuscript_path: str | Path | None = None,
    ledger_rows: list[LedgerRow] | None = None,
    data_claim_rows: list[DataClaimRow] | None = None,
    recman_root: str | Path | None = None,
    scope: str = "auto",
    max_age_hours: float = 168.0,
    now_utc: datetime | None = None,
    target_name: str = "<evidence_bridge.csv>",
    disabled_rules: set[str] | list[str] | None = None,
) -> AuditReport:
    """Audit a recman `evidence_bridge.csv` snapshot against manuscript/ledger/data_claims."""
    norm_scope = (scope or "auto").strip().lower()
    if norm_scope not in VALID_BRIDGE_SCOPES:
        raise ValueError(f"Invalid bridge scope '{scope}'. Choose from: {', '.join(sorted(VALID_BRIDGE_SCOPES))}.")

    disabled = set(disabled_rules or ())
    meta = dict(bridge_meta or {})
    findings: list[Finding] = []
    now_dt = now_utc or datetime.now(timezone.utc)

    # Index rows by evidence_id, file_id, rel_path, and cite_keys
    by_id: dict[str, BridgeRow] = {}
    by_rel_path: dict[str, list[BridgeRow]] = {}
    by_cite_key: dict[str, list[BridgeRow]] = {}
    for row in rows:
        if row.evidence_id:
            by_id[row.evidence_id] = row
        if row.file_id:
            by_id.setdefault(row.file_id, row)
        if row.rel_path:
            by_rel_path.setdefault(row.rel_path, []).append(row)
        for ck in row.cite_keys:
            by_cite_key.setdefault(ck, []).append(row)

    has_manuscript_context = any(x is not None for x in (manuscript, ledger_rows, data_claim_rows))
    effective_scope = "manuscript" if (norm_scope == "manuscript" or (norm_scope == "auto" and has_manuscript_context)) else "project"

    # Collect joined bridge rows + provenance of how each row was joined
    matched_rows: dict[int, tuple[BridgeRow, list[str]]] = {}

    def _mark_matched(row: BridgeRow, reason: str) -> None:
        key = row.line_no or id(row)
        if key not in matched_rows:
            matched_rows[key] = (row, [reason])
        elif reason not in matched_rows[key][1]:
            matched_rows[key][1].append(reason)

    # Determine current manuscript identifiers for optional `manuscript_scope` column matching
    ms_tokens: set[str] = set()
    if manuscript_path is not None:
        mp_obj = Path(manuscript_path)
        ms_tokens.add(mp_obj.name.lower())
        ms_tokens.add(mp_obj.stem.lower())
    elif manuscript is not None and manuscript.path:
        mp_obj = Path(manuscript.path)
        ms_tokens.add(mp_obj.name.lower())
        ms_tokens.add(mp_obj.stem.lower())

    def _scope_allows_weak_join(row: BridgeRow) -> bool:
        """If a row explicitly declares manuscript_scope, only allow weak cite_key joins when it matches."""
        if not row.manuscript_scope or not ms_tokens:
            return True
        declared = {
            tok.strip().lower()
            for tok in re.split(r"[;|,\s]+", row.manuscript_scope)
            if tok.strip()
        }
        if not declared or declared & {"*", "all", "shared"}:
            return True
        return bool(declared & ms_tokens)

    # 0. Explicit `manuscript_scope` column match (additive when provided)
    if ms_tokens:
        for row in rows:
            if not row.manuscript_scope:
                continue
            declared = {
                tok.strip().lower()
                for tok in re.split(r"[;|,\s]+", row.manuscript_scope)
                if tok.strip()
            }
            if declared & ms_tokens:
                _mark_matched(row, f"manuscript_scope:{row.manuscript_scope}")

    # 1. Join via explicit inline manuscript `pr:recman=ID` tags
    if manuscript is not None:
        for rid, mfile, mline, mtext in _extract_manuscript_recman_tags(manuscript):
            hit = by_id.get(rid)
            if hit is None:
                findings.append(
                    Finding(
                        rule_id="BRG-001",
                        severity=Severity.P0,
                        category="Evidence Bridge (recman)",
                        message=f"Manuscript tag 'pr:recman={rid}' does not match any evidence_id or file_id in '{target_name}'.",
                        file=mfile,
                        line=mline,
                        excerpt=mtext[:140],
                        suggestion="Verify the recman evidence_id/file_id or re-export evidence_bridge.csv from recman.",
                        reference="PaperRigor-recman Bridge Contract (BRG-001)",
                    )
                )
            else:
                _mark_matched(hit, f"manuscript_tag:{rid}@{mfile}:{mline}")

        # Join via manuscript citations matching bridge `cite_keys` (respecting explicit manuscript_scope)
        for occ in manuscript.citations:
            for hit in by_cite_key.get(occ.key, []):
                if _scope_allows_weak_join(hit):
                    _mark_matched(hit, f"cite_key:{occ.key}@{occ.file}:{occ.line_no}")

    # 2. Join via evidence_ledger.csv (`recman:<id>`, `claim_id == evidence_id`, `file:<rel_path>`, `bib:<key>`)
    if ledger_rows:
        for lr in ledger_rows:
            sref = lr.source_ref.strip()
            if sref.startswith("recman:"):
                rid = sref[7:].strip()
                hit = by_id.get(rid) if rid else None
                if hit is None:
                    findings.append(
                        Finding(
                            rule_id="BRG-001",
                            severity=Severity.P0,
                            category="Evidence Bridge (recman)",
                            message=f"Ledger claim {lr.claim_id} references '{sref}', which was not found in '{target_name}'.",
                            file=target_name,
                            line=lr.line_no,
                            excerpt=lr.claim_summary[:120],
                            suggestion="Ensure recman evidence_bridge.csv includes this evidence_id/file_id or update source_ref.",
                            reference="PaperRigor-recman Bridge Contract (BRG-001)",
                        )
                    )
                else:
                    _mark_matched(hit, f"ledger_ref:{lr.claim_id}")
            elif lr.claim_id and lr.claim_id in by_id:
                _mark_matched(by_id[lr.claim_id], f"ledger_claim_id:{lr.claim_id}")
            elif sref.startswith("file:"):
                norm_p = _norm_rel_path(sref[5:])
                for hit in by_rel_path.get(norm_p, []):
                    _mark_matched(hit, f"ledger_file:{lr.claim_id}")
            elif sref.startswith("bib:"):
                bkey = sref[4:].strip()
                for hit in by_cite_key.get(bkey, []):
                    if _scope_allows_weak_join(hit):
                        _mark_matched(hit, f"ledger_bib:{lr.claim_id}")

    # 3. Join via data_claims.csv (`source_file` == `rel_path`)
    if data_claim_rows:
        for dcr in data_claim_rows:
            norm_p = _norm_rel_path(dcr.source_file)
            for hit in by_rel_path.get(norm_p, []):
                _mark_matched(hit, f"data_claim:{dcr.claim_id}")

    def _is_weak_archived_history(row: BridgeRow, reasons: list[str]) -> bool:
        """Return True if a superseded row was ONLY joined indirectly (cite_key/scope) and has an active successor."""
        strong_prefixes = ("manuscript_tag:", "ledger_ref:", "ledger_claim_id:", "ledger_file:", "data_claim:")
        if any(r.startswith(strong_prefixes) for r in reasons):
            return False
        if not (row.superseded_by or row.record_status in {"superseded", "replaced", "obsolete"}):
            return False
        if not row.superseded_by:
            return False
        chain = _resolve_superseded_chain(row.superseded_by, by_id)
        if not chain:
            return False
        # Detect cycle: if chain ends back on the starting row or a non-active row, do NOT suppress
        terminal_id = chain[-1]
        if terminal_id in {row.evidence_id, row.file_id}:
            return False
        terminal = by_id.get(terminal_id)
        if terminal is None:
            return False
        return (not terminal.superseded_by) and (terminal.record_status in _ACTIVE_RECORD_STATUSES)

    # Select rows to audit based on effective_scope
    if effective_scope == "project":
        rows_to_audit: list[tuple[BridgeRow, list[str]]] = [
            (r, matched_rows.get(r.line_no or id(r), (r, ["project_scope"]))[1]) for r in rows
        ]
        out_of_scope_count = 0
    else:
        rows_to_audit = [
            (r, reasons)
            for r, reasons in matched_rows.values()
            if not _is_weak_archived_history(r, reasons)
        ]
        out_of_scope_count = max(0, len(rows) - len(rows_to_audit))

    # 4. Snapshot freshness check (BRG-004)
    snapshot_dt: datetime | None = None
    snapshot_source = "unknown"
    if meta.get("exported_at_utc"):
        snapshot_dt = _parse_iso_utc(meta["exported_at_utc"])
        if snapshot_dt is not None:
            snapshot_source = "exported_at_utc"
    if snapshot_dt is None and bridge_path is not None:
        bp = Path(bridge_path)
        if bp.is_file():
            snapshot_dt = datetime.fromtimestamp(bp.stat().st_mtime, tz=timezone.utc)
            snapshot_source = "file_mtime"

    snapshot_age_hours: float | None = None
    if snapshot_dt is not None:
        snapshot_age_hours = max(0.0, (now_dt - snapshot_dt).total_seconds() / 3600.0)
        if max_age_hours > 0 and snapshot_age_hours > max_age_hours:
            findings.append(
                Finding(
                    rule_id="BRG-004",
                    severity=Severity.P2,
                    category="Evidence Bridge (recman)",
                    message=(
                        f"recman bridge snapshot '{target_name}' is {snapshot_age_hours:.1f} h old "
                        f"(source={snapshot_source}, limit={max_age_hours:.1f} h); evidence status may be stale."
                    ),
                    file=target_name,
                    line=1,
                    suggestion="Re-export evidence_bridge.csv from recman before final submission or adjust --bridge-max-age-hours.",
                    reference="PaperRigor-recman Bridge Contract (BRG-004)",
                )
            )
        if manuscript_path is not None:
            mp = Path(manuscript_path)
            if mp.is_file():
                ms_dt = datetime.fromtimestamp(mp.stat().st_mtime, tz=timezone.utc)
                if (ms_dt - snapshot_dt).total_seconds() > 60.0:
                    findings.append(
                        Finding(
                            rule_id="BRG-004",
                            severity=Severity.P2,
                            category="Evidence Bridge (recman)",
                            message=(
                                f"recman bridge snapshot '{target_name}' ({snapshot_dt.strftime('%Y-%m-%d %H:%M UTC')}) "
                                f"predates the latest manuscript edit ({ms_dt.strftime('%Y-%m-%d %H:%M UTC')})."
                            ),
                            file=target_name,
                            line=1,
                            suggestion="Re-run recman bridge export so recent manuscript edits are checked against current artifact hashes.",
                            reference="PaperRigor-recman Bridge Contract (BRG-004)",
                        )
                    )

    if effective_scope == "manuscript" and rows and not rows_to_audit:
        findings.append(
            Finding(
                rule_id="BRG-004",
                severity=Severity.P2,
                category="Evidence Bridge (recman)",
                message=(
                    f"recman bridge '{target_name}' loaded ({len(rows)} row(s)), but 0 rows joined to this manuscript "
                    f"under scope='{effective_scope}'; bridge evidence was NOT verified."
                ),
                file=target_name,
                line=1,
                suggestion=(
                    "Bind evidence using '% pr:recman=<ID>' / '<!-- pr:recman=<ID> -->', ledger 'recman:<ID>', "
                    "matching cite_keys/rel_path, or pass '--bridge-scope project' for a single-paper archive."
                ),
                reference="PaperRigor-recman Bridge Contract (BRG-004)",
            )
        )

    # 5. Per-row status, superseded chain, digest consistency, and optional read-only live hash check
    root_resolved: Path | None = None
    live_hash_checked = 0
    live_full_sha256_checked = 0
    if recman_root is not None and str(recman_root).strip():
        rp = Path(recman_root)
        if not rp.is_dir():
            findings.append(
                Finding(
                    rule_id="BRG-001",
                    severity=Severity.P0,
                    category="Evidence Bridge (recman)",
                    message=f"--recman-root directory not found: '{recman_root}'.",
                    file=target_name,
                    line=1,
                    suggestion="Provide an existing recman project root directory or omit --recman-root to audit snapshot metadata only.",
                )
            )
        else:
            root_resolved = rp.resolve()

    for row, join_reasons in rows_to_audit:
        join_tag = ", ".join(join_reasons[:3])

        # BRG-002: Superseded / non-active record status
        is_superseded = bool(row.superseded_by) or row.record_status in {"superseded", "replaced", "obsolete"}
        is_non_active = row.record_status not in _ACTIVE_RECORD_STATUSES
        if is_superseded or is_non_active:
            chain = _resolve_superseded_chain(row.superseded_by, by_id) if row.superseded_by else []
            chain_str = f" -> {' -> '.join(chain)}" if chain else ""
            latest_hint = f" Update to latest active record '{chain[-1]}'." if chain else ""
            findings.append(
                Finding(
                    rule_id="BRG-002",
                    severity=Severity.P0,
                    category="Evidence Bridge (recman)",
                    message=(
                        f"Evidence '{row.primary_id}' (joined via {join_tag}) is not active "
                        f"(record_status='{row.record_status or 'unknown'}', superseded_by='{row.superseded_by}'{chain_str})."
                    ),
                    file=target_name,
                    line=row.line_no,
                    excerpt=f"{row.primary_id} | {row.rel_path} | v={row.version}",
                    suggestion=f"Stop citing superseded/deprecated evidence in active manuscript text.{latest_hint}",
                    reference="PaperRigor-recman Bridge Contract (BRG-002)",
                )
            )

        # BRG-001 / BRG-003 from snapshot sync_status
        if row.sync_status in _MISSING_SYNC_STATUSES:
            findings.append(
                Finding(
                    rule_id="BRG-001",
                    severity=Severity.P0,
                    category="Evidence Bridge (recman)",
                    message=(
                        f"Evidence '{row.primary_id}' (joined via {join_tag}) has sync_status='{row.sync_status}' "
                        f"for artifact '{row.rel_path}'."
                    ),
                    file=target_name,
                    line=row.line_no,
                    suggestion="Restore the missing artifact in the recman workspace and re-sync the bridge.",
                    reference="PaperRigor-recman Bridge Contract (BRG-001)",
                )
            )
        elif row.sync_status in _DRIFT_SYNC_STATUSES:
            findings.append(
                Finding(
                    rule_id="BRG-003",
                    severity=Severity.P0,
                    category="Evidence Bridge (recman)",
                    message=(
                        f"Evidence '{row.primary_id}' (joined via {join_tag}) shows unsynced content drift "
                        f"(sync_status='{row.sync_status}') on '{row.rel_path}'."
                    ),
                    file=target_name,
                    line=row.line_no,
                    suggestion="Re-verify figures/numbers generated from this artifact and register the new version in recman.",
                    reference="PaperRigor-recman Bridge Contract (BRG-003)",
                )
            )

        # BRG-003: Snapshot digest format & sha256 vs sha256_12 internal contradiction checks
        full_sha = (row.sha256 or "").strip().lower()
        short_sha = (row.sha256_12 or "").strip().lower()
        full_valid = bool(full_sha and _SHA256_FULL_RE.match(full_sha))
        short_valid = bool(short_sha and _SHA256_12_RE.match(short_sha))

        if full_sha and not full_valid:
            findings.append(
                Finding(
                    rule_id="BRG-003",
                    severity=Severity.P0,
                    category="Evidence Bridge (recman)",
                    message=(
                        f"Malformed full sha256 digest for evidence '{row.primary_id}' (joined via {join_tag}): "
                        f"got '{full_sha}' (expected 64 lowercase hex characters)."
                    ),
                    file=target_name,
                    line=row.line_no,
                    excerpt=f"{row.primary_id} | sha256={full_sha}",
                    suggestion="Re-export evidence_bridge.csv directly from recman without manually truncating or editing sha256.",
                    reference="PaperRigor-recman Bridge Contract (BRG-003)",
                )
            )
        if short_sha and not short_valid:
            findings.append(
                Finding(
                    rule_id="BRG-003",
                    severity=Severity.P0,
                    category="Evidence Bridge (recman)",
                    message=(
                        f"Malformed sha256_12 digest for evidence '{row.primary_id}' (joined via {join_tag}): "
                        f"got '{short_sha}' (expected 12 lowercase hex characters)."
                    ),
                    file=target_name,
                    line=row.line_no,
                    excerpt=f"{row.primary_id} | sha256_12={short_sha}",
                    suggestion="Re-export evidence_bridge.csv directly from recman so sha256_12 contains a valid 12-hex prefix.",
                    reference="PaperRigor-recman Bridge Contract (BRG-003)",
                )
            )
        if full_valid and short_valid and full_sha[:12] != short_sha:
            findings.append(
                Finding(
                    rule_id="BRG-003",
                    severity=Severity.P0,
                    category="Evidence Bridge (recman)",
                    message=(
                        f"Contradictory SHA-256 fields for evidence '{row.primary_id}' (joined via {join_tag}): "
                        f"sha256 prefix '{full_sha[:12]}' disagrees with sha256_12 '{short_sha}'."
                    ),
                    file=target_name,
                    line=row.line_no,
                    excerpt=f"sha256={full_sha[:16]}... vs sha256_12={short_sha}",
                    suggestion="Snapshot digest fields are inconsistent; regenerate evidence_bridge.csv from recman and re-verify artifact integrity.",
                    reference="PaperRigor-recman Bridge Contract (BRG-003)",
                )
            )

        # Optional read-only live hash check confined strictly inside recman_root
        # Prioritizes full 64-hex `sha256` when present and falls back to 12-hex `sha256_12`.
        if root_resolved is not None and row.rel_path:
            rel_p = Path(row.rel_path)
            if (
                row.rel_path.startswith("/")
                or rel_p.is_absolute()
                or bool(re.match(r"^[A-Za-z]:", row.rel_path))
                or ".." in rel_p.parts
                or "\x00" in row.rel_path
            ):
                findings.append(
                    Finding(
                        rule_id="BRG-001",
                        severity=Severity.P0,
                        category="Evidence Bridge (recman)",
                        message=f"Evidence '{row.primary_id}' has unsafe out-of-root rel_path '{row.rel_path}'.",
                        file=target_name,
                        line=row.line_no,
                        suggestion="Keep all recman rel_path entries strictly relative inside --recman-root.",
                    )
                )
                continue
            try:
                cand = (root_resolved / rel_p).resolve()
                inside = cand.is_relative_to(root_resolved)
                exists_file = cand.is_file() if inside else False
            except (OSError, RuntimeError, ValueError):
                inside = False
                exists_file = False
                cand = root_resolved

            if not inside or not exists_file:
                findings.append(
                    Finding(
                        rule_id="BRG-001",
                        severity=Severity.P0,
                        category="Evidence Bridge (recman)",
                        message=(
                            f"Live check failed: evidence '{row.primary_id}' artifact '{row.rel_path}' "
                            f"was not found inside --recman-root."
                        ),
                        file=target_name,
                        line=row.line_no,
                        suggestion="Verify --recman-root points to the matching recman workspace or restore the missing file.",
                        reference="PaperRigor-recman Bridge Contract (BRG-001)",
                    )
                )
            elif full_valid:
                live_hash_checked += 1
                live_full_sha256_checked += 1
                actual_full = _compute_file_sha256(cand)
                if actual_full != full_sha:
                    findings.append(
                        Finding(
                            rule_id="BRG-003",
                            severity=Severity.P0,
                            category="Evidence Bridge (recman)",
                            message=(
                                f"Live full SHA-256 drift for evidence '{row.primary_id}' ('{row.rel_path}'): "
                                f"bridge recorded {full_sha}, live file is {actual_full}."
                            ),
                            file=target_name,
                            line=row.line_no,
                            excerpt=f"joined via {join_tag}",
                            suggestion="Artifact digest differs from recman snapshot; re-check derived manuscript numbers and re-export bridge.",
                            reference="PaperRigor-recman Bridge Contract (BRG-003)",
                        )
                    )
            elif short_valid:
                live_hash_checked += 1
                actual_12 = _compute_file_sha256_12(cand)
                if actual_12 != short_sha:
                    findings.append(
                        Finding(
                            rule_id="BRG-003",
                            severity=Severity.P0,
                            category="Evidence Bridge (recman)",
                            message=(
                                f"Live SHA-256 drift for evidence '{row.primary_id}' ('{row.rel_path}'): "
                                f"bridge recorded {short_sha}, live file is {actual_12}."
                            ),
                            file=target_name,
                            line=row.line_no,
                            excerpt=f"joined via {join_tag}",
                            suggestion="Artifact changed on disk after recman registration; re-check derived manuscript numbers and re-export bridge.",
                            reference="PaperRigor-recman Bridge Contract (BRG-003)",
                        )
                    )

    executed_rules = [f"BRG-00{i}" for i in range(1, 5) if f"BRG-00{i}" not in disabled]
    if disabled:
        findings = [f for f in findings if f.rule_id not in disabled]

    return AuditReport(
        target=target_name,
        profile="recman_bridge",
        findings=findings,
        metrics={
            "total_bridge_rows": len(rows),
            "requested_scope": norm_scope,
            "effective_scope": effective_scope,
            "matched_rows": len(rows_to_audit),
            "out_of_scope_rows": out_of_scope_count,
            "live_hash_checked": live_hash_checked,
            "live_full_sha256_checked": live_full_sha256_checked,
            "snapshot_source": snapshot_source,
            "snapshot_age_hours": round(snapshot_age_hours, 2) if snapshot_age_hours is not None else None,
        },
        executed_rules=executed_rules,
    )

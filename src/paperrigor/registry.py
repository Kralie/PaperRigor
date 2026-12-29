"""Explicit opt-in public scholarly registry verification (Crossref & OpenAlex).

Privacy & Network Boundary:
- This module is NEVER imported or executed during default local PaperRigor runs.
- It is invoked ONLY when the user explicitly opts in via `--verify-online` (CLI)
  or `verify_bibtex_online` (MCP).
- It transmits ONLY public bibliographic identifiers (DOI or title query) to free,
  keyless public registries (Crossref REST API & OpenAlex Works API).
  Unpublished manuscript prose, local file paths, and reading notes are NEVER sent.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .bibtex import DOI_PATTERN
from .models import BibEntry, Finding, Severity

CROSSREF_WORKS_URL = "https://api.crossref.org/works/"
OPENALEX_WORKS_URL = "https://api.openalex.org/works/"

FetcherFn = Callable[[str, dict[str, str], float], tuple[int, dict[str, Any] | None]]


@dataclass
class RegistryVerification:
    """Verification outcome for a single BibTeX entry against public scholarly registries."""

    key: str
    doi: str
    status: str  # VERIFIED | NOT_FOUND | RETRACTED | MISMATCH | UNVERIFIED | INVALID_SYNTAX
    source: str = ""
    canonical_title: str = ""
    canonical_year: str = ""
    is_retracted: bool = False
    retraction_notice: str = ""
    details: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "doi": self.doi,
            "status": self.status,
            "source": self.source,
            "canonical_title": self.canonical_title,
            "canonical_year": self.canonical_year,
            "is_retracted": self.is_retracted,
            "retraction_notice": self.retraction_notice,
            "details": self.details,
        }


def normalize_doi(raw: str) -> str:
    """Strip common URL/prefix wrappers from a DOI string."""
    s = raw.strip().strip("{}").strip()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.IGNORECASE)
    return s.strip().rstrip(".")


def _normalize_title_tokens(title: str) -> set[str]:
    clean = re.sub(r"[{}]", "", title)
    clean = re.sub(r"\\[A-Za-z]+\*?", " ", clean)
    tokens = re.findall(r"[a-z0-9]+", clean.lower())
    stop = {"a", "an", "the", "of", "in", "on", "for", "to", "and", "or", "with", "by", "from", "at"}
    return {t for t in tokens if len(t) > 1 and t not in stop}


def _title_jaccard(a: str, b: str) -> float:
    ta = _normalize_title_tokens(a)
    tb = _normalize_title_tokens(b)
    if not ta or not tb:
        return 1.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return inter / union if union else 1.0


def _default_json_fetcher(url: str, headers: dict[str, str], timeout: float) -> tuple[int, dict[str, Any] | None]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200))
                raw = resp.read().decode("utf-8", errors="replace")
                return status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            code = int(exc.code)
            if code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(0.25)
                continue
            return code, None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            if attempt == 0:
                time.sleep(0.2)
                continue
            return 0, None
    return 0, None


def _extract_crossref_record(payload: dict[str, Any]) -> dict[str, Any]:
    msg = payload.get("message", {}) if isinstance(payload, dict) else {}
    titles = msg.get("title") or []
    title = str(titles[0]) if titles else ""
    year = ""
    for date_key in ("published-print", "published-online", "issued", "created"):
        dp = (msg.get(date_key) or {}).get("date-parts") or []
        if dp and dp[0]:
            year = str(dp[0][0])
            break
    is_retracted = False
    notice = ""
    for upd in msg.get("update-to") or []:
        if "retract" in str(upd.get("type", "")).lower():
            is_retracted = True
            notice = str(upd.get("DOI", ""))
    for upd in msg.get("updated-by") or []:
        if "retract" in str(upd.get("type", "")).lower() or "retract" in str(upd.get("label", "")).lower():
            is_retracted = True
            notice = str(upd.get("DOI", ""))
    if "retracted" in title.lower():
        is_retracted = True
    return {
        "source": "crossref",
        "title": title,
        "year": year,
        "is_retracted": is_retracted,
        "retraction_notice": notice,
    }


def _extract_openalex_record(payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("display_name") or payload.get("title") or "")
    year = str(payload.get("publication_year") or "")
    is_retracted = bool(payload.get("is_retracted", False))
    notice = str(payload.get("id") or "") if is_retracted else ""
    return {
        "source": "openalex",
        "title": title,
        "year": year,
        "is_retracted": is_retracted,
        "retraction_notice": notice,
    }


def _load_cache(cache_path: Path | None) -> dict[str, Any]:
    if cache_path is None or not cache_path.exists():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache_path: Path | None, data: dict[str, Any]) -> None:
    if cache_path is None:
        return
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


NON_DOI_ENTRY_TYPES: set[str] = {
    "book",
    "inbook",
    "incollection",
    "phdthesis",
    "mastersthesis",
    "techreport",
    "misc",
    "unpublished",
    "manual",
    "proceedings",
    "booklet",
}

_UNPUBLISHED_HINT_RE = re.compile(
    r"\b(?:submitted|in\s+prep(?:aration)?|in\s+press|to\s+appear|under\s+review|"
    r"forthcoming|unpublished|manuscript\s+in\s+preparation)\b|"
    r"(?:投稿中|在审|待发表|未发表|审稿中)",
    re.IGNORECASE,
)


def _is_non_doi_exempt_entry(entry: BibEntry) -> tuple[bool, str]:
    """Return (True, reason) for books, theses, techreports, misc, or unpublished/in-prep items."""
    etype = entry.entry_type.strip().lower()
    if etype in NON_DOI_ENTRY_TYPES:
        return True, f"Entry type '@{etype}' is exempt from DOI requirement."
    status_blob = " ".join(
        entry.fields.get(k, "") for k in ("note", "howpublished", "journal", "booktitle", "year", "pubstate")
    )
    if _UNPUBLISHED_HINT_RE.search(status_blob):
        return True, "Entry is marked unpublished/submitted/in-press and does not yet have a registered DOI."
    return False, ""


def verify_bibtex_entries_online(
    entries: list[BibEntry],
    *,
    cache_path: str | Path | None = None,
    timeout: float = 15.0,
    mailto: str = "",
    fetcher: FetcherFn | None = None,
) -> tuple[list[Finding], dict[str, Any]]:
    """Verify BibTeX DOIs against Crossref and OpenAlex (explicit opt-in only).

    Policy (v0.8.0):
    - Missing DOI is NEVER treated as fabricated literature (BIB-013 P0 does not fire).
    - Missing DOI on DOI-eligible published types (@article, @inproceedings, @conference)
      is NEVER silently treated as passed: emits BIB-017 (P2) blind-spot notice and records
      explicit verification_coverage counts.
    - Non-DOI types (@book, @phdthesis, @techreport, @misc, @unpublished, etc.) and
      submitted/in-prep entries are skipped cleanly with status SKIPPED_NON_DOI_TYPE and 0 findings.

    Returns (findings, summary_dict).
    """
    fetch = fetcher or _default_json_fetcher
    ua_meta = (
        f"https://github.com/Kralie/PaperRigor; mailto:{mailto}"
        if mailto
        else "https://github.com/Kralie/PaperRigor"
    )
    headers = {
        "User-Agent": f"PaperRigor/{__version__} ({ua_meta})",
        "Accept": "application/json",
    }

    cpath = Path(cache_path) if cache_path else None
    cache = _load_cache(cpath)
    cache_dirty = False
    session_outcomes: dict[str, tuple[dict[str, Any] | None, bool, bool]] = {}

    findings: list[Finding] = []
    results: list[RegistryVerification] = []
    counts = {
        "verified": 0,
        "retracted": 0,
        "not_found": 0,
        "mismatch": 0,
        "unverified": 0,
        "skipped_no_doi": 0,
        "skipped_non_doi_type": 0,
    }
    online_404_count = 0
    dois_queried_online: list[str] = []
    cache_hits = 0

    for entry in entries:
        raw_doi = entry.fields.get("doi", "").strip()
        if not raw_doi:
            exempt, exempt_reason = _is_non_doi_exempt_entry(entry)
            if exempt:
                counts["skipped_non_doi_type"] += 1
                results.append(
                    RegistryVerification(
                        key=entry.key,
                        doi="",
                        status="SKIPPED_NON_DOI_TYPE",
                        source="local_policy",
                        details=exempt_reason,
                    )
                )
            else:
                counts["skipped_no_doi"] += 1
                results.append(
                    RegistryVerification(
                        key=entry.key,
                        doi="",
                        status="MISSING_DOI",
                        source="local_policy",
                        details="Journal/conference entry lacks a DOI; online registry lookup was not performed (unverified, not treated as fake).",
                    )
                )
                findings.append(
                    Finding(
                        rule_id="BIB-017",
                        severity=Severity.P2,
                        category="Online Citation Verification",
                        message=(
                            f"Verification blind spot: '@{entry.entry_type}{{{entry.key}}}' has no DOI, so it was NOT "
                            f"checked online against Crossref/OpenAlex (not flagged as fabricated, but not verified)."
                        ),
                        file=entry.file,
                        line=entry.line_no,
                        excerpt=f"title = {{{entry.fields.get('title', '')[:120]}}}",
                        suggestion="Add the publisher DOI to enable machine verification, or confirm existence manually on the publisher page.",
                        reference="PaperRigor Verification Coverage Policy (BIB-017)",
                    )
                )
            continue

        doi = normalize_doi(raw_doi)
        if not DOI_PATTERN.match(doi):
            counts["not_found"] += 1
            results.append(
                RegistryVerification(
                    key=entry.key,
                    doi=doi,
                    status="INVALID_SYNTAX",
                    source="local_syntax_guard",
                    details="DOI does not match canonical 10.<prefix>/<suffix> syntax; skipped network lookup.",
                )
            )
            findings.append(
                Finding(
                    rule_id="BIB-013",
                    severity=Severity.P0,
                    category="Online Citation Verification",
                    message=f"DOI '{doi}' in '@{entry.entry_type}{{{entry.key}}}' has invalid DOI syntax and cannot resolve in Crossref or OpenAlex.",
                    file=entry.file,
                    line=entry.line_no,
                    excerpt=f"doi = {{{raw_doi}}}",
                    suggestion="Replace with a valid canonical DOI (10.XXXX/...) verified on doi.org or the publisher's page.",
                    reference="DOI Syntax Guard (ISO 26324)",
                )
            )
            continue

        cache_key = f"doi:{doi.lower()}"
        rec: dict[str, Any] | None = None
        not_found_all = False
        network_failed = False

        if cache_key in session_outcomes:
            rec, not_found_all, network_failed = session_outcomes[cache_key]
            if rec is not None:
                rec = dict(rec)
        elif cache_key in cache and isinstance(cache[cache_key], dict):
            rec = dict(cache[cache_key])
            rec["source"] = f"cache({rec.get('source', 'registry')})"
            cache_hits += 1
            session_outcomes[cache_key] = (dict(rec), bool(rec.get("not_found")), False)
        else:
            dois_queried_online.append(doi)
            enc_doi = urllib.parse.quote(doi, safe="")
            cr_status, cr_payload = fetch(f"{CROSSREF_WORKS_URL}{enc_doi}", headers, timeout)
            oa_status, oa_payload = fetch(
                f"{OPENALEX_WORKS_URL}https://doi.org/{enc_doi}",
                headers,
                timeout,
            )

            cr_rec = _extract_crossref_record(cr_payload) if cr_status == 200 and cr_payload else None
            oa_rec = _extract_openalex_record(oa_payload) if oa_status == 200 and oa_payload else None

            if cr_rec or oa_rec:
                primary = cr_rec or oa_rec
                assert primary is not None
                rec = dict(primary)
                if oa_rec and oa_rec.get("is_retracted"):
                    rec["is_retracted"] = True
                    rec["retraction_notice"] = rec.get("retraction_notice") or oa_rec.get("retraction_notice", "")
                if cr_rec and oa_rec:
                    rec["source"] = "crossref+openalex"
                cache[cache_key] = rec
                cache_dirty = True
            elif cr_status == 404 and oa_status in (404, 0):
                not_found_all = True
                if cr_status == 404 and oa_status == 404:
                    cache[cache_key] = {"not_found": True, "source": "crossref+openalex"}
                    cache_dirty = True
            elif oa_status == 404 and cr_status in (404, 0):
                not_found_all = True
            else:
                network_failed = True
            session_outcomes[cache_key] = (dict(rec) if rec is not None else None, not_found_all, network_failed)

        if rec and rec.get("not_found"):
            not_found_all = True
            rec = None

        if not_found_all:
            counts["not_found"] += 1
            online_404_count += 1
            results.append(RegistryVerification(key=entry.key, doi=doi, status="NOT_FOUND", source="crossref+openalex"))
            findings.append(
                Finding(
                    rule_id="BIB-013",
                    severity=Severity.P0,
                    category="Online Citation Verification",
                    message=f"DOI '{doi}' in '@{entry.entry_type}{{{entry.key}}}' was not found in Crossref or OpenAlex (possible fabricated, typo, or unregistered DOI).",
                    file=entry.file,
                    line=entry.line_no,
                    excerpt=f"doi = {{{raw_doi}}}",
                    suggestion="Verify the DOI on doi.org or the publisher's official page; never keep unverified AI-generated DOIs.",
                    reference="Crossref REST API & OpenAlex Works API",
                )
            )
            continue

        if network_failed or rec is None:
            counts["unverified"] += 1
            results.append(
                RegistryVerification(
                    key=entry.key,
                    doi=doi,
                    status="UNVERIFIED",
                    details="Registry unreachable or timed out.",
                )
            )
            findings.append(
                Finding(
                    rule_id="BIB-016",
                    severity=Severity.P2,
                    category="Online Citation Verification",
                    message=f"Online DOI verification incomplete for '@{entry.entry_type}{{{entry.key}}}' (DOI: {doi}): Crossref and OpenAlex were unreachable or timed out.",
                    file=entry.file,
                    line=entry.line_no,
                    excerpt=f"doi = {{{raw_doi}}}",
                    suggestion="Retry when online (or raise --timeout / provide --mailto for Crossref polite pool); do not assume this DOI is verified.",
                    reference="Crossref REST API & OpenAlex Works API",
                )
            )
            continue

        canon_title = str(rec.get("title", ""))
        canon_year = str(rec.get("year", ""))
        is_retracted = bool(rec.get("is_retracted", False))
        retraction_notice = str(rec.get("retraction_notice", ""))

        if is_retracted:
            counts["retracted"] += 1
            results.append(
                RegistryVerification(
                    key=entry.key,
                    doi=doi,
                    status="RETRACTED",
                    source=str(rec.get("source", "")),
                    canonical_title=canon_title,
                    canonical_year=canon_year,
                    is_retracted=True,
                    retraction_notice=retraction_notice,
                )
            )
            findings.append(
                Finding(
                    rule_id="BIB-014",
                    severity=Severity.P0,
                    category="Online Citation Verification",
                    message=f"Cited work '@{entry.entry_type}{{{entry.key}}}' (DOI: {doi}) is flagged as RETRACTED in public scholarly registries.",
                    file=entry.file,
                    line=entry.line_no,
                    excerpt=f"title = {{{entry.fields.get('title', '')[:120]}}}",
                    suggestion="Remove this retracted reference or explicitly disclose its retraction status if discussing the retraction itself.",
                    reference=f"Registry retraction record ({retraction_notice or rec.get('source', '')})",
                )
            )
            continue

        # Check title and year fidelity against canonical registry record
        bib_title = entry.fields.get("title", "").strip()
        bib_year_m = re.search(r"(19|20)\d{2}", entry.fields.get("year", "") or entry.fields.get("date", ""))
        bib_year = bib_year_m.group(0) if bib_year_m else ""
        mismatch_reasons: list[str] = []

        if bib_title and canon_title:
            sim = _title_jaccard(bib_title, canon_title)
            if sim < 0.45:
                mismatch_reasons.append(f"title overlap={sim:.2f} (registry: '{canon_title[:90]}')")
        if bib_year and canon_year and abs(int(bib_year) - int(canon_year)) > 1:
            mismatch_reasons.append(f"year={bib_year} vs registry year={canon_year}")

        if mismatch_reasons:
            counts["mismatch"] += 1
            detail_str = "; ".join(mismatch_reasons)
            results.append(
                RegistryVerification(
                    key=entry.key,
                    doi=doi,
                    status="MISMATCH",
                    source=str(rec.get("source", "")),
                    canonical_title=canon_title,
                    canonical_year=canon_year,
                    details=detail_str,
                )
            )
            findings.append(
                Finding(
                    rule_id="BIB-015",
                    severity=Severity.P1,
                    category="Online Citation Verification",
                    message=f"Metadata mismatch for '@{entry.entry_type}{{{entry.key}}}' (DOI: {doi}): {detail_str}.",
                    file=entry.file,
                    line=entry.line_no,
                    excerpt=f"title = {{{bib_title[:120]}}}",
                    suggestion="Confirm that the DOI belongs to this paper (guarding against copy-paste or hijacked DOIs) and update title/year to match the publisher record.",
                    reference="Crossref / OpenAlex Metadata Cross-Check",
                )
            )
        else:
            counts["verified"] += 1
            results.append(
                RegistryVerification(
                    key=entry.key,
                    doi=doi,
                    status="VERIFIED",
                    source=str(rec.get("source", "")),
                    canonical_title=canon_title,
                    canonical_year=canon_year,
                )
            )

    if cache_dirty:
        _save_cache(cpath, cache)

    registry_records_checked = counts["verified"] + counts["retracted"] + counts["mismatch"]
    registry_responded_count = registry_records_checked + online_404_count
    executed_rules: list[str] = []
    if counts["not_found"] > 0 or registry_records_checked > 0:
        executed_rules.append("BIB-013")
    if registry_records_checked > 0:
        executed_rules.extend(["BIB-014", "BIB-015"])
    if counts["unverified"] > 0:
        executed_rules.append("BIB-016")
    if counts["skipped_no_doi"] > 0:
        executed_rules.append("BIB-017")

    if not dois_queried_online and cache_hits == 0:
        network_status = "no_valid_dois_to_query"
    elif counts["unverified"] == 0:
        network_status = "completed"
    elif registry_responded_count == 0:
        network_status = "offline_unreachable"
    else:
        network_status = "partial_failure"

    doi_eligible_total = max(0, len(entries) - counts["skipped_non_doi_type"])
    failed_total = counts["retracted"] + counts["not_found"] + counts["mismatch"]
    unverified_blind_spots = counts["skipped_no_doi"] + counts["unverified"]
    coverage_ratio = (
        round(counts["verified"] / doi_eligible_total, 4) if doi_eligible_total > 0 else 1.0
    )
    if doi_eligible_total == 0:
        coverage_note = (
            f"All {len(entries)} BibTeX entries are non-DOI types or unpublished/in-prep "
            f"(skipped={counts['skipped_non_doi_type']}); manual check still applies."
        )
    elif unverified_blind_spots == 0 and failed_total == 0:
        coverage_note = (
            f"Verified {counts['verified']}/{doi_eligible_total} DOI-eligible entries online "
            f"(exempt non-DOI types={counts['skipped_non_doi_type']})."
        )
    else:
        coverage_note = (
            f"Verified {counts['verified']}/{doi_eligible_total} DOI-eligible entries online; "
            f"{counts['skipped_no_doi']} missing DOI (unverified blind spot), "
            f"{counts['unverified']} unreachable/timed out, {failed_total} failed, "
            f"{counts['skipped_non_doi_type']} exempt non-DOI types."
        )

    verification_coverage = {
        "total_entries": len(entries),
        "doi_eligible_entries": doi_eligible_total,
        "verified": counts["verified"],
        "failed": failed_total,
        "unverified_network": counts["unverified"],
        "missing_doi_blind_spot": counts["skipped_no_doi"],
        "skipped_non_doi_type": counts["skipped_non_doi_type"],
        "coverage_ratio": coverage_ratio,
        "all_doi_eligible_verified": (doi_eligible_total > 0 and counts["verified"] == doi_eligible_total),
        "note": coverage_note,
    }

    summary = {
        "counts": counts,
        "results": [r.to_dict() for r in results],
        "executed_rules": executed_rules,
        "verification_coverage": verification_coverage,
        "network_audit": {
            "network_called": len(dois_queried_online) > 0,
            "network_status": network_status,
            "domains_contacted": ["api.crossref.org", "api.openalex.org"] if dois_queried_online else [],
            "dois_queried_online": dois_queried_online,
            "cache_hits": cache_hits,
            "data_transmitted": "Public DOIs only (no manuscript prose, reading notes, or local paths)",
        },
    }
    return findings, summary

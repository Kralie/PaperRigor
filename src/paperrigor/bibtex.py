"""Pure-Python balanced-brace BibTeX parser, auditor, manuscript cross-checker, and safe autofixer."""

from __future__ import annotations

import re
from pathlib import Path

from .models import AuditReport, BibEntry, Finding, ParsedManuscript, Severity

# Generic scientific/engineering terms whose capitalization is frequently mangled by BibTeX styles
DEFAULT_PROTECTED_TERMS: tuple[str, ...] = (
    "MEMS",
    "CMOS",
    "MOSFET",
    "IGBT",
    "LED",
    "LEDs",
    "OLED",
    "LiDAR",
    "RADAR",
    "SAR",
    "MRI",
    "fMRI",
    "CT",
    "DNA",
    "RNA",
    "mRNA",
    "CRISPR",
    "PCR",
    "ATP",
    "CNN",
    "RNN",
    "GAN",
    "LLM",
    "LLMs",
    "NLP",
    "GPU",
    "CPU",
    "FPGA",
    "ASIC",
    "IoT",
    "5G",
    "6G",
    "RF",
    "MW",
    "THz",
    "GHz",
    "MHz",
    "kHz",
    "UV",
    "IR",
    "NIR",
    "SWIR",
    "MWIR",
    "LWIR",
    "2D",
    "3D",
    "4D",
    "GaN",
    "SiC",
    "SiO2",
    "TiO2",
    "Al2O3",
    "LiFePO4",
    "LiCoO2",
    "CO2",
    "H2O",
    "N2",
    "O2",
    "CH4",
    "NaCl",
    "PTFE",
    "PDMS",
    "PMMA",
    "PVDF",
    "PEEK",
    "PZT",
    "ZnO",
    "CNT",
    "SWCNT",
    "MWCNT",
    "VOC",
    "VOCs",
    "RH",
    "PID",
    "PWM",
    "DC",
    "AC",
    "SNR",
    "RMSE",
    "MAE",
    "FFT",
    "DFT",
    "SEM",
    "TEM",
    "AFM",
    "XPS",
    "XRD",
    "FTIR",
    "NMR",
    "ECG",
    "EEG",
    "ELISA",
    "HVAC",
    "CFD",
    "FEM",
    "FEA",
    "FDTD",
    "Monte Carlo",
    "Bayesian",
    "Gaussian",
    "Fourier",
    "Maxwell",
    "Navier-Stokes",
    "Rayleigh",
    "Raman",
    "Brillouin",
    "Fresnel",
    "Boltzmann",
    "Schrodinger",
    "IEEE",
    "ISO",
    "IEC",
    "ASTM",
    "NIST",
    "NASA",
    "CERN",
    "COVID-19",
    "SARS-CoV-2",
)

REQUIRED_FIELDS: dict[str, tuple[tuple[str, ...], ...]] = {
    "article": (("author",), ("title",), ("journal", "journaltitle"), ("year", "date")),
    "inproceedings": (("author",), ("title",), ("booktitle",), ("year", "date")),
    "conference": (("author",), ("title",), ("booktitle",), ("year", "date")),
    "book": (("title",), ("publisher",), ("year", "date")),
    "incollection": (("author",), ("title",), ("booktitle",), ("publisher",), ("year", "date")),
    "phdthesis": (("author",), ("title",), ("school", "institution"), ("year", "date")),
    "mastersthesis": (("author",), ("title",), ("school", "institution"), ("year", "date")),
    "thesis": (("author",), ("title",), ("school", "institution"), ("year", "date")),
    "techreport": (("author",), ("title",), ("institution",), ("year", "date")),
    "report": (("author",), ("title",), ("institution",), ("year", "date")),
    "misc": (("title",), ("year", "date")),
    "online": (("title",), ("year", "date")),
}

INTERNAL_NOTE_RE = re.compile(
    r"(?:\b(?:TODO|TBD|FIXME)\b|abstract[- ]only|full[- ]text\s+read|pending\s+review|needs\s+review|仅摘要|全文精读|待核验|内部备注|草稿)",
    re.IGNORECASE,
)

# Supports standard DOIs as well as valid Crossref SICI DOIs containing <, >, +, %
DOI_PATTERN = re.compile(r"^10\.\d{4,9}/[-._;()/:<>+%A-Za-z0-9]+$")

_PREPRINT_SERVERS = ("arxiv", "biorxiv", "medrxiv", "chemrxiv", "preprints.org", "ssrn")


def _normalize_doi(doi: str) -> str:
    s = doi.strip()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    return s.strip().lower()


def _normalize_title(title: str) -> str:
    s = re.sub(r"[{}]", "", title)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _skip_ws(text: str, i: int) -> int:
    n = len(text)
    while i < n and text[i].isspace():
        i += 1
    return i


def _find_entry_end(text: str, open_idx: int) -> int:
    """Locate the matching closing delimiter for a {...} or (...) BibTeX entry.

    Tracks nested {...} brace depth even inside (...) entries and "..." quoted strings
    so titles like `{1) Thermal sensors}` or `"5{"} wafer"` never terminate early.
    """
    n = len(text)
    open_delim = text[open_idx]
    if open_delim == "{":
        depth = 0
        k = open_idx
        in_quote = False
        while k < n:
            ch = text[k]
            if ch == "\\" and k + 1 < n:
                k += 2
                continue
            if ch == '"' and depth == 1:
                in_quote = not in_quote
            elif not in_quote and ch == "{":
                depth += 1
            elif not in_quote and ch == "}":
                depth -= 1
                if depth == 0:
                    return k
            elif in_quote and ch == "{":
                depth += 1
            elif in_quote and ch == "}" and depth > 1:
                depth -= 1
            k += 1
        return n

    # Parenthesis-delimited entry: @article(...)
    paren_depth = 0
    brace_depth = 0
    in_quote = False
    k = open_idx
    while k < n:
        ch = text[k]
        if ch == "\\" and k + 1 < n:
            k += 2
            continue
        if ch == "{":
            brace_depth += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
        elif ch == '"' and brace_depth == 0 and paren_depth == 1:
            in_quote = not in_quote
        elif not in_quote and brace_depth == 0:
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth -= 1
                if paren_depth == 0:
                    return k
        k += 1
    return n


def _read_value(text: str, i: int) -> tuple[str, str | None, int]:
    """Read a BibTeX field value supporting {...}, "...", barewords, and # concatenation.

    Returns (decoded_value, raw_macro_expr_or_None, next_index).
    `raw_macro_expr_or_None` is populated whenever the value is a non-numeric bareword macro
    (e.g. `journal = oe`, `month = jan`) or a `#`-concatenated expression so `--fix` preserves it unbraced.
    """
    parts: list[tuple[str, str]] = []
    n = len(text)
    i = _skip_ws(text, i)
    expr_start = i
    expr_end = i
    used_concat = False
    while i < n:
        i = _skip_ws(text, i)
        if i >= n:
            break
        ch = text[i]
        if ch == "{":
            depth = 0
            start = i + 1
            while i < n:
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        parts.append(("brace", text[start:i]))
                        i += 1
                        break
                i += 1
            expr_end = i
        elif ch == '"':
            i += 1
            start = i
            depth = 0
            while i < n:
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth = max(0, depth - 1)
                elif text[i] == '"' and depth == 0:
                    parts.append(("quote", text[start:i]))
                    i += 1
                    break
                i += 1
            expr_end = i
        else:
            start = i
            while i < n and text[i] not in ",}#)\n\r":
                i += 1
            tok = text[start:i].strip()
            parts.append(("bare", tok))
            expr_end = i

        i = _skip_ws(text, i)
        if i < n and text[i] == "#":
            used_concat = True
            i += 1
            continue
        break

    decoded = "".join(p for _, p in parts).strip() if used_concat else " ".join(p for _, p in parts if p != "").strip()
    is_bare_macro = len(parts) == 1 and parts[0][0] == "bare" and bool(parts[0][1]) and not re.fullmatch(r"\d+", parts[0][1])
    raw_expr: str | None = None
    if used_concat or is_bare_macro:
        raw_expr = text[expr_start:expr_end].strip()
    return decoded, raw_expr, i


def extract_bibtex_preamble_and_strings(text: str) -> list[str]:
    """Extract raw @string{...}, @preamble{...}, and @comment{...} blocks so --fix preserves user metadata."""
    text = text.lstrip("\ufeff")
    blocks: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        j = at + 1
        while j < n and (text[j].isalpha() or text[j] == "_"):
            j += 1
        entry_type = text[at + 1 : j].strip().lower()
        j = _skip_ws(text, j)
        if j >= n or text[j] not in "{(":
            i = j + 1
            continue
        k = _find_entry_end(text, j)
        raw = text[at : min(n, k + 1)].strip()
        i = k + 1
        if entry_type in ("string", "preamble", "comment") and raw:
            blocks.append(raw)
    return blocks


def parse_bibtex_text(text: str, filename: str = "<input.bib>") -> list[BibEntry]:
    """Parse BibTeX entries with exact starting line numbers and raw macro preservation."""
    text = text.lstrip("\ufeff")
    entries: list[BibEntry] = []
    n = len(text)
    i = 0
    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        line_no = text.count("\n", 0, at) + 1
        j = at + 1
        while j < n and (text[j].isalpha() or text[j] == "_"):
            j += 1
        entry_type = text[at + 1 : j].strip().lower()
        j = _skip_ws(text, j)
        if j >= n or text[j] not in "{(":
            i = j + 1
            continue
        k = _find_entry_end(text, j)
        body = text[j + 1 : k]
        raw = text[at : min(n, k + 1)]
        i = k + 1

        if entry_type in ("comment", "preamble", "string", ""):
            continue

        comma = body.find(",")
        if comma == -1:
            key = body.strip()
            fields: dict[str, str] = {}
            raw_fields: dict[str, str] = {}
        else:
            key = body[:comma].strip()
            fields = {}
            raw_fields = {}
            p = comma + 1
            bn = len(body)
            while p < bn:
                p = _skip_ws(body, p)
                if p >= bn:
                    break
                if body[p] == ",":
                    p += 1
                    continue
                eq = body.find("=", p)
                if eq == -1:
                    break
                fname = body[p:eq].strip().lower()
                val, raw_expr, p = _read_value(body, eq + 1)
                if fname:
                    fields[fname] = val
                    if raw_expr is not None:
                        raw_fields[fname] = raw_expr
                p = _skip_ws(body, p)
                if p < bn and body[p] == ",":
                    p += 1
        if key:
            entries.append(
                BibEntry(
                    entry_type=entry_type,
                    key=key,
                    fields=fields,
                    file=filename,
                    line_no=line_no,
                    raw=raw,
                    raw_fields=raw_fields,
                )
            )
    return entries


def parse_bibtex_file(path: str | Path) -> list[BibEntry]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"BibTeX file not found: {p}")
    return parse_bibtex_text(p.read_text(encoding="utf-8-sig", errors="replace"), filename=str(p))


def _needs_protection_at_pos0(term: str) -> bool:
    """Return True if BibTeX sentence-casing would mangle the term even at title index 0."""
    return any(ch.isupper() or ch.isdigit() for ch in term[1:])


def _find_unprotected_terms(title: str, terms: tuple[str, ...]) -> list[str]:
    """Identify technical terms in a BibTeX title that are outside {...} brace protection."""
    masked_chars: list[str] = []
    depth = 0
    i = 0
    while i < len(title):
        ch = title[i]
        if ch == "\\" and i + 1 < len(title):
            masked_chars.append("  ")
            i += 2
            continue
        if ch == "{":
            depth += 1
            masked_chars.append(" ")
        elif ch == "}":
            depth = max(0, depth - 1)
            masked_chars.append(" ")
        else:
            masked_chars.append(" " if depth > 0 else ch)
        i += 1
    unprotected = "".join(masked_chars)

    hits: list[str] = []
    for term in terms:
        pat = re.compile(r"(?<![A-Za-z0-9\\])" + re.escape(term) + r"(?![A-Za-z0-9])")
        for m in pat.finditer(unprotected):
            if m.start() > 0 or _needs_protection_at_pos0(term):
                hits.append(term)
                break
    return hits


def _protect_title_terms(title: str, terms: tuple[str, ...]) -> str:
    """Safely wrap unprotected technical terms in {...} without double-bracing or mangling LaTeX escapes."""
    segments: list[tuple[bool, str]] = []
    buf: list[str] = []
    depth = 0
    i = 0
    while i < len(title):
        ch = title[i]
        if ch == "\\" and i + 1 < len(title):
            buf.append(title[i : i + 2])
            i += 2
            continue
        if ch == "{":
            if depth == 0 and buf:
                segments.append((False, "".join(buf)))
                buf = []
            depth += 1
            buf.append(ch)
        elif ch == "}":
            buf.append(ch)
            depth = max(0, depth - 1)
            if depth == 0:
                segments.append((True, "".join(buf)))
                buf = []
        else:
            buf.append(ch)
        i += 1
    if buf:
        segments.append((depth > 0, "".join(buf)))

    ordered_terms = sorted(set(terms), key=len, reverse=True)
    combined_pat = re.compile(
        r"(?<![A-Za-z0-9\\])(" + "|".join(re.escape(t) for t in ordered_terms) + r")(?![A-Za-z0-9])"
    )

    out: list[str] = []
    for seg_idx, (is_protected, chunk) in enumerate(segments):
        if is_protected:
            out.append(chunk)
        else:
            def _repl(m: re.Match[str], _seg_idx: int = seg_idx) -> str:
                matched = m.group(1)
                if _seg_idx == 0 and m.start() == 0 and not _needs_protection_at_pos0(matched):
                    return matched
                return "{" + matched + "}"

            out.append(combined_pat.sub(_repl, chunk))
    return "".join(out)


def audit_bibtex(
    entries: list[BibEntry],
    manuscript: ParsedManuscript | None = None,
    extra_protected_terms: list[str] | None = None,
    target_name: str = "",
    disabled_rules: set[str] | list[str] | None = None,
) -> AuditReport:
    """Run BibTeX hygiene checks and optional bidirectional manuscript cross-checks."""
    findings: list[Finding] = []
    terms = tuple(dict.fromkeys(DEFAULT_PROTECTED_TERMS + tuple(extra_protected_terms or ())))
    disabled = set(disabled_rules or ())

    seen_keys: dict[str, BibEntry] = {}
    seen_dois: dict[str, BibEntry] = {}
    seen_titles: dict[str, BibEntry] = {}

    for entry in entries:
        # 1. Duplicate keys
        if entry.key in seen_keys:
            findings.append(
                Finding(
                    rule_id="BIB-001",
                    severity=Severity.P0,
                    category="Citation Hygiene",
                    message=f"Duplicate BibTeX key '{entry.key}' (first defined at line {seen_keys[entry.key].line_no}).",
                    file=entry.file,
                    line=entry.line_no,
                    excerpt=f"@{entry.entry_type}{{{entry.key}, ...}}",
                    suggestion="Merge or remove the duplicate entry so each citation key is unique.",
                )
            )
        else:
            seen_keys[entry.key] = entry

        # 2. Required fields (with BibLaTeX alias support: journal/journaltitle, year/date, school/institution)
        req_groups = REQUIRED_FIELDS.get(entry.entry_type, (("title",), ("year", "date")))
        missing = [
            "/".join(group)
            for group in req_groups
            if not any(entry.fields.get(fname, "").strip() for fname in group)
        ]
        if missing:
            findings.append(
                Finding(
                    rule_id="BIB-002",
                    severity=Severity.P1,
                    category="Citation Hygiene",
                    message=f"Entry '{entry.key}' (@{entry.entry_type}) is missing required field(s): {', '.join(missing)}.",
                    file=entry.file,
                    line=entry.line_no,
                    suggestion=f"Populate {', '.join(missing)} from the publisher record or CrossRef/DOI metadata.",
                )
            )

        # 3. DOI presence & format + duplicate DOI
        doi_raw = entry.fields.get("doi", "").strip()
        if doi_raw:
            norm_doi = _normalize_doi(doi_raw)
            if not DOI_PATTERN.match(norm_doi):
                findings.append(
                    Finding(
                        rule_id="BIB-003",
                        severity=Severity.P1,
                        category="Citation Hygiene",
                        message=f"Malformed DOI '{doi_raw}' in entry '{entry.key}'.",
                        file=entry.file,
                        line=entry.line_no,
                        suggestion="Use bare canonical DOI syntax such as '10.1038/s41586-020-2649-2' without spaces or trailing punctuation.",
                    )
                )
            elif norm_doi in seen_dois:
                findings.append(
                    Finding(
                        rule_id="BIB-004",
                        severity=Severity.P0,
                        category="Citation Hygiene",
                        message=f"Duplicate DOI '{norm_doi}' in '{entry.key}' (already used by '{seen_dois[norm_doi].key}' at line {seen_dois[norm_doi].line_no}).",
                        file=entry.file,
                        line=entry.line_no,
                        suggestion="Deduplicate the reference and unify all manuscript citations onto a single key.",
                    )
                )
            else:
                seen_dois[norm_doi] = entry
        elif entry.entry_type in ("article", "inproceedings"):
            findings.append(
                Finding(
                    rule_id="BIB-005",
                    severity=Severity.P2,
                    category="Citation Hygiene",
                    message=f"Journal/conference entry '{entry.key}' has no DOI field.",
                    file=entry.file,
                    line=entry.line_no,
                    suggestion="Add a verified DOI to enable automated verification and persistent linking.",
                )
            )

        # 4. Duplicate normalized title
        title = entry.fields.get("title", "").strip()
        if title:
            ntitle = _normalize_title(title)
            if len(ntitle) >= 18:
                if ntitle in seen_titles and seen_titles[ntitle].key != entry.key:
                    findings.append(
                        Finding(
                            rule_id="BIB-006",
                            severity=Severity.P1,
                            category="Citation Hygiene",
                            message=f"Possible duplicate title in '{entry.key}' matching '{seen_titles[ntitle].key}' (line {seen_titles[ntitle].line_no}).",
                            file=entry.file,
                            line=entry.line_no,
                            excerpt=title[:100],
                            suggestion="Verify whether one entry is a preprint/conference version of the other and merge.",
                        )
                    )
                else:
                    seen_titles[ntitle] = entry

            # 5. Unprotected acronyms / chemical formulas / proper nouns in English title
            unprotected = _find_unprotected_terms(title, terms)
            if unprotected:
                findings.append(
                    Finding(
                        rule_id="BIB-007",
                        severity=Severity.P2,
                        category="Citation Hygiene",
                        message=f"Entry '{entry.key}' title has unprotected case-sensitive term(s): {', '.join(unprotected[:6])}.",
                        file=entry.file,
                        line=entry.line_no,
                        excerpt=title[:120],
                        suggestion="Wrap acronyms, formulas, and proper nouns in braces (e.g., {MEMS}, {SiO2}) or run `paperrigor bib --fix`.",
                    )
                )

        # 6. Cyrillic / mixed-script lookalike residue in Latin author or title fields
        author = entry.fields.get("author", "")
        if re.search(r"[A-Za-z]", author + title):
            cyr_fields = [fn for fn, fv in (("author", author), ("title", title)) if re.search(r"[\u0400-\u04ff]", fv)]
            if cyr_fields:
                first_val = author if "author" in cyr_fields else title
                findings.append(
                    Finding(
                        rule_id="BIB-008",
                        severity=Severity.P1,
                        category="Citation Hygiene",
                        message=f"Entry '{entry.key}' {'/'.join(cyr_fields)} field contains Cyrillic characters mixed with Latin metadata.",
                        file=entry.file,
                        line=entry.line_no,
                        excerpt=first_val[:100],
                        suggestion="Transliterate author/title text consistently to Latin script to avoid LaTeX/BibLaTeX font errors.",
                    )
                )

        # 7. Page range hygiene (single dash instead of --)
        pages = entry.fields.get("pages", "").strip()
        if pages and re.match(r"^[A-Za-z]?\d+-[A-Za-z]?\d+$", pages):
            findings.append(
                Finding(
                    rule_id="BIB-009",
                    severity=Severity.P2,
                    category="Citation Hygiene",
                    message=f"Entry '{entry.key}' uses single hyphen in page range '{pages}'.",
                    file=entry.file,
                    line=entry.line_no,
                    suggestion=f"Use BibTeX en-dash syntax '{pages.replace('-', '--')}' (auto-fixable via `--fix`).",
                )
            )

        # 8. Year mismatch between key and year/date field
        year_raw = (entry.fields.get("year") or entry.fields.get("date") or "").strip()
        m_field_yr = re.match(r"^((?:19|20)\d{2})(?:\b|-|$)", year_raw)
        m_key_yr = re.search(r"(19|20)\d{2}", entry.key)
        if m_field_yr and m_key_yr:
            field_yr = m_field_yr.group(1)
            if m_key_yr.group(0) != field_yr:
                findings.append(
                    Finding(
                        rule_id="BIB-010",
                        severity=Severity.P2,
                        category="Citation Hygiene",
                        message=f"Citation key '{entry.key}' embeds year {m_key_yr.group(0)}, whereas field year/date={field_yr}.",
                        file=entry.file,
                        line=entry.line_no,
                        suggestion="Confirm online-first vs volume publication year and standardize across the manuscript.",
                    )
                )

        # 9. Preprint reminder (suppressed when a peer-reviewed non-preprint journal/booktitle is already present)
        published_venue = (
            entry.fields.get("journal")
            or entry.fields.get("journaltitle")
            or entry.fields.get("booktitle")
            or ""
        ).strip().lower()
        has_peer_reviewed_venue = bool(published_venue) and not any(
            p in published_venue or "preprint" in published_venue for p in _PREPRINT_SERVERS
        )
        venue_blob = " ".join(
            entry.fields.get(k, "")
            for k in ("journal", "journaltitle", "booktitle", "eprint", "archiveprefix", "url", "doi", "howpublished")
        ).lower()
        if not has_peer_reviewed_venue and any(p in venue_blob for p in _PREPRINT_SERVERS):
            findings.append(
                Finding(
                    rule_id="BIB-011",
                    severity=Severity.P2,
                    category="Citation Hygiene",
                    message=f"Entry '{entry.key}' points to a preprint server; verify if a peer-reviewed journal version exists.",
                    file=entry.file,
                    line=entry.line_no,
                    suggestion="Replace with the published journal record if available, or explicitly note preprint status.",
                )
            )

        # 10. Internal working notes left in note/annote/howpublished
        for nf in ("note", "annote", "howpublished"):
            nv = entry.fields.get(nf, "")
            if nv and INTERNAL_NOTE_RE.search(nv):
                findings.append(
                    Finding(
                        rule_id="BIB-012",
                        severity=Severity.P1,
                        category="Citation Hygiene",
                        message=f"Entry '{entry.key}' retains internal workflow label in '{nf}': {nv[:80]}",
                        file=entry.file,
                        line=entry.line_no,
                        suggestion="Strip internal reading/review status labels from .bib fields before submission.",
                    )
                )

    # Bidirectional cross-check with manuscript
    cited_keys: set[str] = set()
    if manuscript is not None:
        for occ in manuscript.citations:
            cited_keys.add(occ.key)
            if occ.key not in seen_keys:
                findings.append(
                    Finding(
                        rule_id="CIT-001",
                        severity=Severity.P0,
                        category="Citations & Cross-References",
                        message=f"Dangling citation key '{occ.key}' is not defined in the BibTeX file.",
                        file=occ.file,
                        line=occ.line_no,
                        excerpt=occ.raw,
                        suggestion=f"Add '@...{{{occ.key}, ...}}' to your .bib file or fix the typo in the manuscript.",
                    )
                )
        for key, entry in seen_keys.items():
            if key not in cited_keys:
                findings.append(
                    Finding(
                        rule_id="CIT-002",
                        severity=Severity.P2,
                        category="Citations & Cross-References",
                        message=f"Uncited (orphan) BibTeX entry '{key}' is never referenced in the manuscript.",
                        file=entry.file,
                        line=entry.line_no,
                        suggestion="Remove unused entries before final submission or cite where appropriate.",
                    )
                )

    all_bib_rules = [f"BIB-{i:03d}" for i in range(1, 13)]
    if manuscript is not None:
        all_bib_rules.extend(["CIT-001", "CIT-002"])
    executed_rules = [r for r in all_bib_rules if r not in disabled]

    if disabled:
        findings = [f for f in findings if f.rule_id not in disabled]

    return AuditReport(
        target=target_name or (entries[0].file if entries else "<bib>"),
        profile="bibtex",
        findings=findings,
        metrics={
            "bib_entries": len(entries),
            "unique_keys": len(seen_keys),
            "unique_dois": len(seen_dois),
            "cited_keys_in_manuscript": len(cited_keys) if manuscript is not None else None,
        },
        executed_rules=executed_rules,
    )


_SUBSTANTIVE_BIB_META_RE = re.compile(
    r"\\url\{|https?://|\bdoi\b|10\.\d{4,9}/|\barXiv\b|"
    r"\b(?:errat(?:um|a)|corrigend(?:um|a)|supplement\w*|retract\w*)\b",
    re.IGNORECASE,
)


def _clean_internal_note_field(value: str) -> tuple[str | None, str]:
    """Remove internal draft clauses while preserving substantive bibliographic metadata (URLs, errata).

    Returns (cleaned_value_or_None_to_delete, action_description).
    """
    # 1. Strip parenthetical or bracketed internal notes such as "(TODO: verify version)"
    cleaned = re.sub(
        r"\s*(?:\([^()]*\)|（[^（）]*）|\[[^\[\]]*\])",
        lambda m: "" if INTERNAL_NOTE_RE.search(m.group(0)) else m.group(0),
        value,
    ).strip()
    # If Step 1 already eliminated all internal-note markers, return verbatim without splitting URLs or \;
    if cleaned != value.strip() and cleaned and not INTERNAL_NOTE_RE.search(cleaned):
        return cleaned, "trimmed"
    # 2. Split semicolon-delimited clauses (ignoring LaTeX \; spacing) and drop internal-note segments
    parts = [seg.strip() for seg in re.split(r"(?<!\\)[;；]", cleaned) if seg.strip()]
    kept = [seg for seg in parts if not INTERNAL_NOTE_RE.search(seg)]
    rebuilt = "; ".join(kept).strip(" ,;.-")

    if rebuilt and not INTERNAL_NOTE_RE.search(rebuilt):
        return rebuilt, "trimmed"
    if _SUBSTANTIVE_BIB_META_RE.search(value):
        # Do not silently destroy a URL/DOI/erratum when it cannot be cleanly separated
        return value, "preserved_with_warning"
    return None, "deleted"


def format_and_fix_bibtex(
    entries: list[BibEntry],
    extra_protected_terms: list[str] | None = None,
    strip_internal_notes: bool = True,
    raw_text: str | None = None,
) -> tuple[str, list[str]]:
    """Return safely cleaned BibTeX text (preserving @string/@preamble/@comment and macro refs) and changelog."""
    terms = tuple(dict.fromkeys(DEFAULT_PROTECTED_TERMS + tuple(extra_protected_terms or ())))
    changes: list[str] = []
    rendered: list[str] = []

    if raw_text:
        rendered.extend(extract_bibtex_preamble_and_strings(raw_text))

    field_order = (
        "author",
        "title",
        "journal",
        "journaltitle",
        "booktitle",
        "year",
        "date",
        "month",
        "volume",
        "number",
        "pages",
        "publisher",
        "doi",
        "url",
    )

    for entry in entries:
        new_fields = dict(entry.fields)
        raw_fields = dict(entry.raw_fields)

        # Fix 1: Title case protection (skip raw # macro concatenations)
        if "title" in new_fields and "title" not in raw_fields:
            fixed_title = _protect_title_terms(new_fields["title"], terms)
            if fixed_title != new_fields["title"]:
                changes.append(f"[{entry.key}] Protected technical term capitalization in title.")
                new_fields["title"] = fixed_title

        # Fix 2: En-dash page range
        if "pages" in new_fields and "pages" not in raw_fields:
            p = new_fields["pages"].strip()
            if re.match(r"^[A-Za-z]?\d+-[A-Za-z]?\d+$", p):
                new_fields["pages"] = p.replace("-", "--")
                changes.append(f"[{entry.key}] Normalized page range '{p}' -> '{new_fields['pages']}'.")

        # Fix 3: Normalize DOI URL prefix to bare DOI
        if "doi" in new_fields and "doi" not in raw_fields:
            d = new_fields["doi"].strip()
            cleaned_doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", d, flags=re.IGNORECASE).strip()
            if cleaned_doi != d:
                changes.append(f"[{entry.key}] Stripped URL prefix from DOI '{d}' -> '{cleaned_doi}'.")
                new_fields["doi"] = cleaned_doi

        # Fix 4: Safe stripping of internal working notes (preserving URLs/errata when coexisting)
        if strip_internal_notes:
            for nf in ("note", "annote", "howpublished"):
                if nf in new_fields and INTERNAL_NOTE_RE.search(new_fields[nf]):
                    cleaned_val, action = _clean_internal_note_field(new_fields[nf])
                    if action == "deleted":
                        changes.append(f"[{entry.key}] Removed internal workflow tag from '{nf}'.")
                        del new_fields[nf]
                        raw_fields.pop(nf, None)
                    elif action == "trimmed" and cleaned_val is not None:
                        changes.append(f"[{entry.key}] Trimmed internal workflow clause from '{nf}' while preserving metadata.")
                        new_fields[nf] = cleaned_val
                        raw_fields.pop(nf, None)
                    else:
                        changes.append(f"[{entry.key}] Kept '{nf}' unchanged (contains URL/DOI alongside draft text; edit manually).")

        # Deterministic field order
        ordered_keys = [k for k in field_order if k in new_fields] + sorted(
            k for k in new_fields if k not in field_order
        )
        lines = [f"@{entry.entry_type}{{{entry.key},"]
        for idx, fk in enumerate(ordered_keys):
            comma = "," if idx < len(ordered_keys) - 1 else ""
            if fk in raw_fields:
                lines.append(f"  {fk:<10} = {raw_fields[fk]}{comma}")
            else:
                lines.append(f"  {fk:<10} = {{{new_fields[fk].strip()}}}{comma}")
        lines.append("}")
        rendered.append("\n".join(lines))

    return "\n\n".join(rendered) + ("\n" if rendered else ""), changes

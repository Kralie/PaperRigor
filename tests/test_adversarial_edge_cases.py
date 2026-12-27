"""Adversarial and robustness stress tests for parsers, BibTeX, evidence, rebuttal, and reporters."""

from __future__ import annotations

import pytest
from pathlib import Path

from paperrigor.bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_text
from paperrigor.config import load_config
from paperrigor.evidence import audit_evidence_ledger, parse_evidence_ledger_text
from paperrigor.parsers import parse_latex_text, parse_manuscript, parse_markdown_text
from paperrigor.rebuttal import audit_rebuttal, parse_reviewer_comments
from paperrigor.reporters import render_html
from paperrigor.rules import audit_manuscript


def test_empty_and_whitespace_inputs_never_crash() -> None:
    for fn in (parse_latex_text, parse_markdown_text):
        ms = fn("   \n\n\t  ")
        rep = audit_manuscript(ms, profile_name="general")
        assert rep.score == 100
        assert rep.findings == []

    assert parse_bibtex_text("") == []
    assert audit_bibtex([]).findings == []
    fixed, changes = format_and_fix_bibtex([])
    assert fixed == "" and changes == []
    assert audit_evidence_ledger(parse_evidence_ledger_text("")).findings == []


def test_unbalanced_braces_in_latex_and_bibtex_terminate_cleanly() -> None:
    broken_tex = r"""
\documentclass{article}
\title{Broken Title {unclosed
\begin{document}
\begin{figure}
\caption{Unclosed caption {nested {still open}
\end{figure}
\end{document}
"""
    ms = parse_latex_text(broken_tex, filename="broken.tex")
    rep = audit_manuscript(ms, profile_name="general")
    assert rep is not None

    broken_bib = r"""
@article{unclosed2024,
  author = {Doe, Jane},
  title = {Nested {{MEMS}} and {unclosed brace
  year = {2024}
"""
    entries = parse_bibtex_text(broken_bib, filename="broken.bib")
    assert len(entries) == 1
    rep_bib = audit_bibtex(entries)
    assert rep_bib is not None


def test_non_utf8_bytes_file_does_not_crash(tmp_path: Path) -> None:
    latin1_tex = tmp_path / "latin1.tex"
    latin1_tex.write_bytes(b"\\section{Results}\nTemperature was 25 \xb0C across n=5 runs.\n")
    ms = parse_manuscript(latin1_tex)
    rep = audit_manuscript(ms, profile_name="general")
    assert rep.metrics["lines_scanned"] == 2


def test_headerless_numbered_reviewer_comments_parsed() -> None:
    raw = "1. Please clarify the calibration uncertainty.\n2. Add a comparison table with baseline methods.\n"
    items = parse_reviewer_comments(raw)
    assert len(items) == 2
    assert items[0].comment_id.endswith(".1") and items[1].comment_id.endswith(".2")


def test_unknown_profile_raises_value_error() -> None:
    ms = parse_markdown_text("# Abstract\nShort text.\n")
    with pytest.raises(ValueError, match="Unknown profile"):
        audit_manuscript(ms, profile_name="nonexistent_journal")


def test_malformed_config_raises_value_error(tmp_path: Path) -> None:
    bad_toml = tmp_path / "paperrigor.toml"
    bad_toml.write_text("profile = [unterminated\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(bad_toml)


def test_html_report_escapes_img_onerror_payload() -> None:
    ms = parse_markdown_text('# Abstract\nThis revolutionary <img src=x onerror=alert(1)> sensor works [1].\n')
    rep = audit_manuscript(ms, profile_name="optica")
    html_out = render_html(rep)
    assert "<img src=x onerror=alert(1)>" not in html_out
    assert "&lt;img src=x onerror=alert(1)&gt;" in html_out


def test_rebuttal_skips_quoted_reviewer_words_for_tone() -> None:
    # A reviewer quoting an actual REB-003 trigger phrase inside a blockquote must NOT fire on the authors,
    # whereas the same phrase in the authors' response MUST fire REB-003.
    quoted_only = (
        "All line numbers refer to the clean revised manuscript.\n\n"
        "### R1.1\n"
        "> The reviewer wrote: This assumption is obviously wrong and you completely misunderstood the setup.\n\n"
        "**Response:** We thank the reviewer for pointing this out and have revised Section 2 (Lines 10-12).\n"
        "> \"We updated the boundary assumption.\"\n"
    )
    rep_quoted = audit_rebuttal(quoted_only)
    assert not any(f.rule_id == "REB-003" for f in rep_quoted.findings)

    defensive_author = (
        "All line numbers refer to the clean revised manuscript.\n\n"
        "### R1.1\n"
        "> Please clarify the boundary condition.\n\n"
        "**Response:** The reviewer completely misunderstood our setup and this comment is obviously wrong.\n"
        "> \"We updated the boundary assumption.\"\n"
    )
    rep_defensive = audit_rebuttal(defensive_author)
    assert any(f.rule_id == "REB-003" for f in rep_defensive.findings)

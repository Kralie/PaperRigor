"""Unit tests for BibTeX hygiene auditing, safe auto-fixing, and Claim-Evidence Provenance Ledger."""

from __future__ import annotations

from pathlib import Path

from paperrigor.bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_text
from paperrigor.evidence import (
    audit_evidence_ledger,
    load_evidence_ledger,
    parse_evidence_ledger_text,
    write_starter_ledger,
)


def test_bibtex_all_hygiene_checks_and_no_duplicate_terms() -> None:
    bib = r"""
@article{dupKey2021,
  author = {Иванов, Ivan and Smith, Alice},
  title = {Low-power MEMS sensors for CO2 detection},
  journal = {Sensors},
  year = {2022},
  pages = {10-20},
  doi = {not-a-valid-doi},
  note = {TODO verify volume}
}

@article{dupKey2021,
  author = {Smith, Alice},
  title = {Distinct short title},
  year = {2021},
  doi = {10.1000/same.doi.1}
}

@article{sameTitle2021,
  author = {Smith, Alice},
  title = {Low-power {MEMS} sensors for {CO2} detection},
  journal = {Sensors},
  year = {2021},
  doi = {10.1000/unique.doi.2}
}

@article{dupDoi2021,
  author = {Lee, Bob},
  title = {Another study on thermal microchannels},
  journal = {Microfluidics},
  year = {2021},
  doi = {https://doi.org/10.1000/same.doi.1}
}

@misc{pre2024,
  author = {Chen, Mei},
  title = {Transient modeling of microfluidic bridges},
  howpublished = {arXiv:2401.00001},
  year = {2024}
}
"""
    entries = parse_bibtex_text(bib, filename="test.bib")
    rep = audit_bibtex(entries, extra_protected_terms=["MEMS", "CO2"])
    ids = {f.rule_id for f in rep.findings}
    for expected in ("BIB-001", "BIB-002", "BIB-003", "BIB-004", "BIB-006", "BIB-007", "BIB-008", "BIB-009", "BIB-010", "BIB-011", "BIB-012"):
        assert expected in ids, f"Expected {expected}; got {sorted(ids)}"

    # Ensure protected term names are deduplicated in BIB-007 message
    bib007 = [f for f in rep.findings if f.rule_id == "BIB-007"]
    assert bib007 and bib007[0].message.count("MEMS") == 1


def test_bibtex_autofixer_is_idempotent_and_no_double_bracing() -> None:
    bib = r"""
@article{patel2021,
  author = {Patel, Priya},
  title = {Thin-film MEMS and {CMOS} flow sensors for CO2},
  journal = {J. Sensors},
  year = {2021},
  pages = {12-19},
  doi = {https://doi.org/10.1000/abc.1},
  note = {TODO remove note}
}
"""
    entries1 = parse_bibtex_text(bib)
    fixed1, changes1 = format_and_fix_bibtex(entries1, strip_internal_notes=True)
    assert "{MEMS}" in fixed1
    assert "{{CMOS}}" not in fixed1
    assert "{CO2}" in fixed1
    assert "12--19" in fixed1
    assert "doi        = {10.1000/abc.1}" in fixed1
    assert "TODO" not in fixed1
    assert len(changes1) >= 4

    # Running a second time must be a complete no-op
    entries2 = parse_bibtex_text(fixed1)
    fixed2, changes2 = format_and_fix_bibtex(entries2, strip_internal_notes=True)
    assert fixed2 == fixed1
    assert changes2 == []


def test_evidence_ledger_starter_and_provenance_rules(tmp_path: Path) -> None:
    starter = tmp_path / "evidence_ledger.csv"
    write_starter_ledger(starter)
    rows = load_evidence_ledger(starter)
    assert len(rows) == 3
    rep_clean = audit_evidence_ledger(rows, base_dir=None)
    assert rep_clean.findings == []

    bad_csv = """claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes
C1,Sec. 1,Sensor reached 1.2 ms,UNVERIFIED_DESIGN,sim/run1,DESIGN_DOC,25 C,VERIFIED,
C1,Fig. 2,Prior curve reaches 0.8 ms,LITERATURE,bib:missingKey,ABSTRACT_ONLY,,CONFLICT,
,Sec. 3,Missing ID row,BAD_TIER,,BAD_DEPTH,25 C,BAD_STATUS,
"""
    bad_rows = parse_evidence_ledger_text(bad_csv)
    bib_entries = parse_bibtex_text("@article{realKey, author={A}, title={T}, journal={J}, year={2022}}")
    rep_bad = audit_evidence_ledger(bad_rows, bib_entries=bib_entries)
    ids = {f.rule_id for f in rep_bad.findings}
    for rid in ("EVD-001", "EVD-002", "EVD-003", "EVD-004", "EVD-005", "EVD-006", "EVD-007"):
        assert rid in ids, f"Expected {rid}; got {sorted(ids)}"

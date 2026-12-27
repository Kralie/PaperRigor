"""Unit and integration tests for PaperRigor manuscript rules and journal profiles."""

from __future__ import annotations

from pathlib import Path

from paperrigor.bibtex import parse_bibtex_file
from paperrigor.config import CustomRuleConfig, PaperRigorConfig, load_config
from paperrigor.parsers import parse_latex_text, parse_manuscript, parse_markdown_text
from paperrigor.rules import audit_manuscript

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_clean_examples_have_zero_false_positives() -> None:
    en_dir = EXAMPLES / "en_thermal_sensor"
    en_ms = parse_manuscript(en_dir / "manuscript_clean.tex")
    en_bib = parse_bibtex_file(en_dir / "references_clean.bib")
    en_cfg = load_config(en_dir / "paperrigor.toml")
    en_rep = audit_manuscript(
        en_ms,
        profile_name="optica",
        config=en_cfg,
        bib_entries=en_bib,
        terminology_path=en_dir / "terminology.csv",
        ledger_path=en_dir / "evidence_ledger_clean.csv",
    )
    assert en_rep.findings == [], f"Unexpected findings on EN clean example: {en_rep.findings}"
    assert en_rep.score == 100

    zh_dir = EXAMPLES / "zh_battery_thesis"
    zh_ms = parse_manuscript(zh_dir / "thesis_excerpt_clean.md")
    zh_bib = parse_bibtex_file(zh_dir / "references.bib")
    zh_rep = audit_manuscript(
        zh_ms,
        profile_name="thesis",
        bib_entries=zh_bib,
        ledger_path=zh_dir / "evidence_ledger.csv",
    )
    assert zh_rep.findings == [], f"Unexpected findings on ZH clean example: {zh_rep.findings}"
    assert zh_rep.score == 100


def test_draft_en_example_catches_all_expected_rule_families() -> None:
    en_dir = EXAMPLES / "en_thermal_sensor"
    ms = parse_manuscript(en_dir / "manuscript_draft.tex")
    bib = parse_bibtex_file(en_dir / "references.bib")
    cfg = load_config(en_dir / "paperrigor.toml")
    rep = audit_manuscript(
        ms,
        profile_name="optica",
        config=cfg,
        bib_entries=bib,
        terminology_path=en_dir / "terminology.csv",
        ledger_path=en_dir / "evidence_ledger.csv",
    )
    found_ids = {f.rule_id for f in rep.findings}
    expected = {
        "ABS-001", "ABS-004", "INT-001", "INT-002",
        "CLM-001", "CLM-002", "CLM-004",
        "PRV-001", "PRV-002", "PRV-003",
        "FIG-001", "FIG-002", "FIG-003", "FIG-004",
        "CIT-001", "CIT-002", "CIT-003",
        "TRM-001",
        "BIB-005", "BIB-007", "BIB-009", "BIB-011", "BIB-012",
        "EVD-003", "EVD-004", "EVD-005", "EVD-006", "EVD-007",
    }
    missing = expected - found_ids
    assert not missing, f"Missed expected rules on EN draft: {sorted(missing)}"


def test_draft_zh_example_catches_bilingual_rules() -> None:
    zh_dir = EXAMPLES / "zh_battery_thesis"
    ms = parse_manuscript(zh_dir / "thesis_excerpt_draft.md")
    rep = audit_manuscript(ms, profile_name="thesis")
    found_ids = {f.rule_id for f in rep.findings}
    for rid in ("ABS-001", "CLM-001", "CLM-002", "PRV-001", "FIG-001", "FIG-002", "FIG-003", "FIG-004"):
        assert rid in found_ids, f"Expected {rid} on ZH draft; got {sorted(found_ids)}"


def test_prl_abstract_char_limit_enforced() -> None:
    long_abs = " ".join(["measurement"] * 120)
    tex = f"\\begin{{document}}\n\\begin{{abstract}}\n{long_abs}\n\\end{{abstract}}\n\\end{{document}}\n"
    ms = parse_latex_text(tex)
    rep = audit_manuscript(ms, profile_name="aps_prl")
    assert any(f.rule_id == "ABS-002" for f in rep.findings)


def test_custom_toml_regex_rule_and_disabled_rules() -> None:
    md = "# Abstract\nWe pretty much improved accuracy by 10%.\n"
    ms = parse_markdown_text(md)
    cfg = PaperRigorConfig(
        profile="general",
        disabled_rules=["CLM-002", "ABS-003"],
        custom_rules=[
            CustomRuleConfig(
                rule_id="LAB-99",
                severity="P1",
                category="Lab Policy",
                pattern=r"\bpretty much\b",
                message="Avoid informal phrase.",
            )
        ],
    )
    rep = audit_manuscript(ms, profile_name="general", config=cfg)
    rids = {f.rule_id for f in rep.findings}
    assert "LAB-99" in rids
    assert "CLM-002" not in rids
    assert "ABS-003" not in rids


def test_acronym_collision_detected_as_p0() -> None:
    md = (
        "# Introduction\n"
        "We evaluate Micro Thermal Flow Sensor (MTFS) hardware.\n"
        "Later we define Multi-Target Field Solver (MTFS) in the same chapter.\n"
    )
    ms = parse_markdown_text(md)
    rep = audit_manuscript(ms, profile_name="general")
    assert any(f.rule_id == "INT-002" and f.severity.value == "P0" for f in rep.findings)

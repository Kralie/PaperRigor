"""Regression tests for PaperRigor v0.1.1 release-candidate fixes."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import paperrigor
from paperrigor import config as cfg_mod
from paperrigor.cli import main
from paperrigor.config import CustomRuleConfig, PaperRigorConfig, _fallback_parse_toml, load_config
from paperrigor.models import AuditReport, Finding, Severity
from paperrigor.parsers import parse_markdown_text
from paperrigor.reporters import render_sarif
from paperrigor.rules import REGISTRY, audit_manuscript
from paperrigor.scaffold import init_workspace
from paperrigor.webapp import WORKBENCH_HTML

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_python310_toml_fallback_matches_tomllib_on_example_and_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulated Python 3.10 (tomllib=None) must match stdlib tomllib on inline comments & regex escapes."""
    example_toml = EXAMPLES / "en_thermal_sensor" / "paperrigor.toml"
    cfg_311 = load_config(example_toml)

    monkeypatch.setattr(cfg_mod, "tomllib", None)
    cfg_310 = load_config(example_toml)
    assert cfg_310 == cfg_311
    assert cfg_310.custom_rules[0].pattern == r"\bpretty much\b"

    # Also verify init-generated paperrigor.toml (has inline # comments + escaped regex)
    init_workspace(tmp_path, profile="optica")
    init_toml = tmp_path / "paperrigor.toml"
    cfg_init_310 = load_config(init_toml)
    assert cfg_init_310.profile == "optica"
    assert cfg_init_310.fail_on == "P0"
    assert cfg_init_310.bib_file == "references.bib"
    assert cfg_init_310.custom_rules[0].rule_id == "USR-001"

    # Verify custom rule actually matches under Python 3.10 parsed config
    ms = parse_markdown_text("# Abstract\nThe sensor shows very good stability at 25 C (2.1 mV/K).\n")
    report = audit_manuscript(ms, profile_name="optica", config=cfg_init_310)
    assert any(f.rule_id == "USR-001" for f in report.findings)


def test_python310_toml_fallback_multiline_arrays_literals_and_syntax_errors() -> None:
    toml_text = """
# Comment line
[paperrigor]
profile = "ieee" # trailing comment
fail_on = "P1"
disabled_rules = [
  "ABS-003", # inline comment inside array
  'CLM-003',
]

[[custom_rules]]
rule_id = "LAB-LIT"
severity = "P2"
pattern = '\\bfoo\\s+bar\\b'
message = "Avoid #1 colloquial phrasing \\"foo bar\\""
case_sensitive = true
"""
    parsed = _fallback_parse_toml(toml_text)
    assert parsed["paperrigor"]["profile"] == "ieee"
    assert parsed["paperrigor"]["disabled_rules"] == ["ABS-003", "CLM-003"]
    assert parsed["custom_rules"][0]["pattern"] == r"\bfoo\s+bar\b"
    assert parsed["custom_rules"][0]["message"] == 'Avoid #1 colloquial phrasing "foo bar"'
    assert parsed["custom_rules"][0]["case_sensitive"] is True

    for bad in (
        'profile = "unclosed\n',
        'disabled_rules = ["ABS-001"\n',
        "not_a_key_value_line\n",
        "[unclosed_section\n",
    ):
        with pytest.raises(ValueError):
            _fallback_parse_toml(bad)


def test_scaffold_templates_emit_valid_cli_commands_and_auto_load_bib(tmp_path: Path) -> None:
    init_workspace(tmp_path, profile="optica")
    toml_txt = (tmp_path / "paperrigor.toml").read_text(encoding="utf-8")
    ci_txt = (tmp_path / ".github" / "workflows" / "paperrigor.yml").read_text(encoding="utf-8")

    assert "paperrigor check manuscript.tex" in toml_txt
    assert "paperrigor audit" not in toml_txt
    assert "paperrigor check manuscript.tex" in ci_txt
    assert "--output paperrigor-results.sarif" in ci_txt
    assert "paperrigor audit" not in ci_txt
    assert "--out " not in ci_txt

    # Verify config-relative bib_file auto-loading even when manuscript sits in a subdirectory
    sub = tmp_path / "chapters"
    sub.mkdir()
    ms_file = sub / "paper.md"
    ms_file.write_text(
        "# Abstract\nWe measured 12.5 mV/K using our benchtop setup.\n\n"
        "# Introduction\nPrior studies remain limited [@missing_key].\n\n"
        "# Discussion\nLimitations include narrow humidity range. Data availability: https://doi.org/10.5281/zenodo.123456.\n",
        encoding="utf-8",
    )
    (tmp_path / "references.bib").write_text(
        "@article{existing2024,\n  author = {Doe, Alex},\n  title = {Benchtop Sensor},\n  journal = {Opt. Express},\n  year = {2024},\n  doi = {10.1364/OE.123456}\n}\n",
        encoding="utf-8",
    )

    out_json = tmp_path / "out.json"
    rc = main([
        "check",
        str(ms_file),
        "--config",
        str(tmp_path / "paperrigor.toml"),
        "--format",
        "json",
        "-o",
        str(out_json),
        "--fail-on",
        "P0",
    ])
    assert rc == 1  # CIT-001 dangling citation caught via auto-loaded config bib_file
    data = json.loads(out_json.read_text(encoding="utf-8"))
    rule_ids = {f["rule_id"] for f in data["findings"]}
    assert "CIT-001" in rule_ids


def test_cli_friendly_errors_without_tracebacks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 1. Directory passed where file is expected
    assert main(["check", str(tmp_path)]) == 2
    assert "directory" in capsys.readouterr().err.lower()

    assert main(["bib", str(tmp_path)]) == 2
    assert "directory" in capsys.readouterr().err.lower()

    assert main(["evidence", str(tmp_path)]) == 2
    assert "directory" in capsys.readouterr().err.lower()

    assert main(["rebuttal", "scaffold", str(tmp_path)]) == 2
    assert "directory" in capsys.readouterr().err.lower()

    # 2. Bare `rebuttal` without subcommand returns 2 cleanly (no AttributeError)
    assert main(["rebuttal"]) == 2
    assert "rebuttal scaffold" in capsys.readouterr().err

    # 3. Invalid custom regex in TOML returns 2 cleanly
    ms = tmp_path / "m.md"
    ms.write_text("# Abstract\nMeasured 10 mV.\n", encoding="utf-8")
    bad_regex_toml = tmp_path / "bad_regex.toml"
    bad_regex_toml.write_text(
        '[[custom_rules]]\nrule_id = "BAD-1"\npattern = "[unclosed"\nmessage = "broken"\n',
        encoding="utf-8",
    )
    assert main(["check", str(ms), "--config", str(bad_regex_toml)]) == 2
    assert "BAD-1" in capsys.readouterr().err

    # 4. Invalid fail_on in TOML fails upfront (stdout stays empty)
    bad_fail_toml = tmp_path / "bad_fail.toml"
    bad_fail_toml.write_text('profile = "general"\nfail_on = "P9"\n', encoding="utf-8")
    assert main(["check", str(ms), "--config", str(bad_fail_toml)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "P9" in captured.err

    # 5. Direct Python API bad regex raises descriptive ValueError
    bad_cfg = PaperRigorConfig(
        custom_rules=[CustomRuleConfig(rule_id="PY-BAD", pattern="(unclosed", message="x")]
    )
    with pytest.raises(ValueError, match="PY-BAD"):
        audit_manuscript(parse_markdown_text("# Abstract\n10 mV.\n"), config=bad_cfg)


def test_webapp_tab4_isolation_and_metadata_consistency() -> None:
    # Tab 4 uses dedicated reb-ms textarea rather than silently reading Tab 1 audit-ms
    assert 'id="reb-ms"' in WORKBENCH_HTML
    m = re.search(r"async function checkRebuttal\(\)\s*\{[\s\S]*?\n\}", WORKBENCH_HTML)
    assert m is not None
    assert "reb-ms" in m.group(0)
    assert "audit-ms" not in m.group(0)
    assert "Zero Telemetry" not in WORKBENCH_HTML
    assert re.findall(r'(?:src|href)\s*=\s*["\']https?://', WORKBENCH_HTML, re.IGNORECASE) == []

    # Version and FIG-004 metadata alignment
    assert tuple(int(x) for x in paperrigor.__version__.split(".")) >= (0, 2, 0)
    assert AuditReport().version == paperrigor.__version__
    fig004 = next(r for r in REGISTRY.list_rules() if r.rule_id == "FIG-004")
    assert fig004.default_severity == Severity.P0
    assert fig004.category == "Units & Dimensions"

    # SARIF normalizes backslashes in artifactLocation.uri
    rep = AuditReport(
        target=r"chapters\main.tex",
        findings=[
            Finding(
                rule_id="FIG-004",
                severity=Severity.P0,
                category="Units & Dimensions",
                message="Mismatch",
                file=r"chapters\sec1.tex",
                line=5,
            )
        ],
    )
    sarif = json.loads(render_sarif(rep))
    uri = sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == "chapters/sec1.tex"

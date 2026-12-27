"""Regression tests for PaperRigor v0.2.0 public release-candidate polish."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import paperrigor
from paperrigor.bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_file, parse_bibtex_text
from paperrigor.cli import main
from paperrigor.config import PaperRigorConfig, load_config
from paperrigor.evidence import load_evidence_ledger, parse_evidence_ledger_text
from paperrigor.parsers import (
    normalize_section_name,
    parse_latex_file,
    parse_latex_text,
    parse_manuscript,
    parse_markdown_text,
)
from paperrigor.rebuttal import audit_rebuttal, parse_reviewer_comments
from paperrigor.reporters import render_sarif
from paperrigor.rules import audit_manuscript, run_terminology_audit
from paperrigor.webapp import WORKBENCH_HTML, handle_api_request

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = REPO_ROOT / "examples"


def test_disabled_rules_applies_uniformly_across_bib_cit_trm_evd(tmp_path: Path) -> None:
    """disabled_rules in PaperRigorConfig must mute BIB-*, CIT-*, CIT-004, TRM-001, and EVD-* findings."""
    tex = r"""\documentclass{article}
\title{Thermal Calibration Study}
\begin{document}
\begin{abstract}
We measured a heat flow meter response of 12.5 mV/(m/s) across 10 runs.
\end{abstract}
\section{Introduction}
Prior studies remain limited \cite{missing_key}.
\section{Results}
\begin{figure}
\caption{Measured thermal calibration curves with solid circles (n=5, mean +/- SD) at 25 C.}
\label{fig:dup}
\label{fig:dup}
\end{figure}
See Fig.~\ref{fig:dup}. Limitations include narrow temperature range.
\section{Data Availability}
Data are archived at https://doi.org/10.5281/zenodo.123456.
\end{document}
"""
    bib = """@article{orphan2020,
  author = {Doe, Alex},
  title = {MEMS study},
  journal = {Opt. Express},
  year = {2020},
  pages = {10-20}
}
"""
    term_csv = tmp_path / "terminology.csv"
    term_csv.write_text("preferred_term,forbidden_aliases,note\nthermal flow sensor,heat flow meter,use canonical term\n", encoding="utf-8")
    ledger_csv = tmp_path / "ledger.csv"
    ledger_csv.write_text(
        "claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes\n"
        "C1,Sec 1,Unfabricated target,UNVERIFIED_DESIGN,sim/x.mph,DESIGN_DOC,Ideal,VERIFIED,\n",
        encoding="utf-8",
    )

    ms = parse_latex_text(tex, filename="paper.tex")
    entries = parse_bibtex_text(bib, filename="refs.bib")

    full_rep = audit_manuscript(
        ms,
        profile_name="optica",
        config=PaperRigorConfig(profile="optica"),
        bib_entries=entries,
        terminology_path=term_csv,
        ledger_path=ledger_csv,
    )
    full_ids = {f.rule_id for f in full_rep.findings}
    assert {"CIT-001", "CIT-002", "CIT-004", "BIB-005", "BIB-007", "BIB-009", "TRM-001", "EVD-003"}.issubset(full_ids)

    muted = ["CIT-001", "CIT-002", "CIT-004", "BIB-005", "BIB-007", "BIB-009", "TRM-001", "EVD-003"]
    muted_rep = audit_manuscript(
        ms,
        profile_name="optica",
        config=PaperRigorConfig(profile="optica", disabled_rules=muted),
        bib_entries=entries,
        terminology_path=term_csv,
        ledger_path=ledger_csv,
    )
    muted_ids = {f.rule_id for f in muted_rep.findings}
    for rid in muted:
        assert rid not in muted_ids

    # Also check direct audit_bibtex disabled_rules
    bib_rep = audit_bibtex(entries, manuscript=ms, disabled_rules=["BIB-005", "CIT-001", "CIT-002"])
    bib_ids = {f.rule_id for f in bib_rep.findings}
    assert not (bib_ids & {"BIB-005", "CIT-001", "CIT-002"})


def test_rules_cli_lists_cit004_and_no_unverified_refs_or_placeholder_urls(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["rules"]) == 0
    out = capsys.readouterr().out
    assert "CIT-004" in out

    # No placeholder github.com/your-org in SARIF output
    rep = audit_manuscript(parse_markdown_text("# Abstract\nMeasured 10 mV.\n"))
    sarif_str = render_sarif(rep)
    assert "your-org" not in sarif_str

    # No unverified Clayton et al. (2023) anywhere in src/paperrigor
    src_dir = REPO_ROOT / "src" / "paperrigor"
    for py_file in src_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "Clayton" not in text
        assert "your-org" not in text


def test_abstract_rules_latex_markup_stats_and_geographic_titles() -> None:
    # 1. ABS-002 counts words inside \textbf{} and \qty{}{}; ABS-003 accepts \% and statistical metrics
    tex_stats = r"""\documentclass{article}
\title{Urban Air Quality Monitoring in New York and New Zealand}
\begin{document}
\begin{abstract}
We \textbf{evaluate} an empirical calibration model across four stations (\qty{15}{m} elevation), achieving RMSE = 0.14 and p < 0.01 (n = 120) with a 12\% reduction in drift.
\end{abstract}
\section{Introduction}
However, prior studies lacked winter calibration.
\section{Discussion}
Limitations include coastal humidity extremes.
\section{Availability of Data and Materials}
Data are archived at https://doi.org/10.5281/zenodo.999999.
\end{document}
"""
    ms = parse_latex_text(tex_stats, filename="air.tex")
    rep = audit_manuscript(ms, profile_name="optica")
    rids = {f.rule_id for f in rep.findings}
    assert "ABS-003" not in rids  # recognized \qty, RMSE, p < 0.01, n=120, 12\%
    assert "ABS-004" not in rids  # "New York" and "New Zealand" are NOT novelty claims!
    assert "PRV-002" not in rids  # "Availability of Data and Materials" recognized

    # Real novelty wording in title is still flagged
    ms_novel = parse_latex_text(
        r"\title{A New Architecture for Sensor Calibration in New York}" "\n"
        r"\begin{abstract}We measured 10 mV using a benchtop rig.\end{abstract}",
        filename="novel.tex",
    )
    rep_novel = audit_manuscript(ms_novel, profile_name="optica")
    assert any(f.rule_id == "ABS-004" for f in rep_novel.findings)

    # ABS-002 must not undercount words wrapped in \textbf{}
    long_bold_words = " ".join(r"\textbf{word}" for _ in range(130))
    ms_long = parse_latex_text(
        rf"\title{{Calibration Study}}\begin{{abstract}}{long_bold_words} 10 mV measured.\end{{abstract}}",
        filename="long.tex",
    )
    rep_long = audit_manuscript(ms_long, profile_name="optica")
    assert any(f.rule_id == "ABS-002" for f in rep_long.findings)


def test_parser_section_summary_subfile_multiline_caption_math_and_bom(tmp_path: Path) -> None:
    # 1. "Summary of Thermal Results" must NOT be classified as "abstract"
    assert normalize_section_name("Summary of Thermal Results") != "abstract"
    assert normalize_section_name("Summary of Thermal Results") == "summary of thermal results"
    assert normalize_section_name("Executive Summary") == "abstract"
    assert normalize_section_name("Summary") == "abstract"

    # 2. \subfile{} recursion, inline text around \input{}, \abstract{} fallback, multi-line caption + \label
    child = tmp_path / "sec_results.tex"
    child.write_text(
        r"""\section{Results}
See Fig.~\ref{fig:multi}.
\begin{figure}
\caption{Measured thermal drift over 24 h
for Rev-A sensors (solid circles, mean $\pm$ SD, n = 5).
\label{fig:multi}}
\end{figure}
""",
        encoding="utf-8-sig",
    )
    main_tex = tmp_path / "main.tex"
    main_tex.write_text(
        r"""\documentclass{article}
\title{Multi-File Calibration Study}
\abstract{We measured a sensitivity of 42.5 mV/(m/s) across 5 sensors.}
\begin{document}
\section{Introduction}
Prior studies remain limited. Prefix text \subfile{sec_results} suffix text.
\end{document}
""",
        encoding="utf-8-sig",
    )
    ms = parse_latex_file(main_tex)
    assert "42.5 mV/(m/s)" in ms.abstract
    assert len(ms.included_files) == 2
    assert any("Prefix text" in sl.text for sl in ms.lines)
    assert any("suffix text" in sl.text for sl in ms.lines)
    assert len(ms.captions) == 1
    assert ms.captions[0].label == "fig:multi"

    # 3. Markdown single-line $$...$$ is marked in_math=True and UTF-8 BOM parses cleanly
    md_file = tmp_path / "bom.md"
    md_file.write_text(
        "---\ntitle: Thermal Study\n---\n\n# Abstract\nMeasured 12 mV.\n\n$$V_{oc} = 1.2\\text{ eV}$$\n",
        encoding="utf-8-sig",
    )
    ms_md = parse_manuscript(md_file)
    assert ms_md.title == "Thermal Study"
    math_lines = [sl for sl in ms_md.lines if "$$" in sl.raw_text]
    assert math_lines and math_lines[0].in_math is True


def test_bibtex_preserves_string_preamble_protects_pos0_and_strips_howpublished(tmp_path: Path) -> None:
    raw_bib = """@preamble{"\\newcommand{\\noopsort}[1]{}"}
@string{oe = "Optics Express"}

@article{chen2024,
  author = {Chen, Wei},
  title = {MEMS and CO2 sensing with Gaussian Bayesian filters},
  journal = {Optics Express},
  year = {2024},
  pages = {10-22},
  doi = {https://doi.org/10.1364/OE.2024.01},
  howpublished = {TODO draft notes remove before submit}
}
"""
    bib_file = tmp_path / "bom_refs.bib"
    bib_file.write_text(raw_bib, encoding="utf-8-sig")

    entries = parse_bibtex_file(bib_file)
    fixed, changes = format_and_fix_bibtex(entries, strip_internal_notes=True, raw_text=raw_bib)
    assert "@preamble{" in fixed
    assert "@string{oe =" in fixed
    # Index-0 acronym MEMS IS protected, CO2 IS protected
    assert "{MEMS}" in fixed
    assert "{CO2}" in fixed
    # howpublished internal note stripped
    assert "howpublished" not in fixed
    assert "10--22" in fixed
    assert "{10.1364/OE.2024.01}" in fixed
    assert "https://doi.org/" not in fixed

    # Index-0 Title-Case word ("Bayesian") is NOT needlessly wrapped, while mid-title "Gaussian" IS wrapped
    e2 = parse_bibtex_text(
        "@article{b2024, author={Li, A.}, title={Bayesian analysis of Gaussian noise}, journal={J. Stat.}, year={2024}, doi={10.1000/x}}"
    )
    fixed2, _ = format_and_fix_bibtex(e2)
    assert "{Bayesian analysis of {Gaussian} noise}" in fixed2


def test_evidence_ledger_rejects_missing_headers_and_semicolon_csv(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    semi = tmp_path / "eu_semi.csv"
    semi.write_text(
        "claim_id;section;claim_summary;evidence_tier;source_ref;reading_depth;condition_scope;verification_status;notes\n"
        "C1;Sec 1;Val;MEASURED;file:a.csv;PRIMARY_DATA;25 C;VERIFIED;\n",
        encoding="utf-8-sig",
    )
    with pytest.raises(ValueError, match="semicolon"):
        load_evidence_ledger(semi)

    assert main(["evidence", str(semi)]) == 2
    assert "semicolon" in capsys.readouterr().err.lower()

    wrong_hdr = "col_a,col_b\n1,2\n"
    with pytest.raises(ValueError, match="missing required column"):
        parse_evidence_ledger_text(wrong_hdr)


def test_rebuttal_expanded_zh_headers_multifile_bounds_and_clean_zh_example(tmp_path: Path) -> None:
    zh_comments = """审稿专家 1：
1、摘要中的样本量未给出。
（2）请补充实验误差棒说明。

评审专家 2：
1：图 2 坐标轴缺少单位。
"""
    parsed = parse_reviewer_comments(zh_comments)
    assert [c.comment_id for c in parsed] == ["R1.1", "R1.2", "R2.1"]

    # Multi-file LaTeX manuscript with 2 files of 40 lines each -> total 80 lines; citing Line 55 must NOT trigger REB-005
    sec = tmp_path / "sec.tex"
    sec.write_text("\n".join(f"Line content {i}." for i in range(40)) + "\n", encoding="utf-8")
    root_tex = tmp_path / "main.tex"
    root_tex.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        + "\n".join(f"Intro line {i}." for i in range(38))
        + "\n\\input{sec}\n\\end{document}\n",
        encoding="utf-8",
    )
    ms_multi = parse_latex_file(root_tex)
    assert len(ms_multi.lines) >= 75

    reb_txt = (
        "All line numbers refer to the clean manuscript.\n\n"
        "### R1.1\nWe clarified the sample size on Line 55.\n> Revised text quote.\n"
    )
    rep = audit_rebuttal(reb_txt, revised_manuscript=ms_multi)
    assert not any(f.rule_id == "REB-005" for f in rep.findings)

    # New fictional Chinese clean rebuttal passes cleanly (0 findings, 100/100)
    zh_dir = EXAMPLES / "zh_battery_thesis"
    rc = main([
        "rebuttal",
        "check",
        str(zh_dir / "rebuttal_clean_zh.md"),
        "--comments",
        str(zh_dir / "reviewer_comments_zh.txt"),
        "--manuscript",
        str(zh_dir / "thesis_excerpt_clean.md"),
        "--fail-on",
        "P2",
    ])
    assert rc == 0


def test_terminology_multiword_english_case_insensitive_with_boundaries(tmp_path: Path) -> None:
    term_csv = tmp_path / "terms.csv"
    term_csv.write_text(
        "preferred_term,forbidden_aliases,note\n"
        "thermal flow sensor,heat flow meter,canonical\n",
        encoding="utf-8-sig",
    )
    ms = parse_markdown_text(
        "# Results\nHeat flow meter measurements drifted, whereas overheat flow metered values did not.\n"
    )
    hits = run_terminology_audit(ms, term_csv)
    assert len(hits) == 1
    assert hits[0].rule_id == "TRM-001"


def test_webapp_v020_bilingual_file_loader_html_export_and_bib_string_preservation() -> None:
    assert 'id="local-file-picker"' in WORKBENCH_HTML
    assert "FileReader" in WORKBENCH_HTML
    assert "const I18N =" in WORKBENCH_HTML
    assert "downloadExport('html')" in WORKBENCH_HTML
    assert "copyTextarea('bib-fixed'" in WORKBENCH_HTML
    assert "downloadTextarea('reb-response'" in WORKBENCH_HTML
    assert "data-i18n=\"tabAudit\"" in WORKBENCH_HTML

    status, meta = handle_api_request("/api/meta", {})
    assert status == 200
    assert meta["version"] == paperrigor.__version__
    assert "zh_md" in meta["demos"]
    assert "zh_comments" in meta["demos"]

    st2, bib_res = handle_api_request(
        "/api/bib",
        {
            "bib": '@string{jm = "J. Micro."}\n@article{a2024, author={Li, A.}, title={MEMS study}, journal={J. Micro.}, year={2024}}',
            "strip_internal_notes": True,
        },
    )
    assert st2 == 200
    assert "@string{jm =" in bib_res["fixed_bib"]
    assert "{MEMS}" in bib_res["fixed_bib"]


def test_config_utf8_bom_loading(tmp_path: Path) -> None:
    cfg_path = tmp_path / "paperrigor.toml"
    cfg_path.write_text('[paperrigor]\nprofile = "thesis"\nfail_on = "P1"\n', encoding="utf-8-sig")
    cfg = load_config(cfg_path)
    assert cfg.profile == "thesis"
    assert cfg.fail_on == "P1"

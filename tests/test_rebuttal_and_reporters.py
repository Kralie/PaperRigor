"""Unit tests for rebuttal studio, reporters (including SARIF 2.1.0 & XSS), checklist, and workspace init."""

from __future__ import annotations

import json
from pathlib import Path

from paperrigor import __version__
from paperrigor.checklist import render_checklist_csv, render_checklist_markdown
from paperrigor.models import AuditReport, Finding, Severity
from paperrigor.parsers import parse_manuscript
from paperrigor.rebuttal import audit_rebuttal, parse_reviewer_comments, scaffold_response_letter
from paperrigor.reporters import render_html, render_json, render_markdown, render_sarif, render_text
from paperrigor.scaffold import init_workspace

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_rebuttal_parser_and_scaffold_bilingual() -> None:
    en_comments = (EXAMPLES / "en_thermal_sensor" / "reviewer_comments.txt").read_text(encoding="utf-8")
    parsed_en = parse_reviewer_comments(en_comments)
    assert [c.comment_id for c in parsed_en] == ["R1.1", "R1.2", "R2.1", "R2.2"]
    letter_en = scaffold_response_letter(parsed_en, lang="en")
    assert "### R1.1" in letter_en and "### R2.2" in letter_en

    zh_comments = (EXAMPLES / "zh_battery_thesis" / "reviewer_comments_zh.txt").read_text(encoding="utf-8")
    parsed_zh = parse_reviewer_comments(zh_comments)
    assert [c.comment_id for c in parsed_zh] == ["R1.1", "R1.2", "R2.1"]
    letter_zh = scaffold_response_letter(parsed_zh, lang="zh")
    assert "### R1.1" in letter_zh and "修订追踪版" in letter_zh


def test_rebuttal_audit_clean_vs_draft_and_inverted_lines() -> None:
    en_dir = EXAMPLES / "en_thermal_sensor"
    comments = (en_dir / "reviewer_comments.txt").read_text(encoding="utf-8")
    clean_resp = (en_dir / "rebuttal_clean.md").read_text(encoding="utf-8")
    draft_resp = (en_dir / "rebuttal_draft.md").read_text(encoding="utf-8")
    ms = parse_manuscript(en_dir / "manuscript_clean.tex")

    rep_clean = audit_rebuttal(clean_resp, comments_text=comments, revised_manuscript=ms)
    assert rep_clean.findings == []

    rep_draft = audit_rebuttal(draft_resp, comments_text=comments, revised_manuscript=ms)
    ids = {f.rule_id for f in rep_draft.findings}
    for rid in ("REB-001", "REB-002", "REB-003", "REB-004", "REB-005", "REB-006"):
        assert rid in ids, f"Expected {rid}; got {sorted(ids)}"

    inverted = "All line numbers refer to the tracked-changes manuscript.\nUpdated Lines 30-12.\n"
    rep_inv = audit_rebuttal(inverted, revised_manuscript=ms)
    assert any(f.rule_id == "REB-005" and "Inverted" in f.message for f in rep_inv.findings)


def test_reporters_sarif_and_html_xss_escaping() -> None:
    report = AuditReport(
        target="demo.tex",
        profile="optica",
        findings=[
            Finding(
                rule_id="CLM-001",
                severity=Severity.P0,
                category="Claim-Evidence Rigor",
                message="Test finding with <script>alert(1)</script>",
                file="demo.tex",
                line=12,
                excerpt="<b>unsafe</b> <script>evil()</script>",
                suggestion="Rewrite safely.",
            )
        ],
    )
    txt = render_text(report)
    assert f"PaperRigor v{__version__}" in txt and "CLM-001" in txt

    md = render_markdown(report)
    assert "| **P0** | `CLM-001` |" in md

    js = json.loads(render_json(report))
    assert js["readiness_score"] == 85
    assert js["summary"]["P0"] == 1

    html_out = render_html(report)
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out

    sarif = json.loads(render_sarif(report))
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "PaperRigor"
    assert run["results"][0]["ruleId"] == "CLM-001"
    assert run["results"][0]["level"] == "error"
    assert run["results"][0]["locations"][0]["physicalLocation"]["region"]["startLine"] == 12


def test_checklist_and_init_workspace(tmp_path: Path) -> None:
    md_en = render_checklist_markdown("optica", report=None, lang="en")
    md_zh = render_checklist_markdown("thesis", report=None, lang="zh")
    csv_out = render_checklist_csv("ieee", report=None)
    assert "CK-01" in md_en and "CK-14" in md_en
    assert "CK-01" in md_zh
    assert "item_id,severity,stage" in csv_out

    created = init_workspace(tmp_path / "ws", profile="optica")
    assert len(created) >= 4
    assert (tmp_path / "ws" / "paperrigor.toml").is_file()
    assert (tmp_path / "ws" / "evidence_ledger.csv").is_file()
    assert (tmp_path / "ws" / ".github" / "workflows" / "paperrigor.yml").is_file()
    # Second run without --force preserves existing files
    assert init_workspace(tmp_path / "ws", profile="optica", force=False) == []

"""Comprehensive v0.9.0 tests for graduate-student natural workflows (.docx, .pdf, synthesis, diff, advisor comments, CLI, MCP, Webapp)."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

import pytest

from paperrigor.bibtex import parse_bibtex_file
from paperrigor.cli import main as cli_main
from paperrigor.diff_engine import compare_manuscripts, render_diff_text
from paperrigor.docx_parser import (
    MAX_DOCX_BYTES,
    extract_docx_comments,
    parse_docx_bytes,
    parse_docx_file,
)
from paperrigor.mcp_server import handle_mcp_request
from paperrigor.parsers import parse_manuscript, parse_markdown_text
from paperrigor.pdf_extract import (
    MAX_PDF_BYTES,
    extract_pdf_bytes,
    extract_pdf_file,
    extract_pdf_reading_cards,
)
from paperrigor.reading import audit_citation_epistemic_alignment, load_reading_cards
from paperrigor.rebuttal import (
    audit_rebuttal,
    parse_docx_advisor_comments,
    scaffold_response_letter,
)
from paperrigor.rules import audit_manuscript
from paperrigor.synthesis import synthesize_reading_cards
from paperrigor.webapp import WORKBENCH_HTML, handle_api_request


REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = REPO_ROOT / "examples" / "grad_workflow_demo"


# ---------------------------------------------------------------------------
# 1. Pure-stdlib OOXML .docx parser (headings, Track Changes, Zotero CSL, comments, security)
# ---------------------------------------------------------------------------


def test_docx_parser_extracts_headings_track_changes_zotero_csl_and_advisor_comments() -> None:
    v2_path = DEMO_DIR / "draft_v2_revised.docx"
    ms = parse_docx_file(v2_path)
    comments, meta = extract_docx_comments(v2_path)

    assert ms.format == "docx"
    assert meta["sections"] >= 4
    assert meta["tables"] == 1
    assert meta["tracked_insertions"] == 1
    assert meta["tracked_deletions"] == 1
    assert meta["zotero_csl_citations"] == 2
    assert meta["comments_count"] == 3

    # Track Changes: w:ins ("n = 15") kept, w:del ("n = 18") excluded from Abstract
    abstract_sec = next(s for s in ms.sections if "abstract" in s.title.lower())
    assert "n = 15" in abstract_sec.text
    assert "n = 18" not in abstract_sec.text

    # Zotero CSL citation fields extracted into ms.citations
    cite_keys = {c.key for c in ms.citations}
    assert "chen2024" in cite_keys
    assert "patel2025" in cite_keys

    # Advisor margin comments extracted with author, section, paragraph_no, anchor_text
    assert len(comments) == 3
    assert comments[0].comment_id == "R1.1"
    assert comments[0].author == "Prof. Wang"
    assert comments[0].section.lower() == "abstract"
    assert "44.1 +/- 0.7" in comments[0].anchor_text
    assert "n = 15" in comments[0].text
    assert comments[1].section.lower() == "introduction"
    assert "conclusively proved" in comments[1].anchor_text


def test_docx_parser_security_guards_reject_doctype_bad_zip_and_oversize() -> None:
    # 1. Invalid zip
    with pytest.raises(ValueError, match="valid .docx"):
        parse_docx_bytes(b"not a zip file")

    # 2. Oversized file
    with pytest.raises(ValueError, match="exceeds"):
        parse_docx_bytes(b"x" * (MAX_DOCX_BYTES + 1))

    # 3. DOCTYPE / ENTITY injection in word/document.xml
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>',
        )
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        parse_docx_bytes(buf.getvalue())


def test_docx_parser_handles_chinese_heading_styles_and_pandoc_citations() -> None:
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{W}"><w:body>'
        f'<w:p><w:pPr><w:pStyle w:val="标题 1"/></w:pPr><w:r><w:t>摘要</w:t></w:r></w:p>'
        f'<w:p><w:r><w:t>实验测得 n = 12 组样品 [@chen2024]。</w:t></w:r></w:p>'
        f'</w:body></w:document>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
    ms, comments, meta = parse_docx_bytes(buf.getvalue(), filename="thesis_zh.docx")
    assert len(ms.sections) == 1
    assert ms.sections[0].title == "摘要"
    assert [c.key for c in ms.citations] == ["chen2024"]
    assert comments == []
    assert meta["comments_count"] == 0


# ---------------------------------------------------------------------------
# 2. Pure-stdlib & optional pypdf local PDF extraction + page-anchored ReadingCards
# ---------------------------------------------------------------------------


def test_pdf_extract_stdlib_and_auto_preserve_page_numbers() -> None:
    pdf_path = DEMO_DIR / "papers" / "chen2024_hydrogel.pdf"

    # Pure-stdlib backend (prefer_stdlib=True)
    doc_std = extract_pdf_file(pdf_path, prefer_stdlib=True)
    assert doc_std.backend == "stdlib"
    assert doc_std.total_pages == 3
    assert doc_std.extraction_quality == "good"
    assert "n = 18" in doc_std.pages[0].text
    assert "42.5 +/- 0.8" in doc_std.pages[1].text
    assert "dry nitrogen" in doc_std.pages[2].text.lower()

    cards_std = extract_pdf_reading_cards(doc_std, citekey="chen2024")
    assert len(cards_std) >= 3
    assert all(c.citekey == "chen2024" for c in cards_std)
    assert all(c.page.startswith("p. ") for c in cards_std)
    pages_seen = {c.page for c in cards_std}
    assert "p. 1" in pages_seen and "p. 2" in pages_seen

    # Auto backend (uses pypdf if installed, else stdlib)
    doc_auto = extract_pdf_file(pdf_path, prefer_stdlib=False)
    assert doc_auto.total_pages == 3
    assert doc_auto.extraction_quality == "good"
    assert "42.5" in doc_auto.pages[1].text


def test_pdf_extract_graceful_degradation_for_encrypted_empty_and_oversize() -> None:
    # Oversize rejected
    with pytest.raises(ValueError, match="exceeds"):
        extract_pdf_bytes(b"%PDF-1.4\n" + b"0" * (MAX_PDF_BYTES + 1))

    # Not a PDF rejected
    with pytest.raises(ValueError, match="valid PDF"):
        extract_pdf_bytes(b"hello world plain text")

    # Encrypted marker degrades gracefully with diagnostic warning
    enc = extract_pdf_bytes(b"%PDF-1.4\n1 0 obj << /Encrypt 2 0 R >> endobj\n%%EOF", prefer_stdlib=True)
    assert enc.extraction_quality == "encrypted"
    assert enc.warnings

    # Scanned / empty-text PDF degrades to scanned_or_unsupported/low_yield with actionable hint
    blank_pdf = (
        b"%PDF-1.4\n1 0 obj << /Type /Page /Contents 2 0 R >> endobj\n"
        b"2 0 obj << /Length 2 >>\nstream\n  \nendstream\nendobj\n%%EOF"
    )
    scanned = extract_pdf_bytes(blank_pdf, prefer_stdlib=True)
    assert scanned.extraction_quality in {"scanned_or_unsupported", "low_yield", "empty"}
    assert scanned.warnings


# ---------------------------------------------------------------------------
# 3. Multi-paper Synthesis Matrix, Outline & CIT-005 downstream integration
# ---------------------------------------------------------------------------


def test_multi_paper_synthesis_from_pdfs_and_zotero_notes_feeds_cit005() -> None:
    pdf_cards = load_reading_cards(DEMO_DIR / "papers")
    assert len(pdf_cards) >= 4
    bib_entries = parse_bibtex_file(DEMO_DIR / "references.bib")

    # Also test Zotero notes folder
    note_cards = load_reading_cards(DEMO_DIR / "zotero_notes")
    assert len(note_cards) == 2

    syn = synthesize_reading_cards(note_cards, bib_entries=bib_entries, lang="en")
    assert syn["paper_count"] == 2
    assert syn["summary"]["paper_count"] == 2
    assert syn["card_count"] == 2
    assert "chen2024" in syn["matrix_markdown"]
    assert "patel2025" in syn["matrix_markdown"]
    assert "p. 1" in syn["outline_markdown"]
    assert "citekey,max_strength,source_quote_or_note" in syn["citation_strength_csv"]

    # Feed generated Zotero cards into CIT-005 check on draft_v2_revised.docx vs draft_v2_clean.docx
    ms_rev = parse_manuscript(DEMO_DIR / "draft_v2_revised.docx")
    ms_clean = parse_manuscript(DEMO_DIR / "draft_v2_clean.docx")

    # Revised draft has CON-001 (n=15 in Abstract vs n=18 in Methods) AND CIT-005 (chen2024 upgraded)
    rep_rev = audit_manuscript(ms_rev, bib_entries=bib_entries, focus="ai_risks")
    cit_rev = audit_citation_epistemic_alignment(ms_rev, note_cards)
    rule_ids_rev = {f.rule_id for f in rep_rev.findings} | {f.rule_id for f in cit_rev}
    assert "CON-001" in rule_ids_rev
    assert "CIT-005" in rule_ids_rev

    # Clean draft has 0 high-risk drift or citation inflation findings
    rep_clean = audit_manuscript(ms_clean, bib_entries=bib_entries, focus="ai_risks")
    cit_clean = audit_citation_epistemic_alignment(ms_clean, note_cards)
    assert "CON-001" not in {f.rule_id for f in rep_clean.findings}
    assert cit_clean == []


# ---------------------------------------------------------------------------
# 4. Cross-version Draft Comparison (v1 -> v2) including cross-format
# ---------------------------------------------------------------------------


def test_draft_diff_detects_numeric_citation_and_tone_upgrade_across_docx_and_md() -> None:
    v1 = parse_manuscript(DEMO_DIR / "draft_v1.docx")
    v2 = parse_manuscript(DEMO_DIR / "draft_v2_revised.docx")

    diff = compare_manuscripts(v1, v2, old_label="draft_v1.docx", new_label="draft_v2_revised.docx", lang="en")
    s = diff["summary"]
    assert s["numbers_changed"] >= 2
    assert s["citations_added"] == 1
    assert diff["citations"]["added"] == ["patel2025"]
    assert s["citation_tone_upgrades"] == 1
    upgrades = [t for t in diff["citations"]["tone_shifts"] if t["direction"] == "upgraded"]
    assert upgrades[0]["citekey"] == "chen2024"
    assert "Summary of Manuscript Revisions" in diff["advisor_summary_markdown"]
    assert "n = 15" in diff["advisor_summary_markdown"] or "44.1" in diff["advisor_summary_markdown"]

    txt = render_diff_text(diff)
    assert "PaperRigor Draft Diff" in txt

    # Cross-format comparison: Markdown v1 vs Word v2, ZH summary
    v1_md = parse_markdown_text(
        "# Abstract\nWe evaluated n = 18 sensors (42.5 +/- 0.8 mV, p = 0.024).\n"
        "# Introduction\nPrior studies suggest lower drift [@chen2024].\n",
        filename="draft_v1.md",
    )
    diff_zh = compare_manuscripts(v1_md, v2, lang="zh")
    assert diff_zh["summary"]["citation_tone_upgrades"] == 1
    assert "草稿版本修改说明" in diff_zh["advisor_summary_markdown"]

    # Self-diff produces zero changes
    same = compare_manuscripts(v1, v1)
    assert same["summary"]["numbers_changed"] == 0
    assert same["summary"]["citations_added"] == 0
    assert same["summary"]["citation_tone_upgrades"] == 0


# ---------------------------------------------------------------------------
# 5. Word Advisor Margin Comments -> Rebuttal Scaffold & Coverage Audit
# ---------------------------------------------------------------------------


def test_word_advisor_comments_rebuttal_scaffold_and_audit() -> None:
    docx_path = DEMO_DIR / "draft_v2_revised.docx"
    adv_comments, raw_docx_comments, meta = parse_docx_advisor_comments(docx_path)
    assert len(adv_comments) == 3
    assert len(raw_docx_comments) == 3
    assert meta["comments_count"] == 3
    assert [c.comment_id for c in adv_comments] == ["R1.1", "R1.2", "R1.3"]

    letter = scaffold_response_letter(adv_comments, lang="en")
    assert "### R1.1" in letter and "### R1.2" in letter and "### R1.3" in letter
    assert "Prof. Wang" in letter

    # Unedited template flags REB-002 (unresolved TODO placeholders)
    rep_todo = audit_rebuttal(letter, expected_comments=adv_comments)
    assert any(f.rule_id == "REB-002" for f in rep_todo.findings)

    # Partial response missing R1.3 flags REB-004
    partial = (
        "# Response to Advisor\n\n"
        "All line numbers refer to the tracked-changes manuscript.\n\n"
        "### R1.1\n> Comment quote\n**Response:** Thank you. We reconciled n = 15 in Methods.\n"
        "**Revised Text:**\n> \"We fabricated and tested n = 15 sensing elements after excluding three cracked dies.\"\n\n"
        "### R1.2\n> Comment quote\n**Response:** We revised the wording to 'suggests' under dry nitrogen.\n"
        "**Revised Text:**\n> \"Prior hydrogel studies suggest reduced drift under dry nitrogen (Chen & Zhao, 2024).\"\n\n"
    )
    rep_partial = audit_rebuttal(partial, expected_comments=adv_comments)
    assert any(f.rule_id == "REB-004" and "R1.3" in f.message for f in rep_partial.findings)

    # Complete collegial response passes with 0 findings
    complete = (
        partial
        + "### R1.3\n> Comment quote\n**Response:** Thank you for catching this. We added the 3-die exclusion criterion "
        "in Methods and reported mean +/- SD explicitly in Results.\n"
        "**Revised Text:**\n> \"Three dies were excluded prior to testing due to substrate cracking, leaving n = 15 valid elements (44.1 +/- 0.7 mV/kPa).\"\n"
    )
    rep_ok = audit_rebuttal(complete, expected_comments=adv_comments)
    assert rep_ok.findings == []


# ---------------------------------------------------------------------------
# 6. CLI End-to-End (read synthesize, check .docx, diff, rebuttal .docx)
# ---------------------------------------------------------------------------


def test_cli_v090_grad_workflow_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 1. paperrigor read synthesize
    outline_out = tmp_path / "outline.md"
    strength_out = tmp_path / "citation_strength.csv"
    rc = cli_main([
        "read", "synthesize",
        str(DEMO_DIR / "papers" / "chen2024_hydrogel.pdf"),
        str(DEMO_DIR / "papers" / "patel2025_sensor.pdf"),
        "--bib", str(DEMO_DIR / "references.bib"),
        "--output", str(outline_out),
        "--strength-out", str(strength_out),
    ])
    assert rc == 0
    assert outline_out.is_file()
    assert strength_out.is_file()
    assert "Literature Synthesis Matrix" in outline_out.read_text(encoding="utf-8")
    capsys.readouterr()

    # 2. paperrigor check draft_v2_revised.docx --format json
    rc2 = cli_main([
        "check",
        str(DEMO_DIR / "draft_v2_revised.docx"),
        "--bib", str(DEMO_DIR / "references.bib"),
        "--reading-notes", str(DEMO_DIR / "zotero_notes"),
        "--focus", "ai_risks",
        "--format", "json",
    ])
    out2 = json.loads(capsys.readouterr().out)
    assert rc2 == 1  # P0 found (CON-001 / CIT-005)
    rule_ids = {f["rule_id"] for f in out2["findings"]}
    assert "CON-001" in rule_ids
    assert "CIT-005" in rule_ids

    # 3. paperrigor diff draft_v1.docx draft_v2_revised.docx --format json --output
    diff_md = tmp_path / "advisor_summary.md"
    rc3 = cli_main([
        "diff",
        str(DEMO_DIR / "draft_v1.docx"),
        str(DEMO_DIR / "draft_v2_revised.docx"),
        "--output", str(diff_md),
        "--format", "markdown",
    ])
    assert rc3 == 0
    assert diff_md.is_file()
    assert "Summary of Manuscript Revisions" in diff_md.read_text(encoding="utf-8")
    capsys.readouterr()

    rc3j = cli_main([
        "diff",
        str(DEMO_DIR / "draft_v1.docx"),
        str(DEMO_DIR / "draft_v2_revised.docx"),
        "--format", "json",
    ])
    out3 = json.loads(capsys.readouterr().out)
    assert rc3j == 0
    assert out3["summary"]["citation_tone_upgrades"] == 1

    # 4. paperrigor rebuttal scaffold draft_v2_revised.docx
    reb_md = tmp_path / "advisor_reply.md"
    rc4 = cli_main([
        "rebuttal", "scaffold",
        str(DEMO_DIR / "draft_v2_revised.docx"),
        "--output", str(reb_md),
    ])
    assert rc4 == 0
    assert "R1.1" in reb_md.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 7. MCP Server (20 tools) & Local Webapp APIs
# ---------------------------------------------------------------------------


def test_mcp_v090_new_tools_and_docx_support(tmp_path: Path) -> None:
    outline_path = tmp_path / "mcp_outline.md"
    strength_path = tmp_path / "mcp_strength.csv"
    # synthesize_reading_notes
    r1 = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 10,
        "method": "tools/call",
        "params": {
            "name": "synthesize_reading_notes",
            "arguments": {
                "notes_paths": [str(DEMO_DIR / "zotero_notes")],
                "bib_path": str(DEMO_DIR / "references.bib"),
                "output_outline_path": str(outline_path),
                "output_strength_path": str(strength_path),
            },
        },
    })
    assert r1 is not None and not r1["result"]["isError"]
    sc1 = r1["result"]["structuredContent"]
    assert sc1["paper_count"] == 2
    assert outline_path.is_file()
    assert strength_path.is_file()

    # compare_manuscript_drafts
    r2 = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 11,
        "method": "tools/call",
        "params": {
            "name": "compare_manuscript_drafts",
            "arguments": {
                "old_path": str(DEMO_DIR / "draft_v1.docx"),
                "new_path": str(DEMO_DIR / "draft_v2_revised.docx"),
            },
        },
    })
    assert r2 is not None and not r2["result"]["isError"]
    sc2 = r2["result"]["structuredContent"]
    assert sc2["summary"]["citation_tone_upgrades"] == 1
    assert "patel2025" in sc2["citations"]["added"]

    # rebuttal_studio scaffold directly from commented .docx
    r3 = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 12,
        "method": "tools/call",
        "params": {
            "name": "rebuttal_studio",
            "arguments": {
                "action": "scaffold",
                "comments_path": str(DEMO_DIR / "draft_v2_revised.docx"),
            },
        },
    })
    assert r3 is not None and not r3["result"]["isError"]
    sc3 = r3["result"]["structuredContent"]
    assert sc3["comments_parsed"] == 3
    assert sc3["comment_ids"] == ["R1.1", "R1.2", "R1.3"]
    assert "R1.1" in sc3["template_markdown"]


def test_webapp_v090_four_step_apis_and_zero_external_assets() -> None:
    # Verify 4-step workbench HTML structure and zero external CDN/URLs
    for step_id in ('id="tab-read"', 'id="tab-draft"', 'id="tab-diff"', 'id="tab-reply"'):
        assert step_id in WORKBENCH_HTML
    assert "http://" not in WORKBENCH_HTML and "https://" not in WORKBENCH_HTML

    # 1. /api/read/pdf
    pdf_b64 = base64.b64encode((DEMO_DIR / "papers" / "chen2024_hydrogel.pdf").read_bytes()).decode("ascii")
    st1, d1 = handle_api_request("/api/read/pdf", {"pdf_b64": pdf_b64, "filename": "chen2024_hydrogel.pdf", "citekey": "chen2024"})
    assert st1 == 200
    assert d1["pdf_diagnostics"]["total_pages"] == 3
    assert d1["card_count"] >= 3

    # 2. /api/read/synthesize (mixed PDF + Zotero note)
    note_txt = (DEMO_DIR / "zotero_notes" / "patel2025_notes.md").read_text(encoding="utf-8")
    bib_txt = (DEMO_DIR / "references.bib").read_text(encoding="utf-8")
    st2, d2 = handle_api_request(
        "/api/read/synthesize",
        {
            "items": [
                {"kind": "pdf", "filename": "chen2024_hydrogel.pdf", "content_b64": pdf_b64, "citekey": "chen2024"},
                {"kind": "md", "filename": "patel2025_notes.md", "text": note_txt},
            ],
            "bib": bib_txt,
        },
    )
    assert st2 == 200
    assert d2["paper_count"] == 2
    assert "citation_strength_csv" in d2

    # 3. /api/audit with base64 .docx + citation_strength_csv from step 1
    v2_b64 = base64.b64encode((DEMO_DIR / "draft_v2_revised.docx").read_bytes()).decode("ascii")
    st3, d3 = handle_api_request(
        "/api/audit",
        {
            "manuscript_docx_b64": v2_b64,
            "manuscript_filename": "draft_v2_revised.docx",
            "bib": bib_txt,
            "reading_notes": d2["citation_strength_csv"],
            "focus": "ai_risks",
        },
    )
    assert st3 == 200
    assert d3["docx_meta"]["comments_count"] == 3
    assert d3["audit_sheet"]["total_items"] >= 4
    rids = {f["rule_id"] for f in d3["report"]["findings"]}
    assert "CON-001" in rids and "CIT-005" in rids

    # 4. /api/diff with v1 .docx and v2 .docx
    v1_b64 = base64.b64encode((DEMO_DIR / "draft_v1.docx").read_bytes()).decode("ascii")
    st4, d4 = handle_api_request(
        "/api/diff",
        {
            "old_docx_b64": v1_b64,
            "old_filename": "draft_v1.docx",
            "new_docx_b64": v2_b64,
            "new_filename": "draft_v2_revised.docx",
        },
    )
    assert st4 == 200
    assert d4["summary"]["citation_tone_upgrades"] == 1
    assert "Summary of Manuscript Revisions" in d4["advisor_summary_markdown"]

    # 5. /api/rebuttal/scaffold and /api/rebuttal/check with commented .docx
    st5, d5 = handle_api_request(
        "/api/rebuttal/scaffold",
        {"comments_docx_b64": v2_b64, "comments_filename": "draft_v2_revised.docx", "lang": "en"},
    )
    assert st5 == 200
    assert d5["comment_count"] == 3
    assert len(d5["docx_comments"]) == 3

    st6, d6 = handle_api_request(
        "/api/rebuttal/check",
        {
            "comments_docx_b64": v2_b64,
            "comments_filename": "draft_v2_revised.docx",
            "response": d5["letter"],
        },
    )
    assert st6 == 200
    assert any(f["rule_id"] == "REB-002" for f in d6["report"]["findings"])


# ---------------------------------------------------------------------------
# 8. Round-1 Blind-Review Regression Tests (all 15 defects)
# ---------------------------------------------------------------------------


def test_round1_pdf_to_bib_citekey_reconciliation_feeds_cit005() -> None:
    """Major #10: chen2024_hydrogel.pdf auto-reconciles to BibTeX key 'chen2024'."""
    pdf_cards = load_reading_cards(DEMO_DIR / "papers")
    bib_entries = parse_bibtex_file(DEMO_DIR / "references.bib")
    syn = synthesize_reading_cards(pdf_cards, bib_entries=bib_entries, lang="en")
    assert syn["paper_count"] == 2
    keys = sorted({r["citekey"] for r in syn["matrix_rows"]})
    assert keys == ["chen2024", "patel2025"]
    assert "chen2024," in syn["citation_strength_csv"]
    assert "patel2025," in syn["citation_strength_csv"]

    # Feed generated citation_strength.csv directly into CIT-005 on draft_v2_revised.docx
    ms_rev = parse_manuscript(DEMO_DIR / "draft_v2_revised.docx")
    from paperrigor.reading import parse_citation_strength_csv
    csv_cards = parse_citation_strength_csv(syn["citation_strength_csv"])
    cit_findings = audit_citation_epistemic_alignment(ms_rev, csv_cards)
    assert any(f.rule_id == "CIT-005" and "chen2024" in f.message for f in cit_findings)
    assert not any(f.rule_id == "CIT-005" and "patel2025" in f.message for f in cit_findings)


def test_round1_clean_demo_draft_has_zero_p0_p1_findings() -> None:
    """Major #8: draft_v2_clean.docx yields 0 P0/P1 findings under focus='ai_risks'."""
    ms_clean = parse_manuscript(DEMO_DIR / "draft_v2_clean.docx")
    bib_entries = parse_bibtex_file(DEMO_DIR / "references.bib")
    rep = audit_manuscript(ms_clean, bib_entries=bib_entries, focus="ai_risks")
    high_risk = [f for f in rep.findings if f.severity.value in ("P0", "P1")]
    assert high_risk == []


def test_round1_rebuttal_natural_prose_and_multi_author_grouping() -> None:
    """Major #4 & #5: Natural prose after heading exits reviewer quote; interleaved authors grouped."""
    from paperrigor.rebuttal import ReviewerComment

    comments = [
        ReviewerComment(comment_id="R1.1", reviewer="Prof. Wang", text="Fix n in Abstract."),
        ReviewerComment(comment_id="R2.1", reviewer="Dr. Lee", text="Clarify sensor calibration."),
        ReviewerComment(comment_id="R1.2", reviewer="Prof. Wang", text="Check Table 1 units."),
    ]
    scaffold = scaffold_response_letter(comments, lang="en")
    # Prof. Wang section appears once with both R1.1 and R1.2 before Dr. Lee's section
    assert scaffold.count("## Prof. Wang") == 1
    assert scaffold.count("## Dr. Lee") == 1
    assert scaffold.index("### R1.1") < scaffold.index("### R1.2") < scaffold.index("## Dr. Lee")

    # Natural prose without bold **Response:** label should NOT trigger REB-006
    natural_reply = (
        "# Response to Reviewers\n\n"
        "All line numbers refer to the tracked-changes manuscript.\n\n"
        "### R1.1\n"
        "> Fix n in Abstract.\n\n"
        "Thank you for catching this discrepancy. We updated the Abstract to report n = 15.\n\n"
        "**Revised Text:**\n"
        "> \"We evaluated n = 15 hydrogel-capped sensors.\"\n\n"
        "### R1.2\n"
        "> Check Table 1 units.\n\n"
        "We verified Table 1 units and updated mV/(m/s) consistently.\n\n"
        "**Revised Text:**\n"
        "> \"Sensitivity is reported in mV/(m/s).\"\n\n"
        "### R2.1\n"
        "> Clarify sensor calibration.\n\n"
        "We added a dedicated calibration subsection in Methods describing the two-point reference check.\n\n"
        "**Revised Text:**\n"
        "> \"Sensors were calibrated at 0.2 and 2.0 m/s prior to each run.\"\n"
    )
    rep = audit_rebuttal(natural_reply, expected_comments=comments)
    assert not any(f.rule_id == "REB-006" for f in rep.findings)
    assert rep.findings == []


def test_round1_consistency_redacts_absolute_paths_and_diff_uses_line_label(tmp_path: Path) -> None:
    """Major #9 & Minor #13: CON-001 uses filename only (no local path leak); diff says 'line N'."""
    secret_dir = tmp_path / "private_user_dir"
    secret_dir.mkdir()
    md_file = secret_dir / "draft_a.md"
    md_file.write_text("# Abstract\nWe tested n = 15 samples.\n# Methods\nWe tested n = 18 samples.\n", encoding="utf-8")
    ms = parse_manuscript(md_file)
    rep = audit_manuscript(ms, focus="ai_risks")
    con_findings = [f for f in rep.findings if f.rule_id == "CON-001"]
    assert con_findings
    for f in con_findings:
        assert "private_user_dir" not in f.message
        assert str(tmp_path) not in f.message

    v1 = parse_manuscript(DEMO_DIR / "draft_v1.docx")
    v2 = parse_manuscript(DEMO_DIR / "draft_v2_revised.docx")
    diff = compare_manuscripts(v1, v2, lang="en")
    assert "(line " in diff["advisor_summary_markdown"]
    assert "(L" not in diff["advisor_summary_markdown"]


def test_round1_clm002_physical_sensor_sensitivity_guard() -> None:
    """Minor #15: Physical transducer sensitivity (mV/kPa) is not flagged as diagnostic sensitivity %."""
    sensor_ms = parse_markdown_text(
        "# Results\nThe hydrogel sensor sensitivity reached 44.1 mV/(m/s), increasing by 15% over the uncoated baseline.\n"
        "# Limitations\nOnly tested at 25 C.\n",
        filename="sensor.md",
    )
    rep_sensor = audit_manuscript(sensor_ms, focus="ai_risks")
    assert not any(f.rule_id == "CLM-002" for f in rep_sensor.findings)

    # Diagnostic classification sensitivity % still triggers CLM-002
    diag_ms = parse_markdown_text(
        "# Results\nThe classifier sensitivity improved by 12% on the validation cohort.\n"
        "# Limitations\nSingle-center dataset.\n",
        filename="diag.md",
    )
    rep_diag = audit_manuscript(diag_ms, focus="ai_risks")
    assert any(f.rule_id == "CLM-002" for f in rep_diag.findings)


def test_round1_cli_documented_aliases_and_mcp_skill_parity(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Critical #1 & #2, Minor #11 & #12: CLI flag aliases work and SKILL.md matches MCP_TOOLS."""
    from paperrigor.mcp_server import MCP_TOOLS

    # CLI aliases: --matrix-csv, --strength-csv, --format text, --summary-output
    mat_csv = tmp_path / "matrix.csv"
    str_csv = tmp_path / "strength.csv"
    rc1 = cli_main([
        "read", "synthesize",
        str(DEMO_DIR / "zotero_notes"),
        "--bib", str(DEMO_DIR / "references.bib"),
        "--matrix-csv", str(mat_csv),
        "--strength-csv", str(str_csv),
        "--format", "text",
    ])
    assert rc1 == 0
    assert mat_csv.is_file() and "chen2024" in mat_csv.read_text(encoding="utf-8")
    assert str_csv.is_file() and "citekey,max_strength" in str_csv.read_text(encoding="utf-8")
    capsys.readouterr()

    diff_sum = tmp_path / "diff_summary.md"
    rc2 = cli_main([
        "diff",
        str(DEMO_DIR / "draft_v1.docx"),
        str(DEMO_DIR / "draft_v2_revised.docx"),
        "--summary-output", str(diff_sum),
    ])
    assert rc2 == 0
    assert diff_sum.is_file() and "Summary of Manuscript Revisions" in diff_sum.read_text(encoding="utf-8")
    capsys.readouterr()

    # MCP initialize instructions match exact len(MCP_TOOLS) == 20 and advertise .docx
    init_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 99, "method": "initialize", "params": {}})
    assert init_resp is not None
    assert str(len(MCP_TOOLS)) in init_resp["result"]["instructions"]
    assert len(MCP_TOOLS) == 20
    tool_map = {t["name"]: t for t in MCP_TOOLS}
    assert ".docx" in tool_map["audit_manuscript"]["description"].lower()
    assert ".docx" in tool_map["rebuttal_studio"]["description"].lower()

    # SKILL.md mirrors are byte-identical and reference exact registered MCP tool names
    s1 = (REPO_ROOT / "skills" / "paperrigor" / "SKILL.md").read_text(encoding="utf-8")
    s2 = (REPO_ROOT / ".agents" / "skills" / "paperrigor" / "SKILL.md").read_text(encoding="utf-8")
    assert s1 == s2
    assert "synthesize_reading_notes" in s1
    assert "compare_manuscript_drafts" in s1
    assert "read_synthesize" not in s1
    assert "diff_manuscripts" not in s1


def test_round1_webapp_docx_quickfix_and_ui_state_guards() -> None:
    """Critical #3, Major #6/#7, Minor #14: Webapp JS wires DRAFT_DOCX quickfix, focus_mode, clear buttons."""
    # Verify HTML wiring for all Round-1 UI fixes
    for needle in (
        "payload.manuscript_docx_b64 = DRAFT_DOCX.b64",
        "m.focus_mode",
        "cov.checked_areas",
        "clearDiffDocx",
        "clearRebDocx",
        "clearRebMsDocx",
        "file-reb-ms",
        "REB_MS_DOCX",
        'window._lastMatrixCsv = ""',
    ):
        assert needle in WORKBENCH_HTML, f"Missing UI fix marker: {needle}"

    # Verify /api/bib accepts uploaded .docx directly and detects uncited unused2020
    v2_b64 = base64.b64encode((DEMO_DIR / "draft_v2_revised.docx").read_bytes()).decode("ascii")
    bib_txt = (DEMO_DIR / "references.bib").read_text(encoding="utf-8")
    st, data = handle_api_request(
        "/api/bib",
        {
            "manuscript_docx_b64": v2_b64,
            "manuscript_filename": "draft_v2_revised.docx",
            "bib": bib_txt,
        },
    )
    assert st == 200
    assert "fixed_bib" in data
    rule_ids = {f["rule_id"] for f in data["report"]["findings"]}
    assert "CIT-002" in rule_ids  # unused2020 detected against .docx citations
    assert "CIT-001" not in rule_ids  # chen2024 & patel2025 resolved from Word CSL fields

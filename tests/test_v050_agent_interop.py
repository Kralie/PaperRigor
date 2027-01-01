"""Comprehensive v0.5.0 tests for 16-tool MCP parity, Agent interoperability, and blind-eval fixes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from paperrigor.bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_text
from paperrigor.cli import build_parser, main
from paperrigor.mcp_server import MCP_RESOURCES, MCP_TOOLS, handle_mcp_request, render_agent_config
from paperrigor.models import Severity
from paperrigor.parsers import parse_latex_text, parse_manuscript
from paperrigor.reading import (
    export_cards_to_ledger_csv,
    parse_zotero_or_obsidian_notes,
    reading_cards_to_ledger_rows,
)
from paperrigor.rebuttal import audit_rebuttal, parse_reviewer_comments, scaffold_response_letter
from paperrigor.registry import verify_bibtex_entries_online
from paperrigor.rules import audit_manuscript, get_all_rules_catalog, run_terminology_audit_text


EXPECTED_24_TOOLS = {
    "audit_manuscript",
    "audit_data_claims",
    "scaffold_data_claims",
    "decode_academic_text",
    "scaffold_reading_note",
    "import_reading_notes",
    "synthesize_reading_notes",
    "compare_manuscript_drafts",
    "query_reading_bank",
    "query_phrasebank",
    "audit_bibtex",
    "verify_bibtex_online",
    "audit_evidence_ledger",
    "init_evidence_ledger",
    "audit_terminology",
    "rebuttal_studio",
    "generate_checklist",
    "list_rules_and_profiles",
    "init_workspace",
    "get_agent_config",
    "audit_claim_graph",
    "scaffold_claim_graph",
    "audit_revision_closure",
    "collaborate_review_ledger",
}


def test_mcp_24_tools_annotations_and_open_world_boundary() -> None:
    """All 24 MCP tools declare title + annotations, with openWorldHint=True ONLY on verify_bibtex_online."""
    resp = handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert resp is not None
    tools = resp["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == EXPECTED_24_TOOLS
    assert len(MCP_TOOLS) == 24

    for tool in tools:
        assert tool.get("title"), f"Missing title on {tool['name']}"
        ann = tool.get("annotations")
        assert isinstance(ann, dict), f"Missing annotations on {tool['name']}"
        for key in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert isinstance(ann.get(key), bool), f"Missing boolean {key} on {tool['name']}"
        if tool["name"] == "verify_bibtex_online":
            assert ann["openWorldHint"] is True
        else:
            assert ann["openWorldHint"] is False


def test_mcp_all_16_tools_callable_with_structured_content(tmp_path: Path) -> None:
    """Invoke every single local MCP tool (15/16) directly and verify dual content + structuredContent."""
    # Setup minimal synthetic files
    ms_file = tmp_path / "paper.tex"
    ms_file.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\begin{abstract}\nWe measured sensitivity of 4.2 pF/\\%RH using an LCR bridge (n = 5).\n\\end{abstract}\n"
        "\\section{Introduction}\nHowever, prior moisture detector devices showed drift \\cite{k2022}.\n"
        "\\section{Limitations}\nMeasurements were restricted to 25 C.\n"
        "\\section{Data Availability}\nData are archived at https://zenodo.org/record/123456.\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    bib_file = tmp_path / "refs.bib"
    bib_file.write_text(
        "@article{k2022, title={PTFE sensor for RH monitoring}, author={Kim, S.}, journal={Sensors}, year={2022}, pages={10-20}, doi={10.1000/ok.2022}}\n",
        encoding="utf-8",
    )
    term_file = tmp_path / "terminology.csv"
    term_file.write_text(
        "preferred_term,forbidden_variants,note\ncapacitive humidity sensor,moisture detector,Use standard term\n",
        encoding="utf-8",
    )
    note_file = tmp_path / "notes.md"
    note_file.write_text(
        "---\ncitekey: k2022\nlayer: 2\nepistemic_level: L4\n---\n\n"
        "> \"Thermal lag may partially account for the observed drift (p. 4).\"\n"
        "- **Limitation**: Only tested in dry air.\n",
        encoding="utf-8",
    )
    comments_file = tmp_path / "comments.txt"
    comments_file.write_text("Reviewer 1:\n### Comment 1.1\nPlease define hysteresis.\n", encoding="utf-8")
    rebuttal_file = tmp_path / "rebuttal.md"
    rebuttal_file.write_text(
        "Line numbers refer to the tracked-changes manuscript.\n\n"
        "### Comment 1.1\nWe added the definition (Line 5):\n> \"Hysteresis was measured across 10-90% RH.\"\n",
        encoding="utf-8",
    )
    ledger_file = tmp_path / "evidence_ledger.csv"

    def _call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        resp = handle_mcp_request(
            {"jsonrpc": "2.0", "id": 99, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
        )
        assert resp is not None, f"No response for {name}"
        assert "result" in resp, f"Error on {name}: {resp}"
        res = resp["result"]
        assert res["isError"] is False, f"Tool error on {name}: {res}"
        parsed_text = json.loads(res["content"][0]["text"])
        assert "structuredContent" in res, f"Missing structuredContent on {name}"
        assert res["structuredContent"] == parsed_text
        return res["structuredContent"]

    # 1. init_evidence_ledger
    init_led = _call("init_evidence_ledger", {"output_path": str(ledger_file)})
    assert ledger_file.is_file() and init_led["written_path"] == str(ledger_file)

    # 2. decode_academic_text
    dec = _call("decode_academic_text", {"text": "Drift fell by 10%, confirming that water desorption dominates."})
    assert any(f["rule_id"] == "RDG-001" for f in dec["report"]["findings"])

    # 3. scaffold_reading_note
    note_out = _call("scaffold_reading_note", {"citekey": "patel2021", "title": "Polyimide Drift", "layer": 2, "lang": "en"})
    assert "citekey: patel2021" in note_out["markdown"]

    # 4. import_reading_notes
    imp = _call("import_reading_notes", {"notes_path": str(note_file), "export_ledger_path": str(ledger_file), "append": True})
    assert imp["cards_extracted"] == 1 and imp["rows_added"] == 1

    # 5. query_reading_bank
    rb = _call("query_reading_bank", {"module": "hedge"})
    assert len(rb["examples"]) == 6 and len(rb["epistemic_scale"]) == 5

    # 6. query_phrasebank
    pb = _call("query_phrasebank", {"category": "Peer-Review"})
    assert pb["count"] >= 1 and pb["phrases"][0]["id"] == "PHR-06"

    # 7. audit_manuscript
    ms_rep = _call(
        "audit_manuscript",
        {
            "manuscript_path": str(ms_file),
            "bib_path": str(bib_file),
            "terminology_path": str(term_file),
            "reading_notes_path": str(note_file),
            "profile": "general",
        },
    )
    assert any(f["rule_id"] == "TRM-001" for f in ms_rep["findings"])

    # 8. audit_bibtex
    bib_rep = _call("audit_bibtex", {"bib_path": str(bib_file), "manuscript_path": str(ms_file)})
    assert any(f["rule_id"] == "BIB-007" and "PTFE" in f["message"] for f in bib_rep["report"]["findings"])

    # 9. audit_evidence_ledger
    ev_rep = _call("audit_evidence_ledger", {"ledger_path": str(ledger_file), "bib_path": str(bib_file)})
    assert "readiness_score" in ev_rep and "findings" in ev_rep

    # 10. audit_terminology
    trm_rep = _call("audit_terminology", {"manuscript_path": str(ms_file), "terminology_path": str(term_file)})
    assert trm_rep["summary"]["total"] == 1 and trm_rep["findings"][0]["rule_id"] == "TRM-001"

    # 11. rebuttal_studio (scaffold + check)
    reb_scaf = _call("rebuttal_studio", {"action": "scaffold", "comments_path": str(comments_file)})
    assert reb_scaf["comments_parsed"] == 1
    reb_chk = _call(
        "rebuttal_studio",
        {"action": "check", "response_path": str(rebuttal_file), "comments_path": str(comments_file), "manuscript_path": str(ms_file)},
    )
    assert reb_chk["metrics"]["response_headings"] >= 1
    assert not any(f["rule_id"] == "REB-004" for f in reb_chk["findings"])

    # 12. generate_checklist
    chk = _call("generate_checklist", {"profile": "general", "manuscript_path": str(ms_file), "format": "markdown"})
    assert "Pre-Submission Rigor Checklist" in chk["checklist"]

    # 13. list_rules_and_profiles
    lrp = _call("list_rules_and_profiles", {})
    assert lrp["rule_count"] == len(get_all_rules_catalog())
    assert any(r["rule_id"] == "BIB-016" for r in lrp["rules"])
    assert any(r["rule_id"] == "TRM-001" for r in lrp["rules"])
    assert len(lrp["profiles"]) == 8

    # 14. init_workspace
    ws_dir = tmp_path / "scaffolded_ws"
    ws_res = _call("init_workspace", {"target_dir": str(ws_dir), "profile": "optica", "with_agent": True})
    assert ws_res["created_count"] >= 10
    assert (ws_dir / ".codex" / "config.toml").is_file()
    assert (ws_dir / ".mcp.json").is_file()
    assert (ws_dir / ".cursor" / "mcp.json").is_file()
    assert (ws_dir / "AGENTS.md").is_file()
    assert (ws_dir / "CLAUDE.md").is_file()
    assert (ws_dir / ".agents" / "skills" / "paperrigor" / "SKILL.md").is_file()
    assert (ws_dir / ".claude" / "skills" / "paperrigor" / "SKILL.md").is_file()
    assert (ws_dir / "skills" / "paperrigor" / "SKILL.md").is_file()

    # 15. get_agent_config
    ac = _call("get_agent_config", {"client": "all"})
    assert ".codex/config.toml" in ac["snippet"]
    assert ".cursor/mcp.json" in ac["snippet"]
    assert ".claude/skills/paperrigor/SKILL.md" in ac["snippet"]

    # 16. verify_bibtex_online with malformed DOI (local syntax pre-check, zero HTTP needed!)
    vo = _call(
        "verify_bibtex_online",
        {"bib_text": "@article{bad2024, title={X}, author={A}, journal={J}, year={2024}, doi={not-a-doi}}"},
    )
    assert any(f["rule_id"] == "BIB-013" for f in vo["findings"])
    assert vo["network_audit"]["network_called"] is False


def test_mcp_audit_manuscript_auto_discovers_config_matching_cli(tmp_path: Path, capsys: Any) -> None:
    """MCP audit_manuscript auto-discovers paperrigor.toml and matches CLI paperrigor check identically."""
    (tmp_path / "paperrigor.toml").write_text(
        '[paperrigor]\nprofile = "optica"\nbib_file = "refs.bib"\nterminology_file = "terminology.csv"\n'
        'evidence_ledger_file = "evidence_ledger.csv"\nreading_notes_path = "notes.md"\n',
        encoding="utf-8",
    )
    (tmp_path / "refs.bib").write_text(
        "@article{k2022, title={Humidity Sensor}, author={K}, journal={J}, year={2022}, doi={10.1000/k.2022}}\n",
        encoding="utf-8",
    )
    (tmp_path / "terminology.csv").write_text(
        "preferred_term,forbidden_aliases,note\nrelative humidity,moisture level,Standardize\n",
        encoding="utf-8",
    )
    (tmp_path / "evidence_ledger.csv").write_text(
        "claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes\n"
        "C1,Sec 2,Unfab chip gives 0.1 ms,UNVERIFIED_DESIGN,file:sim.mph,DESIGN_DOC,25 C,VERIFIED,Bad\n",
        encoding="utf-8",
    )
    (tmp_path / "notes.md").write_text(
        "---\ncitekey: k2022\nlayer: 2\nepistemic_level: L4\n---\n\n> \"Drift may partially arise from swelling (p. 3).\"\n",
        encoding="utf-8",
    )
    ms_path = tmp_path / "manuscript.tex"
    ms_path.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\begin{abstract}\nWe measured moisture level drift of 2\\% at 25 C.\n\\end{abstract}\n"
        "\\section{Introduction}\nPrior work unambiguously proved that swelling causes all drift \\cite{k2022} and \\cite{missing2023}.\n"
        "\\end{document}\n",
        encoding="utf-8",
    )

    rc = main(["check", str(ms_path), "--format", "json", "--fail-on", "none"])
    assert rc == 0
    cli_report = json.loads(capsys.readouterr().out)

    mcp_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "audit_manuscript", "arguments": {"manuscript_path": str(ms_path)}},
        }
    )
    assert mcp_resp is not None and not mcp_resp["result"]["isError"]
    mcp_report = mcp_resp["result"]["structuredContent"]

    assert mcp_report["profile"] == cli_report["profile"] == "optica"
    assert mcp_report["readiness_score"] == cli_report["readiness_score"]
    assert sorted(f["rule_id"] for f in mcp_report["findings"]) == sorted(f["rule_id"] for f in cli_report["findings"])
    found_ids = {f["rule_id"] for f in mcp_report["findings"]}
    assert {"TRM-001", "CIT-001", "CIT-005", "EVD-003"}.issubset(found_ids)

    # no_config=True skips paperrigor.toml companion files
    mcp_noconf = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "audit_manuscript", "arguments": {"manuscript_path": str(ms_path), "no_config": True}},
        }
    )
    assert mcp_noconf is not None
    noconf_ids = {f["rule_id"] for f in mcp_noconf["result"]["structuredContent"]["findings"]}
    assert "TRM-001" not in noconf_ids and "EVD-003" not in noconf_ids


def test_safe_non_destructive_ledger_append_rejects_custom_csv(tmp_path: Path) -> None:
    """Appending reading cards to a non-canonical CSV must raise ValueError without altering the file."""
    custom_csv = tmp_path / "custom_claims.csv"
    original_content = "claim_id,custom_col_a,custom_col_b\nC1,foo,bar\nC2,baz,qux\n"
    custom_csv.write_text(original_content, encoding="utf-8")

    cards = parse_zotero_or_obsidian_notes(
        "---\ncitekey: k2022\nlayer: 2\n---\n\n> \"Drift may partially arise from swelling (p. 4).\"\n",
        source_file="notes.md",
    )
    with pytest.raises(ValueError, match="Refusing to append to non-canonical CSV"):
        export_cards_to_ledger_csv(cards, custom_csv, append=True)

    # File MUST remain byte-identical
    assert custom_csv.read_text(encoding="utf-8") == original_content


def test_multi_paper_reading_notes_claim_bullets_limitations_and_conservative_status() -> None:
    """Multi-paper Markdown notes switch citekeys cleanly, keep limitations, and avoid auto-VERIFIED on unquoted bullets."""
    md = (
        "---\ncitekey: lee2020\nlayer: 2\n---\n\n"
        "# Paper 1 @lee2020\n"
        "> \"Capacitance shifted by 3.2% under cyclic humidity (p. 12).\"\n"
        "- **Limitation**: Only tested up to 75% RH.\n\n"
        "---\n\n"
        "# Paper 2 @patel2021drift\n"
        "- **Claim / Finding**: Polyimide swelling may partially account for long-term baseline drift.\n"
        "- **Limitation**: Single-batch thin films without thermal annealing.\n"
    )
    cards = parse_zotero_or_obsidian_notes(md, source_file="multi.md")
    assert len(cards) == 2
    by_key = {c.citekey: c for c in cards}
    assert set(by_key.keys()) == {"lee2020", "patel2021drift"}
    assert by_key["lee2020"].has_direct_quote is True
    assert "75% RH" in " ".join(by_key["lee2020"].caveats)
    assert by_key["patel2021drift"].has_direct_quote is False
    assert by_key["patel2021drift"].epistemic_level == "L4"
    assert "thermal annealing" in " ".join(by_key["patel2021drift"].caveats)

    rows = reading_cards_to_ledger_rows(cards)
    row_by_ref = {r.source_ref: r for r in rows}
    assert row_by_ref["bib:lee2020"].reading_depth == "FULL_TEXT"
    assert row_by_ref["bib:lee2020"].verification_status == "VERIFIED"
    # Unquoted, unlocated bullet card stays conservative (never auto-VERIFIED)
    assert row_by_ref["bib:patel2021drift"].reading_depth == "ABSTRACT_ONLY"
    assert row_by_ref["bib:patel2021drift"].verification_status == "NEEDS_FULLTEXT"


def test_rebuttal_comment_headings_and_dismissive_refusal() -> None:
    """Rebuttal parser & auditor recognize ### Comment 1.1 headings and catch unsubstantiated dismissals."""
    comments = (
        "Reviewer 1:\n"
        "### Comment 1.1\nPlease report hysteresis across 10-90% RH.\n"
        "### Comment 1.2\nClarify aging protocol.\n"
    )
    parsed = parse_reviewer_comments(comments)
    assert len(parsed) == 2
    assert [c.comment_id for c in parsed] == ["R1.1", "R1.2"]

    scaffolded = scaffold_response_letter(parsed, lang="en")
    assert "R1.1" in scaffolded and "R1.2" in scaffolded

    rebuttal = (
        "Line numbers refer to the tracked-changes manuscript.\n\n"
        "### Comment 1.1\nWe politely disagree; Section 2 is already clear enough as written.\n\n"
        "### Comment 1.2\nWe expanded Section 3 (Lines 10-14):\n"
        "> \"Samples were aged for 168 h at 85 C and 85% RH.\"\n"
    )
    report = audit_rebuttal(rebuttal, comments_text=comments)
    assert report.metrics["response_headings"] == 2
    rule_ids = {f.rule_id for f in report.findings}
    assert "REB-004" not in rule_ids
    assert "REB-003" in rule_ids


def test_clm001_clm004_bib007_and_normalized_paths(tmp_path: Path) -> None:
    """CLM-001 catches absolutist claims, CLM-004 rejects bare future work, BIB-007 protects PTFE, paths normalize."""
    tex_path = tmp_path / "draft.tex"
    tex = (
        "\\documentclass{article}\n\\begin{document}\n"
        "\\begin{abstract}\nOur sensor eliminates hysteresis drift by 12\\%.\n\\end{abstract}\n"
        "\\section{Introduction}\nHowever, existing sensors drift.\n"
        "\\section{Results}\n"
        + ("Experimental data were collected at 25 C across five replicates. " * 25)
        + "\nThese results definitively prove the proposed mechanism.\n"
        + "Our sensor outperforms all existing sensors with zero drift.\n"
        + "Future work will explore additional substrates.\n"
        "\\end{document}\n"
    )
    tex_path.write_text(tex, encoding="utf-8")
    ms = parse_manuscript(tex_path)
    rep = audit_manuscript(ms, profile_name="optica")

    clm1 = [f for f in rep.findings if f.rule_id == "CLM-001"]
    assert len(clm1) >= 3
    clm4 = [f for f in rep.findings if f.rule_id == "CLM-004"]
    assert len(clm4) == 1
    assert clm4[0].file == clm1[0].file == "draft.tex"  # normalized basename, not raw absolute path
    prv2 = [f for f in rep.findings if f.rule_id == "PRV-002"]
    assert len(prv2) == 1 and prv2[0].file == "draft.tex"

    # BIB-007 protects PTFE, PDMS, XPS, XRD
    bib_entries = parse_bibtex_text(
        "@article{p2024, title={PTFE and PDMS membranes analyzed by XPS and XRD}, author={A}, journal={J}, year={2024}, doi={10.1000/p.2024}}\n"
    )
    bib_rep = audit_bibtex(bib_entries)
    bib7 = [f for f in bib_rep.findings if f.rule_id == "BIB-007"]
    assert bib7 and "PTFE" in bib7[0].message
    fixed, _ = format_and_fix_bibtex(bib_entries)
    assert "{PTFE}" in fixed and "{PDMS}" in fixed and "{XPS}" in fixed and "{XRD}" in fixed


def test_online_verification_unreachable_emits_bib016_and_deduplicates(tmp_path: Path, capsys: Any) -> None:
    """Unreachable registries emit BIB-016, honest executed_rules, network_audit, and deduplicate repeated DOIs."""
    bib_text = (
        "@article{a2022, title={Paper A}, author={A}, journal={J}, year={2022}, doi={10.1000/same.2022}}\n"
        "@article{b2022, title={Paper B}, author={B}, journal={J}, year={2022}, doi={10.1000/same.2022}}\n"
    )
    entries = parse_bibtex_text(bib_text, filename="dup.bib")
    calls: list[str] = []

    def offline_fetcher(url: str, headers: dict[str, str], timeout: float) -> tuple[int, dict[str, Any] | None]:
        calls.append(url)
        return 0, None

    findings, summary = verify_bibtex_entries_online(entries, cache_path=tmp_path / "cache.json", fetcher=offline_fetcher)
    # Two entries sharing one DOI trigger only 1 Crossref + 1 OpenAlex lookup (2 calls, not 4)
    assert len(calls) == 2
    assert summary["counts"]["unverified"] == 2
    assert summary["executed_rules"] == ["BIB-016"]
    assert summary["network_audit"]["network_status"] == "offline_unreachable"
    assert summary["network_audit"]["dois_queried_online"] == ["10.1000/same.2022"]
    assert all(f.rule_id == "BIB-016" and f.severity == Severity.P2 for f in findings)


def test_all_cli_help_commands_phrasebank_and_rules_resource(capsys: Any) -> None:
    """Every CLI subcommand --help succeeds (including rebuttal check --help), plus phrasebank/rules JSON & MCP rules parity."""
    parser = build_parser()
    # Explicitly verify rebuttal check --help no longer crashes on 100%
    for argv in (
        ["--help"],
        ["check", "--help"],
        ["read", "--help"],
        ["read", "decode", "--help"],
        ["read", "import", "--help"],
        ["read", "note", "--help"],
        ["read", "bank", "--help"],
        ["bib", "--help"],
        ["evidence", "--help"],
        ["rebuttal", "--help"],
        ["rebuttal", "scaffold", "--help"],
        ["rebuttal", "check", "--help"],
        ["checklist", "--help"],
        ["phrasebank", "--help"],
        ["init", "--help"],
        ["mcp", "--help"],
        ["agent", "--help"],
        ["profiles", "--help"],
        ["rules", "--help"],
        ["serve", "--help"],
    ):
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(argv)
        assert excinfo.value.code == 0, f"Help failed for {argv}"
        capsys.readouterr()

    # CLI phrasebank JSON
    assert main(["phrasebank", "--format", "json"]) == 0
    pb = json.loads(capsys.readouterr().out)
    assert pb["count"] == 6

    # CLI rules JSON matches MCP paperrigor://rules resource 100%
    assert main(["rules", "--format", "json"]) == 0
    cli_rules = json.loads(capsys.readouterr().out)["rules"]
    res_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 12, "method": "resources/read", "params": {"uri": "paperrigor://rules"}})
    assert res_resp is not None
    mcp_rules = json.loads(res_resp["result"]["contents"][0]["text"])
    assert {r["rule_id"] for r in cli_rules} == {r["rule_id"] for r in mcp_rules}
    assert len(MCP_RESOURCES) == 6

    # Standalone terminology helper accepts forbidden_variants synonym
    ms = parse_latex_text("\\begin{document}\nWe built a moisture detector.\n\\end{document}\n")
    trm_findings = run_terminology_audit_text(
        ms,
        "preferred_term,forbidden_variants,note\nhumidity sensor,moisture detector,Use standard term\n",
    )
    assert len(trm_findings) == 1 and trm_findings[0].rule_id == "TRM-001"


def test_v050_rc2_polish_mixed_offline_rules_empty_ledger_and_phrasebank_all(tmp_path: Path, capsys: Any) -> None:
    """Verify mixed syntax+offline executed_rules honesty, empty ledger init (CLI & MCP), and phrasebank category='all'."""
    # 1. Mixed malformed DOI (INVALID_SYNTAX) + unreachable valid DOI (UNVERIFIED):
    #    BIB-014 and BIB-015 MUST NOT appear in executed_rules when zero records were retrieved!
    bib_text = (
        "@article{bad2024, title={Malformed}, author={A}, journal={J}, year={2024}, doi={not-a-valid-doi}}\n"
        "@article{off2022, title={Offline}, author={B}, journal={J}, year={2022}, doi={10.1000/offline.2022}}\n"
    )
    entries = parse_bibtex_text(bib_text, filename="mixed.bib")

    def offline_fetcher(url: str, headers: dict[str, str], timeout: float) -> tuple[int, dict[str, Any] | None]:
        return 0, None

    findings, summary = verify_bibtex_entries_online(entries, cache_path=tmp_path / "c.json", fetcher=offline_fetcher)
    assert summary["executed_rules"] == ["BIB-013", "BIB-016"]
    assert "BIB-014" not in summary["executed_rules"]
    assert "BIB-015" not in summary["executed_rules"]
    assert summary["network_audit"]["network_status"] == "offline_unreachable"
    assert {f.rule_id for f in findings} == {"BIB-013", "BIB-016"}

    # 2. init_evidence_ledger(empty=True) and CLI evidence --init --empty write header-only canonical CSV
    mcp_empty_csv = tmp_path / "mcp_empty_ledger.csv"
    resp_empty = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 31,
            "method": "tools/call",
            "params": {
                "name": "init_evidence_ledger",
                "arguments": {"output_path": str(mcp_empty_csv), "empty": True},
            },
        }
    )
    assert resp_empty is not None and resp_empty["result"]["isError"] is False
    assert resp_empty["result"]["structuredContent"]["empty"] is True
    mcp_lines = [ln for ln in mcp_empty_csv.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(mcp_lines) == 1
    assert mcp_lines[0].startswith("claim_id,section,claim_summary,evidence_tier,")

    cli_empty_csv = tmp_path / "cli_empty_ledger.csv"
    assert main(["evidence", "--init", str(cli_empty_csv), "--empty"]) == 0
    capsys.readouterr()
    cli_lines = [ln for ln in cli_empty_csv.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert cli_lines == mcp_lines

    # 3. query_phrasebank(category="all") and CLI phrasebank --category all return all 6 entries
    pb_mcp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 32,
            "method": "tools/call",
            "params": {"name": "query_phrasebank", "arguments": {"category": "all"}},
        }
    )
    assert pb_mcp is not None and pb_mcp["result"]["isError"] is False
    assert pb_mcp["result"]["structuredContent"]["count"] == 6

    assert main(["phrasebank", "--category", "all", "--format", "json"]) == 0
    pb_cli = json.loads(capsys.readouterr().out)
    assert pb_cli["count"] == 6


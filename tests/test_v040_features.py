"""Comprehensive v0.4.0 tests covering Reading Engine, CIT-005, Opt-In Online Registry, MCP Server, CLI, and Web UI."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

from paperrigor.bibtex import parse_bibtex_text
from paperrigor.cli import main
from paperrigor.mcp_server import handle_mcp_request, render_agent_config, run_stdio_server
from paperrigor.models import Severity
from paperrigor.parsers import parse_latex_text, parse_markdown_text
from paperrigor.reading import (
    audit_citation_epistemic_alignment,
    classify_epistemic_level,
    decode_academic_text,
    export_cards_to_ledger_csv,
    load_reading_cards,
    parse_zotero_or_obsidian_notes,
    render_reading_note_template,
)
from paperrigor.reading_bank import EPISTEMIC_SCALE, READING_EXAMPLES_BANK
from paperrigor.rules import audit_manuscript
from paperrigor.webapp import handle_api_request


def test_reading_bank_completeness() -> None:
    """Curated bank contains 5 epistemic levels and 24 cross-disciplinary synthetic examples across 4 modules."""
    assert [x["level"] for x in EPISTEMIC_SCALE] == ["L1", "L2", "L3", "L4", "L5"]
    assert len(READING_EXAMPLES_BANK) == 24
    mods = {ex["module"] for ex in READING_EXAMPLES_BANK}
    assert mods == {"syntax", "hedge", "result", "equation"}
    for mod in mods:
        assert sum(1 for ex in READING_EXAMPLES_BANK if ex["module"] == mod) == 6


def test_epistemic_classifier_and_negation_guard() -> None:
    """L1-L5 classification handles EN/ZH cues and does not misclassify negated L1 verbs as L1."""
    lvl1, _, _ = classify_epistemic_level("These measurements unambiguously demonstrate that the barrier suppresses leakage.")
    assert lvl1 == "L1"
    lvl4, _, _ = classify_epistemic_level("Surface oxidation may partially account for the increased resistance.")
    assert lvl4 == "L4"
    lvl5, _, _ = classify_epistemic_level("One plausible explanation is transient trapping, which remains to be tested.")
    assert lvl5 == "L5"
    lvl_zh, _, _ = classify_epistemic_level("该界面层可能归因于表面润湿改善。")
    assert lvl_zh == "L4"
    # Negated L1 must NOT be classified as L1
    lvl_neg, _, cues_neg = classify_epistemic_level("Our correlation data do not prove causal dominance.")
    assert lvl_neg != "L1"
    assert any("negated" in c.lower() for c in cues_neg)


def test_decode_academic_text_boundary_traps_rdg001_to_rdg006() -> None:
    """Decoder triggers RDG-001 through RDG-006 plus syntax/equation/caption cues."""
    excerpt = (
        "Photoluminescence intensity dropped by 40%, confirming that non-radiative traps dominate. "
        "Efficiency decreased by 12% due to surface recombination. "
        "There was no statistically significant difference (p = 0.14), proving that treatment had no effect. "
        "A high correlation (R^2 = 0.96) proves the sole mechanism governing aging. "
        "These preliminary benchtop results demonstrate universal clinical efficacy. "
        "This trend may possibly suggest a secondary thermal drift. "
        "Only when Kn << 1 does the continuum approximation hold; not all samples exhibited drift (Note that values are normalized)."
    )
    decoded = decode_academic_text(excerpt, target_name="test_excerpt")
    rule_ids = {f["rule_id"] for f in decoded["report"]["findings"]}
    assert {"RDG-001", "RDG-002", "RDG-003", "RDG-004", "RDG-005", "RDG-006"}.issubset(rule_ids)
    # RDG-003 must be P0
    rdg3 = [f for f in decoded["report"]["findings"] if f["rule_id"] == "RDG-003"][0]
    assert rdg3["severity"] == "P0"
    all_scope_cues = [c for s in decoded["sentences"] for c in s["scope_and_syntax_cues"]]
    assert any("Partial negation" in c for c in all_scope_cues)
    assert any("Equation" in c for c in all_scope_cues)
    assert any("caption" in c.lower() for c in all_scope_cues)


def test_zotero_obsidian_import_and_ledger_export(tmp_path: Path) -> None:
    """Zotero/Obsidian Markdown notes parse citekey/page/epistemic level and export deduplicated CSV rows."""
    note_md = (
        "---\n"
        "citekey: patel2021\n"
        'title: "Low-power MEMS flow sensors"\n'
        "layer: 2\n"
        "epistemic_level: L4\n"
        "---\n\n"
        "## What It Actually Claims\n"
        '> "Sub-millisecond response may partially account for reduced lag (p. 108)." '
        "([Patel et al., 2021, p. 108](zotero://open-pdf/library/items/ABC?page=108))\n"
        "Only tested in steady dry air.\n"
    )
    cards = parse_zotero_or_obsidian_notes(note_md, source_file="patel2021.md")
    assert len(cards) == 1
    assert cards[0].citekey == "patel2021"
    assert cards[0].epistemic_level == "L4"
    assert cards[0].page == "p. 108"
    assert "zotero://open-pdf" in cards[0].zotero_link

    csv_out = tmp_path / "evidence_ledger.csv"
    added1 = export_cards_to_ledger_csv(cards, csv_out, append=False)
    assert added1 == 1
    # Appending identical cards deduplicates cleanly
    added2 = export_cards_to_ledger_csv(cards, csv_out, append=True)
    assert added2 == 0
    assert "bib:patel2021" in csv_out.read_text(encoding="utf-8")


def test_cit005_citation_epistemic_inflation_and_negation_clean(tmp_path: Path) -> None:
    """CIT-005 catches L1 overclaiming of L4/L5 or Layer-1 notes without false positives on calibrated/negated prose."""
    notes_dir = tmp_path / "notes"
    notes_dir.mkdir()
    (notes_dir / "patel2021.md").write_text(
        "---\ncitekey: patel2021\nlayer: 2\nepistemic_level: L4\n---\n\n"
        "> \"Drift may partially arise from substrate heating (p. 4).\"\n",
        encoding="utf-8",
    )
    (notes_dir / "lee2023.md").write_text(
        "---\ncitekey: lee2023\nlayer: 1\nepistemic_level: L2\n---\n\n"
        "> \"The model shows improved response (p. 2).\"\n",
        encoding="utf-8",
    )

    # Inflated manuscript triggers CIT-005 (P1 for L4->L1, P2 for Layer-1->L1)
    inflated_tex = (
        "\\begin{document}\n"
        "\\section{Introduction}\n"
        "Prior work unambiguously proved that substrate heating drives all drift \\cite{patel2021}.\n"
        "Earlier surveys conclusively demonstrated universal convergence \\cite{lee2023}.\n"
        "\\end{document}\n"
    )
    ms_bad = parse_latex_text(inflated_tex, filename="inflated.tex")
    rep_bad = audit_manuscript(ms_bad, profile_name="general", reading_notes_path=notes_dir)
    cit5 = [f for f in rep_bad.findings if f.rule_id == "CIT-005"]
    assert len(cit5) == 2
    assert any(f.severity == Severity.P1 and "patel2021" in f.message for f in cit5)
    assert any(f.severity == Severity.P2 and "lee2023" in f.message for f in cit5)
    assert "CIT-005" in rep_bad.executed_rules
    assert rep_bad.metrics.get("reading_cards") == 2

    # Calibrated / negated manuscript must NOT trigger CIT-005
    clean_tex = (
        "\\begin{document}\n"
        "\\section{Introduction}\n"
        "Prior work suggested that substrate heating may partially contribute to drift \\cite{patel2021}.\n"
        "However, those data do not prove causal dominance \\cite{patel2021}.\n"
        "\\end{document}\n"
    )
    ms_ok = parse_latex_text(clean_tex, filename="clean.tex")
    cards = load_reading_cards(notes_dir)
    assert audit_citation_epistemic_alignment(ms_ok, cards) == []


def test_registry_is_strictly_lazy_isolated_and_mocked_online_rules(tmp_path: Path) -> None:
    """Default local audits never load paperrigor.registry; opt-in registry emits BIB-013, BIB-014, BIB-015 and caches."""
    # Ensure registry is not loaded by default package usage (remove if imported by another test first)
    sys.modules.pop("paperrigor.registry", None)
    ms = parse_markdown_text("# Introduction\nHowever, prior methods remain limited [@ok2022].\n")
    _ = audit_manuscript(ms, profile_name="general")
    assert "paperrigor.registry" not in sys.modules

    # Now explicitly import and test registry with deterministic mock fetcher (zero real network)
    from paperrigor.registry import verify_bibtex_entries_online

    bib_text = (
        "@article{ok2022, title={Thermal Flow Sensing}, author={A}, journal={J}, year={2022}, doi={10.1000/ok.2022}}\n"
        "@article{ghost2025, title={Fake Paper}, author={B}, journal={J}, year={2025}, doi={10.9999/fake.2025}}\n"
        "@article{bad2020, title={Retracted Study}, author={C}, journal={J}, year={2020}, doi={10.1000/ret.2020}}\n"
        "@article{mismatch2021, title={Completely Different Topic}, author={D}, journal={J}, year={2015}, doi={10.1000/mis.2021}}\n"
    )
    entries = parse_bibtex_text(bib_text, filename="refs.bib")
    fetch_calls: list[str] = []

    def mock_fetcher(url: str, headers: dict[str, str], timeout: float) -> tuple[int, dict[str, Any] | None]:
        fetch_calls.append(url)
        if "10.1000%2Fok.2022" in url:
            if "crossref" in url:
                return 200, {"message": {"title": ["Thermal Flow Sensing"], "issued": {"date-parts": [[2022]]}}}
            return 200, {"display_name": "Thermal Flow Sensing", "publication_year": 2022, "is_retracted": False}
        if "10.9999%2Ffake.2025" in url:
            return 404, None
        if "10.1000%2Fret.2020" in url:
            if "crossref" in url:
                return 200, {"message": {"title": ["Retracted Study"], "issued": {"date-parts": [[2020]]}}}
            return 200, {"display_name": "Retracted Study", "publication_year": 2020, "is_retracted": True, "id": "W999"}
        if "10.1000%2Fmis.2021" in url:
            if "crossref" in url:
                return 200, {"message": {"title": ["Quantum Optics Review"], "issued": {"date-parts": [[2021]]}}}
            return 200, {"display_name": "Quantum Optics Review", "publication_year": 2021, "is_retracted": False}
        return 0, None

    cache_file = tmp_path / "doi_cache.json"
    findings, summary = verify_bibtex_entries_online(entries, cache_path=cache_file, fetcher=mock_fetcher)
    assert summary["counts"] == {
        "verified": 1,
        "retracted": 1,
        "not_found": 1,
        "mismatch": 1,
        "unverified": 0,
        "skipped_no_doi": 0,
        "skipped_non_doi_type": 0,
    }
    by_rule = {f.rule_id: f for f in findings}
    assert by_rule["BIB-013"].severity == Severity.P0
    assert by_rule["BIB-014"].severity == Severity.P0
    assert by_rule["BIB-015"].severity == Severity.P1
    assert cache_file.exists()

    # Second run hits cache -> zero new fetch calls
    first_count = len(fetch_calls)
    findings2, summary2 = verify_bibtex_entries_online(entries, cache_path=cache_file, fetcher=mock_fetcher)
    assert len(fetch_calls) == first_count
    assert len(findings2) == len(findings)
    assert summary2["counts"]["verified"] == 1


def test_mcp_server_protocol_tools_resources_prompts_and_stdio(tmp_path: Path) -> None:
    """MCP JSON-RPC 2.0 server supports handshake, stateless tool calls, resources, prompts, and stdio loop."""
    init_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2026-07-28"}})
    assert init_resp is not None
    assert init_resp["result"]["protocolVersion"] == "2026-07-28"
    assert init_resp["result"]["serverInfo"]["name"] == "paperrigor"

    # Notifications produce None
    assert handle_mcp_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # Tool catalog has 24 complete direct-callable tools (v0.10.0 parity)
    tools_resp = handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools_resp is not None
    tool_names = [t["name"] for t in tools_resp["result"]["tools"]]
    assert len(tool_names) == 24
    assert "decode_academic_text" in tool_names
    assert "audit_manuscript" in tool_names
    assert "audit_data_claims" in tool_names
    assert "scaffold_data_claims" in tool_names
    assert "synthesize_reading_notes" in tool_names
    assert "compare_manuscript_drafts" in tool_names
    assert "audit_claim_graph" in tool_names
    assert "scaffold_claim_graph" in tool_names
    assert "audit_revision_closure" in tool_names
    assert "collaborate_review_ledger" in tool_names
    assert "verify_bibtex_online" in tool_names

    # Stateless direct call to decode_academic_text
    dec_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "decode_academic_text",
                "arguments": {"text": "No statistically significant difference (p = 0.21), proving no effect."},
            },
        }
    )
    assert dec_resp is not None and not dec_resp["result"]["isError"]
    dec_payload = json.loads(dec_resp["result"]["content"][0]["text"])
    assert any(f["rule_id"] == "RDG-003" for f in dec_payload["report"]["findings"])

    # audit_bibtex with fix=True
    bib_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "audit_bibtex",
                "arguments": {
                    "bib_text": "@article{k2022, title={CO2 sensing}, author={A}, journal={J}, year={2022}, pages={10-20}}",
                    "fix": True,
                },
            },
        }
    )
    assert bib_resp is not None and not bib_resp["result"]["isError"]
    bib_payload = json.loads(bib_resp["result"]["content"][0]["text"])
    assert "10--20" in bib_payload["fixed_bibtex"]

    # rebuttal_studio scaffold & check
    reb_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "rebuttal_studio",
                "arguments": {"action": "scaffold", "comments_text": "Reviewer 1:\n1. Please clarify error bars.\n"},
            },
        }
    )
    assert reb_resp is not None and not reb_resp["result"]["isError"]
    reb_payload = json.loads(reb_resp["result"]["content"][0]["text"])
    assert reb_payload["comments_parsed"] == 1

    # All 6 resources readable
    res_list = handle_mcp_request({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})
    assert res_list is not None and len(res_list["result"]["resources"]) == 6
    for r in res_list["result"]["resources"]:
        read_r = handle_mcp_request({"jsonrpc": "2.0", "id": 7, "method": "resources/read", "params": {"uri": r["uri"]}})
        assert read_r is not None and read_r["result"]["contents"][0]["text"]

    # Prompts readable
    p_resp = handle_mcp_request(
        {"jsonrpc": "2.0", "id": 8, "method": "prompts/get", "params": {"name": "deep_read_excerpt", "arguments": {"citekey": "patel2021", "excerpt": "Test"}}}
    )
    assert p_resp is not None and "patel2021" in p_resp["result"]["messages"][0]["content"]["text"]

    # End-to-end stdio transport test
    in_buf = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 10, "method": "ping"}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
        + "{bad json\n"
    )
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    rc = run_stdio_server(stdin=in_buf, stdout=out_buf, stderr=err_buf)
    assert rc == 0
    lines = [json.loads(ln) for ln in out_buf.getvalue().splitlines() if ln.strip()]
    assert len(lines) == 2
    assert lines[0] == {"jsonrpc": "2.0", "id": 10, "result": {}}
    assert lines[1]["error"]["code"] == -32700

    # Agent config snippet generator
    codex_cfg = render_agent_config("codex")
    assert "codex mcp add paperrigor" in codex_cfg
    assert "[mcp_servers.paperrigor]" in codex_cfg


def test_cli_v040_subcommands_and_webapp_decode(tmp_path: Path, capsys: Any) -> None:
    """Verify CLI `read`, `agent`, `init --with-agent`, `rules`, and Web UI `/api/decode` & CIT-005."""
    # read note
    note_file = tmp_path / "patel2021.md"
    assert main(["read", "note", "patel2021", "--title", "Flow Sensors", "--lang", "zh", "-o", str(note_file)]) == 0
    assert "citekey: patel2021" in note_file.read_text(encoding="utf-8")

    # read decode
    assert main(["read", "decode", "--text", "Signal fell by 10% due to noise.", "--format", "json"]) == 0
    out_json = json.loads(capsys.readouterr().out)
    assert any(f["rule_id"] == "RDG-002" for f in out_json["report"]["findings"])

    # read bank
    assert main(["read", "bank", "--module", "hedge", "--format", "json"]) == 0
    bank_json = json.loads(capsys.readouterr().out)
    assert len(bank_json["examples"]) == 6

    # init --with-agent
    ws = tmp_path / "ws"
    assert main(["init", str(ws), "--profile", "optica", "--with-agent"]) == 0
    capsys.readouterr()
    assert (ws / ".codex" / "config.toml").is_file()
    assert (ws / ".mcp.json").is_file()
    assert (ws / "AGENTS.md").is_file()
    assert (ws / "skills" / "paperrigor" / "SKILL.md").is_file()
    assert (ws / "notes" / "literature" / "smith2023sensors.md").is_file()

    # agent snippet
    assert main(["agent", "--client", "claude"]) == 0
    assert '"mcpServers"' in capsys.readouterr().out

    # bib --verify-online --fix rejected cleanly
    bib_tmp = tmp_path / "a.bib"
    bib_tmp.write_text("@article{a2022, title={T}, author={A}, journal={J}, year={2022}}\n", encoding="utf-8")
    assert main(["bib", str(bib_tmp), "--verify-online", "--fix"]) == 2
    capsys.readouterr()

    # rules catalog lists new v0.4.0 rule IDs
    assert main(["rules"]) == 0
    rules_out = capsys.readouterr().out
    for rid in ("CIT-005", "RDG-001", "RDG-003", "BIB-013", "BIB-014", "BIB-015"):
        assert rid in rules_out

    # Web UI API /api/decode & /api/reading-bank & /api/audit with reading_notes
    st, dec = handle_api_request(
        "/api/decode",
        {
            "text": "Cell viability decreased (p = 0.08), proving no toxicity.",
            "notes_text": "---\ncitekey: k1\nlayer: 2\nepistemic_level: L4\n---\n> \"May partially explain drift (p. 2).\"\n",
        },
    )
    assert st == 200
    assert dec["decoded"]["summary"]["boundary_alert_count"] >= 1
    assert "bib:k1" in dec["ledger_csv"]

    st_bank, bank_resp = handle_api_request("/api/reading-bank", {"module": "equation"})
    assert st_bank == 200 and len(bank_resp["examples"]) == 6

    st_aud, aud_resp = handle_api_request(
        "/api/audit",
        {
            "manuscript": "# Introduction\nPrior work unambiguously proved complete stability [@k1].\n",
            "reading_notes": "---\ncitekey: k1\nlayer: 2\nepistemic_level: L4\n---\n> \"May partially explain drift.\"\n",
        },
    )
    assert st_aud == 200
    assert any(f["rule_id"] == "CIT-005" for f in aud_resp["report"]["findings"])

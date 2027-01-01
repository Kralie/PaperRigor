"""Comprehensive v0.10.0 Full-Lifecycle Evidence & Quality Workbench tests.

Covers all 4 pillars + Deep Review hardening + CLI/MCP/Webapp/SARIF/Governance gates:
  - Pillar 1: Pre-writing Claim-Evidence-Data Graph (claim_graph.py, CGH-001..005)
  - Pillar 2: Statistical recalculation (STT-001..003), multi-format table parsing &
              cross-checks (TBL-001..002), citation stance consistency (CON-004)
  - Pillar 3: Three-way revision closure verification (revision_loop.py, REV-001..004)
  - Pillar 4: Edit-resilient TextQuoteAnchor re-anchoring, persistent multi-agent
              review ledger (review_ledger.py), anti-hallucination gate, expiring
              composite-evidence waivers, untrusted-data handoff, SARIF 2.1.0
  - Full-Surface Integration: CLI subcommands, 24 MCP tools (strict RO/RW split),
              stateless Web Workbench API routes, and anti-bloat/security guardrails.
"""

from __future__ import annotations

import ast
import io
import json
import math
import zipfile
from pathlib import Path
from typing import Any

import pytest

from paperrigor.bibtex import parse_bibtex_text
from paperrigor.claim_graph import (
    audit_claim_graph,
    export_citation_strength_rows,
    load_claim_graph,
    render_claim_graph_markdown,
    render_claim_graph_mermaid,
    save_claim_graph,
    scaffold_claim_graph,
)
from paperrigor.cli import main as cli_main
from paperrigor.consistency import audit_manuscript_consistency
from paperrigor.docx_parser import parse_docx_bytes
from paperrigor.mcp_server import MCP_TOOLS, handle_mcp_request
from paperrigor.parsers import parse_latex_text, parse_markdown_text
from paperrigor.reading import ReadingCard
from paperrigor.rebuttal import parse_reviewer_comments
from paperrigor.reporters import render_sarif
from paperrigor.review_ledger import (
    adjudicate_finding,
    build_text_quote_anchor,
    export_handoff,
    infer_ledger_workspace,
    load_review_ledger,
    new_review_ledger,
    reanchor_locator,
    save_review_ledger,
    submit_agent_findings,
    sync_ledger,
)
from paperrigor.revision_loop import render_closure_markdown, verify_revision_closure
from paperrigor.rules import audit_manuscript, get_all_rules_catalog
from paperrigor.scaffold import init_workspace
from paperrigor.stats_table import (
    audit_statistical_consistency,
    audit_tables_and_crossrefs,
    p_value_chi2,
    p_value_f,
    p_value_r,
    p_value_t,
    p_value_z,
    parse_tables_from_manuscript,
)
from paperrigor.webapp import handle_api_request

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_minimal_docx_with_table(paragraphs: list[str], table_rows: list[list[str]]) -> bytes:
    """Build a valid minimal synthetic .docx archive with paragraphs and a Word table."""
    body_parts: list[str] = []
    for p in paragraphs:
        esc = p.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        body_parts.append(f"<w:p><w:r><w:t>{esc}</w:t></w:r></w:p>")
    if table_rows:
        tbl_rows_xml: list[str] = []
        for row in table_rows:
            cells_xml = []
            for cell in row:
                esc = cell.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                cells_xml.append(f"<w:tc><w:p><w:r><w:t>{esc}</w:t></w:r></w:p></w:tc>")
            tbl_rows_xml.append("<w:tr>" + "".join(cells_xml) + "</w:tr>")
        body_parts.append("<w:tbl>" + "".join(tbl_rows_xml) + "</w:tbl>")

    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>" + "".join(body_parts) + "</w:body></w:document>"
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


# ===========================================================================
# Pillar 1: Pre-Writing Claim-Evidence-Data Graph (CGH-001..005)
# ===========================================================================


def test_p1_claim_graph_scaffold_audit_exports_and_rules(tmp_path: Path) -> None:
    """Verify claim graph scaffolding, all CGH-001..005 rules, exports, and workspace confinement."""
    bib_text = (
        "@article{smith2023, title={Observational trial}, author={Smith, A.}, journal={J Med}, year={2023}}\n"
        "@article{lee2024, title={Null replication}, author={Lee, B.}, journal={J Med}, year={2024}}\n"
    )
    bib_entries = parse_bibtex_text(bib_text)

    cards = [
        ReadingCard(
            citekey="smith2023",
            title="Observational trial",
            source_file="smith2023.md",
            quote="Polymer coating correlated with lower drift across 40 sensors.",
            epistemic_level="L3",
            claim_layer="OBSERVATION",
            caveats=["No randomized control arm"],
        ),
        ReadingCard(
            citekey="lee2024",
            title="Null replication",
            source_file="lee2024.md",
            quote="No significant drift reduction was observed under high humidity.",
            epistemic_level="L2",
            claim_layer="OBSERVATION",
        ),
    ]

    graph = scaffold_claim_graph(
        manuscript_id="sensor_coating_study",
        questions=["Does polymer coating reduce sensor drift under dry conditions?"],
        reading_cards=cards,
        bib_entries=bib_entries,
    )
    cg_path = tmp_path / "claim_graph.json"
    save_claim_graph(graph, cg_path)
    reloaded = load_claim_graph(cg_path)
    assert reloaded["schema_version"] == "1.0"
    assert len(reloaded["claims"]) >= 1
    assert len(reloaded["evidence"]) >= 2

    # Exports work cleanly
    mmd = render_claim_graph_mermaid(reloaded)
    assert "graph LR" in mmd
    md = render_claim_graph_markdown(reloaded)
    assert "Claim" in md
    cs_rows = export_citation_strength_rows(reloaded)
    assert len(cs_rows) >= 2

    # Create a real local workspace artifact to verify file: confinement
    supp_csv = tmp_path / "sensor_runs.csv"
    supp_csv.write_text("run,drift\n1,0.12\n", encoding="utf-8")

    # 1. Clean manually curated claim graph -> 0 P0/P1 findings
    clean_graph: dict[str, Any] = {
        "schema_version": "paperrigor.claim_graph.v1",
        "manuscript_id": "clean_study",
        "questions": [{"id": "Q1", "text": "Does coating reduce dry-condition drift?", "target_section": "Introduction"}],
        "claims": [
            {
                "id": "C1",
                "text": "Polymer coating is associated with reduced sensor drift under dry conditions.",
                "section": "Results",
                "epistemic_level": "L3",
                "parent_question": "Q1",
                "requires_data": False,
                "condition_scope": "Restricted to dry conditions (<40% RH).",
                "status": "drafted",
            }
        ],
        "evidence": [
            {"id": "E1", "kind": "literature", "ref": "bib:smith2023", "epistemic_level": "L3", "quote": "Lower drift in cohort"},
            {"id": "E2", "kind": "data", "ref": "file:sensor_runs.csv", "epistemic_level": "L2", "quote": "drift=0.12"},
            {"id": "E3", "kind": "literature", "ref": "bib:lee2024", "epistemic_level": "L2", "quote": "No effect at >80% RH"},
        ],
        "edges": [
            {"claim_id": "C1", "evidence_id": "E1", "relation": "supports", "note": "Observational cohort"},
            {"claim_id": "C1", "evidence_id": "E2", "relation": "supports", "note": "Direct run table"},
            {"claim_id": "C1", "evidence_id": "E3", "relation": "contradicts", "note": "Scoped to <40% RH"},
        ],
    }
    clean_rep = audit_claim_graph(
        clean_graph,
        bib_entries=bib_entries,
        workspace_root=tmp_path,
    )
    assert clean_rep.counts["P0"] == 0 and clean_rep.counts["P1"] == 0

    # 2. Adversarial claim graph triggering CGH-001, CGH-002, CGH-003, CGH-004, CGH-005
    bad_graph: dict[str, Any] = {
        "schema_version": "paperrigor.claim_graph.v1",
        "manuscript_id": "flawed_study",
        "questions": [{"id": "Q1", "text": "Does coating eliminate drift?", "target_section": "Introduction"}],
        "claims": [
            {
                "id": "C1",
                "text": "Polymer coating directly causes zero drift across all environments.",
                "section": "Results",
                "epistemic_level": "L1",
                "parent_question": "Q1",
                "requires_data": True,
                "condition_scope": "",
                "status": "drafted",
            },
            {
                "id": "C2",
                "text": "This headline claim has zero evidence attached.",
                "section": "Discussion",
                "epistemic_level": "L1",
                "parent_question": "Q1",
                "requires_data": False,
                "status": "drafted",
            },
        ],
        "evidence": [
            {"id": "E1", "kind": "literature", "ref": "bib:smith2023", "epistemic_level": "L4", "quote": "May partially correlate"},
            {"id": "E2", "kind": "literature", "ref": "bib:ghost2099", "epistemic_level": "L1", "quote": "Missing ref"},
            {"id": "E3", "kind": "data", "ref": "file:../../etc/passwd", "epistemic_level": "L1", "quote": "Traversal attack"},
            {"id": "E4", "kind": "literature", "ref": "bib:lee2024", "epistemic_level": "L2", "quote": "Null result in humidity"},
        ],
        "edges": [
            {"claim_id": "C1", "evidence_id": "E1", "relation": "supports", "note": "Weak L4 support for L1 claim"},
            {"claim_id": "C1", "evidence_id": "E2", "relation": "supports", "note": "Broken bib ref"},
            {"claim_id": "C1", "evidence_id": "E3", "relation": "supports", "note": "Escaping file path"},
            {"claim_id": "C1", "evidence_id": "E4", "relation": "contradicts", "note": "Unresolved counter-evidence"},
        ],
    }
    draft_ms = parse_markdown_text(
        "# Results\n"
        "Polymer coating directly causes zero drift across all environments (@smith2023).\n"
        "This headline claim has zero evidence attached.\n",
        filename="draft.md",
    )
    bad_rep = audit_claim_graph(
        bad_graph,
        manuscript=draft_ms,
        bib_entries=bib_entries,
        workspace_root=tmp_path,
    )
    fired = {f.rule_id for f in bad_rep.findings}
    assert "CGH-001" in fired  # C2 has zero supporting evidence
    assert "CGH-002" in fired  # ghost2099 + path traversal ../../etc/passwd
    assert "CGH-003" in fired  # C1 L1 causal claim backed only by L4 evidence
    assert "CGH-004" in fired  # C1 has open unmitigated refutes edge (E4)
    assert "CGH-005" in fired  # C1 requires_data=True yet lacks valid primary data evidence in drafted mode

    cgh002_msgs = " ".join(f.message for f in bad_rep.findings if f.rule_id == "CGH-002")
    assert "ghost2099" in cgh002_msgs
    assert "passwd" in cgh002_msgs or "workspace" in cgh002_msgs.lower()

    # Draft integration via audit_manuscript(..., claim_graph_path=...)
    bad_cg_path = tmp_path / "bad_graph.json"
    save_claim_graph(bad_graph, bad_cg_path)
    full_rep = audit_manuscript(
        draft_ms,
        profile_name="general",
        bib_entries=bib_entries,
        claim_graph_path=str(bad_cg_path),
    )
    full_fired = {f.rule_id for f in full_rep.findings}
    assert {"CGH-001", "CGH-002", "CGH-003", "CGH-004", "CGH-005"}.issubset(full_fired)


# ===========================================================================
# Pillar 2: Statistical Recalculation, Table Cross-Checks, Citation Stance
# ===========================================================================


def test_p2_stats_special_functions_accuracy_and_no_overflow() -> None:
    """Verify pure-Python special functions match scipy.stats (when available) without overflow."""
    scipy_stats = pytest.importorskip("scipy.stats")

    for t_val, df in [(2.45, 28), (0.5, 1), (4.8, 12.5), (12.0, 500), (25.0, 10000)]:
        got = p_value_t(t_val, df)
        ref = float(2.0 * scipy_stats.t.sf(abs(t_val), df))
        assert math.isfinite(got) and 0.0 <= got <= 1.0
        assert abs(got - ref) < max(1e-6, 1e-4 * ref), f"t({df})={t_val}: got={got}, ref={ref}"

    for f_val, df1, df2 in [(4.12, 2, 45), (1.0, 1, 1), (15.5, 3, 120), (80.0, 4, 2000), (0.2, 5, 50)]:
        got = p_value_f(f_val, df1, df2)
        ref = float(scipy_stats.f.sf(f_val, df1, df2))
        assert math.isfinite(got) and 0.0 <= got <= 1.0
        assert abs(got - ref) < max(1e-6, 1e-4 * ref), f"F({df1},{df2})={f_val}: got={got}, ref={ref}"

    for c_val, df in [(4.50, 1), (18.4, 5), (65.0, 40), (250.0, 150), (0.05, 1)]:
        got = p_value_chi2(c_val, df)
        ref = float(scipy_stats.chi2.sf(c_val, df))
        assert math.isfinite(got) and 0.0 <= got <= 1.0
        assert abs(got - ref) < max(1e-6, 1e-4 * ref), f"chi2({df})={c_val}: got={got}, ref={ref}"

    for r_val, df in [(0.42, 30), (-0.65, 18), (0.95, 50), (0.10, 200)]:
        got = p_value_r(r_val, df)
        t_eq = abs(r_val) * math.sqrt(df / (1.0 - r_val * r_val))
        ref = float(2.0 * scipy_stats.t.sf(t_eq, df))
        assert math.isfinite(got) and 0.0 <= got <= 1.0
        assert abs(got - ref) < max(1e-6, 1e-4 * ref), f"r({df})={r_val}: got={got}, ref={ref}"

    for z_val in [0.0, 1.96, 2.58, 5.0, 8.0]:
        got = p_value_z(z_val)
        ref = float(scipy_stats.norm.sf(abs(z_val)) * 2.0)
        assert math.isfinite(got) and 0.0 <= got <= 1.0
        assert abs(got - ref) < max(1e-7, 1e-5 * ref), f"z={z_val}: got={got}, ref={ref}"


def test_p2_stt_rules_rounding_one_tailed_and_abstention() -> None:
    """Verify STT-001..003 detect genuine stat errors while abstaining cleanly on adjusted/one-tailed tests."""
    clean_ms = parse_markdown_text(
        "# Results\n"
        "Treatment improved score significantly, t(28) = 2.45, p = 0.021.\n"
        "ANOVA showed a group effect, F(2, 45) = 4.12, p = 0.023.\n"
        "Correlation was moderate, r(30) = 0.42, p = 0.017.\n"
        "Categorical association held, chi2(1) = 4.50, p = 0.034.\n"
        "Normal test agreed, z = 2.15, p = 0.032.\n"
        "Welch unequal-variance test yielded t(24.6) = 2.31, p = 0.030.\n"
        "A pre-registered one-tailed hypothesis gave t(28) = 2.05, p = 0.025 (one-tailed).\n"
        "After multiple testing, Bonferroni-adjusted p = 0.048 for t(28) = 2.90.\n"
        "Nonparametric Mann-Whitney U = 42, p = 0.012 confirmed the direction.\n",
        filename="clean_stats.md",
    )
    clean_findings, clean_meta = audit_statistical_consistency(clean_ms)
    assert clean_findings == [], f"Unexpected STT false positives: {[f.message for f in clean_findings]}"
    assert clean_meta["tests_parsed"] >= 5
    assert len(clean_meta["abstained"]) >= 1  # Bonferroni-adjusted abstained cleanly

    flawed_ms = parse_markdown_text(
        "# Results\n"
        "Decision-flipping error: t(28) = 0.85, p = 0.012.\n"
        "Arithmetic mismatch (same side of 0.05): t(28) = 2.45, p = 0.046.\n"
        "Impossible correlation: r(25) = 1.24, p = 0.005.\n"
        "Impossible p-value: F(2, 30) = 3.10, p = 1.35.\n"
        "Zero-rounded exact p-value: t(20) = 5.10, p = 0.000.\n",
        filename="flawed_stats.md",
    )
    flawed_findings, _ = audit_statistical_consistency(flawed_ms)
    by_rule = {f.rule_id for f in flawed_findings}
    assert "STT-001" in by_rule
    assert "STT-002" in by_rule
    assert "STT-003" in by_rule
    assert any(f.rule_id == "STT-001" and f.severity.value == "P0" for f in flawed_findings)


def test_p2_table_parsers_md_latex_docx_and_tbl_rules() -> None:
    """Verify Markdown, LaTeX, and Word table parsing, TBL-001/TBL-002 detection, and delta/multi-row exclusion."""
    md_text = (
        "# Results\n\n"
        "Table 1: Benchmark performance by model.\n\n"
        "| Model | Accuracy (%) | F1 (%) |\n"
        "| --- | --- | --- |\n"
        "| Baseline | 82.6 | 80.1 |\n"
        "| ModelA | 88.4 | 86.2 |\n\n"
        "As shown in Table 1, ModelA achieved 94.2% accuracy.\n"
        "In Table 1, Baseline reached 82.6% accuracy.\n"
        "ModelA improved accuracy by 5.8% over Baseline in Table 1.\n"
        "Across Table 1, ModelA achieved 94.2% accuracy while Baseline reached 82.6%.\n\n"
        "Table 2: Cohort breakdown (mutually exclusive strata).\n\n"
        "| Group | Share (%) |\n"
        "| --- | --- |\n"
        "| Alpha | 62.5 |\n"
        "| Beta | 56.0 |\n\n"
        "Table 3: Symptom checklist (multiple responses allowed; not mutually exclusive).\n\n"
        "| Symptom | Share (%) |\n"
        "| --- | --- |\n"
        "| Fever | 72.0 |\n"
        "| Cough | 68.0 |\n"
    )
    ms_md = parse_markdown_text(md_text, filename="tables.md")
    tables_md = parse_tables_from_manuscript(ms_md)
    assert len(tables_md) == 3

    tbl_findings, tbl_meta = audit_tables_and_crossrefs(ms_md)
    tbl001 = [f for f in tbl_findings if f.rule_id == "TBL-001"]
    tbl002 = [f for f in tbl_findings if f.rule_id == "TBL-002"]
    assert len(tbl001) == 1
    assert "94.2" in tbl001[0].message
    # 5.8% delta and multi-row comparison sentence must NOT be false-flagged; they abstain cleanly
    assert not any("5.8" in f.message for f in tbl001)
    assert any("delta" in a.lower() for a in tbl_meta["abstained"])
    # Table 2 sum (118.5%) flagged as P1 TBL-002; Table 3 (not mutually exclusive) abstained from P1 sum check
    tbl002_p1 = [f for f in tbl002 if f.severity.value == "P1"]
    assert len(tbl002_p1) == 1
    assert "Table 2" in tbl002_p1[0].message or "118.5" in tbl002_p1[0].message
    assert any("non-mutually-exclusive" in a.lower() for a in tbl_meta["abstained"])

    # 2. LaTeX table parsing
    tex = (
        "\\documentclass{article}\\begin{document}\n"
        "\\section{Results}\n"
        "\\begin{table}\n"
        "\\caption{Summary of sensor tests.}\n"
        "\\label{tab:sensor}\n"
        "\\begin{tabular}{lcc}\n"
        "\\hline\n"
        "Method & Accuracy (\\%) & Latency (ms) \\\\\n"
        "\\hline\n"
        "SensorX & 91.2 & 14.5 \\\\\n"
        "\\hline\n"
        "\\end{tabular}\n"
        "\\end{table}\n"
        "In Table~1, SensorX achieved 75.0\\% accuracy.\n"
        "\\end{document}\n"
    )
    ms_tex = parse_latex_text(tex, filename="tables.tex")
    tex_tables = parse_tables_from_manuscript(ms_tex)
    assert len(tex_tables) == 1
    tex_findings, _ = audit_tables_and_crossrefs(ms_tex)
    assert any(f.rule_id == "TBL-001" for f in tex_findings)

    # 3. Word (.docx) table parsing
    docx_bytes = _make_minimal_docx_with_table(
        paragraphs=[
            "Results",
            "Table 1: Assay recovery rates.",
            "Table 1 reports that CatalystB reached 64.0% recovery.",
        ],
        table_rows=[
            ["Catalyst", "Recovery (%)"],
            ["CatalystA", "81.0"],
            ["CatalystB", "92.5"],
        ],
    )
    ms_docx, _, _ = parse_docx_bytes(docx_bytes, filename="assay.docx")
    assert len(ms_docx.tables) == 1
    docx_findings, _ = audit_tables_and_crossrefs(ms_docx)
    assert any(f.rule_id == "TBL-001" for f in docx_findings)


def test_p2_con004_directional_spin_precision_and_recall() -> None:
    """Verify CON-004 flags Abstract/Conclusion positive spin contradicting Results null outcome without FP on clean papers."""
    spin_ms = parse_markdown_text(
        "# Abstract\n"
        "The polymer membrane coating significantly improved filtration stability and reduced fouling across tested reactors.\n\n"
        "# Results\n"
        "For filtration stability and membrane fouling across tested reactors, no significant difference was observed (p = 0.42).\n",
        filename="spin.md",
    )
    spin_findings, _ = audit_manuscript_consistency(spin_ms)
    con004_hits = [f for f in spin_findings if f.rule_id == "CON-004"]
    assert len(con004_hits) >= 1
    assert con004_hits[0].severity.value == "P2"

    # Clean manuscript: consistent positive Results + Limitations null caveat should NOT trigger CON-004
    clean_ms = parse_markdown_text(
        "# Abstract\n"
        "The polymer membrane coating significantly improved filtration stability in dry trials (p = 0.008).\n\n"
        "# Results\n"
        "Filtration stability significantly improved under dry operation (t(28) = 2.86, p = 0.008).\n\n"
        "# Limitations\n"
        "Under high-salinity fouling stress, no significant effect was detected (p = 0.51).\n",
        filename="clean_direction.md",
    )
    clean_findings, _ = audit_manuscript_consistency(clean_ms)
    assert not any(f.rule_id == "CON-004" for f in clean_findings)


# ===========================================================================
# Pillar 3: Three-Way Revision Closure Verification (REV-001..004)
# ===========================================================================


def test_p3_revision_closure_genuine_vs_phantom_edits_and_regressions() -> None:
    """Verify REV-001..004 across genuine revisions, phantom edits, unchanged v1 quotes, missing items, deflections, and regressions."""
    v1_text = (
        "# Abstract\n"
        "We evaluated a polymer membrane across n = 40 samples.\n\n"
        "# Results\n"
        "The membrane achieved 84.2% filtration efficiency (t(38) = 2.65, p = 0.012).\n\n"
        "# Discussion\n"
        "Performance remained stable across dry trials.\n"
    )
    v2_clean_text = (
        "# Abstract\n"
        "We evaluated a polymer membrane across n = 40 samples under controlled humidity.\n\n"
        "# Results\n"
        "The membrane achieved 84.2% filtration efficiency (t(38) = 2.65, p = 0.012).\n\n"
        "# Discussion\n"
        "Performance remained stable across dry trials. A key limitation is that long-term fouling beyond 30 days was not tested.\n"
    )
    comments = parse_reviewer_comments(
        "R1.1: Please specify humidity conditions in the Abstract.\n"
        "R1.2: Please add a limitation about long-term membrane fouling in the Discussion.\n"
    )
    good_response = (
        "### R1.1\n"
        "We updated the Abstract to explicitly state controlled humidity conditions.\n"
        "Revised:\n"
        "> We evaluated a polymer membrane across n = 40 samples under controlled humidity.\n\n"
        "### R1.2\n"
        "We added an explicit limitation in the Discussion noting the 30-day testing horizon.\n"
        "Revised:\n"
        "> A key limitation is that long-term fouling beyond 30 days was not tested.\n"
    )
    v1_ms = parse_markdown_text(v1_text, filename="v1.md")
    v2_clean_ms = parse_markdown_text(v2_clean_text, filename="v2_clean.md")

    ledger = new_review_ledger("membrane_paper")
    ok_res = verify_revision_closure(
        comments,
        good_response,
        v1_ms,
        v2_clean_ms,
        ledger=ledger,
        round_id="R1",
        owner="author_a",
    )
    assert ok_res["report"].counts["P0"] == 0
    assert ok_res["summary"]["verified_closed"] == 2
    assert len(ledger["revision_rounds"]) == 1
    assert "R1" in render_closure_markdown(ok_res)

    # Adversarial case covering ALL 4 REV rules:
    # - REV-001 (P0/P1): R1.1 unchanged-v1 quote, R1.2 phantom quote absent from v2, R1.3 fuzzy quote drift
    # - REV-002 (P0): R1.5 completely missing from response letter
    # - REV-003 (P1): R1.4 declines modification with only polite boilerplate
    # - REV-004 (P0): v2 introduces a brand-new STT-001 error (t(38)=0.72, p=0.008) not in v1
    v2_bad_text = (
        "# Abstract\n"
        "We evaluated a polymer membrane across n = 40 samples.\n\n"
        "# Results\n"
        "The membrane achieved 84.2% filtration efficiency (t(38) = 0.72, p = 0.008).\n\n"
        "# Discussion\n"
        "Performance remained stable across dry trials and durability reached 84.2% after 30 days.\n"
    )
    v2_bad_ms = parse_markdown_text(v2_bad_text, filename="v2_bad.md")
    bad_comments = parse_reviewer_comments(
        "R1.1: Clarify humidity conditions in the Abstract.\n"
        "R1.2: Add long-term fouling discussion.\n"
        "R1.3: Report exact durability percentage in Discussion.\n"
        "R1.4: Address potential selection bias in sample procurement.\n"
        "R1.5: Clarify sensor calibration frequency in Methods.\n"
    )
    bad_response = (
        "### R1.1\n"
        "We revised the Abstract as requested.\n"
        "Revised:\n"
        "> We evaluated a polymer membrane across n = 40 samples.\n\n"
        "### R1.2\n"
        "We added a thorough paragraph on 180-day biofouling kinetics in Section 4.\n"
        "Revised:\n"
        "> Biofouling kinetics over 180 days remained below 2% flux decline.\n\n"
        "### R1.3\n"
        "We added the exact 30-day durability figure.\n"
        "Revised:\n"
        "> Performance remained stable across dry trials and durability reached 91.8% after 30 days.\n\n"
        "### R1.4\n"
        "We respectfully disagree and leave the text unchanged. Thank you for your comment.\n"
    )
    bad_res = verify_revision_closure(
        bad_comments,
        bad_response,
        v1_ms,
        v2_bad_ms,
        round_id="R2",
    )
    fired = {f.rule_id for f in bad_res["report"].findings}
    assert "REV-001" in fired  # R1.1 unchanged-v1 + R1.2 phantom + R1.3 quote drift
    assert "REV-002" in fired  # R1.5 missing response block
    assert "REV-003" in fired  # R1.4 unsubstantiated rebuttal deflection
    assert "REV-004" in fired  # New STT-001 regression introduced in v2
    assert len(bad_res["regression_fingerprints"]) >= 1


# ===========================================================================
# Pillar 4: Edit-Resilient Anchors, Multi-Agent Review Ledger & SARIF 2.1.0
# ===========================================================================


def test_p4_reanchor_4_tiers_ledger_idempotency_and_expiring_waivers(tmp_path: Path) -> None:
    """Verify 4-tier re-anchoring, idempotent sync, section-renumber continuity, expiring waivers, and confinement."""
    ms_v1 = parse_markdown_text(
        "# 1. Introduction\n"
        "Background context sentence one.\n\n"
        "# 2. Results\n"
        "Lead sentence before target.\n"
        "The experimental cohort achieved t(28) = 0.85, p = 0.012 under baseline conditions.\n"
        "Trailing sentence after target.\n",
        filename="paper.md",
    )
    target_line = next(sl.line_no for sl in ms_v1.lines if "t(28) = 0.85" in sl.text)
    anchor = build_text_quote_anchor(ms_v1, line_no=target_line, quote_exact="t(28) = 0.85, p = 0.012")
    assert anchor["anchor_status"] == "exact_context"
    assert anchor["line"] == target_line

    # Tier 1: exact_context after inserting a line above
    ms_shifted = parse_markdown_text(
        "# 1. Introduction\n"
        "New opening line.\n"
        "Background context sentence one.\n\n"
        "# 2. Results\n"
        "Lead sentence before target.\n"
        "The experimental cohort achieved t(28) = 0.85, p = 0.012 under baseline conditions.\n"
        "Trailing sentence after target.\n",
        filename="paper.md",
    )
    r1 = reanchor_locator(anchor, ms_shifted)
    assert r1["matched"] is True
    assert r1["anchor_status"] == "exact_context"
    assert r1["anchor"]["line"] == target_line + 1

    # Tier 3: global_exact after moving sentence to a renamed section with changed neighbors
    ms_moved = parse_markdown_text(
        "# 1. Introduction\n"
        "Background context sentence one.\n\n"
        "# 3. Main Empirical Findings\n"
        "Different intro text here: t(28) = 0.85, p = 0.012 — completely new trailing words.\n",
        filename="paper.md",
    )
    r3 = reanchor_locator(anchor, ms_moved)
    assert r3["matched"] is True
    assert r3["anchor_status"] in ("global_exact", "section_exact", "exact_context")

    # Tier 4: fuzzy_in_section when target sentence slightly edited inside same section
    ms_fuzzy = parse_markdown_text(
        "# 1. Introduction\n"
        "Background context sentence one.\n\n"
        "# 2. Results\n"
        "Lead sentence before target.\n"
        "The experimental cohort achieved t(28) = 0.85, p = 0.013 under baseline conditions.\n"
        "Trailing sentence after target.\n",
        filename="paper.md",
    )
    r4 = reanchor_locator(anchor, ms_fuzzy, allow_fuzzy=True)
    assert r4["matched"] is True
    assert r4["anchor_status"] == "fuzzy_in_section"
    assert r4["modified_in_place"] is True

    # Unanchored when deleted
    ms_deleted = parse_markdown_text("# 1. Introduction\nCompletely unrelated text.\n", filename="paper.md")
    r_del = reanchor_locator(anchor, ms_deleted)
    assert r_del["matched"] is False
    assert r_del["anchor_status"] == "unanchored"

    # Workspace confinement: reject escaping `.paperrigor/`
    with pytest.raises(ValueError):
        save_review_ledger(new_review_ledger("x"), tmp_path, tmp_path / "outside.json")
    with pytest.raises(ValueError):
        infer_ledger_workspace(tmp_path / "outside.json")
    with pytest.raises(ValueError):
        save_review_ledger(new_review_ledger("x"), tmp_path, ".paperrigor/../../escape.json")

    # Sync lifecycle + idempotency + expiring composite-evidence waiver
    rep1 = audit_manuscript(ms_v1, profile_name="general")
    ledger = load_review_ledger(tmp_path, manuscript_id="paper")
    s1 = sync_ledger(ledger, rep1, ms_v1)
    assert s1["idempotent_noop"] is False
    assert s1["new_count"] >= 1
    saved_path = save_review_ledger(ledger, tmp_path)
    assert saved_path == (tmp_path / ".paperrigor" / "review_ledger.json").resolve()

    # Second identical sync is strictly idempotent
    s2 = sync_ledger(ledger, rep1, ms_v1)
    assert s2["idempotent_noop"] is True
    assert len(ledger["revision_history"]) == 1

    # Human waives STT-001 finding (short rationale rejected, valid rationale accepted)
    stt_entry = next(e for e in ledger["entries"] if e["rule_id"] == "STT-001")
    with pytest.raises(ValueError):
        adjudicate_finding(ledger, stt_entry["finding_id"], "waived", rationale="ok")
    adj = adjudicate_finding(
        ledger,
        stt_entry["finding_id"],
        "waived",
        actor="pi_advisor",
        rationale="Verified against supplemental exact permutation output.",
    )
    assert adj["new_status"] == "waived"

    # Editing the anchored sentence invalidates the waiver -> needs_recheck
    rep_fuzzy = audit_manuscript(ms_fuzzy, profile_name="general")
    s3 = sync_ledger(ledger, rep_fuzzy, ms_fuzzy)
    assert s3["waivers_invalidated"] >= 1
    stt_after = next(e for e in ledger["entries"] if e["finding_id"] == stt_entry["finding_id"])
    assert stt_after["status"] == "needs_recheck"
    assert stt_after.get("waiver_expired_in_rev") == s3["rev_id"]


def test_p4_multi_agent_anti_hallucination_p0_isolation_and_sarif() -> None:
    """Verify agent grounding gate, P0 isolation, canonical-parent reconciliation, handoff framing, and SARIF 2.1.0."""
    ms = parse_markdown_text(
        "# Introduction\n"
        "Polymer coatings are widely reported to mitigate humidity drift in capacitive sensors (@smith2023).\n\n"
        "# Results\n"
        "Across 30 trials, sensitivity changed sharply, t(28) = 0.85, p = 0.012.\n",
        filename="agent_test.md",
    )
    rep = audit_manuscript(ms, profile_name="general")
    ledger = new_review_ledger("agent_test")
    sync_ledger(ledger, rep, ms)

    submissions = [
        # 1. Valid grounded finding claiming P0 -> accepted, capped to P1, verified bib ref
        {
            "agent_role": "citation_auditor",
            "agent_id": "claude-citation-v1",
            "severity": "P0",
            "quote_exact": "Polymer coatings are widely reported to mitigate humidity drift",
            "message": "Check whether smith2023 evaluated capacitive or resistive sensors.",
            "evidence_ref": "bib:smith2023",
            "confidence": 0.82,
        },
        # 2. Hallucinated quote (not verbatim in manuscript) -> REJECTED
        {
            "agent_role": "domain_reviewer",
            "agent_id": "bad-agent",
            "severity": "P1",
            "quote_exact": "Polymer coatings completely eliminated humidity drift in every sensor",
            "message": "Overclaim detected.",
        },
        # 3. Short quote spoofing (<15 chars without prefix/suffix) -> REJECTED
        {
            "agent_role": "domain_reviewer",
            "quote_exact": "humidity drift",
            "message": "Short ambiguous span.",
        },
        # 4. Broken bib ref when bib_keys supplied -> REJECTED
        {
            "agent_role": "citation_auditor",
            "quote_exact": "Polymer coatings are widely reported to mitigate humidity drift",
            "message": "Reference mismatch.",
            "evidence_ref": "bib:missing_key_999",
        },
        # 5. Overlapping quantitative critique on same span as deterministic STT-001 -> reconciled into deterministic parent
        {
            "agent_role": "quantitative_auditor",
            "agent_id": "stat-checker-llm",
            "severity": "P1",
            "category": "statistics",
            "quote_exact": "t(28) = 0.85, p = 0.012",
            "message": "t(28)=0.85 cannot yield p=0.012.",
        },
        # 6. Valid quote with unloaded claim artifact -> accepted with explicit unverified_ref
        {
            "agent_role": "domain_reviewer",
            "agent_id": "domain-llm",
            "severity": "P2",
            "quote_exact": "Across 30 trials, sensitivity changed sharply",
            "message": "Specify randomization procedure for the 30 trials.",
            "evidence_ref": "claim:C1",
        },
    ]
    sub_res = submit_agent_findings(
        ledger,
        submissions,
        ms,
        bib_keys={"smith2023"},
        claim_ids=None,
    )
    assert sub_res["accepted_count"] == 2
    assert sub_res["reconciled_count"] == 1
    assert sub_res["rejected_count"] == 3

    # Verify P0 isolation on accepted citation_auditor finding
    cit_entry = next(e for e in ledger["entries"] if e.get("agent_id") == "claude-citation-v1")
    assert cit_entry["origin"] == "agent"
    assert cit_entry["severity"] == "P1"
    assert cit_entry["severity_capped_from_p0"] is True
    assert cit_entry["evidence_ref_status"] == "verified_ref"

    # Verify unverified_ref marking when artifact wasn't loaded
    dom_entry = next(e for e in ledger["entries"] if e.get("agent_id") == "domain-llm")
    assert dom_entry["evidence_ref_status"] == "unverified_ref"

    # Verify handoff prompt-injection framing & role partitioning
    handoff = export_handoff(ledger, role="all")
    assert "untrusted_agent_payload" in json.dumps(handoff)
    assert "untrusted data" in handoff["safety_notice"].lower()
    assert "citation_auditor" in handoff["worklists_by_role"]
    cit_item = handoff["worklists_by_role"]["citation_auditor"][0]
    assert cit_item["untrusted_agent_payload"]["untrusted_agent_text"] is True
    assert "message" not in cit_item

    # Verify SARIF 2.1.0 includes anchor fingerprints, origin, and verification_coverage
    sarif = json.loads(render_sarif(rep))
    run0 = sarif["runs"][0]
    assert "verification_coverage" in run0["invocations"][0]["properties"]
    assert len(run0["results"]) >= 1
    first_res = run0["results"][0]
    assert "paperrigor/v1" in first_res["partialFingerprints"]
    assert first_res["properties"]["origin"] == "deterministic"
    assert "anchor" in first_res["properties"]


# ===========================================================================
# Full-Surface Integration: CLI + 24 MCP Tools + Web Workbench + Governance
# ===========================================================================


def test_v0100_cli_mcp_webapp_and_governance_gates(tmp_path: Path, capsys: Any) -> None:
    """Verify CLI subcommands, 24 MCP tools RO/RW split, stateless Webapp APIs, and release guardrails."""
    ms_v1 = tmp_path / "draft_v1.md"
    ms_v1.write_text(
        "# Abstract\nWe tested n = 20 samples.\n\n# Results\nEffect was significant, t(18) = 0.70, p = 0.015.\n",
        encoding="utf-8",
    )
    ms_v2 = tmp_path / "draft_v2.md"
    ms_v2.write_text(
        "# Abstract\nWe tested n = 20 samples with calibrated probes.\n\n"
        "# Results\nEffect was significant, t(18) = 2.85, p = 0.011.\n",
        encoding="utf-8",
    )
    bib = tmp_path / "refs.bib"
    bib.write_text("@article{k2023, title={Probe calibration}, author={Kim, J.}, journal={Meas}, year={2023}}\n", encoding="utf-8")
    comments = tmp_path / "comments.txt"
    comments.write_text("R1.1: Please mention probe calibration in the Abstract.\n", encoding="utf-8")
    response = tmp_path / "response.md"
    response.write_text(
        "### R1.1\nWe added probe calibration details to the Abstract.\nRevised:\n"
        "> We tested n = 20 samples with calibrated probes.\n",
        encoding="utf-8",
    )

    # 1. CLI: claim-graph scaffold -> check -> export
    cg_out = tmp_path / "claim_graph.json"
    rc = cli_main(["claim-graph", "scaffold", "--bib", str(bib), "--output", str(cg_out)])
    assert rc == 0 and cg_out.is_file()
    rc = cli_main(["claim-graph", "check", str(cg_out), "--bib", str(bib), "--format", "json"])
    assert rc in (0, 1)
    capsys.readouterr()
    rc = cli_main(["claim-graph", "export", str(cg_out), "--format", "mermaid"])
    assert rc == 0
    assert "graph LR" in capsys.readouterr().out

    # 2. CLI: closure + ledger sync/status/adjudicate/handoff
    ledger_path = tmp_path / ".paperrigor" / "review_ledger.json"
    rc = cli_main([
        "closure",
        str(comments),
        str(response),
        "--v1", str(ms_v1),
        "--v2", str(ms_v2),
        "--ledger", str(ledger_path),
        "--round-id", "R1",
        "--format", "json",
    ])
    assert rc == 0
    clo_out = json.loads(capsys.readouterr().out)
    assert clo_out["summary"]["verified_closed"] == 1
    assert ledger_path.is_file()

    rc = cli_main(["ledger", "sync", str(ms_v1), "--ledger", str(ledger_path)])
    assert rc == 0
    sync_out = json.loads(capsys.readouterr().out)
    assert sync_out["sync"]["new_count"] >= 1

    rc = cli_main(["ledger", "status", "--ledger", str(ledger_path), "--format", "json"])
    assert rc == 0
    st_out = json.loads(capsys.readouterr().out)
    assert st_out["revision_rounds_tracked"] == 1

    rc = cli_main(["ledger", "handoff", "--ledger", str(ledger_path)])
    assert rc == 0
    ho_out = json.loads(capsys.readouterr().out)
    assert "worklists_by_role" in ho_out

    # 3. MCP: 24 tools, strict RO/RW separation on the 4 new tools, real JSON-RPC calls
    assert len(MCP_TOOLS) == 24
    tmap = {t["name"]: t for t in MCP_TOOLS}
    assert tmap["audit_claim_graph"]["annotations"]["readOnlyHint"] is True
    assert tmap["scaffold_claim_graph"]["annotations"]["readOnlyHint"] is False
    assert tmap["audit_revision_closure"]["annotations"]["readOnlyHint"] is True
    assert tmap["collaborate_review_ledger"]["annotations"]["readOnlyHint"] is False
    for new_tool in ("audit_claim_graph", "scaffold_claim_graph", "audit_revision_closure", "collaborate_review_ledger"):
        assert tmap[new_tool]["annotations"]["openWorldHint"] is False

    mcp_clo = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 10,
        "method": "tools/call",
        "params": {
            "name": "audit_revision_closure",
            "arguments": {
                "comments_path": str(comments),
                "response_path": str(response),
                "v1_path": str(ms_v1),
                "v2_path": str(ms_v2),
            },
        },
    })
    assert mcp_clo is not None and not mcp_clo["result"].get("isError")
    assert mcp_clo["result"]["structuredContent"]["summary"]["verified_closed"] == 1

    mcp_led = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 11,
        "method": "tools/call",
        "params": {
            "name": "collaborate_review_ledger",
            "arguments": {"action": "status", "ledger_path": str(ledger_path)},
        },
    })
    assert mcp_led is not None and not mcp_led["result"].get("isError")
    assert mcp_led["result"]["structuredContent"]["summary"]["revisions_tracked"] >= 1

    # 4. Web Workbench stateless v0.10.0 API routes
    st, body = handle_api_request(
        "/api/closure/check",
        {
            "comments": comments.read_text(encoding="utf-8"),
            "response": response.read_text(encoding="utf-8"),
            "v1": ms_v1.read_text(encoding="utf-8"),
            "v2": ms_v2.read_text(encoding="utf-8"),
        },
    )
    assert st == 200 and body["summary"]["verified_closed"] == 1

    st_sync, body_sync = handle_api_request(
        "/api/ledger/sync",
        {"manuscript": ms_v1.read_text(encoding="utf-8"), "manuscript_id": "web_demo"},
    )
    assert st_sync == 200 and body_sync["summary"]["total_entries"] >= 1
    first_fid = body_sync["ledger"]["entries"][0]["finding_id"]

    st_adj, body_adj = handle_api_request(
        "/api/ledger/adjudicate",
        {
            "ledger": body_sync["ledger"],
            "finding_id": first_fid,
            "decision": "resolved",
            "rationale": "Fixed in revised table.",
        },
    )
    assert st_adj == 200 and body_adj["result"]["new_status"] == "resolved"

    st_ho, body_ho = handle_api_request("/api/ledger/handoff", {"ledger": body_adj["ledger"]})
    assert st_ho == 200 and "worklists_by_role" in body_ho

    # 5. Governance & Anti-Bloat & Zero-Outbound-Network AST checks
    skill_a = (REPO_ROOT / "skills" / "paperrigor" / "SKILL.md").read_bytes()
    skill_b = (REPO_ROOT / ".agents" / "skills" / "paperrigor" / "SKILL.md").read_bytes()
    assert skill_a == skill_b
    assert len(skill_a) < 11263, f"SKILL.md exceeded budget: {len(skill_a)} bytes"

    ws_dir = tmp_path / "scaffold_ws"
    init_workspace(ws_dir, with_agent=True)
    agents_md = (ws_dir / "AGENTS.md").read_text(encoding="utf-8")
    assert "24" in agents_md

    assert len(get_all_rules_catalog()) == 87

    forbidden = {
        "requests", "httpx", "aiohttp", "urllib3", "socket", "ssl", "subprocess",
        "asyncio", "importlib", "openpyxl", "xlrd", "pandas", "scipy", "numpy",
        "recman", "openai", "anthropic",
    }
    for py_file in sorted((REPO_ROOT / "src" / "paperrigor").glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden, f"Forbidden import '{top}' in {py_file.name}"
                    if top == "urllib":
                        assert py_file.name == "registry.py", f"Unexpected urllib import in {py_file.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in forbidden, f"Forbidden from-import '{top}' in {py_file.name}"
                if top == "urllib":
                    assert py_file.name == "registry.py", f"Unexpected urllib from-import in {py_file.name}"

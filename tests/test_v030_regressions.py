"""Comprehensive v0.3.0 regression tests covering Round 1 & Round 2 Deep Review fixes and security boundaries."""

from __future__ import annotations

import ast
import http.client
import json
import os
import re
import stat
import threading
from pathlib import Path

import pytest

from paperrigor import config as cfg_mod
from paperrigor.bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_text
from paperrigor.checklist import render_checklist_markdown
from paperrigor.cli import main
from paperrigor.config import load_config
from paperrigor.evidence import audit_evidence_ledger, parse_evidence_ledger_text
from paperrigor.models import AuditReport, Finding, Severity
from paperrigor.parsers import parse_latex_text, parse_manuscript, parse_markdown_text, strip_latex_markup
from paperrigor.rebuttal import audit_rebuttal, parse_reviewer_comments, scaffold_response_letter
from paperrigor.reporters import render_markdown, render_sarif
from paperrigor.rules import audit_manuscript
from paperrigor.webapp import MAX_BODY_BYTES, create_server

SRC_DIR = Path(__file__).resolve().parents[1] / "src" / "paperrigor"


def test_zero_outbound_network_imports_ast_guard() -> None:
    """Static AST invariant: all default local runtime modules contain zero network/subprocess/dynamic imports;
    only the explicit opt-in `registry.py` module may import stdlib `urllib` (never third-party HTTP or subprocess).
    """
    forbidden_roots = {
        "urllib",
        "urllib3",
        "requests",
        "httpx",
        "aiohttp",
        "socket",
        "ssl",
        "subprocess",
        "asyncio",
        "importlib",
        "ftplib",
        "smtplib",
        "xmlrpc",
    }
    forbidden_dotted = {"http.client"}
    violations: list[str] = []
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        allowed_roots = {"urllib"} if py_file.name == "registry.py" else set()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    name = alias.name
                    root = name.split(".")[0]
                    if (root in forbidden_roots and root not in allowed_roots) or name in forbidden_dotted:
                        violations.append(f"{py_file.name}: import {name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                mod_root = mod.split(".")[0]
                if (mod_root in forbidden_roots and mod_root not in allowed_roots) or mod in forbidden_dotted:
                    violations.append(f"{py_file.name}: from {mod} import ...")
                for alias in node.names:
                    full = f"{mod}.{alias.name}" if mod else alias.name
                    full_root = full.split(".")[0]
                    if (full_root in forbidden_roots and full_root not in allowed_roots) or full in forbidden_dotted:
                        violations.append(f"{py_file.name}: from {mod} import {alias.name}")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "__import__":
                    violations.append(f"{py_file.name}: dynamic __import__()")
    assert not violations, f"Forbidden network/subprocess/dynamic-import usage found: {violations}"


def test_webapp_http_security_hardening_and_ipv4_only() -> None:
    """Verify Host DNS-rebinding guard, Origin/Sec-Fetch-Site CSRF guard, Content-Type, Transfer-Encoding, 400 vs 413, and IPv6 rejection."""
    with pytest.raises(ValueError, match="IPv6"):
        create_server(host="::1", port=0)

    server = create_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # 1. Valid GET /api/health returns 200 with full hardened CSP
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/health", headers={"Host": f"127.0.0.1:{port}"})
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        assert resp.status == 200
        csp = resp.getheader("Content-Security-Policy") or ""
        assert "frame-ancestors 'none'" in csp
        assert "base-uri 'none'" in csp
        assert "form-action 'self'" in csp
        assert json.loads(body)["status"] == "ok"
        conn.close()

        # 1b. Valid same-origin POST /api/meta returns 200
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/api/meta",
            body=b"{}",
            headers={
                "Host": f"127.0.0.1:{port}",
                "Origin": f"http://127.0.0.1:{port}",
                "Sec-Fetch-Site": "same-origin",
                "Content-Type": "application/json",
            },
        )
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "profiles" in json.loads(body)
        conn.close()

        # 2. DNS rebinding Host header -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/health", headers={"Host": "attacker.example.com"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        conn.close()

        # 2b. Portless loopback Host on non-80 ephemeral port -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/health", headers={"Host": "127.0.0.1"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        conn.close()

        # 3. Cross-origin POST -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/api/meta",
            body=b"{}",
            headers={
                "Host": f"127.0.0.1:{port}",
                "Origin": "https://evil.example.com",
                "Content-Type": "application/json",
            },
        )
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        conn.close()

        # 4. Cross-site Sec-Fetch-Site POST -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/api/meta",
            body=b"{}",
            headers={
                "Host": f"127.0.0.1:{port}",
                "Sec-Fetch-Site": "cross-site",
                "Content-Type": "application/json",
            },
        )
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        conn.close()

        # 5. Non-JSON Content-Type -> 415
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "POST",
            "/api/meta",
            body=b"{}",
            headers={
                "Host": f"127.0.0.1:{port}",
                "Content-Type": "text/plain",
            },
        )
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 415
        conn.close()

        # 6. Chunked Transfer-Encoding -> 501
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/meta")
        conn.putheader("Host", f"127.0.0.1:{port}")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Transfer-Encoding", "chunked")
        conn.endheaders()
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 501
        conn.close()

        # 7. Malformed Content-Length -> 400 (not 413)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/meta")
        conn.putheader("Host", f"127.0.0.1:{port}")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", "not-a-number")
        conn.endheaders()
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 400
        conn.close()

        # 7b. Negative Content-Length -> 400
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/meta")
        conn.putheader("Host", f"127.0.0.1:{port}")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", "-5")
        conn.endheaders()
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 400
        conn.close()

        # 8. Oversized Content-Length -> 413
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.putrequest("POST", "/api/meta")
        conn.putheader("Host", f"127.0.0.1:{port}")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(MAX_BODY_BYTES + 1))
        conn.endheaders()
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 413
        conn.close()
    finally:
        server.shutdown()
        server.server_close()

    # 9. Wildcard 0.0.0.0 bind: missing Host returns HTTP 400 JSON; mismatched Origin returns 403
    w_server = create_server(host="0.0.0.0", port=0)
    w_port = w_server.server_address[1]
    w_thread = threading.Thread(target=w_server.serve_forever, daemon=True)
    w_thread.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", w_port, timeout=5)
        conn.putrequest("GET", "/api/health", skip_host=True)
        conn.endheaders()
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        assert resp.status == 400
        assert "Host" in json.loads(body)["error"]
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", w_port, timeout=5)
        conn.request(
            "POST",
            "/api/meta",
            body=b"{}",
            headers={
                "Host": f"127.0.0.1:{w_port}",
                "Origin": "http://evil.example.com",
                "Content-Type": "application/json",
            },
        )
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        conn.close()
    finally:
        w_server.shutdown()
        w_server.server_close()


def test_latex_input_root_containment_and_evidence_file_traversal_blocked(tmp_path: Path) -> None:
    """Verify \\input outside root (including symlinks/mixed lines) is blocked as PRV-003 and EVD-006 blocks unsafe file: paths."""
    secret = tmp_path / "secret.tex"
    secret.write_text("SECRET_TOKEN_SHOULD_NOT_BE_READ\n", encoding="utf-8")

    proj = tmp_path / "paper"
    proj.mkdir()
    good = proj / "good.tex"
    good.write_text("Included good content.\n", encoding="utf-8")
    link = proj / "link_secret.tex"
    try:
        link.symlink_to(secret)
        has_symlink = True
    except OSError:
        has_symlink = False

    main_tex = proj / "main.tex"
    main_tex.write_text(
        "\\begin{document}\n"
        "\\section{Introduction}\n"
        "\\input{good} \\input{../secret}\n"
        "\\input{../paper/missing_in_root}\n"
        + ("\\input{link_secret}\n" if has_symlink else "")
        + "\\end{document}\n",
        encoding="utf-8",
    )
    ms = parse_manuscript(main_tex)
    expected_blocked = 2 if has_symlink else 1
    assert len(ms.blocked_includes) == expected_blocked
    assert all("SECRET_TOKEN_SHOULD_NOT_BE_READ" not in sl.raw_text for sl in ms.lines)
    assert any("Included good content." in sl.text for sl in ms.lines)
    # Missing in-root include must NOT trigger PRV-003
    assert all("missing_in_root" not in b[2] for b in ms.blocked_includes)
    # Blocked directive on mixed line must be excised from parent line
    assert all("../secret" not in sl.text for sl in ms.lines)

    rep = audit_manuscript(ms, profile_name="general")
    assert any(f.rule_id == "PRV-003" and f.severity == Severity.P1 for f in rep.findings)

    # Evidence ledger EVD-006 path traversal / absolute / empty / directory rejections
    subdir = proj / "data_dir"
    subdir.mkdir()
    csv_text = (
        "claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes\n"
        "C1,Sec 1,Measured 5.0 mV,MEASURED,file:,PRIMARY_DATA,25 C n=5,VERIFIED,\n"
        "C2,Sec 1,Measured 5.0 mV,MEASURED,file:/etc/hosts,PRIMARY_DATA,25 C n=5,VERIFIED,\n"
        "C3,Sec 1,Measured 5.0 mV,MEASURED,file:../secret.tex,PRIMARY_DATA,25 C n=5,VERIFIED,\n"
        "C4,Sec 1,Measured 5.0 mV,MEASURED,file:data_dir,PRIMARY_DATA,25 C n=5,VERIFIED,\n"
    )
    rows = parse_evidence_ledger_text(csv_text)
    ev_rep = audit_evidence_ledger(rows, base_dir=proj)
    evd6 = [f for f in ev_rep.findings if f.rule_id == "EVD-006"]
    assert len(evd6) == 4


def test_checklist_not_run_partial_and_severity_accuracy() -> None:
    """Checklist must report NOT-RUN / PARTIAL instead of false AUTO-PASS, and handle optional PRV-002 profiles."""
    ms = parse_markdown_text(
        "# Abstract\nWe measured 12.5 mV/K at 25 C across n = 5 devices.\n\n"
        "# Introduction\nHowever, prior methods lack calibration.\n\n"
        "# Discussion\nA limitation is dry air only. Data availability: https://doi.org/10.5281/zenodo.123.\n"
    )
    rep = audit_manuscript(ms, profile_name="optica")
    md = render_checklist_markdown("optica", report=rep, lang="en")
    # CK-02 must be P1 (not P0); CK-10 must be dedicated FIG-004 [P0]
    assert "CK-02 [P1]" in md
    assert "CK-10 [P0]" in md
    # Without bib / ledger / rebuttal, those items must NOT be [x] AUTO-PASS
    assert "`NOT-RUN`" in md
    assert "- [ ] **CK-12 [P0]**" in md
    assert "- [ ] **CK-13 [P1]**" in md
    assert "- [ ] **CK-15 [P0]**" in md
    assert "`AUTO-PASS`" in md

    # On thesis/ieee profiles where PRV-002 is optional, CK-14 must reach AUTO-PASS instead of staying PARTIAL
    rep_thesis = audit_manuscript(ms, profile_name="thesis")
    md_thesis = render_checklist_markdown("thesis", report=rep_thesis, lang="en")
    ck14_line = [ln for ln in md_thesis.splitlines() if "CK-14" in ln][0]
    assert ck14_line.startswith("- [x]") and "`AUTO-PASS`" in ck14_line


def test_parser_hierarchical_sections_multi_input_math_captions_and_emails(tmp_path: Path) -> None:
    """Verify hierarchical sections, multi-input lines, \\[...\\], siunitx, Markdown inline `$$`, ZH captions, and [-@key]."""
    si_stripped = strip_latex_markup(r"\SI[per-mode=symbol]{12.5}{\milli\volt\per\kelvin}")
    assert "12.5" in si_stripped and "milli" in si_stripped and "volt" in si_stripped and "kelvin" in si_stripped
    unit_stripped = strip_latex_markup(r"Sensitivity in \unit{\milli\volt}")
    assert "milli" in unit_stripped and "volt" in unit_stripped

    sec_a = tmp_path / "a.tex"
    sec_b = tmp_path / "b.tex"
    sec_a.write_text("First included sentence.\n", encoding="utf-8")
    sec_b.write_text("Second included sentence.\n", encoding="utf-8")
    main_tex = tmp_path / "main.tex"
    main_tex.write_text(
        "\\begin{document}\n"
        "\\section{Introduction}\n"
        "Background sentence.\n"
        "\\subsection{Research Gap}\n"
        "However, prior work remains limited in low-flow regimes.\n"
        "\\input{a} \\input{b}\n"
        "\\[\n"
        "E = m c^2\n"
        "\\]\n"
        "\\begin{figure}\n"
        "\\caption{First figure caption without its own label but detailed explanation at 25 C.}\n"
        "\\end{figure}\n"
        "\\begin{figure}\n"
        "\\caption{Second figure caption with detailed explanation at 25 C (n = 5).}\n"
        "\\label{fig:second}\n"
        "\\end{figure}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )
    ms = parse_manuscript(main_tex)
    intro = [s for s in ms.sections if s.normalized == "introduction"][0]
    assert "remains limited" in intro.text
    assert any("First included sentence" in sl.text for sl in ms.lines)
    assert any("Second included sentence" in sl.text for sl in ms.lines)
    assert any("E = m c^2" in sl.text and sl.in_math for sl in ms.lines)
    assert len(ms.captions) == 2
    assert ms.captions[0].label == ""
    assert ms.captions[1].label == "fig:second"

    # Markdown: inline `$$` does NOT toggle in_math; emails ignored; [-@key] captured; ZH colon captions without space parsed
    md = (
        "# Introduction\n"
        "Use `$$` only for display math. Contact [author@example.com], see [@smith2021.; -@lee2022].\n"
        "This revolutionary prose line after inline backticks must still have in_math=False.\n\n"
        "Figure 1 shows the red and blue curves.\n\n"
        "图 1 展示了红线与蓝线的对比。\n\n"
        "图 1：25 C 下对称电池实测电化学阻抗谱（蓝色实心圆点，n = 6）。\n\n"
        "**图 2**：不同电流密度下的循环稳定性曲线（橙色空心方块，n = 6）。\n"
    )
    md_ms = parse_markdown_text(md, filename="paper.md")
    assert [c.key for c in md_ms.citations] == ["smith2021", "lee2022"]
    assert len(md_ms.captions) == 2
    assert [c.number for c in md_ms.captions] == ["1", "2"]
    rev_line = [sl for sl in md_ms.lines if "revolutionary" in sl.text][0]
    assert not rev_line.in_math


def test_rules_v030_precision_and_recall_fixes(tmp_path: Path) -> None:
    """Verify v0.3.0 Round 1 & Round 2 fixes across ABS/CLM/INT/PRV/FIG/CIT/TRM rules."""
    # 1. ABS-001: Pandoc [@key] and [-@key] caught; \\[6pt] spacing, math interval [0, 1], and Miller index [110] NOT flagged
    ms_abs_bad = parse_markdown_text("# Abstract\nWe measured 5.0 mV using our sensor [-@patel2021].\n")
    assert any(f.rule_id == "ABS-001" for f in audit_manuscript(ms_abs_bad, profile_name="optica").findings)

    ms_abs_spacing = parse_latex_text(
        "\\begin{document}\n\\begin{abstract}\n"
        "We measured 12.5 mV/Pa across n = 6 devices.\\\\[6pt]\n"
        "Repeatability remained within 1.2\\%.\n"
        "\\end{abstract}\n\\end{document}\n"
    )
    assert not any(f.rule_id == "ABS-001" for f in audit_manuscript(ms_abs_spacing, profile_name="optica").findings)

    ms_abs_clean = parse_markdown_text(
        "# Abstract\nWe fabricated a [110]-oriented sensor operating over [0, 1] Pa (95% CI [0.1, 0.2]) "
        "and measured 12.5 mV/Pa across n = 6 devices.\n"
    )
    assert not any(f.rule_id == "ABS-001" for f in audit_manuscript(ms_abs_clean, profile_name="optica").findings)

    # 2. ABS-002: English thesis abstract of 260 words (~1700 chars) passes; 1300-char ZH abstract fails
    en_260 = " ".join(["calibration"] * 255) + " measured 12.5 mV at 25 C."
    ms_en_thesis = parse_markdown_text(f"# Abstract\n{en_260}\n")
    assert not any(f.rule_id == "ABS-002" for f in audit_manuscript(ms_en_thesis, profile_name="thesis").findings)

    zh_1300 = "电化学阻抗谱实测表明该固态电解质界面缓冲层显著降低界面电阻并保持稳定循环。" * 45 + "实测阻抗 68 Ω。"
    ms_zh_thesis = parse_markdown_text(f"# 摘要\n{zh_1300}\n")
    assert any(f.rule_id == "ABS-002" for f in audit_manuscript(ms_zh_thesis, profile_name="thesis").findings)

    # 3. ABS-003: lowercase 'a'/'s'/'v' words must not fake SI units
    ms_no_num = parse_markdown_text("# Abstract\nWe evaluated 5 a sensor setup using our prototype.\n")
    assert any(f.rule_id == "ABS-003" and f.severity == Severity.P1 for f in audit_manuscript(ms_no_num, profile_name="general").findings)

    # 4. ABS-004 & CLM-001 technical term exemptions (including 'novel coronavirus')
    ms_tech = parse_markdown_text(
        "# First-Principles and Novel Coronavirus Analysis with Perfectly Matched Layer Boundaries\n\n"
        "# Abstract\nUsing a first-principles model of novel coronavirus aerosols with a perfectly matched layer, we computed 12.5 mV/K at 25 C.\n"
    )
    tech_ids = {f.rule_id for f in audit_manuscript(ms_tech, profile_name="aps").findings}
    assert "ABS-004" not in tech_ids
    assert "CLM-001" not in tech_ids

    # 5. CLM-003 case-sensitive stats (lowercase 'said' / 'set' must not satisfy SD/SE)
    ms_clm3 = parse_markdown_text("# Results\nThe device is significantly better as we said in this set.\n")
    assert any(f.rule_id == "CLM-003" for f in audit_manuscript(ms_clm3, profile_name="general").findings)

    # 6. INT-002 chemical formula exemption & duplicate-token phrase alignment
    ms_chem = parse_markdown_text(
        "# Introduction\nHowever, CO2 and H2O adsorption on SiO2 affects CO2 and H2O drift.\n"
        "We compare the alpha alpha beta (AAB) scheme across AAB runs.\n"
    )
    assert not any(f.rule_id == "INT-002" for f in audit_manuscript(ms_chem, profile_name="general").findings)

    # 7. PRV-001 Chinese sentence splitting & 从而 not a contrast
    ms_prv_ok = parse_markdown_text("# 结果\n有限元仿真预测响应时间为 0.25 ms。实验测得样品响应时间为 0.28 ms。\n")
    assert not any(f.rule_id == "PRV-001" for f in audit_manuscript(ms_prv_ok, profile_name="thesis").findings)
    ms_prv_bad = parse_markdown_text("# 结果\n有限元仿真预测响应时间为 0.25 ms，从而实验证实了该结构性能。\n")
    assert any(f.rule_id == "PRV-001" for f in audit_manuscript(ms_prv_bad, profile_name="thesis").findings)

    # 8. FIG-004 energy product qV_oc & bandgap comparison exempt; open-circuit voltage in eV caught
    ms_fig4_ok = parse_markdown_text(
        "# Results\nThe open-circuit voltage V_oc = 1.15 V corresponds to an energy loss E_g - qV_oc = 0.45 eV below the 1.60 eV bandgap.\n"
    )
    assert not any(f.rule_id == "FIG-004" for f in audit_manuscript(ms_fig4_ok, profile_name="general").findings)
    ms_fig4_bad = parse_markdown_text("# Results\nThe open-circuit voltage reached 1.15 eV.\n")
    assert any(f.rule_id == "FIG-004" for f in audit_manuscript(ms_fig4_bad, profile_name="general").findings)

    # 9. CIT-003 skips inline math array indexing AND binary crystallographic Miller indices [110]
    ms_cit3 = parse_latex_text(
        "\\begin{document}\nPrior work \\cite{a2020} uses $x[1]$ on [110]-oriented wafers.\n\\end{document}\n"
    )
    assert not any(f.rule_id == "CIT-003" for f in audit_manuscript(ms_cit3, profile_name="general").findings)

    # 10. TRM-001 multiline quoted CSV cells parsed per RFC 4180
    term_csv = tmp_path / "terminology.csv"
    term_csv.write_text(
        'preferred_term,forbidden_aliases,note\n'
        '"thermal flow sensor","heat meter","Keep uniform\nacross all sections"\n',
        encoding="utf-8",
    )
    ms_trm = parse_markdown_text("# Results\nThe heat meter was tested at 25 C.\n")
    rep_trm = audit_manuscript(ms_trm, profile_name="general", terminology_path=term_csv)
    assert any(f.rule_id == "TRM-001" and "heat meter" in f.message for f in rep_trm.findings)


def test_bibtex_v030_parens_macros_comments_biblatex_sici_and_note_preservation() -> None:
    """Verify parenthesized entries, quoted unbalanced braces, @comment/macro/# preservation, BibLaTeX aliases, SICI DOI, URL semicolons, and errata."""
    bib = (
        '@string{jmicro = "Journal of Microsensors"}\n'
        '@comment{Curated lab bibliography}\n\n'
        '@article(smith2021,\n'
        '  author = "Smith, Alice",\n'
        '  title = "MEMS sensors for CO2",\n'
        '  journaltitle = jmicro,\n'
        '  month = jan # "~" # 2021,\n'
        '  date = {2021-05-01},\n'
        '  pages = {10-20},\n'
        '  doi = {10.1002/(SICI)1097-0258(19980815)17:15<1661::AID-SIM968>3.0.CO;2-2},\n'
        '  eprint = {2101.00001},\n'
        '  archiveprefix = {arXiv},\n'
        '  note = {TODO verify table; Erratum in Vol. 5}\n'
        ')\n\n'
        '@article{cyr2022,\n'
        '  author = {Doe, Jane},\n'
        '  title = "Thermаl } Sensor",\n'  # Cyrillic 'а' + literal closing brace inside quoted string
        '  journal = {Sensors},\n'
        '  year = {2022},\n'
        '  doi = {10.1000/test.2022},\n'
        '  note = {Available at https://example.org/data;v=2}\n'
        '}\n'
    )
    entries = parse_bibtex_text(bib, filename="test.bib")
    assert len(entries) == 2
    rep = audit_bibtex(entries)
    smith_rules = {f.rule_id for f in rep.findings if "smith2021" in f.message}
    assert "BIB-002" not in smith_rules
    assert "BIB-003" not in smith_rules
    assert "BIB-010" not in smith_rules
    assert "BIB-011" not in smith_rules
    assert any(f.rule_id == "BIB-008" and "cyr2022" in f.message for f in rep.findings)

    fixed, _ = format_and_fix_bibtex(entries, strip_internal_notes=True, raw_text=bib)
    assert "@comment{Curated lab bibliography}" in fixed
    assert re.search(r"journaltitle\s+=\s+jmicro", fixed)
    assert re.search(r'month\s+=\s+jan # "~" # 2021', fixed)
    assert "Erratum in Vol. 5" in fixed
    assert "TODO" not in fixed
    # Clean URL containing semicolon must remain intact without corruption
    assert "https://example.org/data;v=2" in fixed


def test_rebuttal_and_evidence_v030_fixes() -> None:
    """Verify rebuttal headers, Line 0 check, EN/ZH L1-L2 norm exclusion, REB-006 exit labels, and evidence normalization."""
    raw_comments = (
        "**Reviewer 1:** Please clarify the baseline drift.\n"
        "Review articles in this field often omit calibration uncertainty.\n"
        "1. The measured voltage rose from 1.2 to\n"
        "2.5 mV during warm-up. Explain why.\n"
        "Reviewer 2 (Major Comments):\n"
        "1. Add temperature range.\n"
        "Handling Editor (Comments):\n"
        "1. Confirm data repository link.\n"
        "**审稿人 3：**\n"
        "1、补充误差棒定义。\n"
    )
    items = parse_reviewer_comments(raw_comments)
    assert [c.comment_id for c in items] == ["R1.1", "R1.2", "R2.1", "ED.1", "R3.1"]
    assert "clarify the baseline drift" in items[0].text
    assert "Review articles in this field" in items[0].text
    assert "2.5 mV" in items[1].text

    letter = scaffold_response_letter(items[:2], lang="en")
    assert "\n> Please clarify the baseline drift. Review articles in this field often omit calibration uncertainty.\n" in letter

    # REB-004 CJK adjacency, REB-005 L2-L1 EN/ZH norm exclusion (assert exact cited_line_references == 1) & Line 0 without max_line
    ms = parse_markdown_text("\n".join(f"Line {i}" for i in range(1, 21)))
    reb_text = (
        "行号均对应清洁版修改稿。\n\n"
        "### R1.1\n"
        "> Reviewer quoted Lines 99-105 from earlier draft.\n"
        "**Author Response:** 针对R1.1修改如下：我们在 L2-L1 正则化与 L2-L1 regularization 框架下优化了损失函数，并在 Line 35 补充了数据。\n"
        "> Revised text snippet one.\n"
        "### R1.2\n"
        "> Reviewer comment two.\n"
        "**Reply:** 针对R1.2修改如下：已更新实验步骤。\n"
        "> Revised text snippet two.\n"
    )
    rep_raw = audit_rebuttal(reb_text, comments_text=raw_comments.split("Reviewer 2")[0], revised_manuscript=ms)
    assert not any(f.rule_id == "REB-004" for f in rep_raw.findings)
    # Only Line 35 is counted as a line reference (L2-L1 in EN/ZH and quoted Lines 99-105 are skipped)
    assert rep_raw.metrics["cited_line_references"] == 1
    reb5_raw = [f for f in rep_raw.findings if f.rule_id == "REB-005"]
    assert len(reb5_raw) == 1 and reb5_raw[0].severity == Severity.P1
    # Both Author Response and Reply properly exited reviewer-quote mode, so REB-006 must NOT fire
    assert not any(f.rule_id == "REB-006" for f in rep_raw.findings)

    # Line 0 is flagged P0 even when neither --manuscript nor --max-line is provided
    rep_line0 = audit_rebuttal("Tracked-changes manuscript.\n### R1.1\n**Response:** See Line 0.\n")
    assert any(f.rule_id == "REB-005" and f.severity == Severity.P0 for f in rep_line0.findings)

    # With explicit max_line_override=20, Line 35 becomes P0
    rep_strict = audit_rebuttal(reb_text, max_line_override=20)
    assert any(f.rule_id == "REB-005" and f.severity == Severity.P0 for f in rep_strict.findings)

    # Evidence: uppercase/padded headers & ZH 表明/表征 not treated as table
    csv_padded = (
        " Claim_ID , Section , Claim_Summary , Evidence_Tier , Source_Ref , Reading_Depth , Condition_Scope , Verification_Status , Notes \n"
        "C1,Sec 1,文献表明样品表征结果与表面形貌一致,LITERATURE,bib:k1,ABSTRACT_ONLY,25 C,NEEDS_FULLTEXT,\n"
    )
    rows = parse_evidence_ledger_text(csv_padded)
    ev_rep = audit_evidence_ledger(rows)
    assert not any(f.rule_id == "EVD-004" for f in ev_rep.findings)


def test_toml_310_inline_tables_merge_cli_flags_scaffold_and_reporters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Python 3.10 TOML inline tables + top-level merge + strict bool, CLI flag guards, atomic mode preservation, init->evidence pass, and SARIF."""
    toml_path = tmp_path / "paperrigor.toml"
    toml_path.write_text(
        'profile = "optica"\n'
        'disabled_rules = ["REB-006"]\n'
        'custom_rules = [{rule_id = "USR-2", pattern = "\\\\bbar\\\\b", message = "No bar.", case_sensitive = true}]\n\n'
        '[[paperrigor.custom_rules]]\nrule_id = "USR-1"\npattern = "\\\\bfoo\\\\b"\nmessage = "No foo."\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(cfg_mod, "tomllib", None)
    cfg = load_config(toml_path)
    # Top-level profile & disabled_rules are preserved even when [[paperrigor.custom_rules]] is present
    assert cfg.profile == "optica"
    assert cfg.disabled_rules == ["REB-006"]
    assert {r.rule_id for r in cfg.custom_rules} == {"USR-1", "USR-2"}

    bad_bool = tmp_path / "bad_bool.toml"
    bad_bool.write_text('[[custom_rules]]\nrule_id = "X1"\npattern = "foo"\nmessage = "m"\ncase_sensitive = "false"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="boolean"):
        load_config(bad_bool)

    bad_list = tmp_path / "bad_list.toml"
    bad_list.write_text('disabled_rules = "CLM-001"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="list of strings"):
        load_config(bad_list)

    bad_rule = tmp_path / "bad_rule.toml"
    bad_rule.write_text('[[custom_rules]]\nrule_id = "X1"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="both 'pattern' and 'message' are required"):
        load_config(bad_rule)

    # CLI conflicting flags & --max-line <= 0 -> exit 2
    bib_file = tmp_path / "refs.bib"
    bib_file.write_text("@article{a2024,\n  author = {Doe, J.},\n  title = {MEMS Test},\n  journal = {J},\n  year = {2024},\n  pages = {1-5},\n  doi = {10.1000/x}\n}\n", encoding="utf-8")
    os.chmod(bib_file, 0o640)
    assert main(["bib", str(bib_file), "--in-place"]) == 2
    assert main(["bib", str(bib_file), "--strip-internal-notes"]) == 2
    assert main(["bib", str(bib_file), "--fix", "--in-place", "-o", str(tmp_path / "out.bib")]) == 2
    assert main(["bib", str(bib_file), "--config", str(toml_path), "--no-config"]) == 2

    reb_file = tmp_path / "reb.md"
    reb_file.write_text("Tracked-changes manuscript.\n", encoding="utf-8")
    assert main(["rebuttal", "check", str(reb_file), "--max-line", "0"]) == 2
    assert main(["rebuttal", "check", str(reb_file), "--max-line", "-3"]) == 2

    # Atomic --in-place succeeds, leaves no stray .tmp files, and preserves POSIX file mode
    assert main(["bib", str(bib_file), "--fix", "--in-place"]) == 0
    assert "{MEMS}" in bib_file.read_text(encoding="utf-8")
    assert not list(tmp_path.glob("*.tmp"))
    if os.name == "posix":
        assert stat.S_IMODE(bib_file.stat().st_mode) == 0o640

    # paperrigor init -> paperrigor evidence passes out of the box with exit code 0
    ws = tmp_path / "starter_ws"
    assert main(["init", str(ws), "--profile", "optica"]) == 0
    assert main(["evidence", str(ws / "evidence_ledger.csv"), "--fail-on", "P2"]) == 0

    # Markdown newline sanitization & SARIF RFC 3986 percent-encoding + Windows drive letter
    rep = AuditReport(
        target="C:\\Users\\grad student\\paper 1.tex",
        profile="general",
        findings=[
            Finding(
                rule_id="CLM-001",
                category="Rigor",
                severity=Severity.P1,
                file="C:\\Users\\grad student\\paper 1.tex",
                line=4,
                message="Line 1\nLine 2 | pipe",
                suggestion="Fix line 1\r\nFix line 2",
            )
        ],
    )
    md_out = render_markdown(rep)
    table_rows = [ln for ln in md_out.splitlines() if ln.startswith("| **P1**")]
    assert len(table_rows) == 1
    assert "Line 1 Line 2 \\| pipe" in table_rows[0]

    sarif = json.loads(render_sarif(rep))
    uri = sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
    assert uri == "file:///C:/Users/grad%20student/paper%201.tex"

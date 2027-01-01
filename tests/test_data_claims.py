"""Comprehensive v0.7.0 tests for opt-in quantitative claim vs. source-data verification."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from paperrigor.cli import build_parser, main
from paperrigor.data_claims import (
    audit_data_claims,
    parse_data_claims_text,
    scaffold_data_claims_from_source,
)
from paperrigor.mcp_server import handle_mcp_request
from paperrigor.models import Severity
from paperrigor.parsers import parse_latex_text, parse_manuscript, parse_markdown_text
from paperrigor.rules import audit_manuscript, get_all_rules_catalog

REPO_ROOT = Path(__file__).resolve().parent.parent
CLASSROOM_EX = REPO_ROOT / "examples" / "classroom_data_claims"


def _write_synthetic_classroom_tables(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "trials.csv").write_text(
        "\ufeffsample_id,cohort,status,response_s,sensitivity_v,thickness_um,temp_c,passed,gain_pp\n"
        "S01,A,valid,0.0120,0.00412,1480,-12.5,yes,5.0\n"
        "S02,A,valid,0.0122,0.00425,1510,-10.0,yes,5.0\n"
        "S03,A,valid,0.0124,0.00418,1495,-8.5,yes,5.0\n"
        "S04,A,valid,0.0126,0.00431,1520,-7.0,yes,5.0\n"
        "S05,B,valid,0.0121,0.00409,1490,-6.0,yes,5.0\n"
        "S06,B,valid,0.0125,0.00422,1505,-5.0,yes,5.0\n"
        "S07,B,valid,0.0127,0.00428,1500,-4.0,yes,5.0\n"
        "S08,B,valid,0.0127,0.00415,1500,-3.2,no,5.0\n"
        "S09,B,excluded,NA,NA,1500,25.0,no,NA\n",
        encoding="utf-8",
    )
    (data_dir / "ties.tsv").write_text(
        "grp\tval\n"
        "g1\t1.25\n"
        "g2\t1.35\n"
        "g3\t2.45\n"
        "g4\t2.55\n",
        encoding="utf-8",
    )
    (data_dir / "repeated.csv").write_text(
        "subject_id,run,score\n"
        + "\n".join(f"SUBJ_{i:02d},{r},{80 + i}" for i in range(1, 9) for r in (1, 2, 3))
        + "\n",
        encoding="utf-8",
    )
    (data_dir / "summary.json").write_text(
        json.dumps(
            {
                "experiment": {
                    "total_valid_samples": 8,
                    "mean_response_s": 0.0124,
                    "ambient_temp_c": 25.0,
                    "pass_ratio": 0.875,
                }
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return tmp_path


def test_classroom_example_clean_passes_and_n7_bug_catches_three_p0_defects() -> None:
    """Bundled synthetic classroom example passes 100/100 cleanly and catches n=7, n=24, and pp vs %."""
    clean_ms = parse_manuscript(CLASSROOM_EX / "manuscript_clean.md")
    clean_rep = audit_manuscript(
        clean_ms,
        profile_name="general",
        data_claims_path=CLASSROOM_EX / "data_claims.csv",
    )
    assert clean_rep.score == 100
    assert clean_rep.findings == []
    assert clean_rep.metrics["data_claims_total"] == 7
    assert clean_rep.metrics["data_claims_passed"] >= 15
    assert clean_rep.metrics["data_claims_failed"] == 0
    assert clean_rep.metrics["data_claims_abstained"] == 0

    bug_ms = parse_manuscript(CLASSROOM_EX / "manuscript_n7_bug.md")
    bug_rep = audit_manuscript(
        bug_ms,
        profile_name="general",
        data_claims_path=CLASSROOM_EX / "data_claims.csv",
    )
    dat_p0_findings = [
        f for f in bug_rep.findings
        if f.severity == Severity.P0 and f.rule_id.startswith("DAT-")
    ]
    assert len(dat_p0_findings) == 3
    msgs = " | ".join(f.message for f in dat_p0_findings)
    assert "DC-01" in msgs and "n=7" in msgs and "n=8" in msgs
    assert "DC-02" in msgs and "n=24" in msgs and "n=8" in msgs
    assert "DC-06" in msgs and "pp" in msgs
    assert {f.rule_id for f in dat_p0_findings} == {"DAT-003", "DAT-004"}
    # v0.8.0 zero-CSV consistency rules also independently catch the intra-manuscript n=7 vs n=8 drift
    con_p0_findings = [
        f for f in bug_rep.findings
        if f.severity == Severity.P0 and f.rule_id.startswith("CON-")
    ]
    assert len(con_p0_findings) >= 1


def test_decimal_rounding_modes_ties_truncation_and_exact_counts(tmp_path: Path) -> None:
    """Standard rounding accepts IEEE half-even and half-up on exact .5 ties while rejecting truncation."""
    _write_synthetic_classroom_tables(tmp_path)
    csv_text = (
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "R-STD-EVEN,data/ties.tsv,cell,val,grp==g1,,,1.2,,standard,,,1.25 -> 1.2 (half-even valid in standard)\n"
        "R-STD-UP,data/ties.tsv,cell,val,grp==g1,,,1.3,,standard,,,1.25 -> 1.3 (half-up valid in standard)\n"
        "R-HALFUP-OK,data/ties.tsv,cell,val,grp==g2,,,1.4,,half_up,,,1.35 -> 1.4\n"
        "R-TRUNC-FAIL,data/ties.tsv,cell,val,grp==g2,,,1.3,,standard,,,1.35 -> 1.3 invalid under standard\n"
        "R-TRUNC-OK,data/ties.tsv,cell,val,grp==g2,,,1.3,,truncate,,,1.35 -> 1.3 valid when truncate explicit\n"
        "R-ABS-OK,data/trials.csv,mean,response_s,status==valid,,s,12.5,ms,abs:0.2,,,within +/-0.2 ms\n"
        "R-REL-OK,data/trials.csv,mean,response_s,status==valid,,s,12.5,ms,rel:0.01,,,within 1%\n"
        "R-CNT-FAIL,data/trials.csv,count,,status==valid,,,7,,standard,,,count ignores float tolerance\n"
    )
    rep = audit_data_claims(parse_data_claims_text(csv_text), base_dir=tmp_path)
    failed_ids = {f.message.split()[1] for f in rep.findings if f.rule_id == "DAT-004"}
    assert failed_ids == {"R-TRUNC-FAIL", "R-CNT-FAIL"}
    assert rep.metrics["checks_passed"] == 6
    assert rep.metrics["checks_failed"] == 2


def test_units_temperature_percentages_ranges_sd_and_json_sources(tmp_path: Path) -> None:
    """Verify SI conversion, affine C<->K, pp vs %, fractions, ranges, median_iqr, sd vs sd_pop, and JSON."""
    _write_synthetic_classroom_tables(tmp_path)
    csv_text = (
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "U-TEMP-K,data/summary.json,cell,experiment.ambient_temp_c,,,C,298.15,K,standard,,,25.0 C == 298.15 K\n"
        "U-SCALE-ERR,data/trials.csv,mean,response_s,status==valid,,s,0.0124,ms,standard,,,1000x unit mismatch\n"
        "U-PP-ERR,data/trials.csv,mean,gain_pp,status==valid,,pp,5.0,%,standard,,,pp vs % mismatch\n"
        "U-PCT-FRAC-OK,data/trials.csv,pct,,status==valid; passed==yes,status==valid,%,7/8 (87.5%),%,standard,,,valid frac+pct\n"
        "U-PCT-FRAC-BAD,data/trials.csv,pct,,status==valid; passed==yes,status==valid,%,6/8 (87.5%),%,standard,,,wrong numerator\n"
        "U-RNG-OK,data/trials.csv,range,temp_c,status==valid,,C,-12.5 to -3.2,C,standard,,,negative range\n"
        "U-RNG-BAD,data/trials.csv,range,temp_c,status==valid,,C,-12.0 to -3.2,C,standard,,,wrong min\n"
        "U-MED-OK,data/trials.csv,median_iqr,thickness_um,status==valid,,um,1.50 [1.49-1.51],mm,standard,,,median + IQR in mm\n"
        "U-SD-POP-HINT,data/trials.csv,sd,response_s,status==valid,,s,0.255,ms,standard,,,pop SD reported when sample SD expected\n"
        "U-NUNIQ-OK,data/repeated.csv,nunique,subject_id,,,,8,,exact,,,8 distinct subjects\n"
    )
    rep = audit_data_claims(parse_data_claims_text(csv_text), base_dir=tmp_path)
    by_claim: dict[str, list[str]] = {}
    for f in rep.findings:
        cid = f.message.split()[1]
        by_claim.setdefault(cid, []).append(f"{f.rule_id}:{f.message}")

    assert "U-TEMP-K" not in by_claim
    assert "U-PCT-FRAC-OK" not in by_claim
    assert "U-RNG-OK" not in by_claim
    assert "U-MED-OK" not in by_claim
    assert "U-NUNIQ-OK" not in by_claim

    assert any(x.startswith("DAT-004:") for x in by_claim["U-SCALE-ERR"])
    assert any(x.startswith("DAT-003:") for x in by_claim["U-PP-ERR"])
    assert any(x.startswith("DAT-004:") for x in by_claim["U-PCT-FRAC-BAD"])
    assert any(x.startswith("DAT-004:") for x in by_claim["U-RNG-BAD"])
    assert any("population SD" in x or "ddof=0" in x for x in by_claim["U-SD-POP-HINT"])


def test_latex_tags_chinese_counts_clause_anchors_and_conservative_abstention(tmp_path: Path) -> None:
    """Verify LaTeX \\SI/\\pm tags, Chinese count extraction, distractors, and DAT-005 abstention."""
    _write_synthetic_classroom_tables(tmp_path)
    tex = (
        "\\documentclass{article}\n\\begin{document}\n"
        "Prior pilot studies tested n = 7 coupons across 2023--2025 (Fig. 8).\n"
        "Our valid cohort included n = 8 coupons % pr:claim=L-N\n"
        "Mean response time was \\SI{12.4}{\\ms} ($12.4 \\pm 0.27$ ms). % pr:claim=L-MS\n"
        "Cohort A contained n = 4 coupons, whereas Cohort B contained n = 4 coupons.\n"
        "Ambiguous line mentions n = 8 and n = 7 without anchor. % pr:claim=L-AMB\n"
        "本研究共纳入 7 个有效样本用于最终统计分析。 % pr:claim=L-ZH-BUG\n"
        "\\end{document}\n"
    )
    ms = parse_latex_text(tex, filename="paper.tex")
    claims_csv = (
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "L-N,data/trials.csv,count,,status==valid,,,,,,,,exact match on LaTeX tag\n"
        "L-MS,data/trials.csv,mean_sd,response_s,status==valid,,s,,ms,standard,,,LaTeX \\pm check\n"
        "L-COHORT-A,data/trials.csv,count,,status==valid; cohort==A,,,,,,Cohort A,,clause anchor\n"
        "L-AMB,data/trials.csv,count,,status==valid,,,,,,,,should abstain DAT-005 P2\n"
        "L-MISSING,data/trials.csv,count,,status==valid,,,,,,nonexistent phrase,,missing anchor DAT-005 P1\n"
        "L-ZH-BUG,data/trials.csv,count,,status==valid,,,,,,,,Chinese 7 vs 8 DAT-004 P0\n"
        "L-UNBOUND,data/trials.csv,count,,status==valid,,,,,,,,unbound row DAT-006 P1\n"
    )
    rep = audit_data_claims(parse_data_claims_text(claims_csv), base_dir=tmp_path, manuscript=ms)
    by_id = {f.message.split()[1]: f for f in rep.findings}

    assert "L-N" not in by_id
    assert "L-MS" not in by_id
    assert "L-COHORT-A" not in by_id
    assert by_id["L-AMB"].rule_id == "DAT-005" and by_id["L-AMB"].severity == Severity.P2
    assert by_id["L-MISSING"].rule_id == "DAT-005" and by_id["L-MISSING"].severity == Severity.P1
    assert by_id["L-ZH-BUG"].rule_id == "DAT-004" and by_id["L-ZH-BUG"].severity == Severity.P0
    assert by_id["L-UNBOUND"].rule_id == "DAT-006" and by_id["L-UNBOUND"].severity == Severity.P1


def test_path_traversal_and_security_confinement_blocked_by_dat001(tmp_path: Path) -> None:
    """Out-of-workspace relative paths (..) and absolute paths must be rejected with DAT-001 (P0)."""
    outside = tmp_path / "secret.csv"
    outside.write_text("x\n1\n", encoding="utf-8")
    ws = tmp_path / "workspace"
    ws.mkdir()

    claims_csv = (
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "SEC-REL,../secret.csv,count,,,, ,1,,,,,traversal attempt\n"
        "SEC-ABS,/etc/passwd,count,,,,,1,,,,,absolute path attempt\n"
    )
    rep = audit_data_claims(parse_data_claims_text(claims_csv), base_dir=ws)
    assert len(rep.findings) == 2
    assert all(f.rule_id == "DAT-001" and f.severity == Severity.P0 for f in rep.findings)


def test_opt_in_backward_compatibility_and_disabled_rules(tmp_path: Path) -> None:
    """Without --data-claims / data_claims_file, audit_manuscript emits zero DAT-* rules (v0.6.0 parity)."""
    ms = parse_markdown_text(
        "## Abstract\nWe tested a device (n = 7) with 12.4 ms response time.\n",
        filename="plain.md",
    )
    rep = audit_manuscript(ms, profile_name="general")
    assert not any(r.startswith("DAT-") for r in rep.executed_rules)
    assert not any(f.rule_id.startswith("DAT-") for f in rep.findings)

    # Confirm catalog includes all 6 DAT rules + v0.8.0 (72) + v0.10.0 CGH/STT/TBL/CON-004/REV (total 87)
    catalog_ids = {r["rule_id"] for r in get_all_rules_catalog()}
    assert {f"DAT-00{i}" for i in range(1, 7)}.issubset(catalog_ids)
    assert {"BIB-017", "CON-001", "CON-002", "CON-003", "CON-004", "BRG-001", "BRG-002", "BRG-003", "BRG-004"}.issubset(catalog_ids)
    assert {"CGH-001", "STT-001", "TBL-001", "REV-001"}.issubset(catalog_ids)
    assert len(catalog_ids) == 87


def test_cli_data_subcommands_config_autodiscovery_and_mcp_parity(tmp_path: Path, capsys: Any) -> None:
    """Verify paperrigor data {init,scaffold,check}, paperrigor.toml data_claims_file, and MCP tools/schemas/prompt."""
    _write_synthetic_classroom_tables(tmp_path)

    # 1. CLI --help coverage for new data subcommands
    parser = build_parser()
    for argv in (["data", "--help"], ["data", "init", "--help"], ["data", "scaffold", "--help"], ["data", "check", "--help"]):
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(argv)
        assert excinfo.value.code == 0
        capsys.readouterr()

    # 2. CLI data init --empty & data scaffold
    empty_path = tmp_path / "empty_claims.csv"
    assert main(["data", "init", str(empty_path), "--empty"]) == 0
    capsys.readouterr()
    assert len(empty_path.read_text(encoding="utf-8").strip().splitlines()) == 1

    scaf_path = tmp_path / "scaffolded_claims.csv"
    assert main(["data", "scaffold", str(tmp_path / "data" / "trials.csv"), "--filter", "status==valid", "-o", str(scaf_path)]) == 0
    capsys.readouterr()
    scaf_rows = parse_data_claims_text(scaf_path.read_text(encoding="utf-8"))
    assert any(r.op == "count" and r.reported_value == "8" for r in scaf_rows)

    # 3. CLI data check on bundled classroom example (clean -> exit 0; bug -> exit 1)
    assert (
        main(
            [
                "data",
                "check",
                str(CLASSROOM_EX / "data_claims.csv"),
                "--manuscript",
                str(CLASSROOM_EX / "manuscript_clean.md"),
                "--format",
                "json",
            ]
        )
        == 0
    )
    clean_json = json.loads(capsys.readouterr().out)
    assert clean_json["summary"]["total"] == 0

    assert (
        main(
            [
                "data",
                "check",
                str(CLASSROOM_EX / "data_claims.csv"),
                "--manuscript",
                str(CLASSROOM_EX / "manuscript_n7_bug.md"),
                "--format",
                "json",
            ]
        )
        == 1
    )
    bug_json = json.loads(capsys.readouterr().out)
    assert bug_json["summary"]["P0"] == 3

    # 4. paperrigor.toml auto-discovery parity between CLI check and MCP audit_manuscript
    assert main(["check", str(CLASSROOM_EX / "manuscript_n7_bug.md"), "--format", "json", "--fail-on", "none"]) == 0
    cli_auto = json.loads(capsys.readouterr().out)

    mcp_auto_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 101,
            "method": "tools/call",
            "params": {
                "name": "audit_manuscript",
                "arguments": {"manuscript_path": str(CLASSROOM_EX / "manuscript_n7_bug.md")},
            },
        }
    )
    assert mcp_auto_resp is not None and mcp_auto_resp["result"]["isError"] is False
    mcp_auto = mcp_auto_resp["result"]["structuredContent"]
    assert mcp_auto["readiness_score"] == cli_auto["readiness_score"]
    assert sorted(f["rule_id"] for f in mcp_auto["findings"]) == sorted(f["rule_id"] for f in cli_auto["findings"])
    assert mcp_auto["metrics"]["data_claims_failed"] == 3

    # 5. Direct MCP audit_data_claims & scaffold_data_claims tools
    mcp_dc = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 102,
            "method": "tools/call",
            "params": {
                "name": "audit_data_claims",
                "arguments": {
                    "data_claims_path": str(CLASSROOM_EX / "data_claims.csv"),
                    "manuscript_path": str(CLASSROOM_EX / "manuscript_n7_bug.md"),
                },
            },
        }
    )
    assert mcp_dc is not None and mcp_dc["result"]["isError"] is False
    assert mcp_dc["result"]["structuredContent"]["summary"]["P0"] == 3

    mcp_scaf = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 103,
            "method": "tools/call",
            "params": {
                "name": "scaffold_data_claims",
                "arguments": {
                    "source_path": str(CLASSROOM_EX / "data" / "classroom_trials.csv"),
                    "row_filter": "status==valid",
                },
            },
        }
    )
    assert mcp_scaf is not None and mcp_scaf["result"]["isError"] is False
    assert mcp_scaf["result"]["structuredContent"]["row_count"] >= 3

    # 6. MCP schemas resource includes data_claims_csv & prompt verify_quantitative_claims works
    schemas_resp = handle_mcp_request(
        {"jsonrpc": "2.0", "id": 104, "method": "resources/read", "params": {"uri": "paperrigor://schemas"}}
    )
    assert schemas_resp is not None
    schemas = json.loads(schemas_resp["result"]["contents"][0]["text"])
    assert "data_claims_csv" in schemas

    prompt_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 105,
            "method": "prompts/get",
            "params": {
                "name": "verify_quantitative_claims",
                "arguments": {"manuscript_path": "manuscript.md", "source_path": "data/trials.csv"},
            },
        }
    )
    assert prompt_resp is not None and "messages" in prompt_resp["result"]
    assert "audit_data_claims" in prompt_resp["result"]["messages"][0]["content"]["text"]


def test_chinese_case_counter_explicit_n_precedence_and_pct_then_fraction(tmp_path: Path) -> None:
    from paperrigor.data_claims import audit_data_claims, load_data_claims
    from paperrigor.parsers import parse_manuscript

    (tmp_path / "trials.csv").write_text(
        "id,status,passed\n"
        "1,valid,1\n2,valid,1\n3,valid,1\n4,valid,1\n"
        "5,valid,1\n6,valid,1\n7,valid,1\n8,valid,0\n9,excluded,0\n",
        encoding="utf-8",
    )
    (tmp_path / "repeated.csv").write_text(
        "subject_id,run,score\n" + "".join(f"S{i},{r},{i+r}\n" for i in range(1, 9) for r in (1, 2, 3)),
        encoding="utf-8",
    )
    dc_csv = tmp_path / "data_claims.csv"
    dc_csv.write_text(
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "ZH-N,trials.csv,count,,status==valid,,,8,,exact,,,Chinese case counter\n"
        "SUBJ-N,repeated.csv,nunique,subject_id,,,,8,,exact,,,Explicit n= precedence over runs\n"
        "PCT-F,trials.csv,pct,,status==valid;passed==1,status==valid,,87.5%,%,standard,,,Pct then fraction\n",
        encoding="utf-8",
    )
    claims = load_data_claims(dc_csv)

    clean_ms = tmp_path / "clean.md"
    clean_ms.write_text(
        "本研究纳入有效样本共8例。 <!-- pr:claim=ZH-N -->\n"
        "Eight independent subjects (n = 8) completed 3 runs. <!-- pr:claim=SUBJ-N -->\n"
        "Pass rate was 87.5% (7/8). <!-- pr:claim=PCT-F -->\n",
        encoding="utf-8",
    )
    rep_ok = audit_data_claims(claims, base_dir=tmp_path, manuscript=parse_manuscript(clean_ms))
    assert rep_ok.findings == []

    bug_ms = tmp_path / "bug.md"
    bug_ms.write_text(
        "本研究纳入有效样本共7例。 <!-- pr:claim=ZH-N -->\n"
        "Pass rate was 87.5% (6/8). <!-- pr:claim=PCT-F -->\n",
        encoding="utf-8",
    )
    rep_bug = audit_data_claims(claims, base_dir=tmp_path, manuscript=parse_manuscript(bug_ms))
    ids = [f.rule_id for f in rep_bug.findings]
    assert ids.count("DAT-004") == 2


def test_v071_signed_sample_size_counterexamples(tmp_path: Path) -> None:
    """Fix 1: Signed sample sizes (e.g. 'n = -4', '-4 samples', Unicode minus, ZH) must NOT drop '-'."""
    from paperrigor.data_claims import audit_data_claims, load_data_claims
    from paperrigor.parsers import parse_manuscript

    (tmp_path / "four.csv").write_text(
        "id,val\n1,10\n2,20\n3,30\n4,40\n",
        encoding="utf-8",
    )
    dc_csv = tmp_path / "data_claims.csv"
    dc_csv.write_text(
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "C-NEG,four.csv,count,,,,,4,,exact,,,Dots counterexample n = -4\n"
        "C-UNI,four.csv,count,,,,,4,,exact,,,Unicode minus n = −4\n"
        "C-BARE,four.csv,count,,,,,4,,exact,,,Bare signed -4 samples\n"
        "C-ZH,four.csv,count,,,,,4,,exact,,,Chinese signed -4例\n"
        "C-HYPH,four.csv,count,,,,,4,,exact,,,Hyphenated day-4 should not match as count 4\n"
        "C-DEC,four.csv,count,,,,,4,,exact,,,Decimal 4.5 samples should not match as count 4\n"
        "C-POS,four.csv,count,,,,,4,,exact,,,Clean positive n = 4\n",
        encoding="utf-8",
    )
    claims = load_data_claims(dc_csv)
    ms = tmp_path / "ms.md"
    ms.write_text(
        "We included n = -4 samples. <!-- pr:claim=C-NEG -->\n"
        "We included n = \u22124 samples. <!-- pr:claim=C-UNI -->\n"
        "We tested -4 samples in total. <!-- pr:claim=C-BARE -->\n"
        "本研究纳入样本共-4例。 <!-- pr:claim=C-ZH -->\n"
        "We collected day-4 samples at baseline. <!-- pr:claim=C-HYPH -->\n"
        "The cohort averaged 4.5 samples per batch. <!-- pr:claim=C-DEC -->\n"
        "We included n = 4 samples. <!-- pr:claim=C-POS -->\n",
        encoding="utf-8",
    )
    rep = audit_data_claims(claims, base_dir=tmp_path, manuscript=parse_manuscript(ms))
    ms_verifs = {
        v["claim_id"]: v
        for v in rep.metrics["verifications"]
        if v.get("binding") != "manifest"
    }
    findings_by_id: dict[str, list] = {}
    for f in rep.findings:
        # Finding messages begin with "Claim <ID> ..."
        parts = f.message.split()
        if len(parts) >= 2 and parts[0] == "Claim":
            findings_by_id.setdefault(parts[1].rstrip(":"), []).append(f)

    # Exact Dots counterexample: n = -4 must be extracted as -4 and fail with DAT-004 (P0)
    assert ms_verifs["C-NEG"]["status"] == "MISMATCH"
    assert any(f.rule_id == "DAT-004" and f.severity.value == "P0" and "-4" in f.message for f in findings_by_id["C-NEG"])

    # Unicode minus −4 and bare -4 samples and Chinese -4例 must also fail with DAT-004
    for cid in ("C-UNI", "C-BARE", "C-ZH"):
        assert ms_verifs[cid]["status"] == "MISMATCH", cid
        assert any(f.rule_id == "DAT-004" and "-4" in f.message for f in findings_by_id[cid]), cid

    # Hyphenated modifier 'day-4 samples' and decimal '4.5 samples' must NOT silently pass as count 4
    for cid in ("C-HYPH", "C-DEC"):
        assert cid in findings_by_id, f"{cid} should not silently pass"
        assert any(f.rule_id in ("DAT-003", "DAT-004", "DAT-005") for f in findings_by_id[cid]), cid

    # Clean positive n = 4 still passes
    assert ms_verifs["C-POS"]["status"] == "PASS"
    assert "C-POS" not in findings_by_id


def test_v071_composite_op_custom_manuscript_pattern_no_crash(tmp_path: Path) -> None:
    """Fix 2: Custom manuscript_pattern on composite ops (mean_sd, range, median_iqr, pct) never raises KeyError."""
    import json
    from paperrigor.cli import main as cli_main
    from paperrigor.data_claims import audit_data_claims, load_data_claims
    from paperrigor.mcp_server import handle_mcp_request
    from paperrigor.parsers import parse_manuscript

    (tmp_path / "vals.csv").write_text(
        "id,x,passed\n"
        "1,1.2,yes\n"
        "2,1.5,yes\n"
        "3,1.8,no\n"
        "4,1.5,no\n",
        encoding="utf-8",
    )
    # Sample mean = 1.5, sample SD = sqrt((0.09+0+0.09+0)/3) = sqrt(0.06) ≈ 0.24494897 -> 0.24
    # min=1.2, max=1.8; median=1.5, q1=1.425, q3=1.575
    dc_incomplete = tmp_path / "claims_incomplete.csv"
    dc_incomplete.write_text(
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "M-SINGLE,vals.csv,mean_sd,x,,,,1.5 ± 0.24,,standard,,mean was ([0-9.]+),Dots counterexample single-group pattern\n"
        "R-SINGLE,vals.csv,range,x,,,,1.2--1.8,,standard,,from ([0-9.]+),Incomplete range pattern\n"
        "Q-SINGLE,vals.csv,median_iqr,x,,,,1.5 (1.43-1.58),,standard,,median ([0-9.]+),Incomplete median_iqr pattern\n"
        "P-BAD,vals.csv,pct,,passed==yes,,,50%,,standard,,rate ([a-z]+),Non-numeric pct pattern\n",
        encoding="utf-8",
    )
    ms_inc = tmp_path / "ms_inc.md"
    ms_inc.write_text(
        "The mean was 1.5 ± 0.26. <!-- pr:claim=M-SINGLE -->\n"
        "Values went from 1.2 to 1.8. <!-- pr:claim=R-SINGLE -->\n"
        "The median 1.5 (IQR 1.43-1.58) was stable. <!-- pr:claim=Q-SINGLE -->\n"
        "The rate high was observed. <!-- pr:claim=P-BAD -->\n",
        encoding="utf-8",
    )

    # 1) Direct Python API: structured DAT-002 P0 findings, zero KeyError/ValueError escape
    rep = audit_data_claims(
        load_data_claims(dc_incomplete),
        base_dir=tmp_path,
        manuscript=parse_manuscript(ms_inc),
    )
    assert len(rep.findings) == 4
    assert all(f.rule_id == "DAT-002" and f.severity.value == "P0" for f in rep.findings)
    assert all("manuscript_pattern" in f.message for f in rep.findings)

    # 2) CLI check: clean exit code 1 (P0 found), valid JSON output, zero traceback
    out_json = tmp_path / "cli_out.json"
    rc = cli_main([
        "data",
        "check",
        str(dc_incomplete),
        "--manuscript", str(ms_inc),
        "--format", "json",
        "--output", str(out_json),
    ])
    assert rc == 1
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["summary"]["P0"] == 4
    assert all(f["rule_id"] == "DAT-002" for f in payload["findings"])

    # 3) MCP check: clean JSON-RPC result, zero unhandled exception
    mcp_resp = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 710,
            "method": "tools/call",
            "params": {
                "name": "audit_data_claims",
                "arguments": {
                    "data_claims_path": str(dc_incomplete),
                    "manuscript_path": str(ms_inc),
                },
            },
        }
    )
    assert mcp_resp is not None and "result" in mcp_resp
    assert mcp_resp["result"].get("isError", False) is False
    mcp_data = json.loads(mcp_resp["result"]["content"][0]["text"])
    assert mcp_data["summary"]["P0"] == 4

    # 4) Valid composite custom patterns (2-group positional, named groups, and composite single-span)
    dc_valid = tmp_path / "claims_valid.csv"
    dc_valid.write_text(
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "M-POS2,vals.csv,mean_sd,x,,,,1.50 ± 0.24,,standard,,mean was ([0-9.]+) ± ([0-9.]+),Two positional groups\n"
        "M-NAMED,vals.csv,mean_sd,x,,,,1.50 ± 0.24,,standard,,mean was (?P<mean>[0-9.]+) ± (?P<sd>[0-9.]+),Named groups\n"
        "M-SPAN,vals.csv,mean_sd,x,,,,1.50 ± 0.24,,standard,,mean was ([0-9.]+ ± [0-9.]+),Composite span group\n"
        "M-MISMATCH,vals.csv,mean_sd,x,,,,1.50 ± 0.24,,standard,,mean was ([0-9.]+) ± ([0-9.]+),Two positional groups catching SD mismatch\n"
        "R-POS2,vals.csv,range,x,,,,1.2--1.8,,standard,,from ([0-9.]+) to ([0-9.]+),Two positional groups for range\n"
        "P-POS3,vals.csv,pct,,passed==yes,,,50% (2/4),%,standard,,pass ([0-9.]+)% \\((\\d+)/(\\d+)\\),Three positional groups for pct\n",
        encoding="utf-8",
    )
    ms_valid = tmp_path / "ms_valid.md"
    ms_valid.write_text(
        "The mean was 1.50 ± 0.24. <!-- pr:claim=M-POS2 -->\n"
        "The mean was 1.50 ± 0.24. <!-- pr:claim=M-NAMED -->\n"
        "The mean was 1.50 ± 0.24. <!-- pr:claim=M-SPAN -->\n"
        "The mean was 1.50 ± 0.26. <!-- pr:claim=M-MISMATCH -->\n"
        "Values ranged from 1.2 to 1.8. <!-- pr:claim=R-POS2 -->\n"
        "Group pass 50% (2/4). <!-- pr:claim=P-POS3 -->\n",
        encoding="utf-8",
    )
    rep_valid = audit_data_claims(
        load_data_claims(dc_valid),
        base_dir=tmp_path,
        manuscript=parse_manuscript(ms_valid),
    )
    ms_verifs_v = {
        v["claim_id"]: v
        for v in rep_valid.metrics["verifications"]
        if v.get("binding") != "manifest"
    }
    assert ms_verifs_v["M-POS2"]["status"] == "PASS"
    assert ms_verifs_v["M-NAMED"]["status"] == "PASS"
    assert ms_verifs_v["M-SPAN"]["status"] == "PASS"
    assert ms_verifs_v["R-POS2"]["status"] == "PASS"
    assert ms_verifs_v["P-POS3"]["status"] == "PASS"
    # M-MISMATCH must fail with DAT-004 (SD 0.26 vs computed 0.24)
    assert ms_verifs_v["M-MISMATCH"]["status"] == "MISMATCH"
    assert len(rep_valid.findings) == 1
    assert rep_valid.findings[0].rule_id == "DAT-004"


def test_v071_pct_numerator_scoped_within_denominator_filter(tmp_path: Path) -> None:
    """Fix 3: op='pct' applies filter within denominator_filter (intersection), preventing out-of-group leakage."""
    from paperrigor.data_claims import audit_data_claims, compute_from_source, load_data_claims
    from paperrigor.parsers import parse_manuscript

    (tmp_path / "groups.csv").write_text(
        "id,group,passed\n"
        "1,alpha,yes\n"
        "2,alpha,no\n"
        "3,beta,yes\n"
        "4,beta,no\n",
        encoding="utf-8",
    )
    # Direct computation: alpha has 2 rows, 1 yes -> 1/2 = 50% (NOT 2/2 = 100%)
    res_scoped = compute_from_source(
        tmp_path / "groups.csv",
        op="pct",
        row_filter="passed==yes",
        denominator_filter="group==alpha",
    )
    assert res_scoped["numerator"] == 1
    assert res_scoped["denominator"] == 2
    assert float(res_scoped["value"]) == 50.0

    # Backward compatibility: repeating group==alpha in filter yields identical 1/2 = 50%
    res_redundant = compute_from_source(
        tmp_path / "groups.csv",
        op="pct",
        row_filter="group==alpha;passed==yes",
        denominator_filter="group==alpha",
    )
    assert res_redundant["numerator"] == 1
    assert res_redundant["denominator"] == 2
    assert float(res_redundant["value"]) == 50.0

    # Exact Dots counterexample: claiming 100% for alpha MUST fail with DAT-004 (P0), while 50% (1/2) passes
    dc_csv = tmp_path / "data_claims.csv"
    dc_csv.write_text(
        "claim_id,source_file,op,column,filter,denominator_filter,source_unit,reported_value,reported_unit,rounding_mode,manuscript_anchor,manuscript_pattern,notes\n"
        "PCT-WRONG,groups.csv,pct,,passed==yes,group==alpha,,100%,%,standard,,,Dots counterexample wrong 100%\n"
        "PCT-RIGHT,groups.csv,pct,,passed==yes,group==alpha,,50% (1/2),%,standard,,,Correct alpha 1/2 (50%)\n"
        "PCT-ALL,groups.csv,pct,,passed==yes,,,50% (2/4),%,standard,,,No denominator_filter uses all rows\n",
        encoding="utf-8",
    )
    ms = tmp_path / "ms.md"
    ms.write_text(
        "In group alpha, pass rate reached 100%. <!-- pr:claim=PCT-WRONG -->\n"
        "In group alpha, pass rate was 50% (1/2). <!-- pr:claim=PCT-RIGHT -->\n"
        "Overall pass rate was 50% (2/4). <!-- pr:claim=PCT-ALL -->\n",
        encoding="utf-8",
    )
    rep = audit_data_claims(load_data_claims(dc_csv), base_dir=tmp_path, manuscript=parse_manuscript(ms))
    ms_verifs = {
        v["claim_id"]: v
        for v in rep.metrics["verifications"]
        if v.get("binding") != "manifest"
    }
    assert ms_verifs["PCT-WRONG"]["status"] == "MISMATCH"
    assert ms_verifs["PCT-RIGHT"]["status"] == "PASS"
    assert ms_verifs["PCT-ALL"]["status"] == "PASS"
    # PCT-WRONG fails both manifest check (100% != 50%) and manuscript_tag check (100% != 50%)
    assert len(rep.findings) == 2
    assert all(f.rule_id == "DAT-004" and f.severity.value == "P0" for f in rep.findings)
    assert all("1/2" in f.suggestion or "50" in f.message for f in rep.findings)


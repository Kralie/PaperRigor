"""Comprehensive v0.8.0 tests: subtraction-first AI-draft verification, consistency, zero-CSV checklist, metrics.json, and recman bridge."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from paperrigor.bibtex import parse_bibtex_text
from paperrigor.bridge import audit_recman_bridge, load_recman_bridge, parse_recman_bridge_text
from paperrigor.cli import build_parser, main
from paperrigor.consistency import audit_manuscript_consistency
from paperrigor.data_claims import (
    audit_metrics_json,
    build_data_audit_sheet,
    parse_data_claims_text,
    parse_metrics_json_text,
    render_data_audit_sheet,
)
from paperrigor.evidence import parse_evidence_ledger_text
from paperrigor.mcp_server import handle_mcp_request
from paperrigor.models import Severity
from paperrigor.parsers import parse_manuscript, parse_markdown_text
from paperrigor.reading import audit_citation_epistemic_alignment, parse_citation_strength_csv
from paperrigor.registry import verify_bibtex_entries_online
from paperrigor.reporters import render_json, render_markdown
from paperrigor.rules import audit_manuscript, get_all_rules_catalog


REPO_ROOT = Path(__file__).resolve().parent.parent
AI_EX = REPO_ROOT / "examples" / "ai_draft_revision"


# ---------------------------------------------------------------------------
# 1. Normal clean drafts (EN & ZH): false-positive resistance
# ---------------------------------------------------------------------------

def test_clean_english_normal_draft_zero_false_positives() -> None:
    """Normal EN manuscript with subgroups, attrition, prior-work n, bootstrap, rounding & SI conversion has 0 CON-* FP."""
    md = (
        "# Thermal Micro-Flow Sensor Characterization\n\n"
        "## Abstract\n"
        "We evaluated 40 sensor units (n = 40) across controlled flow conditions. "
        "Mean response time was 12.4 ms with classification accuracy of 94.2% and AUROC of 0.93.\n\n"
        "## Methods\n"
        "A total of n = 40 units were enrolled and split equally into a calibration subgroup (n = 20) "
        "and a validation subgroup (n = 20). Three defective chips (n = 3) were excluded prior to testing, "
        "and n = 2 channels were lost to follow-up during thermal cycling. "
        "Following earlier pilot reports [chen2022] (n = 120), we ran n = 1000 bootstrap iterations.\n\n"
        "## Results\n"
        "Across all n = 40 units, the measured response time was 12.42 ± 0.25 ms (0.0124 s), "
        "achieving an accuracy of 94.21% and AUROC of 0.931 (Figure 1). "
        "The baseline reference model achieved an accuracy of 85.0%.\n\n"
        "Figure 1: Response time across the full cohort (n = 40), showing 12.42 ± 0.25 ms.\n\n"
        "## Discussion\n"
        "Our prototype maintained stable response across all n = 40 tested sensors. "
        "Earlier observational studies [chen2022] suggest that thermal drift may increase under humidity.\n"
    )
    ms = parse_markdown_text(md, filename="normal_en.md")
    findings, metrics = audit_manuscript_consistency(ms)
    assert findings == [], f"Unexpected consistency FP on clean EN draft: {findings}"
    assert metrics["checks_run"] >= 1


def test_clean_chinese_normal_draft_zero_false_positives() -> None:
    """Normal ZH manuscript with subgroups, exclusions, prior study n, and coarser rounding has 0 CON-* FP."""
    md = (
        "# 微型热流传感器稳定性研究\n\n"
        "## 摘要\n"
        "本研究共纳入40例传感器样本（n = 40），测得平均响应时间为 12.4 ms，准确率为 94.2%。\n\n"
        "## 实验方法\n"
        "研究共测试 n = 40 个样本，分为对照组（n = 20）与实验组（n = 20），剔除3例（n = 3）封装异常样本。"
        "参考既往文献（n = 120）设置参数，并进行 n = 1000 次自助重采样。\n\n"
        "## 结果与讨论\n"
        "在全部 n = 40 个样本中，实测响应时间为 12.42 ± 0.25 ms，准确率为 94.2%（见图1）。\n\n"
        "图1 传感器在全部样本（n = 40）上的响应时间分布（12.42 ± 0.25 ms）。\n"
    )
    ms = parse_markdown_text(md, filename="normal_zh.md")
    findings, _ = audit_manuscript_consistency(ms)
    assert findings == [], f"Unexpected consistency FP on clean ZH draft: {findings}"


# ---------------------------------------------------------------------------
# 2. Multi-round AI revision errors: CON-001, CON-002, CON-003 recall & guards
# ---------------------------------------------------------------------------

def test_multi_round_ai_revision_catches_con_001_002_003() -> None:
    """Multi-round AI revision leaving stale Abstract n, stale Figure 1 caption, tag drift, and headline drift."""
    md = (
        "# Revised Sensor Study\n\n"
        "## Abstract\n"
        "We evaluated n = 8 sensor prototypes. "
        "Mean response time was <!-- pr:metric=resp_time -->12.4 ms<!-- /pr:metric --> "
        "and overall accuracy reached 94.2%.\n\n"
        "## Methods\n"
        "After adding four batch-2 units, our final cohort comprised n = 12 prototypes.\n\n"
        "## Results\n"
        "Across n = 12 prototypes, mean response time was <!-- pr:metric=resp_time -->14.1 ± 0.30 ms<!-- /pr:metric --> "
        "(Figure 1), while overall accuracy dropped to 88.5%.\n\n"
        "Figure 1: Sensor response across n = 8 prototypes (12.42 ± 0.25 ms).\n\n"
        "## Conclusion\n"
        "The device achieved 88.5% accuracy across n = 12 prototypes.\n"
    )
    ms = parse_markdown_text(md, filename="ai_rev_drift.md")
    findings, _ = audit_manuscript_consistency(ms)
    by_rule = {}
    for f in findings:
        by_rule.setdefault(f.rule_id, []).append(f)

    assert "CON-001" in by_rule
    assert any(f.severity == Severity.P0 for f in by_rule["CON-001"])
    assert "CON-002" in by_rule
    assert any(f.severity == Severity.P0 and "Figure 1" in f.message for f in by_rule["CON-002"])
    assert "CON-003" in by_rule
    assert any(f.severity == Severity.P0 and "resp_time" in f.message for f in by_rule["CON-003"])
    assert any(f.severity == Severity.P1 and "accuracy" in f.message.lower() for f in by_rule["CON-003"])


def test_con_003_multi_tag_same_sentence_isolation_and_no_cross_metric_fp() -> None:
    """Two different pr:metric tags in the same sentence must not cross-contaminate each other."""
    md = (
        "## Abstract\n"
        "We achieved <!-- pr:metric=resp_time -->12.4 ms<!-- /pr:metric --> response time and "
        "<!-- pr:metric=pass_rate -->87.5%<!-- /pr:metric --> pass rate, with precision of 91.0%.\n\n"
        "## Results\n"
        "The system recorded <!-- pr:metric=resp_time -->12.42 ms<!-- /pr:metric --> response time and "
        "<!-- pr:metric=pass_rate -->87.5%<!-- /pr:metric --> pass rate; sensitivity was 84.0%.\n"
    )
    ms = parse_markdown_text(md, filename="multi_tag_clean.md")
    findings, _ = audit_manuscript_consistency(ms)
    assert findings == [], f"Unexpected FP on multi-tag sentence or distinct metrics: {findings}"


# ---------------------------------------------------------------------------
# 3. Citation verification, missing DOI, non-DOI exemption, and CIT-005
# ---------------------------------------------------------------------------

def test_online_verification_missing_doi_vs_non_doi_and_coverage() -> None:
    """Missing DOI on @article emits BIB-017 (P2, never BIB-013 P0); @book/@phdthesis/@misc are exempted."""
    bib_text = """
@article{verified2022,
  author = {Alice Lee},
  title = {Thermal Flow Sensing},
  journal = {Sensors},
  year = {2022},
  doi = {10.1000/ok.2022}
}
@article{nodoi2023,
  author = {Bo Chen},
  title = {Local Bench Protocol},
  journal = {Measurement Notes},
  year = {2023}
}
@book{textbook2019,
  author = {Clara Lin},
  title = {Fundamentals of Microfluidics},
  publisher = {Academic Press},
  year = {2019}
}
@phdthesis{thesis2021,
  author = {David Wu},
  title = {Drift Compensation in Micro Sensors},
  school = {State University},
  year = {2021}
}
@misc{inprep2026,
  author = {Eva Park},
  title = {Next-Gen Array},
  year = {2026},
  note = {submitted}
}
"""
    entries = parse_bibtex_text(bib_text)

    def mock_fetcher(url: str, timeout: float, mailto: str) -> tuple[int, dict[str, Any] | None]:
        if "10.1000%2Fok.2022" in url:
            if "crossref" in url:
                return 200, {"message": {"title": ["Thermal Flow Sensing"], "issued": {"date-parts": [[2022]]}}}
            return 200, {"display_name": "Thermal Flow Sensing", "publication_year": 2022, "is_retracted": False}
        return 404, None

    findings, summary = verify_bibtex_entries_online(entries, fetcher=mock_fetcher)
    assert summary["counts"] == {
        "verified": 1,
        "retracted": 0,
        "not_found": 0,
        "mismatch": 0,
        "unverified": 0,
        "skipped_no_doi": 1,
        "skipped_non_doi_type": 3,
    }
    by_key = {r["key"]: r for r in summary["results"]}
    assert by_key["verified2022"]["status"] == "VERIFIED"
    assert by_key["nodoi2023"]["status"] == "MISSING_DOI"
    assert by_key["textbook2019"]["status"] == "SKIPPED_NON_DOI_TYPE"
    assert by_key["thesis2021"]["status"] == "SKIPPED_NON_DOI_TYPE"
    assert by_key["inprep2026"]["status"] == "SKIPPED_NON_DOI_TYPE"
    assert summary["verification_coverage"]["missing_doi_blind_spot"] == 1
    assert summary["verification_coverage"]["skipped_non_doi_type"] == 3
    assert summary["verification_coverage"]["all_doi_eligible_verified"] is False

    # Exactly 1 finding: BIB-017 P2 on nodoi2023; NEVER BIB-013 P0
    assert len(findings) == 1
    assert findings[0].rule_id == "BIB-017"
    assert findings[0].severity == Severity.P2
    assert "nodoi2023" in findings[0].message
    assert not any(f.rule_id == "BIB-013" for f in findings)


def test_offline_and_online_verification_coverage_never_claims_blind_pass() -> None:
    """Offline audit reports verification_coverage.fully_verified == False and lists unchecked areas."""
    ms = parse_markdown_text(
        "## Abstract\nWe tested n = 10 sensors [@nodoi2023].\n",
        filename="offline.md",
    )
    bib = parse_bibtex_text("@article{nodoi2023, author={Bo Chen}, title={Bench}, journal={J}, year={2023}}")
    rep = audit_manuscript(ms, bib_entries=bib, profile_name="ai_draft")
    cov = rep.metrics["verification_coverage"]
    assert cov["fully_verified"] is False
    assert any("online" in u.lower() for u in cov["unchecked_areas"])
    md_out = render_markdown(rep)
    assert "Verification Coverage" in md_out


def test_cit_005_three_col_csv_l3_l1_and_l4_l2_with_hedge_negation_self_guards() -> None:
    """3-column citation_strength.csv catches L3->L1 and unhedged L4->L2 while respecting hedge/negation/self guards."""
    csv_3col = (
        "citekey,max_strength,source_quote_or_note\n"
        "obs2022,L3,Cross-sectional observational correlation only\n"
        "pilot2023,L4,Single-lab feasibility note without controlled comparator\n"
        "rct2021,L1,Double-blind randomized controlled trial\n"
    )
    notes = parse_citation_strength_csv(csv_3col)
    assert len(notes) == 3
    assert {n.citekey: n.epistemic_level for n in notes} == {
        "obs2022": "L3",
        "pilot2023": "L4",
        "rct2021": "L1",
    }

    # Alias header epistemic_level also works
    alias_notes = parse_citation_strength_csv("citekey,epistemic_level,note\nobs2022,L3,Observational\n")
    assert len(alias_notes) == 1 and alias_notes[0].epistemic_level == "L3"

    md = (
        "## Introduction\n"
        "Earlier work [@obs2022] proves that humidity directly causes drift.\n"
        "Another study [@pilot2023] showed that ceramic coatings eliminated thermal error.\n"
        "However, [@pilot2023] may suggest a preliminary trend under dry air.\n"
        "Crucially, [@obs2022] did not prove a causal mechanism.\n"
        "Our controlled calibration fixture proves stable operation using the connector from [@obs2022].\n"
        "Prior trials [@rct2021] established that dual-bridge compensation reduces offset.\n"
    )
    ms = parse_markdown_text(md, filename="epistemic.md")
    findings = audit_citation_epistemic_alignment(ms, notes)
    cit005 = [f for f in findings if f.rule_id == "CIT-005"]
    assert len(cit005) == 2, f"Expected exactly 2 CIT-005 findings, got: {cit005}"
    msgs = " | ".join(f.message for f in cit005)
    assert "obs2022" in msgs and "L3" in msgs
    assert "pilot2023" in msgs and "L4" in msgs


# ---------------------------------------------------------------------------
# 4. Zero-CSV L0 audit-sheet & L1 metrics.json
# ---------------------------------------------------------------------------

def test_zero_csv_audit_sheet_cli_and_mcp(tmp_path: Path, capsys: Any) -> None:
    """L0 data audit-sheet builds a verifiable manual checklist without CSV and preserves multi-char units like ms."""
    ms_file = tmp_path / "draft.md"
    ms_file.write_text(
        "# Draft\n\n"
        "## Abstract\n"
        "We tested n = 12 devices, achieving <!-- pr:metric=resp_time -->12.4 ms<!-- /pr:metric --> "
        "and 94.2% accuracy (p = 0.004).\n\n"
        "## Results\n"
        "Mean latency was 12.42 ± 0.25 ms across range 11.9–12.9 ms (Figure 1).\n",
        encoding="utf-8",
    )
    ms = parse_manuscript(ms_file)
    sheet = build_data_audit_sheet(ms)
    assert sheet["total_items"] >= 4
    md_sheet = render_data_audit_sheet(sheet, fmt="markdown")
    csv_sheet = render_data_audit_sheet(sheet, fmt="csv")
    json_sheet = json.loads(render_data_audit_sheet(sheet, fmt="json"))
    assert "Data Audit Checklist (L0 Zero-CSV)" in md_sheet
    assert "`12.42 ± 0.25 ms`" in md_sheet  # regression guard: ms must not truncate to m
    assert "`11.9–12.9 ms`" in md_sheet
    assert "item_id,section,file,line,category" in csv_sheet
    assert json_sheet["total_items"] == sheet["total_items"]

    # CLI data audit-sheet
    out_md = tmp_path / "sheet.md"
    assert main(["data", "audit-sheet", str(ms_file), "--format", "markdown", "-o", str(out_md)]) == 0
    capsys.readouterr()
    assert out_md.is_file() and "resp_time" in out_md.read_text(encoding="utf-8")

    # MCP audit_data_claims(mode="audit_sheet")
    res = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "audit_data_claims",
            "arguments": {"mode": "audit_sheet", "manuscript_path": str(ms_file), "sheet_format": "markdown"},
        },
    })
    assert res is not None
    payload = res["result"]["structuredContent"]
    assert payload["mode"] == "audit_sheet"
    assert payload["total_items"] >= 4
    assert "rendered_sheet" in payload and "resp_time" in payload["rendered_sheet"]


def test_l1_metrics_json_all_ops_unit_mismatch_and_local_isolation(tmp_path: Path) -> None:
    """L1 metrics.json verifies count, value, mean_sd, median_iqr, range, pct, default rounding_mode, and local tag isolation."""
    metrics_payload = {
        "sample_n": {"op": "count", "value": 12},  # intentionally omits rounding_mode to test default='standard'
        "resp_time": {"op": "mean_sd", "mean": 12.42, "sd": 0.25, "unit": "ms"},
        "latency_med": {"op": "median_iqr", "median": 12.4, "q1": 12.1, "q3": 12.7, "unit": "ms"},
        "temp_span": {"op": "range", "min": 20.0, "max": 60.0, "unit": "C"},
        "pass_rate": {"op": "pct", "value": 87.5, "unit": "%"},
        "gain": {"op": "value", "value": 0.0124, "unit": "s"},
    }
    specs = parse_metrics_json_text(json.dumps(metrics_payload))
    assert len(specs) == 6
    assert specs["sample_n"].rounding_mode == "standard"

    # Clean manuscript with two tags on one line + SI conversion (0.0124 s == 12.4 ms)
    clean_md = (
        "## Results\n"
        "We evaluated <!-- pr:metric=sample_n -->n = 12<!-- /pr:metric --> units with "
        "<!-- pr:metric=resp_time -->12.4 ± 0.3 ms<!-- /pr:metric --> response time.\n"
        "Median latency was <!-- pr:metric=latency_med -->12.4 (12.1-12.7) ms<!-- /pr:metric --> across "
        "<!-- pr:metric=temp_span -->20.0–60.0 °C<!-- /pr:metric -->.\n"
        "Pass rate was <!-- pr:metric=pass_rate -->87.5%<!-- /pr:metric --> and delay was "
        "<!-- pr:metric=gain -->12.4 ms<!-- /pr:metric -->.\n"
    )
    clean_rep = audit_metrics_json(specs, parse_markdown_text(clean_md, filename="m_clean.md"))
    assert clean_rep.findings == [], f"Unexpected findings on clean metrics.json: {clean_rep.findings}"
    assert clean_rep.metrics["checks_passed"] >= 6

    # Bug manuscript: wrong count (DAT-004), wrong value (DAT-004), wrong unit pp vs % (DAT-003)
    bug_md = (
        "## Results\n"
        "We evaluated <!-- pr:metric=sample_n -->n = 9<!-- /pr:metric --> units with "
        "<!-- pr:metric=resp_time -->14.5 ± 0.3 ms<!-- /pr:metric --> response time.\n"
        "Pass rate was <!-- pr:metric=pass_rate -->87.5 pp<!-- /pr:metric -->.\n"
    )
    bug_rep = audit_metrics_json(specs, parse_markdown_text(bug_md, filename="m_bug.md"))
    by_rule = {f.rule_id for f in bug_rep.findings}
    assert "DAT-004" in by_rule
    assert "DAT-003" in by_rule
    assert all(f.severity == Severity.P0 for f in bug_rep.findings if f.rule_id in {"DAT-003", "DAT-004"})


# ---------------------------------------------------------------------------
# 5. Lightweight decoupled recman bridge (BRG-001..004)
# ---------------------------------------------------------------------------

def test_recman_bridge_scoping_multihop_cycle_freshness_live_hash_and_path_traversal(tmp_path: Path) -> None:
    """Verify exact 12-col recman v0.6 CSV schema, scoping, archived-version suppression, multi-hop/cycle, freshness, and live hash."""
    recman_root = tmp_path / "recman_repo"
    recman_root.mkdir()
    good_file = recman_root / "records" / "cal_v2.csv"
    good_file.parent.mkdir(parents=True)
    good_file.write_bytes(b"id,val\n1,12.4\n")
    good_sha12 = hashlib.sha256(good_file.read_bytes()).hexdigest()[:12]

    drifted_file = recman_root / "records" / "drift.csv"
    drifted_file.write_bytes(b"id,val\n1,99.9\n")

    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    fresh_iso = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    stale_iso = (now - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Exact 12 recman v0.6 columns + optional manuscript_scope, exported_at_utc
    bridge_csv = (
        "file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256_12,supersedes,record_status,sync_status,superseded_by,manuscript_scope,exported_at_utc\n"
        f"F001,EV-ACTIVE,lee2022,Calibrated Data,v2,2026-05-01,records/cal_v2.csv,{good_sha12},EV-V2,active,synced,,paperA,{fresh_iso}\n"
        f"F002,EV-V1,lee2022,Old v1,v1,2026-03-01,records/cal_v1.csv,111111111111,,superseded,synced,EV-V2,paperA,{fresh_iso}\n"
        f"F003,EV-V2,lee2022,Old v2,v2,2026-04-01,records/cal_v2.csv,222222222222,EV-V1,superseded,synced,EV-ACTIVE,paperA,{fresh_iso}\n"
        f"F004,EV-CYC-A,,Cycle A,v1,2026-04-01,records/cal_v2.csv,{good_sha12},,superseded,synced,EV-CYC-B,,{fresh_iso}\n"
        f"F005,EV-CYC-B,,Cycle B,v1,2026-04-02,records/cal_v2.csv,{good_sha12},,superseded,synced,EV-CYC-A,,{fresh_iso}\n"
        f"F006,EV-DRIFT,,Drifted File,v1,2026-05-01,records/drift.csv,aaaaaaaaaaaa,,active,synced,,,{fresh_iso}\n"
        f"F007,EV-TRAV,,Escape Attempt,v1,2026-05-01,../../etc/passwd,bbbbbbbbbbbb,,active,synced,,,{fresh_iso}\n"
        f"F008,EV-OTHER,,Paper B Superseded,v1,2026-01-01,records/other.csv,cccccccccccc,,superseded,unsynced,EV-OTHER-2,paperB,{fresh_iso}\n"
    )
    rows, meta = parse_recman_bridge_text(bridge_csv)
    assert len(rows) == 8

    # 1. Clean paper citing lee2022 + EV-ACTIVE -> 0 findings in manuscript scope
    # (EV-V1 & EV-V2 are archived history superseded by EV-ACTIVE; EV-OTHER belongs to paperB)
    clean_ms = parse_markdown_text(
        "## Results\nCalibrated run [@lee2022] <!-- pr:recman=EV-ACTIVE -->passed<!-- /pr:recman -->.\n",
        filename="paperA.md",
    )
    rep_clean = audit_recman_bridge(
        rows,
        bridge_meta=meta,
        manuscript=clean_ms,
        recman_root=recman_root,
        scope="manuscript",
        now_utc=now,
    )
    assert rep_clean.findings == [], f"Unexpected bridge FP on scoped clean manuscript: {rep_clean.findings}"
    assert rep_clean.metrics["matched_rows"] == 1
    assert rep_clean.metrics["live_hash_checked"] == 1

    # 2. Manuscript explicitly referencing superseded multi-hop EV-V1, cycle EV-CYC-A, drifted EV-DRIFT, traversal EV-TRAV, missing EV-NONE
    bad_ms = parse_markdown_text(
        "## Results\n"
        "Old <!-- pr:recman=EV-V1 -->v1<!-- /pr:recman -->, "
        "cycle <!-- pr:recman=EV-CYC-A -->c<!-- /pr:recman -->, "
        "drift <!-- pr:recman=EV-DRIFT -->d<!-- /pr:recman -->, "
        "trav <!-- pr:recman=EV-TRAV -->t<!-- /pr:recman -->, "
        "missing <!-- pr:recman=EV-NONE -->m<!-- /pr:recman -->.\n",
        filename="paperA_bad.md",
    )
    rep_bad = audit_recman_bridge(
        rows,
        bridge_meta=meta,
        manuscript=bad_ms,
        recman_root=recman_root,
        scope="manuscript",
        now_utc=now,
    )
    by_rule: dict[str, list[Any]] = {}
    for f in rep_bad.findings:
        by_rule.setdefault(f.rule_id, []).append(f)

    assert "BRG-001" in by_rule
    brg1_msgs = " | ".join(f.message for f in by_rule["BRG-001"])
    assert "EV-NONE" in brg1_msgs
    assert "EV-TRAV" in brg1_msgs  # path traversal caught as BRG-001

    assert "BRG-002" in by_rule
    brg2_msgs = " | ".join(f.message for f in by_rule["BRG-002"])
    assert "EV-V1" in brg2_msgs and "EV-ACTIVE" in brg2_msgs  # multi-hop resolved to EV-ACTIVE
    assert "EV-CYC-A" in brg2_msgs  # cycle terminated safely

    assert "BRG-003" in by_rule
    brg3_msgs = " | ".join(f.message for f in by_rule["BRG-003"])
    assert "EV-DRIFT" in brg3_msgs  # live SHA-256 mismatch caught

    # 3. Project scope catches Paper B's EV-OTHER too
    rep_proj = audit_recman_bridge(rows, bridge_meta=meta, manuscript=clean_ms, scope="project", now_utc=now)
    assert any("EV-OTHER" in f.message for f in rep_proj.findings)

    # 4. Stale snapshot (old exported_at_utc) + manuscript scope 0 joined rows -> BRG-004 P2
    stale_csv = (
        "file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256_12,supersedes,record_status,sync_status,superseded_by,exported_at_utc\n"
        f"F001,EV-UNJOINED,,Unjoined,v1,2026-01-01,records/cal_v2.csv,{good_sha12},,active,synced,,{stale_iso}\n"
    )
    s_rows, s_meta = parse_recman_bridge_text(stale_csv)
    unrelated_ms = parse_markdown_text("## Results\nPlain text without tags.\n", filename="plain.md")
    rep_stale = audit_recman_bridge(
        s_rows,
        bridge_meta=s_meta,
        manuscript=unrelated_ms,
        scope="manuscript",
        max_age_hours=24.0,
        now_utc=now,
    )
    brg4 = [f for f in rep_stale.findings if f.rule_id == "BRG-004"]
    assert len(brg4) >= 2  # both stale snapshot AND 0 joined rows
    assert all(f.severity == Severity.P2 for f in brg4)


def test_recman_bridge_mtime_freshness_check(tmp_path: Path) -> None:
    """Bridge CSV older than manuscript mtime triggers BRG-004 P2."""
    b_path = tmp_path / "evidence_bridge.csv"
    m_path = tmp_path / "paper.md"
    b_path.write_text(
        "file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256_12,supersedes,record_status,sync_status,superseded_by\n"
        "F01,EV-01,,Data,v1,2026-05-01,data.csv,1234567890ab,,active,synced,\n",
        encoding="utf-8",
    )
    m_path.write_text("## Results\nUsing <!-- pr:recman=EV-01 -->data<!-- /pr:recman -->.\n", encoding="utf-8")
    old_t = time.time() - 7200
    os.utime(b_path, (old_t, old_t))
    rows, meta = load_recman_bridge(b_path)
    rep = audit_recman_bridge(rows, bridge_meta=meta, bridge_path=b_path, manuscript=parse_manuscript(m_path), manuscript_path=m_path)
    assert any(f.rule_id == "BRG-004" and f.severity == Severity.P2 for f in rep.findings)


# ---------------------------------------------------------------------------
# 6. --focus ai_risks, ai_draft profile, examples/ai_draft_revision, MCP & Subtraction checks
# ---------------------------------------------------------------------------

def test_focus_ai_risks_and_examples_ai_draft_revision(tmp_path: Path, capsys: Any) -> None:
    """Bundled examples/ai_draft_revision clean vs AI-drift manuscripts match expected zero-FP and full-recall behavior."""
    clean_ms = parse_manuscript(AI_EX / "manuscript_clean.md")
    drift_ms = parse_manuscript(AI_EX / "manuscript_ai_drift.md")
    bib = parse_bibtex_text((AI_EX / "references.bib").read_text(encoding="utf-8"))

    rep_clean = audit_manuscript(
        clean_ms,
        bib_entries=bib,
        reading_notes_path=AI_EX / "citation_strength.csv",
        metrics_path=AI_EX / "metrics.json",
        recman_bridge_path=AI_EX / "evidence_bridge.csv",
        profile_name="ai_draft",
        focus="ai_risks",
    )
    assert rep_clean.counts["P0"] == 0
    assert rep_clean.counts["P1"] == 0

    rep_drift = audit_manuscript(
        drift_ms,
        bib_entries=bib,
        reading_notes_path=AI_EX / "citation_strength.csv",
        metrics_path=AI_EX / "metrics.json",
        recman_bridge_path=AI_EX / "evidence_bridge.csv",
        profile_name="ai_draft",
        focus="ai_risks",
    )
    rule_ids = {f.rule_id for f in rep_drift.findings}
    assert {"CON-001", "CON-002", "CON-003", "DAT-004", "CIT-005", "BRG-002"}.issubset(rule_ids)
    assert rep_drift.counts["P0"] >= 5
    # Verify surface rule INT-001 was folded cleanly into folded_surface_findings rather than cluttering top findings
    assert rep_drift.metrics.get("folded_surface_count", 0) >= 1
    assert "INT-001" not in rule_ids

    # CLI check with --focus ai_risks, --metrics, --citation-strength, --recman-bridge
    out_json = tmp_path / "drift_report.json"
    rc = main([
        "check",
        str(AI_EX / "manuscript_ai_drift.md"),
        "--profile", "ai_draft",
        "--focus", "ai_risks",
        "--bib", str(AI_EX / "references.bib"),
        "--citation-strength", str(AI_EX / "citation_strength.csv"),
        "--metrics", str(AI_EX / "metrics.json"),
        "--recman-bridge", str(AI_EX / "evidence_bridge.csv"),
        "--format", "json",
        "-o", str(out_json),
    ])
    capsys.readouterr()
    assert rc == 1  # P0 found -> exit code 1 (threshold exceeded)
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["metrics"]["focus_mode"] == "ai_risks"
    assert data["metrics"]["verification_coverage"]["fully_verified"] is False


def test_mcp_stays_at_18_tools_and_supports_v080_arguments() -> None:
    """MCP server retains exact 18 tools (17 local, 1 opt-in online) and exposes v0.8.0 parameters."""
    tl = handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert tl is not None
    tools = tl["result"]["tools"]
    assert len(tools) == 18
    online_tools = [t["name"] for t in tools if t.get("annotations", {}).get("openWorldHint") is True]
    assert online_tools == ["verify_bibtex_online"]

    # Call audit_manuscript with v0.8.0 params via MCP
    res = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "audit_manuscript",
            "arguments": {
                "manuscript_path": str(AI_EX / "manuscript_ai_drift.md"),
                "bib_path": str(AI_EX / "references.bib"),
                "citation_strength_path": str(AI_EX / "citation_strength.csv"),
                "metrics_path": str(AI_EX / "metrics.json"),
                "recman_bridge_path": str(AI_EX / "evidence_bridge.csv"),
                "profile": "ai_draft",
                "focus": "ai_risks",
            },
        },
    })
    assert res is not None
    sc = res["result"]["structuredContent"]
    found_rules = {f["rule_id"] for f in sc["findings"]}
    assert {"CON-001", "CON-002", "CON-003", "DAT-004", "CIT-005", "BRG-002"}.issubset(found_rules)


def test_subtraction_guardrails_no_excel_parser_no_recman_import_no_default_network() -> None:
    """Verify hard subtraction boundaries: no Excel parser, no recman import, and zero top-level network imports."""
    src_dir = REPO_ROOT / "src" / "paperrigor"
    for py_file in sorted(src_dir.glob("*.py")):
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in {"openpyxl", "xlrd", "xlwings", "pandas", "recman"}, (
                        f"Forbidden import {alias.name} in {py_file.name}"
                    )
                    if py_file.name != "registry.py":
                        assert not alias.name.startswith("urllib.request"), (
                            f"Network import {alias.name} outside registry.py: {py_file.name}"
                        )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert mod not in {"openpyxl", "xlrd", "xlwings", "pandas", "recman"}, (
                    f"Forbidden from-import {mod} in {py_file.name}"
                )
                if py_file.name != "registry.py":
                    assert not mod.startswith("urllib.request"), (
                        f"Network from-import {mod} outside registry.py: {py_file.name}"
                    )
        # Ensure bridge.py stays strictly decoupled from recman
        if py_file.name == "bridge.py":
            assert "subprocess" not in source


def test_blind_review_polish_audit_sheet_h2_pvals_and_prefix_tag_con003() -> None:
    """Regression test from independent blind review: H2 sections, p-values/pp in L0 sheet, and prefix pr:metric= scoping."""
    md = (
        "# Paper Title\n\n"
        "## Abstract\n"
        "We evaluated n = 15 devices. <!-- pr:metric=peak_eff --> Peak efficiency reached 82.4% (p = 0.004).\n\n"
        "## Methods\n"
        "Subgroup improvement was +3.2 percentage points (p < 0.01).\n\n"
        "## Results\n"
        "We evaluated n = 15 devices. <!-- pr:metric=peak_eff --> Peak efficiency reached 86.9% (p = 0.002).\n"
    )
    ms = parse_markdown_text(md, filename="blind_polish.md")
    sheet = build_data_audit_sheet(ms, target_name="blind_polish.md")
    secs = {it["section"] for it in sheet["items"]}
    cats = {it["category"] for it in sheet["items"]}
    vals = [it["value_text"] for it in sheet["items"]]
    assert "Methods" in secs and "Results" in secs, f"Expected H2 sections, got {secs}"
    assert "p_value" in cats, f"Expected p_value category, got {cats}"
    assert any("p = 0.004" in v for v in vals)
    assert any("3.2 percentage points" in v for v in vals)

    con_findings, _ = audit_manuscript_consistency(ms)
    con3 = [f for f in con_findings if f.rule_id == "CON-003"]
    assert con3, f"Expected CON-003 on 82.4% vs 86.9%, got {con_findings}"
    assert any("82.4%" in f.message and "86.9%" in f.message for f in con3), [f.message for f in con3]


# ---------------------------------------------------------------------------
# 7. v0.8.1 recman 17-column full sha256 priority, contradictions & 12-col compat
# ---------------------------------------------------------------------------

_RECMAN_17_HEADER = (
    "file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256,sha256_12,"
    "supersedes,record_status,sync_status,superseded_by,manuscript_scope,exported_at_utc,category,notes\n"
)


def _flip_trailing_52(full_hex: str) -> str:
    """Keep the exact 12-hex prefix intact while corrupting the trailing 52 hex chars."""
    prefix = full_hex[:12]
    flipped_tail = "".join("0" if ch != "0" else "1" for ch in full_hex[12:])
    assert len(prefix + flipped_tail) == 64
    assert (prefix + flipped_tail)[:12] == prefix
    assert (prefix + flipped_tail) != full_hex
    return prefix + flipped_tail


def test_v081_full_sha256_priority_catches_trailing_52_corruption_and_isolates_dual_manuscripts(
    tmp_path: Path, capsys: Any
) -> None:
    """v0.8.1 regression for recman rc.2 17-col exports:
    1. Clean 17-col bridge passes with full sha256 live verification (live_full_sha256_checked == 1).
    2. Corrupting the trailing 52 hex chars of Paper A's sha256 while keeping sha256[:12] == sha256_12
       and leaving file_a.csv untouched triggers BRG-003 P0 on Paper A (CLI + API + MCP), while
       Paper B remains at 0 alerts under manuscript scope.
    """
    recman_root = tmp_path / "recman_ws"
    (recman_root / "records").mkdir(parents=True)
    file_a = recman_root / "records" / "sensor_a.csv"
    file_b = recman_root / "records" / "sensor_b.csv"
    file_a.write_bytes(b"id,val\n1,12.4\n2,12.6\n")
    file_b.write_bytes(b"id,val\n1,91.2\n2,91.8\n")

    full_a = hashlib.sha256(file_a.read_bytes()).hexdigest()
    short_a = full_a[:12]
    full_b = hashlib.sha256(file_b.read_bytes()).hexdigest()
    short_b = full_b[:12]
    now = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
    fresh_iso = (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z")

    ms_a_path = tmp_path / "paper_a.md"
    ms_b_path = tmp_path / "paper_b.md"
    ms_a_path.write_text(
        "# Paper A\n\n## Results\nCalibration table <!-- pr:recman=EV-A -->verified<!-- /pr:recman -->.\n",
        encoding="utf-8",
    )
    ms_b_path.write_text(
        "# Paper B\n\n## Results\nThermal table <!-- pr:recman=EV-B -->verified<!-- /pr:recman -->.\n",
        encoding="utf-8",
    )
    ms_a = parse_manuscript(ms_a_path)
    ms_b = parse_manuscript(ms_b_path)

    # 1. Clean 17-column bridge: both Paper A and Paper B pass cleanly with full sha256 checked
    clean_csv = (
        _RECMAN_17_HEADER
        + f"F001,EV-A,,Sensor A,v1,2026-12-27,records/sensor_a.csv,{full_a.upper()},{short_a.upper()},,active,ok,,paper_a.md,{fresh_iso},data,clean\n"
        + f"F002,EV-B,,Sensor B,v1,2026-12-27,records/sensor_b.csv,{full_b},{short_b},,active,ok,,paper_b.md,{fresh_iso},data,clean\n"
    )
    rows_clean, meta_clean = parse_recman_bridge_text(clean_csv)
    rep_a_clean = audit_recman_bridge(
        rows_clean, bridge_meta=meta_clean, manuscript=ms_a, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    rep_b_clean = audit_recman_bridge(
        rows_clean, bridge_meta=meta_clean, manuscript=ms_b, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    assert rep_a_clean.findings == []
    assert rep_b_clean.findings == []
    assert rep_a_clean.metrics["live_hash_checked"] == 1
    assert rep_a_clean.metrics["live_full_sha256_checked"] == 1
    assert rep_a_clean.metrics["out_of_scope_rows"] == 1

    # 2. Corrupt trailing 52 chars of Paper A's full sha256 while keeping first 12 identical and file_a untouched
    corrupt_full_a = _flip_trailing_52(full_a)
    corrupt_csv = (
        _RECMAN_17_HEADER
        + f"F001,EV-A,,Sensor A,v1,2026-12-27,records/sensor_a.csv,{corrupt_full_a},{short_a},,active,ok,,paper_a.md,{fresh_iso},data,corrupt_tail\n"
        + f"F002,EV-B,,Sensor B,v1,2026-12-27,records/sensor_b.csv,{full_b},{short_b},,active,ok,,paper_b.md,{fresh_iso},data,clean\n"
    )
    corrupt_bridge_path = tmp_path / "evidence_bridge_17col.csv"
    corrupt_bridge_path.write_text(corrupt_csv, encoding="utf-8")

    rows_corrupt, meta_corrupt = load_recman_bridge(corrupt_bridge_path)
    rep_a_bad = audit_recman_bridge(
        rows_corrupt, bridge_meta=meta_corrupt, manuscript=ms_a, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    rep_b_still_clean = audit_recman_bridge(
        rows_corrupt, bridge_meta=meta_corrupt, manuscript=ms_b, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    assert rep_b_still_clean.findings == [], f"Paper B should remain isolated with 0 alerts, got {rep_b_still_clean.findings}"
    assert rep_a_bad.metrics["live_full_sha256_checked"] == 1
    brg3_a = [f for f in rep_a_bad.findings if f.rule_id == "BRG-003" and f.severity == Severity.P0]
    assert len(brg3_a) == 1, f"Expected single BRG-003 P0 for trailing-52-char mismatch, got {rep_a_bad.findings}"
    assert corrupt_full_a in brg3_a[0].message and full_a in brg3_a[0].message

    # 3. Verify CLI `bridge check` returns rc == 1 and emits BRG-003 P0 on Paper A, while Paper B returns rc == 0
    cli_json = tmp_path / "bridge_a.json"
    rc = main([
        "bridge", "check", str(corrupt_bridge_path),
        "--manuscript", str(ms_a_path),
        "--recman-root", str(recman_root),
        "--scope", "manuscript",
        "--max-age-hours", "0",
        "--format", "json",
        "-o", str(cli_json),
    ])
    capsys.readouterr()
    assert rc == 1
    cli_data = json.loads(cli_json.read_text(encoding="utf-8"))
    assert any(f["rule_id"] == "BRG-003" and f["severity"] == "P0" for f in cli_data["findings"])

    cli_b_json = tmp_path / "bridge_b.json"
    rc_b = main([
        "bridge", "check", str(corrupt_bridge_path),
        "--manuscript", str(ms_b_path),
        "--recman-root", str(recman_root),
        "--scope", "manuscript",
        "--max-age-hours", "0",
        "--format", "json",
        "-o", str(cli_b_json),
    ])
    capsys.readouterr()
    assert rc_b == 0
    cli_b_data = json.loads(cli_b_json.read_text(encoding="utf-8"))
    assert not any(f["rule_id"] == "BRG-003" for f in cli_b_data["findings"])

    # 4. Verify MCP `audit_manuscript` catches it identically
    mcp_res = handle_mcp_request({
        "jsonrpc": "2.0",
        "id": 81,
        "method": "tools/call",
        "params": {
            "name": "audit_manuscript",
            "arguments": {
                "manuscript_path": str(ms_a_path),
                "recman_bridge_path": str(corrupt_bridge_path),
                "recman_root": str(recman_root),
                "recman_bridge_scope": "manuscript",
                "recman_bridge_max_age_hours": 0,
                "profile": "ai_draft",
                "focus": "ai_risks",
            },
        },
    })
    assert mcp_res is not None
    mcp_findings = mcp_res["result"]["structuredContent"]["findings"]
    assert any(f["rule_id"] == "BRG-003" and f["severity"] == "P0" for f in mcp_findings)


def test_v081_sha256_contradiction_malformed_and_12col_backward_compat(tmp_path: Path) -> None:
    """Verify:
    - sha256[:12] != sha256_12 triggers BRG-003 P0 BOTH without --recman-root and with --recman-root.
    - Malformed sha256 or sha256_12 triggers BRG-003 P0 even without --recman-root.
    - Legacy 12-column bridge (without sha256 column) and 17-column row with empty sha256 remain 100% compatible.
    """
    recman_root = tmp_path / "ws"
    (recman_root / "data").mkdir(parents=True)
    target = recman_root / "data" / "tbl.csv"
    target.write_bytes(b"k,v\na,1\n")
    actual_full = hashlib.sha256(target.read_bytes()).hexdigest()
    actual_12 = actual_full[:12]
    wrong_12 = ("0" if actual_12[0] != "0" else "1") + actual_12[1:]
    now = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
    fresh_iso = (now - timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    ms = parse_markdown_text("## Results\nChecked <!-- pr:recman=EV-1 -->table<!-- /pr:recman -->.\n", filename="p.md")

    # Case 1: Contradictory sha256[:12] != sha256_12 WITHOUT --recman-root -> BRG-003 P0
    contradict_csv = (
        _RECMAN_17_HEADER
        + f"F1,EV-1,,Tbl,v1,2026-12-27,data/tbl.csv,{actual_full},{wrong_12},,active,ok,,p.md,{fresh_iso},data,bad12\n"
    )
    rows_c, meta_c = parse_recman_bridge_text(contradict_csv)
    rep_no_root = audit_recman_bridge(rows_c, bridge_meta=meta_c, manuscript=ms, scope="manuscript", now_utc=now)
    brg3_no_root = [f for f in rep_no_root.findings if f.rule_id == "BRG-003" and f.severity == Severity.P0]
    assert len(brg3_no_root) == 1
    assert "Contradictory SHA-256 fields" in brg3_no_root[0].message

    # Case 2: Same contradiction WITH --recman-root (even though live file matches actual_full) -> STILL BRG-003 P0
    rep_with_root = audit_recman_bridge(
        rows_c, bridge_meta=meta_c, manuscript=ms, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    assert any(
        f.rule_id == "BRG-003" and f.severity == Severity.P0 and "Contradictory SHA-256 fields" in f.message
        for f in rep_with_root.findings
    )

    # Case 3: Malformed sha256 (short) and malformed sha256_12 (non-hex) -> both trigger BRG-003 P0
    malformed_csv = (
        _RECMAN_17_HEADER
        + f"F1,EV-1,,Tbl,v1,2026-12-27,data/tbl.csv,deadbeef,zzzzzzzzzzzz,,active,ok,,p.md,{fresh_iso},data,badfmt\n"
    )
    rows_m, meta_m = parse_recman_bridge_text(malformed_csv)
    rep_mal = audit_recman_bridge(rows_m, bridge_meta=meta_m, manuscript=ms, scope="manuscript", now_utc=now)
    brg3_mal = [f for f in rep_mal.findings if f.rule_id == "BRG-003" and f.severity == Severity.P0]
    assert len(brg3_mal) == 2
    assert any("Malformed full sha256" in f.message for f in brg3_mal)
    assert any("Malformed sha256_12" in f.message for f in brg3_mal)

    # Case 4: Classic 12-column bridge (no sha256 column) -> clean pass + live drift detection works via sha256_12
    csv_12 = (
        "file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256_12,supersedes,record_status,sync_status,superseded_by\n"
        f"F1,EV-1,,Tbl,v1,2026-12-27,data/tbl.csv,{actual_12},,active,ok,\n"
    )
    rows_12, meta_12 = parse_recman_bridge_text(csv_12)
    rep_12_ok = audit_recman_bridge(
        rows_12, bridge_meta=meta_12, manuscript=ms, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    assert rep_12_ok.findings == []
    assert rep_12_ok.metrics["live_hash_checked"] == 1
    assert rep_12_ok.metrics["live_full_sha256_checked"] == 0

    # Case 5: 17-column bridge with empty sha256 cell falls back cleanly to sha256_12
    csv_17_empty_full = (
        _RECMAN_17_HEADER
        + f"F1,EV-1,,Tbl,v1,2026-12-27,data/tbl.csv,,{actual_12},,active,ok,,p.md,{fresh_iso},data,fallback\n"
    )
    rows_fb, meta_fb = parse_recman_bridge_text(csv_17_empty_full)
    rep_fb = audit_recman_bridge(
        rows_fb, bridge_meta=meta_fb, manuscript=ms, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    assert rep_fb.findings == []
    assert rep_fb.metrics["live_hash_checked"] == 1
    assert rep_fb.metrics["live_full_sha256_checked"] == 0

    # Modify file on disk -> 12-col fallback still catches BRG-003 P0
    target.write_bytes(b"k,v\na,999\n")
    rep_12_drift = audit_recman_bridge(
        rows_12, bridge_meta=meta_12, manuscript=ms, recman_root=recman_root, scope="manuscript", now_utc=now
    )
    assert any(f.rule_id == "BRG-003" and f.severity == Severity.P0 for f in rep_12_drift.findings)



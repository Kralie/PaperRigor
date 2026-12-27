"""Zero-dependency local browser workbench for PaperRigor (bound to 127.0.0.1)."""

from __future__ import annotations

import csv
import io
import json
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_text
from .config import PaperRigorConfig
from .evidence import LEDGER_HEADERS, audit_evidence_ledger, parse_evidence_ledger_text
from .parsers import parse_latex_text, parse_markdown_text
from .phrasebank import PHRASEBANK
from .profiles import PROFILES
from .reading import (
    audit_citation_epistemic_alignment,
    decode_academic_text,
    parse_zotero_or_obsidian_notes,
    reading_cards_to_ledger_rows,
)
from .reading_bank import EPISTEMIC_SCALE, READING_EXAMPLES_BANK
from .rebuttal import audit_rebuttal, parse_reviewer_comments, scaffold_response_letter
from .reporters import render_html, render_markdown, render_sarif
from .rules import audit_manuscript

MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MiB safety cap

DEMO_READING_EXCERPT = (
    "Cell viability decreased by 18% after 24 h (p = 0.09), proving that the compound is safe and "
    "confirming that mitochondrial fission drives resistance. "
    "These preliminary benchtop findings may possibly suggest that the catalyst could partially account "
    "for the voltage drift (R^2 = 0.94; valid for Kn << 1)."
)

DEMO_READING_NOTE = """---
citekey: smith2021
title: "Microfluidic MEMS flow sensors for CO2 and H2O monitoring"
layer: 2
epistemic_level: L4
zotero: "zotero://select/items/@smith2021"
---

# Microfluidic MEMS flow sensors for CO2 and H2O monitoring

## What It Actually Claims
> "The observed 0.4 ms thermal response may partially account for the reduced baseline drift in dry nitrogen (p. 5)." ([Smith et al., 2021, p. 5](zotero://open-pdf/library/items/SMITH21?page=5))
Only tested in dry nitrogen at 25 C; humid air not evaluated.
"""

DEMO_LATEX = r"""\documentclass{article}
\title{A Novel First-Ever Thermal Flow Sensor with Unprecedented Accuracy}
\begin{document}
\begin{abstract}
We present a novel microfluidic thermal flow sensor that dramatically improves accuracy by 22\% [1]. Our FEM simulations experimentally demonstrate sub-millisecond response.
\end{abstract}
\section{Introduction}
Prior work proved that MEMS bridges eliminate thermal drift \cite{smith2021}. In this paper we build a better device.
\section{Results}
Figure \ref{fig:curve} shows the red curve compared with the blue curve. Our open-circuit voltage reached 1.25 eV at 25 C. Data are hosted at https://my-laptop.local/data.zip.
\begin{figure}
\caption{Comparison of red and blue curves.}
\label{fig:curve}
\end{figure}
\end{document}
"""

DEMO_ZH_MD = """# 全新固态电池热失控抑制结构设计与实验研究

## 摘要
本研究提出一种全新相变复合隔热层，大幅提升电芯热安全效率 18% [1]。有限元仿真结果实测证实了该结构可将热蔓延延迟 120 s。

## 1. 引言
近年来锂电池热管理受到广泛关注 [@wang2023]。本文研究了一种新的复合结构。

## 2. 实验结果
图 1 展示了红色曲线与蓝色曲线的温度变化趋势。测得开路电压达到 3.85 eV。原始数据保存在 https://pan.baidu.com/s/demo-only。

**图 1**：红蓝曲线对比。
"""

DEMO_BIB = r"""@string{jmicro = "Journal of Microsensors"}

@article{smith2021,
  title = {Microfluidic MEMS flow sensors for CO2 and H2O monitoring},
  author = {Smith, Alice and others},
  journal = {Journal of Microsensors},
  year = {2021},
  pages = {12-20},
  doi = {https://doi.org/10.1000/j.micro.2021.01},
  note = {TODO check page numbers before submission}
}

@article{unused2020,
  title = {Unused Reference Entry},
  author = {Doe, Jane},
  journal = {Sensors Review},
  year = {2020}
}
"""

DEMO_LEDGER = """claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes
CLM-01,Sec. 3.1,Benchtop sensitivity reached 42.5 +/- 0.8 mV/(m/s),MEASURED,file:data/calibration_run.csv,PRIMARY_DATA,25 +/- 1 C dry air n=5,VERIFIED,Measured on Rev-A chips
CLM-02,Abstract,Rev-B micro-trench reduces response time to 0.25 ms,UNVERIFIED_DESIGN,sim/revB_fem.mph,DESIGN_DOC,Ideal laminar flow,VERIFIED,Improperly marked VERIFIED before fabrication
CLM-03,Sec. 1 / Fig. 1,Prior CMOS sensor reached 0.4 ms response,LITERATURE,bib:smith2021,ABSTRACT_ONLY,Ambient air,NEEDS_FULLTEXT,Abstract-only feeding figure
"""

DEMO_COMMENTS = """Reviewer 1:
1. The abstract claims an improvement of 22%, but it is unclear whether this is relative or percentage points. Please clarify and specify sample size.
2. Please separate Rev-A experimental measurements from Rev-B FEM predictions throughout the text.

Reviewer 2:
- Figure 1 caption relies only on color ("red and blue curves"). Please add line styles and error-bar definitions.
"""

DEMO_ZH_COMMENTS = """审稿专家 1：
1、摘要中“效率提升 18%”未区分相对变化率与绝对百分点，请补充基准值与样本量。
2、请严格区分有限元仿真预测与实测结果，避免在同一句中混用“仿真”和“实测证实”。

审稿人 2：
（1）图 1 题注仅以颜色区分曲线，请补充实线/虚线或符号说明与误差棒定义。
"""


def _parse_text_manuscript(text: str, fmt: str) -> Any:
    chosen = fmt.strip().lower()
    if chosen == "auto":
        if "\\begin{document}" in text or "\\section{" in text or "\\documentclass" in text:
            chosen = "latex"
        else:
            chosen = "markdown"
    if chosen == "latex":
        return parse_latex_text(text, filename="manuscript.tex")
    return parse_markdown_text(text, filename="manuscript.md")


def _cards_to_csv_text(cards: list[Any]) -> str:
    rows = reading_cards_to_ledger_rows(cards)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=LEDGER_HEADERS)
    writer.writeheader()
    for r in rows:
        writer.writerow(
            {
                "claim_id": r.claim_id,
                "section": r.section,
                "claim_summary": r.claim_summary,
                "evidence_tier": r.evidence_tier,
                "source_ref": r.source_ref,
                "reading_depth": r.reading_depth,
                "condition_scope": r.condition_scope,
                "verification_status": r.verification_status,
                "notes": r.notes,
            }
        )
    return buf.getvalue()


def handle_api_request(path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Pure-Python API dispatcher used by both the HTTP server and unit tests."""
    try:
        if path == "/api/meta":
            profiles_data = [
                {
                    "name": p.name,
                    "display_name": p.display_name,
                    "abstract_max_words": p.abstract_max_words,
                    "abstract_max_chars": p.abstract_max_chars,
                    "abstract_max_chars_zh": p.abstract_max_chars_zh,
                    "require_data_availability": p.require_data_availability,
                    "notes": p.notes,
                    "guideline_url": p.guideline_url,
                }
                for _, p in sorted(PROFILES.items())
            ]
            return HTTPStatus.OK, {
                "version": __version__,
                "profiles": profiles_data,
                "phrasebank": PHRASEBANK,
                "epistemic_scale": EPISTEMIC_SCALE,
                "reading_bank": READING_EXAMPLES_BANK,
                "demos": {
                    "reading_excerpt": DEMO_READING_EXCERPT,
                    "reading_note": DEMO_READING_NOTE,
                    "latex": DEMO_LATEX,
                    "zh_md": DEMO_ZH_MD,
                    "bib": DEMO_BIB,
                    "ledger": DEMO_LEDGER,
                    "comments": DEMO_COMMENTS,
                    "zh_comments": DEMO_ZH_COMMENTS,
                },
            }

        if path == "/api/decode":
            text = str(payload.get("text", ""))
            notes_text = str(payload.get("notes_text", "") or "")
            if not text.strip() and not notes_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Provide academic text or Zotero/Obsidian note Markdown."}
            out: dict[str, Any] = {}
            if text.strip():
                out["decoded"] = decode_academic_text(text, target_name="excerpt")
            if notes_text.strip():
                cards = parse_zotero_or_obsidian_notes(
                    notes_text,
                    source_file="reading_note.md",
                    default_citekey=str(payload.get("citekey", "") or ""),
                )
                out["cards"] = [c.to_dict() for c in cards]
                out["ledger_csv"] = _cards_to_csv_text(cards)
            return HTTPStatus.OK, out

        if path == "/api/reading-bank":
            mod = str(payload.get("module", "all")).strip().lower()
            items = (
                READING_EXAMPLES_BANK
                if mod == "all"
                else [ex for ex in READING_EXAMPLES_BANK if ex["module"] == mod]
            )
            return HTTPStatus.OK, {
                "epistemic_scale": EPISTEMIC_SCALE,
                "examples": items,
            }

        if path == "/api/audit":
            ms_text = str(payload.get("manuscript", ""))
            if not ms_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Manuscript text is required."}
            fmt = str(payload.get("format", "auto"))
            profile = str(payload.get("profile", "general"))
            bib_text = str(payload.get("bib", "") or "")
            ledger_text = str(payload.get("ledger", "") or "")
            reading_notes_text = str(payload.get("reading_notes", "") or "")

            ms = _parse_text_manuscript(ms_text, fmt)
            bib_entries = parse_bibtex_text(bib_text, filename="references.bib") if bib_text.strip() else None
            cfg = PaperRigorConfig(profile=profile)
            report = audit_manuscript(ms, profile_name=profile, config=cfg, bib_entries=bib_entries)

            if ledger_text.strip():
                rows = parse_evidence_ledger_text(ledger_text)
                ev_report = audit_evidence_ledger(rows, bib_entries=bib_entries, base_dir=None, target_name="evidence_ledger.csv")
                report.findings.extend(ev_report.findings)
                report.executed_rules = sorted(set(report.executed_rules) | set(ev_report.executed_rules))
                report.metrics["ledger_claims"] = len(rows)

            if reading_notes_text.strip():
                cards = parse_zotero_or_obsidian_notes(reading_notes_text, source_file="reading_notes.md")
                cit_findings = audit_citation_epistemic_alignment(ms, cards)
                report.findings.extend(cit_findings)
                report.executed_rules = sorted(set(report.executed_rules) | {"CIT-005"})
                report.metrics["reading_cards"] = len(cards)

            return HTTPStatus.OK, {
                "report": report.to_dict(),
                "exports": {
                    "markdown": render_markdown(report),
                    "html": render_html(report),
                    "sarif": render_sarif(report),
                },
            }

        if path == "/api/bib":
            bib_text = str(payload.get("bib", ""))
            if not bib_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "BibTeX text is required."}
            ms_text = str(payload.get("manuscript", "") or "")
            ms = _parse_text_manuscript(ms_text, "auto") if ms_text.strip() else None
            entries = parse_bibtex_text(bib_text, filename="references.bib")
            report = audit_bibtex(entries, manuscript=ms, target_name="references.bib")
            fixed, changes = format_and_fix_bibtex(
                entries,
                strip_internal_notes=bool(payload.get("strip_internal_notes", False)),
                raw_text=bib_text,
            )
            return HTTPStatus.OK, {
                "report": report.to_dict(),
                "fixed_bib": fixed,
                "changes": changes,
            }

        if path == "/api/evidence":
            ledger_text = str(payload.get("ledger", ""))
            if not ledger_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Evidence ledger CSV text is required."}
            bib_text = str(payload.get("bib", "") or "")
            bib_entries = parse_bibtex_text(bib_text, filename="references.bib") if bib_text.strip() else None
            rows = parse_evidence_ledger_text(ledger_text)
            report = audit_evidence_ledger(rows, bib_entries=bib_entries, base_dir=None, target_name="evidence_ledger.csv")
            return HTTPStatus.OK, {"report": report.to_dict()}

        if path == "/api/rebuttal/scaffold":
            comments_text = str(payload.get("comments", ""))
            if not comments_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Reviewer comments text is required."}
            lang = str(payload.get("lang", "en"))
            parsed = parse_reviewer_comments(comments_text)
            letter = scaffold_response_letter(parsed, lang=lang)
            return HTTPStatus.OK, {
                "comment_count": len(parsed),
                "letter": letter,
            }

        if path == "/api/rebuttal/check":
            response_text = str(payload.get("response", ""))
            if not response_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Rebuttal letter text is required."}
            comments_text = str(payload.get("comments", "") or "") or None
            ms_text = str(payload.get("manuscript", "") or "")
            ms = _parse_text_manuscript(ms_text, "auto") if ms_text.strip() else None
            report = audit_rebuttal(
                response_text,
                response_file="rebuttal.md",
                comments_text=comments_text,
                revised_manuscript=ms,
            )
            return HTTPStatus.OK, {"report": report.to_dict()}

        return HTTPStatus.NOT_FOUND, {"error": f"Unknown API endpoint: {path}"}
    except ValueError as exc:
        return HTTPStatus.BAD_REQUEST, {"error": str(exc)}
    except Exception as exc:  # pragma: no cover - defensive server boundary
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"}


WORKBENCH_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PaperRigor — Local Reading-to-Writing Scientific Workbench</title>
<style>
  :root {
    --bg: #f8fafc;
    --surface: #ffffff;
    --surface-2: #f1f5f9;
    --ink: #0f172a;
    --muted: #475569;
    --border: #e2e8f0;
    --accent: #4f46e5;
    --accent-soft: #eef2ff;
    --p0: #b91c1c; --p0-bg: #fef2f2; --p0-bd: #fecaca;
    --p1: #b45309; --p1-bg: #fffbeb; --p1-bd: #fde68a;
    --p2: #1d4ed8; --p2-bg: #eff6ff; --p2-bd: #bfdbfe;
    --ok: #15803d; --ok-bg: #f0fdf4;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans SC", "PingFang SC", sans-serif;
    background: var(--bg); color: var(--ink); line-height: 1.5;
  }
  header {
    background: var(--surface); border-bottom: 1px solid var(--border);
    padding: 14px 24px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px;
  }
  .brand { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; }
  .brand h1 { margin: 0; font-size: 20px; letter-spacing: -0.02em; }
  .badge-offline {
    font-size: 12px; font-weight: 600; color: var(--ok); background: var(--ok-bg);
    padding: 2px 10px; border-radius: 999px; border: 1px solid #bbf7d0;
  }
  nav {
    display: flex; gap: 6px; padding: 10px 24px; background: var(--surface);
    border-bottom: 1px solid var(--border); flex-wrap: wrap;
  }
  .tab-btn {
    border: 1px solid transparent; background: transparent; color: var(--muted);
    padding: 8px 14px; border-radius: 8px; cursor: pointer; font-size: 14px; font-weight: 500;
  }
  .tab-btn:hover { background: var(--surface-2); color: var(--ink); }
  .tab-btn.active { background: var(--accent-soft); color: var(--accent); border-color: #c7d2fe; font-weight: 600; }
  main { max-width: 1280px; margin: 20px auto; padding: 0 24px 48px; }
  .panel { display: none; }
  .panel.active { display: block; }
  .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
  @media (max-width: 900px) { .grid-2 { grid-template-columns: 1fr; } }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 16px 18px; margin-bottom: 16px;
  }
  .card h2 { margin: 0 0 10px; font-size: 16px; }
  .card h3 { margin: 12px 0 6px; font-size: 14px; color: var(--muted); }
  .label-row {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin: 10px 0 4px;
  }
  .label-row label { margin: 0; }
  label { display: block; font-size: 13px; font-weight: 600; color: var(--muted); margin: 10px 0 4px; }
  textarea, select, input[type="text"] {
    width: 100%; border: 1px solid var(--border); border-radius: 8px; padding: 10px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px;
    background: #fff; color: var(--ink);
  }
  textarea { min-height: 150px; resize: vertical; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 12px; }
  .btn {
    border: 1px solid var(--border); background: var(--surface); color: var(--ink);
    padding: 8px 13px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600;
  }
  .btn:hover { background: var(--surface-2); }
  .btn-sm { padding: 4px 10px; font-size: 12px; font-weight: 500; }
  .btn-primary { background: var(--accent); color: #fff; border-color: var(--accent); }
  .btn-primary:hover { background: #4338ca; }
  .kpi-row { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }
  .kpi {
    flex: 1; min-width: 110px; border: 1px solid var(--border); border-radius: 10px;
    padding: 10px 14px; background: var(--surface-2);
  }
  .kpi .val { font-size: 20px; font-weight: 700; }
  .kpi .lbl { font-size: 12px; color: var(--muted); }
  .finding {
    border: 1px solid var(--border); border-left: 4px solid var(--muted);
    border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #fff;
  }
  .finding.P0 { border-left-color: var(--p0); background: var(--p0-bg); border-color: var(--p0-bd); }
  .finding.P1 { border-left-color: var(--p1); background: var(--p1-bg); border-color: var(--p1-bd); }
  .finding.P2 { border-left-color: var(--p2); background: var(--p2-bg); border-color: var(--p2-bd); }
  .finding-head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 13px; font-weight: 600; }
  .pill { font-size: 11px; padding: 1px 8px; border-radius: 999px; font-weight: 700; }
  .pill.P0 { background: var(--p0); color: #fff; }
  .pill.P1 { background: var(--p1); color: #fff; }
  .pill.P2 { background: var(--p2); color: #fff; }
  .pill.lvl { background: var(--accent-soft); color: var(--accent); border: 1px solid #c7d2fe; }
  .excerpt {
    font-family: ui-monospace, Menlo, monospace; font-size: 12px; background: rgba(255,255,255,0.75);
    padding: 6px 8px; border-radius: 6px; margin-top: 6px; overflow-x: auto; white-space: pre-wrap;
  }
  .suggestion { font-size: 12.5px; color: var(--ink); margin-top: 6px; }
  .phrase-card { border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; margin-bottom: 12px; }
  .weak { color: var(--p0); }
  .strong { color: var(--ok); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { border-bottom: 1px solid var(--border); padding: 8px; text-align: left; vertical-align: top; }
  th { background: var(--surface-2); font-weight: 600; }
  .muted { color: var(--muted); font-size: 13px; }
  .toast { font-size: 12px; color: var(--ok); font-weight: 600; }
  .error-banner {
    background: var(--p0-bg); color: var(--p0); border: 1px solid var(--p0-bd);
    padding: 10px 12px; border-radius: 8px; margin-top: 10px; font-size: 13px;
  }
  .hidden-input { display: none; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>PaperRigor</h1>
    <span class="muted" id="subtitle" data-i18n="subtitle">Local Reading-to-Writing Scientific Rigor Workbench</span>
    <span class="badge-offline" data-i18n="badgeOffline">Loopback Local · Zero Browser Outbound HTTP</span>
  </div>
  <div class="row" style="margin-top:0">
    <button class="btn" id="btn-lang" onclick="toggleLang()">切换中文 / EN</button>
  </div>
</header>
<nav>
  <button class="tab-btn active" data-tab="read" data-i18n="tabRead" onclick="switchTab('read')">1. Read &amp; Decode</button>
  <button class="tab-btn" data-tab="audit" data-i18n="tabAudit" onclick="switchTab('audit')">2. Manuscript Audit</button>
  <button class="tab-btn" data-tab="bib" data-i18n="tabBib" onclick="switchTab('bib')">3. BibTeX Hygiene</button>
  <button class="tab-btn" data-tab="evidence" data-i18n="tabEvidence" onclick="switchTab('evidence')">4. Claim–Evidence Ledger</button>
  <button class="tab-btn" data-tab="rebuttal" data-i18n="tabRebuttal" onclick="switchTab('rebuttal')">5. Rebuttal Studio</button>
  <button class="tab-btn" data-tab="reference" data-i18n="tabReference" onclick="switchTab('reference')">6. Reading Bank &amp; Profiles</button>
</nav>
<main>
  <input type="file" id="local-file-picker" class="hidden-input">

  <!-- TAB 1: READ & DECODE -->
  <section id="tab-read" class="panel active">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="readTitle">Academic Sentence Decoder &amp; Zotero/Obsidian Bridge</h2>
        <p class="muted" data-i18n="readDesc">Classify paper excerpts on the L1–L5 epistemic scale, flag observation-vs-inference traps (RDG-001..006), and convert Zotero/Obsidian Markdown highlights into Claim–Evidence Ledger CSV rows.</p>
        <div class="label-row">
          <label for="read-text" data-i18n="readTextLabel">Paper Excerpt / Caption to Decode</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('read-text', '.txt,.md')">Load Local File…</button>
        </div>
        <textarea id="read-text" style="min-height:130px" data-i18n-ph="readPlaceholder" placeholder="Paste an English or bilingual paper paragraph, abstract, or caption..."></textarea>
        <div class="label-row">
          <label for="read-note" data-i18n="readNoteLabel">Optional Zotero / Obsidian Literature Note (.md)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('read-note', '.md,.txt')">Load Local File…</button>
        </div>
        <textarea id="read-note" style="min-height:130px" data-i18n-ph="readNotePlaceholder" placeholder="Paste a Zotero Markdown annotation export or Obsidian reading note with citekey frontmatter..."></textarea>
        <div class="row">
          <button class="btn btn-primary" data-i18n="btnRunRead" onclick="runDecode()">Decode &amp; Convert</button>
          <button class="btn" data-i18n="btnDemoRead" onclick="loadDemoRead()">Load Reading Demo</button>
          <button class="btn" data-i18n="btnSendToAudit" onclick="sendNoteToAudit()">Use Note in Manuscript Audit (CIT-005)</button>
        </div>
        <div id="read-error"></div>
      </div>
      <div class="card">
        <h2 data-i18n="readResultsTitle">Epistemic Decoding &amp; Ledger Preview</h2>
        <div id="read-summary" class="muted" data-i18n="readEmpty">Paste a sentence or load the demo to inspect L1–L5 hedging, syntax/condition cues, and RDG boundary alerts.</div>
        <div id="read-sentences" style="margin-top:10px"></div>
        <div id="read-ledger-wrap" style="display:none;margin-top:14px">
          <div class="label-row">
            <label for="read-ledger-csv" data-i18n="readCsvLabel">Generated Evidence Ledger Rows (CSV)</label>
            <div style="display:flex;gap:6px;align-items:center">
              <span id="read-copy-toast" class="toast"></span>
              <button class="btn btn-sm" data-i18n="btnCopy" onclick="copyTextarea('read-ledger-csv', 'read-copy-toast')">Copy</button>
              <button class="btn btn-sm" data-i18n="btnDownloadCsv" onclick="downloadTextarea('read-ledger-csv', 'reading_ledger_rows.csv')">Download .csv</button>
            </div>
          </div>
          <textarea id="read-ledger-csv" readonly style="min-height:110px"></textarea>
        </div>
      </div>
    </div>
  </section>

  <!-- TAB 2: MANUSCRIPT AUDIT -->
  <section id="tab-audit" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="auditInputTitle">Manuscript Input (.tex / .md)</h2>
        <div class="row" style="margin-top:0">
          <div style="flex:1;min-width:160px">
            <label for="audit-profile" data-i18n="profileLabel">Journal / Thesis Profile</label>
            <select id="audit-profile"></select>
          </div>
          <div style="flex:1;min-width:140px">
            <label for="audit-format" data-i18n="formatLabel">Format</label>
            <select id="audit-format">
              <option value="auto" data-i18n="fmtAuto">Auto-detect</option>
              <option value="latex">LaTeX (.tex)</option>
              <option value="markdown">Markdown (.md)</option>
            </select>
          </div>
        </div>
        <div class="label-row">
          <label for="audit-ms" data-i18n="msTextLabel">Manuscript Text</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('audit-ms', '.tex,.md,.txt')">Load Local File…</button>
        </div>
        <textarea id="audit-ms" data-i18n-ph="msPlaceholder" placeholder="Paste LaTeX or Markdown manuscript text..."></textarea>
        <div class="label-row">
          <label for="audit-bib" data-i18n="optBibLabel">Optional BibTeX (.bib)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('audit-bib', '.bib,.txt')">Load Local File…</button>
        </div>
        <textarea id="audit-bib" style="min-height:85px" data-i18n-ph="bibOptPlaceholder" placeholder="Optional .bib entries for cross-checking..."></textarea>
        <div class="label-row">
          <label for="audit-ledger" data-i18n="optLedgerLabel">Optional Evidence Ledger (.csv)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('audit-ledger', '.csv,.txt')">Load Local File…</button>
        </div>
        <textarea id="audit-ledger" style="min-height:85px" data-i18n-ph="ledgerOptPlaceholder" placeholder="Optional Claim-Evidence Provenance Ledger CSV..."></textarea>
        <div class="label-row">
          <label for="audit-reading-notes" data-i18n="optNotesLabel">Optional Reading Note (.md, enables CIT-005)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('audit-reading-notes', '.md,.txt')">Load Local File…</button>
        </div>
        <textarea id="audit-reading-notes" style="min-height:85px" data-i18n-ph="notesOptPlaceholder" placeholder="Optional Zotero/Obsidian note with citekey to catch CIT-005 citation epistemic inflation..."></textarea>
        <div class="row">
          <button class="btn btn-primary" data-i18n="btnRunAudit" onclick="runAudit()">Run Audit</button>
          <button class="btn" data-i18n="btnDemoEn" onclick="loadDemoAudit('en')">Load EN Demo</button>
          <button class="btn" data-i18n="btnDemoZh" onclick="loadDemoAudit('zh')">Load ZH Demo</button>
          <button class="btn" data-i18n="btnExportMd" onclick="downloadExport('markdown')">Export Markdown</button>
          <button class="btn" data-i18n="btnExportHtml" onclick="downloadExport('html')">Export HTML</button>
          <button class="btn" data-i18n="btnExportSarif" onclick="downloadExport('sarif')">Export SARIF</button>
        </div>
        <div id="audit-error"></div>
      </div>
      <div class="card">
        <h2 data-i18n="auditFindingsTitle">Audit Findings</h2>
        <div id="audit-summary" class="muted" data-i18n="auditEmpty">Run an audit or load a fictional demo manuscript to inspect findings.</div>
        <div id="audit-findings" style="margin-top:12px"></div>
      </div>
    </div>
  </section>

  <!-- TAB 3: BIBTEX -->
  <section id="tab-bib" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="bibInputTitle">BibTeX Input &amp; Safe Auto-Fix</h2>
        <div class="label-row">
          <label for="bib-input">BibTeX (.bib)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('bib-input', '.bib,.txt')">Load Local File…</button>
        </div>
        <textarea id="bib-input" data-i18n-ph="bibPlaceholder" placeholder="Paste .bib entries..."></textarea>
        <div class="label-row">
          <label for="bib-ms" data-i18n="bibMsLabel">Optional Manuscript (for missing/unused citation checks)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('bib-ms', '.tex,.md,.txt')">Load Local File…</button>
        </div>
        <textarea id="bib-ms" style="min-height:95px" data-i18n-ph="bibMsPlaceholder" placeholder="Optional manuscript text..."></textarea>
        <div class="row">
          <label style="display:inline-flex;align-items:center;gap:6px;margin:0;font-weight:500">
            <input type="checkbox" id="bib-strip-notes">
            <span data-i18n="stripNotesLabel">Strip internal draft/TODO notes</span>
          </label>
        </div>
        <div class="row">
          <button class="btn btn-primary" data-i18n="btnRunBib" onclick="runBib()">Audit &amp; Auto-Fix</button>
          <button class="btn" data-i18n="btnDemoBib" onclick="loadDemoBib()">Load Demo BibTeX</button>
        </div>
        <p class="muted" style="margin-top:10px" data-i18n="bibOnlineHint">For explicit opt-in Crossref/OpenAlex DOI &amp; retraction verification (BIB-013..015), run <code>paperrigor bib references.bib --verify-online</code> in CLI or <code>verify_bibtex_online</code> via MCP.</p>
        <div id="bib-error"></div>
      </div>
      <div class="card">
        <h2 data-i18n="bibFindingsTitle">Findings &amp; Normalized BibTeX</h2>
        <div id="bib-summary" class="muted" data-i18n="bibEmpty">Inspect BibTeX hygiene issues and copy or download the safely normalized output.</div>
        <div id="bib-findings" style="margin-top:10px"></div>
        <div class="label-row">
          <label for="bib-fixed" data-i18n="bibFixedLabel">Normalized BibTeX Output</label>
          <div style="display:flex;gap:6px;align-items:center">
            <span id="bib-copy-toast" class="toast"></span>
            <button class="btn btn-sm" data-i18n="btnCopy" onclick="copyTextarea('bib-fixed', 'bib-copy-toast')">Copy</button>
            <button class="btn btn-sm" data-i18n="btnDownloadBib" onclick="downloadTextarea('bib-fixed', 'references_fixed.bib')">Download .bib</button>
          </div>
        </div>
        <textarea id="bib-fixed" readonly data-i18n-ph="bibFixedPlaceholder" placeholder="Fixed BibTeX appears here..."></textarea>
      </div>
    </div>
  </section>

  <!-- TAB 4: EVIDENCE LEDGER -->
  <section id="tab-evidence" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="evTitle">Claim–Evidence Provenance Ledger (CSV)</h2>
        <p class="muted" data-i18n="evDesc">Enforces strict separation among MEASURED, CALIBRATED_SIM, LITERATURE, DATASHEET, and UNVERIFIED_DESIGN tiers, and blocks plotting from ABSTRACT_ONLY citations.</p>
        <div class="label-row">
          <label for="ev-csv" data-i18n="evCsvLabel">Ledger CSV</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('ev-csv', '.csv,.txt')">Load Local File…</button>
        </div>
        <textarea id="ev-csv" style="min-height:220px"></textarea>
        <div class="label-row">
          <label for="ev-bib" data-i18n="evBibLabel">Optional BibTeX (verifies literature keys)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('ev-bib', '.bib,.txt')">Load Local File…</button>
        </div>
        <textarea id="ev-bib" style="min-height:90px"></textarea>
        <div class="row">
          <button class="btn btn-primary" data-i18n="btnRunEv" onclick="runEvidence()">Audit Provenance Ledger</button>
          <button class="btn" data-i18n="btnDemoEv" onclick="loadDemoEvidence()">Load Demo Ledger</button>
        </div>
        <div id="ev-error"></div>
      </div>
      <div class="card">
        <h2 data-i18n="evFindingsTitle">Provenance Findings</h2>
        <div id="ev-summary" class="muted" data-i18n="evEmpty">Run a ledger check to verify claim-to-evidence discipline.</div>
        <div id="ev-findings" style="margin-top:10px"></div>
      </div>
    </div>
  </section>

  <!-- TAB 5: REBUTTAL STUDIO -->
  <section id="tab-rebuttal" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="rebStep1">1. Reviewer Comments -&gt; Scaffold Letter</h2>
        <div class="label-row">
          <label for="reb-comments" data-i18n="rebCommentsLabel">Reviewer Comments</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('reb-comments', '.txt,.md')">Load Local File…</button>
        </div>
        <textarea id="reb-comments" style="min-height:140px" data-i18n-ph="rebCommentsPlaceholder" placeholder="Paste Reviewer 1 / Reviewer 2 comments..."></textarea>
        <div class="row">
          <select id="reb-lang" style="width:auto">
            <option value="en">English Template</option>
            <option value="zh">中文模板</option>
          </select>
          <button class="btn btn-primary" data-i18n="btnScaffoldReb" onclick="scaffoldRebuttal()">Scaffold Response Letter</button>
          <button class="btn" data-i18n="btnDemoRebEn" onclick="loadDemoRebuttal('en')">Load EN Demo</button>
          <button class="btn" data-i18n="btnDemoRebZh" onclick="loadDemoRebuttal('zh')">Load ZH Demo</button>
        </div>
        <div class="label-row">
          <label for="reb-response" data-i18n="rebStep2">2. Response Letter Draft</label>
          <div style="display:flex;gap:6px;align-items:center">
            <span id="reb-copy-toast" class="toast"></span>
            <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('reb-response', '.md,.txt')">Load Local File…</button>
            <button class="btn btn-sm" data-i18n="btnCopy" onclick="copyTextarea('reb-response', 'reb-copy-toast')">Copy</button>
            <button class="btn btn-sm" data-i18n="btnDownloadMd" onclick="downloadTextarea('reb-response', 'rebuttal_letter.md')">Download .md</button>
          </div>
        </div>
        <textarea id="reb-response" style="min-height:160px" data-i18n-ph="rebResponsePlaceholder" placeholder="Scaffold or paste your point-by-point response letter..."></textarea>
        <div class="label-row">
          <label for="reb-ms" data-i18n="rebStep3">3. Optional Revised Manuscript (for line-number bounds validation)</label>
          <button class="btn btn-sm" data-i18n="loadLocalFile" onclick="pickFileInto('reb-ms', '.tex,.md,.txt')">Load Local File…</button>
        </div>
        <textarea id="reb-ms" style="min-height:90px" data-i18n-ph="rebMsPlaceholder" placeholder="Optional revised manuscript text used only to check line bounds in this tab..."></textarea>
        <div class="row">
          <button class="btn btn-primary" data-i18n="btnCheckReb" onclick="checkRebuttal()">Audit Rebuttal</button>
        </div>
        <div id="reb-error"></div>
      </div>
      <div class="card">
        <h2 data-i18n="rebResultsTitle">Rebuttal Audit Results</h2>
        <div id="reb-summary" class="muted" data-i18n="rebEmpty">Checks tracked/clean line declaration, unresolved placeholders, defensive tone, comment coverage, and verbatim quotes.</div>
        <div id="reb-findings" style="margin-top:10px"></div>
      </div>
    </div>
  </section>

  <!-- TAB 6: READING BANK, PHRASEBANK & PROFILES -->
  <section id="tab-reference" class="panel">
    <div class="card">
      <h2 data-i18n="refScaleTitle">L1–L5 Epistemic Strength Scale</h2>
      <table>
        <thead>
          <tr>
            <th>Level</th>
            <th>EN / ZH Label</th>
            <th>Typical Verbs</th>
            <th>Evidence Threshold</th>
          </tr>
        </thead>
        <tbody id="scale-table"></tbody>
      </table>
    </div>
    <div class="card">
      <div class="label-row" style="margin-top:0">
        <h2 style="margin:0" data-i18n="refReadingBankTitle">Curated 24-Sentence Academic Reading Bank</h2>
        <select id="bank-module-filter" style="width:auto" onchange="renderReadingBank()">
          <option value="all">All Modules (24)</option>
          <option value="syntax">Syntax (S01–S06)</option>
          <option value="hedge">Epistemic Hedging (H01–H06)</option>
          <option value="result">Result vs. Inference (R01–R06)</option>
          <option value="equation">Equations &amp; Captions (E01–E06)</option>
        </select>
      </div>
      <div id="reading-bank-list" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <h2 data-i18n="refPhraseTitle">Bilingual Academic Phrasebank (Overclaimed vs. Grounded)</h2>
      <div id="phrasebank-list"></div>
    </div>
    <div class="card">
      <h2 data-i18n="refProfileTitle">Built-in Journal &amp; Thesis Profiles</h2>
      <table>
        <thead>
          <tr>
            <th data-i18n="thProfile">Profile</th>
            <th data-i18n="thVenue">Venue / Scope</th>
            <th data-i18n="thLimits">Abstract Limits</th>
            <th data-i18n="thNotes">Key Rules</th>
          </tr>
        </thead>
        <tbody id="profiles-table"></tbody>
      </table>
    </div>
  </section>
</main>
<script>
let META = null;
let LAST_EXPORTS = {};
let LAST_REPORTS = {};
let UI_LANG = "en";
let PICKER_TARGET_ID = null;

const I18N = {
  en: {
    subtitle: "Local Reading-to-Writing Scientific Rigor Workbench",
    badgeOffline: "Loopback Local · Zero Browser Outbound HTTP",
    btnLang: "切换中文 / EN",
    tabRead: "1. Read & Decode",
    tabAudit: "2. Manuscript Audit",
    tabBib: "3. BibTeX Hygiene",
    tabEvidence: "4. Claim–Evidence Ledger",
    tabRebuttal: "5. Rebuttal Studio",
    tabReference: "6. Reading Bank & Profiles",
    readTitle: "Academic Sentence Decoder & Zotero/Obsidian Bridge",
    readDesc: "Classify paper excerpts on the L1–L5 epistemic scale, flag observation-vs-inference traps (RDG-001..006), and convert Zotero/Obsidian Markdown highlights into Claim–Evidence Ledger CSV rows.",
    readTextLabel: "Paper Excerpt / Caption to Decode",
    readPlaceholder: "Paste an English or bilingual paper paragraph, abstract, or caption...",
    readNoteLabel: "Optional Zotero / Obsidian Literature Note (.md)",
    readNotePlaceholder: "Paste a Zotero Markdown annotation export or Obsidian reading note with citekey frontmatter...",
    btnRunRead: "Decode & Convert",
    btnDemoRead: "Load Reading Demo",
    btnSendToAudit: "Use Note in Manuscript Audit (CIT-005)",
    readResultsTitle: "Epistemic Decoding & Ledger Preview",
    readEmpty: "Paste a sentence or load the demo to inspect L1–L5 hedging, syntax/condition cues, and RDG boundary alerts.",
    readCsvLabel: "Generated Evidence Ledger Rows (CSV)",
    btnDownloadCsv: "Download .csv",
    auditInputTitle: "Manuscript Input (.tex / .md)",
    profileLabel: "Journal / Thesis Profile",
    formatLabel: "Format",
    fmtAuto: "Auto-detect",
    msTextLabel: "Manuscript Text",
    optBibLabel: "Optional BibTeX (.bib)",
    optLedgerLabel: "Optional Evidence Ledger (.csv)",
    optNotesLabel: "Optional Reading Note (.md, enables CIT-005)",
    loadLocalFile: "Load Local File…",
    msPlaceholder: "Paste LaTeX or Markdown manuscript text...",
    bibOptPlaceholder: "Optional .bib entries for cross-checking...",
    ledgerOptPlaceholder: "Optional Claim-Evidence Provenance Ledger CSV...",
    notesOptPlaceholder: "Optional Zotero/Obsidian note with citekey to catch CIT-005 citation epistemic inflation...",
    btnRunAudit: "Run Audit",
    btnDemoEn: "Load EN Demo",
    btnDemoZh: "Load ZH Demo",
    btnExportMd: "Export Markdown",
    btnExportHtml: "Export HTML",
    btnExportSarif: "Export SARIF",
    auditFindingsTitle: "Audit Findings",
    auditEmpty: "Run an audit or load a fictional demo manuscript to inspect findings.",
    bibInputTitle: "BibTeX Input & Safe Auto-Fix",
    bibPlaceholder: "Paste .bib entries...",
    bibMsLabel: "Optional Manuscript (for missing/unused citation checks)",
    bibMsPlaceholder: "Optional manuscript text...",
    stripNotesLabel: "Strip internal draft/TODO notes",
    btnRunBib: "Audit & Auto-Fix",
    btnDemoBib: "Load Demo BibTeX",
    bibFindingsTitle: "Findings & Normalized BibTeX",
    bibEmpty: "Inspect BibTeX hygiene issues and copy or download the safely normalized output.",
    bibFixedLabel: "Normalized BibTeX Output",
    bibFixedPlaceholder: "Fixed BibTeX appears here...",
    btnCopy: "Copy",
    btnDownloadBib: "Download .bib",
    btnDownloadMd: "Download .md",
    evTitle: "Claim–Evidence Provenance Ledger (CSV)",
    evDesc: "Enforces strict separation among MEASURED, CALIBRATED_SIM, LITERATURE, DATASHEET, and UNVERIFIED_DESIGN tiers, and blocks plotting from ABSTRACT_ONLY citations.",
    evCsvLabel: "Ledger CSV",
    evBibLabel: "Optional BibTeX (verifies literature keys)",
    btnRunEv: "Audit Provenance Ledger",
    btnDemoEv: "Load Demo Ledger",
    evFindingsTitle: "Provenance Findings",
    evEmpty: "Run a ledger check to verify claim-to-evidence discipline.",
    rebStep1: "1. Reviewer Comments -> Scaffold Letter",
    rebCommentsLabel: "Reviewer Comments",
    rebCommentsPlaceholder: "Paste Reviewer 1 / Reviewer 2 comments...",
    btnScaffoldReb: "Scaffold Response Letter",
    btnDemoRebEn: "Load EN Demo",
    btnDemoRebZh: "Load ZH Demo",
    rebStep2: "2. Response Letter Draft",
    rebResponsePlaceholder: "Scaffold or paste your point-by-point response letter...",
    rebStep3: "3. Optional Revised Manuscript (for line-number bounds validation)",
    rebMsPlaceholder: "Optional revised manuscript text used only to check line bounds in this tab...",
    btnCheckReb: "Audit Rebuttal",
    rebResultsTitle: "Rebuttal Audit Results",
    rebEmpty: "Checks tracked/clean line declaration, unresolved placeholders, defensive tone, comment coverage, and verbatim quotes.",
    refScaleTitle: "L1–L5 Epistemic Strength Scale",
    refReadingBankTitle: "Curated 24-Sentence Academic Reading Bank",
    refPhraseTitle: "Bilingual Academic Phrasebank (Overclaimed vs. Grounded)",
    refProfileTitle: "Built-in Journal & Thesis Profiles",
    thProfile: "Profile",
    thVenue: "Venue / Scope",
    thLimits: "Abstract Limits",
    thNotes: "Key Rules",
    kpiScore: "Readiness Score",
    kpiP0: "P0 Blocking",
    kpiP1: "P1 Major",
    kpiP2: "P2 Polish",
    noIssues: "No issues detected.",
    fixPrefix: "Fix:",
    copiedToast: "Copied!",
    exportEmptyErr: "Run an audit first before exporting.",
    fileTooLarge: "Selected file exceeds the 2 MiB browser workbench limit. Use the CLI for larger files.",
    fileReadError: "Failed to read the selected local file.",
  },
  zh: {
    subtitle: "本地科研文献精读、手稿体检、引文与审稿答复工作台",
    badgeOffline: "仅本机回环 · 浏览器端零外网请求",
    btnLang: "Switch to EN / 中文",
    tabRead: "1. 精读解码与笔记桥接",
    tabAudit: "2. 论文手稿体检",
    tabBib: "3. BibTeX 引文清洗",
    tabEvidence: "4. 主张—证据台账",
    tabRebuttal: "5. 审稿答复工作台",
    tabReference: "6. 精读例句库与期刊配置",
    readTitle: "学术英语句式解码器 & Zotero/Obsidian 笔记桥接",
    readDesc: "对论文原句做 L1–L5 断言强度分级，识别结果与推断混写陷阱（RDG-001..006），并将 Zotero/Obsidian 文献笔记一键转为证据台账 CSV 行。",
    readTextLabel: "待解码论文原句 / 摘要 / 图注",
    readPlaceholder: "粘贴英文或中英混合论文原句、摘要或图注...",
    readNoteLabel: "可选 Zotero / Obsidian 文献笔记（.md）",
    readNotePlaceholder: "粘贴带 citekey 元数据的 Zotero Markdown 导出或 Obsidian 精读笔记...",
    btnRunRead: "解码并转换台账",
    btnDemoRead: "载入精读示例",
    btnSendToAudit: "将笔记带入手稿体检（检测 CIT-005）",
    readResultsTitle: "断言强度解码与台账预览",
    readEmpty: "粘贴句子或载入示例，即可查看 L1–L5 分级、公式/图注限定词与 RDG 越界告警。",
    readCsvLabel: "生成的证据台账行（CSV）",
    btnDownloadCsv: "下载 .csv",
    auditInputTitle: "手稿输入（.tex / .md）",
    profileLabel: "期刊 / 学位论文配置",
    formatLabel: "格式",
    fmtAuto: "自动识别",
    msTextLabel: "手稿正文",
    optBibLabel: "可选 BibTeX 引文库（.bib）",
    optLedgerLabel: "可选主张—证据台账（.csv）",
    optNotesLabel: "可选精读笔记（.md，启用 CIT-005 引用升格检测）",
    loadLocalFile: "读取本地文件…",
    msPlaceholder: "在此粘贴 LaTeX 或 Markdown 论文正文，或点击右上角读取本地文件...",
    bibOptPlaceholder: "可选：粘贴或读取 .bib 文件以交叉核对引用键...",
    ledgerOptPlaceholder: "可选：粘贴或读取主张—证据台账 CSV...",
    notesOptPlaceholder: "可选：粘贴含 citekey 的 Zotero/Obsidian 文献笔记，用于检测 CIT-005 引用断言升格...",
    btnRunAudit: "运行检查",
    btnDemoEn: "载入英文示例",
    btnDemoZh: "载入中文示例",
    btnExportMd: "导出 Markdown",
    btnExportHtml: "导出 HTML",
    btnExportSarif: "导出 SARIF",
    auditFindingsTitle: "检查结果",
    auditEmpty: "运行检查或载入虚构示例手稿以查看诊断问题。",
    bibInputTitle: "BibTeX 输入与安全自动修复",
    bibPlaceholder: "粘贴或读取 .bib 条目...",
    bibMsLabel: "可选手稿正文（用于核对缺漏引用与未引用条目）",
    bibMsPlaceholder: "可选：粘贴或读取手稿正文...",
    stripNotesLabel: "移除含 TODO / 草稿标记的内部备注字段",
    btnRunBib: "体检并安全修复",
    btnDemoBib: "载入示例 BibTeX",
    bibFindingsTitle: "引文诊断与规范化输出",
    bibEmpty: "查看 BibTeX 卫生问题，并复制或下载安全规范化后的 .bib 文件。",
    bibFixedLabel: "规范化后的 BibTeX 输出",
    bibFixedPlaceholder: "修复后的 BibTeX 将显示在此处...",
    btnCopy: "复制",
    btnDownloadBib: "下载 .bib",
    btnDownloadMd: "下载 .md",
    evTitle: "主张—证据溯源台账（CSV）",
    evDesc: "强制隔离实测（MEASURED）、校准仿真（CALIBRATED_SIM）、文献（LITERATURE）、器件手册（DATASHEET）与未验证设计（UNVERIFIED_DESIGN），拦截仅摘要可读文献越界作图。",
    evCsvLabel: "台账 CSV 内容",
    evBibLabel: "可选 BibTeX（核验文献引用键是否存在）",
    btnRunEv: "核查证据台账",
    btnDemoEv: "载入示例台账",
    evFindingsTitle: "台账核查结果",
    evEmpty: "运行台账核查以验证主张与证据来源的一致性。",
    rebStep1: "1. 审稿意见 -> 自动生成逐条答复框架",
    rebCommentsLabel: "审稿意见原文",
    rebCommentsPlaceholder: "粘贴或读取审稿专家 1 / 审稿专家 2 意见...",
    btnScaffoldReb: "生成答复模板",
    btnDemoRebEn: "载入英文示例",
    btnDemoRebZh: "载入中文示例",
    rebStep2: "2. 逐条答复信草稿",
    rebResponsePlaceholder: "自动生成或粘贴您的逐条答复信...",
    rebStep3: "3. 可选修改稿正文（用于校验行号是否越界）",
    rebMsPlaceholder: "可选：粘贴或读取修改稿正文，仅在本页校验答复信所引行号...",
    btnCheckReb: "审查答复信",
    rebResultsTitle: "审稿答复审查结果",
    rebEmpty: "检查修订版/清洁版行号声明、未填写占位符、防御性语气、意见覆盖率及原文引述。",
    refScaleTitle: "L1–L5 学术断言强度标尺",
    refReadingBankTitle: "24 条跨学科精读例句库",
    refPhraseTitle: "中英文学术句式库（避免夸大 vs. 严谨表达）",
    refProfileTitle: "内置期刊与学位论文配置说明",
    thProfile: "配置代号",
    thVenue: "适用期刊 / 场景",
    thLimits: "摘要长度上限",
    thNotes: "核心规则要点",
    kpiScore: "就绪度评分",
    kpiP0: "P0 阻断项",
    kpiP1: "P1 重要项",
    kpiP2: "P2 建议项",
    noIssues: "未发现问题。",
    fixPrefix: "修改建议：",
    copiedToast: "已复制",
    exportEmptyErr: "请先运行一次检查再导出报告。",
    fileTooLarge: "所选文件超过本地浏览器工作台 2 MiB 上限，请改用命令行（CLI）模式处理较大文件。",
    fileReadError: "读取所选本地文件失败。",
  },
};

function t(key) {
  return (I18N[UI_LANG] && I18N[UI_LANG][key]) || I18N.en[key] || key;
}

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function applyI18n() {
  document.documentElement.lang = UI_LANG === "zh" ? "zh-CN" : "en";
  document.getElementById("btn-lang").textContent = t("btnLang");
  document.querySelectorAll("[data-i18n]").forEach(el => {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = t(key);
  });
  document.querySelectorAll("[data-i18n-ph]").forEach(el => {
    const key = el.getAttribute("data-i18n-ph");
    if (key) el.setAttribute("placeholder", t(key));
  });
  for (const [key, entry] of Object.entries(LAST_REPORTS)) {
    renderReportBlock(entry.report, entry.summaryId, entry.listId, key);
  }
}

function switchTab(id) {
  document.querySelectorAll(".panel").forEach(el => el.classList.remove("active"));
  document.querySelectorAll(".tab-btn").forEach(el => el.classList.remove("active"));
  document.getElementById("tab-" + id).classList.add("active");
  document.querySelector('.tab-btn[data-tab="' + id + '"]').classList.add("active");
}

function toggleLang() {
  UI_LANG = UI_LANG === "en" ? "zh" : "en";
  applyI18n();
}

function _errorBannerForTarget(targetId) {
  if (!targetId) return "audit-error";
  if (targetId.startsWith("read-")) return "read-error";
  if (targetId.startsWith("bib-")) return "bib-error";
  if (targetId.startsWith("ev-")) return "ev-error";
  if (targetId.startsWith("reb-")) return "reb-error";
  return "audit-error";
}

function pickFileInto(targetId, accept) {
  PICKER_TARGET_ID = targetId;
  const picker = document.getElementById("local-file-picker");
  picker.value = "";
  picker.accept = accept || "";
  picker.click();
}

const MAX_CLIENT_FILE_BYTES = 2 * 1024 * 1024;
document.getElementById("local-file-picker").addEventListener("change", (ev) => {
  const file = ev.target.files && ev.target.files[0];
  if (!file || !PICKER_TARGET_ID) return;
  const errId = _errorBannerForTarget(PICKER_TARGET_ID);
  showError(errId, null);
  if (file.size > MAX_CLIENT_FILE_BYTES) {
    showError(errId, t("fileTooLarge"));
    return;
  }
  const targetId = PICKER_TARGET_ID;
  const reader = new FileReader();
  reader.onload = () => {
    const el = document.getElementById(targetId);
    if (el) el.value = String(reader.result || "");
  };
  reader.onerror = () => {
    showError(errId, t("fileReadError"));
  };
  reader.readAsText(file, "UTF-8");
});

async function copyTextarea(textareaId, toastId) {
  const txt = document.getElementById(textareaId).value;
  if (!txt) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(txt);
    } else {
      const el = document.getElementById(textareaId);
      el.select();
      document.execCommand("copy");
    }
    const toast = document.getElementById(toastId);
    if (toast) {
      toast.textContent = t("copiedToast");
      setTimeout(() => { toast.textContent = ""; }, 1800);
    }
  } catch (_e) {}
}

function downloadTextBlob(txt, filename, mime) {
  const blob = new Blob([txt], { type: mime || "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function downloadTextarea(textareaId, filename) {
  const txt = document.getElementById(textareaId).value;
  if (!txt) return;
  downloadTextBlob(txt, filename, "text/plain;charset=utf-8");
}

async function apiPost(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {})
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function renderReportBlock(report, summaryId, listId, cacheKey) {
  if (cacheKey) {
    LAST_REPORTS[cacheKey] = { report, summaryId, listId };
  }
  const counts = report.summary || { P0: 0, P1: 0, P2: 0 };
  const score = report.readiness_score != null ? report.readiness_score : 100;
  document.getElementById(summaryId).innerHTML = `
    <div class="kpi-row">
      <div class="kpi"><div class="val">${esc(score)}/100</div><div class="lbl">${esc(t("kpiScore"))}</div></div>
      <div class="kpi"><div class="val" style="color:var(--p0)">${esc(counts.P0)}</div><div class="lbl">${esc(t("kpiP0"))}</div></div>
      <div class="kpi"><div class="val" style="color:var(--p1)">${esc(counts.P1)}</div><div class="lbl">${esc(t("kpiP1"))}</div></div>
      <div class="kpi"><div class="val" style="color:var(--p2)">${esc(counts.P2)}</div><div class="lbl">${esc(t("kpiP2"))}</div></div>
    </div>
  `;
  const findings = report.findings || [];
  if (!findings.length) {
    document.getElementById(listId).innerHTML = `<div class="finding" style="border-left-color:var(--ok);background:var(--ok-bg)"><strong>${esc(t("noIssues"))}</strong></div>`;
    return;
  }
  document.getElementById(listId).innerHTML = findings.map(f => `
    <div class="finding ${esc(f.severity)}">
      <div class="finding-head">
        <span class="pill ${esc(f.severity)}">${esc(f.severity)}</span>
        <span>${esc(f.rule_id)}</span>
        <span class="muted">· ${esc(f.category)} · ${esc(f.file)}${f.line ? ":" + esc(f.line) : ""}</span>
      </div>
      <div style="margin-top:4px">${esc(f.message)}</div>
      ${f.excerpt ? `<div class="excerpt">${esc(f.excerpt)}</div>` : ""}
      ${f.suggestion ? `<div class="suggestion"><strong>${esc(t("fixPrefix"))}</strong> ${esc(f.suggestion)}</div>` : ""}
    </div>
  `).join("");
}

function showError(id, err) {
  document.getElementById(id).innerHTML = err ? `<div class="error-banner">${esc(err.message || err)}</div>` : "";
}

async function runDecode() {
  showError("read-error", null);
  try {
    const data = await apiPost("/api/decode", {
      text: document.getElementById("read-text").value,
      notes_text: document.getElementById("read-note").value,
    });
    const dec = data.decoded;
    if (dec) {
      const s = dec.summary;
      document.getElementById("read-summary").innerHTML = `
        <div class="kpi-row">
          <div class="kpi"><div class="val">${esc(s.sentences_decoded)}</div><div class="lbl">Sentences</div></div>
          <div class="kpi"><div class="val">${esc(s.strongest_epistemic_level)}</div><div class="lbl">Strongest</div></div>
          <div class="kpi"><div class="val">${esc(s.most_cautious_epistemic_level)}</div><div class="lbl">Most Cautious</div></div>
          <div class="kpi"><div class="val" style="color:var(--p1)">${esc(s.boundary_alert_count)}</div><div class="lbl">RDG Alerts</div></div>
        </div>
      `;
      document.getElementById("read-sentences").innerHTML = (dec.sentences || []).map((sd, idx) => `
        <div class="phrase-card">
          <div class="finding-head">
            <span class="pill lvl">${esc(sd.epistemic_level)}</span>
            <span>#${idx + 1} · ${esc(sd.claim_layer)}</span>
            <span class="muted">· ${esc(sd.epistemic_label)}</span>
          </div>
          <div class="excerpt">${esc(sd.sentence)}</div>
          ${sd.epistemic_cues.length ? `<div class="muted" style="margin-top:4px"><strong>Cues:</strong> ${esc(sd.epistemic_cues.join(", "))}</div>` : ""}
          ${sd.scope_and_syntax_cues.length ? `<div class="muted" style="margin-top:4px"><strong>Scope/Syntax:</strong> ${esc(sd.scope_and_syntax_cues.join(" ; "))}</div>` : ""}
          ${(sd.findings || []).map(f => `
            <div class="finding ${esc(f.severity)}" style="margin-top:8px;margin-bottom:0">
              <div class="finding-head"><span class="pill ${esc(f.severity)}">${esc(f.severity)}</span><span>${esc(f.rule_id)}</span></div>
              <div style="margin-top:4px">${esc(f.message)}</div>
              <div class="suggestion"><strong>${esc(t("fixPrefix"))}</strong> ${esc(f.suggestion)}</div>
            </div>
          `).join("")}
        </div>
      `).join("");
    }
    const wrap = document.getElementById("read-ledger-wrap");
    if (data.ledger_csv && (data.cards || []).length) {
      wrap.style.display = "block";
      document.getElementById("read-ledger-csv").value = data.ledger_csv;
    } else {
      wrap.style.display = "none";
    }
  } catch (e) { showError("read-error", e); }
}

function loadDemoRead() {
  if (!META) return;
  document.getElementById("read-text").value = META.demos.reading_excerpt;
  document.getElementById("read-note").value = META.demos.reading_note;
  runDecode();
}

function sendNoteToAudit() {
  const noteVal = document.getElementById("read-note").value;
  if (noteVal.trim()) {
    document.getElementById("audit-reading-notes").value = noteVal;
  }
  switchTab("audit");
}

async function runAudit() {
  showError("audit-error", null);
  try {
    const data = await apiPost("/api/audit", {
      manuscript: document.getElementById("audit-ms").value,
      format: document.getElementById("audit-format").value,
      profile: document.getElementById("audit-profile").value,
      bib: document.getElementById("audit-bib").value,
      ledger: document.getElementById("audit-ledger").value,
      reading_notes: document.getElementById("audit-reading-notes").value,
    });
    LAST_EXPORTS = data.exports || {};
    renderReportBlock(data.report, "audit-summary", "audit-findings", "audit");
  } catch (e) { showError("audit-error", e); }
}

function downloadExport(kind) {
  const txt = LAST_EXPORTS[kind];
  if (!txt) { showError("audit-error", t("exportEmptyErr")); return; }
  const ext = kind === "sarif" ? "sarif.json" : (kind === "html" ? "html" : "md");
  const mime = kind === "html" ? "text/html;charset=utf-8" : "text/plain;charset=utf-8";
  downloadTextBlob(txt, "paperrigor_report." + ext, mime);
}

async function runBib() {
  showError("bib-error", null);
  try {
    const data = await apiPost("/api/bib", {
      bib: document.getElementById("bib-input").value,
      manuscript: document.getElementById("bib-ms").value,
      strip_internal_notes: document.getElementById("bib-strip-notes").checked,
    });
    renderReportBlock(data.report, "bib-summary", "bib-findings", "bib");
    document.getElementById("bib-fixed").value = data.fixed_bib || "";
  } catch (e) { showError("bib-error", e); }
}

async function runEvidence() {
  showError("ev-error", null);
  try {
    const data = await apiPost("/api/evidence", {
      ledger: document.getElementById("ev-csv").value,
      bib: document.getElementById("ev-bib").value,
    });
    renderReportBlock(data.report, "ev-summary", "ev-findings", "evidence");
  } catch (e) { showError("ev-error", e); }
}

async function scaffoldRebuttal() {
  showError("reb-error", null);
  try {
    const data = await apiPost("/api/rebuttal/scaffold", {
      comments: document.getElementById("reb-comments").value,
      lang: document.getElementById("reb-lang").value,
    });
    document.getElementById("reb-response").value = data.letter || "";
  } catch (e) { showError("reb-error", e); }
}

async function checkRebuttal() {
  showError("reb-error", null);
  try {
    const data = await apiPost("/api/rebuttal/check", {
      response: document.getElementById("reb-response").value,
      comments: document.getElementById("reb-comments").value,
      manuscript: document.getElementById("reb-ms").value,
    });
    renderReportBlock(data.report, "reb-summary", "reb-findings", "rebuttal");
  } catch (e) { showError("reb-error", e); }
}

function loadDemoAudit(lang) {
  if (!META) return;
  if (lang === "zh") {
    document.getElementById("audit-ms").value = META.demos.zh_md;
    document.getElementById("audit-bib").value = "";
    document.getElementById("audit-ledger").value = "";
    document.getElementById("audit-reading-notes").value = "";
    document.getElementById("audit-format").value = "markdown";
    document.getElementById("audit-profile").value = "thesis";
  } else {
    document.getElementById("audit-ms").value = META.demos.latex;
    document.getElementById("audit-bib").value = META.demos.bib;
    document.getElementById("audit-ledger").value = META.demos.ledger;
    document.getElementById("audit-reading-notes").value = META.demos.reading_note;
    document.getElementById("audit-format").value = "latex";
    document.getElementById("audit-profile").value = "optica";
  }
  runAudit();
}
function loadDemoBib() {
  if (!META) return;
  document.getElementById("bib-input").value = META.demos.bib;
  document.getElementById("bib-ms").value = META.demos.latex;
  runBib();
}
function loadDemoEvidence() {
  if (!META) return;
  document.getElementById("ev-csv").value = META.demos.ledger;
  document.getElementById("ev-bib").value = META.demos.bib;
  runEvidence();
}
function loadDemoRebuttal(lang) {
  if (!META) return;
  if (lang === "zh") {
    document.getElementById("reb-comments").value = META.demos.zh_comments;
    document.getElementById("reb-lang").value = "zh";
  } else {
    document.getElementById("reb-comments").value = META.demos.comments;
    document.getElementById("reb-lang").value = "en";
  }
  scaffoldRebuttal();
}

function formatProfileLimits(p) {
  const parts = [];
  if (p.abstract_max_words) parts.push("&le; " + esc(p.abstract_max_words) + " words");
  if (p.abstract_max_chars) parts.push("&le; " + esc(p.abstract_max_chars) + " chars");
  if (p.abstract_max_chars_zh) parts.push("&le; " + esc(p.abstract_max_chars_zh) + " ZH chars");
  return parts.join(" / ") || "flexible";
}

function renderReadingBank() {
  if (!META) return;
  const mod = document.getElementById("bank-module-filter").value;
  const items = mod === "all" ? META.reading_bank : META.reading_bank.filter(x => x.module === mod);
  document.getElementById("reading-bank-list").innerHTML = items.map(ex => `
    <div class="phrase-card">
      <div class="finding-head">
        <span class="pill lvl">${esc(ex.example_id)}</span>
        <span class="pill lvl">${esc(ex.epistemic_level)}</span>
        <span>${esc(ex.discipline)} · ${esc(ex.subpattern)}</span>
      </div>
      <div class="excerpt" style="margin-top:6px">${esc(ex.original_sentence)}</div>
      <div style="margin-top:6px"><strong>中文准确理解：</strong>${esc(ex.core_meaning_zh)}</div>
      <div class="weak" style="margin-top:4px"><strong>常见误读：</strong>${esc(ex.cn_pitfall)}</div>
      <div class="strong" style="margin-top:4px"><strong>写作改写示范：</strong>${esc(ex.en_rewrite_improved)}</div>
      <div class="muted" style="margin-top:4px"><strong>Takeaway:</strong> ${esc(ex.key_takeaway)}</div>
    </div>
  `).join("");
}

async function init() {
  META = await apiPost("/api/meta", {});
  const sel = document.getElementById("audit-profile");
  sel.innerHTML = META.profiles.map(p => `<option value="${esc(p.name)}">${esc(p.name)} — ${esc(p.display_name)}</option>`).join("");
  document.getElementById("scale-table").innerHTML = META.epistemic_scale.map(lv => `
    <tr>
      <td><span class="pill lvl">${esc(lv.level)}</span></td>
      <td><strong>${esc(lv.en_label)}</strong><div class="muted">${esc(lv.zh_label)}</div></td>
      <td>${esc(lv.verbs.join(", "))}</td>
      <td>${esc(lv.evidence_threshold)}</td>
    </tr>
  `).join("");
  renderReadingBank();
  document.getElementById("profiles-table").innerHTML = META.profiles.map(p => `
    <tr>
      <td><strong>${esc(p.name)}</strong></td>
      <td>${esc(p.display_name)}</td>
      <td>${formatProfileLimits(p)}</td>
      <td>${esc(p.notes)}</td>
    </tr>
  `).join("");
  document.getElementById("phrasebank-list").innerHTML = META.phrasebank.map(item => `
    <div class="phrase-card">
      <strong>${esc(item.id)} · ${esc(item.category)} / ${esc(item.category_zh)}</strong>
      <div class="weak" style="margin-top:6px"><strong>Avoid (EN):</strong> ${esc(item.weak_en)}</div>
      <div class="strong"><strong>Prefer (EN):</strong> ${esc(item.strong_en)}</div>
      <div class="weak" style="margin-top:6px"><strong>避免 (ZH):</strong> ${esc(item.weak_zh)}</div>
      <div class="strong"><strong>推荐 (ZH):</strong> ${esc(item.strong_zh)}</div>
      <div class="muted" style="margin-top:6px">${esc(item.why)}</div>
    </div>
  `).join("");
  applyI18n();
}
init();
</script>
</body>
</html>
"""


class PaperRigorHTTPHandler(BaseHTTPRequestHandler):
    """Minimal, security-hardened local HTTP handler."""

    server_version = f"PaperRigor/{__version__}"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_headers(self, status: int, content_type: str, length: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Connection", "close")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            (
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'self';"
            ),
        )
        self.end_headers()

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_headers(int(status), "application/json; charset=utf-8", len(body))
        self.wfile.write(body)
        self.wfile.flush()

    def _allowed_hosts(self) -> set[str]:
        port = self.server.server_address[1]
        bound = str(getattr(self.server, "bound_host", "127.0.0.1")).lower()
        allowed = {
            f"127.0.0.1:{port}",
            f"localhost:{port}",
        }
        if port == 80:
            allowed.update({"127.0.0.1", "localhost"})
        if bound and bound not in ("0.0.0.0", ""):
            allowed.add(f"{bound}:{port}")
            if port == 80:
                allowed.add(bound)
        return allowed

    def _validate_host(self) -> bool:
        bound = str(getattr(self.server, "bound_host", "127.0.0.1")).lower()
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if not host_hdr:
            self._send_json(
                HTTPStatus.BAD_REQUEST if bound == "0.0.0.0" else HTTPStatus.FORBIDDEN,
                {"error": "Missing Host header."},
            )
            return False
        if bound == "0.0.0.0":
            return True
        if host_hdr not in self._allowed_hosts():
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "Forbidden: invalid Host header (DNS rebinding protection)."},
            )
            return False
        return True

    def _drain_small_body(self, limit: int = 65536) -> None:
        """Drain a small fixed-length POST body before closing so loopback clients do not see TCP RST."""
        if self.headers.get("Transfer-Encoding"):
            return
        cl_raw = self.headers.get("Content-Length")
        if not cl_raw:
            return
        try:
            length = int(cl_raw.strip())
        except ValueError:
            return
        if 0 < length <= limit:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def _validate_post_security(self) -> bool:
        if not self._validate_host():
            self._drain_small_body()
            return False

        sec_fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
            self._drain_small_body()
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": f"Forbidden: cross-site request blocked (Sec-Fetch-Site={sec_fetch_site})."},
            )
            return False

        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin:
            allowed_origins = {f"http://{h}" for h in self._allowed_hosts()}
            bound = str(getattr(self.server, "bound_host", "127.0.0.1")).lower()
            host_hdr = (self.headers.get("Host") or "").strip().lower()
            if bound == "0.0.0.0" and host_hdr:
                allowed_origins.add(f"http://{host_hdr}")
            if origin not in allowed_origins:
                self._drain_small_body()
                self._send_json(
                    HTTPStatus.FORBIDDEN,
                    {"error": "Forbidden: cross-origin POST rejected."},
                )
                return False

        if self.headers.get("Transfer-Encoding"):
            self._send_json(
                HTTPStatus.NOT_IMPLEMENTED,
                {"error": "Transfer-Encoding is not supported; send a fixed Content-Length."},
            )
            return False

        ctype_raw = self.headers.get("Content-Type") or ""
        media_type = ctype_raw.split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            self._drain_small_body()
            self._send_json(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                {"error": "Unsupported Media Type: Content-Type must be application/json."},
            )
            return False

        return True

    def do_GET(self) -> None:
        if not self._validate_host():
            return
        if self.path in ("/", "/index.html"):
            body = WORKBENCH_HTML.encode("utf-8")
            self._send_headers(HTTPStatus.OK, "text/html; charset=utf-8", len(body))
            self.wfile.write(body)
            return
        if self.path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "version": __version__})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        if not self._validate_post_security():
            return

        cl_raw = self.headers.get("Content-Length")
        if cl_raw is None:
            length = 0
        else:
            try:
                length = int(cl_raw.strip())
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length header."})
                return
            if length < 0:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Content-Length must be non-negative."})
                return

        if length > MAX_BODY_BYTES:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"Payload exceeds {MAX_BODY_BYTES} byte limit."},
            )
            return

        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("JSON body must be an object.")
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON body: {exc}"})
            return

        status, resp_obj = handle_api_request(self.path, payload)
        self._send_json(int(status), resp_obj)


def create_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    """Create a local PaperRigor IPv4 HTTP server instance (useful for both CLI and tests)."""
    if ":" in host:
        raise ValueError(
            f"IPv6 literal host '{host}' is not supported by the IPv4 local workbench "
            "(kept IPv4-only to avoid direct socket imports). Use '127.0.0.1' or 'localhost'."
        )
    server = ThreadingHTTPServer((host, port), PaperRigorHTTPHandler)
    server.bound_host = host  # type: ignore[attr-defined]
    return server


def serve_workbench(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    """Run the local IPv4 loopback browser workbench until interrupted."""
    if ":" in host:
        raise ValueError(
            f"IPv6 literal host '{host}' is not supported by the IPv4 local workbench "
            "(kept IPv4-only to avoid direct socket imports). Use '127.0.0.1' or 'localhost'."
        )
    if host not in ("127.0.0.1", "localhost"):
        print(
            f"Warning: binding to non-loopback host '{host}'. Prefer 127.0.0.1 for unpublished drafts.",
            file=sys.stderr,
        )
    server = create_server(host=host, port=port)
    actual_port = server.server_address[1]
    browser_host = "127.0.0.1" if host == "0.0.0.0" else host
    url = f"http://{browser_host}:{actual_port}/"
    print(f"PaperRigor local workbench running at {url} (local IPv4; zero browser outbound HTTP; Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping PaperRigor workbench.")
    finally:
        server.server_close()

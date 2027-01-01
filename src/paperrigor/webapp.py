"""Zero-dependency local browser workbench for PaperRigor (bound to 127.0.0.1).

v0.9.0 Graduate-Student 4-Step Natural Workflow UI:
1. Read & Synthesize: local PDFs / Zotero 7 Markdown exports -> L1-L5 cards, Synthesis Matrix, Review Outline, CIT-005 bridge.
2. Check My Draft: drag-and-drop .docx / .md / .tex -> ai_risks calm default + built-in 5-min L0 Number Audit Sheet + collapsible Advanced/BibTeX drawers.
3. Compare Drafts (v1 -> v2): cross-version & cross-format (.docx/.md/.tex) diff surfacing numeric drift, citation changes, epistemic tone upgrades, and copy-ready Advisor Revision Summary.
4. Advisor & Reviewer Replies: extract Word .docx margin comments with anchor spans or paste reviewer text -> point-by-point response template + REB-001..006 audit.

100% backward-compatible with all v0.8.1 /api/* endpoints and strict loopback HTTP security hardening.
"""

from __future__ import annotations

import base64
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
from .bridge import audit_recman_bridge, parse_recman_bridge_text
from .claim_graph import (
    audit_claim_graph,
    render_claim_graph_markdown,
    render_claim_graph_mermaid,
    scaffold_claim_graph,
)
from .config import PaperRigorConfig, normalize_focus
from .data_claims import (
    audit_metrics_json,
    build_data_audit_sheet,
    parse_metrics_json_text,
    render_data_audit_sheet,
)
from .diff_engine import compare_manuscripts, render_diff_text
from .docx_parser import parse_docx_bytes
from .evidence import LEDGER_HEADERS, audit_evidence_ledger, parse_evidence_ledger_text
from .parsers import parse_latex_text, parse_markdown_text
from .pdf_extract import extract_pdf_bytes, extract_pdf_reading_cards
from .phrasebank import PHRASEBANK
from .profiles import PROFILES
from .reading import (
    audit_citation_epistemic_alignment,
    decode_academic_text,
    load_reading_cards_from_text,
    parse_zotero_or_obsidian_notes,
    reading_cards_to_ledger_rows,
)
from .reading_bank import EPISTEMIC_SCALE, READING_EXAMPLES_BANK
from .rebuttal import (
    audit_rebuttal,
    parse_docx_advisor_comments,
    parse_reviewer_comments,
    scaffold_response_letter,
)
from .reporters import render_html, render_markdown, render_sarif
from .review_ledger import (
    adjudicate_finding,
    export_handoff,
    new_review_ledger,
    summarize_ledger,
    sync_ledger,
)
from .revision_loop import render_closure_markdown, verify_revision_closure
from .rules import audit_manuscript
from .synthesis import synthesize_reading_cards

MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MiB cap (supports base64 .docx/.pdf uploads locally)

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
Theme: Thermal Drift Mechanisms
Only tested in dry nitrogen at 25 C; humid air not evaluated.
"""

DEMO_READING_NOTE_2 = """---
citekey: li2023thermal
title: "Humidity-compensated polysilicon thermal flow sensors under cyclic loading"
layer: 2
epistemic_level: L3
zotero: "zotero://select/items/@li2023thermal"
---

# Humidity-compensated polysilicon thermal flow sensors under cyclic loading

## What It Actually Claims
> "Dual-bridge compensation suggests a 38% reduction in humidity-induced baseline drift across n = 12 chips at 60% RH (p. 7)." ([Li et al., 2023, p. 7](zotero://open-pdf/library/items/LI23?page=7))
Theme: Thermal Drift Mechanisms
Benchtop chamber only; long-term field fouling remains untested.
"""

DEMO_LATEX = r"""\documentclass{article}
\title{Thermal Flow Sensor Calibration Under Cyclic Humidity}
\begin{document}
\begin{abstract}
We evaluated n = 12 microfluidic thermal flow sensors and measured a mean sensitivity of 42.5 +/- 0.8 mV/(m/s), improving baseline stability by 22\% over the uncompensated bridge.
\end{abstract}
\section{Introduction}
Prior work proved that MEMS bridges completely eliminate thermal drift \cite{smith2021}. Dual-bridge compensation reduces humidity error \cite{li2023thermal}.
\section{Methods}
We fabricated n = 10 silicon-nitride sensor dies and tested each chip across 25--60 C dry nitrogen and 60\% RH air.
\section{Results}
Across all devices, mean sensitivity reached 41.2 +/- 0.8 mV/(m/s) with response time 0.38 ms (p = 0.012). Figure \ref{fig:curve} shows the red curve compared with the blue curve.
\begin{figure}
\caption{Comparison of red and blue curves.}
\label{fig:curve}
\end{figure}
\end{document}
"""

DEMO_ZH_MD = """# 固态电池复合隔热层热失控抑制实验研究

## 摘要
本研究对 n = 12 组电芯样品开展绝热加速量热测试，复合隔热层将热蔓延延迟时间提升至 128.4 ± 6.2 s，较对照组提升 24.5%。

## 1. 引言
已有文献证实传统气凝胶隔热垫可彻底杜绝热蔓延 [@smith2021]。双层相变结构在湿热循环下提示具有更低热导率 [@li2023thermal]。

## 2. 实验方法
共制备 n = 10 组软包电芯样品，在 25 °C 环境舱中完成针刺触发测试。

## 3. 实验结果
测得热蔓延延迟时间为 121.0 ± 6.2 s（p = 0.018），峰值温升下降 24.5%。有限元仿真结果实测证实了该结构在极端工况下绝对安全。

**图 1**：红蓝曲线对比。
"""

DEMO_DIFF_V1 = """# Thermal Flow Sensor Evaluation Under Cyclic Humidity

## Abstract
We evaluated n = 10 sensor chips across dry nitrogen and humid air, observing a mean sensitivity of 41.2 +/- 0.9 mV/(m/s) (p = 0.042).

## Introduction
Prior work suggested that MEMS bridges may partially reduce thermal drift [@smith2021].

## Results
Across n = 10 chips, mean sensitivity reached 41.2 +/- 0.9 mV/(m/s) with a 18.5% reduction in baseline drift (p = 0.042).
"""

DEMO_DIFF_V2 = """# Thermal Flow Sensor Evaluation Under Cyclic Humidity

## Abstract
We evaluated n = 12 sensor chips across dry nitrogen and humid air, observing a mean sensitivity of 42.5 +/- 0.8 mV/(m/s) (p = 0.012).

## Introduction
Prior work conclusively proved that MEMS bridges eliminate thermal drift [@smith2021]. Recent chamber studies also indicate humidity compensation benefits [@li2023thermal].

## Results
Across n = 12 chips, mean sensitivity reached 42.5 +/- 0.8 mV/(m/s) with a 22.0% reduction in baseline drift (p = 0.012).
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

@article{li2023thermal,
  title = {Humidity-compensated polysilicon thermal flow sensors under cyclic loading},
  author = {Li, Wei and Chen, Ming},
  journal = {Sensors and Actuators A},
  year = {2023},
  pages = {104--115},
  doi = {10.1000/j.sna.2023.04}
}

@article{unused2020,
  title = {Unused Reference Entry},
  author = {Doe, Jane},
  journal = {Sensors Review},
  year = {2020}
}
"""

DEMO_LEDGER = """claim_id,section,claim_summary,evidence_tier,source_ref,reading_depth,condition_scope,verification_status,notes
CLM-01,Sec. 3.1,Benchtop sensitivity reached 42.5 +/- 0.8 mV/(m/s),MEASURED,file:data/calibration_run.csv,PRIMARY_DATA,25 +/- 1 C dry air n=12,VERIFIED,Measured on Rev-A chips
CLM-02,Abstract,Rev-B micro-trench reduces response time to 0.25 ms,UNVERIFIED_DESIGN,sim/revB_fem.mph,DESIGN_DOC,Ideal laminar flow,VERIFIED,Improperly marked VERIFIED before fabrication
CLM-03,Sec. 1 / Fig. 1,Prior CMOS sensor reached 0.4 ms response,LITERATURE,bib:smith2021,ABSTRACT_ONLY,Ambient air,NEEDS_FULLTEXT,Abstract-only feeding figure
"""

DEMO_COMMENTS = """Reviewer 1:
1. The abstract reports n = 12 chips, whereas Methods reports n = 10 chips. Please reconcile the sample size and specify whether excluded dies were omitted before analysis.
2. In the Introduction, Smith et al. (2021) is cited as having "proved" drift elimination, although their study only tested dry nitrogen. Please tone down this claim.

Reviewer 2:
- Figure 1 caption relies only on color ("red and blue curves"). Please add line styles and error-bar definitions.
"""

DEMO_ZH_COMMENTS = """导师修改意见（Word 批注示例）：
1、摘要中写明 n = 12 组电芯，但实验方法部分写的是 n = 10 组，请核对最终纳入统计的样本量并统一口径。
2、引言中对 smith2021 的引述使用了“证实彻底杜绝”，但原文献仅在干燥氮气下测试，请改回谨慎语气。
3、图 1 题注仅以红蓝颜色区分曲线，请补充线型/符号与误差棒（SD 或 IQR）定义。
"""


def _decode_base64_file(b64_text: str, label: str) -> bytes:
    if not b64_text or not isinstance(b64_text, str):
        raise ValueError(f"Missing base64 content for {label}.")
    cleaned = b64_text.split(",", 1)[-1].strip()
    try:
        return base64.b64decode(cleaned, validate=True)
    except Exception as exc:
        raise ValueError(f"Invalid base64 encoding for {label}: {exc}") from exc


def _parse_text_manuscript(text: str, fmt: str, filename: str = "") -> Any:
    chosen = (fmt or "auto").strip().lower()
    if chosen == "auto":
        if "\\begin{document}" in text or "\\section{" in text or "\\documentclass" in text:
            chosen = "latex"
        else:
            chosen = "markdown"
    if chosen == "latex":
        return parse_latex_text(text, filename=filename or "manuscript.tex")
    return parse_markdown_text(text, filename=filename or "manuscript.md")


def _parse_payload_manuscript(
    payload: dict[str, Any],
    *,
    text_key: str = "manuscript",
    docx_key: str = "manuscript_docx_b64",
    fmt_key: str = "format",
    name_key: str = "manuscript_filename",
) -> tuple[Any, list[dict[str, Any]] | None, dict[str, Any] | None]:
    docx_b64 = payload.get(docx_key)
    fname = str(payload.get(name_key) or "").strip()
    if docx_b64:
        raw = _decode_base64_file(str(docx_b64), fname or "manuscript.docx")
        ms, comments, meta = parse_docx_bytes(raw, filename=fname or "manuscript.docx")
        return ms, [c.to_dict() for c in comments], meta
    ms_text = str(payload.get(text_key) or "")
    if not ms_text.strip():
        return None, None, None
    fmt = str(payload.get(fmt_key) or "auto")
    return _parse_text_manuscript(ms_text, fmt, filename=fname), None, None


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
                    "reading_note_2": DEMO_READING_NOTE_2,
                    "latex": DEMO_LATEX,
                    "zh_md": DEMO_ZH_MD,
                    "diff_v1": DEMO_DIFF_V1,
                    "diff_v2": DEMO_DIFF_V2,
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

        if path == "/api/read/pdf":
            pdf_b64 = payload.get("pdf_b64")
            fname = str(payload.get("filename") or "paper.pdf").strip()
            if not pdf_b64:
                return HTTPStatus.BAD_REQUEST, {"error": "Provide 'pdf_b64' for local PDF extraction."}
            raw_pdf = _decode_base64_file(str(pdf_b64), fname)
            pdf_doc = extract_pdf_bytes(raw_pdf, source_name=fname)
            citekey = str(payload.get("citekey") or "").strip()
            max_cards = int(payload.get("max_cards", 25))
            cards = extract_pdf_reading_cards(pdf_doc, citekey=citekey, max_cards=max(1, min(100, max_cards)))
            syn = synthesize_reading_cards(cards, lang=str(payload.get("lang") or "en"))
            return HTTPStatus.OK, {
                "pdf_diagnostics": {
                    "source_name": pdf_doc.source_name,
                    "backend": pdf_doc.backend,
                    "extraction_quality": pdf_doc.extraction_quality,
                    "total_pages": pdf_doc.total_pages,
                    "extracted_pages": len([p for p in pdf_doc.pages if p.char_count > 0]),
                    "total_chars": sum(p.char_count for p in pdf_doc.pages),
                    "warnings": pdf_doc.warnings,
                },
                "card_count": len(cards),
                "cards": [c.to_dict() for c in cards],
                "citation_strength_csv": syn["citation_strength_csv"],
                "outline_markdown": syn["outline_markdown"],
                "matrix_markdown": syn["matrix_markdown"],
            }

        if path == "/api/read/synthesize":
            items = payload.get("items") or []
            if not isinstance(items, list) or not items:
                return HTTPStatus.BAD_REQUEST, {"error": "Provide a non-empty list of reading items (PDFs or Markdown notes)."}
            cards = []
            pdf_diags: list[dict[str, Any]] = []
            for idx, it in enumerate(items, start=1):
                if not isinstance(it, dict):
                    continue
                kind = str(it.get("kind") or "md").strip().lower()
                fname = str(it.get("filename") or f"item_{idx}.{kind}").strip()
                ck = str(it.get("citekey") or "").strip()
                if kind == "pdf" or fname.lower().endswith(".pdf"):
                    raw_pdf = _decode_base64_file(str(it.get("content_b64") or ""), fname)
                    pdoc = extract_pdf_bytes(raw_pdf, source_name=fname)
                    pdf_diags.append(
                        {
                            "source_name": fname,
                            "backend": pdoc.backend,
                            "extraction_quality": pdoc.extraction_quality,
                            "total_pages": pdoc.total_pages,
                            "warnings": pdoc.warnings,
                        }
                    )
                    cards.extend(extract_pdf_reading_cards(pdoc, citekey=ck, max_cards=25))
                else:
                    txt = str(it.get("text") or "")
                    if not txt.strip() and it.get("content_b64"):
                        txt = _decode_base64_file(str(it["content_b64"]), fname).decode("utf-8-sig", errors="replace")
                    if txt.strip():
                        parsed_c = load_reading_cards_from_text(txt, source_file=fname)
                        if ck:
                            for c in parsed_c:
                                c.citekey = ck
                        cards.extend(parsed_c)
            bib_text = str(payload.get("bib") or "")
            bib_entries = parse_bibtex_text(bib_text, filename="references.bib") if bib_text.strip() else None
            lang = str(payload.get("lang") or "en")
            raw_links = payload.get("paper_links")
            paper_links = (
                {str(k): str(v) for k, v in raw_links.items()}
                if isinstance(raw_links, dict)
                else None
            )
            allow_auto_link = bool(payload.get("allow_auto_link", True))
            syn = synthesize_reading_cards(
                cards,
                bib_entries=bib_entries,
                lang=lang,
                paper_links=paper_links,
                allow_auto_link=allow_auto_link,
            )
            syn["pdf_diagnostics"] = pdf_diags
            syn["ledger_csv"] = _cards_to_csv_text(cards)
            return HTTPStatus.OK, syn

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
            ms, docx_comments, docx_meta = _parse_payload_manuscript(payload)
            if ms is None:
                return HTTPStatus.BAD_REQUEST, {"error": "Manuscript text or .docx file is required."}
            profile = str(payload.get("profile", "general"))
            focus_raw = payload.get("focus")
            focus = normalize_focus(str(focus_raw)) if focus_raw else None
            bib_text = str(payload.get("bib", "") or "")
            ledger_text = str(payload.get("ledger", "") or "")
            reading_notes_text = str(payload.get("reading_notes", "") or "")
            metrics_text = str(payload.get("metrics", "") or "")
            bridge_text = str(payload.get("recman_bridge", "") or "")
            claim_graph_raw = payload.get("claim_graph")
            claim_graph_data = None
            if isinstance(claim_graph_raw, dict):
                claim_graph_data = claim_graph_raw
            elif isinstance(claim_graph_raw, str) and claim_graph_raw.strip():
                try:
                    claim_graph_data = json.loads(claim_graph_raw)
                except json.JSONDecodeError as exc:
                    return HTTPStatus.BAD_REQUEST, {"error": f"Invalid claim_graph JSON: {exc}"}

            bib_entries = parse_bibtex_text(bib_text, filename="references.bib") if bib_text.strip() else None
            cfg = PaperRigorConfig(profile=profile)
            report = audit_manuscript(
                ms,
                profile_name=profile,
                config=cfg,
                bib_entries=bib_entries,
                focus=focus,
                metrics_text=metrics_text if metrics_text.strip() else None,
                recman_bridge_text=bridge_text if bridge_text.strip() else None,
                claim_graph_data=claim_graph_data,
            )

            if ledger_text.strip():
                rows = parse_evidence_ledger_text(ledger_text)
                ev_report = audit_evidence_ledger(rows, bib_entries=bib_entries, base_dir=None, target_name="evidence_ledger.csv")
                report.findings.extend(ev_report.findings)
                report.executed_rules = sorted(set(report.executed_rules) | set(ev_report.executed_rules))
                report.metrics["ledger_claims"] = len(rows)

            if reading_notes_text.strip():
                cards = load_reading_cards_from_text(reading_notes_text, source_file="reading_notes.md")
                cit_findings = audit_citation_epistemic_alignment(ms, cards)
                report.findings.extend(cit_findings)
                report.executed_rules = sorted(set(report.executed_rules) | {"CIT-005"})
                report.metrics["reading_cards"] = len(cards)
                if "verification_coverage" in report.metrics and isinstance(report.metrics["verification_coverage"], dict):
                    report.metrics["verification_coverage"]["citation_tone"] = f"checked ({len(cards)} reading card(s))"

            sheet = build_data_audit_sheet(ms, target_name=ms.path)
            resp_data: dict[str, Any] = {
                "report": report.to_dict(),
                "audit_sheet": sheet,
                "audit_sheet_markdown": render_data_audit_sheet(sheet, fmt="markdown"),
                "audit_sheet_csv": render_data_audit_sheet(sheet, fmt="csv"),
                "exports": {
                    "markdown": render_markdown(report),
                    "html": render_html(report),
                    "sarif": render_sarif(report),
                },
            }
            if docx_meta is not None:
                resp_data["docx_meta"] = docx_meta
                resp_data["docx_comments"] = docx_comments or []
            return HTTPStatus.OK, resp_data

        if path == "/api/diff":
            old_ms, _, _ = _parse_payload_manuscript(
                payload,
                text_key="old_text",
                docx_key="old_docx_b64",
                fmt_key="old_format",
                name_key="old_filename",
            )
            new_ms, _, _ = _parse_payload_manuscript(
                payload,
                text_key="new_text",
                docx_key="new_docx_b64",
                fmt_key="new_format",
                name_key="new_filename",
            )
            if old_ms is None or new_ms is None:
                return HTTPStatus.BAD_REQUEST, {"error": "Provide both earlier (v1) and revised (v2) drafts (.docx, .md, or .tex)."}
            lang = str(payload.get("lang") or "en")
            diff_res = compare_manuscripts(
                old_ms,
                new_ms,
                old_label=str(payload.get("old_filename") or old_ms.path or "v1"),
                new_label=str(payload.get("new_filename") or new_ms.path or "v2"),
                lang=lang,
            )
            diff_res["text_summary"] = render_diff_text(diff_res)
            return HTTPStatus.OK, diff_res

        if path == "/api/bib":
            bib_text = str(payload.get("bib", ""))
            if not bib_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "BibTeX text is required."}
            ms, _, _ = _parse_payload_manuscript(payload)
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
            lang = str(payload.get("lang", "en"))
            docx_b64 = payload.get("comments_docx_b64")
            if docx_b64:
                fname = str(payload.get("comments_filename") or "advisor_draft.docx")
                raw = _decode_base64_file(str(docx_b64), fname)
                parsed, raw_comments, meta = parse_docx_advisor_comments(raw, filename=fname)
                letter = scaffold_response_letter(parsed, lang=lang)
                return HTTPStatus.OK, {
                    "source_type": "docx_advisor_comments",
                    "comment_count": len(parsed),
                    "docx_comments": [c.to_dict() for c in raw_comments],
                    "docx_meta": meta,
                    "letter": letter,
                }
            comments_text = str(payload.get("comments", ""))
            if not comments_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Provide reviewer comments text or a commented Word (.docx) file."}
            parsed = parse_reviewer_comments(comments_text)
            letter = scaffold_response_letter(parsed, lang=lang)
            return HTTPStatus.OK, {
                "source_type": "text_reviewer_comments",
                "comment_count": len(parsed),
                "letter": letter,
            }

        if path == "/api/rebuttal/check":
            response_text = str(payload.get("response", ""))
            if not response_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Rebuttal letter text is required."}
            comments_text = str(payload.get("comments", "") or "") or None
            expected_comments = None
            if payload.get("comments_docx_b64"):
                fname = str(payload.get("comments_filename") or "advisor_draft.docx")
                raw = _decode_base64_file(str(payload["comments_docx_b64"]), fname)
                expected_comments, _, _ = parse_docx_advisor_comments(raw, filename=fname)
            ms, _, _ = _parse_payload_manuscript(payload)
            report = audit_rebuttal(
                response_text,
                response_file="rebuttal.md",
                comments_text=comments_text,
                expected_comments=expected_comments,
                revised_manuscript=ms,
            )
            return HTTPStatus.OK, {"report": report.to_dict()}

        if path == "/api/claim-graph/scaffold":
            notes_txt = str(payload.get("reading_notes", "") or "")
            cards = load_reading_cards_from_text(notes_txt, source_file="reading_notes.md") if notes_txt.strip() else None
            bib_txt = str(payload.get("bib", "") or "")
            bib_entries = parse_bibtex_text(bib_txt, filename="references.bib") if bib_txt.strip() else None
            ms, _, _ = _parse_payload_manuscript(payload)
            questions = payload.get("questions") if isinstance(payload.get("questions"), list) else None
            graph = scaffold_claim_graph(
                manuscript_id=str(payload.get("manuscript_id") or "paper_draft"),
                questions=[str(q) for q in questions] if questions else None,
                reading_cards=cards,
                bib_entries=bib_entries,
                manuscript=ms,
            )
            return HTTPStatus.OK, {
                "claim_graph": graph,
                "mermaid": render_claim_graph_mermaid(graph),
            }

        if path == "/api/claim-graph/check":
            raw_cg = payload.get("claim_graph")
            if isinstance(raw_cg, str) and raw_cg.strip():
                try:
                    graph = json.loads(raw_cg)
                except json.JSONDecodeError as exc:
                    return HTTPStatus.BAD_REQUEST, {"error": f"Invalid claim_graph JSON: {exc}"}
            elif isinstance(raw_cg, dict):
                graph = raw_cg
            else:
                return HTTPStatus.BAD_REQUEST, {"error": "Provide 'claim_graph' JSON object or string."}
            bib_txt = str(payload.get("bib", "") or "")
            bib_entries = parse_bibtex_text(bib_txt, filename="references.bib") if bib_txt.strip() else None
            ms, _, _ = _parse_payload_manuscript(payload)
            lang = str(payload.get("lang") or "en")
            rep = audit_claim_graph(
                graph,
                bib_entries=bib_entries,
                manuscript=ms,
                workspace_root=None,
                target_label="claim_graph.json",
            )
            return HTTPStatus.OK, {
                "report": rep.to_dict(),
                "outline_markdown": render_claim_graph_markdown(graph, rep, lang=lang),
                "mermaid": render_claim_graph_mermaid(graph),
            }

        if path == "/api/closure/check":
            response_text = str(payload.get("response", ""))
            if not response_text.strip():
                return HTTPStatus.BAD_REQUEST, {"error": "Response letter text is required."}
            if payload.get("comments_docx_b64"):
                fname = str(payload.get("comments_filename") or "advisor_draft.docx")
                raw = _decode_base64_file(str(payload["comments_docx_b64"]), fname)
                comments_obj, _, _ = parse_docx_advisor_comments(raw, filename=fname)
            else:
                ctext = str(payload.get("comments", "") or "")
                if not ctext.strip():
                    return HTTPStatus.BAD_REQUEST, {"error": "Provide reviewer comments text or a commented Word (.docx) file."}
                comments_obj = parse_reviewer_comments(ctext)
            v1_payload = dict(payload)
            if not v1_payload.get("v1_text") and v1_payload.get("v1"):
                v1_payload["v1_text"] = v1_payload["v1"]
            if not v1_payload.get("v2_text") and v1_payload.get("v2"):
                v1_payload["v2_text"] = v1_payload["v2"]
            v1_ms, _, _ = _parse_payload_manuscript(
                v1_payload,
                text_key="v1_text",
                docx_key="v1_docx_b64",
                fmt_key="v1_format",
                name_key="v1_filename",
            )
            v2_ms, _, _ = _parse_payload_manuscript(
                v1_payload,
                text_key="v2_text",
                docx_key="v2_docx_b64",
                fmt_key="v2_format",
                name_key="v2_filename",
            )
            if v1_ms is None or v2_ms is None:
                return HTTPStatus.BAD_REQUEST, {"error": "Provide both v1 and v2 manuscripts for 3-way closure verification."}
            bib_txt = str(payload.get("bib", "") or "")
            aux = {"bib_entries": parse_bibtex_text(bib_txt, filename="references.bib")} if bib_txt.strip() else None
            res = verify_revision_closure(
                comments_obj,
                response_text,
                v1_ms,
                v2_ms,
                profile=str(payload.get("profile") or "general"),
                v1_aux=aux,
                v2_aux=aux,
                round_id=str(payload.get("round_id") or "R1"),
                target_label="response_to_reviewers.md",
            )
            return HTTPStatus.OK, {
                "round_id": res["round_id"],
                "summary": res["summary"],
                "comment_states": res["comment_states"],
                "regression_fingerprints": res["regression_fingerprints"],
                "report": res["report"].to_dict(),
                "markdown_summary": render_closure_markdown(res, lang=str(payload.get("lang") or "en")),
            }

        if path in ("/api/ledger/sync", "/api/ledger/status", "/api/ledger/adjudicate", "/api/ledger/handoff"):
            raw_led = payload.get("ledger")
            if isinstance(raw_led, str) and raw_led.strip():
                try:
                    ledger_obj = json.loads(raw_led)
                except json.JSONDecodeError as exc:
                    return HTTPStatus.BAD_REQUEST, {"error": f"Invalid ledger JSON: {exc}"}
            elif isinstance(raw_led, dict):
                ledger_obj = raw_led
            else:
                ledger_obj = new_review_ledger(str(payload.get("manuscript_id") or "paper_draft"))

            if path == "/api/ledger/status":
                return HTTPStatus.OK, {"summary": summarize_ledger(ledger_obj)}

            if path == "/api/ledger/handoff":
                pkt = export_handoff(
                    ledger_obj,
                    role=str(payload.get("role") or "all"),
                    include_resolved=bool(payload.get("include_resolved", False)),
                )
                return HTTPStatus.OK, pkt

            if path == "/api/ledger/adjudicate":
                fid = str(payload.get("finding_id") or "").strip()
                dec = str(payload.get("decision") or "").strip().lower()
                if not fid or not dec:
                    return HTTPStatus.BAD_REQUEST, {"error": "Provide 'finding_id' and 'decision'."}
                adj = adjudicate_finding(
                    ledger_obj,
                    fid,
                    dec,
                    actor=str(payload.get("actor") or "researcher"),
                    rationale=str(payload.get("rationale") or ""),
                    note=str(payload.get("note") or ""),
                    promote_severity=str(payload.get("promote_severity") or ""),
                )
                return HTTPStatus.OK, {"result": adj, "ledger": ledger_obj, "summary": summarize_ledger(ledger_obj)}

            # /api/ledger/sync
            ms, _, _ = _parse_payload_manuscript(payload)
            if ms is None:
                return HTTPStatus.BAD_REQUEST, {"error": "Manuscript text or .docx file is required for ledger sync."}
            rep = audit_manuscript(ms, profile_name=str(payload.get("profile") or "general"))
            sync_res = sync_ledger(ledger_obj, rep, ms, rev_id=str(payload.get("rev_id") or ""))
            return HTTPStatus.OK, {"sync": sync_res, "ledger": ledger_obj, "summary": summarize_ledger(ledger_obj)}

        return HTTPStatus.NOT_FOUND, {"error": f"Unknown API endpoint: {path}"}
    except ValueError as exc:
        return HTTPStatus.BAD_REQUEST, {"error": str(exc)}
    except Exception as exc:  # pragma: no cover - defensive server boundary
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"Internal error: {exc}"}


WORKBENCH_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PaperRigor — Local Graduate Reading-to-Writing Workbench</title>
<style>
  :root {
    --bg: #f6f8fb;
    --surface: #ffffff;
    --surface-2: #f1f5f9;
    --ink: #0f172a;
    --muted: #475569;
    --border: #e2e8f0;
    --accent: #4338ca;
    --accent-hover: #3730a3;
    --accent-soft: #eef2ff;
    --p0: #b91c1c; --p0-bg: #fef2f2; --p0-bd: #fecaca;
    --p1: #b45309; --p1-bg: #fffbeb; --p1-bd: #fde68a;
    --p2: #1d4ed8; --p2-bg: #eff6ff; --p2-bd: #bfdbfe;
    --ok: #15803d; --ok-bg: #f0fdf4; --ok-bd: #bbf7d0;
  }
  * { box-sizing: border-box; }
  html, body { max-width: 100%; overflow-x: clip; }
  body {
    margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans SC", "PingFang SC", sans-serif;
    background: var(--bg); color: var(--ink); line-height: 1.5; font-size: 14px;
  }
  header {
    background: var(--surface); border-bottom: 1px solid var(--border);
    padding: 12px 24px; display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px;
    max-width: 100%;
  }
  .brand { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; max-width: 100%; }
  .brand-mark {
    width: 28px; height: 28px; border-radius: 7px; background: var(--accent); color: #fff;
    display: inline-flex; align-items: center; justify-content: center; font-weight: 800; font-size: 14px; flex-shrink: 0;
  }
  .brand h1 { margin: 0; font-size: 19px; letter-spacing: -0.02em; }
  .badge-offline {
    font-size: 11.5px; font-weight: 600; color: var(--ok); background: var(--ok-bg);
    padding: 2px 10px; border-radius: 999px; border: 1px solid var(--ok-bd);
    max-width: 100%; white-space: normal; overflow-wrap: anywhere;
  }
  nav.step-nav {
    display: flex; gap: 8px; padding: 10px 24px; background: var(--surface);
    border-bottom: 1px solid var(--border); flex-wrap: wrap; align-items: center; max-width: 100%;
  }
  .step-btn {
    border: 1px solid var(--border); background: var(--surface); color: var(--muted);
    padding: 8px 15px; border-radius: 9px; cursor: pointer; font-size: 13.5px; font-weight: 600;
    display: inline-flex; align-items: center; gap: 7px; transition: all 0.12s ease;
    max-width: 100%; white-space: normal; text-align: left;
  }
  .step-btn:hover { background: var(--surface-2); color: var(--ink); }
  .step-btn.active { background: var(--accent-soft); color: var(--accent); border-color: #c7d2fe; }
  .step-num {
    width: 20px; height: 20px; border-radius: 50%; background: var(--surface-2); color: var(--muted);
    display: inline-flex; align-items: center; justify-content: center; font-size: 11.5px; font-weight: 700; flex-shrink: 0;
  }
  .step-btn.active .step-num { background: var(--accent); color: #fff; }
  main { max-width: 1320px; width: 100%; margin: 18px auto; padding: 0 24px 56px; }
  .panel { display: none; min-width: 0; max-width: 100%; }
  .panel.active { display: block; }
  .grid-2 { display: grid; grid-template-columns: minmax(340px, 0.95fr) minmax(420px, 1.25fr); gap: 18px; align-items: start; }
  .grid-eq { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; }
  .grid-2 > *, .grid-eq > * { min-width: 0; max-width: 100%; }
  @media (max-width: 960px) { .grid-2, .grid-eq { grid-template-columns: minmax(0, 1fr); } }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 16px 18px; margin-bottom: 16px; min-width: 0; max-width: 100%; overflow-wrap: anywhere;
  }
  .card h2 { margin: 0 0 6px; font-size: 16px; letter-spacing: -0.01em; overflow-wrap: anywhere; }
  .card h3 { margin: 14px 0 6px; font-size: 13.5px; color: var(--ink); overflow-wrap: anywhere; }
  .muted { color: var(--muted); font-size: 13px; overflow-wrap: anywhere; }
  code { overflow-wrap: anywhere; word-break: break-word; }
  .dropzone {
    border: 1.5px dashed #cbd5e1; border-radius: 10px; padding: 14px; text-align: center;
    background: #f8fafc; cursor: pointer; transition: border-color 0.15s, background 0.15s;
    margin: 10px 0; max-width: 100%; overflow-wrap: anywhere;
  }
  .dropzone:hover, .dropzone.dragover { border-color: var(--accent); background: var(--accent-soft); }
  .dropzone-title { font-weight: 600; font-size: 13.5px; color: var(--ink); }
  .dropzone-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .file-chip-list { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; max-width: 100%; }
  .file-chip {
    display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600;
    background: var(--accent-soft); color: var(--accent); border: 1px solid #c7d2fe;
    padding: 3px 10px; border-radius: 999px; max-width: 100%; flex-wrap: wrap; overflow-wrap: anywhere; word-break: break-word;
  }
  .file-chip button {
    border: none; background: transparent; color: var(--accent); cursor: pointer; font-weight: 700; padding: 0;
  }
  .shelf-list { display: flex; flex-direction: column; gap: 6px; margin-top: 8px; width: 100%; max-width: 100%; }
  .shelf-item {
    display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
    background: var(--surface-2); border: 1px solid var(--border); border-radius: 9px;
    padding: 6px 10px; width: 100%; max-width: 100%; min-width: 0;
  }
  .shelf-item-meta { display: flex; align-items: center; gap: 6px; min-width: 0; flex: 1 1 140px; flex-wrap: wrap; overflow-wrap: anywhere; }
  .shelf-item-name { font-size: 12.5px; font-weight: 600; color: var(--ink); overflow-wrap: anywhere; word-break: break-word; }
  .shelf-item-controls { display: flex; align-items: center; gap: 6px; flex: 0 1 auto; max-width: 100%; }
  .shelf-key-input {
    width: 132px; max-width: 100%; min-width: 0; border: 1px solid var(--border); border-radius: 6px;
    padding: 4px 7px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11.5px;
    background: #fff; color: var(--ink);
  }
  .shelf-remove-btn {
    border: none; background: transparent; color: var(--muted); cursor: pointer; font-weight: 700;
    font-size: 14px; line-height: 1; padding: 2px 4px; flex-shrink: 0;
  }
  .shelf-remove-btn:hover { color: var(--p0); }
  .label-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 10px 0 4px; flex-wrap: wrap; max-width: 100%; }
  label { display: block; font-size: 12.5px; font-weight: 600; color: var(--muted); margin: 0; }
  textarea, select, input[type="text"] {
    width: 100%; max-width: 100%; min-width: 0; border: 1px solid var(--border); border-radius: 8px; padding: 9px 10px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12.5px;
    background: #fff; color: var(--ink);
  }
  textarea { min-height: 120px; resize: vertical; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 10px; max-width: 100%; }
  .btn {
    border: 1px solid var(--border); background: var(--surface); color: var(--ink);
    padding: 7px 13px; border-radius: 8px; cursor: pointer; font-size: 13px; font-weight: 600;
    max-width: 100%; white-space: normal; text-align: center;
  }
  .btn:hover { background: var(--surface-2); }
  .btn-sm { padding: 4px 10px; font-size: 12px; font-weight: 500; }
  .btn-primary { background: var(--accent); color: #fff; border-color: var(--accent); }
  .btn-primary:hover { background: var(--accent-hover); }
  .btn-soft { background: var(--accent-soft); color: var(--accent); border-color: #c7d2fe; }
  .kpi-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(105px, 100%), 1fr)); gap: 10px; margin-bottom: 14px; max-width: 100%; }
  .kpi {
    border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; background: var(--surface-2); min-width: 0; overflow-wrap: anywhere;
  }
  .kpi .val { font-size: 20px; font-weight: 700; line-height: 1.2; }
  .kpi .lbl { font-size: 11.5px; color: var(--muted); margin-top: 2px; }
  .kpi.warn { background: var(--p1-bg); border-color: var(--p1-bd); }
  .kpi.danger { background: var(--p0-bg); border-color: var(--p0-bd); }
  .kpi.ok { background: var(--ok-bg); border-color: var(--ok-bd); }
  .subtabs { display: flex; gap: 6px; border-bottom: 1px solid var(--border); margin-bottom: 12px; padding-bottom: 8px; flex-wrap: wrap; max-width: 100%; }
  .subtab {
    border: 1px solid transparent; background: transparent; color: var(--muted);
    padding: 5px 11px; border-radius: 7px; cursor: pointer; font-size: 12.5px; font-weight: 600; max-width: 100%;
  }
  .subtab.active { background: var(--accent-soft); color: var(--accent); border-color: #c7d2fe; }
  .finding {
    border: 1px solid var(--border); border-left: 4px solid var(--muted);
    border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: #fff; max-width: 100%; overflow-wrap: anywhere;
  }
  .finding.P0 { border-left-color: var(--p0); background: var(--p0-bg); border-color: var(--p0-bd); }
  .finding.P1 { border-left-color: var(--p1); background: var(--p1-bg); border-color: var(--p1-bd); }
  .finding.P2 { border-left-color: var(--p2); background: var(--p2-bg); border-color: var(--p2-bd); }
  .finding-head { display: flex; gap: 7px; align-items: center; flex-wrap: wrap; font-size: 13px; font-weight: 600; }
  .pill { font-size: 11px; padding: 1px 8px; border-radius: 999px; font-weight: 700; display: inline-block; flex-shrink: 0; }
  .pill.P0 { background: var(--p0); color: #fff; }
  .pill.P1 { background: var(--p1); color: #fff; }
  .pill.P2 { background: var(--p2); color: #fff; }
  .pill.L1 { background: #fee2e2; color: #991b1b; }
  .pill.L2 { background: #ffedd5; color: #9a3412; }
  .pill.L3 { background: #e0e7ff; color: #3730a3; }
  .pill.L4 { background: #fef9c3; color: #854d0e; }
  .pill.L5 { background: #f3e8ff; color: #6b21a8; }
  .pill.NEUTRAL { background: #f1f5f9; color: #475569; }
  .pill.ok { background: var(--ok-bg); color: var(--ok); border: 1px solid var(--ok-bd); }
  .excerpt {
    font-family: ui-monospace, Menlo, monospace; font-size: 12px; background: rgba(255,255,255,0.85);
    padding: 6px 8px; border-radius: 6px; margin-top: 6px; overflow-x: auto; white-space: pre-wrap;
    overflow-wrap: anywhere; max-width: 100%; border: 1px solid rgba(15,23,42,0.08);
  }
  .suggestion { font-size: 12.5px; color: var(--ink); margin-top: 6px; overflow-wrap: anywhere; }
  details.drawer {
    border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; margin-top: 12px; background: #fafbfd;
    max-width: 100%; overflow-wrap: anywhere;
  }
  details.drawer summary {
    cursor: pointer; font-weight: 600; font-size: 13px; color: var(--ink); list-style: none;
    display: flex; align-items: center; justify-content: space-between; gap: 8px; overflow-wrap: anywhere;
  }
  details.drawer summary::-webkit-details-marker { display: none; }
  .cov-strip {
    display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0 12px; padding: 8px 10px;
    background: var(--surface-2); border-radius: 8px; font-size: 12px; max-width: 100%;
  }
  .cov-tag { padding: 2px 8px; border-radius: 6px; background: #fff; border: 1px solid var(--border); max-width: 100%; overflow-wrap: anywhere; }
  .cov-tag.done { border-color: var(--ok-bd); color: var(--ok); background: var(--ok-bg); }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { border-bottom: 1px solid var(--border); padding: 8px 8px; text-align: left; vertical-align: top; }
  th { background: var(--surface-2); font-weight: 600; white-space: nowrap; }
  td { overflow-wrap: break-word; }
  .table-wrap { width: 100%; max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid var(--border); border-radius: 8px; margin-top: 8px; }
  .toast { font-size: 12px; color: var(--ok); font-weight: 600; }
  .error-banner {
    background: var(--p0-bg); color: var(--p0); border: 1px solid var(--p0-bd);
    padding: 9px 12px; border-radius: 8px; margin-top: 10px; font-size: 13px; max-width: 100%; overflow-wrap: anywhere;
  }
  .info-banner {
    background: var(--accent-soft); color: var(--accent); border: 1px solid #c7d2fe;
    padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px;
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    max-width: 100%; overflow-wrap: anywhere;
  }
  .warn-banner {
    background: var(--p1-bg); color: var(--p1); border: 1px solid var(--p1-bd);
    padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px;
    max-width: 100%; overflow-wrap: anywhere;
  }
  .warn-banner-actions { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .hidden-input { display: none; }
  .modal-bg {
    display: none; position: fixed; inset: 0; background: rgba(15,23,42,0.45); z-index: 50;
    align-items: center; justify-content: center; padding: 20px;
  }
  .modal-bg.open { display: flex; }
  .modal-box {
    background: var(--surface); border-radius: 14px; max-width: 960px; width: 100%; min-width: 0;
    max-height: 85vh; overflow-y: auto; padding: 20px 22px; border: 1px solid var(--border);
  }
  @media (max-width: 600px) {
    header { padding: 10px 12px; gap: 8px; }
    nav.step-nav { padding: 8px 12px; gap: 6px; }
    .step-btn { padding: 6px 10px; font-size: 12.5px; }
    main { margin: 12px auto; padding: 0 12px 40px; }
    .card { padding: 12px; border-radius: 10px; }
    .shelf-item-controls { width: 100%; justify-content: space-between; }
    .shelf-key-input { flex: 1 1 auto; width: auto; }
    .modal-bg { padding: 10px; }
    .modal-box { padding: 14px; }
  }
</style>
</head>
<body>
<header>
  <div class="brand">
    <span class="brand-mark">PR</span>
    <h1>PaperRigor</h1>
    <span class="muted" data-i18n="subtitle">Local Graduate Reading-to-Writing Workbench</span>
    <span class="badge-offline" data-i18n="badgeOffline">100% Local · Private Drafts Stay on Your Machine</span>
  </div>
  <div class="row" style="margin-top:0">
    <button class="btn btn-sm" data-i18n="btnRefGuide" onclick="openRefModal()">Reading Bank &amp; Profiles</button>
    <button class="btn btn-sm" id="btn-lang" onclick="toggleLang()">中文 / EN</button>
  </div>
</header>

<nav class="step-nav" role="tablist">
  <button class="step-btn active" data-tab="read" onclick="switchTab('read')">
    <span class="step-num">1</span><span data-i18n="step1">Read &amp; Synthesize</span>
  </button>
  <button class="step-btn" data-tab="draft" onclick="switchTab('draft')">
    <span class="step-num">2</span><span data-i18n="tabAudit">Check My Draft</span>
  </button>
  <button class="step-btn" data-tab="diff" onclick="switchTab('diff')">
    <span class="step-num">3</span><span data-i18n="step3">Compare Drafts (v1 → v2)</span>
  </button>
  <button class="step-btn" data-tab="reply" onclick="switchTab('reply')">
    <span class="step-num">4</span><span data-i18n="step4">Advisor &amp; Reviewer Replies</span>
  </button>
</nav>

<main>
  <!-- STEP 1: READ & SYNTHESIZE -->
  <section id="tab-read" class="panel active">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="s1Title">Read Papers &amp; Organize Literature Notes</h2>
        <p class="muted" data-i18n="s1Desc">Drop local PDF papers or Zotero 7 / Obsidian Markdown exports to capture verbatim claims with page numbers, L1–L5 epistemic tags, and build a Synthesis Matrix &amp; Literature Review Outline.</p>

        <div class="dropzone" id="drop-read" onclick="document.getElementById('file-read').click()">
          <div class="dropzone-title" data-i18n="s1DropTitle">Drop PDF papers or Zotero/Obsidian .md notes here (or click to browse)</div>
          <div class="dropzone-sub" data-i18n="s1DropSub">Supports multiple .pdf, .md, and 3-column citation_strength.csv files locally</div>
        </div>
        <input type="file" id="file-read" class="hidden-input" accept=".pdf,.md,.txt,.csv" multiple>
        <div id="read-file-chips" class="shelf-list"></div>

        <div class="row">
          <button class="btn btn-primary" data-i18n="btnSynthesize" onclick="runSynthesize()">Build Synthesis Matrix &amp; Outline</button>
          <button class="btn" data-i18n="btnDemoRead" onclick="loadDemoSynthesize()">Try 2-Paper Demo</button>
          <button class="btn btn-sm" data-i18n="btnClear" onclick="clearReadShelf()">Clear</button>
        </div>

        <details class="drawer" style="margin-top:14px">
          <summary><span data-i18n="s1QuickDecode">Quick Single-Sentence Epistemic Decoder (Paste Excerpt)</span><span>▾</span></summary>
          <div style="margin-top:8px">
            <textarea id="quick-decode-text" style="min-height:86px" placeholder="Paste a tricky English paper sentence or figure caption to check L1-L5 strength &amp; RDG traps..."></textarea>
            <div class="row">
              <button class="btn btn-sm btn-soft" data-i18n="btnDecodeSent" onclick="runQuickDecode()">Decode Sentence</button>
              <button class="btn btn-sm" data-i18n="btnDemoSent" onclick="loadDemoSentence()">Load Example</button>
            </div>
            <div id="quick-decode-out" style="margin-top:10px"></div>
          </div>
        </details>

        <details class="drawer">
          <summary><span data-i18n="s1BibOptional">Optional: Add .bib file to enrich authors, years &amp; DOIs</span><span>▾</span></summary>
          <div style="margin-top:8px">
            <div class="row" style="margin-top:0;margin-bottom:6px">
              <button class="btn btn-sm" onclick="pickTextInto('read-bib', '.bib')">Load .bib…</button>
            </div>
            <textarea id="read-bib" style="min-height:80px" placeholder="Optional BibTeX entries..."></textarea>
          </div>
        </details>
        <div id="read-error"></div>
      </div>

      <div class="card">
        <div class="label-row" style="margin-top:0">
          <h2 style="margin:0" data-i18n="s1OutTitle">Synthesis Matrix &amp; Literature Review Outline</h2>
          <button class="btn btn-sm btn-soft" id="btn-send-strength" style="display:none" data-i18n="btnUseInDraft" onclick="sendStrengthToDraft()">Use in Step 2 (Check Citation Tone) →</button>
        </div>
        <div id="syn-kpis" class="kpi-row" style="margin-top:10px"></div>
        <div id="syn-pdf-notes"></div>
        <div id="syn-link-notes"></div>
        <div class="subtabs">
          <button class="subtab active" data-syn="matrix" onclick="switchSynView('matrix')" data-i18n="subMatrix">Synthesis Matrix</button>
          <button class="subtab" data-syn="outline" onclick="switchSynView('outline')" data-i18n="subOutline">Review Outline (.md)</button>
          <button class="subtab" data-syn="strength" onclick="switchSynView('strength')" data-i18n="subStrength">Citation Strength (.csv)</button>
        </div>
        <div id="syn-view-matrix">
          <div class="muted" data-i18n="s1Empty">Add PDFs/notes or click "Try 2-Paper Demo" to generate a verbatim Synthesis Matrix with exact page numbers and L1–L5 strength tags.</div>
        </div>
        <div id="syn-view-outline" style="display:none">
          <div class="row" style="margin-top:0;margin-bottom:8px">
            <button class="btn btn-sm" onclick="copyTextarea('syn-outline-md', 'syn-toast')">Copy Markdown</button>
            <button class="btn btn-sm" onclick="downloadTextarea('syn-outline-md', 'literature_review_outline.md')">Download .md</button>
            <span id="syn-toast" class="toast"></span>
          </div>
          <textarea id="syn-outline-md" readonly style="min-height:300px"></textarea>
        </div>
        <div id="syn-view-strength" style="display:none">
          <div class="row" style="margin-top:0;margin-bottom:8px">
            <button class="btn btn-sm" onclick="copyTextarea('syn-strength-csv', 'syn-csv-toast')">Copy CSV</button>
            <button class="btn btn-sm" onclick="downloadTextarea('syn-strength-csv', 'citation_strength.csv')">Download citation_strength.csv</button>
            <button class="btn btn-sm" onclick="downloadText(window._lastMatrixCsv || '', 'synthesis_matrix.csv')">Download matrix.csv</button>
            <span id="syn-csv-toast" class="toast"></span>
          </div>
          <textarea id="syn-strength-csv" readonly style="min-height:180px"></textarea>
        </div>
      </div>
    </div>
  </section>

  <!-- STEP 2: CHECK MY DRAFT -->
  <section id="tab-draft" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="s2Title">Check Your Manuscript Draft (.docx / .md / .tex)</h2>
        <p class="muted" data-i18n="s2Desc">Drop a Word, Markdown, or LaTeX draft to catch cross-section numeric drift (n, mean ± SD, %), citation strength inflation, and get a 5-minute Zero-CSV Number Audit Checklist. Never auto-rewrites your prose.</p>

        <div class="dropzone" id="drop-draft" onclick="document.getElementById('file-draft').click()">
          <div class="dropzone-title" data-i18n="s2DropTitle">Drop your Word (.docx), Markdown (.md), or LaTeX (.tex) draft here</div>
          <div class="dropzone-sub" data-i18n="s2DropSub">Parsed 100% locally — also detects Word Track Changes, Zotero citations &amp; advisor comments</div>
        </div>
        <input type="file" id="file-draft" class="hidden-input" accept=".docx,.md,.tex,.txt,.qmd">
        <div id="draft-file-chip" class="file-chip-list"></div>

        <div class="row" style="margin-top:8px">
          <div style="flex:1 1 150px;min-width:0;max-width:100%">
            <label for="draft-focus" data-i18n="lblFocus">Noise Level / Focus</label>
            <select id="draft-focus">
              <option value="ai_risks" selected>Calm Default: High-Risk Evidence, Numbers &amp; Citations (ai_risks)</option>
              <option value="all">Full Strict Submission Audit (all rules)</option>
            </select>
          </div>
          <div style="flex:1 1 140px;min-width:0;max-width:100%">
            <label for="draft-profile" data-i18n="lblProfile">Venue / Thesis Profile</label>
            <select id="draft-profile"></select>
          </div>
        </div>

        <div class="label-row">
          <label for="draft-text" data-i18n="lblPasteDraft">Or paste Markdown / LaTeX draft text directly</label>
          <span class="muted" id="draft-mode-hint"></span>
        </div>
        <textarea id="draft-text" style="min-height:150px" placeholder="Drop a .docx file above, or paste your Markdown / LaTeX draft here..."></textarea>

        <div class="row">
          <button class="btn btn-primary" data-i18n="btnCheckDraft" onclick="runDraftCheck()">Check Draft &amp; Build Number Sheet</button>
          <button class="btn" data-i18n="btnDemoEn" onclick="loadDemoDraft('en')">EN Demo</button>
          <button class="btn" data-i18n="btnDemoZh" onclick="loadDemoDraft('zh')">中文示例</button>
        </div>

        <details class="drawer">
          <summary><span data-i18n="s2OptBibNotes">Optional: Bibliography (.bib) &amp; Reading Notes (CIT-005 Citation Tone Check)</span><span>▾</span></summary>
          <div style="margin-top:8px">
            <div class="label-row">
              <label for="draft-bib">BibTeX (.bib)</label>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button class="btn btn-sm" onclick="pickTextInto('draft-bib', '.bib')">Load .bib…</button>
                <button class="btn btn-sm btn-soft" onclick="runBibQuickFix()">Clean &amp; Fix BibTeX</button>
              </div>
            </div>
            <textarea id="draft-bib" style="min-height:85px" placeholder="Optional references.bib for missing/unused key checks..."></textarea>
            <div id="bib-quick-out" style="margin-top:8px"></div>

            <div class="label-row" style="margin-top:10px">
              <label for="draft-notes">Reading Notes (.md) or 3-column citation_strength.csv</label>
              <button class="btn btn-sm" onclick="pickTextInto('draft-notes', '.md,.csv,.txt')">Load file…</button>
            </div>
            <textarea id="draft-notes" style="min-height:85px" placeholder="Auto-filled from Step 1, or paste citation_strength.csv / Zotero notes..."></textarea>
          </div>
        </details>

        <details class="drawer">
          <summary><span data-i18n="s2OptAdv">Optional Power-User Verification: metrics.json / Evidence Ledger / recman Bridge</span><span>▾</span></summary>
          <div style="margin-top:8px">
            <p class="muted" style="margin-top:0">Not required for ordinary drafts. Use only if your lab tracks verified numbers in <code>metrics.json</code> or exports <code>evidence_bridge.csv</code> from <code>recman</code>.</p>
            <div class="label-row">
              <label for="draft-metrics">Minimal metrics.json (L1)</label>
              <button class="btn btn-sm" onclick="pickTextInto('draft-metrics', '.json')">Load .json…</button>
            </div>
            <textarea id="draft-metrics" style="min-height:70px" placeholder="Optional metrics.json..."></textarea>
            <div class="label-row" style="margin-top:8px">
              <label for="draft-bridge">recman evidence_bridge.csv (Read-Only Snapshot)</label>
              <button class="btn btn-sm" onclick="pickTextInto('draft-bridge', '.csv')">Load .csv…</button>
            </div>
            <textarea id="draft-bridge" style="min-height:70px" placeholder="Optional recman evidence_bridge.csv..."></textarea>
            <div class="label-row" style="margin-top:8px">
              <label for="draft-ledger">9-Column Claim–Evidence Ledger CSV</label>
              <button class="btn btn-sm" onclick="pickTextInto('draft-ledger', '.csv')">Load .csv…</button>
            </div>
            <textarea id="draft-ledger" style="min-height:70px" placeholder="Optional evidence_ledger.csv..."></textarea>
            <div class="label-row" style="margin-top:8px">
              <label for="draft-claim-graph">Pre-Writing Claim Graph JSON (CGH-001..005)</label>
              <button class="btn btn-sm" onclick="pickTextInto('draft-claim-graph', '.json')">Load .json…</button>
            </div>
            <textarea id="draft-claim-graph" style="min-height:70px" placeholder="Optional claim_graph.json..."></textarea>
          </div>
        </details>
        <div id="draft-error"></div>
      </div>

      <div class="card">
        <h2 data-i18n="s2OutTitle">Draft Findings &amp; 5-Min Number Audit Sheet</h2>
        <div id="draft-docx-banner"></div>
        <div id="draft-kpis" class="kpi-row"></div>
        <div id="draft-coverage"></div>
        <div class="subtabs">
          <button class="subtab active" data-dview="findings" onclick="switchDraftView('findings')" data-i18n="subFindings">Actionable Findings</button>
          <button class="subtab" data-dview="sheet" onclick="switchDraftView('sheet')" data-i18n="subSheet">5-Min Number Audit Sheet (Zero-CSV)</button>
          <button class="subtab" data-dview="export" onclick="switchDraftView('export')" data-i18n="subExport">Export Report</button>
        </div>
        <div id="draft-view-findings">
          <div class="muted" data-i18n="s2Empty">Drop a Word/Markdown/LaTeX draft or load a demo to inspect high-risk numeric drift, citation strength inflation, and evidence gaps.</div>
        </div>
        <div id="draft-view-sheet" style="display:none">
          <div class="row" style="margin-top:0;margin-bottom:8px">
            <button class="btn btn-sm" onclick="copyText(window._lastSheetMd || '', 'sheet-toast')">Copy Checklist (.md)</button>
            <button class="btn btn-sm" onclick="downloadText(window._lastSheetCsv || '', 'number_audit_sheet.csv')">Download .csv</button>
            <span id="sheet-toast" class="toast"></span>
          </div>
          <div id="draft-sheet-table"></div>
        </div>
        <div id="draft-view-export" style="display:none">
          <div class="row" style="margin-top:0;margin-bottom:8px">
            <button class="btn btn-sm" onclick="copyTextarea('draft-export-md', 'exp-toast')">Copy Markdown</button>
            <button class="btn btn-sm" onclick="downloadTextarea('draft-export-md', 'paperrigor_draft_report.md')">Download .md</button>
            <button class="btn btn-sm" onclick="downloadExport('html')">Download .html</button>
            <button class="btn btn-sm" onclick="downloadExport('sarif')">Download .sarif</button>
            <span id="exp-toast" class="toast"></span>
          </div>
          <textarea id="draft-export-md" readonly style="min-height:260px"></textarea>
        </div>
      </div>
    </div>
  </section>

  <!-- STEP 3: COMPARE DRAFTS (v1 -> v2) -->
  <section id="tab-diff" class="panel">
    <div class="card">
      <h2 data-i18n="s3Title">Compare Manuscript Revisions (v1 → v2)</h2>
      <p class="muted" data-i18n="s3Desc">Compare any two drafts across .docx, .md, and .tex (even cross-format!) before sending to your advisor. Catches altered sample sizes, p-values, citation additions/removals, and silent epistemic tone upgrades.</p>
      <div class="grid-eq">
        <div>
          <div class="dropzone" id="drop-v1" onclick="document.getElementById('file-v1').click()">
            <div class="dropzone-title" data-i18n="s3Drop1">Earlier Draft — v1 (.docx / .md / .tex)</div>
            <div class="dropzone-sub" id="v1-file-status">Drop file or paste below</div>
          </div>
          <div class="row" style="margin-top:4px;margin-bottom:4px">
            <button class="btn btn-sm" id="btn-clear-v1" style="display:none" onclick="clearDiffDocx(1)">Clear v1 Word file</button>
          </div>
          <input type="file" id="file-v1" class="hidden-input" accept=".docx,.md,.tex,.txt">
          <textarea id="diff-v1-text" style="min-height:130px" placeholder="Or paste v1 draft text..."></textarea>
        </div>
        <div>
          <div class="dropzone" id="drop-v2" onclick="document.getElementById('file-v2').click()">
            <div class="dropzone-title" data-i18n="s3Drop2">Revised Draft — v2 (.docx / .md / .tex)</div>
            <div class="dropzone-sub" id="v2-file-status">Drop file or paste below</div>
          </div>
          <div class="row" style="margin-top:4px;margin-bottom:4px">
            <button class="btn btn-sm" id="btn-clear-v2" style="display:none" onclick="clearDiffDocx(2)">Clear v2 Word file</button>
          </div>
          <input type="file" id="file-v2" class="hidden-input" accept=".docx,.md,.tex,.txt">
          <textarea id="diff-v2-text" style="min-height:130px" placeholder="Or paste v2 draft text..."></textarea>
        </div>
      </div>
      <div class="row">
        <button class="btn btn-primary" data-i18n="btnRunDiff" onclick="runDiff()">Compare v1 → v2 &amp; Draft Advisor Summary</button>
        <button class="btn" data-i18n="btnDemoDiff" onclick="loadDemoDiff()">Load v1 → v2 Revision Demo</button>
      </div>
      <div id="diff-error"></div>
    </div>

    <div class="card" id="diff-results-card" style="display:none">
      <h2 data-i18n="s3OutTitle">Revision Impact &amp; Advisor Change Summary</h2>
      <div id="diff-kpis" class="kpi-row"></div>
      <div class="grid-2">
        <div>
          <h3 data-i18n="s3NumHead">Quantitative Value Changes</h3>
          <div id="diff-num-list"></div>
          <h3 data-i18n="s3CitHead">Citation &amp; Epistemic Tone Changes</h3>
          <div id="diff-cit-list"></div>
        </div>
        <div>
          <div class="label-row" style="margin-top:0">
            <h3 style="margin:0" data-i18n="s3AdvSummary">Copy-Ready Summary of Revisions (For Advisor / Co-authors)</h3>
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
              <span id="diff-toast" class="toast"></span>
              <button class="btn btn-sm" onclick="copyTextarea('diff-advisor-md', 'diff-toast')">Copy</button>
              <button class="btn btn-sm" onclick="downloadTextarea('diff-advisor-md', 'summary_of_revisions.md')">Download .md</button>
            </div>
          </div>
          <textarea id="diff-advisor-md" style="min-height:280px;margin-top:6px"></textarea>
        </div>
      </div>
    </div>
  </section>

  <!-- STEP 4: ADVISOR & REVIEWER REPLIES -->
  <section id="tab-reply" class="panel">
    <div class="grid-2">
      <div class="card">
        <h2 data-i18n="s4Title">Advisor Word Comments &amp; Peer-Review Rebuttal</h2>
        <p class="muted" data-i18n="s4Desc">Drop your advisor's commented Word (.docx) draft to extract every margin comment with its exact paragraph and highlighted anchor span, OR paste peer-review comments to build a verified point-by-point response letter.</p>

        <div class="dropzone" id="drop-reb-docx" onclick="document.getElementById('file-reb-docx').click()">
          <div class="dropzone-title" data-i18n="s4DropTitle">Drop commented Word draft (.docx) from your advisor</div>
          <div class="dropzone-sub" id="reb-docx-status">Extracts author, section, paragraph number &amp; commented text span locally</div>
        </div>
        <div class="row" style="margin-top:4px;margin-bottom:4px">
          <button class="btn btn-sm" id="btn-clear-reb-docx" style="display:none" onclick="clearRebDocx()">Clear Word comments file</button>
        </div>
        <input type="file" id="file-reb-docx" class="hidden-input" accept=".docx">

        <div class="label-row">
          <label for="reb-comments" data-i18n="s4PasteLabel">Or paste reviewer / advisor comments (.txt / .md)</label>
          <button class="btn btn-sm" onclick="pickTextInto('reb-comments', '.txt,.md')">Load text…</button>
        </div>
        <textarea id="reb-comments" style="min-height:140px" placeholder="Paste Reviewer 1 / Editor / Advisor comments here..."></textarea>

        <details class="drawer">
          <summary><span data-i18n="s4OptMs">Optional: Revised Manuscript Text (Verify Quoted Line Numbers REB-005)</span><span>▾</span></summary>
          <div style="margin-top:8px">
            <div class="row" style="margin-top:0;margin-bottom:6px">
              <button class="btn btn-sm" onclick="document.getElementById('file-reb-ms').click()">Load revised .docx / .md / .tex…</button>
              <button class="btn btn-sm" id="btn-clear-reb-ms" style="display:none" onclick="clearRebMsDocx()">Clear revised Word file</button>
              <span class="muted" id="reb-ms-status"></span>
            </div>
            <input type="file" id="file-reb-ms" class="hidden-input" accept=".docx,.md,.tex,.txt">
            <textarea id="reb-ms" style="min-height:90px" placeholder="Optional: paste revised (v2) manuscript text to verify Line X references (REB-005) or 3-way closure (REV-001..004)..."></textarea>
            <div class="label-row" style="margin-top:8px">
              <label for="reb-v1">Optional: Prior (v1) Manuscript Text (for 3-Way Closure REV-001..004)</label>
              <button class="btn btn-sm" onclick="pickTextInto('reb-v1', '.md,.tex,.txt')">Load v1…</button>
            </div>
            <textarea id="reb-v1" style="min-height:75px" placeholder="Optional: paste prior v1 draft text to verify real v1 -> v2 changes and catch phantom edits or v2 regressions..."></textarea>
          </div>
        </details>

        <div class="row">
          <select id="reb-lang" style="width:auto;max-width:100%">
            <option value="en">Response Language: English</option>
            <option value="zh">回复语言：中文</option>
          </select>
          <button class="btn btn-primary" data-i18n="btnScaffoldReb" onclick="runRebuttalScaffold()">Generate Response Template</button>
          <button class="btn" onclick="loadDemoRebuttal('en')">EN Demo</button>
          <button class="btn" onclick="loadDemoRebuttal('zh')">中文示例</button>
        </div>
        <div id="reb-extracted-list" style="margin-top:12px"></div>
        <div id="reb-error"></div>
      </div>

      <div class="card">
        <div class="label-row" style="margin-top:0">
          <h2 style="margin:0" data-i18n="s4OutTitle">Point-by-Point Response Letter &amp; Completeness Audit</h2>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">
            <span id="reb-toast" class="toast"></span>
            <button class="btn btn-sm" onclick="copyTextarea('reb-response', 'reb-toast')">Copy</button>
            <button class="btn btn-sm" onclick="downloadTextarea('reb-response', 'response_to_reviewers.md')">Download .md</button>
          </div>
        </div>
        <textarea id="reb-response" style="min-height:240px;margin-top:8px" placeholder="Generated response letter appears here. Edit your replies, then click Audit Response below..."></textarea>
        <div class="row">
          <button class="btn btn-primary" data-i18n="btnCheckReb" onclick="checkRebuttal()">Audit Completeness, Tone &amp; Line Bounds</button>
          <button class="btn btn-soft" onclick="checkRevisionClosure()">Verify 3-Way Closure (v1 → v2)</button>
        </div>
        <div id="reb-audit-out" style="margin-top:12px"></div>
      </div>
    </div>
  </section>
</main>

<!-- REFERENCE MODAL: Reading Bank, Epistemic Scale, Journal Profiles & Phrasebank -->
<div class="modal-bg" id="ref-modal" onclick="if(event.target===this) closeRefModal()">
  <div class="modal-box">
    <div class="label-row" style="margin-top:0">
      <h2 style="margin:0">L1–L5 Epistemic Scale, 24-Sentence Reading Bank &amp; Journal Profiles</h2>
      <button class="btn btn-sm" onclick="closeRefModal()">Close ✕</button>
    </div>
    <div class="subtabs" style="margin-top:10px">
      <button class="subtab active" data-rview="scale" onclick="switchRefView('scale')">L1–L5 Scale &amp; Reading Bank</button>
      <button class="subtab" data-rview="profiles" onclick="switchRefView('profiles')">Journal / Thesis Profiles</button>
      <button class="subtab" data-rview="phrases" onclick="switchRefView('phrases')">Bilingual Phrasebank</button>
    </div>
    <div id="ref-view-scale"></div>
    <div id="ref-view-profiles" style="display:none"></div>
    <div id="ref-view-phrases" style="display:none"></div>
  </div>
</div>

<input type="file" id="local-file-picker" class="hidden-input">

<script>
const I18N = {
  en: {
    subtitle: "Local Graduate Reading-to-Writing Workbench",
    badgeOffline: "100% Local · Private Drafts Stay on Your Machine",
    btnRefGuide: "Reading Bank & Profiles",
    step1: "Read & Synthesize",
    tabAudit: "Check My Draft",
    step3: "Compare Drafts (v1 → v2)",
    step4: "Advisor & Reviewer Replies",
    s1Title: "Read Papers & Organize Literature Notes",
    s1Desc: "Drop local PDF papers or Zotero 7 / Obsidian Markdown exports to capture verbatim claims with page numbers, L1–L5 epistemic tags, and build a Synthesis Matrix & Literature Review Outline.",
    s1DropTitle: "Drop PDF papers or Zotero/Obsidian .md notes here (or click to browse)",
    s1DropSub: "Supports multiple .pdf, .md, and 3-column citation_strength.csv files locally",
    btnSynthesize: "Build Synthesis Matrix & Outline",
    btnDemoRead: "Try 2-Paper Demo",
    btnClear: "Clear",
    s1QuickDecode: "Quick Single-Sentence Epistemic Decoder (Paste Excerpt)",
    btnDecodeSent: "Decode Sentence",
    btnDemoSent: "Load Example",
    s1BibOptional: "Optional: Add .bib file to enrich authors, years & DOIs",
    s1OutTitle: "Synthesis Matrix & Literature Review Outline",
    btnUseInDraft: "Use in Step 2 (Check Citation Tone) →",
    subMatrix: "Synthesis Matrix",
    subOutline: "Review Outline (.md)",
    subStrength: "Citation Strength (.csv)",
    s1Empty: "Add PDFs/notes or click 'Try 2-Paper Demo' to generate a verbatim Synthesis Matrix with exact page numbers and L1–L5 strength tags.",
    s2Title: "Check Your Manuscript Draft (.docx / .md / .tex)",
    s2Desc: "Drop a Word, Markdown, or LaTeX draft to catch cross-section numeric drift (n, mean ± SD, %), citation strength inflation, and get a 5-minute Zero-CSV Number Audit Checklist. Never auto-rewrites your prose.",
    s2DropTitle: "Drop your Word (.docx), Markdown (.md), or LaTeX (.tex) draft here",
    s2DropSub: "Parsed 100% locally — also detects Word Track Changes, Zotero citations & advisor comments",
    lblFocus: "Noise Level / Focus",
    lblProfile: "Venue / Thesis Profile",
    lblPasteDraft: "Or paste Markdown / LaTeX draft text directly",
    btnCheckDraft: "Check Draft & Build Number Sheet",
    btnDemoEn: "EN Demo",
    btnDemoZh: "中文示例",
    s2OptBibNotes: "Optional: Bibliography (.bib) & Reading Notes (CIT-005 Citation Tone Check)",
    s2OptAdv: "Optional Power-User Verification: metrics.json / Evidence Ledger / recman Bridge",
    s2OutTitle: "Draft Findings & 5-Min Number Audit Sheet",
    subFindings: "Actionable Findings",
    subSheet: "5-Min Number Audit Sheet (Zero-CSV)",
    subExport: "Export Report",
    s2Empty: "Drop a Word/Markdown/LaTeX draft or load a demo to inspect high-risk numeric drift, citation strength inflation, and evidence gaps.",
    s3Title: "Compare Manuscript Revisions (v1 → v2)",
    s3Desc: "Compare any two drafts across .docx, .md, and .tex (even cross-format!) before sending to your advisor. Catches altered sample sizes, p-values, citation additions/removals, and silent epistemic tone upgrades.",
    s3Drop1: "Earlier Draft — v1 (.docx / .md / .tex)",
    s3Drop2: "Revised Draft — v2 (.docx / .md / .tex)",
    btnRunDiff: "Compare v1 → v2 & Draft Advisor Summary",
    btnDemoDiff: "Load v1 → v2 Revision Demo",
    s3OutTitle: "Revision Impact & Advisor Change Summary",
    s3NumHead: "Quantitative Value Changes",
    s3CitHead: "Citation & Epistemic Tone Changes",
    s3AdvSummary: "Copy-Ready Summary of Revisions (For Advisor / Co-authors)",
    s4Title: "Advisor Word Comments & Peer-Review Rebuttal",
    s4Desc: "Drop your advisor's commented Word (.docx) draft to extract every margin comment with its exact paragraph and highlighted anchor span, OR paste peer-review comments to build a verified point-by-point response letter.",
    s4DropTitle: "Drop commented Word draft (.docx) from your advisor",
    s4PasteLabel: "Or paste reviewer / advisor comments (.txt / .md)",
    btnScaffoldReb: "Generate Response Template",
    s4OutTitle: "Point-by-Point Response Letter & Completeness Audit",
    btnCheckReb: "Audit Completeness, Tone & Line Bounds"
  },
  zh: {
    subtitle: "本地研究生「精读 → 写作 → 改稿 → 回复」工作台",
    badgeOffline: "100% 本地运行 · 私人论文与未发表草稿永不上传",
    btnRefGuide: "精读例句库与期刊规范",
    step1: "1. 精读与综述整理",
    tabAudit: "2. 稿件核验与数字清单",
    step3: "3. 版本对比 (v1 → v2)",
    step4: "4. 导师批注与审稿回复",
    s1Title: "精读论文与多篇综述矩阵整理",
    s1Desc: "拖入本地 PDF 论文或 Zotero 7 / Obsidian 笔记，保留原句与准确页码、标注 L1–L5 断言强度，一键生成文献综合矩阵与综述提纲。",
    s1DropTitle: "拖入本地 PDF 论文或 Zotero/Obsidian .md 笔记（或点击选择）",
    s1DropSub: "支持多文件 .pdf、.md 及 3 列 citation_strength.csv，全本地解析",
    btnSynthesize: "生成综述矩阵与提纲",
    btnDemoRead: "载入 2 篇文献示例",
    btnClear: "清空",
    s1QuickDecode: "单句精读语气解码器（粘贴难句 / 图注）",
    btnDecodeSent: "解码单句语气",
    btnDemoSent: "载入示例句",
    s1BibOptional: "可选：导入 .bib 补充作者、年份与 DOI 信息",
    s1OutTitle: "文献综合矩阵与综述提纲",
    btnUseInDraft: "带入第 2 步核验引文语气 →",
    subMatrix: "文献综合矩阵",
    subOutline: "综述提纲 (.md)",
    subStrength: "引文强度表 (.csv)",
    s1Empty: "拖入 PDF/笔记，或点击「载入 2 篇文献示例」，即可生成带页码与 L1–L5 强度的文献综合矩阵。",
    s2Title: "核验我的论文草稿 (.docx / .md / .tex)",
    s2Desc: "拖入 Word、Markdown 或 LaTeX 草稿，优先揪出跨章节数字漂移（样本量 n、均值±SD、%）、引文语气升格与证据缺口，同时自动生成 5 分钟无 CSV 数字人工核对清单。绝不擅自改写正文。",
    s2DropTitle: "拖入 Word (.docx)、Markdown (.md) 或 LaTeX (.tex) 草稿",
    s2DropSub: "纯本地解析 — 自动识别 Word 修订记录、Zotero 引文域与导师批注",
    lblFocus: "告警降噪模式",
    lblProfile: "期刊 / 学位论文模板",
    lblPasteDraft: "或直接粘贴 Markdown / LaTeX 草稿文本",
    btnCheckDraft: "核验草稿并生成数字清单",
    btnDemoEn: "英文示例",
    btnDemoZh: "中文示例",
    s2OptBibNotes: "可选：参考文献 (.bib) 与精读笔记（CIT-005 引文语气核验）",
    s2OptAdv: "可选进阶核验：metrics.json / 证据台账 / recman 桥接快照",
    s2OutTitle: "高风险告警与 5 分钟数字核对清单",
    subFindings: "高风险问题与定位",
    subSheet: "5 分钟数字核对清单（无 CSV）",
    subExport: "导出报告",
    s2Empty: "拖入 Word/Markdown/LaTeX 草稿或载入示例，查看关键数字漂移、引文升格与可操作修改建议。",
    s3Title: "草稿版本对比 (v1 → v2)",
    s3Desc: "发送给导师前快速对比新旧两版草稿（支持 .docx / .md / .tex 同格式或跨格式对比），一眼看清样本量、p 值、引文增删与暗中升格的引用语气，并生成可直接复制的导师修改说明。",
    s3Drop1: "旧版草稿 — v1 (.docx / .md / .tex)",
    s3Drop2: "修改后草稿 — v2 (.docx / .md / .tex)",
    btnRunDiff: "对比 v1 → v2 并生成导师修改说明",
    btnDemoDiff: "载入改稿对比示例",
    s3OutTitle: "版本改动清单与导师修改说明",
    s3NumHead: "关键数值改动（重点复核）",
    s3CitHead: "引文增删与语气升格提醒",
    s3AdvSummary: "可直接复制给导师/合作者的修改说明 (Markdown)",
    s4Title: "导师 Word 批注提取与审稿逐条回复",
    s4Desc: "拖入导师带批注的 Word (.docx) 稿件，自动提取每条批注的作者、章节、段落号与高亮原文，或粘贴审稿意见，一键生成逐条回复模板并核验 100% 覆盖与礼貌语气。",
    s4DropTitle: "拖入导师批注后的 Word (.docx) 稿件",
    s4PasteLabel: "或粘贴审稿人 / 导师意见文本 (.txt / .md)",
    s4OptMs: "可选：修改后稿件正文（校验回复中引用的 Line X 行号边界 REB-005）",
    btnScaffoldReb: "生成逐条回复模板",
    s4OutTitle: "逐条回复信与完整性核验",
    btnCheckReb: "核验回复覆盖率、语气与行号"
  }
};

let LANG = "en";
let META = null;
const READ_SHELF = []; // [{kind, filename, citekey?, text?, content_b64?}]
let READ_AUTO_LINK = true;
let READ_PAPER_LINKS = {};
let DRAFT_DOCX = null; // {filename, b64}
let DIFF_V1_DOCX = null;
let DIFF_V2_DOCX = null;
let REB_DOCX = null;

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function applyLang() {
  const dict = I18N[LANG] || I18N.en;
  document.querySelectorAll("[data-i18n]").forEach(el => {
    const k = el.getAttribute("data-i18n");
    if (dict[k]) el.textContent = dict[k];
  });
  document.getElementById("reb-lang").value = LANG;
  renderReadChips();
}

function toggleLang() {
  LANG = LANG === "en" ? "zh" : "en";
  applyLang();
}

function switchTab(name) {
  document.querySelectorAll(".step-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach(p => p.classList.toggle("active", p.id === "tab-" + name));
}

function switchSynView(v) {
  document.querySelectorAll("[data-syn]").forEach(b => b.classList.toggle("active", b.dataset.syn === v));
  ["matrix", "outline", "strength"].forEach(k => {
    document.getElementById("syn-view-" + k).style.display = k === v ? "block" : "none";
  });
}

function switchDraftView(v) {
  document.querySelectorAll("[data-dview]").forEach(b => b.classList.toggle("active", b.dataset.dview === v));
  ["findings", "sheet", "export"].forEach(k => {
    document.getElementById("draft-view-" + k).style.display = k === v ? "block" : "none";
  });
}

function switchRefView(v) {
  document.querySelectorAll("[data-rview]").forEach(b => b.classList.toggle("active", b.dataset.rview === v));
  ["scale", "profiles", "phrases"].forEach(k => {
    document.getElementById("ref-view-" + k).style.display = k === v ? "block" : "none";
  });
}

function openRefModal() { document.getElementById("ref-modal").classList.add("open"); }
function closeRefModal() { document.getElementById("ref-modal").classList.remove("open"); }

async function apiPost(endpoint, payload) {
  const res = await fetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || {})
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || "").split(",").pop());
    reader.onerror = () => reject(new Error("Failed to read file " + file.name));
    reader.readAsDataURL(file);
  });
}

function fileToText(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("Failed to read file " + file.name));
    reader.readAsText(file);
  });
}

function wireDropzone(zoneId, onFiles) {
  const z = document.getElementById(zoneId);
  if (!z) return;
  z.addEventListener("dragover", e => { e.preventDefault(); z.classList.add("dragover"); });
  z.addEventListener("dragleave", () => z.classList.remove("dragover"));
  z.addEventListener("drop", e => {
    e.preventDefault();
    z.classList.remove("dragover");
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) onFiles(e.dataTransfer.files);
  });
}

function pickTextInto(targetId, accept) {
  const inp = document.getElementById("local-file-picker");
  inp.accept = accept || "";
  inp.value = "";
  inp.onchange = async () => {
    if (inp.files && inp.files[0]) {
      document.getElementById(targetId).value = await fileToText(inp.files[0]);
    }
  };
  inp.click();
}

function copyText(txt, toastId) {
  if (!txt) return;
  navigator.clipboard.writeText(txt).then(() => {
    const t = document.getElementById(toastId);
    if (t) { t.textContent = "Copied!"; setTimeout(() => { t.textContent = ""; }, 1800); }
  }).catch(() => {});
}

function copyTextarea(id, toastId) {
  copyText(document.getElementById(id).value, toastId);
}

function downloadText(txt, filename) {
  const blob = new Blob([txt || ""], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function downloadTextarea(id, filename) {
  downloadText(document.getElementById(id).value, filename);
}

function downloadExport(fmt) {
  const content = (window._lastExports && window._lastExports[fmt]) || "";
  if (!content) return;
  const ext = fmt === "markdown" ? "md" : fmt;
  downloadText(content, "paperrigor_draft_report." + ext);
}

// --- STEP 1: READ & SYNTHESIZE ---
function renderReadChips() {
  const box = document.getElementById("read-file-chips");
  if (!box) return;
  const ph = LANG === "zh" ? "论文键（留空自动）" : "Paper key (auto)";
  box.innerHTML = READ_SHELF.map((it, idx) => `
    <div class="shelf-item">
      <div class="shelf-item-meta">
        <span class="pill L3">${esc(it.kind.toUpperCase())}</span>
        <span class="shelf-item-name">${esc(it.filename)}</span>
      </div>
      <div class="shelf-item-controls">
        <input type="text" class="shelf-key-input" value="${esc(it.citekey || "")}" placeholder="${esc(ph)}" onchange="setReadItemKey(${idx}, this.value)">
        <button class="shelf-remove-btn" onclick="removeReadItem(${idx})" title="Remove">×</button>
      </div>
    </div>`
  ).join("");
}

function setReadItemKey(idx, val) {
  if (READ_SHELF[idx]) {
    READ_SHELF[idx].citekey = String(val || "").trim();
  }
}

function setReadAutoLink(enabled) {
  READ_AUTO_LINK = Boolean(enabled);
  if (READ_SHELF.length) runSynthesize();
}

function resetManualPaperLinks() {
  READ_PAPER_LINKS = {};
  READ_AUTO_LINK = true;
  READ_SHELF.forEach(it => { it.citekey = ""; });
  renderReadChips();
  if (READ_SHELF.length) runSynthesize();
}

function linkAmbiguousChoice(ambIdx, candIdx) {
  const amb = (window._lastAmbiguousLinks || [])[ambIdx];
  if (!amb || !amb.candidate_keys || !amb.candidate_keys[candIdx]) return;
  const targetKey = amb.candidate_keys[candIdx];
  READ_PAPER_LINKS[amb.source_key] = targetKey;
  const srcFiles = new Set(amb.source_files || []);
  READ_SHELF.forEach(it => {
    if (srcFiles.has(it.filename)) it.citekey = targetKey;
  });
  renderReadChips();
  runSynthesize();
}

function keepAmbiguousChoice(ambIdx) {
  const amb = (window._lastAmbiguousLinks || [])[ambIdx];
  if (!amb) return;
  READ_PAPER_LINKS[amb.source_key] = "__SEPARATE__";
  runSynthesize();
}

function renderReadLinkingBanner(linking) {
  const el = document.getElementById("syn-link-notes");
  if (!el) return;
  if (!linking) {
    el.innerHTML = "";
    window._lastAmbiguousLinks = [];
    return;
  }
  const autoList = linking.auto_linked || [];
  const userList = linking.user_linked || [];
  const ambList = linking.ambiguous_candidates || [];
  window._lastAmbiguousLinks = ambList;

  const parts = [];
  if (autoList.length) {
    const pairs = autoList.map(a => `<code>${esc(a.from_key)}</code> → <code>@${esc(a.to_key)}</code>`).join(", ");
    const msg = LANG === "zh"
      ? `<strong>已自动关联同篇 PDF 与笔记（全部证据与 Zotero 链接已保留）：</strong>${pairs}`
      : `<strong>Auto-linked matching files into the same paper (all evidence &amp; Zotero links preserved):</strong> ${pairs}`;
    const btnLbl = LANG === "zh" ? "保持分开" : "Keep Separate";
    parts.push(`<div class="info-banner"><span>${msg}</span><button class="btn btn-sm" onclick="setReadAutoLink(false)">${btnLbl}</button></div>`);
  } else if (linking.auto_link_enabled === false) {
    const msg = LANG === "zh"
      ? "<strong>已关闭自动关联：</strong>各文件当前保持独立计数，可在左侧为文件填写相同论文键手动归并。"
      : "<strong>Auto-linking is off:</strong> files are kept separate; edit the Paper key on the left or re-enable auto-linking below.";
    const btnLbl = LANG === "zh" ? "恢复自动关联" : "Re-enable Auto-Link";
    parts.push(`<div class="info-banner"><span>${msg}</span><button class="btn btn-sm btn-soft" onclick="setReadAutoLink(true)">${btnLbl}</button></div>`);
  }

  if (userList.length) {
    const pairs = userList.map(u => `<code>${esc(u.from_key)}</code> → <code>@${esc(u.to_key)}</code>`).join(", ");
    const msg = LANG === "zh"
      ? `<strong>已应用手动关联：</strong>${pairs}`
      : `<strong>Manual paper links active:</strong> ${pairs}`;
    const btnLbl = LANG === "zh" ? "重置手动关联" : "Reset Links";
    parts.push(`<div class="info-banner"><span>${msg}</span><button class="btn btn-sm" onclick="resetManualPaperLinks()">${btnLbl}</button></div>`);
  }

  if (ambList.length) {
    ambList.forEach((amb, idx) => {
      const reason = LANG === "zh" ? (amb.reason_zh || amb.reason) : amb.reason;
      const head = LANG === "zh" ? "无法自动确认为同一篇文献（已保持分开）" : "Uncertain paper match (kept separate — choose below)";
      const cands = amb.candidate_keys || [];
      const candBtns = cands.map((c, cIdx) => {
        const lbl = LANG === "zh" ? `关联到 @${esc(c)}` : `Link to @${esc(c)}`;
        return `<button class="btn btn-sm btn-primary" onclick="linkAmbiguousChoice(${idx}, ${cIdx})">${lbl}</button>`;
      }).join("");
      const keepLbl = LANG === "zh" ? "确认保持分开" : "Keep Separate";
      parts.push(`
        <div class="warn-banner">
          <div><strong>${head}:</strong> ${esc(reason)}</div>
          <div class="warn-banner-actions">
            ${candBtns}
            <button class="btn btn-sm" onclick="keepAmbiguousChoice(${idx})">${keepLbl}</button>
          </div>
        </div>`);
    });
  }

  el.innerHTML = parts.join("");
}

function removeReadItem(idx) {
  READ_SHELF.splice(idx, 1);
  renderReadChips();
}

function clearReadShelf() {
  READ_SHELF.length = 0;
  READ_AUTO_LINK = true;
  READ_PAPER_LINKS = {};
  window._lastAmbiguousLinks = [];
  renderReadChips();
  document.getElementById("syn-kpis").innerHTML = "";
  document.getElementById("syn-pdf-notes").innerHTML = "";
  document.getElementById("syn-link-notes").innerHTML = "";
  document.getElementById("syn-view-matrix").innerHTML = `<div class="muted">${esc(I18N[LANG].s1Empty)}</div>`;
  document.getElementById("syn-outline-md").value = "";
  document.getElementById("syn-strength-csv").value = "";
  document.getElementById("read-error").innerHTML = "";
  window._lastMatrixCsv = "";
  document.getElementById("btn-send-strength").style.display = "none";
}

async function addReadFiles(files) {
  for (const f of files) {
    const lower = f.name.toLowerCase();
    if (lower.endsWith(".pdf")) {
      const b64 = await fileToBase64(f);
      READ_SHELF.push({ kind: "pdf", filename: f.name, citekey: "", content_b64: b64 });
    } else {
      const text = await fileToText(f);
      READ_SHELF.push({ kind: lower.endsWith(".csv") ? "csv" : "md", filename: f.name, citekey: "", text });
    }
  }
  renderReadChips();
}

function loadDemoSynthesize() {
  if (!META) return;
  READ_SHELF.length = 0;
  READ_AUTO_LINK = true;
  READ_PAPER_LINKS = {};
  READ_SHELF.push({ kind: "md", filename: "smith2021_zotero.md", citekey: "", text: META.demos.reading_note });
  READ_SHELF.push({ kind: "md", filename: "li2023thermal_zotero.md", citekey: "", text: META.demos.reading_note_2 });
  document.getElementById("read-bib").value = META.demos.bib;
  renderReadChips();
  runSynthesize();
}

async function runSynthesize() {
  const errEl = document.getElementById("read-error");
  errEl.innerHTML = "";
  if (!READ_SHELF.length) {
    errEl.innerHTML = `<div class="error-banner">Add at least one PDF paper or Markdown reading note, or click "Try 2-Paper Demo".</div>`;
    return;
  }
  try {
    const data = await apiPost("/api/read/synthesize", {
      items: READ_SHELF,
      bib: document.getElementById("read-bib").value,
      lang: LANG,
      paper_links: READ_PAPER_LINKS,
      allow_auto_link: READ_AUTO_LINK
    });
    const s = data.summary;
    document.getElementById("syn-kpis").innerHTML = `
      <div class="kpi"><div class="val">${s.paper_count}</div><div class="lbl">${LANG==='zh'?'文献数':'Papers'}</div></div>
      <div class="kpi"><div class="val">${s.card_count}</div><div class="lbl">${LANG==='zh'?'原文摘录':'Claims'}</div></div>
      <div class="kpi"><div class="val">${s.theme_count}</div><div class="lbl">${LANG==='zh'?'主题分组':'Themes'}</div></div>
      <div class="kpi ${s.missing_page_count || s.boundary_alert_count ? 'warn' : 'ok'}"><div class="val">${s.missing_page_count + s.boundary_alert_count}</div><div class="lbl">${LANG==='zh'?'页码缺口/警示':'Gaps / Alerts'}</div></div>
    `;
    const diags = (data.pdf_diagnostics || []).filter(d => d.warnings && d.warnings.length);
    document.getElementById("syn-pdf-notes").innerHTML = diags.map(d =>
      `<div class="error-banner">PDF (${esc(d.source_name)}, ${esc(d.extraction_quality)}): ${esc(d.warnings.join(" "))}</div>`
    ).join("");
    renderReadLinkingBanner(data.paper_linking);

    const rows = data.matrix_rows || [];
    if (!rows.length) {
      document.getElementById("syn-view-matrix").innerHTML = `<div class="muted">No candidate claims extracted.</div>`;
    } else {
      document.getElementById("syn-view-matrix").innerHTML = `
        <div class="table-wrap"><table>
          <thead><tr><th>Citekey</th><th>Year</th><th>Page</th><th>Level</th><th>Verbatim Claim</th><th>Scope / Caveats</th></tr></thead>
          <tbody>${rows.map(r => {
            const srcs = (r.source_files && r.source_files.length > 1)
              ? `<div class="muted" style="font-size:11px;margin-top:3px">${esc(r.source_files.join(" + "))}</div>`
              : "";
            return `
            <tr>
              <td><code>@${esc(r.citekey)}</code>${srcs}</td>
              <td>${esc(r.year || "—")}</td>
              <td>${esc(r.page || "—")}</td>
              <td><span class="pill ${esc(r.epistemic_level)}">${esc(r.epistemic_level)}</span></td>
              <td>${esc(r.quote)}</td>
              <td class="muted">${esc(r.caveats || "—")}</td>
            </tr>`;
          }).join("")}
          </tbody>
        </table></div>`;
    }
    document.getElementById("syn-outline-md").value = data.outline_markdown || "";
    document.getElementById("syn-strength-csv").value = data.citation_strength_csv || "";
    window._lastMatrixCsv = data.matrix_csv || "";
    document.getElementById("btn-send-strength").style.display = "inline-block";
  } catch (e) {
    errEl.innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

function sendStrengthToDraft() {
  const csv = document.getElementById("syn-strength-csv").value;
  if (csv) document.getElementById("draft-notes").value = csv;
  const bib = document.getElementById("read-bib").value;
  if (bib && !document.getElementById("draft-bib").value.trim()) document.getElementById("draft-bib").value = bib;
  switchTab("draft");
}

function loadDemoSentence() {
  if (META) document.getElementById("quick-decode-text").value = META.demos.reading_excerpt;
}

async function runQuickDecode() {
  const txt = document.getElementById("quick-decode-text").value.trim();
  if (!txt) return;
  try {
    const data = await apiPost("/api/decode", { text: txt });
    const sents = (data.decoded && data.decoded.sentences) || [];
    document.getElementById("quick-decode-out").innerHTML = sents.map(s => `
      <div class="finding ${s.findings.length ? s.findings[0].severity : ''}">
        <div class="finding-head">
          <span class="pill ${esc(s.epistemic_level)}">${esc(s.epistemic_level)}</span>
          <span>${esc(s.claim_layer)}</span>
          <span class="muted">${esc(s.epistemic_label)}</span>
        </div>
        <div class="excerpt">${esc(s.sentence)}</div>
        ${s.findings.map(f => `<div class="suggestion"><strong>${esc(f.rule_id)} [${esc(f.severity)}]</strong>: ${esc(f.message)}</div>`).join("")}
      </div>`).join("");
  } catch (e) {
    document.getElementById("quick-decode-out").innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

// --- STEP 2: CHECK MY DRAFT ---
async function handleDraftFiles(files) {
  const f = files[0];
  if (!f) return;
  if (f.name.toLowerCase().endsWith(".docx")) {
    const b64 = await fileToBase64(f);
    DRAFT_DOCX = { filename: f.name, b64 };
    document.getElementById("draft-file-chip").innerHTML =
      `<span class="file-chip">DOCX: ${esc(f.name)} <button onclick="clearDraftDocx()">×</button></span>`;
    document.getElementById("draft-mode-hint").textContent = "Using uploaded .docx file";
  } else {
    DRAFT_DOCX = null;
    document.getElementById("draft-file-chip").innerHTML =
      `<span class="file-chip">${esc(f.name)}</span>`;
    document.getElementById("draft-text").value = await fileToText(f);
    document.getElementById("draft-mode-hint").textContent = "";
  }
}

function clearDraftDocx() {
  DRAFT_DOCX = null;
  document.getElementById("draft-file-chip").innerHTML = "";
  document.getElementById("draft-mode-hint").textContent = "";
}

function loadDemoDraft(langKey) {
  if (!META) return;
  clearDraftDocx();
  document.getElementById("draft-text").value = langKey === "zh" ? META.demos.zh_md : META.demos.latex;
  document.getElementById("draft-bib").value = META.demos.bib;
  document.getElementById("draft-notes").value = META.demos.reading_note + "\n\n" + META.demos.reading_note_2;
  runDraftCheck();
}

async function runDraftCheck() {
  const errEl = document.getElementById("draft-error");
  errEl.innerHTML = "";
  const payload = {
    profile: document.getElementById("draft-profile").value || "general",
    focus: document.getElementById("draft-focus").value || "ai_risks",
    bib: document.getElementById("draft-bib").value,
    reading_notes: document.getElementById("draft-notes").value,
    metrics: document.getElementById("draft-metrics").value,
    recman_bridge: document.getElementById("draft-bridge").value,
    ledger: document.getElementById("draft-ledger").value,
    claim_graph: (document.getElementById("draft-claim-graph") ? document.getElementById("draft-claim-graph").value : ""),
  };
  if (DRAFT_DOCX) {
    payload.manuscript_docx_b64 = DRAFT_DOCX.b64;
    payload.manuscript_filename = DRAFT_DOCX.filename;
  } else {
    payload.manuscript = document.getElementById("draft-text").value;
    payload.format = "auto";
  }
  try {
    const data = await apiPost("/api/audit", payload);
    const rep = data.report;
    const sum = rep.summary || {};
    const m = rep.metrics || {};

    // DOCX summary banner if uploaded
    const bannerEl = document.getElementById("draft-docx-banner");
    if (data.docx_meta) {
      const dm = data.docx_meta;
      const hasComm = (dm.comments_count || 0) > 0;
      bannerEl.innerHTML = `<div class="info-banner">
        <span><strong>Word (.docx) parsed locally:</strong> ${dm.paragraphs} paragraphs · ${dm.sections} sections · ${dm.tables} tables · ${dm.zotero_csl_citations} Zotero citations · Track Changes (+${dm.tracked_insertions}/-${dm.tracked_deletions}) · ${dm.comments_count} advisor comment(s)</span>
        ${hasComm ? `<button class="btn btn-sm btn-primary" onclick="sendDraftDocxToRebuttal()">Extract ${dm.comments_count} Advisor Comments → Step 4</button>` : ""}
      </div>`;
    } else {
      bannerEl.innerHTML = "";
    }

    document.getElementById("draft-kpis").innerHTML = `
      <div class="kpi ${sum.P0 ? 'danger' : 'ok'}"><div class="val">${sum.P0 || 0}</div><div class="lbl">P0 Critical</div></div>
      <div class="kpi ${sum.P1 ? 'warn' : ''}"><div class="val">${sum.P1 || 0}</div><div class="lbl">P1 Major</div></div>
      <div class="kpi"><div class="val">${sum.P2 || 0}</div><div class="lbl">P2 Advisory</div></div>
      <div class="kpi"><div class="val">${data.audit_sheet ? data.audit_sheet.total_items : 0}</div><div class="lbl">${LANG==='zh'?'待核数值':'Numbers Extracted'}</div></div>
      <div class="kpi"><div class="val">${m.folded_surface_count || 0}</div><div class="lbl">${LANG==='zh'?'已折叠表层提示':'Folded Noise'}</div></div>
    `;

    // Transparent verification coverage strip
    const cov = m.verification_coverage || {};
    const checkedAreas = Array.isArray(cov.checked_areas) ? cov.checked_areas : [];
    const uncheckedAreas = Array.isArray(cov.unchecked_areas) ? cov.unchecked_areas : [];
    const abstainedChecks = Array.isArray(cov.abstained_checks) ? cov.abstained_checks : [];
    const covTags = [
      ...checkedAreas.map(a => `<span class="cov-tag done">✓ ${esc(a)}</span>`),
      ...uncheckedAreas.map(a => `<span class="cov-tag">○ ${esc(a)}</span>`),
      ...abstainedChecks.map(a => `<span class="cov-tag">⚠ ${esc(a)}</span>`),
    ];
    document.getElementById("draft-coverage").innerHTML = covTags.length ? `
      <div class="cov-strip">
        <strong>${LANG==='zh'?'核验覆盖范围：':'Verification coverage:'}</strong>
        ${covTags.join("")}
      </div>` : "";

    const findings = rep.findings || [];
    const fEl = document.getElementById("draft-view-findings");
    if (!findings.length) {
      fEl.innerHTML = `<div class="finding" style="border-left-color:var(--ok);background:var(--ok-bg)"><strong>No high-risk issues detected under current focus (${esc(m.focus_mode || 'ai_risks')}).</strong> Use the <em>5-Min Number Audit Sheet</em> tab to spot-check extracted numbers against your lab records.</div>`;
    } else {
      fEl.innerHTML = findings.map(f => `
        <div class="finding ${esc(f.severity)}">
          <div class="finding-head">
            <span class="pill ${esc(f.severity)}">${esc(f.severity)}</span>
            <span class="pill NEUTRAL">${esc(f.origin === "agent" ? "AI Agent" : "Deterministic")}</span>
            <span>${esc(f.rule_id)}</span>
            <span class="muted">${esc(f.category)} · ${esc(f.file)}:${f.line}</span>
          </div>
          <div style="margin-top:4px">${esc(f.message)}</div>
          ${f.excerpt ? `<div class="excerpt">${esc(f.excerpt)}</div>` : ""}
          ${f.suggestion ? `<div class="suggestion"><strong>How to check / fix:</strong> ${esc(f.suggestion)}</div>` : ""}
        </div>`).join("");
    }

    // Populate 5-min Zero-CSV Number Audit Sheet
    window._lastSheetMd = data.audit_sheet_markdown || "";
    window._lastSheetCsv = data.audit_sheet_csv || "";
    window._lastExports = data.exports || {};
    document.getElementById("draft-export-md").value = (data.exports && data.exports.markdown) || "";

    const sheetItems = (data.audit_sheet && data.audit_sheet.items) || [];
    document.getElementById("draft-sheet-table").innerHTML = sheetItems.length ? `
      <div class="table-wrap"><table>
        <thead><tr><th>✓</th><th>Line</th><th>Section</th><th>Category</th><th>Value in Draft</th><th>Context Excerpt</th></tr></thead>
        <tbody>${sheetItems.map(it => `
          <tr>
            <td><input type="checkbox"></td>
            <td>L${it.line}</td>
            <td>${esc(it.section)}</td>
            <td><code>${esc(it.category || it.kind || "")}</code></td>
            <td><strong>${esc(it.value_text || it.value || "")}</strong></td>
            <td class="muted">${esc(it.excerpt)}</td>
          </tr>`).join("")}
        </tbody>
      </table></div>` : `<div class="muted">No high-risk quantitative tokens detected in this draft.</div>`;
  } catch (e) {
    errEl.innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

let REB_MS_DOCX = null;

function sendDraftDocxToRebuttal() {
  if (!DRAFT_DOCX) return;
  REB_DOCX = { filename: DRAFT_DOCX.filename, b64: DRAFT_DOCX.b64 };
  REB_MS_DOCX = { filename: DRAFT_DOCX.filename, b64: DRAFT_DOCX.b64 };
  document.getElementById("reb-docx-status").textContent = "Loaded from Step 2: " + DRAFT_DOCX.filename;
  document.getElementById("btn-clear-reb-docx").style.display = "inline-flex";
  document.getElementById("reb-ms-status").textContent = "Loaded DOCX: " + DRAFT_DOCX.filename;
  document.getElementById("btn-clear-reb-ms").style.display = "inline-flex";
  switchTab("reply");
  runRebuttalScaffold();
}

async function runBibQuickFix() {
  const bib = document.getElementById("draft-bib").value.trim();
  if (!bib) return;
  const payload = { bib, strip_internal_notes: true };
  if (DRAFT_DOCX) {
    payload.manuscript_docx_b64 = DRAFT_DOCX.b64;
    payload.manuscript_filename = DRAFT_DOCX.filename;
  } else {
    payload.manuscript = document.getElementById("draft-text").value;
  }
  try {
    const data = await apiPost("/api/bib", payload);
    document.getElementById("bib-quick-out").innerHTML = `
      <div class="row" style="margin-top:0;margin-bottom:6px">
        <span class="muted">BibTeX findings: ${data.report.summary.total} | Safe fixes applied: ${(data.changes || []).length}</span>
        <button class="btn btn-sm" onclick="copyTextarea('bib-fixed', 'bib-toast')">Copy Cleaned .bib</button>
        <button class="btn btn-sm" onclick="downloadTextarea('bib-fixed', 'references_cleaned.bib')">Download .bib</button>
        <span id="bib-toast" class="toast"></span>
      </div>
      <textarea id="bib-fixed" readonly style="min-height:90px"></textarea>`;
    document.getElementById("bib-fixed").value = data.fixed_bib || "";
  } catch (e) {
    document.getElementById("bib-quick-out").innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

// --- STEP 3: COMPARE DRAFTS (v1 -> v2) ---
function clearDiffDocx(which) {
  if (which === 1) {
    DIFF_V1_DOCX = null;
    document.getElementById("v1-file-status").textContent = "Drop file or paste below";
    document.getElementById("btn-clear-v1").style.display = "none";
    document.getElementById("file-v1").value = "";
  } else {
    DIFF_V2_DOCX = null;
    document.getElementById("v2-file-status").textContent = "Drop file or paste below";
    document.getElementById("btn-clear-v2").style.display = "none";
    document.getElementById("file-v2").value = "";
  }
}

async function handleDiffFile(which, files) {
  const f = files[0];
  if (!f) return;
  if (f.name.toLowerCase().endsWith(".docx")) {
    const b64 = await fileToBase64(f);
    if (which === 1) {
      DIFF_V1_DOCX = { filename: f.name, b64 };
      document.getElementById("v1-file-status").textContent = "Loaded DOCX: " + f.name;
      document.getElementById("btn-clear-v1").style.display = "inline-flex";
    } else {
      DIFF_V2_DOCX = { filename: f.name, b64 };
      document.getElementById("v2-file-status").textContent = "Loaded DOCX: " + f.name;
      document.getElementById("btn-clear-v2").style.display = "inline-flex";
    }
  } else {
    const txt = await fileToText(f);
    if (which === 1) {
      DIFF_V1_DOCX = null;
      document.getElementById("diff-v1-text").value = txt;
      document.getElementById("v1-file-status").textContent = "Loaded: " + f.name;
      document.getElementById("btn-clear-v1").style.display = "none";
    } else {
      DIFF_V2_DOCX = null;
      document.getElementById("diff-v2-text").value = txt;
      document.getElementById("v2-file-status").textContent = "Loaded: " + f.name;
      document.getElementById("btn-clear-v2").style.display = "none";
    }
  }
}

function loadDemoDiff() {
  if (!META) return;
  clearDiffDocx(1);
  clearDiffDocx(2);
  document.getElementById("diff-v1-text").value = META.demos.diff_v1;
  document.getElementById("diff-v2-text").value = META.demos.diff_v2;
  document.getElementById("v1-file-status").textContent = "Demo: draft_v1.md";
  document.getElementById("v2-file-status").textContent = "Demo: draft_v2.md";
  runDiff();
}

async function runDiff() {
  const errEl = document.getElementById("diff-error");
  errEl.innerHTML = "";
  const payload = { lang: LANG };
  if (DIFF_V1_DOCX) { payload.old_docx_b64 = DIFF_V1_DOCX.b64; payload.old_filename = DIFF_V1_DOCX.filename; }
  else { payload.old_text = document.getElementById("diff-v1-text").value; payload.old_filename = "draft_v1.md"; }
  if (DIFF_V2_DOCX) { payload.new_docx_b64 = DIFF_V2_DOCX.b64; payload.new_filename = DIFF_V2_DOCX.filename; }
  else { payload.new_text = document.getElementById("diff-v2-text").value; payload.new_filename = "draft_v2.md"; }

  try {
    const data = await apiPost("/api/diff", payload);
    const s = data.summary;
    const sign = s.word_delta >= 0 ? "+" : "";
    document.getElementById("diff-results-card").style.display = "block";
    document.getElementById("diff-kpis").innerHTML = `
      <div class="kpi"><div class="val">${sign}${s.word_delta}</div><div class="lbl">Word Delta (${s.old_words}→${s.new_words})</div></div>
      <div class="kpi"><div class="val">${s.sections_modified}</div><div class="lbl">Sections Modified</div></div>
      <div class="kpi ${s.numbers_changed ? 'warn' : ''}"><div class="val">${s.numbers_changed}</div><div class="lbl">Numbers Modified</div></div>
      <div class="kpi"><div class="val">+${s.citations_added} / -${s.citations_removed}</div><div class="lbl">Citations Changed</div></div>
      <div class="kpi ${s.citation_tone_upgrades ? 'danger' : 'ok'}"><div class="val">${s.citation_tone_upgrades}</div><div class="lbl">Tone Upgrades</div></div>
    `;
    const ncs = data.numeric_changes || [];
    document.getElementById("diff-num-list").innerHTML = ncs.length ? ncs.map(nc => `
      <div class="finding ${nc.change_type==='changed' ? 'P1' : 'P2'}">
        <div class="finding-head"><span class="pill ${nc.change_type==='changed'?'P1':'P2'}">${esc(nc.change_type.toUpperCase())}</span><span>${esc(nc.section)} · ${esc(nc.kind)}</span></div>
        <div class="excerpt">${nc.change_type==='changed' ? `v1 (line ${nc.old_line}): ${esc(nc.old_value)}  →  v2 (line ${nc.new_line}): ${esc(nc.new_value)}` : esc(nc.new_value || nc.old_value)}</div>
      </div>`).join("") : `<div class="muted">No high-risk quantitative changes detected.</div>`;

    const cits = data.citations || {};
    const upgrades = (cits.tone_shifts || []).filter(t => t.direction === "upgraded");
    let citHtml = "";
    if ((cits.added || []).length) citHtml += `<div class="muted"><strong>Added:</strong> ${cits.added.map(k => "<code>@" + esc(k) + "</code>").join(", ")}</div>`;
    if ((cits.removed || []).length) citHtml += `<div class="muted"><strong>Removed:</strong> ${cits.removed.map(k => "<code>@" + esc(k) + "</code>").join(", ")}</div>`;
    citHtml += upgrades.map(ts => `
      <div class="finding P0" style="margin-top:8px">
        <div class="finding-head"><span class="pill P0">TONE UPGRADE</span><code>@${esc(ts.citekey)}</code><span>${esc(ts.old_level)} → ${esc(ts.new_level)}</span></div>
        <div class="excerpt">v1 (line ${ts.old_line}): ${esc(ts.old_sentence)}\nv2 (line ${ts.new_line}): ${esc(ts.new_sentence)}</div>
      </div>`).join("");
    document.getElementById("diff-cit-list").innerHTML = citHtml || `<div class="muted">No citation additions, removals, or epistemic upgrades detected.</div>`;
    document.getElementById("diff-advisor-md").value = data.advisor_summary_markdown || "";
  } catch (e) {
    errEl.innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

// --- STEP 4: ADVISOR & REVIEWER REPLIES ---
function clearRebDocx() {
  REB_DOCX = null;
  document.getElementById("reb-docx-status").textContent = "Extracts author, section, paragraph number & commented text span locally";
  document.getElementById("btn-clear-reb-docx").style.display = "none";
  document.getElementById("file-reb-docx").value = "";
}

function clearRebMsDocx() {
  REB_MS_DOCX = null;
  document.getElementById("reb-ms-status").textContent = "";
  document.getElementById("btn-clear-reb-ms").style.display = "none";
  document.getElementById("file-reb-ms").value = "";
}

async function handleRebMsFile(files) {
  const f = files[0];
  if (!f) return;
  if (f.name.toLowerCase().endsWith(".docx")) {
    const b64 = await fileToBase64(f);
    REB_MS_DOCX = { filename: f.name, b64 };
    document.getElementById("reb-ms-status").textContent = "Loaded DOCX: " + f.name;
    document.getElementById("btn-clear-reb-ms").style.display = "inline-flex";
  } else {
    REB_MS_DOCX = null;
    document.getElementById("reb-ms").value = await fileToText(f);
    document.getElementById("reb-ms-status").textContent = "Loaded: " + f.name;
    document.getElementById("btn-clear-reb-ms").style.display = "none";
  }
}

async function handleRebDocx(files) {
  const f = files[0];
  if (!f) return;
  const b64 = await fileToBase64(f);
  REB_DOCX = { filename: f.name, b64 };
  document.getElementById("reb-docx-status").textContent = "Loaded Word file: " + f.name;
  document.getElementById("btn-clear-reb-docx").style.display = "inline-flex";
  runRebuttalScaffold();
}

function loadDemoRebuttal(langKey) {
  if (!META) return;
  clearRebDocx();
  clearRebMsDocx();
  document.getElementById("reb-lang").value = langKey;
  document.getElementById("reb-comments").value = langKey === "zh" ? META.demos.zh_comments : META.demos.comments;
  runRebuttalScaffold();
}

async function runRebuttalScaffold() {
  const errEl = document.getElementById("reb-error");
  errEl.innerHTML = "";
  const payload = { lang: document.getElementById("reb-lang").value };
  if (REB_DOCX) { payload.comments_docx_b64 = REB_DOCX.b64; payload.comments_filename = REB_DOCX.filename; }
  else { payload.comments = document.getElementById("reb-comments").value; }
  try {
    const data = await apiPost("/api/rebuttal/scaffold", payload);
    document.getElementById("reb-response").value = data.letter || "";
    const dc = data.docx_comments || [];
    document.getElementById("reb-extracted-list").innerHTML = dc.length ? `
      <h3>Extracted Word Advisor Comments (${dc.length})</h3>
      ${dc.map(c => `<div class="finding P2">
        <div class="finding-head"><span class="pill P2">${esc(c.comment_id)}</span><span>${esc(c.author || "Advisor")}</span><span class="muted">${esc(c.section)} · Para ${c.paragraph_no}</span></div>
        <div style="margin-top:4px">${esc(c.text)}</div>
        ${c.anchor_text ? `<div class="excerpt">Anchor: "${esc(c.anchor_text)}"</div>` : ""}
      </div>`).join("")}` : `<div class="muted">Parsed ${data.comment_count} comment(s) into point-by-point response template.</div>`;
  } catch (e) {
    errEl.innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

async function checkRebuttal() {
  const outEl = document.getElementById("reb-audit-out");
  outEl.innerHTML = "";
  const rebMs = document.getElementById("reb-ms").value || "";
  const payload = {
    response: document.getElementById("reb-response").value,
    comments: REB_DOCX ? "" : document.getElementById("reb-comments").value,
  };
  if (REB_DOCX) { payload.comments_docx_b64 = REB_DOCX.b64; payload.comments_filename = REB_DOCX.filename; }
  if (REB_MS_DOCX) { payload.manuscript_docx_b64 = REB_MS_DOCX.b64; payload.manuscript_filename = REB_MS_DOCX.filename; }
  else if (rebMs) { payload.manuscript = rebMs; }
  try {
    const data = await apiPost("/api/rebuttal/check", payload);
    const findings = (data.report && data.report.findings) || [];
    if (!findings.length) {
      outEl.innerHTML = `<div class="finding" style="border-left-color:var(--ok);background:var(--ok-bg)"><strong>All rebuttal checks passed (100% comment coverage, zero TODO placeholders, collegial tone).</strong></div>`;
    } else {
      outEl.innerHTML = findings.map(f => `
        <div class="finding ${esc(f.severity)}">
          <div class="finding-head"><span class="pill ${esc(f.severity)}">${esc(f.severity)}</span><span>${esc(f.rule_id)}</span><span class="muted">Line ${f.line}</span></div>
          <div style="margin-top:4px">${esc(f.message)}</div>
          ${f.suggestion ? `<div class="suggestion">${esc(f.suggestion)}</div>` : ""}
        </div>`).join("");
    }
  } catch (e) {
    outEl.innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

function closureStatusClass(vs) {
  if (["verified_exact", "verified_section_changed", "verified_substantiated_rebuttal", "verified_closed"].includes(vs)) return "ok";
  if (["abstained_non_textual", "abstained_no_quote_provided", "abstained_manual_check"].includes(vs)) return "P2";
  if (vs === "missing" || vs === "failed_phantom_edit" || vs === "failed_unchanged_section" || vs === "failed_no_v2_change") return "P0";
  return "P1";
}
async function checkRevisionClosure() {
  const outEl = document.getElementById("reb-audit-out");
  outEl.innerHTML = "";
  const v1Text = (document.getElementById("reb-v1") ? document.getElementById("reb-v1").value : "") || "";
  const v2Text = document.getElementById("reb-ms").value || "";
  const payload = {
    response: document.getElementById("reb-response").value,
    comments: REB_DOCX ? "" : document.getElementById("reb-comments").value,
    v1_text: v1Text,
    lang: LANG,
  };
  if (REB_DOCX) { payload.comments_docx_b64 = REB_DOCX.b64; payload.comments_filename = REB_DOCX.filename; }
  if (REB_MS_DOCX) { payload.v2_docx_b64 = REB_MS_DOCX.b64; payload.v2_filename = REB_MS_DOCX.filename; }
  else { payload.v2_text = v2Text; }
  try {
    const data = await apiPost("/api/closure/check", payload);
    const states = data.comment_states || [];
    const findings = (data.report && data.report.findings) || [];
    let html = "";
    if (states.length) {
      html += `<div class="table-wrap"><table>
        <thead><tr><th>Comment</th><th>Status</th><th>Action</th><th>v2 Anchors</th><th>Notes</th></tr></thead>
        <tbody>${states.map(st => {
          const vs = st.verification_status || "unclosed";
          const pillCls = closureStatusClass(vs);
          const anchors = (st.matched_v2_anchors || []).length;
          const issues = (st.issues || []).join("; ");
          return `
          <tr>
            <td><code>${esc(st.comment_id)}</code></td>
            <td><span class="pill ${pillCls}">${esc(vs)}</span></td>
            <td>${esc(st.action_claimed || "")}</td>
            <td>${anchors}</td>
            <td class="muted">${esc(issues || (pillCls === "ok" ? "Verified" : pillCls === "P2" ? "Manual check required" : "Not verified"))}</td>
          </tr>`;
        }).join("")}
        </tbody>
      </table></div>`;
    }
    if (!findings.length) {
      const summary = data.summary || {};
      if (summary.total_comments > 0 && summary.verified_closed === summary.total_comments && !summary.abstained_manual_check && !summary.unclosed_or_flagged) {
        html += `<div class="finding" style="margin-top:10px;border-left-color:var(--ok);background:var(--ok-bg)"><strong>3-way revision closure verified (zero REV-001..004 issues).</strong></div>`;
      } else {
        html += `<div class="finding P2" style="margin-top:10px"><strong>No automated REV-001..004 issues. Closure not fully verified; manual check required.</strong></div>`;
      }
    } else {
      html += findings.map(f => `
        <div class="finding ${esc(f.severity)}" style="margin-top:10px">
          <div class="finding-head">
            <span class="pill ${esc(f.severity)}">${esc(f.severity)}</span>
            <span class="pill NEUTRAL">Deterministic</span>
            <span>${esc(f.rule_id)}</span>
            <span class="muted">Line ${f.line}</span>
          </div>
          <div style="margin-top:4px">${esc(f.message)}</div>
          ${f.suggestion ? `<div class="suggestion">${esc(f.suggestion)}</div>` : ""}
        </div>`).join("");
    }
    outEl.innerHTML = html;
  } catch (e) {
    outEl.innerHTML = `<div class="error-banner">${esc(e.message)}</div>`;
  }
}

// --- INIT ---
async function initApp() {
  wireDropzone("drop-read", addReadFiles);
  wireDropzone("drop-draft", handleDraftFiles);
  wireDropzone("drop-v1", fs => handleDiffFile(1, fs));
  wireDropzone("drop-v2", fs => handleDiffFile(2, fs));
  wireDropzone("drop-reb-docx", handleRebDocx);
  document.getElementById("file-read").addEventListener("change", e => addReadFiles(e.target.files));
  document.getElementById("file-draft").addEventListener("change", e => handleDraftFiles(e.target.files));
  document.getElementById("file-v1").addEventListener("change", e => handleDiffFile(1, e.target.files));
  document.getElementById("file-v2").addEventListener("change", e => handleDiffFile(2, e.target.files));
  document.getElementById("file-reb-docx").addEventListener("change", e => handleRebDocx(e.target.files));
  document.getElementById("file-reb-ms").addEventListener("change", e => handleRebMsFile(e.target.files));

  try {
    META = await apiPost("/api/meta", {});
    const sel = document.getElementById("draft-profile");
    sel.innerHTML = (META.profiles || []).map(p =>
      `<option value="${esc(p.name)}" ${p.name==='general'?'selected':''}>${esc(p.display_name)}</option>`
    ).join("");

    // Render reference modal
    document.getElementById("ref-view-scale").innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr><th>Level</th><th>EN / ZH Label</th><th>Typical Verbs</th><th>Evidence Threshold</th></tr></thead>
        <tbody>${(META.epistemic_scale || []).map(lv => `
          <tr><td><span class="pill ${esc(lv.level)}">${esc(lv.level)}</span></td><td>${esc(lv.en_label)} / ${esc(lv.zh_label)}</td><td>${esc((lv.verbs||[]).join(", "))}</td><td class="muted">${esc(lv.evidence_threshold)}</td></tr>`).join("")}
        </tbody>
      </table></div>
      <h3 style="margin-top:14px">Curated Academic Reading Bank (${(META.reading_bank||[]).length} examples)</h3>
      ${(META.reading_bank || []).slice(0, 12).map(ex => `
        <div class="finding"><div class="finding-head"><span class="pill ${esc(ex.epistemic_level)}">${esc(ex.epistemic_level)}</span><span>${esc(ex.example_id)} · ${esc(ex.discipline)}</span></div>
        <div class="excerpt">${esc(ex.original_sentence)}</div>
        <div class="suggestion"><strong>ZH:</strong> ${esc(ex.core_meaning_zh)} · <strong>Pitfall:</strong> ${esc(ex.cn_pitfall)}</div></div>`).join("")}`;

    document.getElementById("ref-view-profiles").innerHTML = `
      <div class="table-wrap"><table>
        <thead><tr><th>Profile</th><th>Abstract Limit</th><th>Data Availability</th><th>Notes</th></tr></thead>
        <tbody>${(META.profiles || []).map(p => `
          <tr><td><strong>${esc(p.display_name)}</strong> (<code>${esc(p.name)}</code>)</td><td>${p.abstract_max_words || p.abstract_max_chars || "—"}</td><td>${p.require_data_availability ? "Required" : "Optional"}</td><td class="muted">${esc(p.notes)}</td></tr>`).join("")}
        </tbody>
      </table></div>`;

    document.getElementById("ref-view-phrases").innerHTML = (META.phrasebank || []).map(ph => `
      <div class="finding"><div class="finding-head"><span>${esc(ph.id)} · ${esc(ph.category)} / ${esc(ph.category_zh)}</span></div>
      <div class="suggestion"><span style="color:var(--p0)"><strong>Weak:</strong> ${esc(ph.weak_en)}</span><br><span style="color:var(--ok)"><strong>Grounded:</strong> ${esc(ph.strong_en)}</span></div></div>`).join("");
  } catch (e) {
    console.error(e);
  }
  applyLang();
}
initApp();
</script>
</body>
</html>
"""


class PaperRigorHTTPHandler(BaseHTTPRequestHandler):
    """Hardened local HTTP request handler (loopback DNS-rebinding & CSRF protection)."""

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

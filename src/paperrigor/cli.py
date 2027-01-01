"""Command-line interface for PaperRigor."""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from typing import Sequence

from . import __version__
from .bibtex import audit_bibtex, format_and_fix_bibtex, parse_bibtex_file, parse_bibtex_text
from .bridge import VALID_BRIDGE_SCOPES, audit_recman_bridge, load_recman_bridge
from .checklist import render_checklist_csv, render_checklist_markdown
from .config import VALID_FOCUS, PaperRigorConfig, load_config, normalize_fail_on
from .data_claims import (
    audit_data_claims,
    audit_metrics_json,
    build_data_audit_sheet,
    load_data_claims,
    load_metrics_json,
    render_data_audit_sheet,
    scaffold_data_claims_from_source,
    write_starter_data_claims,
    write_starter_metrics_json,
)
from .diff_engine import compare_manuscripts, render_diff_text
from .evidence import audit_evidence_ledger, load_evidence_ledger, write_starter_ledger
from .mcp_server import render_agent_config, run_stdio_server
from .models import AuditReport
from .parsers import parse_manuscript
from .pdf_extract import extract_pdf_file, extract_pdf_reading_cards
from .phrasebank import PHRASEBANK
from .profiles import PROFILES
from .reading import (
    audit_reading_text,
    decode_academic_text,
    export_cards_to_ledger_csv,
    load_reading_cards,
    render_reading_note_template,
)
from .reading_bank import EPISTEMIC_SCALE, READING_EXAMPLES_BANK
from .rebuttal import (
    audit_rebuttal,
    parse_docx_advisor_comments,
    parse_reviewer_comments,
    scaffold_response_letter,
)
from .claim_graph import (
    audit_claim_graph,
    export_citation_strength_rows,
    load_claim_graph,
    render_claim_graph_markdown,
    render_claim_graph_mermaid,
    save_claim_graph,
    scaffold_claim_graph,
)
from .reporters import render_report
from .review_ledger import (
    DEFAULT_LEDGER_REL,
    adjudicate_finding,
    export_handoff,
    infer_ledger_workspace,
    load_review_ledger,
    save_review_ledger,
    submit_agent_findings,
    summarize_ledger,
    sync_ledger,
)
from .revision_loop import render_closure_markdown, verify_revision_closure
from .rules import EXTRA_RULES_CATALOG, REGISTRY, audit_manuscript, get_all_rules_catalog
from .scaffold import init_workspace
from .synthesis import synthesize_reading_cards



def _require_file(path_str: str, label: str) -> Path:
    p = Path(path_str)
    if not p.exists():
        raise FileNotFoundError(f"{label} file not found: {p}")
    if p.is_dir():
        raise ValueError(f"{label} path is a directory, not a file: {p}")
    return p


def _require_path_exists(path_str: str, label: str) -> Path:
    p = Path(path_str)
    if not p.exists():
        raise FileNotFoundError(f"{label} path not found: {p}")
    return p


def _read_text_safe(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _atomic_write_text(path: Path, content: str) -> None:
    orig_mode: int | None = None
    try:
        if path.exists():
            orig_mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        orig_mode = None
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_name = tf.name
            tf.write(content)
            tf.flush()
            os.fsync(tf.fileno())
        if orig_mode is not None:
            try:
                os.chmod(tmp_name, orig_mode)
            except OSError:
                pass
        os.replace(tmp_name, path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _auto_discover_config(
    explicit_config: str | None, base_dir: Path, no_config: bool
) -> tuple[PaperRigorConfig, Path | None]:
    if explicit_config and no_config:
        raise ValueError("Cannot combine --config with --no-config.")
    if no_config:
        return PaperRigorConfig(), None
    if explicit_config:
        cfg_path = _require_file(explicit_config, "Configuration")
        return load_config(cfg_path), cfg_path
    for candidate in (base_dir / "paperrigor.toml", Path.cwd() / "paperrigor.toml"):
        if candidate.is_file():
            return load_config(candidate), candidate
    return PaperRigorConfig(), None


def _resolve_config_relative(
    raw_path: str, cfg_path: Path | None, fallback_dir: Path, *, allow_dir: bool = False
) -> Path | None:
    if not raw_path:
        return None
    p = Path(raw_path)
    if p.is_absolute():
        return p if (p.exists() if allow_dir else p.is_file()) else None
    search_bases = [cfg_path.parent, fallback_dir] if cfg_path is not None else [fallback_dir]
    for base in search_bases:
        candidate = base / p
        if candidate.exists() if allow_dir else candidate.is_file():
            return candidate
    return None


def _emit_output(content: str, output_path: str | None) -> None:
    if output_path:
        out = Path(output_path)
        if out.exists() and out.is_dir():
            raise ValueError(f"Output path is a directory, not a file: {out}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(content, encoding="utf-8")
        print(f"Wrote output to {out}", file=sys.stderr)
    else:
        sys.stdout.write(content)
        if content and not content.endswith("\n"):
            sys.stdout.write("\n")


def _resolve_optional_companion_files(
    args: argparse.Namespace,
    cfg: PaperRigorConfig,
    cfg_path: Path | None,
    fallback_dir: Path,
) -> tuple[list | None, str | None, str | None, str | None, str | None, str | None, str | None, str | None]:
    bib_entries = None
    if getattr(args, "bib", None):
        bib_entries = parse_bibtex_file(_require_file(args.bib, "BibTeX"))
    elif cfg.bib_file:
        resolved_bib = _resolve_config_relative(cfg.bib_file, cfg_path, fallback_dir)
        if resolved_bib is not None:
            bib_entries = parse_bibtex_file(resolved_bib)
        else:
            print(
                f"Warning: configured bib_file '{cfg.bib_file}' was not found; skipping BibTeX cross-check.",
                file=sys.stderr,
            )

    term_path: str | None = None
    if getattr(args, "terminology", None):
        term_path = str(_require_file(args.terminology, "Terminology"))
    elif cfg.terminology_file:
        resolved_term = _resolve_config_relative(cfg.terminology_file, cfg_path, fallback_dir)
        if resolved_term is not None:
            term_path = str(resolved_term)
        else:
            print(
                f"Warning: configured terminology_file '{cfg.terminology_file}' was not found; skipping terminology check.",
                file=sys.stderr,
            )

    ledger_path: str | None = None
    if getattr(args, "ledger", None):
        ledger_path = str(_require_file(args.ledger, "Evidence ledger"))
    elif cfg.evidence_ledger_file:
        resolved_ledger = _resolve_config_relative(cfg.evidence_ledger_file, cfg_path, fallback_dir)
        if resolved_ledger is not None:
            ledger_path = str(resolved_ledger)
        else:
            print(
                f"Warning: configured evidence_ledger_file '{cfg.evidence_ledger_file}' was not found; skipping evidence ledger check.",
                file=sys.stderr,
            )

    reading_notes_path: str | None = None
    if getattr(args, "reading_notes", None):
        reading_notes_path = str(_require_path_exists(args.reading_notes, "Reading notes"))
    elif cfg.reading_notes_path:
        resolved_notes = _resolve_config_relative(cfg.reading_notes_path, cfg_path, fallback_dir, allow_dir=True)
        if resolved_notes is not None:
            reading_notes_path = str(resolved_notes)
        else:
            print(
                f"Warning: configured reading_notes_path '{cfg.reading_notes_path}' was not found; skipping CIT-005 check.",
                file=sys.stderr,
            )

    data_claims_path: str | None = None
    if getattr(args, "data_claims", None):
        data_claims_path = str(_require_file(args.data_claims, "Data claims"))
    elif cfg.data_claims_file:
        resolved_dc = _resolve_config_relative(cfg.data_claims_file, cfg_path, fallback_dir)
        if resolved_dc is not None:
            data_claims_path = str(resolved_dc)
        else:
            print(
                f"Warning: configured data_claims_file '{cfg.data_claims_file}' was not found; skipping quantitative data claims check.",
                file=sys.stderr,
            )

    metrics_path: str | None = None
    if getattr(args, "metrics", None):
        metrics_path = str(_require_file(args.metrics, "Metrics JSON"))
    elif cfg.metrics_file:
        resolved_m = _resolve_config_relative(cfg.metrics_file, cfg_path, fallback_dir)
        if resolved_m is not None:
            metrics_path = str(resolved_m)
        else:
            print(
                f"Warning: configured metrics_file '{cfg.metrics_file}' was not found; skipping L1 metrics.json check.",
                file=sys.stderr,
            )

    recman_bridge_path: str | None = None
    if getattr(args, "recman_bridge", None):
        recman_bridge_path = str(_require_file(args.recman_bridge, "recman bridge"))
    elif cfg.recman_bridge_file:
        resolved_brg = _resolve_config_relative(cfg.recman_bridge_file, cfg_path, fallback_dir)
        if resolved_brg is not None:
            recman_bridge_path = str(resolved_brg)
        else:
            print(
                f"Warning: configured recman_bridge_file '{cfg.recman_bridge_file}' was not found; skipping recman bridge check.",
                file=sys.stderr,
            )

    recman_root_path: str | None = None
    if getattr(args, "recman_root", None):
        recman_root_path = str(_require_path_exists(args.recman_root, "recman root"))
    elif cfg.recman_root:
        resolved_rr = _resolve_config_relative(cfg.recman_root, cfg_path, fallback_dir, allow_dir=True)
        if resolved_rr is not None:
            recman_root_path = str(resolved_rr)
        else:
            print(
                f"Warning: configured recman_root '{cfg.recman_root}' was not found; skipping live SHA-256 bridge hash check.",
                file=sys.stderr,
            )

    return (
        bib_entries,
        term_path,
        ledger_path,
        reading_notes_path,
        data_claims_path,
        metrics_path,
        recman_bridge_path,
        recman_root_path,
    )


def _cmd_check(args: argparse.Namespace) -> int:
    ms_path = _require_file(args.manuscript, "Manuscript")

    cfg, cfg_path = _auto_discover_config(args.config, ms_path.parent, args.no_config)
    profile_name = args.profile or cfg.profile or "general"
    fail_on = normalize_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)

    ms = parse_manuscript(ms_path)
    (
        bib_entries,
        term_path,
        ledger_path,
        reading_notes_path,
        data_claims_path,
        metrics_path,
        recman_bridge_path,
        recman_root_path,
    ) = _resolve_optional_companion_files(args, cfg, cfg_path, ms_path.parent)

    claim_graph_path: str | None = None
    if getattr(args, "claim_graph", None):
        claim_graph_path = str(_require_file(args.claim_graph, "Claim graph"))

    report = audit_manuscript(
        ms,
        profile_name=profile_name,
        config=cfg,
        bib_entries=bib_entries,
        terminology_path=term_path,
        ledger_path=ledger_path,
        reading_notes_path=reading_notes_path,
        data_claims_path=data_claims_path,
        focus=getattr(args, "focus", None),
        metrics_path=metrics_path,
        recman_bridge_path=recman_bridge_path,
        recman_root=recman_root_path,
        recman_bridge_scope=getattr(args, "bridge_scope", None),
        recman_bridge_max_age_hours=getattr(args, "bridge_max_age_hours", None),
        claim_graph_path=claim_graph_path,
    )
    rendered = render_report(report, args.format)
    _emit_output(rendered, args.output)
    return 1 if report.exceeds_threshold(fail_on) else 0


def _cmd_bib(args: argparse.Namespace) -> int:
    if args.in_place and not args.fix:
        print("Error: --in-place requires --fix.", file=sys.stderr)
        return 2
    if args.strip_internal_notes and not args.fix:
        print("Error: --strip-internal-notes requires --fix.", file=sys.stderr)
        return 2
    if args.in_place and args.output:
        print("Error: --in-place cannot be combined with -o/--output.", file=sys.stderr)
        return 2
    if args.verify_online and args.fix:
        print("Error: --verify-online cannot be combined with --fix; audit first, then fix.", file=sys.stderr)
        return 2

    bib_path = _require_file(args.bibfile, "BibTeX")

    cfg, _cfg_path = _auto_discover_config(args.config, bib_path.parent, args.no_config)
    fail_on = normalize_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)
    raw_bib_text = _read_text_safe(bib_path)
    entries = parse_bibtex_text(raw_bib_text, filename=str(bib_path))

    if args.fix:
        fixed, changes = format_and_fix_bibtex(
            entries,
            extra_protected_terms=cfg.protected_bib_terms,
            strip_internal_notes=args.strip_internal_notes,
            raw_text=raw_bib_text,
        )
        if args.in_place:
            _atomic_write_text(bib_path, fixed)
            print(f"Updated {bib_path} ({len(entries)} entries, {len(changes)} fix(es)).", file=sys.stderr)
        else:
            _emit_output(fixed, args.output)
            print(f"Normalized {len(entries)} entries ({len(changes)} fix(es)).", file=sys.stderr)
        return 0

    ms = parse_manuscript(_require_file(args.manuscript, "Manuscript")) if args.manuscript else None
    report = audit_bibtex(
        entries,
        manuscript=ms,
        extra_protected_terms=cfg.protected_bib_terms,
        target_name=str(bib_path),
        disabled_rules=cfg.disabled_rules,
    )

    if args.verify_online:
        # Lazy import: paperrigor.registry is NEVER loaded unless --verify-online is explicitly requested.
        from .registry import verify_bibtex_entries_online

        disabled = set(cfg.disabled_rules)
        online_findings, online_summary = verify_bibtex_entries_online(
            entries,
            cache_path=args.cache,
            timeout=args.timeout,
            mailto=args.mailto or "",
        )
        filtered = [f for f in online_findings if f.rule_id not in disabled]
        report.findings.extend(filtered)
        report.executed_rules = sorted(
            set(report.executed_rules) | (set(online_summary.get("executed_rules", [])) - disabled)
        )
        counts = online_summary.get("counts", {})
        net_audit = online_summary.get("network_audit", {})
        report.metrics["online_verification"] = counts
        report.metrics["network_audit"] = net_audit
        if "verification_coverage" in online_summary:
            report.metrics["verification_coverage"] = online_summary["verification_coverage"]
        if counts.get("unverified", 0) > 0:
            print(
                f"Warning: Online DOI verification could not reach Crossref/OpenAlex for "
                f"{counts['unverified']} entry/entries (network_status={net_audit.get('network_status', 'unknown')}; "
                f"BIB-016 emitted). BIB-013/014/015 were NOT confirmed for unreachable DOIs.",
                file=sys.stderr,
            )
        if counts.get("skipped_missing_doi", 0) > 0:
            print(
                f"Notice: {counts['skipped_missing_doi']} journal/conference entry/entries had no DOI "
                f"(BIB-017 P2 blind spot; NOT flagged as fake, NOT verified).",
                file=sys.stderr,
            )

    rendered = render_report(report, args.format)
    _emit_output(rendered, args.output)
    return 1 if report.exceeds_threshold(fail_on) else 0


def _cmd_evidence(args: argparse.Namespace) -> int:
    if args.init:
        out = Path(args.init)
        if out.exists() and out.is_dir():
            raise ValueError(f"Output path is a directory, not a file: {out}")
        is_empty = bool(getattr(args, "empty", False))
        write_starter_ledger(out, empty=is_empty)
        kind = "header-only canonical" if is_empty else "starter"
        print(f"Created {kind} claim-evidence ledger at {out}", file=sys.stderr)
        return 0

    if not args.ledger:
        print("Error: specify a ledger CSV path or pass --init <path>.", file=sys.stderr)
        return 2

    ledger_path = _require_file(args.ledger, "Ledger")
    cfg, cfg_path = _auto_discover_config(args.config, ledger_path.parent, args.no_config)
    fail_on = normalize_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)

    rows = load_evidence_ledger(ledger_path)
    bib_entries = None
    if args.bib:
        bib_entries = parse_bibtex_file(_require_file(args.bib, "BibTeX"))
    elif cfg.bib_file:
        resolved_bib = _resolve_config_relative(cfg.bib_file, cfg_path, ledger_path.parent)
        if resolved_bib is not None:
            bib_entries = parse_bibtex_file(resolved_bib)
        else:
            print(
                f"Warning: configured bib_file '{cfg.bib_file}' was not found; skipping BibTeX key verification.",
                file=sys.stderr,
            )

    report = audit_evidence_ledger(
        rows,
        bib_entries=bib_entries,
        base_dir=ledger_path.parent,
        target_name=str(ledger_path),
        disabled_rules=cfg.disabled_rules,
    )
    rendered = render_report(report, args.format)
    _emit_output(rendered, args.output)
    return 1 if report.exceeds_threshold(fail_on) else 0


def _render_decoded_text_summary(decoded: dict) -> str:
    summary = decoded["summary"]
    lines = [
        f"PaperRigor Read Decoder v{__version__} | Target: {decoded['target']}",
        f"Sentences: {summary['sentences_decoded']} | Strongest: {summary['strongest_epistemic_level']} | "
        f"Most Cautious: {summary['most_cautious_epistemic_level']} | Boundary Alerts: {summary['boundary_alert_count']}",
        "-" * 78,
    ]
    for idx, sent in enumerate(decoded["sentences"], start=1):
        lines.append(
            f"[{idx}] {sent['epistemic_level']} ({sent['claim_layer']}) | {sent['epistemic_label']}"
        )
        lines.append(f"    Text: {sent['sentence']}")
        if sent["epistemic_cues"]:
            lines.append(f"    Cues: {', '.join(sent['epistemic_cues'])}")
        if sent["scope_and_syntax_cues"]:
            lines.append(f"    Scope/Syntax: {' ; '.join(sent['scope_and_syntax_cues'])}")
        for f in sent["findings"]:
            lines.append(f"    ALERT [{f['severity']}] {f['rule_id']}: {f['message']}")
            if f.get("suggestion"):
                lines.append(f"      Fix/Read-check: {f['suggestion']}")
    return "\n".join(lines) + "\n"


def _cmd_read(args: argparse.Namespace) -> int:
    action = getattr(args, "read_action", None)

    if action == "decode":
        pdf_doc = None
        if args.text:
            text = args.text
            target = "<inline>"
        elif args.source:
            src_path = _require_file(args.source, "Reading excerpt")
            target = str(src_path)
            if src_path.suffix.lower() == ".pdf":
                pdf_doc = extract_pdf_file(src_path)
                for w in pdf_doc.warnings:
                    print(f"Warning: {w}", file=sys.stderr)
                text = "\n\n".join(p.text for p in pdf_doc.pages if p.text.strip())
                if not text.strip():
                    print(
                        f"Warning: PDF extraction quality is '{pdf_doc.extraction_quality}' with no selectable text.",
                        file=sys.stderr,
                    )
            else:
                text = _read_text_safe(src_path)
        else:
            print("Error: provide a file path or --text '...' to decode.", file=sys.stderr)
            return 2

        if args.format == "json":
            decoded = decode_academic_text(text, target_name=target)
            if pdf_doc is not None:
                cards = extract_pdf_reading_cards(pdf_doc)
                decoded["pdf_diagnostics"] = {
                    "backend": pdf_doc.backend,
                    "extraction_quality": pdf_doc.extraction_quality,
                    "total_pages": pdf_doc.total_pages,
                    "warnings": pdf_doc.warnings,
                }
                decoded["cards"] = [c.to_dict() for c in cards]
            _emit_output(json.dumps(decoded, indent=2, ensure_ascii=False), args.output)
            return 0
        if args.format in ("markdown", "html", "sarif"):
            report = audit_reading_text(text, target_name=target)
            _emit_output(render_report(report, args.format), args.output)
            return 0
        decoded = decode_academic_text(text, target_name=target)
        _emit_output(_render_decoded_text_summary(decoded), args.output)
        return 0

    if action == "import":
        notes_path = _require_path_exists(args.notes_path, "Reading notes")
        cards = load_reading_cards(notes_path)
        if args.citekey:
            for c in cards:
                if not c.citekey or c.citekey == "unknown_citekey":
                    c.citekey = args.citekey
        exported_count = None
        if args.to_ledger:
            exported_count = export_cards_to_ledger_csv(cards, args.to_ledger, append=args.append)
            print(
                f"Exported {exported_count} claim row(s) from {len(cards)} reading card(s) to {args.to_ledger}.",
                file=sys.stderr,
            )

        if args.format == "json":
            payload = {
                "card_count": len(cards),
                "exported_ledger_rows": exported_count,
                "cards": [c.to_dict() for c in cards],
            }
            _emit_output(json.dumps(payload, indent=2, ensure_ascii=False), args.output)
            return 0

        lines = [f"Imported {len(cards)} reading card(s) from {notes_path}:", "-" * 78]
        for idx, c in enumerate(cards, start=1):
            alerts_tag = f" | Alerts: {len(c.boundary_alerts)}" if c.boundary_alerts else ""
            lines.append(
                f"[{idx}] @{c.citekey} | {c.epistemic_level} ({c.claim_layer}) | Layer {c.layer}"
                f"{(' | ' + c.page) if c.page else ''}{alerts_tag}"
            )
            lines.append(f"    Quote: {c.quote[:160]}")
            if c.boundary_alerts:
                for a in c.boundary_alerts[:2]:
                    lines.append(f"    Alert: {a}")
        _emit_output("\n".join(lines) + "\n", args.output)
        return 0

    if action == "synthesize":
        cards = []
        pdf_diags: list[dict] = []
        for raw_p in args.paths:
            p = _require_path_exists(raw_p, "Reading input")
            if p.is_file() and p.suffix.lower() == ".pdf":
                pdoc = extract_pdf_file(p)
                pdf_diags.append(
                    {
                        "file": str(p),
                        "backend": pdoc.backend,
                        "extraction_quality": pdoc.extraction_quality,
                        "total_pages": pdoc.total_pages,
                        "warnings": pdoc.warnings,
                    }
                )
                for w in pdoc.warnings:
                    print(f"Warning ({p.name}): {w}", file=sys.stderr)
                cards.extend(extract_pdf_reading_cards(pdoc))
            else:
                cards.extend(load_reading_cards(p))

        bib_entries = parse_bibtex_file(_require_file(args.bib, "BibTeX")) if getattr(args, "bib", None) else None
        paper_links: dict[str, str] = {}
        for spec in getattr(args, "link", None) or []:
            if "=" not in spec:
                raise ValueError(f"Invalid --link '{spec}'. Expected format SOURCE_OR_KEY=TARGET_KEY.")
            lhs, rhs = spec.split("=", 1)
            lhs = lhs.strip()
            rhs = rhs.strip()
            if not lhs:
                raise ValueError(f"Invalid --link '{spec}': left-hand source/key cannot be empty.")
            paper_links[lhs] = rhs
        allow_auto_link = not bool(getattr(args, "no_auto_link", False))
        result = synthesize_reading_cards(
            cards,
            bib_entries=bib_entries,
            lang=args.lang,
            paper_links=paper_links or None,
            allow_auto_link=allow_auto_link,
        )
        if pdf_diags:
            result["pdf_diagnostics"] = pdf_diags

        if getattr(args, "matrix_csv", None):
            out_m = Path(args.matrix_csv)
            out_m.parent.mkdir(parents=True, exist_ok=True)
            out_m.write_text(result["matrix_csv"], encoding="utf-8")
            print(f"Wrote Synthesis Matrix CSV to {out_m}", file=sys.stderr)

        if getattr(args, "strength_out", None):
            out_s = Path(args.strength_out)
            out_s.parent.mkdir(parents=True, exist_ok=True)
            out_s.write_text(result["citation_strength_csv"], encoding="utf-8")
            print(f"Wrote 3-column citation_strength.csv to {out_s}", file=sys.stderr)

        fmt = args.format
        if fmt == "json":
            _emit_output(json.dumps(result, indent=2, ensure_ascii=False), args.output)
        elif fmt == "matrix":
            _emit_output(result["matrix_markdown"], args.output)
        elif fmt == "csv":
            _emit_output(result["matrix_csv"], args.output)
        elif fmt == "strength":
            _emit_output(result["citation_strength_csv"], args.output)
        else:
            _emit_output(result["outline_markdown"], args.output)

        s = result["summary"]
        extra = ""
        if s.get("auto_linked_count"):
            extra += f" ({s['auto_linked_count']} auto-linked)"
        if s.get("ambiguous_link_count"):
            extra += f" [{s['ambiguous_link_count']} ambiguous — kept separate; pass --link SOURCE=KEY to bind]"
        print(
            f"Synthesized {s['card_count']} reading card(s) across {s['paper_count']} paper(s) "
            f"into {s['theme_count']} thematic section(s){extra}.",
            file=sys.stderr,
        )
        return 0

    if action == "note":
        note_md = render_reading_note_template(
            citekey=args.citekey,
            title=args.title or "",
            layer=args.layer,
            lang=args.lang,
            zotero_uri=args.zotero or "",
        )
        _emit_output(note_md, args.output)
        return 0

    if action == "bank":
        mod = (args.module or "all").lower()
        items = (
            READING_EXAMPLES_BANK
            if mod == "all"
            else [ex for ex in READING_EXAMPLES_BANK if ex["module"] == mod]
        )
        if args.format == "json":
            _emit_output(
                json.dumps({"epistemic_scale": EPISTEMIC_SCALE, "examples": items}, indent=2, ensure_ascii=False),
                args.output,
            )
            return 0
        lines = ["PaperRigor Academic Reading Bank (L1-L5 Epistemic Scale & Curated Examples)", "=" * 78, ""]
        for lv in EPISTEMIC_SCALE:
            lines.append(f"  {lv['level']} | {lv['en_label']} / {lv['zh_label']}")
            lines.append(f"       Verbs: {', '.join(lv['verbs'])} | Threshold: {lv['evidence_threshold']}")
        lines.append("")
        lines.append(f"Examples ({len(items)} shown, module={mod}):")
        lines.append("-" * 78)
        for ex in items:
            lines.append(f"[{ex['example_id']}] ({ex['module']} / {ex['epistemic_level']}) {ex['discipline']} — {ex['subpattern']}")
            lines.append(f"  EN: {ex['original_sentence']}")
            lines.append(f"  ZH: {ex['core_meaning_zh']}")
            lines.append(f"  Pitfall: {ex['cn_pitfall']}")
            lines.append(f"  Takeaway: {ex['key_takeaway']}")
            lines.append("")
        _emit_output("\n".join(lines), args.output)
        return 0

    print("Error: choose `read decode`, `read import`, `read synthesize`, `read note`, or `read bank`.", file=sys.stderr)
    return 2


def _cmd_diff(args: argparse.Namespace) -> int:
    old_path = _require_file(args.old_manuscript, "Old manuscript")
    new_path = _require_file(args.new_manuscript, "New manuscript")
    old_ms = parse_manuscript(old_path)
    new_ms = parse_manuscript(new_path)
    diff_res = compare_manuscripts(
        old_ms,
        new_ms,
        old_label=old_path.name,
        new_label=new_path.name,
        lang=args.lang,
    )
    if getattr(args, "summary_output", None):
        out_sum = Path(args.summary_output)
        out_sum.parent.mkdir(parents=True, exist_ok=True)
        out_sum.write_text(diff_res["advisor_summary_markdown"], encoding="utf-8")
        print(f"Wrote Advisor Revision Summary to {out_sum}", file=sys.stderr)
    if args.format == "json":
        _emit_output(json.dumps(diff_res, indent=2, ensure_ascii=False), args.output)
    elif args.format == "markdown":
        _emit_output(diff_res["advisor_summary_markdown"], args.output)
    else:
        _emit_output(render_diff_text(diff_res), args.output)
    return 0


def _cmd_rebuttal(args: argparse.Namespace) -> int:
    if args.rebuttal_action == "scaffold":
        comments_path = _require_file(args.comments, "Reviewer/advisor comments")
        if comments_path.suffix.lower() == ".docx":
            parsed, raw_docx, _meta = parse_docx_advisor_comments(comments_path)
            if not parsed:
                print(f"Warning: no Word margin comments found in {comments_path}.", file=sys.stderr)
            letter = scaffold_response_letter(parsed, lang=args.lang)
            _emit_output(letter, args.output)
            print(
                f"Scaffolded response letter for {len(parsed)} Word advisor comment(s) from {comments_path.name}.",
                file=sys.stderr,
            )
            return 0
        comments_text = _read_text_safe(comments_path)
        parsed = parse_reviewer_comments(comments_text)
        letter = scaffold_response_letter(parsed, lang=args.lang)
        _emit_output(letter, args.output)
        print(f"Scaffolded response letter for {len(parsed)} reviewer comment(s).", file=sys.stderr)
        return 0

    if args.rebuttal_action == "check":
        if args.max_line is not None and args.max_line <= 0:
            raise ValueError("--max-line must be a positive integer (>= 1).")
        resp_path = _require_file(args.response, "Rebuttal")
        cfg, _cfg_path = _auto_discover_config(args.config, resp_path.parent, args.no_config)
        fail_on = normalize_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)
        resp_text = _read_text_safe(resp_path)
        comments_text = None
        expected_comments = None
        if args.comments:
            cpath = _require_file(args.comments, "Reviewer/advisor comments")
            if cpath.suffix.lower() == ".docx":
                expected_comments, _, _ = parse_docx_advisor_comments(cpath)
            else:
                comments_text = _read_text_safe(cpath)
        ms = parse_manuscript(_require_file(args.manuscript, "Manuscript")) if args.manuscript else None
        report = audit_rebuttal(
            resp_text,
            response_file=str(resp_path),
            comments_text=comments_text,
            expected_comments=expected_comments,
            revised_manuscript=ms,
            max_line_override=args.max_line,
            disabled_rules=cfg.disabled_rules,
        )
        rendered = render_report(report, args.format)
        _emit_output(rendered, args.output)
        return 1 if report.exceeds_threshold(fail_on) else 0

    print("Error: choose `rebuttal scaffold` or `rebuttal check` (run `paperrigor rebuttal --help`).", file=sys.stderr)
    return 2


def _cmd_data(args: argparse.Namespace) -> int:
    action = getattr(args, "data_action", None)

    if action == "audit-sheet":
        ms_path = _require_file(args.manuscript, "Manuscript")
        ms = parse_manuscript(ms_path)
        sheet = build_data_audit_sheet(ms, target_name=str(ms_path))
        rendered = render_data_audit_sheet(sheet, fmt=args.format)
        _emit_output(rendered, args.output)
        print(
            f"Extracted {sheet['total_items']} high-risk quantitative item(s) for manual verification "
            f"(filtered {sheet['filtered_noise_count']} noise token(s)).",
            file=sys.stderr,
        )
        return 0

    if action == "init":
        out = Path(args.output_path)
        if out.exists() and out.is_dir():
            raise ValueError(f"Output path is a directory, not a file: {out}")
        if getattr(args, "metrics", False):
            write_starter_metrics_json(out)
            print(f"Created starter minimal L1 metrics.json at {out}", file=sys.stderr)
            return 0
        is_empty = bool(getattr(args, "empty", False))
        write_starter_data_claims(out, empty=is_empty)
        kind = "header-only canonical" if is_empty else "starter"
        print(f"Created {kind} quantitative data_claims manifest at {out}", file=sys.stderr)
        return 0

    if action == "scaffold":
        src_path = _require_file(args.source, "Source data")
        source_rel = args.source_rel or ""
        if not source_rel and args.output:
            try:
                source_rel = str(src_path.resolve().relative_to(Path(args.output).resolve().parent)).replace("\\", "/")
            except ValueError:
                source_rel = src_path.name
        csv_text, rows_out = scaffold_data_claims_from_source(
            src_path,
            source_rel=source_rel,
            row_filter=args.filter or "",
            prefix=args.prefix or "DAT",
        )
        _emit_output(csv_text, args.output)
        print(f"Scaffolded {len(rows_out)} quantitative claim row(s) from {src_path}.", file=sys.stderr)
        return 0

    if action == "check":
        if getattr(args, "metrics", None):
            m_path = _require_file(args.metrics, "Metrics JSON")
            if not args.manuscript:
                print("Error: `data check --metrics <metrics.json>` requires --manuscript <path>.", file=sys.stderr)
                return 2
            ms_path = _require_file(args.manuscript, "Manuscript")
            cfg, _cfg_path = _auto_discover_config(args.config, m_path.parent, args.no_config)
            fail_on = normalize_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)
            specs = load_metrics_json(m_path)
            ms = parse_manuscript(ms_path)
            report = audit_metrics_json(
                specs,
                ms,
                target_name=str(m_path),
                disabled_rules=cfg.disabled_rules,
            )
            rendered = render_report(report, args.format)
            _emit_output(rendered, args.output)
            return 1 if report.exceeds_threshold(fail_on) else 0

        if not args.data_claims:
            print(
                "Error: specify a data_claims.csv path or pass --metrics <metrics.json> --manuscript <path>.",
                file=sys.stderr,
            )
            return 2

        dc_path = _require_file(args.data_claims, "Data claims")
        cfg, _cfg_path = _auto_discover_config(args.config, dc_path.parent, args.no_config)
        fail_on = normalize_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)
        rows = load_data_claims(dc_path)
        ms = parse_manuscript(_require_file(args.manuscript, "Manuscript")) if args.manuscript else None
        base_dir = Path(args.base_dir) if args.base_dir else dc_path.parent
        report = audit_data_claims(
            rows,
            base_dir=base_dir,
            manuscript=ms,
            target_name=str(dc_path),
            disabled_rules=cfg.disabled_rules,
        )
        rendered = render_report(report, args.format)
        _emit_output(rendered, args.output)
        return 1 if report.exceeds_threshold(fail_on) else 0

    print(
        "Error: choose `data audit-sheet`, `data check`, `data scaffold`, or `data init` (run `paperrigor data --help`).",
        file=sys.stderr,
    )
    return 2


def _cmd_bridge(args: argparse.Namespace) -> int:
    action = getattr(args, "bridge_action", None)
    if action != "check":
        print("Error: choose `bridge check <evidence_bridge.csv>` (run `paperrigor bridge --help`).", file=sys.stderr)
        return 2

    brg_path = _require_file(args.bridge_file, "recman bridge")
    cfg, _cfg_path = _auto_discover_config(args.config, brg_path.parent, args.no_config)
    fail_on = normalize_fail_on(args.fail_on if args.fail_on is not None else cfg.fail_on)

    rows, meta = load_recman_bridge(brg_path)
    ms_path = _require_file(args.manuscript, "Manuscript") if args.manuscript else None
    ms = parse_manuscript(ms_path) if ms_path else None
    ledger_rows = load_evidence_ledger(_require_file(args.ledger, "Evidence ledger")) if args.ledger else None
    dc_rows = load_data_claims(_require_file(args.data_claims, "Data claims")) if args.data_claims else None
    recman_root = (
        str(_require_path_exists(args.recman_root, "recman root"))
        if args.recman_root
        else (cfg.recman_root or None)
    )
    scope = args.scope or cfg.recman_bridge_scope or "auto"
    max_age = args.max_age_hours if args.max_age_hours is not None else cfg.recman_bridge_max_age_hours

    report = audit_recman_bridge(
        rows,
        bridge_meta=meta,
        bridge_path=brg_path,
        manuscript=ms,
        manuscript_path=ms_path,
        ledger_rows=ledger_rows,
        data_claim_rows=dc_rows,
        recman_root=recman_root,
        scope=scope,
        max_age_hours=max_age,
        target_name=str(brg_path),
        disabled_rules=cfg.disabled_rules,
    )
    rendered = render_report(report, args.format)
    _emit_output(rendered, args.output)
    return 1 if report.exceeds_threshold(fail_on) else 0


def _cmd_checklist(args: argparse.Namespace) -> int:
    base_dir = Path(args.manuscript).parent if args.manuscript else Path.cwd()
    cfg, cfg_path = _auto_discover_config(args.config, base_dir, args.no_config)
    profile_name = args.profile or cfg.profile or "general"

    report: AuditReport | None = None
    ms = None
    if args.manuscript:
        ms_path = _require_file(args.manuscript, "Manuscript")
        ms = parse_manuscript(ms_path)
        (
            bib_entries,
            term_path,
            ledger_path,
            reading_notes_path,
            data_claims_path,
            metrics_path,
            recman_bridge_path,
            recman_root_path,
        ) = _resolve_optional_companion_files(args, cfg, cfg_path, ms_path.parent)
        report = audit_manuscript(
            ms,
            profile_name=profile_name,
            config=cfg,
            bib_entries=bib_entries,
            terminology_path=term_path,
            ledger_path=ledger_path,
            reading_notes_path=reading_notes_path,
            data_claims_path=data_claims_path,
            metrics_path=metrics_path,
            recman_bridge_path=recman_bridge_path,
            recman_root=recman_root_path,
        )

    if args.rebuttal:
        reb_path = _require_file(args.rebuttal, "Rebuttal")
        reb_text = _read_text_safe(reb_path)
        comments_text = _read_text_safe(_require_file(args.comments, "Reviewer comments")) if args.comments else None
        reb_report = audit_rebuttal(
            reb_text,
            response_file=str(reb_path),
            comments_text=comments_text,
            revised_manuscript=ms,
            disabled_rules=cfg.disabled_rules,
        )
        if report is None:
            report = reb_report
        else:
            report.findings.extend(reb_report.findings)
            report.executed_rules = sorted(set(report.executed_rules) | set(reb_report.executed_rules))

    if args.format == "csv":
        out = render_checklist_csv(profile_name, report=report)
    else:
        out = render_checklist_markdown(profile_name, report=report, lang=args.lang)
    _emit_output(out, args.output)
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    created = init_workspace(
        args.directory,
        profile=args.profile,
        force=args.force,
        with_agent=args.with_agent,
    )
    if not created:
        print("No new files created (existing files preserved; pass --force to overwrite).", file=sys.stderr)
    else:
        for p in created:
            print(f"Created: {p}")
    return 0


def _cmd_profiles(args: argparse.Namespace) -> int:
    if getattr(args, "format", "text") == "json":
        payload = [
            {
                "name": PROFILES[k].name,
                "display_name": PROFILES[k].display_name,
                "abstract_max_words": PROFILES[k].abstract_max_words,
                "abstract_max_chars": PROFILES[k].abstract_max_chars,
                "abstract_max_chars_zh": PROFILES[k].abstract_max_chars_zh,
                "require_data_availability": PROFILES[k].require_data_availability,
                "notes": PROFILES[k].notes,
                "guideline_url": PROFILES[k].guideline_url,
            }
            for k in sorted(PROFILES)
        ]
        _emit_output(json.dumps({"profiles": payload}, indent=2, ensure_ascii=False), getattr(args, "output", None))
        return 0

    lines = ["Available PaperRigor Profiles:", ""]
    for key in sorted(PROFILES):
        p = PROFILES[key]
        limits = []
        if p.abstract_max_words:
            limits.append(f"<= {p.abstract_max_words} words")
        if p.abstract_max_chars:
            limits.append(f"<= {p.abstract_max_chars} chars")
        if p.abstract_max_chars_zh:
            limits.append(f"<= {p.abstract_max_chars_zh} ZH chars")
        limit_str = ", ".join(limits) or "flexible"
        lines.append(f"  {p.name:<10} {p.display_name}")
        lines.append(f"             Abstract: {limit_str} | Data Avail required: {p.require_data_availability}")
        lines.append(f"             Notes: {p.notes}")
        if p.guideline_url:
            lines.append(f"             Ref: {p.guideline_url}")
        lines.append("")
    _emit_output("\n".join(lines), getattr(args, "output", None))
    return 0


def _cmd_rules(args: argparse.Namespace) -> int:
    catalog = get_all_rules_catalog(category_filter=args.category or "")
    if getattr(args, "format", "text") == "json":
        _emit_output(
            json.dumps({"count": len(catalog), "rules": catalog}, indent=2, ensure_ascii=False),
            getattr(args, "output", None),
        )
        return 0

    lines = [f"{'RULE ID':<10} {'SEV':<4} {'CATEGORY':<28} DESCRIPTION", "-" * 96]
    for item in catalog:
        lines.append(f"{item['rule_id']:<10} {item['severity']:<4} {item['category']:<28} {item['description']}")
    _emit_output("\n".join(lines) + "\n", getattr(args, "output", None))
    return 0


def _cmd_phrasebank(args: argparse.Namespace) -> int:
    items = list(PHRASEBANK)
    if args.category and args.category.strip().lower() != "all":
        cat_needle = args.category.strip().lower()
        items = [
            it
            for it in items
            if cat_needle in str(it.get("category", "")).lower()
            or cat_needle in str(it.get("category_zh", "")).lower()
            or cat_needle in str(it.get("id", "")).lower()
        ]
    if args.search:
        q = args.search.lower()
        items = [
            it
            for it in items
            if any(q in str(v).lower() for v in it.values())
        ]

    if args.format == "json":
        _emit_output(
            json.dumps({"count": len(items), "phrases": items}, indent=2, ensure_ascii=False),
            args.output,
        )
        return 0

    lines = [f"PaperRigor Academic Phrasebank ({len(items)} pattern(s))", "=" * 78, ""]
    for it in items:
        lines.append(f"[{it['id']}] {it['category']} / {it['category_zh']}")
        lines.append(f"  Weak EN:   {it['weak_en']}")
        lines.append(f"  Strong EN: {it['strong_en']}")
        lines.append(f"  Weak ZH:   {it['weak_zh']}")
        lines.append(f"  Strong ZH: {it['strong_zh']}")
        lines.append(f"  Why:       {it['why']}")
        lines.append("")
    _emit_output("\n".join(lines), args.output)
    return 0


def _cmd_mcp(_args: argparse.Namespace) -> int:
    return run_stdio_server()


def _cmd_agent(args: argparse.Namespace) -> int:
    snippet = render_agent_config(client=args.client, command=args.command)
    _emit_output(snippet, args.output)
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from .webapp import serve_workbench

    serve_workbench(host=args.host, port=args.port, open_browser=not args.no_open)
    return 0


def _cmd_claim_graph(args: argparse.Namespace) -> int:
    subcmd = getattr(args, "cg_command", None)
    if subcmd == "scaffold":
        cards = load_reading_cards(args.cards) if getattr(args, "cards", None) else None
        bib_entries = parse_bibtex_file(_require_file(args.bib, "BibTeX")) if getattr(args, "bib", None) else None
        dc_rows = load_data_claims(_require_file(args.data_claims, "Data claims")) if getattr(args, "data_claims", None) else None
        brg_rows = None
        if getattr(args, "recman_bridge", None):
            brg_rows, _ = load_recman_bridge(_require_file(args.recman_bridge, "recman bridge"))
        ms = parse_manuscript(_require_file(args.manuscript, "Manuscript")) if getattr(args, "manuscript", None) else None
        graph = scaffold_claim_graph(
            manuscript_id=args.manuscript_id or (Path(args.manuscript).stem if getattr(args, "manuscript", None) else "paper_draft"),
            questions=args.question or None,
            reading_cards=cards,
            bib_entries=bib_entries,
            data_claims=dc_rows,
            bridge_rows=brg_rows,
            manuscript=ms,
        )
        if args.output:
            dest = save_claim_graph(graph, args.output)
            print(f"Wrote claim graph to {dest}", file=sys.stderr)
        else:
            _emit_output(json.dumps(graph, indent=2, ensure_ascii=False) + "\n", None)
        return 0

    if subcmd == "check":
        gpath = _require_file(args.graph, "Claim graph")
        graph = load_claim_graph(gpath)
        bib_entries = parse_bibtex_file(_require_file(args.bib, "BibTeX")) if getattr(args, "bib", None) else None
        dc_rows = load_data_claims(_require_file(args.data_claims, "Data claims")) if getattr(args, "data_claims", None) else None
        brg_rows = None
        if getattr(args, "recman_bridge", None):
            brg_rows, _ = load_recman_bridge(_require_file(args.recman_bridge, "recman bridge"))
        ms = parse_manuscript(_require_file(args.manuscript, "Manuscript")) if getattr(args, "manuscript", None) else None
        ws_root = Path(args.workspace_root) if getattr(args, "workspace_root", None) else gpath.parent
        report = audit_claim_graph(
            graph,
            bib_entries=bib_entries,
            data_claims=dc_rows,
            bridge_rows=brg_rows,
            manuscript=ms,
            workspace_root=ws_root,
            target_label=str(gpath),
        )
        _emit_output(render_report(report, args.format), args.output)
        return 1 if report.exceeds_threshold(normalize_fail_on(args.fail_on)) else 0

    if subcmd == "export":
        gpath = _require_file(args.graph, "Claim graph")
        graph = load_claim_graph(gpath)
        fmt = args.format
        if fmt == "markdown":
            rep = audit_claim_graph(graph, workspace_root=gpath.parent, target_label=str(gpath))
            content = render_claim_graph_markdown(graph, rep, lang=args.lang)
        elif fmt == "mermaid":
            content = render_claim_graph_mermaid(graph)
        elif fmt == "citation-strength":
            import csv as _csv
            import io as _io

            rows = export_citation_strength_rows(graph)
            buf = _io.StringIO()
            w = _csv.DictWriter(buf, fieldnames=["citekey", "source_epistemic_level", "notes"])
            w.writeheader()
            w.writerows(rows)
            content = buf.getvalue()
        else:
            content = json.dumps(graph, indent=2, ensure_ascii=False) + "\n"
        _emit_output(content, args.output)
        return 0

    raise ValueError("Specify a claim-graph subcommand: scaffold, check, or export.")


def _cmd_closure(args: argparse.Namespace) -> int:
    cpath = _require_file(args.comments, "Comments")
    rpath = _require_file(args.response, "Response letter")
    v1_path = _require_file(args.v1, "v1 manuscript")
    v2_path = _require_file(args.v2, "v2 manuscript")

    if cpath.suffix.lower() == ".docx":
        comments_obj, _, _ = parse_docx_advisor_comments(cpath)
    else:
        comments_obj = parse_reviewer_comments(_read_text_safe(cpath))

    resp_txt = _read_text_safe(rpath)
    v1_ms = parse_manuscript(v1_path)
    v2_ms = parse_manuscript(v2_path)

    v1_aux: dict[str, object] = {}
    v2_aux: dict[str, object] = {}
    if getattr(args, "bib", None):
        be = parse_bibtex_file(_require_file(args.bib, "BibTeX"))
        v1_aux["bib_entries"] = be
        v2_aux["bib_entries"] = be
    if getattr(args, "v1_bib", None):
        v1_aux["bib_entries"] = parse_bibtex_file(_require_file(args.v1_bib, "v1 BibTeX"))
    if getattr(args, "v2_bib", None):
        v2_aux["bib_entries"] = parse_bibtex_file(_require_file(args.v2_bib, "v2 BibTeX"))

    ledger_obj = None
    ledger_ws: Path | None = None
    ledger_path = Path(args.ledger) if getattr(args, "ledger", None) else None
    if ledger_path is not None:
        ledger_ws, ledger_path = infer_ledger_workspace(ledger_path)
        ledger_obj = load_review_ledger(ledger_ws, ledger_path, manuscript_id=v2_path.stem)

    res = verify_revision_closure(
        comments_obj,
        resp_txt,
        v1_ms,
        v2_ms,
        profile=args.profile or "general",
        v1_aux=v1_aux or None,
        v2_aux=v2_aux or None,
        ledger=ledger_obj,
        round_id=args.round_id or "R1",
        owner=args.owner or "",
        target_label=str(rpath),
    )
    if ledger_path is not None and ledger_ws is not None and ledger_obj is not None:
        save_review_ledger(ledger_obj, ledger_ws, ledger_path)

    report = res["report"]
    if args.format == "json":
        payload = {
            "round_id": res["round_id"],
            "summary": res["summary"],
            "comment_states": res["comment_states"],
            "regression_fingerprints": res["regression_fingerprints"],
            "report": report.to_dict(),
        }
        _emit_output(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", args.output)
    else:
        _emit_output(render_closure_markdown(res, lang=args.lang), args.output)
    return 1 if report.exceeds_threshold(normalize_fail_on(args.fail_on)) else 0


def _cmd_ledger(args: argparse.Namespace) -> int:
    subcmd = getattr(args, "ledger_command", None)
    raw_lpath = Path(args.ledger) if getattr(args, "ledger", None) else Path(DEFAULT_LEDGER_REL)
    ws_dir, lpath = infer_ledger_workspace(raw_lpath)

    if subcmd == "sync":
        mpath = _require_file(args.manuscript, "Manuscript")
        ms = parse_manuscript(mpath)
        bib_entries = parse_bibtex_file(_require_file(args.bib, "BibTeX")) if getattr(args, "bib", None) else None
        cg_path = str(_require_file(args.claim_graph, "Claim graph")) if getattr(args, "claim_graph", None) else None
        dc_path = str(_require_file(args.data_claims, "Data claims")) if getattr(args, "data_claims", None) else None
        brg_path = str(_require_file(args.recman_bridge, "recman bridge")) if getattr(args, "recman_bridge", None) else None
        rep = audit_manuscript(
            ms,
            profile_name=args.profile or "general",
            bib_entries=bib_entries,
            data_claims_path=dc_path,
            recman_bridge_path=brg_path,
            claim_graph_path=cg_path,
        )
        ledger = load_review_ledger(ws_dir, lpath, manuscript_id=mpath.stem)
        sync_res = sync_ledger(ledger, rep, ms, rev_id=args.rev or "")
        save_review_ledger(ledger, ws_dir, lpath)
        _emit_output(json.dumps({"ledger_path": str(lpath), "sync": sync_res, "summary": summarize_ledger(ledger)}, indent=2, ensure_ascii=False) + "\n", args.output)
        return 0

    if subcmd == "status":
        ledger = load_review_ledger(ws_dir, lpath)
        sm = summarize_ledger(ledger)
        if args.format == "json":
            _emit_output(json.dumps(sm, indent=2, ensure_ascii=False) + "\n", args.output)
        else:
            lines = [
                f"PaperRigor Review Ledger: {lpath}",
                f"Manuscript: {sm['manuscript_id']} | Revisions: {sm['revisions_tracked']} | Closure Rounds: {sm['revision_rounds_tracked']}",
                f"Total Entries: {sm['total_entries']} | Open by Severity: P0={sm['open_by_severity']['P0']} P1={sm['open_by_severity']['P1']} P2={sm['open_by_severity']['P2']}",
                f"By Status: {sm['by_status']} | By Origin: {sm['by_origin']}",
            ]
            _emit_output("\n".join(lines) + "\n", args.output)
        return 0

    if subcmd == "adjudicate":
        ledger = load_review_ledger(ws_dir, lpath)
        res = adjudicate_finding(
            ledger,
            args.finding_id,
            args.decision,
            actor=args.actor or "researcher",
            rationale=args.rationale or "",
            note=args.note or "",
            promote_severity=args.promote_severity or "",
        )
        save_review_ledger(ledger, ws_dir, lpath)
        _emit_output(json.dumps(res, indent=2, ensure_ascii=False) + "\n", args.output)
        return 0

    if subcmd == "handoff":
        ledger = load_review_ledger(ws_dir, lpath)
        pkt = export_handoff(ledger, role=args.role or "all", include_resolved=bool(args.include_resolved))
        _emit_output(json.dumps(pkt, indent=2, ensure_ascii=False) + "\n", args.output)
        return 0

    if subcmd == "submit-agent":
        fpath = _require_file(args.findings_json, "Agent findings JSON")
        mpath = _require_file(args.manuscript, "Manuscript")
        ms = parse_manuscript(mpath)
        raw_items = json.loads(_read_text_safe(fpath))
        if isinstance(raw_items, dict) and "findings" in raw_items:
            raw_items = raw_items["findings"]
        if not isinstance(raw_items, list):
            raise ValueError("Agent findings JSON must be a list or an object with a 'findings' list.")
        bib_entries = parse_bibtex_file(_require_file(args.bib, "BibTeX")) if getattr(args, "bib", None) else None
        cg_obj = load_claim_graph(_require_file(args.claim_graph, "Claim graph")) if getattr(args, "claim_graph", None) else None
        ledger = load_review_ledger(ws_dir, lpath, manuscript_id=mpath.stem)
        sub_res = submit_agent_findings(
            ledger,
            raw_items,
            ms,
            bib_keys=({e.key for e in bib_entries} if isinstance(bib_entries, list) else set(bib_entries.keys())) if bib_entries else None,
            claim_ids={str(c.get("id")) for c in (cg_obj.get("claims") or [])} if cg_obj else None,
        )
        save_review_ledger(ledger, ws_dir, lpath)
        _emit_output(json.dumps(sub_res, indent=2, ensure_ascii=False) + "\n", args.output)
        return 0

    raise ValueError("Specify a ledger subcommand: sync, status, adjudicate, handoff, or submit-agent.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paperrigor",
        description=(
            "PaperRigor — Local-first, agent-native bilingual (EN/ZH) full-lifecycle scientific "
            "evidence, rigor, statistical/table, revision closure, and multi-agent review workbench."
        ),
    )
    parser.add_argument("--version", action="version", version=f"paperrigor {__version__}")
    sub = parser.add_subparsers(dest="command")

    # check
    p_check = sub.add_parser("check", help="Audit a Word (.docx), LaTeX (.tex), or Markdown (.md) manuscript.")
    p_check.add_argument("manuscript", help="Path to main .docx, .tex, or .md manuscript file.")
    p_check.add_argument("--bib", help="Optional path to .bib bibliography file for cross-checking.")
    p_check.add_argument("--ledger", help="Optional path to Claim-Evidence Provenance Ledger CSV.")
    p_check.add_argument("--claim-graph", help="Optional path to pre-writing claim_graph.json (CGH-001..005).")
    p_check.add_argument(
        "--metrics",
        help="Optional path to minimal L1 metrics.json for zero-CSV pr:metric=KEY verification.",
    )
    p_check.add_argument(
        "--data-claims",
        help="Optional opt-in path to data_claims.csv for DAT-001..006 quantitative claim-vs-source verification.",
    )
    p_check.add_argument(
        "--recman-bridge",
        help="Optional path to decoupled recman evidence_bridge.csv snapshot (BRG-001..004).",
    )
    p_check.add_argument(
        "--recman-root",
        help="Optional read-only recman workspace root for live SHA-256 verification of joined bridge artifacts.",
    )
    p_check.add_argument(
        "--bridge-scope",
        choices=sorted(VALID_BRIDGE_SCOPES),
        default=None,
        help="recman bridge audit scope: auto (manuscript-scoped when manuscript present), manuscript, or project.",
    )
    p_check.add_argument(
        "--bridge-max-age-hours",
        type=float,
        default=None,
        help="Warn via BRG-004 if recman bridge snapshot is older than this many hours (default: 168).",
    )
    p_check.add_argument("--terminology", help="Optional path to terminology.csv glossary.")
    p_check.add_argument(
        "--reading-notes",
        "--citation-strength",
        dest="reading_notes",
        help="Optional PDF/Markdown reading notes, folder, OR 3-column citation_strength.csv for CIT-005.",
    )
    p_check.add_argument(
        "--profile",
        choices=sorted(PROFILES),
        default=None,
        help="Journal, thesis, or ai_draft profile (default: from config or 'general').",
    )
    p_check.add_argument(
        "--focus",
        choices=sorted(VALID_FOCUS),
        default=None,
        help="Output focus: 'all' or 'ai_risks' (folds low-value surface alerts; default for profile='ai_draft').",
    )
    p_check.add_argument("--config", help="Path to paperrigor.toml or JSON config file.")
    p_check.add_argument("--no-config", action="store_true", help="Ignore auto-discovered paperrigor.toml.")
    p_check.add_argument(
        "--format",
        choices=("text", "markdown", "html", "json", "sarif"),
        default="text",
        help="Output report format (default: text).",
    )
    p_check.add_argument("-o", "--output", help="Write report to file instead of stdout.")
    p_check.add_argument(
        "--fail-on",
        choices=("P0", "P1", "P2", "none"),
        default=None,
        help="Exit non-zero if findings at or above severity exist (default: from config or P0).",
    )
    p_check.set_defaults(func=_cmd_check)

    # diff (v1 vs v2 across .docx / .md / .tex)
    p_diff = sub.add_parser(
        "diff",
        help="Compare two manuscript revisions (v1 vs v2 across .docx/.md/.tex) for numeric drift, citation changes, and tone upgrades.",
    )
    p_diff.add_argument("old_manuscript", help="Path to earlier draft (.docx, .md, or .tex).")
    p_diff.add_argument("new_manuscript", help="Path to revised draft (.docx, .md, or .tex).")
    p_diff.add_argument("--lang", choices=("en", "zh"), default="en", help="Summary language for Markdown export (default: en).")
    p_diff.add_argument(
        "--format",
        choices=("text", "markdown", "json"),
        default="text",
        help="Diff output format: text, markdown (advisor revision summary), or json (default: text).",
    )
    p_diff.add_argument("-o", "--output", help="Write diff output to file instead of stdout.")
    p_diff.add_argument(
        "--summary-output",
        metavar="MD",
        help="Also write the copy-ready Markdown Advisor Revision Summary to a file.",
    )
    p_diff.set_defaults(func=_cmd_diff)

    # read
    p_read = sub.add_parser(
        "read",
        help="Decode PDFs/academic text (L1-L5), import Zotero/Obsidian notes, synthesize review matrix/outline, or scaffold notes.",
    )
    p_read.set_defaults(func=_cmd_read, read_action=None)
    read_sub = p_read.add_subparsers(dest="read_action")

    p_r_dec = read_sub.add_parser("decode", help="Decode academic sentences, excerpts, or local PDFs for L1-L5 strength and RDG-001..006 traps.")
    p_r_dec.add_argument("source", nargs="?", help="Path to a .pdf, .md, or .txt file.")
    p_r_dec.add_argument("--text", help="Inline academic sentence or excerpt to decode.")
    p_r_dec.add_argument(
        "--format",
        choices=("text", "json", "markdown", "html", "sarif"),
        default="text",
        help="Output format (default: text).",
    )
    p_r_dec.add_argument("-o", "--output", help="Write output to file instead of stdout.")
    p_r_dec.set_defaults(func=_cmd_read)

    p_r_imp = read_sub.add_parser("import", help="Parse PDFs, Zotero Markdown exports, or Obsidian notes into ReadingCards and optionally export to ledger CSV.")
    p_r_imp.add_argument("notes_path", help="Path to a .pdf, .md reading note, or directory of PDFs/notes.")
    p_r_imp.add_argument("--citekey", help="Fallback BibTeX citekey when frontmatter omits citekey.")
    p_r_imp.add_argument("--to-ledger", metavar="CSV", help="Export/merge extracted claims into an evidence_ledger.csv file.")
    p_r_imp.add_argument("--append", action="store_true", help="With --to-ledger, merge/deduplicate into existing CSV instead of overwriting.")
    p_r_imp.add_argument("--format", choices=("text", "json"), default="text")
    p_r_imp.add_argument("-o", "--output", help="Write summary output to file instead of stdout.")
    p_r_imp.set_defaults(func=_cmd_read)

    p_r_syn = read_sub.add_parser(
        "synthesize",
        help="Organize multiple PDFs or Zotero/Obsidian notes into a Literature Review Outline, Synthesis Matrix, and citation_strength.csv.",
    )
    p_r_syn.add_argument("paths", nargs="+", help="One or more .pdf files, .md note files, or directories.")
    p_r_syn.add_argument("--bib", help="Optional .bib file to enrich authors, years, titles, and DOIs.")
    p_r_syn.add_argument(
        "--link",
        action="append",
        default=[],
        metavar="SRC=KEY",
        help="Explicitly bind a file or raw key to a target citekey (repeatable; use SRC= or SRC=__SEPARATE__ to keep separate).",
    )
    p_r_syn.add_argument(
        "--no-auto-link",
        action="store_true",
        help="Disable BibTeX-free automatic linking of PDFs and matching notes.",
    )
    p_r_syn.add_argument("--lang", choices=("en", "zh"), default="en", help="Outline/matrix language (default: en).")
    p_r_syn.add_argument(
        "--format",
        choices=("outline", "text", "matrix", "csv", "strength", "json"),
        default="outline",
        help="Output format: outline/text (Markdown), matrix (Markdown table), csv, strength (citation_strength.csv), or json.",
    )
    p_r_syn.add_argument("--matrix-csv", metavar="CSV", help="Also write the Synthesis Matrix CSV to a file.")
    p_r_syn.add_argument(
        "--strength-out",
        "--strength-csv",
        dest="strength_out",
        metavar="CSV",
        help="Also write 3-column citation_strength.csv for downstream CIT-005 checks.",
    )
    p_r_syn.add_argument("-o", "--output", help="Write synthesis output to file instead of stdout.")
    p_r_syn.set_defaults(func=_cmd_read)

    p_r_note = read_sub.add_parser("note", help="Generate a durable plain-text 3-layer PhD reading note keyed by BibTeX citekey.")
    p_r_note.add_argument("citekey", help="BibTeX citation key (e.g., smith2023sensors).")
    p_r_note.add_argument("--title", help="Paper title.")
    p_r_note.add_argument("--layer", type=int, choices=(1, 2, 3), default=2, help="Reading depth layer: 1=Survey, 2=Argument, 3=Machinery/Code.")
    p_r_note.add_argument("--lang", choices=("en", "zh"), default="en")
    p_r_note.add_argument("--zotero", help="Optional zotero://select/items/... URI.")
    p_r_note.add_argument("-o", "--output", help="Write note Markdown to file instead of stdout.")
    p_r_note.set_defaults(func=_cmd_read)

    p_r_bank = read_sub.add_parser("bank", help="Browse the curated 24-sentence academic reading bank and L1-L5 epistemic scale.")
    p_r_bank.add_argument("--module", choices=("all", "syntax", "hedge", "result", "equation"), default="all")
    p_r_bank.add_argument("--format", choices=("text", "json"), default="text")
    p_r_bank.add_argument("-o", "--output", help="Write bank output to file instead of stdout.")
    p_r_bank.set_defaults(func=_cmd_read)

    # bib
    p_bib = sub.add_parser("bib", help="Audit, safely normalize/fix, or optionally verify a BibTeX (.bib) file online.")
    p_bib.add_argument("bibfile", help="Path to .bib file.")
    p_bib.add_argument("--manuscript", help="Optional manuscript (.docx/.tex/.md) to check missing/unused keys.")
    p_bib.add_argument("--fix", action="store_true", help="Output safely normalized BibTeX instead of audit report.")
    p_bib.add_argument("--in-place", action="store_true", help="With --fix, atomically overwrite the input .bib file.")
    p_bib.add_argument(
        "--strip-internal-notes",
        action="store_true",
        help="With --fix, remove internal draft/TODO notes from note/annote/howpublished fields (preserving URLs/DOIs).",
    )
    p_bib.add_argument(
        "--verify-online",
        action="store_true",
        help="Explicit opt-in: verify public DOIs via Crossref & OpenAlex (BIB-013..017). Sends ONLY DOIs, never manuscript text.",
    )
    p_bib.add_argument("--cache", help="With --verify-online, path to a local JSON cache file.")
    p_bib.add_argument("--mailto", help="With --verify-online, optional polite-pool contact email for Crossref User-Agent.")
    p_bib.add_argument("--timeout", type=float, default=15.0, help="With --verify-online, HTTP timeout in seconds (default: 15).")
    p_bib.add_argument("--config", help="Path to paperrigor.toml or JSON config file.")
    p_bib.add_argument("--no-config", action="store_true", help="Ignore auto-discovered paperrigor.toml.")
    p_bib.add_argument(
        "--format",
        choices=("text", "markdown", "html", "json", "sarif"),
        default="text",
        help="Audit report format (default: text).",
    )
    p_bib.add_argument("-o", "--output", help="Write output to file instead of stdout.")
    p_bib.add_argument("--fail-on", choices=("P0", "P1", "P2", "none"), default=None)
    p_bib.set_defaults(func=_cmd_bib)

    # evidence
    p_ev = sub.add_parser("evidence", help="Audit or initialize a Claim-Evidence Provenance Ledger CSV.")
    p_ev.add_argument("ledger", nargs="?", help="Path to evidence_ledger.csv.")
    p_ev.add_argument("--init", metavar="PATH", help="Write a canonical evidence_ledger.csv template to PATH.")
    p_ev.add_argument("--empty", action="store_true", help="With --init, write only the 9-column canonical header row without demo rows.")
    p_ev.add_argument("--bib", help="Optional .bib file to verify cited literature keys.")
    p_ev.add_argument("--config", help="Path to paperrigor.toml or JSON config file.")
    p_ev.add_argument("--no-config", action="store_true", help="Ignore auto-discovered paperrigor.toml.")
    p_ev.add_argument(
        "--format",
        choices=("text", "markdown", "html", "json", "sarif"),
        default="text",
    )
    p_ev.add_argument("-o", "--output", help="Write report to file instead of stdout.")
    p_ev.add_argument("--fail-on", choices=("P0", "P1", "P2", "none"), default=None)
    p_ev.set_defaults(func=_cmd_evidence)

    # data (L0 zero-CSV audit-sheet, L1 minimal metrics.json, L2 opt-in data_claims.csv)
    p_data = sub.add_parser(
        "data",
        help="Quantitative claim verification ladder: L0 zero-CSV audit-sheet, L1 metrics.json, and L2 data_claims.csv (DAT-001..006).",
    )
    p_data.set_defaults(func=_cmd_data, data_action=None)
    data_sub = p_data.add_subparsers(dest="data_action")

    p_d_sheet = data_sub.add_parser(
        "audit-sheet",
        help="Zero-CSV L0: extract high-risk numbers (n, mean +/- SD, %%, p-values, units) from a .docx/.tex/.md manuscript into a 5-min manual checklist.",
    )
    p_d_sheet.add_argument("manuscript", help="Path to .docx, .tex, or .md manuscript file.")
    p_d_sheet.add_argument("--format", choices=("markdown", "csv", "json"), default="markdown", help="Checklist format (default: markdown).")
    p_d_sheet.add_argument("-o", "--output", help="Write checklist to file instead of stdout.")
    p_d_sheet.set_defaults(func=_cmd_data)

    p_d_chk = data_sub.add_parser(
        "check",
        help="Audit quantitative claims using L2 data_claims.csv OR L1 --metrics <metrics.json> --manuscript <path>.",
    )
    p_d_chk.add_argument("data_claims", nargs="?", help="Path to L2 data_claims.csv manifest (omit when using --metrics).")
    p_d_chk.add_argument("--metrics", help="Path to L1 minimal metrics.json (requires --manuscript).")
    p_d_chk.add_argument("--manuscript", help="Optional .docx, .tex, or .md manuscript file containing pr:claim=ID / pr:metric=KEY tags or anchors.")
    p_d_chk.add_argument("--base-dir", help="Workspace root for resolving relative source_file paths (default: data_claims.csv directory).")
    p_d_chk.add_argument("--config", help="Path to paperrigor.toml or JSON config file.")
    p_d_chk.add_argument("--no-config", action="store_true", help="Ignore auto-discovered paperrigor.toml.")
    p_d_chk.add_argument(
        "--format",
        choices=("text", "markdown", "html", "json", "sarif"),
        default="text",
    )
    p_d_chk.add_argument("-o", "--output", help="Write report to file instead of stdout.")
    p_d_chk.add_argument("--fail-on", choices=("P0", "P1", "P2", "none"), default=None)
    p_d_chk.set_defaults(func=_cmd_data)

    p_d_scaf = data_sub.add_parser("scaffold", help="Inspect a CSV, TSV, or JSON data table and generate a ready-to-bind data_claims.csv.")
    p_d_scaf.add_argument("source", help="Path to local CSV, TSV, or JSON source data file.")
    p_d_scaf.add_argument("--source-rel", help="Relative source_file path to record in data_claims.csv.")
    p_d_scaf.add_argument("--filter", help="Optional row filter expression (e.g., 'status==valid').")
    p_d_scaf.add_argument("--prefix", default="DAT", help="Claim ID prefix (default: DAT).")
    p_d_scaf.add_argument("-o", "--output", help="Write scaffolded data_claims.csv to file instead of stdout.")
    p_d_scaf.set_defaults(func=_cmd_data)

    p_d_init = data_sub.add_parser("init", help="Write a starter data_claims.csv (or --metrics starter metrics.json) template.")
    p_d_init.add_argument("output_path", help="Destination path for data_claims.csv or metrics.json.")
    p_d_init.add_argument("--empty", action="store_true", help="Write only the 13-column canonical data_claims.csv header without starter rows.")
    p_d_init.add_argument("--metrics", action="store_true", help="Write a starter minimal L1 metrics.json template instead of data_claims.csv.")
    p_d_init.set_defaults(func=_cmd_data)

    # bridge (decoupled recman evidence_bridge.csv verifier)
    p_brg = sub.add_parser(
        "bridge",
        help="Verify a decoupled recman evidence_bridge.csv snapshot against a manuscript, ledger, or recman workspace (BRG-001..004).",
    )
    p_brg.set_defaults(func=_cmd_bridge, bridge_action=None)
    brg_sub = p_brg.add_subparsers(dest="bridge_action")

    p_b_chk = brg_sub.add_parser("check", help="Audit an exported recman evidence_bridge.csv snapshot (BRG-001..004).")
    p_b_chk.add_argument("bridge_file", help="Path to evidence_bridge.csv snapshot.")
    p_b_chk.add_argument("--manuscript", help="Optional manuscript (.docx/.tex/.md) to scope and join bridge records.")
    p_b_chk.add_argument("--ledger", help="Optional evidence_ledger.csv to join recman:/file:/claim_id references.")
    p_b_chk.add_argument("--data-claims", help="Optional data_claims.csv to join source_file == rel_path.")
    p_b_chk.add_argument("--recman-root", help="Optional read-only recman workspace root for live SHA-256 hash verification.")
    p_b_chk.add_argument(
        "--scope",
        "--bridge-scope",
        dest="scope",
        choices=sorted(VALID_BRIDGE_SCOPES),
        default=None,
        help="Bridge scope: auto (manuscript-scoped when context provided), manuscript, or project.",
    )
    p_b_chk.add_argument(
        "--max-age-hours",
        "--bridge-max-age-hours",
        dest="max_age_hours",
        type=float,
        default=None,
        help="Maximum bridge snapshot age in hours before BRG-004 warning (default: 168).",
    )
    p_b_chk.add_argument("--config", help="Path to paperrigor.toml or JSON config file.")
    p_b_chk.add_argument("--no-config", action="store_true", help="Ignore auto-discovered paperrigor.toml.")
    p_b_chk.add_argument(
        "--format",
        choices=("text", "markdown", "html", "json", "sarif"),
        default="text",
    )
    p_b_chk.add_argument("-o", "--output", help="Write report to file instead of stdout.")
    p_b_chk.add_argument("--fail-on", choices=("P0", "P1", "P2", "none"), default=None)
    p_b_chk.set_defaults(func=_cmd_bridge)

    # rebuttal
    p_reb = sub.add_parser("rebuttal", help="Scaffold or audit point-by-point peer-review / Word advisor comment response letters.")
    p_reb.set_defaults(func=_cmd_rebuttal, rebuttal_action=None)
    reb_sub = p_reb.add_subparsers(dest="rebuttal_action")

    p_reb_scaf = reb_sub.add_parser("scaffold", help="Generate a point-by-point response template from reviewer comments (.txt/.md) OR Word advisor comments (.docx).")
    p_reb_scaf.add_argument("comments", help="Path to reviewer comments (.txt/.md) or commented Word draft (.docx).")
    p_reb_scaf.add_argument("--lang", choices=("en", "zh"), default="en", help="Template language (default: en).")
    p_reb_scaf.add_argument("-o", "--output", help="Write template to file instead of stdout.")
    p_reb_scaf.set_defaults(func=_cmd_rebuttal)

    p_reb_chk = reb_sub.add_parser("check", help="Audit a peer-review/advisor rebuttal letter for completeness, tone, and line bounds.")
    p_reb_chk.add_argument("response", help="Path to rebuttal Markdown/text file.")
    p_reb_chk.add_argument("--comments", help="Optional original reviewer comments (.txt/.md) or commented Word draft (.docx) to check 100%% coverage.")
    p_reb_chk.add_argument("--manuscript", help="Optional revised manuscript (.docx/.tex/.md) to validate cited line numbers.")
    p_reb_chk.add_argument(
        "--max-line",
        type=int,
        default=None,
        help="Optional explicit upper line-number bound (e.g., from compiled PDF line numbers).",
    )
    p_reb_chk.add_argument("--config", help="Path to paperrigor.toml or JSON config file.")
    p_reb_chk.add_argument("--no-config", action="store_true", help="Ignore auto-discovered paperrigor.toml.")
    p_reb_chk.add_argument(
        "--format",
        choices=("text", "markdown", "html", "json", "sarif"),
        default="text",
    )
    p_reb_chk.add_argument("-o", "--output", help="Write report to file instead of stdout.")
    p_reb_chk.add_argument("--fail-on", choices=("P0", "P1", "P2", "none"), default=None)
    p_reb_chk.set_defaults(func=_cmd_rebuttal)

    # checklist
    p_chk = sub.add_parser("checklist", help="Generate a profile-aware pre-submission checklist (Markdown or CSV).")
    p_chk.add_argument("--profile", choices=sorted(PROFILES), default=None, help="Journal or thesis profile (default: from config or 'general').")
    p_chk.add_argument("--lang", choices=("en", "zh"), default="en")
    p_chk.add_argument("--format", choices=("markdown", "csv"), default="markdown")
    p_chk.add_argument("--manuscript", help="Optional manuscript to auto-populate automated check statuses.")
    p_chk.add_argument("--bib", help="Optional .bib file (used with --manuscript).")
    p_chk.add_argument("--ledger", help="Optional evidence ledger CSV (used with --manuscript).")
    p_chk.add_argument("--metrics", help="Optional L1 metrics.json (used with --manuscript).")
    p_chk.add_argument("--data-claims", help="Optional opt-in quantitative data_claims.csv (used with --manuscript).")
    p_chk.add_argument("--recman-bridge", help="Optional recman evidence_bridge.csv (used with --manuscript).")
    p_chk.add_argument("--recman-root", help="Optional recman workspace root (used with --recman-bridge).")
    p_chk.add_argument("--terminology", help="Optional terminology CSV (used with --manuscript).")
    p_chk.add_argument(
        "--reading-notes",
        "--citation-strength",
        dest="reading_notes",
        help="Optional reading notes file/dir or citation_strength.csv (used with --manuscript).",
    )
    p_chk.add_argument("--rebuttal", help="Optional rebuttal letter to auto-verify CK-15.")
    p_chk.add_argument("--comments", help="Optional reviewer comments file (used with --rebuttal).")
    p_chk.add_argument("--config", help="Path to paperrigor.toml or JSON config file.")
    p_chk.add_argument("--no-config", action="store_true", help="Ignore auto-discovered paperrigor.toml.")
    p_chk.add_argument("-o", "--output", help="Write checklist to file instead of stdout.")
    p_chk.set_defaults(func=_cmd_checklist)

    # phrasebank
    p_phr = sub.add_parser("phrasebank", help="Browse the bilingual (EN/ZH) academic phrasebank of weak vs. grounded phrasing.")
    p_phr.add_argument("--category", help="Optional category or ID filter (e.g., 'Title', 'PHR-03', 'Rebuttal').")
    p_phr.add_argument("--search", help="Optional keyword filter across EN/ZH examples and rationale.")
    p_phr.add_argument("--format", choices=("text", "json"), default="text")
    p_phr.add_argument("-o", "--output", help="Write output to file instead of stdout.")
    p_phr.set_defaults(func=_cmd_phrasebank)

    # init
    p_init = sub.add_parser("init", help="Initialize a PaperRigor workspace with config, reading note, ledger, terminology, CI, and optional agent files.")
    p_init.add_argument("directory", nargs="?", default=".", help="Target directory (default: current directory).")
    p_init.add_argument("--profile", choices=sorted(PROFILES), default="general")
    p_init.add_argument(
        "--with-agent",
        action="store_true",
        help="Also scaffold .codex/config.toml, .mcp.json, .cursor/mcp.json, AGENTS.md, CLAUDE.md, and SKILL.md under .agents/, .claude/, and skills/.",
    )
    p_init.add_argument("--force", action="store_true", help="Overwrite existing starter files.")
    p_init.set_defaults(func=_cmd_init)

    # mcp
    p_mcp = sub.add_parser("mcp", help="Run the zero-dependency JSON-RPC 2.0 stdio MCP server for Codex, Claude Code, and Cursor.")
    p_mcp.set_defaults(func=_cmd_mcp)

    # agent
    p_agent = sub.add_parser("agent", help="Print copy-pasteable MCP / AGENTS.md setup snippets for modern AI coding agents.")
    p_agent.add_argument(
        "--client",
        choices=("all", "codex", "claude", "cursor", "agents-md", "zero-install"),
        default="all",
        help="Target agent host or snippet type (default: all).",
    )
    p_agent.add_argument("--command", default="paperrigor", help="Executable command path (default: paperrigor).")
    p_agent.add_argument("-o", "--output", help="Write snippet to file instead of stdout.")
    p_agent.set_defaults(func=_cmd_agent)

    # profiles
    p_prof = sub.add_parser("profiles", help="List built-in journal and thesis profiles.")
    p_prof.add_argument("--format", choices=("text", "json"), default="text")
    p_prof.add_argument("-o", "--output", help="Write output to file instead of stdout.")
    p_prof.set_defaults(func=_cmd_profiles)

    # rules
    p_rules = sub.add_parser("rules", help="List all built-in audit rules.")
    p_rules.add_argument("--category", help="Filter rules by category or rule ID prefix.")
    p_rules.add_argument("--format", choices=("text", "json"), default="text")
    p_rules.add_argument("-o", "--output", help="Write output to file instead of stdout.")
    p_rules.set_defaults(func=_cmd_rules)

    # serve
    p_serve = sub.add_parser("serve", help="Launch the local IPv4 loopback browser workbench (127.0.0.1).")
    p_serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind host (default: 127.0.0.1; IPv4 loopback 127.0.0.1 or localhost recommended).",
    )
    p_serve.add_argument("--port", type=int, default=8765, help="Port number (default: 8765).")
    p_serve.add_argument("--no-open", action="store_true", help="Do not open browser automatically.")
    p_serve.set_defaults(func=_cmd_serve)

    # claim-graph (pre-writing Argument-Literature-Data evidence chain, CGH-001..005)
    p_cg = sub.add_parser(
        "claim-graph",
        help="Scaffold, audit (CGH-001..005), or export a pre-writing Argument-Literature-Data Claim Graph.",
    )
    p_cg.set_defaults(func=_cmd_claim_graph, cg_command=None)
    cg_sub = p_cg.add_subparsers(dest="cg_command")

    p_cg_scaf = cg_sub.add_parser("scaffold", help="Build a starter claim_graph.json from reading cards, BibTeX, data_claims, or bridge.")
    p_cg_scaf.add_argument("--manuscript-id", help="Logical manuscript identifier.")
    p_cg_scaf.add_argument("--question", action="append", default=[], help="Research question (repeatable).")
    p_cg_scaf.add_argument("--cards", help="Optional reading notes file or directory.")
    p_cg_scaf.add_argument("--bib", help="Optional .bib bibliography file.")
    p_cg_scaf.add_argument("--data-claims", help="Optional data_claims.csv file.")
    p_cg_scaf.add_argument("--recman-bridge", help="Optional recman evidence_bridge.csv file.")
    p_cg_scaf.add_argument("--manuscript", help="Optional manuscript for section hints.")
    p_cg_scaf.add_argument("-o", "--output", help="Write claim_graph.json to file instead of stdout.")
    p_cg_scaf.set_defaults(func=_cmd_claim_graph)

    p_cg_chk = cg_sub.add_parser("check", help="Audit a claim_graph.json for provenance gaps, contradiction coverage, and epistemic alignment (CGH-001..005).")
    p_cg_chk.add_argument("graph", help="Path to claim_graph.json.")
    p_cg_chk.add_argument("--bib", help="Optional .bib file to verify literature keys.")
    p_cg_chk.add_argument("--data-claims", help="Optional data_claims.csv to verify data bindings.")
    p_cg_chk.add_argument("--recman-bridge", help="Optional recman evidence_bridge.csv to verify artifact bindings.")
    p_cg_chk.add_argument("--manuscript", help="Optional manuscript to verify manuscript_anchor quotes.")
    p_cg_chk.add_argument("--workspace-root", help="Optional workspace root for local file confinement.")
    p_cg_chk.add_argument("--format", choices=("text", "markdown", "html", "json", "sarif"), default="text")
    p_cg_chk.add_argument("-o", "--output", help="Write report to file instead of stdout.")
    p_cg_chk.add_argument("--fail-on", choices=("P0", "P1", "P2", "none"), default=None)
    p_cg_chk.set_defaults(func=_cmd_claim_graph)

    p_cg_exp = cg_sub.add_parser("export", help="Export a claim_graph.json as Markdown outline, Mermaid diagram, citation-strength CSV, or JSON.")
    p_cg_exp.add_argument("graph", help="Path to claim_graph.json.")
    p_cg_exp.add_argument("--format", choices=("markdown", "mermaid", "citation-strength", "json"), default="markdown")
    p_cg_exp.add_argument("--lang", choices=("en", "zh"), default="en")
    p_cg_exp.add_argument("-o", "--output", help="Write export to file instead of stdout.")
    p_cg_exp.set_defaults(func=_cmd_claim_graph)

    # closure (3-way peer-review & advisor revision closure verifier, REV-001..004)
    p_clo = sub.add_parser(
        "closure",
        help="Verify 3-way peer-review/advisor revision closure across comments, response letter, v1, and v2 manuscripts (REV-001..004).",
    )
    p_clo.add_argument("comments", help="Path to reviewer comments (.txt/.md) or commented Word draft (.docx).")
    p_clo.add_argument("response", help="Path to point-by-point response letter (.md/.txt).")
    p_clo.add_argument("--v1", required=True, help="Path to prior v1 manuscript (.docx/.md/.tex).")
    p_clo.add_argument("--v2", required=True, help="Path to revised v2 manuscript (.docx/.md/.tex).")
    p_clo.add_argument("--bib", help="Optional shared .bib file for symmetric v1/v2 audit.")
    p_clo.add_argument("--v1-bib", help="Optional v1-specific .bib file.")
    p_clo.add_argument("--v2-bib", help="Optional v2-specific .bib file.")
    p_clo.add_argument("--profile", choices=sorted(PROFILES), default="general")
    p_clo.add_argument("--ledger", help="Optional review_ledger.json path to record this closure round.")
    p_clo.add_argument("--round-id", default="R1", help="Revision round identifier (default: R1).")
    p_clo.add_argument("--owner", default="", help="Optional round owner label.")
    p_clo.add_argument("--lang", choices=("en", "zh"), default="en")
    p_clo.add_argument("--format", choices=("markdown", "json"), default="markdown")
    p_clo.add_argument("-o", "--output", help="Write closure report to file instead of stdout.")
    p_clo.add_argument("--fail-on", choices=("P0", "P1", "P2", "none"), default=None)
    p_clo.set_defaults(func=_cmd_closure)

    # ledger (persistent edit-resilient multi-agent review ledger)
    p_led = sub.add_parser(
        "ledger",
        help="Manage the persistent edit-resilient multi-agent review ledger (.paperrigor/review_ledger.json).",
    )
    p_led.set_defaults(func=_cmd_ledger, ledger_command=None)
    led_sub = p_led.add_subparsers(dest="ledger_command")

    p_l_sync = led_sub.add_parser("sync", help="Run deterministic manuscript audit and sync findings into review_ledger.json.")
    p_l_sync.add_argument("manuscript", help="Path to .docx, .tex, or .md manuscript.")
    p_l_sync.add_argument("--ledger", default=DEFAULT_LEDGER_REL, help=f"Path to review ledger (default: {DEFAULT_LEDGER_REL}).")
    p_l_sync.add_argument("--bib", help="Optional .bib file.")
    p_l_sync.add_argument("--claim-graph", help="Optional claim_graph.json.")
    p_l_sync.add_argument("--data-claims", help="Optional data_claims.csv.")
    p_l_sync.add_argument("--recman-bridge", help="Optional recman evidence_bridge.csv.")
    p_l_sync.add_argument("--profile", choices=sorted(PROFILES), default="general")
    p_l_sync.add_argument("--rev", default="", help="Optional revision label (e.g., v2).")
    p_l_sync.add_argument("-o", "--output", help="Write sync JSON summary to file.")
    p_l_sync.set_defaults(func=_cmd_ledger)

    p_l_st = led_sub.add_parser("status", help="Show summary counts and severity status of a review ledger.")
    p_l_st.add_argument("--ledger", default=DEFAULT_LEDGER_REL, help=f"Path to review ledger (default: {DEFAULT_LEDGER_REL}).")
    p_l_st.add_argument("--format", choices=("text", "json"), default="text")
    p_l_st.add_argument("-o", "--output", help="Write status to file.")
    p_l_st.set_defaults(func=_cmd_ledger)

    p_l_adj = led_sub.add_parser("adjudicate", help="Record a human adjudication decision (waived, resolved, or open) on a finding.")
    p_l_adj.add_argument("finding_id", help="Target finding_id in the review ledger.")
    p_l_adj.add_argument("decision", choices=("waived", "resolved", "open"), help="Adjudication decision.")
    p_l_adj.add_argument("--ledger", default=DEFAULT_LEDGER_REL, help=f"Path to review ledger (default: {DEFAULT_LEDGER_REL}).")
    p_l_adj.add_argument("--actor", default="researcher", help="Human actor name (default: researcher).")
    p_l_adj.add_argument("--rationale", default="", help="Required rationale when waiving a finding.")
    p_l_adj.add_argument("--note", default="", help="Optional reviewer note.")
    p_l_adj.add_argument("--promote-severity", choices=("", "P0", "P1", "P2"), default="", help="Optional severity promotion for an accepted agent finding.")
    p_l_adj.add_argument("-o", "--output", help="Write adjudication result JSON to file.")
    p_l_adj.set_defaults(func=_cmd_ledger)

    p_l_ho = led_sub.add_parser("handoff", help="Export a role-partitioned multi-agent handoff packet with untrusted-data framing.")
    p_l_ho.add_argument("--ledger", default=DEFAULT_LEDGER_REL, help=f"Path to review ledger (default: {DEFAULT_LEDGER_REL}).")
    p_l_ho.add_argument("--role", default="all", help="Role filter (all, stats_agent, citation_agent, revision_agent, logic_agent).")
    p_l_ho.add_argument("--include-resolved", action="store_true", help="Include resolved/waived findings in the packet.")
    p_l_ho.add_argument("-o", "--output", help="Write handoff JSON to file.")
    p_l_ho.set_defaults(func=_cmd_ledger)

    p_l_sub = led_sub.add_parser("submit-agent", help="Ingest external agent findings through the strict Tier 1-3 quote gate and P0 isolation.")
    p_l_sub.add_argument("findings_json", help="Path to JSON file containing agent findings list.")
    p_l_sub.add_argument("--manuscript", required=True, help="Path to manuscript against which quotes are verified.")
    p_l_sub.add_argument("--ledger", default=DEFAULT_LEDGER_REL, help=f"Path to review ledger (default: {DEFAULT_LEDGER_REL}).")
    p_l_sub.add_argument("--bib", help="Optional .bib file to verify agent-cited keys.")
    p_l_sub.add_argument("--claim-graph", help="Optional claim_graph.json to verify referenced claim IDs.")
    p_l_sub.add_argument("-o", "--output", help="Write ingestion result JSON to file.")
    p_l_sub.set_defaults(func=_cmd_ledger)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except (ValueError, FileNotFoundError, IsADirectoryError, PermissionError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

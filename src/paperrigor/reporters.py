"""Output reporters: Terminal text, Markdown, Standalone HTML, JSON, and SARIF 2.1.0."""

from __future__ import annotations

import html
import json
from typing import Any

from .models import AuditReport, Severity


def _coverage_notice_lines(report: AuditReport) -> list[str]:
    """Build honest coverage lines so unverified areas are never mistaken for a full PASS."""
    cov = report.metrics.get("verification_coverage")
    if not isinstance(cov, dict):
        return []
    out: list[str] = []
    unchecked = cov.get("unchecked_areas") or []
    abstained = int(cov.get("abstained_checks", 0) or 0)
    missing_doi = int(cov.get("missing_doi_blind_spot", 0) or 0)
    unver_net = int(cov.get("unverified_network", 0) or 0)
    if unchecked:
        out.append("Unchecked areas (not verified in this run):")
        for item in unchecked:
            out.append(f"  - {item}")
    if abstained > 0:
        out.append(f"Abstained checks (manual review needed): {abstained}")
    if missing_doi > 0 or unver_net > 0:
        out.append(
            f"Online DOI coverage note: {cov.get('note', f'missing_doi={missing_doi}, unreachable={unver_net}')}"
        )
    return out


def render_text(report: AuditReport) -> str:
    c = report.counts
    focus_mode = report.metrics.get("focus_mode")
    folded_cnt = int(report.metrics.get("folded_surface_count", 0) or 0)
    focus_tag = f" | Focus: {focus_mode}" if focus_mode else ""
    lines = [
        f"PaperRigor v{report.version} | Target: {report.target} | Profile: {report.profile}{focus_tag}",
        f"Readiness Score: {report.score}/100  (P0: {c['P0']} | P1: {c['P1']} | P2: {c['P2']} | Total: {len(report.findings)})",
    ]
    if focus_mode == "ai_risks" and folded_cnt > 0:
        lines.append(
            f"Surface lint folded under --focus ai_risks: {folded_cnt} item(s) (pass --focus all to inspect)."
        )
    lines.append("-" * 78)

    cov_lines = _coverage_notice_lines(report)
    if not report.findings:
        if cov_lines:
            lines.append(
                "NO ISSUES DETECTED IN CHECKED SCOPE (PARTIAL COVERAGE — unverified areas remain; not a full verification pass)."
            )
            lines.extend(cov_lines)
        else:
            lines.append("PASS: No issues detected under the active profile.")
        return "\n".join(lines) + "\n"

    for f in report.sorted_findings():
        loc = f"{f.file}:{f.line}" if f.line else f.file
        lines.append(f"[{f.severity.value}] {f.rule_id} ({f.category}) @ {loc}")
        lines.append(f"  Issue:      {f.message}")
        if f.excerpt:
            lines.append(f"  Excerpt:    {f.excerpt}")
        if f.suggestion:
            lines.append(f"  Suggestion: {f.suggestion}")
        if f.reference:
            lines.append(f"  Reference:  {f.reference}")
        lines.append("")
    if cov_lines:
        lines.append("-" * 78)
        lines.extend(cov_lines)
        lines.append("")
    return "\n".join(lines)


def _md_cell(text: Any) -> str:
    return (
        str(text)
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("|", "\\|")
    )


_RFC3986_UNRESERVED = frozenset(
    b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)


def _encode_sarif_uri(raw_path: str) -> str:
    """Percent-encode a file path into an RFC 3986 URI reference without importing urllib."""
    normalized = raw_path.replace("\\", "/")
    prefix = ""
    rest = normalized
    if len(normalized) >= 3 and normalized[0].isalpha() and normalized[1] == ":" and normalized[2] == "/":
        prefix = f"file:///{normalized[0]}:/"
        rest = normalized[3:]

    def _encode_segment(seg: str) -> str:
        out: list[str] = []
        for b in seg.encode("utf-8"):
            if b in _RFC3986_UNRESERVED:
                out.append(chr(b))
            else:
                out.append(f"%{b:02X}")
        return "".join(out)

    encoded = "/".join(_encode_segment(part) for part in rest.split("/"))
    return prefix + encoded


def render_markdown(report: AuditReport) -> str:
    c = report.counts
    lines = [
        f"# PaperRigor Audit Report — `{report.target}`",
        "",
        f"- **Profile**: `{report.profile}`",
        f"- **Readiness Score**: **{report.score}/100**",
        f"- **Findings**: **{len(report.findings)}** (`P0`: {c['P0']}, `P1`: {c['P1']}, `P2`: {c['P2']})",
        "",
    ]
    cov_lines = _coverage_notice_lines(report)
    if report.metrics:
        lines.append("## Scan Metrics")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("| :--- | :--- |")
        for k, v in report.metrics.items():
            if v is not None and k != "folded_surface_findings":
                lines.append(f"| `{_md_cell(k)}` | {_md_cell(v)} |")
        lines.append("")

    if cov_lines:
        lines.append("## Verification Coverage (Unverified != Passed)")
        lines.append("")
        for cl in cov_lines:
            lines.append(cl if cl.startswith("  -") else f"- {cl}")
        lines.append("")

    lines.append("## Findings")
    lines.append("")
    if not report.findings:
        if cov_lines:
            lines.append(
                "No issues detected in checked scope (**partial coverage** — review unchecked areas above before submission)."
            )
        else:
            lines.append("No issues detected under the active profile.")
        return "\n".join(lines) + "\n"

    lines.append("| Severity | Rule | Location | Message | Suggested Action |")
    lines.append("| :---: | :---: | :--- | :--- | :--- |")
    for f in report.sorted_findings():
        loc_raw = f"{f.file}:{f.line}" if f.line else f.file
        loc = f"`{_md_cell(loc_raw)}`"
        msg = _md_cell(f.message)
        sug = _md_cell(f.suggestion)
        lines.append(f"| **{f.severity.value}** | `{f.rule_id}` | {loc} | {msg} | {sug} |")
    lines.append("")
    return "\n".join(lines)


def render_json(report: AuditReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n"


def render_sarif(report: AuditReport, *, ledger: dict[str, Any] | None = None) -> str:
    """Emit SARIF 2.1.0 JSON with partialFingerprints, snippets, suppressions, and coverage metadata."""
    waived_by_fp: dict[str, str] = {}
    if ledger is not None:
        for entry in ledger.get("entries") or []:
            if entry.get("status") == "waived" and entry.get("fingerprint"):
                adjs = entry.get("adjudications") or []
                rationale = adjs[-1].get("rationale", "Waived in PaperRigor review ledger") if adjs else "Waived"
                waived_by_fp[str(entry["fingerprint"])] = str(rationale)

    rules_map: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    for f in report.sorted_findings():
        if f.rule_id not in rules_map:
            rules_map[f.rule_id] = {
                "id": f.rule_id,
                "name": f.rule_id,
                "shortDescription": {"text": f.category},
                "help": {"text": f.suggestion or f.message},
            }
        artifact_uri = _encode_sarif_uri(f.file or report.target)
        region: dict[str, Any] = {"startLine": max(1, f.line)}
        snippet_txt = (f.anchor.get("exact") if isinstance(f.anchor, dict) else "") or f.excerpt
        if snippet_txt:
            region["snippet"] = {"text": str(snippet_txt)[:240]}

        # Isolate AI-agent findings to SARIF "note" so deterministic CI gates cannot be polluted
        eff_level = "note" if f.origin == "agent" else f.severity.sarif_level
        item: dict[str, Any] = {
            "ruleId": f.rule_id,
            "level": eff_level,
            "message": {"text": f"{f.message} {f.suggestion}".strip()},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": artifact_uri},
                        "region": region,
                    }
                }
            ],
        }
        if f.fingerprint:
            item["partialFingerprints"] = {"paperrigor/v1": f.fingerprint}
            if f.fingerprint in waived_by_fp:
                item["suppressions"] = [
                    {
                        "kind": "inSource",
                        "status": "accepted",
                        "justification": waived_by_fp[f.fingerprint],
                    }
                ]
        props: dict[str, Any] = {"origin": f.origin or "deterministic"}
        if isinstance(f.anchor, dict):
            props["anchor"] = f.anchor
        item["properties"] = props
        results.append(item)

    run_obj: dict[str, Any] = {
        "tool": {
            "driver": {
                "name": report.tool,
                "version": report.version,
                "informationUri": "https://github.com/Kralie/PaperRigor",
                "rules": list(rules_map.values()),
            }
        },
        "results": results,
    }
    cov = report.metrics.get("verification_coverage")
    if isinstance(cov, dict):
        run_obj["invocations"] = [
            {
                "executionSuccessful": True,
                "properties": {"verification_coverage": cov},
            }
        ]

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [run_obj],
    }
    return json.dumps(sarif, ensure_ascii=False, indent=2) + "\n"


def render_html(report: AuditReport) -> str:
    """Emit a self-contained offline interactive HTML report with severity filters."""
    c = report.counts
    score = report.score
    score_color = "#15803d" if score >= 85 else ("#b45309" if score >= 60 else "#b91c1c")

    rows_html: list[str] = []
    for f in report.sorted_findings():
        sev = f.severity.value
        loc = f"{f.file}:{f.line}" if f.line else f.file
        exc_block = f'<div class="excerpt">{html.escape(f.excerpt)}</div>' if f.excerpt else ""
        ref_block = f'<div class="ref">Basis: {html.escape(f.reference)}</div>' if f.reference else ""
        rows_html.append(
            f'<tr data-sev="{sev}">'
            f'<td><span class="badge badge-{sev}">{sev}</span></td>'
            f'<td><code>{html.escape(f.rule_id)}</code><div class="cat">{html.escape(f.category)}</div></td>'
            f'<td><code>{html.escape(loc)}</code></td>'
            f'<td><div class="msg">{html.escape(f.message)}</div>{exc_block}{ref_block}</td>'
            f'<td class="sug">{html.escape(f.suggestion)}</td>'
            f"</tr>"
        )

    table_body = "\n".join(rows_html) if rows_html else '<tr><td colspan="5" class="empty">No issues detected under the active profile.</td></tr>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>PaperRigor Report — {html.escape(report.target)}</title>
<style>
  :root {{ --bg:#f8fafc; --card:#ffffff; --text:#0f172a; --muted:#475569; --border:#e2e8f0; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }}
  .wrap {{ max-width:1160px; margin:0 auto; padding:28px 20px; }}
  .header {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px 24px; display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:16px; }}
  h1 {{ margin:0; font-size:22px; }}
  .meta {{ color:var(--muted); font-size:14px; margin-top:4px; }}
  .score {{ font-size:32px; font-weight:700; color:{score_color}; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin:16px 0; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px 16px; }}
  .card .k {{ font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }}
  .card .v {{ font-size:24px; font-weight:700; margin-top:4px; }}
  .filters {{ display:flex; gap:8px; margin:16px 0 12px; flex-wrap:wrap; }}
  .btn {{ border:1px solid var(--border); background:var(--card); padding:6px 12px; border-radius:8px; cursor:pointer; font-size:13px; font-weight:600; }}
  .btn.active {{ background:#0f172a; color:#fff; border-color:#0f172a; }}
  table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--border); border-radius:12px; overflow:hidden; font-size:14px; }}
  th, td {{ padding:11px 12px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }}
  th {{ background:#f1f5f9; font-size:12px; text-transform:uppercase; color:var(--muted); }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-weight:700; font-size:12px; }}
  .badge-P0 {{ background:#fee2e2; color:#991b1b; }}
  .badge-P1 {{ background:#fef3c7; color:#92400e; }}
  .badge-P2 {{ background:#e0f2fe; color:#075985; }}
  .cat {{ font-size:12px; color:var(--muted); margin-top:2px; }}
  .excerpt {{ margin-top:6px; font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12px; background:#f8fafc; border-left:3px solid #cbd5e1; padding:4px 8px; color:#334155; }}
  .ref {{ margin-top:4px; font-size:12px; color:#64748b; }}
  .sug {{ color:#1e293b; }}
  .empty {{ text-align:center; padding:28px; color:#15803d; font-weight:600; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div>
      <h1>PaperRigor Audit Report</h1>
      <div class="meta">Target: <code>{html.escape(report.target)}</code> &middot; Profile: <code>{html.escape(report.profile)}</code> &middot; v{html.escape(report.version)}</div>
    </div>
    <div style="text-align:right">
      <div class="score">{score}/100</div>
      <div class="meta">Readiness Score</div>
    </div>
  </div>
  <div class="cards">
    <div class="card"><div class="k">Total Findings</div><div class="v">{len(report.findings)}</div></div>
    <div class="card"><div class="k">P0 Blocking</div><div class="v" style="color:#b91c1c">{c['P0']}</div></div>
    <div class="card"><div class="k">P1 Major</div><div class="v" style="color:#b45309">{c['P1']}</div></div>
    <div class="card"><div class="k">P2 Advisory</div><div class="v" style="color:#0369a1">{c['P2']}</div></div>
  </div>
  <div class="filters">
    <button class="btn active" onclick="filterSev('ALL', this)">All ({len(report.findings)})</button>
    <button class="btn" onclick="filterSev('P0', this)">P0 ({c['P0']})</button>
    <button class="btn" onclick="filterSev('P1', this)">P1 ({c['P1']})</button>
    <button class="btn" onclick="filterSev('P2', this)">P2 ({c['P2']})</button>
  </div>
  <table>
    <thead>
      <tr><th>Severity</th><th>Rule</th><th>Location</th><th>Diagnostic</th><th>Recommended Action</th></tr>
    </thead>
    <tbody>
      {table_body}
    </tbody>
  </table>
</div>
<script>
function filterSev(sev, el) {{
  document.querySelectorAll('.btn').forEach(b => b.classList.remove('active'));
  el.classList.add('active');
  document.querySelectorAll('tbody tr[data-sev]').forEach(tr => {{
    tr.style.display = (sev === 'ALL' || tr.dataset.sev === sev) ? '' : 'none';
  }});
}}
</script>
</body>
</html>
"""


def render_report(report: AuditReport, fmt: str = "text") -> str:
    key = fmt.strip().lower()
    if key == "text":
        return render_text(report)
    if key in ("md", "markdown"):
        return render_markdown(report)
    if key == "html":
        return render_html(report)
    if key == "json":
        return render_json(report)
    if key == "sarif":
        return render_sarif(report)
    raise ValueError(f"Unsupported report format '{fmt}'. Choose from: text, markdown/md, html, json, sarif.")

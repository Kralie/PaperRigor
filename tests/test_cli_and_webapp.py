"""End-to-end tests for the PaperRigor CLI and offline local browser workbench HTTP server."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from paperrigor.cli import main
from paperrigor.webapp import MAX_BODY_BYTES, create_server, handle_api_request

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_cli_exit_codes_and_formats(tmp_path: Path) -> None:
    en_dir = EXAMPLES / "en_thermal_sensor"
    # Clean manuscript passes with exit code 0
    rc_clean = main([
        "check",
        str(en_dir / "manuscript_clean.tex"),
        "--bib", str(en_dir / "references_clean.bib"),
        "--ledger", str(en_dir / "evidence_ledger_clean.csv"),
        "--fail-on", "P0",
    ])
    assert rc_clean == 0

    # Draft manuscript fails P0 gate with exit code 1 and writes SARIF output
    sarif_out = tmp_path / "report.sarif.json"
    rc_draft = main([
        "check",
        str(en_dir / "manuscript_draft.tex"),
        "--bib", str(en_dir / "references.bib"),
        "--format", "sarif",
        "-o", str(sarif_out),
        "--fail-on", "P0",
    ])
    assert rc_draft == 1
    sarif = json.loads(sarif_out.read_text(encoding="utf-8"))
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"][0]["results"]) > 0

    # Missing file returns exit code 2
    assert main(["check", str(tmp_path / "nonexistent.tex")]) == 2

    # Utility subcommands return 0
    assert main(["profiles"]) == 0
    assert main(["rules", "--category", "BIB"]) == 0

    # BibTeX fix writes clean file
    fixed_bib = tmp_path / "fixed.bib"
    assert main(["bib", str(en_dir / "references.bib"), "--fix", "--strip-internal-notes", "-o", str(fixed_bib)]) == 0
    fixed_txt = fixed_bib.read_text(encoding="utf-8")
    assert "{MEMS}" in fixed_txt and "104--112" in fixed_txt and "TODO" not in fixed_txt

    # Evidence --init & checklist & init
    ledger_init = tmp_path / "new_ledger.csv"
    assert main(["evidence", "--init", str(ledger_init)]) == 0
    assert main(["evidence", str(ledger_init)]) == 0

    chk_out = tmp_path / "checklist.md"
    assert main(["checklist", "--profile", "optica", "--lang", "zh", "-o", str(chk_out)]) == 0
    assert "CK-01" in chk_out.read_text(encoding="utf-8")

    # Rebuttal scaffold & check
    scaf_out = tmp_path / "response_template.md"
    assert main(["rebuttal", "scaffold", str(en_dir / "reviewer_comments.txt"), "-o", str(scaf_out)]) == 0
    assert "### R1.1" in scaf_out.read_text(encoding="utf-8")
    assert main([
        "rebuttal", "check",
        str(en_dir / "rebuttal_clean.md"),
        "--comments", str(en_dir / "reviewer_comments.txt"),
        "--manuscript", str(en_dir / "manuscript_clean.tex"),
    ]) == 0


def test_webapp_api_handlers() -> None:
    code, meta = handle_api_request("/api/meta", {})
    assert code == 200 and len(meta["profiles"]) == 7 and len(meta["phrasebank"]) >= 6

    code, err = handle_api_request("/api/audit", {"manuscript": "   "})
    assert code == 400 and "error" in err

    code, audit = handle_api_request("/api/audit", {
        "manuscript": meta["demos"]["latex"],
        "bib": meta["demos"]["bib"],
        "ledger": meta["demos"]["ledger"],
        "profile": "optica",
    })
    assert code == 200
    assert audit["report"]["summary"]["P0"] >= 1
    assert "sarif" in audit["exports"]

    code, bib = handle_api_request("/api/bib", {"bib": meta["demos"]["bib"], "strip_internal_notes": True})
    assert code == 200 and "{MEMS}" in bib["fixed_bib"]

    code, scaf = handle_api_request("/api/rebuttal/scaffold", {"comments": meta["demos"]["comments"], "lang": "en"})
    assert code == 200 and scaf["comment_count"] == 3

    code, unknown = handle_api_request("/api/does-not-exist", {})
    assert code == 404 and "error" in unknown


def test_webapp_live_http_loopback_and_security_headers() -> None:
    server = create_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # GET / returns HTML with security headers
        with urllib.request.urlopen(base + "/", timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers.get("X-Content-Type-Options") == "nosniff"
            assert "default-src 'none'" in (resp.headers.get("Content-Security-Policy") or "")
            body = resp.read().decode("utf-8")
            assert "PaperRigor" in body

        # GET /api/health
        with urllib.request.urlopen(base + "/api/health", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "ok"

        # POST /api/audit
        req = urllib.request.Request(
            base + "/api/audit",
            data=json.dumps({"manuscript": "# Abstract\nA novel revolutionary sensor [1].\n", "profile": "optica"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["report"]["summary"]["total"] >= 1

        # Oversized payload rejected with 413
        oversized = urllib.request.Request(
            base + "/api/audit",
            data=b"x" * 16,
            headers={"Content-Type": "application/json", "Content-Length": str(MAX_BODY_BYTES + 10)},
            method="POST",
        )
        try:
            urllib.request.urlopen(oversized, timeout=5)
            assert False, "Expected HTTP 413 for oversized Content-Length"
        except urllib.error.HTTPError as exc:
            assert exc.code == 413
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

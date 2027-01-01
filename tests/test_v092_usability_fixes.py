"""v0.9.2 usability regression tests:
1. Narrow-viewport (320px/390px) responsive layout & JS handler integrity.
2. Conservative BibTeX-free same-paper binding with zero evidence loss and
   explicit user choices when uncertain (never force-merging competing papers).
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path

from paperrigor.bibtex import parse_bibtex_text
from paperrigor.cli import main as cli_main
from paperrigor.mcp_server import MCP_TOOLS, handle_mcp_request
from paperrigor.pdf_extract import extract_pdf_bytes, extract_pdf_reading_cards
from paperrigor.reading import ReadingCard, parse_zotero_or_obsidian_notes
from paperrigor.synthesis import synthesize_reading_cards
from paperrigor.webapp import WORKBENCH_HTML, create_server, handle_api_request

DEMO_DIR = Path(__file__).resolve().parents[1] / "examples" / "grad_workflow_demo"


def _load_demo_cards_no_bib() -> list[ReadingCard]:
    cards: list[ReadingCard] = []
    for pdf_name in ("chen2024_hydrogel.pdf", "patel2025_sensor.pdf"):
        pdf_path = DEMO_DIR / "papers" / pdf_name
        pdf_doc = extract_pdf_bytes(pdf_path.read_bytes(), source_name=pdf_name)
        cards.extend(extract_pdf_reading_cards(pdf_doc))
    for md_name in ("chen2024_notes.md", "patel2025_notes.md"):
        md_path = DEMO_DIR / "zotero_notes" / md_name
        cards.extend(parse_zotero_or_obsidian_notes(md_path.read_text(encoding="utf-8"), source_file=md_name))
    return cards


# ---------------------------------------------------------------------------
# Issue 2: Conservative BibTeX-Free Same-Paper Binding & Zero Evidence Loss
# ---------------------------------------------------------------------------


def test_demo_two_pdfs_and_two_zotero_notes_without_bib_bind_to_two_papers_preserving_all_evidence():
    cards = _load_demo_cards_no_bib()
    syn_no_bib = synthesize_reading_cards(cards, bib_entries=None, lang="en")

    bib_entries = parse_bibtex_text((DEMO_DIR / "references.bib").read_text(encoding="utf-8"))
    syn_with_bib = synthesize_reading_cards(cards, bib_entries=bib_entries, lang="en")

    # Without BibTeX, the 2 PDFs + 2 matching Zotero notes must bind cleanly into 2 papers
    assert syn_no_bib["summary"]["paper_count"] == 2
    assert syn_with_bib["summary"]["paper_count"] == 2
    assert sorted(p["citekey"] for p in syn_no_bib["papers"]) == ["chen2024", "patel2025"]
    assert syn_no_bib["summary"]["card_count"] == len(syn_no_bib["matrix_rows"])
    assert syn_no_bib["summary"]["card_count"] == syn_with_bib["summary"]["card_count"]
    assert syn_no_bib["summary"]["auto_linked_count"] == 2
    assert syn_no_bib["summary"]["ambiguous_link_count"] == 0
    assert syn_no_bib["summary"]["merged_duplicate_quotes"] >= 2

    # Transparent auto-link audit trail
    linked_pairs = {(a["from_key"], a["to_key"]) for a in syn_no_bib["paper_linking"]["auto_linked"]}
    assert linked_pairs == {("chen2024_hydrogel", "chen2024"), ("patel2025_sensor", "patel2025")}
    assert "Auto-linked matching files" in syn_no_bib["outline_markdown"]

    # Zero evidence loss: Zotero links, YAML conditions, Key limit/Note caveats, PDF pages, provenance
    papers_by_key = {p["citekey"]: p for p in syn_no_bib["papers"]}
    assert set(papers_by_key["chen2024"]["source_files"]) == {"chen2024_hydrogel.pdf", "chen2024_notes.md"}
    assert set(papers_by_key["patel2025"]["source_files"]) == {"patel2025_sensor.pdf", "patel2025_notes.md"}

    all_zotero_links = {r["zotero_link"] for r in syn_no_bib["matrix_rows"] if r["zotero_link"]}
    assert "zotero://open-pdf/library/items/CHEN24?page=1" in all_zotero_links
    assert "zotero://open-pdf/library/items/PATEL25?page=1" in all_zotero_links

    chen_caveats = " | ".join(r["caveats"] for r in syn_no_bib["matrix_rows"] if r["citekey"] == "chen2024")
    patel_caveats = " | ".join(r["caveats"] for r in syn_no_bib["matrix_rows"] if r["citekey"] == "patel2025")
    assert "Dry nitrogen at 25 +/- 1 C" in chen_caveats
    assert "tested only in dry nitrogen at room temperature" in chen_caveats
    assert "65% RH humid air" in patel_caveats
    assert "rapid condensation above 85% RH" in patel_caveats

    chen_pages = {r["page"] for r in syn_no_bib["matrix_rows"] if r["citekey"] == "chen2024"}
    assert any("1" in p for p in chen_pages)
    assert any("2" in p for p in chen_pages)

    # Merged duplicate rows must preserve multi-file provenance
    merged_rows = [r for r in syn_no_bib["matrix_rows"] if len(r.get("source_files", [])) > 1]
    assert len(merged_rows) >= 2


def test_competing_pdfs_only_corroborated_auto_links_and_uncorroborated_surfaces_choice():
    cards = [
        ReadingCard(
            citekey="chen2024",
            title="Stretchable hydrogel electrolyte sensor under dry nitrogen",
            quote="Our stretchable hydrogel sensor retained 94% sensitivity across 500 cycles in dry nitrogen.",
            page="p. 1",
            epistemic_level="L3",
            source_file="chen2024_notes.md",
            zotero_link="zotero://open-pdf/library/items/CHEN24?page=1",
        ),
        ReadingCard(
            citekey="chen2024_hydrogel",
            title="Stretchable hydrogel electrolyte sensor under dry nitrogen",
            quote="Our stretchable hydrogel sensor retained 94% sensitivity across 500 cycles in dry nitrogen.",
            page="p. 1",
            epistemic_level="L2",
            source_file="chen2024_hydrogel.pdf",
        ),
        ReadingCard(
            citekey="chen2024_optical",
            title="",
            quote="Optical cavity quality factor exceeded 10^5 at 1550 nm across n = 6 silicon waveguides.",
            page="p. 3",
            epistemic_level="L2",
            source_file="chen2024_optical.pdf",
        ),
    ]
    syn = synthesize_reading_cards(cards, lang="en")
    assert syn["summary"]["paper_count"] == 2
    assert sorted(p["citekey"] for p in syn["papers"]) == ["chen2024", "chen2024_optical"]
    assert [(a["from_key"], a["to_key"]) for a in syn["paper_linking"]["auto_linked"]] == [
        ("chen2024_hydrogel", "chen2024")
    ]
    amb = syn["paper_linking"]["ambiguous_candidates"]
    assert len(amb) == 1
    assert amb[0]["source_key"] == "chen2024_optical"
    assert amb[0]["candidate_keys"] == ["chen2024"]
    assert "competing_candidates" in amb[0]["signals"]
    assert amb[0]["choices"] == ["link_to:chen2024", "keep_separate"]


def test_two_uncorroborated_competing_prefix_pdfs_neither_auto_links():
    cards = [
        ReadingCard(
            citekey="chen2024",
            title="",
            quote="Summary note on experimental calibration protocol recorded during lab meeting.",
            source_file="chen2024_notes.md",
        ),
        ReadingCard(
            citekey="chen2024_part1",
            title="",
            quote="Measured impedance drift remained below 2.1% during 48 hours of continuous operation.",
            source_file="chen2024_part1.pdf",
        ),
        ReadingCard(
            citekey="chen2024_part2",
            title="",
            quote="Thermal annealing at 400 C lowered contact resistance by 31% across all eight dies.",
            source_file="chen2024_part2.pdf",
        ),
    ]
    syn = synthesize_reading_cards(cards, lang="en")
    assert syn["summary"]["paper_count"] == 3
    assert syn["summary"]["auto_linked_count"] == 0
    amb_keys = {a["source_key"] for a in syn["paper_linking"]["ambiguous_candidates"]}
    assert amb_keys == {"chen2024_part1", "chen2024_part2"}
    for item in syn["paper_linking"]["ambiguous_candidates"]:
        assert "competing_candidates" in item["signals"]
        assert "link_to:chen2024" in item["choices"]
        assert "keep_separate" in item["choices"]


def test_prefix_collision_with_contradicting_titles_never_force_merges():
    cards = [
        ReadingCard(
            citekey="chen2024",
            title="Stretchable hydrogel electrolyte sensor under dry nitrogen",
            quote="Hydrogel capacitance remained stable across 500 mechanical strain cycles in dry air.",
            source_file="chen2024_notes.md",
        ),
        ReadingCard(
            citekey="chen2024_quantum",
            title="Quantum photonics entanglement cavities in cryogenic silicon resonators",
            quote="Entangled photon pair generation reached 1.4 MHz at 4 Kelvin inside silicon cavities.",
            source_file="chen2024_quantum.pdf",
        ),
    ]
    syn = synthesize_reading_cards(cards, lang="en")
    assert syn["summary"]["paper_count"] == 2
    assert syn["summary"]["auto_linked_count"] == 0
    amb = syn["paper_linking"]["ambiguous_candidates"]
    assert len(amb) == 1
    assert amb[0]["source_key"] == "chen2024_quantum"
    assert "title_mismatch" in amb[0]["signals"]
    assert amb[0]["reason"] and amb[0]["reason_zh"]
    assert "titles do not match" in syn["outline_markdown"]


def test_distinct_canonical_author_year_or_suffix_keys_never_merge_even_with_shared_quote():
    shared = (
        "Baseline drift was reduced by 38% across twelve replicate microfluidic chips "
        "measured under 60% relative humidity at 25 C."
    )
    # Different authors/years
    syn_diff = synthesize_reading_cards(
        [
            ReadingCard(citekey="smith2021", quote=shared, source_file="smith2021.pdf"),
            ReadingCard(citekey="patel2025", quote=shared, source_file="patel2025_notes.md"),
        ]
    )
    assert syn_diff["summary"]["paper_count"] == 2
    assert syn_diff["paper_linking"]["auto_linked"] == []
    assert syn_diff["paper_linking"]["ambiguous_candidates"] == []

    # Same author+year but distinct a/b suffixes (chen2024a vs chen2024b)
    syn_suffix = synthesize_reading_cards(
        [
            ReadingCard(citekey="chen2024a", quote=shared, source_file="chen2024a.pdf"),
            ReadingCard(citekey="chen2024b", quote=shared, source_file="chen2024b.pdf"),
        ]
    )
    assert syn_suffix["summary"]["paper_count"] == 2
    assert syn_suffix["paper_linking"]["auto_linked"] == []
    assert syn_suffix["paper_linking"]["ambiguous_candidates"] == []


def test_generic_stem_links_only_with_verbatim_quote_never_by_generic_prefix():
    shared = (
        "Dual-bridge thermal compensation reduced humidity-induced baseline drift by 38% "
        "across twelve prototype sensor dies."
    )
    syn_quote = synthesize_reading_cards(
        [
            ReadingCard(citekey="download_9821", quote=shared, source_file="download_9821.pdf"),
            ReadingCard(citekey="chen2024", quote=shared, source_file="chen2024_notes.md"),
        ]
    )
    assert syn_quote["summary"]["paper_count"] == 1
    assert syn_quote["papers"][0]["citekey"] == "chen2024"
    assert "verbatim_quote_match" in syn_quote["paper_linking"]["auto_linked"][0]["signals"]

    # Generic stems without shared quote/title must stay separate and quiet
    syn_generic = synthesize_reading_cards(
        [
            ReadingCard(citekey="paper2024", quote="Alpha experiment observed 12 mV output across n = 5.", source_file="paper2024.pdf"),
            ReadingCard(citekey="paper2024_draft", quote="Beta experiment observed 99 kPa modulus across n = 8.", source_file="paper2024_draft.md"),
        ]
    )
    assert syn_generic["summary"]["paper_count"] == 2
    assert syn_generic["paper_linking"]["auto_linked"] == []


def test_unrelated_files_stay_separate_without_spurious_warnings():
    syn = synthesize_reading_cards(
        [
            ReadingCard(
                citekey="alpha_study",
                title="Thermal flow calibration in microchannels",
                quote="Measured flow sensitivity reached 42.5 mV/(m/s) in dry nitrogen.",
                source_file="alpha_study.pdf",
            ),
            ReadingCard(
                citekey="beta_notes",
                title="Single-cell transcriptomics of cortical neurons",
                quote="Cluster 4 showed elevated expression of marker gene GAD1 across 1,200 nuclei.",
                source_file="beta_notes.md",
            ),
        ]
    )
    assert syn["summary"]["paper_count"] == 2
    assert syn["paper_linking"]["auto_linked"] == []
    assert syn["paper_linking"]["ambiguous_candidates"] == []


def test_explicit_user_controls_disable_auto_link_separate_sentinel_and_manual_override():
    cards = _load_demo_cards_no_bib()

    # 1. allow_auto_link=False keeps 4 separate papers and surfaces choices
    syn_off = synthesize_reading_cards(cards, allow_auto_link=False)
    assert syn_off["summary"]["paper_count"] == 4
    assert syn_off["paper_linking"]["auto_link_enabled"] is False
    assert syn_off["paper_linking"]["auto_linked"] == []
    assert len(syn_off["paper_linking"]["ambiguous_candidates"]) == 2

    # 2. __SEPARATE__ pins one file separate while other still auto-links
    syn_pin = synthesize_reading_cards(cards, paper_links={"chen2024_hydrogel": "__SEPARATE__"})
    assert syn_pin["summary"]["paper_count"] == 3
    assert "chen2024_hydrogel" in {p["citekey"] for p in syn_pin["papers"]}
    assert "patel2025_sensor" not in {p["citekey"] for p in syn_pin["papers"]}

    # 3. Explicit manual override links even a title-mismatch pair when researcher confirms
    syn_override = synthesize_reading_cards(
        [
            ReadingCard(
                citekey="chen2024",
                title="Stretchable hydrogel electrolyte sensor under dry nitrogen",
                quote="Hydrogel capacitance remained stable across 500 cycles.",
                source_file="chen2024_notes.md",
            ),
            ReadingCard(
                citekey="chen2024_quantum",
                title="Quantum photonics entanglement cavities in cryogenic silicon resonators",
                quote="Entangled photon pair generation reached 1.4 MHz at 4 Kelvin.",
                source_file="chen2024_quantum.pdf",
            ),
        ],
        paper_links={"chen2024_quantum": "chen2024"},
    )
    assert syn_override["summary"]["paper_count"] == 1
    assert syn_override["summary"]["user_linked_count"] == 1
    assert syn_override["paper_linking"]["user_linked"][0]["to_key"] == "chen2024"


def test_duplicate_quote_merge_is_order_independent_and_preserves_conservative_epistemic_level():
    quote = "Our benchtop sensor showed 18% lower drift across twelve chips in dry nitrogen."
    pdf_card = ReadingCard(
        citekey="chen2024_hydrogel",
        title="",
        quote=quote,
        page="p. 2",
        epistemic_level="L1",
        scope_conditions=["Dry nitrogen 25 C"],
        caveats=["Benchtop fixture"],
        boundary_alerts=["RDG-002"],
        source_file="chen2024_hydrogel.pdf",
    )
    note_card = ReadingCard(
        citekey="chen2024",
        title="Hydrogel strain sensor under dry nitrogen",
        quote=quote,
        page="",
        epistemic_level="L4",
        scope_conditions=["n = 12 chips"],
        caveats=["Humid air not tested"],
        user_note="Check Table 2 units",
        zotero_link="zotero://open-pdf/library/items/CHEN24?page=2",
        source_file="chen2024_notes.md",
    )

    for ordered in ([pdf_card, note_card], [note_card, pdf_card]):
        syn = synthesize_reading_cards(ordered)
        assert syn["summary"]["paper_count"] == 1
        assert syn["summary"]["card_count"] == 1
        row = syn["matrix_rows"][0]
        # Never silently upgrades L4 -> L1 when merging
        assert row["epistemic_level"] == "L4"
        assert row["page"] == "p. 2"
        assert row["zotero_link"] == "zotero://open-pdf/library/items/CHEN24?page=2"
        assert "Dry nitrogen 25 C" in row["caveats"]
        assert "Humid air not tested" in row["caveats"]
        assert "Benchtop fixture" in row["caveats"]
        assert "Check Table 2 units" in row["caveats"]
        assert set(row["source_files"]) == {"chen2024_hydrogel.pdf", "chen2024_notes.md"}


def test_cli_webapp_and_mcp_expose_bibtex_free_linking_and_user_choices():
    # --- 1. CLI read synthesize without --bib ---
    with tempfile.TemporaryDirectory() as tmp:
        out_default = Path(tmp) / "syn_default.json"
        out_off = Path(tmp) / "syn_off.json"
        out_sep = Path(tmp) / "syn_sep.json"
        inputs = [
            str(DEMO_DIR / "papers" / "chen2024_hydrogel.pdf"),
            str(DEMO_DIR / "papers" / "patel2025_sensor.pdf"),
            str(DEMO_DIR / "zotero_notes" / "chen2024_notes.md"),
            str(DEMO_DIR / "zotero_notes" / "patel2025_notes.md"),
        ]
        assert cli_main(["read", "synthesize", *inputs, "--format", "json", "--output", str(out_default)]) == 0
        d_def = json.loads(out_default.read_text(encoding="utf-8"))
        assert d_def["summary"]["paper_count"] == 2
        assert d_def["summary"]["auto_linked_count"] == 2

        assert (
            cli_main(["read", "synthesize", *inputs, "--no-auto-link", "--format", "json", "--output", str(out_off)])
            == 0
        )
        d_off = json.loads(out_off.read_text(encoding="utf-8"))
        assert d_off["summary"]["paper_count"] == 4
        assert len(d_off["paper_linking"]["ambiguous_candidates"]) == 2

        assert (
            cli_main(
                [
                    "read",
                    "synthesize",
                    *inputs,
                    "--link",
                    "chen2024_hydrogel=__SEPARATE__",
                    "--format",
                    "json",
                    "--output",
                    str(out_sep),
                ]
            )
            == 0
        )
        d_sep = json.loads(out_sep.read_text(encoding="utf-8"))
        assert d_sep["summary"]["paper_count"] == 3

    # --- 2. Webapp /api/read/synthesize without bib ---
    items = [
        {
            "kind": "pdf",
            "filename": "chen2024_hydrogel.pdf",
            "content_b64": base64.b64encode((DEMO_DIR / "papers" / "chen2024_hydrogel.pdf").read_bytes()).decode("ascii"),
        },
        {
            "kind": "pdf",
            "filename": "patel2025_sensor.pdf",
            "content_b64": base64.b64encode((DEMO_DIR / "papers" / "patel2025_sensor.pdf").read_bytes()).decode("ascii"),
        },
        {
            "kind": "md",
            "filename": "chen2024_notes.md",
            "text": (DEMO_DIR / "zotero_notes" / "chen2024_notes.md").read_text(encoding="utf-8"),
        },
        {
            "kind": "md",
            "filename": "patel2025_notes.md",
            "text": (DEMO_DIR / "zotero_notes" / "patel2025_notes.md").read_text(encoding="utf-8"),
        },
    ]
    status, body = handle_api_request("/api/read/synthesize", {"items": items, "bib": "", "lang": "zh"})
    assert status == 200
    assert body["summary"]["paper_count"] == 2
    assert body["summary"]["auto_linked_count"] == 2

    status_off, body_off = handle_api_request(
        "/api/read/synthesize",
        {"items": items, "bib": "", "lang": "zh", "allow_auto_link": False},
    )
    assert status_off == 200
    assert body_off["summary"]["paper_count"] == 4
    assert len(body_off["paper_linking"]["ambiguous_candidates"]) == 2

    # --- 3. MCP synthesize_reading_notes (v0.10.0 strictly 24 tools) ---
    assert len(MCP_TOOLS) == 24
    syn_tool = next(t for t in MCP_TOOLS if t["name"] == "synthesize_reading_notes")
    assert "paper_links" in syn_tool["inputSchema"]["properties"]
    assert "allow_auto_link" in syn_tool["inputSchema"]["properties"]

    resp_def = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "synthesize_reading_notes", "arguments": {"notes_paths": inputs}},
        }
    )
    assert resp_def is not None and not resp_def["result"].get("isError")
    mcp_res = json.loads(resp_def["result"]["content"][0]["text"])
    assert mcp_res["summary"]["paper_count"] == 2
    assert mcp_res["summary"]["auto_linked_count"] == 2

    resp_off = handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "synthesize_reading_notes",
                "arguments": {"notes_paths": inputs, "allow_auto_link": False},
            },
        }
    )
    assert resp_off is not None and not resp_off["result"].get("isError")
    mcp_off = json.loads(resp_off["result"]["content"][0]["text"])
    assert mcp_off["summary"]["paper_count"] == 4


# ---------------------------------------------------------------------------
# Issue 1: Narrow-Viewport (320px/390px) Responsive Layout & JS Integrity
# ---------------------------------------------------------------------------


def test_workbench_narrow_viewport_css_guards_and_no_wide_inline_widths():
    # Core anti-overflow CSS rules that prevent 320px/390px horizontal overflow (~528px bug in v0.9.1)
    assert "html, body { max-width: 100%; overflow-x: clip; }" in WORKBENCH_HTML
    assert ".grid-2 > *, .grid-eq > * { min-width: 0; max-width: 100%; }" in WORKBENCH_HTML
    assert "@media (max-width: 960px) { .grid-2, .grid-eq { grid-template-columns: minmax(0, 1fr); } }" in WORKBENCH_HTML
    assert ".table-wrap { width: 100%; max-width: 100%; overflow-x: auto;" in WORKBENCH_HTML
    assert ".kpi-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(105px, 100%), 1fr));" in WORKBENCH_HTML
    assert "@media (max-width: 600px)" in WORKBENCH_HTML

    # .label-row must wrap so long labels + inline buttons never widen narrow screens
    label_row_match = re.search(r"\.label-row\s*\{([^}]+)\}", WORKBENCH_HTML)
    assert label_row_match is not None
    assert "flex-wrap: wrap" in label_row_match.group(1)

    # No inline style="..." should hardcode width or min-width > 300px
    for m in re.finditer(r'style="([^"]+)"', WORKBENCH_HTML):
        style_val = m.group(1)
        for wm in re.finditer(r"(?<![a-z-])(?:min-)?width\s*:\s*(\d+)px", style_val):
            assert int(wm.group(1)) <= 300, f"Wide fixed inline width found: {style_val}"

    # Linking choice banner container and interactive handlers must be present
    assert 'id="syn-link-notes"' in WORKBENCH_HTML
    for fn_name in (
        "setReadItemKey",
        "setReadAutoLink",
        "resetManualPaperLinks",
        "linkAmbiguousChoice",
        "keepAmbiguousChoice",
        "renderReadLinkingBanner",
        "runSynthesize",
    ):
        assert f"function {fn_name}(" in WORKBENCH_HTML

    # Every inline onclick/onchange handler referenced in HTML must be defined in <script>
    script_blocks = re.findall(r"<script[^>]*>(.*?)</script>", WORKBENCH_HTML, flags=re.DOTALL)
    assert len(script_blocks) == 1
    js = script_blocks[0]
    defined_fns = set(re.findall(r"(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", js))
    html_body = WORKBENCH_HTML.split("<script", 1)[0]
    called_handlers = set(re.findall(r'\bon(?:click|change|input)="([A-Za-z_$][A-Za-z0-9_$]*)\(', html_body))
    missing = called_handlers - defined_fns - {"document", "if"}
    assert not missing, f"Undefined inline DOM handlers: {sorted(missing)}"

    # If Node.js is available on the host, also verify via `node --check`
    node_bin = shutil.which("node")
    if node_bin:
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(js)
            js_path = Path(tf.name)
        try:
            proc = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True, check=False)
            assert proc.returncode == 0, f"node --check failed:\n{proc.stderr}"
        finally:
            js_path.unlink(missing_ok=True)


def test_workbench_live_http_serves_v092_responsive_html_and_bibtex_free_synthesis():
    server = create_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "minmax(0, 1fr)" in html
            assert 'id="syn-link-notes"' in html

        payload = json.dumps(
            {
                "items": [
                    {
                        "kind": "pdf",
                        "filename": "chen2024_hydrogel.pdf",
                        "content_b64": base64.b64encode(
                            (DEMO_DIR / "papers" / "chen2024_hydrogel.pdf").read_bytes()
                        ).decode("ascii"),
                    },
                    {
                        "kind": "md",
                        "filename": "chen2024_notes.md",
                        "text": (DEMO_DIR / "zotero_notes" / "chen2024_notes.md").read_text(encoding="utf-8"),
                    },
                ],
                "bib": "",
                "lang": "en",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/read/synthesize",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["summary"]["paper_count"] == 1
            assert data["summary"]["auto_linked_count"] == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

"""v0.9.1 focused bug-fix regression tests:
1. Generated WORKBENCH_HTML inline JS syntax, handler binding, optional `node --check`, and live HTTP 4-step roundtrip.
2. CON-001 total vs. per-group/subgroup sample-size separation (zero FP on normal splits, preserved P0 recall on drift).
3. CLM-002 absolute (pp) vs. relative (%) percentage-change disambiguation (zero FP on explicit transitions/next-section clarifications, preserved P1 recall on ambiguous/conflated claims).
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

import pytest

import paperrigor
from paperrigor.config import PaperRigorConfig
from paperrigor.consistency import audit_manuscript_consistency
from paperrigor.parsers import parse_manuscript
from paperrigor.profiles import get_profile
from paperrigor.rules import audit_manuscript, rule_relative_vs_pp_ambiguity
from paperrigor.webapp import WORKBENCH_HTML, create_server

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = REPO_ROOT / "examples" / "grad_workflow_demo"


# ---------------------------------------------------------------------------
# Strict pure-Python ES2020 JS lexer / delimiter / string-newline validator
# ---------------------------------------------------------------------------

def _validate_js_syntax_strict(js: str) -> list[str]:
    """Validate ES2020 JavaScript script text for lexical/delimiter/string-newline syntax errors.

    Specifically catches bare newlines inside single/double-quoted strings (the exact
    v0.9.0 blocker at script line 434), unterminated strings/templates/comments/regexes,
    and unbalanced (), [], {} brackets across nested template expressions `${...}`.
    """
    errors: list[str] = []
    n = len(js)
    i = 0
    line = 1
    stack: list[tuple[str, int]] = []
    tmpl_brace_depths: list[int] = []
    prev_sig = ""  # last significant char/token for regex-vs-division heuristic
    prev_ident = ""

    regex_preceding_keywords = {
        "return", "case", "throw", "typeof", "void", "delete", "in", "instanceof", "new", "else", "do",
    }

    def _can_start_regex() -> bool:
        if prev_ident in regex_preceding_keywords:
            return True
        return prev_sig in ("", "(", "[", "{", ",", ";", ":", "?", "=", "!", "&", "|", "^", "+", "-", "*", "%", "~", "<", ">", "\n")

    while i < n:
        ch = js[i]
        nxt = js[i + 1] if i + 1 < n else ""

        # Whitespace
        if ch in " \t\f\v":
            i += 1
            continue
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch == "\r":
            i += 1
            continue

        # Line comment //
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and js[i] != "\n":
                i += 1
            continue

        # Block comment /* ... */
        if ch == "/" and nxt == "*":
            start_line = line
            i += 2
            closed = False
            while i + 1 < n:
                if js[i] == "\n":
                    line += 1
                if js[i] == "*" and js[i + 1] == "/":
                    i += 2
                    closed = True
                    break
                i += 1
            if not closed:
                errors.append(f"Line {start_line}: unterminated block comment")
                break
            continue

        # Single or double-quoted string literal (bare newline is ALWAYS a SyntaxError in JS)
        if ch in ("'", '"'):
            quote = ch
            start_line = line
            i += 1
            closed = False
            while i < n:
                c = js[i]
                if c == "\\":
                    if i + 1 < n and js[i + 1] == "\n":
                        line += 1
                    i += 2
                    continue
                if c in ("\n", "\r"):
                    errors.append(f"Line {line}: bare newline inside {quote}-quoted JS string (started line {start_line})")
                    line += 1 if c == "\n" else 0
                    i += 1
                    continue
                if c == quote:
                    closed = True
                    i += 1
                    break
                i += 1
            if not closed:
                errors.append(f"Line {start_line}: unterminated {quote}-quoted JS string")
            prev_sig = quote
            prev_ident = ""
            continue

        # Template literal `...` (newlines allowed; supports nested ${...})
        if ch == "`":
            start_line = line
            i += 1
            closed = False
            while i < n:
                c = js[i]
                if c == "\\":
                    if i + 1 < n and js[i + 1] == "\n":
                        line += 1
                    i += 2
                    continue
                if c == "\n":
                    line += 1
                    i += 1
                    continue
                if c == "$" and i + 1 < n and js[i + 1] == "{":
                    stack.append(("{", line))
                    tmpl_brace_depths.append(len(stack))
                    i += 2
                    closed = True  # will resume template when matching } closes
                    prev_sig = "{"
                    prev_ident = ""
                    break
                if c == "`":
                    closed = True
                    i += 1
                    prev_sig = "`"
                    prev_ident = ""
                    break
                i += 1
            if not closed:
                errors.append(f"Line {start_line}: unterminated template literal")
            continue

        # Regex literal heuristic /pattern/flags
        if ch == "/" and _can_start_regex():
            start_line = line
            i += 1
            in_class = False
            closed = False
            while i < n:
                c = js[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "\n":
                    errors.append(f"Line {start_line}: bare newline inside regex literal")
                    break
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    closed = True
                    i += 1
                    while i < n and js[i].isalpha():
                        i += 1
                    break
                i += 1
            if not closed:
                errors.append(f"Line {start_line}: unterminated regex literal")
            prev_sig = ")"
            prev_ident = ""
            continue

        # Delimiters
        if ch in "([{":
            stack.append((ch, line))
            prev_sig = ch
            prev_ident = ""
            i += 1
            continue
        if ch in ")]}":
            expected = {")": "(", "]": "[", "}": "{"}[ch]
            if not stack or stack[-1][0] != expected:
                errors.append(f"Line {line}: unexpected closing '{ch}'")
                i += 1
                continue
            depth_before = len(stack)
            stack.pop()
            if ch == "}" and tmpl_brace_depths and tmpl_brace_depths[-1] == depth_before:
                tmpl_brace_depths.pop()
                # Resume enclosing template literal
                i += 1
                start_line = line
                closed = False
                while i < n:
                    c = js[i]
                    if c == "\\":
                        if i + 1 < n and js[i + 1] == "\n":
                            line += 1
                        i += 2
                        continue
                    if c == "\n":
                        line += 1
                        i += 1
                        continue
                    if c == "$" and i + 1 < n and js[i + 1] == "{":
                        stack.append(("{", line))
                        tmpl_brace_depths.append(len(stack))
                        i += 2
                        closed = True
                        prev_sig = "{"
                        prev_ident = ""
                        break
                    if c == "`":
                        closed = True
                        i += 1
                        prev_sig = "`"
                        prev_ident = ""
                        break
                    i += 1
                if not closed:
                    errors.append(f"Line {start_line}: unterminated resumed template literal")
                continue
            prev_sig = ch
            prev_ident = ""
            i += 1
            continue

        # Identifiers / keywords
        if ch.isalpha() or ch in ("_", "$"):
            start = i
            while i < n and (js[i].isalnum() or js[i] in ("_", "$")):
                i += 1
            prev_ident = js[start:i]
            prev_sig = "id"
            continue

        # Numbers
        if ch.isdigit():
            while i < n and (js[i].isalnum() or js[i] in (".", "_")):
                i += 1
            prev_sig = "num"
            prev_ident = ""
            continue

        prev_sig = ch
        prev_ident = ""
        i += 1

    for opener, oline in stack:
        errors.append(f"Line {oline}: unclosed '{opener}'")
    return errors


# ---------------------------------------------------------------------------
# 1. Workbench Generated HTML -> Inline JS Syntax, Handler Binding & Live 4-Step API
# ---------------------------------------------------------------------------

def test_workbench_generated_html_js_syntax_and_handlers() -> None:
    """Validate the ACTUAL served HTML <script> block (strict ES2020 + node --check if available + handler binding)."""
    server = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=10) as hresp:
            assert hresp.status == 200
            health = json.loads(hresp.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()

    assert health["version"] == paperrigor.__version__ == "0.10.0"
    assert html == WORKBENCH_HTML

    scripts = re.findall(r"<script(?:\s[^>]*)?>(.*?)</script>", html, flags=re.DOTALL | re.IGNORECASE)
    assert len(scripts) >= 1, "Expected at least one inline <script> block in generated WORKBENCH_HTML"

    full_js = "\n".join(scripts)

    # Pure-Python strict ES2020 lexer/delimiter/bare-newline check (always runs on every platform)
    js_errors = _validate_js_syntax_strict(full_js)
    assert js_errors == [], f"Generated WORKBENCH_HTML inline JS syntax error(s): {js_errors}"

    # Verify our validator genuinely catches the historical v0.9.0 bare-newline bug
    broken_sample = 'function loadDemoDraft() { const s = "# Title\n\n## Abstract"; }'
    assert _validate_js_syntax_strict(broken_sample), "Validator must catch bare newlines in double-quoted JS strings"

    # Real Node.js V8 syntax check whenever `node` is installed on PATH
    node_bin = shutil.which("node")
    if node_bin is not None:
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(full_js)
            js_path = Path(tf.name)
        try:
            proc = subprocess.run(
                [node_bin, "--check", str(js_path)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            assert proc.returncode == 0, f"node --check failed on generated WORKBENCH_HTML:\n{proc.stderr}"
        finally:
            js_path.unlink(missing_ok=True)

    # Verify EVERY inline HTML event handler function exists in the script
    defined_fns = set(re.findall(r"(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", full_js))
    defined_fns |= set(re.findall(r"(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s*)?\(", full_js))

    for required in (
        "switchTab",
        "runSynthesize",
        "loadDemoSynthesize",
        "loadDemoDraft",
        "runDraftCheck",
        "runDiff",
        "runRebuttalScaffold",
        "checkRebuttal",
        "initApp",
    ):
        assert required in defined_fns, f"Expected workbench handler '{required}' to be defined in inline JS"

    html_no_script = re.sub(r"<script.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    js_keywords = {"if", "for", "while", "switch", "return", "typeof"}
    called_handlers: set[str] = set()
    for _attr, expr in re.findall(r'\bon(click|change|input|submit)\s*=\s*"([^"]+)"', html_no_script):
        for fn_name in re.findall(r"(?<![.\w$])([A-Za-z_$][A-Za-z0-9_$]*)\s*\(", expr):
            if fn_name not in js_keywords:
                called_handlers.add(fn_name)
    missing_handlers = sorted(called_handlers - defined_fns)
    assert missing_handlers == [], f"HTML inline handlers reference undefined JS functions: {missing_handlers}"


def test_workbench_live_http_four_step_roundtrip() -> None:
    """Exercise all 4 graduate workflow HTTP API endpoints against the live local server."""
    server = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def _post(path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{base}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            assert r.status == 200
            return json.loads(r.read().decode("utf-8"))

    try:
        # Step 1: Read & Synthesize
        pdf1 = DEMO_DIR / "papers" / "chen2024_hydrogel.pdf"
        note1 = DEMO_DIR / "zotero_notes" / "patel2025_notes.md"
        s1 = _post(
            "/api/read/synthesize",
            {
                "lang": "zh",
                "items": [
                    {"kind": "pdf", "filename": pdf1.name, "content_b64": base64.b64encode(pdf1.read_bytes()).decode("ascii")},
                    {"kind": "md", "filename": note1.name, "text": note1.read_text(encoding="utf-8")},
                ],
            },
        )
        assert s1["paper_count"] == 2
        assert s1["citation_strength_csv"].startswith("citekey,")

        # Step 2: Check My Draft (synthetic clean bilingual draft with total/group split + 50%->60% 10pp/rel 20%)
        clean_draft = (
            "# Synthetic Validation Study\n\n"
            "## Abstract\n"
            "We evaluated a total of n = 30 synthetic samples across two balanced arms. "
            "Accuracy improved by 20% under the proposed protocol.\n\n"
            "## Methods\n"
            "实验总n=30、两组各15（对照组 n = 15，实验组 n = 15）。\n\n"
            "## Results\n"
            "Accuracy rose from 50% → 60%, corresponding to 10pp / 相对20%.\n"
        )
        s2 = _post(
            "/api/audit",
            {
                "manuscript_filename": "synthetic_clean.md",
                "manuscript": clean_draft,
                "format": "markdown",
                "profile": "ai_draft",
                "focus": "ai_risks",
            },
        )
        rule_ids = {f["rule_id"] for f in s2["report"]["findings"]}
        assert "CON-001" not in rule_ids
        assert "CLM-002" not in rule_ids

        # Step 3: Compare Drafts (v1 -> v2)
        v1 = DEMO_DIR / "draft_v1.docx"
        v2 = DEMO_DIR / "draft_v2_revised.docx"
        s3 = _post(
            "/api/diff",
            {
                "old_filename": v1.name,
                "old_docx_b64": base64.b64encode(v1.read_bytes()).decode("ascii"),
                "new_filename": v2.name,
                "new_docx_b64": base64.b64encode(v2.read_bytes()).decode("ascii"),
                "lang": "zh",
            },
        )
        assert "advisor_summary_markdown" in s3 and len(s3["advisor_summary_markdown"]) > 40

        # Step 4: Advisor Comments Scaffold (.docx margin comments)
        s4_scaf = _post(
            "/api/rebuttal/scaffold",
            {
                "comments_filename": v2.name,
                "comments_docx_b64": base64.b64encode(v2.read_bytes()).decode("ascii"),
                "lang": "en",
            },
        )
        assert s4_scaf["comment_count"] >= 3
        assert "R1.1" in s4_scaf["letter"]
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# 2. CON-001 Total vs. Per-Group Sample Size Matrix (FP Elimination + TP Recall)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "case_id,abstract_txt,methods_txt,results_txt,expect_con001",
    [
        # Normal total + per-group splits -> MUST NOT fire CON-001
        ("FP1_zh_total_dunhao_two_groups", "本研究总n=30。", "实验总n=30、两组各15。", "结果见表1。", False),
        ("FP2_zh_total_paren_each_n15", "本研究共纳入30例样本。", "实验总n=30，分为两组（各n=15）。", "两组各15例均完成测试。", False),
        ("FP3_zh_each_group_only_methods", "本研究共纳入 30 例患者。", "两组各 15 例，分别接受常规与干预方案。", "共 30 例完成随访。", False),
        ("FP4_en_two_groups_each", "We evaluated n = 30 synthetic samples.", "Samples were divided into two groups (n = 15 each).", "All 30 samples were analyzed.", False),
        ("FP5_en_coated_bare_equal", "In total, n = 30 devices were tested.", "We prepared coated (n = 15) and bare (n = 15) devices.", "Device responses are summarized below.", False),
        ("FP6_en_apa_N30_n15", "A cohort of N = 30 patients was enrolled.", "Patients were allocated to control (n = 15) and treated (n = 15) arms.", "Outcomes for N = 30 (n = 15 per group) are shown.", False),
        ("FP7_en_30_divided_2x15", "We evaluated 30 patients overall.", "30 patients were divided into two groups of 15 each.", "Outcomes are summarized in Fig. 1.", False),
        ("FP8_en_indexed_n1_n2", "We collected n = 30 specimens.", "Arm sizes were n1 = 15 and n2 = 15.", "All specimens passed QC.", False),
        # Genuine conflicts or ambiguous unqualified drift -> MUST STILL fire CON-001 [P0]
        ("TP1_unqualified_30_vs_15", "We evaluated n = 30 samples.", "We evaluated n = 15 samples.", "Results are shown below.", True),
        ("TP2_total_30_vs_total_28_split_14", "We evaluated n = 30 participants.", "A total of 28 participants were divided into two groups of 14 each.", "Results are shown below.", True),
        ("TP3_total_30_vs_total_28_n_split", "We evaluated n = 30 samples.", "A total of n = 28 samples were divided into two groups of n = 14 each.", "Results are shown below.", True),
        ("TP4_15_vs_18_real_drift", "We tested n = 15 devices.", "We tested n = 18 devices.", "Results are shown below.", True),
        ("TP5_zh_30_vs_24_real_drift", "本研究共纳入30例样本。", "实验共纳入24例样本。", "结果见表1。", True),
        ("TP6_zh_total_30_vs_total_28_split_14", "本研究共纳入30例样本。", "总n=28，分为两组，每组各14例。", "结果见表1。", True),
    ],
)
def test_con001_total_vs_per_group_matrix(
    tmp_path: Path,
    case_id: str,
    abstract_txt: str,
    methods_txt: str,
    results_txt: str,
    expect_con001: bool,
) -> None:
    p = tmp_path / f"{case_id}.md"
    p.write_text(
        f"# Synthetic Study\n\n## Abstract\n{abstract_txt}\n\n## Methods\n{methods_txt}\n\n## Results\n{results_txt}\n",
        encoding="utf-8",
    )
    ms = parse_manuscript(p)
    findings, meta = audit_manuscript_consistency(ms)
    con001 = [f for f in findings if f.rule_id == "CON-001"]
    assert bool(con001) is expect_con001, (
        f"{case_id}: expected CON-001={expect_con001}, got {con001} (meta={meta})"
    )
    if expect_con001:
        assert con001[0].severity.value == "P0"


# ---------------------------------------------------------------------------
# 3. CLM-002 Absolute (pp) vs. Relative (%) Matrix (FP Elimination + TP Recall)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "case_id,body,expect_clm002",
    [
        # Normal explicit transitions / pp / relative / next-section clarification -> MUST NOT fire CLM-002
        ("FP1_arrow_same_line", "## Results\nAccuracy improved from 50% → 60%.\n", False),
        ("FP2_arrow_plus_next_sec_10pp_rel20", "## Abstract\nAccuracy improved by 20% (50% → 60%).\n\n## Results\nThis corresponds to 10pp / 相对20%.\n", False),
        ("FP3_abstract_20pct_next_sec_10pp_rel20", "## Abstract\nAccuracy improved by 20%.\n\n## Results\nAccuracy rose from 50% to 60% (10pp, relative 20%).\n", False),
        ("FP4_zh_abstract_20pct_next_sec_10pp_rel20", "## 摘要\n准确率提升了20%。\n\n## 结果\n准确率由50%提升至60%（10pp/相对20%）。\n", False),
        ("FP5_zh_10pp_before_cn", "## 结果\n准确率提升了10pp变化显著。\n", False),
        ("FP6_target_endpoint_to_60pct", "## Results\nEfficiency increased to 60%.\n", False),
        ("FP7_same_line_10pp", "## Results\nAccuracy improved by 10pp.\n", False),
        ("FP8_same_line_rel20", "## Results\nAccuracy improved by 20% relative.\n", False),
        ("FP9_zh_from_50_to_60", "## 结果\n准确率从50%提升至60%。\n", False),
        # Genuinely ambiguous or conflated claims -> MUST STILL fire CLM-002 [P1]
        ("TP1_bare_15pct_unclarified", "## Results\nAccuracy improved by 15%.\n", True),
        ("TP2_conflate_10pp_as_bare_10pct", "## Abstract\nAccuracy improved by 10%.\n\n## Results\nAccuracy increased from 50% to 60% (10pp, relative 20%).\n", True),
        ("TP3_mismatched_15pct_vs_50_to_60", "## Abstract\nAccuracy improved by 15%.\n\n## Results\nAccuracy rose from 50% to 60% (10pp, relative 20%).\n", True),
        ("TP4_wrong_metric_clarified", "## Abstract\nEfficiency improved by 20%.\n\n## Results\nAccuracy rose from 50% to 60% (10pp, relative 20%).\n", True),
        ("TP5_word_app_not_pp", "## Results\nIn our mobile app, accuracy improved by 15%.\n", True),
        ("TP6_relative_to_baseline_still_ambiguous", "## Results\nRelative to baseline, accuracy improved by 15%.\n", True),
        ("TP7_zh_relative_to_baseline_still_ambiguous", "## 结果\n相对于基线方法，准确率提升了15%。\n", True),
    ],
)
def test_clm002_abs_vs_rel_matrix(tmp_path: Path, case_id: str, body: str, expect_clm002: bool) -> None:
    p = tmp_path / f"{case_id}.md"
    p.write_text("# Synthetic Paper\n\n" + body, encoding="utf-8")
    ms = parse_manuscript(p)
    findings = rule_relative_vs_pp_ambiguity(ms, get_profile("general"), PaperRigorConfig())
    assert bool(findings) is expect_clm002, f"{case_id}: expected CLM-002={expect_clm002}, got {findings}"
    if expect_clm002:
        assert findings[0].rule_id == "CLM-002"
        assert findings[0].severity.value == "P1"


def test_combined_synthetic_paper_end_to_end_audit(tmp_path: Path) -> None:
    """Combined synthetic paper matching real-machine edge report yields 0 CON-001 and 0 CLM-002."""
    p = tmp_path / "clean_combined.md"
    p.write_text(
        "# Combined Synthetic Validation\n\n"
        "## Abstract\n"
        "We evaluated n = 30 synthetic samples across two balanced groups. "
        "Classification accuracy rose from 50% to 60% (relative 20%).\n\n"
        "## Methods\n"
        "A total of n = 30 synthetic samples were randomized into two groups (n = 15 each).\n\n"
        "## Results\n"
        "Accuracy improved from 50% → 60%, corresponding to 10pp / 相对20%.\n",
        encoding="utf-8",
    )
    report = audit_manuscript(parse_manuscript(p), profile_name="ai_draft", focus="ai_risks")
    ids = {f.rule_id for f in report.findings}
    assert "CON-001" not in ids
    assert "CLM-002" not in ids

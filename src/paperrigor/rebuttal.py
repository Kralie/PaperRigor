"""Peer-review comment parser, point-by-point response scaffolder, and rebuttal auditor."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import AuditReport, Finding, ParsedManuscript, Severity


@dataclass
class ReviewerComment:
    """A single parsed reviewer/editor comment item."""

    comment_id: str  # e.g., R1.1, R2.3, ED.1
    reviewer: str
    text: str


REVIEWER_HEADER_RE = re.compile(
    r"^\s*(?:#+\s*)?(?:\*\*|\*)?\s*"
    r"(?:"
    r"(?:Reviewer|Referee|审稿人|审稿专家|评审人|评审专家)\s*#?\s*([0-9]+|[A-Za-z](?![A-Za-z]))"
    r"|Review\s*#\s*([0-9]+)"
    r"|(Editor|Associate\s+Editor|Handling\s+Editor|编辑部?|主编)(?=\s*(?:[:：\-–—(\[]|$|\*\*|\*))"
    r")"
    r"(?:\s*([:：]))?(?:\s*(?:\*\*|\*))?\s*(.*)$",
    re.IGNORECASE,
)

# Support "Comment 1.1:", "### Comment 1.1", "R1.1:", "Q1:", "1. ...", "(1) ...", while avoiding wrapped decimals like "3.5% uncertainty"
NUMBERED_ITEM_RE = re.compile(
    r"^\s*(?:#+\s*)?(?:\*\*|\*)?\s*"
    r"(?:"
    r"(?:(?:Comment|Point|Issue|Question|意见|问题)\s*#?\s*|Q\s*)(\d{1,2}(?:\.\d{1,2})?)\s*(?:[\.\):：、\-–—]\s*|\*\*\s*|$)"
    r"|(R[0-9A-Za-z]+\.\d+|ED\.\d+)\s*(?:[\.\):：、\-–—]\s*|\*\*\s*|$)"
    r"|(\d{1,2})(?:\.\s+|[\):：、]\s*)"
    r"|[（(](\d{1,2})[）)]\s*"
    r")"
    r"(?:\*\*|\*)?\s*(.*)$",
    re.IGNORECASE,
)

SUBHEADING_SKIP_RE = re.compile(
    r"^(?:(?:Major|Minor|General|Specific)\s+(?:Comments?|Points?|Remarks?)|"
    r"(?:主要|次要|一般|具体|总体)(?:修改)?(?:意见|建议|问题))\s*[:：]?$",
    re.IGNORECASE,
)

HEADER_QUALIFIER_RE = re.compile(
    r"^(?:(?:general|major|minor|specific|editorial|author)\s+)?(?:comments?|remarks?|feedback|suggestions?|notes?)"
    r"(?:\s+to\s+(?:the\s+)?authors?)?\s*[:：]?$|"
    r"^(?:审稿|评审|修改|编辑)?(?:意见|建议|评语)\s*[:：]?$",
    re.IGNORECASE,
)

BULLET_ITEM_RE = re.compile(r"^\s*[-*•]\s+(.+)$")

DEFENSIVE_TONE_RE = re.compile(
    r"\b(we\s+(?:totally|completely|strongly)\s+disagree|"
    r"we\s+(?:politely\s+)?disagree\b[^.\n]{0,120}\b(?:already\s+clear|inherently\s+robust|no\s+(?:change|revision)\s+is\s+needed|sufficiently\s+clear)|"
    r"(?:the\s+)?text\s+is\s+already\s+clear(?:\s+enough)?|"
    r"already\s+clear\s+enough|"
    r"the\s+reviewer\s+(?:(?:completely|totally)\s+)?(?:failed\s+to\s+understand|misunderstood|misread|did\s+not\s+read|obviously\s+does\s+not\s+know)|"
    r"as\s+we\s+already\s+(?:clearly\s+)?stated|"
    r"this\s+(?:comment|point|assumption|claim)?\s*is\s+obvious(?:ly)?(?:\s+(?:wrong|incorrect|flawed|false))?|"
    r"ridiculous|nonsense|irrelevant\s+comment)\b|"
    r"(?:完全不同意|审稿人没看懂|审稿人误解了|审稿人未仔细阅读|显然不知道|正文早已写明|正文已经足够清晰|毫无意义)",
    re.IGNORECASE,
)

TRACKED_CLEAN_RE = re.compile(
    r"\b(tracked[- ]?changes?(?:\s+(?:version|manuscript|copy))?|clean\s+(?:revised\s+)?(?:version|manuscript|copy|file)|marked[- ]?up|redline|highlighted\s+version)\b|"
    r"(?:修订(?:追踪)?版|清洁版|标红版|高亮版)",
    re.IGNORECASE,
)

PLACEHOLDER_RE = re.compile(r"\[(?:TODO|INSERT|TBD|待补充|填入)[^\]]*\]|\b(?:TODO|TBD)\b", re.IGNORECASE)


def _strip_md_heading_wrappers(line: str) -> str:
    s = re.sub(r"^\s*#+\s*", "", line).strip()
    if (s.startswith("**") and s.endswith("**") and len(s) > 4) or (s.startswith("__") and s.endswith("__") and len(s) > 4):
        s = s[2:-2].strip()
    elif (s.startswith("*") and s.endswith("*") and len(s) > 2) or (s.startswith("_") and s.endswith("_") and len(s) > 2):
        s = s[1:-1].strip()
    return s


def _unwrap_header_tail(tail: str) -> str:
    s = _strip_md_heading_wrappers(tail).rstrip(":：").strip()
    if (
        (s.startswith("(") and s.endswith(")"))
        or (s.startswith("（") and s.endswith("）"))
        or (s.startswith("[") and s.endswith("]"))
    ) and len(s) > 2:
        s = s[1:-1].strip()
    return s


def parse_reviewer_comments(text: str) -> list[ReviewerComment]:
    """Parse raw reviewer/editor feedback into numbered ReviewerComment objects without dropping inline text."""
    text = text.lstrip("\ufeff")
    comments: list[ReviewerComment] = []
    current_prefix = "R1"
    current_label = "Reviewer 1"
    prefix_counters: dict[str, int] = {}
    buf_text: list[str] = []
    buf_id: str | None = None
    buf_reviewer: str = current_label

    def next_id() -> str:
        c = prefix_counters.get(current_prefix, 0) + 1
        prefix_counters[current_prefix] = c
        return f"{current_prefix}.{c}"

    def flush() -> None:
        nonlocal buf_id, buf_text
        if buf_id and buf_text:
            joined = " ".join(x.strip() for x in buf_text if x.strip())
            if joined:
                comments.append(ReviewerComment(comment_id=buf_id, reviewer=buf_reviewer, text=joined))
        buf_id = None
        buf_text = []

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        mh = REVIEWER_HEADER_RE.match(line)
        if mh:
            colon_in_header = bool(mh.group(4))
            tail = (mh.group(5) or "").strip()
            has_colon_inline = bool((colon_in_header and tail) or re.match(r"^[:：]\s*\S", tail))
            clean_tail = re.sub(r"^[\s:：\-–—]+", "", tail).strip()
            clean_tail_unwrapped = _unwrap_header_tail(clean_tail)
            is_header_only = (
                not clean_tail_unwrapped
                or bool(SUBHEADING_SKIP_RE.match(clean_tail_unwrapped))
                or bool(HEADER_QUALIFIER_RE.match(clean_tail_unwrapped))
            )
            if is_header_only or has_colon_inline:
                flush()
                if mh.group(3):
                    current_prefix = "ED"
                    current_label = "Editor"
                else:
                    num = (mh.group(1) or mh.group(2) or "1").upper()
                    current_prefix = f"R{num}"
                    current_label = f"Reviewer {num}"
                if has_colon_inline and not is_header_only:
                    buf_id = next_id()
                    buf_reviewer = current_label
                    buf_text = [clean_tail]
                continue

        # Skip pure sub-headings like "### Major Comments:" / "**主要意见：**"
        if SUBHEADING_SKIP_RE.match(_strip_md_heading_wrappers(line)):
            continue

        mn = NUMBERED_ITEM_RE.match(line)
        mb = BULLET_ITEM_RE.match(line)
        if mn:
            labeled_num = mn.group(1)
            explicit_rid = mn.group(2)
            plain_num = mn.group(3) or mn.group(4)
            tail_txt = (mn.group(5) or "").strip()
            # Plain numbered items require text on the same line to avoid splitting stray bare numbers
            if plain_num and not tail_txt:
                if buf_id is None:
                    buf_id = next_id()
                    buf_reviewer = current_label
                    buf_text = [line]
                else:
                    buf_text.append(line)
                continue
            flush()
            if explicit_rid:
                buf_id = explicit_rid.upper()
                buf_reviewer = current_label
            elif labeled_num and "." in labeled_num:
                rev_num, item_num = labeled_num.split(".", 1)
                current_prefix = f"R{rev_num}"
                current_label = f"Reviewer {rev_num}"
                buf_id = f"R{rev_num}.{item_num}"
                buf_reviewer = current_label
            else:
                buf_id = next_id()
                buf_reviewer = current_label
            buf_text = [tail_txt] if tail_txt else []
        elif mb:
            flush()
            buf_id = next_id()
            buf_reviewer = current_label
            buf_text = [mb.group(1)]
        else:
            if buf_id is None:
                buf_id = next_id()
                buf_reviewer = current_label
                buf_text = [line]
            else:
                buf_text.append(line)

    flush()
    return comments


def docx_comments_to_reviewer_comments(docx_comments: list) -> list[ReviewerComment]:
    """Convert Word margin DocxComment objects into ReviewerComment items with section/anchor context."""
    items: list[ReviewerComment] = []
    for idx, c in enumerate(docx_comments, start=1):
        cid = c.comment_id or f"ADV.{idx}"
        reviewer = f"Advisor ({c.author})" if c.author else "Advisor"
        loc_parts: list[str] = []
        if c.section:
            loc_parts.append(c.section)
        if c.paragraph_no:
            loc_parts.append(f"Para {c.paragraph_no}")
        prefix = f"[{' · '.join(loc_parts)}] " if loc_parts else ""
        anchor_suffix = f' (Commented span: "{c.anchor_text[:120]}")' if c.anchor_text else ""
        items.append(
            ReviewerComment(
                comment_id=cid,
                reviewer=reviewer,
                text=f"{prefix}{c.text}{anchor_suffix}".strip(),
            )
        )
    return items


def parse_docx_advisor_comments(
    path_or_bytes: str | bytes,
    filename: str = "<advisor_draft.docx>",
) -> tuple[list[ReviewerComment], list, dict]:
    """Extract Word margin comments from a .docx file or bytes as ReviewerComment + raw DocxComment + metadata."""
    from .docx_parser import extract_docx_comments

    raw_comments, meta = extract_docx_comments(path_or_bytes, filename=filename)
    return docx_comments_to_reviewer_comments(raw_comments), raw_comments, meta


def scaffold_response_letter(comments: list[ReviewerComment], lang: str = "en") -> str:
    """Generate a structured, self-contained Point-by-Point Response Letter Markdown template."""
    lines: list[str] = []
    if lang.lower().startswith("zh"):
        lines.extend(
            [
                "# 同行评审逐条答复信（Response to Reviewers）",
                "",
                "尊敬的编辑与各位审稿人：",
                "",
                "衷心感谢您对稿件《[填入稿件标题]》（稿件号：[填入编号]）提出的宝贵与建设性意见。我们已对照每一条建议逐项核查、补充证据并完成修改。下文所引用的页码与行号均对应 **修订追踪版（Tracked-Changes Manuscript）**（如涉及清洁版将单独注明），中短篇幅改动已直接引述原文以便审阅。",
                "",
                "## 主要修改总览",
                "- [TODO: 概括核心补测、口径修正或数据/代码归档改动]",
                "",
                "---",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "# Point-by-Point Response to Reviewers",
                "",
                "Dear Editor and Reviewers,",
                "",
                "We sincerely thank you for the constructive and thorough evaluation of our manuscript (\"[INSERT MANUSCRIPT TITLE]\", ID: [INSERT ID]). We have addressed every comment point by point below. All line numbers cited in this letter refer to the **tracked-changes manuscript** unless explicitly noted as the clean version, and concise textual revisions are quoted verbatim for convenience.",
                "",
                "## Summary of Major Revisions",
                "- [TODO: Summarize key added analyses, clarified evidence boundaries, and archived code/data]",
                "",
                "---",
                "",
            ]
        )

    grouped_reviewers: list[str] = []
    by_reviewer: dict[str, list[ReviewerComment]] = {}
    for item in comments:
        if item.reviewer not in by_reviewer:
            grouped_reviewers.append(item.reviewer)
            by_reviewer[item.reviewer] = []
        by_reviewer[item.reviewer].append(item)

    ordered_comments = [c for rev in grouped_reviewers for c in by_reviewer[rev]]
    last_reviewer = ""
    for item in ordered_comments:
        if item.reviewer != last_reviewer:
            lines.append(f"## {item.reviewer}")
            lines.append("")
            last_reviewer = item.reviewer

        if lang.lower().startswith("zh"):
            lines.extend(
                [
                    f"### {item.comment_id}",
                    "**审稿意见**：",
                    f"> {item.text}",
                    "",
                    "**回复**：感谢审稿人指出这一重要问题。[TODO: 明确表态 + 给出定量证据/机理说明；若有学术分歧，礼貌说明原方案技术依据并加强正文阐释。]",
                    "",
                    "**修改位置**：修订追踪版第 [TODO: 行号] 行（Section [TODO]）。",
                    "",
                    "**修改后原句摘录**：",
                    "> \"[TODO: 引述修改后的原句；若为整节或整表新增，简述位置即可]\"",
                    "",
                ]
            )
        else:
            lines.extend(
                [
                    f"### {item.comment_id}",
                    "**Comment:**",
                    f"> {item.text}",
                    "",
                    "**Response:** We thank the reviewer for raising this important point. [TODO: State action taken + supporting quantitative evidence or polite technical rationale.]",
                    "",
                    "**Location:** Tracked-Changes Manuscript, Section [TODO], Lines [TODO].",
                    "",
                    "**Revised Text:**",
                    "> \"[TODO: Quote the revised passage verbatim so reviewers can verify without switching files.]\"",
                    "",
                ]
            )
    return "\n".join(lines).rstrip() + "\n"


def audit_rebuttal(
    response_text: str,
    response_file: str = "<response_letter.md>",
    comments_text: str | None = None,
    revised_manuscript: ParsedManuscript | None = None,
    disabled_rules: set[str] | list[str] | None = None,
    max_line_override: int | None = None,
    expected_comments: list[ReviewerComment] | None = None,
) -> AuditReport:
    """Audit a drafted peer-review response letter for completeness, line-number accuracy, and collegial tone."""
    response_text = response_text.lstrip("\ufeff")
    disabled = set(disabled_rules or ())
    findings: list[Finding] = []
    resp_lines = response_text.splitlines()

    # 1. Tracked-changes vs clean manuscript version declaration (Tomlinson et al., 2026)
    if not TRACKED_CLEAN_RE.search(response_text):
        findings.append(
            Finding(
                rule_id="REB-001",
                severity=Severity.P1,
                category="Peer-Review Rebuttal",
                message="Response letter does not declare whether cited line numbers refer to the tracked-changes or clean manuscript.",
                file=response_file,
                line=1,
                suggestion="State upfront (e.g., 'All line numbers refer to the tracked-changes manuscript') to prevent reviewer confusion.",
                reference="Tomlinson et al. (2026), Conservation Physiology 14(1):coag028",
            )
        )

    # 2. Leftover TODO / placeholder tokens
    for idx, line in enumerate(resp_lines, start=1):
        m = PLACEHOLDER_RE.search(line)
        if m:
            findings.append(
                Finding(
                    rule_id="REB-002",
                    severity=Severity.P0,
                    category="Peer-Review Rebuttal",
                    message=f"Unresolved placeholder '{m.group(0)}' remains in the response letter.",
                    file=response_file,
                    line=idx,
                    excerpt=line.strip()[:120],
                    suggestion="Replace every placeholder with verified text, evidence, and final line numbers before submission.",
                )
            )

    # 3. Defensive / confrontational tone check (Bahadoran et al., 2022; Tomlinson et al., 2026)
    for idx, line in enumerate(resp_lines, start=1):
        if line.lstrip().startswith(">") or re.match(r"^(?:\*\*|\*)?(?:(?:Reviewer\s+)?Comment|审稿意见)\s*[:：]?", line.strip(), re.IGNORECASE):
            continue
        m = DEFENSIVE_TONE_RE.search(line)
        if m:
            findings.append(
                Finding(
                    rule_id="REB-003",
                    severity=Severity.P1,
                    category="Peer-Review Rebuttal",
                    message=f"Confrontational or defensive phrasing '{m.group(0)}' detected in rebuttal.",
                    file=response_file,
                    line=idx,
                    excerpt=line.strip()[:120],
                    suggestion="Reframe politely as a scientific discussion (e.g., 'We appreciate this point; our original text did not make the rationale sufficiently explicit, so we clarified...').",
                    reference="Bahadoran et al. (2022); Tomlinson et al. (2026)",
                )
            )

    # 4. Comment coverage check against raw reviewer or Word advisor comments
    expected_ids: list[str] = []
    parsed_comments: list[ReviewerComment] = []
    if expected_comments is not None:
        parsed_comments = list(expected_comments)
    elif comments_text:
        parsed_comments = parse_reviewer_comments(comments_text)
    if parsed_comments:
        expected_ids = [c.comment_id for c in parsed_comments]
        for cid in expected_ids:
            patterns = [r"(?<![A-Za-z0-9])" + re.escape(cid) + r"(?![A-Za-z0-9])"]
            m_rc = re.fullmatch(r"R(\d+)\.(\d+)", cid)
            if m_rc:
                rnum, cnum = m_rc.group(1), m_rc.group(2)
                patterns.append(
                    r"(?<![A-Za-z0-9])(?:Comment|Point|Question|意见|问题)\s*#?\s*"
                    + re.escape(f"{rnum}.{cnum}")
                    + r"(?![A-Za-z0-9])"
                )
            if not any(re.search(p, response_text, re.IGNORECASE) for p in patterns):
                findings.append(
                    Finding(
                        rule_id="REB-004",
                        severity=Severity.P0,
                        category="Peer-Review Rebuttal",
                        message=f"Reviewer/advisor comment '{cid}' is missing from the response letter.",
                        file=response_file,
                        line=1,
                        suggestion=f"Add a dedicated section addressing '{cid}' so 100% of comments receive explicit replies.",
                        reference="Bahadoran et al. (2022) 'Answering Completely'",
                    )
                )

    # 5. Cited line-number validation (skip quoted reviewer comments; avoid matching L1/L2 norms or L500 codes)
    max_line: int | None = max_line_override
    bounds_from_raw_source = False
    if max_line is None and revised_manuscript is not None:
        bounds_from_raw_source = True
        if len(revised_manuscript.included_files) > 1:
            max_line = len(revised_manuscript.lines)
        else:
            max_line = max((sl.line_no for sl in revised_manuscript.lines), default=0)

    line_ref_pat = re.compile(
        r"(?:\bLines?\s*(\d{1,5})(?:\s*(?:[-–—]|\bto\b)\s*(\d{1,5}))?|"
        r"第\s*(\d{1,5})(?:\s*[-–—到至]\s*(\d{1,5}))?\s*行)",
        re.IGNORECASE,
    )
    # Case-sensitive L-range pattern (e.g. L12-L18 or L12-18) excluding L1-L2/L2-L1 regularization norms (EN & ZH)
    short_l_range_pat = re.compile(r"\bL(\d{1,5})\s*[-–—]\s*L?(\d{1,5})\b")
    norm_ctx_re = re.compile(
        r"\b(?:norm|loss|penalt\w*|regulariz\w*|distance|metric)\b|(?:范数|正则化?|损失|惩罚|距离|度量)",
        re.IGNORECASE,
    )

    cited_line_refs = 0
    for idx, line in enumerate(resp_lines, start=1):
        stripped = line.strip()
        if stripped.startswith(">") or re.match(r"^(?:\*\*|\*)?(?:(?:Reviewer\s+)?Comment|审稿意见)\s*[:：]?", stripped, re.IGNORECASE):
            continue

        spans_to_check: list[tuple[int, int, bool]] = []
        for m in line_ref_pat.finditer(line):
            start_s = m.group(1) or m.group(3)
            end_s = m.group(2) or m.group(4)
            if start_s:
                spans_to_check.append((int(start_s), int(end_s) if end_s else int(start_s), bool(end_s)))
        for ml in short_l_range_pat.finditer(line):
            s_num, e_num = int(ml.group(1)), int(ml.group(2))
            if {s_num, e_num} <= {1, 2} and norm_ctx_re.search(line):
                continue
            spans_to_check.append((s_num, e_num, True))

        for s_num, e_num, has_end in spans_to_check:
            cited_line_refs += 1
            if e_num < s_num:
                findings.append(
                    Finding(
                        rule_id="REB-005",
                        severity=Severity.P0,
                        category="Peer-Review Rebuttal",
                        message=f"Inverted line range ({s_num}-{e_num}) cited in response letter.",
                        file=response_file,
                        line=idx,
                        excerpt=stripped[:120],
                        suggestion="Fix the start and end line numbers against the final revised manuscript.",
                    )
                )
            elif s_num < 1:
                findings.append(
                    Finding(
                        rule_id="REB-005",
                        severity=Severity.P0,
                        category="Peer-Review Rebuttal",
                        message=f"Invalid line reference ({s_num}) below line 1.",
                        file=response_file,
                        line=idx,
                        excerpt=stripped[:120],
                        suggestion="Cite 1-based line numbers from the revised manuscript.",
                    )
                )
            elif max_line is not None and e_num > max_line:
                sev = Severity.P1 if bounds_from_raw_source else Severity.P0
                source_note = "raw source" if bounds_from_raw_source else "specified"
                findings.append(
                    Finding(
                        rule_id="REB-005",
                        severity=sev,
                        category="Peer-Review Rebuttal",
                        message=(
                            f"Cited line reference ({s_num}"
                            + (f"-{e_num}" if has_end else "")
                            + f") exceeds the {source_note} manuscript length ({max_line} lines)."
                        ),
                        file=response_file,
                        line=idx,
                        excerpt=stripped[:120],
                        suggestion="Re-verify cited line numbers against the compiled PDF (or pass --max-line with the PDF line count).",
                        reference="Tomlinson et al. (2026)",
                    )
                )

    # 6. Check whether revised text quotes are provided (exclude reviewer-comment blockquotes)
    response_heading_pat = re.compile(
        r"^#{2,4}\s+(?:(?:R[0-9A-Za-z]+\.\d+|ED\.\d+|ADV\.\d+)|"
        r"(?:(?:Reviewer\s*\d+\s*[-,:：]?\s*)?(?:Comment|Point|Issue|Question|意见|问题)\s*#?\s*\d+(?:\.\d+)?))",
        re.IGNORECASE,
    )
    response_blocks = [ln for ln in resp_lines if response_heading_pat.match(ln.strip())]
    in_reviewer_quote = False
    revision_quote_blocks = 0
    prev_was_rev_quote = False
    for line in resp_lines:
        stripped = line.strip()
        if not stripped:
            prev_was_rev_quote = False
            continue
        if response_heading_pat.match(stripped):
            in_reviewer_quote = True
            prev_was_rev_quote = False
            continue
        if re.match(r"^(?:\*\*|\*)?(?:(?:Reviewer\s+)?Comment|审稿意见)\s*[:：]?", stripped, re.IGNORECASE):
            in_reviewer_quote = True
            prev_was_rev_quote = False
            continue
        if re.match(
            r"^(?:\*\*|\*)?(?:Author\s+Response|Reply|Answer|Manuscript\s+Revision|Response|Revised|Action|Location|Change|回复|答复|回应|修改|修订)",
            stripped,
            re.IGNORECASE,
        ):
            in_reviewer_quote = False
            prev_was_rev_quote = False
            continue
        if stripped.startswith(">"):
            if not in_reviewer_quote and not PLACEHOLDER_RE.search(stripped):
                if not prev_was_rev_quote:
                    revision_quote_blocks += 1
                prev_was_rev_quote = True
        else:
            # Any non-heading, non-comment prose paragraph after the reviewer quote begins the author's reply
            if not stripped.startswith("#") and not stripped.startswith("---"):
                in_reviewer_quote = False
            prev_was_rev_quote = False

    if len(response_blocks) >= 2 and revision_quote_blocks < len(response_blocks):
        findings.append(
            Finding(
                rule_id="REB-006",
                severity=Severity.P2,
                category="Peer-Review Rebuttal",
                message="Few verbatim quoted manuscript revisions detected relative to the number of response items.",
                file=response_file,
                line=1,
                suggestion="Quote short/medium revised sentences verbatim in the response letter so reviewers can check changes without switching files.",
                reference="Bahadoran et al. (2022)",
            )
        )

    executed_rules = ["REB-001", "REB-002", "REB-003", "REB-005", "REB-006"]
    if comments_text or expected_comments:
        executed_rules.append("REB-004")
    executed_rules = [r for r in executed_rules if r not in disabled]
    if disabled:
        findings = [f for f in findings if f.rule_id not in disabled]

    return AuditReport(
        target=response_file,
        profile="rebuttal",
        findings=findings,
        metrics={
            "expected_comments": len(expected_ids),
            "response_headings": len(response_blocks),
            "cited_line_references": cited_line_refs,
            "revised_manuscript_max_line": max_line,
        },
        executed_rules=sorted(executed_rules),
    )

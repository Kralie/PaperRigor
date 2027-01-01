"""Peer-review & advisor revision closure verification engine (Pillar 3: REV-001..REV-004).

Pure Python 3.10+ stdlib only, zero outbound network.
Cross-verifies three live artifacts simultaneously:
  1. Reviewer / advisor comments (`comments_text` or `list[ReviewerComment]`)
  2. Point-by-point response letter (`response_text`)
  3. Prior (`v1`) and revised (`v2`) manuscripts (plus optional paired `v1_aux`/`v2_aux`)

Hardened with all Deep Review precision/recall fixes:
  - Multi-ID response headers (`R1.1 / R1.2`, `Comments 1.1–1.3`, `R1.1, R1.2`)
  - Scoped revision-cue blockquote extraction excluding reviewer comment echoes and `Before:`/`Original:` quotes
  - Deletion-markup stripping (`\\sout{...}`, `~~...~~`, `<del>...</del>`, `[Deleted: ...]`) & insertion unwrapping
  - Monotonic multi-segment matching for `[...]` / `...` ellipsis quotes
  - Strict Tier 1–3 exact verification for PASS; Tier 4 fuzzy -> P1 drift warning; unchanged-v1 phantom edit -> P0
  - Full 4-state action classification (`modified | partial | rebutted_no_change | missing`)
  - Non-textual edit abstention (`Figure`, `Supplementary`, `.bib`, code/dataset uploads) preventing false P0s
  - Polite-boilerplate stripping before checking `REV-003` rebuttal substantiation
  - Symmetric `v1`/`v2` auxiliary auditing + span-first fingerprint diffing for `REV-004` regressions
  - Optional round snapshot persistence into consolidated `.paperrigor/review_ledger.json`
"""

from __future__ import annotations

import re
from typing import Any

from .diff_engine import compare_manuscripts
from .models import AuditReport, Finding, ParsedManuscript, Severity
from .rebuttal import PLACEHOLDER_RE, ReviewerComment, parse_reviewer_comments
from .review_ledger import (
    canonicalize_text,
    compute_finding_fingerprint,
    reanchor_locator,
    record_closure_round_in_ledger,
)

# --- Header parsing for response letters (supports R1.1, R1.1/R1.2, R1.1-R1.3, ED.1, ADV.1, Comment 1.1) ---
_SINGLE_ID_PAT = r"(?:R[0-9A-Za-z]+\.\d+|ED\.\d+|ADV\.\d+)"
_RESP_HEADER_LINE_RE = re.compile(
    rf"^\s*(?:#+\s*)?(?:\*\*|\*)?\s*"
    rf"(?:(?:Response\s+to\s+|Reply\s+to\s+|回复\s*)?(?:Comments?|Points?|Items?|意见|问题)?\s*#?\s*)?"
    rf"(?P<ids>(?:{_SINGLE_ID_PAT}|Comment\s*\d+\.\d+)"
    rf"(?:\s*(?:[,/&+]|and|to|[-–—~])\s*(?:{_SINGLE_ID_PAT}|(?:Comment\s*)?\d+\.\d+|\d+))*)"
    rf"\s*(?:[:：\-–—\)]|\*\*)?\s*(?P<tail>.*)$",
    re.IGNORECASE,
)

_RANGE_ID_RE = re.compile(
    r"^(R[0-9A-Za-z]+|ED|ADV)\.(\d+)\s*[-–—~]\s*(?:(?:R[0-9A-Za-z]+|ED|ADV)\.)?(\d+)$",
    re.IGNORECASE,
)
_NUMERIC_RANGE_RE = re.compile(r"^(\d+)\.(\d+)\s*[-–—~]\s*(?:\d+\.)?(\d+)$")
_TOKEN_ID_RE = re.compile(r"\b(R[0-9A-Za-z]+\.\d+|ED\.\d+|ADV\.\d+)\b", re.IGNORECASE)
_NUM_DOT_RE = re.compile(r"\b(?:Comment\s*)?(\d+)\.(\d+)\b", re.IGNORECASE)

# --- Zone markers inside a response block ---
_REVIEWER_ZONE_RE = re.compile(
    r"^\s*(?:\*\*|\*)?\s*(?:Reviewer(?:\s+\w+)?\s*(?:comment|question|point)?|Original\s+comment|Comment|审稿(?:人)?意见|导师意见)\s*(?:\*\*|\*)?\s*[:：]",
    re.IGNORECASE,
)
_BEFORE_ZONE_RE = re.compile(
    r"^\s*(?:\*\*|\*)?\s*(?:Before|Original\s+(?:text|manuscript|sentence|version)|Previous\s+(?:text|version)|Old\s+(?:text|version)|原文|修改前)\s*(?:\*\*|\*)?\s*[:：]",
    re.IGNORECASE,
)
_AFTER_ZONE_RE = re.compile(
    r"^\s*(?:\*\*|\*)?\s*(?:After|Revised(?:\s+(?:text|manuscript|sentence|version|excerpt))?|Updated(?:\s+(?:text|version))?|Added(?:\s+(?:text|sentence|paragraph))?|Change(?:s)?\s+made|New\s+text|修改后|修订(?:正文|后)?|新增(?:内容|文本)?|正文修改)\s*(?:\*\*|\*)?\s*[:：]",
    re.IGNORECASE,
)
_RESPONSE_ZONE_RE = re.compile(
    r"^\s*(?:\*\*|\*)?\s*(?:Author(?:'s|s')?\s*Response|Response|Reply|Our\s+Response|作者回复|回复)\s*(?:\*\*|\*)?\s*[:：]",
    re.IGNORECASE,
)

# --- Deletion / insertion markup cleanup ---
_DELETION_PATTERNS = [
    re.compile(r"\\(?:sout|st|deleted|del|remove)\{([^{}]*)\}", re.IGNORECASE),
    re.compile(r"~~([^~]+)~~"),
    re.compile(r"<del>.*?</del>", re.IGNORECASE | re.DOTALL),
    re.compile(r"\[(?:Deleted|Removed|Strike|删除)\s*[:：][^\]]*\]", re.IGNORECASE),
    re.compile(r"【(?:删除|删去)\s*[:：][^】]*】"),
]
_INSERTION_UNWRAP_PATTERNS = [
    re.compile(r"\\(?:textcolor|color)\{[^{}]*\}\{([^{}]*)\}", re.IGNORECASE),
    re.compile(r"\\(?:hl|textbf|textit|emph|added|ins|underline)\{([^{}]*)\}", re.IGNORECASE),
    re.compile(r"<(?:ins|mark|u|b|strong)>(.*?)</(?:ins|mark|u|b|strong)>", re.IGNORECASE | re.DOTALL),
    re.compile(r"==([^=]+)=="),
    re.compile(r"\*\*([^*]+)\*\*"),
]
_ELLIPSIS_SPLIT_RE = re.compile(r"\s*(?:\[\.{2,3}\]|\[\u2026\]|\.{3,}|\u2026)\s*")

# --- Action classification cues ---
_MODIFIED_CUES_RE = re.compile(
    r"\b(?:we\s+(?:have\s+)?(?:revised|updated|modified|added|inserted|expanded|clarified|rewrote|reworded|rephrased|corrected|replaced|included|recalculated|re-run|rerun|scoped|narrowed|qualified|adjusted|edited|amended|addressed|removed|deleted|moved|reorganized)|"
    r"(?:revised|updated|added|modified)\s+(?:in\s+)?(?:section|page|line|table|paragraph|abstract|methods|results|discussion|introduction)|"
    r"now\s+reads?|has\s+been\s+(?:revised|updated|added|clarified|corrected|scoped|narrowed))\b|"
    r"(?:已(?:经)?(?:修改|修订|补充|新增|更新|更正|重写|完善|调整|限定)|我们在第?.*?节中?(?:补充|修改|新增|修订|限定)了|修改后如下)",
    re.IGNORECASE,
)
_REBUT_NO_CHANGE_CUES_RE = re.compile(
    r"\b(?:we\s+(?:respectfully|politely)\s+(?:disagree|decline|retain|keep|maintain)|"
    r"(?:prefer|chose|decided)\s+to\s+(?:retain|keep|maintain)|"
    r"no\s+(?:change|modification|revision|edit)\s+(?:was|is|has\s+been)\s+(?:made|needed|necessary|required)|"
    r"beyond\s+the\s+scope\s+of\s+(?:this|the\s+current)\s+(?:study|paper|work)|"
    r"left\s+(?:the\s+)?(?:original\s+)?(?:text|figure|table)\s+unchanged|"
    r"kept\s+the\s+original)\b|"
    r"(?:保持原(?:表述|样|文)|暂不修改|无需修改|未作修改|未修改正文|超出本文(?:研究)?范围|恕不能认同|保留原有)",
    re.IGNORECASE,
)
_PARTIAL_CUES_RE = re.compile(
    r"\b(?:partially\s+(?:addressed|revised|modified|updated)|"
    r"while\s+we\s+(?:added|clarified|revised)[^.\n]{0,120}\b(?:retained|kept|outside\s+the\s+scope|did\s+not\s+change))\b|"
    r"(?:部分(?:修改|采纳)|补充了[^。\n]{0,40}(?:但保留|但暂未))",
    re.IGNORECASE,
)
_NON_TEXTUAL_EDIT_RE = re.compile(
    r"\b(?:(?:updated|replotted|regenerated|replaced|redrew|revised|added)\s+(?:the\s+)?(?:fig(?:ure)?\.?\s*S?\d+|supplementary\s+(?:figure|table|file|material|data)|appendix\s+table|references?\.bib|bibliography|code\s+repository|github|zenodo|dataset)|"
    r"increased\s+(?:the\s+)?(?:font\s+size|resolution|dpi)|"
    r"uploaded\s+(?:the\s+)?(?:raw\s+data|code|scripts?))\b|"
    r"(?:更新了?图\s*S?\d+|重绘了?图|补充了?附(?:图|表|录)|提高了?(?:分辨率|字号)|上传了?(?:代码|数据))",
    re.IGNORECASE,
)

# --- Polite boilerplate stripping for REV-003 ---
_POLITE_BOILERPLATE_RE = re.compile(
    r"(?:we\s+(?:thank|greatly\s+appreciate|appreciate)\s+the\s+(?:reviewer|referee|editor|advisor)(?:'s)?\s*"
    r"(?:for\s+)?(?:this|their|the)?\s*(?:helpful|insightful|constructive|valuable|thoughtful|careful|important)?\s*"
    r"(?:comment|suggestion|feedback|question|point|observation|review)?s?\.?|"
    r"thank\s+you\s+(?:very\s+much\s+)?for\s+(?:raising|pointing\s+out|this|your)[^.\n]{0,80}\.?|"
    r"this\s+is\s+a(?:n)?\s+(?:good|great|valid|fair|interesting|important)\s+(?:point|question|comment)\.?|"
    r"we\s+understand\s+the\s+(?:reviewer|referee)'s\s+concern\.?|"
    r"we\s+(?:respectfully|politely)\s+(?:disagree|decline|maintain\s+our\s+position)\.?|"
    r"no\s+(?:change|revision)\s+(?:was|is)\s+(?:made|needed)\.?|"
    r"非常?感谢(?:审稿人|评审专家|编辑|导师)的?(?:宝贵|中肯|建设性|细致)?(?:意见|建议|问题|反馈)[。！!，,]?|"
    r"这是一个很好的问题[。！!]?|我们理解(?:审稿人|导师)的顾虑[。！!]?|"
    r"因此?(?:保持原样|暂不修改|未作修改)[。！!]?)",
    re.IGNORECASE,
)
_SUBSTANTIVE_GROUNDING_RE = re.compile(
    r"(?:\\cite[a-z]*\{|\[@[A-Za-z0-9_:-]+|\((?:[A-Z][a-z]+\s+et\s+al\.?,?\s*)?(?:19|20)\d{2}\)|"
    r"\b(?:Table|Fig(?:ure)?\.?|Section|Appendix|Equation|Eq\.?|Supplementary)\s*[A-Z]?\d+|"
    r"\b(?:p\s*[<=>]\s*0?\.\d+|n\s*=\s*\d+|\d+(?:\.\d+)?%)|"
    r"\b(?:because|since|specifically|as\s+shown\s+in|demonstrated\s+by|sensitivity\s+analysis|"
    r"control\s+experiment|limitation|protocol|dataset|assumption|statistical|baseline|mechanism)\b|"
    r"(?:因为|由于|具体而言|如(?:表|图|第?\d+节)所示|敏感性分析|对照实验|局限性|参考文献|依据|统计|机制))",
    re.IGNORECASE,
)

_SECTION_REF_RE = re.compile(
    r"\b(?:Section|Sec\.?)\s+(\d+(?:\.\d+)*|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b|"
    r"\b(Abstract|Introduction|Methods?|Materials\s+and\s+Methods|Results?|Discussion|Conclusion|Limitations?)\b|"
    r"(?:第\s*(\d+(?:\.\d+)*)\s*节|(摘要|引言|方法|结果|讨论|结论|局限性))",
    re.IGNORECASE,
)


def _expand_header_ids(ids_raw: str) -> list[str]:
    """Expand single or grouped IDs (`R1.1 / R1.2`, `R1.1-R1.3`, `Comments 1.1–1.3`)."""
    out: list[str] = []
    # Split on comma, slash, ampersand, plus, 'and'
    parts = re.split(r"\s*(?:[,/&+]|\band\b)\s*", ids_raw.strip(), flags=re.IGNORECASE)
    for part in parts:
        p = part.strip()
        if not p:
            continue
        p_clean = re.sub(r"^Comments?\s*", "", p, flags=re.IGNORECASE).strip()
        mr = _RANGE_ID_RE.match(p_clean)
        if mr:
            pref = mr.group(1).upper()
            s, e = int(mr.group(2)), int(mr.group(3))
            if s <= e and (e - s) <= 20:
                for n in range(s, e + 1):
                    out.append(f"{pref}.{n}")
                continue
        mnr = _NUMERIC_RANGE_RE.match(p_clean)
        if mnr:
            rev = mnr.group(1)
            s, e = int(mnr.group(2)), int(mnr.group(3))
            if s <= e and (e - s) <= 20:
                for n in range(s, e + 1):
                    out.append(f"R{rev}.{n}")
                continue
        toks = _TOKEN_ID_RE.findall(p_clean)
        if toks:
            out.extend(t.upper() for t in toks)
            continue
        nd = _NUM_DOT_RE.findall(p_clean)
        if nd:
            for r, i in nd:
                out.append(f"R{r}.{i}")
    # Preserve order, deduplicate
    seen: set[str] = set()
    uniq: list[str] = []
    for cid in out:
        if cid not in seen:
            seen.add(cid)
            uniq.append(cid)
    return uniq


def clean_revision_quote(raw_quote: str) -> str:
    """Strip deletion markup (\\sout, ~~, <del>, [Deleted:...]) and unwrap insertion wrappers."""
    s = raw_quote.strip()
    # Remove leading blockquote markers
    s = re.sub(r"(?m)^\s*>\s?", "", s)
    # Remove surrounding quotes if balanced
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "\u201c" and s[-1] == "\u201d")):
        s = s[1:-1].strip()
    for pat in _DELETION_PATTERNS:
        s = pat.sub(" ", s)
    for _ in range(3):
        prev = s
        for pat in _INSERTION_UNWRAP_PATTERNS:
            s = pat.sub(r"\1", s)
        if s == prev:
            break
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_scoped_quotes(block_lines: list[str]) -> tuple[list[str], list[str], str]:
    """Extract (claimed_revised_quotes, before_quotes, response_prose_only) with strict zone scoping.

    Excludes reviewer comment echoes and `Before:`/`Original:` quotes from claimed_revised_quotes!
    """
    zone = "neutral"  # neutral | reviewer | before | after | response
    after_quotes: list[str] = []
    before_quotes: list[str] = []
    fallback_response_quotes: list[str] = []
    response_prose: list[str] = []

    bq_buf: list[str] = []
    bq_zone = "neutral"

    def flush_bq() -> None:
        nonlocal bq_buf
        if not bq_buf:
            return
        joined = clean_revision_quote(" ".join(bq_buf))
        bq_buf = []
        if len(joined) < 15:
            return
        if bq_zone == "after":
            after_quotes.append(joined)
        elif bq_zone == "before":
            before_quotes.append(joined)
        elif bq_zone == "response":
            fallback_response_quotes.append(joined)
        # Quotes in `reviewer` or `neutral` (before Response:) are intentionally ignored!

    for raw in block_lines:
        stripped = raw.strip()
        if not stripped:
            flush_bq()
            continue

        # Check zone transition markers
        if _REVIEWER_ZONE_RE.match(stripped):
            flush_bq()
            zone = "reviewer"
            continue
        if _BEFORE_ZONE_RE.match(stripped):
            flush_bq()
            zone = "before"
            tail = _BEFORE_ZONE_RE.sub("", stripped).strip()
            if tail:
                cleaned = clean_revision_quote(tail)
                if len(cleaned) >= 15:
                    before_quotes.append(cleaned)
            continue
        if _AFTER_ZONE_RE.match(stripped):
            flush_bq()
            zone = "after"
            tail = _AFTER_ZONE_RE.sub("", stripped).strip()
            if tail:
                cleaned = clean_revision_quote(tail)
                if len(cleaned) >= 15:
                    after_quotes.append(cleaned)
                response_prose.append(tail)
            continue
        if _RESPONSE_ZONE_RE.match(stripped):
            flush_bq()
            zone = "response"
            tail = _RESPONSE_ZONE_RE.sub("", stripped).strip()
            if tail:
                response_prose.append(tail)
                # Check for inline quoted revision right after cue like `now reads: "..."`
                for mq in re.finditer(r'(?:reads?|to|added|inserted|revised\s+to)\s*[:：]?\s*["\u201c]([^"\u201d]{20,})["\u201d]', tail, re.IGNORECASE):
                    cq = clean_revision_quote(mq.group(1))
                    if len(cq) >= 15:
                        after_quotes.append(cq)
            continue

        # Blockquote lines
        if stripped.startswith(">"):
            if not bq_buf:
                bq_zone = zone
            bq_buf.append(stripped.lstrip(">").strip())
            continue

        flush_bq()
        if zone == "after":
            # Plain paragraph immediately under `Revised text:` / `修改后：`
            cleaned = clean_revision_quote(stripped)
            if len(cleaned) >= 15:
                after_quotes.append(cleaned)
            response_prose.append(stripped)
            continue
        if zone == "before":
            cleaned = clean_revision_quote(stripped)
            if len(cleaned) >= 15:
                before_quotes.append(cleaned)
            continue
        if zone in ("response", "neutral"):
            response_prose.append(stripped)
            # Inline revision-cue quoted span (`we revised ... to read: "..."` / `新增如下：“...”`)
            for mq in re.finditer(
                r'(?:(?:now\s+)?reads?|revised\s+to|updated\s+to|added\s+(?:the\s+sentence|text)?|修改为|修订为|新增(?:内容)?如下)\s*[:：]?\s*["\u201c]([^"\u201d]{20,})["\u201d]',
                stripped,
                re.IGNORECASE,
            ):
                cq = clean_revision_quote(mq.group(1))
                if len(cq) >= 15:
                    after_quotes.append(cq)

    flush_bq()
    chosen_quotes = after_quotes if after_quotes else fallback_response_quotes
    # Deduplicate preserving order
    seen: set[str] = set()
    uniq_quotes: list[str] = []
    for q in chosen_quotes:
        key = canonicalize_text(q).lower()
        if key and key not in seen:
            seen.add(key)
            uniq_quotes.append(q)
    return uniq_quotes, before_quotes, "\n".join(response_prose)


def parse_response_letter_blocks(response_text: str) -> dict[str, dict[str, Any]]:
    """Parse a point-by-point response letter into per-comment-ID structured blocks."""
    cleaned = response_text.lstrip("\ufeff")
    blocks: dict[str, dict[str, Any]] = {}
    cur_ids: list[str] = []
    cur_lines: list[str] = []
    cur_start_line = 0

    def flush() -> None:
        nonlocal cur_ids, cur_lines
        if not cur_ids:
            return
        after_q, before_q, resp_prose = _extract_scoped_quotes(cur_lines)
        full_body = "\n".join(cur_lines).strip()
        has_placeholder = bool(PLACEHOLDER_RE.search(resp_prose or full_body))
        has_mod = bool(_MODIFIED_CUES_RE.search(resp_prose) or after_q)
        has_rebut = bool(_REBUT_NO_CHANGE_CUES_RE.search(resp_prose))
        has_partial = bool(_PARTIAL_CUES_RE.search(resp_prose))
        is_non_textual = bool(_NON_TEXTUAL_EDIT_RE.search(resp_prose)) and not after_q

        if not resp_prose.strip() and not after_q:
            action = "missing"
        elif has_partial or (has_mod and has_rebut):
            action = "partial"
        elif has_rebut and not after_q:
            action = "rebutted_no_change"
        elif has_mod or is_non_textual:
            action = "modified"
        else:
            # Default conservatively: if substantive prose exists without clear modify/decline cue
            action = "modified" if after_q else "rebutted_no_change"

        sec_refs: list[str] = []
        for ms in _SECTION_REF_RE.finditer(resp_prose):
            tok = next((g for g in ms.groups() if g), "")
            if tok and tok.lower() not in {x.lower() for x in sec_refs}:
                sec_refs.append(tok)

        payload = {
            "line": cur_start_line,
            "action_claimed": action,
            "claimed_revised_quotes": after_q,
            "before_quotes": before_q,
            "response_prose": resp_prose,
            "has_placeholder": has_placeholder,
            "non_textual_only": is_non_textual,
            "referenced_sections": sec_refs,
            "grouped_ids": list(cur_ids),
        }
        for cid in cur_ids:
            blocks[cid] = dict(payload)
        cur_ids = []
        cur_lines = []

    for idx, raw_line in enumerate(cleaned.splitlines(), start=1):
        m = _RESP_HEADER_LINE_RE.match(raw_line)
        if m:
            expanded = _expand_header_ids(m.group("ids"))
            if expanded:
                flush()
                cur_ids = expanded
                cur_start_line = idx
                tail = (m.group("tail") or "").strip()
                if tail:
                    cur_lines.append(tail)
                continue
        if cur_ids:
            cur_lines.append(raw_line)
    flush()
    return blocks


def _verify_quote_in_manuscript(
    quote: str,
    ms: ParsedManuscript,
) -> dict[str, Any]:
    """Verify a (possibly ellipsis-split) quote against a manuscript using TextQuoteAnchor tiers."""
    segments = [seg.strip() for seg in _ELLIPSIS_SPLIT_RE.split(quote) if len(seg.strip()) >= 12]
    if not segments:
        segments = [quote.strip()]

    if len(segments) == 1:
        res = reanchor_locator({"exact": segments[0]}, ms, allow_fuzzy=True)
        return {
            "status": res["anchor_status"],
            "matched": res["matched"],
            "confidence": res["confidence"],
            "anchor": res["anchor"],
            "segments_checked": 1,
        }

    # Multi-segment monotonic order check (Deep Review fix for `[...]` ellipsis quotes)
    seg_results: list[dict[str, Any]] = []
    prev_pos: tuple[int, int] = (-1, -1)
    worst_tier = "exact_context"
    tier_rank = {"exact_context": 4, "section_exact": 3, "global_exact": 2, "fuzzy_in_section": 1, "ambiguous": 0, "unanchored": 0}
    for seg in segments:
        res = reanchor_locator({"exact": seg}, ms, allow_fuzzy=True)
        if not res["matched"]:
            return {
                "status": res["anchor_status"],
                "matched": False,
                "confidence": 0.0,
                "anchor": res["anchor"],
                "segments_checked": len(segments),
                "failed_segment": seg[:80],
            }
        anc = res["anchor"]
        cur_pos = (int(anc.get("line") or 0), int(anc.get("start_char") or 0))
        if cur_pos < prev_pos:
            return {
                "status": "unanchored",
                "matched": False,
                "confidence": 0.0,
                "anchor": anc,
                "segments_checked": len(segments),
                "order_violation": True,
            }
        prev_pos = cur_pos
        st = res["anchor_status"]
        if tier_rank.get(st, 0) < tier_rank.get(worst_tier, 4):
            worst_tier = st
        seg_results.append(res)

    return {
        "status": worst_tier,
        "matched": True,
        "confidence": min(r["confidence"] for r in seg_results),
        "anchor": seg_results[0]["anchor"],
        "segments_checked": len(segments),
    }


def _strip_polite_boilerplate(text: str) -> str:
    s = _POLITE_BOILERPLATE_RE.sub(" ", text)
    s = re.sub(r"\s+", " ", s).strip(" ,.;:!?，。；：！？")
    return s


def _count_substantive_units(text: str) -> tuple[int, int]:
    en_words = re.findall(r"[A-Za-z0-9]+(?:['\-][A-Za-z0-9]+)*", text)
    cjk_chars = re.findall(r"[\u4e00-\u9fff]", text)
    return len(en_words), len(cjk_chars)


def verify_revision_closure(
    comments: str | list[ReviewerComment],
    response_text: str,
    v1_ms: ParsedManuscript,
    v2_ms: ParsedManuscript,
    *,
    profile: str = "general",
    v1_audit_report: AuditReport | None = None,
    v2_audit_report: AuditReport | None = None,
    v1_aux: dict[str, Any] | None = None,
    v2_aux: dict[str, Any] | None = None,
    ledger: dict[str, Any] | None = None,
    round_id: str = "R1",
    owner: str = "",
    target_label: str = "response_letter.md",
) -> dict[str, Any]:
    """Run full 3-way Peer-Review Revision Closure Verification (REV-001..REV-004).

    Accepts optional pre-computed `v1_audit_report` / `v2_audit_report`, or paired
    `v1_aux` / `v2_aux` dicts (`bib_entries`, `data_claims`, `bridge_rows`, `claim_graph`)
    so `REV-004` compares v1 and v2 symmetrically.
    """
    parsed_comments = parse_reviewer_comments(comments) if isinstance(comments, str) else list(comments)
    resp_blocks = parse_response_letter_blocks(response_text)
    diff_res = compare_manuscripts(v1_ms, v2_ms)
    sec_status_map: dict[str, str] = {}
    for sc in diff_res.get("section_changes") or []:
        sec_status_map[str(sc.get("section") or "").strip().lower()] = str(sc.get("status") or "")

    findings: list[Finding] = []
    comment_states: list[dict[str, Any]] = []
    executed_rules = ["REV-001", "REV-002", "REV-003", "REV-004"]

    verified_count = 0
    abstained_count = 0
    unclosed_count = 0

    for item in parsed_comments:
        cid = item.comment_id.upper()
        blk = resp_blocks.get(cid)
        state: dict[str, Any] = {
            "comment_id": cid,
            "reviewer": item.reviewer,
            "comment_excerpt": item.text[:160],
            "action_claimed": "missing",
            "verification_status": "missing",
            "matched_v2_anchors": [],
            "issues": [],
        }

        # --- REV-002: Missing response or unresolved placeholder ---
        if blk is None or blk["action_claimed"] == "missing":
            unclosed_count += 1
            state["action_claimed"] = "missing"
            state["verification_status"] = "missing"
            state["issues"].append("REV-002")
            findings.append(
                Finding(
                    rule_id="REV-002",
                    severity=Severity.P0,
                    category="revision_closure",
                    message=f"Reviewer/advisor comment {cid} ({item.reviewer}) has no response block in the response letter.",
                    file=target_label,
                    excerpt=f"{cid}: {item.text[:150]}",
                    suggestion=f"Add a point-by-point response section for {cid} detailing the revision or substantiated rebuttal.",
                    fingerprint=compute_finding_fingerprint("REV-002", f"missing:{cid}"),
                )
            )
            comment_states.append(state)
            continue

        state["action_claimed"] = blk["action_claimed"]
        resp_line = int(blk.get("line") or 0)

        if blk.get("has_placeholder"):
            unclosed_count += 1
            state["verification_status"] = "placeholder_incomplete"
            state["issues"].append("REV-002")
            findings.append(
                Finding(
                    rule_id="REV-002",
                    severity=Severity.P0,
                    category="revision_closure",
                    message=f"Response to {cid} still contains unresolved placeholder markers ([TODO]/[TBD]/[待补充]).",
                    file=target_label,
                    line=resp_line,
                    excerpt=blk["response_prose"][:160],
                    suggestion=f"Complete the response for {cid} and remove all placeholder tags.",
                    fingerprint=compute_finding_fingerprint("REV-002", f"placeholder:{cid}"),
                )
            )
            comment_states.append(state)
            continue

        action = blk["action_claimed"]

        # --- REV-001: Verify claimed manuscript edits in v2 (and ensure not unchanged v1!) ---
        if action in ("modified", "partial"):
            quotes = blk.get("claimed_revised_quotes") or []
            if quotes:
                all_exact = True
                any_p0 = False
                any_p1 = False
                for q in quotes:
                    v2_chk = _verify_quote_in_manuscript(q, v2_ms)
                    v1_chk = _verify_quote_in_manuscript(q, v1_ms)

                    if not v2_chk["matched"]:
                        all_exact = False
                        any_p0 = True
                        state["issues"].append("REV-001")
                        findings.append(
                            Finding(
                                rule_id="REV-001",
                                severity=Severity.P0,
                                category="revision_closure",
                                message=(
                                    f"Phantom edit for {cid}: quoted revised text could not be located in v2 manuscript "
                                    f"(anchor_status={v2_chk['status']})."
                                ),
                                file=target_label,
                                line=resp_line,
                                excerpt=q[:180],
                                suggestion=f"Confirm the revision for {cid} was actually committed to the v2 manuscript and update the response quote.",
                                fingerprint=compute_finding_fingerprint("REV-001", f"phantom:{cid}:{q[:80]}"),
                            )
                        )
                    elif v2_chk["status"] == "fuzzy_in_section":
                        # Deep Review fix: Tier 4 fuzzy match -> P1 wording drift warning, NEVER silent PASS!
                        all_exact = False
                        any_p1 = True
                        state["issues"].append("REV-001")
                        state["matched_v2_anchors"].append(v2_chk["anchor"])
                        findings.append(
                            Finding(
                                rule_id="REV-001",
                                severity=Severity.P1,
                                category="revision_closure",
                                message=(
                                    f"Quote drift for {cid}: quoted revision only fuzzy-matched v2 "
                                    f"(confidence={v2_chk['confidence']:.2f}, line {v2_chk['anchor'].get('line', 0)}). "
                                    "Verify the quoted text matches the final v2 wording verbatim."
                                ),
                                file=target_label,
                                line=resp_line,
                                excerpt=q[:180],
                                suggestion="Synchronize the quoted excerpt in the response letter with the exact v2 manuscript text.",
                                anchor=v2_chk["anchor"],
                                fingerprint=compute_finding_fingerprint("REV-001", f"drift:{cid}:{q[:80]}"),
                            )
                        )
                    else:
                        # Exact Tier 1-3 match in v2! Now check unchanged-v1 phantom edit!
                        v1_exact = v1_chk["matched"] and v1_chk["status"] in ("exact_context", "section_exact", "global_exact")
                        if v1_exact and action == "modified":
                            all_exact = False
                            any_p0 = True
                            state["issues"].append("REV-001")
                            findings.append(
                                Finding(
                                    rule_id="REV-001",
                                    severity=Severity.P0,
                                    category="revision_closure",
                                    message=(
                                        f"Unchanged-v1 phantom edit for {cid}: the quoted 'revised' text already existed "
                                        f"verbatim in v1 (line {v1_chk['anchor'].get('line', 0)}) without net modification."
                                    ),
                                    file=target_label,
                                    line=resp_line,
                                    excerpt=q[:180],
                                    suggestion=f"Verify that the promised revision for {cid} was actually edited in v2, or clarify that existing v1 text was cited rather than revised.",
                                    anchor=v2_chk["anchor"],
                                    fingerprint=compute_finding_fingerprint("REV-001", f"unchanged_v1:{cid}:{q[:80]}"),
                                )
                            )
                        else:
                            state["matched_v2_anchors"].append(v2_chk["anchor"])

                if any_p0:
                    unclosed_count += 1
                    state["verification_status"] = "failed_phantom_edit"
                elif any_p1:
                    unclosed_count += 1
                    state["verification_status"] = "warning_quote_drift"
                elif all_exact:
                    verified_count += 1
                    state["verification_status"] = "verified_exact"
            elif blk.get("non_textual_only"):
                # Deep Review fix: abstain cleanly on figure/supplementary/.bib non-textual edits
                abstained_count += 1
                state["verification_status"] = "abstained_non_textual"
            else:
                # No quoted excerpt: check whether referenced sections actually changed between v1 and v2
                ref_secs = blk.get("referenced_sections") or []
                matched_unchanged = []
                matched_changed = []
                for rs in ref_secs:
                    rlow = rs.lower()
                    for skey, sstat in sec_status_map.items():
                        if rlow in skey or skey in rlow:
                            if sstat == "unchanged":
                                matched_unchanged.append(skey)
                            else:
                                matched_changed.append(skey)
                if matched_unchanged and not matched_changed:
                    unclosed_count += 1
                    state["verification_status"] = "failed_unchanged_section"
                    state["issues"].append("REV-001")
                    findings.append(
                        Finding(
                            rule_id="REV-001",
                            severity=Severity.P0,
                            category="revision_closure",
                            message=(
                                f"Claimed edit for {cid} references section(s) {', '.join(matched_unchanged)}, "
                                "which are completely unchanged between v1 and v2."
                            ),
                            file=target_label,
                            line=resp_line,
                            excerpt=blk["response_prose"][:160],
                            suggestion=f"Apply the promised edit in v2 or quote the exact revised passage in the response to {cid}.",
                            fingerprint=compute_finding_fingerprint("REV-001", f"unchanged_sec:{cid}"),
                        )
                    )
                elif matched_changed:
                    verified_count += 1
                    state["verification_status"] = "verified_section_changed"
                else:
                    # Global check: if v1 and v2 are byte-identical, flag phantom edit!
                    v1_all = "\n".join(sl.text for sl in v1_ms.lines)
                    v2_all = "\n".join(sl.text for sl in v2_ms.lines)
                    if canonicalize_text(v1_all) == canonicalize_text(v2_all):
                        unclosed_count += 1
                        state["verification_status"] = "failed_no_v2_change"
                        state["issues"].append("REV-001")
                        findings.append(
                            Finding(
                                rule_id="REV-001",
                                severity=Severity.P0,
                                category="revision_closure",
                                message=f"Response to {cid} claims manuscript edits, but v1 and v2 manuscripts have identical text.",
                                file=target_label,
                                line=resp_line,
                                excerpt=blk["response_prose"][:160],
                                suggestion="Ensure you supplied the updated v2 manuscript file containing the edits.",
                                fingerprint=compute_finding_fingerprint("REV-001", f"no_v2_change:{cid}"),
                            )
                        )
                    else:
                        abstained_count += 1
                        state["verification_status"] = "abstained_no_quote_provided"

        # --- REV-003: Unsubstantiated rebuttal (rebutted_no_change or partial rebuttal part) ---
        if action == "rebutted_no_change":
            stripped_prose = _strip_polite_boilerplate(blk["response_prose"])
            en_w, cjk_c = _count_substantive_units(stripped_prose)
            has_grounding = bool(_SUBSTANTIVE_GROUNDING_RE.search(stripped_prose))
            if (en_w < 12 and cjk_c < 20) and not has_grounding:
                unclosed_count += 1
                state["verification_status"] = "warning_unsubstantiated_rebuttal"
                state["issues"].append("REV-003")
                findings.append(
                    Finding(
                        rule_id="REV-003",
                        severity=Severity.P1,
                        category="revision_closure",
                        message=(
                            f"Rebuttal for {cid} declines manuscript modification without substantive evidence, "
                            "citation, data reference, or methodological justification (beyond polite boilerplate)."
                        ),
                        file=target_label,
                        line=resp_line,
                        excerpt=blk["response_prose"][:160],
                        suggestion="Support the rebuttal with a specific citation, data/control result, or explicit scope limitation.",
                        fingerprint=compute_finding_fingerprint("REV-003", f"unsubstantiated:{cid}"),
                    )
                )
            else:
                verified_count += 1
                state["verification_status"] = "verified_substantiated_rebuttal"

        comment_states.append(state)

    # --- REV-004: Newly introduced audit regressions in v2 (symmetric v1 vs v2 span-first diff!) ---
    if v1_audit_report is None or v2_audit_report is None:
        # Lazy import inside function to avoid circular import with rules.py
        from .rules import audit_manuscript

        aux1 = v1_aux or {}
        aux2 = v2_aux or {}
        if v1_audit_report is None:
            v1_audit_report = audit_manuscript(
                v1_ms,
                profile_name=profile,
                bib_entries=aux1.get("bib_entries"),
                data_claims_path=aux1.get("data_claims_path"),
                recman_bridge_path=aux1.get("recman_bridge_path"),
                claim_graph_path=aux1.get("claim_graph_path"),
                claim_graph_data=aux1.get("claim_graph_data") or aux1.get("claim_graph"),
            )
        if v2_audit_report is None:
            v2_audit_report = audit_manuscript(
                v2_ms,
                profile_name=profile,
                bib_entries=aux2.get("bib_entries"),
                data_claims_path=aux2.get("data_claims_path"),
                recman_bridge_path=aux2.get("recman_bridge_path"),
                claim_graph_path=aux2.get("claim_graph_path"),
                claim_graph_data=aux2.get("claim_graph_data") or aux2.get("claim_graph"),
            )

    def _finding_sig(f: Finding) -> tuple[str, str]:
        if not (f.excerpt or "").strip():
            # Document-level findings (e.g., PRV-002 missing Data Availability) bind to EOF line;
            # compare by (rule_id, message) so editing the last paragraph does not trigger false REV-004.
            return (f.rule_id, canonicalize_text(f.message)[:120].lower())
        if f.fingerprint:
            return (f.rule_id, f.fingerprint)
        return (f.rule_id, canonicalize_text(f.excerpt or f.message)[:100].lower())

    v1_sigs = {_finding_sig(f) for f in v1_audit_report.findings}
    v1_rule_excerpts = {(f.rule_id, canonicalize_text(f.excerpt)[:80].lower()) for f in v1_audit_report.findings if f.excerpt}

    regression_fps: list[str] = []
    for f2 in v2_audit_report.findings:
        if f2.severity not in (Severity.P0, Severity.P1):
            continue
        sig2 = _finding_sig(f2)
        re2 = (f2.rule_id, canonicalize_text(f2.excerpt)[:80].lower()) if f2.excerpt else None
        if sig2 in v1_sigs or (re2 is not None and re2 in v1_rule_excerpts):
            continue
        fp = f2.fingerprint or compute_finding_fingerprint("REV-004", f"{f2.rule_id}:{f2.excerpt[:80]}")
        regression_fps.append(fp)
        findings.append(
            Finding(
                rule_id="REV-004",
                severity=f2.severity,
                category="revision_closure",
                message=(
                    f"Revision introduced a new {f2.severity.value} regression in v2 ({f2.rule_id} at line {f2.line}): "
                    f"{f2.message}"
                ),
                file=f2.file or v2_ms.path,
                line=f2.line,
                excerpt=f2.excerpt[:180],
                suggestion=f2.suggestion or f"Resolve the newly introduced {f2.rule_id} issue in v2 before resubmission.",
                anchor=f2.anchor,
                fingerprint=compute_finding_fingerprint("REV-004", f"{f2.rule_id}:{f2.excerpt[:80]}"),
            )
        )

    total_comments = len(parsed_comments)
    report = AuditReport(
        target=target_label,
        profile=profile,
        findings=findings,
        executed_rules=executed_rules,
        metrics={
            "total_comments": total_comments,
            "verified_closed": verified_count,
            "abstained_manual_check": abstained_count,
            "unclosed_or_flagged": unclosed_count,
            "regressions_introduced": len(regression_fps),
            "v1_findings_total": len(v1_audit_report.findings),
            "v2_findings_total": len(v2_audit_report.findings),
            "round_id": round_id,
        },
    )

    result: dict[str, Any] = {
        "round_id": round_id,
        "summary": {
            "total_comments": total_comments,
            "verified_closed": verified_count,
            "abstained_manual_check": abstained_count,
            "unclosed_or_flagged": unclosed_count,
            "regressions_introduced": len(regression_fps),
            "P0": report.counts["P0"],
            "P1": report.counts["P1"],
            "P2": report.counts["P2"],
        },
        "comment_states": comment_states,
        "regression_fingerprints": regression_fps,
        "report": report,
    }

    if ledger is not None:
        record_closure_round_in_ledger(ledger, round_id, result, owner=owner)

    return result


def render_closure_markdown(closure_result: dict[str, Any], *, lang: str = "en") -> str:
    """Render a clean human-ready Revision Closure Matrix Markdown report."""
    is_zh = lang.lower().startswith("zh")
    sm = closure_result["summary"]
    lines: list[str] = []
    lines.append(f"# {'审稿/导师意见修改闭环核验表' if is_zh else 'Peer-Review & Advisor Revision Closure Matrix'} ({closure_result.get('round_id', 'R1')})\n")
    lines.append(
        f"- **Total Comments**: {sm['total_comments']} | **Verified Closed**: {sm['verified_closed']} | "
        f"**Abstained (Non-Textual / Manual)**: {sm['abstained_manual_check']} | "
        f"**Unclosed / Flagged**: {sm['unclosed_or_flagged']} | **New v2 Regressions**: {sm['regressions_introduced']}"
    )
    lines.append(f"- **Findings**: P0={sm['P0']}, P1={sm['P1']}, P2={sm['P2']}\n")

    lines.append("| ID | Reviewer | Action Claimed | Verification Status | Matched v2 Location | Issues |")
    lines.append("|---|---|---|---|---|---|")
    for st in closure_result.get("comment_states") or []:
        locs = []
        for anc in st.get("matched_v2_anchors") or []:
            sec = anc.get("section") or ""
            ln = anc.get("line") or 0
            locs.append(f"{sec} L{ln}".strip() if sec else f"L{ln}")
        loc_str = "; ".join(locs) if locs else "—"
        iss_str = ", ".join(st.get("issues") or []) or "—"
        lines.append(
            f"| {st['comment_id']} | {st['reviewer']} | `{st['action_claimed']}` | `{st['verification_status']}` | {loc_str} | {iss_str} |"
        )
    lines.append("")

    rep: AuditReport | None = closure_result.get("report")
    if rep and rep.findings:
        lines.append("## Detailed Findings" if not is_zh else "## 详细告警清单")
        for f in rep.sorted_findings():
            lines.append(f"- **[{f.severity.value}] {f.rule_id}** ({f.file}:{f.line}): {f.message}")
            if f.suggestion:
                lines.append(f"  - *Suggestion*: {f.suggestion}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"

"""Deterministic cross-version manuscript comparison engine (v1 vs v2).

Supports comparing any two revisions across `.docx`, `.md`, and `.tex` (including
cross-format pairs such as `draft_v1.md` vs `draft_v2.docx`) without requiring
external diff binaries or uploading unpublished drafts:
1. Section structure & word-count changes (added / removed / modified / unchanged).
2. High-risk quantitative value changes (`n=`, `mean ± SD`, `%`/`pp`, `p`-values,
   SI metrics) grouped by section with exact v1 and v2 line/paragraph excerpts.
3. Citation additions, removals, and epistemic tone shifts on retained citations
   (e.g., an AI edit silently upgrading a cited paper from L4 'may suggest' to L1
   'proved').
4. Ready-to-copy bilingual "Summary of Revisions" Markdown for advisors or co-authors.
"""

from __future__ import annotations

import difflib
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .data_claims import build_data_audit_sheet
from .models import ParsedManuscript
from .reading import EPISTEMIC_RANK, _split_academic_sentences, classify_epistemic_level


def _count_words(text: str) -> int:
    # Count English/alphanumeric words + CJK characters
    en = len(re.findall(r"[A-Za-z0-9]+(?:['\-][A-Za-z0-9]+)*", text))
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    return en + cjk


def _normalize_num_value(raw: str) -> str:
    return re.sub(r"\s+", " ", (raw or "").strip().lower())


def _extract_citation_contexts(ms: ParsedManuscript) -> dict[str, list[dict[str, Any]]]:
    """Map each citekey to its citing sentences, line numbers, and decoded epistemic level."""
    line_map = {(sl.file, sl.line_no): sl.text for sl in ms.lines}
    contexts: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for occ in ms.citations:
        line_txt = line_map.get((occ.file, occ.line_no), "")
        if not line_txt:
            continue
        # Find the specific sentence containing the citation token if multi-sentence paragraph
        chosen_sent = line_txt
        for _, sent in _split_academic_sentences(line_txt):
            if occ.key in sent or occ.raw in sent:
                chosen_sent = sent
                break
        lvl, label, cues = classify_epistemic_level(chosen_sent)
        contexts[occ.key].append(
            {
                "line": occ.line_no,
                "file": occ.file,
                "sentence": chosen_sent[:220],
                "epistemic_level": lvl,
                "epistemic_rank": EPISTEMIC_RANK.get(lvl, 0),
                "cues": cues,
            }
        )
    return contexts


def _section_texts(ms: ParsedManuscript) -> list[tuple[str, str, str]]:
    """Return ordered list of (key, display_title, body_text)."""
    if not ms.sections:
        body = "\n".join(sl.text for sl in ms.lines if not sl.in_code and sl.text.strip())
        return [("document", ms.title or "Document", body)]
    seen_counts: dict[str, int] = {}
    out: list[tuple[str, str, str]] = []
    for sec in ms.sections:
        base_key = sec.normalized or sec.title.lower().strip()
        seen_counts[base_key] = seen_counts.get(base_key, 0) + 1
        key = base_key if seen_counts[base_key] == 1 else f"{base_key}#{seen_counts[base_key]}"
        out.append((key, sec.title, sec.text.strip()))
    return out


def compare_manuscripts(
    old_ms: ParsedManuscript,
    new_ms: ParsedManuscript,
    *,
    old_label: str = "",
    new_label: str = "",
    lang: str = "en",
) -> dict[str, Any]:
    """Compare two manuscript revisions (v1 vs v2) across sections, numbers, and citations."""
    is_zh = lang.lower().startswith("zh")
    lbl_old = old_label or (Path(old_ms.path).name if old_ms.path else "v1")
    lbl_new = new_label or (Path(new_ms.path).name if new_ms.path else "v2")

    # 1. Section structure & word-count changes
    old_secs = _section_texts(old_ms)
    new_secs = _section_texts(new_ms)
    old_sec_map = {k: (t, txt) for k, t, txt in old_secs}
    new_sec_map = {k: (t, txt) for k, t, txt in new_secs}

    ordered_keys: list[str] = []
    for k, _, _ in old_secs:
        if k not in ordered_keys:
            ordered_keys.append(k)
    for k, _, _ in new_secs:
        if k not in ordered_keys:
            ordered_keys.append(k)

    section_changes: list[dict[str, Any]] = []
    for k in ordered_keys:
        in_old = k in old_sec_map
        in_new = k in new_sec_map
        if in_old and not in_new:
            otitle, otxt = old_sec_map[k]
            ow = _count_words(otxt)
            section_changes.append(
                {
                    "section": otitle,
                    "status": "removed",
                    "old_words": ow,
                    "new_words": 0,
                    "word_delta": -ow,
                    "similarity": 0.0,
                }
            )
        elif in_new and not in_old:
            ntitle, ntxt = new_sec_map[k]
            nw = _count_words(ntxt)
            section_changes.append(
                {
                    "section": ntitle,
                    "status": "added",
                    "old_words": 0,
                    "new_words": nw,
                    "word_delta": nw,
                    "similarity": 0.0,
                }
            )
        else:
            otitle, otxt = old_sec_map[k]
            ntitle, ntxt = new_sec_map[k]
            ow = _count_words(otxt)
            nw = _count_words(ntxt)
            if otxt == ntxt:
                sim = 1.0
                status = "unchanged"
            else:
                sim = round(difflib.SequenceMatcher(None, otxt, ntxt).ratio(), 3)
                status = "modified"
            section_changes.append(
                {
                    "section": ntitle or otitle,
                    "status": status,
                    "old_words": ow,
                    "new_words": nw,
                    "word_delta": nw - ow,
                    "similarity": sim,
                }
            )

    # 2. Quantitative value changes (via L0 audit-sheet extraction on both drafts)
    old_sheet = build_data_audit_sheet(old_ms)
    new_sheet = build_data_audit_sheet(new_ms)

    old_by_bucket: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    new_by_bucket: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    def _item_val(it: dict[str, Any]) -> str:
        return str(it.get("value_text") or it.get("value") or "")

    def _item_kind(it: dict[str, Any]) -> str:
        return str(it.get("category") or it.get("kind") or "metric")

    for it in old_sheet.get("items", []):
        old_by_bucket[(it.get("section") or "Body", _item_kind(it))].append(it)
    for it in new_sheet.get("items", []):
        new_by_bucket[(it.get("section") or "Body", _item_kind(it))].append(it)

    numeric_changes: list[dict[str, Any]] = []
    all_buckets = sorted(set(old_by_bucket.keys()) | set(new_by_bucket.keys()))
    for sec_name, kind in all_buckets:
        o_items = old_by_bucket.get((sec_name, kind), [])
        n_items = new_by_bucket.get((sec_name, kind), [])
        o_counter = Counter(_normalize_num_value(_item_val(x)) for x in o_items)
        n_counter = Counter(_normalize_num_value(_item_val(x)) for x in n_items)

        # Remove exact matches first
        common = o_counter & n_counter
        o_rem_counts = o_counter - common
        n_rem_counts = n_counter - common

        o_rem: list[dict[str, Any]] = []
        tmp_o = Counter(o_rem_counts)
        for it in o_items:
            nv = _normalize_num_value(_item_val(it))
            if tmp_o[nv] > 0:
                o_rem.append(it)
                tmp_o[nv] -= 1

        n_rem: list[dict[str, Any]] = []
        tmp_n = Counter(n_rem_counts)
        for it in n_items:
            nv = _normalize_num_value(_item_val(it))
            if tmp_n[nv] > 0:
                n_rem.append(it)
                tmp_n[nv] -= 1

        # Pair up changed values in the same section & kind by textual context similarity
        used_n: set[int] = set()
        for oit in o_rem:
            best_j = -1
            best_sim = -1.0
            for j, nit in enumerate(n_rem):
                if j in used_n:
                    continue
                sim = difflib.SequenceMatcher(
                    None, (oit.get("excerpt") or "").lower(), (nit.get("excerpt") or "").lower()
                ).ratio()
                if sim > best_sim:
                    best_sim = sim
                    best_j = j
            if best_j >= 0 and (best_sim >= 0.35 or (len(o_rem) == 1 and len(n_rem) == 1)):
                nit = n_rem[best_j]
                used_n.add(best_j)
                numeric_changes.append(
                    {
                        "change_type": "changed",
                        "section": sec_name,
                        "kind": kind,
                        "old_value": _item_val(oit),
                        "new_value": _item_val(nit),
                        "old_line": oit["line"],
                        "new_line": nit["line"],
                        "old_excerpt": oit.get("excerpt", ""),
                        "new_excerpt": nit.get("excerpt", ""),
                    }
                )
            else:
                numeric_changes.append(
                    {
                        "change_type": "removed",
                        "section": sec_name,
                        "kind": kind,
                        "old_value": _item_val(oit),
                        "new_value": "",
                        "old_line": oit["line"],
                        "new_line": 0,
                        "old_excerpt": oit.get("excerpt", ""),
                        "new_excerpt": "",
                    }
                )
        for j, nit in enumerate(n_rem):
            if j in used_n:
                continue
            numeric_changes.append(
                {
                    "change_type": "added",
                    "section": sec_name,
                    "kind": kind,
                    "old_value": "",
                    "new_value": _item_val(nit),
                    "old_line": 0,
                    "new_line": nit["line"],
                    "old_excerpt": "",
                    "new_excerpt": nit.get("excerpt", ""),
                }
            )

    # 3. Citation & Epistemic Tone-Shift diff
    old_cites = _extract_citation_contexts(old_ms)
    new_cites = _extract_citation_contexts(new_ms)
    old_keys = set(old_cites.keys())
    new_keys = set(new_cites.keys())

    added_citations = sorted(new_keys - old_keys)
    removed_citations = sorted(old_keys - new_keys)
    retained_citations = sorted(old_keys & new_keys)

    tone_shifts: list[dict[str, Any]] = []
    for key in retained_citations:
        o_list = old_cites[key]
        n_list = new_cites[key]
        o_non_neutral = [c for c in o_list if c["epistemic_rank"] > 0]
        n_non_neutral = [c for c in n_list if c["epistemic_rank"] > 0]
        if not o_non_neutral or not n_non_neutral:
            continue
        # Compare strongest epistemic strength around this citation in v1 vs v2
        o_strong = max(o_non_neutral, key=lambda c: c["epistemic_rank"])
        n_strong = max(n_non_neutral, key=lambda c: c["epistemic_rank"])
        if n_strong["epistemic_rank"] > o_strong["epistemic_rank"]:
            tone_shifts.append(
                {
                    "citekey": key,
                    "direction": "upgraded",
                    "old_level": o_strong["epistemic_level"],
                    "new_level": n_strong["epistemic_level"],
                    "old_line": o_strong["line"],
                    "new_line": n_strong["line"],
                    "old_sentence": o_strong["sentence"],
                    "new_sentence": n_strong["sentence"],
                }
            )
        elif n_strong["epistemic_rank"] < o_strong["epistemic_rank"]:
            tone_shifts.append(
                {
                    "citekey": key,
                    "direction": "softened",
                    "old_level": o_strong["epistemic_level"],
                    "new_level": n_strong["epistemic_level"],
                    "old_line": o_strong["line"],
                    "new_line": n_strong["line"],
                    "old_sentence": o_strong["sentence"],
                    "new_sentence": n_strong["sentence"],
                }
            )

    old_total_words = sum(s["old_words"] for s in section_changes)
    new_total_words = sum(s["new_words"] for s in section_changes)
    upgraded_shifts = [ts for ts in tone_shifts if ts["direction"] == "upgraded"]

    summary = {
        "old_label": lbl_old,
        "new_label": lbl_new,
        "old_format": old_ms.format,
        "new_format": new_ms.format,
        "old_words": old_total_words,
        "new_words": new_total_words,
        "word_delta": new_total_words - old_total_words,
        "sections_modified": sum(1 for s in section_changes if s["status"] in ("modified", "added", "removed")),
        "numbers_changed": sum(1 for n in numeric_changes if n["change_type"] == "changed"),
        "numbers_added": sum(1 for n in numeric_changes if n["change_type"] == "added"),
        "numbers_removed": sum(1 for n in numeric_changes if n["change_type"] == "removed"),
        "citations_added": len(added_citations),
        "citations_removed": len(removed_citations),
        "citation_tone_upgrades": len(upgraded_shifts),
    }

    advisor_md = _render_advisor_summary_markdown(
        summary=summary,
        section_changes=section_changes,
        numeric_changes=numeric_changes,
        added_citations=added_citations,
        removed_citations=removed_citations,
        tone_shifts=tone_shifts,
        is_zh=is_zh,
    )

    return {
        "summary": summary,
        "section_changes": section_changes,
        "numeric_changes": numeric_changes,
        "citations": {
            "added": added_citations,
            "removed": removed_citations,
            "retained_count": len(retained_citations),
            "tone_shifts": tone_shifts,
        },
        "advisor_summary_markdown": advisor_md,
    }


def _render_advisor_summary_markdown(
    *,
    summary: dict[str, Any],
    section_changes: list[dict[str, Any]],
    numeric_changes: list[dict[str, Any]],
    added_citations: list[str],
    removed_citations: list[str],
    tone_shifts: list[dict[str, Any]],
    is_zh: bool,
) -> str:
    """Render a clean, copy-ready Revision Change Summary for advisors or co-authors."""
    delta_sign = "+" if summary["word_delta"] >= 0 else ""
    if is_zh:
        lines = [
            f"# 草稿版本修改说明（`{summary['old_label']}` → `{summary['new_label']}`）",
            "",
            f"- **字数变化**：{summary['old_words']} → {summary['new_words']}（{delta_sign}{summary['word_delta']}）",
            f"- **变动章节**：{summary['sections_modified']} 节 | **数值改动**：{summary['numbers_changed']} 项变更 / +{summary['numbers_added']} 新增 / -{summary['numbers_removed']} 删除",
            f"- **引文变化**：+{summary['citations_added']} 新增 / -{summary['citations_removed']} 删除 | **引用语气升格提醒**：{summary['citation_tone_upgrades']} 处",
            "",
            "## 1. 章节变动概览",
            "",
            "| 章节 | 状态 | 旧稿字数 | 新稿字数 | 差值 |",
            "| :--- | :---: | :---: | :---: | :---: |",
        ]
    else:
        lines = [
            f"# Summary of Manuscript Revisions (`{summary['old_label']}` -> `{summary['new_label']}`)",
            "",
            f"- **Word Count**: {summary['old_words']} -> {summary['new_words']} ({delta_sign}{summary['word_delta']})",
            f"- **Sections Changed**: {summary['sections_modified']} | **Quantitative Changes**: {summary['numbers_changed']} modified / +{summary['numbers_added']} added / -{summary['numbers_removed']} removed",
            f"- **Citations**: +{summary['citations_added']} added / -{summary['citations_removed']} removed | **Epistemic Tone Upgrades**: {summary['citation_tone_upgrades']}",
            "",
            "## 1. Section-Level Changes",
            "",
            "| Section | Status | Old Words | New Words | Delta |",
            "| :--- | :---: | :---: | :---: | :---: |",
        ]

    for sc in section_changes:
        d = f"+{sc['word_delta']}" if sc["word_delta"] > 0 else str(sc["word_delta"])
        lines.append(f"| {sc['section']} | {sc['status']} | {sc['old_words']} | {sc['new_words']} | {d} |")
    lines.append("")

    # 2. Quantitative changes
    lines.append("## 2. 数值与统计指标变动（请重点复核）" if is_zh else "## 2. Quantitative & Statistical Changes (Verify Before Sending)")
    lines.append("")
    if not numeric_changes:
        lines.append("- 未检测到高风险数值变动。" if is_zh else "- No high-risk numerical changes detected.")
    else:
        for nc in numeric_changes:
            old_loc = f"（第 {nc['old_line']} 行）" if is_zh else f"(line {nc['old_line']})"
            new_loc = f"（第 {nc['new_line']} 行）" if is_zh else f"(line {nc['new_line']})"
            if nc["change_type"] == "changed":
                lines.append(
                    f"- **[{'变更' if is_zh else 'CHANGED'} · {nc['section']} · {nc['kind']}]** "
                    f"`{nc['old_value']}` {old_loc} → **`{nc['new_value']}`** {new_loc}"
                )
            elif nc["change_type"] == "added":
                lines.append(
                    f"- **[{'新增' if is_zh else 'ADDED'} · {nc['section']} · {nc['kind']}]** "
                    f"`{nc['new_value']}` {new_loc}"
                )
            else:
                lines.append(
                    f"- **[{'删除' if is_zh else 'REMOVED'} · {nc['section']} · {nc['kind']}]** "
                    f"`{nc['old_value']}` {old_loc}"
                )
    lines.append("")

    # 3. Citation & Tone-Shift Changes
    lines.append("## 3. 引文增删与语气变化" if is_zh else "## 3. Citation & Epistemic Tone Changes")
    lines.append("")
    if added_citations:
        lines.append(
            f"- **{'新增引用' if is_zh else 'Added citations'}**: " + ", ".join(f"`@{k}`" for k in added_citations)
        )
    if removed_citations:
        lines.append(
            f"- **{'移除引用' if is_zh else 'Removed citations'}**: " + ", ".join(f"`@{k}`" for k in removed_citations)
        )
    upgrades = [ts for ts in tone_shifts if ts["direction"] == "upgraded"]
    if upgrades:
        lines.append(
            "- **⚠️ 引用语气升格提醒（请确认是否符合原文献边界）**："
            if is_zh
            else "- **⚠️ Epistemic tone upgrades on retained citations (verify against source paper)**:"
        )
        for ts in upgrades:
            loc_txt = (
                f"第 {ts['old_line']} 行 → 第 {ts['new_line']} 行"
                if is_zh
                else f"line {ts['old_line']} → line {ts['new_line']}"
            )
            lines.append(
                f"  - `@{ts['citekey']}`: **{ts['old_level']} → {ts['new_level']}** ({loc_txt})"
            )
            lines.append(f"    - v1: \"{ts['old_sentence']}\"")
            lines.append(f"    - v2: \"{ts['new_sentence']}\"")
    if not added_citations and not removed_citations and not upgrades:
        lines.append("- 引文列表与语气强度无显著变动。" if is_zh else "- No citation additions, removals, or epistemic upgrades detected.")
    lines.append("")
    return "\n".join(lines)


def render_diff_text(diff_result: dict[str, Any]) -> str:
    """Render concise terminal-friendly diff summary."""
    s = diff_result["summary"]
    delta = f"+{s['word_delta']}" if s["word_delta"] >= 0 else str(s["word_delta"])
    lines = [
        f"PaperRigor Draft Diff | {s['old_label']} ({s['old_format']}) -> {s['new_label']} ({s['new_format']})",
        f"Words: {s['old_words']} -> {s['new_words']} ({delta}) | Sections modified: {s['sections_modified']}",
        f"Numbers: {s['numbers_changed']} changed, +{s['numbers_added']} added, -{s['numbers_removed']} removed",
        f"Citations: +{s['citations_added']} added, -{s['citations_removed']} removed | Tone upgrades: {s['citation_tone_upgrades']}",
        "-" * 78,
    ]
    for nc in diff_result["numeric_changes"]:
        if nc["change_type"] == "changed":
            lines.append(f"[NUM CHANGED] {nc['section']} ({nc['kind']}): {nc['old_value']} (line {nc['old_line']}) -> {nc['new_value']} (line {nc['new_line']})")
        elif nc["change_type"] == "added":
            lines.append(f"[NUM ADDED]   {nc['section']} ({nc['kind']}): {nc['new_value']} (line {nc['new_line']})")
        else:
            lines.append(f"[NUM REMOVED] {nc['section']} ({nc['kind']}): {nc['old_value']} (line {nc['old_line']})")
    for ts in diff_result["citations"]["tone_shifts"]:
        if ts["direction"] == "upgraded":
            lines.append(
                f"[TONE UPGRADE] @{ts['citekey']}: {ts['old_level']} (line {ts['old_line']}) -> {ts['new_level']} (line {ts['new_line']})"
            )
    return "\n".join(lines) + "\n"

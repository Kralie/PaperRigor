"""Multi-paper Reading Synthesis Matrix, Literature Review Outline, and CIT-005 Bridge.

Bridges the empirical gap identified in graduate-student reading research:
students who highlight PDFs or export Zotero notes still struggle to organize
notes across multiple papers into a thematic synthesis matrix and review outline
without losing page provenance, caveats, or epistemic strength calibration.

Strictly deterministic and zero-hallucination:
- Never invents claims, citations, or summaries; organizes only the researcher's
  verified ReadingCards (from PDF extraction, Zotero 7 Markdown exports, or
  Obsidian literature notes) enriched with optional local `.bib` metadata.
- Links PDF papers and corresponding reading notes conservatively even without a
  `.bib` file: preserves every piece of evidence (Zotero links, caveats, page
  anchors, source provenance), never force-merges conflicting or competing
  papers, and surfaces explicit user linking choices when uncertain.
- Exports ready-to-use Synthesis Matrix (Markdown + CSV), Literature Review
  Outline (Markdown), and 3-column `citation_strength.csv` for downstream CIT-005.
"""

from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .models import BibEntry
from .reading import CITATION_STRENGTH_CSV_HEADERS, EPISTEMIC_RANK, ReadingCard

_TAG_RE = re.compile(r"(?:^|\s)#([A-Za-z\u4e00-\u9fff][A-Za-z0-9_\-\u4e00-\u9fff]{1,32})")
_THEME_LINE_RE = re.compile(r"\b(?:theme|topic|group|主题|分类)\s*[:：]\s*([^;\n]+)", re.IGNORECASE)

_COMPACT_AUTHOR_YEAR_RE = re.compile(r"^([a-z]{2,24})((?:19|20)\d{2})([a-z])?$")
_EXTENDED_AUTHOR_YEAR_RE = re.compile(
    r"^([a-z]{2,24})[_\-\s.]*((?:19|20)\d{2})(?:([a-z])(?=$|[_\-\s.])|[_\-\s.].+|[a-z]{2,}.*)$"
)
_GENERIC_STEM_WORDS = frozenset(
    {
        "paper",
        "papers",
        "study",
        "studies",
        "draft",
        "drafts",
        "note",
        "notes",
        "article",
        "document",
        "doc",
        "docs",
        "file",
        "files",
        "review",
        "manuscript",
        "pdf",
        "ref",
        "refs",
        "reference",
        "chapter",
        "report",
        "final",
        "copy",
        "download",
        "supplement",
        "supplementary",
        "appendix",
        "unknown",
        "item",
    }
)
_TITLE_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "these",
        "those",
        "using",
        "based",
        "via",
        "under",
        "over",
        "into",
        "onto",
        "between",
        "through",
        "toward",
        "towards",
        "about",
        "across",
        "within",
        "without",
        "study",
        "studies",
        "paper",
        "analysis",
        "review",
        "method",
        "methods",
        "result",
        "results",
        "abstract",
        "introduction",
        "discussion",
        "conclusion",
        "notes",
        "note",
        "draft",
        "final",
        "pdf",
        "new",
        "novel",
        "high",
        "low",
        "effect",
        "effects",
        "evaluation",
        "characterization",
        "investigation",
        "experimental",
        "preliminary",
        "approach",
        "system",
        "systems",
        "model",
        "models",
        "data",
    }
)
_WORD_TOKEN_RE = re.compile(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}")

_KEEP_SEPARATE_SENTINEL = "__SEPARATE__"

_LAYER_TITLES = {
    "OBSERVATION": ("Empirical Findings & Measurements", "实证观测与测量结果"),
    "STATISTICAL_OR_FIT": ("Statistical Evidence & Model Fits", "统计检验与模型拟合"),
    "EQUATION_OR_METHOD": ("Methods, Equations & Boundary Conditions", "方法、公式与适用条件"),
    "INFERENCE": ("Mechanistic Interpretations & Hypotheses", "机理推断与谨慎假设"),
    "CAPTION_OR_NOTE": ("Figure/Table Evidence & Technical Caveats", "图表证据与技术限定"),
    "EXTRAPOLATION": ("Generalization Claims & Scope Boundaries", "外推主张与边界警示"),
}

_LEVEL_HEDGE_GUIDANCE = {
    "L1": ("Strong confirmation — verify direct proof before citing as established fact", "强证实 — 核实原文有直接实验/证明后再用强断言"),
    "L2": ("Moderate-strong support — safe with 'showed/revealed' under stated scope", "中强支持 — 在原文条件下可用表明/揭示"),
    "L3": ("Conditional indication — keep hedged ('suggested/consistent with')", "中性提示 — 引用时保留提示/相容语气，勿升格为证实"),
    "L4": ("Cautious speculation — keep explicitly hedged ('may/partially accounts for')", "谨慎推测 — 必须保留可能/部分归因措辞"),
    "L5": ("Open hypothesis — cite strictly as unverified hypothesis", "弱猜想 — 仅可作为待验证假设引用"),
    "NEUTRAL": ("Descriptive statement — report faithfully within context", "中性陈述 — 按原文语境客观引述"),
}


def _extract_card_theme(card: ReadingCard) -> str:
    """Extract an explicit user theme/tag from note metadata or fall back to claim layer."""
    for source in (card.user_note, *card.caveats):
        if not source:
            continue
        mt = _THEME_LINE_RE.search(source)
        if mt:
            return mt.group(1).strip()
        mtag = _TAG_RE.search(source)
        if mtag:
            return mtag.group(1).strip()
    return card.claim_layer or "OBSERVATION"


def _clean_md_cell(text: str, limit: int = 180) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip().replace("|", "\\|")
    if len(s) > limit:
        return s[: limit - 1].rstrip() + "…"
    return s


def _source_basename(source_file: str) -> str:
    if not source_file:
        return ""
    s = source_file.strip()
    if s.startswith("<") and s.endswith(">"):
        return s
    return Path(s.replace("\\", "/")).name or s


def _normalize_quote(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip().lower())
    return s.strip("\"'“”‘’()[].,;:")


def _extract_author_year_sig(raw_key: str) -> tuple[str, str, str, bool] | None:
    """Extract (surname, year, suffix, is_compact) from an author+year citekey or PDF stem."""
    if not raw_key or raw_key == "unknown_citekey":
        return None
    rl = raw_key.strip().lower()
    m_comp = _COMPACT_AUTHOR_YEAR_RE.match(rl)
    if m_comp:
        surname, year, suffix = m_comp.group(1), m_comp.group(2), m_comp.group(3) or ""
        if surname in _GENERIC_STEM_WORDS:
            return None
        return (surname, year, suffix, True)
    m_ext = _EXTENDED_AUTHOR_YEAR_RE.match(rl)
    if m_ext:
        surname, year, suffix = m_ext.group(1), m_ext.group(2), m_ext.group(3) or ""
        if surname in _GENERIC_STEM_WORDS:
            return None
        return (surname, year, suffix, False)
    return None


def _key_prefix_match(longer_key: str, shorter_key: str) -> bool:
    """True when longer_key extends shorter_key after a clear token delimiter."""
    if not longer_key or not shorter_key:
        return False
    ll = longer_key.strip().lower()
    sl = shorter_key.strip().lower()
    base_sl = re.sub(r"[_\-\s.]*(?:19|20)?\d+[a-z]?$", "", sl)
    if ll == sl or len(sl) < 4 or sl in _GENERIC_STEM_WORDS or base_sl in _GENERIC_STEM_WORDS:
        return False
    return (
        ll.startswith(sl + "_")
        or ll.startswith(sl + "-")
        or ll.startswith(sl + ".")
        or ll.startswith(sl + " ")
    )


def _informative_title_tokens(titles: set[str], exclude_words: set[str]) -> set[str]:
    tokens: set[str] = set()
    for t in titles:
        if not t:
            continue
        # Strip leading "Author & Coauthor (2024) — " prefix common in Zotero notes
        cleaned = re.sub(r"^[^—–:\n]{2,48}\(\s*(?:19|20)\d{2}[a-z]?\s*\)\s*[—–:\-]\s*", "", t.strip())
        for tok in _WORD_TOKEN_RE.findall(cleaned.lower()):
            if tok in _TITLE_STOPWORDS or tok in exclude_words:
                continue
            tokens.add(tok)
    return tokens


def _count_shared_quotes(quotes_a: list[str], quotes_b: list[str]) -> int:
    if not quotes_a or not quotes_b:
        return 0
    count = 0
    seen_b: set[int] = set()
    for qa in quotes_a:
        if len(qa) < 40:
            continue
        for j, qb in enumerate(quotes_b):
            if j in seen_b or len(qb) < 40:
                continue
            if qa == qb:
                count += 1
                seen_b.add(j)
                break
            if len(qa) >= 55 and len(qb) >= 55 and (qa in qb or qb in qa):
                count += 1
                seen_b.add(j)
                break
    return count


def _resolve_bib_citekey(raw_key: str, bib_map: dict[str, BibEntry]) -> str:
    """Resolve a PDF filename stem (e.g. chen2024_hydrogel) to its canonical .bib citekey (chen2024)."""
    if not raw_key or not bib_map:
        return raw_key
    if raw_key in bib_map:
        return raw_key
    low_map = {k.lower(): k for k in bib_map}
    rl = raw_key.lower()
    if rl in low_map:
        return low_map[rl]
    # Prefix match on stem delimiters: chen2024_hydrogel -> chen2024
    stem_tokens = [t for t in re.split(r"[_\-\s.]+", rl) if t]
    for k_low, orig_k in sorted(low_map.items(), key=lambda kv: len(kv[0]), reverse=True):
        if rl.startswith(k_low + "_") or rl.startswith(k_low + "-") or rl.startswith(k_low + "."):
            return orig_k
        if stem_tokens and stem_tokens[0] == k_low:
            return orig_k
    # Author surname + 4-digit year match against BibTeX entries
    m_year = re.search(r"(19|20)\d{2}", rl)
    if m_year:
        yr = m_year.group(0)
        candidates: list[str] = []
        for orig_k, be in bib_map.items():
            if be.fields.get("year", "").strip() != yr:
                continue
            auth = be.fields.get("author", "").lower()
            first_surname = re.split(r"[,\s]+", auth.split(" and ")[0].strip())[0] if auth else ""
            if first_surname and len(first_surname) >= 3 and first_surname in rl:
                candidates.append(orig_k)
        if len(candidates) == 1:
            return candidates[0]
    return raw_key


def _lookup_user_link(
    raw_key: str,
    source_file: str,
    normalized_links: dict[str, str],
) -> tuple[str | None, bool]:
    """Return (mapped_target_or_none, keep_separate_flag) from explicit user paper_links."""
    if not normalized_links:
        return None, False
    candidates = [raw_key, source_file, _source_basename(source_file)]
    for cand in candidates:
        if not cand:
            continue
        for probe in (cand, cand.lower()):
            if probe in normalized_links:
                target = normalized_links[probe]
                if target in ("", _KEEP_SEPARATE_SENTINEL) or target == raw_key:
                    return None, True
                return target, False
    return None, False


def _resolve_paper_links(
    cards: list[ReadingCard],
    *,
    bib_map: dict[str, BibEntry],
    paper_links: dict[str, str] | None,
    allow_auto_link: bool,
) -> tuple[list[str], dict[str, Any]]:
    """Resolve per-card canonical citekeys conservatively without force-merging.

    Returns (resolved_citekeys_per_card, paper_linking_report).
    """
    normalized_links: dict[str, str] = {}
    if paper_links:
        for k, v in paper_links.items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks:
                normalized_links[ks] = vs
                normalized_links[ks.lower()] = vs

    user_linked_map: dict[tuple[str, str], dict[str, Any]] = {}
    auto_linked: list[dict[str, Any]] = []
    ambiguous_candidates: list[dict[str, Any]] = []
    pinned_separate_keys: set[str] = set()

    # Step 1: Apply explicit user links (Tier 0) and BibTeX resolution (Tier 1a)
    working_keys: list[str] = []
    bib_linked_map: dict[tuple[str, str], set[str]] = defaultdict(set)

    for card in cards:
        raw_ck = (card.citekey or "unknown_citekey").strip() or "unknown_citekey"
        src_base = _source_basename(card.source_file)
        user_target, keep_sep = _lookup_user_link(raw_ck, card.source_file, normalized_links)
        if user_target is not None:
            working_keys.append(user_target)
            entry = user_linked_map.setdefault(
                (raw_ck, user_target),
                {"from_key": raw_ck, "to_key": user_target, "source_files": []},
            )
            if src_base and src_base not in entry["source_files"]:
                entry["source_files"].append(src_base)
            continue
        if keep_sep:
            pinned_separate_keys.add(raw_ck)
            working_keys.append(raw_ck)
            continue

        if allow_auto_link and bib_map and raw_ck != "unknown_citekey":
            bib_ck = _resolve_bib_citekey(raw_ck, bib_map)
            if bib_ck != raw_ck:
                working_keys.append(bib_ck)
                if src_base:
                    bib_linked_map[(raw_ck, bib_ck)].add(src_base)
                continue
        working_keys.append(raw_ck)

    for (from_k, to_k), files in sorted(bib_linked_map.items()):
        auto_linked.append(
            {
                "from_key": from_k,
                "to_key": to_k,
                "source_files": sorted(files),
                "confidence": "high",
                "signals": ["bibtex_match"],
                "reason": f"Matched '{from_k}' to BibTeX entry '@{to_k}'.",
                "reason_zh": f"已通过 BibTeX 将「{from_k}」关联到「@{to_k}」。",
            }
        )

    # Step 2: Build per-key profiles for BibTeX-free conservative linking
    groups: dict[str, dict[str, Any]] = {}
    for card, ck in zip(cards, working_keys):
        g = groups.setdefault(
            ck,
            {
                "key": ck,
                "source_files": set(),
                "is_note_origin": False,
                "is_pdf_origin": False,
                "is_bib_key": ck in bib_map,
                "sig": _extract_author_year_sig(ck),
                "quotes": [],
                "titles": set(),
            },
        )
        sb = _source_basename(card.source_file)
        if sb:
            g["source_files"].add(sb)
            low_sb = sb.lower()
            if low_sb.endswith(".pdf"):
                g["is_pdf_origin"] = True
            else:
                g["is_note_origin"] = True
        if card.zotero_link:
            g["is_note_origin"] = True
        nq = _normalize_quote(card.quote)
        if nq:
            g["quotes"].append(nq)
        if card.title and card.title.strip():
            g["titles"].add(card.title.strip())

    for ck, g in groups.items():
        excl = set()
        if g["sig"]:
            excl.add(g["sig"][0])
        g["title_tokens"] = _informative_title_tokens(g["titles"], excl)

    def _anchor_rank(ck: str) -> tuple[int, int, int, int, str]:
        g = groups[ck]
        if ck == "unknown_citekey":
            return (-1, -1, -1, -999, ck)
        is_compact = 1 if (g["sig"] and g["sig"][3]) else 0
        return (
            1 if g["is_bib_key"] else 0,
            1 if g["is_note_origin"] else 0,
            is_compact,
            -len(ck),
            ck,
        )

    # Step 3: Evaluate candidate pairs (src -> tgt where tgt outranks src)
    group_keys = sorted(groups.keys())
    pair_eval: dict[str, dict[str, list[dict[str, Any]]]] = {
        k: {"corroborated": [], "prefix_only": [], "ambiguous": []} for k in group_keys
    }

    for i, k1 in enumerate(group_keys):
        for k2 in group_keys[i + 1 :]:
            if _anchor_rank(k2) >= _anchor_rank(k1):
                src_k, tgt_k = k1, k2
            else:
                src_k, tgt_k = k2, k1

            if tgt_k == "unknown_citekey":
                continue
            if src_k in pinned_separate_keys or tgt_k in pinned_separate_keys:
                continue

            src = groups[src_k]
            tgt = groups[tgt_k]
            s_sig = src["sig"]
            t_sig = tgt["sig"]

            # Hard signature-conflict guard: distinct authors, years, or a/b suffixes NEVER merge
            if s_sig and t_sig:
                if s_sig[0] != t_sig[0] or s_sig[1] != t_sig[1]:
                    continue
                if s_sig[2] and t_sig[2] and s_sig[2] != t_sig[2]:
                    continue

            same_ay = bool(s_sig and t_sig and s_sig[0] == t_sig[0] and s_sig[1] == t_sig[1])
            same_exact_sig = bool(same_ay and s_sig[2] == t_sig[2])
            suffix_half_match = bool(same_ay and s_sig[2] != t_sig[2])
            prefix_match = _key_prefix_match(src_k, tgt_k) or _key_prefix_match(tgt_k, src_k)
            prefix_or_sig = bool(prefix_match or same_exact_sig)

            shared_q = _count_shared_quotes(src["quotes"], tgt["quotes"])

            s_toks = src["title_tokens"]
            t_toks = tgt["title_tokens"]
            shared_t = len(s_toks & t_toks)
            min_t = min(len(s_toks), len(t_toks))
            union_t = len(s_toks | t_toks)
            containment = (shared_t / min_t) if min_t else 0.0
            jaccard = (shared_t / union_t) if union_t else 0.0
            title_conflict = bool(len(s_toks) >= 3 and len(t_toks) >= 3 and shared_t == 0)

            signals: list[str] = []
            if prefix_or_sig:
                signals.append("author_year_match")
            elif suffix_half_match:
                signals.append("author_year_suffix_uncertain")
            if shared_q >= 1:
                signals.append("verbatim_quote_match")
            if shared_t >= 2:
                signals.append("title_overlap")
            if title_conflict:
                signals.append("title_mismatch")

            info = {
                "from_key": src_k,
                "to_key": tgt_k,
                "signals": signals,
                "shared_quotes": shared_q,
                "shared_title_words": shared_t,
                "title_conflict": title_conflict,
                "prefix_or_sig": prefix_or_sig,
            }

            # Distinct extended stems (e.g. chen2024_part1 vs chen2024_part2) never qualify
            # as uncorroborated prefix_only links to each other; only a strict prefix or a
            # compact anchor key (e.g. chen2024) qualifies for prefix_only auto-linking.
            compact_anchor_link = bool(same_exact_sig and t_sig and t_sig[3])
            strict_prefix_link = bool(prefix_match or compact_anchor_link)

            if not title_conflict and (
                shared_q >= 1
                or (prefix_or_sig and shared_t >= 2)
                or (shared_t >= 4 and containment >= 0.75 and jaccard >= 0.60)
            ):
                pair_eval[src_k]["corroborated"].append(info)
            elif strict_prefix_link and not title_conflict:
                pair_eval[src_k]["prefix_only"].append(info)
            elif (
                (prefix_or_sig and title_conflict)
                or (same_exact_sig and not strict_prefix_link and not title_conflict)
                or (suffix_half_match and not title_conflict)
                or (not title_conflict and shared_t >= 3 and containment >= 0.50)
            ):
                pair_eval[src_k]["ambiguous"].append(info)

    # Step 4: Competition check & conservative 1-to-1 auto-link resolution
    provisional_links: dict[str, tuple[str, dict[str, Any], str]] = {}  # src -> (tgt, info, tier)
    ambiguous_by_src: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for src_k, buckets in pair_eval.items():
        corr = buckets["corroborated"]
        pref = buckets["prefix_only"]
        amb = buckets["ambiguous"]

        if len(corr) == 1:
            provisional_links[src_k] = (corr[0]["to_key"], corr[0], "corroborated")
        elif len(corr) >= 2:
            ambiguous_by_src[src_k].extend(corr)
        elif len(pref) == 1:
            provisional_links[src_k] = (pref[0]["to_key"], pref[0], "prefix_only")
        elif len(pref) >= 2:
            ambiguous_by_src[src_k].extend(pref)
        elif amb:
            ambiguous_by_src[src_k].extend(amb)

    # Many-to-one competition guard: never force-merge competing uncorroborated prefix files
    by_target: dict[str, list[tuple[str, dict[str, Any], str]]] = defaultdict(list)
    for src_k, (tgt_k, info, tier) in provisional_links.items():
        by_target[tgt_k].append((src_k, info, tier))
    all_prefix_sources_by_target: dict[str, set[str]] = defaultdict(set)
    for src_k, buckets in pair_eval.items():
        for info in buckets["prefix_only"]:
            all_prefix_sources_by_target[info["to_key"]].add(src_k)

    final_auto_map: dict[str, tuple[str, dict[str, Any]]] = {}
    for tgt_k, items in by_target.items():
        corr_items = [x for x in items if x[2] == "corroborated"]
        pref_items = [x for x in items if x[2] == "prefix_only"]

        for src_k, info, _ in corr_items:
            final_auto_map[src_k] = (tgt_k, info)

        total_prefix_competitors = len(all_prefix_sources_by_target.get(tgt_k, set()))
        if len(pref_items) == 1 and total_prefix_competitors == 1 and not corr_items:
            src_k, info, _ = pref_items[0]
            final_auto_map[src_k] = (tgt_k, info)
        else:
            # Either >=2 competing prefix-only files, or a prefix-only file competing
            # against an already-corroborated file -> surface as ambiguous choice!
            for src_k, info, _ in pref_items:
                downgraded = dict(info)
                downgraded["signals"] = list(info["signals"]) + ["competing_candidates"]
                ambiguous_by_src[src_k].append(downgraded)

    # Flatten transitive chains safely (A -> B -> C)
    def _resolve_chain(k: str) -> str:
        seen: set[str] = set()
        cur = k
        while cur in final_auto_map and cur not in seen:
            seen.add(cur)
            cur = final_auto_map[cur][0]
        return cur

    # Apply auto-links ONLY when allow_auto_link is True
    resolved_keys = list(working_keys)
    if allow_auto_link and final_auto_map:
        for idx, ck in enumerate(resolved_keys):
            if ck in final_auto_map:
                resolved_keys[idx] = _resolve_chain(ck)

        for src_k in sorted(final_auto_map.keys()):
            tgt_k = _resolve_chain(src_k)
            info = final_auto_map[src_k][1]
            sigs = info["signals"]
            sig_desc_en = ", ".join(sigs)
            sig_desc_zh = "、".join(
                {
                    "author_year_match": "作者+年份前缀一致",
                    "verbatim_quote_match": "原文直引句子完全一致",
                    "title_overlap": "标题关键词高度重合",
                }.get(s, s)
                for s in sigs
            )
            auto_linked.append(
                {
                    "from_key": src_k,
                    "to_key": tgt_k,
                    "source_files": sorted(groups[src_k]["source_files"]),
                    "confidence": "high",
                    "signals": sigs,
                    "reason": f"Auto-linked '{src_k}' to '@{tgt_k}' ({sig_desc_en}).",
                    "reason_zh": f"已将「{src_k}」自动关联到「@{tgt_k}」（依据：{sig_desc_zh}）。",
                }
            )
    elif not allow_auto_link and final_auto_map:
        # User explicitly disabled auto-link: keep separate, and record as optional manual choices
        for src_k, (tgt_k, info) in sorted(final_auto_map.items()):
            ambiguous_by_src[src_k].append(info)

    # Format ambiguous candidates with clear choices
    for src_k in sorted(ambiguous_by_src.keys()):
        if allow_auto_link and src_k in final_auto_map:
            continue
        entries = ambiguous_by_src[src_k]
        cand_keys = sorted({_resolve_chain(e["to_key"]) if allow_auto_link else e["to_key"] for e in entries})
        cand_keys = [ck for ck in cand_keys if ck != src_k]
        if not cand_keys:
            continue
        all_sigs = sorted({s for e in entries for s in e["signals"]})
        if "title_mismatch" in all_sigs:
            reason_en = (
                f"'{src_k}' shares an author/year prefix with {', '.join('@' + c for c in cand_keys)}, "
                "but titles do not match and no verbatim quote is shared; kept separate to avoid false merging."
            )
            reason_zh = (
                f"「{src_k}」与 {', '.join('@' + c for c in cand_keys)} 的作者/年份前缀相同，"
                "但标题不一致且无重合原句；为避免误合并已保持分开，请确认是否手动关联。"
            )
        elif "competing_candidates" in all_sigs:
            reason_en = (
                f"Multiple files match {', '.join('@' + c for c in cand_keys)} without unique quote/title confirmation; "
                f"kept '{src_k}' separate so you can choose."
            )
            reason_zh = (
                f"存在多个文件指向 {', '.join('@' + c for c in cand_keys)} 且缺少唯一原句/标题印证；"
                f"已将「{src_k}」保持分开，请按需手动关联。"
            )
        elif not allow_auto_link:
            reason_en = (
                f"Auto-linking is turned off; '{src_k}' may correspond to {', '.join('@' + c for c in cand_keys)}."
            )
            reason_zh = (
                f"已关闭自动关联；「{src_k}」可能与 {', '.join('@' + c for c in cand_keys)} 为同一篇文献。"
            )
        else:
            reason_en = (
                f"'{src_k}' has partial similarity with {', '.join('@' + c for c in cand_keys)} "
                "but insufficient proof for safe automatic merging; kept separate."
            )
            reason_zh = (
                f"「{src_k}」与 {', '.join('@' + c for c in cand_keys)} 存在部分相似，"
                "但证据不足以安全自动归并，已保持分开供您选择。"
            )
        ambiguous_candidates.append(
            {
                "source_key": src_k,
                "source_files": sorted(groups[src_k]["source_files"]),
                "candidate_keys": cand_keys,
                "signals": all_sigs,
                "reason": reason_en,
                "reason_zh": reason_zh,
                "choices": [f"link_to:{c}" for c in cand_keys] + ["keep_separate"],
            }
        )

    linking_report = {
        "auto_link_enabled": bool(allow_auto_link),
        "auto_linked": auto_linked,
        "user_linked": list(user_linked_map.values()),
        "ambiguous_candidates": ambiguous_candidates,
    }
    return resolved_keys, linking_report


def _ordered_union(first: list[str], second: list[str]) -> list[str]:
    out = list(first)
    seen = {x.strip().lower() for x in out if x and x.strip()}
    for item in second:
        s = (item or "").strip()
        if s and s.lower() not in seen:
            out.append(s)
            seen.add(s.lower())
    return out


def _merge_reading_cards(existing: ReadingCard, incoming: ReadingCard, ck: str) -> ReadingCard:
    """Merge duplicate-quote cards for the same linked paper while preserving ALL evidence."""
    # Prefer the more conservative non-neutral epistemic level so linking never silently upgrades tone
    e1, e2 = existing.epistemic_level, incoming.epistemic_level
    if e1 == "NEUTRAL" and e2 != "NEUTRAL":
        merged_level = e2
    elif e2 == "NEUTRAL" and e1 != "NEUTRAL":
        merged_level = e1
    elif e1 != e2:
        merged_level = min((e1, e2), key=lambda lv: EPISTEMIC_RANK.get(lv, 3))
    else:
        merged_level = e1

    # Prefer a richer title when existing title is missing or shorter
    title = existing.title
    if not title or (incoming.title and len(incoming.title.strip()) > len(title.strip()) and not title.strip()):
        title = incoming.title or title
    elif incoming.title and len(title.strip()) < 10 and len(incoming.title.strip()) >= 10:
        title = incoming.title

    notes_parts = [n.strip() for n in (existing.user_note, incoming.user_note) if n and n.strip()]
    merged_note = ""
    seen_notes: set[str] = set()
    uniq_notes: list[str] = []
    for n in notes_parts:
        if n.lower() not in seen_notes:
            uniq_notes.append(n)
            seen_notes.add(n.lower())
    merged_note = " | ".join(uniq_notes)

    return ReadingCard(
        citekey=ck,
        title=title,
        quote=existing.quote if len(existing.quote) >= len(incoming.quote) else incoming.quote,
        page=existing.page or incoming.page,
        claim_layer=existing.claim_layer if existing.claim_layer != "OBSERVATION" else (incoming.claim_layer or existing.claim_layer),
        epistemic_level=merged_level,
        scope_conditions=_ordered_union(existing.scope_conditions, incoming.scope_conditions),
        caveats=_ordered_union(existing.caveats, incoming.caveats),
        boundary_alerts=_ordered_union(existing.boundary_alerts, incoming.boundary_alerts),
        user_note=merged_note,
        source_file=existing.source_file or incoming.source_file,
        line_no=existing.line_no or incoming.line_no,
        zotero_link=existing.zotero_link or incoming.zotero_link,
        layer=min(existing.layer, incoming.layer) if existing.layer and incoming.layer else (existing.layer or incoming.layer),
        has_direct_quote=existing.has_direct_quote or incoming.has_direct_quote,
    )


def synthesize_reading_cards(
    cards: list[ReadingCard],
    *,
    bib_entries: list[BibEntry] | None = None,
    lang: str = "en",
    paper_links: dict[str, str] | None = None,
    allow_auto_link: bool = True,
) -> dict[str, Any]:
    """Build a multi-paper Synthesis Matrix, Literature Review Outline, and citation_strength.csv."""
    is_zh = lang.lower().startswith("zh")
    bib_map: dict[str, BibEntry] = {e.key: e for e in (bib_entries or [])}

    resolved_keys, paper_linking = _resolve_paper_links(
        cards,
        bib_map=bib_map,
        paper_links=paper_links,
        allow_auto_link=allow_auto_link,
    )

    # Deduplicate identical quotes WITHIN the same linked paper while preserving ALL metadata/evidence
    merged_records: list[tuple[ReadingCard, list[str]]] = []
    seen_card_idx: dict[tuple[str, str], int] = {}
    merged_duplicate_quotes = 0

    for card, ck in zip(cards, resolved_keys):
        norm_q = _normalize_quote(card.quote)
        sig = (ck, norm_q[:160])
        src_name = _source_basename(card.source_file) or card.source_file

        if norm_q and sig in seen_card_idx:
            idx = seen_card_idx[sig]
            prev_card, prev_sources = merged_records[idx]
            combined = _merge_reading_cards(prev_card, card, ck)
            if src_name and src_name not in prev_sources:
                prev_sources.append(src_name)
            merged_records[idx] = (combined, prev_sources)
            merged_duplicate_quotes += 1
            continue

        normalized_card = card
        if ck != card.citekey:
            normalized_card = ReadingCard(
                citekey=ck,
                title=card.title,
                quote=card.quote,
                page=card.page,
                claim_layer=card.claim_layer,
                epistemic_level=card.epistemic_level,
                scope_conditions=list(card.scope_conditions),
                caveats=list(card.caveats),
                boundary_alerts=list(card.boundary_alerts),
                user_note=card.user_note,
                source_file=card.source_file,
                line_no=card.line_no,
                zotero_link=card.zotero_link,
                layer=card.layer,
                has_direct_quote=card.has_direct_quote,
            )
        if norm_q:
            seen_card_idx[sig] = len(merged_records)
        merged_records.append((normalized_card, [src_name] if src_name else []))

    by_paper: dict[str, list[ReadingCard]] = defaultdict(list)
    paper_source_files: dict[str, list[str]] = defaultdict(list)
    by_theme: dict[str, list[ReadingCard]] = defaultdict(list)
    level_counts: dict[str, int] = {"L1": 0, "L2": 0, "L3": 0, "L4": 0, "L5": 0, "NEUTRAL": 0}

    matrix_rows: list[dict[str, Any]] = []
    missing_page_count = 0
    paraphrased_count = 0
    alert_count = 0
    unmatched_bib_keys: set[str] = set()

    for card, src_files in merged_records:
        ck = card.citekey or "unknown_citekey"
        by_paper[ck].append(card)
        for sf in src_files:
            if sf and sf not in paper_source_files[ck]:
                paper_source_files[ck].append(sf)

        theme = _extract_card_theme(card)
        by_theme[theme].append(card)
        level_counts[card.epistemic_level] = level_counts.get(card.epistemic_level, 0) + 1

        if not card.page:
            missing_page_count += 1
        if not card.has_direct_quote:
            paraphrased_count += 1
        if card.boundary_alerts:
            alert_count += len(card.boundary_alerts)

        be = bib_map.get(ck)
        if bib_map and be is None and ck != "unknown_citekey":
            unmatched_bib_keys.add(ck)

        year = be.fields.get("year", "") if be else ""
        if not year:
            sig = _extract_author_year_sig(ck)
            if sig:
                year = sig[1]
        author = be.fields.get("author", "") if be else ""
        title = (be.fields.get("title", "") if be else "") or card.title
        doi = be.fields.get("doi", "") if be else ""

        caveat_parts = _ordered_union(list(card.scope_conditions[:3]), list(card.caveats[:3]))
        if card.user_note and card.user_note.strip() and card.user_note.strip().lower() not in {
            p.strip().lower() for p in caveat_parts
        }:
            caveat_parts.append(card.user_note.strip())
        caveat_summary = "; ".join(c.strip() for c in caveat_parts if c.strip())

        matrix_rows.append(
            {
                "citekey": ck,
                "year": year,
                "author": author,
                "title": title,
                "doi": doi,
                "theme": theme,
                "page": card.page or "",
                "epistemic_level": card.epistemic_level,
                "claim_layer": card.claim_layer,
                "quote": card.quote,
                "has_direct_quote": card.has_direct_quote,
                "caveats": caveat_summary,
                "boundary_alerts": list(card.boundary_alerts),
                "zotero_link": card.zotero_link,
                "source_file": card.source_file,
                "source_files": list(src_files),
            }
        )

    # Build conservative per-paper citation_strength.csv for CIT-005
    strength_buf = io.StringIO()
    sw = csv.DictWriter(strength_buf, fieldnames=CITATION_STRENGTH_CSV_HEADERS)
    sw.writeheader()
    paper_summaries: list[dict[str, Any]] = []

    for ck, pcards in by_paper.items():
        non_neutral = [c.epistemic_level for c in pcards if c.epistemic_level != "NEUTRAL"]
        if non_neutral:
            # Conservative ceiling = most cautious non-neutral level recorded for the paper
            # (prevents silent overclaiming when one sentence is cautious L4/L5)
            max_safe = min(non_neutral, key=lambda lv: EPISTEMIC_RANK[lv])
            strongest = max(non_neutral, key=lambda lv: EPISTEMIC_RANK[lv])
        else:
            max_safe = "L3"
            strongest = "NEUTRAL"

        rep_card = next((c for c in pcards if c.epistemic_level == max_safe), pcards[0])
        note_snippet = f"({rep_card.page}) {rep_card.quote[:140]}" if rep_card.page else rep_card.quote[:140]
        if ck != "unknown_citekey":
            sw.writerow(
                {
                    "citekey": ck,
                    "max_strength": max_safe,
                    "source_quote_or_note": note_snippet,
                }
            )
        be = bib_map.get(ck)
        inferred_year = be.fields.get("year", "") if be else ""
        if not inferred_year:
            sig = _extract_author_year_sig(ck)
            if sig:
                inferred_year = sig[1]
        best_title = (be.fields.get("title", "") if be else "") or next(
            (c.title for c in pcards if c.title), rep_card.title
        )
        paper_summaries.append(
            {
                "citekey": ck,
                "title": best_title,
                "year": inferred_year,
                "card_count": len(pcards),
                "conservative_max_strength": max_safe,
                "strongest_observed": strongest,
                "pages": sorted({c.page for c in pcards if c.page}),
                "source_files": list(paper_source_files.get(ck, [])),
                "zotero_links": sorted({c.zotero_link for c in pcards if c.zotero_link}),
                "alert_count": sum(len(c.boundary_alerts) for c in pcards),
            }
        )

    citation_strength_csv = strength_buf.getvalue()

    # Build Synthesis Matrix CSV
    mcsv_buf = io.StringIO()
    mcols = ["citekey", "year", "theme", "page", "epistemic_level", "claim_layer", "quote", "caveats", "alerts"]
    mw = csv.DictWriter(mcsv_buf, fieldnames=mcols)
    mw.writeheader()
    for r in matrix_rows:
        mw.writerow(
            {
                "citekey": r["citekey"],
                "year": r["year"],
                "theme": r["theme"],
                "page": r["page"],
                "epistemic_level": r["epistemic_level"],
                "claim_layer": r["claim_layer"],
                "quote": r["quote"],
                "caveats": r["caveats"],
                "alerts": " | ".join(r["boundary_alerts"]),
            }
        )
    matrix_csv = mcsv_buf.getvalue()

    # Build Synthesis Matrix Markdown
    if is_zh:
        md_matrix_lines = [
            "## 文献综合矩阵（Synthesis Matrix）",
            "",
            "| Citekey | 年份 | 主题 / 层级 | 页码 | 断言强度 | 原文主张摘录 | 适用条件 / 局限 | 边界提示 |",
            "| :--- | :---: | :--- | :---: | :---: | :--- | :--- | :--- |",
        ]
    else:
        md_matrix_lines = [
            "## Literature Synthesis Matrix",
            "",
            "| Citekey | Year | Theme / Layer | Page | Epistemic | Verbatim Claim Excerpt | Scope / Caveats | Alerts |",
            "| :--- | :---: | :--- | :---: | :---: | :--- | :--- | :--- |",
        ]

    for r in matrix_rows:
        page_disp = r["page"] or ("未标页码" if is_zh else "no page")
        alert_disp = "; ".join(a.split(":", 1)[0] for a in r["boundary_alerts"]) or "—"
        md_matrix_lines.append(
            f"| `@{r['citekey']}` | {r['year'] or '—'} | {_clean_md_cell(r['theme'], 32)} | "
            f"{page_disp} | **{r['epistemic_level']}** | {_clean_md_cell(r['quote'], 140)} | "
            f"{_clean_md_cell(r['caveats'] or '—', 90)} | {alert_disp} |"
        )
    matrix_markdown = "\n".join(md_matrix_lines) + "\n"

    total_unique_cards = len(matrix_rows)

    # Build Literature Review Outline Markdown
    if is_zh:
        outline_lines = [
            "# 文献综述提纲与证据锚定草稿（由精读笔记自动组织）",
            "",
            f"> 共汇总 **{len(by_paper)} 篇文献**、**{total_unique_cards} 条原文摘录**。以下提纲严格保留原始出处、页码与断言强度分级（L1–L5），未自动改写或编造结论。",
            "",
        ]
    else:
        outline_lines = [
            "# Literature Review Outline (Evidence-Anchored from Reading Notes)",
            "",
            f"> Organized **{total_unique_cards} captured excerpt(s)** across **{len(by_paper)} paper(s)**. All quotes, page anchors, and L1–L5 epistemic tags are preserved verbatim without fabricated claims.",
            "",
        ]

    for idx, (theme_key, tcards) in enumerate(by_theme.items(), start=1):
        if theme_key in _LAYER_TITLES:
            en_t, zh_t = _LAYER_TITLES[theme_key]
            heading = zh_t if is_zh else en_t
        else:
            heading = theme_key
        outline_lines.append(f"## {idx}. {heading}")
        outline_lines.append("")
        for c in tcards:
            loc = f", {c.page}" if c.page else (", 页码待补" if is_zh else ", page missing")
            guide_en, guide_zh = _LEVEL_HEDGE_GUIDANCE.get(c.epistemic_level, _LEVEL_HEDGE_GUIDANCE["NEUTRAL"])
            guide = guide_zh if is_zh else guide_en
            quote_mark = "" if c.has_direct_quote else (" [转述笔记，建议核对原句]" if is_zh else " [paraphrased note — verify verbatim quote]")
            outline_lines.append(f"- **[@{c.citekey}{loc}]** `{c.epistemic_level}`{quote_mark}: \"{c.quote}\"")
            outline_lines.append(f"  - {'引用语气提示' if is_zh else 'Citation framing'}: {guide}.")
            if c.scope_conditions or c.caveats:
                cav = "; ".join(_ordered_union(list(c.scope_conditions[:3]), list(c.caveats[:3])))
                outline_lines.append(f"  - {'条件与局限' if is_zh else 'Scope / caveats'}: {cav}")
            if c.zotero_link:
                outline_lines.append(f"  - {'Zotero 原文锚点' if is_zh else 'Zotero anchor'}: {c.zotero_link}")
            if c.boundary_alerts:
                outline_lines.append(f"  - {'精读边界警示' if is_zh else 'Boundary alert'}: {' | '.join(c.boundary_alerts[:2])}")
        outline_lines.append("")

    # Provenance gaps & next-step reminders
    gap_lines: list[str] = []
    if paper_linking["auto_linked"]:
        linked_desc = "; ".join(
            f"{a['from_key']} -> @{a['to_key']}" for a in paper_linking["auto_linked"]
        )
        gap_lines.append(
            f"- 已自动关联同篇 PDF 与笔记（证据均已保留）：{linked_desc}；如属不同文献可关闭自动关联或手动指定 citekey。"
            if is_zh
            else f"- Auto-linked matching files into the same paper (all evidence preserved): {linked_desc}; turn off auto-link or set an explicit paper key to keep separate."
        )
    if paper_linking["ambiguous_candidates"]:
        for amb in paper_linking["ambiguous_candidates"]:
            gap_lines.append(f"- {amb['reason_zh'] if is_zh else amb['reason']}")
    if missing_page_count:
        gap_lines.append(
            f"- {missing_page_count} 条摘录缺少页码标注，写正文前建议回到 PDF 核对页码。"
            if is_zh
            else f"- {missing_page_count} excerpt(s) lack a page number; verify exact page location before citing."
        )
    if paraphrased_count:
        gap_lines.append(
            f"- {paraphrased_count} 条为转述笔记而非原文直引，建议核对原文语气避免转述升格。"
            if is_zh
            else f"- {paraphrased_count} item(s) are paraphrased notes rather than direct quotes; verify original wording."
        )
    if unmatched_bib_keys:
        gap_lines.append(
            f"- 以下 citekey 未在提供的 `.bib` 中找到：{', '.join(sorted(unmatched_bib_keys))}。"
            if is_zh
            else f"- Citekey(s) not found in the supplied `.bib`: {', '.join(sorted(unmatched_bib_keys))}."
        )
    if alert_count:
        gap_lines.append(
            f"- 共检出 {alert_count} 条原文/笔记边界告警（RDG-001..006），综述引用时请保留限定条件。"
            if is_zh
            else f"- {alert_count} reading-boundary alert(s) (RDG-001..006) detected; preserve original qualifiers when citing."
        )

    if gap_lines:
        outline_lines.append("## 核查提醒与出处缺口" if is_zh else "## Provenance Gaps & Verification Reminders")
        outline_lines.append("")
        outline_lines.extend(gap_lines)
        outline_lines.append("")

    outline_lines.append(matrix_markdown.rstrip())
    outline_markdown = "\n".join(outline_lines).rstrip() + "\n"

    clean_gaps = [g.lstrip("- ").strip() for g in gap_lines]
    return {
        "paper_count": len(by_paper),
        "card_count": total_unique_cards,
        "gaps": clean_gaps,
        "paper_linking": paper_linking,
        "summary": {
            "paper_count": len(by_paper),
            "card_count": total_unique_cards,
            "input_card_count": len(cards),
            "merged_duplicate_quotes": merged_duplicate_quotes,
            "theme_count": len(by_theme),
            "epistemic_distribution": level_counts,
            "missing_page_count": missing_page_count,
            "paraphrased_count": paraphrased_count,
            "boundary_alert_count": alert_count,
            "unmatched_bib_keys": sorted(unmatched_bib_keys),
            "auto_linked_count": len(paper_linking["auto_linked"]),
            "user_linked_count": len(paper_linking["user_linked"]),
            "ambiguous_link_count": len(paper_linking["ambiguous_candidates"]),
        },
        "papers": paper_summaries,
        "matrix_rows": matrix_rows,
        "matrix_markdown": matrix_markdown,
        "matrix_csv": matrix_csv,
        "outline_markdown": outline_markdown,
        "citation_strength_csv": citation_strength_csv,
    }

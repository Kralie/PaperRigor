"""Zero-CSV intra-manuscript quantitative consistency auditor (CON-001..CON-003).

Detects high-signal quantitative drift introduced during multi-round drafting or
AI-assisted editing without requiring external CSV tables:
- CON-001: Cross-section overall sample size drift (Abstract / Methods / Results / Conclusion)
  with strict guards for subgroups, cohorts, attrition/exclusions, citations, and simulations.
- CON-002: Same Figure/Table caption vs. main-text citation anchor conflict (n or mean ± SD)
  with SI unit conversion and coarser-precision rounding compatibility.
- CON-003: Repeated inline `pr:metric=` / `pr:claim=` tag drift, or unambiguous single-value
  headline metric drift between Abstract and Results/Conclusion.

Design rule: Precision over recall. Whenever a section or caption contains multiple
distinct values or ambiguous context, abstain cleanly and record the abstention in
`consistency_meta["abstained"]` so unverified items are never misrepresented as passed.
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from .data_claims import (
    UNIT_TABLE,
    _MEAN_SD_RE,
    _PCT_ONLY_RE,
    _SAMPLE_SIZE_PATTERNS,
    _SCALAR_WITH_UNIT_RE,
    check_rounding_match,
    convert_unit,
    extract_typed_from_span,
    normalize_span_for_numbers,
    normalize_unit_key,
)
from .models import CaptionItem, Finding, ParsedManuscript, Severity, SourceLine

# ---------------------------------------------------------------------------
# Guard patterns to avoid false positives on normal multi-group / attrition prose
# ---------------------------------------------------------------------------

_SUBGROUP_RE = re.compile(
    r"\b(?:per\s+(?:group|arm|cohort|condition|batch|class|fold|cluster|site|category|treatment|replicate|subgroup|stratum|set)|"
    r"each\s+(?:group|arm|cohort|condition|batch|class|fold|cluster|site|treatment|subgroup|stratum|set)|"
    r"(?:n\s*=\s*\d+|\d+\s*(?:samples?|patients?|subjects?|participants?|mice|animals?|rats|chips?|devices?|cells?|cases?|specimens?|units?|trials?|observations?))\s+each|"
    r"each\s+(?:with|of|containing|having|comprising|consisting\s+of|assigned|allocated|received)\s+(?:n\s*=\s*)?\d+|"
    r"(?:two|three|four|five|six|seven|eight|\d+)\s+(?:equal(?:ly)?[- ]sized\s+|equal\s+)?(?:groups?|arms?|cohorts?|conditions?|batches?|subsets?|subgroups?|strata)\s+(?:of|with)\s+(?:n\s*=\s*)?\d+|"
    r"(?:divided|split|randomized|randomised|allocated|assigned|stratified|partitioned|grouped)\s+(?:equally\s+|randomly\s+)?into\s+(?:two|three|four|five|six|seven|eight|\d+)\s+(?:equal(?:ly)?[- ]sized\s+|equal\s+)?(?:groups?|arms?|cohorts?|conditions?|subsets?|subgroups?|strata)|"
    r"(?:in|for|of|within)\s+(?:the\s+)?(?:control|treatment|treated|placebo|baseline|reference|intervention|validation|test|training|holdout|pilot|discovery|replication)\s+"
    r"(?:group|arm|cohort|set|split|subset|batch|samples?)?|"
    r"(?:in|for|of|within)\s+(?:the\s+)?[A-Za-z0-9\-]+(?:\s+[A-Za-z0-9\-]+)?\s+(?:group|arm|subgroup|subcohort|stratum|branch|condition)|"
    r"(?:both|either|first|second|third)\s+(?:groups?|arms?|cohorts?|conditions?)|"
    r"(?:group|cohort|arm|cluster|batch|subset|subgroup|subcohort|class|stratum)\s+[A-Z0-9]\b|"
    r"sub-?(?:group|set|cohort|sample)s?|training\s+set|test(?:ing)?\s+set|validation\s+set|"
    r"(?:technical|biological)\s+replicates?|replicates?\s+per|cross[- ]validation|k[- ]?fold|folds?)\b|"
    r"(?:每[个一]?(?:组|臂|批|队列|条件)|各[个]?(?:组|臂)|分组|子组|对照组|实验组|处理组|干预组|测试组|验证组|训练集|测试集|验证集|子集|亚组|独立重复|技术重复|生物重复|批次|每批|折交叉|"
    r"(?:[两二三四五六七八九十\d]+)\s*(?:个)?(?:组|臂|队列|亚组|条件|批次)\s*(?:各|每[组臂个]?)\s*(?:[为有含纳入分配]?\s*)?(?:[nN]\s*=\s*)?\d+|"
    r"(?:随机|平均|均|等量)?分[为成]\s*[两二三四五六七八九十\d]+\s*(?:个)?(?:组|臂|队列|亚组|条件)|"
    r"(?<![地界国方])各\s*(?:[nN]\s*=\s*)?\d+\s*(?:例|名|个|只|份|批|件|颗|台|支|样本|样品|患者|受试者|小鼠|器件|芯片)?|"
    r"[\u4e00-\u9fffA-Za-z0-9]{1,8}(?<!入)(?:组|臂)\s*(?:[（(]\s*(?:[nN]\s*=\s*)?\d+|(?:为|有|含|纳入)?\s*(?:[nN]\s*=\s*)?\d+))",
    re.IGNORECASE,
)

_TOTAL_MARKER_RE = re.compile(
    r"\b(?:total(?:\s+of)?|in\s+total|overall|altogether|combined|pooled|"
    r"entire\s+(?:cohort|sample|dataset)|full\s+(?:cohort|sample)|final\s+(?:cohort|sample)|all\s+\d+)\b|"
    r"(?:总(?:样本量?|样本数|样品数|数|计|共|体)?\s*(?:为|达|=|：|:)?|共(?:纳入|招募|收集|采集|制备|评估|测试|包含|计|有|入组|\s*(?:[nN]\s*=\s*)?\d+)|合计|总共|总体)",
    re.IGNORECASE,
)

_PARTITION_VERB_RE = re.compile(
    r"\b(?:divided|split|randomized|randomised|allocated|assigned|stratified|partitioned|grouped)\s+(?:equally\s+|randomly\s+)?into\b|"
    r"(?:(?:随机|平均|均|等量)?分[为成]|分为|分成)",
    re.IGNORECASE,
)

_MULTI_INDEX_N_RE = re.compile(r"\b[nN]_?[1-9]\s*=")

_ATTRITION_RE = re.compile(
    r"\b(?:exclud(?:ed|ing)|dropp(?:ed|ing)|remov(?:ed|ing)|filter(?:ed|ing)|discard(?:ed|ing)|"
    r"reject(?:ed|ing)|withdr(?:ew|awn)|lost\s+to\s+follow[- ]?up|missing\s+data|failed\s+(?:qc|quality)|"
    r"after\s+(?:qc|quality\s+control|exclu\w+|filter\w+|remov\w+|screen\w+)|"
    r"leaving|remaining|retained|final\s+(?:analytic|valid|included|eligible)|"
    r"initially\s+(?:enrolled|screened|recruited|collected|fabricated|prepared)|"
    r"screened|assessed\s+for\s+eligibility|out\s+of|\d+\s+of\s+(?:the\s+)?\d+|"
    r"of\s+the\s+\d+\s+(?:initial|enrolled|screened|fabricated|prepared|patients|samples|participants|subjects|chips|devices|cells|mice|specimens|cases))\b|"
    r"(?:剔除|排除|去除|删去|脱落|失访|未通过质控|质控后|筛选后|剩余|保留|最终纳入|初筛|最初(?:入组|采集|制备))",
    re.IGNORECASE,
)

_CITATION_CTX_RE = re.compile(
    r"\\cite[a-z]*\*?(?:\[[^\]]*\])*\{[^}]+\}|\[@[^\]]+\]|"
    r"(?<![A-Za-z0-9}\]])\[[1-9][0-9]{0,2}(?:\s*[-–,]\s*[1-9][0-9]{0,2})*\](?!\{)|"
    r"\bet\s+al\.|\b(?:prior|previous|earlier|existing|literature|reported\s+by|compared\s+(?:to|with)\s+[A-Z])|"
    r"(?:前人研究|既往研究|已有文献|文献报道)",
    re.IGNORECASE,
)

_SIM_OR_NON_SAMPLE_N_RE = re.compile(
    r"\b(?:bootstrap(?:ping|ped)?|permutations?|iterations?|epochs?|cycles?|steps?|trials?\s+of\s+monte\s+carlo|"
    r"monte\s+carlo|simulations?\s+runs?|random\s+seeds?|restarts?|layers?|channels?|nodes?|heads?|"
    r"tokens?|features?|parameters?|pixels?|frames?|timepoints?|wavelengths?|frequencies?|harmonics?|"
    r"grid\s+points?|mesh\s+elements?|modes?|polynomial\s+order|order\s+n)\b|"
    r"(?:迭代|轮次|周期|循环|蒙特卡洛|随机种子|特征|参数|像素|帧|通道|层|波段|阶数|网格)",
    re.IGNORECASE,
)

_COMPARISON_OR_DELTA_RE = re.compile(
    r"\b(?:baseline|control|prior|previous|reference|commercial|conventional|benchmark|ablation|without\s+\w+|"
    r"compared\s+(?:to|with)|versus|vs\.?|outperform\w*|improv\w*\s+by|increas\w*\s+by|decreas\w*\s+by|"
    r"reduc\w*\s+by|higher\s+than|lower\s+than|gain\s+of|drop\s+of|delta|difference\s+of|range[ds]?\s+from|between\s+\d)\b|"
    r"(?:基线|对照|传统|现有|相比|对比|优于|提升了|提高了|降低了|减少了|增加了|高于|低于|差值|范围|介于)",
    re.IGNORECASE,
)

_REF_SECTION_NAMES = {
    "references",
    "bibliography",
    "works cited",
    "参考文献",
    "acknowledgments",
    "acknowledgements",
    "致谢",
    "appendix",
    "supplementary",
    "附录",
}

_INLINE_METRIC_OR_CLAIM_TAG_RE = re.compile(
    r"(?:%|<!--)\s*(?:pr|paperrigor):(metric|claim)\s*=\s*([A-Za-z0-9_.\-,\s]+?)(?:-->|$)"
)
_STRIP_PR_TAGS_RE = re.compile(
    r"<!--\s*/?(?:pr|paperrigor):(?:metric|claim|recman|evidence)(?:\s*=.*?)?-->|%\s*(?:pr|paperrigor):(?:metric|claim|recman|evidence)\s*=.*$"
)

# Canonical headline metrics for CON-003 (must have an unambiguous single value per section)
_HEADLINE_METRICS: list[tuple[str, re.Pattern[str], bool]] = [
    # (canonical_name, regex capturing value and optional unit, unitless_allowed)
    (
        "accuracy",
        re.compile(
            r"(?:\b(?:overall\s+|classification\s+|test\s+|mean\s+)?accuracy\b|准确率)"
            r"\s*(?:of|was|reached|achieved|reaches|dropped\s+to|fell\s+to|stood\s+at|is|at|=|:|：|为|达|达到)?\s*"
            r"(\d+(?:\.\d+)?)\s*(%|percent|pp)?",
            re.IGNORECASE,
        ),
        False,
    ),
    (
        "accuracy",
        re.compile(
            r"(\d+(?:\.\d+)?)\s*(%)\s+(?:overall\s+|classification\s+|test\s+|mean\s+)?accuracy\b",
            re.IGNORECASE,
        ),
        False,
    ),
    (
        "auroc",
        re.compile(
            r"\b(?:AUROC|AUC)\b\s*(?:of|was|reached|achieved|is|=|:|：|为|达|达到)?\s*(0?\.\d+|\d+(?:\.\d+)?)\s*(%)?",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "f1_score",
        re.compile(
            r"\b(?:macro[- ]?|weighted[- ]?)?F1(?:[- ]?score|值|分数)?\b\s*(?:of|was|reached|achieved|is|=|:|：|为|达|达到)?\s*(0?\.\d+|\d+(?:\.\d+)?)\s*(%)?",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "sensitivity",
        re.compile(
            r"(?:\b(?:mean\s+|average\s+|benchtop\s+|overall\s+)?sensitivity\b|灵敏度)"
            r"\s*(?:of|was|reached|achieved|is|=|:|：|为|达|达到)?\s*"
            r"(\d+(?:\.\d+)?)\s*(%|mV|uV|µV|V|nA|uA|µA|mA|Hz|kHz|nm|pm)?",
            re.IGNORECASE,
        ),
        False,
    ),
    (
        "rmse",
        re.compile(
            r"\bRMSE\b\s*(?:of|was|reached|is|=|:|：|为|达|达到)?\s*(\d+(?:\.\d+)?)\s*(%|mV|uV|µV|V|mm|cm|m|ms|s|°C|K)?",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "mae",
        re.compile(
            r"\bMAE\b\s*(?:of|was|reached|is|=|:|：|为|达|达到)?\s*(\d+(?:\.\d+)?)\s*(%|mV|uV|µV|V|mm|cm|m|ms|s|°C|K)?",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "r_squared",
        re.compile(
            r"(?:\bR\s*(?:\^?2|²))\s*=\s*(0?\.\d+)",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "efficiency",
        re.compile(
            r"(?:\b(?:power\s+conversion\s+|overall\s+|peak\s+|energy\s+)?efficiency\b|效率)"
            r"\s*(?:of|was|reached|achieved|is|=|:|为|达|达到)?\s*"
            r"(\d+(?:\.\d+)?)\s*(%|percent)",
            re.IGNORECASE,
        ),
        False,
    ),
]


def _split_sentences(text: str) -> list[str]:
    protected = re.compile(
        r"\b(?:Fig|Figs|Eq|Eqs|Ref|Refs|Tab|Sec|No|Vol|Dr|Prof|al|vs|e\.g|i\.e|n\.s|p)\.",
        re.IGNORECASE,
    )
    masked = protected.sub(lambda m: m.group(0).replace(".", "\x00"), text)
    masked = re.sub(r"(?<=\d)\.(?=\d)", "\x00", masked)
    parts = re.split(r"(?<=[.!?])\s+|(?<=[。！？])\s*", masked)
    return [p.replace("\x00", ".").strip() for p in parts if p.replace("\x00", ".").strip()]


def _classify_section_bucket(norm_name: str, title: str) -> str:
    low = f"{norm_name} {title}".lower()
    if any(k in low for k in _REF_SECTION_NAMES):
        return "ignored"
    if "abstract" in low or "摘要" in low:
        return "abstract"
    if any(k in low for k in ("method", "material", "experimental", "setup", "protocol", "方法", "实验")):
        if "result" in low or "结果" in low:
            return "results"
        return "methods"
    if any(k in low for k in ("result", "finding", "evaluation", "结果", "实验结果")):
        return "results"
    if any(k in low for k in ("conclusion", "summary", "结论", "总结")):
        return "conclusion"
    if any(k in low for k in ("discussion", "讨论")):
        return "discussion"
    return "other"


def _build_line_to_bucket(ms: ParsedManuscript) -> dict[tuple[str, int], str]:
    line_bucket: dict[tuple[str, int], str] = {}
    for sec in ms.sections:
        bucket = _classify_section_bucket(sec.normalized, sec.title)
        for sl in sec.lines:
            line_bucket[(sl.file, sl.line_no)] = bucket
    for sl in ms.abstract_lines:
        line_bucket[(sl.file, sl.line_no)] = "abstract"
    return line_bucket


def _extract_attrition_pairs(ms: ParsedManuscript, line_bucket: dict[tuple[str, int], str]) -> set[tuple[int, int]]:
    """Record explicit (initial_n, final_n) attrition/exclusion pairs explained in the manuscript."""
    pairs: set[tuple[int, int]] = set()
    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        if line_bucket.get((sl.file, sl.line_no)) == "ignored":
            continue
        for sent in _split_sentences(sl.text):
            if not _ATTRITION_RE.search(sent):
                continue
            norm = normalize_span_for_numbers(sent)
            nums: list[int] = []
            for m in re.finditer(r"(?<![A-Za-z0-9_.\-])(\d{1,6})(?![A-Za-z0-9_.]|\.\d)", norm):
                v = int(m.group(1))
                if 2 <= v <= 100000 and not (1900 <= v <= 2099):
                    nums.append(v)
            uniq = sorted(set(nums))
            if 2 <= len(uniq) <= 4:
                for i in range(len(uniq)):
                    for j in range(i + 1, len(uniq)):
                        pairs.add((uniq[i], uniq[j]))
                        pairs.add((uniq[j], uniq[i]))
    return pairs


def _local_clause_for_span(text: str, start: int, end: int) -> str:
    """Return the local clause containing [start, end) bounded by punctuation and partition verbs."""
    seps = ",;，；、()（）:："
    left = start
    while left > 0 and text[left - 1] not in seps:
        left -= 1
    right = end
    n = len(text)
    while right < n and text[right] not in seps:
        right += 1
    # Also split at partition verbs ("divided into", "分为", etc.) so a single-clause sentence like
    # "A total of 28 samples were divided into two groups of 14 each" separates total (28) from subgroup (14).
    sub_text = text[left:right]
    rel_s = start - left
    rel_e = end - left
    c_left = 0
    c_right = len(sub_text)
    for pm in _PARTITION_VERB_RE.finditer(sub_text):
        if pm.start() >= rel_e:
            c_right = min(c_right, pm.start())
        elif pm.end() <= rel_s:
            c_left = max(c_left, pm.start())
    return sub_text[c_left:c_right].strip()


def _extract_sample_size_mentions(sentence: str) -> tuple[int | None, list[int]]:
    """Separate an unambiguous overall sample size from per-group/subgroup sample sizes.

    Returns ``(overall_n, subgroup_ns)``:
    - If a sentence explicitly reports BOTH an overall total and per-group splits
      (e.g., ``A total of 30 patients were divided into two groups (n = 15 each)``
      or ``总样本量 n = 30，两组各 15 例`` or ``N = 30 (n = 15 per group)``),
      returns ``(30, [15])`` so overall drift checks stay active while per-group
      allocations never trigger false CON-001 conflicts.
    - If a sentence reports only per-group/subgroup sizes (including equal-sized
      multi-arm splits like ``coated (n = 15) and bare (n = 15)`` or ``两组各 15 例``),
      returns ``(None, [15, ...])``.
    - If a sentence reports a single unqualified overall sample size, returns ``(val, [])``.
    """
    if _ATTRITION_RE.search(sentence) or _CITATION_CTX_RE.search(sentence) or _SIM_OR_NON_SAMPLE_N_RE.search(sentence):
        return None, []
    norm = normalize_span_for_numbers(sentence)
    if re.search(r"\bvs\.?\b|\bversus\b", norm, re.IGNORECASE):
        return None, []

    # Collect all sample-size matches deduplicated by numeric token span (start, end)
    by_num_span: dict[tuple[int, int], tuple[int, int, int, bool]] = {}
    for pat_idx, pat in enumerate(_SAMPLE_SIZE_PATTERNS):
        for m in pat.finditer(norm):
            raw = m.group(1).strip()
            try:
                iv = int(raw)
            except ValueError:
                continue
            if iv < 2 or iv > 10_000_000:
                continue
            ns, ne = m.span(1)
            fs, fe = m.span(0)
            is_upper_n = pat_idx == 0 and norm[fs:fs + 1] == "N"
            prev = by_num_span.get((ns, ne))
            if prev is None:
                by_num_span[(ns, ne)] = (fs, fe, iv, is_upper_n)
            else:
                pfs, pfe, piv, pup = prev
                by_num_span[(ns, ne)] = (min(pfs, fs), max(pfe, fe), piv, pup or is_upper_n)

    if not by_num_span:
        return None, []

    mentions = [
        (fs, fe, iv, is_upper_n)
        for (_ns, _ne), (fs, fe, iv, is_upper_n) in sorted(by_num_span.items(), key=lambda kv: kv[0][0])
    ]

    # Classify each mention locally as total vs subgroup
    has_upper_n = any(is_up for _, _, _, is_up in mentions)
    has_lower_n = any(not is_up for _, _, _, is_up in mentions)
    has_partition_verb = bool(_PARTITION_VERB_RE.search(norm))
    sent_has_subgroup = bool(_SUBGROUP_RE.search(norm)) or bool(_MULTI_INDEX_N_RE.search(norm))

    total_vals: list[int] = []
    sub_vals: list[int] = []
    plain_vals: list[int] = []

    for fs, fe, iv, is_upper_n in mentions:
        clause = _local_clause_for_span(norm, fs, fe)
        local_sub = bool(_SUBGROUP_RE.search(clause)) or bool(_MULTI_INDEX_N_RE.search(clause))
        local_tot = bool(_TOTAL_MARKER_RE.search(clause)) or (
            has_upper_n and has_lower_n and is_upper_n and not local_sub
        )
        # If the same short clause contains both total and subgroup markers (e.g. "total 30 in two groups of 15"),
        # check the immediate window left/right of this specific match.
        if local_sub and local_tot:
            left_win = norm[max(0, fs - 20): fe]
            right_win = norm[fs: min(len(norm), fe + 20)]
            if _SUBGROUP_RE.search(right_win) or _SUBGROUP_RE.search(left_win):
                # Prefer total only if total marker is immediately before this number and subgroup is not
                if _TOTAL_MARKER_RE.search(left_win) and not _SUBGROUP_RE.search(left_win) and not re.search(r"\beach\b|\bper\b|每组|各", right_win, re.IGNORECASE):
                    local_sub = False
                else:
                    local_tot = False
        # APA N = 30 paired with smaller n = 15 in same sentence
        if has_upper_n and has_lower_n and not is_upper_n and not local_tot:
            max_upper = max(v for _, _, v, up in mentions if up)
            if iv < max_upper:
                local_sub = True

        if local_tot and not local_sub:
            total_vals.append(iv)
        elif local_sub:
            sub_vals.append(iv)
        else:
            # Check if immediately preceding a partition verb ("30 patients were divided into two groups of 15")
            if has_partition_verb:
                after_txt = norm[fe:]
                pm = _PARTITION_VERB_RE.search(after_txt)
                if pm is not None and pm.start() <= 40:
                    total_vals.append(iv)
                    continue
            plain_vals.append(iv)

    # Case 1: Unambiguous explicit total present (even alongside per-group splits)
    uniq_tot = sorted(set(total_vals))
    if len(uniq_tot) == 1:
        # Ensure no conflicting larger plain value exists
        tval = uniq_tot[0]
        if not any(pv != tval for pv in plain_vals):
            return tval, sub_vals
        return None, sub_vals

    # Case 2: Sentence is subgroup/multi-group context with no single explicit total
    if sent_has_subgroup or sub_vals:
        all_sub = sub_vals + plain_vals + total_vals
        return None, all_sub

    # Case 3: Multiple distinct non-overlapping sample-size mentions in the same sentence
    # (even when numerically equal, e.g. "hydrogel (n = 15) and bare (n = 15)") -> multi-group split
    if len(mentions) >= 2:
        return None, [iv for _, _, iv, _ in mentions]

    # Case 4: Single unqualified overall sample size
    return mentions[0][2], []


def _extract_unambiguous_sample_size(sentence: str) -> int | None:
    """Return a single unambiguous overall sample size integer from a sentence, or None."""
    overall, _sub = _extract_sample_size_mentions(sentence)
    return overall


def _values_compatible_coarser(
    val_a: str,
    unit_a: str,
    val_b: str,
    unit_b: str,
    *,
    is_difference: bool = False,
) -> tuple[bool, str]:
    """Check whether two numeric strings agree under SI unit conversion and coarser-precision rounding."""
    try:
        dec_a = Decimal(val_a.strip().rstrip("%").replace(",", ""))
        dec_b = Decimal(val_b.strip().rstrip("%").replace(",", ""))
    except Exception:
        return True, "unparseable"

    ua = normalize_unit_key(unit_a)
    ub = normalize_unit_key(unit_b)
    if ua != ub:
        if not ua or not ub:
            # Missing unit on one side: compare only if neither has a scale prefix
            if ua and ua not in ("", "%", "count", "1"):
                return True, "unit_asymmetric_skip"
            if ub and ub not in ("", "%", "count", "1"):
                return True, "unit_asymmetric_skip"
        else:
            conv_a, err = convert_unit(dec_a, unit_a, unit_b, is_difference=is_difference)
            if err or conv_a is None:
                return True, "incompatible_unit_family_skip"
            dec_a = conv_a
            val_a = format(dec_a.normalize(), "f")

    if dec_a == dec_b:
        return True, "exact_equal"

    ok_ab, info_ab = check_rounding_match(dec_a, val_b, rounding_mode="standard", allow_float_eps=True)
    if ok_ab:
        return True, info_ab
    ok_ba, info_ba = check_rounding_match(dec_b, val_a, rounding_mode="standard", allow_float_eps=True)
    if ok_ba:
        return True, info_ba
    return False, f"{val_a} {unit_a} vs {val_b} {unit_b}".strip()


def _audit_con_001(
    ms: ParsedManuscript,
    line_bucket: dict[tuple[str, int], str],
    attrition_pairs: set[tuple[int, int]],
    caption_lines: set[tuple[str, int]],
) -> tuple[list[Finding], list[str], int]:
    """CON-001: Cross-section overall sample size drift."""
    bucket_hits: dict[str, list[tuple[int, SourceLine, str]]] = {
        "abstract": [],
        "methods": [],
        "results": [],
        "conclusion": [],
    }
    bucket_subgroups: dict[str, list[int]] = {
        "abstract": [],
        "methods": [],
        "results": [],
        "conclusion": [],
    }
    abstained: list[str] = []

    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        if (sl.file, sl.line_no) in caption_lines:
            continue
        bucket = line_bucket.get((sl.file, sl.line_no), "other")
        if bucket not in bucket_hits:
            continue
        clean_line = _STRIP_PR_TAGS_RE.sub("", sl.text).strip()
        for sent in _split_sentences(clean_line):
            n_val, sub_vals = _extract_sample_size_mentions(sent)
            if n_val is not None:
                bucket_hits[bucket].append((n_val, sl, sent))
            if sub_vals:
                bucket_subgroups[bucket].extend(sub_vals)

    resolved: dict[str, tuple[int, SourceLine, str]] = {}
    for bucket, hits in bucket_hits.items():
        if not hits:
            if bucket_subgroups[bucket]:
                abstained.append(
                    f"CON-001 distinguished per-group/subgroup sample size(s) "
                    f"{sorted(set(bucket_subgroups[bucket]))} in section '{bucket}' from overall total"
                )
            continue
        uniq = sorted({v for v, _, _ in hits})
        if len(uniq) > 1:
            abstained.append(
                f"CON-001 abstained on section '{bucket}': multiple distinct sample sizes {uniq}"
            )
            continue
        resolved[bucket] = hits[0]

    findings: list[Finding] = []
    checks_run = 0
    ordered_buckets = [b for b in ("abstract", "methods", "results", "conclusion") if b in resolved]
    if len(ordered_buckets) >= 2:
        checks_run = 1
        ref_bucket = ordered_buckets[0]
        ref_val, ref_sl, _ref_sent = resolved[ref_bucket]
        for other_bucket in ordered_buckets[1:]:
            oth_val, oth_sl, oth_sent = resolved[other_bucket]
            if oth_val == ref_val:
                continue
            if (ref_val, oth_val) in attrition_pairs:
                abstained.append(
                    f"CON-001 skipped explained attrition pair ({ref_bucket} n={ref_val} -> {other_bucket} n={oth_val})"
                )
                continue
            sev = Severity.P0 if ref_bucket == "abstract" else Severity.P1
            findings.append(
                Finding(
                    rule_id="CON-001",
                    severity=sev,
                    category="Manuscript Consistency",
                    message=(
                        f"Cross-section sample size conflict: {ref_bucket.capitalize()} reports n={ref_val} "
                        f"({Path(ref_sl.file).name}:{ref_sl.line_no}), whereas {other_bucket.capitalize()} reports n={oth_val}."
                    ),
                    file=oth_sl.file,
                    line=oth_sl.line_no,
                    excerpt=oth_sent[:160],
                    suggestion=(
                        f"Reconcile overall sample size across {ref_bucket.capitalize()} and {other_bucket.capitalize()}, "
                        f"or explicitly state the subgroup/exclusion rationale if {oth_val} is a subset of {ref_val}."
                    ),
                    reference="PaperRigor Zero-CSV Revision Consistency (CON-001)",
                )
            )
    return findings, abstained, checks_run


def _caption_anchor_regex(cap: CaptionItem, seq_num: int) -> tuple[str, re.Pattern[str]]:
    """Build a high-precision regex matching body references to this specific Figure/Table."""
    num = cap.number.strip() or str(seq_num)
    pats: list[str] = []
    if cap.label:
        esc = re.escape(cap.label)
        pats.append(rf"\\(?:ref|autoref|cref|Cref|figref|tabref)\{{{esc}\}}")
    if cap.kind == "figure":
        pats.append(rf"\b(?:Fig\.?|Figure)\s*{re.escape(num)}(?![0-9A-Za-z])")
        pats.append(rf"图\s*{re.escape(num)}(?![0-9])")
        display = f"Figure {num}" + (f" ({cap.label})" if cap.label else "")
    else:
        pats.append(rf"\b(?:Tab\.?|Table)\s*{re.escape(num)}(?![0-9A-Za-z])")
        pats.append(rf"表\s*{re.escape(num)}(?![0-9])")
        display = f"Table {num}" + (f" ({cap.label})" if cap.label else "")
    return display, re.compile("|".join(pats))


def _any_other_anchor_pat(cap: CaptionItem, seq_num: int) -> re.Pattern[str]:
    num = cap.number.strip() or str(seq_num)
    if cap.kind == "figure":
        return re.compile(rf"(?:\b(?:Fig\.?|Figure)\s*(?!{re.escape(num)}\b)\d+|图\s*(?!{re.escape(num)}(?![0-9]))\d+)")
    return re.compile(rf"(?:\b(?:Tab\.?|Table)\s*(?!{re.escape(num)}\b)\d+|表\s*(?!{re.escape(num)}(?![0-9]))\d+)")


def _audit_con_002(
    ms: ParsedManuscript,
    line_bucket: dict[tuple[str, int], str],
    attrition_pairs: set[tuple[int, int]],
) -> tuple[list[Finding], list[str], int]:
    """CON-002: Same Figure/Table caption vs. main-text metric conflict."""
    findings: list[Finding] = []
    abstained: list[str] = []
    checks_run = 0
    if not ms.captions:
        return findings, abstained, checks_run

    caption_locs = {(c.file, c.line_no) for c in ms.captions}
    fig_seq = 0
    tab_seq = 0

    for cap in ms.captions:
        if cap.kind == "figure":
            fig_seq += 1
            seq_num = fig_seq
        else:
            tab_seq += 1
            seq_num = tab_seq

        display, anchor_re = _caption_anchor_regex(cap, seq_num)
        other_re = _any_other_anchor_pat(cap, seq_num)

        cap_norm = normalize_span_for_numbers(cap.text)
        # Extract unambiguous sample size from caption
        cap_n_vals: set[int] = set()
        if not _SUBGROUP_RE.search(cap.text) and not _ATTRITION_RE.search(cap.text):
            for pat in _SAMPLE_SIZE_PATTERNS:
                for m in pat.finditer(cap_norm):
                    try:
                        iv = int(m.group(1))
                        if 2 <= iv <= 10_000_000:
                            cap_n_vals.add(iv)
                    except ValueError:
                        pass
        cap_n: int | None = None
        if len(cap_n_vals) == 1:
            cap_n = next(iter(cap_n_vals))
        elif len(cap_n_vals) > 1:
            abstained.append(f"CON-002 abstained on {display} caption n: multiple values {sorted(cap_n_vals)}")

        # Extract unambiguous mean ± SD from caption
        cap_msd_hits = list(_MEAN_SD_RE.finditer(cap_norm))
        cap_msd: tuple[str, str, str] | None = None
        if len(cap_msd_hits) == 1:
            m0 = cap_msd_hits[0]
            cap_msd = (m0.group(1), m0.group(2), m0.group(3) or "")
        elif len(cap_msd_hits) > 1:
            abstained.append(f"CON-002 abstained on {display} caption mean±SD: {len(cap_msd_hits)} candidates")

        if cap_n is None and cap_msd is None:
            continue

        # Scan body sentences explicitly citing this Figure/Table
        for sl in ms.lines:
            if sl.in_code or sl.in_math:
                continue
            if (sl.file, sl.line_no) in caption_locs:
                continue
            if line_bucket.get((sl.file, sl.line_no)) == "ignored":
                continue
            if not anchor_re.search(sl.text):
                continue
            for sent in _split_sentences(sl.text):
                if not anchor_re.search(sent):
                    continue
                # Abstain if sentence cites multiple figures/tables or subpanels (e.g. Fig. 2a and Fig. 2b)
                if other_re.search(sent):
                    continue
                if re.search(r"\b(?:Fig\.?|Figure)\s*\d+\s*[a-f]\b", sent) and re.search(
                    r"\b(?:and|,)\s*(?:Fig\.?|Figure)?\s*\d*\s*[b-f]\b", sent
                ):
                    continue

                if cap_n is not None:
                    body_n = _extract_unambiguous_sample_size(sent)
                    if body_n is not None:
                        checks_run += 1
                        if body_n != cap_n and (cap_n, body_n) not in attrition_pairs:
                            findings.append(
                                Finding(
                                    rule_id="CON-002",
                                    severity=Severity.P0,
                                    category="Manuscript Consistency",
                                    message=(
                                        f"Caption-vs-text sample size conflict for {display}: caption ({Path(cap.file).name}:{cap.line_no}) "
                                        f"states n={cap_n}, whereas main text states n={body_n}."
                                    ),
                                    file=sl.file,
                                    line=sl.line_no,
                                    excerpt=sent[:160],
                                    suggestion=f"Synchronize sample size n between {display} caption and the narrative.",
                                    reference="PaperRigor Zero-CSV Revision Consistency (CON-002)",
                                )
                            )

                if cap_msd is not None:
                    sent_norm = normalize_span_for_numbers(sent)
                    body_msd_hits = list(_MEAN_SD_RE.finditer(sent_norm))
                    if len(body_msd_hits) == 1:
                        bm = body_msd_hits[0]
                        b_mean, b_sd, b_unit = bm.group(1), bm.group(2), bm.group(3) or ""
                        c_mean, c_sd, c_unit = cap_msd
                        # Require compatible unit family (if units present on either side, both must share family)
                        cu_key = normalize_unit_key(c_unit)
                        bu_key = normalize_unit_key(b_unit)
                        if cu_key and bu_key:
                            cfam = UNIT_TABLE.get(cu_key, (None,))[0]
                            bfam = UNIT_TABLE.get(bu_key, (None,))[0]
                            if cfam is None or bfam is None or cfam != bfam:
                                continue
                        elif bool(cu_key) != bool(bu_key):
                            continue
                        checks_run += 1
                        ok_m, _ = _values_compatible_coarser(c_mean, c_unit, b_mean, b_unit, is_difference=False)
                        ok_s, _ = _values_compatible_coarser(c_sd, c_unit, b_sd, b_unit, is_difference=True)
                        if not (ok_m and ok_s):
                            findings.append(
                                Finding(
                                    rule_id="CON-002",
                                    severity=Severity.P0,
                                    category="Manuscript Consistency",
                                    message=(
                                        f"Caption-vs-text metric conflict for {display}: caption ({Path(cap.file).name}:{cap.line_no}) "
                                        f"states {c_mean} ± {c_sd} {c_unit}".strip()
                                        + f", whereas main text states {b_mean} ± {b_sd} {b_unit}".strip()
                                        + "."
                                    ),
                                    file=sl.file,
                                    line=sl.line_no,
                                    excerpt=sent[:160],
                                    suggestion=f"Update {display} caption or main text so mean ± SD matches the same source run.",
                                    reference="PaperRigor Zero-CSV Revision Consistency (CON-002)",
                                )
                            )
                    elif len(body_msd_hits) > 1:
                        abstained.append(
                            f"CON-002 abstained on {display} body line {Path(sl.file).name}:{sl.line_no}: {len(body_msd_hits)} mean±SD candidates"
                        )

    return findings, abstained, checks_run


def _extract_tagged_candidates_by_kind(span: str) -> dict[str, tuple[int, dict[str, str]]]:
    """Extract unambiguous typed constructs from a tagged segment, with rightmost match offset."""
    cleaned = _STRIP_PR_TAGS_RE.sub("", span).strip()
    if not cleaned:
        return {}
    out: dict[str, tuple[int, dict[str, str]]] = {}
    for op_kind in ("mean_sd", "pct", "count", "scalar"):
        st, cands = extract_typed_from_span(cleaned, op_kind)
        if st == "ok" and cands:
            c0 = {k: str(v) for k, v in cands[0].items()}
            # Locate rightmost occurrence of the primary number to measure proximity to tag
            key_val = c0.get("mean") or c0.get("pct") or c0.get("value") or ""
            pos = cleaned.rfind(key_val) if key_val else -1
            out[op_kind] = (pos, c0)
    return out


def _audit_con_003(
    ms: ParsedManuscript,
    line_bucket: dict[tuple[str, int], str],
) -> tuple[list[Finding], list[str], int]:
    """CON-003: Repeated pr:metric=/pr:claim= tag drift & unambiguous Abstract vs Results/Conclusion headline metric drift."""
    findings: list[Finding] = []
    abstained: list[str] = []
    checks_run = 0

    # Part A: Repeated explicit tags (`pr:metric=KEY` or `pr:claim=ID`)
    tag_occurrences: dict[str, list[tuple[SourceLine, dict[str, tuple[int, dict[str, str]]]]]] = {}
    for sl in ms.lines:
        if sl.in_code:
            continue
        matches = list(_INLINE_METRIC_OR_CLAIM_TAG_RE.finditer(sl.raw_text))
        for idx, m in enumerate(matches):
            kind_tag = m.group(1).lower()
            ids = [t for t in re.split(r"[,\s]+", m.group(2).strip()) if t]
            if len(ids) != 1:
                continue  # Multi-ID single comment tags are checked by DAT-001..006 / metrics.json
            tag_key = f"{kind_tag}:{ids[0]}"
            is_md_comment = m.group(0).lstrip().startswith("<!--")
            next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(sl.raw_text)
            after_slice = sl.raw_text[m.end() : next_start]
            close_m = (
                re.search(rf"<!--\s*/(?:pr|paperrigor):{re.escape(kind_tag)}\s*-->", after_slice)
                if is_md_comment
                else None
            )
            if close_m is not None:
                seg = _STRIP_PR_TAGS_RE.sub("", after_slice[: close_m.start()]).strip()
            else:
                prev_end = matches[idx - 1].end() if idx > 0 else 0
                raw_before = sl.raw_text[prev_end : m.start()]
                after_clean = _STRIP_PR_TAGS_RE.sub("", after_slice).strip()
                if is_md_comment and re.search(r"[.!?。！？;；]\s*$", raw_before) and re.search(r"\d", after_clean):
                    sents_after = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", after_clean) if s.strip()]
                    seg = sents_after[0] if sents_after else after_clean
                else:
                    seg = _STRIP_PR_TAGS_RE.sub("", raw_before).strip()
                    if not seg:
                        seg = after_clean
                    if is_md_comment and seg:
                        sents = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", seg) if s.strip()]
                        if len(sents) > 1:
                            for s in reversed(sents):
                                if re.search(r"\d", s):
                                    seg = s
                                    break
            by_kind = _extract_tagged_candidates_by_kind(seg)
            if by_kind:
                tag_occurrences.setdefault(tag_key, []).append((sl, by_kind))

    for tag_key, occs in tag_occurrences.items():
        if len(occs) < 2:
            continue
        first_sl, first_map = occs[0]
        for oth_sl, oth_map in occs[1:]:
            common_kinds = [k for k in ("mean_sd", "pct", "count", "scalar") if k in first_map and k in oth_map]
            if not common_kinds:
                continue
            # Prefer the shared construct closest to the inline tag (highest offset in segment)
            chosen_kind = max(common_kinds, key=lambda k: (first_map[k][0] + oth_map[k][0], -("mean_sd", "pct", "count", "scalar").index(k)))
            first_cand = first_map[chosen_kind][1]
            oth_cand = oth_map[chosen_kind][1]
            checks_run += 1
            if chosen_kind == "mean_sd":
                ok_m, _ = _values_compatible_coarser(
                    first_cand["mean"], first_cand.get("unit", ""), oth_cand["mean"], oth_cand.get("unit", "")
                )
                ok_s, _ = _values_compatible_coarser(
                    first_cand["sd"], first_cand.get("unit", ""), oth_cand["sd"], oth_cand.get("unit", ""), is_difference=True
                )
                ok = ok_m and ok_s
                v1 = f"{first_cand['mean']} ± {first_cand['sd']} {first_cand.get('unit', '')}".strip()
                v2 = f"{oth_cand['mean']} ± {oth_cand['sd']} {oth_cand.get('unit', '')}".strip()
            elif chosen_kind == "pct":
                ok, _ = _values_compatible_coarser(first_cand["pct"], "%", oth_cand["pct"], "%")
                v1, v2 = f"{first_cand['pct']}%", f"{oth_cand['pct']}%"
            elif chosen_kind == "count":
                ok = first_cand["value"] == oth_cand["value"]
                v1, v2 = f"n={first_cand['value']}", f"n={oth_cand['value']}"
            else:
                ok, _ = _values_compatible_coarser(
                    first_cand["value"], first_cand.get("unit", ""), oth_cand["value"], oth_cand.get("unit", "")
                )
                v1 = f"{first_cand['value']} {first_cand.get('unit', '')}".strip()
                v2 = f"{oth_cand['value']} {oth_cand.get('unit', '')}".strip()
            if not ok:
                findings.append(
                    Finding(
                        rule_id="CON-003",
                        severity=Severity.P0,
                        category="Manuscript Consistency",
                        message=(
                            f"Repeated tag '{tag_key}' reports conflicting values across manuscript: "
                            f"'{v1}' ({Path(first_sl.file).name}:{first_sl.line_no}) vs. '{v2}' ({Path(oth_sl.file).name}:{oth_sl.line_no})."
                        ),
                        file=oth_sl.file,
                        line=oth_sl.line_no,
                        excerpt=oth_sl.text[:160],
                        suggestion=f"Synchronize all occurrences tagged '{tag_key}' to the same verified value.",
                        reference="PaperRigor Zero-CSV Revision Consistency (CON-003)",
                    )
                )

    # Part B: Unambiguous headline metric drift between Abstract and Results/Conclusion
    # Collect per (bucket, metric_name) -> list[(val, unit, SourceLine, sent)]
    metric_hits: dict[tuple[str, str], list[tuple[str, str, SourceLine, str]]] = {}
    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        bucket = line_bucket.get((sl.file, sl.line_no), "other")
        if bucket not in ("abstract", "results", "conclusion"):
            continue
        clean_line = _STRIP_PR_TAGS_RE.sub("", sl.text).strip()
        for sent in _split_sentences(clean_line):
            if _CITATION_CTX_RE.search(sent) or _COMPARISON_OR_DELTA_RE.search(sent) or _SUBGROUP_RE.search(sent):
                continue
            norm = normalize_span_for_numbers(sent)
            for m_name, m_re, unitless_ok in _HEADLINE_METRICS:
                matches = list(m_re.finditer(norm))
                if not matches:
                    continue
                for mm in matches:
                    val = mm.group(1)
                    unit = (mm.group(2) if mm.lastindex and mm.lastindex >= 2 and mm.group(2) else "") or ""
                    if not unit and not unitless_ok:
                        continue
                    metric_hits.setdefault((bucket, m_name), []).append((val, unit, sl, sent))

    for m_name in dict.fromkeys(name for name, _, _ in _HEADLINE_METRICS):
        abs_list = metric_hits.get(("abstract", m_name), [])
        if not abs_list:
            continue
        abs_distinct = {(v, normalize_unit_key(u)) for v, u, _, _ in abs_list}
        if len(abs_distinct) > 1:
            abstained.append(f"CON-003 abstained on Abstract '{m_name}': multiple values")
            continue
        a_val, a_unit, a_sl, _a_sent = abs_list[0]

        for target_bucket in ("results", "conclusion"):
            tgt_list = metric_hits.get((target_bucket, m_name), [])
            if not tgt_list:
                continue
            tgt_distinct = {(v, normalize_unit_key(u)) for v, u, _, _ in tgt_list}
            if len(tgt_distinct) > 1:
                abstained.append(f"CON-003 abstained on {target_bucket.capitalize()} '{m_name}': multiple values")
                continue
            t_val, t_unit, t_sl, t_sent = tgt_list[0]
            # Verify compatible units before flagging
            ak = normalize_unit_key(a_unit)
            tk = normalize_unit_key(t_unit)
            if ak != tk:
                if bool(ak) != bool(tk):
                    continue
                af = UNIT_TABLE.get(ak, (None,))[0]
                tf = UNIT_TABLE.get(tk, (None,))[0]
                if af is None or tf is None or af != tf:
                    continue
            checks_run += 1
            ok, _ = _values_compatible_coarser(a_val, a_unit, t_val, t_unit)
            if not ok:
                findings.append(
                    Finding(
                        rule_id="CON-003",
                        severity=Severity.P1,
                        category="Manuscript Consistency",
                        message=(
                            f"Headline '{m_name}' drift: Abstract ({Path(a_sl.file).name}:{a_sl.line_no}) states "
                            f"{a_val}{a_unit}, whereas {target_bucket.capitalize()} states {t_val}{t_unit}."
                        ),
                        file=t_sl.file,
                        line=t_sl.line_no,
                        excerpt=t_sent[:160],
                        suggestion=(
                            f"Confirm whether Abstract and {target_bucket.capitalize()} refer to the same run for '{m_name}'; "
                            f"if they describe different conditions/splits, state the scope explicitly."
                        ),
                        reference="PaperRigor Zero-CSV Revision Consistency (CON-003)",
                    )
                )

    return findings, abstained, checks_run


_CON004_POS_RE = re.compile(
    r"\b(?:significantly\s+(?:improv\w*|increas\w*|enhanc\w*|reduc\w*|outperform\w*|exceed\w*|higher|lower|better|faster)|"
    r"statistically\s+significant\s+(?:improvement|increase|reduction|gain|difference|effect)|"
    r"substantially\s+(?:improv\w*|outperform\w*|increas\w*|reduc\w*)|"
    r"clearly\s+(?:outperform\w*|improv\w*|demonstrat\w*))\b|"
    r"(?:显著(?:提高|提升|降低|改善|优于|增加|减少)|具有统计学意义的(?:改善|提升|差异))",
    re.IGNORECASE,
)

_CON004_NULL_RE = re.compile(
    r"\b(?:no\s+statistically\s+significant\s+(?:difference|improvement|effect|change|gain)|"
    r"no\s+significant\s+(?:difference|improvement|effect|change|gain|benefit)|"
    r"not\s+statistically\s+significant|"
    r"did\s+not\s+(?:significantly\s+)?(?:improve|differ|outperform|reach\s+(?:statistical\s+)?significance)|"
    r"failed\s+to\s+reach\s+(?:statistical\s+)?significance|"
    r"p\s*[=>]\s*0?\.(?:0[6-9]|[1-9]\d*))\b|"
    r"(?:无(?:统计学)?显著(?:性)?差异|未达到?(?:统计学)?显著(?:性)?水平|没有显著(?:改善|提升|差异))",
    re.IGNORECASE,
)

_CON004_EXCLUSION_RE = re.compile(
    r"\b(?:limitation|future\s+work|baseline|ablation|control\s+group|placebo|without\s+\w+|"
    r"sensitivity\s+analysis|subgroup|secondary\s+outcome|exploratory|adverse|toxicity|"
    r"in\s+contrast|however|whereas|although|except|unlike|prior\s+work|previous\s+stud\w+)\b|"
    r"(?:局限性|未来工作|基线|消融|对照组|敏感性分析|亚组|次要终点|不良反应|然而|但是|相反|不同于)",
    re.IGNORECASE,
)

_CON004_STOP = frozenset({
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are", "our",
    "model", "method", "approach", "system", "study", "paper", "result", "results",
    "significant", "significantly", "statistically", "difference", "effect", "change",
    "higher", "lower", "better", "improved", "improvement", "increase", "reduction",
    "compared", "between", "across", "showed", "found", "observed", "demonstrated",
    "data", "analysis", "group", "groups", "table", "figure", "section", "value",
})

_CON004_TOK_RE = re.compile(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}")


def _con004_domain_tokens(text: str) -> set[str]:
    return {t for t in _CON004_TOK_RE.findall(text.lower()) if t not in _CON004_STOP}


def _audit_con_004(
    ms: ParsedManuscript,
    line_bucket: dict[tuple[str, int], str],
) -> tuple[list[Finding], list[str], int]:
    """CON-004 (P2 advisory): Abstract/Conclusion positive headline vs. Results null/non-significant finding."""
    findings: list[Finding] = []
    abstained: list[str] = []
    checks_run = 0

    # Identify sentences in Abstract/Conclusion vs Results (excluding Limitations/Future Work)
    pos_claims: list[tuple[SourceLine, str, set[str], str]] = []
    null_results: list[tuple[SourceLine, str, set[str]]] = []

    sec_title_map: dict[tuple[str, int], str] = {}
    for sec in ms.sections:
        for sl in sec.lines:
            sec_title_map[(sl.file, sl.line_no)] = sec.title.lower()

    for sl in ms.lines:
        if sl.in_code or not sl.text.strip():
            continue
        sec_title = sec_title_map.get((sl.file, sl.line_no), "")
        if any(k in sec_title for k in ("limitation", "future", "reference", "acknowledg", "局限", "参考")):
            continue
        bucket = line_bucket.get((sl.file, sl.line_no), "")
        if bucket not in ("abstract", "conclusion", "results"):
            continue

        # Split into sentences cleanly
        for sent in re.split(r"(?<=[.!?。！？])\s+", sl.text):
            sent = sent.strip()
            if len(sent) < 20:
                continue
            if _CON004_EXCLUSION_RE.search(sent):
                continue
            if bucket in ("abstract", "conclusion") and _CON004_POS_RE.search(sent) and not _CON004_NULL_RE.search(sent):
                toks = _con004_domain_tokens(sent)
                if len(toks) >= 2:
                    pos_claims.append((sl, sent, toks, bucket))
            elif bucket == "results" and _CON004_NULL_RE.search(sent):
                toks = _con004_domain_tokens(sent)
                if len(toks) >= 2:
                    null_results.append((sl, sent, toks))

    if not pos_claims or not null_results:
        return findings, abstained, checks_run

    seen_lines: set[tuple[str, int]] = set()
    for p_sl, p_sent, p_toks, p_bucket in pos_claims:
        for r_sl, r_sent, r_toks in null_results:
            checks_run += 1
            shared = sorted(p_toks & r_toks)
            if len(shared) >= 2:
                key = (p_sl.file, p_sl.line_no)
                if key in seen_lines:
                    continue
                seen_lines.add(key)
                findings.append(
                    Finding(
                        rule_id="CON-004",
                        severity=Severity.P2,
                        category="Manuscript Consistency",
                        message=(
                            f"Potential directional spin ({p_bucket.capitalize()} vs. Results line {r_sl.line_no}): "
                            f"{p_bucket.capitalize()} reports a significant positive effect on shared terms "
                            f"({', '.join(shared[:4])}), while Results reports a non-significant/null outcome."
                        ),
                        file=p_sl.file,
                        line=p_sl.line_no,
                        excerpt=p_sent[:160],
                        suggestion=(
                            f"Verify whether {p_bucket.capitalize()} and Results line {r_sl.line_no} describe the same endpoint; "
                            "if they differ (e.g., primary vs. secondary outcome), specify the endpoint explicitly."
                        ),
                        reference="PaperRigor Directional Consistency Advisory (CON-004)",
                    )
                )
                break

    return findings, abstained, checks_run


def audit_manuscript_consistency(
    ms: ParsedManuscript,
    *,
    disabled_rules: set[str] | list[str] | None = None,
) -> tuple[list[Finding], dict[str, Any]]:
    """Run zero-CSV intra-manuscript consistency checks (CON-001..CON-004)."""
    disabled = set(disabled_rules or ())
    line_bucket = _build_line_to_bucket(ms)
    attrition_pairs = _extract_attrition_pairs(ms, line_bucket)
    caption_lines = {(c.file, c.line_no) for c in ms.captions}

    findings: list[Finding] = []
    abstained: list[str] = []
    executed: list[str] = []
    total_checks = 0

    if "CON-001" not in disabled:
        f1, a1, c1 = _audit_con_001(ms, line_bucket, attrition_pairs, caption_lines)
        findings.extend(f1)
        abstained.extend(a1)
        total_checks += c1
        executed.append("CON-001")

    if "CON-002" not in disabled:
        f2, a2, c2 = _audit_con_002(ms, line_bucket, attrition_pairs)
        findings.extend(f2)
        abstained.extend(a2)
        total_checks += c2
        executed.append("CON-002")

    if "CON-003" not in disabled:
        f3, a3, c3 = _audit_con_003(ms, line_bucket)
        findings.extend(f3)
        abstained.extend(a3)
        total_checks += c3
        executed.append("CON-003")

    if "CON-004" not in disabled:
        f4, a4, c4 = _audit_con_004(ms, line_bucket)
        findings.extend(f4)
        abstained.extend(a4)
        total_checks += c4
        executed.append("CON-004")

    meta: dict[str, Any] = {
        "executed_rules": executed,
        "checks_run": total_checks,
        "findings_count": len(findings),
        "abstained": abstained,
    }
    return findings, meta

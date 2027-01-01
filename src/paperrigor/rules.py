"""Extensible bilingual (EN/ZH) manuscript rigor rules engine."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import PaperRigorConfig
from .models import AuditReport, BibEntry, Finding, ParsedManuscript, Severity
from .parsers import strip_latex_markup
from .profiles import JournalProfile, get_profile

RuleFn = Callable[[ParsedManuscript, JournalProfile, PaperRigorConfig], list[Finding]]


@dataclass
class RuleMeta:
    rule_id: str
    category: str
    default_severity: Severity
    description: str
    fn: RuleFn


class RuleRegistry:
    """Extensible registry allowing built-in and user-supplied Python rules."""

    def __init__(self) -> None:
        self._rules: dict[str, RuleMeta] = {}

    def register(
        self,
        rule_id: str,
        category: str,
        default_severity: Severity,
        description: str,
    ) -> Callable[[RuleFn], RuleFn]:
        def decorator(fn: RuleFn) -> RuleFn:
            self._rules[rule_id] = RuleMeta(
                rule_id=rule_id,
                category=category,
                default_severity=default_severity,
                description=description,
                fn=fn,
            )
            return fn

        return decorator

    def list_rules(self) -> list[RuleMeta]:
        return [self._rules[k] for k in sorted(self._rules)]

    def run_all(
        self,
        manuscript: ParsedManuscript,
        profile: JournalProfile,
        config: PaperRigorConfig,
    ) -> list[Finding]:
        disabled = set(config.disabled_rules)
        findings: list[Finding] = []
        for meta in self.list_rules():
            if meta.rule_id in disabled:
                continue
            findings.extend(meta.fn(manuscript, profile, config))
        findings.extend(_run_custom_regex_rules(manuscript, config))
        return findings


REGISTRY = RuleRegistry()


# --- Shared Helpers ---

UNIVERSAL_ACRONYMS: set[str] = {
    "AC", "AI", "AL2O3", "API", "AR", "ASCII", "ASTM", "CAD", "CCD", "CFD", "CH4", "CI",
    "CMOS", "CO", "CO2", "CPU", "CSV", "CT", "CW", "DC", "DNA", "DOI", "DPI", "EM", "EN",
    "EQ", "EU", "FAIR", "FDA", "FDTD", "FEA", "FEM", "FFT", "FIG", "FPGA", "FWHM", "GB",
    "GHZ", "GIT", "GPU", "GUI", "H2", "H2O", "HE", "HTML", "HTTP", "HTTPS", "HVAC", "IC",
    "ID", "IEC", "IEEE", "II", "III", "IO", "IR", "ISBN", "ISO", "ISSN", "IV", "JSON",
    "KHZ", "LED", "LICOO2", "LIFEPO4", "LLM", "MAX", "MB", "MD", "MEMS", "MHZ", "MIN",
    "MIT", "ML", "MRI", "MS", "N2", "NA", "NACL", "NASA", "NH3", "NIR", "NIST", "NMR",
    "NO", "NO2", "O2", "OK", "OR", "OS", "PCB", "PCR", "PDF", "PH", "PID", "PNG", "PP",
    "PPM", "PRL", "PV", "PWM", "RF", "RGB", "RMS", "RMSE", "RNA", "ROI", "SAR", "SD",
    "SE", "SEM", "SI", "SIO2", "SNR", "SO2", "SQL", "STD", "SVG", "SWIR", "TAB", "TEM",
    "THZ", "TIO2", "TOML", "UI", "UK", "UML", "URL", "US", "USA", "USB", "UTF", "UV",
    "VI", "VII", "VIII", "VR", "VS", "XML", "XRD", "YAML", "ZH", "2D", "3D", "4D", "5G", "6G",
}

_INLINE_MATH_RE = re.compile(r"(?<!\\)\$[^$\n]+?(?<!\\)\$|\\\([^\n]+?\\\)")


def _strip_inline_math(text: str) -> str:
    """Replace inline LaTeX/Markdown math spans ($...$ and \\(...\\)) with spaces."""
    return _INLINE_MATH_RE.sub(" ", text)


def _count_words_and_cjk(text: str) -> tuple[int, int]:
    en_words = re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", text)
    cjk_chars = re.findall(r"[\u4e00-\u9fff]", text)
    return len(en_words), len(cjk_chars)


def _is_primarily_chinese(text: str) -> bool:
    en, zh = _count_words_and_cjk(text)
    return zh > en


def _line_excerpt(text: str, limit: int = 120) -> str:
    s = re.sub(r"\s+", " ", text).strip()
    return s if len(s) <= limit else s[: limit - 3] + "..."


# --- Category A: Abstract & Introduction ---

_ABS_INTERVAL_CTX_RE = re.compile(
    r"(?:\b(?:CI|confidence\s+interval|interval|range|domain|plane|direction|axis|index|indices|miller|vector|band|crystal|lattice|orientation)\s*|\\in\s*)$",
    re.IGNORECASE,
)


@REGISTRY.register(
    "ABS-001",
    "Abstract & Introduction",
    Severity.P0,
    "Forbid numbered citations, tables, figures, or display equations inside the Abstract.",
)
def rule_abstract_forbidden_elements(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    if not ms.abstract:
        return []
    findings: list[Finding] = []
    if profile.abstract_forbid_citations:
        latex_or_pandoc_pat = re.compile(
            r"\\cite[a-z]*\*?(?:\[[^\]]*\])*\{[^}]+\}|"
            r"\[[^\]]*(?<![A-Za-z0-9_.\-])(?:-)?@[A-Za-z][A-Za-z0-9_:\-\.]*[^\]]*\]"
        )
        numeric_cite_pat = re.compile(r"(?<![A-Za-z}\]])\[([1-9][0-9]{0,2}(?:[\s,\-–]+[1-9][0-9]{0,2})*)\](?!\{)")
        for sl in ms.abstract_lines:
            if sl.in_code or sl.in_math:
                continue
            m = latex_or_pandoc_pat.search(sl.text)
            if m:
                findings.append(
                    Finding(
                        rule_id="ABS-001",
                        severity=Severity.P0,
                        category="Abstract & Introduction",
                        message=f"Citation token '{m.group(0)}' detected inside the Abstract.",
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=_line_excerpt(sl.text),
                        suggestion=(
                            "Make the abstract self-contained without numbered references; if referencing a prior "
                            "study is unavoidable (e.g., Optica/APS), write abbreviated author/journal/year inline."
                        ),
                        reference=profile.guideline_url or "Optica / IEEE / APS Author Guidelines",
                    )
                )
                continue
            stripped = _strip_inline_math(sl.text)
            for mn in numeric_cite_pat.finditer(stripped):
                prefix = stripped[: mn.start()].rstrip()
                # Skip mathematical intervals, confidence intervals, and crystallographic Miller indices
                if _ABS_INTERVAL_CTX_RE.search(prefix):
                    continue
                if re.fullmatch(r"[01]{3}", mn.group(1)):
                    continue
                findings.append(
                    Finding(
                        rule_id="ABS-001",
                        severity=Severity.P0,
                        category="Abstract & Introduction",
                        message=f"Citation token '{mn.group(0)}' detected inside the Abstract.",
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=_line_excerpt(sl.text),
                        suggestion=(
                            "Make the abstract self-contained without numbered references; if referencing a prior "
                            "study is unavoidable (e.g., Optica/APS), write abbreviated author/journal/year inline."
                        ),
                        reference=profile.guideline_url or "Optica / IEEE / APS Author Guidelines",
                    )
                )
                break
    if re.search(r"\\begin\{(?:table|figure|equation|align)\*?\}|\$\$|(?<!\\)\\\[", ms.abstract):
        findings.append(
            Finding(
                rule_id="ABS-001",
                severity=Severity.P1,
                category="Abstract & Introduction",
                message="Display equation, table, or figure markup detected inside the Abstract.",
                file=ms.abstract_file,
                line=ms.abstract_start_line,
                suggestion="Summarize quantitative relationships in plain prose rather than display equations, tables, or figures.",
                reference="IEEE / APS Abstract Guidelines",
            )
        )
    return findings


@REGISTRY.register(
    "ABS-002",
    "Abstract & Introduction",
    Severity.P1,
    "Check Abstract length against the selected journal/thesis profile limits.",
)
def rule_abstract_length(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    if not any(sl.text.strip() for sl in ms.lines if not sl.in_code):
        return []
    if not ms.abstract:
        return [
            Finding(
                rule_id="ABS-002",
                severity=Severity.P1,
                category="Abstract & Introduction",
                message="No Abstract section or \\begin{abstract} environment found.",
                file=ms.path,
                line=1,
                suggestion="Add an explicit Abstract (or 摘要) summarizing problem, method, key quantitative results, and scope.",
            )
        ]
    findings: list[Finding] = []
    plain = strip_latex_markup(ms.abstract) if ms.format == "latex" else re.sub(r"\s+", " ", ms.abstract).strip()
    en_w, zh_c = _count_words_and_cjk(plain)
    total_chars = len(plain)
    is_zh = _is_primarily_chinese(plain)

    if profile.abstract_max_chars is not None and total_chars > profile.abstract_max_chars:
        findings.append(
            Finding(
                rule_id="ABS-002",
                severity=Severity.P1,
                category="Abstract & Introduction",
                message=(
                    f"Abstract length ({total_chars} characters) exceeds '{profile.name}' profile limit "
                    f"({profile.abstract_max_chars} characters)."
                ),
                file=ms.abstract_file,
                line=ms.abstract_start_line,
                suggestion="Tighten background sentences and keep only core method, key numbers, and scope boundary.",
                reference=profile.guideline_url,
            )
        )
    elif is_zh and profile.abstract_max_chars_zh is not None and total_chars > profile.abstract_max_chars_zh:
        findings.append(
            Finding(
                rule_id="ABS-002",
                severity=Severity.P1,
                category="Abstract & Introduction",
                message=(
                    f"Chinese abstract length ({total_chars} characters) exceeds '{profile.name}' profile limit "
                    f"({profile.abstract_max_chars_zh} characters)."
                ),
                file=ms.abstract_file,
                line=ms.abstract_start_line,
                suggestion="Condense background phrasing and keep core method, key quantitative metrics, and scope.",
                reference=profile.guideline_url,
            )
        )
    elif not is_zh and profile.abstract_max_words is not None and en_w > profile.abstract_max_words:
        findings.append(
            Finding(
                rule_id="ABS-002",
                severity=Severity.P1,
                category="Abstract & Introduction",
                message=(
                    f"Abstract word count ({en_w} words) exceeds '{profile.name}' profile guidance "
                    f"(~{profile.abstract_max_words} words)."
                ),
                file=ms.abstract_file,
                line=ms.abstract_start_line,
                suggestion="Condense background phrasing and fold secondary details into the Introduction.",
                reference=profile.guideline_url,
            )
        )
    return findings


@REGISTRY.register(
    "ABS-003",
    "Abstract & Introduction",
    Severity.P1,
    "Check whether the Abstract forms a quantitative IMRD closure (problem, method, quantitative result, boundary).",
)
def rule_abstract_imrd(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    if not ms.abstract:
        return []
    text = ms.abstract
    plain = strip_latex_markup(text) if ms.format == "latex" else text
    quant_pat_ci = re.compile(
        r"\d+(?:\.\d+)?\s*(?:\\?%|°C|℃|Ω|µm|μm|个百分点|倍)|"
        r"\d+(?:\.\d+)?\s*(?:pp|mW|kW|MW|mV|kV|mA|uA|µA|Hz|kHz|MHz|GHz|THz|nm|um|mm|cm|km|ms|us|µs|ns|ps|min|Ohm|dB|dBm|Pa|kPa|MPa|GPa|kg|mg|ug|µg|mol|mmol|mM|uM|µM|eV|meV|keV|MeV|GeV|fold)(?![A-Za-z])|"
        r"\\(?:SI|qty)\s*(?:\[[^\]]*\])?\s*\{[^}]*\d[^}]*\}|"
        r"(?:\bp\s*[<≤=]\s*0?\.\d+|R\^?2\s*=\s*0?\.\d+|\bn\s*=\s*\d+|"
        r"\b(?:AUC|AUROC|F1|RMSE|MAE|MAPE|SNR|PSNR|SSIM|IoU|BLEU|mAP)\s*(?:=|of|reached|was)?\s*\d+(?:\.\d+)?)",
        re.IGNORECASE,
    )
    # Single-letter SI units matched case-sensitively with negative lookahead so "2024 we" / "3 models" never match
    quant_pat_cs = re.compile(r"\d+(?:\.\d+)?\s*(?:W|V|A|m|K|s|h|g|M|x|J|N|T|F|H|C)(?![A-Za-z])")
    has_quant = bool(
        quant_pat_ci.search(text)
        or quant_pat_ci.search(plain)
        or quant_pat_cs.search(text)
        or quant_pat_cs.search(plain)
    )
    has_method = bool(
        re.search(
            r"\b(method|approach|model|framework|measure|measured|experiment|experimental|fabricat|simulat|evaluat|characteriz|develop|propose|demonstrat|benchmark|analyz|analys)\w*\b|"
            r"(?:构建|建立|提出|采用|搭建|测试|实测|仿真|评估|表征|分析)",
            plain,
            re.IGNORECASE,
        )
    )
    findings: list[Finding] = []
    if not has_quant:
        findings.append(
            Finding(
                rule_id="ABS-003",
                severity=Severity.P1,
                category="Abstract & Introduction",
                message="Abstract contains no explicit quantitative metric with units, percentage, or statistical readout.",
                file=ms.abstract_file,
                line=ms.abstract_start_line,
                suggestion="Include 1-3 concrete quantitative findings (value, unit, baseline, or uncertainty) so readers can verify impact.",
                reference="Swales IMRD Informative Abstract Standard",
            )
        )
    if not has_method:
        findings.append(
            Finding(
                rule_id="ABS-003",
                severity=Severity.P2,
                category="Abstract & Introduction",
                message="Abstract does not clearly state the experimental or modeling methodology.",
                file=ms.abstract_file,
                line=ms.abstract_start_line,
                suggestion="State briefly how results were obtained (e.g., benchtop measurement, calibrated finite-element model, controlled benchmark).",
            )
        )
    return findings


_GEO_NEW_PROPER_NOUNS = re.compile(
    r"\bNew\s+(?:York|Zealand|England|Mexico|Jersey|South\s+Wales|Delhi|Orleans|Hampshire|Guinea|Brunswick|Caledonia)\b",
    re.IGNORECASE,
)

_SCI_FIRST_COMPOUNDS = re.compile(
    r"\b(?:first-(?:principles?|order|passage|harmonic|row|generation|stage|line)|novel\s+coronavirus)\b",
    re.IGNORECASE,
)


@REGISTRY.register(
    "ABS-004",
    "Abstract & Introduction",
    Severity.P1,
    "Flag unqualified priority/novelty claims ('first', 'novel', 'new', '首次', '全新') in Title and Abstract.",
)
def rule_priority_novelty_claims(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    findings: list[Finding] = []
    title_pat = re.compile(r"\b(first[- ]ever|first|novel|brand[- ]new|new)\b|(?:首次|首创|全新|国内首次|国际首次)", re.IGNORECASE)
    qualifier_pat = re.compile(
        r"\b(to\s+(?:the\s+best\s+of\s+)?our\s+knowledge|believed\s+to\s+be|as\s+far\s+as\s+we\s+know)\b|(?:据我们所知|就作者所知)",
        re.IGNORECASE,
    )

    if ms.title and profile.title_forbid_novelty:
        sanitized_title = _SCI_FIRST_COMPOUNDS.sub(" ", _GEO_NEW_PROPER_NOUNS.sub(" ", ms.title))
        m = title_pat.search(sanitized_title)
        if m:
            findings.append(
                Finding(
                    rule_id="ABS-004",
                    severity=Severity.P1,
                    category="Abstract & Introduction",
                    message=f"Title contains priority/novelty phrasing '{m.group(0)}'.",
                    file=ms.path,
                    line=ms.title_line or 1,
                    excerpt=_line_excerpt(ms.title),
                    suggestion="Replace 'novel/first/new' with the concrete mechanism, architecture, or quantitative advance.",
                    reference="APS Policy on New/Novel Phrases; Optica Style Guide; IEEE Author Center",
                )
            )

    if ms.abstract and profile.abstract_novelty_requires_qualifier:
        abs_pat = re.compile(r"\b(first[- ]ever|for\s+the\s+first\s+time|novel|unprecedented)\b|(?:首次实现|首次提出|史无前例|首创)", re.IGNORECASE)
        for sl in ms.abstract_lines:
            if sl.in_code:
                continue
            sanitized_abs = _SCI_FIRST_COMPOUNDS.sub(" ", sl.text)
            m = abs_pat.search(sanitized_abs)
            if m and not qualifier_pat.search(sl.text):
                findings.append(
                    Finding(
                        rule_id="ABS-004",
                        severity=Severity.P1,
                        category="Abstract & Introduction",
                        message=f"Unqualified priority/novelty claim '{m.group(0)}' in Abstract.",
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=_line_excerpt(sl.text),
                        suggestion="Remove priority rhetoric or add an explicit qualifier (e.g., 'to our knowledge') plus exact comparison scope.",
                        reference="Optica Style Guide; APS Policy on New/Novel Phrases",
                    )
                )
    return findings


@REGISTRY.register(
    "INT-001",
    "Abstract & Introduction",
    Severity.P1,
    "Verify Swales CARS Move 2 (explicit research gap / limitation of prior work) in Introduction.",
)
def rule_intro_cars_gap(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    intro_secs = [s for s in ms.sections if s.normalized == "introduction"]
    if not intro_secs:
        return []
    intro = intro_secs[0]
    text = intro.text
    if len(text.strip()) < 80:
        return []
    gap_pat = re.compile(
        r"\b(however|nevertheless|yet|remains?\s+(?:unclear|challenging|limited|unexplored|insufficient)|"
        r"lack(?:s|ing)?|bottleneck|drawback|limitation|shortcoming|gap|trade[- ]?off|underexplored|rarely)\b|"
        r"(?:然而|但是|仍缺乏|尚缺乏|尚未|局限|瓶颈|不足|缺口|权衡|面临挑战|鲜有研究)",
        re.IGNORECASE,
    )
    if not gap_pat.search(text):
        return [
            Finding(
                rule_id="INT-001",
                severity=Severity.P1,
                category="Abstract & Introduction",
                message="Introduction lacks clear CARS Move 2 markers articulating the gap or limitation of prior studies.",
                file=intro.file,
                line=intro.start_line,
                suggestion="Add a focused transition stating what specific physical regime, coupling, or verification gap prior studies have not resolved.",
                reference="Swales CARS Model (Move 2: Establishing a Niche)",
            )
        ]
    return []


_ZH_REFERENTIAL_NOUN_RE = re.compile(
    r"(?:对照组|实验组|测试组|样品|样本|原型|器件|芯片|材料|模型|系统|结构|方法|方案|结果|数据|曲线|通道|状态|条件|组|法)$"
)


def _extract_aligned_en_expansion(phrase: str, acr: str) -> str | None:
    """Return the suffix of `phrase` whose word initials align with `acr`, or None if unrelated."""
    acr_letters = [c.lower() for c in acr if c.isalpha()]
    if len(acr_letters) < 2:
        return None
    tokens = re.findall(r"[A-Za-z]+", phrase)
    if not tokens:
        return None
    # Inspect up to len(acr_letters) + 4 trailing words
    window = tokens[-(len(acr_letters) + 4) :]
    # Find the earliest token whose initial matches acr_letters[0] and allows matching >= 60% of acr letters in order
    min_required = max(2, (len(acr_letters) * 3 + 4) // 5)  # ceil(0.6 * n), >= 2
    best_span: list[str] | None = None
    for start_idx in range(len(window)):
        if window[start_idx][0].lower() != acr_letters[0]:
            continue
        ai = 0
        matched = 0
        for offset, tok in enumerate(window[start_idx:], start=start_idx):
            if ai >= len(acr_letters):
                break
            tl = tok.lower()
            if tl[0] == acr_letters[ai]:
                matched += 1
                ai += 1
                # Also allow second acronym letter inside a compound word (e.g., Microfluidic -> MF, Identification -> ID)
                while ai < len(acr_letters) and acr_letters[ai] in tl[1:]:
                    # Only advance intra-word if remaining tokens are fewer than remaining acronym letters
                    rem_toks = len(window) - (offset + 1)
                    if rem_toks < len(acr_letters) - ai:
                        matched += 1
                        ai += 1
                    else:
                        break
        if matched >= min_required:
            candidate = window[start_idx:]
            if len(candidate) <= len(acr_letters) + 3:
                best_span = candidate
                break
    if best_span is None:
        return None
    return " ".join(best_span).lower()


@REGISTRY.register(
    "INT-002",
    "Abstract & Introduction",
    Severity.P2,
    "Detect acronym collisions (one acronym defined with two different expansions) and undefined body acronyms.",
)
def rule_acronyms(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    findings: list[Finding] = []
    ignored = UNIVERSAL_ACRONYMS | {a.upper() for a in cfg.ignored_acronyms}

    # Track expansions: "Full Phrase (ACR)" or "中文全称（ACR）"
    def_pat_en = re.compile(r"([A-Za-z][A-Za-z0-9\-/\s]{4,65})\s*\(([A-Z][A-Z0-9\-]{1,7})\)")
    def_pat_zh = re.compile(r"([\u4e00-\u9fff]{2,16})\s*[（(]\s*([A-Z][A-Z0-9\-]{1,7})\s*[）)]")
    use_pat = re.compile(r"\b([A-Z]{2,6})\b")

    expansions: dict[str, list[tuple[str, str, int]]] = {}
    body_defined: set[str] = set()
    first_body_use: dict[str, tuple[str, int, str]] = {}

    abs_line_ids = {id(sl) for sl in ms.abstract_lines}

    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        in_abs = id(sl) in abs_line_ids
        # Skip section heading lines & preamble commands
        if ms.format == "latex" and re.match(r"^\s*\\(?:documentclass|usepackage|title|author|date|bibliography|bibliographystyle|newcommand|graphicspath)", sl.text):
            continue
        line_clean = re.sub(r"\\(?:label|ref|cite[a-z]*|includegraphics|begin|end)\*?(?:\[[^\]]*\])*\{[^}]*\}", " ", sl.text)

        for m in def_pat_en.finditer(line_clean):
            phrase = re.sub(r"\s+", " ", m.group(1)).strip(" ,;:")
            acr = m.group(2).strip()
            if acr.upper() in ignored or len(acr) < 2:
                continue
            aligned = _extract_aligned_en_expansion(phrase, acr)
            if aligned is None:
                continue
            expansions.setdefault(acr, []).append((aligned, sl.file, sl.line_no))
            if not in_abs:
                body_defined.add(acr)

        for m in def_pat_zh.finditer(line_clean):
            phrase = m.group(1).strip()
            acr = m.group(2).strip()
            if acr.upper() in ignored or len(acr) < 2:
                continue
            # Avoid treating generic referential nouns before an already-defined (ACR) as a redefinition
            if acr in expansions and (_ZH_REFERENTIAL_NOUN_RE.search(phrase) or (len(phrase) <= 3 and phrase[0] in "该此本")):
                continue
            expansions.setdefault(acr, []).append((phrase, sl.file, sl.line_no))
            if not in_abs:
                body_defined.add(acr)

        if not in_abs:
            for mu in use_pat.finditer(line_clean):
                acr = mu.group(1)
                if acr.upper() in ignored or acr in body_defined or acr in first_body_use:
                    continue
                # Ignore Roman numerals & uppercase heading words
                if re.fullmatch(r"[IVXLCDM]+", acr):
                    continue
                first_body_use[acr] = (sl.file, sl.line_no, sl.text)

    # Check acronym collision (same acronym expanded to incompatible full terms)
    for acr, defs in expansions.items():
        distinct: list[tuple[str, str, int]] = []
        for phrase, f, ln in defs:
            tokens_a = set(re.findall(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}", phrase))
            if not any(
                len(tokens_a & set(re.findall(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}", p2))) >= max(1, min(len(tokens_a), 2))
                for p2, _, _ in distinct
            ):
                distinct.append((phrase, f, ln))
        if len(distinct) >= 2:
            summary = " vs. ".join(f"'{p}' (L{ln})" for p, _, ln in distinct[:3])
            findings.append(
                Finding(
                    rule_id="INT-002",
                    severity=Severity.P0,
                    category="Terminology & Clarity",
                    message=f"Acronym collision: '{acr}' is defined with conflicting expansions ({summary}).",
                    file=distinct[1][1],
                    line=distinct[1][2],
                    suggestion=f"Assign a unique acronym to each concept and standardize '{acr}' throughout the manuscript.",
                )
            )

    # Check acronyms used in body without body definition (capped to avoid noise)
    if profile.require_body_acronym_redef:
        reported = 0
        for acr, (f, ln, txt) in first_body_use.items():
            if acr in body_defined:
                continue
            body_count = sum(
                len(re.findall(r"\b" + re.escape(acr) + r"\b", sl.text))
                for sl in ms.lines
                if not sl.in_code and id(sl) not in abs_line_ids
            )
            if body_count >= 2 or acr in expansions:
                msg = (
                    f"Acronym '{acr}' was defined in the Abstract but not re-defined on first use in the main text."
                    if acr in expansions
                    else f"Acronym '{acr}' is used {body_count} times in the main text without an explicit first-use definition."
                )
                findings.append(
                    Finding(
                        rule_id="INT-002",
                        severity=Severity.P2,
                        category="Terminology & Clarity",
                        message=msg,
                        file=f,
                        line=ln,
                        excerpt=_line_excerpt(txt),
                        suggestion=f"Expand '{acr}' on its first appearance in the main body, or add it to ignored_acronyms in paperrigor.toml.",
                        reference="IEEE Submission Guidelines; APS Style Basics",
                    )
                )
                reported += 1
                if reported >= 8:
                    break
    return findings


# --- Category B: Claim-Evidence Alignment & Anti-Overclaiming ---


@REGISTRY.register(
    "CLM-001",
    "Claim-Evidence Rigor",
    Severity.P1,
    "Flag hyperbolic, absolute, or colloquial booster phrasing (EN & ZH).",
)
def rule_hyperbolic_language(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    pat = re.compile(
        r"\b((?:proves?|confirms?)\s+beyond\s+(?:a\s+(?:shadow\s+of\s+a\s+)?)?doubt|"
        r"(?:definitively|conclusively)\s+(?:proves?|confirms?|demonstrates?)|"
        r"completely\s+(?:solves?|eliminates?)|"
        r"eliminates?\s+(?:all\s+)?(?:hysteresis\s+)?(?:drift|error|noise|loss|crosstalk)|"
        r"outperforms?\s+all\s+(?:existing|prior|known|commercial)|"
        r"with\s+zero\s+(?:drift|error|loss)|"
        r"perfect(?:ly)?\s+(?:isolat\w*|eliminat\w*|match\w*(?!\s+layers?\b)|accuracy)|"
        r"dramatically\s+outperforms?|revolutionary|game[- ]?changer|groundbreaking|crushes?|flawless(?:ly)?|unquestionably)\b|"
        r"(?:全面碾压|完美解决|完美隔离|惊人威力|彻底消除|颠覆性|绝对最优|无懈可击|腰斩|泼下清醒冷水|零漂移|毫无疑问地证实)",
        re.IGNORECASE,
    )
    findings: list[Finding] = []
    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        m = pat.search(sl.text)
        if m:
            findings.append(
                Finding(
                    rule_id="CLM-001",
                    severity=Severity.P1,
                    category="Claim-Evidence Rigor",
                    message=f"Hyperbolic or absolute overclaim '{m.group(0)}' weakens scientific objectivity.",
                    file=sl.file,
                    line=sl.line_no,
                    excerpt=_line_excerpt(sl.text),
                    suggestion="Replace subjective boosters or absolute guarantees with quantitative deltas, operating conditions, detection limits, and baseline comparisons.",
                    reference="RIGOURATE (James et al., 2026); Ott (2018)",
                )
            )
    return findings


def _canonical_pct_metric(term: str) -> str:
    low = term.lower().strip()
    if low.startswith("efficienc") or low == "效率":
        return "efficiency"
    if low.startswith("accurac") or low == "准确率":
        return "accuracy"
    if low.startswith("yield") or low == "良率":
        return "yield"
    if low.startswith("transmitt") or low == "透射率":
        return "transmittance"
    if low.startswith("reflectance") or low == "反射率":
        return "reflectance"
    if low.startswith("uniformit") or low in ("均匀度", "均匀性"):
        return "uniformity"
    if low.startswith("fidelit") or low == "保真度":
        return "fidelity"
    if low == "sensitivity" or low == "灵敏度":
        return "sensitivity"
    if low == "specificity" or low in ("特异度", "特异性"):
        return "specificity"
    if low == "recall" or low == "召回率":
        return "recall"
    if low == "precision" or low == "精确率":
        return "precision"
    if low == "retention" or low == "保留率":
        return "retention"
    return "rate"


@REGISTRY.register(
    "CLM-002",
    "Claim-Evidence Rigor",
    Severity.P1,
    "Flag ambiguous percentage increases/decreases on percentage-valued metrics (relative % vs percentage points).",
)
def rule_relative_vs_pp_ambiguity(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    metric_ctx = re.compile(
        r"\b(efficienc\w*|accurac\w*|yield|rate|transmitt?ance|reflectance|uniformit\w*|fidelit\w*|sensitivity|specificity|recall|precision|retention)\b|"
        r"(?:效率|透射率|反射率|准确率|良率|均匀度|均匀性|保真度|灵敏度|特异度|特异性|召回率|精确率|保留率)",
        re.IGNORECASE,
    )
    # Match genuine delta claims (exclude target-endpoint "increased to 60%" / "increased from 50%")
    delta_pct = re.compile(
        r"(?:\b(?:increas\w*|improv\w*|boost\w*|reduc\w*|decreas\w*|drop\w*|gain\w*|enhanc\w*)\s+"
        r"(?:(?:(?!(?:to|from|at)\b)[A-Za-z0-9\-]+\s+){0,4})(?:by\s+)?(?<!to\s)(?<!from\s)(?<!at\s)"
        r"(\d+(?:\.\d+)?)\s*\\?%)|"
        r"(?:(?:提升|提高|增加|降低|下降|改善)了?\s*(?:约\s*)?(\d+(?:\.\d+)?)\s*\\?%)",
        re.IGNORECASE,
    )
    # Explicit baseline-to-endpoint transitions: "from 50% to 60%", "50% -> 60%", "50% → 60%", "从50%提升至60%"
    transition_pats = [
        re.compile(
            r"\bfrom\s+(\d+(?:\.\d+)?)\s*\\?%(?:[^.;!\n]{0,40}?)\bto\s+(\d+(?:\.\d+)?)\s*\\?%",
            re.IGNORECASE,
        ),
        re.compile(
            r"\bto\s+(\d+(?:\.\d+)?)\s*\\?%\s+from\s+(\d+(?:\.\d+)?)\s*\\?%",
            re.IGNORECASE,
        ),
        re.compile(
            r"(\d+(?:\.\d+)?)\s*\\?%\s*(?:→|->|=>|\bto\b|至|到)\s*(\d+(?:\.\d+)?)\s*\\?%",
            re.IGNORECASE,
        ),
        re.compile(
            r"(?:从|由)\s*(\d+(?:\.\d+)?)\s*\\?%(?:[^。；！\n]{0,20}?)"
            r"(?:升至|降至|提高到|提升到|提升至|增加到|增至|下降到|降低到|上升到|上升至|变为|变至|→|->|到|至)\s*"
            r"(\d+(?:\.\d+)?)\s*\\?%",
            re.IGNORECASE,
        ),
    ]
    # Explicit absolute (pp / percentage points / 百分点) or relative (relative / 相对) qualifiers
    # Deliberately excludes "relative to <baseline>" / "相对于<基线>" (comparison, not scale disambiguation).
    abs_rel_disambig = re.compile(
        r"(?<![A-Za-z])(?:\d+(?:\.\d+)?\s*)?(?:percentage\s+points?|p\.?\s*p\.?)(?![A-Za-z])|"
        r"\b(?:rel\.?|relative(?!\s+to\b)|relatively|abs(?:olute)?(?:ly)?)\b|"
        r"(?:个)?百分点|相对(?!于)(?:提升|提高|增加|降低|下降|变化|增幅|降幅|改善|增长|减少|\s*[+\-]?\s*\d)|"
        r"绝对(?:提升|提高|增加|降低|下降|变化|差值|增幅|降幅|改善|增长|减少|\s*[+\-]?\s*\d)",
        re.IGNORECASE,
    )
    rel_num_re = re.compile(
        r"(?:\b(?:rel\.?|relative(?!\s+to\b)|relatively)\s*(?:increase|improvement|gain|reduction|decrease|drop|change|of|by)?\s*[+\-]?\s*(\d+(?:\.\d+)?)\s*\\?%)|"
        r"(?:[+\-]?\s*(\d+(?:\.\d+)?)\s*\\?%\s*(?:rel\.?|relative(?!\s+to\b)|relatively)\b)|"
        r"(?:相对(?!于)(?:提升|提高|增加|降低|下降|增幅|降幅|变化|改善|增长|减少)?(?:了|约)?\s*[+\-]?\s*(\d+(?:\.\d+)?)\s*\\?%)",
        re.IGNORECASE,
    )
    pp_num_re = re.compile(
        r"(?:[+\-]?\s*(\d+(?:\.\d+)?)\s*(?:percentage\s+points?|p\.?\s*p\.?)(?![A-Za-z]))|"
        r"(?:[+\-]?\s*(\d+(?:\.\d+)?)\s*(?:个)?百分点)|"
        r"(?:绝对(?:提升|提高|增加|降低|下降|差值|增幅|降幅)?(?:了|约)?\s*[+\-]?\s*(\d+(?:\.\d+)?)\s*(?:\\?%|p\.?\s*p\.?(?![A-Za-z])|(?:个)?百分点))",
        re.IGNORECASE,
    )
    phys_sensor_ctx = re.compile(
        r"(?:\b(?:mV|uV|µV|V|nA|uA|µA|pA|mA|nm|pm|Hz|kHz)\s*/\s*(?:\(?\s*[A-Za-z]+(?:/[A-Za-z]+)?\s*\)?|kPa|Pa|RIU|ppm|ppb|K|°C)\b|"
        r"\b(?:sensor|transducer|hydrogel|piezoresistive|capacitive|optical\s+fiber)\b|"
        r"传感器|传感元件|探头|器件|水凝胶)",
        re.IGNORECASE,
    )
    diag_ctx = re.compile(
        r"\b(specificity|ROC|AUROC|AUC|F1|recall|precision|confusion\s+matrix|classifier|diagnostic)\b|"
        r"(?:特异度|特异性|分类器|混淆矩阵|诊断)",
        re.IGNORECASE,
    )

    def _extract_transitions(text: str) -> list[tuple[float, float]]:
        pairs: list[tuple[float, float]] = []
        for idx, pat in enumerate(transition_pats):
            for m in pat.finditer(text):
                a_s, b_s = m.group(1), m.group(2)
                try:
                    a_v, b_v = float(a_s), float(b_s)
                except ValueError:
                    continue
                if idx == 1:  # "to B% from A%"
                    a_v, b_v = b_v, a_v
                pairs.append((a_v, b_v))
        return pairs

    def _line_has_disambiguator(text: str) -> bool:
        return bool(abs_rel_disambig.search(text)) or bool(_extract_transitions(text))

    # Map each line to section index and collect explicitly disambiguated (metric -> verified delta values)
    line_sec: dict[tuple[str, int], int] = {}
    for s_idx, sec in enumerate(ms.sections):
        for sl in sec.lines:
            line_sec[(sl.file, sl.line_no)] = s_idx

    # metric_family -> list of (verified_relative_pct_value, line_no, sec_idx)
    clarified_rel_by_metric: dict[str, list[tuple[float, int, int]]] = {}
    last_metrics_in_sec: dict[int, set[str]] = {}

    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        sec_idx = line_sec.get((sl.file, sl.line_no), -1)
        m_terms = {_canonical_pct_metric(m.group(0)) for m in metric_ctx.finditer(sl.text)}
        if m_terms:
            last_metrics_in_sec[sec_idx] = m_terms

        transitions = _extract_transitions(sl.text)
        has_abs_rel = bool(abs_rel_disambig.search(sl.text))
        if not transitions and not has_abs_rel:
            continue

        # Target metrics: metrics named on this line, else same section, else single unambiguous metric from previous section
        target_metrics = m_terms if m_terms else last_metrics_in_sec.get(sec_idx, set())
        if not target_metrics and sec_idx > 0:
            prev_m = last_metrics_in_sec.get(sec_idx - 1, set())
            if len(prev_m) == 1:
                target_metrics = prev_m
        if not target_metrics:
            continue

        verified_rel_vals: list[float] = []
        for a_v, b_v in transitions:
            if a_v > 0:
                verified_rel_vals.append(abs(b_v - a_v) / a_v * 100.0)
        for m in rel_num_re.finditer(sl.text):
            raw = next((g for g in m.groups() if g is not None), None)
            if raw is not None:
                verified_rel_vals.append(float(raw))

        for mf in target_metrics:
            for vv in verified_rel_vals:
                clarified_rel_by_metric.setdefault(mf, []).append((vv, sl.line_no, sec_idx))

    findings: list[Finding] = []
    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        m_met = metric_ctx.search(sl.text)
        if not m_met:
            continue
        m_delta = delta_pct.search(sl.text)
        if not m_delta:
            continue
        if _line_has_disambiguator(sl.text):
            continue

        matched_terms = {m.group(0).lower() for m in metric_ctx.finditer(sl.text)}
        if matched_terms <= {"sensitivity", "灵敏度"} and phys_sensor_ctx.search(sl.text) and not diag_ctx.search(sl.text):
            continue

        # Extract numeric delta value claimed on this line
        raw_d = next((g for g in m_delta.groups() if g is not None), None)
        d_val = float(raw_d) if raw_d is not None else None
        canon_metrics = {_canonical_pct_metric(t) for t in matched_terms}

        # Suppress only when another line/section explicitly verifies the SAME metric's matching relative % change
        # (conflating 10 pp as bare "10%" still triggers an honest P1 alert!)
        disambiguated_elsewhere = False
        if d_val is not None:
            tol = max(0.5, 0.02 * abs(d_val))
            for mf in canon_metrics:
                for vv, _lno, _sidx in clarified_rel_by_metric.get(mf, []):
                    if abs(vv - d_val) <= tol:
                        disambiguated_elsewhere = True
                        break
                if disambiguated_elsewhere:
                    break
        if disambiguated_elsewhere:
            continue

        findings.append(
            Finding(
                rule_id="CLM-002",
                severity=Severity.P1,
                category="Claim-Evidence Rigor",
                message="Ambiguous percentage change on a percentage-valued metric (relative % vs. absolute percentage points).",
                file=sl.file,
                line=sl.line_no,
                excerpt=_line_excerpt(sl.text),
                suggestion="Specify 'percentage points (pp)' or 'relative (%)' and quote the baseline denominator (e.g., 'from 50% to 60%, +10 pp / +20% relative').",
            )
        )
    return findings


@REGISTRY.register(
    "CLM-003",
    "Claim-Evidence Rigor",
    Severity.P2,
    "Flag unquantified vague claims / weasel words lacking numbers, statistics, or citations.",
)
def rule_weasel_unquantified(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    weasel_pat = re.compile(
        r"\b(significantly\s+(?:better|higher|lower|improved|outperforms?)|greatly\s+improv\w*|vastly\s+superior|"
        r"it\s+is\s+(?:widely|well)\s+known|obviously|clearly\s+proves?)\b|"
        r"(?:显著优于|大幅提升|极大提高|众所周知|显然证明)",
        re.IGNORECASE,
    )
    evidence_pat_ci = re.compile(r"\d|\\cite|\[@|\bp\s*[<≤=]|±", re.IGNORECASE)
    evidence_pat_cs = re.compile(r"\b(?:CI|SD|SE|IQR|SEM)\b")
    findings: list[Finding] = []
    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        m = weasel_pat.search(sl.text)
        if m and not (evidence_pat_ci.search(sl.text) or evidence_pat_cs.search(sl.text)):
            findings.append(
                Finding(
                    rule_id="CLM-003",
                    severity=Severity.P2,
                    category="Claim-Evidence Rigor",
                    message=f"Unquantified vague claim '{m.group(0)}' without supporting number, statistical test, or citation.",
                    file=sl.file,
                    line=sl.line_no,
                    excerpt=_line_excerpt(sl.text),
                    suggestion="Attach the exact effect size, p-value/confidence interval, or supporting citation; avoid using 'significantly' without a statistical test.",
                    reference="Ott (2018) Hedging, Weasel Words, and Truthiness",
                )
            )
    return findings


@REGISTRY.register(
    "CLM-004",
    "Claim-Evidence Rigor",
    Severity.P1,
    "Check that the manuscript explicitly acknowledges limitations or applicability boundaries.",
)
def rule_limitations_disclosure(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    full_text = "\n".join(sl.text for sl in ms.lines if not sl.in_code)
    if len(full_text) < 400:
        return []
    lim_pat = re.compile(
        r"\b(limitations?|caveats?|applicability\s+bound\w*|scope\s+of\s+validity|operating\s+bound\w*|"
        r"untested|failure\s+mode|remains?\s+to\s+be\s+(?:tested|established|validated|investigated)|"
        r"restricted\s+to|not\s+(?:yet\s+)?(?:tested|measured|evaluated))\b|"
        r"(?:局限性?|适用范围|工作边界|不足之处|尚未验证|待后续验证|失效边界|仅限于)",
        re.IGNORECASE,
    )
    if not lim_pat.search(full_text):
        return [
            Finding(
                rule_id="CLM-004",
                severity=Severity.P1,
                category="Claim-Evidence Rigor",
                message="Manuscript does not explicitly discuss study limitations, failure modes, or applicability boundaries.",
                file=ms.lines[-1].file if ms.lines else ms.path,
                line=ms.lines[-1].line_no if ms.lines else 1,
                suggestion="Add a concise Limitations / Scope paragraph in Discussion or Conclusion outlining untested regimes and boundary assumptions (avoid vague 'details in future work' placeholders).",
                reference="Robinson et al. (2024); RIGOURATE (2026)",
            )
        ]
    return []


# --- Category C: Provenance (Measured vs Simulation vs Literature) ---


@REGISTRY.register(
    "PRV-001",
    "Evidence Provenance",
    Severity.P0,
    "Detect potential conflation of simulation/pre-fabrication design with experimental verification in the same sentence.",
)
def rule_sim_vs_exp_conflation(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    sim_pat = re.compile(
        r"\b(simulat(?:ions?|ed)|numerical\s+models?|FEM|FDTD|SPICE|pre[- ]fabrication|unfabricated|design\s+projections?)\b|"
        r"(?:(?:纯|电路|数值|相场|有限元|分子动力学)?仿真|数值模拟|仿真预测|未制板|加工前|待验证设计)",
        re.IGNORECASE,
    )
    exp_pat = re.compile(
        r"\b(experimentally\s+(?:verif(?:y|ies|ied)|confirm(?:s|ed)?|demonstrat(?:es?|ed)|validat(?:es?|ed))|measured\s+in\s+hardware|hardware\s+measurements?\s+confirm(?:s|ed)?)\b|"
        r"(?:实测证实|实验证实|实物验证|实测表明已达到)",
        re.IGNORECASE,
    )
    contrast_pat = re.compile(
        r"\b(whereas|while|compared\s+with|in\s+contrast|unlike|versus|vs\.?|calibrated\s+against|blindly\s+validated|not\s+yet|rather\s+than)\b|"
        r"(?:相比|对比|(?<![从进而因])而(?!且)|然而|但是|不同于|区别于|尚未|而非|与.*对照)",
        re.IGNORECASE,
    )
    findings: list[Finding] = []
    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        sentences = re.split(r"(?<=[.!?])\s+|(?<=[。！？])\s*", sl.text)
        for sent in sentences:
            if not sent.strip():
                continue
            if sim_pat.search(sent) and exp_pat.search(sent) and not contrast_pat.search(sent):
                findings.append(
                    Finding(
                        rule_id="PRV-001",
                        severity=Severity.P0,
                        category="Evidence Provenance",
                        message="Sentence mixes simulation/pre-fabrication cues with experimental-verification wording without an explicit contrast.",
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=_line_excerpt(sent),
                        suggestion="Separate numerical/design projections from benchtop measurements into distinct clauses or explicitly contrast them.",
                    )
                )
                break
    return findings


@REGISTRY.register(
    "PRV-002",
    "Evidence Provenance",
    Severity.P1,
    "Check for a Data / Code Availability statement (required by Optica, APS, and Nature profiles).",
)
def rule_data_availability(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    if not profile.require_data_availability:
        return []
    full_text = "\n".join(sl.text for sl in ms.lines if not sl.in_code)
    if len(full_text) < 300:
        return []
    da_secs = [s for s in ms.sections if s.normalized == "data_availability"]
    da_inline = re.search(
        r"(?:Data\s+(?:and\s+Code\s+|/\s*Code\s+)?Availability|Code\s+(?:and\s+Data\s+)?Availability|"
        r"Availability\s+of\s+Data(?:\s+and\s+(?:Materials|Code))?|数据(?:与代码|及代码)?可用性|代码可用性)",
        full_text,
        re.IGNORECASE,
    )
    default_file = ms.lines[-1].file if ms.lines else ms.path
    if not da_secs and not da_inline:
        return [
            Finding(
                rule_id="PRV-002",
                severity=Severity.P1,
                category="Reproducibility",
                message=f"Missing Data / Code Availability statement required or strongly recommended by '{profile.name}' profile.",
                file=default_file,
                line=ms.lines[-1].line_no if ms.lines else 1,
                suggestion="Add an unnumbered 'Data Availability' section linking to a persistent repository (Zenodo/Figshare/OSF DOI) or stating access conditions.",
                reference=profile.guideline_url or "Optica / APS / FAIR Guidelines",
            )
        ]
    da_text = da_secs[0].text if da_secs else full_text[max(0, da_inline.start()) : da_inline.start() + 400]  # type: ignore[union-attr]
    if re.search(r"upon\s+(?:reasonable\s+)?request|按需提供", da_text, re.IGNORECASE) and not re.search(
        r"doi\.org|zenodo|figshare|osf\.io|dryad|github\.com|gitlab\.com|10\.\d{4,9}/",
        da_text,
        re.IGNORECASE,
    ):
        line_no = da_secs[0].start_line if da_secs else (ms.lines[-1].line_no if ms.lines else 1)
        return [
            Finding(
                rule_id="PRV-002",
                severity=Severity.P2,
                category="Reproducibility",
                message="Data Availability relies solely on 'upon request' with no persistent repository or archival DOI.",
                file=da_secs[0].file if da_secs else default_file,
                line=line_no,
                suggestion="Deposit processed datasets and plotting scripts in Zenodo/Figshare with a DOI, or explain the concrete privacy/IP restriction.",
                reference="Oza et al. (2022); Wilson et al. (2017)",
            )
        ]
    return []


@REGISTRY.register(
    "PRV-003",
    "Reproducibility",
    Severity.P2,
    "Flag volatile personal/cloud-drive URLs (Dropbox, Google Drive, Baidu Pan) used as permanent artifacts.",
)
def rule_volatile_urls(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    pat = re.compile(r"https?://(?:drive\.google\.com|docs\.google\.com|www\.dropbox\.com|dropbox\.com|pan\.baidu\.com|1drv\.ms)/[^\s\}]+", re.IGNORECASE)
    findings: list[Finding] = []
    for sl in ms.lines:
        if sl.in_code:
            continue
        m = pat.search(sl.text)
        if m:
            findings.append(
                Finding(
                    rule_id="PRV-003",
                    severity=Severity.P2,
                    category="Reproducibility",
                    message=f"Volatile cloud-drive link '{m.group(0)[:60]}' used in manuscript.",
                    file=sl.file,
                    line=sl.line_no,
                    suggestion="Archive supplementary datasets/code in a DOI-minting repository (Zenodo, Figshare, OSF) rather than personal cloud storage.",
                    reference="Oza et al. (2022) Ten Simple Rules for Public Data",
                )
            )
    for bfile, bline, btarget in ms.blocked_includes:
        findings.append(
            Finding(
                rule_id="PRV-003",
                severity=Severity.P1,
                category="Reproducibility",
                message=f"Blocked out-of-tree LaTeX include '{btarget}' outside the manuscript directory.",
                file=bfile,
                line=bline,
                suggestion="Keep all \\input/\\include/\\subfile targets inside the manuscript workspace directory for reproducible self-contained builds.",
            )
        )
    return findings


# --- Category D: Figures, Tables & Captions ---


@REGISTRY.register(
    "FIG-001",
    "Figures & Captions",
    Severity.P1,
    "Flag overly terse figure/table captions that cannot be understood independently of the main text.",
)
def rule_caption_completeness(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    findings: list[Finding] = []
    for cap in ms.captions:
        en_w, zh_c = _count_words_and_cjk(cap.text)
        too_short = (zh_c < profile.min_caption_chars_zh) if _is_primarily_chinese(cap.text) else (en_w < profile.min_caption_words_en)
        if too_short:
            findings.append(
                Finding(
                    rule_id="FIG-001",
                    severity=Severity.P1,
                    category="Figures & Captions",
                    message=f"{cap.kind.capitalize()} caption is too brief to be self-contained ({en_w} EN words / {zh_c} ZH chars).",
                    file=cap.file,
                    line=cap.line_no,
                    excerpt=_line_excerpt(cap.text),
                    suggestion="Include takeaway title, sample/condition, sample size (n), error-bar definition (SD/SE/range), and symbol/line mapping.",
                    reference="Jambor et al. (2020); APS PRE Guidelines",
                )
            )
    return findings


@REGISTRY.register(
    "FIG-002",
    "Figures & Captions",
    Severity.P1,
    "Flag color-only encoding in figure captions without accompanying line style, marker shape, or text labels.",
)
def rule_color_only_captions(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    color_pat = re.compile(
        r"\b(red|blue|green|orange|purple|yellow|cyan|magenta)(?:\s*(?:,|and|or|/|&)\s*(?:red|blue|green|orange|purple|yellow|cyan|magenta|black|gray|grey))*\s+(curves?|lines?|bars?|dots?|points?|symbols?|traces?|regions?|shaded)\b|"
        r"(?:红|蓝|绿|橙|紫|黄)色?(?:曲线|折线|柱|点|区域|线)",
        re.IGNORECASE,
    )
    non_color_pat = re.compile(
        r"\b(solid|dashed|dotted|dash[- ]dot|circle|square|triangle|diamond|star|cross|open|filled|hollow|marker|panel|label\w*|arrow|hatch\w*)\b|"
        r"(?:实线|虚线|点划线|点线|圆点|方块|三角|菱形|星号|空心|实心|阴影|斜线|标注)",
        re.IGNORECASE,
    )
    findings: list[Finding] = []
    for cap in ms.captions:
        if cap.kind != "figure":
            continue
        m = color_pat.search(cap.text)
        if m and not non_color_pat.search(cap.text):
            findings.append(
                Finding(
                    rule_id="FIG-002",
                    severity=Severity.P1,
                    category="Figures & Captions",
                    message=f"Figure caption references color ('{m.group(0)}') without a non-color visual cue (line style, marker shape, or direct label).",
                    file=cap.file,
                    line=cap.line_no,
                    excerpt=_line_excerpt(cap.text),
                    suggestion="Pair color with dashed/solid lines or distinct markers (circles, triangles) for color-blind accessibility and grayscale print.",
                    reference="Optica Style Guide; Nature Research Figure Guide",
                )
            )
    return findings


@REGISTRY.register(
    "FIG-003",
    "Figures & Captions",
    Severity.P0,
    "Verify figure/table label cross-references in LaTeX and sequential numbering in Markdown.",
)
def rule_labels_and_refs(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    findings: list[Finding] = []
    if ms.format == "latex":
        # Undefined references
        for ref_name, f, ln in ms.referenced_labels:
            if ref_name not in ms.defined_labels:
                findings.append(
                    Finding(
                        rule_id="FIG-003",
                        severity=Severity.P0,
                        category="Figures & Captions",
                        message=f"Broken cross-reference: \\ref{{{ref_name}}} has no matching \\label{{{ref_name}}}.",
                        file=f,
                        line=ln,
                        suggestion="Fix the label typo or add the missing \\label{} inside the target figure/table/equation/section.",
                    )
                )
        # Unreferenced figure/table labels
        ref_set = {r for r, _, _ in ms.referenced_labels}
        for cap in ms.captions:
            if cap.label and cap.label not in ref_set:
                findings.append(
                    Finding(
                        rule_id="FIG-003",
                        severity=Severity.P1,
                        category="Figures & Captions",
                        message=f"{cap.kind.capitalize()} label '{cap.label}' is never referenced in the body text.",
                        file=cap.file,
                        line=cap.line_no,
                        suggestion=f"Call out \\ref{{{cap.label}}} in the narrative where the {cap.kind} is interpreted.",
                        reference="Optica / APS Sequential Figure Callout Requirement",
                    )
                )
    else:
        # Markdown figure/table numbering gap check (integer numbers only)
        for kind in ("figure", "table"):
            nums = []
            for cap in ms.captions:
                if cap.kind == kind and cap.number.isdigit():
                    nums.append((int(cap.number), cap))
            if nums:
                seen: set[int] = set()
                for val, cap in nums:
                    if val in seen:
                        findings.append(
                            Finding(
                                rule_id="FIG-003",
                                severity=Severity.P0,
                                category="Figures & Captions",
                                message=f"Duplicate {kind} number {val} in Markdown captions.",
                                file=cap.file,
                                line=cap.line_no,
                                suggestion=f"Renumber {kind} captions sequentially without duplicates.",
                            )
                        )
                    seen.add(val)
                expected = set(range(1, max(seen) + 1))
                missing = sorted(expected - seen)
                if missing:
                    findings.append(
                        Finding(
                            rule_id="FIG-003",
                            severity=Severity.P1,
                            category="Figures & Captions",
                            message=f"Gap in Markdown {kind} numbering: missing number(s) {', '.join(map(str, missing))}.",
                            file=nums[0][1].file,
                            line=nums[0][1].line_no,
                            suggestion=f"Ensure {kind} captions follow consecutive numbering starting at 1.",
                        )
                    )
    return findings


@REGISTRY.register(
    "CIT-004",
    "Citations & Cross-References",
    Severity.P0,
    "Detect duplicate LaTeX \\label{} definitions across the manuscript and included files.",
)
def rule_duplicate_latex_labels(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    if ms.format != "latex":
        return []
    findings: list[Finding] = []
    for lbl, locs in ms.defined_labels.items():
        if len(locs) > 1:
            findings.append(
                Finding(
                    rule_id="CIT-004",
                    severity=Severity.P0,
                    category="Citations & Cross-References",
                    message=f"Duplicate LaTeX \\label{{{lbl}}} defined {len(locs)} times (first at {locs[0][0]}:{locs[0][1]}).",
                    file=locs[1][0],
                    line=locs[1][1],
                    suggestion="Ensure every \\label{} across the manuscript and included files is globally unique.",
                )
            )
    return findings


_FIG004_ENERGY_BRIDGE_RE = re.compile(
    r"\b(?:m?V|kV|band\s*-?\s*gap|absorber|energy|photon|barrier|work\s+function|exciton|level)\b|(?:带隙|能量|光子|势垒|功函数)",
    re.IGNORECASE,
)


@REGISTRY.register(
    "FIG-004",
    "Units & Dimensions",
    Severity.P0,
    "Detect common physical unit/dimension mismatches (e.g., voltage expressed in eV instead of V).",
)
def rule_unit_dimension_sanity(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    # High-precision dimensional sanity check; excludes qV_oc / eV_oc energy products and valid V/mV + eV bandgap pairs
    voltage_ev_pat = re.compile(
        r"(?:(?<![qQeE])(?<![qQeE]\s)\bV_\{?(?:oc|th|out|in|bias|ref)\}?|\bopen[- ]circuit\s+voltage|\bvoltage\s+offset|电压偏移|开路电压)"
        r"([^.\n;]{0,30})"
        r"\b\d+(?:\.\d+)?[\s$~]*(?:\\text\{)?\s*(?:m)?eV\b",
        re.IGNORECASE,
    )
    findings: list[Finding] = []
    for sl in ms.lines:
        if sl.in_code:
            continue
        for m in voltage_ev_pat.finditer(sl.text):
            bridge = m.group(1) or ""
            if _FIG004_ENERGY_BRIDGE_RE.search(bridge):
                continue
            findings.append(
                Finding(
                    rule_id="FIG-004",
                    severity=Severity.P0,
                    category="Units & Dimensions",
                    message=f"Potential dimensional mismatch: voltage quantity paired with energy unit 'eV' ('{m.group(0)[:60]}').",
                    file=sl.file,
                    line=sl.line_no,
                    excerpt=_line_excerpt(sl.text),
                    suggestion="Verify whether the physical quantity is a voltage (V / mV) rather than energy (eV).",
                )
            )
            break
    return findings


# --- Category E: Citation Numbering Conflict ---


@REGISTRY.register(
    "CIT-003",
    "Citations & Cross-References",
    Severity.P1,
    "Detect hardcoded numeric citations like [1] inside LaTeX documents that already use BibTeX \\cite{}.",
)
def rule_mixed_manual_bibtex_numbering(
    ms: ParsedManuscript, profile: JournalProfile, cfg: PaperRigorConfig
) -> list[Finding]:
    if ms.format != "latex" or not ms.citations:
        return []
    hardcoded_pat = re.compile(r"(?<![A-Za-z}\]])\[([1-9][0-9]{0,2}(?:\s*[-–,]\s*[1-9][0-9]{0,2})*)\](?!\{)")
    findings: list[Finding] = []
    abs_ids = {id(sl) for sl in ms.abstract_lines}
    for sl in ms.lines:
        if sl.in_code or sl.in_math or id(sl) in abs_ids:
            continue
        if re.match(r"^\s*\\(?:documentclass|usepackage|newcommand|renewcommand)", sl.text):
            continue
        # Remove inline math ($...$, \(...\)) and LaTeX commands with optional [...] args before checking
        stripped = _strip_inline_math(sl.text)
        stripped = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])+", " ", stripped)
        for m in hardcoded_pat.finditer(stripped):
            prefix = stripped[: m.start()].rstrip()
            if _ABS_INTERVAL_CTX_RE.search(prefix):
                continue
            if re.fullmatch(r"[01]{3}", m.group(1)):
                continue
            findings.append(
                Finding(
                    rule_id="CIT-003",
                    severity=Severity.P1,
                    category="Citations & Cross-References",
                    message=f"Hardcoded numeric reference '[{m.group(1)}]' found in a LaTeX document using \\cite{{}}.",
                    file=sl.file,
                    line=sl.line_no,
                    excerpt=_line_excerpt(sl.text),
                    suggestion="Replace manual reference numbers with \\cite{key} so bibliography ordering stays single-source-of-truth.",
                )
            )
            break
    return findings


# --- Category F: Terminology CSV & Custom TOML Rules ---


def run_terminology_audit_text(ms: ParsedManuscript, raw_csv: str) -> list[Finding]:
    """Check manuscript against inline terminology CSV text (preferred_term, forbidden_aliases, note)."""
    raw = raw_csv.lstrip("\ufeff")
    if not raw.strip():
        return []
    reader = csv.DictReader(io.StringIO(raw))
    reader.fieldnames = [f.strip().lower() if f is not None else "" for f in (reader.fieldnames or [])]
    field_set = set(reader.fieldnames)
    alias_col = next((c for c in ("forbidden_aliases", "forbidden_variants", "aliases") if c in field_set), None)
    missing: list[str] = []
    if "preferred_term" not in field_set:
        missing.append("preferred_term")
    if alias_col is None:
        missing.append("forbidden_aliases")
    if missing:
        first_line = raw.splitlines()[0] if raw.splitlines() else ""
        hint = (
            " (semicolon ';' delimiter detected; re-export as standard comma-separated CSV)"
            if ";" in first_line and "," not in first_line
            else ""
        )
        raise ValueError(
            f"Terminology CSV is missing required column(s): {', '.join(missing)}{hint}. "
            "Expected headers: preferred_term, forbidden_aliases, note."
        )

    compiled_rules: list[tuple[str, str, re.Pattern[str], str]] = []
    for row in reader:
        pref = (row.get("preferred_term") or "").strip()
        aliases_raw = (row.get(alias_col) or "").strip()
        note = (row.get("note") or row.get("notes") or "").strip()
        aliases = [a.strip() for a in re.split(r"[;|,]", aliases_raw) if a.strip()]
        if pref and aliases:
            for alias in aliases:
                if re.match(r"^[A-Za-z0-9][A-Za-z0-9\s\-/]*[A-Za-z0-9]$", alias) or re.match(r"^[A-Za-z0-9]$", alias):
                    flags = 0 if (alias.isupper() and len(alias) >= 2) else re.IGNORECASE
                    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(alias) + r"(?![A-Za-z0-9])", flags)
                else:
                    pat = re.compile(re.escape(alias))
                compiled_rules.append((pref, alias, pat, note))

    findings: list[Finding] = []
    for sl in ms.lines:
        if sl.in_code:
            continue
        for pref, alias, pat, note in compiled_rules:
            if pat.search(sl.text):
                findings.append(
                    Finding(
                        rule_id="TRM-001",
                        severity=Severity.P1,
                        category="Terminology & Clarity",
                        message=f"Deprecated term/alias '{alias}' found; project terminology standard requires '{pref}'.",
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=_line_excerpt(sl.text),
                        suggestion=f"Replace '{alias}' with '{pref}'" + (f" ({note})." if note else "."),
                    )
                )
    return findings


def run_terminology_audit(ms: ParsedManuscript, terminology_csv: str | Path) -> list[Finding]:
    """Check manuscript against a user-maintained terminology.csv (preferred_term, forbidden_aliases, note)."""
    p = Path(terminology_csv)
    if not p.exists():
        raise FileNotFoundError(f"Terminology file not found: {p}")
    raw = p.read_text(encoding="utf-8-sig", errors="replace")
    return run_terminology_audit_text(ms, raw)


def _run_custom_regex_rules(ms: ParsedManuscript, cfg: PaperRigorConfig) -> list[Finding]:
    findings: list[Finding] = []
    for cr in cfg.custom_rules:
        flags = 0 if cr.case_sensitive else re.IGNORECASE
        try:
            pat = re.compile(cr.pattern, flags)
        except re.error as exc:
            raise ValueError(
                f"Invalid regex pattern in custom rule '{cr.rule_id}' ({cr.pattern!r}): {exc}"
            ) from exc
        sev = Severity(cr.severity) if cr.severity in ("P0", "P1", "P2") else Severity.P1
        for sl in ms.lines:
            if sl.in_code:
                continue
            m = pat.search(sl.text)
            if m:
                findings.append(
                    Finding(
                        rule_id=cr.rule_id,
                        severity=sev,
                        category=cr.category,
                        message=cr.message,
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=_line_excerpt(sl.text),
                        suggestion=cr.suggestion or "Review against your lab/venue custom style policy.",
                    )
                )
    return findings


SURFACE_FOLDING_ALLOWLIST: frozenset[str] = frozenset(
    {
        "ABS-002",
        "ABS-003",
        "ABS-004",
        "CLM-003",
        "FIG-001",
        "FIG-002",
        "INT-001",
        "INT-002",
        "PRV-002",
        "BIB-007",
        "BIB-009",
        "BIB-010",
        "RDG-006",
    }
)


def audit_manuscript(
    ms: ParsedManuscript,
    profile_name: str | None = None,
    config: PaperRigorConfig | None = None,
    bib_entries: list[BibEntry] | None = None,
    terminology_path: str | Path | None = None,
    ledger_path: str | Path | None = None,
    reading_notes_path: str | Path | None = None,
    *,
    terminology_text: str | None = None,
    ledger_text: str | None = None,
    reading_notes_text: str | None = None,
    data_claims_path: str | Path | None = None,
    data_claims_text: str | None = None,
    data_claims_base_dir: str | Path | None = None,
    focus: str | None = None,
    metrics_path: str | Path | None = None,
    metrics_text: str | None = None,
    recman_bridge_path: str | Path | None = None,
    recman_bridge_text: str | None = None,
    recman_root: str | Path | None = None,
    recman_bridge_scope: str | None = None,
    recman_bridge_max_age_hours: float | None = None,
    online_bib_verified: bool = False,
    claim_graph_path: str | Path | None = None,
    claim_graph_data: dict[str, object] | None = None,
    claim_graph_workspace_root: str | Path | None = None,
) -> AuditReport:
    """Run full manuscript audit combining prose/structure rules, zero-CSV revision consistency (CON-001..004), statistical & table integrity (STT-001..003, TBL-001..002), BibTeX, terminology, ledger, reading notes / citation-strength CSV, opt-in quantitative data claims / metrics.json, decoupled recman bridge, and optional Claim Graph (CGH-001..005)."""
    from .bibtex import audit_bibtex
    from .bridge import audit_recman_bridge, load_recman_bridge, parse_recman_bridge_text
    from .claim_graph import audit_claim_graph, load_claim_graph
    from .config import normalize_focus
    from .consistency import audit_manuscript_consistency
    from .data_claims import (
        audit_data_claims,
        audit_metrics_json,
        load_data_claims,
        load_metrics_json,
        parse_data_claims_text,
        parse_metrics_json_text,
    )
    from .evidence import audit_evidence_ledger, load_evidence_ledger, parse_evidence_ledger_text
    from .reading import (
        audit_citation_epistemic_alignment,
        load_reading_cards,
        load_reading_cards_from_text,
    )
    from .review_ledger import build_text_quote_anchor, compute_finding_fingerprint
    from .stats_table import audit_statistical_consistency, audit_tables_and_crossrefs

    resolved_profile = profile_name or (config.profile if config is not None else "general")
    cfg = config or PaperRigorConfig(profile=resolved_profile)
    profile = get_profile(resolved_profile)
    disabled = set(cfg.disabled_rules)

    raw_focus = focus if focus is not None else cfg.focus
    norm_focus = normalize_focus(raw_focus or "")
    resolved_focus = norm_focus or ("ai_risks" if profile.name == "ai_draft" else "all")

    findings = REGISTRY.run_all(ms, profile, cfg)

    executed_rules: list[str] = []
    for meta in REGISTRY.list_rules():
        if meta.rule_id in disabled:
            continue
        if meta.rule_id == "PRV-002" and not profile.require_data_availability:
            continue
        executed_rules.append(meta.rule_id)

    metrics: dict[str, object] = {
        "format": ms.format,
        "focus_mode": resolved_focus,
        "files_scanned": len(ms.included_files),
        "lines_scanned": len(ms.lines),
        "sections_detected": len(ms.sections),
        "captions_detected": len(ms.captions),
        "citations_detected": len(ms.citations),
    }

    # Zero-CSV internal manuscript revision consistency (CON-001..CON-004)
    con_findings, con_meta = audit_manuscript_consistency(ms, disabled_rules=disabled)
    findings.extend(con_findings)
    executed_rules.extend(con_meta.get("executed_rules", []))
    if con_meta.get("abstained"):
        metrics["consistency_abstained"] = con_meta["abstained"]

    # Pure-stdlib statistical reporting consistency (STT-001..STT-003)
    stt_findings, stt_meta = audit_statistical_consistency(ms, disabled_rules=disabled)
    findings.extend(stt_findings)
    executed_rules.extend(stt_meta.get("executed_rules", []))
    metrics["stats_tests_parsed"] = stt_meta.get("tests_parsed", 0)
    if stt_meta.get("abstained"):
        metrics["stats_abstained"] = stt_meta["abstained"]

    # Structured table-to-prose & cross-reference integrity (TBL-001..TBL-002)
    tbl_findings, tbl_meta = audit_tables_and_crossrefs(ms, disabled_rules=disabled)
    findings.extend(tbl_findings)
    executed_rules.extend(tbl_meta.get("executed_rules", []))
    metrics["tables_parsed"] = tbl_meta.get("tables_parsed", 0)
    if tbl_meta.get("abstained"):
        metrics["tables_abstained"] = tbl_meta["abstained"]

    checked_areas: list[str] = [
        "manuscript_structure",
        "revision_consistency_CON",
        "statistical_consistency_STT",
        "table_integrity_TBL",
    ]
    unchecked_areas: list[str] = []
    abstained_total = (
        len(con_meta.get("abstained", []))
        + len(stt_meta.get("abstained", []))
        + len(tbl_meta.get("abstained", []))
    )

    if bib_entries is not None:
        bib_report = audit_bibtex(
            bib_entries,
            manuscript=ms,
            extra_protected_terms=cfg.protected_bib_terms,
            disabled_rules=cfg.disabled_rules,
        )
        findings.extend(bib_report.findings)
        executed_rules.extend(bib_report.executed_rules)
        metrics["bib_entries"] = bib_report.metrics.get("bib_entries", 0)
        checked_areas.append("bibtex_local")
        if online_bib_verified:
            checked_areas.append("bibtex_online_doi")
        else:
            unchecked_areas.append(
                "online_doi_registry_not_run (use --verify-online / verify_bibtex_online to check DOI existence and retractions)"
            )
    elif ms.citations:
        unchecked_areas.append("bibtex_not_provided (citation keys and DOIs were not cross-checked)")

    if (terminology_path or terminology_text) and "TRM-001" not in disabled:
        if terminology_path:
            findings.extend(run_terminology_audit(ms, terminology_path))
        elif terminology_text:
            findings.extend(run_terminology_audit_text(ms, terminology_text))
        executed_rules.append("TRM-001")
        metrics["terminology_checked"] = True
        checked_areas.append("terminology")

    loaded_ledger_rows = None
    if ledger_path or ledger_text:
        loaded_ledger_rows = (
            load_evidence_ledger(ledger_path) if ledger_path else parse_evidence_ledger_text(ledger_text or "")
        )
        ev_report = audit_evidence_ledger(
            loaded_ledger_rows,
            bib_entries=bib_entries,
            base_dir=Path(ledger_path).parent if ledger_path else None,
            target_name=str(ledger_path or "<inline_ledger.csv>"),
            disabled_rules=cfg.disabled_rules,
        )
        findings.extend(ev_report.findings)
        executed_rules.extend(ev_report.executed_rules)
        metrics["ledger_claims"] = len(loaded_ledger_rows)
        checked_areas.append("evidence_ledger")

    loaded_dc_rows = None
    if data_claims_path or data_claims_text:
        loaded_dc_rows = (
            load_data_claims(data_claims_path)
            if data_claims_path
            else parse_data_claims_text(data_claims_text or "")
        )
        dc_base: Path | None
        if data_claims_base_dir is not None:
            dc_base = Path(data_claims_base_dir)
        elif data_claims_path:
            dc_base = Path(data_claims_path).parent
        elif ms.path and not ms.path.startswith("<"):
            dc_base = Path(ms.path).parent
        else:
            dc_base = None
        dc_report = audit_data_claims(
            loaded_dc_rows,
            base_dir=dc_base,
            manuscript=ms,
            target_name=str(data_claims_path or "<inline_data_claims.csv>"),
            disabled_rules=cfg.disabled_rules,
        )
        findings.extend(dc_report.findings)
        executed_rules.extend(dc_report.executed_rules)
        metrics["data_claims_total"] = len(loaded_dc_rows)
        metrics["data_claims_passed"] = dc_report.metrics.get("checks_passed", 0)
        metrics["data_claims_failed"] = dc_report.metrics.get("checks_failed", 0)
        metrics["data_claims_abstained"] = dc_report.metrics.get("checks_abstained", 0)
        abstained_total += int(dc_report.metrics.get("checks_abstained", 0) or 0)
        checked_areas.append("data_claims_L2")

    if metrics_path or metrics_text:
        m_specs = load_metrics_json(metrics_path) if metrics_path else parse_metrics_json_text(metrics_text or "{}")
        m_report = audit_metrics_json(
            m_specs,
            ms,
            target_name=str(metrics_path or "<inline_metrics.json>"),
            disabled_rules=cfg.disabled_rules,
        )
        findings.extend(m_report.findings)
        executed_rules.extend(m_report.executed_rules)
        metrics["metrics_json_total"] = len(m_specs)
        metrics["metrics_json_passed"] = m_report.metrics.get("checks_passed", 0)
        metrics["metrics_json_failed"] = m_report.metrics.get("checks_failed", 0)
        metrics["metrics_json_abstained"] = m_report.metrics.get("checks_abstained", 0)
        abstained_total += int(m_report.metrics.get("checks_abstained", 0) or 0)
        checked_areas.append("metrics_json_L1")

    if not (data_claims_path or data_claims_text or metrics_path or metrics_text):
        unchecked_areas.append(
            "source_data_not_bound (use 'paperrigor data audit-sheet' for L0 manual 5-min check, or pass --metrics / --data-claims)"
        )

    if (reading_notes_path or reading_notes_text) and "CIT-005" not in disabled:
        cards = (
            load_reading_cards(reading_notes_path)
            if reading_notes_path
            else load_reading_cards_from_text(reading_notes_text or "", source_file="<inline_notes>")
        )
        findings.extend(audit_citation_epistemic_alignment(ms, cards))
        executed_rules.append("CIT-005")
        metrics["reading_cards"] = len(cards)
        checked_areas.append("citation_epistemic_CIT005")
    elif ms.citations:
        unchecked_areas.append(
            "citation_tone_shift_unchecked (provide 3-column citation_strength.csv or reading notes for CIT-005)"
        )

    loaded_brg_rows = None
    if recman_bridge_path or recman_bridge_text:
        loaded_brg_rows, brg_meta = (
            load_recman_bridge(recman_bridge_path)
            if recman_bridge_path
            else parse_recman_bridge_text(recman_bridge_text or "")
        )
        eff_bscope = recman_bridge_scope or cfg.recman_bridge_scope or "auto"
        eff_max_age = (
            recman_bridge_max_age_hours
            if recman_bridge_max_age_hours is not None
            else cfg.recman_bridge_max_age_hours
        )
        brg_report = audit_recman_bridge(
            loaded_brg_rows,
            bridge_meta=brg_meta,
            bridge_path=recman_bridge_path,
            manuscript=ms,
            manuscript_path=ms.path if ms.path and not ms.path.startswith("<") else None,
            ledger_rows=loaded_ledger_rows,
            data_claim_rows=loaded_dc_rows,
            recman_root=recman_root if recman_root is not None else (cfg.recman_root or None),
            scope=eff_bscope,
            max_age_hours=eff_max_age,
            target_name=str(recman_bridge_path or "<inline_evidence_bridge.csv>"),
            disabled_rules=cfg.disabled_rules,
        )
        findings.extend(brg_report.findings)
        executed_rules.extend(brg_report.executed_rules)
        metrics["recman_bridge"] = brg_report.metrics
        checked_areas.append("recman_bridge")

    if claim_graph_path or claim_graph_data is not None:
        cg_obj = load_claim_graph(claim_graph_path) if claim_graph_path else dict(claim_graph_data or {})
        cg_root: Path | None = None
        if claim_graph_workspace_root is not None:
            cg_root = Path(claim_graph_workspace_root)
        elif claim_graph_path:
            cg_root = Path(claim_graph_path).parent
        elif ms.path and not ms.path.startswith("<"):
            cg_root = Path(ms.path).parent
        cg_report = audit_claim_graph(
            cg_obj,
            bib_entries=bib_entries,
            data_claims=loaded_dc_rows,
            bridge_rows=loaded_brg_rows,
            manuscript=ms,
            workspace_root=cg_root,
            target_label=str(claim_graph_path or "<inline_claim_graph.json>"),
        )
        findings.extend(cg_report.findings)
        executed_rules.extend(cg_report.executed_rules)
        metrics["claim_graph"] = cg_report.metrics
        checked_areas.append("claim_graph_CGH")

    if disabled:
        findings = [f for f in findings if f.rule_id not in disabled]

    # Attach edit-resilient TextQuoteAnchor + section-independent fingerprint to findings
    for f in findings:
        if f.anchor is None and f.line > 0 and ms.lines:
            f.anchor = build_text_quote_anchor(ms, line_no=f.line, file=f.file, quote_exact=f.excerpt)
        if not f.fingerprint:
            q_txt = (f.anchor.get("exact") if isinstance(f.anchor, dict) else "") or f.excerpt or f.message[:100]
            pref = f.anchor.get("prefix", "") if isinstance(f.anchor, dict) else ""
            suff = f.anchor.get("suffix", "") if isinstance(f.anchor, dict) else ""
            f.fingerprint = compute_finding_fingerprint(f.rule_id, str(q_txt), str(pref), str(suff))

    # Focus filtering (ai_risks folds only allowlisted low-value surface rules while preserving them in metrics)
    if resolved_focus == "ai_risks":
        kept_findings: list[Finding] = []
        folded_findings: list[Finding] = []
        for f in findings:
            if f.rule_id in SURFACE_FOLDING_ALLOWLIST:
                folded_findings.append(f)
            else:
                kept_findings.append(f)
        findings = kept_findings
        metrics["folded_surface_count"] = len(folded_findings)
        metrics["folded_surface_findings"] = [f.to_dict() for f in folded_findings]

    metrics["verification_coverage"] = {
        "checked_areas": checked_areas,
        "unchecked_areas": unchecked_areas,
        "abstained_checks": abstained_total,
        "fully_verified": (len(unchecked_areas) == 0 and abstained_total == 0),
    }

    return AuditReport(
        target=ms.path,
        profile=profile.name,
        findings=findings,
        metrics=metrics,
        executed_rules=sorted(set(executed_rules)),
    )


EXTRA_RULES_CATALOG: list[tuple[str, str, str, str]] = [
    ("BIB-001", "Citation Hygiene", "P0", "Duplicate BibTeX citation keys."),
    ("BIB-002", "Citation Hygiene", "P1", "Missing required bibliographic fields for entry type."),
    ("BIB-003", "Citation Hygiene", "P1", "Malformed DOI syntax."),
    ("BIB-004", "Citation Hygiene", "P0", "Duplicate DOI across multiple BibTeX entries."),
    ("BIB-005", "Citation Hygiene", "P2", "Journal or conference entry missing DOI field."),
    ("BIB-006", "Citation Hygiene", "P1", "Possible duplicate entry sharing normalized title."),
    ("BIB-007", "Citation Hygiene", "P2", "Unprotected case-sensitive acronyms or chemical formulas in title."),
    ("BIB-008", "Citation Hygiene", "P1", "Mixed Cyrillic/Latin lookalike characters in author or title fields."),
    ("BIB-009", "Citation Hygiene", "P2", "Single hyphen in page range instead of BibTeX en-dash (--)."),
    ("BIB-010", "Citation Hygiene", "P2", "Year mismatch between citation key and year field."),
    ("BIB-011", "Citation Hygiene", "P2", "Preprint entry reminder to verify if peer-reviewed version exists."),
    ("BIB-012", "Citation Hygiene", "P1", "Internal draft notes or TODO workflow labels left in note/annote/howpublished fields."),
    ("BIB-013", "Online Citation Verification", "P0", "DOI invalid or not found in Crossref or OpenAlex (explicit --verify-online opt-in)."),
    ("BIB-014", "Online Citation Verification", "P0", "Cited DOI flagged as RETRACTED in Crossref or OpenAlex (explicit --verify-online opt-in)."),
    ("BIB-015", "Online Citation Verification", "P1", "BibTeX title or year mismatches canonical registry record (explicit --verify-online opt-in)."),
    ("BIB-016", "Online Citation Verification", "P2", "Online DOI verification incomplete because registries were unreachable or timed out (explicit --verify-online opt-in)."),
    ("BIB-017", "Online Citation Verification", "P2", "Verification blind spot: published journal/conference entry lacks a DOI so online check was skipped (not flagged as fake, not verified)."),
    ("BRG-001", "Evidence Bridge (recman)", "P0", "Joined recman bridge ID is missing, or referenced artifact is missing/out-of-root (opt-in --recman-bridge)."),
    ("BRG-002", "Evidence Bridge (recman)", "P0", "Manuscript or ledger cites a superseded/deprecated recman evidence record (resolves superseded_by chain)."),
    ("BRG-003", "Evidence Bridge (recman)", "P0", "Joined recman artifact shows unsynced content drift, malformed/contradictory sha256 vs sha256_12 fields, or live SHA-256 mismatch (full sha256 preferred, sha256_12 fallback) against --recman-root."),
    ("BRG-004", "Evidence Bridge (recman)", "P2", "recman bridge snapshot is stale (older than manuscript edit or max_age_hours) or 0 rows joined in manuscript scope."),
    ("CGH-001", "Claim Graph (Pre-Writing)", "P0", "Core claim node has no valid supporting evidence edge in claim_graph.json."),
    ("CGH-002", "Claim Graph (Pre-Writing)", "P0", "Broken/dangling claim-graph node, BibTeX key, data/recman record, workspace file path, or unanchored manuscript_anchor."),
    ("CGH-003", "Claim Graph (Pre-Writing)", "P1", "Claim epistemic strength exceeds its strongest valid supporting evidence node."),
    ("CGH-004", "Claim Graph (Pre-Writing)", "P1", "Claim has a contradicting evidence edge without qualification edge, condition_scope, or concession framing."),
    ("CGH-005", "Claim Graph (Pre-Writing)", "P1", "Claim marked requires_data lacks verified primary data/recman/table evidence."),
    ("CIT-001", "Citations & Cross-References", "P0", "Dangling citation key in manuscript missing from .bib file."),
    ("CIT-002", "Citations & Cross-References", "P2", "Uncited (orphan) BibTeX entry never referenced in manuscript."),
    ("CIT-005", "Reading-to-Writing Alignment", "P1", "Citation strength/tone inflation: L1 claim citing L3/L4/L5/Layer-1 or unhedged L2 claim citing L4/L5 notes or 3-column citation_strength.csv."),
    ("CON-001", "Revision Consistency", "P0", "Zero-CSV cross-section total sample size (n/N) drift across Abstract, Methods, Results, and Conclusion (with subgroup & attrition guards)."),
    ("CON-002", "Revision Consistency", "P0", "Zero-CSV Figure/Table caption vs. body text conflict on the same anchor's n or mean +/- SD (SI unit & rounding aware)."),
    ("CON-003", "Revision Consistency", "P0", "Zero-CSV repeated pr:metric=/pr:claim= tag or Abstract vs. Results/Conclusion headline metric drift."),
    ("CON-004", "Revision Consistency", "P2", "Advisory: potential directional spin between Abstract/Conclusion positive claim and Results non-significant outcome on shared terms."),
    ("DAT-001", "Quantitative Source Verification", "P0", "Invalid/duplicate claim_id, unknown pr:metric key, unsupported op, or missing/out-of-workspace source_file (opt-in)."),
    ("DAT-002", "Quantitative Source Verification", "P0", "Source computation, filter syntax, rounding_mode, or regex error in data_claims.csv or metrics.json (opt-in)."),
    ("DAT-003", "Quantitative Source Verification", "P0", "Incompatible physical or statistical unit between source table / metrics.json and reported value (opt-in)."),
    ("DAT-004", "Quantitative Source Verification", "P0", "Reported quantitative value (n/N, %, mean +/- SD, median [Q1, Q3], range, or scalar) mismatches source data or metrics.json beyond declared rounding (opt-in)."),
    ("DAT-005", "Quantitative Source Verification", "P1", "Conservative abstention: bound manuscript anchor missing or span contains multiple ambiguous candidates (opt-in)."),
    ("DAT-006", "Quantitative Source Verification", "P1", "Data claim or metrics.json entry has neither reported_value nor any active manuscript tag/anchor so nothing was verified (opt-in)."),
    ("EVD-001", "Evidence Provenance", "P0", "Missing or duplicate claim_id in provenance ledger."),
    ("EVD-002", "Evidence Provenance", "P0", "Invalid evidence_tier, reading_depth, or verification_status."),
    ("EVD-003", "Evidence Provenance", "P0", "UNVERIFIED_DESIGN claim improperly marked VERIFIED."),
    ("EVD-004", "Evidence Provenance", "P0", "ABSTRACT_ONLY citation feeding a figure/table or marked VERIFIED without full-text check."),
    ("EVD-005", "Evidence Provenance", "P1", "Quantitative claim missing condition_scope."),
    ("EVD-006", "Evidence Provenance", "P0", "Empty or broken source_ref (missing bib: key, empty recman: ID, or unsafe/missing file: artifact)."),
    ("EVD-007", "Evidence Provenance", "P0", "Unresolved CONFLICT verification_status in provenance ledger."),
    ("RDG-001", "Reading Boundary", "P1", "Comma-participle mechanism smuggling (e.g., ', confirming that...')."),
    ("RDG-002", "Reading Boundary", "P1", "Unmeasured causal leap via 'due to / driven by / caused by'."),
    ("RDG-003", "Reading Boundary", "P0", "Conflating non-significant p-value (p > 0.05) with proof of no effect."),
    ("RDG-004", "Reading Boundary", "P1", "High R^2 or linear correlation overclaimed as sole mechanism."),
    ("RDG-005", "Reading Boundary", "P1", "Extrapolation from preliminary/benchtop evidence to clinical or universal claims."),
    ("RDG-006", "Reading Boundary", "P2", "Redundant stacked hedges (e.g., 'may possibly suggest')."),
    ("REB-001", "Peer-Review Rebuttal", "P1", "Missing declaration of tracked-changes vs. clean manuscript line numbering."),
    ("REB-002", "Peer-Review Rebuttal", "P0", "Unresolved placeholder markers (TODO/TBD/INSERT) in response letter."),
    ("REB-003", "Peer-Review Rebuttal", "P1", "Confrontational, defensive, or unsubstantiated dismissive phrasing toward reviewers."),
    ("REB-004", "Peer-Review Rebuttal", "P0", "Reviewer comment missing from response letter."),
    ("REB-005", "Peer-Review Rebuttal", "P0", "Inverted or out-of-bounds line number against revised manuscript."),
    ("REB-006", "Peer-Review Rebuttal", "P2", "Few verbatim quoted manuscript revisions relative to response items."),
    ("REV-001", "Revision Closure", "P0", "Phantom revision quote, unchanged-v1 quote, unchanged target section, or wording drift (P1) against v2 manuscript."),
    ("REV-002", "Revision Closure", "P0", "Reviewer/advisor comment missing or left with unresolved placeholders in the response letter."),
    ("REV-003", "Revision Closure", "P1", "Rebuttal declining modification lacks substantive justification beyond polite boilerplate."),
    ("REV-004", "Revision Closure", "P0", "Revision introduced a new P0/P1 audit regression in v2 that was absent in v1."),
    ("STT-001", "Statistical Consistency", "P0", "Gross/decision statistical mismatch: reported p-value crosses alpha=0.05 relative to test statistic and df (rounding-interval aware)."),
    ("STT-002", "Statistical Consistency", "P1", "Minor statistical p-value rounding/computation mismatch (same side of alpha=0.05) or Methods-level adjusted/one-tailed advisory."),
    ("STT-003", "Statistical Consistency", "P0", "Impossible statistical boundary (p = 0.000, p > 1, |r| > 1, chi2/F < 0, non-positive df, or point estimate outside reported CI)."),
    ("TBL-001", "Table Integrity", "P0", "Body prose citing a Table contradicts numeric cells in that structured Markdown/LaTeX/Word table."),
    ("TBL-002", "Table Integrity", "P1", "Structural table anomaly (ragged column widths, Total-row sum mismatch) or dangling/uncited Table/Figure cross-reference."),
]


def get_all_rules_catalog(category_filter: str = "") -> list[dict[str, str]]:
    """Return sorted catalog of all built-in PaperRigor rules across manuscript, BibTeX, reading, ledger, data, consistency, bridge, and rebuttal."""
    rows: list[tuple[str, str, str, str]] = [
        (m.rule_id, m.category, m.default_severity.value, m.description)
        for m in REGISTRY.list_rules()
    ]
    rows.append(("TRM-001", "Terminology & Clarity", "P1", "Deprecated term/alias found against project terminology CSV."))
    rows.extend(EXTRA_RULES_CATALOG)
    rows.sort(key=lambda r: r[0])

    if category_filter:
        needle = category_filter.strip().lower()
        rows = [r for r in rows if needle in r[1].lower() or needle in r[0].lower()]

    return [
        {"rule_id": rid, "severity": sev, "category": cat, "description": desc}
        for rid, cat, sev, desc in rows
    ]

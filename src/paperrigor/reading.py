"""Academic reading decoder, Zotero/Obsidian note bridge, and citation-epistemic alignment.

Unifies sentence-level reading comprehension (L1-L5 epistemic strength, result vs.
inference boundaries, syntax/negation/equation/caption caveats) with manuscript
provenance ledgers and citation-inflation auditing (CIT-005).
"""

from __future__ import annotations

import csv
import io
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .evidence import LEDGER_HEADERS
from .models import AuditReport, Finding, LedgerRow, ParsedManuscript, Severity

# ---------------------------------------------------------------------------
# Epistemic strength (L1-L5) cue patterns (English + Chinese)
# ---------------------------------------------------------------------------

EPISTEMIC_RANK = {"L1": 5, "L2": 4, "L3": 3, "L4": 2, "L5": 1, "NEUTRAL": 0}
EPISTEMIC_LABELS = {
    "L1": "Strong Assertion / Exclusive Confirmation (强断言/证实)",
    "L2": "Moderate-Strong Support (中强支持/稳健表明)",
    "L3": "Neutral / Conditional Indication (中性指向/条件相容)",
    "L4": "Cautious Speculation / Partial Attribution (谨慎推测/部分归因)",
    "L5": "Open Hypothesis / Tentative Speculation (弱猜想/待验证假设)",
    "NEUTRAL": "Descriptive / Factual Statement (中性陈述)",
}

_L5_RE = re.compile(
    r"\b(?:one\s+plausible\s+explanation|plausibly|we\s+(?:hypothesize|speculate|conjecture)|"
    r"remains?\s+to\s+be\s+(?:tested|established|determined|verified|investigated)|"
    r"tentative(?:ly)?|open\s+hypothesis|speculative)\b|"
    r"(?:一种可能的解释|推测|猜想|假设尚待|有待(?:直接)?检验|尚待验证)",
    re.IGNORECASE,
)

_L4_RE = re.compile(
    r"\b(?:may\s+(?:arise|account|reflect|contribute|explain|modulate|originate|be\s+attributed)|"
    r"could\s+(?:arise|account|reflect|contribute|explain|indicate|stem)|"
    r"likely\s+(?:reflects?|arises?|stems?|accounts?)|"
    r"at\s+least\s+in\s+part|partially\s+(?:account|explain|reflect)|"
    r"might\s+(?:reflect|explain|arise|contribute))\b|"
    r"(?:可能源于|可能归因于|至少(?:在一定程度上)?可能|部分可能)",
    re.IGNORECASE,
)

_L3_RE = re.compile(
    r"\b(?:suggest(?:s|ed|ing)?|point(?:s|ed)?\s+to|(?:is|are|be)\s+consistent\s+with|"
    r"compatible\s+with|support(?:s|ed)?\s+the\s+view\s+that|appears?\s+to|tend(?:s|ed)?\s+to)\b|"
    r"(?:提示|倾向于表明|与.{0,12}相容|符合.{0,12}假设)",
    re.IGNORECASE,
)

_L2_RE = re.compile(
    r"\b(?:show(?:s|ed|n)?|reveal(?:s|ed)?|indicate(?:s|d)?|"
    r"provide(?:s|d)?\s+(?:strong|compelling|robust)\s+evidence|"
    r"consistently\s+(?:precedes?|outperforms?|exhibits?|reduces?|increases?)|"
    r"markedly|substantially)\b|"
    r"(?:表明|揭示|显示|有力支持|一致表明)",
    re.IGNORECASE,
)

_L1_RE = re.compile(
    r"\b(?:unambiguously|conclusively|exclusively|definitively|definitely|"
    r"(?:clearly\s+)?prove(?:s|d|n)?|demonstrate(?:s|d)?|confirm(?:s|ed)?|"
    r"(?:directly|clearly|conclusively|definitively)\s+establish(?:es|ed)?|"
    r"establish(?:es|ed)?\s+(?:that|conclusively|definitively|causality|superior|a\s+(?:causal|direct|definitive))|"
    r"sole\s+rate-limiting|sole\s+mechanism)\b|"
    r"(?:明确证实|严格证明|确证|完全证实|证明了|证实了)",
    re.IGNORECASE,
)

_NEGATED_L1_RE = re.compile(
    r"\b(?:do(?:es)?\s+not|did\s+not|cannot|can\s+not|fail(?:s|ed)?\s+to|unable\s+to|"
    r"not\s+(?:yet\s+)?|neither\s+[^.;]{0,30}\s+nor)\s+"
    r"(?:unambiguously\s+|conclusively\s+|clearly\s+)?"
    r"(?:prove|demonstrate|confirm|establish)\b|"
    r"(?:并未|未能|不能|无法|尚不足以)(?:证明|证实|确证)",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Reading-to-writing boundary & trap patterns (RDG-001..RDG-006)
# ---------------------------------------------------------------------------

_RDG_001_SMUGGLE_RE = re.compile(
    r",\s*(?:confirming|proving|demonstrating|establishing)\s+that\b",
    re.IGNORECASE,
)
_RDG_002_DUE_TO_RE = re.compile(
    r"\b(?:increased|decreased|fell|rose|dropped|declined|improved|reduced)\b[^.;]{0,90}"
    r"\b(?:due\s+to|driven\s+by|caused\s+by|owing\s+to)\b",
    re.IGNORECASE,
)
_RDG_003_NS_NO_EFFECT_RE = re.compile(
    r"(?:no\s+statistically\s+significant\s+difference|not\s+statistically\s+significant|"
    r"\bp\s*[=>≥]\s*0\.[0-9]+)"
    r"[^.;]{0,90}\b(?:proving|demonstrating|confirming|showing|meaning)(?:\s+that)?\b"
    r"[^.;]{0,60}\b(?:no\s+(?:effect|impact|difference|toxicity|change|bias|influence)|"
    r"does\s+not\s+affect|has\s+no\s+effect)\b",
    re.IGNORECASE,
)
_RDG_004_R2_SOLE_RE = re.compile(
    r"(?:\bR\s*(?:\^?2|²)\s*=\s*0\.\d+|well\s+described\s+by|fits?\s+[^.;]{0,30}closely)"
    r"[^.;]{0,90}\b(?:demonstrates?|proves?|confirms?)(?:\s+that)?\b"
    r"[^.;]{0,60}\b(?:sole|only|unique|exclusively)\b",
    re.IGNORECASE,
)
_RDG_005_BENCHTOP_EXTRAP_RE = re.compile(
    r"\b(?:benchtop|indoor|in\s+vitro|preliminary|simulated|simulation|laboratory|lab-scale)\b"
    r"[^.;]{0,120}\b(?:ensuring|guaranteeing|will\s+definitely\s+work|"
    r"(?:proves?|demonstrates?|confirms?|establishes?)\s+[^.;]{0,40}"
    r"(?:universal|real-world|clinical|outdoor|field)|"
    r"reliable\s+[^.;]{0,30}(?:outdoor|field|clinical|real-world))\b",
    re.IGNORECASE,
)
_HEDGE_MISMATCH_RE = re.compile(
    r"\b(?:preliminary|pilot|exploratory|initial)\s+(?:simulations?|results?|data|experiments?|tests?)\b"
    r"[^.;]{0,60}\b(?:prove(?:s|d)?|definitely|conclusively|unambiguously|all\s+real-world)\b",
    re.IGNORECASE,
)
_REDUNDANT_HEDGE_RE = re.compile(
    r"\b(?:might\s+possibly|may\s+possibly|may\s+perhaps|might\s+perhaps|could\s+possibly\s+perhaps|"
    r"probably\s+might|possibly\s+may)\b",
    re.IGNORECASE,
)

# Scope, syntax, equation & caption comprehension cues
_PARTIAL_NEG_RE = re.compile(
    r"\bnot\s+(?:all|every|consistently|always|necessarily|uniformly|exclusively|solely|entirely)\b",
    re.IGNORECASE,
)
_ONLY_INVERSION_RE = re.compile(
    r"\bOnly\s+(?:after|when|by|under|within|at|for)\b[^.;]{0,90}\b(?:did|does|do|can|will|was|were)\b"
)
_RATHER_THAN_RE = re.compile(r"\brather\s+than\b|\balone\b", re.IGNORECASE)
_EQ_SLOT_RE = re.compile(
    r"\b(?:is\s+approximated\s+by|approximation\s+holds?|holds?\s+(?:when|for|in)|"
    r"valid\s+(?:for|in)|evaluated\s+at|in\s+the\s+limit|"
    r"reduces\s+to|subject\s+to|scales?\s+(?:inversely\s+)?with|"
    r"apparent\s+[a-z\-]+\s+(?:rate|constant|diffusivity|mobility))\b",
    re.IGNORECASE,
)
_CAPTION_CAVEAT_RE = re.compile(
    r"\b(?:Note\s+that\b[^.]{0,120}(?:artifact|charging|background|saturat|truncat|log|excluded|normalized)|"
    r"normalized\s+to|scale\s+bars?|interquartile\s+range|IQR|post\s+hoc|independent\s+biological\s+replicates)\b",
    re.IGNORECASE,
)
_TEMPORAL_VS_CAUSAL_RE = re.compile(r"\bprecedes?\b", re.IGNORECASE)


@dataclass
class SentenceDecode:
    """Decoded epistemic and structural analysis of a single academic sentence."""

    sentence: str
    line_no: int
    epistemic_level: str
    epistemic_label: str
    epistemic_cues: list[str] = field(default_factory=list)
    claim_layer: str = "OBSERVATION"
    scope_and_syntax_cues: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "line": self.line_no,
            "sentence": self.sentence,
            "epistemic_level": self.epistemic_level,
            "epistemic_label": self.epistemic_label,
            "epistemic_cues": self.epistemic_cues,
            "claim_layer": self.claim_layer,
            "scope_and_syntax_cues": self.scope_and_syntax_cues,
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class ReadingCard:
    """A structured reading note linked to a durable citekey."""

    citekey: str
    quote: str
    epistemic_level: str = "NEUTRAL"
    claim_layer: str = "OBSERVATION"
    page: str = ""
    layer: int = 2
    title: str = ""
    source_file: str = ""
    line_no: int = 0
    scope_conditions: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    user_note: str = ""
    zotero_link: str = ""
    boundary_alerts: list[str] = field(default_factory=list)
    has_direct_quote: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "citekey": self.citekey,
            "title": self.title,
            "source_file": self.source_file,
            "line": self.line_no,
            "page": self.page,
            "layer": self.layer,
            "epistemic_level": self.epistemic_level,
            "claim_layer": self.claim_layer,
            "quote": self.quote,
            "has_direct_quote": self.has_direct_quote,
            "scope_conditions": self.scope_conditions,
            "caveats": self.caveats,
            "user_note": self.user_note,
            "zotero_link": self.zotero_link,
            "boundary_alerts": self.boundary_alerts,
        }


def _split_academic_sentences(text: str) -> list[tuple[int, str]]:
    """Split text into (1-based line_no, sentence) pairs without breaking on Fig./et al./e.g."""
    protected_abbr = re.compile(
        r"\b(?:Fig|Figs|Eq|Eqs|Ref|Refs|Tab|Sec|No|Vol|Dr|Prof|al|vs|e\.g|i\.e|n\.s|p)\.",
        re.IGNORECASE,
    )
    results: list[tuple[int, str]] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        # Protect abbreviations and decimals temporarily
        masked = protected_abbr.sub(lambda m: m.group(0).replace(".", "\x00"), stripped)
        masked = re.sub(r"(?<=\d)\.(?=\d)", "\x00", masked)
        parts = re.split(r"(?<=[.!?])\s+|(?<=[。！？])\s*", masked)
        for p in parts:
            s = p.replace("\x00", ".").strip()
            if s:
                results.append((line_no, s))
    return results


def classify_epistemic_level(sentence: str) -> tuple[str, str, list[str]]:
    """Classify a sentence on the L1-L5 epistemic strength scale.

    When explicit uncertainty markers (L5/L4) co-occur with reporting verbs,
    cautious framing governs the overall epistemic strength unless an unhedged
    L1 booster explicitly overrides the clause (flagged separately if mismatched).
    """
    cues: list[str] = []
    l5_hits = [m.group(0) for m in _L5_RE.finditer(sentence)]
    l4_hits = [m.group(0) for m in _L4_RE.finditer(sentence)]
    l3_hits = [m.group(0) for m in _L3_RE.finditer(sentence)]
    l2_hits = [m.group(0) for m in _L2_RE.finditer(sentence)]
    l1_raw = [m.group(0) for m in _L1_RE.finditer(sentence)]
    neg_match = _NEGATED_L1_RE.search(sentence)
    l1_hits = [] if neg_match else l1_raw
    neg_cues = [f"negated L1: {neg_match.group(0)}"] if neg_match else []

    # Check strongest mismatch first: if L1 booster appears without L5 open-hypothesis qualifier
    if l5_hits:
        cues = l5_hits + neg_cues
        return "L5", EPISTEMIC_LABELS["L5"], cues
    if l4_hits and not l1_hits:
        cues = l4_hits + neg_cues
        return "L4", EPISTEMIC_LABELS["L4"], cues
    if l1_hits:
        cues = l1_hits
        return "L1", EPISTEMIC_LABELS["L1"], cues
    if l3_hits:
        cues = l3_hits + neg_cues
        return "L3", EPISTEMIC_LABELS["L3"], cues
    if l2_hits:
        cues = l2_hits + neg_cues
        return "L2", EPISTEMIC_LABELS["L2"], cues
    return "NEUTRAL", EPISTEMIC_LABELS["NEUTRAL"], neg_cues


def _classify_claim_layer(sentence: str) -> str:
    """Classify the dominant scientific statement layer of a sentence."""
    if _RDG_005_BENCHTOP_EXTRAP_RE.search(sentence) or re.search(
        r"\b(?:future\s+work|establish(?:es|ing)?\s+a\s+baseline\s+for|generalize\s+to)\b",
        sentence,
        re.IGNORECASE,
    ):
        return "EXTRAPOLATION"
    if re.search(r"^\s*(?:Fig\.|Figure|Table|图|表)\s*\d+", sentence, re.IGNORECASE) or _CAPTION_CAVEAT_RE.search(sentence):
        return "CAPTION_OR_NOTE"
    if _EQ_SLOT_RE.search(sentence):
        return "EQUATION_OR_METHOD"
    if re.search(r"\b(?:p\s*[<=>≤≥]\s*0\.\d+|R\s*(?:\^?2|²)\s*=|Kruskal|ANOVA|IQR|SD|SEM|CI)\b", sentence):
        return "STATISTICAL_OR_FIT"
    if _L5_RE.search(sentence) or _L4_RE.search(sentence) or _L3_RE.search(sentence):
        return "INFERENCE"
    return "OBSERVATION"


def decode_academic_text(text: str, target_name: str = "<excerpt>") -> dict[str, Any]:
    """Decode an academic English/bilingual excerpt for reading comprehension and claim fidelity."""
    sentences = _split_academic_sentences(text)
    decoded: list[SentenceDecode] = []
    all_findings: list[Finding] = []
    level_counts: dict[str, int] = {"L1": 0, "L2": 0, "L3": 0, "L4": 0, "L5": 0, "NEUTRAL": 0}

    for line_no, sent in sentences:
        level, label, cues = classify_epistemic_level(sent)
        level_counts[level] = level_counts.get(level, 0) + 1
        layer = _classify_claim_layer(sent)
        scope_cues: list[str] = []
        s_findings: list[Finding] = []

        # RDG-001: Comma-participle mechanism smuggling
        m1 = _RDG_001_SMUGGLE_RE.search(sent)
        if m1:
            s_findings.append(
                Finding(
                    rule_id="RDG-001",
                    severity=Severity.P1,
                    category="Reading-Writing Boundary",
                    message=f"Comma-participle inference smuggling ('{m1.group(0).strip()}'): separates a measured result from an unverified mechanistic inference inside one clause.",
                    file=target_name,
                    line=line_no,
                    excerpt=sent[:180],
                    suggestion="Split observation and inference into two clauses/sentences; use 'is consistent with ... although direct evidence is required' unless the mechanism was directly measured.",
                    reference="Reading Lab R01 / Epistemic Boundary Audit",
                )
            )

        # RDG-002: Hidden causal attribution via due to / driven by
        m2 = _RDG_002_DUE_TO_RE.search(sent)
        if m2:
            s_findings.append(
                Finding(
                    rule_id="RDG-002",
                    severity=Severity.P1,
                    category="Reading-Writing Boundary",
                    message="Implicit causal attribution ('due to / driven by / caused by') attached to a metric change.",
                    file=target_name,
                    line=line_no,
                    excerpt=sent[:180],
                    suggestion="Verify whether the mediator was directly measured and confounders controlled; otherwise reframe as association or 'may reflect'.",
                    reference="Reading Lab R03 / Causal Attribution Check",
                )
            )

        # RDG-003: p > 0.05 conflated with proof of no effect
        if _RDG_003_NS_NO_EFFECT_RE.search(sent):
            s_findings.append(
                Finding(
                    rule_id="RDG-003",
                    severity=Severity.P0,
                    category="Reading-Writing Boundary",
                    message="Statistical fallacy: non-significant result (p > 0.05) over-interpreted as proof of 'no effect'.",
                    file=target_name,
                    line=line_no,
                    excerpt=sent[:180],
                    suggestion="Report 'no statistically significant difference was detected' alongside sample size n, effect size CI, and power limits.",
                    reference="Reading Lab R04 / ASA Statistical Reporting Principles",
                )
            )

        # RDG-004: High R^2 over-interpreted as sole mechanism
        if _RDG_004_R2_SOLE_RE.search(sent):
            s_findings.append(
                Finding(
                    rule_id="RDG-004",
                    severity=Severity.P1,
                    category="Reading-Writing Boundary",
                    message="Goodness-of-fit overclaim: high R^2 / curve fit claimed as proof of a sole/unique physical mechanism.",
                    file=target_name,
                    line=line_no,
                    excerpt=sent[:180],
                    suggestion="State that the model is 'compatible with' the mechanism and cite independent physical/spectroscopic verification.",
                    reference="Reading Lab R05 / Model Compatibility vs. Proof",
                )
            )

        # RDG-005: Benchtop / preliminary extrapolation + evidence-tone mismatch
        if _RDG_005_BENCHTOP_EXTRAP_RE.search(sent) or _HEDGE_MISMATCH_RE.search(sent):
            s_findings.append(
                Finding(
                    rule_id="RDG-005",
                    severity=Severity.P1,
                    category="Reading-Writing Boundary",
                    message="Scope extrapolation or evidence-tone inversion: controlled/preliminary tests paired with universal or real-world guarantees.",
                    file=target_name,
                    line=line_no,
                    excerpt=sent[:180],
                    suggestion="Keep the claim bounded to the tested conditions ('establishes a baseline for') and match verb strength (indicate/suggest) to evidence tier.",
                    reference="Reading Lab H06 & R06 / Scope & Tone Calibration",
                )
            )

        # Redundant double hedging (RDG-006 P2)
        m_dup = _REDUNDANT_HEDGE_RE.search(sent)
        if m_dup:
            s_findings.append(
                Finding(
                    rule_id="RDG-006",
                    severity=Severity.P2,
                    category="Reading-Writing Clarity",
                    message=f"Redundant stacked hedge ('{m_dup.group(0)}'): weakens precision without adding analytical nuance.",
                    file=target_name,
                    line=line_no,
                    excerpt=sent[:180],
                    suggestion="Keep a single calibrated hedge (e.g., 'may' or 'partially accounts for').",
                    reference="Reading Lab H04 & H06",
                )
            )

        # Comprehension / scope cues (informational extraction for reading cards & learners)
        for m in _PARTIAL_NEG_RE.finditer(sent):
            scope_cues.append(f"Partial negation (部分否定，非全盘否定): '{m.group(0)}'")
        if _ONLY_INVERSION_RE.search(sent):
            scope_cues.append("Exclusive prerequisite inversion (Only 倒装排他前提): claim holds only after the fronted condition is met")
        for m in _RATHER_THAN_RE.finditer(sent):
            scope_cues.append(f"Exclusive contrast focus (焦点排他对比): '{m.group(0)}'")
        for m in _TEMPORAL_VS_CAUSAL_RE.finditer(sent):
            scope_cues.append("Temporal order only ('precedes' = 先于，非因果 causes)")
        for m in _EQ_SLOT_RE.finditer(sent):
            scope_cues.append(f"Equation condition/operator (公式条件/数理动词): '{m.group(0)}'")
        for m in _CAPTION_CAVEAT_RE.finditer(sent):
            scope_cues.append(f"Figure/caption critical slot (图注关键槽位): '{m.group(0)}'")

        all_findings.extend(s_findings)
        decoded.append(
            SentenceDecode(
                sentence=sent,
                line_no=line_no,
                epistemic_level=level,
                epistemic_label=label,
                epistemic_cues=cues,
                claim_layer=layer,
                scope_and_syntax_cues=scope_cues,
                findings=s_findings,
            )
        )

    # Compute dominant epistemic level across non-neutral sentences
    non_neutral = [d.epistemic_level for d in decoded if d.epistemic_level != "NEUTRAL"]
    if non_neutral:
        # Report both strongest and most cautious levels for reading-note clarity
        strongest = max(non_neutral, key=lambda lv: EPISTEMIC_RANK[lv])
        most_cautious = min(non_neutral, key=lambda lv: EPISTEMIC_RANK[lv])
    else:
        strongest = "NEUTRAL"
        most_cautious = "NEUTRAL"

    report = AuditReport(
        target=target_name,
        profile="reading",
        findings=all_findings,
        metrics={
            "sentences_decoded": len(decoded),
            "strongest_epistemic_level": strongest,
            "most_cautious_epistemic_level": most_cautious,
            "epistemic_distribution": level_counts,
        },
        executed_rules=["RDG-001", "RDG-002", "RDG-003", "RDG-004", "RDG-005", "RDG-006"],
    )

    return {
        "target": target_name,
        "summary": {
            "sentences_decoded": len(decoded),
            "strongest_epistemic_level": strongest,
            "most_cautious_epistemic_level": most_cautious,
            "epistemic_distribution": level_counts,
            "boundary_alert_count": len(all_findings),
        },
        "sentences": [d.to_dict() for d in decoded],
        "report": report.to_dict(),
    }


def audit_reading_text(text: str, target_name: str = "<excerpt>") -> AuditReport:
    """Return an AuditReport for reading-boundary diagnostics (CLI/reporter compatible)."""
    data = decode_academic_text(text, target_name=target_name)
    findings = [
        Finding(
            rule_id=f["rule_id"],
            severity=Severity(f["severity"]),
            category=f["category"],
            message=f["message"],
            file=f["file"],
            line=f["line"],
            excerpt=f["excerpt"],
            suggestion=f["suggestion"],
            reference=f["reference"],
        )
        for f in data["report"]["findings"]
    ]
    return AuditReport(
        target=target_name,
        profile="reading",
        findings=findings,
        metrics=data["report"]["metrics"],
        executed_rules=data["report"].get("executed_rules", []),
    )


# ---------------------------------------------------------------------------
# Zotero Markdown / Obsidian Literature Note Importer & Template Generator
# ---------------------------------------------------------------------------

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_ZOTERO_LINK_RE = re.compile(r"\((zotero://(?:open-pdf|select)/[^)]+)\)")
_PAGE_REF_RE = re.compile(r"(?:\bp\.|\bpp\.|page\s+)\s*(\d+(?:[-–]\d+)?)", re.IGNORECASE)
_CITEKEY_INLINE_RE = re.compile(r"(?:@|citekey\s*[:=]\s*)([A-Za-z][A-Za-z0-9_:\-\.]*)")


def _parse_simple_yaml_frontmatter(block: str) -> dict[str, str]:
    meta: dict[str, str] = {}
    for line in block.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        key = k.strip().lower()
        val = v.strip().strip('"').strip("'")
        if key:
            meta[key] = val
    return meta


_CLAIM_BULLET_RE = re.compile(
    r"^(?:\*\*)?(?:Claim(?:\s*/\s*Finding)?|Key\s+(?:Claim|Finding|Result)|Main\s+(?:Claim|Finding)|Finding|Result|核心主张|主要结论|关键发现)(?:\*\*)?\s*[:：]\s*(.+)$",
    re.IGNORECASE,
)
_LIMITATION_BULLET_RE = re.compile(
    r"^(?:\*\*)?(?:(?:Key\s+)?Limits?|Limitations?|Caveats?|Scope(?:\s+Caveats?)?|Boundaries?|Conditions?|Notes?|局限性?|限制|适用边界|条件|备注)(?:\*\*)?\s*[:：]\s*(.+)$",
    re.IGNORECASE,
)


def parse_zotero_or_obsidian_notes(
    text: str,
    source_file: str = "<notes>",
    default_citekey: str = "",
) -> list[ReadingCard]:
    """Parse Zotero Markdown annotation exports or Obsidian literature notes into ReadingCards."""
    meta: dict[str, str] = {}
    body = text.lstrip("\ufeff")
    fm_match = _FRONTMATTER_RE.match(body)
    line_offset = 0
    if fm_match:
        meta = _parse_simple_yaml_frontmatter(fm_match.group(1))
        line_offset = fm_match.group(0).count("\n")
        body = body[fm_match.end() :]

    citekey = (
        meta.get("citekey")
        or meta.get("citation_key")
        or meta.get("bibkey")
        or default_citekey
    )
    if not citekey and source_file not in {"", "<notes>"}:
        stem = Path(source_file).stem
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-\.]*", stem) and not stem.lower().startswith("notes"):
            citekey = stem

    title = meta.get("title", "")
    explicit_level = meta.get("epistemic_level", "").upper()
    if explicit_level not in EPISTEMIC_RANK:
        explicit_level = ""
    try:
        layer = int(meta.get("layer", "2"))
        layer = max(1, min(3, layer))
    except ValueError:
        layer = 2
    default_zotero = meta.get("zotero", "")
    default_condition = (
        meta.get("conditions")
        or meta.get("condition_scope")
        or meta.get("scope")
        or ""
    ).strip()

    cards: list[ReadingCard] = []
    section_cards: list[ReadingCard] = []
    pending_caveats: list[str] = []
    lines = body.splitlines()
    i = 0
    current_section = ""

    def _attach_caveat(cav: str) -> None:
        if not cav:
            return
        if section_cards:
            for sc in section_cards:
                if cav not in sc.caveats:
                    sc.caveats.append(cav)
        else:
            if cav not in pending_caveats:
                pending_caveats.append(cav)

    def _register_card(card: ReadingCard) -> None:
        if default_condition and default_condition not in card.scope_conditions:
            card.scope_conditions.insert(0, default_condition)
        if pending_caveats:
            for cav in pending_caveats:
                if cav not in card.caveats:
                    card.caveats.append(cav)
        cards.append(card)
        section_cards.append(card)

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        line_no = line_offset + i + 1

        if re.fullmatch(r"-{3,}|\*{3,}", stripped):
            section_cards = []
            pending_caveats = []
            i += 1
            continue

        if stripped.startswith("#"):
            heading_txt = stripped.lstrip("#").strip()
            if not title and stripped.startswith("# "):
                title = heading_txt
            current_section = heading_txt.lower()
            hm = _CITEKEY_INLINE_RE.search(heading_txt)
            if hm:
                new_key = hm.group(1)
                if new_key != citekey:
                    section_cards = []
                    pending_caveats = []
                    # Reset top-level explicit_level when switching to another paper section
                    explicit_level = ""
                    title = heading_txt
                citekey = new_key
            i += 1
            continue

        # Blockquote highlight (Zotero Markdown export or Obsidian quote)
        if stripped.startswith(">"):
            quote_lines = [stripped.lstrip(">").strip()]
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith(">"):
                quote_lines.append(lines[j].strip().lstrip(">").strip())
                j += 1
            full_quote_raw = " ".join(q for q in quote_lines if q)

            # Look ahead 1 non-empty line for Zotero comment/note immediately below blockquote
            user_note = ""
            if j < len(lines) and lines[j].strip() and not lines[j].strip().startswith(("#", ">", "- ", "* ", "---")):
                user_note = lines[j].strip()
                j += 1

            zot_m = _ZOTERO_LINK_RE.search(full_quote_raw) or _ZOTERO_LINK_RE.search(user_note)
            zot_link = zot_m.group(1) if zot_m else default_zotero

            page_m = _PAGE_REF_RE.search(full_quote_raw) or _PAGE_REF_RE.search(user_note)
            page_str = f"p. {page_m.group(1)}" if page_m else ""

            # Clean Zotero trailing citation link markup from quote text
            cleaned_quote = re.sub(r"\(\s*\[[^\]]+\]\(zotero://[^)]+\)\s*\)", "", full_quote_raw)
            cleaned_quote = re.sub(r"\[[^\]]+\]\(zotero://[^)]+\)", "", cleaned_quote)
            cleaned_quote = re.sub(r"\([^)]*\bp\.\s*\d+[^)]*\)\s*$", "", cleaned_quote).strip()
            cleaned_quote = cleaned_quote.strip('"“”')

            if cleaned_quote:
                decoded = decode_academic_text(cleaned_quote, target_name=source_file)
                ep_lvl = explicit_level or decoded["summary"]["most_cautious_epistemic_level"]
                if ep_lvl == "NEUTRAL":
                    ep_lvl = decoded["summary"]["strongest_epistemic_level"]
                first_layer = decoded["sentences"][0]["claim_layer"] if decoded["sentences"] else "OBSERVATION"
                scopes: list[str] = []
                alerts: list[str] = []
                for sd in decoded["sentences"]:
                    scopes.extend(sd["scope_and_syntax_cues"])
                    for f in sd["findings"]:
                        alerts.append(f"{f['rule_id']}[{f['severity']}]: {f['message']}")
                _register_card(
                    ReadingCard(
                        citekey=citekey or "unknown_citekey",
                        quote=cleaned_quote,
                        epistemic_level=ep_lvl,
                        claim_layer=first_layer,
                        page=page_str,
                        layer=layer,
                        title=title,
                        source_file=source_file,
                        line_no=line_no,
                        scope_conditions=scopes,
                        caveats=[user_note] if user_note else [],
                        user_note=user_note,
                        zotero_link=zot_link,
                        boundary_alerts=alerts,
                        has_direct_quote=True,
                    )
                )
            i = j
            continue

        # Structured bullet items: explicit Claim/Finding bullets, Limitation/Caveat bullets, or claims under Claim headings
        if stripped.startswith(("- ", "* ")):
            item_txt = stripped[2:].strip()
            lim_m = _LIMITATION_BULLET_RE.match(item_txt)
            if lim_m:
                _attach_caveat(lim_m.group(1).strip())
                i += 1
                continue

            claim_m = _CLAIM_BULLET_RE.match(item_txt)
            in_claim_sec = any(k in current_section for k in ("claim", "主张", "结论", "takeaway", "finding"))
            if claim_m or (in_claim_sec and len(item_txt) >= 15):
                claim_txt = claim_m.group(1).strip() if claim_m else item_txt
                if len(claim_txt) >= 10:
                    page_m = _PAGE_REF_RE.search(claim_txt)
                    page_str = f"p. {page_m.group(1)}" if page_m else ""
                    decoded = decode_academic_text(claim_txt, target_name=source_file)
                    ep_lvl = explicit_level or decoded["summary"]["most_cautious_epistemic_level"]
                    if ep_lvl == "NEUTRAL":
                        ep_lvl = decoded["summary"]["strongest_epistemic_level"]
                    first_layer = decoded["sentences"][0]["claim_layer"] if decoded["sentences"] else "OBSERVATION"
                    scopes = [c for sd in decoded["sentences"] for c in sd["scope_and_syntax_cues"]]
                    alerts = [
                        f"{f['rule_id']}[{f['severity']}]: {f['message']}"
                        for sd in decoded["sentences"]
                        for f in sd["findings"]
                    ]
                    _register_card(
                        ReadingCard(
                            citekey=citekey or "unknown_citekey",
                            quote=claim_txt,
                            epistemic_level=ep_lvl,
                            claim_layer=first_layer,
                            page=page_str,
                            layer=layer,
                            title=title,
                            source_file=source_file,
                            line_no=line_no,
                            scope_conditions=scopes,
                            zotero_link=default_zotero,
                            boundary_alerts=alerts,
                            has_direct_quote=False,
                        )
                    )
        i += 1

    # If a frontmatter literature note had explicit citekey + epistemic_level but no blockquotes/bullets,
    # still emit one summary card so CIT-005 can enforce the researcher's explicit epistemic tag.
    if not cards and citekey and explicit_level:
        summary_txt = meta.get("claim") or meta.get("summary") or title or f"Recorded claim for {citekey}"
        cards.append(
            ReadingCard(
                citekey=citekey,
                quote=summary_txt,
                epistemic_level=explicit_level,
                claim_layer="INFERENCE" if explicit_level in {"L4", "L5"} else "OBSERVATION",
                page=meta.get("page", ""),
                layer=layer,
                title=title,
                source_file=source_file,
                line_no=1,
                scope_conditions=[meta["condition_scope"]] if meta.get("condition_scope") else [],
                caveats=[meta["caveat"]] if meta.get("caveat") else [],
                zotero_link=default_zotero,
                has_direct_quote=False,
            )
        )

    return cards


CITATION_STRENGTH_CSV_HEADERS: list[str] = [
    "citekey",
    "max_strength",
    "source_quote_or_note",
]

VALID_STRENGTH_LEVELS: set[str] = {"L1", "L2", "L3", "L4", "L5"}


def _looks_like_citation_strength_csv(text: str) -> bool:
    for line in text.lstrip("\ufeff").splitlines():
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        return ("," in low) and ("citekey" in low) and ("max_strength" in low or "epistemic_level" in low)
    return False


def parse_citation_strength_csv(
    text: str,
    source_file: str = "<citation_strength.csv>",
) -> list[ReadingCard]:
    """Parse lightweight 3-column citation strength CSV (citekey,max_strength,source_quote_or_note)."""
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    reader.fieldnames = [f.strip().lower() if f is not None else "" for f in (reader.fieldnames or [])]
    fields = {f for f in reader.fieldnames if f}
    if "citekey" not in fields or not (fields & {"max_strength", "epistemic_level"}):
        raise ValueError(
            "Citation strength CSV requires columns 'citekey' and 'max_strength' "
            f"(canonical header: {', '.join(CITATION_STRENGTH_CSV_HEADERS)})."
        )
    cards: list[ReadingCard] = []
    for idx, row in enumerate(reader, start=2):
        ck = (row.get("citekey") or "").strip().lstrip("@")
        raw_lvl = (row.get("max_strength") or row.get("epistemic_level") or "").strip().upper()
        quote = (
            row.get("source_quote_or_note")
            or row.get("source_quote")
            or row.get("quote")
            or row.get("note")
            or ""
        ).strip()
        if not ck and not raw_lvl and not quote:
            continue
        if not ck:
            raise ValueError(f"Citation strength CSV row {idx} is missing 'citekey'.")
        if raw_lvl not in VALID_STRENGTH_LEVELS:
            raise ValueError(
                f"Citation strength CSV row {idx} ('{ck}') has invalid max_strength '{raw_lvl}'. "
                f"Allowed values: L1, L2, L3, L4, L5."
            )
        cards.append(
            ReadingCard(
                citekey=ck,
                quote=quote or f"Recorded max strength {raw_lvl} for {ck}",
                epistemic_level=raw_lvl,
                claim_layer="INFERENCE" if raw_lvl in {"L4", "L5"} else "OBSERVATION",
                page="",
                layer=2,
                title=ck,
                source_file=source_file,
                line_no=idx,
                has_direct_quote=bool(quote),
            )
        )
    return cards


def load_reading_cards_from_text(text: str, source_file: str = "<reading_notes>") -> list[ReadingCard]:
    """Auto-detect 3-column citation strength CSV or Zotero/Obsidian Markdown notes from raw text."""
    if source_file.lower().endswith(".csv") or _looks_like_citation_strength_csv(text):
        return parse_citation_strength_csv(text, source_file=source_file)
    return parse_zotero_or_obsidian_notes(text, source_file=source_file)


def load_reading_cards(path: str | Path) -> list[ReadingCard]:
    """Load ReadingCards from Markdown notes, PDFs, a 3-column citation strength CSV, or a directory."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Reading notes path not found: {path}")
    cards: list[ReadingCard] = []
    if p.is_file():
        ext = p.suffix.lower()
        if ext == ".pdf":
            from .pdf_extract import extract_pdf_file, extract_pdf_reading_cards

            pdf_doc = extract_pdf_file(p)
            cards.extend(extract_pdf_reading_cards(pdf_doc))
        elif ext == ".csv":
            raw = p.read_text(encoding="utf-8-sig")
            cards.extend(parse_citation_strength_csv(raw, source_file=str(p)))
        else:
            raw = p.read_text(encoding="utf-8-sig")
            cards.extend(load_reading_cards_from_text(raw, source_file=str(p)))
    elif p.is_dir():
        for md in sorted(p.rglob("*.md")):
            if any(part.startswith(".") for part in md.relative_to(p).parts):
                continue
            cards.extend(parse_zotero_or_obsidian_notes(md.read_text(encoding="utf-8-sig"), source_file=str(md)))
        for pdf_file in sorted(p.rglob("*.pdf")):
            if any(part.startswith(".") for part in pdf_file.relative_to(p).parts):
                continue
            from .pdf_extract import extract_pdf_file, extract_pdf_reading_cards

            pdf_doc = extract_pdf_file(pdf_file)
            cards.extend(extract_pdf_reading_cards(pdf_doc))
        for csv_file in sorted(p.rglob("*.csv")):
            if any(part.startswith(".") for part in csv_file.relative_to(p).parts):
                continue
            raw = csv_file.read_text(encoding="utf-8-sig")
            if _looks_like_citation_strength_csv(raw):
                cards.extend(parse_citation_strength_csv(raw, source_file=str(csv_file)))
    return cards


def reading_cards_to_ledger_rows(cards: list[ReadingCard], start_index: int = 1) -> list[LedgerRow]:
    """Convert ReadingCards into Claim-Evidence Provenance Ledger rows."""
    rows: list[LedgerRow] = []
    for idx, card in enumerate(cards, start=start_index):
        summary = card.quote[:180].replace("\n", " ").strip()
        scope_items = list(card.scope_conditions[:2]) + list(card.caveats[:2])
        scope = "; ".join(scope_items) if scope_items else (
            f"Recorded at reading layer {card.layer}; check original conditions"
        )
        has_p0_alert = any("[P0]" in a for a in card.boundary_alerts)
        has_p1_alert = any("[P1]" in a for a in card.boundary_alerts)
        if card.layer < 2 or (not card.has_direct_quote and not card.page):
            reading_depth = "ABSTRACT_ONLY"
            status = "CONFLICT" if has_p0_alert else "NEEDS_FULLTEXT"
        else:
            reading_depth = "FULL_TEXT"
            if has_p0_alert:
                status = "CONFLICT"
            elif has_p1_alert or not card.page:
                status = "NEEDS_FULLTEXT"
            else:
                status = "VERIFIED"
        note_parts = [f"source_epistemic={card.epistemic_level}", f"claim_layer={card.claim_layer}"]
        if card.page:
            note_parts.append(card.page)
        if not card.has_direct_quote:
            note_parts.append("paraphrased_note_verify_quote")
        if card.boundary_alerts:
            note_parts.append("alerts=" + " | ".join(card.boundary_alerts[:2]))
        if card.user_note:
            note_parts.append(f"note={card.user_note[:100]}")
        elif card.caveats:
            note_parts.append(f"caveat={card.caveats[0][:100]}")
        rows.append(
            LedgerRow(
                claim_id=f"RDG-{idx:02d}",
                section="Related Work",
                claim_summary=summary,
                evidence_tier="LITERATURE",
                source_ref=f"bib:{card.citekey}",
                reading_depth=reading_depth,
                condition_scope=scope,
                verification_status=status,
                notes="; ".join(note_parts),
            )
        )
    return rows


def export_cards_to_ledger_csv(
    cards: list[ReadingCard],
    output_path: str | Path,
    append: bool = False,
) -> int:
    """Export ReadingCards to a Claim-Evidence Provenance Ledger CSV (safely validating headers on append)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    existing_keys: set[tuple[str, str]] = set()
    existing_rows: list[dict[str, str]] = []
    start_idx = 1

    if append and out.exists():
        raw_existing = out.read_text(encoding="utf-8-sig", errors="replace")
        if raw_existing.strip():
            with out.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                norm_headers = [h.strip().lower() if h is not None else "" for h in (reader.fieldnames or [])]
                required_core = {"claim_id", "evidence_tier"}
                missing_core = sorted(required_core - set(norm_headers))
                if missing_core:
                    raise ValueError(
                        f"Refusing to append to non-canonical CSV '{out}': missing required ledger column(s): "
                        f"{', '.join(missing_core)}. Expected headers: {', '.join(LEDGER_HEADERS)}. "
                        f"Initialize a canonical ledger via `paperrigor evidence --init` / `init_evidence_ledger` "
                        f"or export to a new CSV path so existing custom columns are not overwritten."
                    )
                reader.fieldnames = norm_headers
                for row in reader:
                    clean_row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                    existing_rows.append(clean_row)
                    existing_keys.add((clean_row.get("source_ref", ""), clean_row.get("claim_summary", "")))
            start_idx = len(existing_rows) + 1

    new_ledger_rows = reading_cards_to_ledger_rows(cards, start_index=start_idx)
    added = 0
    merged = list(existing_rows)
    for lr in new_ledger_rows:
        sig = (lr.source_ref, lr.claim_summary)
        if append and sig in existing_keys:
            continue
        existing_keys.add(sig)
        merged.append(
            {
                "claim_id": lr.claim_id,
                "section": lr.section,
                "claim_summary": lr.claim_summary,
                "evidence_tier": lr.evidence_tier,
                "source_ref": lr.source_ref,
                "reading_depth": lr.reading_depth,
                "condition_scope": lr.condition_scope,
                "verification_status": lr.verification_status,
                "notes": lr.notes,
            }
        )
        added += 1

    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=str(out.parent),
            prefix=f".{out.name}.",
            suffix=".tmp",
            delete=False,
        ) as tf:
            tmp_name = tf.name
            writer = csv.DictWriter(tf, fieldnames=LEDGER_HEADERS)
            writer.writeheader()
            for r in merged:
                writer.writerow({col: r.get(col, "") for col in LEDGER_HEADERS})
            tf.flush()
            os.fsync(tf.fileno())
        os.replace(tmp_name, out)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass

    return added


def render_reading_note_template(
    citekey: str,
    title: str = "",
    layer: int = 2,
    lang: str = "en",
    zotero_uri: str = "",
) -> str:
    """Generate a durable, plain-text 3-layer PhD literature note keyed by citekey."""
    safe_layer = max(1, min(3, int(layer)))
    display_title = title or f"Reading Note for {citekey}"
    zot = zotero_uri or f"zotero://select/items/@{citekey}"
    if lang == "zh":
        return (
            f"---\n"
            f"citekey: {citekey}\n"
            f'title: "{display_title}"\n'
            f"layer: {safe_layer}  # 1=速览(10分钟) | 2=精读论证 | 3=公式与代码复现\n"
            f"status: reading  # inbox | reading | done | abandoned\n"
            f"epistemic_level: L3  # L1=强证实 | L2=中强支持 | L3=中性提示 | L4=谨慎推测 | L5=开放假设\n"
            f'zotero: "{zot}"\n'
            f"---\n\n"
            f"# {display_title}\n\n"
            f"## 为什么读这篇（Why I Read This）\n"
            f"- 与当前研究问题的直接关联：\n\n"
            f"## 原文真正主张了什么（What It Actually Claims）\n"
            f"> 在此粘贴关键英文原句（保留情态词、时态与页码，例如 p. 4），可用 `paperrigor read decode` 自动解码语气与结果-推断边界。\n\n"
            f"## 适用边界、公式前提与图注提醒（Conditions & Caveats）\n"
            f"- 实测/仿真边界（温度、样本量 n、适用区间如 Kn << 1）：\n"
            f"- 图注/伪影备注（SD vs IQR、归一化基准、Note that...）：\n\n"
            f"## 存疑点与我的研究缺口（Where I Disagree / Research Gap）\n"
            f"- 本文未解决或存在越界推断之处：\n"
        )
    return (
        f"---\n"
        f"citekey: {citekey}\n"
        f'title: "{display_title}"\n'
        f"layer: {safe_layer}  # 1=Survey(10 min) | 2=Argument | 3=Machinery/Code\n"
        f"status: reading  # inbox | reading | done | abandoned\n"
        f"epistemic_level: L3  # L1=Confirmed | L2=Strong | L3=Suggests | L4=Cautious | L5=Open Hypothesis\n"
        f'zotero: "{zot}"\n'
        f"---\n\n"
        f"# {display_title}\n\n"
        f"## Why I Read This\n"
        f"- Direct relevance to my current manuscript or research question:\n\n"
        f"## What It Actually Claims\n"
        f"> Paste the verbatim key sentence with page number (e.g., p. 4). Run `paperrigor read import` to promote verified quotes into `evidence_ledger.csv`.\n\n"
        f"## Conditions, Equations & Caption Caveats\n"
        f"- Measured/simulated scope (temperature, sample size n, valid-for regime):\n"
        f"- Figure/caption caveats (SD vs. IQR, normalization baseline, Note that...):\n\n"
        f"## Where I Disagree / Research Gap\n"
        f"- Unaddressed limitations or overclaimed inferences in this work:\n"
    )


# ---------------------------------------------------------------------------
# Reading -> Writing Bridge: CIT-005 Citation Epistemic Inflation Audit
# ---------------------------------------------------------------------------

_HEDGED_L1_RE = re.compile(
    r"\b(?:may|might|could|would|can)\s+(?:possibly\s+|potentially\s+|partially\s+)?"
    r"(?:prove|demonstrate|confirm|establish)\b|"
    r"(?:可能|或许|有望)(?:证明|证实|确证)",
    re.IGNORECASE,
)

_NEGATED_L2_RE = re.compile(
    r"\b(?:do(?:es)?\s+not|did\s+not|cannot|can\s+not|fail(?:s|ed)?\s+to|unable\s+to|not\s+yet)\s+"
    r"(?:show|reveal|indicate|provide)\b|"
    r"(?:并未|未能|不能|未|尚不足以)(?:表明|揭示|显示|支持)",
    re.IGNORECASE,
)

_MODAL_HEDGE_GUARD_RE = re.compile(
    r"\b(?:may|might|could|would|suggest(?:s|ed|ing)?|appear(?:s|ed)?|seem(?:s|ed)?|"
    r"likely|possibly|potentially|plausibly|tentative(?:ly)?|hypothesize(?:s|d)?|"
    r"speculate(?:s|d)?|preliminary|partially)\b|"
    r"(?:可能|或许|提示|推测|猜想|似乎|有望|初步|部分|倾向于)",
    re.IGNORECASE,
)

_SELF_SUBJECT_BEFORE_L2_RE = re.compile(
    r"(?:\b(?:fig(?:ure)?\.?\s*\d+[a-z]?|table\s*\d+|section\s*\d+|eq(?:uation)?\.?\s*\(?\d+\)?|"
    r"we|our\s+(?:[a-z0-9-]+\s+){0,3}(?:results?|data|model|method|study|experiments?|measurements?|"
    r"analysis|findings?|prototype|device|sensor|fixture|system|approach|framework|pipeline|classifier|controller|setup)|"
    r"this\s+(?:study|paper|work|section|experiment|method|model|system)|as\s+shown\s+in|shown\s+in)\b|"
    r"(?:图\s*\d+|表\s*\d+|本文|我们(?:的[\u4e00-\u9fff]{1,8})?))\s*[^.;。；]{0,24}$",
    re.IGNORECASE,
)


def _extract_attributable_l1_hits(sentence_text: str) -> list[str]:
    """Return L1 strong-assertion hits in sentence_text that are NOT self-referential (e.g. 'our fixture demonstrates ...')."""
    hits: list[str] = []
    for m in _L1_RE.finditer(sentence_text):
        prefix = sentence_text[max(0, m.start() - 64) : m.start()]
        if _SELF_SUBJECT_BEFORE_L2_RE.search(prefix):
            continue
        hits.append(m.group(0))
    return hits


def _extract_attributable_l2_hits(sentence_text: str) -> list[str]:
    """Return L2 cue hits in sentence_text that are NOT self-referential (e.g. 'Figure 1 shows' / 'Our results show')."""
    hits: list[str] = []
    for m in _L2_RE.finditer(sentence_text):
        matched = m.group(0)
        low = matched.lower()
        prefix = sentence_text[max(0, m.start() - 64) : m.start()]
        suffix = sentence_text[m.end() : min(len(sentence_text), m.end() + 18)]
        # Skip descriptive passive cross-references like "as shown in Fig. 2"
        if low == "shown" and (re.search(r"\bas\s*$", prefix, re.IGNORECASE) or re.match(r"^\s+in\b", suffix, re.IGNORECASE)):
            continue
        if _SELF_SUBJECT_BEFORE_L2_RE.search(prefix):
            continue
        hits.append(matched)
    return hits


def audit_citation_epistemic_alignment(
    ms: ParsedManuscript,
    reading_cards: list[ReadingCard],
) -> list[Finding]:
    """Check whether manuscript citations inflate reading-note / citation-strength claims (CIT-005).

    Detects:
    - L4/L5 -> L1 strong assertion inflation (P1)
    - L3 -> L1 strong assertion inflation (P1, when not negated, modal-hedged, or self-attributed)
    - L4/L5 -> unhedged L2 strong-support inflation (P1, guarding against hedges, negation, and self-subjects like 'Fig. 1 shows')
    - Layer-1 (abstract/survey-only) -> L1 strong assertion (P2)
    """
    if not reading_cards or not ms.citations:
        return []

    by_key: dict[str, list[ReadingCard]] = {}
    for card in reading_cards:
        if card.citekey and card.citekey != "unknown_citekey":
            by_key.setdefault(card.citekey, []).append(card)

    if not by_key:
        return []

    line_map = {(sl.file, sl.line_no): sl for sl in ms.lines}
    findings: list[Finding] = []
    seen: set[tuple[str, int, str]] = set()

    for occ in ms.citations:
        cards = by_key.get(occ.key)
        if not cards:
            continue
        sl = line_map.get((occ.file, occ.line_no))
        if sl is None or sl.in_code or sl.in_math:
            continue

        sentence_text = sl.text
        for _, cand in _split_academic_sentences(sl.text):
            if occ.key in cand or occ.raw in cand:
                sentence_text = cand
                break

        known_levels = [c.epistemic_level for c in cards if c.epistemic_level in {"L1", "L2", "L3", "L4", "L5"}]
        max_layer = max(c.layer for c in cards)
        best_supported = max(known_levels, key=lambda lv: EPISTEMIC_RANK[lv]) if known_levels else "NEUTRAL"

        sig = (occ.file, occ.line_no, occ.key)
        if sig in seen:
            continue

        # 1. Check L1 strong assertion in manuscript
        ms_l1_hits = (
            []
            if (_NEGATED_L1_RE.search(sentence_text) or _HEDGED_L1_RE.search(sentence_text))
            else _extract_attributable_l1_hits(sentence_text)
        )
        if ms_l1_hits:
            if best_supported in {"L3", "L4", "L5"}:
                seen.add(sig)
                sample_card = next((c for c in cards if c.epistemic_level == best_supported), cards[0])
                findings.append(
                    Finding(
                        rule_id="CIT-005",
                        severity=Severity.P1,
                        category="Reading-to-Writing Epistemic Alignment",
                        message=(
                            f"Citation strength inflation for '{occ.key}': manuscript uses L1 strong-assertion "
                            f"language ({', '.join(ms_l1_hits[:2])}), but your notes record '{occ.key}' "
                            f"only at {best_supported} ({EPISTEMIC_LABELS[best_supported]})."
                        ),
                        file=occ.file,
                        line=occ.line_no,
                        excerpt=sentence_text[:180],
                        suggestion=(
                            f"Calibrate citation wording to {best_supported} (e.g., 'suggests', 'is consistent with', "
                            f"'may account for') or verify primary full-text evidence in {sample_card.source_file or 'your reading note'}."
                        ),
                        reference="PaperRigor Read-to-Write Epistemic Continuity (CIT-005)",
                    )
                )
                continue
            if max_layer == 1:
                seen.add(sig)
                findings.append(
                    Finding(
                        rule_id="CIT-005",
                        severity=Severity.P2,
                        category="Reading-to-Writing Epistemic Alignment",
                        message=(
                            f"Strong L1 citation of Layer-1 (survey/abstract-only) reading note '{occ.key}' "
                            f"using '{ms_l1_hits[0]}'."
                        ),
                        file=occ.file,
                        line=occ.line_no,
                        excerpt=sentence_text[:180],
                        suggestion="Verify the full text and experimental conditions (Layer >= 2) before citing this work with L1 certainty.",
                        reference="PaperRigor Read-to-Write Epistemic Continuity (CIT-005)",
                    )
                )
                continue

        # 2. Check unhedged L2 inflation for L4/L5 cautious/speculative source claims
        if (
            best_supported in {"L4", "L5"}
            and not _NEGATED_L2_RE.search(sentence_text)
            and not _MODAL_HEDGE_GUARD_RE.search(sentence_text)
        ):
            ms_l2_hits = _extract_attributable_l2_hits(sentence_text)
            if ms_l2_hits:
                seen.add(sig)
                sample_card = next((c for c in cards if c.epistemic_level == best_supported), cards[0])
                findings.append(
                    Finding(
                        rule_id="CIT-005",
                        severity=Severity.P1,
                        category="Reading-to-Writing Epistemic Alignment",
                        message=(
                            f"Citation tone shift for '{occ.key}': manuscript uses unhedged L2 language "
                            f"({', '.join(ms_l2_hits[:2])}), but your notes record '{occ.key}' "
                            f"only at {best_supported} ({EPISTEMIC_LABELS[best_supported]})."
                        ),
                        file=occ.file,
                        line=occ.line_no,
                        excerpt=sentence_text[:180],
                        suggestion=(
                            f"Preserve the source's cautious framing ({best_supported}: e.g., 'may', 'could', "
                            f"'suggests', 'hypothesizes') or verify stronger evidence in {sample_card.source_file or 'your reading note'}."
                        ),
                        reference="PaperRigor Read-to-Write Epistemic Continuity (CIT-005)",
                    )
                )

    return findings

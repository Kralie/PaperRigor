"""Pure-stdlib statistical self-consistency (STT-001..003) & structured table-to-prose engine (TBL-001..002).

Zero third-party dependencies, zero outbound network.
Implements Deep Review hardened numerical algorithms:
  - Log-space lgamma prefactors for regularized incomplete gamma Q(a, x) & incomplete beta I_x(a, b)
  - Dynamic iteration cap (up to 2000) + Wilson-Hilferty / normal asymptotic fallbacks + ConvergenceError abstention
  - Direct Pearson r -> I_{(1-|r|)(1+|r|)}(df/2, 1/2) avoiding r->t singularity & cancellation
  - Closed-form (1 - x) in beta log-prefactors avoiding catastrophic cancellation
  - Scientific-notation rounding half-widths, non-integer df interval propagation (Welch / GG),
    relative floating tolerance (1e-9), symmetric >=/<= tolerances, and |r| clamping
  - Two-tier context-aware abstention (local +-1 sentence/paragraph vs. Methods-level declaration)
    for multiple-testing adjustments & both-direction one-tailed tests (p/2 and 1 - p/2)
  - Structured table parser for Markdown pipe tables, LaTeX tabular/table (+ \\label/\\ref), and Word w:tbl
    with comparative-delta prose exclusion, compound cell decomposition, and span-aware integrity checks
"""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from .data_claims import UNIT_TABLE, normalize_unit_key
from .models import Finding, ParsedManuscript, ParsedTable, Severity


class ConvergenceError(RuntimeError):
    """Raised when a pure-stdlib special-function solver cannot guarantee convergence."""


# ---------------------------------------------------------------------------
# 1. Pure-Stdlib Continuous Tail Probabilities (z, chi2, t, r, F)
# ---------------------------------------------------------------------------

_FPMIN = 1e-30


def _reg_upper_gamma_q(a: float, x: float, *, eps: float = 1e-12, max_iter: int = 2000) -> float:
    """Compute regularized upper incomplete gamma Q(a, x) = Gamma(a, x) / Gamma(a)."""
    if a <= 0.0 or x < 0.0:
        raise ValueError(f"Invalid gamma parameters: a={a}, x={x}")
    if x == 0.0:
        return 1.0

    # Large-a asymptotic safeguard: Wilson-Hilferty cube-root normal approximation for chi2(2a)
    if a > 1000.0:
        df = 2.0 * a
        z = ((2.0 * x / df) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * df))) / math.sqrt(2.0 / (9.0 * df))
        return max(0.0, min(1.0, 0.5 * math.erfc(z / math.sqrt(2.0))))

    log_pref = -x + a * math.log(x) - math.lgamma(a)
    if x < a + 1.0:
        # Series representation for P(a, x), then Q = 1 - P
        ap = a
        term = 1.0 / a
        total = term
        converged = False
        for _ in range(max_iter):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) <= abs(total) * eps:
                converged = True
                break
        if not converged:
            raise ConvergenceError(f"Incomplete gamma series did not converge (a={a}, x={x}).")
        p_val = total * math.exp(log_pref) if log_pref > -740.0 else 0.0
        return max(0.0, min(1.0, 1.0 - p_val))

    # Lentz's modified continued fraction for Q(a, x)
    b = x + 1.0 - a
    c = 1.0 / _FPMIN
    d = 1.0 / b if abs(b) >= _FPMIN else 1.0 / _FPMIN
    h = d
    converged = False
    for i in range(1, max_iter + 1):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = b + an / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) <= eps:
            converged = True
            break
    if not converged:
        raise ConvergenceError(f"Incomplete gamma CF did not converge (a={a}, x={x}).")
    if log_pref < -740.0:
        return 0.0
    return max(0.0, min(1.0, math.exp(log_pref) * h))


def _betacf(a: float, b: float, x: float, *, eps: float = 1e-12, max_iter: int = 2000) -> float:
    """Lentz's modified continued fraction for regularized incomplete beta I_x(a, b)."""
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < _FPMIN:
        d = _FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1.0 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < _FPMIN:
            d = _FPMIN
        c = 1.0 + aa / c
        if abs(c) < _FPMIN:
            c = _FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) <= eps:
            return h
    raise ConvergenceError(f"Incomplete beta CF did not converge (a={a}, b={b}, x={x}).")


def _reg_inc_beta(a: float, b: float, x: float, one_minus_x: float | None = None) -> float:
    """Compute regularized incomplete beta I_x(a, b) with closed-form (1 - x) anti-cancellation."""
    if a <= 0.0 or b <= 0.0 or x < 0.0 or x > 1.0:
        raise ValueError(f"Invalid beta parameters: a={a}, b={b}, x={x}")
    omx = (1.0 - x) if one_minus_x is None else max(0.0, min(1.0, one_minus_x))
    if x <= 0.0:
        return 0.0
    if omx <= 0.0 or x >= 1.0:
        return 1.0

    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(omx)
    )
    bt = math.exp(log_bt) if log_bt > -740.0 else 0.0
    if x < (a + 1.0) / (a + b + 2.0):
        return max(0.0, min(1.0, bt * _betacf(a, b, x) / a))
    return max(0.0, min(1.0, 1.0 - bt * _betacf(b, a, omx) / b))


def p_value_z(z: float) -> float:
    """Two-tailed p-value for standard normal z."""
    return max(0.0, min(1.0, math.erfc(abs(z) / math.sqrt(2.0))))


def p_value_chi2(chi2: float, df: float) -> float:
    """Upper-tail p-value for chi-square(df)."""
    if df <= 0.0 or chi2 < 0.0:
        raise ValueError("df must be > 0 and chi2 >= 0")
    if chi2 == 0.0:
        return 1.0
    return _reg_upper_gamma_q(df / 2.0, chi2 / 2.0)


def p_value_t(t: float, df: float) -> float:
    """Two-tailed p-value for Student's t(df)."""
    if df <= 0.0:
        raise ValueError("df must be > 0")
    at = abs(t)
    if at == 0.0:
        return 1.0
    # Large-df normal asymptotic fallback (error < 1e-8 for df >= 1e5)
    if df >= 1e5:
        return p_value_z(at)
    t2 = at * at
    x = df / (df + t2)
    omx = t2 / (df + t2)
    return _reg_inc_beta(df / 2.0, 0.5, x, one_minus_x=omx)


def p_value_r(r: float, df: float) -> float:
    """Two-tailed p-value for Pearson's r(df) using direct x = (1 - |r|)(1 + |r|)."""
    if df <= 0.0 or abs(r) > 1.0:
        raise ValueError("df must be > 0 and |r| <= 1")
    ar = abs(r)
    if ar == 0.0:
        return 1.0
    if ar >= 1.0:
        return 0.0
    x = (1.0 - ar) * (1.0 + ar)
    omx = ar * ar
    return _reg_inc_beta(df / 2.0, 0.5, x, one_minus_x=omx)


def p_value_f(f_val: float, df1: float, df2: float) -> float:
    """Upper-tail p-value for Snedecor's F(df1, df2)."""
    if df1 <= 0.0 or df2 <= 0.0 or f_val < 0.0:
        raise ValueError("df1, df2 must be > 0 and F >= 0")
    if f_val == 0.0:
        return 1.0
    # Large-df2 fallback to chi2(df1) at x = df1 * F
    if df2 >= 1e5 and df1 < 2000.0:
        return p_value_chi2(df1 * f_val, df1)
    # Both large -> normal approximation on log(F) / Wilson-Hilferty F approx
    if df1 > 5000.0 and df2 > 5000.0:
        a1 = 2.0 / (9.0 * df1)
        a2 = 2.0 / (9.0 * df2)
        z = ((1.0 - a2) * (f_val ** (1.0 / 3.0)) - (1.0 - a1)) / math.sqrt(a2 * (f_val ** (2.0 / 3.0)) + a1)
        return max(0.0, min(1.0, 0.5 * math.erfc(z / math.sqrt(2.0))))
    num = df2
    den = df2 + df1 * f_val
    x = num / den
    omx = (df1 * f_val) / den
    return _reg_inc_beta(df2 / 2.0, df1 / 2.0, x, one_minus_x=omx)


# ---------------------------------------------------------------------------
# 2. Rounding Half-Width (Decimal + Scientific Notation) & Interval Propagation
# ---------------------------------------------------------------------------


def _rounding_half_width(raw_num: str) -> float:
    """Compute exact rounding half-width 0.5 * 10^(e - d_m) from raw number literal."""
    s = raw_num.strip().replace(",", "").replace("−", "-").replace("–", "-")
    s = re.sub(r"\s*[×xX]\s*10\^\{?\s*([+-]?\d+)\s*\}?", r"e\1", s)
    try:
        dec = Decimal(s)
    except InvalidOperation:
        return 0.0
    tup = dec.as_tuple()
    if not isinstance(tup.exponent, int):
        return 0.0
    return float(Decimal("0.5") * (Decimal(10) ** tup.exponent))


def _parse_float_literal(raw_num: str) -> float | None:
    s = raw_num.strip().replace(",", "").replace("−", "-").replace("–", "-")
    s = re.sub(r"\s*[×xX]\s*10\^\{?\s*([+-]?\d+)\s*\}?", r"e\1", s)
    try:
        return float(s)
    except ValueError:
        return None


def _is_non_integer_str(raw_num: str) -> bool:
    return "." in raw_num or "e" in raw_num.lower()


def _recompute_p_interval(
    kind: str,
    stat_str: str,
    df1_str: str = "",
    df2_str: str = "",
) -> tuple[float, float, float]:
    """Return (p_point, p_lo, p_hi) propagating both statistic and non-integer df rounding."""
    stat_v = _parse_float_literal(stat_str)
    if stat_v is None:
        raise ValueError(f"Unparseable statistic: {stat_str}")
    d_stat = _rounding_half_width(stat_str)

    if kind == "z":
        s_lo = max(0.0, abs(stat_v) - d_stat)
        s_hi = abs(stat_v) + d_stat
        p_pt = p_value_z(stat_v)
        p_lo, p_hi = min(p_value_z(s_lo), p_value_z(s_hi)), max(p_value_z(s_lo), p_value_z(s_hi))
        return p_pt, p_lo, p_hi

    df1_v = _parse_float_literal(df1_str)
    if df1_v is None or df1_v <= 0.0:
        raise ValueError(f"Invalid df1: {df1_str}")
    df1_cands = [df1_v]
    if _is_non_integer_str(df1_str):
        d1 = _rounding_half_width(df1_str)
        df1_cands = [max(1e-3, df1_v - d1), df1_v, df1_v + d1]

    if kind == "t":
        s_cands = [max(0.0, abs(stat_v) - d_stat), abs(stat_v), abs(stat_v) + d_stat]
        vals = [p_value_t(s, d) for s in s_cands for d in df1_cands]
        return p_value_t(stat_v, df1_v), min(vals), max(vals)

    if kind == "chi2":
        if stat_v < 0.0:
            raise ValueError("Negative chi2")
        s_cands = [max(0.0, stat_v - d_stat), stat_v, stat_v + d_stat]
        vals = [p_value_chi2(s, d) for s in s_cands for d in df1_cands]
        return p_value_chi2(stat_v, df1_v), min(vals), max(vals)

    if kind == "r":
        if abs(stat_v) > 1.0:
            raise ValueError("|r| > 1")
        s_cands = [
            max(0.0, abs(stat_v) - d_stat),
            abs(stat_v),
            min(1.0, abs(stat_v) + d_stat),
        ]
        vals = [p_value_r(s, d) for s in s_cands for d in df1_cands]
        return p_value_r(stat_v, df1_v), min(vals), max(vals)

    if kind == "F":
        if stat_v < 0.0:
            raise ValueError("Negative F")
        df2_v = _parse_float_literal(df2_str)
        if df2_v is None or df2_v <= 0.0:
            raise ValueError(f"Invalid df2: {df2_str}")
        df2_cands = [df2_v]
        if _is_non_integer_str(df2_str):
            d2 = _rounding_half_width(df2_str)
            df2_cands = [max(1e-3, df2_v - d2), df2_v, df2_v + d2]
        s_cands = [max(0.0, stat_v - d_stat), stat_v, stat_v + d_stat]
        vals = [p_value_f(s, d1, d2) for s in s_cands for d1 in df1_cands for d2 in df2_cands]
        return p_value_f(stat_v, df1_v, df2_v), min(vals), max(vals)

    raise ValueError(f"Unknown test kind: {kind}")


def _p_interval_matches(p_lo: float, p_hi: float, cmp_op: str, p_rep: float, delta_p: float) -> bool:
    """Check whether recomputed [p_lo, p_hi] is compatible with reported `cmp_op p_rep`."""
    rel_tol = 1e-9 * max(1.0, p_hi, p_rep)
    lo = max(0.0, p_lo - rel_tol)
    hi = min(1.0, p_hi + rel_tol)
    if cmp_op == "=":
        rep_lo = max(0.0, p_rep - delta_p)
        rep_hi = min(1.0, p_rep + delta_p)
        return not (hi < rep_lo or lo > rep_hi)
    if cmp_op == "<":
        return lo < p_rep
    if cmp_op in ("<=", "≤"):
        return lo <= p_rep + rel_tol
    if cmp_op == ">":
        return hi > p_rep
    if cmp_op in (">=", "≥"):
        return hi >= p_rep - rel_tol
    return True


# ---------------------------------------------------------------------------
# 3. Statistical Tuple Extraction & Audit (`STT-001..003`)
# ---------------------------------------------------------------------------

_NUM_PAT = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:\s*(?:[eE][+-]?\d+|[×xX]\s*10\^\{?[+-]?\d+\}?))?"
_P_PAT = rf"(?:,\s*|\s+)p\s*(?P<pop><=|>=|≤|≥|=|<|>)\s*(?P<pval>{_NUM_PAT})"

_STAT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("t", re.compile(rf"\bt\s*\(\s*(?P<df1>{_NUM_PAT})\s*\)\s*=\s*(?P<stat>{_NUM_PAT}){_P_PAT}", re.IGNORECASE)),
    ("F", re.compile(rf"\bF\s*\(\s*(?P<df1>{_NUM_PAT})\s*,\s*(?P<df2>{_NUM_PAT})\s*\)\s*=\s*(?P<stat>{_NUM_PAT}){_P_PAT}")),
    ("chi2", re.compile(rf"(?:\\chi\^2|chi\s*2|χ2|χ\^2)\s*\(\s*(?P<df1>{_NUM_PAT})(?:\s*,\s*[nN]\s*=\s*\d+)?\s*\)\s*=\s*(?P<stat>{_NUM_PAT}){_P_PAT}", re.IGNORECASE)),
    ("r", re.compile(rf"\br\s*\(\s*(?P<df1>{_NUM_PAT})\s*\)\s*=\s*(?P<stat>{_NUM_PAT}){_P_PAT}")),
    ("r_n", re.compile(rf"\br\s*=\s*(?P<stat>{_NUM_PAT})\s*,\s*[nN]\s*=\s*(?P<nval>\d+){_P_PAT}")),
    ("z", re.compile(rf"\b[zZ]\s*=\s*(?P<stat>{_NUM_PAT}){_P_PAT}")),
]

_MISSING_DF_PAT = re.compile(
    rf"(?:\bt\s*=\s*{_NUM_PAT}|\bF\s*=\s*{_NUM_PAT}|(?:\\chi\^2|χ2)\s*=\s*{_NUM_PAT})\s*,\s*p\s*(?:<=|>=|=|<|>)\s*{_NUM_PAT}"
)

_ADJUST_CUE_RE = re.compile(
    r"\b(?:bonferroni|holm|fdr|benjamini|hochberg|sidak|šidák|tukey|dunnett|adjusted\s+p|corrected\s+p|p[_\-]?adj|q\s*=|false\s+discovery\s+rate|multiple[\s-](?:testing|comparison)\s+correct)\b|"
    r"(?:多重比较校正|多重检验校正|校正后\s*p|经\s*Bonferroni|经\s*FDR)",
    re.IGNORECASE,
)

_ONE_TAILED_CUE_RE = re.compile(
    r"\b(?:one[\s-]?tailed|one[\s-]?sided|directional\s+(?:test|hypothesis))\b|(?:单尾|单侧检验)",
    re.IGNORECASE,
)

_NONPARAM_R_GUARD_RE = re.compile(
    r"\b(?:spearman|kendall|partial|rank|icc|mann[\s-]?whitney|wilcoxon|kruskal|r_s|rho|ρ)\b|(?:斯皮尔曼|偏相关|秩相关)",
    re.IGNORECASE,
)


def _split_sents(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", text) if s.strip()]


def audit_statistical_consistency(
    ms: ParsedManuscript,
    *,
    disabled_rules: set[str] | list[str] | None = None,
) -> tuple[list[Finding], dict[str, Any]]:
    """Run pure-stdlib statistical reporting consistency checks (STT-001..003)."""
    disabled = set(disabled_rules or ())
    if {"STT-001", "STT-002", "STT-003"}.issubset(disabled):
        return [], {"executed_rules": [], "tests_parsed": 0, "abstained": []}

    findings: list[Finding] = []
    abstained: list[str] = []
    tests_parsed = 0
    executed = [r for r in ("STT-001", "STT-002", "STT-003") if r not in disabled]

    # Detect document-level Methods declarations for two-tier abstention
    methods_has_adjust = False
    methods_has_one_tailed = False
    for sec in ms.sections:
        if sec.normalized in ("methods", "materials and methods", "statistical analysis") or "method" in sec.normalized or "stat" in sec.normalized:
            sec_txt = sec.text
            if _ADJUST_CUE_RE.search(sec_txt):
                methods_has_adjust = True
            if _ONE_TAILED_CUE_RE.search(sec_txt):
                methods_has_one_tailed = True

    seen_spans: set[tuple[str, int, int, int]] = set()

    for idx_line, sl in enumerate(ms.lines):
        if sl.in_code:
            continue
        text = sl.text
        if not text:
            continue
        # Strip inline LaTeX math delimiters cleanly without dropping text
        clean_txt = text.replace("$", "")
        sents = _split_sents(clean_txt)
        prev_line_txt = ms.lines[idx_line - 1].text if idx_line > 0 else ""
        next_line_txt = ms.lines[idx_line + 1].text if idx_line + 1 < len(ms.lines) else ""
        para_window = f"{prev_line_txt} {clean_txt} {next_line_txt}"

        for kind, pat in _STAT_PATTERNS:
            for m in pat.finditer(clean_txt):
                span_key = (sl.file, sl.line_no, m.start(), m.end())
                if span_key in seen_spans:
                    continue
                seen_spans.add(span_key)

                # Local +-1 sentence window around the match
                clause_start = max(0, m.start() - 80)
                clause_end = min(len(clean_txt), m.end() + 80)
                local_clause = clean_txt[clause_start:clause_end]

                # Guard Pearson r(N) against Spearman / partial / Mann-Whitney / Wilcoxon
                if kind in ("r", "r_n") and _NONPARAM_R_GUARD_RE.search(local_clause):
                    abstained.append(f"STT abstained on non-parametric/partial correlation at {sl.file}:{sl.line_no}")
                    continue
                if kind == "z" and _NONPARAM_R_GUARD_RE.search(local_clause):
                    # Mann-Whitney / Wilcoxon asymptotic Z is still standard normal, keep it unless exact test
                    if re.search(r"\bexact\b|精确检验", local_clause, re.IGNORECASE):
                        abstained.append(f"STT abstained on exact non-parametric test at {sl.file}:{sl.line_no}")
                        continue

                stat_str = m.group("stat")
                pop = m.group("pop")
                pval_str = m.group("pval")
                df1_str = ""
                df2_str = ""
                eff_kind = kind

                if kind == "r_n":
                    n_int = int(m.group("nval"))
                    df1_str = str(n_int - 2)
                    eff_kind = "r"
                elif kind in ("t", "chi2", "r"):
                    df1_str = m.group("df1")
                elif kind == "F":
                    df1_str = m.group("df1")
                    df2_str = m.group("df2")

                tests_parsed += 1
                stat_v = _parse_float_literal(stat_str)
                p_rep = _parse_float_literal(pval_str)
                delta_p = _rounding_half_width(pval_str)

                # Check impossible values first -> STT-001 (P0)
                impossible_reason = ""
                if p_rep is None or p_rep < 0.0 or p_rep > 1.0:
                    impossible_reason = f"reported p = {pval_str} outside [0, 1]"
                elif eff_kind == "r" and (stat_v is None or abs(stat_v) > 1.0):
                    impossible_reason = f"reported correlation |r| = {stat_str} > 1"
                elif eff_kind in ("chi2", "F") and (stat_v is None or stat_v < 0.0):
                    impossible_reason = f"reported {eff_kind} = {stat_str} < 0"
                elif eff_kind in ("t", "chi2", "r", "F"):
                    d1v = _parse_float_literal(df1_str)
                    d2v = _parse_float_literal(df2_str) if eff_kind == "F" else 1.0
                    if d1v is None or d1v <= 0.0 or (eff_kind == "F" and (d2v is None or d2v <= 0.0)):
                        impossible_reason = f"non-positive degrees of freedom ({df1_str}{',' + df2_str if df2_str else ''})"

                if impossible_reason:
                    if "STT-001" not in disabled:
                        findings.append(Finding(
                            rule_id="STT-001",
                            severity=Severity.P0,
                            category="Statistical Consistency",
                            message=f"Mathematically impossible statistical report ({m.group(0)}): {impossible_reason}.",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=m.group(0),
                            suggestion="Verify raw test output from your statistical software and correct the reported value or degrees of freedom.",
                            reference="PaperRigor Statistical Self-Consistency (STT-001; Nuijten & Wicherts 2024)",
                        ))
                    continue

                # Recompute two-tailed p-interval
                try:
                    p_pt, p_lo, p_hi = _recompute_p_interval(eff_kind, stat_str, df1_str, df2_str)
                except ConvergenceError as exc:
                    abstained.append(f"STT solver non-convergence at {sl.file}:{sl.line_no}: {exc}")
                    continue
                except ValueError as exc:
                    abstained.append(f"STT skipped invalid tuple at {sl.file}:{sl.line_no}: {exc}")
                    continue

                # Check exact-zero p = .000 / 0.00 convention (Nieminen 2020 -> P2 advisory, never P0!)
                if pop == "=" and p_rep == 0.0 and p_lo < max(delta_p, 1e-12):
                    if "STT-003" not in disabled:
                        findings.append(Finding(
                            rule_id="STT-003",
                            severity=Severity.P2,
                            category="Statistical Consistency",
                            message=f"Exact-zero p-value shorthand '{m.group(0)}' (recomputed p ≈ {p_pt:.3e}).",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=m.group(0),
                            suggestion="Report 'p < 0.001' (or exact scientific notation) rather than 'p = 0.000' per statistical reporting guidelines.",
                            reference="Nieminen (2020), Applied Sciences 10(11):3885; Nuijten et al. (2017)",
                        ))
                    continue

                # Check standard two-tailed compatibility
                if _p_interval_matches(p_lo, p_hi, pop, p_rep, delta_p):
                    continue

                # Two-tier context-aware abstention for multiple-testing adjustments & one-tailed tests
                local_has_adjust = bool(_ADJUST_CUE_RE.search(para_window))
                local_has_one_tailed = bool(_ONE_TAILED_CUE_RE.search(para_window))

                # Check one-tailed (BOTH p/2 AND opposite-direction 1 - p/2!) for symmetric distributions
                one_tailed_ok = False
                if eff_kind in ("t", "r", "z"):
                    p1_lo, p1_hi = p_lo / 2.0, p_hi / 2.0
                    opp_lo, opp_hi = 1.0 - p_hi / 2.0, 1.0 - p_lo / 2.0
                    if _p_interval_matches(p1_lo, p1_hi, pop, p_rep, delta_p) or _p_interval_matches(opp_lo, opp_hi, pop, p_rep, delta_p):
                        one_tailed_ok = True

                # Upward-adjusted p check (multiple-testing correction increases p: p_lo <= p_rep)
                adjust_ok = (pop in ("=", ">", ">=", "≥") and p_lo <= p_rep + max(delta_p, 1e-9))

                if local_has_one_tailed and one_tailed_ok:
                    abstained.append(f"STT matched explicit local one-tailed test at {sl.file}:{sl.line_no} ({m.group(0)})")
                    continue
                if local_has_adjust and adjust_ok:
                    abstained.append(f"STT abstained on local multiple-testing adjusted p-value at {sl.file}:{sl.line_no} ({m.group(0)}; raw 2-tail p≈{p_pt:.4g})")
                    continue

                # Tier 2: Methods-level declaration -> downgrade to P2 advisory STT-003 (not false P0!)
                if (methods_has_one_tailed and one_tailed_ok) or (methods_has_adjust and adjust_ok):
                    reason = "one-tailed convention" if (methods_has_one_tailed and one_tailed_ok) else "multiple-testing adjustment"
                    abstained.append(f"STT deferred to Methods-level {reason} at {sl.file}:{sl.line_no} ({m.group(0)})")
                    if "STT-003" not in disabled:
                        findings.append(Finding(
                            rule_id="STT-003",
                            severity=Severity.P2,
                            category="Statistical Consistency",
                            message=(
                                f"Statistical tuple '{m.group(0)}' differs from unadjusted two-tailed p≈{p_pt:.4g} "
                                f"(interval [{p_lo:.4g}, {p_hi:.4g}]), consistent with Methods-level {reason}."
                            ),
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=m.group(0),
                            suggestion="Consider labeling adjusted/one-tailed p-values inline (e.g., p_adj or one-tailed) for unambiguous verification.",
                            reference="PaperRigor Statistical Self-Consistency (STT-003; Böschen 2024)",
                        ))
                    continue

                # Determine whether discrepancy crosses alpha = 0.05 decision boundary
                alpha = 0.05
                rep_sig = (p_rep < alpha) if pop in ("=", "<", "<=", "≤") else (False if pop in (">", ">=", "≥") and p_rep >= alpha else None)
                comp_sig = True if p_hi < alpha else (False if p_lo > alpha else None)
                decision_reversing = (rep_sig is not None and comp_sig is not None and rep_sig != comp_sig)

                if decision_reversing:
                    if "STT-001" not in disabled:
                        findings.append(Finding(
                            rule_id="STT-001",
                            severity=Severity.P0,
                            category="Statistical Consistency",
                            message=(
                                f"Decision-reversing statistical inconsistency in '{m.group(0)}': "
                                f"recomputed two-tailed p = {p_pt:.4g} (rounding interval [{p_lo:.4g}, {p_hi:.4g}]) "
                                f"disagrees with reported significance across alpha = 0.05."
                            ),
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=m.group(0),
                            suggestion="Re-check the test statistic, degrees of freedom, and p-value against raw statistical output; if adjusted or one-tailed, state explicitly.",
                            reference="PaperRigor Statistical Self-Consistency (STT-001; Nuijten & Wicherts 2024)",
                        ))
                else:
                    if "STT-002" not in disabled:
                        findings.append(Finding(
                            rule_id="STT-002",
                            severity=Severity.P1,
                            category="Statistical Consistency",
                            message=(
                                f"Numerical statistical inconsistency in '{m.group(0)}': "
                                f"recomputed two-tailed p = {p_pt:.4g} (rounding interval [{p_lo:.4g}, {p_hi:.4g}]) "
                                f"is incompatible with reported '{pop} {pval_str}'."
                            ),
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=m.group(0),
                            suggestion="Verify rounding, degrees of freedom, or whether a multiple-testing correction / one-tailed test was applied.",
                            reference="PaperRigor Statistical Self-Consistency (STT-002; Groß 2020)",
                        ))

        # Check missing degrees of freedom -> P2 STT-003
        if "STT-003" not in disabled:
            for mm in _MISSING_DF_PAT.finditer(clean_txt):
                abstained.append(f"STT missing df at {sl.file}:{sl.line_no}: {mm.group(0)}")
                findings.append(Finding(
                    rule_id="STT-003",
                    severity=Severity.P2,
                    category="Statistical Consistency",
                    message=f"Statistical test '{mm.group(0)}' omits degrees of freedom, preventing automated p-value verification.",
                    file=sl.file,
                    line=sl.line_no,
                    excerpt=mm.group(0),
                    suggestion="Include degrees of freedom (e.g., t(df) = ..., F(df1, df2) = ..., chi2(df) = ...) so readers can verify test consistency.",
                    reference="Nieminen (2020), Applied Sciences 10(11):3885",
                ))

    return findings, {
        "executed_rules": executed,
        "tests_parsed": tests_parsed,
        "findings_count": len(findings),
        "abstained": abstained,
    }


# ---------------------------------------------------------------------------
# 4. Structured Table Parser (Markdown, LaTeX tabular, Word w:tbl)
# ---------------------------------------------------------------------------

_MD_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_TABLE_CAP_NUM_RE = re.compile(r"(?:Table|Tab\.?|表)\s*([A-Za-z]?\d+(?:\.\d+)?)", re.IGNORECASE)
_MULTICOL_RE = re.compile(r"\\multicolumn\s*\{\s*(\d+)\s*\}\s*\{[^}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
_MULTIROW_RE = re.compile(r"\\multirow\s*\{\s*[-+]?\d+\s*\}\s*\{[^}]*\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}")


def _split_md_pipe_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _strip_latex_cell(cell: str) -> str:
    s = _MULTICOL_RE.sub(r"\2", cell)
    s = _MULTIROW_RE.sub(r"\1", s)
    s = re.sub(r"\\(?:textbf|textit|emph|mathrm|mathbf|text)\s*\{([^{}]*)\}", r"\1", s)
    s = s.replace("\\pm", "±").replace("\\%", "%").replace("$", "")
    s = re.sub(r"\\[a-zA-Z]+\s*", " ", s)
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def _parse_markdown_tables(ms: ParsedManuscript) -> list[ParsedTable]:
    tables: list[ParsedTable] = []
    lines = ms.lines
    n = len(lines)
    i = 0
    t_idx = 0
    while i < n:
        sl = lines[i]
        if sl.in_code or "|" not in sl.text:
            i += 1
            continue
        if i + 1 < n and _MD_SEP_RE.match(lines[i + 1].text):
            headers = _split_md_pipe_row(sl.text)
            start_line = sl.line_no
            end_line = lines[i + 1].line_no
            rows: list[list[str]] = []
            row_spans: list[int] = [len(headers)]
            j = i + 2
            while j < n and not lines[j].in_code and "|" in lines[j].text and lines[j].text.strip():
                r = _split_md_pipe_row(lines[j].text)
                rows.append(r)
                row_spans.append(len(r))
                end_line = lines[j].line_no
                j += 1

            # Associate nearest table caption within +-3 lines
            cap_text = ""
            t_num = ""
            for cap in ms.captions:
                if cap.kind == "table" and cap.file == sl.file:
                    if abs(cap.line_no - start_line) <= 3 or abs(cap.line_no - end_line) <= 3:
                        cap_text = cap.text
                        t_num = cap.number
                        break
            if not t_num:
                for back in range(max(0, i - 3), i):
                    mc = _TABLE_CAP_NUM_RE.search(lines[back].text)
                    if mc:
                        t_num = mc.group(1)
                        cap_text = lines[back].text
                        break
            t_idx += 1
            tables.append(ParsedTable(
                table_id=f"T{t_num or t_idx}",
                number=t_num or str(t_idx),
                caption=cap_text,
                headers=headers,
                rows=rows,
                row_spans=row_spans,
                has_merged_cells=False,
                file=sl.file,
                line_start=start_line,
                line_end=end_line,
                source_format="markdown",
            ))
            i = j
            continue
        i += 1
    return tables


def _parse_latex_tables(ms: ParsedManuscript) -> list[ParsedTable]:
    tables: list[ParsedTable] = []
    lines = ms.lines
    n = len(lines)
    i = 0
    t_idx = 0
    in_table_env = False
    cur_caption = ""
    cur_label = ""
    cur_num = ""

    while i < n:
        raw = lines[i].raw_text
        if re.search(r"\\begin\{(?:table\*?|longtable)\}", raw):
            in_table_env = True
            cur_caption = ""
            cur_label = ""
            cur_num = ""
            t_idx += 1
            cur_num = str(t_idx)
        if in_table_env:
            m_cap = re.search(r"\\caption(?:\[[^\]]*\])?\{(.+?)\}", raw)
            if m_cap:
                cur_caption = m_cap.group(1)
            m_lab = re.search(r"\\label\{([^}]+)\}", raw)
            if m_lab:
                cur_label = m_lab.group(1).strip()

        if re.search(r"\\begin\{(?:tabular\*?|tabularx|longtable)\}", raw):
            start_line = lines[i].line_no
            file_name = lines[i].file
            if not in_table_env:
                t_idx += 1
                cur_num = str(t_idx)
            j = i + 1
            buf: list[str] = []
            while j < n and not re.search(r"\\end\{(?:tabular\*?|tabularx|longtable)\}", lines[j].raw_text):
                rline = re.sub(r"(?<!\\)((?:\\\\)*)%.*$", r"\1", lines[j].raw_text).strip()
                if rline:
                    buf.append(rline)
                j += 1
            end_line = lines[min(j, n - 1)].line_no
            # Look ahead briefly inside table env for caption/label placed below tabular
            k = j + 1
            while k < min(n, j + 8):
                kr = lines[k].raw_text
                if not cur_caption:
                    mc2 = re.search(r"\\caption(?:\[[^\]]*\])?\{(.+?)\}", kr)
                    if mc2:
                        cur_caption = mc2.group(1)
                if not cur_label:
                    ml2 = re.search(r"\\label\{([^}]+)\}", kr)
                    if ml2:
                        cur_label = ml2.group(1).strip()
                if re.search(r"\\end\{table\*?\}", kr):
                    break
                k += 1

            joined = " ".join(buf)
            joined = re.sub(r"\\(?:toprule|midrule|bottomrule|hline|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\})", "", joined)
            raw_rows = [rr.strip() for rr in re.split(r"\\\\(?:\[[^\]]*\])?", joined) if rr.strip()]
            parsed_rows: list[list[str]] = []
            row_spans: list[int] = []
            has_merged = False
            for rr in raw_rows:
                raw_cells = [c.strip() for c in rr.split("&")]
                eff_span = 0
                clean_cells: list[str] = []
                for c in raw_cells:
                    mmc = _MULTICOL_RE.search(c)
                    if mmc:
                        sp = int(mmc.group(1))
                        eff_span += sp
                        if sp > 1:
                            has_merged = True
                    else:
                        eff_span += 1
                    if _MULTIROW_RE.search(c):
                        has_merged = True
                    clean_cells.append(_strip_latex_cell(c))
                if any(clean_cells):
                    parsed_rows.append(clean_cells)
                    row_spans.append(eff_span)

            if parsed_rows:
                headers = parsed_rows[0]
                data_rows = parsed_rows[1:]
                tables.append(ParsedTable(
                    table_id=f"T{cur_num}",
                    number=cur_num,
                    label=cur_label,
                    caption=cur_caption,
                    headers=headers,
                    rows=data_rows,
                    row_spans=row_spans,
                    has_merged_cells=has_merged,
                    file=file_name,
                    line_start=start_line,
                    line_end=end_line,
                    source_format="latex",
                ))
            i = j + 1
            continue

        if re.search(r"\\end\{(?:table\*?|longtable)\}", raw):
            in_table_env = False
        i += 1
    return tables


def parse_tables_from_manuscript(ms: ParsedManuscript) -> list[ParsedTable]:
    """Return structured ParsedTable objects across .docx, Markdown, and LaTeX."""
    if ms.tables:
        return list(ms.tables)
    if ms.format == "latex":
        return _parse_latex_tables(ms)
    return _parse_markdown_tables(ms)


# ---------------------------------------------------------------------------
# 5. Table-to-Prose & Table Integrity Audit (`TBL-001..002`)
# ---------------------------------------------------------------------------

_DELTA_PROSE_RE = re.compile(
    r"\b(?:improv(?:e|es|ed|ing)|increas(?:e|es|ed|ing)|reduc(?:e|es|ed|ing)|decreas(?:e|es|ed|ing)|"
    r"higher|lower|greater|less|gain(?:ed|s)?|drop(?:ped|s)?|delta|difference|outperform(?:s|ed)?|"
    r"percentage\s+points?|pp\b|fold\b|times\b|exceeds?|above|below|over)\b|"
    r"(?:提升|提高|降低|减少|高于|低于|百分点|倍|超出|相差)",
    re.IGNORECASE,
)

_CELL_SIG_STARS_RE = re.compile(r"[*†‡§]+$")
_HEADER_UNIT_RE = re.compile(r"\(([^()]{1,16})\)\s*$")
_CELL_MEAN_SD_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(?:±|\+/-|\+-)\s*(\d+(?:\.\d+)?)\s*(%?|[a-zA-Z/%μ°]+)?\s*$")
_CELL_VAL_CI_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(%?)\s*\([^)]+\)\s*$")
_CELL_SIMPLE_NUM_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(%?|[a-zA-Z/%μ°]+)?\s*$")
_TOTAL_ROW_RE = re.compile(r"^\s*(?:total|sum|all|overall|合计|总计|汇总)\b", re.IGNORECASE)
_SHARE_HEADER_RE = re.compile(r"(?:%\s*of\s*total|proportion|share|distribution|percentage\s+of|占比|比例|构成比)", re.IGNORECASE)

_PROSE_TABLE_REF_RE = re.compile(
    r"(?:Table|Tab\.?|表)[\s~]*([A-Za-z]?\d+)|\\(?:auto|c|C)?ref\{([^}]+)\}",
    re.IGNORECASE,
)
_PROSE_FIG_REF_RE = re.compile(
    r"(?:Figures?|Figs?\.?|图)[\s~]*([A-Za-z]?\d+(?:[a-z])?(?:\s*[-–—]\s*[A-Za-z]?\d+)?)",
    re.IGNORECASE,
)
_PROSE_NUM_UNIT_RE = re.compile(
    r"(?P<val>[+-]?\d+(?:\.\d+)?)\s*(?P<unit>%|ms|s|Hz|kHz|MHz|GHz|mW|W|kW|V|mV|µV|uV|A|mA|nm|µm|um|mm|cm|m|kg|g|mg|µg|ug|mL|L|Pa|kPa|MPa|°C|K)?(?=\s|$|[,.;:)\]])"
)


def _extract_cell_primary_number(cell: str, header_unit: str = "") -> tuple[float | None, str, str]:
    """Decompose compound cells (mean±SD, val (CI), 0.842***) into (val, raw_str, unit)."""
    cleaned = _CELL_SIG_STARS_RE.sub("", cell.strip()).strip()
    m_ms = _CELL_MEAN_SD_RE.match(cleaned)
    if m_ms:
        return _parse_float_literal(m_ms.group(1)), m_ms.group(1), (m_ms.group(3) or header_unit).strip()
    m_ci = _CELL_VAL_CI_RE.match(cleaned)
    if m_ci:
        return _parse_float_literal(m_ci.group(1)), m_ci.group(1), (m_ci.group(2) or header_unit).strip()
    m_s = _CELL_SIMPLE_NUM_RE.match(cleaned)
    if m_s:
        return _parse_float_literal(m_s.group(1)), m_s.group(1), (m_s.group(2) or header_unit).strip()
    return None, "", header_unit


def _numbers_compatible(
    v1: float, raw1: str, u1: str,
    v2: float, raw2: str, u2: str,
) -> bool:
    """Compare two values with rounding tolerance, decimal-proportion<->% scaling, and SI units."""
    # Direct unit normalization via UNIT_TABLE
    uk1 = normalize_unit_key(u1)
    uk2 = normalize_unit_key(u2)

    a, da = v1, _rounding_half_width(raw1)
    b, db = v2, _rounding_half_width(raw2)

    if uk1 == uk2:
        tol = max(da, db) + 1e-6 * max(1.0, abs(a), abs(b))
        return abs(a - b) <= tol

    # Handle decimal proportion (0.85) <-> percentage (85%)
    if (uk1 == "" and uk2 == "%" and 0.0 <= a <= 1.0):
        tol = max(da * 100.0, db) + 1e-6
        return abs(a * 100.0 - b) <= tol
    if (uk2 == "" and uk1 == "%" and 0.0 <= b <= 1.0):
        tol = max(da, db * 100.0) + 1e-6
        return abs(a - b * 100.0) <= tol

    # SI unit scaling when both in same UNIT_TABLE family
    if uk1 in UNIT_TABLE and uk2 in UNIT_TABLE:
        fam1, scale1 = UNIT_TABLE[uk1][0], float(UNIT_TABLE[uk1][1])
        fam2, scale2 = UNIT_TABLE[uk2][0], float(UNIT_TABLE[uk2][1])
        if fam1 == fam2:
            a_si, da_si = a * scale1, da * scale1
            b_si, db_si = b * scale2, db * scale2
            tol = max(da_si, db_si) + 1e-6 * max(1.0, abs(a_si), abs(b_si))
            return abs(a_si - b_si) <= tol

    # If one unit is missing on a plain scalar, compare raw magnitudes cleanly
    if not uk1 or not uk2:
        tol = max(da, db) + 1e-6 * max(1.0, abs(a), abs(b))
        return abs(a - b) <= tol
    return False


def audit_tables_and_crossrefs(
    ms: ParsedManuscript,
    *,
    disabled_rules: set[str] | list[str] | None = None,
) -> tuple[list[Finding], dict[str, Any]]:
    """Run structured table-to-prose (TBL-001) & structural/cross-ref integrity (TBL-002)."""
    disabled = set(disabled_rules or ())
    if {"TBL-001", "TBL-002"}.issubset(disabled):
        return [], {"executed_rules": [], "tables_parsed": 0, "abstained": []}

    tables = parse_tables_from_manuscript(ms)
    findings: list[Finding] = []
    abstained: list[str] = []
    executed = [r for r in ("TBL-001", "TBL-002") if r not in disabled]

    # Map table number & LaTeX label -> ParsedTable
    by_num: dict[str, ParsedTable] = {}
    by_label: dict[str, ParsedTable] = {}
    table_line_ranges: list[tuple[str, int, int]] = []
    for t in tables:
        if t.number:
            by_num[t.number.lower()] = t
        if t.label:
            by_label[t.label] = t
        table_line_ranges.append((t.file, t.line_start, t.line_end))

    # --- TBL-002(a, b): Table internal structural integrity & Total row column sum ---
    if "TBL-002" not in disabled:
        for t in tables:
            # (a) Span-aware ragged row check
            if t.row_spans:
                expected_cols = t.row_spans[0]
                for r_idx, sp in enumerate(t.row_spans[1:], start=1):
                    if sp != expected_cols:
                        findings.append(Finding(
                            rule_id="TBL-002",
                            severity=Severity.P1,
                            category="Table Integrity",
                            message=f"Table {t.number} row {r_idx} has effective column span {sp}, expected {expected_cols}.",
                            file=t.file,
                            line=t.line_start + r_idx,
                            excerpt=" | ".join(t.rows[r_idx - 1])[:140] if r_idx - 1 < len(t.rows) else "",
                            suggestion="Align column counts across all rows of the table.",
                            reference="PaperRigor Table Integrity (TBL-002)",
                        ))
                        break

            # (b) Column sum verification against explicit Total/合计 row OR unambiguous share column
            if t.has_merged_cells or len(t.rows) < 2:
                if t.has_merged_cells:
                    abstained.append(f"TBL-001/TBL-002 abstained on merged-cell Table {t.number} ({t.file}:{t.line_start})")
                continue

            # Detect stacked subheader rows (rows where only col 0 has text and rest are empty)
            has_stacked_subheaders = any(
                len(r) >= 2 and r[0].strip() and all(not c.strip() for c in r[1:])
                for r in t.rows
            )
            total_row_indices = [ri for ri, r in enumerate(t.rows) if r and _TOTAL_ROW_RE.match(r[0])]

            for col_idx in range(1, len(t.headers)):
                hdr = t.headers[col_idx]
                h_unit_m = _HEADER_UNIT_RE.search(hdr)
                h_unit = h_unit_m.group(1) if h_unit_m else ("%" if "%" in hdr else "")

                if total_row_indices and not has_stacked_subheaders:
                    tr_i = total_row_indices[-1]
                    if col_idx >= len(t.rows[tr_i]):
                        continue
                    tot_v, tot_raw, _ = _extract_cell_primary_number(t.rows[tr_i][col_idx], h_unit)
                    if tot_v is None:
                        continue
                    summands: list[tuple[float, float]] = []
                    all_num = True
                    for ri, r in enumerate(t.rows):
                        if ri in total_row_indices or col_idx >= len(r):
                            continue
                        if not r[col_idx].strip():
                            continue
                        v, vr, _ = _extract_cell_primary_number(r[col_idx], h_unit)
                        if v is None:
                            all_num = False
                            break
                        summands.append((v, _rounding_half_width(vr)))
                    if all_num and len(summands) >= 2:
                        col_sum = sum(v for v, _ in summands)
                        tol = sum(d for _, d in summands) + _rounding_half_width(tot_raw) + 1e-6
                        if abs(col_sum - tot_v) > tol:
                            findings.append(Finding(
                                rule_id="TBL-002",
                                severity=Severity.P1,
                                category="Table Integrity",
                                message=(
                                    f"Table {t.number} column '{hdr}' sums to {col_sum:.4g}, "
                                    f"contradicting reported Total row value {tot_raw} (tolerance ±{tol:.3g})."
                                ),
                                file=t.file,
                                line=t.line_start + tr_i + 1,
                                excerpt=f"{t.rows[tr_i][0]}: {t.rows[tr_i][col_idx]}",
                                suggestion="Recompute the column sum or verify whether excluded/overlapping rows explain the Total.",
                                reference="PaperRigor Table Integrity (TBL-002)",
                            ))
                elif _SHARE_HEADER_RE.search(hdr) and not has_stacked_subheaders and not total_row_indices:
                    if re.search(
                        r"\b(?:not\s+mutually\s+exclusive|multiple\s+responses?|multi-?select|select\s+all|overlapping|non-?exclusive)\b|非互斥|多选",
                        t.caption or "",
                        re.IGNORECASE,
                    ):
                        abstained.append(
                            f"TBL-002 abstained on non-mutually-exclusive Table {t.number} share column '{hdr}'"
                        )
                        continue
                    summands = []
                    all_pct = True
                    for r in t.rows:
                        if col_idx >= len(r) or not r[col_idx].strip():
                            continue
                        v, vr, u = _extract_cell_primary_number(r[col_idx], h_unit)
                        if v is None:
                            all_pct = False
                            break
                        summands.append((v, _rounding_half_width(vr)))
                    if all_pct and len(summands) >= 2:
                        col_sum = sum(v for v, _ in summands)
                        tol = sum(d for _, d in summands) + 0.5
                        if abs(col_sum - 100.0) > tol:
                            findings.append(Finding(
                                rule_id="TBL-002",
                                severity=Severity.P1,
                                category="Table Integrity",
                                message=(
                                    f"Table {t.number} distribution column '{hdr}' sums to {col_sum:.2f}% "
                                    f"(expected 100% ± {tol:.2f}%)."
                                ),
                                file=t.file,
                                line=t.line_start,
                                excerpt=f"Column '{hdr}' sum = {col_sum:.2f}%",
                                suggestion="Verify whether categories are mutually exclusive and exhaustive or add a footnote explaining rounding/overlap.",
                                reference="PaperRigor Table Integrity (TBL-002)",
                            ))

    # --- TBL-001: Unambiguous Table-Cell vs. Prose Numeric Cross-Check ---
    if "TBL-001" not in disabled and tables:
        for sl in ms.lines:
            if sl.in_code or sl.in_math or not sl.text.strip():
                continue
            # Skip lines inside a table itself or table captions
            if any(sl.file == tf and ts <= sl.line_no <= te for tf, ts, te in table_line_ranges):
                continue
            if any(c.file == sl.file and c.line_no == sl.line_no for c in ms.captions):
                continue

            for sent in _split_sents(sl.text.replace("\\%", "%")):
                t_refs: list[ParsedTable] = []
                for mref in _PROSE_TABLE_REF_RE.finditer(sent):
                    if mref.group(1):
                        cand = by_num.get(mref.group(1).lower())
                        if cand and cand not in t_refs:
                            t_refs.append(cand)
                    elif mref.group(2):
                        cand = by_label.get(mref.group(2).strip())
                        if cand and cand not in t_refs:
                            t_refs.append(cand)
                if len(t_refs) != 1:
                    continue
                tbl = t_refs[0]
                if tbl.has_merged_cells:
                    continue
                # Exclude comparative/delta prose sentences (Deep Review P0 FP guard!)
                if _DELTA_PROSE_RE.search(sent):
                    abstained.append(f"TBL-001 abstained on comparative/delta prose citing Table {tbl.number} ({sl.file}:{sl.line_no})")
                    continue

                sent_low = sent.lower()
                # Match unique row key (col 0) and unique column header (col 1..k)
                matched_rows: list[int] = []
                for ri, r in enumerate(tbl.rows):
                    if not r:
                        continue
                    rkey = r[0].strip()
                    if len(rkey) >= 2 and re.search(rf"(?<!\w){re.escape(rkey.lower())}(?!\w)", sent_low):
                        matched_rows.append(ri)

                matched_cols: list[int] = []
                for ci in range(1, len(tbl.headers)):
                    h_clean = _HEADER_UNIT_RE.sub("", tbl.headers[ci]).replace("%", "").strip()
                    if len(h_clean) >= 2 and re.search(rf"(?<!\w){re.escape(h_clean.lower())}(?!\w)", sent_low):
                        matched_cols.append(ci)

                if len(matched_rows) != 1 or len(matched_cols) != 1:
                    if matched_rows or matched_cols:
                        abstained.append(
                            f"TBL-001 abstained on ambiguous Table {tbl.number} prose reference at {sl.file}:{sl.line_no} "
                            f"(rows={len(matched_rows)}, cols={len(matched_cols)})"
                        )
                    continue

                ri = matched_rows[0]
                ci = matched_cols[0]
                if ci >= len(tbl.rows[ri]):
                    continue
                hdr = tbl.headers[ci]
                h_unit_m = _HEADER_UNIT_RE.search(hdr)
                h_unit = h_unit_m.group(1) if h_unit_m else ("%" if "%" in hdr else "")
                cell_val, cell_raw, cell_unit = _extract_cell_primary_number(tbl.rows[ri][ci], h_unit)
                if cell_val is None:
                    continue

                # Extract candidate prose numbers (excluding the table number itself!)
                prose_wo_tref = _PROSE_TABLE_REF_RE.sub(" ", sent)
                prose_nums = list(_PROSE_NUM_UNIT_RE.finditer(prose_wo_tref))
                # If multiple numbers exist in sentence, require unique match near column header or abstain
                chosen_num = None
                if len(prose_nums) == 1:
                    chosen_num = prose_nums[0]
                elif len(prose_nums) > 1:
                    # Prefer number immediately following the matched column header within 25 chars
                    h_clean = _HEADER_UNIT_RE.sub("", hdr).replace("%", "").strip().lower()
                    h_pos = prose_wo_tref.lower().find(h_clean)
                    near = [nm for nm in prose_nums if h_pos >= 0 and 0 <= nm.start() - (h_pos + len(h_clean)) <= 28]
                    if len(near) == 1:
                        chosen_num = near[0]
                    else:
                        abstained.append(
                            f"TBL-001 abstained on multi-number sentence citing Table {tbl.number} ({sl.file}:{sl.line_no})"
                        )
                        continue
                if chosen_num is None:
                    continue

                p_raw = chosen_num.group("val")
                p_unit = (chosen_num.group("unit") or "").strip()
                p_val = _parse_float_literal(p_raw)
                if p_val is None:
                    continue

                if not _numbers_compatible(cell_val, cell_raw, cell_unit, p_val, p_raw, p_unit):
                    findings.append(Finding(
                        rule_id="TBL-001",
                        severity=Severity.P0,
                        category="Table-to-Text Consistency",
                        message=(
                            f"Table {tbl.number} cell ({tbl.rows[ri][0]}, {hdr}) reports '{tbl.rows[ri][ci]}', "
                            f"whereas body text reports '{p_raw}{p_unit}'."
                        ),
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=sent[:180],
                        suggestion=f"Synchronize the body text value with Table {tbl.number} ({tbl.file}:{tbl.line_start + ri + 1}) after verifying the source data.",
                        reference="PaperRigor Table-to-Prose Consistency (TBL-001; Ho et al. 2026 SciClaimEval)",
                    ))

    # --- TBL-002(c): Non-LaTeX Figure / Table Cross-Reference Completeness ---
    if "TBL-002" not in disabled and ms.format in ("markdown", "docx"):
        defined_tables: set[str] = {c.number.lower() for c in ms.captions if c.kind == "table" and c.number}
        defined_tables.update(t.number.lower() for t in tables if t.number)
        defined_figs: set[str] = {c.number.lower() for c in ms.captions if c.kind == "figure" and c.number}

        def _expand_num_token(tok: str) -> list[str]:
            # Normalize subfigure suffix (1a -> 1) and simple ranges (1-3 -> 1, 2, 3)
            m_rng = re.match(r"^([A-Za-z]?)(\d+)\s*[-–—]\s*([A-Za-z]?)(\d+)$", tok.strip())
            if m_rng and m_rng.group(1).lower() == m_rng.group(3).lower():
                pref = m_rng.group(1).lower()
                a, b = int(m_rng.group(2)), int(m_rng.group(4))
                if 0 < b - a <= 10:
                    return [f"{pref}{k}" for k in range(a, b + 1)]
            m_sub = re.match(r"^([A-Za-z]?\d+)[a-z]$", tok.strip(), re.IGNORECASE)
            if m_sub:
                return [m_sub.group(1).lower()]
            return [tok.strip().lower()]

        caption_coords = {(c.file, c.line_no) for c in ms.captions}
        cited_tables: set[str] = set()
        cited_figs: set[str] = set()

        for sl in ms.lines:
            if sl.in_code or (sl.file, sl.line_no) in caption_coords:
                continue
            if any(sl.file == tf and ts <= sl.line_no <= te for tf, ts, te in table_line_ranges):
                continue
            for mref in _PROSE_TABLE_REF_RE.finditer(sl.text):
                if mref.group(1):
                    for num in _expand_num_token(mref.group(1)):
                        cited_tables.add(num)
                        if defined_tables and num not in defined_tables and not num.startswith("s"):
                            findings.append(Finding(
                                rule_id="TBL-002",
                                severity=Severity.P1,
                                category="Table Integrity",
                                message=f"Body text references 'Table {mref.group(1)}' which has no matching table definition or caption.",
                                file=sl.file,
                                line=sl.line_no,
                                excerpt=sl.text[:160],
                                suggestion="Add the missing table/caption or correct the table number.",
                                reference="PaperRigor Cross-Reference Integrity (TBL-002)",
                            ))
            for mfig in _PROSE_FIG_REF_RE.finditer(sl.text):
                for num in _expand_num_token(mfig.group(1)):
                    cited_figs.add(num)
                    if defined_figs and num not in defined_figs and not num.startswith("s"):
                        findings.append(Finding(
                            rule_id="TBL-002",
                            severity=Severity.P1,
                            category="Table Integrity",
                            message=f"Body text references 'Figure {mfig.group(1)}' which has no matching figure caption.",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=sl.text[:160],
                            suggestion="Add the missing figure caption or correct the figure number.",
                            reference="PaperRigor Cross-Reference Integrity (TBL-002)",
                        ))

        # Advisory P2 for defined tables/figures never referenced in body text
        for t in tables:
            if t.number and t.number.lower() not in cited_tables and (cited_tables or len(ms.lines) > 15):
                findings.append(Finding(
                    rule_id="TBL-002",
                    severity=Severity.P2,
                    category="Table Integrity",
                    message=f"Table {t.number} is defined in the manuscript but never referenced in body prose.",
                    file=t.file,
                    line=t.line_start,
                    excerpt=t.caption[:140] or " | ".join(t.headers)[:140],
                    suggestion=f"Cite 'Table {t.number}' in the relevant Results or Methods paragraph.",
                    reference="PaperRigor Cross-Reference Integrity (TBL-002)",
                ))

    return findings, {
        "executed_rules": executed,
        "tables_parsed": len(tables),
        "findings_count": len(findings),
        "abstained": abstained,
    }

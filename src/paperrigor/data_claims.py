"""Opt-in, deterministic, machine-verifiable quantitative claim-vs-source auditor.

Verifies explicitly bound quantitative assertions (sample sizes n/N/nunique,
percentages & fractions, means/SDs, medians/IQRs, min-max ranges, sums, exact
cells) against local CSV, TSV, and JSON data tables using Python stdlib only.

Design principles (grounded in reproducibility and statistical-checking literature):
- Strictly opt-in: never guesses or force-matches unbound numbers in prose.
- Exact Decimal arithmetic and exact rounding-set checks (half-up / half-even /
  truncate / explicit abs/rel tolerance), with zero tolerance on integer counts.
- Explicit unit conversion across SI/research unit families while keeping
  percentage points (pp) strictly separate from relative percentages (%).
- Conservative abstention (DAT-005) whenever an anchor is missing or multiple
  ambiguous candidates appear in a bound clause.
- Strict workspace-boundary path containment matching PaperRigor's provenance model.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from decimal import (
    Decimal,
    InvalidOperation,
    ROUND_DOWN,
    ROUND_HALF_DOWN,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
)
from pathlib import Path
from typing import Any

from .models import AuditReport, Finding, ParsedManuscript, Severity

DATA_CLAIMS_HEADERS: list[str] = [
    "claim_id",
    "source_file",
    "op",
    "column",
    "filter",
    "denominator_filter",
    "source_unit",
    "reported_value",
    "reported_unit",
    "rounding_mode",
    "manuscript_anchor",
    "manuscript_pattern",
    "notes",
]

VALID_DATA_OPS: set[str] = {
    "count",
    "n",
    "nunique",
    "cell",
    "sum",
    "mean",
    "sd",
    "sd_pop",
    "se",
    "median",
    "iqr",
    "min",
    "max",
    "range",
    "mean_sd",
    "median_iqr",
    "pct",
}

VALID_ROUNDING_MODES: set[str] = {
    "standard",
    "half_up",
    "half_even",
    "half_down",
    "truncate",
    "exact",
}

NA_TOKENS: set[str] = {"", "na", "n/a", "nan", "null", "none", "-", "—"}

# (unit_family, multiplier_to_base, affine_offset_to_base)
UNIT_TABLE: dict[str, tuple[str, Decimal, Decimal]] = {
    # Time (base: s)
    "ns": ("time", Decimal("1e-9"), Decimal(0)),
    "us": ("time", Decimal("1e-6"), Decimal(0)),
    "µs": ("time", Decimal("1e-6"), Decimal(0)),
    "μs": ("time", Decimal("1e-6"), Decimal(0)),
    "ms": ("time", Decimal("1e-3"), Decimal(0)),
    "s": ("time", Decimal("1"), Decimal(0)),
    "sec": ("time", Decimal("1"), Decimal(0)),
    "min": ("time", Decimal("60"), Decimal(0)),
    "h": ("time", Decimal("3600"), Decimal(0)),
    "hr": ("time", Decimal("3600"), Decimal(0)),
    # Length (base: m)
    "nm": ("length", Decimal("1e-9"), Decimal(0)),
    "um": ("length", Decimal("1e-6"), Decimal(0)),
    "µm": ("length", Decimal("1e-6"), Decimal(0)),
    "μm": ("length", Decimal("1e-6"), Decimal(0)),
    "mm": ("length", Decimal("1e-3"), Decimal(0)),
    "cm": ("length", Decimal("1e-2"), Decimal(0)),
    "m": ("length", Decimal("1"), Decimal(0)),
    "km": ("length", Decimal("1e3"), Decimal(0)),
    # Mass (base: g)
    "ug": ("mass", Decimal("1e-6"), Decimal(0)),
    "µg": ("mass", Decimal("1e-6"), Decimal(0)),
    "μg": ("mass", Decimal("1e-6"), Decimal(0)),
    "mg": ("mass", Decimal("1e-3"), Decimal(0)),
    "g": ("mass", Decimal("1"), Decimal(0)),
    "kg": ("mass", Decimal("1e3"), Decimal(0)),
    # Voltage (base: V)
    "uv": ("voltage", Decimal("1e-6"), Decimal(0)),
    "µv": ("voltage", Decimal("1e-6"), Decimal(0)),
    "μv": ("voltage", Decimal("1e-6"), Decimal(0)),
    "mv": ("voltage", Decimal("1e-3"), Decimal(0)),
    "v": ("voltage", Decimal("1"), Decimal(0)),
    "kv": ("voltage", Decimal("1e3"), Decimal(0)),
    # Current (base: A)
    "na": ("current", Decimal("1e-9"), Decimal(0)),
    "ua": ("current", Decimal("1e-6"), Decimal(0)),
    "µa": ("current", Decimal("1e-6"), Decimal(0)),
    "μa": ("current", Decimal("1e-6"), Decimal(0)),
    "ma": ("current", Decimal("1e-3"), Decimal(0)),
    "a": ("current", Decimal("1"), Decimal(0)),
    # Power (base: W)
    "uw": ("power", Decimal("1e-6"), Decimal(0)),
    "µw": ("power", Decimal("1e-6"), Decimal(0)),
    "μw": ("power", Decimal("1e-6"), Decimal(0)),
    "mw": ("power", Decimal("1e-3"), Decimal(0)),
    "w": ("power", Decimal("1"), Decimal(0)),
    "kw": ("power", Decimal("1e3"), Decimal(0)),
    # Frequency (base: Hz)
    "hz": ("frequency", Decimal("1"), Decimal(0)),
    "khz": ("frequency", Decimal("1e3"), Decimal(0)),
    "mhz": ("frequency", Decimal("1e6"), Decimal(0)),
    "ghz": ("frequency", Decimal("1e9"), Decimal(0)),
    # Pressure (base: Pa)
    "pa": ("pressure", Decimal("1"), Decimal(0)),
    "kpa": ("pressure", Decimal("1e3"), Decimal(0)),
    "mpa": ("pressure", Decimal("1e6"), Decimal(0)),
    "gpa": ("pressure", Decimal("1e9"), Decimal(0)),
    "mbar": ("pressure", Decimal("100"), Decimal(0)),
    "bar": ("pressure", Decimal("1e5"), Decimal(0)),
    # Volume (base: L)
    "ul": ("volume", Decimal("1e-6"), Decimal(0)),
    "µl": ("volume", Decimal("1e-6"), Decimal(0)),
    "μl": ("volume", Decimal("1e-6"), Decimal(0)),
    "ml": ("volume", Decimal("1e-3"), Decimal(0)),
    "l": ("volume", Decimal("1"), Decimal(0)),
    # Concentration (base: M)
    "nm_conc": ("concentration", Decimal("1e-9"), Decimal(0)),
    "um_conc": ("concentration", Decimal("1e-6"), Decimal(0)),
    "mm_conc": ("concentration", Decimal("1e-3"), Decimal(0)),
    "m_conc": ("concentration", Decimal("1"), Decimal(0)),
    # Temperature (base: K)
    "k": ("temperature", Decimal("1"), Decimal(0)),
    "c": ("temperature", Decimal("1"), Decimal("273.15")),
    "°c": ("temperature", Decimal("1"), Decimal("273.15")),
    "degc": ("temperature", Decimal("1"), Decimal("273.15")),
    # Proportion / percentage (base: ratio 0..1)
    "ratio": ("proportion", Decimal("1"), Decimal(0)),
    "fraction": ("proportion", Decimal("1"), Decimal(0)),
    "%": ("proportion", Decimal("0.01"), Decimal(0)),
    "percent": ("proportion", Decimal("0.01"), Decimal(0)),
    "ppm": ("proportion", Decimal("1e-6"), Decimal(0)),
    "ppb": ("proportion", Decimal("1e-9"), Decimal(0)),
    # Percentage points (strictly separate from relative %)
    "pp": ("percentage_points", Decimal("1"), Decimal(0)),
    "percentage_points": ("percentage_points", Decimal("1"), Decimal(0)),
    "percentage points": ("percentage_points", Decimal("1"), Decimal(0)),
    # Count / dimensionless
    "": ("dimensionless", Decimal("1"), Decimal(0)),
    "count": ("dimensionless", Decimal("1"), Decimal(0)),
    "1": ("dimensionless", Decimal("1"), Decimal(0)),
}

CASE_SENSITIVE_UNITS: dict[str, str] = {
    "nM": "nm_conc",
    "uM": "um_conc",
    "µM": "um_conc",
    "μM": "um_conc",
    "mM": "mm_conc",
    "M": "m_conc",
}

_LATEX_UNIT_MAP: dict[str, str] = {
    r"\milli\second": "ms",
    r"\micro\second": "us",
    r"\nano\second": "ns",
    r"\second": "s",
    r"\milli\volt": "mV",
    r"\micro\volt": "uV",
    r"\volt": "V",
    r"\milli\meter": "mm",
    r"\micro\meter": "um",
    r"\nano\meter": "nm",
    r"\centi\meter": "cm",
    r"\meter": "m",
    r"\milli\gram": "mg",
    r"\gram": "g",
    r"\kilo\gram": "kg",
    r"\degreeCelsius": "°C",
    r"\celsius": "°C",
    r"\kelvin": "K",
    r"\percent": "%",
    r"\%": "%",
    r"^\circ\text{C}": "°C",
    r"^\circ\mathrm{C}": "°C",
    r"^{\circ}\text{C}": "°C",
    r"^{\circ}\mathrm{C}": "°C",
    r"^\circ C": "°C",
    r"^{\circ}C": "°C",
}


@dataclass
class DataClaimRow:
    """One row in an opt-in quantitative data_claims.csv manifest."""

    claim_id: str
    source_file: str
    op: str
    column: str = ""
    row_filter: str = ""
    denominator_filter: str = ""
    source_unit: str = ""
    reported_value: str = ""
    reported_unit: str = ""
    rounding_mode: str = "standard"
    manuscript_anchor: str = ""
    manuscript_pattern: str = ""
    notes: str = ""
    line_no: int = 0


def normalize_unit_key(raw: str) -> str:
    """Normalize a physical or statistical unit token to a canonical registry key."""
    s = raw.strip()
    if not s:
        return ""
    if s in _LATEX_UNIT_MAP:
        s = _LATEX_UNIT_MAP[s]
    s = s.replace("℃", "°C").replace("μ", "µ").strip()
    if s in CASE_SENSITIVE_UNITS:
        return CASE_SENSITIVE_UNITS[s]
    return s.lower()


def convert_unit(
    val: Decimal, src_unit_raw: str, dst_unit_raw: str, *, is_difference: bool = False
) -> tuple[Decimal | None, str | None]:
    """Convert exact Decimal value from src_unit to dst_unit across known unit families."""
    src = normalize_unit_key(src_unit_raw)
    dst = normalize_unit_key(dst_unit_raw)
    if src == dst:
        return val, None
    if not src and dst:
        return None, f"Unit mismatch: source unit is unspecified while reported unit is '{dst_unit_raw}'."
    if src and not dst:
        return val, None
    if src in UNIT_TABLE and dst in UNIT_TABLE:
        sfam, smul, soff = UNIT_TABLE[src]
        dfam, dmul, doff = UNIT_TABLE[dst]
        if sfam != dfam:
            return (
                None,
                f"Incompatible unit families: source '{src_unit_raw}' ({sfam}) vs reported '{dst_unit_raw}' ({dfam}).",
            )
        if is_difference:
            return (val * smul) / dmul, None
        base_val = val * smul + soff
        return (base_val - doff) / dmul, None
    return None, f"Incompatible or unrecognized units: source '{src_unit_raw}' vs reported '{dst_unit_raw}'."


def _parse_decimal(text: str) -> Decimal | None:
    s = text.strip().replace(",", "")
    if not s or s.lower() in NA_TOKENS:
        return None
    try:
        val = Decimal(s)
    except InvalidOperation:
        return None
    if not val.is_finite():
        return None
    return val


def parse_rounding_spec(raw_mode: str) -> tuple[str, Decimal | None, Decimal | None]:
    """Parse rounding_mode ('standard', 'half_up', 'half_even', 'truncate', 'exact', 'abs:X', 'rel:X')."""
    mode = (raw_mode or "standard").strip().lower()
    if not mode:
        return "standard", None, None
    if mode.startswith("abs:"):
        tol = _parse_decimal(mode[4:])
        if tol is None or tol < 0:
            raise ValueError(f"Invalid absolute tolerance '{raw_mode}'; expected non-negative number after 'abs:'.")
        return "abs", tol, None
    if mode.startswith("rel:"):
        tol = _parse_decimal(mode[4:])
        if tol is None or tol < 0:
            raise ValueError(f"Invalid relative tolerance '{raw_mode}'; expected non-negative number after 'rel:'.")
        return "rel", None, tol
    if mode not in VALID_ROUNDING_MODES:
        raise ValueError(
            f"Unsupported rounding_mode '{raw_mode}'. Use one of: {', '.join(sorted(VALID_ROUNDING_MODES))}, abs:<tol>, or rel:<tol>."
        )
    return mode, None, None


def check_rounding_match(
    exact_val: Decimal,
    reported_str: str,
    *,
    is_integer_exact: bool = False,
    rounding_mode: str = "standard",
    allow_float_eps: bool = False,
) -> tuple[bool, str]:
    """Verify exact_val against reported_str under exact Decimal rounding or explicit tolerance."""
    rep_clean = reported_str.strip().rstrip("%").replace(",", "").strip()
    rep_dec = _parse_decimal(rep_clean)
    if rep_dec is None:
        return False, f"Could not parse numeric value from '{reported_str}'."

    mode, abs_tol, rel_tol = parse_rounding_spec(rounding_mode)

    if mode == "abs" and abs_tol is not None:
        diff = abs(exact_val - rep_dec)
        return diff <= abs_tol, f"abs_diff={diff:.6g}, abs_tol={abs_tol}"
    if mode == "rel" and rel_tol is not None:
        denom = abs(exact_val) if exact_val != 0 else Decimal(1)
        rdiff = abs(exact_val - rep_dec) / denom
        return rdiff <= rel_tol, f"rel_diff={rdiff:.6g}, rel_tol={rel_tol}"

    if is_integer_exact or mode == "exact":
        ok = exact_val == rep_dec
        return ok, f"computed={exact_val}, reported={rep_dec}"

    exp = rep_dec.as_tuple().exponent
    if not isinstance(exp, int):
        return False, f"Non-finite reported value '{reported_str}'."
    quantum = Decimal(10) ** exp
    eps = Decimal("1e-12") if allow_float_eps else Decimal(0)

    if mode == "standard":
        candidates = {
            exact_val.quantize(quantum, rounding=ROUND_HALF_UP),
            exact_val.quantize(quantum, rounding=ROUND_HALF_EVEN),
        }
        if eps > 0:
            for shifted in (exact_val + eps, exact_val - eps):
                candidates.add(shifted.quantize(quantum, rounding=ROUND_HALF_UP))
                candidates.add(shifted.quantize(quantum, rounding=ROUND_HALF_EVEN))
        ok = rep_dec in candidates
        return ok, f"expected={sorted(str(c) for c in candidates)} (exact={exact_val:.8g})"
    if mode == "half_up":
        target = exact_val.quantize(quantum, rounding=ROUND_HALF_UP)
        return rep_dec == target, f"half_up={target} (exact={exact_val:.8g})"
    if mode == "half_even":
        target = exact_val.quantize(quantum, rounding=ROUND_HALF_EVEN)
        return rep_dec == target, f"half_even={target} (exact={exact_val:.8g})"
    if mode == "truncate":
        target = exact_val.quantize(quantum, rounding=ROUND_DOWN)
        return rep_dec == target, f"truncate={target} (exact={exact_val:.8g})"
    if mode == "half_down":
        target = exact_val.quantize(quantum, rounding=ROUND_HALF_DOWN)
        return rep_dec == target, f"half_down={target} (exact={exact_val:.8g})"
    return False, f"Unsupported rounding_mode '{rounding_mode}'."


# --- Filter & tabular computation ---

_FILTER_COND_RE = re.compile(r"^\s*([A-Za-z0-9_.\-\u4e00-\u9fff]+)\s*(==|!=|>=|<=|>|<)\s*(.+?)\s*$")


def _row_matches_filter(row: dict[str, str], filter_expr: str) -> bool:
    if not filter_expr.strip():
        return True
    parts = [p.strip() for p in re.split(r"\s+and\s+|;", filter_expr, flags=re.IGNORECASE) if p.strip()]
    for cond in parts:
        m = _FILTER_COND_RE.match(cond)
        if not m:
            raise ValueError(f"Invalid filter clause '{cond}'. Use 'col==val', 'col!=val', 'col>=num', etc.")
        col, op, rhs_raw = m.group(1), m.group(2), m.group(3).strip().strip("'\"")
        if col not in row:
            raise ValueError(f"Filter column '{col}' not found in data columns: {sorted(row.keys())}.")
        lhs_raw = (row.get(col) or "").strip()
        lhs_num = _parse_decimal(lhs_raw)
        rhs_num = _parse_decimal(rhs_raw)
        if op in (">", "<", ">=", "<="):
            if lhs_num is None or rhs_num is None:
                return False
            if op == ">" and not (lhs_num > rhs_num):
                return False
            if op == "<" and not (lhs_num < rhs_num):
                return False
            if op == ">=" and not (lhs_num >= rhs_num):
                return False
            if op == "<=" and not (lhs_num <= rhs_num):
                return False
        elif op == "==":
            if lhs_num is not None and rhs_num is not None:
                if lhs_num != rhs_num:
                    return False
            elif lhs_raw != rhs_raw:
                return False
        elif op == "!=":
            if lhs_num is not None and rhs_num is not None:
                if lhs_num == rhs_num:
                    return False
            elif lhs_raw == rhs_raw:
                return False
    return True


def _resolve_json_path(obj: Any, path_expr: str) -> Any:
    if not path_expr.strip():
        raise ValueError("JSON op='cell' requires a dot-path in 'column' (e.g., 'experiment.total_samples').")
    cur = obj
    for part in re.split(r"\.", path_expr.strip()):
        if not part:
            continue
        m = re.match(r"^([^\[\]]+)(?:\[(\d+)\])?$", part)
        if not m:
            raise ValueError(f"Invalid JSON path segment '{part}'.")
        key, idx = m.group(1), m.group(2)
        if not isinstance(cur, dict) or key not in cur:
            raise ValueError(f"JSON key '{key}' not found.")
        cur = cur[key]
        if idx is not None:
            i = int(idx)
            if not isinstance(cur, list) or i >= len(cur):
                raise ValueError(f"JSON index [{i}] out of range for '{key}'.")
            cur = cur[i]
    return cur


def _quantile_linear(sorted_vals: list[Decimal], p: Decimal) -> Decimal:
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = p * Decimal(n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    frac = pos - Decimal(lo)
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


def _load_tabular_rows(source_path: Path) -> tuple[list[dict[str, str]], list[str]]:
    suffix = source_path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(source_path.read_text(encoding="utf-8-sig"))
        if isinstance(payload, list):
            rows = [
                {str(k): "" if v is None else str(v) for k, v in item.items()}
                for item in payload
                if isinstance(item, dict)
            ]
        elif isinstance(payload, dict) and isinstance(payload.get("records"), list):
            rows = [
                {str(k): "" if v is None else str(v) for k, v in item.items()}
                for item in payload["records"]
                if isinstance(item, dict)
            ]
        else:
            raise ValueError("JSON source must be an object (with op='cell') or a list of record objects.")
        cols = list(rows[0].keys()) if rows else []
        return rows, cols

    raw = source_path.read_text(encoding="utf-8-sig", errors="replace")
    delim = "\t" if suffix == ".tsv" else ","
    reader = csv.DictReader(io.StringIO(raw), delimiter=delim)
    if not reader.fieldnames:
        raise ValueError(f"Tabular file '{source_path.name}' has no header row.")
    reader.fieldnames = [f.strip() if f is not None else "" for f in reader.fieldnames]
    cols = [c for c in reader.fieldnames if c]
    rows = [
        {k: (v or "").strip() for k, v in r.items() if k}
        for r in reader
        if any((v or "").strip() for v in r.values())
    ]
    return rows, cols


def compute_from_source(
    source_path: Path,
    op: str,
    column: str = "",
    row_filter: str = "",
    denominator_filter: str = "",
) -> dict[str, Any]:
    """Deterministically compute exact statistic(s) from a local CSV, TSV, or JSON file."""
    op_low = op.strip().lower()
    if op_low not in VALID_DATA_OPS:
        raise ValueError(f"Unsupported op '{op}'. Valid ops: {', '.join(sorted(VALID_DATA_OPS))}.")

    if source_path.suffix.lower() == ".json":
        payload = json.loads(source_path.read_text(encoding="utf-8-sig"))
        if isinstance(payload, dict) and op_low == "cell":
            val_raw = _resolve_json_path(payload, column)
            if isinstance(val_raw, bool):
                raise ValueError(f"JSON path '{column}' resolved to boolean ({val_raw!r}), not numeric.")
            val_dec = _parse_decimal(str(val_raw))
            if val_dec is None:
                raise ValueError(f"JSON path '{column}' is not numeric: {val_raw!r}")
            return {
                "kind": "scalar",
                "value": val_dec,
                "is_integer_exact": isinstance(val_raw, int),
            }

    rows, cols = _load_tabular_rows(source_path)

    if op_low == "pct":
        denom_rows = [r for r in rows if _row_matches_filter(r, denominator_filter)]
        if column:
            if cols and column not in cols:
                raise ValueError(f"Column '{column}' not found in '{source_path.name}'.")
            denom_rows = [r for r in denom_rows if (r.get(column) or "").strip().lower() not in NA_TOKENS]
        if not denom_rows:
            raise ValueError("Denominator has 0 rows for op='pct'.")
        # Numerator is strictly evaluated within the denominator subset (denominator_filter AND filter)
        num_rows = [r for r in denom_rows if _row_matches_filter(r, row_filter)]
        num_c = Decimal(len(num_rows))
        den_c = Decimal(len(denom_rows))
        pct_val = (num_c / den_c) * Decimal(100)
        return {
            "kind": "pct",
            "value": pct_val,
            "ratio": num_c / den_c,
            "numerator": num_c,
            "denominator": den_c,
            "is_integer_exact": False,
        }

    filtered = [r for r in rows if _row_matches_filter(r, row_filter)]

    if op_low in ("count", "n"):
        if column:
            if cols and column not in cols:
                raise ValueError(f"Column '{column}' not found in '{source_path.name}'.")
            non_na = [r for r in filtered if (r.get(column) or "").strip().lower() not in NA_TOKENS]
            return {"kind": "count", "value": Decimal(len(non_na)), "is_integer_exact": True, "n_total": len(rows)}
        return {"kind": "count", "value": Decimal(len(filtered)), "is_integer_exact": True, "n_total": len(rows)}

    if op_low == "nunique":
        if not column:
            raise ValueError("op='nunique' requires 'column'.")
        if cols and column not in cols:
            raise ValueError(f"Column '{column}' not found in '{source_path.name}'.")
        uniq = {
            (r.get(column) or "").strip()
            for r in filtered
            if (r.get(column) or "").strip().lower() not in NA_TOKENS
        }
        return {"kind": "count", "value": Decimal(len(uniq)), "is_integer_exact": True, "n_rows": len(filtered)}

    if not column:
        raise ValueError(f"op='{op_low}' requires 'column'.")
    if cols and column not in cols:
        raise ValueError(f"Column '{column}' not found in '{source_path.name}'.")

    nums: list[Decimal] = []
    for r in filtered:
        raw_v = (r.get(column) or "").strip()
        if raw_v.lower() in NA_TOKENS:
            continue
        d = _parse_decimal(raw_v)
        if d is None:
            raise ValueError(f"Non-numeric value {raw_v!r} in column '{column}'.")
        nums.append(d)

    if not nums:
        raise ValueError(f"No numeric values found in column '{column}' after filter '{row_filter}'.")

    if op_low == "cell":
        if len(nums) != 1:
            raise ValueError(f"op='cell' matched {len(nums)} rows (expected exactly 1); tighten filter.")
        return {"kind": "scalar", "value": nums[0], "is_integer_exact": False}
    if op_low == "sum":
        return {"kind": "scalar", "value": sum(nums, Decimal(0)), "n": len(nums), "is_integer_exact": False}
    if op_low == "min":
        return {"kind": "scalar", "value": min(nums), "n": len(nums), "is_integer_exact": False}
    if op_low == "max":
        return {"kind": "scalar", "value": max(nums), "n": len(nums), "is_integer_exact": False}
    if op_low == "range":
        return {"kind": "range", "low": min(nums), "high": max(nums), "n": len(nums)}

    n_dec = Decimal(len(nums))
    mean_v = sum(nums, Decimal(0)) / n_dec
    if op_low == "mean":
        return {"kind": "scalar", "value": mean_v, "n": len(nums), "is_integer_exact": False}

    if op_low in ("sd", "sd_pop", "se", "mean_sd"):
        ss = sum((x - mean_v) ** 2 for x in nums)
        if op_low in ("sd", "se", "mean_sd") and len(nums) < 2:
            raise ValueError(f"op='{op_low}' requires at least 2 numeric observations (got {len(nums)}).")
        sd_sample = (
            Decimal(str(math.sqrt(float(ss / Decimal(len(nums) - 1))))) if len(nums) >= 2 else Decimal(0)
        )
        sd_pop = Decimal(str(math.sqrt(float(ss / n_dec))))
        if op_low == "sd":
            return {
                "kind": "scalar",
                "value": sd_sample,
                "sd_pop": sd_pop,
                "n": len(nums),
                "float_eps": True,
                "is_diff": True,
            }
        if op_low == "sd_pop":
            return {
                "kind": "scalar",
                "value": sd_pop,
                "sd_sample": sd_sample,
                "n": len(nums),
                "float_eps": True,
                "is_diff": True,
            }
        if op_low == "se":
            se_v = sd_sample / Decimal(str(math.sqrt(len(nums))))
            return {"kind": "scalar", "value": se_v, "n": len(nums), "float_eps": True, "is_diff": True}
        return {
            "kind": "mean_sd",
            "mean": mean_v,
            "sd": sd_sample,
            "sd_pop": sd_pop,
            "n": len(nums),
            "float_eps": True,
        }

    sorted_nums = sorted(nums)
    med = _quantile_linear(sorted_nums, Decimal("0.5"))
    q1 = _quantile_linear(sorted_nums, Decimal("0.25"))
    q3 = _quantile_linear(sorted_nums, Decimal("0.75"))
    if op_low == "median":
        return {"kind": "scalar", "value": med, "n": len(nums), "is_integer_exact": False}
    if op_low == "iqr":
        return {"kind": "scalar", "value": q3 - q1, "q1": q1, "q3": q3, "n": len(nums), "is_diff": True}
    if op_low == "median_iqr":
        return {
            "kind": "median_iqr",
            "median": med,
            "q1": q1,
            "q3": q3,
            "iqr": q3 - q1,
            "n": len(nums),
        }
    raise ValueError(f"Unhandled op '{op_low}'.")


# --- Parsing & scaffolding data_claims.csv ---

def parse_data_claims_text(text: str) -> list[DataClaimRow]:
    """Parse canonical data_claims.csv text into DataClaimRow records."""
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    reader.fieldnames = [f.strip().lower() if f is not None else "" for f in (reader.fieldnames or [])]
    fieldnames = [f for f in reader.fieldnames if f]
    if not fieldnames:
        raise ValueError("Data claims CSV is missing a header row.")
    required = {"claim_id", "source_file", "op"}
    missing = sorted(required - set(fieldnames))
    if missing:
        first_line = cleaned.splitlines()[0] if cleaned.splitlines() else ""
        hint = (
            " (semicolon ';' delimiter detected; re-export as standard comma-separated CSV)"
            if ";" in first_line and "," not in first_line
            else ""
        )
        raise ValueError(
            f"Data claims CSV is missing required column(s): {', '.join(missing)}{hint}. "
            f"Expected headers: {', '.join(DATA_CLAIMS_HEADERS)}."
        )

    rows: list[DataClaimRow] = []
    for idx, r in enumerate(reader, start=2):
        cid = (r.get("claim_id") or "").strip()
        sfile = (r.get("source_file") or "").strip()
        op = (r.get("op") or "").strip().lower()
        if not cid and not sfile and not op:
            continue
        rows.append(
            DataClaimRow(
                claim_id=cid,
                source_file=sfile,
                op=op,
                column=(r.get("column") or "").strip(),
                row_filter=(r.get("filter") or r.get("row_filter") or "").strip(),
                denominator_filter=(r.get("denominator_filter") or "").strip(),
                source_unit=(r.get("source_unit") or "").strip(),
                reported_value=(r.get("reported_value") or "").strip(),
                reported_unit=(r.get("reported_unit") or "").strip(),
                rounding_mode=(r.get("rounding_mode") or "standard").strip().lower() or "standard",
                manuscript_anchor=(r.get("manuscript_anchor") or "").strip(),
                manuscript_pattern=(r.get("manuscript_pattern") or "").strip(),
                notes=(r.get("notes") or "").strip(),
                line_no=idx,
            )
        )
    return rows


def load_data_claims(path: str | Path) -> list[DataClaimRow]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Data claims file not found: {p}")
    return parse_data_claims_text(p.read_text(encoding="utf-8-sig", errors="replace"))


def render_starter_data_claims_csv(*, empty: bool = False) -> str:
    """Render a starter (or header-only) canonical data_claims.csv string."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=DATA_CLAIMS_HEADERS)
    writer.writeheader()
    if not empty:
        writer.writerows(
            [
                {
                    "claim_id": "CLM-N01",
                    "source_file": "data/trials.csv",
                    "op": "count",
                    "column": "",
                    "filter": "status==valid",
                    "denominator_filter": "",
                    "source_unit": "",
                    "reported_value": "8",
                    "reported_unit": "",
                    "rounding_mode": "exact",
                    "manuscript_anchor": "",
                    "manuscript_pattern": "",
                    "notes": "Tag prose lines with '% pr:claim=CLM-N01' (LaTeX) or '<!-- pr:claim=CLM-N01 -->' (Markdown)",
                },
                {
                    "claim_id": "CLM-SENS",
                    "source_file": "data/trials.csv",
                    "op": "mean_sd",
                    "column": "sensitivity_v",
                    "filter": "status==valid",
                    "denominator_filter": "",
                    "source_unit": "V",
                    "reported_value": "4.20 +/- 0.08",
                    "reported_unit": "mV",
                    "rounding_mode": "standard",
                    "manuscript_anchor": "",
                    "manuscript_pattern": "",
                    "notes": "Auto-converts V -> mV with exact standard rounding",
                },
            ]
        )
    return buf.getvalue()


def write_starter_data_claims(path: str | Path, *, empty: bool = False) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_starter_data_claims_csv(empty=empty), encoding="utf-8")


def _flatten_numeric_json(obj: Any, prefix: str = "") -> list[tuple[str, Decimal]]:
    out: list[tuple[str, Decimal]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                d = _parse_decimal(str(v))
                if d is not None:
                    out.append((p, d))
            elif isinstance(v, dict):
                out.extend(_flatten_numeric_json(v, p))
    return out


def scaffold_data_claims_from_source(
    source_path: str | Path,
    *,
    source_rel: str = "",
    row_filter: str = "",
    prefix: str = "DAT",
) -> tuple[str, list[dict[str, str]]]:
    """Inspect a local CSV/TSV/JSON table and generate a ready-to-edit data_claims.csv."""
    p = Path(source_path)
    if not p.is_file():
        raise FileNotFoundError(f"Source data file not found: {p}")
    rel_label = source_rel.strip() or p.name
    rows_out: list[dict[str, str]] = []
    seq = 1

    def _next_id(suffix_tag: str) -> str:
        nonlocal seq
        cid = f"{prefix}-{seq:02d}-{suffix_tag}"
        seq += 1
        return cid

    if p.suffix.lower() == ".json":
        payload = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(payload, dict) and not isinstance(payload.get("records"), list):
            for jpath, val in _flatten_numeric_json(payload):
                rows_out.append(
                    {
                        "claim_id": _next_id("CELL"),
                        "source_file": rel_label,
                        "op": "cell",
                        "column": jpath,
                        "filter": "",
                        "denominator_filter": "",
                        "source_unit": "",
                        "reported_value": f"{val:.6g}",
                        "reported_unit": "",
                        "rounding_mode": "standard",
                        "manuscript_anchor": "",
                        "manuscript_pattern": "",
                        "notes": f"Scaffolded from JSON path '{jpath}'",
                    }
                )
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=DATA_CLAIMS_HEADERS)
            w.writeheader()
            w.writerows(rows_out)
            return buf.getvalue(), rows_out

    raw_rows, cols = _load_tabular_rows(p)
    filtered = [r for r in raw_rows if _row_matches_filter(r, row_filter)]
    rows_out.append(
        {
            "claim_id": _next_id("N"),
            "source_file": rel_label,
            "op": "count",
            "column": "",
            "filter": row_filter,
            "denominator_filter": "",
            "source_unit": "",
            "reported_value": str(len(filtered)),
            "reported_unit": "",
            "rounding_mode": "exact",
            "manuscript_anchor": "",
            "manuscript_pattern": "",
            "notes": f"Row count ({len(filtered)} of {len(raw_rows)} rows)",
        }
    )

    for col in cols:
        vals: list[Decimal] = []
        non_na_count = 0
        all_numeric = True
        for r in filtered:
            rv = (r.get(col) or "").strip()
            if rv.lower() in NA_TOKENS:
                continue
            non_na_count += 1
            d = _parse_decimal(rv)
            if d is None:
                all_numeric = False
                break
            vals.append(d)
        if not all_numeric or not vals:
            continue
        if len(vals) >= 2:
            comp_ms = compute_from_source(p, "mean_sd", col, row_filter)
            rows_out.append(
                {
                    "claim_id": _next_id("MEAN"),
                    "source_file": rel_label,
                    "op": "mean_sd",
                    "column": col,
                    "filter": row_filter,
                    "denominator_filter": "",
                    "source_unit": "",
                    "reported_value": f"{comp_ms['mean']:.4g} +/- {comp_ms['sd']:.3g}",
                    "reported_unit": "",
                    "rounding_mode": "standard",
                    "manuscript_anchor": "",
                    "manuscript_pattern": "",
                    "notes": f"Sample mean +/- SD (ddof=1, n={len(vals)}) for '{col}'",
                }
            )
            comp_rng = compute_from_source(p, "range", col, row_filter)
            rows_out.append(
                {
                    "claim_id": _next_id("RNG"),
                    "source_file": rel_label,
                    "op": "range",
                    "column": col,
                    "filter": row_filter,
                    "denominator_filter": "",
                    "source_unit": "",
                    "reported_value": f"{comp_rng['low']:.4g}--{comp_rng['high']:.4g}",
                    "reported_unit": "",
                    "rounding_mode": "standard",
                    "manuscript_anchor": "",
                    "manuscript_pattern": "",
                    "notes": f"Min-max range (n={len(vals)}) for '{col}'",
                }
            )

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=DATA_CLAIMS_HEADERS)
    w.writeheader()
    w.writerows(rows_out)
    return buf.getvalue(), rows_out


# --- Typed numeric extraction on explicitly bound manuscript spans ---

def normalize_span_for_numbers(text: str) -> str:
    """Normalize LaTeX/Markdown numeric expressions into plain Unicode form."""
    s = text.replace("\u2212", "-")
    s = re.sub(
        r"\\(?:SI|qty)\{([^{}]+)\}\{([^{}]+)\}",
        lambda m: f"{m.group(1)} {normalize_unit_key(m.group(2))}",
        s,
    )
    s = re.sub(r"\\num\{([^{}]+)\}", r"\1", s)
    s = re.sub(r"(-?\d+(?:\.\d+)?)\s*(?:\\times|×)\s*10\^\{?(-?\d+)\}?", r"\1e\2", s)
    s = s.replace(r"\pm", "±").replace("+/-", "±")
    s = s.replace(r"\%", "%")
    s = s.replace(r"\,", " ").replace(r"\;", " ").replace("~", " ")
    s = re.sub(r"\\(?:text|mathrm|mathbf|mathit|operatorname)\{([^{}]*)\}", r"\1", s)
    s = s.replace("$", " ").replace(r"\(", " ").replace(r"\)", " ")
    s = re.sub(r"\^\s*\{?\s*\\circ\s*\}?\s*C\b", "°C", s)
    s = re.sub(r"--", "–", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


_UNIT_PAT = (
    r"(?:percentage\s+points|pp|%|percent|ppm|ppb|°C|℃|degC|K|"
    r"ns|us|µs|μs|ms|sec|min|hr|s|h|"
    r"nm|um|µm|μm|mm|cm|km|m|"
    r"ug|µg|μg|mg|kg|g|"
    r"uV|µV|μV|mV|kV|V|"
    r"nA|uA|µA|μA|mA|A|"
    r"uW|µW|μW|mW|kW|W|"
    r"GHz|MHz|kHz|Hz|"
    r"GPa|MPa|kPa|Pa|mbar|bar|"
    r"uL|µL|μL|mL|L|"
    r"nM|uM|µM|μM|mM|M)"
)
_NUM_PAT = r"(?<![A-Za-z0-9_.])(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"

_SAMPLE_SIZE_PATTERNS = [
    re.compile(r"(?<![A-Za-z0-9_])[nN]\s*=\s*([+-]?\d+)(?![A-Za-z0-9_]|\.\d)"),
    re.compile(r"(?:样本量|样本数|样品数)\s*(?:为|是|:|：|=)?\s*([+-]?\d+)(?!\.\d)"),
    re.compile(
        r"(?:共|总计|合计|纳入|包含|采集)\s*(?:包含|纳入|有|采集|制备|测试|收集|得|为)?\s*([+-]?\d+)(?!\.\d)\s*"
        r"(?:个|组|例|名|次|件|批|份|台|支)?\s*(?:合成|有效|独立|对照|实验|测试)?(?:样本|样品|试样|受试者|实验|测试|数据点)"
    ),
    re.compile(r"(?:共|总计|合计|纳入|包含|采集)\s*([+-]?\d+)(?!\.\d)\s*(?:例|名)"),
    re.compile(
        r"(?<![A-Za-z0-9_.+\-])([+-]?\d+)(?!\.\d)\s+(?:synthetic\s+|independent\s+|valid\s+|total\s+)?"
        r"(?:samples?|patients?|trials?|subjects?|participants?|specimens?|replicates?|devices?|measurements?|runs?|observations?)\b",
        re.IGNORECASE,
    ),
]

_MEAN_SD_RE = re.compile(
    rf"{_NUM_PAT}\s*±\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?:\s*({_UNIT_PAT})(?![A-Za-z]))?"
)
_RANGE_RE = re.compile(
    rf"(?:from\s+|between\s+|\[|范围(?:为|是)?\s*)?{_NUM_PAT}\s*(?:to|and|–|—|至|到|,)\s*"
    rf"(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?:\])?(?:\s*({_UNIT_PAT})(?![A-Za-z]))?",
    re.IGNORECASE,
)
_MEDIAN_IQR_RE = re.compile(
    rf"{_NUM_PAT}\s*(?:\[\s*|\(\s*(?:IQR\s*[:=]?\s*)?)(-?\d+(?:\.\d+)?)\s*(?:–|—|,|to|-)\s*"
    rf"(-?\d+(?:\.\d+)?)\s*[\]\)](?:\s*({_UNIT_PAT})(?![A-Za-z]))?",
    re.IGNORECASE,
)
_PCT_FRAC_RE = re.compile(
    r"(?<![A-Za-z0-9_.+\-])([+-]?\d+)\s*/\s*([+-]?\d+)\s*(?:\(\s*|\s*[,，=]\s*)([+-]?\d+(?:\.\d+)?)\s*(%|percent)(?![A-Za-z])",
    re.IGNORECASE,
)
_PCT_THEN_FRAC_RE = re.compile(
    r"(?<![A-Za-z0-9_.+\-])([+-]?\d+(?:\.\d+)?)\s*(%|percent)\s*(?:\(\s*|\s*[,，=]\s*)([+-]?\d+)\s*/\s*([+-]?\d+)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_PCT_ONLY_RE = re.compile(r"(?<![A-Za-z0-9_.+\-])([+-]?\d+(?:\.\d+)?)\s*(%|percent)(?![A-Za-z])", re.IGNORECASE)
_SCALAR_WITH_UNIT_RE = re.compile(rf"{_NUM_PAT}\s*({_UNIT_PAT})(?![A-Za-z])")
_FIG_TAB_EQ_RE = re.compile(
    r"\b(?:Fig(?:ure)?|Table|Tab|Eq(?:uation)?|Section|Sec|Chapter|Step|Layer)\s*\.?\s*\(?\s*\d+",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_INLINE_TAG_RE = re.compile(r"(?:%|<!--)\s*(?:pr|paperrigor):claim\s*=\s*([A-Za-z0-9_.\-,\s]+?)(?:-->|$)")
_STRIP_MD_TAG_RE = re.compile(r"<!--\s*(?:pr|paperrigor):claim\s*=.*?-->")
_STRIP_TEX_TAG_RE = re.compile(r"%\s*(?:pr|paperrigor):claim\s*=.*$")


def _line_claim_tags(raw_line: str) -> list[str]:
    tags: list[str] = []
    for m in _INLINE_TAG_RE.finditer(raw_line):
        for tok in re.split(r"[,\s]+", m.group(1).strip()):
            if tok:
                tags.append(tok)
    return tags


def _extract_inline_tag_segments(raw_line: str, claim_id: str, fmt: str) -> list[str]:
    """Return local text segment(s) bound to inline tag(s) for claim_id on raw_line.

    For end-of-line LaTeX `% pr:claim=...` tags this returns the stripped line before the tag.
    For mid-paragraph Markdown `<!-- pr:claim=... -->` tags this isolates the text since the
    previous tag (and the final sentence containing digits if multiple sentences precede the tag),
    preventing unrelated numbers later in the same paragraph from causing spurious ambiguity.
    """
    matches = list(_INLINE_TAG_RE.finditer(raw_line))
    if not matches:
        return []
    segments: list[str] = []
    for idx, m in enumerate(matches):
        toks = [t for t in re.split(r"[,\s]+", m.group(1).strip()) if t]
        if claim_id not in toks:
            continue
        is_md_comment = m.group(0).lstrip().startswith("<!--")
        prev_end = matches[idx - 1].end() if idx > 0 else 0
        raw_before = raw_line[prev_end : m.start()]
        cleaned_before = _STRIP_MD_TAG_RE.sub("", _STRIP_TEX_TAG_RE.sub("", raw_before)).strip()
        if not cleaned_before:
            # Tag placed at start of line or right after another tag: check text up to next tag
            next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_line)
            raw_after = raw_line[m.end() : next_start]
            cleaned_before = _STRIP_MD_TAG_RE.sub("", _STRIP_TEX_TAG_RE.sub("", raw_after)).strip()
        if is_md_comment and cleaned_before:
            # Split into sentences only on sentence-ending punctuation followed by whitespace (not decimals like 12.4)
            sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", cleaned_before) if s.strip()]
            if len(sentences) > 1:
                for sent in reversed(sentences):
                    if re.search(r"\d", sent):
                        cleaned_before = sent
                        break
        segments.append(cleaned_before)
    return segments


def _extract_clause_around_anchor(line: str, anchor: str) -> str:
    if not anchor or anchor not in line:
        return line
    clauses = re.split(r"(?<=[;；])|,\s*|\s+(?:whereas|while|and|across)\s+|，", line)
    for cl in clauses:
        if anchor in cl:
            return cl.strip()
    return line


def extract_typed_from_span(
    raw_span: str,
    op: str,
    expected_unit: str = "",
    custom_pattern: str = "",
) -> tuple[str, list[dict[str, Any]]]:
    """Extract typed numeric candidate(s) from a bound span. Returns ('ok'|'none'|'ambiguous', cands)."""
    span = normalize_span_for_numbers(raw_span)
    clean_span = _FIG_TAB_EQ_RE.sub(" ", span)
    op_low = op.strip().lower()

    if custom_pattern:
        try:
            pat = re.compile(custom_pattern)
        except re.error as exc:
            raise ValueError(f"Invalid manuscript_pattern regex {custom_pattern!r}: {exc}") from exc
        ms = list(pat.finditer(clean_span))
        if not ms:
            return "none", []
        cands: list[dict[str, Any]] = []
        gidx = pat.groupindex

        def _clean_custom_num(raw_val: Optional[str]) -> Optional[str]:
            if raw_val is None:
                return None
            cand = raw_val.strip()
            if cand.endswith(".") and not cand.endswith(".."):
                cand = cand[:-1]
            return cand if _parse_decimal(cand) is not None else None

        for m in ms:
            groups = [g for g in m.groups() if g is not None]
            matched_text = m.group(1) if (pat.groups == 1 and m.group(1) is not None) else m.group(0)

            if op_low == "mean_sd":
                nm_mean = _clean_custom_num(m.group("mean")) if "mean" in gidx else None
                nm_sd = _clean_custom_num(m.group("sd")) if "sd" in gidx else None
                pos0 = _clean_custom_num(groups[0]) if len(groups) >= 2 else None
                pos1 = _clean_custom_num(groups[1]) if len(groups) >= 2 else None
                if nm_mean is not None and nm_sd is not None:
                    unit = (m.group("unit") if "unit" in gidx and m.group("unit") else expected_unit) or ""
                    cands.append({"type": "mean_sd", "mean": nm_mean, "sd": nm_sd, "unit": unit})
                elif pos0 is not None and pos1 is not None:
                    unit = (groups[2] if len(groups) >= 3 and groups[2] else expected_unit) or ""
                    cands.append({"type": "mean_sd", "mean": pos0, "sd": pos1, "unit": unit})
                else:
                    sub_hits = list(_MEAN_SD_RE.finditer(matched_text))
                    if sub_hits:
                        for sm in sub_hits:
                            cands.append(
                                {
                                    "type": "mean_sd",
                                    "mean": sm.group(1),
                                    "sd": sm.group(2),
                                    "unit": sm.group(3) or expected_unit or "",
                                }
                            )
                    else:
                        raise ValueError(
                            f"manuscript_pattern {custom_pattern!r} for op='mean_sd' matched {m.group(0)!r} "
                            f"without capturing both mean and SD; provide two numeric capture groups, named groups "
                            f"(?P<mean>...) and (?P<sd>...), a match containing '<mean> ± <sd>', or use op='mean'."
                        )
            elif op_low == "range":
                nm_lo = _clean_custom_num(m.group("low")) if "low" in gidx else None
                nm_hi = _clean_custom_num(m.group("high")) if "high" in gidx else None
                pos0 = _clean_custom_num(groups[0]) if len(groups) >= 2 else None
                pos1 = _clean_custom_num(groups[1]) if len(groups) >= 2 else None
                if nm_lo is not None and nm_hi is not None:
                    unit = (m.group("unit") if "unit" in gidx and m.group("unit") else expected_unit) or ""
                    cands.append({"type": "range", "low": nm_lo, "high": nm_hi, "unit": unit})
                elif pos0 is not None and pos1 is not None:
                    unit = (groups[2] if len(groups) >= 3 and groups[2] else expected_unit) or ""
                    cands.append({"type": "range", "low": pos0, "high": pos1, "unit": unit})
                else:
                    sub_hits = list(_RANGE_RE.finditer(matched_text))
                    if sub_hits:
                        for sm in sub_hits:
                            cands.append(
                                {
                                    "type": "range",
                                    "low": sm.group(1),
                                    "high": sm.group(2),
                                    "unit": sm.group(3) or expected_unit or "",
                                }
                            )
                    else:
                        raise ValueError(
                            f"manuscript_pattern {custom_pattern!r} for op='range' matched {m.group(0)!r} "
                            f"without capturing both low and high bounds; provide two numeric capture groups, named "
                            f"groups (?P<low>...) and (?P<high>...), or a match containing '<low>–<high>'."
                        )
            elif op_low == "median_iqr":
                nm_med = _clean_custom_num(m.group("median")) if "median" in gidx else None
                nm_q1 = _clean_custom_num(m.group("q1")) if "q1" in gidx else None
                nm_q3 = _clean_custom_num(m.group("q3")) if "q3" in gidx else None
                pos0 = _clean_custom_num(groups[0]) if len(groups) >= 3 else None
                pos1 = _clean_custom_num(groups[1]) if len(groups) >= 3 else None
                pos2 = _clean_custom_num(groups[2]) if len(groups) >= 3 else None
                if nm_med is not None and nm_q1 is not None and nm_q3 is not None:
                    unit = (m.group("unit") if "unit" in gidx and m.group("unit") else expected_unit) or ""
                    cands.append(
                        {
                            "type": "median_iqr",
                            "median": nm_med,
                            "q1": nm_q1,
                            "q3": nm_q3,
                            "unit": unit,
                        }
                    )
                elif pos0 is not None and pos1 is not None and pos2 is not None:
                    unit = (groups[3] if len(groups) >= 4 and groups[3] else expected_unit) or ""
                    cands.append(
                        {
                            "type": "median_iqr",
                            "median": pos0,
                            "q1": pos1,
                            "q3": pos2,
                            "unit": unit,
                        }
                    )
                else:
                    sub_hits = list(_MEDIAN_IQR_RE.finditer(matched_text))
                    if sub_hits:
                        for sm in sub_hits:
                            cands.append(
                                {
                                    "type": "median_iqr",
                                    "median": sm.group(1),
                                    "q1": sm.group(2),
                                    "q3": sm.group(3),
                                    "unit": sm.group(4) or expected_unit or "",
                                }
                            )
                    else:
                        raise ValueError(
                            f"manuscript_pattern {custom_pattern!r} for op='median_iqr' matched {m.group(0)!r} "
                            f"without capturing median, Q1, and Q3; provide three numeric capture groups, named "
                            f"groups (?P<median>...)/(?P<q1>...)/(?P<q3>...), or a match containing '<median> [<q1>–<q3>]'."
                        )
            elif op_low == "pct":
                if "pct" in gidx and m.group("pct") is not None:
                    nm_pct = _clean_custom_num(m.group("pct").rstrip("%"))
                    if nm_pct is None:
                        raise ValueError(
                            f"manuscript_pattern {custom_pattern!r} for op='pct' captured non-numeric "
                            f"pct group {m.group('pct')!r}."
                        )
                    unit = (m.group("unit") if "unit" in gidx and m.group("unit") else expected_unit) or "%"
                    nm_num = _clean_custom_num(m.group("numerator")) if "numerator" in gidx else None
                    nm_den = _clean_custom_num(m.group("denominator")) if "denominator" in gidx else None
                    if nm_num is not None and nm_den is not None:
                        cands.append(
                            {
                                "type": "pct_frac",
                                "numerator": nm_num,
                                "denominator": nm_den,
                                "pct": nm_pct,
                                "unit": unit,
                            }
                        )
                    else:
                        cands.append({"type": "pct", "pct": nm_pct, "unit": unit})
                else:
                    sub_f1 = list(_PCT_FRAC_RE.finditer(matched_text))
                    sub_f2 = list(_PCT_THEN_FRAC_RE.finditer(matched_text))
                    if sub_f1 or sub_f2:
                        for sm in sub_f1:
                            cands.append(
                                {
                                    "type": "pct_frac",
                                    "numerator": sm.group(1),
                                    "denominator": sm.group(2),
                                    "pct": sm.group(3),
                                    "unit": "%",
                                }
                            )
                        for sm in sub_f2:
                            cands.append(
                                {
                                    "type": "pct_frac",
                                    "numerator": sm.group(3),
                                    "denominator": sm.group(4),
                                    "pct": sm.group(1),
                                    "unit": "%",
                                }
                            )
                    else:
                        val = groups[0] if groups else m.group(0)
                        pct_str = _clean_custom_num(val.rstrip("%"))
                        if pct_str is None:
                            raise ValueError(
                                f"manuscript_pattern {custom_pattern!r} for op='pct' matched {m.group(0)!r} "
                                f"without capturing a numeric percentage; capture a numeric percentage group "
                                f"(or '<num>/<denom> (<pct>%)')."
                            )
                        unit = (groups[1] if len(groups) >= 2 else expected_unit) or "%"
                        cands.append({"type": "pct", "pct": pct_str, "unit": unit})
            elif op_low in ("count", "n", "nunique"):
                raw_val = (
                    m.group("value")
                    if ("value" in gidx and m.group("value") is not None)
                    else (groups[0] if groups else m.group(0))
                )
                val = _clean_custom_num(raw_val) or raw_val
                cands.append({"type": "count", "value": val, "unit": ""})
            else:
                raw_val = (
                    m.group("value")
                    if ("value" in gidx and m.group("value") is not None)
                    else (groups[0] if groups else m.group(0))
                )
                val = _clean_custom_num(raw_val) or raw_val
                unit = (
                    m.group("unit")
                    if ("unit" in gidx and m.group("unit") is not None)
                    else (groups[1] if len(groups) >= 2 else expected_unit)
                )
                cands.append({"type": "scalar", "value": val, "unit": unit or ""})
        return ("ok" if len(cands) == 1 else "ambiguous"), cands

    if op_low in ("count", "n", "nunique"):
        explicit_n = [m.group(1) for m in _SAMPLE_SIZE_PATTERNS[0].finditer(clean_span)]
        if len(explicit_n) == 1:
            return "ok", [{"type": "count", "value": explicit_n[0], "unit": ""}]
        found: list[tuple[int, str]] = []
        seen_spans: set[tuple[int, int]] = set()
        for pat in _SAMPLE_SIZE_PATTERNS:
            for m in pat.finditer(clean_span):
                gspan = m.span(1)
                if gspan not in seen_spans:
                    seen_spans.add(gspan)
                    found.append((gspan[0], m.group(1)))
        found.sort()
        cands = [{"type": "count", "value": v, "unit": ""} for _, v in found]
        if not cands:
            return "none", []
        return ("ok" if len(cands) == 1 else "ambiguous"), cands

    if op_low == "mean_sd":
        cands = [
            {"type": "mean_sd", "mean": m.group(1), "sd": m.group(2), "unit": m.group(3) or ""}
            for m in _MEAN_SD_RE.finditer(clean_span)
        ]
        if not cands:
            return "none", []
        return ("ok" if len(cands) == 1 else "ambiguous"), cands

    if op_low == "range":
        cands = []
        for m in _RANGE_RE.finditer(clean_span):
            if re.fullmatch(r"(?:19|20)\d{2}", m.group(1)) and re.fullmatch(r"(?:19|20)\d{2}", m.group(2)):
                continue
            cands.append({"type": "range", "low": m.group(1), "high": m.group(2), "unit": m.group(3) or ""})
        if not cands:
            return "none", []
        return ("ok" if len(cands) == 1 else "ambiguous"), cands

    if op_low == "median_iqr":
        cands = [
            {
                "type": "median_iqr",
                "median": m.group(1),
                "q1": m.group(2),
                "q3": m.group(3),
                "unit": m.group(4) or "",
            }
            for m in _MEDIAN_IQR_RE.finditer(clean_span)
        ]
        if not cands:
            return "none", []
        return ("ok" if len(cands) == 1 else "ambiguous"), cands

    if op_low == "pct":
        frac_cands = [
            {
                "type": "pct_frac",
                "numerator": m.group(1),
                "denominator": m.group(2),
                "pct": m.group(3),
                "unit": "%",
            }
            for m in _PCT_FRAC_RE.finditer(clean_span)
        ]
        frac_cands.extend(
            {
                "type": "pct_frac",
                "numerator": m.group(3),
                "denominator": m.group(4),
                "pct": m.group(1),
                "unit": "%",
            }
            for m in _PCT_THEN_FRAC_RE.finditer(clean_span)
        )
        if frac_cands:
            return ("ok" if len(frac_cands) == 1 else "ambiguous"), frac_cands
        pct_cands = [{"type": "pct", "pct": m.group(1), "unit": "%"} for m in _PCT_ONLY_RE.finditer(clean_span)]
        if pct_cands:
            return ("ok" if len(pct_cands) == 1 else "ambiguous"), pct_cands
        return "none", []

    unit_cands = [
        {"type": "scalar", "value": m.group(1), "unit": m.group(2)}
        for m in _SCALAR_WITH_UNIT_RE.finditer(clean_span)
    ]
    if expected_unit:
        exp_key = normalize_unit_key(expected_unit)
        exp_fam = UNIT_TABLE.get(exp_key, (None,))[0]
        if len(unit_cands) == 1:
            return "ok", unit_cands
        if len(unit_cands) > 1:
            fam_hits = [c for c in unit_cands if UNIT_TABLE.get(normalize_unit_key(c["unit"]), (None,))[0] == exp_fam]
            if len(fam_hits) == 1:
                return "ok", fam_hits
            return "ambiguous", unit_cands
    elif len(unit_cands) == 1:
        return "ok", unit_cands
    elif len(unit_cands) > 1:
        return "ambiguous", unit_cands

    no_n = re.sub(r"(?<![A-Za-z0-9_])[nN]\s*=\s*[+-]?\d+(?!\.\d)", " ", clean_span)
    no_yr = _YEAR_RE.sub(" ", no_n)
    bare = [{"type": "scalar", "value": m.group(1), "unit": ""} for m in re.finditer(_NUM_PAT, no_yr)]
    if not bare:
        return "none", []
    return ("ok" if len(bare) == 1 else "ambiguous"), bare


def _format_computed_summary(comp: dict[str, Any]) -> str:
    kind = comp["kind"]
    if kind == "count":
        return str(comp["value"])
    if kind == "pct":
        return f"{comp['numerator']}/{comp['denominator']} ({comp['value']:.4g}%)"
    if kind == "mean_sd":
        return f"{comp['mean']:.5g} ± {comp['sd']:.4g} (n={comp['n']})"
    if kind == "range":
        return f"{comp['low']:.5g}–{comp['high']:.5g} (n={comp['n']})"
    if kind == "median_iqr":
        return f"{comp['median']:.5g} [{comp['q1']:.5g}, {comp['q3']:.5g}] (n={comp['n']})"
    return f"{comp['value']:.6g}"


def audit_data_claims(
    rows: list[DataClaimRow],
    *,
    base_dir: Path | None = None,
    manuscript: ParsedManuscript | None = None,
    target_name: str = "<data_claims.csv>",
    disabled_rules: set[str] | list[str] | None = None,
) -> AuditReport:
    """Audit explicitly bound quantitative claims against local CSV/TSV/JSON data and optional manuscript."""
    findings: list[Finding] = []
    disabled = set(disabled_rules or ())
    seen_ids: set[str] = set()
    base_resolved = base_dir.resolve() if base_dir is not None else Path.cwd().resolve()

    verification_records: list[dict[str, Any]] = []
    passed_checks = 0
    failed_checks = 0
    abstained_checks = 0

    for row in rows:
        # DAT-001: claim_id, op, and workspace-confined source_file validation
        if not row.claim_id:
            findings.append(
                Finding(
                    rule_id="DAT-001",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message="Data claim row is missing a 'claim_id'.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Assign a unique claim_id such as CLM-N01.",
                )
            )
            failed_checks += 1
            continue
        if row.claim_id in seen_ids:
            findings.append(
                Finding(
                    rule_id="DAT-001",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message=f"Duplicate claim_id '{row.claim_id}' in data claims manifest.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Give every quantitative claim row a unique claim_id.",
                )
            )
            failed_checks += 1
            continue
        seen_ids.add(row.claim_id)

        if row.op not in VALID_DATA_OPS:
            findings.append(
                Finding(
                    rule_id="DAT-001",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message=f"Claim {row.claim_id} has unsupported op '{row.op}'.",
                    file=target_name,
                    line=row.line_no,
                    suggestion=f"Use one of: {', '.join(sorted(VALID_DATA_OPS))}.",
                )
            )
            failed_checks += 1
            continue

        rel_raw = row.source_file.strip()
        rel_norm = rel_raw.replace("\\", "/")
        rel_path = Path(rel_norm) if rel_norm else None
        if (
            not rel_norm
            or rel_path is None
            or rel_norm.startswith("/")
            or rel_path.is_absolute()
            or bool(re.match(r"^[A-Za-z]:", rel_raw))
            or ".." in rel_path.parts
            or "\x00" in rel_raw
        ):
            findings.append(
                Finding(
                    rule_id="DAT-001",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message=f"Claim {row.claim_id} uses an invalid or out-of-workspace source_file '{rel_raw}'.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Use a relative path inside the project workspace directory (no leading '/' or '..').",
                )
            )
            failed_checks += 1
            continue

        try:
            src_path = (base_resolved / rel_path).resolve()
            is_inside = src_path.is_relative_to(base_resolved)
            is_file = src_path.is_file() if is_inside else False
        except (OSError, RuntimeError, ValueError) as exc:
            findings.append(
                Finding(
                    rule_id="DAT-001",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message=f"Claim {row.claim_id} source_file '{rel_raw}' could not be resolved ({exc}).",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Fix the relative path to a valid CSV, TSV, or JSON file inside the workspace.",
                )
            )
            failed_checks += 1
            continue

        if not is_inside or not is_file:
            findings.append(
                Finding(
                    rule_id="DAT-001",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message=f"Claim {row.claim_id} source_file '{rel_raw}' was not found inside the workspace.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Verify the relative source_file path (pointing to a CSV/TSV/JSON file inside the workspace).",
                )
            )
            failed_checks += 1
            continue

        # Validate rounding mode syntax early
        try:
            parse_rounding_spec(row.rounding_mode)
        except ValueError as exc:
            findings.append(
                Finding(
                    rule_id="DAT-002",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message=f"Claim {row.claim_id} has invalid rounding_mode '{row.rounding_mode}': {exc}",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Use standard, half_up, half_even, truncate, exact, abs:<tol>, or rel:<tol>.",
                )
            )
            failed_checks += 1
            continue

        # DAT-002: deterministic source computation
        try:
            comp = compute_from_source(
                src_path,
                row.op,
                row.column,
                row.row_filter,
                row.denominator_filter,
            )
        except Exception as exc:
            findings.append(
                Finding(
                    rule_id="DAT-002",
                    severity=Severity.P0,
                    category="Quantitative Source Verification",
                    message=f"Claim {row.claim_id} failed to compute '{row.op}' on '{rel_raw}': {exc}",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Check column name, filter syntax, and numeric formatting in the source table.",
                )
            )
            failed_checks += 1
            continue

        computed_label = _format_computed_summary(comp)

        def _compare_and_record(
            cand: dict[str, Any],
            loc_file: str,
            loc_line: int,
            excerpt: str,
            binding_kind: str,
        ) -> None:
            nonlocal passed_checks, failed_checks
            kind = comp["kind"]
            dst_unit = cand.get("unit") or row.reported_unit or row.source_unit
            src_unit = row.source_unit

            def _emit_unit_err(err_msg: str) -> None:
                nonlocal failed_checks
                failed_checks += 1
                findings.append(
                    Finding(
                        rule_id="DAT-003",
                        severity=Severity.P0,
                        category="Quantitative Source Verification",
                        message=f"Claim {row.claim_id} ({binding_kind}): {err_msg}",
                        file=loc_file,
                        line=loc_line,
                        excerpt=excerpt[:120],
                        suggestion="Align source_unit and reported unit family (and keep absolute 'pp' distinct from relative '%').",
                    )
                )
                verification_records.append(
                    {
                        "claim_id": row.claim_id,
                        "binding": binding_kind,
                        "file": loc_file,
                        "line": loc_line,
                        "status": "UNIT_MISMATCH",
                        "computed": computed_label,
                        "detail": err_msg,
                    }
                )

            def _emit_val_err(msg: str, suggestion: str) -> None:
                nonlocal failed_checks
                failed_checks += 1
                findings.append(
                    Finding(
                        rule_id="DAT-004",
                        severity=Severity.P0,
                        category="Quantitative Source Verification",
                        message=f"Claim {row.claim_id} ({binding_kind}): {msg}",
                        file=loc_file,
                        line=loc_line,
                        excerpt=excerpt[:120],
                        suggestion=suggestion,
                    )
                )
                verification_records.append(
                    {
                        "claim_id": row.claim_id,
                        "binding": binding_kind,
                        "file": loc_file,
                        "line": loc_line,
                        "status": "MISMATCH",
                        "computed": computed_label,
                        "detail": msg,
                    }
                )

            def _emit_pass(detail: str) -> None:
                nonlocal passed_checks
                passed_checks += 1
                verification_records.append(
                    {
                        "claim_id": row.claim_id,
                        "binding": binding_kind,
                        "file": loc_file,
                        "line": loc_line,
                        "status": "PASS",
                        "computed": computed_label,
                        "detail": detail,
                    }
                )

            if kind == "count":
                ok, info = check_rounding_match(comp["value"], cand["value"], is_integer_exact=True)
                if ok:
                    _emit_pass(f"count={cand['value']} verified ({info})")
                else:
                    _emit_val_err(
                        f"reported count n={cand['value']} mismatches source computed n={comp['value']} from '{rel_raw}'.",
                        f"Update the reported count to {comp['value']} or verify row filter '{row.row_filter or '<none>'}'.",
                    )
                return

            if kind == "pct":
                if normalize_unit_key(dst_unit) == "pp":
                    _emit_unit_err("Reported unit is 'pp' (percentage points) for a relative percentage ('pct') claim.")
                    return
                if "pct" not in cand:
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Claim {row.claim_id} ({binding_kind}): extracted candidate is missing 'pct' for op='{row.op}'.",
                            file=loc_file,
                            line=loc_line,
                            excerpt=excerpt[:120],
                            suggestion="Adjust manuscript_pattern to capture the percentage value or omit manuscript_pattern.",
                        )
                    )
                    failed_checks += 1
                    return
                errs: list[str] = []
                if cand["type"] == "pct_frac":
                    num_d = _parse_decimal(str(cand.get("numerator", "")))
                    den_d = _parse_decimal(str(cand.get("denominator", "")))
                    if num_d is None or num_d != comp["numerator"]:
                        errs.append(f"numerator {cand.get('numerator')} != {comp['numerator']}")
                    if den_d is None or den_d != comp["denominator"]:
                        errs.append(f"denominator {cand.get('denominator')} != {comp['denominator']}")
                ok_p, info_p = check_rounding_match(comp["value"], cand["pct"], rounding_mode=row.rounding_mode)
                if not ok_p:
                    errs.append(f"reported {cand['pct']}% != {comp['value']:.4g}% ({info_p})")
                if errs:
                    _emit_val_err(
                        f"percentage mismatch against '{rel_raw}': {'; '.join(errs)}.",
                        f"Source computes {comp['numerator']}/{comp['denominator']} = {comp['value']:.4g}%.",
                    )
                else:
                    _emit_pass(f"pct={cand['pct']}% verified ({comp['numerator']}/{comp['denominator']})")
                return

            if kind == "mean_sd":
                if "mean" not in cand or "sd" not in cand:
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Claim {row.claim_id} ({binding_kind}): extracted candidate is missing mean/sd fields for op='mean_sd'.",
                            file=loc_file,
                            line=loc_line,
                            excerpt=excerpt[:120],
                            suggestion="Capture both mean and SD in manuscript_pattern or use op='mean'.",
                        )
                    )
                    failed_checks += 1
                    return
                conv_m, err_m = convert_unit(comp["mean"], src_unit, dst_unit, is_difference=False)
                conv_s, err_s = convert_unit(comp["sd"], src_unit, dst_unit, is_difference=True)
                if err_m or err_s:
                    _emit_unit_err(err_m or err_s or "Unit error.")
                    return
                assert conv_m is not None and conv_s is not None
                ok_m, info_m = check_rounding_match(conv_m, cand["mean"], rounding_mode=row.rounding_mode)
                ok_s, info_s = check_rounding_match(
                    conv_s, cand["sd"], rounding_mode=row.rounding_mode, allow_float_eps=True
                )
                if ok_m and ok_s:
                    _emit_pass(f"mean±sd={cand['mean']}±{cand['sd']} {dst_unit} verified".strip())
                    return
                hint = ""
                if ok_m and not ok_s:
                    conv_sp, _ = convert_unit(comp["sd_pop"], src_unit, dst_unit, is_difference=True)
                    if conv_sp is not None:
                        ok_sp, _ = check_rounding_match(
                            conv_sp, cand["sd"], rounding_mode=row.rounding_mode, allow_float_eps=True
                        )
                        if ok_sp:
                            hint = (
                                f" Note: reported SD matches population SD ddof=0 ({conv_sp:.4g}), "
                                f"whereas sample SD ddof=1 is {conv_s:.4g}."
                            )
                _emit_val_err(
                    f"reported {cand['mean']} ± {cand['sd']} {dst_unit} mismatches source '{rel_raw}' ({info_m}; {info_s}).{hint}",
                    f"Source computes {conv_m:.5g} ± {conv_s:.4g} {dst_unit} (ddof=1, n={comp['n']}).",
                )
                return

            if kind == "range":
                if "low" not in cand or "high" not in cand:
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Claim {row.claim_id} ({binding_kind}): extracted candidate is missing low/high fields for op='range'.",
                            file=loc_file,
                            line=loc_line,
                            excerpt=excerpt[:120],
                            suggestion="Capture both low and high bounds in manuscript_pattern.",
                        )
                    )
                    failed_checks += 1
                    return
                conv_lo, err_lo = convert_unit(comp["low"], src_unit, dst_unit, is_difference=False)
                conv_hi, err_hi = convert_unit(comp["high"], src_unit, dst_unit, is_difference=False)
                if err_lo or err_hi:
                    _emit_unit_err(err_lo or err_hi or "Unit error.")
                    return
                assert conv_lo is not None and conv_hi is not None
                ok_lo, info_lo = check_rounding_match(conv_lo, cand["low"], rounding_mode=row.rounding_mode)
                ok_hi, info_hi = check_rounding_match(conv_hi, cand["high"], rounding_mode=row.rounding_mode)
                if ok_lo and ok_hi:
                    _emit_pass(f"range={cand['low']}..{cand['high']} {dst_unit} verified".strip())
                else:
                    _emit_val_err(
                        f"reported range {cand['low']}–{cand['high']} {dst_unit} mismatches source '{rel_raw}' ({info_lo}; {info_hi}).",
                        f"Source computes range {conv_lo:.5g}–{conv_hi:.5g} {dst_unit} (n={comp['n']}).",
                    )
                return

            if kind == "median_iqr":
                if "median" not in cand or "q1" not in cand or "q3" not in cand:
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Claim {row.claim_id} ({binding_kind}): extracted candidate is missing median/q1/q3 fields for op='median_iqr'.",
                            file=loc_file,
                            line=loc_line,
                            excerpt=excerpt[:120],
                            suggestion="Capture median, Q1, and Q3 in manuscript_pattern.",
                        )
                    )
                    failed_checks += 1
                    return
                conv_med, err1 = convert_unit(comp["median"], src_unit, dst_unit, is_difference=False)
                conv_q1, err2 = convert_unit(comp["q1"], src_unit, dst_unit, is_difference=False)
                conv_q3, err3 = convert_unit(comp["q3"], src_unit, dst_unit, is_difference=False)
                if err1 or err2 or err3:
                    _emit_unit_err(err1 or err2 or err3 or "Unit error.")
                    return
                assert conv_med is not None and conv_q1 is not None and conv_q3 is not None
                ok1, _ = check_rounding_match(conv_med, cand["median"], rounding_mode=row.rounding_mode)
                ok2, _ = check_rounding_match(conv_q1, cand["q1"], rounding_mode=row.rounding_mode)
                ok3, _ = check_rounding_match(conv_q3, cand["q3"], rounding_mode=row.rounding_mode)
                if ok1 and ok2 and ok3:
                    _emit_pass(f"median[Q1,Q3]={cand['median']}[{cand['q1']},{cand['q3']}] verified")
                else:
                    _emit_val_err(
                        f"reported median [Q1, Q3] {cand['median']} [{cand['q1']}, {cand['q3']}] mismatches source '{rel_raw}'.",
                        f"Source computes {conv_med:.5g} [{conv_q1:.5g}, {conv_q3:.5g}] {dst_unit} (n={comp['n']}).",
                    )
                return

            # Scalar
            is_diff = bool(comp.get("is_diff", False))
            conv_v, err_u = convert_unit(comp["value"], src_unit, dst_unit, is_difference=is_diff)
            if err_u:
                _emit_unit_err(err_u)
                return
            assert conv_v is not None
            ok, info = check_rounding_match(
                conv_v,
                cand["value"],
                is_integer_exact=bool(comp.get("is_integer_exact", False)),
                rounding_mode=row.rounding_mode,
                allow_float_eps=bool(comp.get("float_eps", False)),
            )
            if ok:
                _emit_pass(f"value={cand['value']} {dst_unit} verified ({info})".strip())
            else:
                sd_hint = ""
                if row.op == "sd" and "sd_pop" in comp:
                    conv_sp, _ = convert_unit(comp["sd_pop"], src_unit, dst_unit, is_difference=True)
                    if conv_sp is not None:
                        ok_sp, _ = check_rounding_match(
                            conv_sp, cand["value"], rounding_mode=row.rounding_mode, allow_float_eps=True
                        )
                        if ok_sp:
                            sd_hint = (
                                f" Note: reported value matches population SD ddof=0 ({conv_sp:.4g}), "
                                f"whereas sample SD ddof=1 is {conv_v:.4g}."
                            )
                elif row.op == "sd_pop" and "sd_sample" in comp:
                    conv_ss, _ = convert_unit(comp["sd_sample"], src_unit, dst_unit, is_difference=True)
                    if conv_ss is not None:
                        ok_ss, _ = check_rounding_match(
                            conv_ss, cand["value"], rounding_mode=row.rounding_mode, allow_float_eps=True
                        )
                        if ok_ss:
                            sd_hint = (
                                f" Note: reported value matches sample SD ddof=1 ({conv_ss:.4g}), "
                                f"whereas population SD ddof=0 is {conv_v:.4g}."
                            )
                _emit_val_err(
                    f"reported {cand['value']} {dst_unit} mismatches source '{rel_raw}' ({info}).{sd_hint}",
                    f"Source computes {conv_v:.6g} {dst_unit}; check transcription, unit scaling, or rounding.",
                )

        bound_any = False

        # 1. Check manifest reported_value if provided
        if row.reported_value.strip():
            bound_any = True
            rv = row.reported_value.strip()
            if comp["kind"] == "count":
                cand = {"type": "count", "value": rv, "unit": ""}
            elif comp["kind"] == "pct":
                _, cands = extract_typed_from_span(rv if "%" in rv else f"{rv}%", "pct")
                cand = cands[0] if cands else {"type": "pct", "pct": rv.rstrip("%"), "unit": "%"}
            elif comp["kind"] in ("mean_sd", "range", "median_iqr"):
                st, cands = extract_typed_from_span(rv, comp["kind"])
                if st != "ok":
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P1,
                            category="Quantitative Source Verification",
                            message=f"Claim {row.claim_id} reported_value '{rv}' could not be parsed as '{comp['kind']}'.",
                            file=target_name,
                            line=row.line_no,
                            suggestion="Format mean_sd as '4.20 +/- 0.08', range as '4.09--4.31', or median_iqr as '4.20 [4.14-4.26]'.",
                        )
                    )
                    failed_checks += 1
                    cand = None
                else:
                    cand = cands[0]
            else:
                cand = {"type": "scalar", "value": rv, "unit": row.reported_unit}
            if cand is not None:
                _compare_and_record(cand, target_name, row.line_no, f"{row.claim_id}: {rv} {row.reported_unit}".strip(), "manifest")

        # 2. Check manuscript bindings when manuscript is supplied
        if manuscript is not None:
            tagged_lines = [
                sl
                for sl in manuscript.lines
                if not sl.in_code and row.claim_id in _line_claim_tags(sl.raw_text)
            ]
            if tagged_lines:
                bound_any = True
                for sl in tagged_lines:
                    # Extract local segment(s) bound to this claim_id's inline tag(s)
                    segments = _extract_inline_tag_segments(sl.raw_text, row.claim_id, manuscript.format)
                    if not segments:
                        fallback_txt = (
                            sl.text
                            if manuscript.format == "latex"
                            else _STRIP_MD_TAG_RE.sub("", _STRIP_TEX_TAG_RE.sub("", sl.text)).strip()
                        )
                        segments = [fallback_txt]
                    for base_text in segments:
                        span = (
                            _extract_clause_around_anchor(base_text, row.manuscript_anchor)
                            if row.manuscript_anchor and row.manuscript_anchor in base_text
                            else base_text
                        )
                        try:
                            st, cands = extract_typed_from_span(
                                span,
                                row.op,
                                expected_unit=row.reported_unit or row.source_unit,
                                custom_pattern=row.manuscript_pattern,
                            )
                        except ValueError as exc:
                            findings.append(
                                Finding(
                                    rule_id="DAT-002",
                                    severity=Severity.P0,
                                    category="Quantitative Source Verification",
                                    message=f"Claim {row.claim_id} manuscript_pattern error: {exc}",
                                    file=target_name,
                                    line=row.line_no,
                                    suggestion=f"Fix manuscript_pattern so it is a valid regex compatible with op='{row.op}'.",
                                )
                            )
                            failed_checks += 1
                            continue
                        if st == "none":
                            abstained_checks += 1
                            findings.append(
                                Finding(
                                    rule_id="DAT-005",
                                    severity=Severity.P1,
                                    category="Quantitative Source Verification",
                                    message=f"Claim {row.claim_id} is tagged on {sl.file}:{sl.line_no}, but no '{row.op}' value could be extracted.",
                                    file=sl.file,
                                    line=sl.line_no,
                                    excerpt=base_text[:120],
                                    suggestion="Verify the tag sits on the line containing the metric, or add a concise manuscript_pattern.",
                                )
                            )
                        elif st == "ambiguous":
                            abstained_checks += 1
                            findings.append(
                                Finding(
                                    rule_id="DAT-005",
                                    severity=Severity.P2,
                                    category="Quantitative Source Verification",
                                    message=f"Claim {row.claim_id} on {sl.file}:{sl.line_no} found {len(cands)} ambiguous '{row.op}' candidates; abstained instead of guessing.",
                                    file=sl.file,
                                    line=sl.line_no,
                                    excerpt=base_text[:120],
                                    suggestion="Add a short clause-level manuscript_anchor (e.g., 'Cohort A') or manuscript_pattern to disambiguate.",
                                )
                            )
                        else:
                            _compare_and_record(cands[0], sl.file, sl.line_no, base_text, "manuscript_tag")

            elif row.manuscript_anchor.strip():
                bound_any = True
                anchor = row.manuscript_anchor.strip()
                anchor_hits = [sl for sl in manuscript.lines if not sl.in_code and anchor in sl.text]
                if not anchor_hits:
                    abstained_checks += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-005",
                            severity=Severity.P1,
                            category="Quantitative Source Verification",
                            message=f"Claim {row.claim_id} manuscript_anchor '{anchor}' was not found in manuscript.",
                            file=target_name,
                            line=row.line_no,
                            suggestion="Update manuscript_anchor after editing prose, or tag the target line with '% pr:claim=ID' / '<!-- pr:claim=ID -->'.",
                        )
                    )
                elif len(anchor_hits) > 1:
                    abstained_checks += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-005",
                            severity=Severity.P2,
                            category="Quantitative Source Verification",
                            message=f"Claim {row.claim_id} manuscript_anchor '{anchor}' matched {len(anchor_hits)} lines; abstained instead of guessing.",
                            file=target_name,
                            line=row.line_no,
                            suggestion="Use a more specific phrase or explicit inline tags '% pr:claim=ID' / '<!-- pr:claim=ID -->'.",
                        )
                    )
                else:
                    sl = anchor_hits[0]
                    clause = _extract_clause_around_anchor(sl.text, anchor)
                    try:
                        st, cands = extract_typed_from_span(
                            clause,
                            row.op,
                            expected_unit=row.reported_unit or row.source_unit,
                            custom_pattern=row.manuscript_pattern,
                        )
                    except ValueError as exc:
                        findings.append(
                            Finding(
                                rule_id="DAT-002",
                                severity=Severity.P0,
                                category="Quantitative Source Verification",
                                message=f"Claim {row.claim_id} manuscript_pattern error: {exc}",
                                file=target_name,
                                line=row.line_no,
                                suggestion=f"Fix manuscript_pattern so it is a valid regex compatible with op='{row.op}'.",
                            )
                        )
                        failed_checks += 1
                        continue
                    if st == "none":
                        abstained_checks += 1
                        findings.append(
                            Finding(
                                rule_id="DAT-005",
                                severity=Severity.P1,
                                category="Quantitative Source Verification",
                                message=f"Claim {row.claim_id} anchored clause on {sl.file}:{sl.line_no} contained no extractable '{row.op}' value.",
                                file=sl.file,
                                line=sl.line_no,
                                excerpt=clause[:120],
                                suggestion="Place manuscript_anchor in the same clause as the number or specify manuscript_pattern.",
                            )
                        )
                    elif st == "ambiguous":
                        abstained_checks += 1
                        findings.append(
                            Finding(
                                rule_id="DAT-005",
                                severity=Severity.P2,
                                category="Quantitative Source Verification",
                                message=f"Claim {row.claim_id} anchored clause on {sl.file}:{sl.line_no} had {len(cands)} ambiguous '{row.op}' candidates; abstained.",
                                file=sl.file,
                                line=sl.line_no,
                                excerpt=clause[:120],
                                suggestion="Tighten manuscript_anchor or add manuscript_pattern to isolate one value.",
                            )
                        )
                    else:
                        _compare_and_record(cands[0], sl.file, sl.line_no, clause, "manuscript_anchor")

        if not bound_any:
            findings.append(
                Finding(
                    rule_id="DAT-006",
                    severity=Severity.P1,
                    category="Quantitative Source Verification",
                    message=f"Claim {row.claim_id} has neither reported_value nor any active manuscript tag/anchor; nothing was verified.",
                    file=target_name,
                    line=row.line_no,
                    suggestion="Populate reported_value, set manuscript_anchor, or add '% pr:claim=" + row.claim_id + "' / '<!-- pr:claim=" + row.claim_id + " -->' to the manuscript.",
                )
            )

    executed_rules = [f"DAT-00{i}" for i in range(1, 7) if f"DAT-00{i}" not in disabled]
    if disabled:
        findings = [f for f in findings if f.rule_id not in disabled]

    return AuditReport(
        target=target_name,
        profile="data_claims",
        findings=findings,
        metrics={
            "total_data_claims": len(rows),
            "checks_passed": passed_checks,
            "checks_failed": failed_checks,
            "checks_abstained": abstained_checks,
            "verifications": verification_records,
        },
        executed_rules=executed_rules,
    )


# ---------------------------------------------------------------------------
# L0 Zero-CSV 5-Minute Manual Data Audit Sheet (No CSV required)
# ---------------------------------------------------------------------------

_AUDIT_SHEET_SKIP_SECTIONS = {
    "references",
    "bibliography",
    "acknowledgments",
    "acknowledgements",
    "funding",
    "author contributions",
    "conflict of interest",
    "competing interests",
}

_AUDIT_NOISE_PREFIX_RE = re.compile(
    r"(?:fig(?:ure)?\.?|table|tab\.?|eq(?:uation)?\.?|sec(?:tion)?\.?|chap(?:ter)?\.?|"
    r"algorithm|alg\.?|step|phase|layer|stage|panel|model|version|v|"
    r"图|表|式|公式|第|章|节|步骤|阶段|版本)\s*[\(\[]?\s*$",
    re.IGNORECASE,
)
_AUDIT_ALPHA_PVAL_RE = re.compile(
    r"(?:\balpha\s*=\s*0\.0[15]\b|\bα\s*=\s*0\.0[15]\b)",
    re.IGNORECASE,
)
_AUDIT_YEAR_RE = re.compile(r"^(?:19\d{2}|20\d{2})$")
_AUDIT_CIT_BRACKET_RE = re.compile(r"\[\s*\d+(?:\s*[-–,]\s*\d+)*\s*\]")
_AUDIT_VERSION_RE = re.compile(r"\bv?\d+\.\d+\.\d+\b", re.IGNORECASE)

_AUDIT_MEAN_SD_RE = re.compile(
    r"(?<![A-Za-z0-9_])(-?\d+(?:\.\d+)?)\s*(?:±|\+/-|\\pm)\s*(\d+(?:\.\d+)?)"
    r"(?:\s*(mV/\(m/s\)|m/s|s\^-1|°C|℃|km|nm|µm|μm|um|mm|cm|ms|µs|μs|us|min|kHz|MHz|GHz|Hz|"
    r"mV|µA|μA|uA|mA|mW|kPa|MPa|GPa|Pa|mg|kg|mol|mM|µM|μM|uM|nM|dB|eV|ppm|ppb|%|K|m|s|h|V|A|W|g)(?![A-Za-z0-9_]))?",
    re.IGNORECASE,
)
_AUDIT_MEDIAN_IQR_RE = re.compile(
    r"\b(?:median|中位数)\s*(?:=|:|of|was|is|为)?\s*(-?\d+(?:\.\d+)?)\s*"
    r"(?:\(|\[)\s*(?:IQR\s*[:=]?\s*)?(-?\d+(?:\.\d+)?)\s*(?:[-–—~]|to|,)\s*(-?\d+(?:\.\d+)?)\s*(?:\)|\])",
    re.IGNORECASE,
)
_AUDIT_SAMPLE_N_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:[nN]\s*=\s*(-?\d+)|"
    r"(?:样本量|样本数|共纳入|纳入|共包含|测试了)\s*(?:为|共)?\s*(\d+)\s*(?:个|例|组|份|名|只|次|批|台)?)",
)
_AUDIT_PVAL_RE = re.compile(
    r"(?<![A-Za-z0-9_])p\s*(?:<=|>=|<|>|=|≤|≥)\s*(?:0?\.\d+(?:[eE][-−+]?\d+)?|10\s*\^\s*\{?-?\d+\}?)",
    re.IGNORECASE,
)
_AUDIT_PCT_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?)\s*(?:%|percentage\s+points?\b|pp\b)(?:\s*\(\s*\d+\s*/\s*\d+\s*\))?",
    re.IGNORECASE,
)
_AUDIT_FOLD_RE = re.compile(
    r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)\s*(?:×|-?fold\b|x\s+(?:higher|lower|faster|slower|larger|smaller|improvement|gain|reduction)|倍)",
    re.IGNORECASE,
)
_AUDIT_UNIT_METRIC_RE = re.compile(
    r"(?<![A-Za-z0-9_])(-?\d+(?:\.\d+)?)\s*"
    r"(mV/\(m/s\)|m/s|°C|℃|nm|µm|μm|um|mm|cm|km|ms|µs|μs|us|kHz|MHz|GHz|Hz|mV|µA|μA|uA|mA|mW|kPa|MPa|GPa|Pa|"
    r"mg|kg|mM|µM|μM|uM|nM|dB|eV|ppm|ppb)(?![A-Za-z0-9_])"
)
_AUDIT_RANGE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(-?\d+(?:\.\d+)?)\s*(?:--|–|—|\bto\b)\s*(-?\d+(?:\.\d+)?)\s*"
    r"(m/s|°C|℃|km|nm|µm|μm|um|mm|cm|ms|µs|μs|us|min|kHz|MHz|GHz|Hz|mV|mA|mW|kPa|MPa|GPa|Pa|mg|kg|dB|%|K|m|s|h|V|A|W|g)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)


def _section_for_line(ms: ParsedManuscript, file: str, line_no: int) -> str:
    if ms.abstract_start_line and ms.abstract_lines:
        abs_lines = {(sl.file, sl.line_no) for sl in ms.abstract_lines}
        if (file, line_no) in abs_lines:
            return "Abstract"
    matches = [sec for sec in ms.sections if sec.file == file and sec.start_line <= line_no <= sec.end_line]
    if matches:
        best = max(matches, key=lambda s: (s.level, s.start_line, -(s.end_line - s.start_line)))
        return best.title
    return "Body"


def _is_noise_context(text: str, start: int, end: int, raw_val: str) -> bool:
    prefix = text[max(0, start - 24) : start]
    if _AUDIT_NOISE_PREFIX_RE.search(prefix):
        return True
    if _AUDIT_YEAR_RE.fullmatch(raw_val.strip()):
        return True
    # Inside numeric citation bracket [12] or version string v1.2.3
    for m in _AUDIT_CIT_BRACKET_RE.finditer(text):
        if m.start() <= start and end <= m.end():
            return True
    for m in _AUDIT_VERSION_RE.finditer(text):
        if m.start() <= start and end <= m.end():
            return True
    for m in _AUDIT_ALPHA_PVAL_RE.finditer(text):
        if m.start() <= start and end <= m.end():
            return True
    return False


def build_data_audit_sheet(ms: ParsedManuscript, *, target_name: str = "") -> dict[str, Any]:
    """Extract high-risk quantitative claims into a zero-CSV 5-minute manual audit checklist (L0)."""
    items: list[dict[str, Any]] = []
    by_category: dict[str, int] = {}
    filtered_noise = 0
    seen_spans: set[tuple[str, int, str, str]] = set()

    extractors: list[tuple[str, re.Pattern[str]]] = [
        ("mean_sd", _AUDIT_MEAN_SD_RE),
        ("median_iqr", _AUDIT_MEDIAN_IQR_RE),
        ("sample_size", _AUDIT_SAMPLE_N_RE),
        ("p_value", _AUDIT_PVAL_RE),
        ("range", _AUDIT_RANGE_RE),
        ("percentage", _AUDIT_PCT_RE),
        ("comparison_fold", _AUDIT_FOLD_RE),
        ("metric_with_unit", _AUDIT_UNIT_METRIC_RE),
    ]

    for sl in ms.lines:
        if sl.in_code or sl.in_math:
            continue
        text = sl.text.strip()
        if not text or not re.search(r"\d", text):
            continue
        sec_title = _section_for_line(ms, sl.file, sl.line_no)
        if sec_title.strip().lower() in _AUDIT_SHEET_SKIP_SECTIONS:
            continue
        # Strip inline markdown/latex links and citation keys before scanning
        clean_text = re.sub(r"\\cite[a-z]*\*?(?:\[[^\]]*\])*\{[^}]+\}", " ", text)
        clean_text = re.sub(r"\[@[A-Za-z0-9_:\-\.;\s]+\]", " ", clean_text)

        occupied: list[tuple[int, int]] = []
        for cat, pat in extractors:
            for m in pat.finditer(clean_text):
                s, e = m.start(), m.end()
                if any(not (e <= os_ or s >= oe_) for os_, oe_ in occupied):
                    continue
                val_txt = m.group(0).strip()
                if _is_noise_context(clean_text, s, e, val_txt):
                    filtered_noise += 1
                    continue
                sig = (sl.file, sl.line_no, cat, val_txt)
                if sig in seen_spans:
                    continue
                seen_spans.add(sig)
                occupied.append((s, e))
                by_category[cat] = by_category.get(cat, 0) + 1
                items.append(
                    {
                        "item_id": f"NUM-{len(items) + 1:03d}",
                        "section": sec_title,
                        "file": sl.file,
                        "line": sl.line_no,
                        "category": cat,
                        "value_text": val_txt,
                        "excerpt": text[:160],
                        "verified_source": "",
                        "status": "UNCHECKED",
                    }
                )

    return {
        "tool": "PaperRigor",
        "mode": "data_audit_sheet_L0",
        "target": target_name or ms.path,
        "total_items": len(items),
        "filtered_noise_count": filtered_noise,
        "by_category": by_category,
        "items": items,
        "note": (
            "Zero-CSV L0 checklist: verify each extracted number manually against your Excel/Origin/Prism/notebook "
            "source before submission. All items start UNCHECKED."
        ),
    }


def render_data_audit_sheet(sheet: dict[str, Any], fmt: str = "markdown") -> str:
    """Render an L0 data audit sheet as Markdown checklist, CSV, or JSON."""
    norm = fmt.strip().lower()
    if norm == "json":
        return json.dumps(sheet, indent=2, ensure_ascii=False)
    if norm == "csv":
        buf = io.StringIO()
        cols = ["item_id", "section", "file", "line", "category", "value_text", "excerpt", "verified_source", "status"]
        writer = csv.DictWriter(buf, fieldnames=cols)
        writer.writeheader()
        for it in sheet.get("items", []):
            writer.writerow({c: it.get(c, "") for c in cols})
        return buf.getvalue()

    lines = [
        f"# Data Audit Checklist (L0 Zero-CSV) — {sheet.get('target', '')}",
        "",
        f"- **Extracted quantitative items**: {sheet.get('total_items', 0)} (filtered noise: {sheet.get('filtered_noise_count', 0)})",
        f"- **Categories**: {', '.join(f'{k}={v}' for k, v in sorted((sheet.get('by_category') or {}).items())) or 'none'}",
        "- **How to use (5-min check)**: Open your Excel/Origin/Prism/notebook results alongside this sheet and tick `[x]` only after confirming each value, unit, and sample size.",
        "",
    ]
    items = sheet.get("items") or []
    if not items:
        lines.append("_No high-risk quantitative claims were extracted from this manuscript._")
        return "\n".join(lines) + "\n"

    lines.append("| Check | ID | Location | Section | Category | Value | Context |")
    lines.append("| :---: | :--- | :--- | :--- | :--- | :--- | :--- |")
    for it in items:
        loc = f"{Path(str(it.get('file', ''))).name}:{it.get('line', 0)}"
        val = str(it.get("value_text", "")).replace("|", "\\|")
        sec = str(it.get("section", "")).replace("|", "\\|")
        exc = str(it.get("excerpt", ""))[:90].replace("|", "\\|").replace("\n", " ")
        lines.append(f"| [ ] | {it['item_id']} | `{loc}` | {sec} | {it['category']} | `{val}` | {exc} |")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# L1 Minimal metrics.json Verification (Zero-CSV structured scalar/metric check)
# ---------------------------------------------------------------------------

_METRIC_TAG_RE = re.compile(
    r"(?:%|<!--)\s*(?:pr|paperrigor):metric\s*=\s*([A-Za-z0-9_.\-,\s]+?)(?:-->|$)"
)
_STRIP_METRIC_MD_RE = re.compile(r"<!--\s*(?:pr|paperrigor):metric\s*=[^>]*-->")
_STRIP_METRIC_TEX_RE = re.compile(r"%\s*(?:pr|paperrigor):metric\s*=.*$")


@dataclass
class MetricSpec:
    """A single expected metric entry from a minimal L1 `metrics.json` file."""

    key: str
    op: str  # count | value | mean_sd | median_iqr | range | pct
    value: Decimal | None = None
    sd: Decimal | None = None
    q1: Decimal | None = None
    q3: Decimal | None = None
    min_val: Decimal | None = None
    max_val: Decimal | None = None
    unit: str = ""
    rounding_mode: str = "standard"
    manuscript_anchor: str = ""
    manuscript_pattern: str = ""
    note: str = ""


def _dec_or_none(raw: Any, field_name: str, key: str) -> Decimal | None:
    if raw is None or raw == "":
        return None
    try:
        d = Decimal(str(raw).strip())
    except InvalidOperation as exc:
        raise ValueError(f"Metric '{key}' field '{field_name}' is not a valid number: {raw!r}") from exc
    if not d.is_finite():
        raise ValueError(f"Metric '{key}' field '{field_name}' must be finite: {raw!r}")
    return d


def parse_metrics_json_text(text: str) -> dict[str, MetricSpec]:
    """Parse an L1 minimal `metrics.json` document into MetricSpec entries."""
    raw = json.loads(text.lstrip("\ufeff"))
    if not isinstance(raw, dict):
        raise ValueError("metrics.json must be a JSON object mapping metric keys to values or spec objects.")
    root = raw.get("metrics") if isinstance(raw.get("metrics"), dict) and len(raw) <= 3 else raw
    if not isinstance(root, dict):
        raise ValueError("metrics.json 'metrics' field must be a JSON object.")

    specs: dict[str, MetricSpec] = {}
    for k, v in root.items():
        key = str(k).strip()
        if not key or key.startswith("_") or key in {"schema_version", "description", "notes"}:
            continue
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            d = _dec_or_none(v, "value", key)
            op = "count" if isinstance(v, int) and key.lower().startswith(("n_", "sample_", "count_")) or key.lower() in {"n", "sample_n", "total_n"} else "value"
            specs[key] = MetricSpec(key=key, op=op, value=d)
        elif isinstance(v, str):
            m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*(.*)$", v.strip())
            if not m:
                raise ValueError(f"Metric '{key}' string shorthand must start with a number, got: {v!r}")
            d = _dec_or_none(m.group(1), "value", key)
            u = m.group(2).strip()
            op = "pct" if u == "%" else "value"
            specs[key] = MetricSpec(key=key, op=op, value=d, unit=u)
        elif isinstance(v, dict):
            op = str(v.get("op", "")).strip().lower()
            val = _dec_or_none(v.get("value", v.get("mean", v.get("median"))), "value", key)
            sd = _dec_or_none(v.get("sd"), "sd", key)
            q1 = _dec_or_none(v.get("q1"), "q1", key)
            q3 = _dec_or_none(v.get("q3"), "q3", key)
            mn = _dec_or_none(v.get("min"), "min", key)
            mx = _dec_or_none(v.get("max"), "max", key)
            unit = str(v.get("unit", "")).strip()
            if not op:
                if sd is not None:
                    op = "mean_sd"
                elif q1 is not None and q3 is not None:
                    op = "median_iqr"
                elif mn is not None and mx is not None:
                    op = "range"
                elif unit == "%":
                    op = "pct"
                else:
                    op = "value"
            if op not in {"count", "value", "mean_sd", "median_iqr", "range", "pct"}:
                raise ValueError(
                    f"Metric '{key}' has unsupported op '{op}'. Choose from: count, value, mean_sd, median_iqr, range, pct."
                )
            rmode_raw = str(v.get("rounding_mode", v.get("rounding", "standard"))).strip().lower() or "standard"
            rmode = "standard" if rmode_raw in {"half_up_or_even", "exact"} else rmode_raw
            if rmode not in VALID_ROUNDING_MODES:
                raise ValueError(f"Metric '{key}' has invalid rounding_mode '{rmode}'.")
            specs[key] = MetricSpec(
                key=key,
                op=op,
                value=val,
                sd=sd,
                q1=q1,
                q3=q3,
                min_val=mn,
                max_val=mx,
                unit=unit,
                rounding_mode=rmode,
                manuscript_anchor=str(v.get("manuscript_anchor", "")).strip(),
                manuscript_pattern=str(v.get("manuscript_pattern", "")).strip(),
                note=str(v.get("note", "")).strip(),
            )
        else:
            raise ValueError(f"Metric '{key}' must be a number, string, or JSON object, got {type(v).__name__}.")
    return specs


def load_metrics_json(path: str | Path) -> dict[str, MetricSpec]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Metrics JSON file not found: {p}")
    if p.is_dir():
        raise ValueError(f"Metrics JSON path is a directory, not a file: {p}")
    return parse_metrics_json_text(p.read_text(encoding="utf-8-sig", errors="replace"))


def write_starter_metrics_json(path: str | Path) -> None:
    """Write a starter minimal L1 metrics.json file for zero-CSV quantitative checks."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    starter = {
        "schema_version": "paperrigor.metrics.v1",
        "metrics": {
            "sample_n": {"op": "count", "value": 24, "note": "Total enrolled samples (tag with <!-- pr:metric=sample_n -->)"},
            "sensitivity": {"op": "mean_sd", "value": 4.21, "sd": 0.08, "unit": "mV/(m/s)", "note": "Mean +/- SD"},
            "pass_rate": {"op": "pct", "value": 87.5, "unit": "%", "note": "Yield percentage"},
            "response_time": {"op": "value", "value": 12.4, "unit": "ms", "note": "Median 10-90% rise time"},
        },
    }
    p.write_text(json.dumps(starter, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _line_metric_tags(raw_line: str) -> list[str]:
    tags: list[str] = []
    for m in _METRIC_TAG_RE.finditer(raw_line):
        for tok in re.split(r"[,\s]+", m.group(1).strip()):
            if tok and tok not in tags:
                tags.append(tok)
    return tags


_STRIP_ANY_PR_TAG_RE = re.compile(
    r"<!--\s*(?:pr|paperrigor):(?:metric|claim|recman)\s*=.*?-->|%\s*(?:pr|paperrigor):(?:metric|claim|recman)\s*=.*$"
)


def _extract_metric_tag_segments(raw_line: str, metric_key: str) -> list[str]:
    """Isolate local sentence/segment(s) bound to `pr:metric=<metric_key>` on raw_line."""
    matches = list(_METRIC_TAG_RE.finditer(raw_line))
    if not matches:
        return []
    segments: list[str] = []
    for idx, m in enumerate(matches):
        toks = [t for t in re.split(r"[,\s]+", m.group(1).strip()) if t]
        if metric_key not in toks:
            continue
        is_md_comment = m.group(0).lstrip().startswith("<!--")
        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_line)
        after_slice = raw_line[m.end() : next_start]
        close_m = re.search(r"<!--\s*/(?:pr|paperrigor):metric\s*-->", after_slice) if is_md_comment else None
        if close_m is not None:
            enclosed = _STRIP_ANY_PR_TAG_RE.sub("", after_slice[: close_m.start()]).strip()
            if enclosed:
                segments.append(enclosed)
                continue
        prev_end = matches[idx - 1].end() if idx > 0 else 0
        raw_before = raw_line[prev_end : m.start()]
        raw_before = re.sub(r"<!--\s*/(?:pr|paperrigor):(?:metric|claim|recman|evidence)\s*-->", "", raw_before)
        cleaned = _STRIP_ANY_PR_TAG_RE.sub("", raw_before).strip()
        if not cleaned:
            cleaned = _STRIP_ANY_PR_TAG_RE.sub(
                "", re.sub(r"<!--\s*/(?:pr|paperrigor):(?:metric|claim|recman|evidence)\s*-->", "", after_slice)
            ).strip()
        if is_md_comment and cleaned:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", cleaned) if s.strip()]
            if len(sentences) > 1:
                for sent in reversed(sentences):
                    if re.search(r"\d", sent):
                        cleaned = sent
                        break
        segments.append(cleaned)
    return segments


def audit_metrics_json(
    specs: dict[str, MetricSpec],
    manuscript: ParsedManuscript,
    *,
    target_name: str = "<metrics.json>",
    disabled_rules: set[str] | list[str] | None = None,
) -> AuditReport:
    """Verify minimal L1 `metrics.json` entries bound to a manuscript via `pr:metric=KEY` tags or anchors."""
    disabled = set(disabled_rules or ())
    findings: list[Finding] = []
    verifications: list[dict[str, Any]] = []
    passed = 0
    failed = 0
    abstained = 0

    # Index all pr:metric=KEY occurrences in the manuscript
    tag_lines_by_key: dict[str, list[SourceLine]] = {}
    for sl in manuscript.lines:
        if sl.in_code:
            continue
        for k in _line_metric_tags(sl.raw_text):
            if k not in specs:
                failed += 1
                findings.append(
                    Finding(
                        rule_id="DAT-001",
                        severity=Severity.P0,
                        category="Quantitative Source Verification",
                        message=f"Manuscript tag 'pr:metric={k}' is not defined in '{target_name}'.",
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=sl.text[:140],
                        suggestion=f"Add '{k}' to {target_name} or fix the metric key spelling.",
                        reference="PaperRigor L1 Minimal metrics.json Contract (DAT-001)",
                    )
                )
            else:
                tag_lines_by_key.setdefault(k, []).append(sl)

    for key, spec in specs.items():
        bound_lines = tag_lines_by_key.get(key, [])
        bindings: list[tuple[SourceLine, str, str]] = []
        if bound_lines:
            for sl in bound_lines:
                segments = _extract_metric_tag_segments(sl.raw_text, key)
                if not segments:
                    fallback = _STRIP_ANY_PR_TAG_RE.sub("", sl.text).strip()
                    segments = [fallback]
                for seg in segments:
                    span = (
                        _extract_clause_around_anchor(seg, spec.manuscript_anchor)
                        if spec.manuscript_anchor and spec.manuscript_anchor in seg
                        else seg
                    )
                    bindings.append((sl, span, "metric_tag"))
        elif spec.manuscript_anchor:
            hits = [sl for sl in manuscript.lines if not sl.in_code and spec.manuscript_anchor in sl.text]
            if not hits:
                abstained += 1
                findings.append(
                    Finding(
                        rule_id="DAT-005",
                        severity=Severity.P1,
                        category="Quantitative Source Verification",
                        message=f"Metric '{key}' manuscript_anchor '{spec.manuscript_anchor}' was not found.",
                        file=target_name,
                        line=1,
                        suggestion=f"Update manuscript_anchor or add '<!-- pr:metric={key} -->' / '% pr:metric={key}'.",
                    )
                )
                continue
            if len(hits) > 1:
                abstained += 1
                findings.append(
                    Finding(
                        rule_id="DAT-005",
                        severity=Severity.P2,
                        category="Quantitative Source Verification",
                        message=f"Metric '{key}' manuscript_anchor '{spec.manuscript_anchor}' matched {len(hits)} lines; abstained.",
                        file=target_name,
                        line=1,
                        suggestion=f"Tighten manuscript_anchor or use explicit 'pr:metric={key}' inline tags.",
                    )
                )
                continue
            sl = hits[0]
            bindings.append((sl, _extract_clause_around_anchor(sl.text, spec.manuscript_anchor), "metric_anchor"))
        else:
            findings.append(
                Finding(
                    rule_id="DAT-006",
                    severity=Severity.P1,
                    category="Quantitative Source Verification",
                    message=f"Metric '{key}' in '{target_name}' is not bound to any manuscript tag or anchor; not verified.",
                    file=target_name,
                    line=1,
                    suggestion=f"Tag the manuscript sentence with '<!-- pr:metric={key} -->' or '% pr:metric={key}'.",
                )
            )
            continue

        for sl, span, bkind in bindings:
            try:
                st, cands = extract_typed_from_span(
                    span,
                    spec.op,
                    expected_unit=spec.unit,
                    custom_pattern=spec.manuscript_pattern,
                )
            except ValueError as exc:
                failed += 1
                findings.append(
                    Finding(
                        rule_id="DAT-002",
                        severity=Severity.P0,
                        category="Quantitative Source Verification",
                        message=f"Metric '{key}' manuscript_pattern error: {exc}",
                        file=target_name,
                        line=1,
                        suggestion="Fix manuscript_pattern in metrics.json.",
                    )
                )
                continue

            if st != "ok":
                if (
                    spec.op == "pct"
                    and st == "none"
                    and re.search(r"(?<![A-Za-z0-9_])\d+(?:\.\d+)?\s*(?:pp|percentage\s+points?)\b", span, re.I)
                ):
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-003",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=(
                                f"Metric '{key}' unit mismatch on {sl.file}:{sl.line_no}: "
                                "manuscript reports percentage points ('pp') instead of percent ('%')."
                            ),
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                            suggestion="Use '%' for relative percentages or 'pp' consistently with the metric definition.",
                        )
                    )
                    continue
                abstained += 1
                sev = Severity.P1 if st == "none" else Severity.P2
                findings.append(
                    Finding(
                        rule_id="DAT-005",
                        severity=sev,
                        category="Quantitative Source Verification",
                        message=(
                            f"Metric '{key}' ({bkind}) on {sl.file}:{sl.line_no} could not extract a unique "
                            f"'{spec.op}' value (status={st}, candidates={len(cands)}); abstained."
                        ),
                        file=sl.file,
                        line=sl.line_no,
                        excerpt=span[:140],
                        suggestion="Place the tag on the clause containing the metric or set manuscript_anchor/manuscript_pattern.",
                    )
                )
                continue

            cand = cands[0]
            dst_unit = cand.get("unit") or spec.unit
            src_unit = spec.unit

            if spec.op == "count":
                if spec.value is None:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' (op='count') is missing 'value' in '{target_name}'.",
                            file=target_name,
                            line=1,
                        )
                    )
                    continue
                ok, info = check_rounding_match(
                    spec.value, cand["value"], is_integer_exact=True, rounding_mode=spec.rounding_mode
                )
                if ok:
                    passed += 1
                    verifications.append({"metric": key, "status": "PASS", "location": f"{sl.file}:{sl.line_no}", "detail": f"n={cand['value']}"})
                else:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-004",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' count mismatch on {sl.file}:{sl.line_no}: manuscript reports {cand['value']}, metrics.json specifies {int(spec.value)} ({info}).",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                            suggestion=f"Reconcile reported count ({cand['value']}) with '{target_name}' ({int(spec.value)}).",
                        )
                    )
            elif spec.op == "mean_sd":
                if spec.value is None or spec.sd is None or "mean" not in cand or "sd" not in cand:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' (op='mean_sd') requires 'value' and 'sd' in metrics.json and mean +/- SD in text.",
                            file=sl.file,
                            line=sl.line_no,
                        )
                    )
                    continue
                cm, e1 = convert_unit(spec.value, src_unit, dst_unit, is_difference=False)
                cs, e2 = convert_unit(spec.sd, src_unit, dst_unit, is_difference=True)
                if e1 or e2 or cm is None or cs is None:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-003",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' unit mismatch on {sl.file}:{sl.line_no}: {e1 or e2}",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                        )
                    )
                    continue
                ok_m, info_m = check_rounding_match(cm, cand["mean"], rounding_mode=spec.rounding_mode)
                ok_s, info_s = check_rounding_match(cs, cand["sd"], rounding_mode=spec.rounding_mode)
                if ok_m and ok_s:
                    passed += 1
                    verifications.append({"metric": key, "status": "PASS", "location": f"{sl.file}:{sl.line_no}", "detail": f"{cand['mean']} +/- {cand['sd']} {dst_unit}".strip()})
                else:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-004",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=(
                                f"Metric '{key}' mean +/- SD mismatch on {sl.file}:{sl.line_no}: manuscript reports "
                                f"{cand['mean']} +/- {cand['sd']} {dst_unit}, metrics.json specifies {cm} +/- {cs} {dst_unit} ({info_m}; {info_s})."
                            ),
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                            suggestion=f"Update manuscript value or re-export '{target_name}'.",
                        )
                    )
            elif spec.op == "range":
                if spec.min_val is None or spec.max_val is None or "low" not in cand or "high" not in cand:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' (op='range') requires 'min' and 'max'.",
                            file=sl.file,
                            line=sl.line_no,
                        )
                    )
                    continue
                cmin, e1 = convert_unit(spec.min_val, src_unit, dst_unit, is_difference=False)
                cmax, e2 = convert_unit(spec.max_val, src_unit, dst_unit, is_difference=False)
                if e1 or e2 or cmin is None or cmax is None:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-003",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' unit mismatch on {sl.file}:{sl.line_no}: {e1 or e2}",
                            file=sl.file,
                            line=sl.line_no,
                        )
                    )
                    continue
                ok1, _ = check_rounding_match(cmin, cand["low"], rounding_mode=spec.rounding_mode)
                ok2, _ = check_rounding_match(cmax, cand["high"], rounding_mode=spec.rounding_mode)
                if ok1 and ok2:
                    passed += 1
                    verifications.append({"metric": key, "status": "PASS", "location": f"{sl.file}:{sl.line_no}", "detail": f"{cand['low']}-{cand['high']} {dst_unit}".strip()})
                else:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-004",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' range mismatch on {sl.file}:{sl.line_no}: manuscript reports {cand['low']}-{cand['high']}, metrics.json specifies {cmin}-{cmax}.",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                        )
                    )
            elif spec.op == "median_iqr":
                if spec.value is None or spec.q1 is None or spec.q3 is None or not {"median", "q1", "q3"}.issubset(cand):
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' (op='median_iqr') requires value/median, q1, and q3.",
                            file=sl.file,
                            line=sl.line_no,
                        )
                    )
                    continue
                cmed, e1 = convert_unit(spec.value, src_unit, dst_unit, is_difference=False)
                cq1, e2 = convert_unit(spec.q1, src_unit, dst_unit, is_difference=False)
                cq3, e3 = convert_unit(spec.q3, src_unit, dst_unit, is_difference=False)
                if e1 or e2 or e3 or cmed is None or cq1 is None or cq3 is None:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-003",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' unit mismatch on {sl.file}:{sl.line_no}: {e1 or e2 or e3}",
                            file=sl.file,
                            line=sl.line_no,
                        )
                    )
                    continue
                ok1, _ = check_rounding_match(cmed, cand["median"], rounding_mode=spec.rounding_mode)
                ok2, _ = check_rounding_match(cq1, cand["q1"], rounding_mode=spec.rounding_mode)
                ok3, _ = check_rounding_match(cq3, cand["q3"], rounding_mode=spec.rounding_mode)
                if ok1 and ok2 and ok3:
                    passed += 1
                    verifications.append({"metric": key, "status": "PASS", "location": f"{sl.file}:{sl.line_no}", "detail": f"{cand['median']} [{cand['q1']}-{cand['q3']}]"})
                else:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-004",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' median [Q1, Q3] mismatch on {sl.file}:{sl.line_no}: manuscript reports {cand['median']} [{cand['q1']}, {cand['q3']}], metrics.json specifies {cmed} [{cq1}, {cq3}].",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                        )
                    )
            else:
                # pct or scalar value
                if spec.value is None:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' is missing 'value' in '{target_name}'.",
                            file=target_name,
                            line=1,
                        )
                    )
                    continue
                rep_str = cand.get("pct") if spec.op == "pct" else cand.get("value")
                if not rep_str:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-002",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' could not extract value from candidate.",
                            file=sl.file,
                            line=sl.line_no,
                        )
                    )
                    continue
                if spec.op == "pct":
                    conv_v, err_u = spec.value, None
                else:
                    conv_v, err_u = convert_unit(spec.value, src_unit, dst_unit, is_difference=False)
                if err_u or conv_v is None:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-003",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' unit mismatch on {sl.file}:{sl.line_no}: {err_u}",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                        )
                    )
                    continue
                ok, info = check_rounding_match(conv_v, rep_str, rounding_mode=spec.rounding_mode)
                if ok:
                    passed += 1
                    verifications.append({"metric": key, "status": "PASS", "location": f"{sl.file}:{sl.line_no}", "detail": f"{rep_str} {dst_unit}".strip()})
                else:
                    failed += 1
                    findings.append(
                        Finding(
                            rule_id="DAT-004",
                            severity=Severity.P0,
                            category="Quantitative Source Verification",
                            message=f"Metric '{key}' mismatch on {sl.file}:{sl.line_no}: manuscript reports {rep_str} {dst_unit}, metrics.json specifies {conv_v} {dst_unit} ({info}).",
                            file=sl.file,
                            line=sl.line_no,
                            excerpt=span[:140],
                            suggestion=f"Reconcile reported number with '{target_name}'.",
                        )
                    )

    executed_rules = [f"DAT-00{i}" for i in range(1, 7) if f"DAT-00{i}" not in disabled]
    if disabled:
        findings = [f for f in findings if f.rule_id not in disabled]

    return AuditReport(
        target=target_name,
        profile="metrics_json",
        findings=findings,
        metrics={
            "total_metrics": len(specs),
            "checks_passed": passed,
            "checks_failed": failed,
            "checks_abstained": abstained,
            "verifications": verifications,
        },
        executed_rules=executed_rules,
    )

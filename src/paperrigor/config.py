"""Configuration loader supporting paperrigor.toml (Python 3.11+ tomllib + 3.10 fallback) and JSON."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


@dataclass
class CustomRuleConfig:
    """User-defined declarative regex rule loaded from paperrigor.toml."""

    rule_id: str
    pattern: str
    message: str
    severity: str = "P1"
    category: str = "Custom Rule"
    suggestion: str = ""
    case_sensitive: bool = False


@dataclass
class PaperRigorConfig:
    """Runtime configuration for PaperRigor."""

    profile: str = "general"
    fail_on: str = "P0"
    focus: str = ""  # "" -> profile default ("ai_risks" for ai_draft, "all" otherwise)
    disabled_rules: list[str] = field(default_factory=list)
    ignored_acronyms: list[str] = field(default_factory=list)
    protected_bib_terms: list[str] = field(default_factory=list)
    custom_rules: list[CustomRuleConfig] = field(default_factory=list)
    terminology_file: str = ""
    evidence_ledger_file: str = ""
    data_claims_file: str = ""
    metrics_file: str = ""
    bib_file: str = ""
    reading_notes_path: str = ""
    recman_bridge_file: str = ""
    recman_root: str = ""
    recman_bridge_scope: str = "auto"
    recman_bridge_max_age_hours: float = 168.0


VALID_FAIL_ON = {"P0", "P1", "P2", "none"}
VALID_SEVERITIES = {"P0", "P1", "P2"}
VALID_FOCUS = {"all", "ai_risks"}
VALID_BRIDGE_SCOPES = {"auto", "manuscript", "project"}


def _strip_toml_comment(line: str) -> str:
    """Strip a `# ...` comment outside basic ("...") or literal ('...') strings."""
    in_basic = False
    in_literal = False
    escaped = False
    for idx, ch in enumerate(line):
        if in_basic:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_basic = False
        elif in_literal:
            if ch == "'":
                in_literal = False
        else:
            if ch == '"':
                in_basic = True
            elif ch == "'":
                in_literal = True
            elif ch == "#":
                return line[:idx]
    return line


def _unescape_toml_basic_string(raw: str, line_no: int) -> str:
    """Decode TOML 1.0 basic string escape sequences inside double quotes."""
    simple = {
        "b": "\b",
        "t": "\t",
        "n": "\n",
        "f": "\f",
        "r": "\r",
        '"': '"',
        "\\": "\\",
    }
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        if i + 1 >= n:
            raise ValueError(f"Invalid TOML escape at end of string (line {line_no}).")
        nxt = raw[i + 1]
        if nxt in simple:
            out.append(simple[nxt])
            i += 2
        elif nxt == "u":
            hex_str = raw[i + 2 : i + 6]
            if len(hex_str) != 4 or not re.fullmatch(r"[0-9A-Fa-f]{4}", hex_str):
                raise ValueError(f"Invalid TOML \\u escape '\\u{hex_str}' (line {line_no}).")
            out.append(chr(int(hex_str, 16)))
            i += 6
        elif nxt == "U":
            hex_str = raw[i + 2 : i + 10]
            if len(hex_str) != 8 or not re.fullmatch(r"[0-9A-Fa-f]{8}", hex_str):
                raise ValueError(f"Invalid TOML \\U escape '\\U{hex_str}' (line {line_no}).")
            out.append(chr(int(hex_str, 16)))
            i += 10
        else:
            raise ValueError(f"Unsupported TOML escape sequence '\\{nxt}' (line {line_no}).")
    return "".join(out)


def _find_closing_quote(s: str, start: int, quote: str) -> int:
    """Return index of matching closing quote, respecting backslash escapes for double quotes."""
    escaped = False
    for idx in range(start + 1, len(s)):
        ch = s[idx]
        if quote == '"' and escaped:
            escaped = False
            continue
        if quote == '"' and ch == "\\":
            escaped = True
            continue
        if ch == quote:
            return idx
    return -1


def _split_toml_top_level(inner: str, line_no: int) -> list[str]:
    """Split a TOML array or inline-table interior on top-level commas respecting quotes/brackets/braces."""
    parts: list[str] = []
    cur: list[str] = []
    in_basic = False
    in_literal = False
    escaped = False
    bracket_depth = 0
    brace_depth = 0
    for ch in inner:
        if in_basic:
            cur.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_basic = False
            continue
        if in_literal:
            cur.append(ch)
            if ch == "'":
                in_literal = False
            continue
        if ch == '"':
            in_basic = True
            cur.append(ch)
        elif ch == "'":
            in_literal = True
            cur.append(ch)
        elif ch == "[":
            bracket_depth += 1
            cur.append(ch)
        elif ch == "]":
            bracket_depth -= 1
            cur.append(ch)
        elif ch == "{":
            brace_depth += 1
            cur.append(ch)
        elif ch == "}":
            brace_depth -= 1
            cur.append(ch)
        elif ch == "," and bracket_depth == 0 and brace_depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if in_basic or in_literal or bracket_depth != 0 or brace_depth != 0:
        raise ValueError(f"Unclosed TOML delimiter inside composite value (line {line_no}).")
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_toml_inline_table(val_str: str, line_no: int) -> dict[str, Any]:
    """Parse a single-line TOML inline table `{ k1 = v1, k2 = v2 }`."""
    inner = val_str[1:-1].strip()
    if not inner:
        return {}
    tbl: dict[str, Any] = {}
    for entry in _split_toml_top_level(inner, line_no):
        if not entry:
            continue
        if "=" not in entry:
            raise ValueError(f"Invalid TOML inline-table entry '{entry}' at line {line_no}: expected 'key = value'.")
        k, v = entry.split("=", 1)
        key = k.strip()
        if not key or not re.fullmatch(r"[A-Za-z0-9_\-]+", key):
            raise ValueError(f"Invalid TOML inline-table key '{key}' at line {line_no}.")
        tbl[key] = _parse_toml_value(v.strip(), line_no)
    return tbl


def _parse_toml_array(val_str: str, line_no: int) -> list[Any]:
    """Parse a TOML array value (single-line or already joined multi-line, including inline tables)."""
    inner = val_str[1:-1].strip()
    if not inner:
        return []
    items: list[Any] = []
    for token in _split_toml_top_level(inner, line_no):
        if token:
            items.append(_parse_toml_value(token, line_no))
    return items


def _parse_toml_value(val_str: str, line_no: int) -> Any:
    """Parse any supported TOML value (array, inline table, or scalar)."""
    s = val_str.strip()
    if s.startswith("["):
        if not s.endswith("]"):
            raise ValueError(f"Unclosed TOML array at line {line_no}: {s}")
        return _parse_toml_array(s, line_no)
    if s.startswith("{"):
        if not s.endswith("}"):
            raise ValueError(f"Unclosed TOML inline table at line {line_no}: {s}")
        return _parse_toml_inline_table(s, line_no)
    return _parse_toml_scalar(s, line_no)


def _parse_toml_scalar(val_str: str, line_no: int) -> Any:
    """Parse a TOML scalar (basic/literal string, bool, int, or float)."""
    s = val_str.strip()
    if not s:
        raise ValueError(f"Missing TOML value (line {line_no}).")
    if s.startswith('"'):
        end = _find_closing_quote(s, 0, '"')
        if end != len(s) - 1:
            raise ValueError(f"Malformed TOML basic string at line {line_no}: {s}")
        return _unescape_toml_basic_string(s[1:-1], line_no)
    if s.startswith("'"):
        end = _find_closing_quote(s, 0, "'")
        if end != len(s) - 1:
            raise ValueError(f"Malformed TOML literal string at line {line_no}: {s}")
        return s[1:-1]
    if s == "true":
        return True
    if s == "false":
        return False
    if re.fullmatch(r"[+-]?\d+(?:_\d+)*", s):
        return int(s.replace("_", ""))
    if re.fullmatch(r"[+-]?\d+(?:_\d+)*\.\d+(?:_\d+)*(?:[eE][+-]?\d+)?", s):
        return float(s.replace("_", ""))
    raise ValueError(f"Invalid TOML value '{s}' at line {line_no}.")


def _bracket_balance(text: str) -> int:
    """Compute net `[` minus `]` count outside quoted strings."""
    in_basic = False
    in_literal = False
    escaped = False
    depth = 0
    for ch in text:
        if in_basic:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_basic = False
        elif in_literal:
            if ch == "'":
                in_literal = False
        else:
            if ch == '"':
                in_basic = True
            elif ch == "'":
                in_literal = True
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
    return depth


def _resolve_toml_table_path(
    root: dict[str, Any], header: str, is_array: bool, line_no: int
) -> dict[str, Any]:
    """Resolve dotted TOML [a.b] or [[a.b]] table headers into nested dicts/lists."""
    parts = [p.strip() for p in header.split(".")]
    if not parts or any(not p or not re.fullmatch(r"[A-Za-z0-9_\-]+", p) for p in parts):
        raise ValueError(f"Invalid TOML table header '{header}' at line {line_no}.")
    node: dict[str, Any] = root
    for seg in parts[:-1]:
        existing = node.get(seg)
        if existing is None:
            nxt: dict[str, Any] = {}
            node[seg] = nxt
            node = nxt
        elif isinstance(existing, dict):
            node = existing
        elif isinstance(existing, list) and existing and isinstance(existing[-1], dict):
            node = existing[-1]
        else:
            raise ValueError(f"TOML key '{seg}' cannot be traversed as a table at line {line_no}.")
    leaf = parts[-1]
    if is_array:
        lst = node.setdefault(leaf, [])
        if not isinstance(lst, list):
            raise ValueError(f"TOML key '{header}' redefined as array-of-tables at line {line_no}.")
        item: dict[str, Any] = {}
        lst.append(item)
        return item
    tbl = node.setdefault(leaf, {})
    if not isinstance(tbl, dict):
        raise ValueError(f"TOML key '{header}' redefined as table at line {line_no}.")
    return tbl


def _fallback_parse_toml(text: str) -> dict[str, Any]:
    """TOML 1.0 subset parser for Python 3.10 environments without stdlib tomllib."""
    data: dict[str, Any] = {}
    current: dict[str, Any] = data
    raw_lines = text.splitlines()
    idx = 0
    total = len(raw_lines)
    while idx < total:
        line_no = idx + 1
        line = _strip_toml_comment(raw_lines[idx]).strip()
        idx += 1
        if not line:
            continue
        if line.startswith("[["):
            if not line.endswith("]]"):
                raise ValueError(f"Malformed TOML array-of-tables header at line {line_no}: {line}")
            sec = line[2:-2].strip()
            if not sec:
                raise ValueError(f"Empty TOML array-of-tables header at line {line_no}.")
            current = _resolve_toml_table_path(data, sec, is_array=True, line_no=line_no)
            continue
        if line.startswith("["):
            if not line.endswith("]"):
                raise ValueError(f"Malformed TOML table header at line {line_no}: {line}")
            sec = line[1:-1].strip()
            if not sec:
                raise ValueError(f"Empty TOML table header at line {line_no}.")
            current = _resolve_toml_table_path(data, sec, is_array=False, line_no=line_no)
            continue
        if "=" not in line:
            raise ValueError(f"Invalid TOML syntax at line {line_no}: expected 'key = value'.")

        k, v = line.split("=", 1)
        key = k.strip()
        if not key or not re.fullmatch(r"[A-Za-z0-9_\-]+", key):
            raise ValueError(f"Invalid TOML key '{key}' at line {line_no}.")
        val_str = v.strip()

        if val_str.startswith("["):
            buf = val_str
            depth = _bracket_balance(buf)
            while depth > 0 and idx < total:
                cont = _strip_toml_comment(raw_lines[idx]).strip()
                idx += 1
                if cont:
                    buf = f"{buf} {cont}"
                    depth = _bracket_balance(buf)
            if depth != 0 or not buf.endswith("]"):
                raise ValueError(f"Unclosed TOML array starting at line {line_no}.")
            current[key] = _parse_toml_array(buf, line_no)
        elif val_str.startswith("{"):
            current[key] = _parse_toml_value(val_str, line_no)
        else:
            current[key] = _parse_toml_scalar(val_str, line_no)
    return data


def normalize_fail_on(value: str) -> str:
    """Validate and normalize a --fail-on / fail_on threshold."""
    cleaned = str(value).strip()
    if cleaned.lower() == "none":
        return "none"
    upper = cleaned.upper()
    if upper in ("P0", "P1", "P2"):
        return upper
    raise ValueError(f"Invalid fail_on threshold '{value}'. Choose from: P0, P1, P2, none.")


def normalize_focus(value: str) -> str:
    """Validate and normalize a --focus / focus mode (empty string keeps profile default)."""
    cleaned = str(value).strip().lower()
    if not cleaned:
        return ""
    if cleaned in VALID_FOCUS:
        return cleaned
    raise ValueError(f"Invalid focus mode '{value}'. Choose from: all, ai_risks.")


def _require_string_list(root: dict[str, Any], field_name: str, cfg_path: Path) -> list[str]:
    val = root.get(field_name, [])
    if not isinstance(val, list):
        raise ValueError(
            f"Invalid '{field_name}' in '{cfg_path}': expected a list of strings, got {type(val).__name__}."
        )
    return [str(x) for x in val]


def load_config(path: str | Path | None) -> PaperRigorConfig:
    """Load PaperRigorConfig from a TOML or JSON file; return defaults if None."""
    if path is None:
        return PaperRigorConfig()
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {cfg_path}")
    if cfg_path.is_dir():
        raise ValueError(f"Configuration path is a directory, not a file: {cfg_path}")

    raw_text = cfg_path.read_text(encoding="utf-8-sig")
    try:
        if cfg_path.suffix.lower() == ".json":
            parsed = json.loads(raw_text)
        elif tomllib is not None:
            parsed = tomllib.loads(raw_text)
        else:
            parsed = _fallback_parse_toml(raw_text)
    except ValueError as exc:
        raise ValueError(f"Failed to parse configuration file '{cfg_path}': {exc}") from exc

    if not isinstance(parsed, dict):
        raise ValueError(f"Configuration file '{cfg_path}' must decode to a table/object.")

    sub_table = parsed.get("paperrigor")
    if sub_table is not None:
        if not isinstance(sub_table, dict):
            raise ValueError(f"Invalid [paperrigor] section in '{cfg_path}': expected table/object.")
        root: dict[str, Any] = {k: v for k, v in parsed.items() if k != "paperrigor"}
        root.update(sub_table)
    else:
        root = dict(parsed)

    fail_on = normalize_fail_on(str(root.get("fail_on", "P0")))
    focus = normalize_focus(str(root.get("focus", "")))

    raw_bscope = str(root.get("recman_bridge_scope", "auto")).strip().lower() or "auto"
    if raw_bscope not in VALID_BRIDGE_SCOPES:
        raise ValueError(
            f"Invalid 'recman_bridge_scope' in '{cfg_path}': '{raw_bscope}'. "
            f"Choose from: {', '.join(sorted(VALID_BRIDGE_SCOPES))}."
        )
    raw_age = root.get("recman_bridge_max_age_hours", 168.0)
    try:
        bridge_max_age = float(raw_age)
        if bridge_max_age < 0:
            raise ValueError("must be >= 0")
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Invalid 'recman_bridge_max_age_hours' in '{cfg_path}': {raw_age!r} ({exc})."
        ) from exc

    custom_rules: list[CustomRuleConfig] = []
    top_custom = parsed.get("custom_rules")
    sub_custom = sub_table.get("custom_rules") if isinstance(sub_table, dict) else None
    raw_custom: list[Any] = []
    for candidate_custom in (top_custom, sub_custom):
        if candidate_custom is None:
            continue
        if not isinstance(candidate_custom, list):
            raise ValueError(f"Invalid 'custom_rules' in '{cfg_path}': expected an array of rule tables.")
        raw_custom.extend(candidate_custom)

    for idx_cr, item in enumerate(raw_custom, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Invalid entry in 'custom_rules' in '{cfg_path}': expected table/object.")
        rule_id = str(item.get("rule_id", f"USR-{idx_cr:03d}"))
        if not item.get("pattern") or not item.get("message"):
            raise ValueError(
                f"Incomplete custom rule '{rule_id}' in '{cfg_path}': both 'pattern' and 'message' are required."
            )
        pattern = str(item["pattern"])
        severity = str(item.get("severity", "P1")).upper()
        if severity not in VALID_SEVERITIES:
            raise ValueError(
                f"Invalid severity '{severity}' in custom rule '{rule_id}' ({cfg_path}). Choose from: P0, P1, P2."
            )
        raw_cs = item.get("case_sensitive", False)
        if not isinstance(raw_cs, bool):
            raise ValueError(
                f"Invalid 'case_sensitive' in custom rule '{rule_id}' ({cfg_path}): expected boolean true/false, got {type(raw_cs).__name__}."
            )
        case_sensitive = raw_cs
        try:
            re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)
        except re.error as exc:
            raise ValueError(
                f"Invalid regex pattern in custom rule '{rule_id}' ({cfg_path}): {exc}"
            ) from exc
        custom_rules.append(
            CustomRuleConfig(
                rule_id=rule_id,
                pattern=pattern,
                message=str(item["message"]),
                severity=severity,
                category=str(item.get("category", "Custom Rule")),
                suggestion=str(item.get("suggestion", "")),
                case_sensitive=case_sensitive,
            )
        )

    return PaperRigorConfig(
        profile=str(root.get("profile", "general")),
        fail_on=fail_on,
        focus=focus,
        disabled_rules=_require_string_list(root, "disabled_rules", cfg_path),
        ignored_acronyms=_require_string_list(root, "ignored_acronyms", cfg_path),
        protected_bib_terms=_require_string_list(root, "protected_bib_terms", cfg_path),
        custom_rules=custom_rules,
        terminology_file=str(root.get("terminology_file", "")),
        evidence_ledger_file=str(root.get("evidence_ledger_file", "")),
        data_claims_file=str(root.get("data_claims_file", "")),
        metrics_file=str(root.get("metrics_file", "")),
        bib_file=str(root.get("bib_file", "")),
        reading_notes_path=str(root.get("reading_notes_path", "")),
        recman_bridge_file=str(root.get("recman_bridge_file", "")),
        recman_root=str(root.get("recman_root", "")),
        recman_bridge_scope=raw_bscope,
        recman_bridge_max_age_hours=bridge_max_age,
    )

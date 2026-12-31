"""LaTeX and Markdown manuscript parsers with source-line mapping and balanced-brace extraction."""

from __future__ import annotations

import re
from pathlib import Path

from .models import (
    CaptionItem,
    CitationOccurrence,
    ParsedManuscript,
    SectionSpan,
    SourceLine,
)

# Section normalization buckets for structural rules (EN + ZH)
SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "abstract": ("abstract", "摘要", "中文摘要", "summary", "executive summary"),
    "introduction": ("introduction", "绪论", "引言", "前言", "背景"),
    "methods": (
        "method",
        "methods",
        "methodology",
        "experimental",
        "materials and methods",
        "setup",
        "实验方法",
        "研究方法",
        "实验装置",
        "方法",
        "模型与方法",
    ),
    "results": ("result", "results", "实验结果", "结果", "测试结果", "结果与分析"),
    "discussion": (
        "discussion",
        "results and discussion",
        "limitations",
        "讨论",
        "分析与讨论",
        "局限性",
    ),
    "conclusion": (
        "conclusion",
        "conclusions",
        "summary and conclusions",
        "结论",
        "总结",
        "总结与展望",
    ),
    "data_availability": (
        "data availability",
        "code availability",
        "data and code availability",
        "availability of data",
        "数据可用性",
        "数据与代码可用性",
        "代码可用性",
        "可复现性声明",
    ),
    "references": ("references", "bibliography", "参考文献"),
}


UNAMBIGUOUS_SUBSTRING_ALIASES: dict[str, tuple[str, ...]] = {
    "data_availability": (
        "data availability",
        "code availability",
        "data and code availability",
        "code and data availability",
        "availability of data",
        "数据可用性",
        "数据与代码可用性",
        "代码可用性",
        "可复现性声明",
    ),
    "discussion": ("results and discussion", "limitations", "局限性", "分析与讨论"),
    "references": ("bibliography", "参考文献"),
    "abstract": ("中文摘要", "英文摘要"),
}


def normalize_section_name(title: str) -> str:
    clean = re.sub(
        r"^\s*(?:第\s*[0-9一二三四五六七八九十]+\s*章|[0-9]+(?:\.[0-9]+)*\.?|[IVXLC]+\.)\s*",
        "",
        title,
    ).strip()
    low = clean.lower()
    # 1. Exact match first across all buckets
    for canonical, aliases in SECTION_ALIASES.items():
        for alias in aliases:
            if low == alias:
                return canonical
    # 2. Prefix match with clear boundary (avoids 'Summary of Thermal Results' -> 'abstract')
    for canonical, aliases in SECTION_ALIASES.items():
        for alias in aliases:
            if alias == "summary":
                continue
            for sep in (" ", ":", "：", "-", "–", "—", "与", "及", "和"):
                if low.startswith(alias + sep):
                    return canonical
    # 3. Unambiguous multi-word / CJK substring fallback
    for canonical, phrases in UNAMBIGUOUS_SUBSTRING_ALIASES.items():
        for phrase in phrases:
            if phrase in low:
                return canonical
    return low


def strip_latex_comment(line: str) -> str:
    """Remove unescaped % comment while preserving escaped \\%."""
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "%":
            return line[:i]
        i += 1
    return line


def extract_braced_arg(text: str, open_brace_idx: int) -> tuple[str, int] | None:
    """Extract balanced {...} content starting at open_brace_idx. Returns (content, end_idx)."""
    if open_brace_idx >= len(text) or text[open_brace_idx] != "{":
        return None
    depth = 0
    i = open_brace_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace_idx + 1 : i], i
        i += 1
    return None


def find_latex_command_args_with_spans(text: str, cmd_names: tuple[str, ...]) -> list[tuple[str, int, int, str]]:
    """Find balanced arguments of LaTeX commands with (cmd_name, start_idx, end_idx, arg_content)."""
    pattern = re.compile(r"\\(" + "|".join(re.escape(c) for c in cmd_names) + r")\*?(?![A-Za-z])")
    results: list[tuple[str, int, int, str]] = []
    for m in pattern.finditer(text):
        idx = m.end()
        while idx < len(text) and text[idx].isspace():
            idx += 1
        while idx < len(text) and text[idx] == "[":
            bracket_depth = 0
            while idx < len(text):
                if text[idx] == "\\" and idx + 1 < len(text):
                    idx += 2
                    continue
                if text[idx] == "[":
                    bracket_depth += 1
                elif text[idx] == "]":
                    bracket_depth -= 1
                    if bracket_depth == 0:
                        idx += 1
                        break
                idx += 1
            while idx < len(text) and text[idx].isspace():
                idx += 1
        extracted = extract_braced_arg(text, idx)
        if extracted is not None:
            content, end_idx = extracted
            results.append((m.group(1), m.start(), end_idx, content))
    return results


def find_latex_command_args(text: str, cmd_names: tuple[str, ...]) -> list[tuple[str, int, str]]:
    """Find balanced arguments of LaTeX commands like \\caption[opt]{arg} or \\section*{arg}.

    Returns list of (cmd_name, start_char_index, arg_content).
    """
    return [(c, s, arg) for c, s, _, arg in find_latex_command_args_with_spans(text, cmd_names)]


def strip_latex_markup(text: str) -> str:
    """Convert light LaTeX prose into readable text while preserving words, numbers, and units."""
    s = re.sub(r"\\(?:textbf|textit|emph|texttt|textrm|mathrm|text|num)\{([^{}]*)\}", r"\1", text)
    s = re.sub(r"\\(?:label|ref|eqref|autoref|cref|Cref)\{[^{}]*\}", " ", s)

    def _si_repl(m: re.Match[str]) -> str:
        val = m.group(1).strip()
        unit = re.sub(r"\\([A-Za-z]+)", r" \1", m.group(2)).strip()
        return f"{val} {unit}".strip()

    def _unit_repl(m: re.Match[str]) -> str:
        return re.sub(r"\\([A-Za-z]+)", r" \1", m.group(1)).strip()

    s = re.sub(r"\\(?:SI|qty)(?:\[[^\]]*\])?\{([^{}]*)\}\{([^{}]*)\}", _si_repl, s)
    s = re.sub(r"\\unit(?:\[[^\]]*\])?\{([^{}]*)\}", _unit_repl, s)
    s = re.sub(r"\\%", "%", s)
    s = re.sub(r"\\&", "&", s)
    s = re.sub(r"~", " ", s)
    s = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _update_latex_bracket_math(cleaned: str, in_bracket_math: bool) -> tuple[bool, bool]:
    """Track LaTeX \\[ ... \\] display math delimiters on a single line.

    Returns (line_is_in_bracket_math, next_in_bracket_math).
    """
    has_open = bool(re.search(r"(?<!\\)\\\[", cleaned))
    has_close = bool(re.search(r"(?<!\\)\\\]", cleaned))
    if not in_bracket_math:
        if has_open and has_close:
            open_pos = re.search(r"(?<!\\)\\\[", cleaned)
            close_matches = list(re.finditer(r"(?<!\\)\\\]", cleaned))
            if open_pos and close_matches and close_matches[-1].start() > open_pos.start():
                return True, False
            return True, True
        if has_open:
            return True, True
        return False, False
    # Currently inside \[ ... \]
    if has_close:
        close_pos = re.search(r"(?<!\\)\\\]", cleaned)
        open_matches = list(re.finditer(r"(?<!\\)\\\[", cleaned))
        if close_pos and open_matches and open_matches[-1].start() > close_pos.start():
            return True, True
        return True, False
    return True, True


def _is_within_root(candidate: Path, root: Path) -> bool:
    """Return True if candidate resolves inside root (Python 3.10+ compatible)."""
    try:
        return candidate.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


def _load_latex_lines_recursive(
    file_path: Path,
    visited: set[Path],
    included_files: list[str],
    display_root: Path,
    allow_external_includes: bool = False,
    blocked_includes: list[tuple[str, int, str]] | None = None,
) -> list[SourceLine]:
    resolved = file_path.resolve()
    root_resolved = display_root.resolve()
    if resolved in visited or not resolved.exists():
        return []
    visited.add(resolved)
    try:
        rel_name = str(resolved.relative_to(root_resolved))
    except ValueError:
        rel_name = file_path.name
    included_files.append(rel_name)

    raw_lines = resolved.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    out: list[SourceLine] = []
    in_verbatim = False
    in_display_math = False
    in_bracket_math = False
    input_re = re.compile(r"\\(?:input|include|subfile)\{([^}]+)\}")

    for idx, raw in enumerate(raw_lines, start=1):
        cleaned = strip_latex_comment(raw)
        if re.search(r"\\begin\{(?:verbatim|lstlisting|minted)\}", cleaned):
            in_verbatim = True
        if not in_verbatim and re.search(r"\\begin\{(?:equation|align|gather|multline)\*?\}", cleaned):
            in_display_math = True

        line_bracket_math = False
        if not in_verbatim:
            line_bracket_math, next_bracket_math = _update_latex_bracket_math(cleaned, in_bracket_math)
        else:
            next_bracket_math = in_bracket_math
        line_in_math = in_display_math or line_bracket_math

        # Handle one or more \input / \include / \subfile directives outside verbatim
        expanded_any = False
        if not in_verbatim:
            matches = list(input_re.finditer(cleaned))
            if matches:
                segments: list[tuple[str, str | Path]] = []
                cursor = 0
                blocked_any = False
                for m_inc in matches:
                    target_str = m_inc.group(1).strip()
                    norm_target = target_str.replace("\\", "/")
                    target_path = Path(norm_target)
                    is_absolute = (
                        norm_target.startswith("/")
                        or target_path.is_absolute()
                        or bool(re.match(r"^[A-Za-z]:", target_str))
                    )
                    if is_absolute and not allow_external_includes:
                        if blocked_includes is not None:
                            blocked_includes.append((rel_name, idx, target_str))
                        before = cleaned[cursor : m_inc.start()].strip()
                        if before:
                            segments.append(("text", before))
                        cursor = m_inc.end()
                        blocked_any = True
                        continue
                    candidates = [
                        resolved.parent / norm_target,
                        resolved.parent / f"{norm_target}.tex",
                        display_root / norm_target,
                        display_root / f"{norm_target}.tex",
                    ]
                    sub_path: Path | None = None
                    saw_outside = False
                    saw_inside = False
                    existing_outside = False
                    for c in candidates:
                        if not allow_external_includes and not _is_within_root(c, root_resolved):
                            saw_outside = True
                            try:
                                if c.is_symlink() or c.exists():
                                    existing_outside = True
                            except OSError:
                                existing_outside = True
                            continue
                        saw_inside = True
                        if c.exists() and c.is_file():
                            sub_path = c
                            break
                    if sub_path is None:
                        if existing_outside or (saw_outside and not saw_inside):
                            if blocked_includes is not None:
                                blocked_includes.append((rel_name, idx, target_str))
                            before = cleaned[cursor : m_inc.start()].strip()
                            if before:
                                segments.append(("text", before))
                            cursor = m_inc.end()
                            blocked_any = True
                        continue
                    before = cleaned[cursor : m_inc.start()].strip()
                    if before:
                        segments.append(("text", before))
                    segments.append(("include", sub_path))
                    cursor = m_inc.end()
                    expanded_any = True

                if expanded_any or blocked_any:
                    tail = cleaned[cursor:].strip()
                    if tail:
                        segments.append(("text", tail))
                    expanded_any = True
                    for kind, payload in segments:
                        if kind == "text":
                            out.append(
                                SourceLine(
                                    text=str(payload),
                                    raw_text=str(payload),
                                    file=rel_name,
                                    line_no=idx,
                                    in_code=in_verbatim,
                                    in_math=line_in_math,
                                )
                            )
                        else:
                            out.extend(
                                _load_latex_lines_recursive(
                                    Path(payload),
                                    visited,
                                    included_files,
                                    display_root,
                                    allow_external_includes=allow_external_includes,
                                    blocked_includes=blocked_includes,
                                )
                            )

        if not expanded_any:
            out.append(
                SourceLine(
                    text=cleaned,
                    raw_text=raw,
                    file=rel_name,
                    line_no=idx,
                    in_code=in_verbatim,
                    in_math=line_in_math,
                )
            )

        if re.search(r"\\end\{(?:verbatim|lstlisting|minted)\}", cleaned):
            in_verbatim = False
        if re.search(r"\\end\{(?:equation|align|gather|multline)\*?\}", cleaned):
            in_display_math = False
        in_bracket_math = next_bracket_math

    return out


def parse_latex_text(text: str, filename: str = "<input.tex>") -> ParsedManuscript:
    """Parse an in-memory LaTeX string (used by Web UI and unit tests)."""
    text = text.lstrip("\ufeff")
    lines: list[SourceLine] = []
    in_verbatim = False
    in_display_math = False
    in_bracket_math = False
    for idx, raw in enumerate(text.splitlines(), start=1):
        cleaned = strip_latex_comment(raw)
        if re.search(r"\\begin\{(?:verbatim|lstlisting|minted)\}", cleaned):
            in_verbatim = True
        if not in_verbatim and re.search(r"\\begin\{(?:equation|align|gather|multline)\*?\}", cleaned):
            in_display_math = True
        if not in_verbatim:
            line_bracket_math, next_bracket_math = _update_latex_bracket_math(cleaned, in_bracket_math)
        else:
            line_bracket_math, next_bracket_math = False, in_bracket_math
        lines.append(
            SourceLine(
                text=cleaned,
                raw_text=raw,
                file=filename,
                line_no=idx,
                in_code=in_verbatim,
                in_math=in_display_math or line_bracket_math,
            )
        )
        if re.search(r"\\end\{(?:verbatim|lstlisting|minted)\}", cleaned):
            in_verbatim = False
        if re.search(r"\\end\{(?:equation|align|gather|multline)\*?\}", cleaned):
            in_display_math = False
        in_bracket_math = next_bracket_math
    return _assemble_latex_manuscript(filename, lines, [filename])


def parse_latex_file(path: str | Path, allow_external_includes: bool = False) -> ParsedManuscript:
    """Parse a LaTeX manuscript file and recursively resolve \\input / \\include / \\subfile."""
    p = Path(path)
    included: list[str] = []
    blocked: list[tuple[str, int, str]] = []
    lines = _load_latex_lines_recursive(
        p,
        set(),
        included,
        p.parent,
        allow_external_includes=allow_external_includes,
        blocked_includes=blocked,
    )
    return _assemble_latex_manuscript(str(p), lines, included, blocked_includes=blocked)


def _assemble_latex_manuscript(
    path: str,
    lines: list[SourceLine],
    included_files: list[str],
    blocked_includes: list[tuple[str, int, str]] | None = None,
) -> ParsedManuscript:
    ms = ParsedManuscript(
        path=path,
        format="latex",
        lines=lines,
        included_files=included_files,
        blocked_includes=list(blocked_includes or ()),
    )

    # Concatenate with line offset map so multi-line commands (\title, \caption, \begin{abstract}) work cleanly
    joined_parts: list[str] = []
    char_to_line_idx: list[tuple[int, int]] = []  # (char_start, list_index)
    pos = 0
    for i, sl in enumerate(lines):
        chunk = "" if sl.in_code else sl.text
        char_to_line_idx.append((pos, i))
        joined_parts.append(chunk)
        pos += len(chunk) + 1
    full_text = "\n".join(joined_parts)

    def char_pos_to_sourceline(cpos: int) -> SourceLine:
        lo, hi = 0, len(char_to_line_idx) - 1
        best = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            if char_to_line_idx[mid][0] <= cpos:
                best = char_to_line_idx[mid][1]
                lo = mid + 1
            else:
                hi = mid - 1
        return lines[best]

    # Title
    titles = find_latex_command_args(full_text, ("title",))
    if titles:
        _, cpos, raw_title = titles[0]
        sl = char_pos_to_sourceline(cpos)
        ms.title = strip_latex_markup(raw_title)
        ms.title_line = sl.line_no

    # Abstract environment (or \abstract{...} macro fallback)
    m_abs = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", full_text, re.DOTALL)
    if m_abs:
        sl_start = char_pos_to_sourceline(m_abs.start())
        sl_end = char_pos_to_sourceline(m_abs.end())
        ms.abstract = m_abs.group(1).strip()
        ms.abstract_file = sl_start.file
        ms.abstract_start_line = sl_start.line_no
        start_idx = next((i for i, x in enumerate(lines) if x is sl_start), 0)
        end_idx = next((i for i, x in enumerate(lines) if x is sl_end), start_idx)
        ms.abstract_lines = lines[start_idx : end_idx + 1]
    else:
        abs_cmds = find_latex_command_args_with_spans(full_text, ("abstract",))
        if abs_cmds:
            _, s_cpos, e_cpos, raw_abs = abs_cmds[0]
            sl_start = char_pos_to_sourceline(s_cpos)
            sl_end = char_pos_to_sourceline(e_cpos)
            ms.abstract = raw_abs.strip()
            ms.abstract_file = sl_start.file
            ms.abstract_start_line = sl_start.line_no
            start_idx = next((i for i, x in enumerate(lines) if x is sl_start), 0)
            end_idx = next((i for i, x in enumerate(lines) if x is sl_end), start_idx)
            ms.abstract_lines = lines[start_idx : end_idx + 1]

    # Hierarchical Sections (parent section includes contiguous child subsections until next heading of level <= lvl)
    sec_cmds = ("chapter", "section", "subsection", "subsubsection")
    level_map = {"chapter": 1, "section": 2, "subsection": 3, "subsubsection": 4}
    sec_hits: list[tuple[int, str, int, SourceLine]] = []
    for cmd, cpos, arg in find_latex_command_args(full_text, sec_cmds):
        sl = char_pos_to_sourceline(cpos)
        idx = next((i for i, x in enumerate(lines) if x is sl), 0)
        sec_hits.append((idx, strip_latex_markup(arg), level_map[cmd], sl))

    sec_hits.sort(key=lambda x: x[0])
    for i, (line_idx, title, lvl, sl) in enumerate(sec_hits):
        next_idx = len(lines)
        for j in range(i + 1, len(sec_hits)):
            if sec_hits[j][2] <= lvl:
                next_idx = sec_hits[j][0]
                break
        span_lines = lines[line_idx:next_idx]
        ms.sections.append(
            SectionSpan(
                title=title,
                normalized=normalize_section_name(title),
                level=lvl,
                file=sl.file,
                start_line=sl.line_no,
                end_line=span_lines[-1].line_no if span_lines else sl.line_no,
                lines=span_lines,
            )
        )

    # Figures / Tables & Captions (track enclosing float environment instance)
    env_stack: list[tuple[str, int]] = []
    float_seq = 0
    env_open_re = re.compile(r"\\begin\{(figure|table|sidewaysfigure|sidewaystable)\*?\}")
    env_close_re = re.compile(r"\\end\{(figure|table|sidewaysfigure|sidewaystable)\*?\}")

    line_float_kind: dict[int, str] = {}
    line_float_id: dict[int, int] = {}
    for i, sl in enumerate(lines):
        if sl.in_code:
            continue
        for m in env_open_re.finditer(sl.text):
            float_seq += 1
            kind = "table" if "table" in m.group(1) else "figure"
            env_stack.append((kind, float_seq))
        if env_stack:
            line_float_kind[i] = env_stack[-1][0]
            line_float_id[i] = env_stack[-1][1]
        for _ in env_close_re.finditer(sl.text):
            if env_stack:
                env_stack.pop()

    for _, start_cpos, end_cpos, cap_raw in find_latex_command_args_with_spans(full_text, ("caption",)):
        sl = char_pos_to_sourceline(start_cpos)
        sl_end = char_pos_to_sourceline(end_cpos)
        lidx = next((i for i, x in enumerate(lines) if x is sl), 0)
        end_lidx = next((i for i, x in enumerate(lines) if x is sl_end), lidx)
        kind = line_float_kind.get(lidx, "figure")
        fid = line_float_id.get(lidx)
        # Check \label inside \caption{...} first; otherwise search forward within the same float environment
        lbl = ""
        m_inner = re.search(r"\\label\{([^}]+)\}", cap_raw)
        if m_inner:
            lbl = m_inner.group(1).strip()
        else:
            search_end = min(len(lines), end_lidx + 10)
            for j in range(end_lidx, search_end):
                if fid is not None and line_float_id.get(j) != fid:
                    break
                if j > end_lidx and re.search(r"\\(?:caption|section|subsection|chapter)\b", lines[j].text):
                    break
                ml = re.search(r"\\label\{([^}]+)\}", lines[j].text)
                if ml:
                    lbl = ml.group(1).strip()
                    break
        ms.captions.append(
            CaptionItem(
                kind=kind,
                text=strip_latex_markup(cap_raw),
                file=sl.file,
                line_no=sl.line_no,
                label=lbl,
            )
        )

    # Citations, labels, refs
    cite_re = re.compile(
        r"\\(?:cite|citep|citet|citealp|citealt|autocite|textcite|parencite|supercite|citenum)\*?(?:\[[^\]]*\])*\{([^}]+)\}"
    )
    label_re = re.compile(r"\\label\{([^}]+)\}")
    ref_re = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{([^}]+)\}")

    for sl in lines:
        if sl.in_code:
            continue
        for mc in cite_re.finditer(sl.text):
            raw_keys = mc.group(1)
            for k in raw_keys.split(","):
                key = k.strip()
                if key:
                    ms.citations.append(CitationOccurrence(key=key, file=sl.file, line_no=sl.line_no, raw=mc.group(0)))
        for ml in label_re.finditer(sl.text):
            lbl = ml.group(1).strip()
            ms.defined_labels.setdefault(lbl, []).append((sl.file, sl.line_no))
        for mr in ref_re.finditer(sl.text):
            for r in mr.group(1).split(","):
                ref_name = r.strip()
                if ref_name:
                    ms.referenced_labels.append((ref_name, sl.file, sl.line_no))

    return ms


_MD_CAPTION_NARRATIVE_START = re.compile(
    r"^(?:"
    r"(?:shows?|illustrates?|presents?|compares?|summarizes?|lists?|reports?|depicts?|plots?|displays?|"
    r"demonstrates?|gives?|provides?|confirms?|reveals?|indicates?|is|are|was|were|also|further)\b|"
    r"(?:展示|表明|给出|显示|比较|对比|列举|列出|汇总|说明|描绘|反映|呈现|中|是|为|还|进一步)"
    r")",
    re.IGNORECASE,
)


def parse_markdown_text(text: str, filename: str = "<input.md>") -> ParsedManuscript:
    """Parse a Markdown academic manuscript (supports Pandoc/Quarto [@key] citations and headings)."""
    text = text.lstrip("\ufeff")
    raw_lines = text.splitlines()
    lines: list[SourceLine] = []
    in_fence = False
    in_math = False
    in_frontmatter = False
    fm_title = ""
    fm_title_line = 0

    for idx, raw in enumerate(raw_lines, start=1):
        stripped = raw.strip()
        if idx == 1 and stripped == "---":
            in_frontmatter = True
            lines.append(SourceLine(text="", raw_text=raw, file=filename, line_no=idx, in_code=True))
            continue
        if in_frontmatter:
            lines.append(SourceLine(text="", raw_text=raw, file=filename, line_no=idx, in_code=True))
            if stripped in ("---", "..."):
                in_frontmatter = False
            else:
                m_fm = re.match(r"^title\s*:\s*(.+?)\s*$", stripped, re.IGNORECASE)
                if m_fm and not fm_title:
                    val = m_fm.group(1).strip()
                    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
                        val = val[1:-1].strip()
                    fm_title = val
                    fm_title_line = idx
            continue

        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            lines.append(SourceLine(text="", raw_text=raw, file=filename, line_no=idx, in_code=True))
            continue

        # Remove inline code spans first so `$$` in code never desynchronizes display-math tracking
        cleaned = "" if in_fence else re.sub(r"(`+)[^\n`]*?\1", " ", raw)

        line_in_math = in_math
        if not in_fence:
            dollar_pairs = len(re.findall(r"(?<!\\)\$\$", cleaned))
            if dollar_pairs > 0:
                line_in_math = True
                if dollar_pairs % 2 == 1:
                    in_math = not in_math

        lines.append(
            SourceLine(
                text=cleaned,
                raw_text=raw,
                file=filename,
                line_no=idx,
                in_code=in_fence,
                in_math=line_in_math,
            )
        )

    ms = ParsedManuscript(
        path=filename,
        format="markdown",
        title=fm_title,
        title_line=fm_title_line,
        lines=lines,
        included_files=[filename],
    )

    # Headings -> title & hierarchical sections
    heading_re = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
    headings: list[tuple[int, int, str, SourceLine]] = []
    for i, sl in enumerate(lines):
        if sl.in_code:
            continue
        m = heading_re.match(sl.raw_text.strip())
        if m:
            lvl = len(m.group(1))
            htitle = m.group(2).strip()
            norm_h = normalize_section_name(htitle)
            if lvl == 1 and not ms.title and norm_h not in ("abstract", "introduction", "methods", "results", "discussion", "conclusion", "references"):
                ms.title = htitle
                ms.title_line = sl.line_no
            headings.append((i, lvl, htitle, sl))

    for i, (line_idx, lvl, htitle, sl) in enumerate(headings):
        next_idx = len(lines)
        for j in range(i + 1, len(headings)):
            if headings[j][1] <= lvl:
                next_idx = headings[j][0]
                break
        span_lines = lines[line_idx + 1 : next_idx]
        norm = normalize_section_name(htitle)
        span = SectionSpan(
            title=htitle,
            normalized=norm,
            level=lvl,
            file=sl.file,
            start_line=sl.line_no,
            end_line=span_lines[-1].line_no if span_lines else sl.line_no,
            lines=span_lines,
        )
        ms.sections.append(span)
        if norm == "abstract" and not ms.abstract:
            ms.abstract = span.text.strip()
            ms.abstract_file = sl.file
            ms.abstract_start_line = sl.line_no
            ms.abstract_lines = span_lines

    # Markdown captions: ![Figure 1: ...](...) or formatted **Figure 1.** / Figure 1: / **图 1**： / 图 1：... / Table 1:
    img_cap_re = re.compile(r"!\[([^\]]+)\]\([^)]+\)")
    # Require explicit bold/italic emphasis OR caption punctuation (., :, ：, —, –) after the number;
    # allow zero whitespace after explicit punctuation (e.g. "图 1：阻抗谱") while still requiring whitespace otherwise.
    text_cap_re = re.compile(
        r"^\s*(?P<emph>\*\*|\*)?\s*(?:(?P<fig>Fig(?:ure)?\.?|图)\s*(?P<fnum>[0-9]+(?:-[0-9]+)?)|"
        r"(?P<tab>Table|表)\s*(?P<tnum>[0-9]+(?:-[0-9]+)?))"
        r"(?P<punct>\s*[\.:：—–])?(?P<close>\*\*|\*)?(?P<after_punct>\s*[\.:：—–])?(?P<sep>\s*)(?P<body>.+)$",
        re.IGNORECASE,
    )
    pandoc_cite_re = re.compile(r"\[([^\]]*(?<![A-Za-z0-9_.\-])(?:-)?@[A-Za-z][A-Za-z0-9_:\-\.]*[^\]]*)\]")
    key_re = re.compile(r"(?<![A-Za-z0-9_.\-])(?:-)?@([A-Za-z][A-Za-z0-9_:\-\.]*)")

    for sl in lines:
        if sl.in_code:
            continue
        for mi in img_cap_re.finditer(sl.raw_text):
            cap_text = mi.group(1).strip()
            mnum = re.search(r"(?:Fig(?:ure)?\.?|图)\s*([0-9]+(?:-[0-9]+)?)", cap_text, re.IGNORECASE)
            ms.captions.append(
                CaptionItem(
                    kind="figure",
                    text=cap_text,
                    file=sl.file,
                    line_no=sl.line_no,
                    number=mnum.group(1) if mnum else "",
                )
            )
        mt = text_cap_re.match(sl.raw_text)
        if mt and not sl.raw_text.lstrip().startswith("!["):
            has_emph = bool(mt.group("emph"))
            has_punct = bool(mt.group("punct") or mt.group("after_punct"))
            has_sep = bool(mt.group("sep"))
            is_zh_label = (mt.group("fig") == "图") or (mt.group("tab") == "表")
            body = mt.group("body").strip().strip("*")
            # English captions require explicit emphasis or punctuation; Chinese GB/T 7713 captions
            # commonly separate number and title by whitespace ("图 1 阻抗谱图") or full-width colon ("图 1：阻抗谱图").
            # Unpunctuated captions still require whitespace after the number so tokens like "Figure 1a" are not split.
            if (has_punct or has_sep) and (has_emph or has_punct or is_zh_label) and body and not _MD_CAPTION_NARRATIVE_START.match(body):
                if mt.group("fig"):
                    kind, num = "figure", mt.group("fnum")
                else:
                    kind, num = "table", mt.group("tnum")
                ms.captions.append(
                    CaptionItem(
                        kind=kind,
                        text=body,
                        file=sl.file,
                        line_no=sl.line_no,
                        number=num,
                    )
                )
        # Citations: Pandoc [@key1; -@key2] or LaTeX \cite{key} inside Markdown
        for mp in pandoc_cite_re.finditer(sl.text):
            for mk in key_re.finditer(mp.group(1)):
                ckey = mk.group(1).rstrip(".,;:")
                if ckey:
                    ms.citations.append(
                        CitationOccurrence(key=ckey, file=sl.file, line_no=sl.line_no, raw=mp.group(0))
                    )
        for mc in re.finditer(r"\\cite[a-z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}", sl.text):
            for k in mc.group(1).split(","):
                if k.strip():
                    ms.citations.append(
                        CitationOccurrence(key=k.strip(), file=sl.file, line_no=sl.line_no, raw=mc.group(0))
                    )

    return ms


def parse_manuscript(path: str | Path, allow_external_includes: bool = False) -> ParsedManuscript:
    """Auto-detect and parse a LaTeX (.tex), Markdown (.md/.qmd/.txt), or Word (.docx) manuscript."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Manuscript not found: {p}")
    ext = p.suffix.lower()
    if ext in (".tex", ".ltx"):
        return parse_latex_file(p, allow_external_includes=allow_external_includes)
    if ext == ".docx":
        from .docx_parser import parse_docx_file

        return parse_docx_file(p)
    return parse_markdown_text(p.read_text(encoding="utf-8-sig", errors="replace"), filename=str(p))

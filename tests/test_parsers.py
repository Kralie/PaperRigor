"""Unit tests for LaTeX and Markdown manuscript parsers."""

from __future__ import annotations

from pathlib import Path

from paperrigor.parsers import (
    parse_latex_file,
    parse_latex_text,
    parse_manuscript,
    parse_markdown_text,
    strip_latex_comment,
)


def test_strip_latex_comment_preserves_escaped_percent() -> None:
    assert strip_latex_comment(r"Efficiency rose by 18\% in tests % inline note") == r"Efficiency rose by 18\% in tests "
    assert strip_latex_comment(r"100\% accurate\\ % comment") == r"100\% accurate\\ "


def test_latex_recursive_input_and_cycle_guard(tmp_path: Path) -> None:
    sub = tmp_path / "sec_a.tex"
    main = tmp_path / "main.tex"
    sub.write_text(
        "\\section{Methods}\nText in included file \\cite{keyA}.\n\\input{main}\n",
        encoding="utf-8",
    )
    main.write_text(
        "\\title{Test Paper}\n\\begin{document}\n\\input{sec_a}\n\\end{document}\n",
        encoding="utf-8",
    )
    ms = parse_latex_file(main)
    assert len(ms.included_files) == 2
    assert any(c.key == "keyA" and "sec_a.tex" in c.file for c in ms.citations)


def test_latex_balanced_brace_caption_and_verbatim_skip() -> None:
    tex = r"""
\title{Flow Sensor Study}
\begin{document}
\begin{verbatim}
\cite{not_a_citation}
\end{verbatim}
\begin{figure}
\caption{Bridge voltage versus flow rate (\textbf{mean $\pm$ SD}, $n = 5$).}
\label{fig:bridge}
\end{figure}
See Fig.~\ref{fig:bridge} and \citep{alpha2022, beta2023}.
\end{document}
"""
    ms = parse_latex_text(tex, filename="sample.tex")
    keys = [c.key for c in ms.citations]
    assert "not_a_citation" not in keys
    assert keys == ["alpha2022", "beta2023"]
    assert len(ms.captions) == 1
    assert "mean" in ms.captions[0].text
    assert "fig:bridge" in ms.defined_labels
    assert any(lbl == "fig:bridge" for lbl, _, _ in ms.referenced_labels)


def test_markdown_frontmatter_fenced_code_and_citations() -> None:
    md = """---
title: Interfacial Impedance Characterization
---

# Abstract

Solid-state cells were tested at 25 C (n = 6).

```python
# [@ignored_code_cite]
print("revolutionary")
```

# 1 Introduction

Prior studies measured static wetting [@wang2022; @chen2023].

图 1 25 C 下的奈奎斯特阻抗图，实心圆点代表实测值。
"""
    ms = parse_markdown_text(md, filename="demo.md")
    assert ms.title == "Interfacial Impedance Characterization"
    keys = [c.key for c in ms.citations]
    assert keys == ["wang2022", "chen2023"]
    assert "ignored_code_cite" not in keys
    assert any(sl.in_code and "revolutionary" in sl.raw_text and sl.text == "" for sl in ms.lines)
    assert len(ms.captions) == 1
    assert ms.captions[0].number == "1"


def test_parse_manuscript_dispatches_by_extension() -> None:
    examples = Path(__file__).resolve().parents[1] / "examples"
    ms_tex = parse_manuscript(examples / "en_thermal_sensor" / "manuscript_clean.tex")
    ms_md = parse_manuscript(examples / "zh_battery_thesis" / "thesis_excerpt_clean.md")
    assert ms_tex.format == "latex"
    assert ms_md.format == "markdown"

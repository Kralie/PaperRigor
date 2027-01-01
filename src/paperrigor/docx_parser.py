"""Pure-stdlib Microsoft Word (.docx / OOXML) manuscript and advisor-comment parser.

Parses ordinary graduate-student Word manuscripts without any third-party
dependencies (Python Standard Library `zipfile` + `xml.etree.ElementTree` only):
- Extracts headings (`Heading1`..`Heading6`, Chinese `标题 1`..`标题 6`, `outlineLvl`),
  title, abstract, body paragraphs, tables, and figure/table captions into the
  standard `ParsedManuscript` representation so all 72 PaperRigor rules, CON-001..003,
  CIT-005, L0 audit-sheet, L1 metrics.json, L2 data_claims.csv, and recman bridge
  work seamlessly on `.docx`.
- Respects Word Track Changes (`w:ins` kept, `w:del` excluded from clean body text,
  while counting unaccepted insertions/deletions for reporting).
- Recognizes Pandoc `[@key]`, LaTeX `\\cite{key}`, and native Zotero/Mendeley Word
  CSL citation fields (`ADDIN ZOTERO_ITEM CSL_CITATION {...}`).
- Extracts Word margin comments (`word/comments.xml`) anchored to their exact
  commented text span, enclosing section, and 1-based paragraph number so advisor
  feedback converts directly into a revision tracker or response letter.
"""

from __future__ import annotations

import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import (
    CaptionItem,
    CitationOccurrence,
    ParsedManuscript,
    ParsedTable,
    SectionSpan,
    SourceLine,
)

# OOXML namespaces
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_W = f"{{{_W_NS}}}"

# Safety limits against zip bombs / malicious XML payloads
MAX_DOCX_BYTES = 25 * 1024 * 1024  # 25 MiB compressed file cap
MAX_XML_MEMBER_BYTES = 20 * 1024 * 1024  # 20 MiB single XML member cap

_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

_HEADING_STYLE_RE = re.compile(
    r"^(?:heading|标题|章标题|节标题|toc\s*heading)\s*([1-6])$",
    re.IGNORECASE,
)

_CAPTION_RE = re.compile(
    r"^\s*(?:(?P<fig>Fig(?:ure)?\.?|图)\s*(?P<fnum>[0-9]+(?:-[0-9]+)?)|"
    r"(?P<tab>Table|表)\s*(?P<tnum>[0-9]+(?:-[0-9]+)?))"
    r"(?P<punct>\s*[\.:：—–])?(?P<sep>\s*)(?P<body>.+)$",
    re.IGNORECASE,
)

_NARRATIVE_CAPTION_START = re.compile(
    r"^(?:shows?|illustrates?|presents?|compares?|summarizes?|lists?|reports?|depicts?|plots?|displays?|"
    r"demonstrates?|gives?|provides?|confirms?|reveals?|indicates?|is|are|was|were|also|further)\b|"
    r"^(?:展示|表明|给出|显示|比较|对比|列举|列出|汇总|说明|描绘|反映|呈现|中|是|为|还|进一步)",
    re.IGNORECASE,
)

_PANDOC_CITE_RE = re.compile(r"\[([^\]]*(?<![A-Za-z0-9_.\-])(?:-)?@[A-Za-z][A-Za-z0-9_:\-\.]*[^\]]*)\]")
_KEY_RE = re.compile(r"(?<![A-Za-z0-9_.\-])(?:-)?@([A-Za-z][A-Za-z0-9_:\-\.]*)")
_LATEX_CITE_RE = re.compile(r"\\cite[a-z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}")


@dataclass
class DocxComment:
    """A single Word margin comment extracted from `word/comments.xml`."""

    comment_id: str  # Normalized PaperRigor ID, e.g. ADV.1 or R1.1
    raw_id: str  # OOXML w:id attribute
    author: str
    date: str
    text: str
    anchor_text: str = ""
    section: str = ""
    paragraph_no: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "comment_id": self.comment_id,
            "raw_id": self.raw_id,
            "author": self.author,
            "date": self.date,
            "text": self.text,
            "anchor_text": self.anchor_text,
            "section": self.section,
            "paragraph_no": self.paragraph_no,
        }


def _safe_read_xml(zf: zipfile.ZipFile, member: str) -> ET.Element | None:
    """Read and safely parse an XML member inside a .docx ZIP archive."""
    try:
        info = zf.getinfo(member)
    except KeyError:
        return None
    if info.file_size > MAX_XML_MEMBER_BYTES:
        raise ValueError(
            f"OOXML member '{member}' exceeds the {MAX_XML_MEMBER_BYTES // (1024 * 1024)} MiB safety limit."
        )
    raw = zf.read(member)
    if len(raw) > MAX_XML_MEMBER_BYTES:
        raise ValueError(
            f"Decompressed OOXML member '{member}' exceeds the {MAX_XML_MEMBER_BYTES // (1024 * 1024)} MiB safety limit."
        )
    if _UNSAFE_XML_RE.search(raw[:4096]):
        raise ValueError(f"Refusing to parse OOXML member '{member}' containing DOCTYPE/ENTITY declarations.")
    return ET.fromstring(raw)


def _normalize_section_name(title: str) -> str:
    """Normalize section heading text matching PaperRigor's parser conventions."""
    low = title.strip().lower()
    low = re.sub(r"^(?:第[一二三四五六七八九十\d]+[章节]\s*|\d+(?:\.\d+)*\.?\s*)", "", low).strip()
    if any(k in low for k in ("abstract", "摘要")):
        return "abstract"
    if any(k in low for k in ("introduction", "background", "引言", "绪论", "背景")):
        return "introduction"
    if any(k in low for k in ("related work", "literature review", "相关工作", "文献综述")):
        return "related_work"
    if any(k in low for k in ("method", "material", "experimental", "setup", "protocol", "方法", "实验")):
        if "result" in low or "结果" in low:
            return "results"
        return "methods"
    if any(k in low for k in ("result", "finding", "evaluation", "结果")):
        if "discussion" in low or "讨论" in low:
            return "results_and_discussion"
        return "results"
    if any(k in low for k in ("discussion", "讨论")):
        return "discussion"
    if any(k in low for k in ("conclusion", "summary", "结论", "总结")):
        return "conclusion"
    if any(k in low for k in ("reference", "bibliography", "参考文献")):
        return "references"
    if any(k in low for k in ("acknowledg", "致谢")):
        return "acknowledgments"
    return re.sub(r"\s+", "_", re.sub(r"[^a-z0-9\u4e00-\u9fff\s]", "", low)).strip("_") or "section"


def _parse_styles_map(styles_root: ET.Element | None) -> tuple[dict[str, int], set[str], set[str]]:
    """Return (style_id -> heading_level, title_style_ids, caption_style_ids)."""
    heading_levels: dict[str, int] = {}
    title_styles: set[str] = {"title", "标题"}
    caption_styles: set[str] = {"caption", "题注"}

    if styles_root is None:
        return heading_levels, title_styles, caption_styles

    for st in styles_root.findall(f".//{_W}style"):
        sid = (st.get(f"{_W}styleId") or "").strip()
        if not sid:
            continue
        sid_low = sid.lower()
        name_el = st.find(f"{_W}name")
        sname = (name_el.get(f"{_W}val") or "").strip() if name_el is not None else ""
        sname_low = sname.lower()

        if sname_low == "title" or sid_low == "title":
            title_styles.add(sid_low)
        if "caption" in sname_low or "caption" in sid_low or "题注" in sname:
            caption_styles.add(sid_low)

        ppr = st.find(f"{_W}pPr")
        if ppr is not None:
            ol = ppr.find(f"{_W}outlineLvl")
            if ol is not None:
                val = ol.get(f"{_W}val")
                if val is not None and val.isdigit():
                    lvl = int(val) + 1
                    if 1 <= lvl <= 6:
                        heading_levels[sid_low] = lvl

        for candidate in (sname, sid):
            m = _HEADING_STYLE_RE.match(candidate.strip())
            if m:
                heading_levels[sid_low] = int(m.group(1))
                break

    return heading_levels, title_styles, caption_styles


def _extract_zotero_csl_keys(instr_text: str) -> list[str]:
    """Extract citation keys (or author-year / DOI fallback keys) from Zotero/Mendeley Word CSL JSON."""
    if "CSL_CITATION" not in instr_text and "ZOTERO_ITEM" not in instr_text:
        return []
    brace_idx = instr_text.find("{")
    if brace_idx < 0:
        return []
    raw_json = instr_text[brace_idx:].strip()
    # Trim trailing field flags after final closing brace
    last_brace = raw_json.rfind("}")
    if last_brace > 0:
        raw_json = raw_json[: last_brace + 1]
    try:
        payload = json.loads(raw_json)
    except Exception:
        return []
    items = payload.get("citationItems")
    if not isinstance(items, list):
        return []
    keys: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        idata = item.get("itemData") if isinstance(item.get("itemData"), dict) else {}
        ck = (
            idata.get("citation-key")
            or idata.get("citationKey")
            or item.get("citation-key")
            or ""
        )
        if isinstance(ck, str) and ck.strip():
            keys.append(ck.strip())
            continue
        # Fallback: first author surname + year from CSL itemData
        authors = idata.get("author")
        surname = ""
        if isinstance(authors, list) and authors and isinstance(authors[0], dict):
            surname = str(authors[0].get("family") or authors[0].get("literal") or "").strip()
            surname = re.sub(r"[^A-Za-z0-9]", "", surname).lower()
        year = ""
        issued = idata.get("issued")
        if isinstance(issued, dict):
            dp = issued.get("date-parts")
            if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                year = str(dp[0][0])
        if surname and year:
            keys.append(f"{surname}{year}")
        elif idata.get("DOI"):
            doi_clean = re.sub(r"[^A-Za-z0-9._\-]", "_", str(idata["DOI"]).strip())
            keys.append(f"doi:{doi_clean}")
        elif item.get("id") is not None:
            keys.append(f"zotero_{item['id']}")
    return keys


def _extract_paragraph_text_and_anchors(
    p_el: ET.Element,
    active_comment_ids: set[str],
    comment_anchors: dict[str, list[str]],
    comment_first_para: dict[str, int],
    para_no: int,
    stats: dict[str, int],
) -> tuple[str, list[tuple[str, str]]]:
    """Walk a Word paragraph element, extracting clean text, (Zotero key, display_text) pairs, and comment anchors."""
    parts: list[str] = []
    zotero_refs: list[tuple[str, str]] = []
    field_state: str | None = None  # None | "instr" | "display"
    cur_field_instr: list[str] = []
    cur_field_display: list[str] = []

    def _flush_field() -> None:
        nonlocal field_state
        if cur_field_instr:
            combined = "".join(cur_field_instr)
            disp = re.sub(r"[ \t]+", " ", "".join(cur_field_display)).strip()
            for seg in re.split(r"(?=ADDIN\s+(?:ZOTERO_ITEM|CSL_CITATION))", combined):
                for zk in _extract_zotero_csl_keys(seg):
                    zotero_refs.append((zk, disp))
        cur_field_instr.clear()
        cur_field_display.clear()
        field_state = None

    def _walk(node: ET.Element, deleted: bool = False) -> None:
        nonlocal field_state
        tag = node.tag

        if tag == f"{_W}del":
            stats["tracked_deletions"] += 1
            return
        if tag == f"{_W}ins":
            stats["tracked_insertions"] += 1
            for child in node:
                _walk(child, deleted=deleted)
            return

        if tag == f"{_W}commentRangeStart":
            cid = (node.get(f"{_W}id") or "").strip()
            if cid:
                active_comment_ids.add(cid)
                comment_first_para.setdefault(cid, para_no)
            return
        if tag == f"{_W}commentRangeEnd":
            cid = (node.get(f"{_W}id") or "").strip()
            if cid:
                active_comment_ids.discard(cid)
            return
        if tag == f"{_W}commentReference":
            cid = (node.get(f"{_W}id") or "").strip()
            if cid:
                comment_first_para.setdefault(cid, para_no)
            return

        if tag == f"{_W}fldChar":
            ftype = (node.get(f"{_W}fldCharType") or "").lower()
            if ftype == "begin":
                if field_state is not None:
                    _flush_field()
                field_state = "instr"
            elif ftype == "separate":
                if field_state == "instr":
                    field_state = "display"
            elif ftype == "end":
                _flush_field()
            return

        if tag == f"{_W}instrText":
            if node.text:
                cur_field_instr.append(node.text)
            return

        if tag == f"{_W}fldSimple":
            instr = node.get(f"{_W}instr") or ""
            simple_disp_parts: list[str] = []
            for tnode in node.iter(f"{_W}t"):
                if tnode.text:
                    simple_disp_parts.append(tnode.text)
            simple_disp = re.sub(r"[ \t]+", " ", "".join(simple_disp_parts)).strip()
            if instr:
                for seg in re.split(r"(?=ADDIN\s+(?:ZOTERO_ITEM|CSL_CITATION))", instr):
                    for zk in _extract_zotero_csl_keys(seg):
                        zotero_refs.append((zk, simple_disp))
            for child in node:
                _walk(child, deleted=deleted)
            return

        if tag == f"{_W}t" and not deleted and field_state != "instr":
            txt = node.text or ""
            if txt:
                parts.append(txt)
                if field_state == "display":
                    cur_field_display.append(txt)
                for cid in active_comment_ids:
                    comment_anchors.setdefault(cid, []).append(txt)
            return

        if tag == f"{_W}tab" and not deleted and field_state != "instr":
            parts.append(" ")
            return

        if tag in (f"{_W}br", f"{_W}cr") and not deleted and field_state != "instr":
            parts.append(" ")
            return

        for child in node:
            _walk(child, deleted=deleted)

    for child in p_el:
        _walk(child)
    if cur_field_instr:
        _flush_field()

    full_text = re.sub(r"[ \t]+", " ", "".join(parts)).strip()
    return full_text, zotero_refs


def _get_paragraph_style_info(
    p_el: ET.Element,
    heading_levels: dict[str, int],
    title_styles: set[str],
    caption_styles: set[str],
) -> tuple[int, bool, bool]:
    """Return (heading_level_or_0, is_title, is_caption) for a w:p element."""
    ppr = p_el.find(f"{_W}pPr")
    if ppr is None:
        return 0, False, False

    lvl = 0
    is_title = False
    is_caption = False

    ol = ppr.find(f"{_W}outlineLvl")
    if ol is not None:
        val = ol.get(f"{_W}val")
        if val is not None and val.isdigit():
            parsed = int(val) + 1
            if 1 <= parsed <= 6:
                lvl = parsed

    pst = ppr.find(f"{_W}pStyle")
    if pst is not None:
        sid = (pst.get(f"{_W}val") or "").strip().lower()
        if sid in title_styles:
            is_title = True
        if sid in caption_styles:
            is_caption = True
        if sid in heading_levels:
            lvl = heading_levels[sid]
        else:
            m = _HEADING_STYLE_RE.match(sid)
            if m:
                lvl = int(m.group(1))

    return lvl, is_title, is_caption


def _extract_comments_xml(
    comments_root: ET.Element | None,
    comment_anchors: dict[str, list[str]],
    comment_first_para: dict[str, int],
    para_to_section: dict[int, str],
) -> list[DocxComment]:
    """Parse word/comments.xml and merge with paragraph anchor ranges."""
    if comments_root is None:
        return []
    comments: list[DocxComment] = []
    author_counters: dict[str, int] = {}
    author_prefix_map: dict[str, str] = {}

    for c_el in comments_root.findall(f"{_W}comment"):
        raw_id = (c_el.get(f"{_W}id") or "").strip()
        author = (c_el.get(f"{_W}author") or "Advisor").strip() or "Advisor"
        date = (c_el.get(f"{_W}date") or "").strip()
        para_texts: list[str] = []
        for p in c_el.findall(f".//{_W}p"):
            t_parts = [t.text for t in p.findall(f".//{_W}t") if t.text]
            joined = "".join(t_parts).strip()
            if joined:
                para_texts.append(joined)
        body = " ".join(para_texts).strip()
        if not body:
            continue

        if author not in author_prefix_map:
            idx = len(author_prefix_map) + 1
            author_prefix_map[author] = f"R{idx}"
        pref = author_prefix_map[author]
        author_counters[pref] = author_counters.get(pref, 0) + 1
        norm_id = f"{pref}.{author_counters[pref]}"

        anchor = re.sub(r"\s+", " ", "".join(comment_anchors.get(raw_id, []))).strip()
        pno = comment_first_para.get(raw_id, 0)
        sec_title = para_to_section.get(pno, "")
        comments.append(
            DocxComment(
                comment_id=norm_id,
                raw_id=raw_id,
                author=author,
                date=date,
                text=body,
                anchor_text=anchor[:240],
                section=sec_title,
                paragraph_no=pno,
            )
        )
    return comments


def parse_docx_bytes(
    data: bytes,
    filename: str = "<input.docx>",
) -> tuple[ParsedManuscript, list[DocxComment], dict[str, Any]]:
    """Parse in-memory .docx bytes into (ParsedManuscript, DocxComments, metadata)."""
    if len(data) > MAX_DOCX_BYTES:
        raise ValueError(f"DOCX file exceeds {MAX_DOCX_BYTES // (1024 * 1024)} MiB safety limit.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Not a valid .docx (OOXML ZIP) file: {filename}") from exc

    with zf:
        doc_root = _safe_read_xml(zf, "word/document.xml")
        if doc_root is None:
            raise ValueError(f"Invalid .docx archive '{filename}': missing word/document.xml.")
        styles_root = _safe_read_xml(zf, "word/styles.xml")
        comments_root = _safe_read_xml(zf, "word/comments.xml")
        core_root = _safe_read_xml(zf, "docProps/core.xml")

    core_title = ""
    if core_root is not None:
        t_el = core_root.find(f".//{{{_DC_NS}}}title")
        if t_el is not None and t_el.text:
            core_title = t_el.text.strip()

    heading_levels, title_styles, caption_styles = _parse_styles_map(styles_root)
    body = doc_root.find(f"{_W}body")
    if body is None:
        raise ValueError(f"Invalid .docx archive '{filename}': missing w:body element.")

    lines: list[SourceLine] = []
    headings: list[tuple[int, int, str, SourceLine]] = []
    captions: list[CaptionItem] = []
    citations: list[CitationOccurrence] = []

    active_comments: set[str] = set()
    comment_anchors: dict[str, list[str]] = {}
    comment_first_para: dict[str, int] = {}
    para_to_section: dict[int, str] = {}
    stats = {"tracked_insertions": 0, "tracked_deletions": 0, "tables": 0, "zotero_fields": 0}

    ms_title = ""
    ms_title_line = 0
    current_section_title = ""
    line_no = 0

    def _collect_citations_from_line(txt: str, zkeys: list[tuple[str, str]], lno: int) -> None:
        for zk, disp in zkeys:
            stats["zotero_fields"] += 1
            citations.append(
                CitationOccurrence(key=zk, file=filename, line_no=lno, raw=disp or f"[Zotero:{zk}]")
            )
        for mp in _PANDOC_CITE_RE.finditer(txt):
            for mk in _KEY_RE.finditer(mp.group(1)):
                ckey = mk.group(1).rstrip(".,;:")
                if ckey:
                    citations.append(CitationOccurrence(key=ckey, file=filename, line_no=lno, raw=mp.group(0)))
        for mc in _LATEX_CITE_RE.finditer(txt):
            for k in mc.group(1).split(","):
                if k.strip():
                    citations.append(CitationOccurrence(key=k.strip(), file=filename, line_no=lno, raw=mc.group(0)))

    def _maybe_collect_caption(txt: str, is_caption_style: bool, lno: int) -> None:
        mt = _CAPTION_RE.match(txt)
        if not mt:
            return
        has_punct = bool(mt.group("punct"))
        has_sep = bool(mt.group("sep"))
        is_zh = (mt.group("fig") == "图") or (mt.group("tab") == "表")
        cap_body = (mt.group("body") or "").strip()
        if not cap_body:
            return
        if (is_caption_style or has_punct or is_zh) and (has_punct or has_sep) and not _NARRATIVE_CAPTION_START.match(cap_body):
            if mt.group("fig"):
                captions.append(CaptionItem(kind="figure", text=cap_body, file=filename, line_no=lno, number=mt.group("fnum") or ""))
            else:
                captions.append(CaptionItem(kind="table", text=cap_body, file=filename, line_no=lno, number=mt.group("tnum") or ""))

    parsed_tables: list[ParsedTable] = []

    for child in body:
        if child.tag == f"{_W}p":
            line_no += 1
            txt, zkeys = _extract_paragraph_text_and_anchors(
                child, active_comments, comment_anchors, comment_first_para, line_no, stats
            )
            hlvl, is_title, is_caption = _get_paragraph_style_info(child, heading_levels, title_styles, caption_styles)
            sl = SourceLine(text=txt, raw_text=txt, file=filename, line_no=line_no, in_code=False, in_math=False)
            lines.append(sl)

            if txt:
                if is_title and not ms_title:
                    ms_title = txt
                    ms_title_line = line_no
                elif hlvl > 0:
                    norm_h = _normalize_section_name(txt)
                    if hlvl == 1 and not ms_title and norm_h not in (
                        "abstract", "introduction", "methods", "results", "discussion", "conclusion", "references"
                    ):
                        ms_title = txt
                        ms_title_line = line_no
                    headings.append((len(lines) - 1, hlvl, txt, sl))
                    current_section_title = txt
                elif re.fullmatch(r"(?:Abstract|Introduction|Related Work|Methods?|Materials and Methods|Results?|Discussion|Conclusions?|References|摘要|引言|绪论|方法|实验方法|结果|讨论|结论|参考文献)\s*[:：]?", txt, re.IGNORECASE):
                    # Recognize plain bold/un-styled standard section headers common in student Word drafts
                    headings.append((len(lines) - 1, 2, txt.rstrip(":："), sl))
                    current_section_title = txt.rstrip(":：")
                else:
                    _maybe_collect_caption(txt, is_caption, line_no)
                _collect_citations_from_line(txt, zkeys, line_no)

            para_to_section[line_no] = current_section_title

        elif child.tag == f"{_W}tbl":
            stats["tables"] += 1
            tbl_idx = stats["tables"]
            tbl_start_line = line_no + 1
            tbl_rows: list[list[str]] = []
            tbl_row_spans: list[int] = []
            tbl_has_merged = False

            for tr in child.findall(f"{_W}tr"):
                row_cells: list[str] = []
                row_zkeys: list[tuple[str, str]] = []
                logical_span = 0
                for tc in tr.findall(f"{_W}tc"):
                    tc_pr = tc.find(f"{_W}tcPr")
                    cspan = 1
                    if tc_pr is not None:
                        gs = tc_pr.find(f"{_W}gridSpan")
                        if gs is not None:
                            gval = gs.get(f"{_W}val")
                            if gval and gval.isdigit() and int(gval) > 1:
                                cspan = int(gval)
                                tbl_has_merged = True
                        if tc_pr.find(f"{_W}vMerge") is not None:
                            tbl_has_merged = True
                    logical_span += cspan
                    cell_parts: list[str] = []
                    for p in tc.findall(f"{_W}p"):
                        ctxt, cz = _extract_paragraph_text_and_anchors(
                            p, active_comments, comment_anchors, comment_first_para, line_no + 1, stats
                        )
                        if ctxt:
                            cell_parts.append(ctxt)
                        row_zkeys.extend(cz)
                    row_cells.append(" ".join(cell_parts).strip())
                if any(row_cells):
                    line_no += 1
                    row_line = "| " + " | ".join(row_cells) + " |"
                    lines.append(SourceLine(text=row_line, raw_text=row_line, file=filename, line_no=line_no))
                    para_to_section[line_no] = current_section_title
                    _collect_citations_from_line(row_line, row_zkeys, line_no)
                    tbl_rows.append(row_cells)
                    tbl_row_spans.append(logical_span)

            if tbl_rows:
                # Bind nearest preceding table caption (within 3 paragraphs above table)
                bound_cap = ""
                bound_num = str(tbl_idx)
                for cap in reversed(captions):
                    if cap.kind == "table" and 0 <= (tbl_start_line - cap.line_no) <= 3:
                        bound_cap = cap.text
                        if cap.number:
                            bound_num = cap.number
                        break
                parsed_tables.append(
                    ParsedTable(
                        table_id=f"T{tbl_idx}",
                        number=bound_num,
                        caption=bound_cap,
                        headers=tbl_rows[0],
                        rows=tbl_rows[1:],
                        row_spans=tbl_row_spans,
                        has_merged_cells=tbl_has_merged,
                        file=filename,
                        line_start=tbl_start_line,
                        line_end=line_no,
                        source_format="docx",
                    )
                )

    if not ms_title:
        if core_title:
            ms_title = core_title
            ms_title_line = 1
        else:
            for sl in lines[:5]:
                if sl.text and len(sl.text) <= 220 and _normalize_section_name(sl.text) not in (
                    "abstract", "introduction", "methods", "results", "discussion", "conclusion", "references"
                ):
                    ms_title = sl.text
                    ms_title_line = sl.line_no
                    break

    ms = ParsedManuscript(
        path=filename,
        format="docx",
        title=ms_title,
        title_line=ms_title_line,
        lines=lines,
        captions=captions,
        tables=parsed_tables,
        citations=citations,
        included_files=[filename],
    )

    for i, (line_idx, lvl, htitle, sl) in enumerate(headings):
        next_idx = len(lines)
        for j in range(i + 1, len(headings)):
            if headings[j][1] <= lvl:
                next_idx = headings[j][0]
                break
        span_lines = lines[line_idx + 1 : next_idx]
        norm = _normalize_section_name(htitle)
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

    # Also detect single-paragraph "Abstract: ..." lead-in common in Word drafts
    if not ms.abstract:
        for sl in lines[:25]:
            m_abs = re.match(r"^(?:Abstract|摘要)\s*[:：]\s*(.+)$", sl.text, re.IGNORECASE)
            if m_abs and len(m_abs.group(1).strip()) >= 20:
                ms.abstract = m_abs.group(1).strip()
                ms.abstract_file = sl.file
                ms.abstract_start_line = sl.line_no
                ms.abstract_lines = [sl]
                break

    comments = _extract_comments_xml(comments_root, comment_anchors, comment_first_para, para_to_section)
    meta = {
        "paragraphs": len(lines),
        "sections": len(ms.sections),
        "tables": stats["tables"],
        "captions": len(captions),
        "citations": len(citations),
        "zotero_csl_citations": stats["zotero_fields"],
        "tracked_insertions": stats["tracked_insertions"],
        "tracked_deletions": stats["tracked_deletions"],
        "comments_count": len(comments),
    }
    return ms, comments, meta


def parse_docx_file(path: str | Path) -> ParsedManuscript:
    """Parse a local .docx file into a standard PaperRigor ParsedManuscript."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"DOCX manuscript not found: {p}")
    ms, _, _ = parse_docx_bytes(p.read_bytes(), filename=str(p))
    return ms


def extract_docx_comments(path_or_bytes: str | Path | bytes, filename: str = "<input.docx>") -> tuple[list[DocxComment], dict[str, Any]]:
    """Extract Word margin comments and document summary metadata from a .docx file or raw bytes."""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        _, comments, meta = parse_docx_bytes(bytes(path_or_bytes), filename=filename)
        return comments, meta
    p = Path(path_or_bytes)
    if not p.exists():
        raise FileNotFoundError(f"DOCX file not found: {p}")
    _, comments, meta = parse_docx_bytes(p.read_bytes(), filename=str(p))
    return comments, meta


def render_docx_as_plain_text(ms: ParsedManuscript) -> str:
    """Render a ParsedManuscript (including .docx) as readable plain text for previews/exports."""
    return "\n".join(sl.text for sl in ms.lines if sl.text.strip()) + "\n"

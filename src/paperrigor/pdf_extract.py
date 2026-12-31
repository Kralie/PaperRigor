"""Local page-aware PDF text & candidate-claim extractor (zero required dependencies).

Design philosophy:
- Zero third-party runtime dependencies required: includes a self-contained pure-stdlib
  PDF stream/page text extractor (uncompressed & FlateDecode streams, ToUnicode CMap,
  literal/hex strings, Tj/TJ operators) with strict size caps and zero subprocess calls.
- Optional transparent enhancement: if the user's Python environment already has `pypdf`
  installed, uses `pypdf` for broader font/encoding coverage while preserving exact
  page-number provenance; callers can force pure-stdlib mode (`prefer_stdlib=True`)
  for clean-room verification.
- Honest degradation: never emits silent gibberish for scanned/image-only or encrypted
  PDFs; explicitly reports `extraction_quality` ("good" | "partial" | "encrypted" |
  "scanned_or_unsupported") and actionable guidance (e.g., Zotero 7 Markdown export).
"""

from __future__ import annotations

import io
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .reading import ReadingCard, _split_academic_sentences, decode_academic_text

try:
    import pypdf as _PYPDF  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional runtime enhancement
    _PYPDF = None

MAX_PDF_BYTES = 25 * 1024 * 1024  # 25 MiB cap
MAX_STREAM_BYTES = 10 * 1024 * 1024  # 10 MiB decompressed stream cap
MAX_PDF_PAGES = 200


@dataclass
class PdfPage:
    """Extracted text for a single 1-based PDF page."""

    page_no: int
    text: str
    char_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_no": self.page_no,
            "char_count": self.char_count,
            "text": self.text,
        }


@dataclass
class PdfDocument:
    """Structured local PDF extraction result with explicit quality diagnostics."""

    source_name: str
    pages: list[PdfPage] = field(default_factory=list)
    backend: str = "stdlib"
    extraction_quality: str = "good"  # good | partial | encrypted | scanned_or_unsupported
    warnings: list[str] = field(default_factory=list)
    total_pages: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_name": self.source_name,
            "backend": self.backend,
            "extraction_quality": self.extraction_quality,
            "total_pages": self.total_pages,
            "extracted_pages": len([p for p in self.pages if p.char_count > 0]),
            "total_chars": sum(p.char_count for p in self.pages),
            "warnings": self.warnings,
            "pages": [p.to_dict() for p in self.pages],
        }


# ---------------------------------------------------------------------------
# Pure-stdlib PDF object & text-stream parser
# ---------------------------------------------------------------------------

_OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)endobj", re.DOTALL)
_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\n?endstream", re.DOTALL)
_REF_RE = re.compile(rb"(\d+)\s+\d+\s+R\b")


def _safe_inflate(raw_stream: bytes) -> bytes:
    """Decompress a FlateDecode stream with strict memory cap."""
    d = zlib.decompressobj()
    out = d.decompress(raw_stream, MAX_STREAM_BYTES + 1)
    if len(out) > MAX_STREAM_BYTES:
        raise ValueError("Decompressed PDF stream exceeds safety cap.")
    return out


def _decode_pdf_literal(raw: bytes) -> str:
    """Decode a PDF literal string (...) handling escapes and octal codes."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 92 and i + 1 < n:  # backslash
            nxt = raw[i + 1]
            esc_map = {
                ord("n"): 10,
                ord("r"): 13,
                ord("t"): 9,
                ord("b"): 8,
                ord("f"): 12,
                ord("("): 40,
                ord(")"): 41,
                ord("\\"): 92,
            }
            if nxt in esc_map:
                out.append(esc_map[nxt])
                i += 2
                continue
            if nxt in (10, 13):  # line continuation
                i += 2
                if nxt == 13 and i < n and raw[i] == 10:
                    i += 1
                continue
            if 48 <= nxt <= 55:  # octal \ddd
                oct_digits = bytes([nxt])
                j = i + 2
                while j < min(n, i + 4) and 48 <= raw[j] <= 55:
                    oct_digits += bytes([raw[j]])
                    j += 1
                out.append(int(oct_digits, 8) & 0xFF)
                i = j
                continue
            out.append(nxt)
            i += 2
            continue
        out.append(b)
        i += 1

    if len(out) >= 2 and out[0] == 0xFE and out[1] == 0xFF:
        return bytes(out[2:]).decode("utf-16-be", errors="replace")
    try:
        return bytes(out).decode("utf-8")
    except UnicodeDecodeError:
        return bytes(out).decode("latin-1", errors="replace")


def _parse_tounicode_cmap(stream_bytes: bytes) -> dict[int, str]:
    """Parse minimal bfchar and bfrange mappings from a PDF ToUnicode CMap stream."""
    cmap: dict[int, str] = {}
    text = stream_bytes.decode("latin-1", errors="ignore")
    for m in re.finditer(r"beginbfchar(.*?)endbfchar", text, re.DOTALL):
        for pair in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", m.group(1)):
            code = int(pair.group(1), 16)
            val_bytes = bytes.fromhex(pair.group(2) if len(pair.group(2)) % 2 == 0 else "0" + pair.group(2))
            try:
                cmap[code] = val_bytes.decode("utf-16-be") if len(val_bytes) >= 2 else val_bytes.decode("latin-1")
            except UnicodeDecodeError:
                pass
    for m in re.finditer(r"beginbfrange(.*?)endbfrange", text, re.DOTALL):
        for rng in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", m.group(1)):
            start = int(rng.group(1), 16)
            end = int(rng.group(2), 16)
            dst_start = int(rng.group(3), 16)
            if 0 <= end - start <= 512:
                for offset in range(end - start + 1):
                    try:
                        cmap[start + offset] = chr(dst_start + offset)
                    except ValueError:
                        pass
    return cmap


def _decode_pdf_hex(hex_bytes: bytes, cmap: dict[int, str]) -> str:
    clean = re.sub(rb"\s+", b"", hex_bytes).decode("ascii", errors="ignore")
    if not clean:
        return ""
    if len(clean) % 2 == 1:
        clean += "0"
    try:
        raw = bytes.fromhex(clean)
    except ValueError:
        return ""
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    if cmap:
        # Try 2-byte codes first if keys > 255 exist
        two_byte = any(k > 0xFF for k in cmap)
        if two_byte and len(raw) % 2 == 0:
            chars = []
            for i in range(0, len(raw), 2):
                code = (raw[i] << 8) | raw[i + 1]
                chars.append(cmap.get(code, ""))
            if any(chars):
                return "".join(chars)
        chars = [cmap.get(b, chr(b) if 32 <= b < 127 else "") for b in raw]
        if any(chars):
            return "".join(chars)
    return raw.decode("latin-1", errors="replace")


def _extract_text_from_content_stream(stream_bytes: bytes, cmap: dict[int, str]) -> str:
    """Extract readable text from PDF BT...ET content stream operators."""
    lines: list[str] = []
    cur: list[str] = []

    def _flush() -> None:
        if cur:
            s = re.sub(r"[ \t]+", " ", "".join(cur)).strip()
            if s:
                lines.append(s)
            cur.clear()

    # Tokenize inside BT ... ET blocks
    for bt in re.finditer(rb"\bBT\b(.*?)\bET\b", stream_bytes, re.DOTALL):
        block = bt.group(1)
        i = 0
        n = len(block)
        operands: list[tuple[str, Any]] = []

        while i < n:
            b = block[i]
            if b in (9, 10, 12, 13, 32):
                i += 1
                continue
            if b == 37:  # % comment
                nl = block.find(b"\n", i)
                i = n if nl < 0 else nl + 1
                continue
            if b == 40:  # ( literal string
                depth = 1
                j = i + 1
                buf = bytearray()
                while j < n and depth > 0:
                    ch = block[j]
                    if ch == 92 and j + 1 < n:
                        buf.append(ch)
                        buf.append(block[j + 1])
                        j += 2
                        continue
                    if ch == 40:
                        depth += 1
                    elif ch == 41:
                        depth -= 1
                        if depth == 0:
                            j += 1
                            break
                    buf.append(ch)
                    j += 1
                operands.append(("str", _decode_pdf_literal(bytes(buf))))
                i = j
                continue
            if b == 60:  # < hex string or << dict
                if i + 1 < n and block[i + 1] == 60:
                    i += 2
                    continue
                end = block.find(b">", i + 1)
                if end < 0:
                    break
                operands.append(("str", _decode_pdf_hex(block[i + 1 : end], cmap)))
                i = end + 1
                continue
            if b == 91:  # [ TJ array
                j = i + 1
                arr_parts: list[str] = []
                while j < n and block[j] != 93:
                    cb = block[j]
                    if cb in (9, 10, 12, 13, 32):
                        j += 1
                        continue
                    if cb == 40:
                        depth = 1
                        k = j + 1
                        buf = bytearray()
                        while k < n and depth > 0:
                            ch = block[k]
                            if ch == 92 and k + 1 < n:
                                buf.append(ch)
                                buf.append(block[k + 1])
                                k += 2
                                continue
                            if ch == 40:
                                depth += 1
                            elif ch == 41:
                                depth -= 1
                                if depth == 0:
                                    k += 1
                                    break
                            buf.append(ch)
                            k += 1
                        arr_parts.append(_decode_pdf_literal(bytes(buf)))
                        j = k
                        continue
                    if cb == 60:
                        end = block.find(b">", j + 1)
                        if end < 0:
                            j = n
                            break
                        arr_parts.append(_decode_pdf_hex(block[j + 1 : end], cmap))
                        j = end + 1
                        continue
                    # Numeric kerning adjustment
                    k = j
                    while k < n and block[k] not in (9, 10, 12, 13, 32, 40, 60, 93):
                        k += 1
                    num_tok = block[j:k]
                    try:
                        kern = float(num_tok)
                        if kern <= -120 and arr_parts and not arr_parts[-1].endswith(" "):
                            arr_parts.append(" ")
                    except ValueError:
                        pass
                    j = k
                operands.append(("arr", "".join(arr_parts)))
                i = j + 1 if j < n else n
                continue

            # Read number, name, or operator token
            j = i
            while j < n and block[j] not in (9, 10, 12, 13, 32, 40, 41, 60, 62, 91, 93, 37):
                j += 1
            tok = block[i:j].decode("latin-1", errors="ignore")
            i = j if j > i else i + 1

            if tok in ("Tj", "'", '"'):
                if tok in ("'", '"'):
                    _flush()
                for kind, val in reversed(operands):
                    if kind == "str":
                        cur.append(val)
                        break
                operands.clear()
            elif tok == "TJ":
                for kind, val in reversed(operands):
                    if kind in ("arr", "str"):
                        cur.append(val)
                        break
                operands.clear()
            elif tok in ("Td", "TD", "T*", "Tm"):
                if cur:
                    _flush()
                operands.clear()
            elif tok in ("Tf", "TL", "Tc", "Tw", "Tz", "Ts", "Tr"):
                operands.clear()
            else:
                operands.append(("tok", tok))
        _flush()

    cleaned = "\n".join(lines)
    # Fix soft-hyphen line breaks
    cleaned = re.sub(r"-\n([a-z])", r"\1", cleaned)
    return cleaned.strip()


def _extract_pdf_stdlib(data: bytes, source_name: str) -> PdfDocument:
    """Extract PDF pages purely via Python stdlib."""
    if not data.lstrip().startswith(b"%PDF-"):
        raise ValueError(f"File '{source_name}' does not start with a valid %PDF- header.")

    if re.search(rb"/Encrypt\b", data):
        return PdfDocument(
            source_name=source_name,
            pages=[],
            backend="stdlib",
            extraction_quality="encrypted",
            warnings=[
                "PDF appears to be encrypted/password-protected. Decrypt locally or export annotations from Zotero 7 to Markdown."
            ],
            total_pages=0,
        )

    objects: dict[int, bytes] = {}
    for m in _OBJ_RE.finditer(data):
        obj_num = int(m.group(1))
        objects[obj_num] = m.group(3)

    # Collect any ToUnicode CMaps globally for fallback decoding
    merged_cmap: dict[int, str] = {}
    for obj_body in objects.values():
        sm = _STREAM_RE.search(obj_body)
        if not sm:
            continue
        raw_s = sm.group(1)
        if b"/FlateDecode" in obj_body:
            try:
                raw_s = _safe_inflate(raw_s)
            except Exception:
                continue
        if b"beginbfchar" in raw_s or b"beginbfrange" in raw_s:
            merged_cmap.update(_parse_tounicode_cmap(raw_s))

    # Locate Page objects (not Pages tree nodes)
    page_objs: list[tuple[int, bytes]] = []
    for obj_num, body in sorted(objects.items()):
        if re.search(rb"/Type\s*/Page\b(?!s)", body):
            page_objs.append((obj_num, body))

    # Respect /Kids ordering from /Type /Pages if available
    ordered_page_nums: list[int] = []
    page_num_set = {num for num, _ in page_objs}
    for obj_num, body in sorted(objects.items()):
        if re.search(rb"/Type\s*/Pages\b", body):
            km = re.search(rb"/Kids\s*\[(.*?)\]", body, re.DOTALL)
            if km:
                for rm in _REF_RE.finditer(km.group(1)):
                    ref = int(rm.group(1))
                    if ref in page_num_set and ref not in ordered_page_nums:
                        ordered_page_nums.append(ref)
    for num, _ in page_objs:
        if num not in ordered_page_nums:
            ordered_page_nums.append(num)

    pages: list[PdfPage] = []
    warnings: list[str] = []
    unsupported_filters: set[str] = set()

    for page_idx, pnum in enumerate(ordered_page_nums[:MAX_PDF_PAGES], start=1):
        pbody = objects[pnum]
        content_refs: list[int] = []
        m_arr = re.search(rb"/Contents\s*\[(.*?)\]", pbody, re.DOTALL)
        if m_arr:
            content_refs = [int(r.group(1)) for r in _REF_RE.finditer(m_arr.group(1))]
        else:
            m_one = re.search(rb"/Contents\s+(\d+)\s+\d+\s+R\b", pbody)
            if m_one:
                content_refs = [int(m_one.group(1))]

        page_chunks: list[str] = []
        for cref in content_refs:
            cbody = objects.get(cref, b"")
            sm = _STREAM_RE.search(cbody)
            if not sm:
                continue
            raw_s = sm.group(1)
            if b"/FlateDecode" in cbody:
                try:
                    raw_s = _safe_inflate(raw_s)
                except Exception:
                    warnings.append(f"Page {page_idx}: failed to decompress FlateDecode content stream.")
                    continue
            elif b"/Filter" in cbody:
                for flt in (b"/ASCII85Decode", b"/LZWDecode", b"/DCTDecode", b"/JPXDecode", b"/JBIG2Decode"):
                    if flt in cbody:
                        unsupported_filters.add(flt.decode("ascii"))
                continue
            txt = _extract_text_from_content_stream(raw_s, merged_cmap)
            if txt:
                page_chunks.append(txt)

        page_text = "\n".join(page_chunks).strip()
        pages.append(PdfPage(page_no=page_idx, text=page_text, char_count=len(page_text)))

    if len(ordered_page_nums) > MAX_PDF_PAGES:
        warnings.append(f"PDF truncated at {MAX_PDF_PAGES} pages (total {len(ordered_page_nums)} pages).")
    if unsupported_filters:
        warnings.append(f"Skipped unsupported stream filter(s): {', '.join(sorted(unsupported_filters))}.")

    return _finalize_pdf_doc(
        source_name=source_name,
        pages=pages,
        total_pages=len(ordered_page_nums),
        backend="stdlib",
        warnings=warnings,
    )


def _finalize_pdf_doc(
    *,
    source_name: str,
    pages: list[PdfPage],
    total_pages: int,
    backend: str,
    warnings: list[str],
) -> PdfDocument:
    """Assess extraction quality honestly so scanned/garbled PDFs are never silently trusted."""
    total_chars = sum(p.char_count for p in pages)
    all_text = "\n".join(p.text for p in pages if p.text)
    readable_chars = len(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]", all_text))
    readable_ratio = (readable_chars / max(1, len(re.sub(r"\s+", "", all_text)))) if all_text else 0.0
    non_empty_pages = sum(1 for p in pages if p.char_count >= 25)

    if total_chars < 40 or readable_ratio < 0.45:
        quality = "scanned_or_unsupported"
        warnings.append(
            "Low extractable text yield (likely a scanned image PDF, custom CID-encoded font, or complex stream). "
            "Export highlights from Zotero 7 to Markdown or paste key passages directly for accurate decoding."
        )
    elif total_pages > 0 and non_empty_pages < max(1, int(total_pages * 0.5)):
        quality = "partial"
        warnings.append(
            f"Text extracted from {non_empty_pages}/{total_pages} page(s); verify missing pages directly in your PDF reader."
        )
    else:
        quality = "good"

    return PdfDocument(
        source_name=source_name,
        pages=pages,
        backend=backend,
        extraction_quality=quality,
        warnings=warnings,
        total_pages=total_pages or len(pages),
    )


def extract_pdf_bytes(
    data: bytes,
    source_name: str = "<input.pdf>",
    *,
    prefer_stdlib: bool = False,
) -> PdfDocument:
    """Extract page-by-page text from PDF bytes locally."""
    if len(data) > MAX_PDF_BYTES:
        raise ValueError(f"PDF file exceeds {MAX_PDF_BYTES // (1024 * 1024)} MiB safety limit.")
    if not data.lstrip().startswith(b"%PDF-"):
        raise ValueError(f"File '{source_name}' is not a valid PDF (missing %PDF- header).")

    if _PYPDF is not None and not prefer_stdlib:
        try:
            reader = _PYPDF.PdfReader(io.BytesIO(data))
            if getattr(reader, "is_encrypted", False):
                return PdfDocument(
                    source_name=source_name,
                    pages=[],
                    backend="pypdf",
                    extraction_quality="encrypted",
                    warnings=[
                        "PDF is encrypted/password-protected. Decrypt locally or export Zotero 7 Markdown annotations."
                    ],
                    total_pages=0,
                )
            total_pages = len(reader.pages)
            pages: list[PdfPage] = []
            warnings: list[str] = []
            for idx, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
                raw_txt = page.extract_text() or ""
                clean_txt = re.sub(r"-\n([a-z])", r"\1", raw_txt).strip()
                pages.append(PdfPage(page_no=idx, text=clean_txt, char_count=len(clean_txt)))
            if total_pages > MAX_PDF_PAGES:
                warnings.append(f"PDF truncated at {MAX_PDF_PAGES} pages (total {total_pages} pages).")
            doc = _finalize_pdf_doc(
                source_name=source_name,
                pages=pages,
                total_pages=total_pages,
                backend="pypdf",
                warnings=warnings,
            )
            if doc.extraction_quality != "scanned_or_unsupported":
                return doc
            # Fall back to stdlib if pypdf yielded nothing on minimal synthetic streams
        except Exception:
            pass

    return _extract_pdf_stdlib(data, source_name)


def extract_pdf_file(path: str | Path, *, prefer_stdlib: bool = False) -> PdfDocument:
    """Extract page-by-page text from a local PDF file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"PDF file not found: {p}")
    return extract_pdf_bytes(p.read_bytes(), source_name=str(p), prefer_stdlib=prefer_stdlib)


# ---------------------------------------------------------------------------
# Page-anchored candidate claim extraction for graduate deep-reading
# ---------------------------------------------------------------------------

_QUANT_CUE_RE = re.compile(
    r"(?:\bn\s*=\s*\d+|\bp\s*[<=>≤≥]\s*0?\.\d+|\bR\s*(?:\^?2|²)\s*=|"
    r"\d+(?:\.\d+)?\s*(?:±|\+/-)\s*\d+(?:\.\d+)?|"
    r"\d+(?:\.\d+)?\s*%|"
    r"\b\d+(?:\.\d+)?\s*(?:ms|s|Hz|kHz|MHz|GHz|mV|uV|µV|V|mA|uA|µA|nm|µm|mm|cm|mg|g|kg|°C|K)\b)",
    re.IGNORECASE,
)

_CAVEAT_CUE_RE = re.compile(
    r"\b(?:limitation|limitations|caveat|however|although|whereas|only\s+(?:in|under|for|at)|"
    r"in\s+vitro|benchtop|preliminary|pilot|small\s+sample|remains?\s+to\s+be|"
    r"future\s+(?:work|studies)|cannot\s+rule\s+out|not\s+statistically\s+significant)\b|"
    r"(?:局限|不足|仅适用于|尚待验证|小样本|初步结果)",
    re.IGNORECASE,
)


def _infer_citekey_from_filename(source_name: str) -> str:
    stem = Path(source_name).stem
    clean = re.sub(r"[^A-Za-z0-9_\-]", "_", stem).strip("_")
    return clean[:48] if clean else "pdf_paper"


def extract_pdf_reading_cards(
    pdf_doc: PdfDocument,
    *,
    citekey: str = "",
    title: str = "",
    max_cards: int = 30,
) -> list[ReadingCard]:
    """Extract page-anchored candidate claims and caveats from a parsed PdfDocument.

    Every extracted card retains verbatim sentence text and exact 1-based page number (`p. N`).
    """
    ck = citekey.strip() or _infer_citekey_from_filename(pdf_doc.source_name)
    inferred_title = title.strip()
    if not inferred_title and pdf_doc.pages and pdf_doc.pages[0].text:
        first_line = next((ln.strip() for ln in pdf_doc.pages[0].text.splitlines() if len(ln.strip()) >= 12), "")
        inferred_title = first_line[:160]

    candidates: list[tuple[int, int, ReadingCard]] = []  # (priority_score, page_no, card)
    seen_quotes: set[str] = set()

    for page in pdf_doc.pages:
        if not page.text.strip():
            continue
        # Join wrapped lines within paragraphs while preserving blank-line breaks
        normalized_text = re.sub(r"(?<!\n)\n(?!\n)", " ", page.text)
        for line_idx, sent in _split_academic_sentences(normalized_text):
            sent_clean = re.sub(r"\s+", " ", sent).strip()
            if len(sent_clean) < 28 or len(sent_clean) > 420:
                continue
            key_norm = sent_clean.lower()
            if key_norm in seen_quotes:
                continue

            dec = decode_academic_text(sent_clean, target_name=pdf_doc.source_name)
            if not dec["sentences"]:
                continue
            sd = dec["sentences"][0]
            ep_level = sd["epistemic_level"]
            has_quant = bool(_QUANT_CUE_RE.search(sent_clean))
            has_caveat = bool(_CAVEAT_CUE_RE.search(sent_clean))
            has_alerts = bool(sd["findings"])
            has_scope = bool(sd["scope_and_syntax_cues"])

            # Keep informative scientific sentences (epistemic claim, quantitative finding, caveat, or boundary trap)
            score = 0
            if ep_level != "NEUTRAL":
                score += 3
            if has_quant:
                score += 2
            if has_caveat:
                score += 2
            if has_alerts:
                score += 3
            if has_scope:
                score += 1
            if score < 2:
                continue

            seen_quotes.add(key_norm)
            alerts = [f"{f['rule_id']}[{f['severity']}]: {f['message']}" for f in sd["findings"]]
            caveats: list[str] = []
            if has_caveat:
                caveats.append("Contains explicit limitation/scope qualifier")

            card = ReadingCard(
                citekey=ck,
                quote=sent_clean,
                epistemic_level=ep_level,
                claim_layer=sd["claim_layer"],
                page=f"p. {page.page_no}",
                layer=2,
                title=inferred_title,
                source_file=pdf_doc.source_name,
                line_no=line_idx,
                scope_conditions=list(sd["scope_and_syntax_cues"]),
                caveats=caveats,
                boundary_alerts=alerts,
                has_direct_quote=True,
            )
            candidates.append((score, page.page_no, card))

    # Preserve document page order after selecting top-scoring candidates if exceeding max_cards
    if len(candidates) > max_cards:
        top = sorted(candidates, key=lambda item: (-item[0], item[1]))[:max_cards]
        top.sort(key=lambda item: item[1])
        return [c for _, _, c in top]
    return [c for _, _, c in candidates]

# Licensing, Attribution & Noncommercial Compliance Guide

**Maintainer**: Kralie (`https://github.com/Kralie`)  
**Repository**: `https://github.com/Kralie/PaperRigor`  
**Model**: **Source-Available / Noncommercial** (*not* OSI-approved open source)

---

## 1. Dual-Scope Noncommercial Licensing Model

PaperRigor is published as **source-available, noncommercial** software and educational material so that graduate students, academic labs, universities, and public research institutions can use, inspect, learn from, and adapt it free of charge—while restricting commercial monetization without a separate license from the maintainer (**Kralie**).

Because both licenses below restrict commercial use, **PaperRigor is NOT OSI-approved open source** (it does not satisfy Open Source Definition Clause 6: "No Discrimination Against Fields of Endeavor").

| Repository Scope | Official License | SPDX Identifier | Canonical File & URL |
| :--- | :--- | :--- | :--- |
| **Original Software** (`src/paperrigor/`, `tests/`, `pyproject.toml`, `.github/workflows/`, generated templates) | **PolyForm Noncommercial License 1.0.0** | `PolyForm-Noncommercial-1.0.0` | [`LICENSE`](../LICENSE) · https://polyformproject.org/licenses/noncommercial/1.0.0 |
| **Original Educational & Non-Code Content** (`docs/`, `examples/`, `README*.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `skills/`, `.agents/skills/`, and standalone educational text excerpted from `reading_bank.py` / `phrasebank.py`) | **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International** | `CC-BY-NC-SA-4.0` | [`LICENSE-DOCS`](../LICENSE-DOCS) · https://creativecommons.org/licenses/by-nc-sa/4.0/ |
| **Required Notice & Scope Map** | Required PolyForm notice preservation | — | [`NOTICE`](../NOTICE) |
| **Third-Party Ecosystems, APIs, Specs & Literature** | **Original upstream licenses preserved (never relicensed)** | Various (`PSF-2.0`, `MIT`, `CC0-1.0`, etc.) | [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) |

### Plain-Language Summary (Informational Only — Legal Texts Govern)

- **Permitted at No Cost**:
  - Personal study, thesis/manuscript preparation, research, and experimentation without anticipated commercial application.
  - Use by universities, educational institutions, public research organizations, charitable/nonprofit organizations, public health/safety organizations, environmental protection organizations, and government institutions (under PolyForm Noncommercial 1.0.0's explicit *Noncommercial Organizations* clause).
  - Noncommercial educational redistribution and adaptation of `docs/` and `examples/` under CC BY-NC-SA 4.0, provided you give attribution to **Kralie (`Kralie/PaperRigor`)**, indicate changes, keep it noncommercial, and share adaptations under CC BY-NC-SA 4.0.
- **Not Permitted Without a Separate Written License from Kralie**:
  - Selling PaperRigor (or hosted SaaS/API wrappers around PaperRigor), bundling it into paid commercial writing/editing/AI products, or using it for commercial for-profit business operations.
  - Stripping [`LICENSE`](../LICENSE), [`LICENSE-DOCS`](../LICENSE-DOCS), or the `Required Notice:` line in [`NOTICE`](../NOTICE) when redistributing copies or modifications.
- **Commercial Licensing Inquiries**: Contact **Kralie** by opening an inquiry at `https://github.com/Kralie/PaperRigor/issues`.

---

## 2. Dependency & Supply-Chain Compliance (Zero Relicensing of Third-Party Works)

- **Zero third-party runtime dependencies**: Only the **Python 3.10+ Standard Library** (`PSF-2.0`, not vendored) is used at runtime (`argparse`, `csv`, `decimal`, `html`, `http.server`, `json`, `os`, `pathlib`, `re`, `sys`, `tempfile`, `tomllib` on 3.11+ with stdlib TOML fallback on 3.10, plus lazy-imported `urllib.request`/`urllib.parse`/`urllib.error` strictly inside `registry.py` when `--verify-online` is explicitly requested).
- **Build & optional test tools (not vendored)**: Installing the prebuilt universal wheel (`paperrigor-0.8.1-py3-none-any.whl`) via `pip install --no-index --no-deps` or running directly via `PYTHONPATH=src python3 -m paperrigor` needs no build tools at all. Building from source uses `setuptools>=77.0` (MIT, for PEP 639 `license` / `license-files` metadata), and running tests uses `pytest>=8.0` (MIT). Neither package is vendored or relicensed.
- **Browser UI assets**: `webapp.py` renders self-contained HTML/CSS/JS using system fonts only—no third-party JavaScript frameworks, icon packs, or external CDN links.
- **Third-party inventory**: See [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) for the complete item-by-item preservation table covering external APIs (Crossref, OpenAlex), open standards (MCP, Agent Skills, SARIF 2.1.0, JSON-RPC 2.0), public publisher guidelines, and cited academic literature.

---

## 3. Verified Local-First & Opt-In Network Data-Flow Boundaries

Graduate manuscripts, reading notes, and peer-review responses are sensitive unpublished works. Rather than promising absolute zero privacy risk (which also depends on your operating system, browser extensions, file sync clients, host access controls, and any external AI assistant you choose to connect), PaperRigor documents and verifies its concrete runtime data flow:

1. **Default Local-First Isolation (AST-Verified)**: An automated AST test in `tests/test_v030_regressions.py` inspects every Python module under `src/paperrigor/` and enforces zero network, socket, subprocess, or dynamic-import calls (`urllib`, `http.client`, `requests`, `socket`, `ssl`, `subprocess`, `asyncio`, `importlib`, `__import__`, `httpx`, `aiohttp`) across all modules **except** stdlib `urllib` strictly confined inside `src/paperrigor/registry.py`. Package initialization (`import paperrigor`) and all default commands (`check`, `data`, `bridge`, `read`, `bib` without `--verify-online`, `evidence`, `rebuttal`, `checklist`, `phrasebank`, `init`, `serve`, `mcp` local tools) never import `paperrigor.registry`.
2. **Explicit Opt-In Online DOI Verification (`--verify-online` / MCP `verify_bibtex_online`)**: When explicitly requested by the user or agent, `registry.py` queries only public scholarly metadata endpoints (`https://api.crossref.org/works/{doi}` and `https://api.openalex.org/works/https://doi.org/{doi}`) using **normalized DOI strings only**. Unpublished manuscript prose, local data tables, reading notes, local filenames, and personal notes are never transmitted. Responses are cached locally (default `.paperrigor_registry_cache.json`).
3. **Hardened IPv4 Loopback Browser Workbench (`paperrigor serve`)**: Binds to IPv4 loopback `127.0.0.1` by default (rejecting IPv6 literals and emitting a stderr warning if bound to a non-loopback `--host`). Validates `Host` headers (DNS-rebinding mitigation), blocks cross-site/cross-origin `POST` requests (`Origin` and `Sec-Fetch-Site`), enforces `Content-Type: application/json` (`HTTP 415`), rejects `Transfer-Encoding` (`HTTP 501`), caps POST bodies at 2 MiB (`HTTP 413`), reads user-selected files client-side via browser `FileReader` with a 2 MiB guard, HTML-escapes rendered outputs, and serves a strict `Content-Security-Policy`.
4. **Root-Confined Local Filesystem I/O**: The CLI reads only explicitly passed files, auto-discovered `paperrigor.toml`, LaTeX `\input`/`\include`/`\subfile` targets confined inside the manuscript root directory (`PRV-003`), ledger `file:` references confined inside the ledger directory (`EVD-006`), `data_claims.csv` `source_file` tables confined inside the workspace base directory (`DAT-001`), and optional read-only `--recman-root` hash verification strictly confined inside the specified root directory (`BRG-001`/`BRG-003`). In-place BibTeX and ledger updates write atomically via a same-directory temp file and `os.replace()`.
5. **Sanitized Repository Policy**: All examples (`examples/en_thermal_sensor/`, `examples/zh_battery_thesis/`, `examples/classroom_data_claims/`, `examples/ai_draft_revision/`), reading notes, the 24-sentence reading bank (`src/paperrigor/reading_bank.py`), and the bilingual phrasebank (`src/paperrigor/phrasebank.py`) are 100% synthetic original material with zero private research data.

---

## 4. Redistribution & Fork Compliance Checklist (Noncommercial)

If you redistribute PaperRigor or publish a noncommercial fork:

1. **Preserve Required Notices**: Keep [`LICENSE`](../LICENSE), [`LICENSE-DOCS`](../LICENSE-DOCS), [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md), and the plain-text line in [`NOTICE`](../NOTICE):
   `Required Notice: Copyright 2026 Kralie (https://github.com/Kralie/PaperRigor)`
2. **Respect Noncommercial & ShareAlike Terms**: Any modified educational documentation or example corpora redistributed under `CC-BY-NC-SA-4.0` must carry attribution, note changes made, remain noncommercial, and use `CC-BY-NC-SA-4.0`.
3. **Verify Before Packaging**: Run `PYTHONPATH=src python3 -m pytest -q tests` and confirm clean EN/ZH example manuscripts and rebuttals exit `0` under `--fail-on P2`, with build caches (`dist/`, `*.egg-info/`, `__pycache__/`, `.paperrigor_registry_cache.json`) excluded from archives.

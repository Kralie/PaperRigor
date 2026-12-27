# Security & Data-Flow Policy

## Supported Versions

Security and privacy-boundary fixes are maintained for the current release line on
[Kralie/PaperRigor](https://github.com/Kralie/PaperRigor):

| Version | Supported |
| :--- | :---: |
| `0.6.x` | Yes |
| `< 0.6.0` | No (pre-public snapshots) |

## Verified Data-Flow Boundaries

PaperRigor does not promise absolute zero privacy risk (overall risk also depends on your
operating system, browser extensions, sync clients, and any external AI assistant you connect).
It enforces and tests the following concrete runtime boundaries:

1. **Default Local Execution**: All default CLI commands, the loopback browser workbench
   (`127.0.0.1:8765`), and 15 of 16 MCP tools (`openWorldHint: false`) run 100% locally.
   `paperrigor.registry` is never imported during default execution (enforced by automated AST
   and lazy-import tests in `tests/test_v030_regressions.py` and `tests/test_v040_features.py`).
2. **Explicit Opt-In Online Verification**: Only `paperrigor bib --verify-online` and MCP
   `verify_bibtex_online` (`openWorldHint: true`) issue HTTPS GET requests to
   `api.crossref.org` and `api.openalex.org`, transmitting **public DOI strings only** (never
   unpublished manuscript prose, notes, or local paths).
3. **Hardened Loopback Web UI**: Binds to IPv4 `127.0.0.1` by default, validates `Host`,
   `Origin`, `Sec-Fetch-Site`, and `Content-Type: application/json`, rejects chunked requests
   (`HTTP 501`), caps request payloads at 2 MiB (`HTTP 413`), escapes rendered HTML, and serves
   a strict `Content-Security-Policy` with zero external CDN assets.
4. **Root-Confined Local File Reads**: LaTeX `\input`/`\include`/`\subfile` resolution
   (`PRV-003`) and evidence ledger `file:` checks (`EVD-006`) reject path traversal outside
   their respective root directories.

## Reporting a Vulnerability

Please report security issues—such as path-traversal bypasses, DNS-rebinding or CSRF gaps in
`paperrigor serve`, HTML/XSS injection in reports, or unintended outbound network calls—through
GitHub Security Advisories at:

- https://github.com/Kralie/PaperRigor/security/advisories

For non-sensitive bug reports, open an issue at:

- https://github.com/Kralie/PaperRigor/issues

Do not attach unpublished manuscripts, private research data, or credentials to public reports;
use minimal synthetic examples instead.

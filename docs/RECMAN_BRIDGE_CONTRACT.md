# PaperRigor ↔ `recman` Lightweight Evidence-Bridge Contract (v0.8.1)

PaperRigor and `recman` remain **strictly decoupled, standalone tools**:
- PaperRigor **never imports, invokes, or mutates** `recman.py` or `recman`'s internal database.
- `recman` **never imports or depends on** PaperRigor.
- The sole integration surface is a plain UTF-8 CSV snapshot (`evidence_bridge.csv`) exported by `recman` (compatible with both the `recman v0.6+` 12-column schema and 17-column `recman` exports carrying full `sha256`) and read read-only by PaperRigor (`paperrigor bridge check` or `paperrigor check --recman-bridge`).

---

## 1. Schema Compatibility (`evidence_bridge.csv`)

### Base 12 Columns (`recman v0.6+` Exact Export Schema)

```csv
file_id,evidence_id,cite_keys,title,version,record_date,rel_path,sha256_12,supersedes,record_status,sync_status,superseded_by
```

### Optional Forward-Compatible Columns (v0.8.0+ / v0.8.1+)

| Optional Column | Purpose | Backward Compatibility |
| :--- | :--- | :--- |
| `sha256` *(or `file_sha256`)* | Full 64-character lowercase hex SHA-256 digest (exported by 17-column `recman` snapshots alongside `sha256_12`). Prioritized over `sha256_12` during live `--recman-root` verification; cross-checked against `sha256_12` for contradictions (`sha256[:12] != sha256_12`) even without `--recman-root`. | Safe to omit; existing 12-column `recman v0.6` exports fall back seamlessly to `sha256_12`. |
| `manuscript_scope` | Optional semicolon/comma/pipe-separated manuscript filename or stem tags (e.g., `paper_a.tex;paper_a`) indicating which manuscript(s) a bridge row belongs to. | Safe to omit; existing 12-column `recman v0.6` exports require zero changes. |
| `exported_at_utc` | ISO-8601 UTC timestamp (`2026-12-27T08:00:00Z`) recording when `recman` generated the CSV snapshot. | Safe to omit; PaperRigor also accepts a leading `# exported_at_utc: ...` comment line or falls back to the CSV file's filesystem `mtime`. |

---

## 2. Explicit Join Keys (Priority Order)

When auditing a manuscript alongside `evidence_bridge.csv`, PaperRigor joins manuscript artifacts to bridge rows deterministically using four explicit keys (no fuzzy text matching):

1. **`evidence_ledger.csv` join**:
   - `source_ref` starting with `recman:<evidence_id>` or `recman:<file_id>` (empty `recman:` fails `EVD-006` and `BRG-001`),
   - `claim_id` matching `evidence_id`,
   - `source_ref` = `file:<rel_path>` matching normalized `rel_path`, or
   - `source_ref` = `bib:<key>` matching a token in `cite_keys`.
2. **`data_claims.csv` join**:
   - Normalized `source_file` matching normalized `rel_path`.
3. **Manuscript inline comment tag**:
   - LaTeX: `% pr:recman=<evidence_id|file_id>`
   - Markdown: `<!-- pr:recman=<evidence_id|file_id> -->`
4. **Manuscript citation keys**:
   - `\cite{key}` / `[@key]` matching any semicolon/comma/pipe/whitespace-delimited token in `cite_keys` (subject to `manuscript_scope` if present).

Unresolved `recman:<id>` or `pr:recman=<ID>` references that match no row in `evidence_bridge.csv` raise **`BRG-001` (`P0`)**.

---

## 3. Manuscript Scoping (`--bridge-scope`)

A single `recman` project often tracks artifacts for **multiple papers or thesis chapters**. Without scoping, superseded or drifted files belonging to Paper B would trigger false alarms when auditing Paper A.

| Mode | Behavior | Recommended Use |
| :--- | :--- | :--- |
| `auto` *(default)* | Acts as `manuscript` whenever a manuscript, `evidence_ledger.csv`, or `data_claims.csv` is supplied; acts as `project` for standalone `paperrigor bridge check <csv>` with no manuscript context. | Default for both `paperrigor check --recman-bridge` and standalone `paperrigor bridge check`. |
| `manuscript` | Audits **only** bridge rows joined to the active manuscript (via join keys above, filtered by `manuscript_scope` for weak `cite_keys` joins). Unrelated rows are counted in `metrics.out_of_scope_rows` and skipped cleanly. | Multi-paper `recman` repositories. |
| `project` | Audits **every** row in `evidence_bridge.csv` regardless of whether it is referenced by the current manuscript. | Project-wide release hygiene check across all tracked files. |

---

## 4. Snapshot Freshness (`BRG-004`)

Because `evidence_bridge.csv` is a static export snapshot, stale snapshots can hide recently superseded or modified files:

1. PaperRigor determines the snapshot timestamp from (in priority order):
   - `exported_at_utc` column (or leading `# exported_at_utc: <ISO-8601>` comment line), or
   - Filesystem `mtime` of `evidence_bridge.csv`.
2. **`BRG-004` (`P2`)** is emitted if:
   - The snapshot predates the audited manuscript's `mtime` by >60 seconds (when both file paths exist), OR
   - Snapshot age exceeds `--bridge-max-age-hours` / `recman_bridge_max_age_hours` (default `168` hours / 7 days; pass `0` to disable age-based staleness).
3. In `manuscript` scope, if a manuscript is supplied and the bridge CSV is non-empty, but **zero** rows join to the manuscript, PaperRigor also emits `BRG-004` (`P2`) so a disconnected snapshot is never mistaken for verified coverage.

---

## 5. Rules & Optional Read-Only Live Hash Verification

| Rule ID | Sev | Condition |
| :--- | :---: | :--- |
| `BRG-001` | P0 | Referenced `recman:<id>` / `pr:recman=<ID>` is missing from `evidence_bridge.csv`, `sync_status` is `missing`/`not_found`/`deleted`/`absent`, or (when optional `--recman-root` is given) `rel_path` escapes `recman_root` or is missing on disk. |
| `BRG-002` | P0 | Referenced bridge record is `superseded`/`replaced`/`obsolete` or non-active (`record_status` not in `active`/`verified`/`published`/`current`/`ok`), resolving multi-hop `superseded_by` chains safely with cycle detection to name the latest active replacement. |
| `BRG-003` | P0 | Unsynced content drift or digest integrity failure: `sync_status` is `modified`/`drifted`/`hash_mismatch`/`dirty`/`conflict`/`stale`/`out_of_sync`/`changed`; malformed `sha256` (not 64 hex) or `sha256_12` (not 12 hex); contradictory fields where `sha256[:12] != sha256_12` (checked even without `--recman-root`); or optional read-only `--recman-root` live SHA-256 mismatch (prioritizes full 64-hex `sha256` when present, falling back to 12-hex `sha256_12`). |
| `BRG-004` | P2 | Stale bridge snapshot (older than manuscript `mtime` by >60 s or exceeding `max_age_hours`), or zero rows joined under `manuscript` scope. |

---

## 6. CLI, Config & MCP Usage

```bash
# Standalone project-level bridge check
paperrigor bridge check evidence_bridge.csv

# Manuscript-scoped bridge check + optional read-only live hash check
paperrigor check manuscript.md \
  --recman-bridge evidence_bridge.csv \
  --recman-root /path/to/recman_project \
  --bridge-scope manuscript \
  --bridge-max-age-hours 72
```

In `paperrigor.toml`:
```toml
[paperrigor]
recman_bridge_file = "evidence_bridge.csv"
recman_bridge_scope = "auto"
recman_bridge_max_age_hours = 168
```

In MCP `audit_manuscript`: pass `recman_bridge_path` (or `recman_bridge_text`), optional `recman_root`, `recman_bridge_scope`, and `recman_bridge_max_age_hours`.

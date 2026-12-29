# Rules, Profiles & Readiness Score Reference

## 1. Severity Tiers & Readiness Score

PaperRigor classifies findings into three transparent severity tiers:

- **P0 (Blocking)**: Objective integrity, broken references, provenance violations, or submission-blocking errors (default CI gate: `--fail-on P0`).
- **P1 (Major)**: High-impact clarity, overclaiming, accessibility, or journal-policy warnings.
- **P2 (Polish)**: Housekeeping improvements (uncited BibTeX entries, single-hyphen pages, preprint reminders, minor style polish).

The summary **Readiness Score (0–100)** is a transparent heuristic computed directly from severity counts:

$$\text{score} = \max\bigl(0,\; 100 - (15 \times N_{\text{P0}} + 5 \times N_{\text{P1}} + 2 \times N_{\text{P2}})\bigr)$$

For automated CI pipelines, rely on deterministic severity gating (`--fail-on P0` or `--fail-on P1`) rather than the summary score alone.

---

## 2. Built-in Journal & Thesis Profiles

| Profile | Target Venue / Scope | Abstract Limit | Data Avail. Required | Key Editorial Emphasis |
| :--- | :--- | :--- | :---: | :--- |
| `general` | General Scientific Manuscript (EN/ZH) | <= 300 words / <= 800 ZH chars | Yes | Balanced defaults across engineering & physical sciences |
| `optica` | Optica Publishing Group (Optica, OE, OL, AO, JOSA) | <= 120 words / <= 400 ZH chars | Yes | No numbered refs in abstract; no title priority hype; accessible non-color-only captions |
| `aps` | APS Physical Review (PRA–PRE, PRApplied) | <= 500 words / <= 1200 ZH chars | Yes | Single-paragraph self-contained abstract; strict APS new/novel policy |
| `aps_prl` | APS Physical Review Letters (PRL) | <= 600 chars (EN & ZH) | Yes | Strict 600-character abstract ceiling + APS priority restraint |
| `ieee` | IEEE Transactions / Journals / Conferences | <= 250 words / <= 600 ZH chars | Optional | Single-paragraph abstract; redefine acronyms on first body use |
| `nature` | Nature Portfolio (Nature, Nat. Commun., npj) | <= 220 words / <= 600 ZH chars | Yes | Accessible captions (`>=10` EN words / `>=16` ZH chars); mandatory Data & Code Availability |
| `thesis` | Graduate Master/PhD Thesis (EN/ZH) | <= 600 words / <= 1200 ZH chars | Optional | Strict measured/simulated/literature/design separation, CARS gap, terminology consistency |
| `ai_draft` | AI-Assisted Manuscript Draft (High-Risk Focus, EN/ZH) | <= 400 words / <= 1000 ZH chars | Optional | Defaults to `--focus ai_risks` (folds 13 surface-polish rules into `folded_surface_findings`) to spotlight citations, tone shifts, consistency (`CON-*`), data (`DAT-*`), and `recman` bridge (`BRG-*`) |

> **Focus Mode (`--focus full|ai_risks`)**: Passing `--focus ai_risks` (or using `--profile ai_draft`) keeps all high-risk rules active while folding 13 explicitly allowlisted surface-polish rules (`ABS-002`, `ABS-003`, `ABS-004`, `CLM-003`, `FIG-001`, `FIG-002`, `INT-001`, `INT-002`, `PRV-002`, `BIB-007`, `BIB-009`, `BIB-010`, `RDG-006`) into `metrics.folded_surface_findings` (preserved for transparency, excluded from active findings).

---

## 3. Complete Rule Catalog

Run `paperrigor rules` at any time to inspect the live catalog from the installed version. Any rule ID below (including `BIB-*`, `CIT-*`, `TRM-001`, `EVD-*`, and `REB-*`) can be muted via `disabled_rules` in `paperrigor.toml`.

### A. Abstract & Introduction (`ABS-*`, `INT-*`)

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `ABS-001` | P0/P1 | Detects forbidden citations (LaTeX `\cite`, Pandoc `[@key]`/`[-@key]`, numeric `[1]`) (`P0`), or display equations (`\[...\]`, `$$...$$`, `equation`) and table/figure embeds (`P1`) inside Abstract (excluding intervals/Miller indices/math). |
| `ABS-002` | P1 | Enforces Abstract presence (on non-empty documents) and profile EN word / universal char / ZH char limits (preserving text inside LaTeX formatting and `siunitx` macros). |
| `ABS-003` | P1/P2 | Checks informative IMRD completeness in Abstract: explicit quantitative metric (case-sensitive SI units, `\%`, `\SI`/`\qty`, or `p <` / `R^2` / `n =` / `AUC` / `F1` / `RMSE` / `MAE`) (`P1`) and methodology cue (`P2`). |
| `ABS-004` | P1 | Flags unqualified priority/novelty claims (`first`, `novel`, `new`, `首次`, `全新`) in Title/Abstract (excluding geographic nouns such as `New York` and technical terms such as `First-Principles`, `First-Order`). |
| `INT-001` | P1 | Checks Introduction (including nested subsections) for Swales CARS Move 2 gap/limitation transition markers. |
| `INT-002` | P0/P2 | Detects conflicting acronym definitions (`P0`) via initial-aligned English expansion and Chinese noun-phrase extraction, and unexpanded repeated body acronyms (`P2`, exempting common chemical formulas). |

### B. Claim–Evidence Rigor & Terminology (`CLM-*`, `TRM-*`)

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `CLM-001` | P1 | Flags hyperbolic, absolutist, or colloquial boosters (`revolutionary`, `perfect accuracy`, `definitively prove`, `outperforms all existing`, `eliminates ... drift`, `confirm beyond doubt`, `with zero drift`, `全面碾压`, `颠覆性`; exempts `perfectly matched layer`). |
| `CLM-002` | P1 | Flags ambiguous percentage increases/decreases on percentage-valued metrics without `pp` vs. `relative %` disambiguation (supports LaTeX `\%`). |
| `CLM-003` | P2 | Flags unquantified vague claims (`significantly better`, `显著优于`) lacking numbers, case-sensitive stats (`CI`/`SD`/`SE`/`IQR`/`SEM`), or citations. |
| `CLM-004` | P1 | Checks that full-length manuscripts explicitly discuss limitations, caveats, or applicability boundaries (a bare `"future work"` sentence alone does not satisfy limitations disclosure). |
| `TRM-001` | P1 | Checks manuscript (including `\input`/`\subfile` subfiles) against a user-supplied `terminology.csv` (`preferred_term,forbidden_aliases,note`; also accepts `forbidden_variants`/`aliases`; case-insensitive word-boundary matching for multi-word English aliases). |

### C. Provenance & Reproducibility (`PRV-*`, `EVD-*`)

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `PRV-001` | P0 | Sentence-level (EN & ZH punctuation aware) detection of conflating simulation/pre-fabrication cues with experimental verification wording without contrast. |
| `PRV-002` | P1/P2 | Checks for Data/Code Availability section (when required by profile) and warns on `upon request`-only statements. |
| `PRV-003` | P1/P2 | Flags blocked out-of-root LaTeX `\input`/`\include`/`\subfile` directives (`P1`) and volatile cloud-drive URLs (Google Drive, Dropbox, Baidu Pan, OneDrive) (`P2`). |
| `EVD-001` | P0 | Missing or duplicate `claim_id` in Claim–Evidence Provenance Ledger. |
| `EVD-002` | P0/P1 | Invalid `evidence_tier`, `reading_depth`, or `verification_status` value. |
| `EVD-003` | P0 | Blocks `UNVERIFIED_DESIGN` claims improperly marked `VERIFIED`. |
| `EVD-004` | P0/P1 | Blocks `ABSTRACT_ONLY` citations from feeding figures/curves/tables or being marked `VERIFIED` blindly. |
| `EVD-005` | P1 | Flags quantitative ledger claims missing `condition_scope`. |
| `EVD-006` | P0/P1 | Validates `source_ref` presence, `bib:<key>` existence in `.bib`, and root-confined `file:<relative/path>` file existence on disk (rejecting absolute paths and `..` escapes). |
| `EVD-007` | P0 | Flags unresolved `CONFLICT` rows before submission. |

### D. Figures, Units & Cross-References (`FIG-*`, `CIT-*`)

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `FIG-001` | P1 | Flags overly terse figure/table captions unlikely to stand alone. |
| `FIG-002` | P1 | Flags color-only figure captions (e.g., `"red and blue curves"`, `"红线与蓝线"`) lacking line-style/marker cues. |
| `FIG-003` | P0/P1 | Verifies LaTeX `\label`/`\ref` integrity (broken refs, orphan figures scoped to enclosing floats) and Markdown figure numbering gaps. |
| `FIG-004` | P0 | Dimensional sanity guard (e.g., open-circuit voltage paired with energy unit `eV`, excluding energy products like `qV_oc` and bandgap energy comparisons). |
| `CIT-001` | P0 | Dangling citation key in manuscript missing from `.bib`. |
| `CIT-002` | P2 | Uncited (orphan) `.bib` entry never referenced in manuscript. |
| `CIT-003` | P1 | Hardcoded numeric `[3]` citation (outside math) mixed into a LaTeX manuscript already using `\cite{}`. |
| `CIT-004` | P0 | Duplicate LaTeX `\label{}` definition across manuscript or included files. |
| `CIT-005` | P1/P2 | **Citation epistemic-inflation check**: Cross-checks manuscript citation sentences against recorded reading notes or a 3-column `citation_strength.csv` (`--reading-notes` / `reading_notes_path`); flags when a cited L4/L5 hypothesis is upgraded to an unhedged L1/L2 assertion (`P1`) or an L3 suggestion is upgraded to L1 (`P2`), respecting negation, hedging, and self-subject (`we`/`our study`) guards. |

### E. BibTeX Hygiene (`BIB-001`–`BIB-012`) & Opt-In Online Verification (`BIB-013`–`BIB-017`)

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `BIB-001` | P0 | Duplicate BibTeX citation keys. |
| `BIB-002` | P1 | Missing required fields for entry type (accepting BibLaTeX aliases `journaltitle`, `date`, `institution`). |
| `BIB-003` | P1 | Malformed DOI syntax (supports standard and SICI DOIs). |
| `BIB-004` | P0 | Duplicate normalized DOI across distinct entries. |
| `BIB-005` | P2 | Missing DOI on `@article` or `@inproceedings`. |
| `BIB-006` | P1 | Possible duplicate entries sharing a normalized title under different keys. |
| `BIB-007` | P2 | Unprotected case-sensitive acronyms/formulas in English title (includes polymers, spectroscopy, and standard acronyms such as `PTFE`, `PDMS`, `MEMS`, `CO2`; auto-fixable via `--fix`). |
| `BIB-008` | P1 | Mixed Cyrillic/Latin lookalike characters in `author` or `title` fields. |
| `BIB-009` | P2 | Single-hyphen page range instead of BibTeX en-dash `--` (auto-fixable via `--fix`). |
| `BIB-010` | P2 | Publication year mismatch between citation key and `year`/`date` field. |
| `BIB-011` | P2 | Preprint server entry reminder (suppressed when a peer-reviewed non-preprint journal/proceedings venue is present). |
| `BIB-012` | P1 | Internal draft/TODO/reading-depth labels left in `note`/`annote`/`howpublished` (`--strip-internal-notes` preserves URLs/DOIs/errata). |
| `BIB-013` | P0 | **Opt-in online check (`--verify-online`)**: DOI invalid or returned HTTP 404 / not found in Crossref and OpenAlex (catches broken or AI-hallucinated DOIs; never fired solely for missing DOI). |
| `BIB-014` | P0 | **Opt-in online check (`--verify-online`)**: Retracted work detected via Crossref `update-to` or OpenAlex `is_retracted` metadata. |
| `BIB-015` | P1 | **Opt-in online check (`--verify-online`)**: Publication year or title diverges substantially from Crossref/OpenAlex registry record. |
| `BIB-016` | P2 | **Opt-in online check (`--verify-online`)**: Crossref/OpenAlex registries were unreachable or timed out; `BIB-013`–`BIB-015` were NOT confirmed for affected DOIs. |
| `BIB-017` | P2 | **Opt-in online check (`--verify-online`, v0.8.0)**: DOI-eligible `@article`/`@inproceedings` entry has no DOI and therefore constitutes an unverified blind spot (never treated as fake literature; non-DOI types such as `@book`/`@phdthesis`/`@techreport`/`@misc` and `submitted`/`in prep` are cleanly exempted as `SKIPPED_NON_DOI_TYPE`; reported alongside structured `verification_coverage`). |

### F. Peer-Review Rebuttal (`REB-001`–`REB-006`)

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `REB-001` | P1 | Missing explicit declaration of whether cited line numbers refer to tracked-changes or clean manuscript. |
| `REB-002` | P0 | Unresolved placeholder tokens (`TODO`, `TBD`, `INSERT`, `待补充`, `填入`) in response letter. |
| `REB-003` | P1 | Defensive, confrontational, or unsubstantiated dismissive tone toward reviewers (quoted reviewer comments excluded). |
| `REB-004` | P0 | Parsed reviewer comment IDs missing from response letter (supports `1.`, `R1.1`, `### Comment 1.1`, `Comment 1.1:`, CJK-safe boundaries). |
| `REB-005` | P0/P1 | Inverted line ranges (`Lines 30-12`), `< 1`, or explicit `--max-line` excess (`P0`); raw source-line count mismatch without `--max-line` (`P1` advisory); ignores `L1-L2` norms and quoted reviewer lines. |
| `REB-006` | P2 | Few verbatim quoted manuscript revisions relative to response items (supports alphanumeric IDs like `R1.1`, `ED.1`, and `### Comment 1.1` headings; excludes reviewer comment blockquotes). |

### G. Academic Reading & Epistemic Boundary Calibration (`RDG-001`–`RDG-006`, v0.4.0)

Executed by `paperrigor read decode`, `paperrigor read import`, MCP `decode_academic_text`, and Web UI Tab 1 (**Read & Decode**):

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `RDG-001` | P1 | Comma-participle mechanism smuggling (`, confirming that` / `, proving that`) fusing observation and unverified mechanistic inference in one clause. |
| `RDG-002` | P1 | Hidden causal attribution (`due to` / `driven by` / `caused by`) attached directly to a metric change without verifying mediator measurement. |
| `RDG-003` | P0 | Statistical fallacy: non-significant result (`p > 0.05` / `no statistically significant difference`) over-interpreted as proof of no effect/toxicity. |
| `RDG-004` | P1 | Goodness-of-fit overclaim: high `R²` or close curve fit claimed as proof of a sole/unique mechanism. |
| `RDG-005` | P1 | Scope extrapolation or evidence-tone inversion: benchtop, preliminary, or simulated results paired with universal/clinical/field guarantees. |
| `RDG-006` | P2 | Redundant stacked hedging (`may possibly`, `might perhaps`) reducing precision without adding nuance. |

#### Built-in L1–L5 Epistemic Strength Scale

| Level | English Label | Chinese Label | Typical Verbs / Modifiers |
| :---: | :--- | :--- | :--- |
| **L1** | Strong Assertion / Exclusive Confirmation | 强断言 / 排他证实 | `unambiguously demonstrate`, `conclusively prove`, `exclusively confirm`, `明确证实` |
| **L2** | Moderate-Strong Support | 中强支持 / 稳健指向 | `show`, `reveal`, `indicate`, `consistently`, `表明`, `揭示` |
| **L3** | Neutral / Conditional Indication | 中性指向 / 条件相容 | `suggest`, `point to`, `be consistent with`, `提示`, `相容` |
| **L4** | Cautious Speculation / Partial Attribution | 谨慎推测 / 部分归因 | `may account for`, `could arise from`, `at least in part`, `可能归因于` |
| **L5** | Open Hypothesis / Tentative Explanation | 弱猜想 / 开放假设 | `one plausible explanation`, `we speculate`, `remains to be tested`, `推测`, `尚待验证` |

### H. Tiered Quantitative Claim Verification (`DAT-001`–`DAT-006`, L0 / L1 / L2)

- **L0 (Zero CSV)**: `paperrigor data audit-sheet <manuscript>` (or MCP `audit_data_claims(mode="audit_sheet")`) extracts high-risk prose numbers (`n`, `mean ± SD`, `%`/`pp`, `p`-values, SI metrics) into a 5-minute manual checklist (Markdown/CSV/JSON).
- **L1 (Minimal Key-Value `metrics.json`)**: Activated by `--metrics <path>`, `metrics_file` in `paperrigor.toml`, `paperrigor data check --metrics`, or MCP `audit_data_claims(metrics_path=...)`; binds via `% pr:metric=KEY`, `<!-- pr:metric=KEY -->`, or `manuscript_anchor`.
- **L2 (Full Source Tables `data_claims.csv`)**: Activated by `--data-claims <path>`, `data_claims_file` in `paperrigor.toml`, `paperrigor data check`, or MCP `audit_data_claims(data_claims_path=...)`; uses exact `Decimal` arithmetic over local CSV/TSV/JSON files (no handwritten `.xlsx` parser).

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `DAT-001` | P0 | Invalid/duplicate `claim_id`/metric key, unsupported `op`, or missing/out-of-workspace `source_file` path in `data_claims.csv` (blocks absolute paths and `..` traversal). |
| `DAT-002` | P0/P1 | Source computation or pattern configuration failure (missing column, invalid filter/JSON path, insufficient rows, invalid `rounding_mode`, invalid or op-incompatible `manuscript_pattern` regex, or unparseable `reported_value`). |
| `DAT-003` | P0 | Incompatible physical or statistical unit families between source/expected unit and reported unit (including strict separation of absolute percentage points `pp` vs. relative `%`). |
| `DAT-004` | P0 | Quantitative value mismatch between reported prose/manifest value and deterministically recomputed source table statistic or `metrics.json` value (exact equality on integer counts; exact `Decimal` rounding check on continuous metrics, subset-scoped percentages, `mean ± SD`, `median [Q1–Q3]`, and ranges). |
| `DAT-005` | P1/P2 | Conservative abstention when a bound manuscript tag/anchor is missing or yields no extractable metric (`P1`), or when an ambiguous span has multiple candidates (`P2`)—never guesses or silently passes. |
| `DAT-006` | P1 | Manifest row defines neither `reported_value` nor any active manuscript tag/anchor, so no check was executed. |

### I. Zero-CSV Intra-Manuscript Revision Consistency (`CON-001`–`CON-003`, v0.8.0)

Runs automatically during `paperrigor check` and MCP `audit_manuscript` with zero CSV setup, specifically designed to catch numbers and modality framing that drift across multi-round AI edits:

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `CON-001` | P0/P1 | **Cross-section overall sample-size (`n`) consistency**: Flags conflicting overall sample sizes across Abstract, Methods, Results, and Conclusion (`P0` when Abstract disagrees; `P1` otherwise) while guarding subgroups (`subgroup`, `cohort A`, `arm 1`), attrition/exclusions (`excluded`, `dropped`), prior-work citations (`\cite{}` / `[@...]`), and simulation runs. |
| `CON-002` | P0 | **Caption-vs-main-text metric consistency**: Flags conflicting `n` or `mean ± SD` values between a Figure/Table caption and main-text sentences explicitly citing that same Figure/Table, with SI unit conversion and bidirectional coarser-precision rounding compatibility. |
| `CON-003` | P0/P1 | **Repeated tag & headline metric consistency**: Flags conflicting values across repeated inline `pr:metric=` / `pr:claim=` tags (`P0`), or unambiguous single-value headline metric (`accuracy`, `AUROC`, `F1`, `sensitivity`, `RMSE`, `MAE`, `R²`, `efficiency`) drift between Abstract and Results/Conclusion (`P1`), with SI unit conversion and coarser-precision rounding tolerance. |

### J. Decoupled `recman` Evidence Bridge (`BRG-001`–`BRG-004`, v0.8.0)

Activated only when `--recman-bridge <evidence_bridge.csv>`, `recman_bridge_file` in `paperrigor.toml`, `paperrigor bridge check`, or MCP `audit_manuscript(recman_bridge_path=...)` is provided (read-only; never imports or executes `recman.py`; see [docs/RECMAN_BRIDGE_CONTRACT.md](RECMAN_BRIDGE_CONTRACT.md)):

| Rule ID | Sev | Scope & Purpose |
| :--- | :---: | :--- |
| `BRG-001` | P0 | Missing or dangling artifact: referenced `recman:<id>` / `pr:recman=<ID>` not found in `evidence_bridge.csv`, `sync_status` is `missing`/`not_found`/`deleted`/`absent`, or (with `--recman-root`) `rel_path` escapes `recman_root` or is missing on disk. |
| `BRG-002` | P0 | Superseded or non-active record: `superseded_by` is set or `record_status` is non-active (`superseded`, `replaced`, `obsolete`, etc.); resolves multi-hop `superseded_by` chains safely with cycle detection to recommend the latest active replacement. |
| `BRG-003` | P0 | Unsynced content drift or digest integrity failure: `sync_status` reports `modified`/`drifted`/`hash_mismatch`/`dirty`/`conflict`/`stale`/`out_of_sync`/`changed`; malformed `sha256`/`sha256_12` or contradictory `sha256[:12] != sha256_12` (checked even without `--recman-root`); or optional read-only `--recman-root` live SHA-256 mismatch (full 64-hex `sha256` preferred when present, 12-hex `sha256_12` fallback). |
| `BRG-004` | P2 | Snapshot freshness or zero-join notice: `exported_at_utc` or bridge `mtime` predates manuscript `mtime` (>60 s) or exceeds `--bridge-max-age-hours`, or 0 rows joined under `manuscript` scope. |




# Contributing to PaperRigor

Thank you for considering contributing to **PaperRigor** (`https://github.com/Kralie/PaperRigor`), maintained by **Kralie**!

## Licensing & Contribution Terms (Important)

PaperRigor is a **source-available, noncommercial** project (not OSI-approved open source):

- Original software (`src/`, `tests/`, packaging, workflows) is licensed under the **PolyForm Noncommercial License 1.0.0** ([LICENSE](LICENSE)).
- Original educational guides, examples, and skill documentation (`docs/`, `examples/`, `README*.md`, `skills/`) are licensed under **CC BY-NC-SA 4.0** ([LICENSE-DOCS](LICENSE-DOCS)).

By submitting a pull request or issue patch to `Kralie/PaperRigor`, you confirm that:

1. Your contribution is your original work (or you hold full rights to submit it) and may be distributed under `PolyForm-Noncommercial-1.0.0` (for software) and/or `CC-BY-NC-SA-4.0` (for documentation/examples), as well as any future licensing decisions made by the repository maintainer for `Kralie/PaperRigor`.
2. You have **not** copied third-party copyrighted code, publisher text, proprietary LaTeX class files, or unlicensed datasets into the repository. Any external standards or references must be documented cleanly in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Design Principles

1. **Zero runtime dependencies**: Keep `src/paperrigor/` strictly within the Python 3.10+ standard library so graduate students can run it offline anywhere without environment friction.
2. **Low false positives on clean prose**: Every new rule must have both positive test cases (catching genuine pitfalls) and negative test cases (confirming clean scientific writing is not flagged).
3. **Privacy-first examples**: Never submit unpublished research data, personal names/emails, or proprietary manuscripts in tests or `examples/`. Use generic or synthetic demonstrations only.

## Development Setup

```bash
pip install -e ".[dev]"
python -m pytest -q tests
```

## Adding a Built-In Rule

1. Register a rule function in `src/paperrigor/rules.py` using `@REGISTRY.register(rule_id, category, default_severity, description)`.
2. Respect `sl.in_code` and `sl.in_math` flags so code listings and equations do not trigger prose rules.
3. Document the rule in `docs/RULES_AND_PROFILES.md`.
4. Add unit tests (including false-positive checks) in `tests/test_rules.py`.

## Adding a Journal or Thesis Profile

1. Add a `JournalProfile` entry to `PROFILES` in `src/paperrigor/profiles.py`, citing only official public author guidelines.
2. Document the profile thresholds in `docs/RULES_AND_PROFILES.md` and `THIRD_PARTY_NOTICES.md`.
3. Add a targeted test verifying the profile's distinct constraints.

## Pull Request Checklist

- [ ] `python -m pytest -q tests` passes with zero failures (including licensing & AST isolation checks).
- [ ] `paperrigor check examples/en_thermal_sensor/manuscript_clean.tex --bib examples/en_thermal_sensor/references_clean.bib --ledger examples/en_thermal_sensor/evidence_ledger_clean.csv --reading-notes examples/en_thermal_sensor/reading_notes --fail-on P2` exits `0`.
- [ ] `paperrigor check examples/zh_battery_thesis/thesis_excerpt_clean.md --bib examples/zh_battery_thesis/references.bib --ledger examples/zh_battery_thesis/evidence_ledger.csv --reading-notes examples/zh_battery_thesis/reading_notes --profile thesis --fail-on P2` exits `0`.
- [ ] Documentation updated where behavior, CLI flags, or MCP tools changed.

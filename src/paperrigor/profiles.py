"""Journal and thesis profiles grounded in public author guidelines."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class JournalProfile:
    """Declarative policy constraints for a target venue or thesis type."""

    name: str
    display_name: str
    abstract_max_words: int | None
    abstract_max_chars: int | None
    abstract_forbid_citations: bool
    title_forbid_novelty: bool
    abstract_novelty_requires_qualifier: bool
    require_data_availability: bool
    require_body_acronym_redef: bool
    min_caption_words_en: int
    min_caption_chars_zh: int
    notes: str
    guideline_url: str
    abstract_max_chars_zh: int | None = None


PROFILES: dict[str, JournalProfile] = {
    "general": JournalProfile(
        name="general",
        display_name="General Scientific Manuscript (EN/ZH)",
        abstract_max_words=300,
        abstract_max_chars=None,
        abstract_forbid_citations=True,
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=True,
        require_body_acronym_redef=True,
        min_caption_words_en=8,
        min_caption_chars_zh=14,
        notes="Balanced defaults suitable for engineering, optics, physics, and interdisciplinary journals.",
        guideline_url="",
        abstract_max_chars_zh=800,
    ),
    "optica": JournalProfile(
        name="optica",
        display_name="Optica Publishing Group (Optica / OE / OL / AO / JOSA)",
        abstract_max_words=120,  # ~100 words guideline with small tolerance
        abstract_max_chars=None,
        abstract_forbid_citations=True,
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=True,
        require_body_acronym_redef=True,
        min_caption_words_en=8,
        min_caption_chars_zh=14,
        notes=(
            "Abstract ~100 words without numbered references; avoid starting titles with "
            "'first'/'new'/'novel' and qualify them in abstract; Data Availability section required; "
            "avoid color-only figure encoding."
        ),
        guideline_url="https://opg.optica.org/content/author/portal/item/style-optica-styleguide/",
        abstract_max_chars_zh=400,
    ),
    "aps": JournalProfile(
        name="aps",
        display_name="APS Physical Review (PRA–PRE / PRApplied)",
        abstract_max_words=500,
        abstract_max_chars=None,
        abstract_forbid_citations=True,
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=True,
        require_body_acronym_redef=True,
        min_caption_words_en=8,
        min_caption_chars_zh=14,
        notes=(
            "Single-paragraph self-contained abstract (<500 words, ~5% of article) without numbered "
            "references; avoid 'new'/'novel'/'for the first time' priority phrases; Data Availability "
            "statement strongly encouraged."
        ),
        guideline_url="https://journals.aps.org/authors/style-basics",
        abstract_max_chars_zh=1200,
    ),
    "aps_prl": JournalProfile(
        name="aps_prl",
        display_name="APS Physical Review Letters (PRL)",
        abstract_max_words=150,
        abstract_max_chars=600,
        abstract_forbid_citations=True,
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=True,
        require_body_acronym_redef=True,
        min_caption_words_en=8,
        min_caption_chars_zh=14,
        notes=(
            "PRL abstract strictly limited to <=600 characters, single paragraph, no numbered "
            "references; strict priority-claim restraint; Data Availability statement required."
        ),
        guideline_url="https://journals.aps.org/prl/authors",
        abstract_max_chars_zh=600,
    ),
    "ieee": JournalProfile(
        name="ieee",
        display_name="IEEE Transactions / Journals / Conferences",
        abstract_max_words=250,
        abstract_max_chars=None,
        abstract_forbid_citations=True,
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=False,
        require_body_acronym_redef=True,
        min_caption_words_en=8,
        min_caption_chars_zh=14,
        notes=(
            "Single-paragraph abstract <=250 words without abbreviations, footnotes, references, "
            "or equations; redefine acronyms on first use in main text even if defined in abstract."
        ),
        guideline_url="https://journals.ieeeauthorcenter.ieee.org/create-your-ieee-journal-article/create-the-text-of-your-article/structure-your-article/",
        abstract_max_chars_zh=600,
    ),
    "nature": JournalProfile(
        name="nature",
        display_name="Nature Portfolio (Nature / Nature Communications / npj)",
        abstract_max_words=220,
        abstract_max_chars=None,
        abstract_forbid_citations=False,  # Nature summary paragraph may include brief refs in some formats
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=True,
        require_body_acronym_redef=True,
        min_caption_words_en=10,
        min_caption_chars_zh=16,
        notes=(
            "Concise summary paragraph (~150-200 words); accessible non-color-only figure encoding "
            "with explicit units in parentheses; mandatory Data & Code Availability statements."
        ),
        guideline_url="https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/",
        abstract_max_chars_zh=600,
    ),
    "thesis": JournalProfile(
        name="thesis",
        display_name="Graduate Thesis / Dissertation (Master & PhD, EN/ZH)",
        abstract_max_words=600,
        abstract_max_chars=None,
        abstract_forbid_citations=True,
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=False,
        require_body_acronym_redef=True,
        min_caption_words_en=8,
        min_caption_chars_zh=14,
        notes=(
            "Tailored for Master/PhD dissertations (<=600 EN words / <=1200 ZH chars): strict separation of "
            "measured vs simulated vs literature vs unfabricated design claims, CARS introduction gap check, "
            "and terminology uniqueness."
        ),
        guideline_url="",
        abstract_max_chars_zh=1200,
    ),
    "ai_draft": JournalProfile(
        name="ai_draft",
        display_name="AI-Assisted Manuscript Draft (High-Risk Focus, EN/ZH)",
        abstract_max_words=400,
        abstract_max_chars=None,
        abstract_forbid_citations=True,
        title_forbid_novelty=True,
        abstract_novelty_requires_qualifier=True,
        require_data_availability=False,
        require_body_acronym_redef=False,
        min_caption_words_en=6,
        min_caption_chars_zh=10,
        notes=(
            "Subtraction-first profile for AI-assisted drafting and multi-round revision: defaults to "
            "--focus ai_risks (folding low-value surface formatting lint while keeping all integrity, "
            "citation verification, epistemic tone-shift, cross-section consistency, data/metrics, and "
            "recman bridge checks active)."
        ),
        guideline_url="",
        abstract_max_chars_zh=1000,
    ),
}


def get_profile(name: str) -> JournalProfile:
    key = name.strip().lower()
    if key not in PROFILES:
        valid = ", ".join(sorted(PROFILES))
        raise ValueError(f"Unknown profile '{name}'. Available profiles: {valid}")
    return PROFILES[key]

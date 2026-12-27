# Third-Party Notices, Licensing Preservation & Attribution

PaperRigor (`https://github.com/Kralie/PaperRigor`) is a **source-available, noncommercial**
project maintained by **Kralie** (not OSI-approved open source). Original software is
licensed under the **PolyForm Noncommercial License 1.0.0** ([LICENSE](LICENSE)), and
original non-code educational/documentation materials are licensed under **CC BY-NC-SA 4.0**
([LICENSE-DOCS](LICENSE-DOCS)).

**Strict Non-Relicensing Boundary**: Neither Kralie nor PaperRigor claims copyright over, or
attempts to relicense, any third-party software, standard, API, journal policy, trademark, or
scholarly publication listed below. Every third-party component or resource remains governed
solely by its respective original license and owner.

---

## 1. Vendored Third-Party Files in This Repository

**None.** No third-party source code, Python packages, JavaScript frameworks, icon packs,
web fonts, publisher LaTeX class files, datasets, or copyrighted manuscripts are vendored
inside this repository.

---

## 2. Runtime Environment (External, Not Vendored)

| Component | Role | Original License | Upstream |
| :--- | :--- | :--- | :--- |
| **Python 3.10+ Standard Library** | Sole runtime environment (`argparse`, `csv`, `html`, `http.server`, `json`, `os`, `pathlib`, `re`, `sys`, `tempfile`, `tomllib` on 3.11+, and lazy-imported `urllib` strictly inside `registry.py`) | Python Software Foundation License v2 (`PSF-2.0`) | https://www.python.org/ |

Zero third-party Python runtime packages, Node.js toolchains, Java runtimes, external fonts,
CDN scripts, or cloud LLM APIs are required at runtime.

---

## 3. Build & Optional Development Dependencies (External, Not Vendored)

| Package | Purpose | Original License | Upstream Project |
| :--- | :--- | :--- | :--- |
| `setuptools` (>=77.0) | PEP 621 / PEP 639 source-build backend (`pyproject.toml`; not needed when installing the prebuilt `.whl` or running directly from `src/`) | MIT License (`MIT`) | https://github.com/pypa/setuptools |
| `pytest` (>=8.0) | Optional automated unit & integration test runner (`pip install -e ".[dev]"`) | MIT License (`MIT`) | https://github.com/pytest-dev/pytest |

Both packages remain under their original **MIT License** and are never vendored or relicensed by PaperRigor.

---

## 4. Optional Public Registry APIs & Open Protocol Specifications (External / Clean-Room)

| Service / Specification | How PaperRigor Interacts | Original Terms / Attribution | Reference URL |
| :--- | :--- | :--- | :--- |
| **Crossref REST API** | Queried **only** on explicit `--verify-online` / MCP `verify_bibtex_online` (`https://api.crossref.org/works/{doi}`), sending normalized public DOI strings only. Polite-pool `mailto` supported via `--mailto`. | Crossref public REST API terms (operated by Crossref) | https://api.crossref.org/ |
| **OpenAlex REST API** | Queried **only** on explicit `--verify-online` / MCP `verify_bibtex_online` (`https://api.openalex.org/works/https://doi.org/{doi}`) for supplementary retraction (`is_retracted`) and bibliographic cross-checks. | OpenAlex public scholarly metadata index (`CC0-1.0`) | https://openalex.org/ |
| **Model Context Protocol (MCP)** | Clean-room, pure-stdlib JSON-RPC 2.0 stdio server (`src/paperrigor/mcp_server.py`) interoperable with Codex CLI, Claude Code, Cursor, and other MCP hosts; no third-party SDK vendored. | Open specification published by Model Context Protocol maintainers | https://modelcontextprotocol.io/ |
| **Agent Skills Open Standard** | `skills/paperrigor/SKILL.md` and `.agents/skills/paperrigor/SKILL.md` follow the public `SKILL.md` YAML frontmatter convention. | Open specification published at agentskills.io | https://agentskills.io/ |
| **OASIS SARIF 2.1.0** | `src/paperrigor/reporters.py` emits SARIF 2.1.0 JSON conforming to the public schema URI `https://json.schemastore.org/sarif-2.1.0.json`. | OASIS Open Standard | https://docs.oasis-open.org/sarif/sarif/v2.1.0/ |
| **JSON-RPC 2.0** | Wire framing used by `src/paperrigor/mcp_server.py`. | JSON-RPC Working Group Specification | https://www.jsonrpc.org/specification |

PaperRigor is an independent source-available, noncommercial project maintained by Kralie and is not affiliated with or endorsed by Crossref, OpenAlex, Anthropic, OpenAI, Cursor, Zotero, or Obsidian.

---

## 5. Public Journal Author Guidelines Referenced (Non-Proprietary Policy Facts)

PaperRigor's declarative journal profiles (`src/paperrigor/profiles.py`) encode publicly documented editorial thresholds (word/character caps, novelty-wording policies, data availability requirements, and figure accessibility recommendations) summarized strictly in original words—no proprietary publisher prose, logos, or LaTeX class files are redistributed:

- **Optica Publishing Group Style Guide**: https://opg.optica.org/content/author/portal/item/style-optica-styleguide/
- **APS Physical Review Style, Policy on New/Novel Phrases & PRL Author Info**: https://journals.aps.org/authors/style-basics, https://journals.aps.org/authors/new-novel-policy-physical-review, and https://journals.aps.org/prl/authors
- **IEEE Author Center — Structure Your Article**: https://journals.ieeeauthorcenter.ieee.org/create-your-ieee-journal-article/create-the-text-of-your-article/structure-your-article/
- **Nature Research Figure Guide**: https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/

All journal and publisher names are trademarks of their respective owners. PaperRigor is an independent source-available, noncommercial project and is not affiliated with or endorsed by Optica, APS, IEEE, or Springer Nature.

---

## 6. Academic Literature Cited in Rule Rationale

Rule documentation and built-in suggestions reference publicly published scientific-writing, statistical-reporting, reproducibility, and peer-review methodology works (verified bibliographic metadata and brief original summaries only; copyrights remain with their respective authors/publishers):

- Swales, J. M. (1990). *Genre Analysis: English in Academic and Research Settings* (CARS introduction model). Cambridge University Press.
- Nosek, B. A., Alter, G., Banks, G. C., Borsboom, D., Bowman, S. D., Breckler, S. J., et al. (2015). Promoting an open research culture (TOP Guidelines). *Science* 348(6242):1422–1425, DOI: `10.1126/science.aab2374` (PMID: `26113702`).
- Wilkinson, M. D., Dumontier, M., Aalbersberg, I. J., Appleton, G., Axton, M., Baak, A., et al. (2016). The FAIR Guiding Principles for scientific data management and stewardship. *Scientific Data* 3:160018, DOI: `10.1038/sdata.2016.18` (PMID: `26978244`).
- Wasserstein, R. L., & Lazar, N. A. (2016). The ASA Statement on p-Values: Context, Process, and Purpose. *The American Statistician* 70(2):129–133, DOI: `10.1080/00031305.2016.1154108`.
- Wilson, G., Bryan, J., Cranston, K., Kitzes, J., Nederbragt, A. J., & Teal, T. (2017). Good enough practices in scientific computing. *PLOS Computational Biology*, DOI: `10.1371/journal.pcbi.1005510` (PMID: `28640806`).
- Ott, D. E. (2018). Hedging, Weasel Words, and Truthiness in Scientific Writing. *JSLS*, DOI: `10.4293/jsls.2018.00063` (PMID: `30607107`).
- Jambor, H., et al. (2020). Creating Clear and Informative Image-based Figures for Scientific Publications. DOI: `10.1101/2020.10.08.327718`.
- Bahadoran, Z., Mirmiran, P., Kashfi, K., & Ghasemi, A. (2022). Scientific Publishing in Biomedicine: Revising a Peer-reviewed Manuscript. *Int. J. Endocrinol. Metab.*, DOI: `10.5812/ijem.120366` (PMID: `35432554`).
- Oza, V. H., et al. (2022). Ten Simple Rules for Using Public Biological Data for Your Research. DOI: `10.20944/preprints202206.0320.v4`.
- Robinson, M. D., et al. (2024). Ten simple rules for computational biologists collaborating with wet lab researchers. DOI: `10.5167/uzh-270499`.
- Tomlinson, S., Clements, J. C., Cooke, S. J., Fuller, A., & O'Boyle, B. (2026). Tips and tricks for addressing and responding to peer reviews. *Conservation Physiology* 14(1):coag028, DOI: `10.1093/conphys/coag028` (PMID: `42112279`).
- James, J., Xiao, C., Li, Y., Moosavi, N. S., & Lin, C. (2026). RIGOURATE: Quantifying Scientific Exaggeration with Evidence-Aligned Claim Evaluation. OpenAlex: https://openalex.org/W7120272011.
- Brown, N. J. L., & Heathers, J. A. J. (2016). The GRIM Test: A Simple Technique Detects Numerous Anomalies in the Reporting of Results in Psychology. DOI: `10.7287/peerj.preprints.2064v1`.
- Anaya, J. (2016). The GRIMMER test: A method for testing the validity of reported measures of variability. DOI: `10.7287/peerj.preprints.2400v1`.
- Hardwicke, T. E., et al. (2019). Calibrating the scientific ecosystem through meta-research. DOI: `10.31222/osf.io/krb58`.
- Nuijten, M. B., & Polanin, J. R. (2020). "statcheck": Automatically detect statistical reporting inconsistencies to increase reproducibility of meta-analyses. *Research Synthesis Methods*, DOI: `10.1002/jrsm.1408`.
- Nuijten, M. B., & Wicherts, J. M. (2024). Implementing Statcheck During Peer Review Is Related to a Steep Decline in Statistical-Reporting Inconsistencies. DOI: `10.1177/25152459241258945`.
- Shin, G., Xie, W., & Albanie, S. (2023). arXiVeri: Automatic table verification with GPT. DOI: `10.48550/arxiv.2306.07968`.
- Venktesh, V., et al. (2024). QuanTemp: A real-world open-domain benchmark for fact-checking numerical claims. DOI: `10.48550/arxiv.2403.17169`.

---

## 7. Demo Corpora & Synthetic Educational Data

All manuscripts, reading notes, BibTeX entries, CSV ledgers, synthetic classroom CSV/TSV/JSON tables and `data_claims.csv` manifests, calibration numbers, reviewer comments, and rebuttal letters under `examples/` (a fictional MEMS microfluidic thermal flow sensor paper, a fictional solid-state electrolyte thesis excerpt, and a fictional classroom quantitative-verification benchmark), as well as all 24 curated academic reading examples in `src/paperrigor/reading_bank.py` (`S01`–`S06`, `H01`–`H06`, `R01`–`R06`, `E01`–`E06`) and the bilingual phrasebank in `src/paperrigor/phrasebank.py`, are **100% synthetic and original**, created solely for noncommercial software demonstration, education, and testing. They contain no real unpublished experimental data, no personal identifying information, and no third-party copyrighted manuscripts.

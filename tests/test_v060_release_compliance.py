"""Release-readiness and dual-scope noncommercial licensing compliance tests for v0.6.0."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import paperrigor
from paperrigor.models import AuditReport
from paperrigor.reporters import render_sarif

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


REPO_ROOT = Path(__file__).resolve().parent.parent

# Official verbatim SHA-256 digests fetched directly from canonical upstream URLs:
# - https://polyformproject.org/licenses/noncommercial/1.0.0.txt
# - https://creativecommons.org/licenses/by-nc-sa/4.0/legalcode.txt
POLYFORM_NC_100_SHA256 = "ffcca38841adb694b6f380647e15f17c446a4d1656fed51a1e2041d064c94cc8"
CC_BY_NC_SA_40_SHA256 = "e66c269d4819aaab34b49ef5220c4ddab6756f21bb5180761a4eb8561f2b7bbd"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_verbatim_official_license_files_and_notice() -> None:
    license_path = REPO_ROOT / "LICENSE"
    license_docs_path = REPO_ROOT / "LICENSE-DOCS"
    notice_path = REPO_ROOT / "NOTICE"
    third_party_path = REPO_ROOT / "THIRD_PARTY_NOTICES.md"

    assert license_path.is_file(), "Missing root LICENSE (PolyForm Noncommercial 1.0.0)"
    assert license_docs_path.is_file(), "Missing root LICENSE-DOCS (CC BY-NC-SA 4.0)"
    assert notice_path.is_file(), "Missing root NOTICE"
    assert third_party_path.is_file(), "Missing root THIRD_PARTY_NOTICES.md"

    assert _sha256(license_path) == POLYFORM_NC_100_SHA256, (
        "LICENSE must match verbatim official PolyForm Noncommercial License 1.0.0 text"
    )
    assert _sha256(license_docs_path) == CC_BY_NC_SA_40_SHA256, (
        "LICENSE-DOCS must match verbatim official CC BY-NC-SA 4.0 legalcode text"
    )

    notice_txt = notice_path.read_text(encoding="utf-8")
    assert "Required Notice: Copyright 2026 Kralie (https://github.com/Kralie/PaperRigor)" in notice_txt
    assert "PolyForm Noncommercial License 1.0.0" in notice_txt
    assert "CC BY-NC-SA 4.0" in notice_txt or "Attribution-NonCommercial-ShareAlike 4.0" in notice_txt
    assert "NOT OSI-approved open source" in notice_txt

    gitattributes_path = REPO_ROOT / ".gitattributes"
    assert gitattributes_path.is_file(), "Missing root .gitattributes pinning LICENSE and LICENSE-DOCS to LF"
    ga_txt = gitattributes_path.read_text(encoding="utf-8")
    assert re.search(r"(?m)^LICENSE\s+.*\beol=lf\b", ga_txt), ".gitattributes must pin LICENSE to eol=lf"
    assert re.search(r"(?m)^LICENSE-DOCS\s+.*\beol=lf\b", ga_txt), ".gitattributes must pin LICENSE-DOCS to eol=lf"


def test_pyproject_noncommercial_pep639_metadata_and_maintainer() -> None:
    pyproject_txt = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert paperrigor.__version__ == "0.10.0"
    assert AuditReport(target="x.tex").version == "0.10.0"
    assert "Kralie" in pyproject_txt
    assert "OSI Approved" not in pyproject_txt
    assert 'license = "PolyForm-Noncommercial-1.0.0 AND CC-BY-NC-SA-4.0"' in pyproject_txt

    if tomllib is not None:
        data = tomllib.loads(pyproject_txt)
        project = data["project"]
        assert project["name"] == "paperrigor"
        assert project["version"] == "0.10.0"
        assert project["dependencies"] == []
        assert project["license"] == "PolyForm-Noncommercial-1.0.0 AND CC-BY-NC-SA-4.0"
        assert set(project["license-files"]) >= {
            "LICENSE",
            "LICENSE-DOCS",
            "NOTICE",
            "THIRD_PARTY_NOTICES.md",
        }
        classifiers = project.get("classifiers", [])
        assert not any("OSI Approved" in c or "MIT" in c for c in classifiers), (
            f"Unexpected OSI/MIT classifier found: {classifiers}"
        )
        urls = project.get("urls", {})
        assert urls.get("Homepage") == "https://github.com/Kralie/PaperRigor"
        assert urls.get("Repository") == "https://github.com/Kralie/PaperRigor"
        assert urls.get("Issues") == "https://github.com/Kralie/PaperRigor/issues"


def test_citation_security_contributing_and_sarif_identity() -> None:
    cff = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert 'version: "0.10.0"' in cff
    assert "https://github.com/Kralie/PaperRigor" in cff
    assert "PolyForm-Noncommercial-1.0.0" in cff
    assert re.search(r'alias:\s*"?Kralie"?', cff) is not None

    sec = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "https://github.com/Kralie/PaperRigor" in sec

    contrib = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "PolyForm Noncommercial" in contrib
    assert "CC BY-NC-SA 4.0" in contrib
    assert "Kralie" in contrib

    sarif = json.loads(render_sarif(AuditReport(target="paper.tex")))
    driver = sarif["runs"][0]["tool"]["driver"]
    assert driver["version"] == "0.10.0"
    assert driver["informationUri"] == "https://github.com/Kralie/PaperRigor"


def test_no_osi_open_source_claims_or_placeholders_or_private_leaks() -> None:
    # Active release docs and metadata must not claim PaperRigor is MIT-licensed or OSI open source
    active_docs = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "README.zh-CN.md",
        REPO_ROOT / "NOTICE",
        REPO_ROOT / "CITATION.cff",
        REPO_ROOT / "CONTRIBUTING.md",
        REPO_ROOT / "SECURITY.md",
        REPO_ROOT / "THIRD_PARTY_NOTICES.md",
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / "docs" / "INSTALL_AND_USAGE.md",
        REPO_ROOT / "docs" / "LICENSING_AND_COMPLIANCE.md",
        REPO_ROOT / "docs" / "RULES_AND_PROFILES.md",
        REPO_ROOT / "docs" / "RECMAN_BRIDGE_CONTRACT.md",
        REPO_ROOT / "skills" / "paperrigor" / "SKILL.md",
        REPO_ROOT / ".agents" / "skills" / "paperrigor" / "SKILL.md",
    ]
    # Remove explicit negative disclaimers before scanning for affirmative open-source claims
    negative_disclaimer_re = re.compile(
        r"(?:并非\s*OSI\s*认证开源软件|不声称\s*OSI\s*开源|非\s*OSI\s*开源|not\s+OSI[\s-]approved\s+open\s+source|not\s+OSI\s+open\s+source)",
        re.IGNORECASE,
    )
    affirmative_oss_re = re.compile(
        r"(?:an?\s+open[\s-]?source\b|open[\s-]?source\s+(?:tool|workbench|software|project|release|academic)|"
        r"开源(?:工具|软件|项目|发布|学术|写作)|OSI\s+Approved)",
        re.IGNORECASE,
    )
    placeholder_re = re.compile(
        r"(?:github\.com/your-org|your\.email@university\.edu|REPLACE_ME|copyright-free)",
        re.IGNORECASE,
    )
    private_leak_re = re.compile(
        r"(?:/home/sandbox/|academic_writing_toolkit|33d800fa-a4bf|b2bf5fde-b56b)",
        re.IGNORECASE,
    )

    for path in active_docs:
        txt = path.read_text(encoding="utf-8")
        cleaned = negative_disclaimer_re.sub("", txt)
        assert not affirmative_oss_re.search(cleaned), f"Affirmative open-source claim in {path.name}"
        assert not placeholder_re.search(txt), f"Placeholder or copyright-free string in {path.name}"
        assert not private_leak_re.search(txt), f"Private workspace reference in {path.name}"

    # Mirror SKILL.md files must stay byte-identical and more concise than v0.7.1 (11263 B)
    skill_bytes = (REPO_ROOT / "skills" / "paperrigor" / "SKILL.md").read_bytes()
    assert skill_bytes == (REPO_ROOT / ".agents" / "skills" / "paperrigor" / "SKILL.md").read_bytes()
    assert len(skill_bytes) < 11263, f"SKILL.md grew beyond v0.7.1 size: {len(skill_bytes)} B"

    # Repo-wide private-path sanitation across all text files
    for p in sorted(REPO_ROOT.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or ".pytest_cache" in p.parts:
            continue
        if p.name == Path(__file__).name:
            continue
        try:
            txt = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        assert not private_leak_re.search(txt), f"Private workspace path leak in {p.relative_to(REPO_ROOT)}"

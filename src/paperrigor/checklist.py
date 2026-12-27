"""Profile-aware pre-submission checklist generator combining automated findings and manual checks."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from .models import AuditReport
from .profiles import get_profile


@dataclass(frozen=True)
class ChecklistItem:
    item_id: str
    severity: str
    stage: str
    title_en: str
    title_zh: str
    linked_rules: tuple[str, ...]
    basis: str


CHECKLIST_ITEMS: tuple[ChecklistItem, ...] = (
    ChecklistItem(
        "CK-01", "P0", "1. Abstract & Intro",
        "Self-contained abstract without numbered references, tables, or display equations",
        "摘要单段自洽，不含编号引文、表格或孤立公式",
        ("ABS-001", "ABS-002"),
        "Optica / IEEE / APS Author Guidelines",
    ),
    ChecklistItem(
        "CK-02", "P1", "1. Abstract & Intro",
        "No unqualified priority/novelty hype ('first', 'novel', 'new') in Title/Abstract",
        "标题与摘要克制使用首次/创新措辞，必要时加限定语与对比基线",
        ("ABS-004",),
        "APS Policy on New/Novel Phrases; Optica Style Guide",
    ),
    ChecklistItem(
        "CK-03", "P1", "1. Abstract & Intro",
        "Abstract includes quantitative findings and Introduction states CARS Move 2 gap",
        "摘要包含定量结果与单位，引言具备 Swales CARS 第二步明确研究缺口",
        ("ABS-003", "INT-001"),
        "Swales IMRD & CARS Models",
    ),
    ChecklistItem(
        "CK-04", "P0", "2. Claim-Evidence Rigor",
        "Measured, calibrated simulation, literature, and unfabricated design strictly separated",
        "实测、校准仿真、文献基准与未验证设计四层来源显式隔离",
        ("PRV-001", "EVD-002", "EVD-003"),
        "RIGOURATE (2026); Provenance Discipline",
    ),
    ChecklistItem(
        "CK-05", "P0", "2. Claim-Evidence Rigor",
        "No plotting or extrapolation from abstract-only references",
        "仅摘要可读文献不越界作图或外推未核实数据点",
        ("EVD-004",),
        "Primary-Source Verification Principle",
    ),
    ChecklistItem(
        "CK-06", "P1", "2. Claim-Evidence Rigor",
        "Percentage-point (pp) vs. relative-% changes explicitly disambiguated",
        "百分比变化清晰区分绝对百分点（pp）与相对变化率（% rel.）",
        ("CLM-002",),
        "Quantitative Precision Standard",
    ),
    ChecklistItem(
        "CK-07", "P1", "2. Claim-Evidence Rigor",
        "Hyperbolic boosters and unquantified weasel words removed; limitations stated",
        "清理夸饰词与无依据模糊词，并在讨论/结论中坦诚披露局限与边界",
        ("CLM-001", "CLM-003", "CLM-004"),
        "Ott (2018); Robinson et al. (2024)",
    ),
    ChecklistItem(
        "CK-08", "P0", "3. Figures & Captions",
        "All figure/table cross-references valid, unique, and sequentially called out",
        "全部图表交叉引用有效且无重复标签，正文逐一呼应",
        ("FIG-003", "CIT-004"),
        "Optica / APS Production Guidelines",
    ),
    ChecklistItem(
        "CK-09", "P1", "3. Figures & Captions",
        "Captions self-contained (sample size, conditions, error bars) and accessible (not color-only)",
        "图表题注独立可读（样本量、工况、误差棒），且不仅靠颜色区分曲线",
        ("FIG-001", "FIG-002"),
        "Nature Research Figure Guide; Optica Style Guide; Jambor et al. (2020)",
    ),
    ChecklistItem(
        "CK-10", "P0", "3. Figures & Captions",
        "Physical quantities and units dimensionally consistent (e.g., voltage in V/mV, not eV)",
        "物理量与量纲/单位一致（如电压采用 V/mV 而非能量单位 eV）",
        ("FIG-004",),
        "SI / Dimensional Analysis Discipline",
    ),
    ChecklistItem(
        "CK-11", "P1", "3. Figures & Captions",
        "Vector fonts editable (pdf.fonttype=42), photos >=300 dpi with scale bars, third-party permissions cited",
        "矢量图字体未轮廓化、照片 >=300 dpi 且带比例尺，复用图件已附授权归因（人工复核）",
        (),
        "Nature Research Figure Guide; Optica Permissions",
    ),
    ChecklistItem(
        "CK-12", "P0", "4. Citations & Terminology",
        "Zero dangling citations, duplicate keys/DOIs, or mixed manual-vs-BibTeX numbering",
        "零悬空引用、零重复 Key/DOI、杜绝手工编号与自动引用冲突",
        ("CIT-001", "CIT-003", "BIB-001", "BIB-004"),
        "Single-Source-of-Truth Bibliography Hygiene",
    ),
    ChecklistItem(
        "CK-13", "P1", "4. Citations & Terminology",
        "BibTeX capitalization protected ({MEMS}, {SiO2}), metadata cleaned, acronyms unique",
        "BibTeX 专有名词大小写已保护、无乱码与内部工作标签、缩略语全文唯一",
        ("INT-002", "TRM-001", "BIB-002", "BIB-007", "BIB-008", "BIB-012"),
        "IEEE / APS Style Guides",
    ),
    ChecklistItem(
        "CK-14", "P1", "5. Reproducibility & Rebuttal",
        "Data & Code Availability statement links persistent repository DOI (no volatile cloud links)",
        "包含数据与代码可用性声明并归档至持久 DOI 仓储，无易失效个人网盘链接",
        ("PRV-002", "PRV-003"),
        "Optica / APS Data Policies; Oza et al. (2022); Wilson et al. (2017)",
    ),
    ChecklistItem(
        "CK-15", "P0", "5. Reproducibility & Rebuttal",
        "Peer-review rebuttal covers 100% of comments with verified tracked/clean line numbers and collegial tone",
        "审稿答复 100% 覆盖全部意见，核准修订版/清洁版行号并保持专业研讨语气",
        ("REB-001", "REB-002", "REB-003", "REB-004", "REB-005"),
        "Tomlinson et al. (2026); Bahadoran et al. (2022)",
    ),
)


def _infer_executed_rules(report: AuditReport) -> set[str]:
    """Return the set of rule IDs actually executed during the audit that produced `report`."""
    if report.executed_rules:
        return set(report.executed_rules)
    executed: set[str] = {f.rule_id for f in report.findings}
    metrics = report.metrics or {}
    if report.profile == "rebuttal":
        executed.update({"REB-001", "REB-002", "REB-003", "REB-004", "REB-005", "REB-006"})
        return executed
    if report.profile == "evidence_ledger":
        executed.update({f"EVD-00{i}" for i in range(1, 8)})
        return executed
    if report.profile == "bibtex":
        executed.update({f"BIB-{i:03d}" for i in range(1, 13)})
        if metrics.get("cited_keys_in_manuscript") is not None:
            executed.update({"CIT-001", "CIT-002"})
        return executed
    # Manuscript audit fallback when executed_rules was not explicitly attached
    executed.update(
        {
            "ABS-001", "ABS-002", "ABS-003", "ABS-004",
            "INT-001", "INT-002",
            "CLM-001", "CLM-002", "CLM-003", "CLM-004",
            "PRV-001", "PRV-003",
            "FIG-001", "FIG-002", "FIG-003", "FIG-004",
            "CIT-003", "CIT-004",
        }
    )
    try:
        prof = get_profile(report.profile)
        if prof.require_data_availability:
            executed.add("PRV-002")
    except ValueError:
        pass
    if "bib_entries" in metrics and metrics["bib_entries"] is not None:
        executed.update({f"BIB-{i:03d}" for i in range(1, 13)})
        executed.update({"CIT-001", "CIT-002"})
    if "ledger_claims" in metrics and metrics["ledger_claims"] is not None:
        executed.update({f"EVD-00{i}" for i in range(1, 8)})
    if metrics.get("terminology_checked"):
        executed.add("TRM-001")
    return executed


def _evaluate_item(
    item: ChecklistItem, report: AuditReport | None, require_data_availability: bool = True
) -> tuple[str, int]:
    if report is None:
        return ("MANUAL" if not item.linked_rules else "PENDING"), 0
    if not item.linked_rules:
        return "MANUAL", 0
    applicable_rules = tuple(
        r for r in item.linked_rules if not (r == "PRV-002" and not require_data_availability)
    )
    if not applicable_rules:
        return "MANUAL", 0
    hits = [f for f in report.findings if f.rule_id in applicable_rules]
    if hits:
        return "AUTO-FAIL", len(hits)
    executed = _infer_executed_rules(report)
    ran = [r for r in applicable_rules if r in executed]
    if not ran:
        return "NOT-RUN", 0
    if len(ran) < len(applicable_rules):
        return "PARTIAL", 0
    return "AUTO-PASS", 0


def render_checklist_markdown(profile_name: str = "general", report: AuditReport | None = None, lang: str = "bilingual") -> str:
    profile = get_profile(profile_name)
    lines = [
        f"# Pre-Submission Rigor Checklist ({profile.display_name})",
        "",
        f"> **Profile**: `{profile.name}` | **Policy Notes**: {profile.notes}",
        "",
        "Status legend: `[x]` `AUTO-PASS` (all linked rules executed with 0 findings) | `[ ]` Requires action (`AUTO-FAIL`), partial/unrun scope (`PARTIAL` / `NOT-RUN` / `PENDING`), or manual sign-off (`MANUAL`).",
        "",
    ]
    current_stage = ""
    for item in CHECKLIST_ITEMS:
        if item.stage != current_stage:
            lines.append(f"## {item.stage}")
            lines.append("")
            current_stage = item.stage
        status, hit_count = _evaluate_item(item, report, require_data_availability=profile.require_data_availability)
        box = "[x]" if status == "AUTO-PASS" else "[ ]"
        badge = f"`{status}`" if hit_count == 0 else f"`{status}: {hit_count} finding(s)`"
        if lang == "zh":
            desc = item.title_zh
        elif lang == "en":
            desc = item.title_en
        else:
            desc = f"{item.title_en} / {item.title_zh}"
        lines.append(f"- {box} **{item.item_id} [{item.severity}]** ({badge}) — {desc} *(Basis: {item.basis})*")
    lines.append("")
    return "\n".join(lines)


def render_checklist_csv(profile_name: str = "general", report: AuditReport | None = None) -> str:
    profile = get_profile(profile_name)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["item_id", "severity", "stage", "status", "finding_count", "title_en", "title_zh", "linked_rules", "basis", "author_note"])
    for item in CHECKLIST_ITEMS:
        status, hit_count = _evaluate_item(item, report, require_data_availability=profile.require_data_availability)
        writer.writerow([
            item.item_id,
            item.severity,
            item.stage,
            status,
            hit_count,
            item.title_en,
            item.title_zh,
            ";".join(item.linked_rules),
            item.basis,
            "",
        ])
    return buf.getvalue()

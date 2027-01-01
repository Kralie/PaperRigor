"""Pre-writing Argument–Literature–Data Claim Graph engine (Pillar 1: CGH-001..CGH-005).

Pure Python 3.10+ stdlib only, zero outbound network, strictly workspace-confined.
Connects pre-writing research questions, atomic claims, literature reading cards,
BibTeX entries, quantitative data claims, recman bridge snapshots, and drafted
manuscript TextQuoteAnchors into a single deterministic verifiable graph.

Rules implemented:
  - CGH-001 (P0): Unsupported core claim (no supporting evidence edge; for
    `status="planned"` claims with `requires_data=True`, emits CGH-005 instead
    to avoid contradictory P0+P1 alerts during pre-writing).
  - CGH-002 (P0): Broken or dangling evidence/anchor reference (missing node ID,
    missing BibTeX key after stripping `#p<N>` fragment, missing data/recman ID,
    retired/drifted recman bridge row, missing/out-of-workspace `file:` path,
    or unanchored `manuscript_anchor`).
  - CGH-003 (P1): Claim–evidence epistemic strength upgrade (accounts for
    primary empirical `data`/`recman`/`table` evidence so valid data-backed
    claims citing background literature are not falsely flagged).
  - CGH-004 (P1): Unresolved contradiction (`contradicts` edge without
    `qualifies` edge, `condition_scope`, or manuscript concession/scope cue).
  - CGH-005 (P1): Pending empirical data requirement (`requires_data=True` or
    `requires_data` edge lacking verified `data`/`recman`/`table` support).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .bridge import BridgeRow
from .data_claims import DataClaimRow
from .models import AuditReport, BibEntry, Finding, LedgerRow, ParsedManuscript, Severity
from .reading import EPISTEMIC_RANK, ReadingCard
from .review_ledger import (
    canonicalize_text,
    compute_finding_fingerprint,
    reanchor_locator,
    sanitize_untrusted_text,
)

CLAIM_GRAPH_SCHEMA_VERSION = "1.0"
DEFAULT_CLAIM_GRAPH_REL = "claim_graph.json"

VALID_CLAIM_STATUSES = frozenset({"planned", "drafted", "verified", "retired"})
VALID_EVIDENCE_KINDS = frozenset({"literature", "data", "recman", "table", "figure", "reading_card"})
VALID_EDGE_RELATIONS = frozenset({"supports", "contradicts", "qualifies", "requires_data", "derived_from"})
PRIMARY_DATA_KINDS = frozenset({"data", "recman", "table"})

_LEVEL_RANK = {
    "L1": 5,
    "L2": 4,
    "L3": 3,
    "L4": 2,
    "L5": 1,
    "NEUTRAL": 3,
    "": 3,
}

_CONCESSION_CUES_RE = re.compile(
    r"\b(?:however|although|though|whereas|while|nevertheless|nonetheless|"
    r"in\s+contrast|conversely|except|limited\s+to|under\s+(?:these|specific|certain)|"
    r"unlike|contrary\s+to|subject\s+to|provided\s+that|when\s+restricted)\b|"
    r"(?:然而|但是|尽管|虽然|相反|相比之下|但在|仅在|局限于|前提是|不同于)",
    re.IGNORECASE,
)

_RECMAN_INACTIVE = frozenset({"superseded", "retired", "obsolete", "archived", "withdrawn", "invalid"})
_RECMAN_BAD_SYNC = frozenset({"missing", "not_found", "deleted", "absent", "modified", "drifted", "hash_mismatch", "dirty", "conflict", "stale"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_level(raw: str) -> str:
    s = str(raw or "").strip().upper()
    if s in ("L1", "L2", "L3", "L4", "L5", "NEUTRAL"):
        return s
    return "L3"


def _strip_ref_fragment(ref_body: str) -> tuple[str, str]:
    """Split `Smith2024#p4` into (`Smith2024`, `p4`)."""
    if "#" in ref_body:
        head, frag = ref_body.split("#", 1)
        return head.strip(), frag.strip()
    return ref_body.strip(), ""


def _resolve_workspace_path(rel_path: str, workspace_root: Path) -> tuple[bool, Path | None, str]:
    """Verify `file:<rel_path>` stays strictly inside `workspace_root` using Path.resolve()."""
    if not rel_path or not rel_path.strip():
        return False, None, "empty file path"
    try:
        root_res = workspace_root.resolve()
        candidate = (root_res / rel_path.strip()).resolve()
        if not candidate.is_relative_to(root_res):
            return False, None, f"path escapes workspace root: {rel_path}"
        if not candidate.exists():
            return False, candidate, f"referenced file does not exist: {rel_path}"
        return True, candidate, ""
    except (OSError, ValueError) as exc:
        return False, None, f"invalid path '{rel_path}': {exc}"


def load_claim_graph(path: str | Path) -> dict[str, Any]:
    """Load and lightly normalize a `claim_graph.json` file."""
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("claim_graph.json root must be a JSON object.")
    raw.setdefault("schema_version", CLAIM_GRAPH_SCHEMA_VERSION)
    raw.setdefault("manuscript_id", p.stem)
    raw.setdefault("questions", [])
    raw.setdefault("claims", [])
    raw.setdefault("evidence", [])
    raw.setdefault("edges", [])
    return raw


def save_claim_graph(graph: dict[str, Any], path: str | Path) -> Path:
    """Atomically write `claim_graph.json` to disk."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def scaffold_claim_graph(
    *,
    manuscript_id: str = "paper_draft",
    questions: list[str] | None = None,
    reading_cards: list[ReadingCard | dict[str, Any]] | None = None,
    bib_entries: dict[str, BibEntry] | None = None,
    data_claims: list[DataClaimRow] | None = None,
    bridge_rows: list[BridgeRow] | None = None,
    manuscript: ParsedManuscript | None = None,
) -> dict[str, Any]:
    """Deterministically scaffold a starter Claim Graph from existing research artifacts.

    Never fabricates claims or citations: organizes only verified reading cards,
    BibTeX records, data claims, recman bridge rows, or manuscript section headings.
    """
    q_nodes: list[dict[str, Any]] = []
    for idx, qtxt in enumerate(questions or [], start=1):
        txt = sanitize_untrusted_text(qtxt, 400)
        if txt:
            q_nodes.append({"id": f"Q{idx}", "text": txt, "target_section": "Introduction"})
    if not q_nodes:
        q_nodes.append({
            "id": "Q1",
            "text": "What is the central empirical or methodological research question of this manuscript?",
            "target_section": "Introduction",
        })

    claims: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    ev_seq = 0
    cl_seq = 0

    # 1. Group reading cards by theme/layer into literature evidence + planned synthesis claims
    cards_by_theme: dict[str, list[dict[str, Any]]] = {}
    for idx_card, card in enumerate(reading_cards or [], start=1):
        if isinstance(card, ReadingCard):
            cav_str = "; ".join(card.caveats) if isinstance(card.caveats, list) else str(card.caveats or "")
            cdict = {
                "card_id": getattr(card, "card_id", "") or f"card_{idx_card}",
                "citekey": card.citekey or "",
                "source_file": card.source_file or "",
                "page": card.page,
                "quote": card.quote or "",
                "epistemic_level": card.epistemic_level or "L3",
                "claim_layer": card.claim_layer or "OBSERVATION",
                "caveats": cav_str,
                "theme": getattr(card, "theme", "") or card.claim_layer or "Literature Synthesis",
            }
        else:
            cdict = dict(card)
        theme = str(cdict.get("theme") or cdict.get("claim_layer") or "Literature Synthesis").strip()
        cards_by_theme.setdefault(theme, []).append(cdict)

    for theme, group in cards_by_theme.items():
        cl_seq += 1
        cid = f"C{cl_seq}"
        # Conservative default: pick weakest/median epistemic level across supporting cards to prevent overclaim
        levels = [_norm_level(str(c.get("epistemic_level") or "L3")) for c in group]
        min_rank = min(_LEVEL_RANK.get(lv, 3) for lv in levels) if levels else 3
        safe_level = next((k for k, v in _LEVEL_RANK.items() if v == min_rank and k.startswith("L")), "L3")
        claims.append({
            "id": cid,
            "text": f"[Synthesis stub — {theme}] Synthesize {len(group)} verified reading card(s) under stated conditions.",
            "section": "Related Work" if "METHOD" not in theme.upper() else "Methods",
            "epistemic_level": safe_level,
            "parent_question": q_nodes[0]["id"],
            "requires_data": False,
            "condition_scope": "; ".join(
                sorted({str(c.get("caveats") or "").strip() for c in group if str(c.get("caveats") or "").strip()})[:3]
            ),
            "status": "planned",
        })
        for c in group:
            ev_seq += 1
            eid = f"E{ev_seq}"
            ck = str(c.get("citekey") or "").strip()
            pg = c.get("page")
            if ck:
                ref = f"bib:{ck}#p{pg}" if pg else f"bib:{ck}"
            elif c.get("card_id"):
                ref = f"card:{c['card_id']}"
            else:
                ref = f"file:{c.get('source_file', 'reading_notes')}"
            evidence.append({
                "id": eid,
                "kind": "reading_card" if not ck else "literature",
                "ref": ref,
                "quote": sanitize_untrusted_text(c.get("quote", ""), 300),
                "epistemic_level": _norm_level(str(c.get("epistemic_level") or "L3")),
                "condition_scope": sanitize_untrusted_text(c.get("caveats", ""), 200),
                "notes": f"Scaffolded from card {c.get('card_id', '')}".strip(),
            })
            edges.append({
                "claim_id": cid,
                "evidence_id": eid,
                "relation": "supports",
                "note": "Scaffolded from reading card",
            })

    # 2. Add data_claims as primary empirical evidence nodes + empirical claim stubs
    if data_claims:
        cl_seq += 1
        cid = f"C{cl_seq}"
        claims.append({
            "id": cid,
            "text": f"[Empirical stub] Core quantitative findings verified across {len(data_claims)} data claim(s).",
            "section": "Results",
            "epistemic_level": "L2",
            "parent_question": q_nodes[0]["id"],
            "requires_data": True,
            "condition_scope": "Per experimental protocol and dataset scope",
            "status": "planned",
        })
        for dc in data_claims:
            ev_seq += 1
            eid = f"E{ev_seq}"
            evidence.append({
                "id": eid,
                "kind": "data",
                "ref": f"data:{dc.claim_id}",
                "quote": f"{dc.metric}: {dc.expected}" if getattr(dc, "expected", "") else str(dc.metric),
                "epistemic_level": "L2",
                "condition_scope": getattr(dc, "filter_expr", "") or "",
                "notes": f"Source file: {dc.source_file}",
            })
            edges.append({
                "claim_id": cid,
                "evidence_id": eid,
                "relation": "derived_from",
                "note": "Linked from data_claims manifest",
            })

    # 3. Add recman bridge rows as primary evidence nodes (if no data_claims linked them yet)
    if bridge_rows:
        cl_seq += 1
        cid = f"C{cl_seq}"
        claims.append({
            "id": cid,
            "text": f"[Provenance stub] Findings backed by {len(bridge_rows)} recman evidence record(s).",
            "section": "Results",
            "epistemic_level": "L2",
            "parent_question": q_nodes[0]["id"],
            "requires_data": True,
            "condition_scope": "",
            "status": "planned",
        })
        for br in bridge_rows:
            ev_seq += 1
            eid = f"E{ev_seq}"
            evidence.append({
                "id": eid,
                "kind": "recman",
                "ref": f"recman:{br.primary_id}",
                "quote": br.title or br.rel_path,
                "epistemic_level": "L2",
                "condition_scope": br.manuscript_scope or "",
                "notes": f"Version {br.version} ({br.rel_path})",
            })
            edges.append({
                "claim_id": cid,
                "evidence_id": eid,
                "relation": "supports",
                "note": "Linked from recman evidence_bridge.csv",
            })

    # 4. If only bib_entries were provided (no cards), add starter literature nodes
    bib_map: dict[str, BibEntry] = {}
    if isinstance(bib_entries, dict):
        bib_map = dict(bib_entries)
    elif isinstance(bib_entries, (list, tuple)):
        bib_map = {e.key: e for e in bib_entries if getattr(e, "key", "")}

    if not reading_cards and bib_map:
        cl_seq += 1
        cid = f"C{cl_seq}"
        claims.append({
            "id": cid,
            "text": f"[Literature stub] Grounded prior-work claim referencing {min(5, len(bib_map))} BibTeX key(s).",
            "section": "Introduction",
            "epistemic_level": "L3",
            "parent_question": q_nodes[0]["id"],
            "requires_data": False,
            "condition_scope": "",
            "status": "planned",
        })
        for bk, entry in list(bib_map.items())[:10]:
            ev_seq += 1
            eid = f"E{ev_seq}"
            evidence.append({
                "id": eid,
                "kind": "literature",
                "ref": f"bib:{bk}",
                "quote": sanitize_untrusted_text(entry.fields.get("title", ""), 200),
                "epistemic_level": "L3",
                "condition_scope": "",
                "notes": f"{entry.fields.get('author', '')} ({entry.fields.get('year', '')})".strip(),
            })
            edges.append({
                "claim_id": cid,
                "evidence_id": eid,
                "relation": "supports",
                "note": "Scaffolded from BibTeX",
            })

    # 5. If still no claims, add an empty starter claim showing pre-writing requires_data workflow
    if not claims:
        sec_hint = manuscript.sections[0].title if (manuscript and manuscript.sections) else "Results"
        claims.append({
            "id": "C1",
            "text": "[Primary claim stub] Replace with your core falsifiable claim before drafting.",
            "section": sec_hint,
            "epistemic_level": "L2",
            "parent_question": q_nodes[0]["id"],
            "requires_data": True,
            "condition_scope": "State experimental condition, cohort, or dataset boundary.",
            "status": "planned",
        })

    return {
        "schema_version": CLAIM_GRAPH_SCHEMA_VERSION,
        "manuscript_id": manuscript_id,
        "created_at_utc": _utc_now_iso(),
        "questions": q_nodes,
        "claims": claims,
        "evidence": evidence,
        "edges": edges,
    }


def audit_claim_graph(
    graph: dict[str, Any],
    *,
    bib_entries: dict[str, BibEntry] | list[BibEntry] | None = None,
    data_claims: list[DataClaimRow] | None = None,
    bridge_rows: list[BridgeRow] | None = None,
    manuscript: ParsedManuscript | None = None,
    workspace_root: Path | None = None,
    target_label: str = "claim_graph.json",
) -> AuditReport:
    """Deterministically verify a Claim Graph (CGH-001..CGH-005)."""
    findings: list[Finding] = []
    executed_rules = ["CGH-001", "CGH-002", "CGH-003", "CGH-004", "CGH-005"]

    questions = graph.get("questions") or []
    claims = graph.get("claims") or []
    evidence = graph.get("evidence") or []
    edges = graph.get("edges") or []

    claim_by_id: dict[str, dict[str, Any]] = {}
    for c in claims:
        cid = str(c.get("id") or "").strip()
        if cid:
            claim_by_id[cid] = c

    ev_by_id: dict[str, dict[str, Any]] = {}
    for e in evidence:
        eid = str(e.get("id") or "").strip()
        if eid:
            ev_by_id[eid] = e

    # Lookup indices for external artifacts (support both dict[str, BibEntry] and list[BibEntry])
    if bib_entries is None:
        bib_keys = None
    elif isinstance(bib_entries, dict):
        bib_keys = set(bib_entries.keys())
    else:
        bib_keys = {e.key for e in bib_entries if getattr(e, "key", "")}
    bib_keys_low = {k.lower(): k for k in bib_keys} if bib_keys is not None else None
    dc_ids = {dc.claim_id for dc in data_claims} if data_claims is not None else None
    br_by_id: dict[str, BridgeRow] = {}
    if bridge_rows is not None:
        for br in bridge_rows:
            if br.evidence_id:
                br_by_id[br.evidence_id] = br
            if br.file_id:
                br_by_id[br.file_id] = br

    # Track broken evidence IDs so downstream CGH-001/003/005 don't count broken refs as valid support
    broken_evidence_ids: set[str] = set()
    ev_valid_primary: set[str] = set()

    # --- Validate evidence nodes (CGH-002) ---
    for ev in evidence:
        eid = str(ev.get("id") or "").strip()
        kind = str(ev.get("kind") or "").strip().lower()
        ref = str(ev.get("ref") or "").strip()

        if not ref:
            broken_evidence_ids.add(eid)
            findings.append(
                Finding(
                    rule_id="CGH-002",
                    severity=Severity.P0,
                    category="claim_graph",
                    message=f"Evidence node '{eid}' has an empty reference ('ref').",
                    file=target_label,
                    excerpt=f"{eid}: kind={kind}",
                    suggestion="Populate 'ref' with bib:<key>[#p<N>], data:<id>, recman:<id>, card:<id>, or file:<rel_path>.",
                    fingerprint=compute_finding_fingerprint("CGH-002", f"empty_ref:{eid}"),
                )
            )
            continue

        if ref.startswith("bib:"):
            raw_key, _frag = _strip_ref_fragment(ref[4:])
            if not raw_key:
                broken_evidence_ids.add(eid)
                findings.append(
                    Finding(
                        rule_id="CGH-002",
                        severity=Severity.P0,
                        category="claim_graph",
                        message=f"Evidence node '{eid}' has an empty BibTeX key in '{ref}'.",
                        file=target_label,
                        excerpt=ref,
                        suggestion="Specify a valid BibTeX citekey, e.g., bib:Smith2024#p4.",
                        fingerprint=compute_finding_fingerprint("CGH-002", f"bib:{eid}:{ref}"),
                    )
                )
            elif bib_keys is not None and raw_key not in bib_keys and raw_key.lower() not in (bib_keys_low or {}):
                broken_evidence_ids.add(eid)
                findings.append(
                    Finding(
                        rule_id="CGH-002",
                        severity=Severity.P0,
                        category="claim_graph",
                        message=f"Evidence node '{eid}' references BibTeX key '{raw_key}' (from '{ref}'), which is absent from the provided .bib file.",
                        file=target_label,
                        excerpt=ref,
                        suggestion="Add the BibTeX entry or correct the citekey in claim_graph.json.",
                        fingerprint=compute_finding_fingerprint("CGH-002", f"bib_missing:{eid}:{raw_key}"),
                    )
                )

        elif ref.startswith("data:"):
            did, _frag = _strip_ref_fragment(ref[5:])
            if dc_ids is not None and did not in dc_ids:
                broken_evidence_ids.add(eid)
                findings.append(
                    Finding(
                        rule_id="CGH-002",
                        severity=Severity.P0,
                        category="claim_graph",
                        message=f"Evidence node '{eid}' references data claim '{did}', which is absent from data_claims manifest.",
                        file=target_label,
                        excerpt=ref,
                        suggestion="Register this claim ID in data_claims.csv or correct the reference.",
                        fingerprint=compute_finding_fingerprint("CGH-002", f"data_missing:{eid}:{did}"),
                    )
                )
            else:
                ev_valid_primary.add(eid)

        elif ref.startswith("recman:"):
            rid, _frag = _strip_ref_fragment(ref[7:])
            if bridge_rows is not None:
                br = br_by_id.get(rid)
                if br is None:
                    broken_evidence_ids.add(eid)
                    findings.append(
                        Finding(
                            rule_id="CGH-002",
                            severity=Severity.P0,
                            category="claim_graph",
                            message=f"Evidence node '{eid}' references recman record '{rid}', which is absent from evidence_bridge.csv.",
                            file=target_label,
                            excerpt=ref,
                            suggestion="Re-export recman evidence_bridge.csv or update the evidence_id.",
                            fingerprint=compute_finding_fingerprint("CGH-002", f"recman_missing:{eid}:{rid}"),
                        )
                    )
                else:
                    rstat = (br.record_status or "").strip().lower()
                    sstat = (br.sync_status or "").strip().lower()
                    if rstat in _RECMAN_INACTIVE or br.superseded_by or sstat in _RECMAN_BAD_SYNC:
                        broken_evidence_ids.add(eid)
                        findings.append(
                            Finding(
                                rule_id="CGH-002",
                                severity=Severity.P0,
                                category="claim_graph",
                                message=(
                                    f"Evidence node '{eid}' points to stale/drifted recman record '{rid}' "
                                    f"(record_status='{br.record_status}', sync_status='{br.sync_status}', "
                                    f"superseded_by='{br.superseded_by}')."
                                ),
                                file=target_label,
                                excerpt=ref,
                                suggestion="Update the evidence node to the active superseding record or re-verify file hash in recman.",
                                fingerprint=compute_finding_fingerprint("CGH-002", f"recman_bad:{eid}:{rid}"),
                            )
                        )
                    else:
                        ev_valid_primary.add(eid)
            else:
                ev_valid_primary.add(eid)

        elif ref.startswith("file:"):
            fpath, _frag = _strip_ref_fragment(ref[5:])
            if workspace_root is not None:
                ok, _resolved, err = _resolve_workspace_path(fpath, workspace_root)
                if not ok:
                    broken_evidence_ids.add(eid)
                    findings.append(
                        Finding(
                            rule_id="CGH-002",
                            severity=Severity.P0,
                            category="claim_graph",
                            message=f"Evidence node '{eid}' has invalid or missing workspace file reference '{ref}': {err}.",
                            file=target_label,
                            excerpt=ref,
                            suggestion="Use a workspace-relative path to an existing file inside the project directory.",
                            fingerprint=compute_finding_fingerprint("CGH-002", f"file_bad:{eid}:{fpath}"),
                        )
                    )
                elif kind in PRIMARY_DATA_KINDS:
                    ev_valid_primary.add(eid)
            elif kind in PRIMARY_DATA_KINDS:
                ev_valid_primary.add(eid)
        else:
            if kind in PRIMARY_DATA_KINDS:
                ev_valid_primary.add(eid)

    # --- Validate edges & group by claim_id ---
    edges_by_claim: dict[str, list[dict[str, Any]]] = {cid: [] for cid in claim_by_id}
    for idx, edge in enumerate(edges):
        cid = str(edge.get("claim_id") or "").strip()
        eid = str(edge.get("evidence_id") or "").strip()
        rel = str(edge.get("relation") or "").strip().lower()
        if cid not in claim_by_id:
            findings.append(
                Finding(
                    rule_id="CGH-002",
                    severity=Severity.P0,
                    category="claim_graph",
                    message=f"Edge #{idx + 1} references unknown claim_id '{cid}'.",
                    file=target_label,
                    excerpt=f"{cid} --[{rel}]--> {eid}",
                    suggestion="Correct claim_id or add the missing claim node.",
                    fingerprint=compute_finding_fingerprint("CGH-002", f"edge_claim:{cid}:{eid}:{rel}"),
                )
            )
            continue
        if rel != "requires_data" and eid not in ev_by_id:
            findings.append(
                Finding(
                    rule_id="CGH-002",
                    severity=Severity.P0,
                    category="claim_graph",
                    message=f"Edge #{idx + 1} on claim '{cid}' references unknown evidence_id '{eid}'.",
                    file=target_label,
                    excerpt=f"{cid} --[{rel}]--> {eid}",
                    suggestion="Add the missing evidence node or fix the evidence_id.",
                    fingerprint=compute_finding_fingerprint("CGH-002", f"edge_ev:{cid}:{eid}:{rel}"),
                )
            )
            continue
        if rel and rel not in VALID_EDGE_RELATIONS:
            findings.append(
                Finding(
                    rule_id="CGH-002",
                    severity=Severity.P0,
                    category="claim_graph",
                    message=f"Edge #{idx + 1} on claim '{cid}' uses unsupported relation '{rel}'.",
                    file=target_label,
                    excerpt=f"{cid} --[{rel}]--> {eid}",
                    suggestion=f"Use one of: {', '.join(sorted(VALID_EDGE_RELATIONS))}.",
                    fingerprint=compute_finding_fingerprint("CGH-002", f"edge_rel:{cid}:{eid}:{rel}"),
                )
            )
            continue
        edges_by_claim[cid].append(edge)

    # --- Evaluate each claim (CGH-001, CGH-002 manuscript anchor, CGH-003, CGH-004, CGH-005) ---
    supported_claims = 0
    data_backed_claims = 0
    anchored_in_ms = 0
    contradictions_open = 0
    pending_data_gaps = 0

    for cid, claim in claim_by_id.items():
        status = str(claim.get("status") or "planned").strip().lower()
        if status == "retired":
            continue
        ctext = str(claim.get("text") or "").strip()
        clevel = _norm_level(str(claim.get("epistemic_level") or "L3"))
        crank = _LEVEL_RANK.get(clevel, 3)
        cscope = str(claim.get("condition_scope") or "").strip()
        req_data = bool(claim.get("requires_data", False))
        cedges = edges_by_claim.get(cid, [])

        # Check optional manuscript_anchor binding when manuscript is provided
        ms_anchor_text = ""
        raw_anchor = claim.get("manuscript_anchor")
        if manuscript is not None and isinstance(raw_anchor, dict) and (raw_anchor.get("exact") or raw_anchor.get("quote_exact")):
            res = reanchor_locator(raw_anchor, manuscript, allow_fuzzy=True)
            if res.get("matched"):
                anchored_in_ms += 1
                ms_anchor_text = str((res.get("anchor") or {}).get("exact") or "")
            else:
                findings.append(
                    Finding(
                        rule_id="CGH-002",
                        severity=Severity.P0,
                        category="claim_graph",
                        message=f"Claim '{cid}' manuscript_anchor could not be located in the current manuscript ({res.get('anchor_status')}).",
                        file=target_label,
                        excerpt=str(raw_anchor.get("exact") or raw_anchor.get("quote_exact") or "")[:160],
                        suggestion="Update the claim's manuscript_anchor or verify whether the claim was deleted during revision.",
                        anchor=raw_anchor,
                        fingerprint=compute_finding_fingerprint("CGH-002", f"anchor_lost:{cid}"),
                    )
                )

        support_edges = [
            e for e in cedges
            if str(e.get("relation") or "").lower() in ("supports", "derived_from")
            and str(e.get("evidence_id") or "") in ev_by_id
            and str(e.get("evidence_id") or "") not in broken_evidence_ids
        ]
        contradict_edges = [
            e for e in cedges
            if str(e.get("relation") or "").lower() == "contradicts"
            and str(e.get("evidence_id") or "") in ev_by_id
        ]
        qualify_edges = [
            e for e in cedges
            if str(e.get("relation") or "").lower() == "qualifies"
            and str(e.get("evidence_id") or "") in ev_by_id
        ]
        has_req_data_edge = any(str(e.get("relation") or "").lower() == "requires_data" for e in cedges)
        needs_data = req_data or has_req_data_edge

        primary_support_evs = [
            ev_by_id[str(e["evidence_id"])]
            for e in support_edges
            if str(e["evidence_id"]) in ev_valid_primary
            or str(ev_by_id[str(e["evidence_id"])].get("kind") or "").lower() in PRIMARY_DATA_KINDS
        ]
        if primary_support_evs:
            data_backed_claims += 1
        if support_edges:
            supported_claims += 1

        # CGH-005: Pending empirical data requirement
        if needs_data and not primary_support_evs:
            pending_data_gaps += 1
            findings.append(
                Finding(
                    rule_id="CGH-005",
                    severity=Severity.P1,
                    category="claim_graph",
                    message=(
                        f"Claim '{cid}' requires primary empirical data (requires_data=true) "
                        f"but has no valid data/recman/table supporting evidence yet."
                    ),
                    file=target_label,
                    excerpt=f"{cid} ({clevel}, {status}): {ctext[:140]}",
                    suggestion="Link a verified data:<id>, recman:<id>, or table evidence node before moving this claim to 'drafted'.",
                    fingerprint=compute_finding_fingerprint("CGH-005", f"{cid}:{ctext[:80]}"),
                )
            )

        # CGH-001: Unsupported core claim
        # Deep Review fix: do not double-penalize planned claims that already emitted CGH-005 as pre-writing data placeholders!
        if not support_edges:
            if not (status == "planned" and needs_data):
                findings.append(
                    Finding(
                        rule_id="CGH-001",
                        severity=Severity.P0,
                        category="claim_graph",
                        message=f"Claim '{cid}' ({status}, {clevel}) has no valid supporting evidence edge.",
                        file=target_label,
                        excerpt=f"{cid}: {ctext[:150]}",
                        suggestion="Attach at least one verified literature, reading_card, data, or recman evidence node via a 'supports' or 'derived_from' edge.",
                        fingerprint=compute_finding_fingerprint("CGH-001", f"{cid}:{ctext[:80]}"),
                    )
                )
        else:
            # CGH-003: Claim–Evidence epistemic strength upgrade (with primary-data bypass)
            support_ranks: list[int] = []
            for e in support_edges:
                ev = ev_by_id[str(e["evidence_id"])]
                kind = str(ev.get("kind") or "").lower()
                raw_ev_lv = str(ev.get("epistemic_level") or "").strip().upper()
                if kind in PRIMARY_DATA_KINDS:
                    # Verified primary data/recman/table supports up to L2 by default (or L1 if explicitly labeled L1)
                    ev_rank = _LEVEL_RANK.get(raw_ev_lv, 4) if raw_ev_lv else 4
                    ev_rank = max(ev_rank, 4)
                else:
                    ev_rank = _LEVEL_RANK.get(_norm_level(raw_ev_lv), 3)
                support_ranks.append(ev_rank)

            max_ev_rank = max(support_ranks)
            # Flag when claim is strictly stronger than strongest supporting evidence
            # (and specifically when claim is L1/L2 backed only by L3/L4/L5, or rank gap >= 1 for literature-only)
            if crank > max_ev_rank:
                strongest_lbl = next((k for k, v in _LEVEL_RANK.items() if v == max_ev_rank and k.startswith("L")), f"rank={max_ev_rank}")
                findings.append(
                    Finding(
                        rule_id="CGH-003",
                        severity=Severity.P1,
                        category="claim_graph",
                        message=(
                            f"Claim '{cid}' asserts epistemic level {clevel}, which exceeds its strongest "
                            f"supporting evidence ({strongest_lbl})."
                        ),
                        file=target_label,
                        excerpt=f"{cid} ({clevel} > {strongest_lbl}): {ctext[:130]}",
                        suggestion=f"Soften claim '{cid}' to {strongest_lbl} or attach stronger direct primary evidence.",
                        fingerprint=compute_finding_fingerprint("CGH-003", f"{cid}:{clevel}:{strongest_lbl}"),
                    )
                )

        # CGH-004: Unresolved contradiction
        if contradict_edges:
            has_qualification = bool(
                qualify_edges
                or len(cscope) >= 8
                or _CONCESSION_CUES_RE.search(ctext)
                or (ms_anchor_text and _CONCESSION_CUES_RE.search(ms_anchor_text))
            )
            if not has_qualification:
                contradictions_open += 1
                contra_ids = ", ".join(str(e.get("evidence_id") or "") for e in contradict_edges)
                findings.append(
                    Finding(
                        rule_id="CGH-004",
                        severity=Severity.P1,
                        category="claim_graph",
                        message=(
                            f"Claim '{cid}' has contradicting evidence ({contra_ids}) without a "
                            f"'qualifies' edge, explicit condition_scope, or concession framing."
                        ),
                        file=target_label,
                        excerpt=f"{cid} contradicted by {contra_ids}: {ctext[:120]}",
                        suggestion="Add a 'qualifies' edge, record the boundary in condition_scope, or explicitly reconcile the discrepancy in the claim text.",
                        fingerprint=compute_finding_fingerprint("CGH-004", f"{cid}:{contra_ids}"),
                    )
                )

    active_claims = sum(1 for c in claim_by_id.values() if str(c.get("status") or "").lower() != "retired")
    p0_count = sum(1 for f in findings if f.severity == Severity.P0)
    readiness_phase = (
        "pre_writing"
        if pending_data_gaps > 0 or any(str(c.get("status") or "").lower() == "planned" for c in claim_by_id.values())
        else ("ready_for_audit" if p0_count == 0 else "drafting")
    )

    return AuditReport(
        target=target_label,
        profile="claim_graph",
        findings=findings,
        executed_rules=executed_rules,
        metrics={
            "questions_count": len(questions),
            "claims_count": active_claims,
            "evidence_count": len(ev_by_id),
            "edges_count": len(edges),
            "supported_claims": supported_claims,
            "data_backed_claims": data_backed_claims,
            "anchored_in_manuscript": anchored_in_ms,
            "contradictions_open": contradictions_open,
            "pending_data_gaps": pending_data_gaps,
            "readiness_phase": readiness_phase,
        },
    )


def render_claim_graph_markdown(graph: dict[str, Any], report: AuditReport | None = None, *, lang: str = "en") -> str:
    """Render an outline-ready Markdown Argument Map from a Claim Graph (no PROV bloat)."""
    is_zh = lang.lower().startswith("zh")
    ev_by_id = {str(e.get("id") or ""): e for e in (graph.get("evidence") or [])}
    edges = graph.get("edges") or []
    lines: list[str] = []
    title = "论证-文献-数据证据链提纲 (Claim Graph)" if is_zh else "Argument–Literature–Data Outline (Claim Graph)"
    lines.append(f"# {title}\n")
    lines.append(f"- **Manuscript**: `{graph.get('manuscript_id', 'draft')}` | **Schema**: `v{graph.get('schema_version', '1.0')}`")
    if report is not None:
        m = report.metrics
        lines.append(
            f"- **Audit Summary**: P0={report.counts['P0']}, P1={report.counts['P1']}, P2={report.counts['P2']} | "
            f"Claims={m.get('claims_count', 0)}, Supported={m.get('supported_claims', 0)}, "
            f"Data-Backed={m.get('data_backed_claims', 0)}, Pending Data Gaps={m.get('pending_data_gaps', 0)}"
        )
    lines.append("")

    if graph.get("questions"):
        lines.append("## Research Questions" if not is_zh else "## 研究问题")
        for q in graph["questions"]:
            lines.append(f"- **{q.get('id')}** ({q.get('target_section', 'Intro')}): {q.get('text', '')}")
        lines.append("")

    lines.append("## Claims & Evidence Chains" if not is_zh else "## 核心论点与证据链")
    for c in graph.get("claims") or []:
        cid = str(c.get("id") or "")
        lines.append(
            f"### {cid} [{c.get('epistemic_level', 'L3')} · {c.get('status', 'planned')} · {c.get('section', 'Body')}]"
        )
        lines.append(f"{c.get('text', '')}")
        if c.get("condition_scope"):
            lines.append(f"- *Scope / Boundary*: {c['condition_scope']}")
        if c.get("requires_data"):
            lines.append("- *Empirical Data Required*: Yes")
        cedges = [e for e in edges if str(e.get("claim_id") or "") == cid]
        if cedges:
            for e in cedges:
                ev = ev_by_id.get(str(e.get("evidence_id") or ""), {})
                rel = e.get("relation", "supports")
                lines.append(
                    f"- `--[{rel}]-->` **{e.get('evidence_id')}** (`{ev.get('kind', '?')}`, `{ev.get('ref', '?')}`, "
                    f"{ev.get('epistemic_level', '')}): {str(ev.get('quote') or ev.get('notes') or '')[:140]}"
                )
        else:
            lines.append("- *(No linked evidence edges yet)*")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_claim_graph_mermaid(graph: dict[str, Any]) -> str:
    """Render a compact Mermaid directed graph of Questions -> Claims -> Evidence."""
    def _esc(s: str, limit: int = 44) -> str:
        t = canonicalize_text(s).replace('"', "'").replace("[", "(").replace("]", ")")
        return t[:limit] + ("..." if len(t) > limit else "")

    out = ["graph LR"]
    for q in graph.get("questions") or []:
        qid = re.sub(r"[^A-Za-z0-9_]", "_", str(q.get("id") or "Q"))
        out.append(f'  {qid}["{q.get("id")}: {_esc(str(q.get("text", "")), 36)}"]')
    for c in graph.get("claims") or []:
        cid = re.sub(r"[^A-Za-z0-9_]", "_", str(c.get("id") or "C"))
        out.append(f'  {cid}["{c.get("id")} ({c.get("epistemic_level", "L3")}): {_esc(str(c.get("text", "")), 38)}"]')
        pq = str(c.get("parent_question") or "").strip()
        if pq:
            pqid = re.sub(r"[^A-Za-z0-9_]", "_", pq)
            out.append(f"  {pqid} --> {cid}")
    for ev in graph.get("evidence") or []:
        eid = re.sub(r"[^A-Za-z0-9_]", "_", str(ev.get("id") or "E"))
        out.append(f'  {eid}(["{ev.get("id")}: {_esc(str(ev.get("ref", "")), 36)}"])')
    for edge in graph.get("edges") or []:
        cid = re.sub(r"[^A-Za-z0-9_]", "_", str(edge.get("claim_id") or ""))
        eid = re.sub(r"[^A-Za-z0-9_]", "_", str(edge.get("evidence_id") or ""))
        rel = str(edge.get("relation") or "supports")
        if cid and eid:
            out.append(f"  {eid} -->|{rel}| {cid}")
    return "\n".join(out) + "\n"


def export_citation_strength_rows(graph: dict[str, Any]) -> list[dict[str, str]]:
    """Export BibTeX-backed literature evidence nodes as CIT-005 `citation_strength.csv` rows."""
    by_key: dict[str, dict[str, str]] = {}
    for ev in graph.get("evidence") or []:
        ref = str(ev.get("ref") or "").strip()
        if not ref.startswith("bib:"):
            continue
        key, _ = _strip_ref_fragment(ref[4:])
        if not key:
            continue
        lvl = _norm_level(str(ev.get("epistemic_level") or "L3"))
        note = sanitize_untrusted_text(ev.get("condition_scope") or ev.get("quote") or "", 180)
        prev = by_key.get(key)
        if prev is None or _LEVEL_RANK.get(lvl, 3) < _LEVEL_RANK.get(prev["source_epistemic_level"], 3):
            by_key[key] = {
                "citekey": key,
                "source_epistemic_level": lvl,
                "notes": note,
            }
    return list(by_key.values())

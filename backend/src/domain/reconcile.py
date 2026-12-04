"""Reconcile candidate pairings and decide which pieces are safe to hand off.

Every perfect matching admitted by the current candidate relation is a distinct
配法. Each one is re-clustered on the re-measured dimensions and scored against
the same gate as the basket workflow. A piece is handed over directly only when,
across *every* gate-passing pairing, it stays inside the gate and belongs to the
same aligned sorting family (标样); the remaining pieces stay in manual review.
Cluster labels produced by different pairings are aligned by maximum member
overlap rather than by their ordinal R1/R2 names.
"""
from src.domain.numeric import number
from src.domain.pairing import PairingError, perfect_matchings
from src.domain.remeasure import cluster


GATE_METRIC = "compatible_share"
GATE_OPERATOR = ">="
GATE_THRESHOLD = 0.72
MANUAL_GROUP = "manual_review"


def _group_members(assignments):
    members = {}
    for original_id, item in assignments.items():
        members.setdefault(item["group"], set()).add(original_id)
    return members


def _align_groups(baseline_members, other_members):
    """Map each other-pairing group label onto the most overlapping baseline label."""
    aligned = {}
    used = set()
    candidates = sorted(other_members, key=lambda label: (-len(other_members[label]), label))
    for other_label in candidates:
        best_label, best_overlap = None, 0
        for base_label, base_members in baseline_members.items():
            if base_label in used:
                continue
            overlap = len(base_members & other_members[other_label])
            if overlap > best_overlap:
                best_label, best_overlap = base_label, overlap
        if best_label is None:
            aligned[other_label] = MANUAL_GROUP
        else:
            aligned[other_label] = best_label
            used.add(best_label)
    return aligned


def evaluate(originals, remeasures, edges, cut_distance):
    """Evaluate all candidate pairings and split pieces into handoff vs review."""
    try:
        mappings = perfect_matchings(originals, remeasures, edges)
    except PairingError:
        raise
    pairing_reports = []
    for ordinal, mapping in enumerate(mappings, start=1):
        outcome = cluster(originals, remeasures, mapping, cut_distance)
        passed = outcome["metric"] >= GATE_THRESHOLD
        pairing_reports.append({
            "pairing_no": ordinal,
            "mapping": [
                {"original_id": original_id, "remeasure_id": remeasure_id}
                for original_id, remeasure_id in sorted(mapping.items())
            ],
            GATE_METRIC: outcome["metric"],
            "gate_passed": bool(passed),
            "groups": outcome["groups"],
            "numeric_ranges": outcome["numeric_ranges"],
            "assignments": outcome["assignments"],
        })

    passed_reports = [report for report in pairing_reports if report["gate_passed"]]
    all_passed = len(passed_reports) == len(pairing_reports)
    original_ids = sorted(card["id"] for card in originals)

    stable, review = [], []
    if all_passed:
        baseline = pairing_reports[0]
        baseline_members = _group_members(baseline["assignments"])
        aligned_families = []
        for report in passed_reports:
            alignment = _align_groups(baseline_members, _group_members(report["assignments"]))
            aligned_families.append({
                original_id: alignment[item["group"]]
                for original_id, item in report["assignments"].items()
            })
        for original_id in original_ids:
            within_gate_everywhere = all(
                report["assignments"][original_id]["within_gate"] for report in passed_reports
            )
            families = {aligned[original_id] for aligned in aligned_families}
            first = baseline["assignments"][original_id]
            entry = {
                "original_id": original_id,
                "remeasure_id": first["remeasure_id"],
                "group": first["group"],
                "exemplar_original_id": first["exemplar_original_id"],
            }
            # Stable = inside the gate in every pairing and assigned to one and
            # the same aligned sorting family regardless of which pairing wins.
            if within_gate_everywhere and len(families) == 1 and first["group"] != MANUAL_GROUP:
                stable.append(entry)
            else:
                review.append(original_id)
    else:
        review = original_ids

    metrics = {
        GATE_METRIC: number(min(report[GATE_METRIC] for report in pairing_reports)),
        "pairing_count": len(pairing_reports),
        "gate_passing_pairings": len(passed_reports),
        "threshold": GATE_THRESHOLD,
        "stable_handoff_pieces": len(stable),
        "review_pieces": len(review),
    }
    return {
        "all_pairings_passed_gate": all_passed,
        "handoff_eligible": all_passed and bool(stable),
        "metrics": metrics,
        "pairings": pairing_reports,
        "stable_handoff": stable,
        "review_original_ids": review,
    }


def choose_pairing(report):
    """Select the auditable 配法 to cite on a handoff record.

    Prefer the best gate metric; break ties by the lowest ordinal so the same
    report always books the same pairing basis deterministically.
    """
    chosen = max(report["pairings"], key=lambda item: (item[GATE_METRIC], -item["pairing_no"]))
    return {
        "pairing_no": chosen["pairing_no"],
        "mapping": chosen["mapping"],
        "edge_scope": "current candidate relation",
        "gate_metric": GATE_METRIC,
        "threshold": report["metrics"]["threshold"],
        "observed": chosen[GATE_METRIC],
    }

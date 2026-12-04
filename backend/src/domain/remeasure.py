"""Re-cluster a pairing using the re-measured geometry instead of the original cards.

Each candidate 配法 pairs every original card with a re-measurement card. The
hand-off decision must be based on the re-measured dimensions, so clustering is
rebuilt for every pairing rather than inherited from the original card groups.
"""
import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

from src.domain.numeric import matrix, number


NUMERIC = ("thickness_mm", "width_mm")
MIN_GROUP_COUNT = 3


def remeasure_rows(originals, remeasures, mapping):
    """Project a perfect matching onto rows carrying re-measured dimensions."""
    by_id = {card["id"]: card for card in remeasures}
    rows = []
    for original in sorted(originals, key=lambda card: card["id"]):
        card = by_id[mapping[original["id"]]]
        rows.append({
            "original_id": original["id"],
            "remeasure_id": card["id"],
            "thickness_mm": card["thickness_mm"],
            "width_mm": card["width_mm"],
        })
    return rows


def _distance_table(rows, ranges):
    numeric = matrix(rows, NUMERIC)
    gaps = np.abs(numeric[:, None, :] - numeric[None, :, :])
    scaled = np.minimum(1.0, gaps / ranges).sum(axis=2)
    return scaled / len(NUMERIC)


def cluster(originals, remeasures, mapping, cut_distance):
    """Cluster matched pieces by re-measured dimensions and pick group exemplars."""
    rows = remeasure_rows(originals, remeasures, mapping)
    if len(rows) < 2 * MIN_GROUP_COUNT:
        raise ValueError("Collect at least six paired cards before re-clustering.")
    numeric = matrix(rows, NUMERIC)
    ranges = np.ptp(numeric, axis=0)
    ranges[ranges < 1e-10] = 1e-10
    distances = _distance_table(rows, ranges)
    condensed = squareform(distances, checks=False)
    if np.ptp(condensed) <= 1e-9:
        raise ValueError("Re-measured dimensions have insufficient variation for grouping.")
    labels = fcluster(linkage(condensed, method="average"), t=cut_distance, criterion="distance")
    groups = []
    for label in sorted(set(labels)):
        member_idx = np.flatnonzero(labels == label)
        if len(member_idx) < MIN_GROUP_COUNT:
            continue
        # The exemplar is the piece with the smallest mean distance to its group.
        center = member_idx[distances[np.ix_(member_idx, member_idx)].mean(axis=1).argmin()]
        groups.append({
            "index": int(label),
            "member_idx": member_idx.tolist(),
            "exemplar_original_id": rows[center]["original_id"],
        })
    if len(groups) < 2:
        raise ValueError("Re-clustering produced fewer than two adequately supported groups.")
    # Stable, dimension-ordered group labels R1, R2, ... across identical inputs.
    groups.sort(key=lambda group: (
        float(np.median(numeric[group["member_idx"], 0])),
        float(np.median(numeric[group["member_idx"], 1])),
    ))
    assignments = {}
    group_info = []
    for rank, group in enumerate(groups, start=1):
        group_id = f"R{rank}"
        info = {"group": group_id, "piece_count": len(group["member_idx"]),
                "exemplar_original_id": group["exemplar_original_id"]}
        group_info.append(info)
        for index in group["member_idx"]:
            row = rows[index]
            own = distances[index, group["member_idx"]].mean()
            assignments[row["original_id"]] = {
                "group": group_id,
                "exemplar_original_id": group["exemplar_original_id"],
                "group_distance": number(own),
                "within_gate": bool(own <= cut_distance),
                "remeasure_id": row["remeasure_id"],
            }
    for row in rows:
        assignments.setdefault(row["original_id"], {
            "group": "manual_review",
            "exemplar_original_id": None,
            "group_distance": None,
            "within_gate": False,
            "remeasure_id": row["remeasure_id"],
        })
    compatible = sum(1 for item in assignments.values() if item["within_gate"])
    metric = number(compatible / len(assignments))
    return {
        "metric": metric,
        "compatible_pieces": compatible,
        "piece_count": len(assignments),
        "groups": group_info,
        "assignments": assignments,
        "numeric_ranges": dict(zip(NUMERIC, map(number, ranges))),
    }

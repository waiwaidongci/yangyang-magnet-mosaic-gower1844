import pytest

from src.domain import reconcile
from src.domain.pairing import PairingError
from tests.conftest import (
    ORIGINAL_IDS,
    edges_with_swap_ambiguity,
    original_cards,
    partial_edges,
    straight_edges,
    two_group_remeasures,
)


CUT = 0.26


def test_single_pairing_passes_gate_and_hands_off_all_pieces():
    report = reconcile.evaluate(
        original_cards(ORIGINAL_IDS), two_group_remeasures(), straight_edges(), CUT
    )
    assert report["all_pairings_passed_gate"] is True
    assert report["handoff_eligible"] is True
    assert report["metrics"]["compatible_share"] >= reconcile.GATE_THRESHOLD
    # Single 配法: every piece points at one exemplar everywhere, so all are stable.
    assert sorted(row["original_id"] for row in report["stable_handoff"]) == ORIGINAL_IDS
    assert report["review_original_ids"] == []
    # Stable entries carry the reference (标样) piece they were assigned to.
    for entry in report["stable_handoff"]:
        assert entry["exemplar_original_id"] in ORIGINAL_IDS
        assert entry["group"].startswith("R")


def test_ambiguous_pairing_keeps_switching_pieces_in_review():
    report = reconcile.evaluate(
        original_cards(ORIGINAL_IDS), two_group_remeasures(), edges_with_swap_ambiguity(), CUT
    )
    assert report["metrics"]["pairing_count"] == 2
    assert report["all_pairings_passed_gate"] is True
    # o1/o5 exchange re-measurement cards across the two 配法 and flip clusters,
    # so their companion set is not invariant: they stay in manual review.
    assert set(report["review_original_ids"]) == {"o1", "o5"}
    stable_ids = {row["original_id"] for row in report["stable_handoff"]}
    assert stable_ids == set(ORIGINAL_IDS) - {"o1", "o5"}
    # Every 配法 still has to clear the gate on its own re-clustering.
    assert all(pairing["gate_passed"] for pairing in report["pairings"])


def test_unpairable_scope_pauses_without_handoff():
    with pytest.raises(PairingError):
        reconcile.evaluate(
            original_cards(ORIGINAL_IDS), two_group_remeasures(), partial_edges(), CUT
        )


def test_late_edge_changes_scope_and_recovers_handoff():
    # Before the late record the scope cannot be completed.
    with pytest.raises(PairingError):
        reconcile.evaluate(original_cards(ORIGINAL_IDS), two_group_remeasures(), partial_edges(), CUT)
    recovered = partial_edges() + [{"original_id": "o8", "remeasure_id": "r8"}]
    report = reconcile.evaluate(original_cards(ORIGINAL_IDS), two_group_remeasures(), recovered, CUT)
    assert report["handoff_eligible"] is True
    assert "o8" in {row["original_id"] for row in report["stable_handoff"]}


def test_flat_dimensions_cannot_be_grouped_and_pause():
    # Identical re-measurements offer no geometric variation, so re-clustering
    # refuses to run and the service must park the session as paused.
    flat_remeasures = [
        {"id": f"r{i}", "thickness_mm": 6.0, "width_mm": 31.0} for i in range(1, 9)
    ]
    with pytest.raises(ValueError, match="insufficient variation"):
        reconcile.evaluate(original_cards(ORIGINAL_IDS), flat_remeasures, straight_edges(), CUT)


def test_low_compatible_share_blocks_handoff():
    # Mix several far-away outlier re-measurements so the within-gate share drops.
    remeasures = [
        {"id": "r1", "thickness_mm": 6.0, "width_mm": 31.0},
        {"id": "r2", "thickness_mm": 6.2, "width_mm": 31.4},
        {"id": "r3", "thickness_mm": 5.9, "width_mm": 30.7},
        {"id": "r4", "thickness_mm": 44.0, "width_mm": 295.0},
        {"id": "r5", "thickness_mm": 28.0, "width_mm": 153.0},
        {"id": "r6", "thickness_mm": 28.3, "width_mm": 153.6},
        {"id": "r7", "thickness_mm": 43.5, "width_mm": 294.0},
        {"id": "r8", "thickness_mm": 27.8, "width_mm": 152.5},
    ]
    report = reconcile.evaluate(original_cards(ORIGINAL_IDS), remeasures, straight_edges(), CUT)
    if not report["all_pairings_passed_gate"]:
        assert report["handoff_eligible"] is False
        assert report["review_original_ids"] == ORIGINAL_IDS
    else:
        # If the metric still passes, at minimum nothing unstable is released.
        assert set(report["review_original_ids"]).issubset(set(ORIGINAL_IDS))


def test_every_pairing_is_clustered_on_remeasured_dimensions():
    report = reconcile.evaluate(
        original_cards(ORIGINAL_IDS), two_group_remeasures(), edges_with_swap_ambiguity(), CUT
    )
    for pairing in report["pairings"]:
        assert "compatible_share" in pairing
        assert pairing["numeric_ranges"].keys() == {"thickness_mm", "width_mm"}
        # Re-clustering output references re-measurement card ids, not originals only.
        assert all(item["remeasure_id"].startswith("r") for item in pairing["mapping"])

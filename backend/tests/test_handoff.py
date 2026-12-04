"""First-writer-wins semantics and auditable handoff basis."""
from pathlib import Path

import pytest

from src.domain import reconcile
from tests.conftest import (
    ORIGINAL_IDS,
    edges_with_swap_ambiguity,
    original_cards,
    straight_edges,
    two_group_remeasures,
)


CUT = 0.26


class BookingTable:
    """In-memory mirror of the pair_confirmations unique constraints."""

    def __init__(self):
        self.by_original = {}
        self.by_remeasure = {}
        self.rows = []

    def book(self, original_id, remeasure_id, actor):
        if original_id in self.by_original or remeasure_id in self.by_remeasure:
            raise KeyError("unique_violation")
        self.by_original[original_id] = remeasure_id
        self.by_remeasure[remeasure_id] = original_id
        self.rows.append((original_id, remeasure_id, actor))


def test_concurrent_conflicting_confirmations_first_booked_wins():
    table = BookingTable()
    # Two operators concurrently confirm incompatible pairs for the same original.
    table.book("o1", "r1", actor="alice")
    with pytest.raises(KeyError):
        table.book("o1", "r2", actor="bob")
    # And the same re-measurement card cannot be double-booked either.
    with pytest.raises(KeyError):
        table.book("o2", "r1", actor="bob")
    assert table.by_original["o1"] == "r1"
    assert table.rows == [("o1", "r1", "alice")]


def test_migration_enforces_first_writer_unique_constraints():
    migration = (
        Path(__file__).resolve().parents[1] / "migrations" / "002_reconciliation.sql"
    ).read_text(encoding="utf-8")
    assert "UNIQUE (session_id, original_id)" in migration
    assert "UNIQUE (session_id, remeasure_id)" in migration
    assert "UNIQUE (session_id, original_id, remeasure_id)" in migration


def test_handoff_records_the_pairing_basis_used():
    report = reconcile.evaluate(
        original_cards(ORIGINAL_IDS), two_group_remeasures(), edges_with_swap_ambiguity(), CUT
    )
    chosen = reconcile.choose_pairing(report)
    # Read-back must be able to reconstruct the exact 对号 basis of the handoff.
    assert chosen["pairing_no"] >= 1
    assert len(chosen["mapping"]) == len(ORIGINAL_IDS)
    assert chosen["gate_metric"] == "compatible_share"
    assert chosen["observed"] >= chosen["threshold"]
    mapping_lookup = {item["original_id"]: item["remeasure_id"] for item in chosen["mapping"]}
    # Every stable handoff piece is traceable to a pair inside the chosen mapping.
    for piece in report["stable_handoff"]:
        assert piece["original_id"] in mapping_lookup
        assert mapping_lookup[piece["original_id"]] == piece["remeasure_id"]


def test_handoff_basis_remains_inside_candidate_relation():
    report = reconcile.evaluate(
        original_cards(ORIGINAL_IDS), two_group_remeasures(), straight_edges(), CUT
    )
    chosen = reconcile.choose_pairing(report)
    edge_set = {(edge["original_id"], edge["remeasure_id"]) for edge in straight_edges()}
    for item in chosen["mapping"]:
        assert (item["original_id"], item["remeasure_id"]) in edge_set

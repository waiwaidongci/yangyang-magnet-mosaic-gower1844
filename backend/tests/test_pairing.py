import pytest

from src.domain.pairing import PairingError, perfect_matchings
from tests.conftest import (
    ORIGINAL_IDS,
    edges_with_swap_ambiguity,
    original_cards,
    partial_edges,
    straight_edges,
    two_group_remeasures,
)


def test_single_perfect_matching_is_one_to_one():
    mappings = perfect_matchings(original_cards(ORIGINAL_IDS), two_group_remeasures(), straight_edges())
    assert len(mappings) == 1
    mapping = mappings[0]
    assert set(mapping) == set(ORIGINAL_IDS)                      # every original covered
    assert sorted(mapping.values()) == sorted(f"r{i}" for i in range(1, 9))  # each remeasure used once


def test_ambiguous_relation_yields_two_distinct_pairings():
    mappings = perfect_matchings(
        original_cards(ORIGINAL_IDS), two_group_remeasures(), edges_with_swap_ambiguity()
    )
    assert len(mappings) == 2
    # The two 配法 differ exactly on the ambiguous o1/o5 cross-group pair.
    assert {mappings[0]["o1"], mappings[0]["o5"]} == {"r1", "r5"}
    assert mappings[0]["o1"] != mappings[1]["o1"]
    assert mappings[0]["o5"] != mappings[1]["o5"]
    # Unambiguous cards keep the same re-measurement card in every 配法.
    for card_id in ("o2", "o3", "o4", "o6", "o7", "o8"):
        assert mappings[0][card_id] == mappings[1][card_id]


def test_missing_edge_blocks_perfect_matching():
    with pytest.raises(PairingError):
        perfect_matchings(original_cards(ORIGINAL_IDS), two_group_remeasures(), partial_edges())


def test_late_record_restores_a_full_pairing():
    # A late 对号 record extends the scope and pairing becomes possible again.
    edges = partial_edges() + [{"original_id": "o8", "remeasure_id": "r8"}]
    mappings = perfect_matchings(original_cards(ORIGINAL_IDS), two_group_remeasures(), edges)
    assert len(mappings) == 1
    assert mappings[0]["o8"] == "r8"


def test_unknown_card_rejected():
    bad = straight_edges() + [{"original_id": "o999", "remeasure_id": "r1"}]
    with pytest.raises(PairingError):
        perfect_matchings(original_cards(ORIGINAL_IDS), two_group_remeasures(), bad)


def test_duplicate_edge_rejected():
    bad = straight_edges() + [{"original_id": "o1", "remeasure_id": "r1"}]
    with pytest.raises(PairingError):
        perfect_matchings(original_cards(ORIGINAL_IDS), two_group_remeasures(), bad)

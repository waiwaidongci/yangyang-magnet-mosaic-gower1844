"""Deterministic card fixtures for the original / re-measurement reconciliation."""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def original_cards(ids):
    return [{"id": card_id} for card_id in ids]


def remeasure_card(card_id, thickness, width):
    return {"id": card_id, "thickness_mm": thickness, "width_mm": width}


def two_group_remeasures():
    # Two clearly separated geometric groups (thickness 6 vs 28, width 31 vs 153).
    return [
        remeasure_card("r1", 6.0, 31.0),
        remeasure_card("r2", 6.3, 31.8),
        remeasure_card("r3", 5.8, 30.4),
        remeasure_card("r4", 6.1, 31.2),
        remeasure_card("r5", 28.0, 153.0),
        remeasure_card("r6", 28.4, 153.8),
        remeasure_card("r7", 27.7, 152.4),
        remeasure_card("r8", 28.1, 153.2),
    ]


ORIGINAL_IDS = [f"o{i}" for i in range(1, 9)]


def straight_edges():
    # One-to-one edges: a single perfect matching.
    return [{"original_id": f"o{i}", "remeasure_id": f"r{i}"} for i in range(1, 9)]


def edges_with_swap_ambiguity():
    # o1 (thin group) and o5 (thick group) may exchange re-measurement cards:
    # two perfect matchings exist, and the two cards flip clusters between them.
    edges = straight_edges()
    edges.append({"original_id": "o1", "remeasure_id": "r5"})
    edges.append({"original_id": "o5", "remeasure_id": "r1"})
    return edges


def partial_edges():
    # o8 has no edge: cannot form a perfect matching until a late record arrives.
    return [edge for edge in straight_edges() if edge["original_id"] != "o8"]

"""Pair original piece cards with re-measurement cards over candidate relations.

The candidate relation is a bipartite graph: every edge joins one original card
to one re-measurement card it may correspond to. A valid handoff needs a
perfect matching that covers both card sets one-to-one. When several perfect
matchings exist, each of them is a candidate "配法" that must be re-clustered and
checked against the handoff gate.
"""


class PairingError(ValueError):
    """Raised when the candidate relation cannot support one-to-one pairing."""


def adjacency(originals, remeasures, edges):
    """Build and validate the bipartite adjacency from candidate edges."""
    left = {card["id"] for card in originals}
    right = {card["id"] for card in remeasures}
    if len(left) != len(originals):
        raise PairingError("Original card identifiers must be unique.")
    if len(right) != len(remeasures):
        raise PairingError("Re-measurement card identifiers must be unique.")
    neighbors = {card_id: set() for card_id in left}
    seen = set()
    for edge in edges:
        o_id, r_id = edge["original_id"], edge["remeasure_id"]
        if o_id not in left:
            raise PairingError(f"Candidate edge references unknown original card {o_id}.")
        if r_id not in right:
            raise PairingError(f"Candidate edge references unknown re-measurement card {r_id}.")
        key = (o_id, r_id)
        if key in seen:
            raise PairingError(f"Duplicate candidate edge {o_id} -> {r_id}.")
        seen.add(key)
        neighbors[o_id].add(r_id)
    orphan_left = sorted(card_id for card_id, options in neighbors.items() if not options)
    if orphan_left:
        raise PairingError(f"Original cards without a candidate edge: {', '.join(orphan_left)}.")
    covered_right = {card_id for options in neighbors.values() for card_id in options}
    orphan_right = sorted(right - covered_right)
    if orphan_right:
        raise PairingError(f"Re-measurement cards without a candidate edge: {', '.join(orphan_right)}.")
    return neighbors


def perfect_matchings(originals, remeasures, edges, *, limit=200):
    """Enumerate every distinct perfect matching in a deterministic order.

    Returns a list of ``(original_id, remeasure_id)`` tuples sorted by original
    identifier. Raises :class:`PairingError` when no perfect matching exists or
    the search space is too large to evaluate exhaustively.
    """
    neighbors = adjacency(originals, remeasures, edges)
    ordered_left = sorted(neighbors)
    results = []

    def search(index, used_right, assignment):
        if len(results) >= limit:
            return
        if index == len(ordered_left):
            results.append(tuple(assignment))
            return
        o_id = ordered_left[index]
        # Most constrained remaining choices first keeps the search bounded.
        options = sorted(neighbors[o_id] - used_right)
        for r_id in options:
            assignment.append((o_id, r_id))
            used_right.add(r_id)
            search(index + 1, used_right, assignment)
            used_right.discard(r_id)
            assignment.pop()

    search(0, set(), [])
    if not results:
        raise PairingError("The candidate relation admits no one-to-one pairing covering both card sets.")
    if len(results) >= limit:
        raise PairingError(f"More than {limit} candidate pairings; narrow the candidate relation before handoff.")
    return [dict(pairs) for pairs in results]


def confirmed_map(confirmed):
    """Project persisted confirmations onto an ``original_id -> remeasure_id`` map."""
    return {row["original_id"]: row["remeasure_id"] for row in confirmed}

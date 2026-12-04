"""Application services for card reconciliation and scope-aware handoff."""
from src.database import pool
from src.domain import reconcile
from src.domain.pairing import PairingError
from src.errors import Problem
from src.models import audit, reconciliation as store


def _edges_payload(edges):
    return [{"original_id": row["original_id"], "remeasure_id": row["remeasure_id"]} for row in edges]


def create(data, actor_id):
    originals = [card.model_dump() for card in data.originals]
    remeasures = [card.model_dump() for card in data.remeasures]
    edges = [edge.model_dump() for edge in data.edges]
    with pool.connection() as conn:
        session = store.create_session(conn, data, actor_id)
        report, state = _evaluate(originals, remeasures, edges, data.cut_distance)
        store.update_state(conn, session["id"], state, report)
        return store.get_session(conn, session["id"])


def _evaluate(originals, remeasures, edges, cut_distance):
    try:
        report = reconcile.evaluate(originals, remeasures, edges, cut_distance)
    except PairingError as error:
        return {"reason": str(error)}, "paused"
    except ValueError as error:
        return {"reason": str(error)}, "paused"
    state = "ready" if report["handoff_eligible"] else "paused"
    return report, state


def detail(session_id):
    with pool.connection() as conn:
        session = store.get_session(conn, session_id)
        edges = store.current_edges(conn, session_id)
        confirmations = store.confirmations(conn, session_id)
        handoff = store.latest_handoff(conn, session_id)
    return {
        **session,
        "edges": edges,
        "confirmations": confirmations,
        "latest_handoff": handoff,
    }


def extend_scope(session_id, data, actor_id):
    """Late 对号 records widen the candidate relation; the new scope supersedes it."""
    with pool.connection() as conn:
        session = store.get_session(conn, session_id, lock=True)
        if session["state"] == "handoff_locked":
            raise Problem(409, "handoff_locked",
                          "A handoff is locked for this session. Open a new session for further 对号 records.")
        new_scope = session["scope_version"] + 1
        store.append_edges(conn, session_id, data.edges, actor_id, new_scope)
        edges = store.current_edges(conn, session_id)
        report, state = _evaluate(
            session["originals"], session["remeasures"], _edges_payload(edges), float(session["cut_distance"]),
        )
        store.update_state(conn, session_id, state, report)
        refreshed = store.get_session(conn, session_id)
        if state == "paused":
            audit.record(conn, actor_id, "reconciliation.paused", session_id,
                         {"scope_version": new_scope, "reason": report.get("reason")})
        return refreshed


def confirm_pair(session_id, data, actor_id):
    """Book one pair. Unique constraints make the first committed writer win."""
    with pool.connection() as conn:
        session = store.get_session(conn, session_id, lock=True)
        if session["state"] == "handoff_locked":
            raise Problem(409, "handoff_locked", "Pairings cannot change after the handoff is locked.")
        edge_lookup = store.edge_id_map(conn, session_id)
        basis = edge_lookup.get((data.original_id, data.remeasure_id))
        if basis is None:
            raise Problem(422, "edge_not_in_scope",
                          "That pair is not part of the current candidate relation (scope "
                          f"v{session['scope_version']}).")
        known_originals = {card["id"] for card in session["originals"]}
        known_remeasures = {card["id"] for card in session["remeasures"]}
        if data.original_id not in known_originals or data.remeasure_id not in known_remeasures:
            raise Problem(422, "unknown_card", "The pair references a card that does not belong to this session.")
        return store.add_confirmation(
            conn, session_id, data.original_id, data.remeasure_id,
            session["scope_version"], [basis], actor_id,
        )


def book_handoff(session_id, actor_id):
    """Hand over only the pieces stable across every gate-passing pairing."""
    with pool.connection() as conn:
        session = store.get_session(conn, session_id, lock=True)
        if session["state"] == "handoff_locked":
            existing = store.latest_handoff(conn, session_id)
            return {"session_id": session_id, "handoff": existing, "deduped": True}
        if session["state"] != "ready":
            raise Problem(409, "handoff_not_ready",
                          "Handoff is suspended: not every pairing passed the gate or no stable piece exists.")
        report = session["report"]
        chosen = reconcile.choose_pairing(report)
        handoff = store.add_handoff(conn, session, report, chosen, actor_id)
        store.update_state(conn, session_id, "handoff_locked", report)
        return {"session_id": session_id, "handoff": store.latest_handoff(conn, session_id), "deduped": False}


def read_handoffs(session_id):
    with pool.connection() as conn:
        session = store.get_session(conn, session_id)
        handoffs = store.list_handoffs(conn, session_id)
        edges = store.current_edges(conn, session_id)
    return {
        "session_id": session_id,
        "state": session["state"],
        "scope_version": session["scope_version"],
        "candidate_edges": _edges_payload(edges),
        "handoffs": handoffs,
    }

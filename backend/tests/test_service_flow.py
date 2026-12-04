"""End-to-end service lifecycle driven against an in-memory store.

The fake connection reproduces the relational semantics that PostgreSQL enforces
in production (unique constraints, row locking, scoped edges) so the full
service flow can be exercised without a running database.
"""
from contextlib import contextmanager
from uuid import uuid4

import pytest

from src.database import pool
from src.errors import Problem
from src.schemas.reconciliation import ConfirmationInput, LateEdgesInput, ReconciliationInput
from src.services import reconciliation as svc
from tests.conftest import (
    ORIGINAL_IDS,
    edges_with_swap_ambiguity,
    original_cards,
    partial_edges,
    straight_edges,
    two_group_remeasures,
)


class UniqueViolation(Exception):
    """Mirrors psycopg.errors.UniqueViolation for the in-memory store."""


def unwrap(value):
    return value.obj if hasattr(value, "obj") else value


class FakeConn:
    def __init__(self, state):
        self.state = state

    def execute(self, sql, params=None):
        state = self.state
        compact = " ".join(sql.split())
        params = params or []

        if "INSERT INTO reconciliation_sessions" in compact:
            session_id, name, cut, originals, remeasures, actor = params
            if name in state["session_names"]:
                return _Result(None)
            state["session_names"].add(name)
            row = {"id": session_id, "name": name, "cut_distance": cut,
                   "scope_version": 1, "state": "open", "report": None,
                   "originals": unwrap(originals), "remeasures": unwrap(remeasures), "created_by": actor,
                   "created_at": "now", "updated_at": "now"}
            state["sessions"][session_id] = row
            return _Result(dict(row))

        if "INSERT INTO candidate_edges" in compact:
            inserted = []
            if isinstance(params, list):
                rows = params
            else:
                rows = [params]
            for entry in rows:
                if len(entry) == 5:
                    session_id, scope, o_id, r_id, actor = entry
                else:
                    session_id, o_id, r_id, actor = entry
                    scope = 1
                key = (session_id, o_id, r_id)
                if key in state["edge_keys"]:
                    continue
                edge_id = state["edge_seq"] = state["edge_seq"] + 1
                state["edge_keys"].add(key)
                state["edges"].append({"id": edge_id, "session_id": session_id, "scope_version": scope,
                                       "original_id": o_id, "remeasure_id": r_id})
                inserted.append({"id": edge_id, "original_id": o_id, "remeasure_id": r_id})
            return _Result(inserted)

        if "UPDATE reconciliation_sessions SET scope_version" in compact:
            scope, session_id = params
            state["sessions"][session_id]["scope_version"] = scope
            return _Result(None)

        if "UPDATE reconciliation_sessions SET state" in compact:
            new_state, report, session_id = params
            session = state["sessions"][session_id]
            session["state"] = new_state
            session["report"] = unwrap(report)
            return _Result(None)

        if "SELECT * FROM reconciliation_sessions" in compact:
            session_id = params[0]
            if session_id not in state["sessions"]:
                raise Problem(404, "session_missing", "Reconciliation session was not found.")
            return _Result(dict(state["sessions"][session_id]))

        if "SELECT id, scope_version, original_id, remeasure_id, received_at" in compact:
            session_id = params[0]
            return _Result([dict(edge) for edge in state["edges"] if edge["session_id"] == session_id])

        if "SELECT id, original_id, remeasure_id FROM candidate_edges" in compact:
            session_id = params[0]
            return _Result([{"id": e["id"], "original_id": e["original_id"],
                             "remeasure_id": e["remeasure_id"]}
                            for e in state["edges"] if e["session_id"] == session_id])

        if "INSERT INTO pair_confirmations" in compact:
            session_id, o_id, r_id, scope, basis, actor = params
            for confirmation in state["confirmations"]:
                if confirmation["session_id"] != session_id:
                    continue
                if confirmation["original_id"] == o_id or confirmation["remeasure_id"] == r_id:
                    raise UniqueViolation("duplicate key value violates unique constraint")
            row = {"id": len(state["confirmations"]) + 1, "session_id": session_id,
                   "original_id": o_id, "remeasure_id": r_id, "scope_version": scope,
                   "basis_edge_ids": basis, "created_by": actor}
            state["confirmations"].append(row)
            return _Result(dict(row))

        if "SELECT id, original_id, remeasure_id, scope_version, basis_edge_ids, created_by, created_at" in compact:
            session_id = params[0]
            return _Result([dict(c) for c in state["confirmations"] if c["session_id"] == session_id])

        if "INSERT INTO handoffs" in compact:
            (session_id, scope, pairing_no, metric, threshold, observed,
             pieces, review_ids, basis, actor) = params
            row = {"id": len(state["handoffs"]) + 1, "session_id": session_id,
                   "scope_version": scope, "pairing_no": pairing_no, "gate_metric": metric,
                   "threshold": threshold, "observed": observed, "pieces": unwrap(pieces),
                   "review_original_ids": unwrap(review_ids), "basis": unwrap(basis), "created_by": actor}
            state["handoffs"].append(row)
            return _Result({"id": row["id"], "created_at": "now"})

        if "SELECT * FROM handoffs" in compact:
            session_id = params[0]
            rows = [dict(h) for h in reversed(state["handoffs"]) if h["session_id"] == session_id]
            return _Result(rows)

        if "INSERT INTO audit_events" in compact:
            state["audit"].append(params)
            return _Result(None)

        raise AssertionError(f"Unexpected SQL in fake connection: {compact[:80]}")

    def rollback(self):
        return None


class _Result:
    def __init__(self, payload):
        self._payload = payload

    def fetchone(self):
        if isinstance(self._payload, list):
            return self._payload[0] if self._payload else None
        return self._payload

    def fetchall(self):
        if isinstance(self._payload, list):
            return self._payload
        return [self._payload] if self._payload is not None else []


@pytest.fixture
def fake_db(monkeypatch):
    state = {"sessions": {}, "session_names": set(), "edges": [], "edge_keys": set(),
             "edge_seq": 0, "confirmations": [], "handoffs": [], "audit": []}

    @contextmanager
    def connection():
        # A single connection object models the row lock: service calls are
        # serialized, and unique violations reproduce first-writer-wins.
        yield FakeConn(state)

    monkeypatch.setattr(pool, "connection", connection)
    monkeypatch.setattr("src.models.reconciliation.UniqueViolation", UniqueViolation)
    return state


def _input(name, edges):
    return ReconciliationInput(
        name=name, cut_distance=0.26,
        originals=original_cards(ORIGINAL_IDS),
        remeasures=two_group_remeasures(), edges=edges,
    )


def test_unpairable_scope_pauses_and_late_record_reopens_then_handoffs(fake_db):
    actor = uuid4()
    created = svc.create(_input("stripout-shift-A", partial_edges()), actor)
    assert created["state"] == "paused"
    with pytest.raises(Problem) as blocked:
        svc.book_handoff(created["id"], actor)
    assert blocked.value.code == "handoff_not_ready"

    # A late 对号 record extends the candidate relation to scope v2 and pairing works.
    refreshed = svc.extend_scope(
        created["id"],
        LateEdgesInput(edges=[{"original_id": "o8", "remeasure_id": "r8"}]),
        actor,
    )
    assert refreshed["scope_version"] == 2
    assert refreshed["state"] == "ready"

    booked = svc.book_handoff(refreshed["id"], actor)
    assert booked["deduped"] is False
    handoff = booked["handoff"]
    assert handoff["scope_version"] == 2
    assert len(handoff["pieces"]) == len(ORIGINAL_IDS)

    # Read-back exposes the 对号 basis used for the handoff.
    readback = svc.read_handoffs(refreshed["id"])
    assert readback["state"] == "handoff_locked"
    basis = readback["handoffs"][0]["basis"]
    assert len(basis["mapping"]) == len(ORIGINAL_IDS)
    assert basis["observed"] >= basis["threshold"]
    edge_pairs = {(e["original_id"], e["remeasure_id"]) for e in readback["candidate_edges"]}
    assert all((m["original_id"], m["remeasure_id"]) in edge_pairs for m in basis["mapping"])

    # Re-booking after lock is idempotent and keeps the original handoff.
    again = svc.book_handoff(refreshed["id"], actor)
    assert again["deduped"] is True
    assert again["handoff"]["id"] == handoff["id"]

    # Scope cannot be extended once a handoff is locked.
    with pytest.raises(Problem) as locked:
        svc.extend_scope(refreshed["id"], LateEdgesInput(edges=[{"original_id": "o1", "remeasure_id": "r1"}]), actor)
    assert locked.value.code == "handoff_locked"


def test_conflicting_confirmations_first_booked_wins(fake_db):
    actor_a, actor_b = uuid4(), uuid4()
    created = svc.create(_input("stripout-shift-B", edges_with_swap_ambiguity()), actor_a)
    assert created["state"] == "ready"

    first = svc.confirm_pair(created["id"], ConfirmationInput(original_id="o1", remeasure_id="r1"), actor_a)
    assert first["remeasure_id"] == "r1"
    # Same original, different re-measurement card: second writer loses.
    with pytest.raises(Problem) as conflict:
        svc.confirm_pair(created["id"], ConfirmationInput(original_id="o1", remeasure_id="r5"), actor_b)
    assert conflict.value.code == "pairing_conflict"
    # Same re-measurement card, different original: also rejected.
    with pytest.raises(Problem) as conflict:
        svc.confirm_pair(created["id"], ConfirmationInput(original_id="o5", remeasure_id="r1"), actor_b)
    assert conflict.value.code == "pairing_conflict"

    detail = svc.detail(created["id"])
    assert len(detail["confirmations"]) == 1
    assert detail["confirmations"][0]["created_by"] == actor_a
    # Only edges actually inside the current candidate relation can be confirmed.
    with pytest.raises(Problem) as out_of_scope:
        svc.confirm_pair(created["id"], ConfirmationInput(original_id="o2", remeasure_id="r9"), actor_b)
    assert out_of_scope.value.code == "edge_not_in_scope"


def test_ambiguous_session_hands_off_only_stable_pieces(fake_db):
    actor = uuid4()
    created = svc.create(_input("stripout-shift-C", edges_with_swap_ambiguity()), actor)
    handoff = svc.book_handoff(created["id"], actor)["handoff"]
    handed = {piece["original_id"] for piece in handoff["pieces"]}
    # o1/o5 flip clusters between the two gate-passing pairings and stay in review.
    assert handed == set(ORIGINAL_IDS) - {"o1", "o5"}
    assert set(handoff["review_original_ids"]) == {"o1", "o5"}

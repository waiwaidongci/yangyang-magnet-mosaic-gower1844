"""Transactional storage for pairing sessions, candidate edges and handoffs."""
from uuid import uuid4

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from src.errors import Problem
from src.models import audit


SESSION_COLS = "id, name, cut_distance, scope_version, state, report, created_by, created_at, updated_at"


def create_session(conn, data, actor_id):
    created = conn.execute(
        f"""INSERT INTO reconciliation_sessions(id,name,cut_distance,originals,remeasures,created_by)
        VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(name) DO NOTHING RETURNING {SESSION_COLS}""",
        (uuid4(), data.name, data.cut_distance,
         Jsonb([card.model_dump() for card in data.originals]),
         Jsonb([card.model_dump() for card in data.remeasures]), actor_id),
    ).fetchone()
    if created is None:
        raise Problem(409, "session_name_conflict", "A reconciliation session with that name already exists.")
    edge_rows = conn.execute(
        """INSERT INTO candidate_edges(session_id,scope_version,original_id,remeasure_id,created_by)
        VALUES (%s,1,%s,%s,%s)
        ON CONFLICT(session_id,original_id,remeasure_id) DO NOTHING
        RETURNING id, original_id, remeasure_id""",
        [(created["id"], edge.original_id, edge.remeasure_id, actor_id) for edge in data.edges],
    ).fetchall()
    audit.record(conn, actor_id, "reconciliation.created", created["id"],
                 {"originals": len(data.originals), "remeasures": len(data.remeasures),
                  "edges": len(edge_rows), "scope_version": 1})
    return created


def get_session(conn, session_id, *, lock=False):
    statement = f"SELECT * FROM reconciliation_sessions WHERE id=%s FOR UPDATE" if lock \
        else f"SELECT * FROM reconciliation_sessions WHERE id=%s"
    session = conn.execute(statement, (session_id,)).fetchone()
    if session is None:
        raise Problem(404, "session_missing", "Reconciliation session was not found.")
    return session


def current_edges(conn, session_id):
    return conn.execute(
        """SELECT id, scope_version, original_id, remeasure_id, received_at
        FROM candidate_edges WHERE session_id=%s ORDER BY id""", (session_id,),
    ).fetchall()


def append_edges(conn, session_id, edges, actor_id, new_scope):
    inserted = conn.execute(
        """INSERT INTO candidate_edges(session_id,scope_version,original_id,remeasure_id,created_by)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT(session_id,original_id,remeasure_id) DO NOTHING
        RETURNING id, original_id, remeasure_id""",
        [(session_id, new_scope, edge.original_id, edge.remeasure_id, actor_id) for edge in edges],
    ).fetchall()
    conn.execute("UPDATE reconciliation_sessions SET scope_version=%s, updated_at=now() WHERE id=%s",
                 (new_scope, session_id))
    audit.record(conn, actor_id, "reconciliation.scope_extended", session_id,
                 {"scope_version": new_scope, "new_edges": len(inserted)})
    return inserted


def update_state(conn, session_id, state, report):
    conn.execute(
        "UPDATE reconciliation_sessions SET state=%s, report=%s, updated_at=now() WHERE id=%s",
        (state, Jsonb(report), session_id),
    )


def edge_id_map(conn, session_id):
    rows = conn.execute(
        "SELECT id, original_id, remeasure_id FROM candidate_edges WHERE session_id=%s", (session_id,),
    ).fetchall()
    return {(row["original_id"], row["remeasure_id"]): row["id"] for row in rows}


def confirmations(conn, session_id):
    return conn.execute(
        """SELECT id, original_id, remeasure_id, scope_version, basis_edge_ids, created_by, created_at
        FROM pair_confirmations WHERE session_id=%s ORDER BY id""", (session_id,),
    ).fetchall()


def add_confirmation(conn, session_id, original_id, remeasure_id, scope_version, basis_edge_ids, actor_id):
    try:
        row = conn.execute(
            """INSERT INTO pair_confirmations
            (session_id,original_id,remeasure_id,scope_version,basis_edge_ids,created_by)
            VALUES (%s,%s,%s,%s,%s,%s)
            RETURNING id, original_id, remeasure_id, scope_version, basis_edge_ids, created_at""",
            (session_id, original_id, remeasure_id, scope_version, basis_edge_ids, actor_id),
        ).fetchone()
    except UniqueViolation:
        conn.rollback()
        raise Problem(409, "pairing_conflict",
                      "A conflicting pairing was booked first; the first recorded entry stands.") from None
    audit.record(conn, actor_id, "pairing.confirmed", session_id,
                 {"original_id": original_id, "remeasure_id": remeasure_id,
                  "scope_version": scope_version, "basis_edge_ids": basis_edge_ids})
    return row


def add_handoff(conn, session, report, chosen, actor_id):
    row = conn.execute(
        """INSERT INTO handoffs
        (session_id,scope_version,pairing_no,gate_metric,threshold,observed,pieces,
         review_original_ids,basis,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, created_at""",
        (session["id"], session["scope_version"], chosen["pairing_no"],
         "compatible_share", report["metrics"]["threshold"],
         report["metrics"]["compatible_share"], Jsonb(report["stable_handoff"]),
         Jsonb(report["review_original_ids"]), Jsonb(chosen), actor_id),
    ).fetchone()
    audit.record(conn, actor_id, "handoff.booked", session["id"],
                 {"handoff_id": row["id"], "scope_version": session["scope_version"],
                  "pieces": len(report["stable_handoff"]), "review": len(report["review_original_ids"])})
    return row


def latest_handoff(conn, session_id):
    return conn.execute(
        "SELECT * FROM handoffs WHERE session_id=%s ORDER BY id DESC LIMIT 1", (session_id,),
    ).fetchone()


def list_handoffs(conn, session_id):
    return conn.execute("SELECT * FROM handoffs WHERE session_id=%s ORDER BY id DESC", (session_id,)).fetchall()

CREATE TABLE reconciliation_sessions (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE,
    cut_distance numeric NOT NULL CHECK (cut_distance BETWEEN 0.12 AND 0.45),
    originals jsonb NOT NULL CHECK (jsonb_typeof(originals) = 'array'),
    remeasures jsonb NOT NULL CHECK (jsonb_typeof(remeasures) = 'array'),
    scope_version integer NOT NULL DEFAULT 1,
    state text NOT NULL DEFAULT 'open'
        CHECK (state IN ('open','ready','handoff_locked','paused')),
    report jsonb,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE candidate_edges (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES reconciliation_sessions(id) ON DELETE CASCADE,
    scope_version integer NOT NULL,
    original_id text NOT NULL,
    remeasure_id text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid REFERENCES users(id),
    UNIQUE (session_id, original_id, remeasure_id)
);

-- An original card can only have one booked pairing; competing concurrent
-- confirmations collide here so the first committed transaction wins.
CREATE TABLE pair_confirmations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES reconciliation_sessions(id) ON DELETE CASCADE,
    original_id text NOT NULL,
    remeasure_id text NOT NULL,
    scope_version integer NOT NULL,
    basis_edge_ids bigint[] NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, original_id),
    UNIQUE (session_id, remeasure_id)
);

CREATE TABLE handoffs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES reconciliation_sessions(id),
    scope_version integer NOT NULL,
    pairing_no integer NOT NULL,
    gate_metric text NOT NULL,
    threshold numeric NOT NULL,
    observed numeric NOT NULL,
    pieces jsonb NOT NULL CHECK (jsonb_typeof(pieces) = 'array'),
    review_original_ids jsonb NOT NULL CHECK (jsonb_typeof(review_original_ids) = 'array'),
    basis jsonb NOT NULL,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX candidate_edges_session ON candidate_edges (session_id, scope_version);
CREATE INDEX handoffs_session ON handoffs (session_id, id DESC);

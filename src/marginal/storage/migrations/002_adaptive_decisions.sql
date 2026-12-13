CREATE TABLE adaptive_decisions (
    decision_id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES sessions(session_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT current_timestamp,
    payload JSON NOT NULL
);

CREATE INDEX adaptive_decisions_session_idx
    ON adaptive_decisions(session_id, created_at, decision_id);

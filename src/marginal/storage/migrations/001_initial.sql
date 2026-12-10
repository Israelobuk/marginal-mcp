CREATE TABLE workloads (
    workload_id UUID PRIMARY KEY,
    payload JSON NOT NULL
);

CREATE TABLE sessions (
    session_id UUID PRIMARY KEY,
    workload_id UUID NOT NULL REFERENCES workloads(workload_id),
    payload JSON NOT NULL
);

CREATE TABLE candidates (
    candidate_id UUID PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES sessions(session_id),
    payload JSON NOT NULL
);

CREATE TABLE environments (
    fingerprint VARCHAR PRIMARY KEY,
    payload JSON NOT NULL
);

CREATE TABLE experiments (
    experiment_id UUID PRIMARY KEY,
    candidate_id UUID NOT NULL REFERENCES candidates(candidate_id),
    workload_id UUID NOT NULL REFERENCES workloads(workload_id),
    environment_fingerprint VARCHAR NOT NULL REFERENCES environments(fingerprint),
    session_id UUID NOT NULL REFERENCES sessions(session_id),
    phase VARCHAR NOT NULL,
    split VARCHAR NOT NULL,
    seed BIGINT NOT NULL,
    status VARCHAR NOT NULL,
    payload JSON NOT NULL
);

CREATE TABLE measurements (
    experiment_id UUID NOT NULL REFERENCES experiments(experiment_id),
    metric VARCHAR NOT NULL,
    sample_index INTEGER NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (experiment_id, metric, sample_index)
);

CREATE TABLE aggregates (
    experiment_id UUID NOT NULL REFERENCES experiments(experiment_id),
    metric VARCHAR NOT NULL,
    payload JSON NOT NULL,
    PRIMARY KEY (experiment_id, metric)
);

CREATE TABLE results (
    experiment_id UUID PRIMARY KEY REFERENCES experiments(experiment_id),
    correctness VARCHAR NOT NULL,
    payload JSON NOT NULL
);

CREATE TABLE recommendations (
    session_id UUID PRIMARY KEY REFERENCES sessions(session_id),
    payload JSON NOT NULL
);

CREATE TABLE budget_snapshots (
    session_id UUID PRIMARY KEY REFERENCES sessions(session_id),
    version INTEGER NOT NULL,
    payload JSON NOT NULL
);

CREATE INDEX candidates_session_idx ON candidates(session_id);
CREATE INDEX experiments_candidate_idx ON experiments(candidate_id);
CREATE INDEX experiments_compatibility_idx
    ON experiments(candidate_id, workload_id, environment_fingerprint, phase, split, seed);
CREATE INDEX measurements_experiment_idx ON measurements(experiment_id);

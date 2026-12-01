-- Per-wall topic fitting, late corrections and recount tickets.

ALTER TABLE datasets ADD COLUMN family text;
UPDATE datasets SET family = name;
ALTER TABLE datasets ALTER COLUMN family SET NOT NULL;
ALTER TABLE datasets ADD COLUMN revision integer NOT NULL DEFAULT 1;
ALTER TABLE datasets ADD COLUMN superseded_by uuid REFERENCES datasets(id);
CREATE UNIQUE INDEX datasets_family_revision ON datasets (family, revision);
CREATE INDEX datasets_head ON datasets (family) WHERE superseded_by IS NULL;
CREATE INDEX datasets_superseded ON datasets (superseded_by);

CREATE TABLE dataset_corrections (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    revision_id uuid NOT NULL REFERENCES datasets(id),
    revision integer NOT NULL,
    note text NOT NULL CHECK (char_length(note) BETWEEN 8 AND 600),
    changed_routes text[] NOT NULL,
    changed_walls text[] NOT NULL,
    created_by uuid REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX dataset_corrections_family ON dataset_corrections (dataset_id, revision);

-- A fit only depends on the other walls' move cards, so it is stored by that
-- content hash. An interrupted run resumes without refitting a wall whose
-- input cards did not change.
CREATE TABLE movement_fits (
    id uuid PRIMARY KEY,
    wall_sector text NOT NULL,
    fit_input_sha256 char(64) NOT NULL,
    parameters jsonb NOT NULL,
    topic_count integer NOT NULL,
    model_seed integer NOT NULL,
    components jsonb NOT NULL CHECK (jsonb_typeof(components) = 'array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (wall_sector, fit_input_sha256, topic_count, model_seed)
);

CREATE TABLE recount_tickets (
    id uuid PRIMARY KEY,
    family text NOT NULL,
    wall_sector text NOT NULL,
    route_id text NOT NULL,
    rollover_week boolean NOT NULL,
    status text NOT NULL DEFAULT 'open'
        CHECK (status IN ('open','claimed','completed','held','cancelled')),
    run_id uuid NOT NULL REFERENCES runs(id),
    dataset_id uuid NOT NULL REFERENCES datasets(id),
    dataset_revision integer NOT NULL,
    dataset_sha256 char(64) NOT NULL,
    fit_input_sha256 char(64) NOT NULL,
    wall_gain double precision NOT NULL,
    movement_topic text NOT NULL,
    topic_strength double precision NOT NULL,
    movement_count integer NOT NULL,
    claim_token uuid,
    claimed_by uuid REFERENCES users(id),
    claimed_at timestamptz,
    claim_until timestamptz,
    completed_by uuid REFERENCES users(id),
    completed_at timestamptz,
    returned_counts jsonb,
    superseded_by_run uuid REFERENCES runs(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (family, wall_sector, route_id, dataset_revision),
    CHECK ((status = 'claimed') = (claim_token IS NOT NULL AND claimed_by IS NOT NULL)),
    CHECK ((status = 'completed') = (completed_at IS NOT NULL AND returned_counts IS NOT NULL)),
    CHECK (returned_counts IS NULL OR jsonb_typeof(returned_counts) = 'object')
);

CREATE TABLE recount_ticket_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id uuid NOT NULL REFERENCES recount_tickets(id),
    action text NOT NULL,
    actor_id uuid REFERENCES users(id),
    run_id uuid REFERENCES runs(id),
    details jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX recount_tickets_active ON recount_tickets (family, status) WHERE status IN ('open','claimed','held');
CREATE INDEX recount_tickets_claimable ON recount_tickets (status, claim_until) WHERE status IN ('open','claimed');
CREATE INDEX recount_tickets_run ON recount_tickets (run_id);
CREATE INDEX recount_ticket_events_ticket ON recount_ticket_events (ticket_id, id);

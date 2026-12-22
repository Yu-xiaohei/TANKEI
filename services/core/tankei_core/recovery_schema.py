"""Original receipts never change. Event delivery is confirmed separately."""

TABLES = ("task_changes", "acknowledgements")
INDEXES = ("events_delivery", "tasks_recipient")

UP = """ALTER TABLE tankei.tasks
    ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    ADD COLUMN goal text,
    ADD COLUMN state text NOT NULL DEFAULT 'accepted'
        CHECK (state IN ('accepted', 'running', 'completed', 'unknown', 'stopped')),
    ADD COLUMN reconcile boolean NOT NULL DEFAULT false;
ALTER TABLE tankei.events
    ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    ADD COLUMN result text,
    ADD CONSTRAINT event_result CHECK ((kind = 'result') = (result IS NOT NULL));
CREATE TABLE tankei.task_changes (
    source text NOT NULL,
    request_id text NOT NULL,
    task_id uuid NOT NULL REFERENCES tankei.tasks,
    prior_revision integer NOT NULL CHECK (prior_revision > 0),
    goal text,
    PRIMARY KEY (source, request_id)
);
CREATE TABLE tankei.acknowledgements (
    event_id uuid PRIMARY KEY REFERENCES tankei.events,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX events_delivery ON tankei.events (occurred_at, event_id) WHERE kind = 'result';
CREATE INDEX tasks_recipient ON tankei.tasks (source, thread_ref);
GRANT SELECT, INSERT ON tankei.task_changes, tankei.acknowledgements TO tankei_app;
GRANT UPDATE (goal, revision, state, reconcile) ON tankei.tasks TO tankei_app"""

DOWN = """DROP TABLE tankei.acknowledgements, tankei.task_changes;
DROP INDEX tankei.events_delivery, tankei.tasks_recipient;
ALTER TABLE tankei.events DROP COLUMN revision, DROP COLUMN result;
ALTER TABLE tankei.tasks DROP COLUMN revision, DROP COLUMN goal,
    DROP COLUMN state, DROP COLUMN reconcile"""

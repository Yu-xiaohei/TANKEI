"""Local gross limits and the call ledger. The migration runner owns the DDL."""

TABLES = ("budget_months", "task_budgets", "budget_calls")
INDEXES = ("budget_calls_month_idx", "budget_calls_task_idx")

UP = """CREATE TABLE tankei.budget_months (
    month date PRIMARY KEY CHECK (extract(day FROM month) = 1),
    limit_micro bigint NOT NULL CHECK (limit_micro >= 0),
    paused boolean NOT NULL DEFAULT false
);
CREATE TABLE tankei.task_budgets (
    task_id uuid PRIMARY KEY REFERENCES tankei.tasks,
    limit_micro bigint NOT NULL CHECK (limit_micro >= 0),
    paused boolean NOT NULL DEFAULT false
);
CREATE TABLE tankei.budget_calls (
    call_id uuid PRIMARY KEY,
    task_id uuid NOT NULL REFERENCES tankei.task_budgets,
    revision integer NOT NULL CHECK (revision > 0),
    month date NOT NULL REFERENCES tankei.budget_months,
    channel text NOT NULL CHECK (btrim(channel) <> ''),
    model text NOT NULL CHECK (btrim(model) <> ''),
    price_version text NOT NULL CHECK (btrim(price_version) <> ''),
    price_micro bigint NOT NULL CHECK (price_micro > 0),
    max_units bigint NOT NULL CHECK (max_units > 0),
    upper_micro bigint GENERATED ALWAYS AS (price_micro * max_units) STORED,
    actual_micro bigint CHECK (actual_micro BETWEEN 0 AND upper_micro),
    disputed_micro bigint CHECK (disputed_micro >= 0),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX budget_calls_month_idx ON tankei.budget_calls (month);
CREATE INDEX budget_calls_task_idx ON tankei.budget_calls (task_id);
GRANT SELECT, INSERT (month, limit_micro), UPDATE (paused)
    ON tankei.budget_months TO tankei_app;
GRANT SELECT, INSERT (task_id, limit_micro), UPDATE (paused)
    ON tankei.task_budgets TO tankei_app;
GRANT SELECT, INSERT (call_id, task_id, revision, month, channel, model,
    price_version, price_micro, max_units), UPDATE (actual_micro, disputed_micro)
    ON tankei.budget_calls TO tankei_app"""

DOWN = """DROP TABLE tankei.budget_calls;
DROP TABLE tankei.task_budgets, tankei.budget_months"""

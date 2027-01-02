import hashlib
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from psycopg import sql

from . import (budget_schema, device_claim_schema, device_login_schema, device_pnvs_schema,
               device_resume_schema, device_schema, device_stop_schema, permission_schema, recovery_schema)
from .config import APP, HOST, MIGRATOR, TEST_DATABASE, Config


class DatabaseError(RuntimeError):
    pass


@dataclass(frozen=True)
class Migration:
    up: str
    down: str
    tables: tuple[str, ...] = ()
    indexes: tuple[str, ...] = ()

    @property
    def checksum(self):
        return hashlib.sha256((self.up + "\0" + self.down).encode()).hexdigest()


MIGRATIONS = (
    Migration(
        """CREATE TABLE tankei.schema_migrations (
            revision integer PRIMARY KEY CHECK (revision > 0),
            checksum text NOT NULL CHECK (length(checksum) = 64),
            applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        GRANT SELECT ON tankei.schema_migrations TO tankei_app""",
        "DROP TABLE tankei.schema_migrations",
    ),
    Migration(
        """CREATE VIEW tankei.core_status AS
            SELECT max(revision) AS revision FROM tankei.schema_migrations;
        GRANT SELECT ON tankei.core_status TO tankei_app""",
        "DROP VIEW tankei.core_status",
    ),
    Migration(
        """CREATE TABLE tankei.connections (
            digest bytea PRIMARY KEY CHECK (octet_length(digest) = 32),
            source text NOT NULL CHECK (source <> ''),
            thread_ref text NOT NULL CHECK (thread_ref <> ''),
            frozen boolean NOT NULL DEFAULT false,
            revoked boolean NOT NULL DEFAULT false,
            expires_at timestamptz NOT NULL
        );
        CREATE FUNCTION tankei.resolve_connection(key_hash bytea)
          RETURNS TABLE(source text, thread_ref text)
          LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $$
            SELECT c.source, c.thread_ref FROM tankei.connections c
            WHERE c.digest = key_hash AND NOT c.frozen AND NOT c.revoked
              AND c.expires_at > clock_timestamp() FOR SHARE
          $$;
        REVOKE ALL ON FUNCTION tankei.resolve_connection(bytea) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION tankei.resolve_connection(bytea) TO tankei_app;
        CREATE TABLE tankei.tasks (
            task_id uuid PRIMARY KEY,
            source text NOT NULL,
            request_id text NOT NULL,
            thread_ref text NOT NULL,
            original_goal text NOT NULL,
            UNIQUE (source, request_id)
        );
        CREATE TABLE tankei.events (
            event_id uuid PRIMARY KEY,
            task_id uuid NOT NULL REFERENCES tankei.tasks,
            seq integer NOT NULL CHECK (seq > 0),
            kind text NOT NULL,
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            UNIQUE (task_id, seq)
        );
        GRANT SELECT, INSERT ON tankei.tasks, tankei.events TO tankei_app""",
        """DROP TABLE tankei.events, tankei.tasks;
        DROP FUNCTION tankei.resolve_connection(bytea);
        DROP TABLE tankei.connections""",
        ("connections", "tasks", "events"),
        ("tasks_source_request_id_key", "events_task_id_seq_key"),
    ),
    *(Migration(schema.UP, schema.DOWN, schema.TABLES, schema.INDEXES)
      for schema in (recovery_schema, permission_schema, budget_schema, device_schema, device_login_schema)),
    Migration(device_stop_schema.UP, device_stop_schema.DOWN),
    Migration(device_claim_schema.UP, device_claim_schema.DOWN),
    Migration(device_pnvs_schema.UP, device_pnvs_schema.DOWN, device_pnvs_schema.TABLES),
    Migration(device_resume_schema.UP, device_resume_schema.DOWN),
)


def check_history(rows, *, ready: bool) -> int:
    expected = [(i, step.checksum) for i, step in enumerate(MIGRATIONS, 1)]
    if rows != expected[:len(rows)] or (ready and rows != expected):
        raise DatabaseError
    return len(rows)


@contextmanager
def _transaction(config: Config, *, migration: bool, write=False):
    role = MIGRATOR if migration else APP
    if config.user != role:
        raise DatabaseError
    try:
        with psycopg.connect(
            dbname=config.database, host=HOST, hostaddr=HOST, port=config.port, user=role,
            password=config.password, require_auth="scram-sha-256", connect_timeout=3,
            options="-c search_path=pg_catalog -c statement_timeout=5000 -c lock_timeout=2500",
        ) as conn:
            if not migration and not write:
                conn.execute("SET TRANSACTION READ ONLY")
            identity = conn.execute("""
                SELECT current_database(), current_setting('cluster_name'),
                       host(inet_server_addr()), inet_server_port(), session_user, current_user,
                       NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
                       AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
                       AND NOT EXISTS (SELECT FROM pg_database WHERE datallowconn
                           AND datname <> current_database() AND has_database_privilege(oid, 'CONNECT'))
                       AND NOT has_database_privilege(current_database(), 'CREATE,TEMP')
                       AND NOT has_schema_privilege('public', 'CREATE')
                       AND has_schema_privilege('tankei', 'USAGE'),
                       has_schema_privilege('tankei', 'CREATE')
                FROM pg_roles r WHERE rolname = current_user
            """).fetchone()
            expected_cluster = config.database if config.database == TEST_DATABASE else identity[1]
            expected = (config.database, expected_cluster, HOST, config.port, role, role, True, migration)
            if identity != expected or conn.info.server_version // 10000 != 16:
                raise DatabaseError
            yield conn
    except psycopg.Error:
        raise DatabaseError from None


def _history(conn, *, ready=False):
    if not ready and conn.execute(
        "SELECT to_regclass('tankei.schema_migrations')"
    ).fetchone()[0] is None:
        return 0
    rows = conn.execute(
        "SELECT revision, checksum FROM tankei.schema_migrations ORDER BY revision"
    ).fetchall()
    if not rows:
        raise DatabaseError
    return check_history(rows, ready=ready)


def _ready(conn):
    revision = _history(conn, ready=True)
    writable = conn.execute("""
        SELECT bool_or(has_table_privilege(relation, 'DELETE,TRUNCATE,TRIGGER')
            OR has_any_column_privilege(relation, 'INSERT,UPDATE,REFERENCES'))
        FROM (VALUES ('tankei.schema_migrations'), ('tankei.core_status'),
                     ('tankei.connections'), ('tankei.permission_owners'),
                     ('tankei.approvals')) AS tables(relation)
    """).fetchone()[0]
    available = conn.execute("""
        SELECT has_function_privilege('tankei.resolve_connection(bytea)', 'EXECUTE')
            AND has_function_privilege(
                'tankei.apply_permission(uuid,integer,bytea,timestamptz,bytea,bytea,text)', 'EXECUTE')
            AND NOT has_any_column_privilege('tankei.connections', 'SELECT')
            AND NOT has_any_column_privilege('tankei.permission_owners', 'SELECT')
            AND NOT has_any_column_privilege('tankei.approvals', 'SELECT')
            AND has_column_privilege('tankei.permission_audit', 'reason', 'INSERT')
            AND NOT has_any_column_privilege('tankei.permission_audit', 'SELECT,UPDATE')
            AND NOT has_table_privilege('tankei.permission_audit', 'DELETE,TRUNCATE,TRIGGER')
            AND NOT has_column_privilege('tankei.budget_months', 'limit_micro', 'UPDATE')
            AND NOT has_column_privilege('tankei.task_budgets', 'limit_micro', 'UPDATE')
            AND (SELECT bool_and(has_column_privilege('tankei.tasks', attname, 'UPDATE')
                                 = (attname IN ('revision', 'state', 'goal', 'reconcile')))
                 FROM pg_attribute WHERE attrelid = 'tankei.tasks'::regclass
                 AND attnum > 0 AND NOT attisdropped)
            AND bool_and(has_table_privilege(relation, 'SELECT')
                         AND has_any_column_privilege(relation, 'INSERT')
                         AND (relation IN ('tankei.tasks','tankei.budget_months',
                              'tankei.task_budgets','tankei.budget_calls')
                              OR NOT has_any_column_privilege(relation, 'UPDATE'))
                         AND NOT has_table_privilege(relation, 'DELETE,TRUNCATE,TRIGGER'))
        FROM (VALUES ('tankei.tasks'), ('tankei.events'), ('tankei.task_changes'),
                     ('tankei.acknowledgements'), ('tankei.budget_months'),
                     ('tankei.task_budgets'), ('tankei.budget_calls')) AS tables(relation)
    """).fetchone()[0]
    status = conn.execute("SELECT revision FROM tankei.core_status").fetchall()
    device_ready = conn.execute(device_schema.CHECK_ACCESS).fetchone()[0]
    login_ready = conn.execute(device_login_schema.CHECK_ACCESS).fetchone()[0]
    stop_ready = conn.execute(device_stop_schema.CHECK_ACCESS).fetchone()[0]
    claim_ready = conn.execute(device_claim_schema.CHECK_ACCESS).fetchone()[0]
    pnvs_ready = conn.execute(device_pnvs_schema.CHECK_ACCESS).fetchone()[0]
    resume_ready = conn.execute(device_resume_schema.CHECK_ACCESS).fetchone()[0]
    if (writable or not all((available, device_ready, login_ready, stop_ready, claim_ready, pnvs_ready, resume_ready))
            or status != [(revision,)]):
        raise DatabaseError
    return revision


def check_ready(config: Config) -> int:
    with _transaction(config, migration=False) as conn:
        return _ready(conn)


@contextmanager
def transaction(config: Config, *, read_only=False):
    with _transaction(config, migration=False, write=not read_only) as conn:
        conn.execute("SELECT pg_advisory_xact_lock_shared(873201, 3)")
        _ready(conn)
        yield conn


def _verify_disposable_schema(conn, current):
    expected = [("schema_migrations", "r"), ("schema_migrations_pkey", "i"),
                ("core_status", "v")][:(0, 2, 3)[min(current, 2)]]
    for step in MIGRATIONS[:current]:
        for name in step.tables:
            expected.extend([(name, "r"), (name + "_pkey", "i")])
            # Acquire before checking emptiness and keep the lock through the DDL.
            table = sql.Identifier("tankei", name)
            conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(table))
            if conn.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(table)).fetchone():
                raise DatabaseError
        expected.extend((name, "i") for name in step.indexes)
    objects = conn.execute("""
        SELECT relname, relkind, pg_get_userbyid(relowner) FROM pg_class
        WHERE relnamespace = 'tankei'::regnamespace
    """).fetchall()
    if set(objects) != {(name, kind, MIGRATOR) for name, kind in expected}:
        raise DatabaseError


def _move(conn, current, target):
    for revision in range(current, target, -1):
        conn.execute(MIGRATIONS[revision - 1].down)
        if revision > 1:
            conn.execute("DELETE FROM tankei.schema_migrations WHERE revision = %s", (revision,))
    for revision in range(current + 1, target + 1):
        step = MIGRATIONS[revision - 1]
        conn.execute(step.up)
        conn.execute(
            "INSERT INTO tankei.schema_migrations (revision, checksum) VALUES (%s, %s)",
            (revision, step.checksum),
        )
    if _history(conn) != target:
        raise DatabaseError


def migrate(config: Config, command: str, target: int) -> int:
    # The version check and all DDL (including both halves of a rebuild) share one lock and commit.
    with _transaction(config, migration=True) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(873201, 3)")
        current = _history(conn)
        if command in ("rebuild", "downgrade"):
            _verify_disposable_schema(conn, current)
        if command == "rebuild":
            _move(conn, current, 0)
            current = 0
        elif not (command == "upgrade" and target >= current
                  or command == "downgrade" and target <= current):
            raise DatabaseError
        if not 0 <= target <= len(MIGRATIONS):
            raise DatabaseError
        _move(conn, current, target)
        return target

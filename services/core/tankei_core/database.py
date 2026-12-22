import hashlib
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg

from .config import APP, DATABASE, HOST, MIGRATOR, Config


class DatabaseError(RuntimeError):
    pass


@dataclass(frozen=True)
class Migration:
    up: str
    down: str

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
)


def check_history(rows, *, ready: bool) -> int:
    expected = [(i, step.checksum) for i, step in enumerate(MIGRATIONS, 1)]
    if rows != expected[:len(rows)] or (ready and rows != expected):
        raise DatabaseError
    return len(rows)


@contextmanager
def _transaction(config: Config, *, migration: bool):
    role = MIGRATOR if migration else APP
    if config.user != role:
        raise DatabaseError
    try:
        with psycopg.connect(
            dbname=DATABASE, host=HOST, hostaddr=HOST, port=config.port, user=role,
            password=config.password, require_auth="scram-sha-256", connect_timeout=3,
            options="-c search_path=pg_catalog -c statement_timeout=5000 -c lock_timeout=2500",
        ) as conn:
            if not migration:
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
            expected = (DATABASE, DATABASE, HOST, config.port, role, role, True, migration)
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


def check_ready(config: Config) -> int:
    with _transaction(config, migration=False) as conn:
        revision = _history(conn, ready=True)
        writable = conn.execute("""
            SELECT bool_or(has_table_privilege(relation, 'DELETE,TRUNCATE,TRIGGER')
                OR has_any_column_privilege(relation, 'INSERT,UPDATE,REFERENCES'))
            FROM (VALUES ('tankei.schema_migrations'), ('tankei.core_status')) AS tables(relation)
        """).fetchone()[0]
        status = conn.execute("SELECT revision FROM tankei.core_status").fetchall()
        if writable or status != [(revision,)]:
            raise DatabaseError
        return revision


def _verify_disposable_schema(conn, current):
    # Only this metadata-only schema can be reset. New business tables require a separate policy.
    expected = [("schema_migrations", "r"), ("schema_migrations_pkey", "i"),
                ("core_status", "v")]
    objects = conn.execute("""
        SELECT relname, relkind, pg_get_userbyid(relowner) FROM pg_class
        WHERE relnamespace = 'tankei'::regnamespace
    """).fetchall()
    if current > 2 or set(objects) != {
        (name, kind, MIGRATOR) for name, kind in expected[:(0, 2, 3)[current]]
    }:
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

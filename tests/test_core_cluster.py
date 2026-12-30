"""Disposable PostgreSQL 16 fixture. Never accepts an existing data directory or DSN."""

import os
import secrets
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql

from test_core_startup import CORE, clean_env

ROOT = CORE.parents[1]
PG_BIN = ROOT / "output/test_a03/pg16/package/native/bin"
HOST = "127.0.0.1"


def local_port():
    with socket.socket() as sock:
        for _ in range(50):
            port = 49152 + secrets.randbelow(16384)
            try:
                sock.bind((HOST, port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free local test port")


def connect(env, db="tankei_test"):
    return psycopg.connect(
        host=HOST, hostaddr=HOST, port=env["TANKEI_DB_PORT"], dbname=db,
        user=env["TANKEI_DB_USER"], password=env["TANKEI_DB_PASSWORD"],
        require_auth="scram-sha-256", connect_timeout=3, autocommit=True,
    )


def bootstrap(admin, roles, data):
    with connect(admin, "postgres") as conn:
        directory, version = conn.execute(
            "SELECT current_setting('data_directory'), current_setting('server_version_num')"
        ).fetchone()
        if not Path(directory).samefile(data) or int(version) // 10000 != 16:
            raise RuntimeError("Unexpected test cluster")
        for role, settings in roles.items():
            verifier = conn.pgconn.encrypt_password(
                settings["TANKEI_DB_PASSWORD"].encode(), role.encode(), b"scram-sha-256"
            ).decode()
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(role), sql.Literal(verifier)))
        conn.execute("CREATE DATABASE tankei_test")
        conn.execute("REVOKE ALL ON DATABASE postgres, template1, tankei_test FROM PUBLIC")
        conn.execute("GRANT CONNECT ON DATABASE tankei_test TO tankei_migrator, tankei_app")
    with connect(admin) as conn:
        conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        conn.execute("CREATE SCHEMA tankei AUTHORIZATION tankei_migrator")
        conn.execute("GRANT USAGE ON SCHEMA tankei TO tankei_app")


@contextmanager
def cluster(*, quiet=False):
    with restartable_cluster(quiet=quiet) as (admin, migrator, app, _):
        yield admin, migrator, app


@contextmanager
def restartable_cluster(*, quiet=False):
    """Offer a clean restart only for this fixture's live, disposable data directory."""
    if any(key.upper().startswith("PG") for key in os.environ):
        raise RuntimeError("Remove inherited PG settings before running the fixture")
    bindir = Path(os.environ.get("TANKEI_TEST_PG_BIN", PG_BIN)).resolve(strict=True)
    if not subprocess.check_output([bindir / "postgres", "--version"]).startswith(
            b"postgres (PostgreSQL) 16."):
        raise RuntimeError("PostgreSQL 16 is required")
    base = ROOT / ".agent-tmp"
    base.mkdir(exist_ok=True)
    if base.resolve().parent != ROOT:
        raise RuntimeError("Test directory must be inside the workspace")
    prefix = datetime.now().strftime("tmp_a03_cluster_%Y%m%d_%H%M%S_")
    # Never let a finalizer unlink a live cluster after a slow shutdown checkpoint.
    directory = tempfile.TemporaryDirectory(dir=base, prefix=prefix, delete=False)
    with directory as tmp:
        if Path(tmp).resolve(strict=True).parent != base.resolve(strict=True):
            raise RuntimeError("Unexpected cluster directory")
        data = Path(tmp) / "data"
        port = local_port()
        settings = {
            "TANKEI_ENV": "test", "TANKEI_DB_HOST": HOST,
            "TANKEI_DB_PORT": str(port), "TANKEI_DB_NAME": "tankei_test",
        }
        roles = {
            name: settings | {"TANKEI_DB_USER": name, "TANKEI_DB_PASSWORD": secrets.token_hex(32)}
            for name in ("tankei_app", "tankei_migrator")
        }
        secret = secrets.token_hex(32)
        admin = settings | {"TANKEI_DB_USER": "fixture_owner", "TANKEI_DB_PASSWORD": secret}
        # PostgreSQL's Windows prompt reads the redirected pipe in MSYS mode.
        subprocess.run(
            [bindir / "initdb", "-D", data, "-U", "fixture_owner", "--no-locale",
             "--encoding=UTF8", "--auth=scram-sha-256", "--pwprompt", "--no-sync"],
            env=clean_env() | {"OSTYPE": "msys"}, input=((secret + "\n") * 2).encode(),
            start_new_session=os.name != "nt", stdout=subprocess.DEVNULL,
            # Interactive operators must not see initdb's internal password prompts.
            stderr=subprocess.PIPE if quiet else None,
            timeout=45, check=True,
        )
        ctl = [bindir / "pg_ctl", "-D", data, "-w"]
        options = f"-h {HOST} -p {port} -c cluster_name=tankei_test -c unix_socket_directories="
        ready = False
        owned = None
        marker = data / "postmaster.pid"

        def current_directory():
            return (data.is_dir() and data.resolve() == data and os.path.samestat(data.lstat(), owned))

        def restart():
            if not active or not current_directory() or not marker.is_file():
                raise RuntimeError("No active fixture to restart")
            with connect(admin) as db:
                location, port_number = db.execute("SELECT current_setting('data_directory'), inet_server_port()").fetchone()
                if not Path(location).samefile(data) or port_number != port:
                    raise RuntimeError("Unexpected test cluster")
            subprocess.run([*ctl, "-t", "90", "-m", "fast", "-l", log, "-o", options, "restart"],
                           stdout=subprocess.DEVNULL, env=clean_env(), timeout=120, check=True)

        try:
            log = Path(tmp) / "postgres.log"
            started = subprocess.run(
                [*ctl, "-t", "20", "-l", log, "-o", options, "start"],
                stdout=subprocess.DEVNULL, env=clean_env(), timeout=30,
            )
            if started.returncode:
                raise RuntimeError(log.read_text(encoding="utf-8", errors="replace")[-1600:])
            ready = True
            bootstrap(admin, roles, data)
            owned = data.lstat()
            active = True
            yield admin, roles["tankei_migrator"], roles["tankei_app"], restart
        finally:
            active = False
            if owned is not None and not current_directory():
                raise RuntimeError("Unexpected fixture directory; retained " + tmp)
            if marker.is_file():
                subprocess.run([*ctl, "-t", "90", "-m", "fast", "stop"], env=clean_env(),
                               stdout=subprocess.DEVNULL, timeout=100, check=True)
                if marker.exists() or Path(tmp).resolve(strict=True).parent != base.resolve(strict=True):
                    raise RuntimeError("Unverified PostgreSQL shutdown; retained " + tmp)
                directory.cleanup()
            elif ready:
                raise RuntimeError("Cannot verify PostgreSQL shutdown; retained " + tmp)

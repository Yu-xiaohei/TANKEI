"""Loopback requests and disposable identities for the Core integration tests."""

import hashlib
import json
import secrets
from contextlib import contextmanager
from http.client import HTTPConnection

from tankei_core.config import Config
from tankei_core.database import MIGRATIONS, migrate
from test_core_cluster import HOST, cluster, connect


@contextmanager
def sandbox():
    with cluster() as (admin, migrator, app):
        config = Config.read(migrator, migration=True)
        migrate(config, "upgrade", len(MIGRATIONS))
        with connect(admin) as db:
            yield db, app, config


def pair(db, source="demo-a", thread="thread-1", *, frozen=False):
    token = secrets.token_urlsafe(32)
    db.execute("""
        INSERT INTO tankei.connections (digest, source, thread_ref, frozen, expires_at)
        VALUES (%s, %s, %s, %s, clock_timestamp() + interval '1 hour')
    """, (hashlib.sha256(token.encode()).digest(), source, thread, frozen))
    return token


def call(port, token=None, body=None, *, method="POST", path="/v1/tasks", headers=None):
    client = HTTPConnection(HOST, port, timeout=10)
    try:
        fields = {"Content-Type": "application/json", **(headers or {})}
        if token:
            fields["Authorization"] = "Bearer " + token
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        client.request(method, path, body=body, headers=fields)
        response = client.getresponse()
        return response.status, json.loads(response.read())
    finally:
        client.close()

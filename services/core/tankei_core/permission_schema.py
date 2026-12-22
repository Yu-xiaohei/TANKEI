"""Local approvals remain separate from the task connector and its privileges."""

TABLES = ("permission_owners", "approvals", "permission_audit")
INDEXES = ("permission_owners_digest_key", "permission_audit_task")

UP = """
CREATE TABLE tankei.permission_owners (
    owner_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    digest bytea NOT NULL UNIQUE CHECK (octet_length(digest) = 32),
    connection_digest bytea NOT NULL REFERENCES tankei.connections,
    expires_at timestamptz NOT NULL,
    frozen boolean NOT NULL DEFAULT false,
    revoked boolean NOT NULL DEFAULT false,
    CHECK (digest <> connection_digest)
);
CREATE TABLE tankei.approvals (
    task_id uuid NOT NULL REFERENCES tankei.tasks,
    revision integer NOT NULL CHECK (revision > 0),
    owner_id uuid NOT NULL REFERENCES tankei.permission_owners,
    scope_hash bytea NOT NULL CHECK (octet_length(scope_hash) = 32),
    expires_at timestamptz NOT NULL,
    decision text NOT NULL CHECK (decision IN ('approved', 'rejected', 'invalidated', 'released')),
    PRIMARY KEY (task_id, revision)
);
CREATE TABLE tankei.permission_audit (
    audit_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id uuid REFERENCES tankei.tasks,
    revision integer,
    operation text NOT NULL CHECK (operation IN ('confirm', 'consume')),
    reason text NOT NULL CHECK (reason IN (
        'identity', 'scope', 'wrong_thread', 'revision', 'unknown', 'inactive',
        'text', 'expired', 'owner', 'duplicate', 'missing', 'approved', 'rejected', 'released'
    )),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX permission_audit_task ON tankei.permission_audit (task_id, recorded_at);
GRANT INSERT (task_id, revision, operation, reason) ON tankei.permission_audit TO tankei_app;

-- A later thaw or renewal cannot revive an earlier decision.
CREATE FUNCTION tankei.invalidate_approvals() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF TG_TABLE_NAME = 'connections' THEN
        UPDATE tankei.approvals SET decision = 'invalidated'
        WHERE decision = 'approved' AND owner_id IN (
            SELECT owner_id FROM tankei.permission_owners WHERE connection_digest = OLD.digest
        );
    ELSE
        UPDATE tankei.approvals SET decision = 'invalidated'
        WHERE decision = 'approved' AND owner_id = OLD.owner_id;
    END IF;
    RETURN NEW;
END
$$;
REVOKE ALL ON FUNCTION tankei.invalidate_approvals() FROM PUBLIC;
CREATE TRIGGER invalidate_connection AFTER UPDATE ON tankei.connections
    FOR EACH ROW EXECUTE FUNCTION tankei.invalidate_approvals();
CREATE TRIGGER invalidate_owner AFTER UPDATE ON tankei.permission_owners
    FOR EACH ROW EXECUTE FUNCTION tankei.invalidate_approvals();

CREATE FUNCTION tankei.apply_permission(
    task_key uuid, version_key integer, scope_key bytea, deadline timestamptz,
    connector_key bytea, owner_key bytea, choice text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    verified_owner uuid;
BEGIN
    SELECT o.owner_id INTO verified_owner
    FROM tankei.permission_owners o
    JOIN tankei.connections c ON c.digest = o.connection_digest
    JOIN tankei.tasks t ON (t.source, t.thread_ref) = (c.source, c.thread_ref)
    WHERE c.digest = connector_key AND t.task_id = task_key
      AND t.revision = version_key AND t.state = 'accepted' AND NOT t.reconcile
      AND NOT c.revoked AND NOT c.frozen AND c.expires_at > clock_timestamp()
      AND NOT o.revoked AND NOT o.frozen AND o.expires_at > clock_timestamp()
      AND NOT EXISTS (SELECT FROM tankei.connections WHERE digest = o.digest)
      AND ((choice IN ('approved', 'rejected') AND o.digest = owner_key)
           OR (choice = 'consume' AND EXISTS (
               SELECT FROM tankei.approvals a WHERE a.task_id = task_key
                 AND a.revision = version_key AND a.owner_id = o.owner_id
           )))
    FOR SHARE OF c, o FOR UPDATE OF t;
    IF NOT FOUND THEN
        RETURN 'owner';
    END IF;
    IF deadline <= clock_timestamp() THEN
        RETURN 'expired';
    END IF;
    IF choice = 'consume' THEN
        UPDATE tankei.approvals SET decision = 'released'
        WHERE task_id = task_key AND revision = version_key AND owner_id = verified_owner
          AND scope_hash = scope_key AND decision = 'approved'
          AND expires_at = deadline AND expires_at > clock_timestamp();
        IF NOT FOUND THEN
            RETURN 'missing';
        END IF;
        RETURN 'released';
    END IF;
    INSERT INTO tankei.approvals (task_id, revision, owner_id, scope_hash, expires_at, decision)
    VALUES (task_key, version_key, verified_owner, scope_key, deadline, choice)
    ON CONFLICT (task_id, revision) DO NOTHING;
    IF NOT FOUND THEN
        RETURN 'duplicate';
    END IF;
    RETURN choice;
END
$$;
REVOKE ALL ON FUNCTION tankei.apply_permission(uuid, integer, bytea, timestamptz, bytea, bytea, text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tankei.apply_permission(uuid, integer, bytea, timestamptz, bytea, bytea, text)
    TO tankei_app
"""

DOWN = """
DROP FUNCTION tankei.apply_permission(uuid, integer, bytea, timestamptz, bytea, bytea, text);
DROP TRIGGER invalidate_connection ON tankei.connections;
DROP TRIGGER invalidate_owner ON tankei.permission_owners;
DROP FUNCTION tankei.invalidate_approvals();
DROP TABLE tankei.permission_audit, tankei.approvals, tankei.permission_owners
"""

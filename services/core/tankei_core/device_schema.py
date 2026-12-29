"""A-11: an independent owner session is supplied by a trusted issuer, never the app role."""

TABLES = ("device_owners", "device_sessions", "device_pairings")
INDEXES = ("device_sessions_digest_key", "device_pairings_code_hash_key",
           "device_pairings_binding_ref_key", "device_pairings_fingerprint_key", "one_bound_device")

_OWNER = "tankei.manage_device(bytea,uuid,text,text,bytea,bytea)"
_DEVICE = "tankei.device_exchange(text,uuid,text,bytea,bytea,bigint)"

UP = """
CREATE TABLE tankei.device_owners (
    owner_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    frozen boolean NOT NULL DEFAULT false
);
CREATE TABLE tankei.device_sessions (
    session_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    digest bytea NOT NULL UNIQUE CHECK (octet_length(digest) = 32),
    owner_id uuid NOT NULL REFERENCES tankei.device_owners,
    client text NOT NULL CHECK (client IN ('app','web')),
    password_ok boolean NOT NULL,
    sms_ok boolean NOT NULL,
    totp_ok boolean NOT NULL,
    issued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    revoked boolean NOT NULL DEFAULT false,
    CHECK (expires_at <= issued_at +
        CASE WHEN client = 'app' THEN interval '360 hours' ELSE interval '72 hours' END)
);
CREATE TABLE tankei.device_pairings (
    pair_ref uuid PRIMARY KEY CHECK (pair_ref <> '00000000-0000-0000-0000-000000000000'),
    owner_id uuid NOT NULL REFERENCES tankei.device_owners,
    code_hash bytea UNIQUE CHECK (octet_length(code_hash) = 32),
    expires_at timestamptz NOT NULL,
    state text NOT NULL CHECK (state IN ('issued','pending','confirmed','bound','stop_requested',
                                         'stopped','revoked','expired','rejected','cancelled','frozen')),
    device_id text CHECK (device_id ~ '^device-[a-z0-9]{1,32}$'),
    fingerprint bytea UNIQUE CHECK (octet_length(fingerprint) = 32),
    approved_by uuid REFERENCES tankei.device_sessions,
    binding_ref uuid UNIQUE,
    generation bigint NOT NULL DEFAULT 0 CHECK (generation BETWEEN 0 AND 9007199254740991),
    stop_requested_at timestamptz,
    stopped_at timestamptz,
    CHECK ((state = 'issued') = (code_hash IS NOT NULL)),
    CHECK ((device_id IS NULL) = (fingerprint IS NULL)),
    CHECK (state NOT IN ('pending','confirmed','bound','stop_requested','stopped') OR device_id IS NOT NULL),
    CHECK ((state IN ('bound','stop_requested','stopped')) = (binding_ref IS NOT NULL)),
    CHECK (state NOT IN ('confirmed','bound','stop_requested','stopped') OR approved_by IS NOT NULL),
    CHECK (state <> 'stop_requested' OR stop_requested_at IS NOT NULL),
    CHECK (state <> 'stopped' OR stopped_at IS NOT NULL),
    CHECK (stopped_at IS NULL OR (stop_requested_at IS NOT NULL AND stopped_at >= stop_requested_at))
);
CREATE UNIQUE INDEX one_bound_device ON tankei.device_pairings (owner_id)
    WHERE state IN ('bound','stop_requested','stopped');

-- Only the issuer can establish or revoke a three-factor session. Connecting,
-- heartbeat, viewing and deciding never renew the authenticated session.
CREATE FUNCTION tankei.manage_device(
    session_key bytea, ref uuid, op text, expected_device text, expected_fp bytea, invite_hash bytea
) RETURNS TABLE (out_state text, target text, fp bytea, deadline timestamptz, binding uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    s tankei.device_sessions%ROWTYPE;
    p tankei.device_pairings%ROWTYPE;
BEGIN
    SELECT sess.* INTO s FROM tankei.device_sessions sess
        JOIN tankei.device_owners o ON o.owner_id = sess.owner_id
        WHERE sess.digest = session_key AND NOT o.frozen
        FOR UPDATE OF o FOR SHARE OF sess;
    IF NOT FOUND OR s.revoked OR NOT (s.password_ok AND s.sms_ok AND s.totp_ok)
        OR s.issued_at > clock_timestamp() OR s.expires_at <= clock_timestamp()
        OR EXISTS (SELECT FROM tankei.connections WHERE digest = session_key)
        OR EXISTS (SELECT FROM tankei.device_pairings WHERE fingerprint = sha256(session_key))
        OR EXISTS (SELECT FROM tankei.permission_owners WHERE digest = session_key) THEN
        RETURN;
    END IF;
    IF op = 'freeze' THEN
        UPDATE tankei.device_owners SET frozen = true WHERE owner_id = s.owner_id;
        UPDATE tankei.device_sessions SET revoked = true WHERE owner_id = s.owner_id;
        UPDATE tankei.device_pairings SET state = 'frozen', code_hash = NULL, binding_ref = NULL
            WHERE owner_id = s.owner_id AND state IN
                ('issued','pending','confirmed','bound','stop_requested','stopped');
        RETURN QUERY SELECT 'frozen'::text, NULL::text, NULL::bytea, NULL::timestamptz, NULL::uuid;
        RETURN;
    END IF;
    IF op = 'invite' AND invite_hash IS NOT NULL THEN
        INSERT INTO tankei.device_pairings (pair_ref, owner_id, state, code_hash, expires_at)
            VALUES (ref, s.owner_id, 'issued', invite_hash, clock_timestamp() + interval '5 minutes')
            ON CONFLICT DO NOTHING RETURNING * INTO p;
        IF NOT FOUND THEN RETURN; END IF;
    ELSE
        SELECT * INTO p FROM tankei.device_pairings
            WHERE pair_ref = ref AND owner_id = s.owner_id FOR UPDATE;
        IF NOT FOUND OR s.expires_at <= clock_timestamp() THEN RETURN; END IF;
        IF p.state IN ('issued','pending','confirmed') AND p.expires_at <= clock_timestamp() THEN
            UPDATE tankei.device_pairings SET state = 'expired', code_hash = NULL
                WHERE pair_ref = ref RETURNING * INTO p;
        END IF;
        IF op IN ('confirm','reject') AND p.state = 'pending' AND p.device_id = expected_device
            AND p.fingerprint = expected_fp THEN
            UPDATE tankei.device_pairings SET
                state = CASE WHEN op = 'confirm' THEN 'confirmed' ELSE 'rejected' END,
                approved_by = CASE WHEN op = 'confirm' THEN s.session_id END
                WHERE pair_ref = ref RETURNING * INTO p;
        ELSIF op = 'cancel' AND p.state IN ('issued','pending','confirmed') THEN
            UPDATE tankei.device_pairings SET state = 'cancelled', code_hash = NULL
                WHERE pair_ref = ref RETURNING * INTO p;
        ELSIF op = 'stop' AND p.state IN ('bound','stop_requested','stopped') THEN
            IF p.state = 'bound' THEN
                UPDATE tankei.device_pairings SET state = 'stop_requested', stop_requested_at = clock_timestamp()
                    WHERE pair_ref = ref RETURNING * INTO p;
            END IF;
        ELSIF op = 'revoke' AND p.state IN
            ('issued','pending','confirmed','bound','stop_requested','stopped') THEN
            UPDATE tankei.device_pairings SET state = 'revoked', binding_ref = NULL, code_hash = NULL
                WHERE pair_ref = ref RETURNING * INTO p;
        ELSIF op IS DISTINCT FROM 'lookup' THEN
            RETURN;
        END IF;
    END IF;
    RETURN QUERY SELECT p.state, p.device_id, p.fingerprint, p.expires_at, p.binding_ref;
END
$$;

CREATE FUNCTION tankei.device_exchange(
    op text, ref uuid, target text, credential bytea, invite_hash bytea, counter bigint
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    p tankei.device_pairings%ROWTYPE;
    owner_key uuid;
    approval tankei.device_sessions%ROWTYPE;
    fp bytea;
BEGIN
    IF op IS NULL OR target IS NULL OR target !~ '^device-[a-z0-9]{1,32}$' OR credential IS NULL
        OR octet_length(credential) <> 32 THEN RETURN NULL; END IF;
    IF op <> 'report' AND (
        EXISTS (SELECT FROM tankei.device_sessions WHERE digest = credential)
        OR EXISTS (SELECT FROM tankei.connections WHERE digest = credential)
        OR EXISTS (SELECT FROM tankei.permission_owners WHERE digest = credential)
    ) THEN RETURN NULL; END IF;
    -- Only the read-only binding check accepts the already verified public fingerprint.
    fp := CASE WHEN op = 'report' THEN credential ELSE sha256(credential) END;
    -- Serialize the one-device slot and freeze against all pairing transitions.
    SELECT owner_id INTO owner_key FROM tankei.device_pairings WHERE
        CASE WHEN op = 'claim' THEN code_hash = invite_hash
             WHEN op IN ('bind','resolve') THEN pair_ref = ref
             ELSE binding_ref = ref END;
    PERFORM FROM tankei.device_owners WHERE owner_id = owner_key AND NOT frozen FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF op = 'claim' THEN
        UPDATE tankei.device_pairings SET state = 'pending', device_id = target,
                fingerprint = fp, code_hash = NULL
            WHERE owner_id = owner_key AND state = 'issued' AND code_hash = invite_hash
                AND expires_at > clock_timestamp() RETURNING * INTO p;
        RETURN p.pair_ref;
    END IF;
    SELECT * INTO p FROM tankei.device_pairings WHERE owner_id = owner_key
        AND device_id = target AND fingerprint = fp AND
        CASE WHEN op IN ('bind','resolve') THEN pair_ref = ref ELSE binding_ref = ref END
        FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF op = 'bind' AND p.state = 'confirmed' THEN
        SELECT * INTO approval FROM tankei.device_sessions
            WHERE session_id = p.approved_by AND owner_id = owner_key FOR SHARE;
        IF NOT FOUND OR approval.revoked OR NOT (approval.password_ok AND approval.sms_ok AND approval.totp_ok)
            OR approval.issued_at > clock_timestamp() OR approval.expires_at <= clock_timestamp()
            OR p.expires_at <= clock_timestamp() THEN RETURN NULL; END IF;
        UPDATE tankei.device_pairings SET state = 'bound', binding_ref = gen_random_uuid()
            WHERE pair_ref = p.pair_ref RETURNING * INTO p;
    ELSIF op = 'open' AND p.state = 'bound' AND counter > p.generation AND counter <= 9007199254740991 THEN
        UPDATE tankei.device_pairings SET generation = counter WHERE pair_ref = p.pair_ref;
    ELSIF op = 'current' AND p.state = 'bound' AND counter > 0 AND counter = p.generation THEN
        RETURN p.binding_ref;
    ELSIF op = 'pending_stop' AND p.state = 'stop_requested' THEN
        RETURN p.binding_ref;
    ELSIF op = 'ack' AND p.state = 'stop_requested' AND p.stop_requested_at <= clock_timestamp() THEN
        UPDATE tankei.device_pairings SET state = 'stopped', stopped_at = clock_timestamp()
            WHERE pair_ref = p.pair_ref RETURNING * INTO p;
    ELSIF NOT (op IN ('resolve','report') AND p.state = 'bound') THEN
        RETURN NULL;
    END IF;
    RETURN p.binding_ref;
EXCEPTION WHEN unique_violation THEN
    RETURN NULL;
END
$$;
""" + f"""
REVOKE ALL ON FUNCTION {_OWNER}, {_DEVICE} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_OWNER}, {_DEVICE} TO tankei_app
"""

CHECK_ACCESS = f"""
SELECT has_function_privilege('{_OWNER}', 'EXECUTE')
   AND has_function_privilege('{_DEVICE}', 'EXECUTE')
   AND bool_and(NOT has_table_privilege(rel, 'DELETE,TRUNCATE,TRIGGER')
       AND NOT has_any_column_privilege(rel, 'SELECT,INSERT,UPDATE,REFERENCES'))
FROM (VALUES ('tankei.device_owners'),('tankei.device_sessions'),('tankei.device_pairings')) t(rel)
"""

DOWN = f"""
DROP FUNCTION {_OWNER}, {_DEVICE};
DROP TABLE tankei.device_pairings, tankei.device_sessions, tankei.device_owners
"""

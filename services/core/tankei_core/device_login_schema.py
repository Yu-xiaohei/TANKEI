"""Owner-login persistence for the isolated lab. The app role cannot provision an issuer."""

TABLES = ("device_issuers", "device_challenges")
INDEXES = ("device_issuers_digest_key", "one_delivered_challenge")
_VERIFY = "tankei.device_login(text,bytea,bytea,text,bytea,bytea,bigint)"

UP = """
CREATE TABLE tankei.device_issuers (
    owner_id uuid PRIMARY KEY REFERENCES tankei.device_owners,
    digest bytea NOT NULL UNIQUE CHECK (octet_length(digest) = 32),
    revoked boolean NOT NULL DEFAULT false,
    starts integer NOT NULL DEFAULT 0 CHECK (starts BETWEEN 0 AND 3),
    window_start timestamptz NOT NULL DEFAULT clock_timestamp(),
    entries integer NOT NULL DEFAULT 0 CHECK (entries BETWEEN 0 AND 3),
    entry_start timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_step bigint NOT NULL DEFAULT -1
);
CREATE TABLE tankei.device_challenges (
    digest bytea PRIMARY KEY CHECK (octet_length(digest) = 32),
    owner_id uuid NOT NULL REFERENCES tankei.device_issuers,
    client text NOT NULL CHECK (client IN ('web','app')),
    verifier bytea NOT NULL CHECK (octet_length(verifier) = 32),
    issued_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    delivered boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX one_delivered_challenge ON tankei.device_challenges(owner_id, client)
    WHERE delivered;

CREATE FUNCTION tankei.device_login(
    op text, authority bytea, challenge bytea, channel text,
    sms_verifier bytea, session_hash bytea, step bigint
) RETURNS TABLE (platform text, deadline timestamptz, checked_at timestamptz, expected bytea)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    issuer tankei.device_issuers%ROWTYPE;
    c tankei.device_challenges%ROWTYPE;
    moment timestamptz;
    until_time timestamptz;
BEGIN
    IF authority IS NULL OR octet_length(authority) <> 43 THEN RETURN; END IF;
    SELECT i.* INTO issuer FROM tankei.device_issuers i
        JOIN tankei.device_owners o ON o.owner_id = i.owner_id
        WHERE i.digest = sha256(authority) AND NOT i.revoked AND NOT o.frozen
        FOR UPDATE OF o, i;
    IF NOT FOUND THEN RETURN; END IF;
    moment := clock_timestamp();
    IF op = 'logout' THEN
        UPDATE tankei.device_sessions SET revoked = true
            WHERE owner_id = issuer.owner_id AND digest = session_hash AND NOT revoked;
        IF FOUND THEN RETURN QUERY SELECT NULL::text, NULL::timestamptz, moment, NULL::bytea; END IF;
        RETURN;
    END IF;
    IF op = 'status' THEN
        RETURN QUERY SELECT s.client, s.expires_at, moment, (
            SELECT uuid_send(p.pair_ref) FROM tankei.device_pairings p
                WHERE p.owner_id = s.owner_id AND (p.binding_ref IS NOT NULL
                      OR (p.state IN ('issued','pending','confirmed') AND p.expires_at > moment))
                ORDER BY (p.binding_ref IS NOT NULL) DESC, p.expires_at DESC LIMIT 1
        ) FROM tankei.device_sessions s WHERE s.digest = session_hash
            AND s.owner_id = issuer.owner_id AND s.client = channel AND NOT s.revoked
            AND s.password_ok AND s.sms_ok AND s.totp_ok
            AND s.issued_at <= moment AND s.expires_at > moment;
        RETURN;
    END IF;
    IF op IN ('reentry', 'rotate') THEN
        -- A second tab may approve a pairing while the password is being verified.
        -- Keep that approval usable until it binds, expires, is cancelled or the owner logs out.
        PERFORM FROM tankei.device_sessions s WHERE s.owner_id = issuer.owner_id
            AND digest = session_hash AND client = channel AND NOT revoked
            AND password_ok AND sms_ok AND totp_ok
            AND issued_at <= moment AND expires_at > moment
            AND NOT EXISTS (
                SELECT FROM tankei.device_pairings p WHERE p.owner_id = s.owner_id
                  AND p.approved_by = s.session_id AND p.state = 'confirmed' AND p.expires_at > moment
            ) FOR UPDATE OF s;
        IF NOT FOUND THEN RETURN; END IF;
        IF op = 'reentry' THEN
            IF moment >= issuer.entry_start + interval '5 minutes' THEN
                issuer.entries := 0;
                issuer.entry_start := moment;
            END IF;
            IF issuer.entries >= 3 OR moment < issuer.entry_start THEN RETURN; END IF;
            UPDATE tankei.device_issuers SET entries = issuer.entries + 1, entry_start = issuer.entry_start
                WHERE owner_id = issuer.owner_id;
            RETURN QUERY SELECT channel, NULL::timestamptz, moment, NULL::bytea;
        ELSIF challenge IS NOT NULL AND octet_length(challenge) = 32 THEN
            until_time := moment + CASE WHEN channel = 'web'
                THEN interval '72 hours' ELSE interval '360 hours' END;
            UPDATE tankei.device_sessions SET revoked = true WHERE digest = session_hash;
            INSERT INTO tankei.device_sessions
                (owner_id,digest,client,password_ok,sms_ok,totp_ok,issued_at,expires_at)
                VALUES(issuer.owner_id,challenge,channel,true,true,true,moment,until_time);
            RETURN QUERY SELECT channel, until_time, moment, NULL::bytea;
        END IF;
        RETURN;
    END IF;
    IF challenge IS NULL OR octet_length(challenge) <> 32 THEN RETURN; END IF;
    IF op = 'reserve' THEN
        IF channel IS NULL OR channel NOT IN ('web','app')
           OR sms_verifier IS NULL OR octet_length(sms_verifier) <> 32 THEN RETURN; END IF;
        IF moment >= issuer.window_start + interval '5 minutes' THEN
            issuer.starts := 0;
            issuer.window_start := moment;
        END IF;
        IF issuer.starts >= 3 OR moment < issuer.window_start THEN RETURN; END IF;
        UPDATE tankei.device_issuers SET starts = issuer.starts + 1, window_start = issuer.window_start
            WHERE owner_id = issuer.owner_id;
        DELETE FROM tankei.device_challenges
            WHERE owner_id = issuer.owner_id AND expires_at <= moment;
        INSERT INTO tankei.device_challenges(digest,owner_id,client,verifier,issued_at,expires_at)
            VALUES(challenge,issuer.owner_id,channel,sms_verifier,moment,moment+interval '5 minutes')
            ON CONFLICT DO NOTHING RETURNING * INTO c;
        IF NOT FOUND THEN RETURN; END IF;
        RETURN QUERY SELECT c.client, c.expires_at, moment, NULL::bytea;
        RETURN;
    END IF;
    SELECT * INTO c FROM tankei.device_challenges WHERE digest = challenge
        AND owner_id = issuer.owner_id FOR UPDATE;
    IF NOT FOUND OR moment < c.issued_at OR moment >= c.expires_at THEN RETURN; END IF;
    IF op = 'delivered' AND NOT c.delivered THEN
        IF EXISTS (SELECT FROM tankei.device_challenges WHERE owner_id = issuer.owner_id
                AND client = c.client AND delivered AND issued_at >= c.issued_at) THEN RETURN; END IF;
        DELETE FROM tankei.device_challenges WHERE owner_id = issuer.owner_id
            AND client = c.client AND issued_at < c.issued_at;
        UPDATE tankei.device_challenges SET delivered = true WHERE digest = challenge;
        RETURN QUERY SELECT c.client, c.expires_at, moment, NULL::bytea;
    ELSIF op = 'attempt' AND c.delivered AND c.attempts < 3 THEN
        UPDATE tankei.device_challenges SET attempts = attempts + 1 WHERE digest = challenge;
        RETURN QUERY SELECT c.client, c.expires_at, moment, c.verifier;
    ELSIF op = 'issue' AND c.delivered AND c.attempts BETWEEN 1 AND 3
            AND c.verifier = sms_verifier AND step > issuer.last_step
            AND step BETWEEN floor(extract(epoch FROM moment) / 30) - 1
                         AND floor(extract(epoch FROM moment) / 30)
            AND session_hash IS NOT NULL AND octet_length(session_hash) = 32 THEN
        until_time := moment + CASE WHEN c.client = 'web'
            THEN interval '72 hours' ELSE interval '360 hours' END;
        INSERT INTO tankei.device_sessions
            (owner_id,digest,client,password_ok,sms_ok,totp_ok,issued_at,expires_at)
            VALUES(issuer.owner_id,session_hash,c.client,true,true,true,moment,until_time);
        DELETE FROM tankei.device_challenges WHERE digest = challenge;
        UPDATE tankei.device_issuers SET last_step = step WHERE owner_id = issuer.owner_id;
        RETURN QUERY SELECT c.client, until_time, moment, NULL::bytea;
    END IF;
END
$$;
""" + f"""
REVOKE ALL ON FUNCTION {_VERIFY} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_VERIFY} TO tankei_app
"""

CHECK_ACCESS = f"""
SELECT has_function_privilege('{_VERIFY}', 'EXECUTE')
   AND bool_and(NOT has_table_privilege(rel, 'DELETE,TRUNCATE,TRIGGER')
       AND NOT has_any_column_privilege(rel, 'SELECT,INSERT,UPDATE,REFERENCES'))
FROM (VALUES ('tankei.device_issuers'),('tankei.device_challenges')) t(rel)
"""

DOWN = f"""
DROP FUNCTION {_VERIFY};
DROP TABLE tankei.device_challenges, tankei.device_issuers
"""

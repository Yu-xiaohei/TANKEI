"""A-11: only an out-of-band operator may grant a bounded SMS allowance."""

_RESERVE = "tankei.reserve_login_sms(bytea,bytea,bytea)"
TABLES = ("device_sms_permits",)

UP = """
CREATE TABLE tankei.device_sms_permits (
    owner_id uuid PRIMARY KEY REFERENCES tankei.device_issuers,
    route bytea NOT NULL CHECK (octet_length(route) = 32),
    remaining integer NOT NULL DEFAULT 0 CHECK (remaining >= 0),
    expires_at timestamptz NOT NULL CHECK (isfinite(expires_at)),
    last_attempt timestamptz,
    last_ref uuid,
    CHECK ((last_attempt IS NULL) = (last_ref IS NULL))
);

CREATE FUNCTION tankei.reserve_login_sms(authority bytea, challenge bytea, target bytea)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    owner uuid;
    moment timestamptz;
    ref uuid;
BEGIN
    IF authority IS NULL OR octet_length(authority) <> 43 THEN RETURN NULL; END IF;
    SELECT i.owner_id INTO owner FROM tankei.device_issuers i
        JOIN tankei.device_owners o ON o.owner_id = i.owner_id
        JOIN tankei.device_sms_permits p ON p.owner_id = i.owner_id
        WHERE i.digest = sha256(authority) AND NOT i.revoked AND NOT o.frozen
          AND p.route = target AND p.remaining > 0
        FOR UPDATE OF o, i, p;
    IF NOT FOUND THEN RETURN NULL; END IF;
    moment := clock_timestamp();
    -- A retry, including one from another worker, must use a new login challenge.
    UPDATE tankei.device_sms_permits p
        SET remaining = remaining - 1, last_attempt = moment, last_ref = gen_random_uuid()
        FROM tankei.device_challenges c
        WHERE p.owner_id = owner AND p.expires_at > moment
          AND c.owner_id = owner AND c.digest = challenge AND NOT c.delivered
          AND c.issued_at <= moment AND c.expires_at > moment
          AND (p.last_attempt IS NULL OR (c.issued_at > p.last_attempt
               AND moment >= p.last_attempt + interval '60 seconds'))
        RETURNING p.last_ref INTO ref;
    RETURN ref;
END
$$;
""" + f"""
REVOKE ALL ON FUNCTION {_RESERVE} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_RESERVE} TO tankei_app
"""

CHECK_ACCESS = f"""
SELECT has_function_privilege('{_RESERVE}', 'EXECUTE')
   AND NOT has_table_privilege('tankei.device_sms_permits', 'DELETE,TRUNCATE,TRIGGER')
   AND NOT has_any_column_privilege('tankei.device_sms_permits', 'SELECT,INSERT,UPDATE,REFERENCES')
"""

DOWN = f"""
DROP FUNCTION {_RESERVE};
DROP TABLE tankei.device_sms_permits
"""

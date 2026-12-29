"""A lost bind reply must not prevent a device from reporting its durable local stop."""

_STOP = "tankei.device_stop(uuid,text,bytea,boolean)"

UP = """
CREATE FUNCTION tankei.device_stop(ref uuid, target text, credential bytea, confirm_stop boolean)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    owner_key uuid;
    p tankei.device_pairings%ROWTYPE;
    moment timestamptz;
BEGIN
    IF credential IS NULL OR octet_length(credential) <> 32 OR confirm_stop IS NULL
       OR EXISTS (SELECT FROM tankei.device_sessions WHERE digest = credential)
       OR EXISTS (SELECT FROM tankei.connections WHERE digest = credential)
       OR EXISTS (SELECT FROM tankei.permission_owners WHERE digest = credential)
       OR EXISTS (SELECT FROM tankei.device_issuers WHERE digest = credential) THEN
        RETURN NULL;
    END IF;
    SELECT owner_id INTO owner_key FROM tankei.device_pairings WHERE pair_ref = ref;
    PERFORM FROM tankei.device_owners WHERE owner_id = owner_key AND NOT frozen FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    SELECT * INTO p FROM tankei.device_pairings WHERE owner_id = owner_key AND pair_ref = ref
        AND device_id = target AND fingerprint = sha256(credential) AND binding_ref IS NOT NULL
        AND state IN ('bound','stop_requested','stopped') FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF NOT confirm_stop THEN RETURN p.state; END IF;
    moment := clock_timestamp();
    IF p.state = 'stopped' OR p.stop_requested_at > moment THEN RETURN NULL; END IF;
    UPDATE tankei.device_pairings
        SET state='stopped', stop_requested_at=coalesce(stop_requested_at, moment), stopped_at=moment
        WHERE pair_ref=ref;
    RETURN 'stopped';
END
$$;
""" + f"""
REVOKE ALL ON FUNCTION {_STOP} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_STOP} TO tankei_app
"""

CHECK_ACCESS = f"SELECT has_function_privilege('{_STOP}', 'EXECUTE')"
DOWN = f"DROP FUNCTION {_STOP}"

"""Opt-in cold start, separate from password reset, account recovery or session issuance."""

_CHECK = "tankei.can_resume_owner(uuid,bytea,bytea)"

UP = """
ALTER TABLE tankei.device_issuers ADD COLUMN resume_digest bytea
    CHECK (octet_length(resume_digest) = 32);
CREATE FUNCTION tankei.can_resume_owner(target uuid, issuer_hash bytea, material_hash bytea)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT EXISTS (
        SELECT FROM tankei.device_issuers i JOIN tankei.device_owners o USING (owner_id)
        WHERE i.owner_id = target AND NOT i.revoked AND NOT o.frozen
          AND i.digest = issuer_hash AND i.resume_digest = material_hash
    )
$$;
""" + f"""
REVOKE ALL ON FUNCTION {_CHECK} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_CHECK} TO tankei_app
"""

CHECK_ACCESS = f"""
SELECT has_function_privilege('{_CHECK}', 'EXECUTE')
   AND NOT has_column_privilege('tankei.device_issuers','resume_digest','SELECT,UPDATE,INSERT,REFERENCES')
"""

DOWN = f"""
DROP FUNCTION {_CHECK};
ALTER TABLE tankei.device_issuers DROP COLUMN resume_digest
"""

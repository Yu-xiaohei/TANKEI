"""Read one authenticated device's claim without consuming the invitation again."""

_STATUS = "tankei.device_claim_status(text,bytea)"

UP = """
CREATE FUNCTION tankei.device_claim_status(target text, credential bytea)
RETURNS TABLE (phase text, ref uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT CASE
        WHEN p.state = 'confirmed' AND EXISTS (
            SELECT FROM tankei.device_pairings other WHERE other.owner_id = p.owner_id
                AND other.state IN ('bound','stop_requested','stopped')
        ) THEN 'pending'
        ELSE p.state
    END, p.pair_ref
    FROM tankei.device_pairings p JOIN tankei.device_owners o ON p.owner_id = o.owner_id
    WHERE NOT o.frozen AND p.device_id = target AND octet_length(credential) = 32
      AND p.fingerprint = sha256(credential)
      AND NOT EXISTS (SELECT FROM tankei.device_sessions WHERE digest = credential)
      AND NOT EXISTS (SELECT FROM tankei.connections WHERE digest = credential)
      AND NOT EXISTS (SELECT FROM tankei.permission_owners WHERE digest = credential)
      AND NOT EXISTS (SELECT FROM tankei.device_issuers WHERE digest = credential)
      AND (p.state = 'bound' OR (p.expires_at > statement_timestamp() AND (
          p.state = 'pending' OR (p.state = 'confirmed' AND EXISTS (
              SELECT FROM tankei.device_sessions s WHERE s.owner_id = p.owner_id
                  AND s.session_id = p.approved_by AND NOT s.revoked
                  AND s.password_ok AND s.sms_ok AND s.totp_ok
                  AND s.issued_at <= statement_timestamp() AND s.expires_at > statement_timestamp()
          ))
      )))
$$;
""" + f"""
REVOKE ALL ON FUNCTION {_STATUS} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {_STATUS} TO tankei_app
"""

CHECK_ACCESS = f"SELECT has_function_privilege('{_STATUS}', 'EXECUTE')"
DOWN = f"DROP FUNCTION {_STATUS}"

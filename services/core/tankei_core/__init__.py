"""TANKEI Core, local test profile."""

MODULE_VERSIONS = {
    "recovery": "v0.1.0.0-alpha005.1.1223",
    "permissions": "v0.1.0.0-alpha006.1.1223",
    "budget": "v0.1.0.0-alpha007.1.1223",
    "execution": "v0.1.0.0-alpha008.1.1223",
    "muse": "v0.1.0.0-alpha009.3.1224",
    **dict.fromkeys((
        "device_pairing", "device_pairing_persistence", "device_identity", "device_report",
        "device_safety", "device_transport", "device_gateway", "device_ws_app",
        "device_schema", "device_lab",
    ), "v0.1.0.0-alpha010.16.1229"),
    **dict.fromkeys((
        "device_login_schema", "device_console", "device_stop_schema",
    ), "v0.1.0.0-alpha010.18.1229"),
    **dict.fromkeys((
        "device_enrollment", "device_lab_app", "device_claim_schema",
    ), "v0.1.0.0-alpha010.19.1229"),
    "device_pnvs_schema": "v0.1.0.0-alpha010.21.1230",
    "device_pnvs": "v0.1.0.0-alpha010.27.1230",
    "device_login": "v0.1.0.0-alpha010.28.1230",
    "device_owner_setup": "v0.1.0.0-alpha010.31.1230",
    "device_resume_schema": "v0.1.0.0-alpha010.31.1230",
    "device_owner_store": "v0.1.0.0-alpha010.32.1231",
    **dict.fromkeys(("device_owner_keys", "device_owner_custody"), "v0.1.0.0-alpha010.33.1231"),
    "muse_resume": "v0.1.0.0-alpha011.1.1226",
}
VERSION = MODULE_VERSIONS["muse_resume"]

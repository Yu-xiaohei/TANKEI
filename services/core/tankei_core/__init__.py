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
        "device_enrollment", "device_schema", "device_lab", "device_lab_app",
    ), "v0.1.0.0-alpha010.16.1229"),
    "muse_resume": "v0.1.0.0-alpha011.1.1226",
}
VERSION = MODULE_VERSIONS["muse_resume"]

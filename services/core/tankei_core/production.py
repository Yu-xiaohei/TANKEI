"""Fail-closed production login app assembly.

This module deliberately does not create identities or read fallback files.
The host must provide an explicit owner receipt, sealed directory and systemd
credential slot before the app can be assembled.
"""

from __future__ import annotations

import os
from pathlib import Path

from .config import Config
from .device_owner_custody import Receipt, open_host_owner
from .server import create_app


def load_owner(app: Config, *, deliver=None, pnvs=None):
    receipt_path = os.environ.get("TANKEI_OWNER_RECEIPT_FILE", "")
    store_dir = os.environ.get("TANKEI_OWNER_STORE_DIR", "")
    system_unit = os.environ.get("TANKEI_SYSTEM_UNIT", "")
    if not receipt_path or not store_dir or not system_unit:
        raise RuntimeError("TANKEI_OWNER_MATERIALS_MISSING")
    try:
        receipt = Receipt.decode(Path(receipt_path).read_bytes())
        owner = open_host_owner(
            app, receipt, Path(store_dir), deliver=deliver, pnvs=pnvs,
            system_unit=system_unit,
        )
    except (OSError, ValueError, RuntimeError):
        owner = None
    if owner is None:
        raise RuntimeError("TANKEI_OWNER_MATERIALS_INVALID")
    return owner


def create_production_app(config: Config, *, deliver=None, pnvs=None):
    owner = load_owner(config, deliver=deliver, pnvs=pnvs)
    return create_app(config, login=owner.login)

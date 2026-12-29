"""Explicit, isolated A-11 transport. No task, login or production server routes."""

import hashlib
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Lock
from uuid import UUID

from .device_enrollment import DeviceEnrollment
from .device_identity import DeviceIdentity, DeviceIdentityRegistry
from .device_report import DeviceReportStore
from .device_transport import DeviceTransport


@dataclass(frozen=True)
class _Grant:
    proof: DeviceIdentity
    registry: DeviceIdentityRegistry
    digest: bytes = field(repr=False)


def _metric(name, value):
    if name == "battery":
        return value is None or (type(value) is int and 0 <= value <= 100)
    return name == "charging" and (value is None or type(value) is bool)


class DeviceLab:
    """Per-binding verifier cache. A restart needs a new device proof, not a new enrollment."""

    def __init__(self, enrollment: DeviceEnrollment, *, now=lambda: datetime.now(UTC)):
        self.enrollment = enrollment
        self._now = now
        self._lock = Lock()
        self._grants: dict[UUID, _Grant] = {}
        self._reports = DeviceReportStore(
            now=now, is_bound=lambda ref: self._identity_for(ref) is not None,
            stream_guard=self._guard, allowed_metric=_metric,
        )

    def restore(self, pair_ref, device, secret) -> UUID | None:
        ref = self.enrollment.resolve(pair_ref, device, secret)
        if ref is None:
            return None
        now = self._now()
        if type(now) is not datetime or now.tzinfo is not UTC:
            return None
        with self._lock:
            existing = self._grants.get(ref)
            if existing and existing.registry.active(existing.proof):
                return ref
            registry = DeviceIdentityRegistry(now=self._now)
            # Lab-only cache lifetime. Expiry requires a fresh proof of the original credential.
            if registry.register(device, secret, 1, now + timedelta(hours=1)) != "registered":
                return None
            proof = DeviceIdentity(device, 1, registry.fingerprint(device))
            self._grants[ref] = _Grant(proof, registry, hashlib.sha256(secret.encode("ascii")).digest())
        return ref

    def _identity_for(self, ref):
        with self._lock:
            grant = self._grants.get(ref)
        return grant.registry if grant and grant.registry.active(grant.proof) else None

    def _guard(self, ref, device, generation, opening):
        with self._lock:
            grant = self._grants.get(ref)
        return bool(grant and grant.proof.device_id == device and grant.registry.active(grant.proof)
                    and self.enrollment.admit_stream(ref, device, grant.digest, generation, opening=opening))

    def transport(self):
        return DeviceTransport(identity_for=self._identity_for, reports=self._reports)

    def snapshot(self, session, pair_ref):
        view = self.enrollment.lookup(session, pair_ref)
        if not view or view.state != "bound":
            return None
        snapshot = self._reports.snapshot(view.binding_ref)
        if snapshot is None or snapshot.device_id != view.device_id:
            return None
        data = asdict(snapshot)
        data["received_at"] = snapshot.received_at.isoformat() if snapshot.received_at else None
        for metric in data["metrics"].values():
            if metric["sampled_at"] is not None:
                metric["sampled_at"] = metric["sampled_at"].isoformat()
        return data

"""A-11 strict device transport contract, kept independent from the network.

The adapter validates JSON frames and connects the identity, binding, safety
and report layers. It intentionally has no FastAPI/WebSocket dependency yet;
the future WSS handler can pass decoded frames through this boundary.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable
from uuid import UUID

from .device_identity import DeviceIdentity, DeviceIdentityRegistry
from .device_report import MAX_COUNTER, DeviceReportStore, DeviceSnapshot


MAX_FRAME_BYTES = 8192
_CONNECT_FIELDS = {"binding_ref", "device_id", "generation", "nonce", "signature"}
_HEARTBEAT_FIELDS = {"kind", "device_id", "generation", "seq"}
_REPORT_FIELDS = _HEARTBEAT_FIELDS | {"metrics"}
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)")


class FrameError(ValueError):
    pass


@dataclass(frozen=True)
class TransportReply:
    state: str
    generation: int | None = None
    snapshot: DeviceSnapshot | None = None


def _reject_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result or isinstance(value, list):
            raise FrameError("invalid field")
        if type(value) is str:
            value.encode("utf-8")
        result[key] = value
    return result


def _invalid_number(_):
    raise FrameError("invalid number")


def decode_frame(raw: bytes | bytearray | memoryview) -> dict[str, Any]:
    if not isinstance(raw, (bytes, bytearray, memoryview)) or memoryview(raw).nbytes > MAX_FRAME_BYTES:
        raise FrameError("frame size")
    try:
        value = json.loads(bytes(raw).decode("utf-8"), object_pairs_hook=_reject_duplicates,
                           parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        raise FrameError("invalid json") from None
    if not isinstance(value, dict):
        raise FrameError("object required")
    return value


def _exact_fields(frame: dict[str, Any], expected: set[str]) -> None:
    if set(frame) != expected:
        raise FrameError("unexpected fields")


def _uuid(value: Any) -> UUID:
    if not isinstance(value, str):
        raise FrameError("binding_ref")
    try:
        result = UUID(value)
    except ValueError:
        raise FrameError("binding_ref") from None
    if result.int == 0 or str(result) != value:
        raise FrameError("binding_ref")
    return result


def _metrics(value: Any) -> dict:
    if not isinstance(value, dict):
        raise FrameError("metrics")
    normalized = {}
    for name, item in value.items():
        if not isinstance(item, dict) or set(item) != {"value", "sampled_at"}:
            raise FrameError("metrics")
        sampled_at = item["sampled_at"]
        if sampled_at is not None:
            if type(sampled_at) is not str or not _UTC.fullmatch(sampled_at):
                raise FrameError("sampled_at")
            try:
                sampled_at = datetime.fromisoformat(sampled_at.replace("Z", "+00:00"))
            except ValueError:
                raise FrameError("sampled_at") from None
        normalized[name] = {"value": item["value"], "sampled_at": sampled_at}
    return normalized


class DeviceTransport:
    """One authenticated device stream."""

    def __init__(
        self,
        *,
        identity_for: Callable[[UUID], DeviceIdentityRegistry | None],
        reports: DeviceReportStore,
    ):
        self._identity_for = identity_for
        self._identity: DeviceIdentityRegistry | None = None
        self._proof: DeviceIdentity | None = None
        self._reports = reports
        self._binding_ref: UUID | None = None
        self._device_id: str | None = None
        self._generation: int | None = None

    @property
    def connected(self) -> bool:
        return self._binding_ref is not None

    def connect(self, raw: bytes | bytearray | memoryview) -> TransportReply:
        if self.connected:
            return TransportReply("denied")
        try:
            frame = decode_frame(raw)
            _exact_fields(frame, _CONNECT_FIELDS)
            binding_ref = _uuid(frame["binding_ref"])
            if type(frame["device_id"]) is not str:
                raise FrameError("device_id")
            if type(frame["generation"]) is not int or not 1 <= frame["generation"] <= MAX_COUNTER:
                raise FrameError("generation")
            if type(frame["nonce"]) is not str or type(frame["signature"]) is not str:
                raise FrameError("proof")
            identity = self._identity_for(binding_ref)
            if identity is None:
                return TransportReply("denied")
            proof = identity.authenticate_stream(
                frame["device_id"], frame["generation"], frame["nonce"], frame["signature"]
            )
            if not isinstance(proof, DeviceIdentity):
                return TransportReply(str(proof))
            state = self._reports.connect(binding_ref, proof.device_id, frame["generation"])
            if state not in ("connected", "reconnected"):
                return TransportReply(state)
            self._identity = identity
            self._proof = proof
            self._binding_ref = binding_ref
            self._device_id = proof.device_id
            self._generation = frame["generation"]
            return TransportReply(state, generation=self._generation)
        except (FrameError, TypeError, ValueError):
            return TransportReply("invalid")

    def receive(self, raw: bytes | bytearray | memoryview) -> TransportReply:
        if not self.connected:
            return TransportReply("not_connected")
        if not self._identity.active(self._proof):
            return TransportReply("denied")
        try:
            frame = decode_frame(raw)
            kind = frame.get("kind")
            if kind not in ("heartbeat", "report") or type(frame.get("generation")) is not int:
                raise FrameError("stream")
            expected = _HEARTBEAT_FIELDS if kind == "heartbeat" else _REPORT_FIELDS
            _exact_fields(frame, expected)
            if frame["device_id"] != self._device_id or frame["generation"] != self._generation:
                return TransportReply("denied")
            if type(frame["seq"]) is not int or not 1 <= frame["seq"] <= MAX_COUNTER:
                raise FrameError("seq")
            if kind == "heartbeat":
                state = self._reports.heartbeat(
                    self._binding_ref, self._device_id, self._generation, frame["seq"]
                )
            else:
                state = self._reports.report(
                    self._binding_ref, self._device_id, self._generation,
                    frame["seq"], _metrics(frame["metrics"])
                )
            return TransportReply(state, generation=self._generation)
        except (FrameError, TypeError, ValueError):
            return TransportReply("invalid")

    def snapshot(self) -> DeviceSnapshot | None:
        if not self.connected or not self._identity.active(self._proof):
            return None
        snapshot = self._reports.snapshot(self._binding_ref)
        return snapshot if snapshot and snapshot.generation == self._generation else None

    def close(self) -> None:
        if self.connected:
            self._reports.disconnect(self._binding_ref, self._device_id, self._generation)
        self._identity = None
        self._proof = None
        self._binding_ref = None
        self._device_id = None
        self._generation = None

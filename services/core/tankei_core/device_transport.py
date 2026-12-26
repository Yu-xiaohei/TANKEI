"""A-11 strict device transport contract, kept independent from the network.

The adapter validates JSON frames and connects the identity, binding, safety
and report layers. It intentionally has no FastAPI/WebSocket dependency yet;
the future WSS handler can pass decoded frames through this boundary.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable
from uuid import UUID

from .device_identity import DeviceIdentity, DeviceIdentityRegistry
from .device_report import DeviceReportStore, DeviceSnapshot


MAX_FRAME_BYTES = 8192
_CONNECT_FIELDS = {"binding_ref", "device_id", "generation", "nonce", "signature"}
_HEARTBEAT_FIELDS = {"kind", "device_id", "generation", "seq"}
_REPORT_FIELDS = _HEARTBEAT_FIELDS | {"metrics"}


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
        if key in result:
            raise FrameError("duplicate field")
        result[key] = value
    return result


def decode_frame(raw: bytes | bytearray | memoryview) -> dict[str, Any]:
    if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) > MAX_FRAME_BYTES:
        raise FrameError("frame size")
    try:
        value = json.loads(bytes(raw), object_pairs_hook=_reject_duplicates)
    except (UnicodeDecodeError, json.JSONDecodeError, FrameError):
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
    if result.int == 0:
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
        if isinstance(sampled_at, str):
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
        identity: DeviceIdentityRegistry,
        reports: DeviceReportStore,
        is_bound: Callable[[UUID], bool],
    ):
        self._identity = identity
        self._reports = reports
        self._is_bound = is_bound
        self._binding_ref: UUID | None = None
        self._device_id: str | None = None
        self._generation: int | None = None

    @property
    def connected(self) -> bool:
        return self._binding_ref is not None

    def connect(self, raw: bytes | bytearray | memoryview) -> TransportReply:
        try:
            frame = decode_frame(raw)
            _exact_fields(frame, _CONNECT_FIELDS)
            binding_ref = _uuid(frame["binding_ref"])
            if type(frame["device_id"]) is not str:
                raise FrameError("device_id")
            if type(frame["generation"]) is not int or frame["generation"] < 1:
                raise FrameError("generation")
            if type(frame["nonce"]) is not str or type(frame["signature"]) is not str:
                raise FrameError("proof")
            if self._is_bound(binding_ref) is not True:
                return TransportReply("denied")
            proof = self._identity.authenticate(
                frame["device_id"], frame["generation"], frame["nonce"], frame["signature"]
            )
            if not isinstance(proof, DeviceIdentity):
                return TransportReply(str(proof))
            state = self._reports.connect(binding_ref, proof.device_id, frame["generation"])
            if state not in ("connected", "reconnected", "duplicate"):
                return TransportReply(state)
            self._binding_ref = binding_ref
            self._device_id = proof.device_id
            self._generation = frame["generation"]
            return TransportReply(state, generation=self._generation)
        except (FrameError, TypeError, ValueError):
            return TransportReply("invalid")

    def receive(self, raw: bytes | bytearray | memoryview) -> TransportReply:
        if not self.connected:
            return TransportReply("not_connected")
        try:
            frame = decode_frame(raw)
            kind = frame.get("kind")
            expected = _HEARTBEAT_FIELDS if kind == "heartbeat" else _REPORT_FIELDS
            _exact_fields(frame, expected)
            if frame["device_id"] != self._device_id or frame["generation"] != self._generation:
                return TransportReply("denied")
            if type(frame["seq"]) is not int or frame["seq"] < 1:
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
        if not self.connected:
            return None
        return self._reports.snapshot(self._binding_ref)

    def close(self) -> None:
        self._binding_ref = None
        self._device_id = None
        self._generation = None

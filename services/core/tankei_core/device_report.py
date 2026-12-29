"""A-11 isolated device heartbeats and read-only report rehearsal."""

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Any
from uuid import UUID


_DEVICE_ID = re.compile(r"device-[a-z0-9]{1,32}\Z")
_METRIC_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")
MAX_COUNTER = 2**53 - 1


@dataclass(frozen=True)
class Metric:
    value: Any
    sampled_at: datetime | None


@dataclass(frozen=True)
class DeviceSnapshot:
    device_id: str
    generation: int
    seq: int
    link: str
    received_at: datetime | None
    metrics: dict[str, Metric]


@dataclass
class _Connection:
    device_id: str
    generation: int
    seq: int = 0
    received_at: datetime | None = None
    metrics: dict[str, Metric] | None = None
    disconnected: bool = False
    last_received_at: datetime | None = None
    sampled: dict[str, datetime] = field(default_factory=dict)


class DeviceReportStore:
    """A process-local report ledger for simulated devices.

    The store deliberately has no network, database, or device SDK dependency.
    A binding marker is the only accepted identity, and every packet must carry
    the current device id, connection generation, and strictly increasing seq.
    """

    def __init__(self, *, is_bound: Callable[[UUID], bool], now: Callable[[], datetime],
                 heartbeat_timeout: timedelta = timedelta(seconds=60),
                 can_report: Callable[[UUID], bool] | None = None,
                 stream_guard: Callable[[UUID, str, int, bool], bool] | None = None,
                 allowed_metric: Callable[[str, Any], bool] | None = None):
        self._is_bound = is_bound
        self._now = now
        self._heartbeat_timeout = heartbeat_timeout
        self._can_report = can_report
        self._stream_guard = stream_guard
        self._allowed_metric = allowed_metric
        self._lock = Lock()
        self._connections: dict[UUID, _Connection] = {}
        self._revoked: set[UUID] = set()
        self._frozen = False

    @staticmethod
    def _valid_binding(binding_ref: UUID) -> bool:
        return type(binding_ref) is UUID and binding_ref.int != 0

    @staticmethod
    def _valid_device(device_id: str) -> bool:
        return type(device_id) is str and _DEVICE_ID.fullmatch(device_id) is not None

    @staticmethod
    def _valid_generation(generation: int) -> bool:
        return type(generation) is int and 1 <= generation <= MAX_COUNTER

    @staticmethod
    def _valid_seq(seq: int) -> bool:
        return type(seq) is int and 1 <= seq <= MAX_COUNTER

    def _time(self) -> datetime | None:
        try:
            value = self._now()
        except Exception:
            return None
        return value if type(value) is datetime and value.tzinfo is UTC else None

    def _authorized(self, binding_ref: UUID) -> bool:
        if not self._valid_binding(binding_ref) or self._frozen or binding_ref in self._revoked:
            return False
        if self._can_report is not None:
            try:
                if self._can_report(binding_ref) is not True:
                    return False
            except Exception:
                return False
        try:
            return self._is_bound(binding_ref) is True
        except Exception:
            return False

    def _current(self, ref, device, generation, opening=False):
        if self._stream_guard is None:
            return True
        try:
            return self._stream_guard(ref, device, generation, opening) is True
        except Exception:
            return False

    @staticmethod
    def _valid_metric_value(value: Any) -> bool:
        if value is None or type(value) in (bool, int, str):
            return True
        if type(value) is float:
            return math.isfinite(value)
        return False

    @classmethod
    def _normalize_metrics(cls, metrics: Mapping[str, Mapping[str, Any]]) -> dict[str, Metric] | None:
        if not isinstance(metrics, Mapping):
            return None
        normalized: dict[str, Metric] = {}
        for name, item in metrics.items():
            if (type(name) is not str or _METRIC_NAME.fullmatch(name) is None
                    or not isinstance(item, Mapping) or set(item) != {"value", "sampled_at"}):
                return None
            value, sampled_at = item["value"], item["sampled_at"]
            if not cls._valid_metric_value(value):
                return None
            if sampled_at is not None and (
                    type(sampled_at) is not datetime or sampled_at.tzinfo is not UTC):
                return None
            normalized[name] = Metric(value, sampled_at)
        return normalized

    def connect(self, binding_ref: UUID, device_id: str, generation: int) -> str:
        """Accept a new connection generation for an already-bound device."""
        if (not self._authorized(binding_ref) or not self._valid_device(device_id)
                or not self._valid_generation(generation)):
            return "denied"
        with self._lock:
            if not self._authorized(binding_ref):
                return "denied"
            current = self._connections.get(binding_ref)
            if current is not None:
                if current.device_id != device_id:
                    return "denied"
                if generation < current.generation:
                    return "stale"
                if generation == current.generation:
                    return "duplicate"
            if not self._current(binding_ref, device_id, generation, opening=True):
                return "denied"
            self._connections[binding_ref] = _Connection(
                device_id, generation, metrics=current.metrics if current else {},
                last_received_at=current.last_received_at if current else None,
                sampled=current.sampled if current else {},
            )
            return "connected" if current is None else "reconnected"

    def disconnect(self, binding_ref: UUID, device_id: str, generation: int) -> None:
        """Retain the last sample, but never let an old close take down a newer stream."""
        if not self._valid_binding(binding_ref) or not self._valid_generation(generation):
            return
        with self._lock:
            current = self._connections.get(binding_ref)
            if current and current.device_id == device_id and current.generation == generation:
                current.disconnected = True

    def revoke(self, binding_ref: UUID) -> str:
        """Invalidate a binding and its current connection."""
        if not self._valid_binding(binding_ref):
            return "denied"
        with self._lock:
            self._revoked.add(binding_ref)
            self._connections.pop(binding_ref, None)
            return "revoked"

    def freeze(self) -> str:
        with self._lock:
            self._frozen = True
            self._connections.clear()
            return "frozen"

    def heartbeat(self, binding_ref: UUID, device_id: str, generation: int, seq: int) -> str:
        return self._accept(binding_ref, device_id, generation, seq, None)

    def report(self, binding_ref: UUID, device_id: str, generation: int, seq: int,
               metrics: Mapping[str, Mapping[str, Any]]) -> str:
        normalized = self._normalize_metrics(metrics)
        if normalized is None:
            return "invalid"
        if self._allowed_metric is not None and not all(
                self._allowed_metric(name, metric.value) for name, metric in normalized.items()):
            return "invalid"
        return self._accept(binding_ref, device_id, generation, seq, normalized)

    def _accept(self, binding_ref: UUID, device_id: str, generation: int, seq: int,
                metrics: dict[str, Metric] | None) -> str:
        if (not self._authorized(binding_ref) or not self._valid_device(device_id)
                or not self._valid_generation(generation) or not self._valid_seq(seq)):
            return "denied"
        with self._lock:
            if not self._authorized(binding_ref):
                return "denied"
            current = self._connections.get(binding_ref)
            if current is None or current.device_id != device_id:
                return "denied"
            if generation != current.generation or current.disconnected:
                return "stale"
            if not self._current(binding_ref, device_id, generation):
                return "denied"
            if seq <= current.seq:
                return "duplicate" if seq == current.seq else "stale"
            received_at = self._time()
            if received_at is None or (current.last_received_at and received_at < current.last_received_at):
                return "unavailable"
            if metrics is not None:
                for name, metric in metrics.items():
                    previous = current.sampled.get(name)
                    if metric.sampled_at is not None and (metric.sampled_at > received_at or
                            (previous and metric.sampled_at < previous)):
                        return "invalid"
                current.sampled.update((name, m.sampled_at) for name, m in metrics.items()
                                       if m.sampled_at is not None)
            current.seq = seq
            current.received_at = current.last_received_at = received_at
            if metrics is not None:
                current.metrics = metrics
            return "accepted"

    def snapshot(self, binding_ref: UUID) -> DeviceSnapshot | None:
        with self._lock:
            if not self._authorized(binding_ref):
                return None
            current = self._connections.get(binding_ref)
            if current is None or not self._current(binding_ref, current.device_id, current.generation):
                return None
            now = self._time()
            if now is None:
                return None
            if current.disconnected:
                link = "disconnected"
            elif current.received_at is None:
                link = "connecting"
            elif now < current.received_at or now - current.received_at > self._heartbeat_timeout:
                link = "stale"
            else:
                link = "online"
            return DeviceSnapshot(
                current.device_id, current.generation, current.seq, link,
                current.received_at, dict(current.metrics or {}),
            )

"""A-11 isolated device heartbeats and read-only report rehearsal."""

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Any
from uuid import UUID


_DEVICE_ID = re.compile(r"device-[a-z0-9]{1,32}\Z")
_METRIC_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}\Z")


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


class DeviceReportStore:
    """A process-local report ledger for simulated devices.

    The store deliberately has no network, database, or device SDK dependency.
    A binding marker is the only accepted identity, and every packet must carry
    the current device id, connection generation, and strictly increasing seq.
    """

    def __init__(self, *, is_bound: Callable[[UUID], bool], now: Callable[[], datetime],
                 heartbeat_timeout: timedelta = timedelta(seconds=60),
                 can_report: Callable[[UUID], bool] | None = None):
        self._is_bound = is_bound
        self._now = now
        self._heartbeat_timeout = heartbeat_timeout
        self._can_report = can_report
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
        return type(generation) is int and generation >= 1

    @staticmethod
    def _valid_seq(seq: int) -> bool:
        return type(seq) is int and seq >= 1

    def _time(self) -> datetime | None:
        try:
            value = self._now()
        except Exception:
            return None
        return value if type(value) is datetime and value.tzinfo is UTC else None

    def _authorized(self, binding_ref: UUID) -> bool:
        if binding_ref in self._revoked or self._frozen or not self._valid_binding(binding_ref):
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
            self._connections[binding_ref] = _Connection(device_id, generation,
                                                         metrics=current.metrics if current else {})
            return "connected" if current is None else "reconnected"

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
            if generation < current.generation or generation != current.generation:
                return "stale"
            if seq <= current.seq:
                return "duplicate" if seq == current.seq else "stale"
            received_at = self._time()
            if received_at is None:
                return "unavailable"
            if metrics is not None:
                for metric in metrics.values():
                    if metric.sampled_at is not None and metric.sampled_at > received_at:
                        return "invalid"
            current.seq = seq
            current.received_at = received_at
            if metrics is not None:
                current.metrics = metrics
            return "accepted"

    def snapshot(self, binding_ref: UUID) -> DeviceSnapshot | None:
        with self._lock:
            if not self._authorized(binding_ref):
                return None
            current = self._connections.get(binding_ref)
            if current is None:
                return None
            now = self._time()
            if now is None:
                return None
            if current.received_at is None:
                link = "connecting"
            elif now - current.received_at > self._heartbeat_timeout:
                link = "stale"
            else:
                link = "online"
            return DeviceSnapshot(
                current.device_id, current.generation, current.seq, link,
                current.received_at, dict(current.metrics or {}),
            )

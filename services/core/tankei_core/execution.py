"""Single-owner execution through the local map fixture only."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from . import permissions, recovery
from .database import DatabaseError
from .permissions import Scope

_PLACES = {
    "sample-a": "样例地点 A",
    "sample-b": "样例地点 B",
}
_SOURCE = "local-fixture://map-samples/v1"


@dataclass(frozen=True)
class ExecutionOutcome:
    state: str
    tool_calls: int = 0
    phone_requests: int = 0
    result: dict | None = None


class LocalMapTool:
    def __init__(self):
        self.calls = 0

    def supports(self, target: str) -> bool:
        return isinstance(target, str) and target in _PLACES

    def lookup(self, target: str, *, at: datetime) -> dict:
        if not self.supports(target):
            raise ValueError("Unsupported local map sample")
        if not isinstance(at, datetime) or at.utcoffset() is None:
            raise ValueError("An aware observation time is required")
        self.calls += 1
        return {
            "tool": "local_map_sample",
            "place": _PLACES[target],
            "source": _SOURCE,
            "observed_at": at.astimezone(UTC).isoformat(),
            "tool_calls": 1,
            "phone_requests": 0,
        }


def execute(config, headers, scope: Scope, *, tools: LocalMapTool, clock):
    """Consume one matching approval, claim the task, and call the local tool once."""
    if not isinstance(scope, Scope) or not scope.valid():
        return ExecutionOutcome("denied")
    if scope.action != "read_test" or not tools.supports(scope.target):
        return ExecutionOutcome("unavailable")
    observed_at = clock()
    if not isinstance(observed_at, datetime) or observed_at.utcoffset() is None:
        return ExecutionOutcome("unavailable")
    observed_at = observed_at.astimezone(UTC)

    if permissions.consume(config, headers, scope) != "released":
        return ExecutionOutcome("denied")
    if not recovery.begin(config, headers, scope.task_id, scope.revision):
        return ExecutionOutcome("denied")

    try:
        result = tools.lookup(scope.target, at=observed_at)
    except Exception:
        try:
            recovery.uncertain(config, headers, scope.task_id, scope.revision)
        except DatabaseError:
            pass
        return ExecutionOutcome("unknown", tool_calls=1)

    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    try:
        saved = recovery.finish(config, headers, scope.task_id, scope.revision, encoded)
    except DatabaseError:
        saved = False
    if not saved:
        try:
            recovery.uncertain(config, headers, scope.task_id, scope.revision)
        except DatabaseError:
            pass
    return ExecutionOutcome(
        "completed" if saved else "unknown",
        tool_calls=1,
        result=result,
    )

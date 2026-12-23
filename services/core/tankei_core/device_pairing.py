"""A-11 in-memory application records. No credentials, bindings or device control."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Lock
from typing import NamedTuple
from uuid import UUID


class PairRequest(NamedTuple):
    target: str
    expires_at: datetime
    state: str


class LocalPairingRequests:
    """One isolated run. Host callbacks must be local and never reenter the ledger."""

    def __init__(self, *, is_owner: Callable[[object], bool], now: Callable[[], datetime]):
        self._is_owner = is_owner
        self._now = now
        self._lock = Lock()
        self._requests: dict[UUID, PairRequest] = {}
        self._frozen = False

    def _authorized(self, session):
        try:
            return session is not None and self._is_owner(session) is True
        except Exception:
            return False

    def _time(self):
        try:
            current = self._now()
        except Exception:
            return None
        return current if type(current) is datetime and current.tzinfo is UTC else None

    def request(self, pair_ref: UUID, target: str, expires_at: datetime) -> str:
        """The reference is a correlation ID, never proof of owner identity."""
        if (type(pair_ref) is not UUID or not pair_ref.int or type(target) is not str
                or not re.fullmatch(r"sample-[a-z0-9]{1,32}", target)
                or type(expires_at) is not datetime or expires_at.tzinfo is not UTC):
            return "denied"
        with self._lock:
            now = self._time()
            if self._frozen or pair_ref in self._requests or now is None or now >= expires_at:
                return "denied"
            self._requests[pair_ref] = PairRequest(target, expires_at, "pending")
            return "pending"

    def _current(self, pair_ref, session, *, revoking=False):
        """Check the independent host session and the deadline inside the same lock."""
        if type(pair_ref) is not UUID or not self._authorized(session):
            return None
        row = self._requests.get(pair_ref)
        if row and row.state == "pending":
            now = self._time()
            if now is None:
                # A clock outage must not block an authenticated withdrawal.
                return row if revoking else None
            if now >= row.expires_at:
                row = row._replace(state="expired")
                self._requests[pair_ref] = row
        return row

    def lookup(self, pair_ref: UUID, *, session: object) -> PairRequest | None:
        """Reconcile an uncertain response by its original reference, without replay."""
        with self._lock:
            return self._current(pair_ref, session)

    def decide(self, pair_ref: UUID, target: str, choice: str, *, session: object) -> str:
        """A recorded confirmation is not a binding or an execution grant."""
        decisions = {"confirm": "confirmed", "reject": "rejected", "cancel": "cancelled"}
        if type(choice) is not str or choice not in decisions or type(target) is not str:
            return "denied"
        with self._lock:
            row = self._current(pair_ref, session)
            if self._frozen or not row or row.state != "pending" or row.target != target:
                return "denied"
            self._requests[pair_ref] = row._replace(state=decisions[choice])
            return decisions[choice]

    def revoke(self, pair_ref: UUID, *, session: object) -> str:
        with self._lock:
            row = self._current(pair_ref, session, revoking=True)
            if not row or row.state not in ("pending", "confirmed"):
                return "denied"
            self._requests[pair_ref] = row._replace(state="revoked")
            return "revoked"

    def freeze(self, *, session: object) -> str:
        """Permanently close this local run, retaining terminal outcomes for review."""
        with self._lock:
            if not self._authorized(session):
                return "denied"
            self._requests = {
                ref: row._replace(state="frozen") if row.state in ("pending", "confirmed") else row
                for ref, row in self._requests.items()
            }
            self._frozen = True
            return "frozen"

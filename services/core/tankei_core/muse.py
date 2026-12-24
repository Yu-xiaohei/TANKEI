"""Paired result retrieval for Muse hosts. This Alpha only calls loopback Core."""

import hashlib
import json
import re
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException
from threading import Lock
from typing import Protocol
from urllib.parse import urlencode
from uuid import UUID

from .config import HOST
from .receipt import MAX_BYTES


class ConnectorError(RuntimeError):
    """A safe error category, never the remote body or a credential."""


def _key(*parts):
    for value in parts:
        if not isinstance(value, str) or not value.strip() or "\0" in value or len(value.encode()) > 512:
            raise ValueError("invalid reference")
    encoded = json.dumps(parts, separators=(",", ":")).encode()
    return "muse-v1-" + hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class Origin:
    """Only trusted host metadata belongs here, never model-supplied arguments."""

    source: str = field(repr=False)
    chat: str = field(repr=False)
    thread_ref: str = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "thread_ref", _key("thread", self.source, self.chat))

    def request_id(self, message_id):
        return _key("message", self.thread_ref, message_id)


@dataclass(frozen=True)
class Receipt:
    origin: Origin
    task_id: str
    revision: int
    event_id: str


@dataclass(frozen=True)
class Delivery:
    receipt: Receipt
    result: str = field(repr=False)


class BoundChat(Protocol):
    origin: Origin


class Conversation(BoundChat, Protocol):
    def accept_once(self, delivery: Delivery) -> Receipt | None:
        """Atomically check origin and accept by event ID, returning the saved receipt."""
        ...


class ReceiptStore(BoundChat, Protocol):
    def saved_receipt(self, event_id: str) -> Receipt | None:
        """Look up an independently persisted receipt in this chat without delivering."""
        ...


def _id(value):
    if isinstance(value, str):
        try:
            if str(UUID(value)) == value:
                return value
        except ValueError:
            pass
    raise ConnectorError("invalid")


@dataclass(frozen=True)
class MuseConnector:
    port: int
    token: str = field(repr=False)
    origin: Origin
    _lock: Lock = field(default_factory=Lock, init=False, compare=False, repr=False)

    def __post_init__(self):
        if (type(self.port) is not int or not 1 <= self.port <= 65535
                or not isinstance(self.origin, Origin) or not isinstance(self.token, str)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", self.token)):
            raise ValueError("invalid pairing")

    def _check(self, chat):
        if getattr(chat, "origin", None) != self.origin:
            raise ConnectorError("origin")

    def _request(self, method, path, body=None):
        client = HTTPConnection(HOST, self.port, timeout=10)
        try:
            headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
            client.request(method, path, body=body, headers=headers)
            response = client.getresponse()
            if response.status != 200 and not (response.status == 201 and path == "/v1/tasks"):
                raise ConnectorError({400: "invalid", 403: "denied", 409: "conflict"}.get(
                    response.status, "unavailable"))
            # Ten results per page, including JSON escaping and metadata.
            raw = response.read(64 * MAX_BYTES + 1)
            if len(raw) > 64 * MAX_BYTES:
                raise ConnectorError("invalid")
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ConnectorError("invalid")
            return data
        except (OSError, HTTPException, ValueError, RecursionError):
            raise ConnectorError("unavailable") from None
        finally:
            client.close()

    def submit(self, chat: BoundChat, message_id: str, goal: str) -> str:
        self._check(chat)
        if not isinstance(goal, str) or not goal.strip() or "\0" in goal or len(goal) > MAX_BYTES:
            raise ConnectorError("invalid")
        try:
            body = json.dumps({"request_id": self.origin.request_id(message_id),
                               "thread_ref": self.origin.thread_ref, "goal": goal},
                              ensure_ascii=False, separators=(",", ":")).encode()
        except ValueError:
            raise ConnectorError("invalid") from None
        if len(body) > MAX_BYTES:
            raise ConnectorError("invalid")
        data = self._request("POST", "/v1/tasks", body)
        if type(data.get("revision")) is not int or data["revision"] != 1:
            raise ConnectorError("invalid")
        return _id(data.get("task_id"))

    def _pending(self, task_id):
        params = {"thread_ref": self.origin.thread_ref, "limit": 10}
        seen = set()
        while True:
            page = self._request("GET", "/v1/inbox?" + urlencode(params))
            items = page.get("items")
            if not isinstance(items, list) or len(items) > params["limit"] or "next" not in page:
                raise ConnectorError("invalid")
            for item in items:
                if not isinstance(item, dict) or item.get("thread_ref") != self.origin.thread_ref:
                    raise ConnectorError("origin")
                if _id(item.get("task_id")) == task_id:
                    return item
            if page["next"] is None:
                return None
            cursor = _id(page["next"])
            if not items or cursor != items[-1].get("event_id") or cursor in seen:
                raise ConnectorError("invalid")
            seen.add(cursor)
            params["after"] = cursor

    def _delivery(self, chat: BoundChat, task_id: str) -> Delivery | None:
        self._check(chat)
        task = self._request("GET", "/v1/tasks/" + _id(task_id))
        if task.get("task_id") != task_id or task.get("thread_ref") != self.origin.thread_ref:
            raise ConnectorError("origin")
        if task.get("state") != "completed":
            return None
        item = self._pending(task_id)
        if item is None:
            return None
        revision, result = item.get("revision"), item.get("result")
        if (type(revision) is not int or revision < 1 or type(task.get("revision")) is not int
                or revision != task["revision"] or not isinstance(result, str)
                or not result.strip() or task.get("result") != result):
            raise ConnectorError("invalid")
        receipt = Receipt(self.origin, task_id, revision, _id(item.get("event_id")))
        self._check(chat)
        return Delivery(receipt, result)

    def prepare(self, chat: BoundChat, task_id: str) -> Delivery | None:
        """Read a pending result. Its expected receipt is not proof of delivery."""
        with self._lock:
            return self._delivery(chat, task_id)

    def _ack(self, chat: BoundChat, receipt: Receipt, saved: Receipt | None) -> Receipt:
        if not isinstance(saved, Receipt) or type(saved.revision) is not int or saved != receipt:
            raise ConnectorError("unconfirmed")
        self._check(chat)
        ack = self._request("POST", f"/v1/inbox/{receipt.event_id}/ack")
        if ack.get("received") is not True:
            raise ConnectorError("unconfirmed")
        return receipt

    def confirm_saved(self, chat: ReceiptStore, task_id: str) -> Receipt | None:
        """Recheck the current event; never send the result again or accept a caller's receipt."""
        with self._lock:
            delivery = self._delivery(chat, task_id)
            if delivery is None:
                return None
            try:
                saved = chat.saved_receipt(delivery.receipt.event_id)
            except Exception:
                raise ConnectorError("unconfirmed") from None
            return self._ack(chat, delivery.receipt, saved)

    def collect(self, chat: Conversation, task_id: str) -> Receipt | None:
        """Return None when there is no pending result; never dispatch an action."""
        with self._lock:
            delivery = self._delivery(chat, task_id)
            if delivery is None:
                return None
            try:
                saved = chat.accept_once(delivery)
            except Exception:
                raise ConnectorError("unconfirmed") from None
            return self._ack(chat, delivery.receipt, saved)

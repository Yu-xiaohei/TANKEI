"""Internal test-ledger API. Limits are provisioned separately from requests."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

from psycopg import sql

from .database import transaction

BEIJING = timezone(timedelta(hours=8))


def _micro(value, *, positive=False):
    if type(value) is not int or not int(positive) <= value < 2**63:
        raise ValueError("Invalid integer amount or unit count")
    return value


def billing_month(when):
    if when.utcoffset() is None:
        raise ValueError("A timezone is required")
    return when.astimezone(BEIJING).date().replace(day=1)


@dataclass(frozen=True)
class Quote:
    channel: str
    model: str
    price_version: str
    price_micro: int
    max_units: int

    def __post_init__(self):
        for field in (self.channel, self.model, self.price_version):
            if not isinstance(field, str) or not field.strip() or "\0" in field:
                raise ValueError("Missing pricing source")
        _micro(self.price_micro, positive=True)
        _micro(self.max_units, positive=True)
        _micro(self.upper_micro, positive=True)

    @property
    def upper_micro(self):
        return self.price_micro * self.max_units


@dataclass(frozen=True)
class Request:
    task_id: UUID
    revision: int
    call_id: UUID
    quote: Quote

    def __post_init__(self):
        if not isinstance(self.task_id, UUID) or not isinstance(self.call_id, UUID):
            raise ValueError("Expected task and call identifiers")
        if type(self.revision) is not int or not 1 <= self.revision < 2**31:
            raise ValueError("Invalid task revision")
        if not isinstance(self.quote, Quote):
            raise ValueError("A bounded quote is required")


@dataclass(frozen=True)
class Balance:
    limit_micro: int
    spent_micro: int
    held_micro: int

    @property
    def available_micro(self):
        return self.limit_micro - self.spent_micro - self.held_micro

    def covers(self, upper):
        return _micro(upper, positive=True) <= self.available_micro


def configure_month(config, when, limit_micro):
    with transaction(config) as conn:
        conn.execute("INSERT INTO tankei.budget_months (month, limit_micro) VALUES (%s, %s)",
                     (billing_month(when), _micro(limit_micro)))


def configure_task(config, task_id, limit_micro):
    with transaction(config) as conn:
        conn.execute("INSERT INTO tankei.task_budgets (task_id, limit_micro) VALUES (%s, %s)",
                     (task_id, _micro(limit_micro)))


def _balance(conn, limit, field, key):
    # Read in a fresh statement after the cap row has been locked.
    spent, held = conn.execute(sql.SQL("""
        SELECT coalesce(sum(actual_micro), 0),
               coalesce(sum(upper_micro) FILTER (WHERE actual_micro IS NULL), 0)
        FROM tankei.budget_calls WHERE {} = %s
    """).format(sql.Identifier(field)), (key,)).fetchone()
    return Balance(limit, int(spent), int(held))


def balance(config, when):
    month = billing_month(when)
    with transaction(config) as conn:
        row = conn.execute("SELECT limit_micro FROM tankei.budget_months WHERE month=%s",
                           (month,)).fetchone()
        return _balance(conn, row[0], "month", month) if row else None


def _lock_limits(conn, task_id, month):
    # Reservations and settlements always acquire these two locks in the same order.
    task = conn.execute("""
        SELECT limit_micro, paused FROM tankei.task_budgets WHERE task_id=%s FOR UPDATE
    """, (task_id,)).fetchone()
    period = conn.execute("""
        SELECT limit_micro, paused FROM tankei.budget_months WHERE month=%s FOR UPDATE
    """, (month,)).fetchone()
    return task, period


def reserve(config, item: Request, *, at=None):
    month = billing_month(at if at is not None else datetime.now(UTC))
    quote = item.quote
    signature = (item.task_id, item.revision, quote.channel, quote.model,
                 quote.price_version, quote.price_micro, quote.max_units)
    with transaction(config) as conn:
        live = conn.execute("""
            SELECT revision, state, reconcile FROM tankei.tasks WHERE task_id=%s FOR SHARE
        """, (item.task_id,)).fetchone()
        if not live or live[0] != item.revision or live[1] not in ("accepted", "running") or live[2]:
            return "denied"
        task, period = _lock_limits(conn, item.task_id, month)
        saved = conn.execute("""
            SELECT task_id, revision, channel, model, price_version, price_micro, max_units,
                   actual_micro, disputed_micro FROM tankei.budget_calls WHERE call_id=%s
        """, (item.call_id,)).fetchone()
        if saved:
            if saved[:7] != signature or saved[8] is not None:
                return "conflict"
            return "pending" if saved[7] is None else "settled"
        if not task or not period or task[1] or period[1]:
            return "denied"
        if not (_balance(conn, task[0], "task_id", item.task_id).covers(quote.upper_micro)
                and _balance(conn, period[0], "month", month).covers(quote.upper_micro)):
            return "insufficient"
        inserted = conn.execute("""
            INSERT INTO tankei.budget_calls
                (call_id, month, task_id, revision, channel, model, price_version, price_micro, max_units)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (call_id) DO NOTHING RETURNING call_id
        """, (item.call_id, month, *signature)).fetchone()
        return "reserved" if inserted else "conflict"


def reconcile(upper, previous, actual):
    if _micro(actual) > upper or previous is not None and previous != actual:
        return "conflict"
    return "settled" if previous is None else "duplicate"


def settle(config, call_id, actual_micro):
    # Late bills use the original period, even when the task has since stopped.
    _micro(actual_micro)
    with transaction(config) as conn:
        keys = conn.execute("""
            SELECT task_id, month FROM tankei.budget_calls WHERE call_id=%s
        """, (call_id,)).fetchone()
        if not keys:
            return "unknown"
        task_id, month = keys
        _lock_limits(conn, task_id, month)
        upper, previous, dispute = conn.execute("""
            SELECT upper_micro, actual_micro, disputed_micro FROM tankei.budget_calls
            WHERE call_id=%s FOR UPDATE
        """, (call_id,)).fetchone()
        if dispute is not None:
            return "conflict"
        outcome = reconcile(upper, previous, actual_micro)
        if outcome == "settled":
            conn.execute("UPDATE tankei.budget_calls SET actual_micro=%s WHERE call_id=%s",
                         (actual_micro, call_id))
        elif outcome == "conflict":
            conn.execute("UPDATE tankei.budget_calls SET disputed_micro=%s WHERE call_id=%s",
                         (actual_micro, call_id))
            conn.execute("UPDATE tankei.task_budgets SET paused=true WHERE task_id=%s", (task_id,))
            conn.execute("UPDATE tankei.budget_months SET paused=true WHERE month=%s", (month,))
        return outcome


def dispatch(config, item: Request | None, charge, *, at=None):
    """Only a newly committed reservation may enter the local billing callback."""
    if item is None:
        return "idle"
    state = reserve(config, item, at=at)
    if state != "reserved":
        return state
    try:
        actual = charge(item)
    except TimeoutError:
        return "pending"
    return "pending" if actual is None else settle(config, item.call_id, actual)


def poll(config, take_due, charge, *, clock):
    """Resolve due work and its billing period using a single clock reading."""
    now = clock()
    return dispatch(config, take_due(now), charge, at=now)

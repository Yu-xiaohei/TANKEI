"""A-07: local budget checks; no provider credentials or real charges."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

from tankei_core.config import Config
from tankei_core.database import DatabaseError, transaction
from test_core_http import call, pair, sandbox
from test_core_postgres import serving


def submit(db, port, source):
    status, result = call(port, pair(db, source=source), {
        "request_id": str(uuid4()), "thread_ref": "thread-1", "goal": "预算隔离测试",
    })
    if status != 201 or result["revision"] != 1:
        raise AssertionError("Expected a new local task")
    return result["task_id"]


def parallel(*attempts):
    barrier = Barrier(len(attempts))

    def run(attempt):
        barrier.wait(timeout=10)
        return attempt()

    with ThreadPoolExecutor(max_workers=len(attempts)) as pool:
        return list(pool.map(run, attempts))


def request(task_id, upper):
    from tankei_core.budget import Quote, Request

    return Request(UUID(task_id), 1, uuid4(), Quote("local", "sample", "v1", 1, upper))


EVENING = datetime(2031, 12, 31, 13, 55, tzinfo=UTC)  # 21:55 Beijing


def h01_budget(config, task_ids):
    """Two freshly accepted tasks in an empty test ledger. paid_calls counts simulations only."""
    return _race(config, task_ids, 2_000_000)


def _race(config, task_ids, amount):
    from tankei_core import budget

    first, second = task_ids
    attempts = [request(key, amount) for key in (first, second)]
    budget.configure_month(config, EVENING, 100_000_000)
    for attempt in attempts:
        budget.configure_task(config, attempt.task_id, 100_000_000)
    seed = request(first, 98_000_000)
    if (budget.reserve(config, seed, at=EVENING) != "reserved"
            or budget.settle(config, seed.call_id, seed.quote.upper_micro) != "settled"):
        raise AssertionError("Missing prior monthly spend")

    simulated = []

    def lost(item):
        simulated.append(item.call_id)
        raise TimeoutError

    def send(item):
        return budget.dispatch(config, item, lost, at=EVENING)

    results = parallel(lambda: send(attempts[0]), lambda: send(attempts[1]))
    if sorted(results) != ["insufficient", "pending"] or len(simulated) != 1:
        raise AssertionError("Expected a single simulated call and an insufficient balance")
    winner = attempts[results.index("pending")]
    if simulated != [winner.call_id]:
        raise AssertionError("The billed call did not match the reservation")
    before = budget.balance(config, EVENING)
    prior_calls = len(simulated)
    retry = send(winner)
    after = budget.balance(config, EVENING)
    with transaction(config) as conn:
        held = dict(conn.execute("""
            SELECT call_id, upper_micro FROM tankei.budget_calls
            WHERE call_id IN (%s, %s) AND actual_micro IS NULL
        """, tuple(item.call_id for item in attempts)).fetchall())
    return {
        "month": budget.billing_month(EVENING).strftime("%Y-%m"),
        "limit_micro": after.limit_micro, "spent_micro": after.spent_micro,
        "held_micro": after.held_micro, "available_micro": after.available_micro,
        "attempt_micro": winner.quote.upper_micro, "paid_calls": len(simulated),
        "rows": [{"label": label, "state": status, "held_micro": held.get(item.call_id, 0)}
                 for label, status, item in zip(("甲", "乙"), results, attempts, strict=True)],
        "retry": {"state": retry, "added_held_micro": after.held_micro - before.held_micro,
                  "added_paid_calls": len(simulated) - prior_calls},
    }


class BudgetUnitTest(unittest.TestCase):
    def test_exact_last_micro_and_task_ceiling(self):
        from tankei_core.budget import Balance

        remaining = Balance(100, 98, 1)
        self.assertTrue(remaining.covers(1))
        self.assertFalse(remaining.covers(2))
        self.assertFalse(Balance(99, 98, 1).covers(1))

    def test_price_and_upper_bound_must_be_known(self):
        from tankei_core.budget import Quote

        self.assertEqual(Quote("local", "sample", "v1", 50, 3).upper_micro, 150)
        for value in (None, False, 0, -1, 0.1, "1", 2**63):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Quote("local", "sample", "v1", value, 2)
            with self.subTest(value=value), self.assertRaises(ValueError):
                Quote("local", "sample", "v1", 2, value)
        for field in ("channel", "model", "price_version"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                Quote(**({"channel": "local", "model": "sample", "price_version": "v1",
                          "price_micro": 1, "max_units": 2} | {field: ""}))
        with self.assertRaises(ValueError):
            Quote("local", "sample", "v1", 2**62, 2)

    def test_beijing_month(self):
        from tankei_core.budget import billing_month

        self.assertEqual(billing_month(datetime(2026, 12, 31, 15, 59, tzinfo=UTC)), date(2026, 12, 1))
        self.assertEqual(billing_month(datetime(2026, 12, 31, 16, tzinfo=UTC)), date(2027, 1, 1))
        with self.assertRaises(ValueError):
            billing_month(datetime(2026, 12, 31, 16))

    def test_receipt_is_anchored_to_call_not_current_month(self):
        from tankei_core.budget import reconcile

        self.assertEqual(reconcile(70, None, 70), "settled")
        self.assertEqual(reconcile(70, None, 0), "settled")
        self.assertEqual(reconcile(70, 0, 0), "duplicate")
        self.assertEqual(reconcile(70, 50, 50), "duplicate")
        self.assertEqual(reconcile(70, 50, 40), "conflict")
        self.assertEqual(reconcile(70, None, 71), "conflict")
        for invalid in (False, None, -1, 0.1, "1", 2**63):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                reconcile(70, None, invalid)

    def test_no_due_item_never_reaches_the_charge_callback(self):
        from tankei_core import budget

        observed = []
        self.assertEqual(budget.poll(None, observed.append, self.fail, clock=lambda: EVENING), "idle")
        self.assertEqual(observed, [EVENING])


class BudgetDatabaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, cls.migration = cls.enterClassContext(sandbox())
        cls.config = Config.read(app, migration=False)
        cls.port, _ = cls.enterClassContext(serving(app))

    def test_budget_schema_and_grants(self):
        rows = self.db.execute("""
            SELECT relname, has_table_privilege('tankei_app', oid, 'SELECT'),
                   has_table_privilege('tankei_app', oid, 'DELETE,TRUNCATE')
            FROM pg_class WHERE relnamespace = 'tankei'::regnamespace
                AND relname IN ('budget_months', 'task_budgets', 'budget_calls')
            ORDER BY relname
        """).fetchall()
        self.assertEqual(rows, [(name, True, False)
                                for name in ('budget_calls', 'budget_months', 'task_budgets')])
        for table in ('budget_months', 'task_budgets'):
            self.assertFalse(self.db.execute("""
                SELECT has_column_privilege('tankei_app', %s, 'limit_micro', 'UPDATE')
            """, (f"tankei.{table}",)).fetchone()[0])

    def prepare(self, month, upper=70):
        from tankei_core import budget

        when = datetime(2030, month, 1, tzinfo=UTC)
        item = request(submit(self.db, self.port, "local-a"), upper)
        budget.configure_month(self.config, when, 100)
        budget.configure_task(self.config, item.task_id, upper)
        return when, item

    def test_paused_or_stale_task_and_missing_limits(self):
        from tankei_core import budget

        when = datetime(2028, 1, 1, tzinfo=UTC)
        item = request(submit(self.db, self.port, "local-a"), 10)
        self.assertEqual(budget.reserve(self.config, item, at=when), "denied")
        budget.configure_month(self.config, when, 100)
        self.assertEqual(budget.reserve(self.config, item, at=when), "denied")
        budget.configure_task(self.config, item.task_id, 10)
        with self.assertRaises(DatabaseError):
            budget.configure_month(self.config, when, 200)
        with self.assertRaises(DatabaseError):
            budget.configure_task(self.config, item.task_id, 30)
        self.assertEqual(budget.reserve(self.config, replace(item, revision=2), at=when), "denied")
        for state in ("unknown", "completed", "stopped"):
            self.db.execute("UPDATE tankei.tasks SET state=%s WHERE task_id=%s", (state, item.task_id))
            self.assertEqual(budget.dispatch(self.config, item, self.fail, at=when), "denied")
        self.assertEqual(budget.balance(self.config, when), budget.Balance(100, 0, 0))

    def test_concurrent_idempotency_and_collision(self):
        from tankei_core import budget

        when, item = self.prepare(1)
        calls = []

        def send():
            return budget.dispatch(self.config, item, lambda req: calls.append(req.call_id), at=when)

        self.assertEqual(parallel(send, send), ["pending", "pending"])
        self.assertEqual(calls, [item.call_id])
        changed = replace(item, quote=replace(item.quote, model="other"))
        self.assertEqual(budget.dispatch(self.config, changed, self.fail, at=when), "conflict")
        self.assertEqual(budget.balance(self.config, when), budget.Balance(100, 0, 70))

        def bill():
            return budget.settle(self.config, item.call_id, 60)

        self.assertEqual(sorted(parallel(bill, bill)), ["duplicate", "settled"])
        self.assertEqual(send(), "settled")
        self.assertEqual(calls, [item.call_id])
        self.assertEqual(budget.balance(self.config, when), budget.Balance(100, 60, 0))

    def test_task_aggregate_survives_month_and_model_change(self):
        from tankei_core import budget

        first, item = self.prepare(2)
        second = datetime(2030, 3, 1, tzinfo=UTC)
        budget.configure_month(self.config, second, 100)
        other = replace(item, call_id=uuid4(), quote=replace(item.quote, model="other"))
        results = parallel(lambda: budget.reserve(self.config, item, at=first),
                           lambda: budget.reserve(self.config, other, at=second))
        self.assertEqual(sorted(results), ["insufficient", "reserved"])
        winner, loser = (item, other) if results[0] == "reserved" else (other, item)
        original, later = (first, second) if winner == item else (second, first)
        self.assertEqual(budget.reserve(self.config, winner, at=later), "pending")
        self.assertEqual(budget.settle(self.config, winner.call_id, 20), "settled")
        self.assertEqual(budget.settle(self.config, winner.call_id, 20), "duplicate")
        self.assertEqual(budget.balance(self.config, original), budget.Balance(100, 20, 0))
        self.assertEqual(budget.balance(self.config, later), budget.Balance(100, 0, 0))
        for units, state in ((51, "insufficient"), (50, "reserved")):
            smaller = replace(loser, quote=replace(loser.quote, max_units=units))
            self.assertEqual(budget.reserve(self.config, smaller, at=later), state)

    def test_anomalous_receipt_blocks_new_spend(self):
        from tankei_core import budget

        for month, paid, contradictory in ((4, None, 71), (5, 20, 19)):
            when, item = self.prepare(month)
            self.assertEqual(budget.reserve(self.config, item, at=when), "reserved")
            if paid is not None:
                self.assertEqual(budget.settle(self.config, item.call_id, paid), "settled")
            self.assertEqual(budget.settle(self.config, item.call_id, contradictory), "conflict")
            self.assertEqual(budget.settle(self.config, item.call_id, 0), "conflict")
            self.assertEqual(self.db.execute("""
                SELECT actual_micro, disputed_micro FROM tankei.budget_calls WHERE call_id=%s
            """, (item.call_id,)).fetchone(), (paid, contradictory))
            self.assertEqual(budget.balance(self.config, when),
                             budget.Balance(100, paid or 0, 70 if paid is None else 0))
            fresh = request(submit(self.db, self.port, "local-b"), 1)
            budget.configure_task(self.config, fresh.task_id, 1)
            self.assertEqual(budget.dispatch(self.config, fresh, self.fail, at=when), "denied")
            self.assertEqual(budget.reserve(self.config, item, at=when), "conflict")
        self.assertEqual(budget.settle(self.config, uuid4(), 1), "unknown")

    def test_month_race_loss_then_next_period_receipt(self):
        from tankei_core import budget

        ids = [submit(self.db, self.port, name) for name in ("local-a", "local-b")]
        report = h01_budget(self.config, ids)
        self.assertEqual(report["paid_calls"], 1)
        self.assertEqual(report["available_micro"], 0)
        self.assertCountEqual([(row["state"], row["held_micro"]) for row in report["rows"]],
                              [("pending", 2_000_000), ("insufficient", 0)])
        self.assertEqual(report["retry"], {"state": "pending", "added_held_micro": 0,
                                           "added_paid_calls": 0})
        month = budget.billing_month(EVENING)
        call_id, task_id = self.db.execute("""
            SELECT call_id, task_id FROM tankei.budget_calls WHERE month=%s AND actual_micro IS NULL
        """, (month,)).fetchone()
        later = EVENING + timedelta(days=1)
        budget.configure_month(self.config, later, 100_000_000)
        self.db.execute("UPDATE tankei.tasks SET state='stopped' WHERE task_id=%s", (task_id,))
        self.assertEqual(budget.settle(self.config, call_id, 1_250_000), "settled")
        self.assertEqual(budget.settle(self.config, call_id, 1_250_000), "duplicate")
        self.assertEqual(budget.balance(self.config, EVENING), budget.Balance(100_000_000, 99_250_000, 0))
        self.assertEqual(budget.balance(self.config, later), budget.Balance(100_000_000, 0, 0))

    def test_idle_poll_then_due(self):
        from tankei_core import budget

        when, item = self.prepare(6)
        billed = []

        def tick(now):
            return budget.poll(self.config, lambda t: item if t >= when else None,
                               lambda req: billed.append(req.call_id) or 7, clock=lambda: now)

        self.assertEqual(tick(when - timedelta(minutes=5)), "idle")
        self.assertEqual(billed, [])
        self.assertEqual(tick(when), "settled")
        self.assertEqual(billed, [item.call_id])
        self.assertEqual(budget.balance(self.config, when), budget.Balance(100, 7, 0))


class ProductAuditTest(unittest.TestCase):
    def test_a04_two_members_timeout_and_overnight(self):
        from tankei_core import budget

        with sandbox() as (db, app, _), serving(app) as (port, _):
            config = Config.read(app, migration=False)
            ids = [submit(db, port, source) for source in ("member-a", "member-b")]
            report = _race(config, ids, 1_500_000)
            self.assertEqual(report["paid_calls"], 1)
            self.assertEqual(report["attempt_micro"], 1_500_000)
            self.assertEqual(report["available_micro"], 500_000)
            self.assertEqual(report["retry"], {"state": "pending", "added_held_micro": 0,
                                               "added_paid_calls": 0})

            def ledger():
                return db.execute("""
                    SELECT month, upper_micro, actual_micro FROM tankei.budget_calls
                    ORDER BY upper_micro DESC
                """).fetchall()

            expected = [(date(2031, 12, 1), 98_000_000, 98_000_000),
                        (date(2031, 12, 1), 1_500_000, None)]
            self.assertEqual(ledger(), expected)
            start = EVENING + timedelta(minutes=5)
            dawn = start + timedelta(hours=8)
            budget.configure_month(config, dawn, 100_000_000)
            control = request(submit(db, port, "member-control"), 1)
            budget.configure_task(config, control.task_id, 1)
            observed, simulated = [], []

            def take_due(now):
                observed.append(now)
                return control if now >= dawn else None

            def charge(item):
                simulated.append(item.call_id)
                return 1

            def tick(instant):
                return budget.poll(config, take_due, charge, clock=lambda: instant)

            times = [start + timedelta(minutes=5 * n) for n in range(96)]
            self.assertEqual([tick(instant) for instant in times], ["idle"] * 96)
            self.assertEqual(observed, times)
            self.assertEqual(simulated, [])
            self.assertEqual(ledger(), expected)
            self.assertEqual(tick(dawn), "settled")
            self.assertEqual(simulated, [control.call_id])
            self.assertEqual(ledger(), expected + [(date(2032, 1, 1), 1, 1)])

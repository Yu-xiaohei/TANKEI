"""A-11: local application decisions only, without a phone, pairing code or database."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import secrets
from threading import Barrier
from uuid import UUID

from tankei_core import MODULE_VERSIONS
from tankei_core.device_pairing import LocalPairingRequests


class PairingTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 9, tzinfo=UTC)
        self.deadline = self.now + timedelta(minutes=1)
        self.owner = object()
        self.ref = UUID(int=1)
        self.target = "sample-a"
        self.credential = secrets.token_urlsafe(32)
        self.book = LocalPairingRequests(is_owner=lambda session: session is self.owner,
                                         now=lambda: self.now)

    def request(self):
        return self.book.request(self.ref, self.target, self.deadline)

    def decide(self, choice="confirm"):
        return self.book.decide(self.ref, self.target, choice, session=self.owner)

    def lookup(self):
        return self.book.lookup(self.ref, session=self.owner)

    def test_local_pairing_module_has_an_independent_version(self):
        self.assertEqual(MODULE_VERSIONS.get("device_pairing"), "v0.1.0.0-alpha010.12.1226")

    def test_only_current_owner_can_review_and_confirm_the_exact_target(self):
        self.assertEqual(self.request(), "pending")
        for session in (self.ref, self.target, True, None, object()):
            with self.subTest(session=session):
                self.assertIsNone(self.book.lookup(self.ref, session=session))
                self.assertEqual(self.book.decide(self.ref, self.target, "confirm", session=session),
                                 "denied")
        self.assertEqual(self.book.decide(self.ref, "sample-b", "confirm", session=self.owner),
                         "denied")
        self.assertEqual(self.decide("yes"), "denied")
        self.assertEqual(self.lookup().state, "pending")
        self.assertEqual(self.decide(), "confirmed")
        self.assertEqual(self.lookup().state, "confirmed")

    def test_invalid_reference_target_or_deadline_leaves_no_request(self):
        for ref, target, expires_at in (
                (UUID(int=0), self.target, self.deadline), (str(self.ref), self.target, self.deadline),
                (self.ref, "", self.deadline), (self.ref, "not a sample", self.deadline),
                (self.ref, self.target, self.deadline.replace(tzinfo=None)),
                (self.ref, self.target, self.now), (self.ref, self.target, None)):
            with self.subTest(ref=ref, target=target, expires_at=expires_at):
                self.assertEqual(self.book.request(ref, target, expires_at), "denied")
        self.assertIsNone(self.lookup())
        self.assertEqual(self.decide(), "denied")
        self.assertEqual(self.request(), "pending")

    def test_original_reference_cannot_change_target_or_extend_deadline(self):
        self.request()
        self.assertEqual(self.request(), "denied")
        self.assertEqual(self.book.request(self.ref, "sample-b", self.deadline), "denied")
        self.assertEqual(self.book.request(self.ref, self.target, self.deadline + timedelta(days=1)),
                         "denied")
        row = self.lookup()
        self.assertEqual((row.target, row.expires_at, row.state), (self.target, self.deadline, "pending"))
        with self.assertRaises(AttributeError):
            row.state = "confirmed"

    def test_rejection_and_cancellation_are_final(self):
        for index, (choice, final) in enumerate((("reject", "rejected"), ("cancel", "cancelled")), 1):
            with self.subTest(choice=choice):
                self.ref = UUID(int=index)
                self.request()
                self.assertEqual(self.decide(choice), final)
                self.assertEqual(self.decide(), "denied")
                self.assertEqual(self.request(), "denied")
                self.assertEqual(self.lookup().state, final)

    def test_expiry_at_deadline_is_terminal_even_after_clock_rollback(self):
        self.request()
        self.now = self.deadline - timedelta(microseconds=1)
        self.assertEqual(self.lookup().state, "pending")
        self.now = self.deadline
        self.assertEqual(self.decide(), "denied")
        self.now -= timedelta(seconds=1)
        self.assertEqual(self.lookup().state, "expired")
        self.assertEqual(self.decide(), "denied")

    def test_lookup_observes_expiry_even_without_an_attempt_to_confirm(self):
        self.request()
        self.now = self.deadline
        self.assertEqual(self.lookup().state, "expired")
        self.now -= timedelta(seconds=1)
        self.assertEqual(self.lookup().state, "expired")

    def test_authority_is_rechecked_at_decision_time(self):
        self.request()
        previous, self.owner = self.owner, object()
        self.assertEqual(self.book.decide(self.ref, self.target, "confirm", session=previous), "denied")
        self.assertIsNone(self.book.lookup(self.ref, session=previous))
        self.assertEqual(self.lookup().state, "pending")

    def test_revocation_blocks_pending_and_confirmed_requests(self):
        for index in (1, 2):
            self.ref = UUID(int=index)
            self.request()
            if index == 2:
                self.decide()
            self.assertEqual(self.book.revoke(self.ref, session=object()), "denied")
            self.assertEqual(self.book.revoke(self.ref, session=self.owner), "revoked")
            self.assertEqual(self.decide(), "denied")
            self.assertEqual(self.request(), "denied")
            self.assertEqual(self.lookup().state, "revoked")

    def test_clock_failure_blocks_confirmation_but_not_owner_revocation(self):
        def clock():
            if self.now is None:
                raise RuntimeError("clock unavailable")
            return self.now

        self.book = LocalPairingRequests(is_owner=lambda session: session is self.owner, now=clock)
        self.request()
        previous, self.now = self.now, None
        self.assertEqual(self.decide(), "denied")
        self.assertIsNone(self.lookup())
        self.assertEqual(self.book.revoke(self.ref, session=object()), "denied")
        self.assertEqual(self.book.revoke(self.ref, session=self.owner), "revoked")
        self.now = previous
        self.assertEqual(self.decide(), "denied")
        self.assertEqual(self.lookup().state, "revoked")

    def test_freeze_blocks_existing_decisions_and_new_requests(self):
        self.request()
        self.decide()
        self.ref = UUID(int=2)
        self.request()
        self.assertEqual(self.book.freeze(session=object()), "denied")
        self.assertEqual(self.lookup().state, "pending")
        self.assertEqual(self.book.freeze(session=self.owner), "frozen")
        for index in (1, 2):
            self.ref = UUID(int=index)
            self.assertEqual(self.decide(), "denied")
            self.assertEqual(self.lookup().state, "frozen")
        self.ref = UUID(int=3)
        self.assertEqual(self.request(), "denied")
        self.assertIsNone(self.lookup())

    def test_concurrent_create_and_confirm_have_one_winner_each(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            for operation, success in ((self.request, "pending"), (self.decide, "confirmed")):
                ready = Barrier(8, timeout=5)

                def race(_):
                    ready.wait()
                    return operation()

                self.assertCountEqual(pool.map(race, range(8)), [success] + ["denied"] * 7)
        self.assertEqual(self.lookup().state, "confirmed")

    def test_failed_authority_check_leaves_no_partial_decision(self):
        verdicts = iter([RuntimeError("private info"), True, 1, True])

        def owner_check(session):
            verdict = next(verdicts)
            if isinstance(verdict, Exception):
                raise verdict
            return verdict

        self.book = LocalPairingRequests(is_owner=owner_check, now=lambda: self.now)
        self.request()
        self.assertEqual(self.decide(), "denied")
        self.assertEqual(self.lookup().state, "pending")
        self.assertEqual(self.decide(), "denied")
        self.assertEqual(self.lookup().state, "pending")

    def test_lost_response_is_reconciled_without_accepting_a_second_decision(self):
        self.request()
        self.decide()  # The caller receives no usable result.
        self.now = self.deadline
        self.assertEqual(self.lookup().state, "confirmed")
        self.assertEqual(self.decide(), "denied")
        self.assertEqual(self.decide("cancel"), "denied")
        self.assertEqual(self.lookup().state, "confirmed")

    def test_confirmed_request_consumes_one_time_credential_into_one_binding(self):
        self.assertEqual(self.book.request(self.ref, self.target, self.deadline,
                                           credential=self.credential), "pending")
        self.assertEqual(self.decide(), "confirmed")
        self.assertEqual(self.book.bind(self.ref, self.credential, session=self.owner), "bound")
        row = self.lookup()
        self.assertEqual(row.state, "bound")
        self.assertIsInstance(row.binding_ref, UUID)
        self.assertEqual(self.book.binding(self.ref, session=self.owner), row.binding_ref)
        self.assertEqual(self.book.bind(self.ref, self.credential, session=self.owner), "denied")
        self.assertEqual(self.book.bind(self.ref, secrets.token_urlsafe(32), session=self.owner), "denied")

    def test_binding_requires_confirmation_and_valid_credential(self):
        self.assertEqual(self.book.request(self.ref, self.target, self.deadline,
                                           credential=self.credential), "pending")
        self.assertEqual(self.book.bind(self.ref, self.credential, session=self.owner), "denied")
        self.assertEqual(self.decide(), "confirmed")
        self.assertEqual(self.book.bind(self.ref, "short", session=self.owner), "denied")
        self.assertEqual(self.book.binding(self.ref, session=self.owner), None)

    def test_revocation_and_freeze_invalidate_a_bound_binding(self):
        self.assertEqual(self.book.request(self.ref, self.target, self.deadline,
                                           credential=self.credential), "pending")
        self.decide()
        self.assertEqual(self.book.bind(self.ref, self.credential, session=self.owner), "bound")
        self.assertEqual(self.book.revoke(self.ref, session=self.owner), "revoked")
        self.assertIsNone(self.book.binding(self.ref, session=self.owner))

        self.ref = UUID(int=2)
        self.credential = secrets.token_urlsafe(32)
        self.assertEqual(self.book.request(self.ref, self.target, self.deadline,
                                           credential=self.credential), "pending")
        self.decide()
        self.assertEqual(self.book.bind(self.ref, self.credential, session=self.owner), "bound")
        self.assertEqual(self.book.freeze(session=self.owner), "frozen")
        self.assertIsNone(self.book.binding(self.ref, session=self.owner))

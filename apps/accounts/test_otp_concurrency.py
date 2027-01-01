from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from .models import User
from .otp_challenges import issue_challenge, verify_challenge


@skipUnlessDBFeature("has_select_for_update")
class OTPConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="concurrent-otp", email="concurrent@example.com", password="test-password"
        )
        self.binding = "c" * 43
        self.challenge, self.code = issue_challenge(user_id=self.user.pk, binding=self.binding)
        self.challenge.delivered_at = timezone.now()
        self.challenge.save(update_fields=["delivered_at"])

    def parallel_verify(self, codes):
        barrier = Barrier(len(codes))
        user_id, challenge_id, binding = self.user.pk, self.challenge.pk, self.binding

        def worker(code):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                return verify_challenge(user_id=user_id, challenge_id=challenge_id,
                                        binding=binding, code=code)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(codes)) as pool:
            futures = [pool.submit(worker, code) for code in codes]
            return [future.result(timeout=60) for future in futures]

    def test_simultaneous_valid_codes_consume_once(self):
        results = self.parallel_verify([self.code, self.code])
        self.assertEqual(sorted(results), [False, True])
        self.challenge.refresh_from_db()
        self.assertIsNotNone(self.challenge.consumed_at)
        self.assertIsNone(self.challenge.invalidated_at)

    def test_simultaneous_wrong_codes_cannot_exceed_attempt_limit(self):
        wrong = "000000" if self.code != "000000" else "111111"
        self.challenge.failed_attempts = 4
        self.challenge.save(update_fields=["failed_attempts"])
        self.assertEqual(self.parallel_verify([wrong, wrong]), [False, False])
        self.challenge.refresh_from_db()
        self.assertEqual(self.challenge.failed_attempts, 5)
        self.assertIsNotNone(self.challenge.invalidated_at)
        self.assertIsNone(self.challenge.consumed_at)
        self.assertFalse(verify_challenge(user_id=self.user.pk, challenge_id=self.challenge.pk,
                                          binding=self.binding, code=self.code))

    def test_valid_and_final_wrong_attempt_are_serialized(self):
        wrong = "000000" if self.code != "000000" else "111111"
        self.challenge.failed_attempts = 4
        self.challenge.save(update_fields=["failed_attempts"])
        valid, invalid = self.parallel_verify([self.code, wrong])
        self.assertFalse(invalid)
        self.challenge.refresh_from_db()
        if valid:
            self.assertIsNotNone(self.challenge.consumed_at)
            self.assertIsNone(self.challenge.invalidated_at)
            self.assertEqual(self.challenge.failed_attempts, 4)
        else:
            self.assertIsNone(self.challenge.consumed_at)
            self.assertIsNotNone(self.challenge.invalidated_at)
            self.assertEqual(self.challenge.failed_attempts, 5)
        self.assertFalse(verify_challenge(user_id=self.user.pk, challenge_id=self.challenge.pk,
                                          binding=self.binding, code=self.code))

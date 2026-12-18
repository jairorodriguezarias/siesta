"""Review gates charge actual call time, including interruption, without downtime."""
import json
import unittest
from collections import deque
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from pipeline import reviews
import test_review_disputes as fixtures


PASS = fixtures.PASS


class ReviewElapsed(unittest.TestCase):
    git = fixtures.ReviewDisputes.git
    regression = fixtures.ReviewDisputes.regression
    run_review = fixtures.ReviewDisputes.run_review
    state_path = fixtures.ReviewDisputes.state_path
    state = fixtures.ReviewDisputes.state
    calls = fixtures.ReviewDisputes.calls
    blocked = fixtures.ReviewDisputes.blocked

    def setUp(self):
        fixtures.ReviewDisputes.setUp(self)
        self.responses = {}
        self.now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        test = self
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return test.now
        clock_patch = patch.object(reviews, 'datetime', Clock)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)

    def reply(self, seconds, answer=PASS):
        def invoke():
            self.advance(seconds)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return invoke

    def invoke(self, role, prompt, user, **kwargs):
        agent = kwargs.get('agent', role)
        self.seen.append({'agent': agent, 'role': role, 'prompt': prompt, **kwargs})
        queue = self.responses.get(agent, ())
        if queue:
            return queue.popleft()()
        return 'APPROVED: authorized scope' if agent == 'consultant' else PASS

    def budget(self, final=False):
        return self.state(final)['budget']

    def test_issue_specialist_interruption_counts_time_before_resume(self):
        self.responses['integration-reviewer'] = deque([
            self.reply(17, KeyboardInterrupt()), self.reply(11)])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review()
        self.assertEqual(self.budget()['calls_used'], 1)
        self.assertEqual(self.budget()['active_seconds'], 17)
        self.advance(7200)
        self.assertTrue(self.run_review())
        self.assertEqual(self.budget()['calls_used'], 2)
        self.assertEqual(self.budget()['active_seconds'], 28)

    def test_final_integration_interruption_counts_time_without_downtime(self):
        self.responses['integration-reviewer'] = deque([
            self.reply(17, KeyboardInterrupt()), self.reply(11)])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(final=True)
        self.assertEqual(self.budget(True)['active_seconds'], 17)
        self.advance(7200)
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(self.budget(True)['calls_used'], 4)
        self.assertEqual(self.budget(True)['active_seconds'], 28)

    def test_final_quality_interruption_preserves_completed_specialist_time(self):
        self.responses['integration-reviewer'] = deque([self.reply(5)])
        self.responses['quality-reviewer'] = deque([
            self.reply(13, KeyboardInterrupt()), self.reply(7)])
        self.responses['consultant'] = deque([self.reply(3, 'APPROVED: evidence checked')])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(final=True)
        self.assertEqual(self.budget(True)['active_seconds'], 18)
        self.advance(7200)
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(self.budget(True)['active_seconds'], 28)
        self.assertEqual(self.budget(True)['calls_used'], 4)
        self.assertEqual(len(self.calls('integration-reviewer')), 1)

    def test_proxy_interruption_counts_both_calls_and_excludes_resume_delay(self):
        self.responses['integration-reviewer'] = deque([self.reply(2)])
        self.responses['quality-reviewer'] = deque([self.reply(3)])
        self.responses['consultant'] = deque([
            self.reply(9, KeyboardInterrupt()), self.reply(4, 'APPROVED: evidence checked')])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(final=True)
        self.assertEqual(self.budget(True)['calls_used'], 3)
        self.assertEqual(self.budget(True)['active_seconds'], 14)
        self.advance(7200)
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(self.budget(True)['calls_used'], 4)
        self.assertEqual(self.budget(True)['active_seconds'], 18)
        self.assertEqual(len(self.calls('integration-reviewer')), 1)
        self.assertEqual(len(self.calls('quality-reviewer')), 1)

    def test_proxy_exception_also_keeps_elapsed_time(self):
        self.responses['integration-reviewer'] = deque([self.reply(2)])
        self.responses['quality-reviewer'] = deque([self.reply(3)])
        self.responses['consultant'] = deque([
            self.reply(9, RuntimeError('provider failed')), self.reply(4, 'APPROVED: evidence checked')])
        with self.assertRaises(RuntimeError):
            self.run_review(final=True)
        self.assertEqual(self.budget(True)['active_seconds'], 14)
        self.advance(7200)
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(self.budget(True)['active_seconds'], 18)
        self.assertEqual(self.budget(True)['calls_used'], 4)

    def test_specialist_invalid_reply_and_retry_both_consume_active_time(self):
        self.responses['integration-reviewer'] = deque([
            self.reply(5, 'not JSON'), self.reply(7)])
        self.assertTrue(self.run_review())
        self.assertEqual(self.budget()['active_seconds'], 12)
        self.assertEqual(self.budget()['calls_used'], 2)

    def test_specialist_timeout_exception_and_retry_both_consume_active_time(self):
        self.responses['integration-reviewer'] = deque([
            self.reply(5, TimeoutError('timed out')), self.reply(7)])
        self.assertTrue(self.run_review())
        self.assertEqual(self.budget()['active_seconds'], 12)
        self.assertEqual(self.budget()['calls_used'], 2)

    def test_rejected_proxy_and_failed_repair_consume_time(self):
        self.responses['integration-reviewer'] = deque([self.reply(2)])
        self.responses['quality-reviewer'] = deque([self.reply(3)])
        self.responses['consultant'] = deque([self.reply(9, 'No explicit decision')])
        self.responses['worker'] = deque([self.reply(4, 'No correction applied')])
        self.blocked(final=True)
        self.assertEqual(self.budget(True)['active_seconds'], 18)
        self.assertEqual(self.budget(True)['calls_used'], 4)

    def test_interrupted_issue_exhausting_time_cannot_gain_a_retry(self):
        self.responses['integration-reviewer'] = deque([self.reply(3601, KeyboardInterrupt())])
        with self.assertRaises((KeyboardInterrupt, RuntimeError)):
            self.run_review()
        self.assertEqual(self.state()['status'], 'blocked')
        self.assertGreaterEqual(self.budget()['active_seconds'], 3601)
        self.advance(7200)
        calls_before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), calls_before)

    def test_interrupted_proxy_exhausting_time_cannot_gain_a_retry(self):
        self.responses['integration-reviewer'] = deque([self.reply(3590)])
        self.responses['quality-reviewer'] = deque([self.reply(5)])
        self.responses['consultant'] = deque([self.reply(11, KeyboardInterrupt())])
        with self.assertRaises((KeyboardInterrupt, RuntimeError)):
            self.run_review(final=True)
        self.assertEqual(self.state(True)['status'], 'blocked')
        self.assertEqual(self.budget(True)['active_seconds'], 3606)
        self.advance(7200)
        calls_before = len(self.seen)
        self.blocked(final=True)
        self.assertEqual(len(self.seen), calls_before)

    def test_proxy_resume_respects_persisted_call_budget(self):
        self.responses['consultant'] = deque([self.reply(0, KeyboardInterrupt())])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(final=True)
        saved = self.state(True)
        saved['budget']['calls_used'] = saved['budget']['call_limit']
        self.state_path(True).write_text(json.dumps(saved))
        calls_before = len(self.seen)
        self.blocked(final=True)
        self.assertEqual(len(self.seen), calls_before)
        self.assertEqual(self.state(True)['status'], 'blocked')
        self.assertEqual(self.budget(True)['calls_used'], 20)

    def test_second_interrupted_specialist_keeps_time_and_exhausts_its_retry(self):
        self.responses['integration-reviewer'] = deque([
            self.reply(5, KeyboardInterrupt()), self.reply(7, KeyboardInterrupt())])
        for _ in range(2):
            with self.assertRaises(KeyboardInterrupt):
                self.run_review()
            self.advance(7200)
        calls_before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), calls_before)
        self.assertEqual(self.budget()['calls_used'], 2)
        self.assertEqual(self.budget()['active_seconds'], 12)

    def test_unchanged_final_approval_resume_preserves_time_without_new_calls(self):
        self.responses['integration-reviewer'] = deque([self.reply(2)])
        self.responses['quality-reviewer'] = deque([self.reply(3)])
        self.responses['consultant'] = deque([self.reply(5, 'APPROVED: evidence checked')])
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(self.budget(True)['active_seconds'], 10)
        self.advance(7200)
        calls_before = len(self.seen)
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(len(self.seen), calls_before)
        self.assertEqual(self.budget(True)['active_seconds'], 10)
        self.assertEqual(self.budget(True)['calls_used'], 3)


if __name__ == '__main__':
    unittest.main()

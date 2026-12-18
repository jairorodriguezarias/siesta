"""Activity reflects actual blockers and stopped design calls retain usage."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from pipeline import design, reviews
from pipeline.web.worker import DesktopShutdown
import test_design as design_fixtures


CONTEXT = {'included': ['spec.md'], 'omitted': []}


def finding(identifier, severity):
    return {'id': identifier, 'severity': severity, 'target': 'R1 / answer.py',
            'evidence': 'The supplied implementation misses an explicit requirement.',
            'requested_fix': 'Implement the missing behavior with a regression test.'}


class ActivityReviewContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.status = self.root / 'activity.json'
        environment = patch.dict(os.environ, {'SIESTA_STATUS_FILE': str(self.status)})
        environment.start()
        self.addCleanup(environment.stop)

    def reviewed(self, identifier, findings):
        session = reviews.ReviewSession(self.root, identifier)
        session.start_round('product-version')
        attempt = session.begin_attempt(agent='reviewer', context=CONTEXT)
        session.finish_attempt(attempt, response=json.dumps({
            'version': 1, 'verdict': 'findings', 'summary': 'Requirements need correction.',
            'findings': findings}))
        self.assertEqual(session.state['rounds'][-1]['status'], 'findings')
        self.assertEqual(session.state['status'], 'active')
        return session

    def displayed(self):
        state = json.loads(self.status.read_text())['review']
        return {item['id'] for item in state['findings']}

    def dismiss(self, session, identifier):
        session.record_counterevidence(identifier, 'A supplied independent test disproves this finding.')
        session.adjudicate(identifier, agent='independent-adjudicator', verdict='dismissed',
                           evidence='The finding contradicts the supplied requirement and test.',
                           context=CONTEXT)

    def test_every_severity_that_blocks_approval_is_visible_in_activity(self):
        for severity in ('critical', 'major', 'minor', 'info'):
            with self.subTest(severity=severity):
                self.reviewed('severity-' + severity, [finding('F1', severity)])
                self.assertEqual(self.displayed(), {'F1'},
                                 'A finding requiring resolution must not disappear from Activity.')

    def test_activity_hides_dismissed_findings_but_keeps_remaining_blockers(self):
        session = self.reviewed('partial-dismissal', [finding('F1', 'major'), finding('F2', 'minor')])
        self.dismiss(session, 'F1')
        self.assertEqual(session.state['rounds'][-1]['status'], 'findings')
        self.assertEqual(self.displayed(), {'F2'})

    def test_activity_does_not_show_resolved_findings_while_fresh_review_is_needed(self):
        session = self.reviewed('resolved', [finding('F1', 'major')])
        self.dismiss(session, 'F1')
        self.assertEqual(session.state['rounds'][-1]['status'], 'disputed_resolved')
        self.assertEqual(session.state['status'], 'active', 'Dismissal does not approve the product.')
        self.assertEqual(self.displayed(), set())


class DesignInterruptedUsage(unittest.TestCase):
    shared_state = design_fixtures.DesignGate.shared_state

    def setUp(self):
        design_fixtures.DesignGate.setUp(self)
        self.now = datetime(2026, 12, 18, tzinfo=timezone.utc)
        test = self

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return test.now

        clock = patch.object(reviews, 'datetime', Clock)
        clock.start()
        self.addCleanup(clock.stop)

    def interrupt(self, seconds, error):
        def call(*args, **kwargs):
            self.now += timedelta(seconds=seconds)
            raise error()
        with patch.object(design, 'run_pi', side_effect=call):
            with self.assertRaises(error):
                design.review(self.proj, 'A timer')

    def assert_stopped_time_survives_resume(self, error):
        self.interrupt(17, error)
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 1)
        self.assertEqual(state['budget']['active_seconds'], 17)
        self.now += timedelta(hours=2)

        def answer(*args, **kwargs):
            self.now += timedelta(seconds=3)
            return design_fixtures.PASS

        with patch.object(design, 'run_pi', side_effect=answer) as calls:
            design.review(self.proj, 'A timer')
        self.assertEqual(calls.call_count, 3)
        _, state = self.shared_state()
        self.assertEqual(state['status'], 'approved')
        self.assertEqual(state['budget']['calls_used'], 4)
        self.assertEqual(state['budget']['active_seconds'], 26,
                         'Only 17 stopped seconds and three 3-second calls consume active time.')

    def test_desktop_stop_charges_design_time_without_resume_wait(self):
        self.assert_stopped_time_survives_resume(DesktopShutdown)

    def test_keyboard_interrupt_charges_design_time_without_resume_wait(self):
        self.assert_stopped_time_survives_resume(KeyboardInterrupt)

    def test_stopped_design_exhausting_time_cannot_gain_another_call(self):
        self.interrupt(3600, DesktopShutdown)
        _, state = self.shared_state()
        self.assertEqual(state['budget']['active_seconds'], 3600)
        self.assertEqual(state['status'], 'blocked')
        self.now += timedelta(hours=2)
        with patch.object(design, 'run_pi') as calls:
            with self.assertRaisesRegex(RuntimeError, 'active-time budget'):
                design.review(self.proj, 'A timer')
        calls.assert_not_called()
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 1)
        self.assertEqual(state['budget']['active_seconds'], 3600)

    def test_second_stopped_attempt_preserves_time_and_exhausts_its_retry(self):
        self.interrupt(17, DesktopShutdown)
        self.now += timedelta(hours=2)
        self.interrupt(7, KeyboardInterrupt)
        _, state = self.shared_state()
        self.assertEqual(state['budget']['active_seconds'], 24)
        self.assertEqual(state['budget']['calls_used'], 2)
        self.assertEqual(state['status'], 'blocked')
        with patch.object(design, 'run_pi') as calls:
            with self.assertRaisesRegex(RuntimeError, 'single retry|retry exhausted'):
                design.review(self.proj, 'A timer')
        calls.assert_not_called()


if __name__ == '__main__':
    unittest.main()

"""A persisted approval requires the reports, checks and budget that earned it."""
import json
import tempfile
import unittest
from pathlib import Path

from pipeline import reviews


PASS = json.dumps({'version': 1, 'verdict': 'pass', 'summary': 'Evidence inspected', 'findings': []})
FINDINGS = json.dumps({'version': 1, 'verdict': 'findings', 'summary': 'Defect found', 'findings': [{
    'id': 'F1', 'severity': 'major', 'target': 'app.py', 'evidence': 'Wrong empty result',
    'requested_fix': 'Handle empty input'}]})
CONTEXT = {'included': ['app.py', 'tests/test_app.py'], 'omitted': []}


class ReviewApprovalEvidence(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)

    def session(self, policy='normal'):
        return reviews.ReviewSession(self.project, 'approval', policy=policy)

    def round(self, session, version='v1', report=PASS):
        session.start_round(version, reviewers=('integration', 'quality'), external_approver='proxy')
        for agent in ('integration', 'quality'):
            attempt = session.begin_attempt(agent=agent, context=CONTEXT)
            session.finish_attempt(attempt, response=report)
        if report == PASS:
            session.record_external_decision('proxy', approved=True, evidence='APPROVED: sufficient evidence')

    def alter(self, session, change):
        saved = json.loads(session.path.read_text())
        change(saved)
        session.path.write_text(json.dumps(saved))

    def test_unchanged_deep_approval_reopens_with_its_original_evidence(self):
        session = self.session('deep')
        self.round(session)
        self.round(session)
        loaded = self.session('deep')
        self.assertEqual(loaded.state['status'], 'approved')
        self.assertEqual(loaded.state['budget']['calls_used'], 6)

    def test_approval_without_original_reviewer_response_is_rejected(self):
        session = self.session()
        self.round(session)
        self.alter(session, lambda saved: saved['rounds'][-1]['attempts'][0].pop('response'))
        with self.assertRaises(reviews.ReviewError):
            self.session()

    def test_reviewer_report_must_match_the_original_response(self):
        session = self.session()
        self.round(session)
        def corrupt(saved):
            saved['rounds'][-1]['attempts'][0]['response'] = FINDINGS
        self.alter(session, corrupt)
        with self.assertRaises(reviews.ReviewError):
            self.session()

    def test_required_specialist_cannot_disappear_from_cached_approval(self):
        session = self.session()
        self.round(session)
        self.alter(session, lambda saved: saved['rounds'][-1]['reviewer_reports'].pop('quality'))
        with self.assertRaises(reviews.ReviewError):
            self.session()

    def test_cached_approval_needs_its_positive_proxy_decision(self):
        session = self.session()
        self.round(session)
        def corrupt(saved):
            saved['rounds'][-1]['external_decision']['approved'] = False
        self.alter(session, corrupt)
        with self.assertRaises(reviews.ReviewError):
            self.session()

    def test_deep_approval_requires_two_clean_rounds_on_identical_version(self):
        session = self.session('deep')
        self.round(session)
        self.round(session)
        def corrupt(saved):
            saved['rounds'][0]['version'] = 'different-version'
        self.alter(session, corrupt)
        with self.assertRaises(reviews.ReviewError):
            self.session('deep')

    def test_cached_approval_cannot_skip_required_post_repair_checks(self):
        session = self.session()
        self.round(session, report=FINDINGS)
        session.record_repair('v2', ['regression'], evidence='Fixed and added a regression test')
        session.record_check('regression', 'Real regression result passed', passed=True)
        self.round(session, 'v2')
        self.alter(session, lambda saved: saved['repairs'][0]['check_results'].clear())
        with self.assertRaises(reviews.ReviewError):
            self.session()

    def test_budget_cannot_forget_recorded_attempts(self):
        session = self.session()
        session.start_round('v1')
        attempt = session.begin_attempt(agent='integration', context=CONTEXT)
        session.finish_attempt(attempt, response='invalid')
        def corrupt(saved):
            saved['budget']['calls_used'] = 0
        self.alter(session, corrupt)
        with self.assertRaises(reviews.ReviewError):
            self.session()

    def test_malformed_disputes_raise_a_review_error(self):
        session = self.session()
        self.round(session)
        def corrupt(saved):
            saved['rounds'][-1]['disputes'] = []
        self.alter(session, corrupt)
        with self.assertRaises(reviews.ReviewError):
            self.session()

    def test_nonfinite_or_boolean_elapsed_time_cannot_disable_the_budget(self):
        session = self.session()
        for seconds in (float('nan'), float('inf'), True):
            with self.subTest(seconds=seconds):
                def corrupt(saved):
                    saved['budget']['active_seconds'] = seconds
                self.alter(session, corrupt)
                with self.assertRaises(reviews.ReviewError):
                    self.session()


if __name__ == '__main__':
    unittest.main()

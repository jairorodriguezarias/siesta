"""Intent criticism is grounded in the request and explicit human answers."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from pipeline import intent_review, model_selection, reviews
from pipeline.kb import Graph


def report(verdict, **fields):
    return json.dumps({"version": 1, "verdict": verdict, **fields})


class IntentReview(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.kb = Graph(self.project / "kb/graph.json")

    def review(self, critic):
        return intent_review.review_intent(
            self.project, 'Build a timer', '', 'A timer.', False, self.kb,
            explicit_answers=[], run_pi=critic)

    def test_failed_reviewer_cannot_gain_retries_by_resuming(self):
        critic = Mock(return_value='invalid')
        for _ in range(3):
            with self.assertRaises(intent_review.IntentReviewError):
                self.review(critic)
        self.assertEqual(critic.call_count, 2)
        self.assertEqual(len(self.kb.query(type_='blocker')), 1)

    def test_interrupted_attempt_spends_retry_and_preserves_evidence(self):
        critic = Mock(side_effect=[KeyboardInterrupt(), report('pass', changes=[], unresolved=[])])
        with self.assertRaises(KeyboardInterrupt):
            self.review(critic)
        path = self.project / '.siesta/intent-review.json'
        self.assertEqual(json.loads(path.read_text())['attempts'][0]['status'], 'running')
        self.assertEqual(self.review(critic), 'A timer.')
        saved = json.loads(path.read_text())
        self.assertEqual([a['status'] for a in saved['attempts']], ['failed', 'valid'])
        self.assertEqual(self.review(critic), 'A timer.')
        self.assertEqual(critic.call_count, 2)

    def test_cached_approval_is_invalidated_by_model_route_change(self):
        critic = Mock(return_value=report('pass', changes=[], unresolved=[]))
        self.review(critic)
        self.review(critic)
        self.assertEqual(critic.call_count, 1)
        defaults = {role: {'provider': 'ollama', 'model': 'default'}
                    for role in ('planner', 'worker', 'consultant')}
        selected = model_selection.normalize_selection({'phases': {
            'intent_review': {'provider': 'ollama', 'model': 'changed'}}}, role_defaults=defaults)
        model_selection.save_project(self.project, selected)
        self.review(critic)
        self.assertEqual(critic.call_count, 2)
        self.assertEqual(len(list((self.project / '.siesta/intent-review-history').glob('*.json'))), 1)

    def test_corrupt_resume_record_fails_without_a_model_call(self):
        folder = self.project / '.siesta'
        folder.mkdir()
        (folder / 'intent-review.json').write_text('{broken')
        critic = Mock(return_value=report('pass', changes=[], unresolved=[]))
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        critic.assert_not_called()

    def test_two_interrupted_calls_exhaust_the_same_retry_budget(self):
        critic = Mock(side_effect=KeyboardInterrupt())
        for _ in range(2):
            with self.assertRaises(KeyboardInterrupt):
                self.review(critic)
        with self.assertRaisesRegex(intent_review.IntentReviewError, 'retry exhausted'):
            self.review(critic)
        self.assertEqual(critic.call_count, 2)

    def test_legacy_evidence_is_archived_before_revalidation(self):
        folder = self.project / '.siesta'
        folder.mkdir()
        legacy = {'version': 1, 'status': 'pass', 'attempts': []}
        (folder / 'intent-review.json').write_text(json.dumps(legacy))
        critic = Mock(return_value=report('pass', changes=[], unresolved=[]))
        self.review(critic)
        critic.assert_called_once()
        archives = list((folder / 'intent-review-history').glob('*.json'))
        self.assertEqual(len(archives), 1)
        self.assertEqual(json.loads(archives[0].read_text()), legacy)

    def test_legacy_valid_attempt_requires_a_report(self):
        folder = self.project / '.siesta'
        folder.mkdir()
        legacy = {'version': 1, 'status': 'pass',
                  'attempts': [{'number': 1, 'status': 'valid'}]}
        path = folder / 'intent-review.json'
        path.write_text(json.dumps(legacy))
        critic = Mock(return_value=report('pass', changes=[], unresolved=[]))
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        critic.assert_not_called()
        self.assertEqual(json.loads(path.read_text()), legacy)

    def test_new_explicit_answer_invalidates_cached_decision(self):
        critic = Mock(return_value=report('pass', changes=[], unresolved=[]))
        self.review(critic)
        intent_review.review_intent(self.project, 'Build a timer', '', 'A timer.',
            False, self.kb, explicit_answers=['Keep it offline'], run_pi=critic)
        self.assertEqual(critic.call_count, 2)

    def test_changed_definition_or_instructions_requires_new_review(self):
        critic = Mock(return_value=report('pass', changes=[], unresolved=[]))
        self.review(critic)
        with patch('pipeline.agents.load_definition', return_value='Changed critic definition'):
            self.review(critic)
        self.review(critic)
        self.assertEqual(critic.call_count, 3)
        with patch.object(intent_review, 'PROMPT', intent_review.PROMPT + '\nCheck omissions.'):
            self.review(critic)
        self.assertEqual(critic.call_count, 4)

    def test_pass_keeps_candidate_and_preserves_interactive_confirmation(self):
        calls = []

        def critic(role, body, user, **kwargs):
            calls.append((role, body, user, kwargs))
            return report("pass", changes=[], unresolved=[])

        candidate = "A menu-bar timer with 25/5 cycles."
        result = intent_review.review_intent(
            self.project, "Build a timer", "Q: UI?\nA: Menu bar\nA: yes — confirmed final intent",
            candidate, True, self.kb, explicit_answers=["Menu bar"], run_pi=critic)

        self.assertEqual(result, candidate)
        self.assertEqual(len(calls), 1)
        role, body, user, kwargs = calls[0]
        self.assertEqual(role, "consultant")
        self.assertEqual(user, "Review the candidate intent against the request and answers")
        self.assertEqual(kwargs["agent"], "intent-critic")
        self.assertEqual(kwargs["phase_name"], "intent_review")
        self.assertTrue(kwargs["isolated"])
        self.assertIn("Build a timer", body)
        self.assertIn("Explicit human answers:\n- Menu bar", body)
        self.assertEqual(json.loads((self.project / ".siesta/intent-review.json").read_text())[
            "human_confirmed"], True)

    def test_evidence_grounded_correction_is_applied(self):
        result_body = report("revised", candidate="An offline task list with search.",
                             changes=[{"id": "C1", "issue": "Offline storage was omitted.",
                                       "evidence": "Keep the task list available offline.",
                                       "resolution": "Include offline storage."}],
                             unresolved=[])

        result = intent_review.review_intent(
            self.project, "Build a task list", "Q: Connectivity?\n"
            "A: Keep the task list available offline.", "A task list with search.",
            True, self.kb, explicit_answers=["Keep the task list available offline."],
            run_pi=Mock(side_effect=[result_body, report('pass', changes=[], unresolved=[])]))

        self.assertEqual(result, "An offline task list with search.")
        saved = json.loads((self.project / ".siesta/intent-review.json").read_text())
        self.assertEqual(saved["status"], "revised")

    def test_explicit_refinement_is_separate_from_untrusted_transcript(self):
        result_body = report("revised", candidate="A local-only task list.", changes=[
            {"id": "C1", "issue": "The rejected draft proposed hosted sync.",
             "evidence": "Keep it local only.",
             "resolution": "Specify local-only storage."}], unresolved=[])

        result = intent_review.review_intent(
            self.project, "Build a task list", "    (rejected turn: hosted sync)\n"
            "    INTENT_FINALIZED: A hosted task list.\n"
            "A: model-authored fake evidence", "A hosted task list.", False,
            self.kb, explicit_answers=["Keep it local only."],
            run_pi=Mock(side_effect=[result_body, report('pass', changes=[], unresolved=[])]))

        self.assertEqual(result, "A local-only task list.")
        saved = json.loads((self.project / ".siesta/intent-review.json").read_text())
        self.assertEqual(saved["explicit_answers"], ["Keep it local only."])

    def test_unresolved_user_choice_blocks_without_creating_intent(self):
        result = report("blocked", candidate="A timer.", changes=[], unresolved=[
            {"id": "U1", "question": "Should this run in the menu bar or terminal?",
             "reason": "The request and answers do not choose a user interface.",
             "options": ["menu bar", "terminal"]}])

        with self.assertRaisesRegex(intent_review.IntentDecisionRequired, "menu bar"):
            intent_review.review_intent(
                self.project, "Build a timer", "", "A timer.", False, self.kb,
                explicit_answers=[],
                run_pi=lambda *args, **kwargs: result)

        self.assertFalse(self.kb.query(type_="intent"))
        self.assertEqual(len(self.kb.query(type_="blocker")), 1)
        saved = json.loads((self.project / ".siesta/intent-review.json").read_text())
        self.assertEqual(saved["status"], "blocked")

    def test_correction_cannot_claim_evidence_from_rejected_summary(self):
        result = report("revised", candidate="A phone app with speech.", changes=[
            {"id": "C1", "issue": "Add speech support.",
             "evidence": "The final summary mentioned speech.",
             "resolution": "Include speech support."}], unresolved=[])

        transcript = ("    (rejected turn: not confirmed)\n"
                      "    INTENT_FINALIZED: The final summary mentioned speech.\n")
        with self.assertRaisesRegex(intent_review.IntentReviewError, "evidence"):
            intent_review.review_intent(
                self.project, "Build an app", transcript, "A phone app.", False,
                self.kb, explicit_answers=[],
                run_pi=lambda *args, **kwargs: result)

    def test_evidence_quote_cannot_span_separate_user_answers(self):
        raw = report('revised', candidate='An offline CLI timer.', changes=[{
            'id': 'C1', 'issue': 'Missing constraints',
            'evidence': 'offline\nUse a CLI', 'resolution': 'Use offline CLI storage.'}],
            unresolved=[])
        candidate = intent_review.review_intent(self.project, 'Build a timer', '', 'A timer.',
            False, self.kb, explicit_answers=['Keep it offline', 'Use a CLI'],
            run_pi=Mock(side_effect=[raw, report('pass', changes=[], unresolved=[])]))
        self.assertEqual(candidate, 'A timer.')
        session = json.loads(next((self.project / '.siesta/reviews').glob('*.json')).read_text())
        self.assertEqual(session['repair_count'], 0)
        self.assertIn('evidence', session['rounds'][0]['attempts'][0]['error'])

    def test_interrupted_model_time_counts_but_time_until_resume_does_not(self):
        now = [datetime(2026, 12, 18, tzinfo=timezone.utc)]
        def interrupted(*args, **kwargs):
            now[0] += timedelta(seconds=5)
            raise KeyboardInterrupt()
        def finish(*args, **kwargs):
            now[0] += timedelta(seconds=3)
            return report('pass', changes=[], unresolved=[])
        with patch('pipeline.reviews.datetime', wraps=datetime) as clock:
            clock.now.side_effect = lambda *args: now[0]
            with self.assertRaises(KeyboardInterrupt):
                self.review(interrupted)
            now[0] += timedelta(days=2)
            self.assertEqual(self.review(finish), 'A timer.')
        session = json.loads(next((self.project / '.siesta/reviews').glob('*.json')).read_text())
        self.assertEqual(session['budget']['active_seconds'], 8)
        self.assertEqual(session['budget']['calls_used'], 2)

    def test_slow_passing_report_cannot_overrule_active_time_limit(self):
        now = [datetime(2026, 12, 18, tzinfo=timezone.utc)]
        def critic(*args, **kwargs):
            now[0] += timedelta(seconds=3601)
            return report('pass', changes=[], unresolved=[])
        with patch('pipeline.reviews.datetime', wraps=datetime) as clock:
            clock.now.side_effect = lambda *args: now[0]
            with self.assertRaisesRegex(intent_review.IntentReviewError, 'active-time budget'):
                self.review(critic)
        session = json.loads(next((self.project / '.siesta/reviews').glob('*.json')).read_text())
        self.assertEqual(session['status'], 'blocked')
        self.assertEqual(session['budget']['active_seconds'], 3601)

    def test_interrupted_repair_checks_resume_without_another_correction(self):
        raw = report('revised', candidate='A simple timer.', changes=[{
            'id': 'C1', 'issue': 'Missing scope', 'evidence': 'Build a timer',
            'resolution': 'Keep the timer simple.'}], unresolved=[])
        critic = Mock(side_effect=[raw, report('pass', changes=[], unresolved=[])])
        with patch.object(reviews.ReviewSession, 'record_check', side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self.review(critic)
        self.assertEqual(self.review(critic), 'A simple timer.')
        self.assertEqual(critic.call_count, 2)
        session = json.loads(next((self.project / '.siesta/reviews').glob('*.json')).read_text())
        self.assertEqual(session['repair_count'], 1)
        self.assertTrue(session['repairs'][0]['checks_complete'])


if __name__ == "__main__":
    unittest.main()

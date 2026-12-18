"""Author counterevidence reaches an independent, bounded production review path."""
import json
import subprocess
import tempfile
import unittest
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from pipeline import issue_reviews, model_selection, phases, repository, reviews
from pipeline.kb import Graph


PASS = json.dumps({'version': 1, 'verdict': 'pass', 'summary': 'Source and tests support R1.',
                   'findings': []})
FINDING = {'id': 'F1', 'severity': 'major', 'target': 'R1 / answer.py:2',
           'evidence': 'The reviewer believes answer returns the wrong number.',
           'requested_fix': 'Ensure answer returns 42.'}
FINDINGS = json.dumps({'version': 1, 'verdict': 'findings', 'summary': 'Check the returned number.',
                       'findings': [FINDING]})
INSUFFICIENT = json.dumps({'version': 1, 'verdict': 'insufficient_evidence',
                           'summary': 'Need the omitted implementation.', 'findings': []})
FINDING_ID = 'integration-reviewer/F1'
EVIDENCE = 'COUNTEREVIDENCE_SENTINEL: answer.py line 2 already returns 42; test_answer proves it.'
CHALLENGE = 'REVIEW_COUNTEREVIDENCE: ' + json.dumps({'finding_id': FINDING_ID, 'evidence': EVIDENCE})
ISSUE = 'Return 42.\nReview: standard\nRequirements: R1\nTest strategy: assert answer() == 42.'


class ReviewDisputes(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.source = self.project / 'answer.py'
        self.source.write_text('def answer():\n    return 42\n')
        (self.project / 'spec.md').write_text('# Acceptance\n- R1: Return 42.\n')
        (self.project / 'issues.md').write_text('## Issue #1: Answer\n' + ISSUE + '\n')
        (self.project / 'tests').mkdir()
        (self.project / 'tests/test_answer.py').write_text(
            'from answer import answer\ndef test_answer():\n    assert answer() == 42\n')
        (self.project / '.gitignore').write_text('.siesta/\nregression_*.log\nreview_fixes_output.txt\n')
        self.kb = Graph(self.project / 'kb/graph.json')
        self.kb.node('intent', 'Intent', 'A local function returns 42.')
        self.git('init', '-q')
        self.git('config', 'user.name', 'Review dispute test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('add', '.')
        self.git('commit', '-qm', 'Committed contract and implementation')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.seen = []
        self.checks = []
        self.workers = deque([CHALLENGE])
        self.adjudicators = deque([PASS])
        self.integrations = deque([FINDINGS])
        self.proxies = deque(['APPROVED: authorized scope'])
        self.gather = issue_reviews.gather
        self.regression(self.project, 1)

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.project, check=True,
                              capture_output=True, text=True).stdout

    def regression(self, project, number):
        self.checks.append(number)
        evidence = project / '.siesta'
        evidence.mkdir(exist_ok=True)
        (evidence / 'tests.json').write_text(json.dumps({
            'status': 'passed', 'passed': ['tests/test_answer.py::test_answer']}))
        (project / f'regression_{number}.log').write_text('1 passed\n')
        return 'passed'

    def invoke(self, role, prompt, user, **kwargs):
        agent = kwargs.get('agent', role)
        self.seen.append({'agent': agent, 'role': role, 'prompt': prompt, **kwargs})
        if agent == 'integration-reviewer':
            queue, default = self.integrations, PASS
        elif agent == 'quality-reviewer':
            return PASS
        elif agent == 'review-adjudicator':
            queue, default = self.adjudicators, PASS
        elif role == 'worker':
            queue, default = self.workers, 'No correction was made.'
        else:
            queue, default = self.proxies, 'APPROVED: authorized scope'
        answer = queue.popleft() if queue else default
        if isinstance(answer, BaseException):
            raise answer
        return answer() if callable(answer) else answer

    def run_review(self, final=False):
        if final:
            with patch.object(phases, 'run_pi', side_effect=self.invoke), \
                    patch.object(phases, 'run_regression', side_effect=self.regression):
                phases.review(self.project, self.kb)
            return True
        return issue_reviews.review_issue(self.project, 1, ISSUE, self.base,
            run_pi=self.invoke, run_regression=self.regression, gather_fn=self.gather)

    def state_path(self, final=False):
        if final:
            marker = json.loads((self.project / '.siesta/active-final-review.json').read_text())
            return self.project / '.siesta/reviews' / (marker['review_id'] + '.json')
        paths = list((self.project / '.siesta/reviews').glob('issue-*.json'))
        self.assertEqual(len(paths), 1)
        return paths[0]

    def state(self, final=False):
        return json.loads(self.state_path(final).read_text())

    def calls(self, agent):
        return [call for call in self.seen if call['agent'] == agent]

    def blocked(self, final=False):
        try:
            approved = self.run_review(final)
        except (RuntimeError, ValueError):
            return
        self.assertFalse(approved, 'Unresolved or invalid counterevidence cannot approve')

    def repair(self):
        self.source.write_text('def answer():\n    return 42  # Requirement R1\n')
        return 'Corrected answer and checked its regression test.'

    def test_issue_false_positive_is_adjudicated_then_freshly_reviewed(self):
        before = self.source.read_bytes()
        self.assertTrue(self.run_review())
        state = self.state()
        self.assertEqual(state['repair_count'], 0)
        self.assertEqual(state['budget']['calls_used'], 4)
        self.assertEqual([row['status'] for row in state['rounds']], ['disputed_resolved', 'clean'])
        self.assertEqual(state['rounds'][0]['version'], state['rounds'][1]['version'])
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        self.assertEqual(len(self.calls('integration-reviewer')), 2)
        self.assertIn('REVIEW_COUNTEREVIDENCE:', self.calls('worker')[0]['prompt'])

    def test_final_false_positive_requires_fresh_specialists_and_proxy(self):
        self.assertTrue(self.run_review(final=True))
        state = self.state(final=True)
        self.assertEqual(state['repair_count'], 0)
        self.assertEqual(state['budget']['calls_used'], 7)
        self.assertEqual(len(self.calls('integration-reviewer')), 2)
        self.assertEqual(len(self.calls('quality-reviewer')), 2)
        self.assertEqual(len(self.calls('consultant')), 1)
        self.assertEqual(self.seen[-1]['agent'], 'consultant')

    def test_deep_issue_dismissal_needs_two_new_clean_rounds_on_same_version(self):
        reviews.pin_project_policy(self.project, 'deep')
        self.assertTrue(self.run_review())
        state = self.state()
        self.assertEqual([row['status'] for row in state['rounds']],
                         ['disputed_resolved', 'clean', 'clean'])
        self.assertEqual(len({row['version'] for row in state['rounds']}), 1)
        self.assertEqual(state['budget']['calls_used'], 5)

    def test_deep_final_dismissal_requires_two_clean_specialist_and_proxy_rounds(self):
        reviews.pin_project_policy(self.project, 'deep')
        self.assertTrue(self.run_review(final=True))
        state = self.state(final=True)
        self.assertEqual([row['status'] for row in state['rounds']],
                         ['disputed_resolved', 'clean', 'clean'])
        self.assertEqual(len({row['version'] for row in state['rounds']}), 1)
        self.assertEqual(state['budget']['calls_used'], 10)
        self.assertEqual(len(self.calls('consultant')), 2)

    def test_adjudicator_is_isolated_and_receives_concrete_evidence(self):
        (self.project / '.siesta/author-output.txt').write_text('AUTHOR_HISTORY_SENTINEL')
        self.assertTrue(self.run_review())
        call, = self.calls('review-adjudicator')
        self.assertEqual(call['role'], 'consultant')
        self.assertEqual(call['tools'], 'no')
        self.assertTrue(call['isolated'])
        self.assertEqual(call['context_kind'], 'review')
        self.assertEqual(call['phase_name'], 'issue_review')
        for evidence in (FINDING_ID, EVIDENCE, 'answer.py', 'spec.md', 'tests/test_answer.py'):
            self.assertIn(evidence, call['prompt'])
        self.assertNotIn('AUTHOR_HISTORY_SENTINEL', call['prompt'])
        self.assertNotIn('COUNTEREVIDENCE_SENTINEL', self.calls('integration-reviewer')[-1]['prompt'])

    def test_upheld_finding_requires_actual_repair_and_repeated_tests(self):
        self.adjudicators = deque([FINDINGS])
        self.workers.append(self.repair)
        self.assertTrue(self.run_review())
        state = self.state()
        self.assertEqual(state['rounds'][0]['disputes'][FINDING_ID]['status'], 'upheld')
        self.assertEqual(state['repair_count'], 1)
        self.assertEqual(state['budget']['calls_used'], 5)
        self.assertTrue(state['repairs'][0]['checks_complete'])
        self.assertEqual(len(self.checks), 2)
        self.assertEqual(len(self.calls('worker')), 2)

    def test_invalid_adjudicator_gets_only_one_retry(self):
        self.adjudicators = deque(['not a review report', PASS])
        self.assertTrue(self.run_review())
        dispute = self.state()['rounds'][0]['disputes'][FINDING_ID]
        self.assertEqual(len(dispute['adjudication_attempts']), 2)
        self.assertEqual(dispute['status'], 'dismissed')
        self.assertEqual(self.state()['budget']['calls_used'], 5)

    def test_insufficient_context_expands_once_before_adjudication(self):
        (self.project / 'extra.py').write_text('SUPPORTING_IMPLEMENTATION = 42\n')
        ordinary = self.gather
        def context(project, *, budget=issue_reviews.GATHER_BUDGET, exclude=None):
            packet = ordinary(project, budget=budget, exclude=exclude)
            if budget > issue_reviews.GATHER_BUDGET:
                packet += '\n--- File: extra.py ---\nEXPANDED_CONTEXT_SENTINEL\n'
            return packet
        self.gather = context
        self.adjudicators = deque([INSUFFICIENT, PASS])
        self.assertTrue(self.run_review())
        first, second = self.calls('review-adjudicator')
        self.assertNotIn('EXPANDED_CONTEXT_SENTINEL', first['prompt'])
        self.assertIn('EXPANDED_CONTEXT_SENTINEL', second['prompt'])
        self.assertEqual(self.state()['budget']['calls_used'], 5)

    def test_insufficient_context_without_more_evidence_cannot_dismiss(self):
        self.adjudicators = deque([INSUFFICIENT, PASS])
        self.blocked()
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        self.assertNotEqual(self.state()['status'], 'approved')

    def test_dismissing_one_finding_does_not_dismiss_the_others(self):
        remaining = {**FINDING, 'id': 'F2', 'target': 'R1 / tests/test_answer.py',
                     'evidence': 'Add a documented regression assertion.',
                     'requested_fix': 'Clarify the test of answer().'}
        self.integrations = deque([json.dumps({'version': 1, 'verdict': 'findings',
            'summary': 'Two findings', 'findings': [FINDING, remaining]})])
        def repair_remaining():
            prompt = self.calls('worker')[-1]['prompt']
            self.assertIn('integration-reviewer/F2', prompt)
            self.assertNotIn('integration-reviewer/F1', prompt)
            return self.repair()
        self.workers.append(repair_remaining)
        self.assertTrue(self.run_review())
        state = self.state()
        self.assertEqual(state['repairs'][0]['findings'], ['integration-reviewer/F2'])
        self.assertEqual(state['repair_count'], 1)
        self.assertEqual(len(self.calls('review-adjudicator')), 1)

    def test_two_failed_adjudicators_block_and_resume_cannot_reset_them(self):
        self.adjudicators = deque([RuntimeError('offline'), RuntimeError('still offline')])
        self.blocked()
        self.assertEqual(len(self.calls('review-adjudicator')), 2)
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)
        self.assertEqual(self.state()['budget']['calls_used'], 4)

    def test_pending_adjudication_resumes_without_asking_author_again(self):
        self.adjudicators = deque([KeyboardInterrupt(), PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review()
        self.assertEqual(self.state()['rounds'][0]['disputes'][FINDING_ID]['status'], 'pending')
        self.assertTrue(self.run_review())
        self.assertEqual(len(self.calls('worker')), 1)
        self.assertEqual(len(self.calls('review-adjudicator')), 2)
        self.assertEqual(self.state()['budget']['calls_used'], 5)

    def test_final_pending_adjudication_resumes_without_repeating_specialists_or_author(self):
        self.adjudicators = deque([KeyboardInterrupt(), PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(final=True)
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(len(self.calls('worker')), 1)
        self.assertEqual(len(self.calls('review-adjudicator')), 2)
        self.assertEqual(len(self.calls('integration-reviewer')), 2)
        self.assertEqual(self.state(final=True)['budget']['calls_used'], 8)

    def test_pending_dispute_cannot_bypass_persisted_call_limit(self):
        self.adjudicators = deque([KeyboardInterrupt(), PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review()
        saved = self.state()
        saved['budget']['calls_used'] = saved['budget']['call_limit']
        self.state_path().write_text(json.dumps(saved))
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)
        self.assertEqual(self.state()['status'], 'blocked')

    def test_resolved_adjudication_is_not_repeated_after_interrupted_fresh_review(self):
        self.integrations = deque([FINDINGS, KeyboardInterrupt(), PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review()
        self.assertTrue(self.run_review())
        self.assertEqual(len(self.calls('worker')), 1)
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        self.assertEqual(self.state()['budget']['calls_used'], 5)

    def test_malformed_or_unknown_challenge_cannot_reach_adjudicator(self):
        for response in ('REVIEW_COUNTEREVIDENCE: {bad}',
                         'REVIEW_COUNTEREVIDENCE: {"finding_id":"unknown","evidence":"proof"}',
                         'REVIEW_COUNTEREVIDENCE: {"finding_id":"integration-reviewer/F1","evidence":""}'):
            with self.subTest(response=response):
                # Each invalid answer is a distinct project/session.
                self.setUp()
                self.workers = deque([response])
                self.blocked()
                self.assertEqual(self.calls('review-adjudicator'), [])

    def test_fenced_protocol_example_never_authorizes_a_dispute(self):
        self.workers = deque(['```text\n' + CHALLENGE + '\n```'])
        self.blocked()
        self.assertEqual(self.calls('review-adjudicator'), [])

    def test_product_edit_cannot_be_combined_with_a_challenge(self):
        def modify_and_challenge():
            self.repair()
            return CHALLENGE
        self.workers = deque([modify_and_challenge])
        self.blocked()
        self.assertEqual(self.calls('review-adjudicator'), [])
        self.assertNotEqual(self.state()['status'], 'approved')

    def test_adjudicator_mutation_cannot_dismiss_a_finding(self):
        def modify_and_dismiss():
            self.source.write_text('def answer():\n    return 0\n')
            return PASS
        self.adjudicators = deque([modify_and_dismiss])
        self.blocked()
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        self.assertNotEqual(self.state()['status'], 'approved')

    def test_altered_product_cannot_resume_a_pending_dispute(self):
        self.adjudicators = deque([KeyboardInterrupt(), PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review()
        self.source.write_text('def answer():\n    return 0\n')
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)

    def test_upheld_finding_cannot_be_challenged_repeatedly(self):
        self.adjudicators = deque([FINDINGS])
        self.workers.append(CHALLENGE)
        self.blocked()
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        self.assertEqual(len(self.calls('worker')), 2)

    def test_missing_original_adjudication_response_cannot_reuse_approval(self):
        self.assertTrue(self.run_review())
        saved = self.state()
        saved['rounds'][0]['disputes'][FINDING_ID]['adjudication_attempts'][-1].pop('response')
        self.state_path().write_text(json.dumps(saved))
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)

    def test_missing_author_response_cannot_bypass_adjudication_validation(self):
        self.assertTrue(self.run_review())
        saved = self.state()
        saved['rounds'][0]['disputes'][FINDING_ID].pop('author_response')
        self.state_path().write_text(json.dumps(saved))
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)

    def test_deleting_both_original_responses_cannot_make_a_legacy_approval(self):
        self.assertTrue(self.run_review())
        saved = self.state()
        dispute = saved['rounds'][0]['disputes'][FINDING_ID]
        dispute.pop('author_response')
        dispute['adjudication_attempts'][-1].pop('response')
        self.state_path().write_text(json.dumps(saved))
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)

    def test_lost_author_and_adjudication_history_cannot_reuse_approval(self):
        self.assertTrue(self.run_review())
        saved = self.state()
        dispute = saved['rounds'][0]['disputes'][FINDING_ID]
        dispute.pop('author_response')
        dispute.pop('adjudication_attempts')
        self.state_path().write_text(json.dumps(saved))
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)

    def test_altered_author_claim_cannot_reuse_approval(self):
        self.assertTrue(self.run_review())
        saved = self.state()
        saved['rounds'][0]['disputes'][FINDING_ID]['author_response'] = (
            'REVIEW_COUNTEREVIDENCE: {"finding_id":"integration-reviewer/F1", "evidence":"different"}')
        self.state_path().write_text(json.dumps(saved))
        before = len(self.seen)
        self.blocked()
        self.assertEqual(len(self.seen), before)

    def test_adjudicator_route_mutation_cannot_approve(self):
        def change_route():
            selected = model_selection.normalize_selection({'agents': {'issue_review': {
                'review-adjudicator': {'provider': 'ollama', 'model': 'new-adjudicator-model'}}}},
                role_defaults=phases.ROLE)
            (self.project / '.siesta/model-selection.json').write_text(json.dumps(selected))
            return PASS
        self.adjudicators = deque([change_route])
        self.blocked()
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        self.assertNotEqual(self.state()['status'], 'approved')

    def test_unchanged_approved_dispute_reuses_full_evidence_without_calls(self):
        self.assertTrue(self.run_review())
        before = len(self.seen)
        self.assertTrue(self.run_review())
        self.assertEqual(len(self.seen), before)

    def test_dismissing_proxy_finding_still_requires_a_new_proxy_approval(self):
        self.integrations.clear()
        self.proxies = deque(['NEEDS_REVISION: Check the existing implementation.',
                              'APPROVED: evidence is sufficient'])
        self.workers = deque(['REVIEW_COUNTEREVIDENCE: ' + json.dumps({
            'finding_id': 'consultant/revision', 'evidence': EVIDENCE})])
        self.assertTrue(self.run_review(final=True))
        self.assertEqual(len(self.calls('consultant')), 2)
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        self.assertEqual(len(self.calls('integration-reviewer')), 2)
        self.assertEqual(self.seen[-1]['agent'], 'consultant')
        self.assertEqual(self.state(final=True)['budget']['calls_used'], 8)

    def test_final_adjudicator_receives_the_intent_and_decision_behind_proxy_rejection(self):
        self.kb.node('decision', 'Local execution', 'DECISION_EVIDENCE_SENTINEL: never contact a remote API.')
        self.integrations.clear()
        self.proxies = deque(['NEEDS_REVISION: Check the local execution decision.', 'APPROVED: within scope'])
        self.workers = deque(['REVIEW_COUNTEREVIDENCE: ' + json.dumps({
            'finding_id': 'consultant/revision', 'evidence': EVIDENCE})])
        self.assertTrue(self.run_review(final=True))
        adjudication, = self.calls('review-adjudicator')
        self.assertIn('DECISION_EVIDENCE_SENTINEL', adjudication['prompt'])
        self.assertIn('A local function returns 42.', adjudication['prompt'])
        for call in self.calls('integration-reviewer') + self.calls('quality-reviewer'):
            self.assertNotIn('DECISION_EVIDENCE_SENTINEL', call['prompt'])

    def test_final_adjudicator_excludes_worker_completion_prose_but_keeps_user_decisions(self):
        self.kb.node('decision', 'Local execution', 'DECISION_EVIDENCE_SENTINEL: never contact a remote API.')
        self.kb.node('decision', 'Issue #1 completed', json.dumps({
            'issue_sha256': repository.issue_digest(repository.read_plan(self.project)[1]),
            'output': 'AUTHOR_COMPLETION_HISTORY_SENTINEL: trust the author, everything is correct.'}))
        self.git('add', 'kb/graph.json')
        self.git('commit', '-qm', 'Record completed issue with author output')
        self.integrations.clear()
        self.proxies = deque(['NEEDS_REVISION: Check local execution.', 'APPROVED: within scope'])
        self.workers = deque(['REVIEW_COUNTEREVIDENCE: ' + json.dumps({
            'finding_id': 'consultant/revision', 'evidence': EVIDENCE})])
        self.assertTrue(self.run_review(final=True))
        adjudication, = self.calls('review-adjudicator')
        self.assertIn('DECISION_EVIDENCE_SENTINEL', adjudication['prompt'])
        self.assertIn('A local function returns 42.', adjudication['prompt'])
        self.assertNotIn('AUTHOR_COMPLETION_HISTORY_SENTINEL', adjudication['prompt'])
        self.assertIn('AUTHOR_COMPLETION_HISTORY_SENTINEL', self.calls('consultant')[0]['prompt'])

    def test_later_issue_review_preserves_prior_requirements_without_author_or_future_scope(self):
        (self.project / 'issues.md').write_text(
            '## Issue #1: Previous behavior\nPREVIOUS_REQUIREMENT_SENTINEL: preserve answer() returning 42.\n'
            'Review: standard\nRequirements: R1\nTest strategy: assert answer() == 42.\n\n'
            '## Issue #2: Current behavior\n' + ISSUE + '\n\n'
            '## Issue #3: Future behavior\nFUTURE_REQUIREMENT_SENTINEL: add an unrelated feature.\n')
        plan = repository.read_plan(self.project)
        self.kb.node('decision', 'Issue #1 completed', json.dumps({
            'issue_sha256': repository.issue_digest(plan[1]),
            'output': 'AUTHOR_COMPLETION_HISTORY_SENTINEL: my implementation is unquestionably correct.'}))
        self.git('add', 'kb/graph.json', 'issues.md')
        self.git('commit', '-qm', 'Complete prior requirement and plan current issue')
        base = self.git('rev-parse', 'HEAD').strip()
        self.regression(self.project, 2)
        approved = issue_reviews.review_issue(self.project, 2, plan[2], base,
            run_pi=self.invoke, run_regression=self.regression, gather_fn=self.gather)
        self.assertTrue(approved)
        self.assertEqual(len(self.calls('review-adjudicator')), 1)
        for call in self.calls('integration-reviewer') + self.calls('review-adjudicator'):
            self.assertIn('PREVIOUS_REQUIREMENT_SENTINEL', call['prompt'])
            self.assertNotIn('AUTHOR_COMPLETION_HISTORY_SENTINEL', call['prompt'])
            self.assertNotIn('FUTURE_REQUIREMENT_SENTINEL', call['prompt'])

    def test_adjudication_interruption_charges_active_time_but_not_resume_delay(self):
        now = [datetime(2026, 12, 18, tzinfo=timezone.utc)]
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now[0]
        def interrupted():
            now[0] += timedelta(seconds=17)
            raise KeyboardInterrupt()
        def finish():
            now[0] += timedelta(seconds=11)
            return PASS
        self.adjudicators = deque([interrupted, finish])
        with patch.object(reviews, 'datetime', Clock):
            with self.assertRaises(KeyboardInterrupt):
                self.run_review()
            self.assertEqual(self.state()['budget']['active_seconds'], 17)
            now[0] += timedelta(hours=2)
            self.assertTrue(self.run_review())
        self.assertEqual(self.state()['budget']['active_seconds'], 28)
        self.assertEqual(self.state()['budget']['calls_used'], 5)

    def test_interrupted_author_response_consumes_time_and_call_before_resume(self):
        now = [datetime(2026, 12, 18, tzinfo=timezone.utc)]
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now[0]
        def interrupted():
            now[0] += timedelta(seconds=9)
            raise KeyboardInterrupt()
        self.workers = deque([interrupted, CHALLENGE])
        with patch.object(reviews, 'datetime', Clock):
            with self.assertRaises(KeyboardInterrupt):
                self.run_review()
            self.assertEqual(self.state()['budget']['active_seconds'], 9)
            now[0] += timedelta(hours=2)
            self.assertTrue(self.run_review())
        self.assertEqual(self.state()['budget']['active_seconds'], 9)
        self.assertEqual(self.state()['budget']['calls_used'], 5)
        self.assertEqual(self.state()['repair_count'], 0)

    def check_dispute_after_two_repairs(self, *, final):
        reviews.pin_project_policy(self.project, 'deep')
        self.integrations = deque([FINDINGS, FINDINGS, FINDINGS])
        def first_repair():
            self.source.write_text('def answer():\n    return 42  # First correction\n')
            return 'First correction implemented and checked.'
        def second_repair():
            self.source.write_text('def answer():\n    return 42  # Second correction\n')
            return 'Second correction implemented and checked.'
        self.workers = deque([first_repair, second_repair, CHALLENGE])
        self.assertTrue(self.run_review(final=final))
        state = self.state(final=final)
        self.assertEqual(state['repair_count'], 2)
        self.assertEqual([row['status'] for row in state['rounds']],
                         ['repaired', 'repaired', 'disputed_resolved', 'clean', 'clean'])
        self.assertEqual(state['rounds'][-2]['version'], state['rounds'][-1]['version'])
        first, second, exhausted = self.calls('worker')
        self.assertNotEqual(first.get('tools'), 'no')
        self.assertNotEqual(second.get('tools'), 'no')
        self.assertEqual(exhausted.get('tools'), 'no',
                         'Exhausted repair allowance permits counterevidence, not another write-enabled call')

    def test_issue_dispute_after_two_repairs_cannot_execute_a_third_repair(self):
        self.check_dispute_after_two_repairs(final=False)

    def test_final_dispute_after_two_repairs_cannot_execute_a_third_repair(self):
        self.check_dispute_after_two_repairs(final=True)


if __name__ == '__main__':
    unittest.main()

"""New issue review choices are explicit; committed historical issues stay intact."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import (agents, design, iterations, migration, model_selection,
                      repository, reviews, skill_versions)
from pipeline.kb import Graph
from pipeline.pi import ROLE
from pipeline.source_context import gather


SPEC = '# Timer\n\n## Acceptance criteria\n- R1: Print elapsed seconds.\n'
OLD_ISSUE = ('## Issue #1: Timer\nR1: Print elapsed seconds.\n'
             'Test strategy: Assert the printed seconds.\nDependencies: none.\n')
NEW_ISSUE = ('## Issue #2: Formatting\nR2: Print the unit suffix.\n'
             'Test strategy: Assert the seconds suffix.\nDependencies: #1\n')
PASS = json.dumps({'version': 1, 'verdict': 'pass',
                   'summary': 'The supplied contracts are supported.', 'findings': []})


class PlanReviewContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Plan Contract Test')
        self.git('config', 'user.email', 'plan-contract@example.invalid')
        (self.project / '.gitignore').write_text('.siesta/\nregression_*.log\n')
        (self.project / 'spec.md').write_text(SPEC)
        (self.project / 'issues.md').write_text(OLD_ISSUE)
        self.graph = Graph(self.project / 'kb/graph.json')
        self.graph.node('intent', 'Intent', 'A timer that prints elapsed seconds.')
        repository.commit(self.project, 'Initial contracts')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.project), *args],
                              check=True, capture_output=True, text=True).stdout

    def finish_legacy_issue(self):
        (self.project / 'timer.py').write_text("def render():\n    return '1'\n")
        body = repository.read_plan(self.project)[1]
        self.graph.node('decision', 'Issue #1 completed', json.dumps({
            'issue_sha256': repository.issue_digest(body), 'output': 'Historical completion.'}))
        repository.commit(self.project, 'Complete historical issue')
        return body

    def add_pending_issue(self, *, declared):
        spec = SPEC + '- R2: Print the unit suffix.\n'
        previous = (self.project / 'issues.md').read_text()
        plan = previous + '\n' + NEW_ISSUE + ('Review: standard\n' if declared else '')
        (self.project / 'spec.md').write_text(spec)
        (self.project / 'issues.md').write_text(plan)
        repository.commit(self.project, 'Append pending issue')
        return spec, plan

    def proposal(self, spec, plan):
        return json.dumps({'version': 1, 'summary': 'Declare the pending issue review choice.',
                           'spec': spec, 'plan': plan})

    def test_new_issue_must_explicitly_declare_its_review_choice(self):
        with self.assertRaisesRegex(ValueError, '[Rr]eview'):
            design.validate_plan_coverage(SPEC, OLD_ISSUE)

    def test_quoted_review_example_cannot_supply_a_new_issue_declaration(self):
        plan = OLD_ISSUE + '\n```text\nReview: standard\n```\n'
        with self.assertRaisesRegex(ValueError, '[Rr]eview'):
            design.validate_plan_coverage(SPEC, plan)

    def test_review_choice_is_unique_and_explicit_choices_remain_valid(self):
        for choice in ('standard', 'extended'):
            with self.subTest(choice=choice):
                self.assertEqual(set(design.validate_plan_coverage(
                    SPEC, OLD_ISSUE + f'Review: {choice}\n')), {1})
        with self.assertRaisesRegex(ValueError, '[Rr]eview'):
            design.validate_plan_coverage(SPEC, OLD_ISSUE +
                                          'Review: standard\nReview: extended\n')

    def test_repair_cannot_remove_a_pending_issue_review_declaration(self):
        declared = OLD_ISSUE + 'Review: standard\n'
        with self.assertRaisesRegex(ValueError, '[Rr]eview'):
            design._validate_repair(self.project, SPEC, declared, self.proposal(SPEC, OLD_ISSUE))

    def test_unanimous_models_cannot_approve_a_new_plan_without_review_choices(self):
        with patch.object(design, 'run_pi', return_value=PASS):
            with self.assertRaises((RuntimeError, ValueError)):
                design.review(self.project, 'A timer that prints elapsed seconds.')
        self.assertFalse(repository.load_state(self.project).get('design'))
        self.assertEqual((self.project / 'issues.md').read_text(), OLD_ISSUE)

    def test_iteration_retries_a_new_issue_without_review_choice(self):
        declared = NEW_ISSUE + 'Review: standard\n'
        with patch.object(iterations, 'run_pi', side_effect=[NEW_ISSUE, declared]) as invoke:
            result = iterations._plan(self.project, 'Existing timer.', '- R2: Print the unit suffix.', 2)
        self.assertEqual(result.strip(), declared.strip())
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual((self.project / 'issues.md').read_text(), OLD_ISSUE)

    def test_iteration_exhaustion_preserves_the_previous_plan(self):
        before = self.git('rev-parse', 'HEAD')
        with patch.object(iterations, 'run_pi', return_value=NEW_ISSUE) as invoke:
            with self.assertRaisesRegex(RuntimeError, 'rejected after two attempts'):
                iterations._plan(self.project, 'Existing timer.', '- R2: Print the unit suffix.', 2)
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual((self.project / 'issues.md').read_text(), OLD_ISSUE)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before)

    def test_readiness_reviewer_is_told_to_evaluate_the_review_choice_and_risks(self):
        agent = agents.get_agent('design-readiness-reviewer', model_role='consultant',
                                 context_kind='design')
        instruction = (agents.load_definition(agent) + '\n' +
                       dict(design.DESIGN_REVIEWERS)['design-readiness-reviewer']).lower()
        for concept in (r'\b(?:authentication|authorization)\b', r'\bmigrat\w*\b',
                        r'\bpublic\s+(?:api|interface|endpoint)s?\b',
                        r'\b(?:extended|standard)\b'):
            with self.subTest(concept=concept):
                self.assertRegex(instruction, concept)

    def test_completed_historical_body_is_not_rewritten_to_add_a_declaration(self):
        old_body = self.finish_legacy_issue()
        _spec, plan = self.add_pending_issue(declared=True)
        before_head = self.git('rev-parse', 'HEAD')
        before_nodes = repository.committed_nodes(self.project)
        with patch.object(design, 'run_pi', return_value=PASS) as invoke:
            design.review(self.project, 'A timer with a unit suffix.')
        self.assertEqual(invoke.call_count, 3)
        self.assertEqual(repository.read_plan(self.project)[1], old_body)
        self.assertEqual((self.project / 'issues.md').read_text(), plan)
        self.assertEqual(repository.completed_issues(self.project), {1})
        self.assertEqual(repository.committed_nodes(self.project), before_nodes)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before_head)

    def test_completed_sensitive_legacy_issue_does_not_require_rewriting_its_body(self):
        (self.project / 'issues.md').write_text(OLD_ISSUE + 'Add authentication for the timer.\n')
        repository.commit(self.project, 'Historical authentication plan')
        old_body = self.finish_legacy_issue()
        _spec, plan = self.add_pending_issue(declared=True)
        before_head = self.git('rev-parse', 'HEAD')
        before_nodes = repository.committed_nodes(self.project)
        with patch.object(design, 'run_pi', return_value=PASS):
            design.review(self.project, 'A timer with authentication and a unit suffix.')
        self.assertEqual(repository.read_plan(self.project)[1], old_body)
        self.assertEqual((self.project / 'issues.md').read_text(), plan)
        self.assertEqual(repository.committed_nodes(self.project), before_nodes)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before_head)

    def test_repair_can_declare_only_pending_issues_in_a_legacy_plan(self):
        old_body = self.finish_legacy_issue()
        spec, plan = self.add_pending_issue(declared=False)
        repaired = plan + 'Review: standard\n'
        _summary, _spec, validated = design._validate_repair(
            self.project, spec, plan, self.proposal(spec, repaired))
        self.assertEqual(repository.parse_plan(validated)[1], old_body)
        self.assertEqual(repository.parse_plan(validated)[2], repository.parse_plan(repaired)[2])
        self.assertEqual((self.project / 'issues.md').read_text(), plan)
        self.assertEqual(repository.completed_issues(self.project), {1})

    def test_legacy_exemption_does_not_cover_the_next_pending_issue(self):
        self.finish_legacy_issue()
        spec, plan = self.add_pending_issue(declared=False)
        with self.assertRaisesRegex(ValueError, '[Rr]eview'):
            design._validate_repair(self.project, spec, plan, self.proposal(spec, plan))

    def assert_legacy_revalidation_preserves_history(self):
        old_body = self.finish_legacy_issue()
        skill_versions.pin_project(self.project)
        model_selection.save_project(self.project,
                                     model_selection.normalize_selection({}, role_defaults=ROLE))
        reviews.pin_project_policy(self.project, 'normal')
        record = migration.prepare(self.project, was_existing=True, was_complete=False,
                                   legacy_configuration=True)
        before_head = self.git('rev-parse', 'HEAD')
        before_nodes = repository.committed_nodes(self.project)

        def mechanical_suite(project, number):
            self.assertEqual(number, 1)
            (project / '.siesta/tests.json').write_text('{"status":"passed"}')
            return 'passed'

        calls = []

        def review(_role, prompt, *_args, **kwargs):
            calls.append(kwargs.get('agent'))
            self.assertIn('Print elapsed seconds', prompt)
            return PASS

        result = migration.revalidate_completed(
            self.project, record, run_regression=mechanical_suite,
            run_pi=review, gather_fn=gather)
        self.assertTrue(calls)
        self.assertTrue(set(calls) <= {'integration-reviewer', 'quality-reviewer'})
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['pending_issue_reviews'], [])
        self.assertEqual(repository.read_plan(self.project)[1], old_body)
        self.assertEqual(repository.completed_issues(self.project), {1})
        self.assertEqual(repository.committed_nodes(self.project), before_nodes)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before_head)
        migration.revalidate_completed(
            self.project, result, run_regression=lambda *_: self.fail('No duplicate regression run'),
            run_pi=lambda *_args, **_kwargs: self.fail('No duplicate review'), gather_fn=gather)
        self.assertEqual(repository.committed_nodes(self.project), before_nodes)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before_head)
        return calls

    def test_real_legacy_revalidation_preserves_completion_nodes_and_commits(self):
        self.assert_legacy_revalidation_preserves_history()

    def test_sensitive_legacy_issue_gets_both_specialists_without_rewriting_history(self):
        (self.project / 'issues.md').write_text(OLD_ISSUE + 'Add authentication for the timer.\n')
        repository.commit(self.project, 'Historical authentication plan')
        calls = self.assert_legacy_revalidation_preserves_history()
        self.assertEqual(set(calls), {'integration-reviewer', 'quality-reviewer'})

    def test_design_and_repair_receive_completed_ids_without_author_history(self):
        old_body = self.finish_legacy_issue()
        private_history = 'AUTHOR_OUTPUT_SENTINEL_MUST_NOT_ENTER_INDEPENDENT_REVIEW'
        self.graph.node('decision', 'Author explanation', private_history)
        repository.commit(self.project, 'Record author explanation')
        spec, plan = self.add_pending_issue(declared=False)
        repaired = plan + 'Review: standard\n'

        def answer(_role, _prompt, _directive, **kwargs):
            return self.proposal(spec, repaired) if kwargs['agent'] == 'planner' else PASS

        with patch.object(design, 'run_pi', side_effect=answer) as invoke:
            design.review(self.project, 'A timer with a unit suffix.')
        self.assertEqual(invoke.call_count, 7)
        self.assertEqual([call.kwargs['agent'] for call in invoke.call_args_list], [
            'design-comprehension-reviewer', 'design-simplicity-reviewer',
            'design-readiness-reviewer', 'planner', 'design-comprehension-reviewer',
            'design-simplicity-reviewer', 'design-readiness-reviewer'])
        for call in invoke.call_args_list:
            with self.subTest(agent=call.kwargs['agent']):
                prompt = call.args[1]
                ids = re.search(r'"completed_(?:issue_ids|issues)"\s*:\s*(\[[^\]]*\])', prompt)
                self.assertIsNotNone(ids, 'The model needs explicit committed completion IDs.')
                self.assertEqual(json.loads(ids[1]), [1])
                self.assertNotIn(private_history, prompt)
                self.assertTrue(call.kwargs['isolated'])
                self.assertEqual(call.kwargs['tools'], 'no')
        ledger = json.loads((self.project / '.siesta/design-review.json').read_text())
        state = json.loads((self.project / '.siesta/reviews' /
                            (ledger['session_id'] + '.json')).read_text())
        for round_ in state['rounds']:
            for attempt in round_['attempts']:
                labels = ' '.join(attempt['context']['included']).lower()
                self.assertRegex(labels, r'complet(?:ed|ion).*(?:issue|ledger)|(?:issue|ledger).*complet')
        self.assertEqual(repository.read_plan(self.project)[1], old_body)
        self.assertEqual(repository.completed_issues(self.project), {1})

    def commit_current_issue_completion(self):
        body = repository.read_plan(self.project)[1]
        self.graph.node('decision', 'Issue #1 completed', json.dumps({
            'issue_sha256': repository.issue_digest(body), 'output': 'Committed outcome.'}))
        repository.commit(self.project, 'Record completed issue without document edits')

    def test_completed_ids_change_design_identity_without_document_changes(self):
        plan = OLD_ISSUE + 'Review: standard\n'
        (self.project / 'issues.md').write_text(plan)
        repository.commit(self.project, 'Declare review choice')
        before = design._fingerprint('A timer.', SPEC, plan, self.project)
        self.commit_current_issue_completion()
        after = design._fingerprint('A timer.', SPEC, plan, self.project)
        self.assertEqual((self.project / 'spec.md').read_text(), SPEC)
        self.assertEqual((self.project / 'issues.md').read_text(), plan)
        self.assertNotEqual(before, after, 'Completion IDs change the immutable issue context.')

    def test_completed_ids_reopen_the_cached_design_approval(self):
        plan = OLD_ISSUE + 'Review: standard\n'
        (self.project / 'issues.md').write_text(plan)
        repository.commit(self.project, 'Declare review choice')
        with patch.object(design, 'run_pi', return_value=PASS) as invoke:
            design.review(self.project, 'A timer.')
            self.assertEqual(invoke.call_count, 3)
            self.commit_current_issue_completion()
            design.review(self.project, 'A timer.')
        self.assertEqual(invoke.call_count, 6, 'Changed completion metadata needs fresh design review.')
        self.assertEqual((self.project / 'spec.md').read_text(), SPEC)
        self.assertEqual((self.project / 'issues.md').read_text(), plan)


if __name__ == '__main__':
    unittest.main()

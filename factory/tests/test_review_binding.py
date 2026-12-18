"""Issue and final approvals require unchanged inputs and durable review evidence."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pipeline import agents, issue_reviews, migration, model_selection, phases, repository, reviews, skill_versions
from pipeline.kb import Graph


PASS = json.dumps({'version': 1, 'verdict': 'pass',
                   'summary': 'The supplied code and tests satisfy R1.', 'findings': []})
ISSUE = 'Return the answer.\nReview: standard\nRequirements: R1\nAdd a test for answer().'


class ReviewBindingTest(unittest.TestCase):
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
            'from answer import answer\n\ndef test_answer():\n    assert answer() == 42\n')
        (self.project / '.gitignore').write_text('.siesta/\nregression_*.log\n')
        self.kb = Graph(self.project / 'kb/graph.json')
        self.kb.node('intent', 'Provide an answer', 'A local function should return 42.')
        self.git('init', '-q')
        self.git('config', 'user.name', 'Review binding test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('add', '.')
        self.git('commit', '-qm', 'Initial committed contract and implementation')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.regression(self.project, 1)

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.project, check=True,
                              capture_output=True, text=True).stdout

    def regression(self, project, number):
        evidence = project / '.siesta'
        evidence.mkdir(exist_ok=True)
        (evidence / 'tests.json').write_text(json.dumps({
            'status': 'passed', 'passed': ['tests/test_answer.py::test_answer']}))
        (project / f'regression_{number}.log').write_text('1 passed in 0.01s\n')
        return 'passed'

    def answer(self, _role, _body, _user, **kwargs):
        return PASS if kwargs.get('agent') in phases.REVIEWERS else 'APPROVED: within scope'

    def final_review(self, invoke):
        with patch.object(phases, 'run_pi', side_effect=invoke), \
                patch.object(phases, 'run_regression', side_effect=self.regression):
            phases.review(self.project, self.kb)

    def issue_review(self, invoke):
        return issue_reviews.review_issue(self.project, 1, ISSUE, self.base,
            run_pi=invoke, run_regression=self.regression)

    def reject_final(self, invoke):
        with self.assertRaises((RuntimeError, ValueError)):
            self.final_review(invoke)

    def reject_issue(self, invoke):
        try:
            approved = self.issue_review(invoke)
        except (RuntimeError, ValueError):
            return
        self.assertFalse(approved, 'A changed or unproven issue must not be approved')

    def final_session(self):
        marker = json.loads((self.project / '.siesta/active-final-review.json').read_text())
        return self.project / '.siesta/reviews' / (marker['review_id'] + '.json')

    def issue_session(self):
        paths = list((self.project / '.siesta/reviews').glob('issue-*.json'))
        self.assertEqual(len(paths), 1)
        return paths[0]

    def change_route(self, phase):
        # An external configuration edit during the call; the active run must
        # not silently adopt it as part of the reviewed input snapshot.
        selected = model_selection.normalize_selection({'phases': {phase: {
            'model': 'changed-during-review', 'provider': 'ollama'}}}, role_defaults=phases.ROLE)
        (self.project / '.siesta/model-selection.json').write_text(json.dumps(selected))

    def test_unchanged_final_review_and_resume_keep_the_original_approval(self):
        invoke = Mock(side_effect=self.answer)
        self.final_review(invoke)
        self.assertEqual(invoke.call_count, 3)
        self.final_review(invoke)
        self.assertEqual(invoke.call_count, 3)

    def test_unchanged_issue_review_and_resume_keep_the_original_approval(self):
        invoke = Mock(return_value=PASS)
        self.assertTrue(self.issue_review(invoke))
        self.assertTrue(self.issue_review(invoke))
        invoke.assert_called_once()

    def test_deep_policy_requires_two_current_clean_rounds(self):
        reviews.pin_project_policy(self.project, 'deep')
        invoke = Mock(side_effect=self.answer)
        self.final_review(invoke)
        self.assertEqual(invoke.call_count, 6)
        issue_invoke = Mock(return_value=PASS)
        self.assertTrue(self.issue_review(issue_invoke))
        self.assertEqual(issue_invoke.call_count, 2)

    def test_final_specialist_source_mutation_cannot_reach_proxy_approval(self):
        calls = []
        changed = 'def answer():\n    return 7\n'
        def invoke(role, body, user, **kwargs):
            calls.append(kwargs.get('agent', 'proxy'))
            if len(calls) == 1:
                self.source.write_text(changed)
            return self.answer(role, body, user, **kwargs)
        self.reject_final(invoke)
        self.assertNotIn('proxy', calls)
        self.assertEqual(self.source.read_text(), changed)

    def test_issue_reviewer_source_mutation_cannot_approve(self):
        changed = 'def answer():\n    return 7\n'
        def invoke(*_args, **_kwargs):
            self.source.write_text(changed)
            return PASS
        self.reject_issue(invoke)
        self.assertEqual(self.source.read_text(), changed)

    def test_final_specialist_route_mutation_cannot_reach_proxy(self):
        calls = []
        def invoke(role, body, user, **kwargs):
            calls.append(kwargs.get('agent', 'proxy'))
            self.change_route('review')
            return self.answer(role, body, user, **kwargs)
        self.reject_final(invoke)
        self.assertNotIn('proxy', calls)

    def test_issue_reviewer_route_mutation_cannot_approve(self):
        def invoke(*_args, **_kwargs):
            self.change_route('issue_review')
            return PASS
        self.reject_issue(invoke)

    def test_issue_reviewer_definition_mutation_cannot_approve(self):
        original = agents.load_definition
        changed = [False]
        def definition(agent):
            return original(agent) + ('\nChanged review contract.\n' if changed[0] else '')
        def invoke(*_args, **_kwargs):
            changed[0] = True
            return PASS
        with patch.object(agents, 'load_definition', side_effect=definition):
            self.reject_issue(invoke)

    def test_final_proxy_source_mutation_cannot_approve(self):
        changed = 'def answer():\n    return 7\n'
        def invoke(role, body, user, **kwargs):
            if kwargs.get('agent') not in phases.REVIEWERS:
                self.source.write_text(changed)
            return self.answer(role, body, user, **kwargs)
        self.reject_final(invoke)
        self.assertEqual(self.source.read_text(), changed)

    def test_final_proxy_route_mutation_cannot_approve(self):
        def invoke(role, body, user, **kwargs):
            if kwargs.get('agent') not in phases.REVIEWERS:
                self.change_route('review')
            return self.answer(role, body, user, **kwargs)
        self.reject_final(invoke)

    def test_missing_referenced_final_session_does_not_reset_attempts(self):
        with self.assertRaises(KeyboardInterrupt):
            self.final_review(Mock(side_effect=KeyboardInterrupt()))
        self.final_session().unlink()
        invoke = Mock(side_effect=self.answer)
        self.reject_final(invoke)
        invoke.assert_not_called()

    def test_cached_final_approval_requires_original_specialist_responses(self):
        self.final_review(self.answer)
        path = self.final_session()
        saved = json.loads(path.read_text())
        for attempt in saved['rounds'][-1]['attempts']:
            attempt.pop('response', None)
        path.write_text(json.dumps(saved))
        invoke = Mock(side_effect=self.answer)
        self.reject_final(invoke)
        invoke.assert_not_called()

    def test_cached_final_approval_requires_both_specialist_reports(self):
        self.final_review(self.answer)
        path = self.final_session()
        saved = json.loads(path.read_text())
        saved['rounds'][-1]['reviewer_reports'].pop('quality-reviewer')
        path.write_text(json.dumps(saved))
        invoke = Mock(side_effect=self.answer)
        self.reject_final(invoke)
        invoke.assert_not_called()

    def test_cached_final_approval_requires_the_proxy_decision(self):
        self.final_review(self.answer)
        path = self.final_session()
        saved = json.loads(path.read_text())
        saved['rounds'][-1].pop('external_decision', None)
        path.write_text(json.dumps(saved))
        invoke = Mock(side_effect=self.answer)
        self.reject_final(invoke)
        invoke.assert_not_called()

    def test_cached_issue_approval_requires_original_review_response(self):
        self.assertTrue(self.issue_review(Mock(return_value=PASS)))
        path = self.issue_session()
        saved = json.loads(path.read_text())
        saved['rounds'][-1]['attempts'][0].pop('response')
        path.write_text(json.dumps(saved))
        invoke = Mock(return_value=PASS)
        self.reject_issue(invoke)
        invoke.assert_not_called()

    def test_deleted_issue_session_does_not_reset_reserved_attempts(self):
        with self.assertRaises(KeyboardInterrupt):
            self.issue_review(Mock(side_effect=KeyboardInterrupt()))
        self.issue_session().unlink()
        invoke = Mock(return_value=PASS)
        self.reject_issue(invoke)
        invoke.assert_not_called()

    def change_worker_route(self, phase):
        selected = model_selection.normalize_selection({'agents': {phase: {'worker': {
            'model': 'different-repair-model', 'provider': 'ollama'}}}}, role_defaults=phases.ROLE)
        (self.project / '.siesta/model-selection.json').write_text(json.dumps(selected))

    def test_final_configuration_binds_the_worker_repair_route(self):
        before = phases._review_configuration(self.project)
        self.change_worker_route('review')
        self.assertNotEqual(phases._review_configuration(self.project), before)

    def test_issue_configuration_binds_the_worker_repair_route(self):
        reviewers = ('integration-reviewer',)
        before = issue_reviews._issue_review_configuration(self.project, 1, ISSUE, reviewers)
        self.change_worker_route('issue_review')
        self.assertNotEqual(issue_reviews._issue_review_configuration(
            self.project, 1, ISSUE, reviewers), before)

    def test_issue_configuration_binds_the_project_review_policy(self):
        reviewers = ('integration-reviewer',)
        before = issue_reviews._issue_review_configuration(self.project, 1, ISSUE, reviewers)
        reviews.pin_project_policy(self.project, 'deep')
        self.assertNotEqual(issue_reviews._issue_review_configuration(
            self.project, 1, ISSUE, reviewers), before)

    def pinned_proxy(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        factory = Path(temporary.name) / 'factory-skills'
        adapted = Path(temporary.name) / 'adapted-skills'
        skill = factory / 'human-proxy'
        skill.mkdir(parents=True)
        adapted.mkdir()
        active = skill / 'SKILL.md'
        active.write_text('---\nname: human-proxy\n---\nPINNED_PROXY_APPROVAL_RULES\n')
        roots = {'factory': factory, 'adapted': adapted}
        skill_versions.pin_project(self.project, roots=roots)
        for replacement in (patch.object(phases, 'FACTORY_SKILLS', factory),
                            patch.object(skill_versions, 'source_roots', return_value=roots)):
            replacement.start()
            self.addCleanup(replacement.stop)
        return active

    def test_final_configuration_uses_pinned_proxy_instructions(self):
        active = self.pinned_proxy()
        before = phases._review_configuration(self.project)
        active.write_text('---\nname: human-proxy\n---\nCHANGED_FOR_FUTURE_PROJECTS\n')
        self.assertEqual(phases._review_configuration(self.project), before)

    def test_changed_live_proxy_skill_does_not_rereview_pinned_project(self):
        active = self.pinned_proxy()
        def answer(role, body, user, **kwargs):
            if kwargs.get('agent') not in phases.REVIEWERS:
                paths = skill_versions.resolve_paths(self.project, kwargs['skills'])
                self.assertIn('PINNED_PROXY_APPROVAL_RULES', (paths[0] / 'SKILL.md').read_text())
            return self.answer(role, body, user, **kwargs)
        invoke = Mock(side_effect=answer)
        self.final_review(invoke)
        self.assertEqual(invoke.call_count, 3)
        active.write_text('---\nname: human-proxy\n---\nCHANGED_FOR_FUTURE_PROJECTS\n')
        self.final_review(invoke)
        self.assertEqual(invoke.call_count, 3)

    def test_missing_pinned_proxy_instructions_cannot_reuse_approval(self):
        self.pinned_proxy()
        self.final_review(self.answer)
        (self.project / '.siesta/skills/factory/human-proxy/SKILL.md').unlink()
        invoke = Mock(side_effect=self.answer)
        self.reject_final(invoke)
        invoke.assert_not_called()

    def require_fresh_final_review(self, mutate):
        invoke = Mock(side_effect=self.answer)
        self.final_review(invoke)
        self.assertEqual(invoke.call_count, 3)
        mutate()
        try:
            self.final_review(invoke)
        except (RuntimeError, ValueError):
            return  # Failing closed is valid; silently reusing approval is not.
        self.assertEqual(invoke.call_count, 6, 'Changed approval inputs need both specialists and proxy again')

    def test_executable_mode_change_invalidates_cached_final_approval(self):
        self.require_fresh_final_review(lambda: self.source.chmod(0o755))

    def test_symlink_target_change_invalidates_cached_final_approval(self):
        linked = self.project / 'linked_answer.py'
        linked.symlink_to('answer.py')
        self.git('add', 'linked_answer.py')
        self.git('commit', '-qm', 'Add a linked entry point')
        def replace_link():
            linked.unlink()
            linked.symlink_to('tests/test_answer.py')
        self.require_fresh_final_review(replace_link)
        self.assertEqual(linked.readlink(), Path('tests/test_answer.py'))

    def test_intent_change_invalidates_cached_final_approval(self):
        intent = self.kb.query('intent')[0]
        self.require_fresh_final_review(lambda: self.kb.update_detail(
            intent['id'], 'Return 42 and never make a network request.'))

    def test_decision_change_invalidates_cached_final_approval(self):
        self.require_fresh_final_review(lambda: self.kb.node(
            'decision', 'Preserve the stable function name', 'Callers rely on answer(); do not rename it.'))

    def test_migration_cannot_accept_issue_approval_without_its_original_response(self):
        issue = repository.read_plan(self.project)[1]
        self.assertTrue(issue_reviews.review_issue(self.project, 1, issue, self.base,
            run_pi=Mock(return_value=PASS), run_regression=self.regression))
        self.kb.node('decision', 'Issue #1 completed', json.dumps({
            'issue_sha256': repository.issue_digest(issue), 'output': 'Implemented and reviewed.'}))
        self.git('add', 'kb/graph.json')
        self.git('commit', '-qm', 'Record reviewed issue completion')
        self.assertTrue(migration._approved_issue_review(self.project, 1))
        path = self.issue_session()
        saved = json.loads(path.read_text())
        saved['rounds'][-1]['attempts'][0].pop('response')
        path.write_text(json.dumps(saved))
        try:
            approved = migration._approved_issue_review(self.project, 1)
        except (RuntimeError, ValueError):
            return
        self.assertFalse(approved, 'Migration must not trust a summary without original review evidence')

    def test_missing_final_pointer_cannot_grant_a_new_review_budget(self):
        with self.assertRaises(KeyboardInterrupt):
            self.final_review(Mock(side_effect=KeyboardInterrupt()))
        original = self.final_session()
        (self.project / '.siesta/active-final-review.json').unlink()
        invoke = Mock(side_effect=self.answer)
        try:
            self.final_review(invoke)
        except (RuntimeError, ValueError):
            return
        self.assertEqual(self.final_session(), original, 'Recovery must preserve the interrupted review session')
        saved = json.loads(original.read_text())
        self.assertEqual(saved['budget']['calls_used'], 4,
                         'The interrupted first attempt still consumes its original budget')


if __name__ == '__main__':
    unittest.main()

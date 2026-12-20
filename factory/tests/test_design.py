"""Independent review gates reject unsupported claims before delivery."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import design, design_session, model_selection, pi, repository, reviews


SPEC = '# Timer\n\n## Acceptance criteria\n- R1: Print elapsed seconds.\n'
PASS = json.dumps({'version': 1, 'verdict': 'pass', 'summary': 'Supported', 'findings': []})


def finding(message):
    return json.dumps({'version': 1, 'verdict': 'findings', 'summary': message,
                      'findings': [{'id': 'F1', 'severity': 'major', 'target': 'R1 / issues.md',
                                    'evidence': message, 'requested_fix': message}]})


class DesignGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.proj = Path(self.tmp.name)
        subprocess.run(['git', 'init', '-q', str(self.proj)], check=True)
        (self.proj / 'spec.md').write_text(SPEC)
        (self.proj / 'issues.md').write_text(
            '## Issue #1: Timer\nR1: Print elapsed seconds.\n'
            'Test strategy: Assert the printed value.\nDependencies: none.\n'
            'Review: standard\n')
        subprocess.run(['git', '-C', str(self.proj), 'config', 'user.name', 'Design Test'],
                       check=True)
        subprocess.run(['git', '-C', str(self.proj), 'config', 'user.email',
                        'design@example.invalid'], check=True)
        subprocess.run(['git', '-C', str(self.proj), 'add', 'spec.md', 'issues.md'],
                       check=True)
        subprocess.run(['git', '-C', str(self.proj), 'commit', '-qm', 'Initial design'],
                       check=True)

    def shared_state(self):
        paths = list((self.proj / '.siesta/reviews').glob('design-*.json'))
        self.assertEqual(len(paths), 1)
        return paths[0], json.loads(paths[0].read_text())

    def test_deep_design_requires_two_clean_rounds_in_shared_session(self):
        reviews.pin_project_policy(self.proj, 'deep')
        answer = json.dumps({'version': 1, 'verdict': 'pass', 'summary': 'Supported', 'findings': []})
        with patch.object(design, 'run_pi', return_value=answer) as run:
            design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 6)
        _, state = self.shared_state()
        self.assertEqual(state['clean_streak'], 2)
        self.assertEqual(state['budget']['calls_used'], 6)
        self.assertEqual(state['rounds'][0]['version'], state['rounds'][1]['version'])

    def test_design_budget_survives_interruption_and_prevents_more_calls(self):
        with patch.object(design, 'run_pi', side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                design.review(self.proj, 'A timer')
        path, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 1)
        state['budget']['calls_used'] = state['budget']['call_limit']
        path.write_text(json.dumps(state))
        with patch.object(design, 'run_pi') as run:
            with self.assertRaisesRegex(RuntimeError, 'budget exhausted'):
                design.review(self.proj, 'A timer')
        run.assert_not_called()

    def test_design_active_time_limit_vetoes_otherwise_clean_report(self):
        from datetime import datetime, timedelta, timezone
        before = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        answer = json.dumps({'version': 1, 'verdict': 'pass', 'summary': 'Supported', 'findings': []})
        with patch('pipeline.reviews._now', return_value=before), \
             patch.object(design, 'run_pi', return_value=answer) as run:
            with self.assertRaisesRegex(RuntimeError, 'active-time budget'):
                design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 1)
        self.assertFalse(repository.load_state(self.proj).get('design'))

    def test_repair_checks_and_commit_resume_without_duplication(self):
        spec = (self.proj / 'spec.md').read_text()
        plan = (self.proj / 'issues.md').read_text() + '\nDocument the output format.\n'
        proposal = json.dumps({'version': 1, 'summary': 'Clarify output.',
                               'spec': spec, 'plan': plan})
        save = design_session._save

        def interrupt_after_checks(path, ledger, session):
            if ledger['repairs'] and ledger['repairs'][-1]['status'] == 'committed':
                raise KeyboardInterrupt()
            save(path, ledger, session)

        with patch.object(design, 'run_pi', side_effect=[finding('Clarify output.')] * 3 + [proposal]), \
             patch.object(design_session, '_save', side_effect=interrupt_after_checks):
            with self.assertRaises(KeyboardInterrupt):
                design.review(self.proj, 'A timer')
        head = repository.checked_git(self.proj, 'rev-parse', 'HEAD')
        _, before = self.shared_state()
        self.assertTrue(before['repairs'][0]['checks_complete'])
        self.assertEqual(before['budget']['calls_used'], 4)
        with patch.object(design, 'run_pi', return_value=PASS) as run, \
             patch.object(repository, 'commit', wraps=repository.commit) as commit:
            design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 3)
        commit.assert_not_called()
        self.assertEqual(head, repository.checked_git(self.proj, 'rev-parse', 'HEAD'))
        _, after = self.shared_state()
        self.assertEqual(after['repair_count'], 1)
        self.assertEqual(after['budget']['calls_used'], 7)

    def test_interrupted_planner_resumes_findings_and_spends_another_call(self):
        spec = (self.proj / 'spec.md').read_text()
        plan = (self.proj / 'issues.md').read_text() + '\nDocument the output format.\n'
        proposal = json.dumps({'version': 1, 'summary': 'Clarify output.',
                               'spec': spec, 'plan': plan})
        with patch.object(design, 'run_pi', side_effect=[finding('Clarify output.')] * 3 + [KeyboardInterrupt()]):
            with self.assertRaises(KeyboardInterrupt):
                design.review(self.proj, 'A timer')
        with patch.object(design, 'run_pi', side_effect=[proposal, PASS, PASS, PASS]) as run:
            design.review(self.proj, 'A timer')
        self.assertEqual(run.call_args_list[0].kwargs['agent'], 'planner')
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 8)
        self.assertEqual(state['repair_count'], 1)
        self.assertEqual(len(state['rounds']), 2)

    def test_deep_repair_requires_two_clean_rounds_on_repaired_documents(self):
        reviews.pin_project_policy(self.proj, 'deep')
        spec = (self.proj / 'spec.md').read_text()
        plan = (self.proj / 'issues.md').read_text() + '\nDocument the output format.\n'
        proposal = json.dumps({'version': 1, 'summary': 'Clarify output.',
                               'spec': spec, 'plan': plan})
        with patch.object(design, 'run_pi', side_effect=[finding('Clarify output.')] * 3 + [proposal] + [PASS] * 6):
            design.review(self.proj, 'A timer')
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 10)
        self.assertEqual([r['status'] for r in state['rounds']], ['repaired', 'clean', 'clean'])
        self.assertNotEqual(state['rounds'][0]['version'], state['rounds'][1]['version'])
        self.assertEqual(state['rounds'][1]['version'], state['rounds'][2]['version'])

    def test_mechanical_findings_veto_unanimous_model_approval(self):
        plan = (self.proj / 'issues.md').read_text().replace('R1: Print elapsed seconds.\n', '')
        (self.proj / 'issues.md').write_text(plan)
        repository.commit(self.proj, 'Missing requirement mapping')
        with patch.object(design, 'run_pi', side_effect=[PASS, PASS, PASS, 'invalid repair']):
            with self.assertRaisesRegex(RuntimeError, 'repair'):
                design.review(self.proj, 'A timer')
        _, state = self.shared_state()
        report = state['rounds'][0]['report']
        self.assertEqual(report['verdict'], 'findings')
        self.assertEqual(report['findings'][0]['id'], 'python/plan')
        self.assertIn('R1', report['findings'][0]['evidence'])
        self.assertFalse(repository.load_state(self.proj).get('design'))
        ledger = json.loads((self.proj / '.siesta/design-review.json').read_text())
        self.assertEqual(ledger['repair_attempts'][0]['status'], 'failed')
        self.assertEqual(ledger['repair_attempts'][0]['response'], 'invalid repair')
        self.assertIn('invalid JSON at line 1', ledger['block_reason'])
        self.assertNotIn('invalid repair', ledger['block_reason'])

    def test_failed_planner_process_cannot_apply_a_repair_or_trigger_a_reviewer_retry(self):
        original = (self.proj / 'issues.md').read_text()

        def answer(*args, **kwargs):
            if kwargs['phase_name'] == 'design_review':
                return finding('Clarify output.')
            kwargs['call_info'].update(provider='ollama', model='repair-test', returncode=9)
            return json.dumps({'version': 1, 'summary': 'Changed the output test.',
                               'spec': (self.proj / 'spec.md').read_text(),
                               'plan': original + 'Assert the exact output.\n'})

        with patch.object(design, 'run_pi', side_effect=answer) as run, \
             self.assertRaisesRegex(design.DesignReviewBlocked, 'design_repair.*repair-test.*exit status 9'):
            design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 4)
        self.assertEqual((self.proj / 'issues.md').read_text(), original)
        self.assertFalse(repository.load_state(self.proj).get('design'))

    def test_unchanged_repair_cannot_start_another_review(self):
        proposal = json.dumps({'version': 1, 'summary': 'Already correct.',
                               'spec': (self.proj / 'spec.md').read_text(),
                               'plan': (self.proj / 'issues.md').read_text()})
        with patch.object(design, 'run_pi', side_effect=[finding('Clarify output.')] * 3 + [proposal]), \
             patch.object(repository, 'commit') as commit:
            with self.assertRaisesRegex(RuntimeError, 'new version'):
                design.review(self.proj, 'A timer')
        commit.assert_not_called()
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 4)

    def test_review_instruction_changes_invalidate_cached_approval(self):
        with patch.object(design, 'run_pi', return_value=PASS) as run:
            design.review(self.proj, 'A timer')
            with patch.object(design_session, 'DIRECTIVE', design_session.DIRECTIVE + '\nCheck timing units.'):
                design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 6)

    def test_symlinked_reviewer_artifact_is_rejected_before_invocation(self):
        folder = design._ledger_path(self.proj).parent
        target = self.proj / 'outside.txt'
        target.write_text('Preserve this data')
        (folder / 'design-design-comprehension-reviewer.txt').symlink_to(target)
        with patch.object(design, 'run_pi', return_value=PASS) as run:
            with self.assertRaisesRegex(RuntimeError, 'symlink'):
                design.review(self.proj, 'A timer')
        run.assert_not_called()
        self.assertEqual(target.read_text(), 'Preserve this data')

    def test_legacy_design_revalidates_without_resetting_attempts(self):
        path = design._ledger_path(self.proj)
        path.write_text(json.dumps({'version': 1, 'status': 'approved',
            'fingerprint': 'old-policy', 'repairs': [], 'rounds': [{
                'status': 'clean', 'attempts': {
                    agent: [{'number': 1, 'status': 'valid', 'response': 'legacy pass'}]
                    for agent, _ in design.DESIGN_REVIEWERS}}]}))
        with patch.object(design, 'run_pi', return_value=PASS) as run:
            design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 3)
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 6)
        self.assertEqual(len(state['rounds'][0]['attempts']), 6)
        self.assertEqual(state['status'], 'approved')

    def test_legacy_exhausted_reviewer_cannot_gain_another_retry(self):
        path = design._ledger_path(self.proj)
        path.write_text(json.dumps({'version': 1, 'status': 'reviewing',
            'fingerprint': 'old-policy', 'repairs': [], 'rounds': [{
                'status': 'reviewing', 'attempts': {
                    'design-comprehension-reviewer': [
                        {'number': 1, 'status': 'invalid'},
                        {'number': 2, 'status': 'running'}]}}]}))
        with patch.object(design, 'run_pi') as run:
            with self.assertRaisesRegex(RuntimeError, 'retry exhausted'):
                design.review(self.proj, 'A timer')
        run.assert_not_called()
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 2)
        self.assertEqual(state['status'], 'blocked')

    def test_interrupted_legacy_migration_still_imports_used_attempts(self):
        path = design._ledger_path(self.proj)
        path.write_text(json.dumps({'version': 1, 'status': 'approved',
            'fingerprint': 'old-policy', 'repairs': [], 'rounds': [{
                'status': 'clean', 'attempts': {
                    agent: [{'number': 1, 'status': 'valid'}]
                    for agent, _ in design.DESIGN_REVIEWERS}}]}))
        start_round = reviews.ReviewSession.start_round

        def interrupted(session, *args, **kwargs):
            start_round(session, *args, **kwargs)
            raise KeyboardInterrupt()

        with patch.object(reviews.ReviewSession, 'start_round', interrupted), \
             patch.object(design, 'run_pi') as run:
            with self.assertRaises(KeyboardInterrupt):
                design.review(self.proj, 'A timer')
            run.assert_not_called()
        with patch.object(design, 'run_pi', return_value=PASS):
            design.review(self.proj, 'A timer')
        _, state = self.shared_state()
        self.assertEqual(state['budget']['calls_used'], 6)
        self.assertEqual(len(state['rounds'][0]['attempts']), 6)

    def test_insufficient_design_evidence_blocks_without_repeating_same_context(self):
        answer = json.dumps({'version': 1, 'verdict': 'insufficient_evidence',
                             'summary': 'The approved intent does not specify timing units.',
                             'findings': []})
        with patch.object(design, 'run_pi', return_value=answer) as run:
            with self.assertRaisesRegex(RuntimeError, 'insufficient evidence'):
                design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 1)
        _, state = self.shared_state()
        self.assertEqual(state['status'], 'blocked')

    def test_document_mutation_during_review_invalidates_approval(self):
        def answer(*args, **kwargs):
            if kwargs['agent'] == 'design-readiness-reviewer':
                (self.proj / 'issues.md').write_text('Replaced by unrelated work')
            return PASS

        with patch.object(design, 'run_pi', side_effect=answer):
            with self.assertRaisesRegex(RuntimeError, 'changed during design review'):
                design.review(self.proj, 'A timer')
        self.assertFalse(repository.load_state(self.proj).get('design'))

    def test_three_isolated_reviews_are_cached_only_for_the_same_design(self):
        with patch.object(design, 'run_pi', return_value=PASS) as run:
            design.review(self.proj, 'A timer')
            self.assertEqual(run.call_count, 3)
            for call in run.call_args_list:
                self.assertTrue(call.kwargs['isolated'])
                self.assertEqual(call.kwargs['tools'], 'no')
                self.assertIn(call.kwargs['agent'], {
                    'design-comprehension-reviewer', 'design-simplicity-reviewer',
                    'design-readiness-reviewer'})
                self.assertNotIn('KB', call.args[1])
            design.review(self.proj, 'A timer')
            self.assertEqual(run.call_count, 3)
            (self.proj / 'issues.md').write_text(
                '## Issue #1: Timer\nR1: Print milliseconds.\n'
                'Test strategy: Assert the printed value.\nDependencies: none.\n'
                'Review: standard\n')
            design.review(self.proj, 'A timer')
            self.assertEqual(run.call_count, 6)

    def test_design_approval_is_bound_to_specialist_model_routes(self):
        with patch.object(design, 'run_pi', return_value=PASS) as run:
            design.review(self.proj, 'A timer')
            selection = model_selection.normalize_selection({
                'agents': {'design_review': {
                    'design-comprehension-reviewer': {
                        'model': 'comprehension-v2', 'provider': 'ollama'}}}},
                role_defaults=design.ROLE)
            model_selection.save_project(self.proj, selection)
            design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 6)

    def test_symlinked_evidence_directory_is_rejected_before_writing(self):
        target = self.proj / 'outside-evidence'
        target.mkdir()
        (self.proj / '.siesta').symlink_to(target, target_is_directory=True)
        with patch.object(design, 'run_pi') as run:
            with self.assertRaisesRegex(RuntimeError, 'evidence directory.*symlink'):
                design.review(self.proj, 'A timer')
        run.assert_not_called()
        self.assertFalse((target / '.gitignore').exists())

    def test_rejection_and_malformed_answers_cannot_approve(self):
        for answer in ('', 'DESIGN_PASSED: trust me',
                       '{"verdict":"failed","findings":["No test plan"]}',
                       '{"verdict":"passed","findings":["Missing behavior"]}'):
            with self.subTest(answer=answer), patch.object(design, 'run_pi', return_value=answer):
                with self.assertRaisesRegex(RuntimeError, 'Design review'):
                    design.review(self.proj, 'A timer')
                self.assertFalse(repository.load_state(self.proj).get('design'))
                self.assertTrue((self.proj / '.siesta/design-review.md').exists())

    def test_requirements_are_stable_and_duplicates_or_absence_fail(self):
        self.assertEqual(design.requirements(SPEC), {'R1': 'Print elapsed seconds.'})
        self.assertEqual(design.requirements('## Success criteria\n- Print seconds.\n'),
                         {'R1': 'Print seconds.'})
        for spec in ('# Timer', SPEC + '- R1: Another requirement.\n',
                     '# Timer\n```\n- R1: Example only\n```'):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                design.requirements(spec)

    def test_design_review_requires_extended_mode_for_sensitive_issue_types(self):
        (self.proj / 'issues.md').write_text(
            '## Issue #1: Add login\nR1: Print elapsed seconds.\n'
            'Test strategy: Assert output.\nDependencies: none.\n'
            'Add authentication and a regression test.\n')
        with patch.object(design, 'run_pi') as run:
            with self.assertRaisesRegex(ValueError, 'Review: extended'):
                design.review(self.proj, 'A timer with accounts')
            run.assert_not_called()

        (self.proj / 'issues.md').write_text(
            '## Issue #1: Add login\nReview: extended\n'
            'R1: Print elapsed seconds.\nTest strategy: Assert output.\n'
            'Dependencies: none.\n'
            'Add authentication and a regression test.\n')
        with patch.object(design, 'run_pi', return_value=PASS) as run:
            design.review(self.proj, 'A timer with accounts')
        self.assertEqual(run.call_count, 3)

    def test_plan_coverage_requires_each_requirement_and_test_strategy(self):
        good = ('## Issue #1: Timer\nR1: Print elapsed seconds.\n'
                'Test strategy: Capture stdout and compare the value.\n'
                'Dependencies: none.\nReview: standard\n')
        design.validate_plan_coverage(SPEC, good)
        for plan in (
                '## Issue #1: Timer\nTest strategy: Assert output.\n'
                'Dependencies: none.\nReview: standard\n',
                '## Issue #1: Timer\nR1: Print elapsed seconds.\n'
                'Dependencies: none.\nReview: standard\n',
                '## Issue #1: Timer\nR1: Print elapsed seconds.\n'
                'Test strategy: \nDependencies: none.\nReview: standard\n'):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                design.validate_plan_coverage(SPEC, plan)

    def test_markdown_bold_issue_labels_keep_their_protocol_meaning(self):
        plan = ('## Issue #1: Public timer API\n'
                'R1: Print elapsed seconds.\n'
                '**Test strategy:** Run the CLI and assert exact stdout.\n'
                '**Dependencies:** none.\n'
                '**Review: extended**\n'
                'Expose a public interface.\n')
        issues = design.validate_plan_coverage(SPEC, plan)
        self.assertEqual(list(issues), [1])
        self.assertEqual(repository.issue_review_level(issues[1]), 'extended')

    def test_list_items_can_supply_real_checks_but_cannot_hide_invalid_dependencies(self):
        plan = ('## Issue #1: Timer\nAcceptance criteria:\n- R1: Print elapsed seconds.\n'
                '- Test strategy: Capture stdout and assert the value.\n'
                '- **Dependencies:** none\nReview: extended\n')
        self.assertEqual(list(design.validate_plan_coverage(SPEC, plan)), [1])
        for invalid in (
                plan.replace('Capture stdout and assert the value.', ''),
                plan.replace('Test strategy: Capture stdout and assert the value.', '**Test strategy:**'),
                plan.replace('none', '#1'),
                plan + 'Dependencies: none\n'):
            with self.subTest(plan=invalid), self.assertRaises(ValueError):
                design.validate_plan_coverage(SPEC, invalid)

    def test_plan_rejects_self_forward_and_missing_dependencies(self):
        cases = (
            '## Issue #1: First\nR1\nTest strategy: assert output\nDependencies: #1\n'
            'Review: standard\n',
            '## Issue #1: First\nR1\nTest strategy: assert output\nDependencies: #2\n'
            'Review: standard\n',
            '## Issue #1: First\nR1\nTest strategy: assert output\nReview: standard\n'
            '## Issue #2: Second\nTest strategy: assert output\nDependencies: #9\n'
            'Review: standard\n',
            '## Issue #2: Second\nR1\nTest strategy: assert output\nDependencies: #1\n'
            'Review: standard\n'
            '## Issue #1: First\nTest strategy: assert output\nDependencies: none\n'
            'Review: standard\n',
        )
        for plan in cases:
            with self.subTest(plan=plan), self.assertRaisesRegex(ValueError, 'depend'):
                design.validate_plan_coverage(SPEC, plan)

    def test_design_repair_is_validated_committed_then_reviewed_again(self):
        initial_spec = (self.proj / 'spec.md').read_text()
        initial_plan = (self.proj / 'issues.md').read_text()
        repaired_plan = (initial_plan + '\n## Issue #2: Test output\n'
                         'R1: Print elapsed seconds.\n'
                         'Test strategy: Capture and compare stdout.\n'
                         'Dependencies: #1.\nReview: standard\n')
        calls = []

        def fake_pi(role, body, user, **kwargs):
            calls.append((role, body, user, kwargs))
            if kwargs.get('agent') == 'planner':
                return json.dumps({'version': 1, 'summary': 'Map R1 to output tests.',
                                   'spec': initial_spec, 'plan': repaired_plan})
            if len([call for call in calls if call[3].get('agent') ==
                    'design-comprehension-reviewer']) == 1:
                return finding('R1 needs a verifiable output test.')
            return PASS

        with patch.object(design, 'run_pi', side_effect=fake_pi), \
                patch.object(design.repository, 'commit', wraps=repository.commit) as commit:
            design.review(self.proj, 'A timer')

        self.assertEqual(len(calls), 7)
        self.assertEqual(calls[3][3]['agent'], 'planner')
        self.assertEqual(calls[3][3]['context_kind'], 'design_repair')
        self.assertTrue(calls[3][3]['isolated'])
        metadata, documents = calls[3][1].split('\n\nJSON TO EDIT:\n')
        repair_input = json.loads(metadata.splitlines()[-1])
        template = json.loads(documents)
        self.assertEqual(set(template), {'version', 'summary', 'spec', 'plan'})
        self.assertEqual(template['version'], 2)
        self.assertIsNone(template['spec'])
        self.assertEqual(repair_input['specification'], initial_spec)
        self.assertEqual(template['plan'], initial_plan)
        self.assertIn('Leave spec null', calls[3][2])
        self.assertEqual(repair_input['approved_intent'], 'A timer')
        self.assertEqual(repair_input['blocking_findings'][0]['evidence'],
                         'R1 needs a verifiable output test.')
        self.assertIn('Test output', calls[4][1])
        commit.assert_called_once_with(self.proj, 'Design documents repaired before implementation')
        self.assertEqual((self.proj / 'issues.md').read_text(), repaired_plan)
        ledger = json.loads((self.proj / '.siesta/design-review.json').read_text())
        self.assertEqual(ledger['status'], 'approved')
        self.assertEqual(len(ledger['repairs']), 1)
        self.assertEqual(ledger['repairs'][0]['commit'], repository.checked_git(
            self.proj, 'rev-parse', 'HEAD').decode().strip())

    def test_plan_only_repair_keeps_the_original_spec_and_requires_a_fresh_review(self):
        spec = SPEC.rstrip()
        (self.proj / 'spec.md').write_text(spec)
        repository.commit(self.proj, 'Preserve a specification without a final newline')
        before = (self.proj / 'issues.md').read_text()
        after = before.replace('printed value', 'exact output in seconds')
        answer = json.dumps({'version': 2, 'summary': 'Check the units.', 'spec': None, 'plan': after})
        with patch.object(design, 'run_pi', side_effect=[finding('Check units'), PASS, PASS,
                                                        answer, PASS, PASS, PASS]) as run:
            design.review(self.proj, 'A timer')
        self.assertEqual(run.call_count, 7)
        self.assertEqual((self.proj / 'spec.md').read_bytes(), spec.encode())
        self.assertEqual((self.proj / 'issues.md').read_text(), after)
        self.assertEqual([r['status'] for r in self.shared_state()[1]['rounds']], ['repaired', 'clean'])
        self.assertTrue(repository.load_state(self.proj).get('design'))

    def test_plan_only_repair_still_requires_explicit_fields_and_valid_documents(self):
        plan = (self.proj / 'issues.md').read_text()
        base = {'version': 2, 'summary': 'Check the units.', 'plan': plan}
        for proposal in (base, {**base, 'spec': None, 'version': 1},
                         {**base, 'spec': None, 'version': True},
                         {**base, 'spec': ''}, {**base, 'spec': False},
                         {**base, 'spec': SPEC.replace('seconds', 'hours')},
                         {**base, 'spec': None, 'plan': plan.replace('R1', 'R2')},
                         {**base, 'spec': None, 'plan': None}):
            with self.subTest(proposal=proposal), self.assertRaises(ValueError):
                design._validate_repair(self.proj, SPEC, plan, json.dumps(proposal))

    def test_invalid_scope_repair_is_not_written_or_committed(self):
        initial_spec = (self.proj / 'spec.md').read_text()
        initial_plan = (self.proj / 'issues.md').read_text()
        changed_spec = initial_spec.replace('Print elapsed seconds.',
                                            'Upload user data to a hosted service.')

        def fake_pi(role, body, user, **kwargs):
            if kwargs.get('agent') == 'planner':
                return json.dumps({'version': 1, 'summary': 'Expand scope.',
                                   'spec': changed_spec, 'plan': initial_plan})
            return finding('The plan needs a concrete test strategy.')

        with patch.object(design, 'run_pi', side_effect=fake_pi), \
                patch.object(design.repository, 'commit') as commit:
            with self.assertRaisesRegex(RuntimeError, 'criteria|scope'):
                design.review(self.proj, 'A timer')
        self.assertEqual((self.proj / 'spec.md').read_text(), initial_spec)
        self.assertEqual((self.proj / 'issues.md').read_text(), initial_plan)
        commit.assert_not_called()

    def test_design_repair_budget_is_bounded(self):
        initial_spec = (self.proj / 'spec.md').read_text()
        initial_plan = (self.proj / 'issues.md').read_text()
        calls = []

        def fake_pi(role, body, user, **kwargs):
            agent = kwargs.get('agent')
            calls.append(agent)
            if agent == 'planner':
                return json.dumps({'version': 1, 'summary': 'Clarify test setup.',
                                   'spec': initial_spec, 'plan': initial_plan + '\n' * calls.count('planner')})
            return finding('Coverage remains unclear.')

        with patch.object(design, 'run_pi', side_effect=fake_pi), \
                patch.object(design.repository, 'commit', wraps=repository.commit):
            with self.assertRaisesRegex(RuntimeError, 'repair limit'):
                design.review(self.proj, 'A timer')
        ledger = json.loads((self.proj / '.siesta/design-review.json').read_text())
        self.assertEqual(ledger['status'], 'blocked')
        self.assertEqual(len(ledger['repairs']), 2)
        self.assertEqual(calls.count('planner'), 2)
        before_resume = len(calls)
        with patch.object(design, 'run_pi', side_effect=fake_pi):
            with self.assertRaisesRegex(RuntimeError, 'remains blocked'):
                design.review(self.proj, 'A timer')
        self.assertEqual(len(calls), before_resume)

    def test_isolation_disables_inherited_context_and_discovery(self):
        args = pi.build_args('consultant', 'spec', 'review', tools='no', isolated=True)
        for flag in ('--no-session', '--no-context-files', '--no-extensions',
                     '--no-skills', '--no-prompt-templates', '--no-tools'):
            self.assertIn(flag, args)


class RequirementEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.proj = Path(self.tmp.name)
        (self.proj / 'spec.md').write_text(SPEC)
        (self.proj / 'timer.py').write_text('print(1)\n')
        (self.proj / 'test_timer.py').write_text('def test_seconds():\n    assert True\n')
        (self.proj / '.siesta').mkdir()
        (self.proj / '.siesta/tests.json').write_text(json.dumps({
            'passed': ['test_timer.py::test_seconds'], 'status': 'passed'}))
        self.report = {'requirements': [{'id': 'R1', 'status': 'supported',
            'tests': ['test_timer.py::test_seconds'], 'sources': ['timer.py'],
            'reason': 'The timer prints seconds and its test checks output.'}], 'drift': []}

    def audit(self, mechanical=True):
        with patch.object(design, 'run_pi', return_value=json.dumps(self.report)):
            return design.verify(self.proj, 'timer source', mechanical)

    def test_every_requirement_needs_real_passing_test_and_source_references(self):
        self.assertTrue(self.audit())
        self.report['requirements'][0]['tests'] = ['test_timer.py::test_invented']
        self.assertFalse(self.audit())
        saved = json.loads((self.proj / '.siesta/requirements.json').read_text())
        self.assertFalse(saved['passed'])

    def test_missing_duplicate_unsafe_and_contradicted_evidence_fails(self):
        valid = self.report['requirements'][0]
        cases = [[], [valid, valid], [{**valid, 'sources': ['../secret']}],
                 [{**valid, 'status': 'missing'}], [{**valid, 'tests': []}]]
        for rows in cases:
            with self.subTest(rows=rows):
                self.report['requirements'] = rows
                self.assertFalse(self.audit())

    def test_drift_and_failed_mechanical_checks_veto_support(self):
        self.report['drift'] = ['README promises milliseconds instead of seconds.']
        self.assertFalse(self.audit())
        self.report['drift'] = []
        self.assertFalse(self.audit(mechanical=False))

    def test_missing_or_malformed_reply_creates_a_failed_report(self):
        with patch.object(design, 'run_pi', return_value='No evidence available'):
            self.assertFalse(design.verify(self.proj, 'source', True))
        self.assertIn('FAIL', (self.proj / '.siesta/requirements.md').read_text())

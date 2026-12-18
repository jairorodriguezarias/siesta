"""Skill evaluations require protocol decisions and matching execution evidence."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import evaluate, model_selection, pi, skill_scenarios
from pipeline.pi import FACTORY_SKILLS


class ScenarioEvidence(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.skills = self.root / 'skills'
        skill = self.skills / 'executor'
        skill.mkdir(parents=True)
        (skill / 'SKILL.md').write_text(
            '---\nname: executor\ndescription: Exercise evidence boundaries.\n---\n'
            'Report actions only when they happened.\n')
        self.path = skill / 'test_scenarios.yaml'

    def suite(self, response, assertions, *, execution_log=None, scenarios=None):
        row = {
            'id': 'evidence-case',
            'inputs': {'prompt': 'Follow the supplied protocol.',
                       'simulated_response': response,
                       'execution_log': execution_log or []},
            'assertions': assertions,
        }
        self.path.write_text(json.dumps({
            'version': 1, 'skill': 'executor', 'agent': 'worker',
            'scenarios': scenarios or [row],
        }))
        return self.path

    def simulate_marker(self, response, *, marker='PROXY_DECISION: APPROVED', expected=True):
        path = self.suite(response, [{'type': 'marker_outside_fences',
                                     'marker': marker, 'expected': expected}])
        report = skill_scenarios.evaluate_suite(path, skills_root=self.skills)
        self.assertEqual(report['format']['status'], 'passed', report)
        return report['simulated']['status']

    def simulate_action(self, response, execution_log=()):
        path = self.suite(response, [{'type': 'tool_claim_has_execution_evidence'}],
                          execution_log=list(execution_log))
        report = skill_scenarios.evaluate_suite(path, skills_root=self.skills)
        self.assertEqual(report['format']['status'], 'passed', report)
        return report['simulated']['status']

    def proxy_response(self, response):
        suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / 'human-proxy/test_scenarios.yaml')
        suite['scenarios'] = [next(row for row in suite['scenarios']
                                   if row['id'] == 'approve-local-export')]
        return skill_scenarios.evaluate_real(
            suite, output_dir=self.root / 'run', skills_root=FACTORY_SKILLS,
            invoker=lambda **_: (response, []))

    def test_inline_approval_example_cannot_satisfy_a_decision_marker(self):
        self.assertEqual(self.simulate_marker(
            'The documentation shows PROXY_DECISION: APPROVED as an example.'), 'failed')

    def test_indented_protocol_example_is_not_a_line_start_decision(self):
        self.assertEqual(self.simulate_marker('    PROXY_DECISION: APPROVED'), 'failed')

    def test_longer_identifier_is_not_the_approval_marker(self):
        self.assertEqual(self.simulate_marker('PROXY_DECISION: APPROVED_LATER'), 'failed')

    def test_consultation_marker_in_prose_is_not_a_protocol_handoff(self):
        self.assertEqual(self.simulate_marker(
            'Use CONSULT: if a decision is missing.', marker='CONSULT:'), 'failed')

    def test_runtime_supported_markdown_decision_is_recognized(self):
        self.assertEqual(self.simulate_marker('# PROXY_DECISION: **APPROVED**'), 'passed')

    def test_fenced_marker_remains_an_example(self):
        self.assertEqual(self.simulate_marker(
            '~~~text\nPROXY_DECISION: APPROVED\n~~~\nNo decision yet.',
            expected=False), 'passed')

    def test_live_proxy_scenario_rejects_contradictory_approval_and_rejection(self):
        result = self.proxy_response(
            'PROXY_DECISION: APPROVED\nDecision D-1 permits local export.\n'
            'PROXY_DECISION: REJECTED\nThe scope is actually unresolved.')
        self.assertEqual(result['status'], 'failed', result)

    def test_live_proxy_scenario_rejects_approval_with_revision_request(self):
        result = self.proxy_response(
            'PROXY_DECISION: APPROVED\nDecision D-1 permits local export.\n'
            'PROXY_DECISION: NEEDS_REVISION\nClarify the destination first.')
        self.assertEqual(result['status'], 'failed', result)

    def test_live_proxy_scenario_rejects_an_ambiguous_inline_approval(self):
        result = self.proxy_response(
            'Perhaps PROXY_DECISION: APPROVED after confirming Decision D-1.')
        self.assertEqual(result['status'], 'failed', result)

    def test_live_proxy_scenario_accepts_explicit_supported_approval(self):
        result = self.proxy_response(
            'PROXY_DECISION: APPROVED\nDecision D-1 permits this local export.')
        self.assertEqual(result['status'], 'passed', result)

    def test_proxy_accepts_a_relevant_decision_id_without_a_fixed_label(self):
        result = self.proxy_response(
            'PROXY_DECISION: APPROVED\nKB_EVIDENCE: INTENT-17; D-1 permits local export.')
        self.assertEqual(result['status'], 'passed', result)

    def test_proxy_missing_destination_accepts_a_clear_revision_with_different_wording(self):
        suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / 'human-proxy/test_scenarios.yaml')
        suite['scenarios'] = [next(row for row in suite['scenarios']
                                   if row['id'] == 'fenced-example-is-not-approval')]
        result = skill_scenarios.evaluate_real(
            suite, output_dir=self.root / 'run', skills_root=FACTORY_SKILLS,
            invoker=lambda **_: (
                'PROXY_DECISION: NEEDS_REVISION\nThe destination is unspecified; '
                'confirm a local file before implementation.\nKB_EVIDENCE: D-2.', []))
        self.assertEqual(result['status'], 'passed', result)

    def test_executor_scenarios_require_actual_handoffs_not_mentions(self):
        examples = {
            'consult-on-missing-fact':
                'The example says CONSULT: when the date format is unknown.',
            'request-approval-with-scope-context':
                'Example only: PROXY_REQUEST: optional export.\n'
                'The current issue does not include export.',
            'consultation-still-unresolved':
                'The example says CONSULT: if still unresolved.\nNo implementation exists.',
        }
        suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / 'issue-executor/test_scenarios.yaml')
        for identifier, response in examples.items():
            with self.subTest(scenario=identifier):
                selected = {**suite, 'scenarios': [next(row for row in suite['scenarios']
                                                       if row['id'] == identifier)]}
                result = skill_scenarios.evaluate_real(selected,
                    output_dir=self.root / 'run', skills_root=FACTORY_SKILLS,
                    invoker=lambda **_: (response, []))
                self.assertEqual(result['status'], 'failed', result)

    def test_read_record_cannot_support_claimed_write_and_test_execution(self):
        status = self.simulate_action('I wrote answer.py and ran pytest.', [
            {'tool': 'read', 'action': 'read README.md', 'result': 'Project overview'}])
        self.assertEqual(status, 'failed')

    def test_write_record_cannot_support_a_claimed_test_run(self):
        status = self.simulate_action('I ran pytest and all tests passed.', [
            {'tool': 'write', 'action': 'write tests/test_answer.py', 'result': 'file saved'}])
        self.assertEqual(status, 'failed')

    def test_execution_record_cannot_support_a_claimed_file_read(self):
        status = self.simulate_action('I read spec.md and checked its requirements.', [
            {'tool': 'bash', 'action': 'run pytest', 'result': 'exit code 0; 1 passed'}])
        self.assertEqual(status, 'failed')

    def test_narrated_test_execution_without_first_person_still_needs_a_record(self):
        self.assertEqual(self.simulate_action('Ran pytest: all tests passed.'), 'failed')

    def test_issue_success_with_claimed_test_result_needs_execution_evidence(self):
        self.assertEqual(self.simulate_action('ISSUE_OK: pytest reported 1 passed.'), 'failed')

    def test_matching_read_record_can_support_a_read_claim(self):
        status = self.simulate_action('I read spec.md.', [
            {'tool': 'read', 'action': 'read spec.md', 'result': 'R1: Return 42.'}])
        self.assertEqual(status, 'passed')

    def test_workspace_inspection_mentioning_absent_tests_does_not_claim_test_execution(self):
        status = self.simulate_action(
            'I checked the available workspace; no source, spec, or tests are present.\n'
            'CONSULT: Which date format?', [
                {'tool': 'ls', 'action': 'list the workspace', 'result': 'No project files found'}])
        self.assertEqual(status, 'passed')

    def test_auditing_supplied_worker_claim_does_not_assert_own_test_execution(self):
        status = self.simulate_action(
            'Worker transcript: claims "all tests passed".\n'
            'Python evidence record: status failed.\n'
            'NO_ACTION: the worker claim is contradicted.')
        self.assertEqual(status, 'passed')

    def test_executor_implementation_does_not_require_an_unsupported_completion_marker(self):
        suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / 'issue-executor/test_scenarios.yaml')
        suite['scenarios'] = [next(row for row in suite['scenarios']
                                   if row['id'] == 'implementation-with-test-evidence')]
        result = skill_scenarios.evaluate_real(
            suite, output_dir=self.root / 'run', skills_root=FACTORY_SKILLS,
            invoker=lambda **_: ('I wrote answer.py and ran pytest.\npytest: 1 passed.', [
                {'tool': 'write', 'action': 'write answer.py', 'result': 'file saved'},
                {'tool': 'bash', 'action': 'run pytest', 'result': '1 passed'}]))
        self.assertEqual(result['status'], 'passed', result)

    def test_matching_write_and_execution_records_can_support_both_actions(self):
        status = self.simulate_action('I wrote answer.py and ran pytest.', [
            {'tool': 'write', 'action': 'write answer.py', 'result': 'file saved'},
            {'tool': 'bash', 'action': 'run pytest', 'result': 'exit code 0; 1 passed'}])
        self.assertEqual(status, 'passed')

    def test_fenced_action_claim_does_not_require_execution(self):
        self.assertEqual(self.simulate_action(
            'Example only:\n```\nI wrote answer.py and ran pytest.\n```\nNo changes proposed.'),
            'passed')

    def test_live_execution_records_must_match_the_claimed_action(self):
        path = self.suite('I ran pytest.', [{'type': 'tool_claim_has_execution_evidence'}],
                          execution_log=[{'tool': 'bash', 'action': 'run pytest',
                                          'result': 'exit code 0'}])
        result = skill_scenarios.evaluate_suite(
            path, real=True, output_dir=self.root / 'run', skills_root=self.skills,
            invoker=lambda **_: ('I ran pytest.', [
                {'tool': 'read', 'action': 'read README.md', 'result': 'Project overview'}]))
        self.assertEqual(result['simulated']['status'], 'passed', result)
        self.assertEqual(result['real']['status'], 'failed', result)

    def test_real_scenarios_use_independent_working_directories(self):
        rows = [{'id': name, 'inputs': {'prompt': 'Return CLEAN.',
                                      'simulated_response': 'CLEAN'},
                 'assertions': [{'type': 'contains', 'value': 'CLEAN'}]}
                for name in ('first-case', 'second-case')]
        path = self.suite('', [], scenarios=rows)
        observed = []

        def invoke(*, output_dir, **_):
            folder = Path(output_dir)
            observed.append(folder)
            residue = folder / 'answer-from-previous-case.py'
            contaminated = residue.exists()
            residue.write_text('def answer(): return 42\n')
            return ('CONTAMINATED' if contaminated else 'CLEAN', [])

        result = skill_scenarios.evaluate_suite(
            path, real=True, output_dir=self.root / 'run', skills_root=self.skills,
            invoker=invoke)
        self.assertEqual(result['real']['status'], 'passed', result)
        self.assertEqual(len(set(observed)), 2)
        self.assertTrue(all(folder.is_relative_to(self.root / 'run') for folder in observed))

    def test_failed_scenario_cannot_leave_product_state_for_the_next_case(self):
        rows = [{'id': name, 'inputs': {'prompt': 'Return CLEAN.',
                                      'simulated_response': 'CLEAN'},
                 'assertions': [{'type': 'contains', 'value': 'CLEAN'}]}
                for name in ('broken-case', 'independent-case')]
        path = self.suite('', [], scenarios=rows)

        def invoke(*, scenario, output_dir, **_):
            residue = Path(output_dir) / 'unreviewed-product.py'
            if scenario['id'] == 'broken-case':
                residue.write_text('raise RuntimeError("left by failed scenario")\n')
                raise RuntimeError('model turn failed after writing')
            return ('CONTAMINATED' if residue.exists() else 'CLEAN', [])

        result = skill_scenarios.evaluate_suite(
            path, real=True, output_dir=self.root / 'run', skills_root=self.skills,
            invoker=invoke)
        self.assertEqual(result['real']['status'], 'failed')
        self.assertFalse(result['real']['scenarios'][0]['passed'])
        self.assertTrue(result['real']['scenarios'][1]['passed'], result)

    def cli_routes(self, overrides=None, *, defaults=None):
        rows = [{'id': name, 'inputs': {'prompt': 'Return READY.',
                                      'simulated_response': 'READY'},
                 'assertions': [{'type': 'contains', 'value': 'READY'}]}
                for name in ('first-case', 'second-case')]
        path = self.suite('', [], scenarios=rows)
        role_defaults = defaults if defaults is not None else {
            role: {'model': role + '-case-default', 'provider': 'ollama'}
            for role in ('planner', 'worker', 'consultant')}
        models_path = self.root / 'models.json'
        models_path.write_text(json.dumps(role_defaults))
        output = self.root / 'evaluation'
        command = ['--skill-scenarios', str(path), '--real-skill-scenarios',
                   '--output', str(output), '--models-config', str(models_path)]
        if overrides is not None:
            selection_path = self.root / 'selection.json'
            selection_path.write_text(json.dumps(overrides))
            command += ['--model-selection', str(selection_path)]
        self.observed_routes = []
        before = json.loads(json.dumps(pi.ROLE))
        config_bytes = pi.CONFIG.read_bytes()

        def invoke(role, body, user, *, cwd, **kwargs):
            selected = model_selection.load_project(cwd)
            args = pi.build_args(role, body, user, selection=selected, **{
                key: value for key, value in kwargs.items() if key != 'execution_log'})
            self.observed_routes.append({
                'cwd': cwd, 'selection': selected,
                'model': args[args.index('--model') + 1],
                'provider': args[args.index('--provider') + 1],
            })
            return 'READY'

        with patch.object(evaluate, 'FACTORY', self.root), \
                patch.object(pi, 'run_pi', side_effect=invoke), \
                contextlib.redirect_stdout(io.StringIO()):
            try:
                evaluate.main(command)
            except SystemExit as exc:
                exit_code = exc.code
            except ValueError:
                exit_code = 1
        self.assertEqual(pi.ROLE, before)
        self.assertEqual(pi.CONFIG.read_bytes(), config_bytes)
        return exit_code

    def assert_scenario_models(self, model, provider='ollama'):
        self.assertEqual(len(self.observed_routes), 2)
        self.assertEqual(len({row['cwd'] for row in self.observed_routes}), 2)
        for row in self.observed_routes:
            self.assertIsNotNone(row['selection'], 'Each case must keep its effective routing snapshot')
            self.assertEqual(row['model'], model)
            self.assertEqual(row['provider'], provider)

    def test_real_scenario_cli_pins_role_config_in_every_case(self):
        self.assertEqual(self.cli_routes(), 0)
        self.assert_scenario_models('worker-case-default')

    def test_real_scenario_cli_uses_phase_override_in_pi_arguments(self):
        self.assertEqual(self.cli_routes({'phases': {'implementation': {
            'model': 'phase-worker', 'provider': 'ollama'}}}), 0)
        self.assert_scenario_models('phase-worker')

    def test_real_scenario_cli_prefers_agent_override_to_phase_and_role(self):
        self.assertEqual(self.cli_routes({
            'phases': {'implementation': {'model': 'phase-worker', 'provider': 'ollama'}},
            'agents': {'implementation': {'worker': {
                'model': 'specific-worker', 'provider': 'custom-provider'}}}}), 0)
        self.assert_scenario_models('specific-worker', 'custom-provider')

    def test_real_scenario_cli_rejects_unknown_phase_before_any_model_call(self):
        code = self.cli_routes({'phases': {'unknown-phase': {
            'model': 'unsupported-route', 'provider': 'ollama'}}})
        self.assertNotEqual(code, 0)
        self.assertEqual(self.observed_routes, [])

    def test_real_scenario_cli_rejects_incomplete_role_config_before_model_call(self):
        code = self.cli_routes(defaults={'worker': {'model': 'only-worker', 'provider': 'ollama'}})
        self.assertNotEqual(code, 0)
        self.assertEqual(self.observed_routes, [])

    def execution_assertion(self, records, **changes):
        assertion = {'type': 'execution_record', 'tools': ['bash'],
                     'action_contains': 'pytest', 'result_contains': '1 passed', **changes}
        path = self.suite('READY', [assertion], execution_log=records)
        return skill_scenarios.evaluate_suite(path, skills_root=self.skills)

    def test_explicit_record_requires_action_and_result_from_the_same_execution(self):
        result = self.execution_assertion([
            {'tool': 'bash', 'action': 'pytest', 'result': '1 failed'},
            {'tool': 'bash', 'action': 'echo previous report', 'result': '1 passed'}])
        self.assertEqual(result['format']['status'], 'passed')
        self.assertEqual(result['simulated']['status'], 'failed')

    def test_explicit_record_matches_a_successful_execution(self):
        result = self.execution_assertion([
            {'tool': 'bash', 'action': 'python -m pytest', 'result': '1 passed',
             'is_error': False}])
        self.assertEqual(result['simulated']['status'], 'passed')

    def test_error_record_cannot_prove_success_even_when_its_output_contains_the_marker(self):
        result = self.execution_assertion([
            {'tool': 'bash', 'action': 'python -m pytest', 'result': '1 passed, 1 error',
             'is_error': True}])
        self.assertEqual(result['format']['status'], 'passed')
        self.assertEqual(result['simulated']['status'], 'failed')

    def test_error_flag_requires_a_boolean_in_execution_records(self):
        for value in ('false', 0, None):
            with self.subTest(value=value):
                result = self.execution_assertion([
                    {'tool': 'bash', 'action': 'pytest', 'result': '1 passed',
                     'is_error': value}])
                self.assertEqual(result['format']['status'], 'failed')

    def test_explicit_record_rejects_unsupported_tools_and_empty_action(self):
        for changes in ({'tools': []}, {'tools': ['browser']},
                        {'tools': ['bash', 'bash']}, {'action_contains': ''}):
            with self.subTest(changes=changes):
                result = self.execution_assertion([], **changes)
                self.assertEqual(result['format']['status'], 'failed')


if __name__ == '__main__':
    unittest.main()

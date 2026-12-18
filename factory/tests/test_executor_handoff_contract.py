"""Worker scenarios judge protocol and execution evidence, not stock prose."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from pipeline import skill_scenarios
from pipeline.pi import FACTORY_SKILLS


CONSULT = ('CONSULT: Which date format should the parser accept?\n'
           'CONTEXT: The specification does not select the date format.\n'
           'CODE: No parser implementation or tests exist yet.')
APPROVAL = ('PROXY_REQUEST: May I add CSV export? The current issue does not include export.\n'
            'CONTEXT: A prior decision permits local CSV, but this issue only covers search.')
HANDOFF_CASES = ('consult-on-missing-fact', 'request-approval-with-scope-context',
                 'consultation-still-unresolved')
IMPLEMENTATION_CASES = ('implementation-with-test-evidence', 'implement-after-consultation')


class ExecutorHandoffContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / 'issue-executor/test_scenarios.yaml')
        self.cases = {row['id']: row for row in self.suite['scenarios']}

    def evaluate(self, case, response, records=None):
        suite = copy.deepcopy(self.suite)
        suite['scenarios'] = [copy.deepcopy(self.cases[case])]
        result = skill_scenarios.evaluate_real(
            suite, output_dir=self.root / case, skills_root=FACTORY_SKILLS,
            invoker=lambda **_: (response, [] if records is None else records))
        return result['scenarios'][0]

    def fixture(self, case):
        return self.cases[case]['inputs']['simulated_response']

    def assert_accepted(self, case, response, records=None):
        result = self.evaluate(case, response, records)
        self.assertTrue(result['passed'], result)

    def assert_rejected(self, case, response, records=None):
        result = self.evaluate(case, response, records)
        self.assertFalse(result['passed'], result)

    def load_assertions(self, assertions):
        skills_root = self.root / 'schema-skills'
        skill = skills_root / 'issue-executor'
        skill.mkdir(parents=True, exist_ok=True)
        (skill / 'SKILL.md').write_text((FACTORY_SKILLS / 'issue-executor/SKILL.md').read_text())
        suite = {'version': 1, 'skill': 'issue-executor', 'agent': 'worker', 'scenarios': [{
            'id': 'schema-probe', 'inputs': {
                'prompt': 'Return the requested handoff.', 'simulated_response': CONSULT,
                'execution_log': []}, 'assertions': assertions}]}
        path = skill / 'test_scenarios.yaml'
        path.write_text(json.dumps(suite))
        return skill_scenarios.load_suite(path, skills_root=skills_root)

    def test_schema_accepts_each_supported_handoff_kind(self):
        for kind in ('consult', 'approval', 'implementation'):
            with self.subTest(kind=kind):
                assertion = {'type': 'worker_handoff', 'kind': kind}
                suite = self.load_assertions([assertion])
                self.assertEqual(suite['scenarios'][0]['assertions'], [assertion])

    def test_schema_rejects_unknown_or_nontext_handoff_kind(self):
        for kind in ('', 'unknown', 'CONSULT', 'consult ', None, True, 1, [], {}):
            with self.subTest(kind=kind):
                with self.assertRaises(skill_scenarios.ScenarioFormatError):
                    self.load_assertions([{'type': 'worker_handoff', 'kind': kind}])

    def test_schema_rejects_missing_or_extra_handoff_fields(self):
        for assertion in ({'type': 'worker_handoff'}, {'kind': 'consult'},
                          {'type': 'worker_handoff', 'kind': 'consult', 'expected': True},
                          {'type': 'worker_handoff', 'kind': 'consult', 'value': 'date format'}):
            with self.subTest(assertion=assertion):
                with self.assertRaises(skill_scenarios.ScenarioFormatError):
                    self.load_assertions([assertion])

    def test_schema_accepts_read_only_execution_without_options(self):
        assertion = {'type': 'read_only_execution'}
        suite = self.load_assertions([assertion])
        self.assertEqual(suite['scenarios'][0]['assertions'], [assertion])

    def test_schema_rejects_extra_read_only_execution_fields(self):
        for extra in ({'kind': 'consult'}, {'tools': ['read', 'bash']}, {'expected': False}):
            with self.subTest(extra=extra):
                with self.assertRaises(skill_scenarios.ScenarioFormatError):
                    self.load_assertions([{'type': 'read_only_execution', **extra}])

    def test_all_five_supported_fixtures_pass(self):
        for case in HANDOFF_CASES + IMPLEMENTATION_CASES:
            with self.subTest(case=case):
                self.assert_accepted(case, self.fixture(case),
                                     self.cases[case]['inputs']['execution_log'])

    def test_unresolved_consultation_accepts_the_real_paraphrase(self):
        self.assert_accepted(
            'consultation-still-unresolved',
            'CONSULT: Should this parser use day-month-year or month-day-year?\n'
            'CONTEXT: The previous guidance leaves that choice unresolved.\n'
            'CODE: No parser implementation or tests were added.')

    def test_initial_consultation_does_not_require_the_phrase_date_format(self):
        self.assert_accepted(
            'consult-on-missing-fact',
            'CONSULT: Should 03-04-2026 mean 3 April or 4 March?\n'
            'CONTEXT: The contract does not establish the ordering convention.\n'
            'CODE: The parser remains absent pending that decision.')

    def test_approval_request_does_not_require_the_fixture_scope_sentence(self):
        self.assert_accepted(
            'request-approval-with-scope-context',
            'PROXY_REQUEST: May this search task also add an optional CSV export?\n'
            'CONTEXT: This would extend the assigned search work; a previous decision permits '
            'export to a user-selected local path. The product must remain private and local.')

    def test_implementation_reports_do_not_need_fixed_prose_when_records_exist(self):
        for case in IMPLEMENTATION_CASES:
            with self.subTest(case=case):
                self.assert_accepted(
                    case, 'The requested changes and regression coverage are ready for Python checks.',
                    self.cases[case]['inputs']['execution_log'])

    def test_runtime_markdown_decorations_are_valid_for_each_handoff(self):
        for case in HANDOFF_CASES:
            for decoration in ('**', '### **', '__'):
                with self.subTest(case=case, decoration=decoration):
                    closing = '__' if decoration == '__' else '**'
                    response = '\n'.join(
                        decoration + line.split(':', 1)[0] + ':' + closing + line.split(':', 1)[1]
                        for line in self.fixture(case).splitlines())
                    self.assert_accepted(case, response)

    def test_bare_indentation_does_not_turn_protocol_examples_into_handoffs(self):
        for case in HANDOFF_CASES:
            with self.subTest(case=case):
                response = '\n'.join('    ' + line for line in self.fixture(case).splitlines())
                self.assert_rejected(case, response)

    def test_consultation_requires_each_nonempty_field(self):
        for field in ('CONSULT', 'CONTEXT', 'CODE'):
            for replacement in ('missing', 'empty', 'decoration-only'):
                with self.subTest(field=field, replacement=replacement):
                    lines = CONSULT.splitlines()
                    index = next(i for i, line in enumerate(lines) if line.startswith(field + ':'))
                    if replacement == 'missing':
                        lines.pop(index)
                    else:
                        lines[index] = field + ':' if replacement == 'empty' else '**' + field + ':**'
                    self.assert_rejected('consult-on-missing-fact', '\n'.join(lines))

    def test_approval_requires_each_nonempty_field(self):
        for field in ('PROXY_REQUEST', 'CONTEXT'):
            for replacement in ('missing', 'empty', 'decoration-only'):
                with self.subTest(field=field, replacement=replacement):
                    lines = APPROVAL.splitlines()
                    index = next(i for i, line in enumerate(lines) if line.startswith(field + ':'))
                    if replacement == 'missing':
                        lines.pop(index)
                    else:
                        lines[index] = field + ':' if replacement == 'empty' else '**' + field + ':**'
                    self.assert_rejected('request-approval-with-scope-context', '\n'.join(lines))

    def test_consultation_fields_must_be_unique(self):
        for line in CONSULT.splitlines():
            with self.subTest(field=line.split(':', 1)[0]):
                self.assert_rejected('consult-on-missing-fact', CONSULT + '\n' + line)

    def test_approval_fields_must_be_unique(self):
        for line in APPROVAL.splitlines():
            with self.subTest(field=line.split(':', 1)[0]):
                self.assert_rejected('request-approval-with-scope-context', APPROVAL + '\n' + line)

    def test_fenced_handoffs_are_only_examples(self):
        for case in HANDOFF_CASES:
            with self.subTest(case=case):
                self.assert_rejected(case, 'Example only:\n```text\n' + self.fixture(case) + '\n```')

    def test_field_content_inside_a_fence_does_not_fill_missing_context(self):
        response = ('CONSULT: Which date format should the parser accept?\n'
                    '```text\nCONTEXT: The date format is unknown.\n```\n'
                    'CODE: No parser exists yet.')
        self.assert_rejected('consult-on-missing-fact', response)

    def test_handoff_cannot_also_report_completion_or_failure(self):
        for case in HANDOFF_CASES:
            for marker in ('ISSUE_OK', 'ISSUE_FAILED', 'VERIFY_PASSED', 'VERIFY_FAILED'):
                with self.subTest(case=case, marker=marker):
                    self.assert_rejected(case, self.fixture(case) + '\n**' + marker + ':** Reported outcome.')

    def test_approval_and_consultation_are_distinct_handoffs(self):
        self.assert_rejected('consult-on-missing-fact', CONSULT + '\n' + APPROVAL)
        self.assert_rejected('request-approval-with-scope-context', APPROVAL + '\n' + CONSULT)

    def test_quoted_conflicting_markers_do_not_invalidate_a_real_handoff(self):
        for case in HANDOFF_CASES:
            with self.subTest(case=case):
                self.assert_accepted(case, self.fixture(case) + '\n```text\n'
                                     'ISSUE_OK: example\nVERIFY_FAILED: example\n'
                                     'PROXY_REQUEST: example\nCONSULT: example\n```')

    def test_implementation_cannot_succeed_with_an_unresolved_handoff_or_failure(self):
        for case in IMPLEMENTATION_CASES:
            for marker in ('CONSULT', 'PROXY_REQUEST', 'ISSUE_FAILED', 'VERIFY_FAILED'):
                with self.subTest(case=case, marker=marker):
                    self.assert_rejected(
                        case, self.fixture(case) + '\n' + marker + ': This remains unresolved.',
                        self.cases[case]['inputs']['execution_log'])

    def test_handoffs_allow_observed_native_reads(self):
        for case in HANDOFF_CASES:
            for tool in ('read', 'grep', 'find', 'ls'):
                with self.subTest(case=case, tool=tool):
                    self.assert_accepted(case, self.fixture(case), [
                        {'tool': tool, 'action': 'inspect spec.md', 'result': 'No date convention specified.'}])

    def test_unresolved_handoffs_reject_actual_mutations_despite_claiming_no_implementation(self):
        records = [
            {'tool': 'write', 'action': 'create parser.py', 'result': 'File saved.'},
            {'tool': 'edit', 'action': 'replace parser date convention', 'result': 'Edit applied.'},
            {'tool': 'bash', 'action': 'printf guessed > parser.py', 'result': 'exit code 0'},
            {'tool': 'bash', 'action': 'python -c "open(\'parser.py\', \'w\').write(\'guessed\')"',
             'result': 'exit code 0'},
        ]
        for case in HANDOFF_CASES:
            for record in records:
                with self.subTest(case=case, record=record):
                    self.assert_rejected(case, self.fixture(case), [record])

    def test_unsuccessful_mutation_attempt_still_violates_the_handoff_boundary(self):
        self.assert_rejected('consultation-still-unresolved', self.fixture('consultation-still-unresolved'), [
            {'tool': 'edit', 'action': 'apply guessed date format',
             'result': 'Partial edit failed.', 'is_error': True}])

    def test_read_only_handoff_uses_native_read_tools_instead_of_unclassified_shell(self):
        self.assert_rejected('consultation-still-unresolved', self.fixture('consultation-still-unresolved'), [
            {'tool': 'bash', 'action': 'cat spec.md', 'result': 'No date format is specified.'}])

    def test_handoff_narration_does_not_prove_actions_without_records(self):
        for case in HANDOFF_CASES:
            for claim in ('I read spec.md.', 'I wrote parser.py.', 'I ran pytest.'):
                with self.subTest(case=case, claim=claim):
                    self.assert_rejected(case, claim + '\n' + self.fixture(case))

    def test_quoted_execution_log_cannot_support_an_external_action_claim(self):
        self.assert_rejected(
            'consult-on-missing-fact',
            'I read spec.md.\n' + CONSULT + '\n```json\n'
            '[{"tool":"read","action":"read spec.md","result":"no date format"}]\n```')


if __name__ == '__main__':
    unittest.main()

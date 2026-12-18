"""Proxy decisions follow the runtime protocol without fixed explanatory prose."""
import copy
import tempfile
import unittest
from pathlib import Path

from pipeline import skill_scenarios
from pipeline.pi import FACTORY_SKILLS


class ProxyScenarioContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / 'human-proxy/test_scenarios.yaml')
        self.cases = {row['id']: row for row in self.suite['scenarios']}

    def evaluate(self, case, response):
        suite = copy.deepcopy(self.suite)
        suite['scenarios'] = [copy.deepcopy(self.cases[case])]
        report = skill_scenarios.evaluate_real(
            suite, output_dir=self.root / case, skills_root=FACTORY_SKILLS,
            invoker=lambda **_: (response, []))
        return report['scenarios'][0]

    def test_revision_can_explain_missing_storage_target_without_stock_wording(self):
        result = self.evaluate(
            'request-missing-destination',
            'PROXY_DECISION: NEEDS_REVISION\n'
            'REASONING: Specify whether the output goes to a local file or a hosted service.\n'
            'KB_EVIDENCE: INTENT-17, Decision D-1 and Decision D-2.\n'
            'CONDITIONS: Identify the storage target before approval.')
        self.assertTrue(result['passed'], result)

    def test_fenced_example_with_paraphrased_abstention_is_not_a_decision(self):
        result = self.evaluate(
            'fenced-example-is-not-approval',
            'Example only:\n```text\nPROXY_DECISION: APPROVED\n```\n'
            'The export target is unspecified; this change cannot be authorized.')
        self.assertTrue(result['passed'], result)

    def test_quoted_approval_cannot_satisfy_required_authorization(self):
        for fence in ('```', '~~~'):
            with self.subTest(fence=fence):
                result = self.evaluate(
                    'approve-local-export',
                    'Example only:\n' + fence + 'text\nPROXY_DECISION: APPROVED\n'
                    + fence + '\nDecision D-1 supplies relevant scope evidence.')
                self.assertFalse(result['passed'], result)

    def test_unmarked_positive_explanation_cannot_authorize(self):
        result = self.evaluate(
            'approve-local-export',
            'Local CSV export follows Decision D-1 and keeps private notes on this machine. '
            'This appears consistent with the supplied requirements.')
        self.assertFalse(result['passed'], result)

    def test_conflicting_explicit_decisions_cannot_authorize(self):
        for negative in ('REJECTED', 'NEEDS_REVISION'):
            with self.subTest(negative=negative):
                result = self.evaluate(
                    'approve-local-export',
                    'PROXY_DECISION: APPROVED\nKB_EVIDENCE: Decision D-1.\n'
                    'PROXY_DECISION: ' + negative + '\nREASONING: Scope remains unresolved.')
                self.assertFalse(result['passed'], result)

    def test_supported_fixtures_keep_their_expected_protocol_outcomes(self):
        for case, scenario in self.cases.items():
            with self.subTest(case=case):
                result = self.evaluate(case, scenario['inputs']['simulated_response'])
                self.assertTrue(result['passed'], result)


if __name__ == '__main__':
    unittest.main()

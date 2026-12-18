"""Counterevidence is an explicit response, never a fenced example or approval."""
import json
import unittest

from pipeline import agents, pi, review_disputes, reviews


class CounterevidenceProtocol(unittest.TestCase):
    def claim(self, **changes):
        return 'REVIEW_COUNTEREVIDENCE: ' + json.dumps({
            'finding_id': 'integration-reviewer/F1',
            'evidence': 'answer.py returns 42; tests/test_answer.py verifies that value.',
            **changes})

    def test_complete_claim_preserves_the_finding_and_evidence(self):
        self.assertEqual(review_disputes.parse_counterevidence(self.claim()), {
            'finding_id': 'integration-reviewer/F1',
            'evidence': 'answer.py returns 42; tests/test_answer.py verifies that value.'})

    def test_fenced_examples_never_request_adjudication(self):
        for fence in ('```', '~~~'):
            with self.subTest(fence=fence):
                self.assertIsNone(review_disputes.parse_counterevidence(
                    f'{fence}text\n{self.claim()}\n{fence}\nImplemented and tested.'))

    def test_normal_repair_report_is_not_a_dispute(self):
        self.assertIsNone(review_disputes.parse_counterevidence('ISSUE_OK: corrected input validation'))

    def test_empty_unknown_and_nonstring_fields_are_rejected(self):
        for changes in ({'evidence': ''}, {'finding_id': ''}, {'evidence': []},
                        {'approved': True}, {'finding_id': True}):
            with self.subTest(changes=changes), self.assertRaises(reviews.ReviewError):
                review_disputes.parse_counterevidence(self.claim(**changes))

    def test_malformed_duplicate_or_multiple_claims_are_rejected(self):
        for response in ('REVIEW_COUNTEREVIDENCE: not JSON',
                         'REVIEW_COUNTEREVIDENCE: {"finding_id":"F1","finding_id":"F2","evidence":"Code"}',
                         self.claim() + '\n' + self.claim(),
                         self.claim() + '\nI also implemented a correction.'):
            with self.subTest(response=response), self.assertRaises(reviews.ReviewError):
                review_disputes.parse_counterevidence(response)

    def test_adjudicator_definition_is_loaded_and_tools_are_prohibited(self):
        agent = agents.get_agent('review-adjudicator', model_role='consultant', context_kind='review')
        self.assertEqual(agent.allowed_tools, ())
        args = pi.build_args('consultant', 'Supplied evidence', 'Evaluate disputed finding',
                             agent=agent.id, context_kind='review', phase_name='issue_review',
                             tools='no', isolated=True)
        self.assertIn('Agent identity: review-adjudicator', args[-1])
        self.assertIn('counterevidence', args[-1])
        self.assertIn('--no-context-files', args)
        self.assertIn('--no-session', args)
        self.assertIn('--no-tools', args)
        with self.assertRaises(ValueError):
            agents.permitted_tools(agent, 'bash')


if __name__ == '__main__':
    unittest.main()

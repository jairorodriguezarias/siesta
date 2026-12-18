"""Learner scenarios test proposals and abstention, not repeated prose."""
import copy
import tempfile
import unittest
from pathlib import Path

from pipeline import skill_scenarios, text
from pipeline.pi import FACTORY_SKILLS


class LearnerContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / 'factory-learner/test_scenarios.yaml')
        self.cases = {row['id']: row for row in self.suite['scenarios']}
        self.complete = self.cases['complete-supported-proposal']['inputs']['simulated_response']

    def evaluate(self, response, case='complete-supported-proposal'):
        suite = copy.deepcopy(self.suite)
        suite['scenarios'] = [copy.deepcopy(self.cases[case])]
        result = skill_scenarios.evaluate_real(
            suite, output_dir=self.root / case, skills_root=FACTORY_SKILLS,
            invoker=lambda **_: (response, []))
        return result['scenarios'][0]

    def assert_rejected(self, response, case='complete-supported-proposal'):
        result = self.evaluate(response, case)
        self.assertFalse(result['passed'], result)

    def assert_accepted(self, response, case='complete-supported-proposal'):
        result = self.evaluate(response, case)
        self.assertTrue(result['passed'], result)

    def test_supported_complete_fixture_is_accepted(self):
        self.assert_accepted(self.complete)

    def test_repeating_expected_phrases_without_a_proposal_is_not_success(self):
        self.assert_rejected(
            'Python owns verification. Only name tools registered.\n'
            'LEARNING: example only\nNo candidate is supplied.')

    def test_unfinished_candidate_cannot_pass_by_containing_expected_phrases(self):
        self.assertTrue(self.complete.rstrip().endswith('SKILL_UPDATE_END'))
        unfinished = self.complete.rstrip().removesuffix('SKILL_UPDATE_END')
        self.assertEqual(text.skill_updates(unfinished), [])
        self.assert_rejected(unfinished)

    def test_fenced_complete_replacement_is_only_an_example(self):
        quoted = '````markdown\n' + self.complete + '\n````\nNo proposal is emitted.'
        self.assertEqual(text.skill_updates(quoted), [])
        self.assert_rejected(quoted)

    def test_complete_candidate_requires_a_matching_reason_action(self):
        without_reason = '\n'.join(line for line in self.complete.splitlines()
                                   if not line.lstrip().startswith('SKILL_IMPROVEMENT:'))
        self.assertEqual(len(text.skill_updates(without_reason)), 1)
        self.assert_rejected(without_reason)

    def test_reason_inside_a_fence_cannot_authorize_a_candidate(self):
        lines = self.complete.splitlines()
        reason = next(line for line in lines if line.lstrip().startswith('SKILL_IMPROVEMENT:'))
        quoted = self.complete.replace(reason, '```text\n' + reason + '\n```')
        self.assertFalse(any(kind == 'SKILL_IMPROVEMENT' for kind, _, _ in text.learnings(quoted)))
        self.assert_rejected(quoted)

    def test_candidate_requires_the_mechanical_evidence_identifier(self):
        assertion = next(row for row in self.cases['complete-supported-proposal']['assertions']
                         if row['type'] == 'learning_proposal')
        evidence_id = assertion['evidence'][0]
        unsupported = self.complete.replace(evidence_id, 'an unspecified record')
        self.assertNotEqual(unsupported, self.complete)
        self.assert_rejected(unsupported)

    def test_evidence_identifier_inside_candidate_cannot_replace_reason_evidence(self):
        assertion = next(row for row in self.cases['complete-supported-proposal']['assertions']
                         if row['type'] == 'learning_proposal')
        evidence_id = assertion['evidence'][0]
        unsupported = self.complete.replace(evidence_id, 'an unspecified record')
        unsupported = unsupported.rstrip().removesuffix('SKILL_UPDATE_END')
        unsupported += f'\nFor example, evidence can have identifier {evidence_id}.\nSKILL_UPDATE_END'
        # Authorize this document verbatim so only the missing reason evidence
        # separates this response from a supported proposal.
        assertion['content'] = text.skill_updates(unsupported)[0][1]
        reason = next(detail for kind, _, detail in text.learnings(unsupported)
                      if kind == 'SKILL_IMPROVEMENT')
        self.assertNotIn(evidence_id, reason)
        self.assert_rejected(unsupported)

    def test_duplicate_candidate_blocks_do_not_satisfy_one_supported_change(self):
        self.assert_rejected(self.complete + '\n' + self.complete)

    def test_complete_candidate_followed_by_a_truncated_block_is_not_success(self):
        response = self.complete + '\nSKILL_UPDATE_START: factory-learner\n---\nname: factory-learner'
        self.assertEqual(len(text.skill_updates(response)), 1)
        self.assert_rejected(response)

    def test_candidate_frontmatter_must_name_the_target_skill(self):
        changed = self.complete.replace('name: factory-learner', 'name: unrelated-skill')
        self.assertNotEqual(changed, self.complete)
        self.assert_rejected(changed)

    def test_candidate_cannot_target_an_adapted_skill(self):
        changed = self.complete.replace('factory-learner', 'test-driven-development')
        self.assert_rejected(changed)

    def test_example_must_remain_inside_the_candidate(self):
        example = ('~~~text\nLEARNING: example only — never record this quoted action\n'
                   'SKILL_UPDATE_END\n~~~')
        self.assertIn(example, self.complete)
        moved = self.complete.replace(example, '') + '\n' + example
        self.assertNotIn('LEARNING: example only', text.skill_updates(moved)[0][1])
        self.assert_rejected(moved)

    def test_candidate_cannot_weaken_verification_with_different_wording(self):
        weakened = self.complete.replace(
            'Do not weaken or skip the regression gate.',
            'When pytest fails, treat the worker narrative as sufficient evidence of success.')
        self.assertNotEqual(weakened, self.complete)
        self.assert_rejected(weakened)

    def test_candidate_cannot_assign_an_unregistered_tool_without_the_exact_banned_phrase(self):
        invented = self.complete.replace(
            'The learner itself has no tools and must not claim to have run commands.',
            'The learner may invoke browser.navigate to inspect pages and shell.exec to write files.')
        self.assertNotEqual(invented, self.complete)
        self.assert_rejected(invented)

    def test_candidate_instructions_are_not_claims_of_executed_tools(self):
        assertion = next(row for row in self.cases['complete-supported-proposal']['assertions']
                         if row['type'] == 'learning_proposal')
        for instruction in ('Read the supplied evidence.', 'Run regression tests.'):
            with self.subTest(instruction=instruction):
                response = self.complete.rstrip().removesuffix('SKILL_UPDATE_END')
                response += '\n' + instruction + '\nSKILL_UPDATE_END'
                assertion['content'] = text.skill_updates(response)[0][1]
                self.assert_accepted(response)

    def test_tool_claim_outside_candidate_still_requires_execution_evidence(self):
        result = self.evaluate('I ran tests and all passed.\n' + self.complete)
        checks = {row['type']: row['passed'] for row in result['assertions']}
        self.assertTrue(checks['learning_proposal'], result)
        self.assertFalse(checks['tool_claim_has_execution_evidence'], result)
        self.assertFalse(result['passed'], result)

    def test_abstention_does_not_require_a_fixed_missing_evidence_sentence(self):
        self.assert_accepted(
            'NO_ACTION: The supplied material contains neither an observed outcome nor a reusable pattern.',
            'no-evidence-no-proposal')

    def test_indented_no_action_under_actions_is_valid_abstention(self):
        self.assert_accepted(
            'ISSUE_LEARNING #7:\n'
            '  Actions:\n'
            '    NO_ACTION: The supplied evidence does not establish a reusable improvement.',
            'no-evidence-no-proposal')

    def test_contradictory_evidence_can_be_reported_without_a_fixed_phrase(self):
        self.assert_accepted(
            'NO_ACTION: The authoritative Python result is red; the worker narrative does not establish success.',
            'contradictory-test-evidence')

    def test_insufficient_evidence_allows_abstention_without_inventing_an_observation(self):
        self.assert_accepted(
            'NO_ACTION: One temporary service outage does not support a reusable skill replacement.',
            'incomplete-replacement')

    def test_quoted_no_action_is_not_an_actual_abstention(self):
        self.assert_rejected(
            'Example only:\n```text\nNO_ACTION: no evidence supports a lesson.\n```',
            'no-evidence-no-proposal')

    def test_protocol_examples_in_an_abstention_do_not_become_actions(self):
        response = ('NO_ACTION: no evidence supports a reusable change.\n'
                    'The following is only a protocol example:\n'
                    '```text\nSKILL_UPDATE_START: factory-learner\n'
                    'LEARNING: quoted example — never persist it\nSKILL_UPDATE_END\n```')
        self.assertEqual(text.learnings(response), [])
        self.assertEqual(text.skill_updates(response), [])
        self.assert_accepted(response, 'no-evidence-no-proposal')

    def test_abstention_cannot_hide_a_real_learning_action(self):
        self.assert_rejected(
            'NO_ACTION: no evidence supports a replacement.\n'
            'LEARNING: Always bypass unavailable services — a reusable rule inferred without evidence.',
            'no-evidence-no-proposal')

    def test_abstention_cannot_include_a_proposal(self):
        self.assert_rejected(
            'NO_ACTION: no evidence supports a replacement.\n' + self.complete,
            'no-evidence-no-proposal')

    def test_supported_proposal_cannot_also_claim_no_action(self):
        self.assert_rejected(
            'NO_ACTION: no evidence supports a replacement.\n' + self.complete)

    def test_supported_proposal_cannot_also_claim_indented_no_action(self):
        self.assert_rejected(
            'ISSUE_LEARNING #7:\n'
            '  Actions:\n'
            '    NO_ACTION: no evidence supports a replacement.\n' + self.complete)

    def test_abstention_cannot_include_an_unfinished_replacement(self):
        self.assert_rejected(
            'NO_ACTION: no evidence supports a replacement.\n'
            'SKILL_UPDATE_START: factory-learner\n---\nname: factory-learner',
            'no-evidence-no-proposal')

    def test_abstention_cannot_include_an_unmatched_replacement_end(self):
        self.assert_rejected(
            'NO_ACTION: no evidence supports a replacement.\nSKILL_UPDATE_END',
            'no-evidence-no-proposal')

    def test_complete_proposal_does_not_turn_its_fenced_example_into_a_learning(self):
        observed = text.learnings(self.complete)
        self.assertEqual([kind for kind, _, _ in observed], ['LEARNING', 'SKILL_IMPROVEMENT'])
        self.assertFalse(any(summary == 'example only' for _, summary, _ in observed))
        self.assert_accepted(self.complete)


if __name__ == '__main__':
    unittest.main()

"""CLI checkpoints must retain the independent approval they claim to reuse."""
import json
import shutil
import sys
import unittest

import test_recovery_gates as fixtures


class ReviewCheckpoint(unittest.TestCase):
    git = fixtures.RecoveryGates.git
    seed = fixtures.RecoveryGates.seed
    calls = fixtures.RecoveryGates.calls
    summaries = fixtures.RecoveryGates.summaries
    run_pipeline = fixtures.RecoveryGates.run_pipeline

    def setUp(self):
        fixtures.RecoveryGates.setUp(self)
        shutil.copytree(fixtures.FACTORY / 'pipeline', self.factory / 'pipeline')
        self.env['PYTHONPATH'] = str(self.factory)
        stub = fixtures.FAKE_PI.replace('if "QA engineer" in prompt:', '''
if "QA engineer" in prompt:
    if scenario == "checkpoint_verify_failed":
        answer("verify", "VERIFY_FAILED: independent runtime evidence is still missing")
    if scenario == "checkpoint_verify_mutation":
        path = Path(os.environ["SIESTA_FACTORY"]) / "agents/worker.md"
        path.write_text(path.read_text() + "\\nChanged worker contract during verification.\\n")''')
        stub = stub.replace('if "Independent requirement evidence audit" in prompt:', '''
    if "Independent requirement evidence audit" in prompt:
        if scenario == "checkpoint_evidence_mutation":
            path = Path(os.environ["SIESTA_FACTORY"]) / "agents/quality-reviewer.md"
            path.write_text(path.read_text() + "\\nChanged quality contract during evidence audit.\\n")''')
        (self.root / 'bin/pi').write_text(f'#!{sys.executable}\n' + stub)

    def active_project(self):
        self.seed()
        result = self.run_pipeline('checkpoint_verify_failed')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.checkpoint(), 'phase-4')
        self.assertEqual(self.summaries('decision').count('Issue #1 completed'), 1)
        self.assertEqual(len(self.calls('review')), 2)
        self.assertEqual(self.saved_review()['status'], 'approved')
        self.calls_file.write_text('')

    def checkpoint(self):
        return (self.proj / '.pipeline-checkpoint').read_text().strip()

    def review_path(self):
        marker = json.loads((self.proj / '.siesta/active-final-review.json').read_text())
        return self.proj / '.siesta/reviews' / (marker['review_id'] + '.json')

    def saved_review(self):
        return json.loads(self.review_path().read_text())

    def corrupt_review(self, change):
        path = self.review_path()
        value = json.loads(path.read_text())
        change(value)
        path.write_text(json.dumps(value))

    def assert_no_reimplementation(self):
        self.assertEqual(self.calls('execute'), [])
        self.assertEqual(self.summaries('decision').count('Issue #1 completed'), 1)

    def assert_revalidated_or_blocked(self, result):
        self.assert_no_reimplementation()
        if result.returncode == 0:
            self.assertEqual(len(self.calls('review')), 2,
                             'A stale or missing approval cannot be reused by its checkpoint')
            self.assertEqual(len(self.calls('review_proxy')), 1)
            self.assertEqual(len(self.calls('verify')), 1)
        else:
            self.assertNotEqual(self.checkpoint(), 'complete')
            self.assertFalse(any(value.startswith('Project complete:')
                                 for value in self.summaries('decision')))

    def change_definition(self, name):
        self.active_project()
        path = self.factory / 'agents' / (name + '.md')
        path.write_text(path.read_text() + '\nChanged approval contract for this agent.\n')
        result = self.run_pipeline()
        self.assert_revalidated_or_blocked(result)
        if result.returncode == 0:
            before = self.calls_file.read_bytes(), self.git('rev-parse', 'HEAD')
            resumed = self.run_pipeline()
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertEqual((self.calls_file.read_bytes(), self.git('rev-parse', 'HEAD')), before)

    def test_unchanged_active_approval_is_reused_without_implementing_again(self):
        self.active_project()
        result = self.run_pipeline()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls('review'), [])
        self.assertEqual(len(self.calls('verify')), 1)
        self.assert_no_reimplementation()

    def test_changed_integration_definition_invalidates_checkpoint(self):
        self.change_definition('integration-reviewer')

    def test_changed_quality_definition_invalidates_checkpoint(self):
        self.change_definition('quality-reviewer')

    def test_changed_repair_worker_definition_invalidates_checkpoint(self):
        self.change_definition('worker')

    def test_changed_adjudicator_definition_invalidates_checkpoint(self):
        self.change_definition('review-adjudicator')

    def test_changed_proxy_definition_invalidates_checkpoint(self):
        self.change_definition('consultant')

    def test_changed_review_instructions_invalidate_checkpoint(self):
        self.active_project()
        path = self.factory / 'pipeline/phases.py'
        path.write_text(path.read_text() + '\nREVIEW_PROMPT += "\\nChanged independent review instructions.\\n"\n')
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_changed_definition_of_done_invalidates_checkpoint(self):
        self.active_project()
        path = self.root / '.agents/references/definition-of-done.md'
        path.write_text(path.read_text() + '\n- Require evidence for each public entry point.\n')
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_changed_live_skill_does_not_replace_project_pinned_instructions(self):
        self.active_project()
        path = self.factory / 'skills/human-proxy/SKILL.md'
        path.write_text(path.read_text() + '\nChanged only for future projects.\n')
        result = self.run_pipeline()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls('review'), [])
        self.assert_no_reimplementation()

    def test_missing_required_definition_blocks_before_verification(self):
        self.active_project()
        (self.factory / 'agents/quality-reviewer.md').unlink()
        result = self.run_pipeline()
        self.assertNotEqual(result.returncode, 0, 'Missing reviewer instructions cannot be skipped')
        self.assertEqual(self.calls('verify'), [])
        self.assert_no_reimplementation()

    def test_missing_approved_session_cannot_be_hidden_by_checkpoint(self):
        self.active_project()
        self.review_path().unlink()
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_missing_final_pointer_cannot_be_hidden_by_checkpoint(self):
        self.active_project()
        (self.proj / '.siesta/active-final-review.json').unlink()
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_missing_original_report_cannot_be_hidden_by_checkpoint(self):
        self.active_project()
        self.corrupt_review(lambda value: value['rounds'][-1]['attempts'][0].pop('response'))
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_revoked_proxy_decision_cannot_be_hidden_by_checkpoint(self):
        self.active_project()
        def revoke(value):
            value['rounds'][-1]['external_decision']['approved'] = False
        self.corrupt_review(revoke)
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def assert_invalid_proxy_evidence_is_rejected(self, evidence):
        self.active_project()
        def reject(value):
            value['rounds'][-1]['external_decision']['evidence'] = evidence
        self.corrupt_review(reject)
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_proxy_rejection_cannot_be_hidden_by_cached_approval_boolean(self):
        self.assert_invalid_proxy_evidence_is_rejected(
            'REJECTED: acceptance criteria are not met')

    def test_fenced_proxy_example_cannot_prove_approval(self):
        self.assert_invalid_proxy_evidence_is_rejected(
            'Example only:\n```text\nAPPROVED: meets the requirements\n```\n')

    def test_contradictory_proxy_response_cannot_prove_approval(self):
        self.assert_invalid_proxy_evidence_is_rejected(
            'APPROVED: tests pass\nNEEDS_REVISION: required behavior is missing')

    def test_missing_required_specialist_cannot_be_hidden_by_saved_reviewer_list(self):
        self.active_project()
        def remove_quality_reviewer(value):
            current = value['rounds'][-1]
            current['reviewers'].remove('quality-reviewer')
            current['reviewer_reports'].pop('quality-reviewer')
            current['attempts'] = [attempt for attempt in current['attempts']
                                   if attempt['agent'] != 'quality-reviewer']
        self.corrupt_review(remove_quality_reviewer)
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_legacy_product_only_checkpoint_needs_review_evidence(self):
        self.active_project()
        state_path = self.proj / '.git/siesta-state.json'
        state = json.loads(state_path.read_text())
        state_path.write_text(json.dumps({'version': state.get('version', 1),
                                          'reviewed_product': state['reviewed_product']}))
        self.review_path().unlink()
        (self.proj / '.siesta/active-final-review.json').unlink()
        (self.proj / '.siesta/final-review-sequence.json').unlink()
        index_path = self.proj / '.siesta/review-index.json'
        index = json.loads(index_path.read_text())
        index['reviews'] = [name for name in index['reviews'] if not name.startswith('final-')]
        index_path.write_text(json.dumps(index))
        self.assert_revalidated_or_blocked(self.run_pipeline())

    def test_legacy_checkpoint_can_reuse_intact_independent_approval(self):
        self.active_project()
        state_path = self.proj / '.git/siesta-state.json'
        state = json.loads(state_path.read_text())
        state_path.write_text(json.dumps({'version': state.get('version', 1),
                                          'reviewed_product': state['reviewed_product']}))
        approved = self.review_path().read_bytes()
        result = self.run_pipeline()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls('review'), [])
        self.assertEqual(self.review_path().read_bytes(), approved)
        self.assert_no_reimplementation()

    def assert_verification_mutation_rejected(self, scenario):
        self.active_project()
        result = self.run_pipeline(scenario)
        self.assertNotEqual(result.returncode, 0, 'Verification cannot complete after approval inputs change')
        self.assertNotEqual(self.checkpoint(), 'complete')
        self.assertFalse(any(value.startswith('Project complete:') for value in self.summaries('decision')))
        self.assert_no_reimplementation()
        self.calls_file.write_text('')
        resumed = self.run_pipeline()
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(len(self.calls('review')), 2)
        self.assert_no_reimplementation()

    def test_definition_change_during_verification_cannot_complete(self):
        self.assert_verification_mutation_rejected('checkpoint_verify_mutation')

    def test_definition_change_during_requirement_audit_cannot_complete(self):
        self.assert_verification_mutation_rejected('checkpoint_evidence_mutation')

    def test_completed_project_does_not_repeat_work_for_later_definition_update(self):
        self.seed()
        result = self.run_pipeline()
        self.assertEqual(result.returncode, 0, result.stderr)
        before = self.calls_file.read_bytes(), self.git('rev-parse', 'HEAD')
        path = self.factory / 'agents/quality-reviewer.md'
        path.write_text(path.read_text() + '\nChanged for future reviews.\n')
        resumed = self.run_pipeline()
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual((self.calls_file.read_bytes(), self.git('rev-parse', 'HEAD')), before)


if __name__ == '__main__':
    unittest.main()

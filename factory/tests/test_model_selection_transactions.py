"""Model revisions remain coherent when persistence fails or is interrupted."""
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from pipeline import model_selection, repository


@contextmanager
def fail_replace(destination, *, after=False, error=None):
    """Cut persistence at a real file publication boundary, retaining its files."""
    replace = os.replace
    failure = error or OSError('injected publication failure')

    def interrupted(source, target, *args, **kwargs):
        if Path(target) == destination:
            if after:
                replace(source, target, *args, **kwargs)
            raise failure
        return replace(source, target, *args, **kwargs)

    with patch('os.replace', side_effect=interrupted):
        yield


class ModelSelectionTransactions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        defaults = {role: {'model': f'{role}-original', 'provider': 'ollama'}
                    for role in model_selection.ROLES}
        self.original = model_selection.normalize_selection({}, role_defaults=defaults)
        self.changed = model_selection.normalize_selection({'phases': {
            'planning': {'model': 'replacement-planner', 'provider': 'ollama'}}},
            role_defaults=defaults)
        self.selection = model_selection.save_project(self.project, self.original)
        self.history = self.project / model_selection.REVISION_FILE

    def assert_single_revision(self):
        history = json.loads(self.history.read_text())
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]['previous'], self.original)
        self.assertEqual(history[0]['current'], self.changed)

    def assert_route_is_recorded_or_unavailable(self):
        # A pending transaction may expose the old route or refuse to serve it.
        # If it exposes the new route, its revision must already be durable.
        try:
            loaded = model_selection.load_project(self.project)
        except (OSError, ValueError, RuntimeError):
            return
        if loaded == self.changed:
            self.assertTrue(self.history.is_file(), 'new route has no durable revision')
            self.assert_single_revision()
        else:
            self.assertEqual(loaded, self.original)

    def initialize_approvals(self):
        subprocess.run(['git', 'init', '-q', str(self.project)], check=True)
        repository.save_state(self.project, {
            'design': 'approved-design', 'reviewed_product': 'approved-product',
            'reviewed_configuration': 'approved-configuration',
            'verified_product': 'approved-product', 'unrelated': 'preserve-me'})
        (self.project / '.pipeline-checkpoint').write_text('complete\n')
        (self.project / 'verify_verdict.txt').write_text('VERIFY_PASSED\n')

    def assert_approvals_invalidated(self):
        state = repository.load_state(self.project)
        self.assertNotIn('design', state)
        self.assertNotIn('reviewed_product', state)
        self.assertNotIn('reviewed_configuration', state)
        self.assertNotIn('verified_product', state)
        self.assertEqual(state['unrelated'], 'preserve-me')
        self.assertEqual((self.project / '.pipeline-checkpoint').read_text(), 'phase-2\n')
        self.assertFalse((self.project / 'verify_verdict.txt').exists())

    def assert_new_route_cannot_reuse_approvals(self):
        self.assert_route_is_recorded_or_unavailable()
        try:
            loaded = model_selection.load_project(self.project)
        except (OSError, ValueError, RuntimeError):
            return
        if loaded == self.changed:
            self.assert_approvals_invalidated()

    def interrupted_approval_update(self, target, *, after=False):
        failure = KeyboardInterrupt() if after else OSError('approval publication failed')
        with fail_replace(target, after=after, error=failure):
            with self.assertRaises(type(failure)):
                model_selection.save_project(self.project, self.changed)
            self.assert_new_route_cannot_reuse_approvals()
        model_selection.save_project(self.project, self.changed)
        self.assertEqual(model_selection.load_project(self.project), self.changed)
        self.assert_approvals_invalidated()
        self.assert_single_revision()

    def test_malformed_history_preserves_selection_and_history_bytes(self):
        self.history.write_text('{broken history\n')
        before_selection = self.selection.read_bytes()
        before_history = self.history.read_bytes()
        with self.assertRaises(ValueError):
            model_selection.save_project(self.project, self.changed)
        self.assertEqual(self.selection.read_bytes(), before_selection)
        self.assertEqual(self.history.read_bytes(), before_history)
        self.assertEqual(model_selection.load_project(self.project), self.original)

    def test_non_list_history_is_rejected_before_replacing_selection(self):
        self.history.write_text('{"unexpected": "object"}\n')
        before = self.selection.read_bytes()
        with self.assertRaises(ValueError):
            model_selection.save_project(self.project, self.changed)
        self.assertEqual(self.selection.read_bytes(), before)
        self.assertEqual(json.loads(self.history.read_text()), {'unexpected': 'object'})

    def test_null_pending_evidence_is_rejected_without_overwriting_it(self):
        pending = self.project / '.siesta/model-selection-update.json'
        pending.write_text('null\n')
        before = self.selection.read_bytes()
        with self.assertRaises(ValueError):
            model_selection.save_project(self.project, self.changed)
        self.assertEqual(self.selection.read_bytes(), before)
        self.assertEqual(pending.read_text(), 'null\n')
        self.assertFalse(self.history.exists())

    def test_symlinked_history_preserves_its_target_and_selection(self):
        target = self.project / 'outside-history.json'
        target.write_text('[]\n')
        self.history.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            model_selection.save_project(self.project, self.changed)
        self.assertEqual(target.read_text(), '[]\n')
        self.assertTrue(self.history.is_symlink())
        self.assertEqual(model_selection.load_project(self.project), self.original)

    def test_symlinked_history_temporary_preserves_its_target_and_selection(self):
        target = self.project / 'outside-temporary.txt'
        target.write_text('Keep this content\n')
        self.history.with_suffix('.tmp').symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            model_selection.save_project(self.project, self.changed)
        self.assertEqual(target.read_text(), 'Keep this content\n')
        self.assertEqual(model_selection.load_project(self.project), self.original)
        self.assertFalse(self.history.exists())

    def test_failed_revision_publication_cannot_expose_an_unrecorded_route(self):
        with fail_replace(self.history):
            with self.assertRaises(OSError):
                model_selection.save_project(self.project, self.changed)
            self.assert_route_is_recorded_or_unavailable()
        model_selection.save_project(self.project, self.changed)
        self.assertEqual(model_selection.load_project(self.project), self.changed)
        self.assert_single_revision()

    def test_interrupted_selection_publication_cannot_expose_an_unrecorded_route(self):
        with fail_replace(self.selection, after=True, error=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                model_selection.save_project(self.project, self.changed)
            self.assert_route_is_recorded_or_unavailable()
        model_selection.save_project(self.project, self.changed)
        self.assertEqual(model_selection.load_project(self.project), self.changed)
        self.assert_single_revision()

    def test_interrupted_revision_publication_retries_without_duplicate_history(self):
        with fail_replace(self.history, after=True, error=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                model_selection.save_project(self.project, self.changed)
            self.assert_route_is_recorded_or_unavailable()
        model_selection.save_project(self.project, self.changed)
        model_selection.save_project(self.project, self.changed)
        self.assertEqual(model_selection.load_project(self.project), self.changed)
        self.assert_single_revision()

    def test_successful_change_invalidates_approvals_before_serving_new_route(self):
        self.initialize_approvals()
        model_selection.save_project(self.project, self.changed)
        self.assertEqual(model_selection.load_project(self.project), self.changed)
        self.assert_approvals_invalidated()
        self.assert_single_revision()

    def test_failed_state_publication_keeps_new_route_unavailable(self):
        self.initialize_approvals()
        self.interrupted_approval_update(repository.state_path(self.project))

    def test_interrupt_after_state_publication_preserves_pending_invalidation(self):
        self.initialize_approvals()
        self.interrupted_approval_update(repository.state_path(self.project), after=True)

    def test_failed_checkpoint_publication_keeps_new_route_unavailable(self):
        self.initialize_approvals()
        self.interrupted_approval_update(self.project / '.pipeline-checkpoint')

    def test_interrupt_after_checkpoint_publication_does_not_duplicate_revision(self):
        self.initialize_approvals()
        self.interrupted_approval_update(self.project / '.pipeline-checkpoint', after=True)

    def test_completed_iteration_model_recheck_does_not_repeat_completion(self):
        import test_iterations
        harness = test_iterations.IterationRuns()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        harness.prepare()
        result = harness.run_cli('--project', harness.proj, '--iterate', 'Double answer')
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        commits_before = harness.git('log', '--format=%s').count('Project verified:')
        learners_before = len(harness.calls('learner'))
        saved = model_selection.load_project(harness.proj)
        changed = model_selection.normalize_selection({'agents': {'verification': {'worker': {
            'model': 'replacement-worker', 'provider': 'ollama'}}}},
            role_defaults=saved['role_defaults'])
        model_selection.save_project(harness.proj, changed)
        result = harness.run_cli('--project', harness.proj, '--iterate', 'Double answer')
        self.assertEqual(result.returncode, 0, result.stderr[-3000:])
        self.assertEqual(harness.git('log', '--format=%s').count('Project verified:'), commits_before)
        self.assertEqual(len(harness.calls('learner')), learners_before)
        self.assertEqual((harness.proj / '.pipeline-checkpoint').read_text().strip(), 'complete')

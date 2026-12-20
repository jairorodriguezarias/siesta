"""A project remains actionable after the desktop process or a review fails."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from pipeline import design, repository
from pipeline.__main__ import GITIGNORE
from pipeline.web.runner import Conflict, Desktop


class ProjectRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        factory = Path(tmp.name)
        self.desktop = Desktop(factory)
        self.addCleanup(self.desktop.close)
        self.project = factory / 'projects/reader'
        self.project.mkdir(parents=True)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Desktop Test')
        self.git('config', 'user.email', 'desktop@example.invalid')
        (self.project / '.gitignore').write_text(GITIGNORE)
        (self.project / '.pipeline-checkpoint').write_text('phase-2\n')
        (self.project / '.pipeline-idea').write_text('Reader')
        (self.project / 'kb').mkdir()
        (self.project / 'kb/graph.json').write_text(json.dumps({'nodes': [
            {'id': 'n1', 'type': 'intent', 'detail': 'Reader', 'summary': 'Intent'}]}))
        (self.project / 'spec.md').write_text(
            '# Reader\n## Acceptance criteria\n- R1: Read a book.\n')
        (self.project / 'issues.md').write_text(
            '## Issue #1: Reader\nR1: Read a book.\nTest strategy: Read one page.\n'
            'Dependencies: none\nReview: standard\n')
        self.git('add', '-A')
        self.git('commit', '-qm', 'Initial design')
        with patch.object(design, 'run_pi', return_value='bad reply'):
            with self.assertRaises(design.DesignReviewBlocked):
                design.review(self.project, 'Reader')

    def git(self, *args):
        return repository.checked_git(self.project, *args)

    def test_retry_from_project_list_uses_selected_directory_and_exact_session(self):
        project = self.desktop.projects()[0]
        block = project['design_block']
        self.assertTrue(block['reason'])
        process = Mock()
        process.poll.return_value = 1
        with patch('pipeline.web.runner.subprocess.Popen', return_value=process) as popen:
            with self.assertRaises(Conflict):
                self.desktop.start('', project='reader', retry_design='design-stale')
            with self.assertRaises(ValueError):
                self.desktop.start('new idea', retry_design=block['id'])
            popen.assert_not_called()
            state = self.desktop.start('', project='reader', retry_design=block['id'])
        self.assertEqual(state['resume']['design_block'], block)
        args = popen.call_args.args[0]
        self.assertIn('--retry-design=' + block['id'], args)
        self.assertEqual(args[args.index('--project') + 1], str(self.project))
        self.assertNotIn('--auto', args)

    def test_correction_only_commits_selected_design_and_rejects_stale_edits(self):
        spec = self.project / 'spec.md'
        spec.write_bytes(spec.read_bytes().replace(b'\n', b'\r\n'))
        self.git('commit', '-qam', 'Preserve original line endings')
        editor = self.desktop.editable_design('reader')
        self.assertIn('R1', editor['spec'])
        self.assertIn('Issue #1', editor['plan'])
        original_spec = (self.project / 'spec.md').read_bytes()
        improved = editor['plan'].replace('Read one page.', 'Assert the first page is readable.')
        self.desktop.correct_design('reader', editor['revision'],
                                    editor['spec'].replace('\r\n', '\n'), improved)
        self.assertEqual(self.git('diff', '--name-only', 'HEAD~', 'HEAD'), b'issues.md\n')
        self.assertEqual((self.project / 'issues.md').read_text(), improved)
        self.assertEqual((self.project / 'spec.md').read_bytes(), original_spec)
        self.assertEqual(self.git('status', '--porcelain'), b'')
        self.assertEqual((self.project / '.pipeline-checkpoint').read_text(), 'phase-2\n')
        self.assertTrue(self.desktop.project('reader')['design_block'])
        with self.assertRaises(Conflict):
            self.desktop.correct_design('reader', editor['revision'], editor['spec'], editor['plan'])
        self.assertEqual((self.project / 'issues.md').read_text(), improved)

    def test_invalid_or_conflicting_edits_leave_local_work_alone(self):
        editor = self.desktop.editable_design('reader')
        spec, plan = editor['spec'], editor['plan']
        def save(spec, plan):
            self.desktop.correct_design('reader', editor['revision'], spec, plan)

        with self.assertRaisesRegex(ValueError, 'acceptance criteria'):
            save(spec.replace('book', 'movie'), plan)
        with self.assertRaisesRegex(ValueError, 'test strategy'):
            save(spec, plan.replace('Test strategy:', 'Unknown:'))
        with self.assertRaises(ValueError):
            save(None, plan)
        with patch.object(self.desktop, '_active', return_value=True), self.assertRaises(Conflict):
            save(spec, plan + 'Typo fix\n')
        self.assertEqual(self.git('status', '--porcelain'), b'')
        (self.project / 'new.txt').write_text('user changes')
        with self.assertRaisesRegex(RuntimeError, 'Uncommitted'):
            save(spec, plan + 'Typo fix\n')
        self.assertEqual((self.project / 'issues.md').read_text(), plan)
        self.assertEqual((self.project / 'new.txt').read_text(), 'user changes')

    def test_commit_failure_restores_both_saved_documents(self):
        editor = self.desktop.editable_design('reader')
        head = self.git('rev-parse', 'HEAD')
        hook = self.project / '.git/hooks/pre-commit'
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, 'commit'):
            self.desktop.correct_design('reader', editor['revision'],
                                        '# Draft\n' + editor['spec'], editor['plan'] + 'Details\n')
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)
        self.assertEqual(self.git('status', '--porcelain'), b'')
        self.assertEqual(self.desktop.editable_design('reader'), editor)

    def test_completed_issue_bodies_are_immutable_even_when_the_design_is_blocked(self):
        path = self.project / 'kb/graph.json'
        kb = json.loads(path.read_text())
        original = repository.read_plan(self.project)[1]
        kb['nodes'].append({'type': 'decision', 'id': 'n2', 'summary': 'Issue #1 completed',
                            'detail': json.dumps({'issue_sha256': repository.issue_digest(original)})})
        path.write_text(json.dumps(kb))
        self.git('commit', '-qam', 'Preserve a completed issue')
        editor = self.desktop.editable_design('reader')
        with self.assertRaisesRegex(ValueError, 'completed Issue #1'):
            self.desktop.correct_design('reader', editor['revision'], editor['spec'],
                                        editor['plan'].replace('one page', 'two pages'))
        self.assertEqual(self.git('status', '--porcelain'), b'')

    def test_no_edits_when_the_selected_session_is_no_longer_blocked(self):
        editor = self.desktop.editable_design('reader')
        ledger = self.project / '.siesta/design-review.json'
        data = json.loads(ledger.read_text())
        data['status'] = 'active'
        ledger.write_text(json.dumps(data))
        with self.assertRaisesRegex(RuntimeError, 'blocked design review'):
            self.desktop.correct_design('reader', editor['revision'], editor['spec'], editor['plan'])
        self.assertEqual(self.git('status', '--porcelain'), b'')

    def test_editor_never_saves_preview_truncation_or_follows_symlinks(self):
        plan = (self.project / 'issues.md').read_text() + 'a' * 70000
        (self.project / 'issues.md').write_text(plan)
        self.git('commit', '-qam', 'Large plan')
        editor = self.desktop.editable_design('reader')
        self.assertEqual(editor['plan'], plan)
        self.desktop.correct_design('reader', editor['revision'], '# Draft\n' + editor['spec'], plan)
        self.assertEqual((self.project / 'issues.md').read_text(), plan)
        private = self.project.parent / 'private.txt'
        private.write_text('private')
        (self.project / 'issues.md').unlink()
        (self.project / 'issues.md').symlink_to(private)
        with self.assertRaises((ValueError, RuntimeError)):
            self.desktop.editable_design('reader')
        self.assertEqual(private.read_text(), 'private')

    def test_manual_stop_must_be_reviewed_and_archived_explicitly(self):
        stop = self.project / 'stop.md'
        stop.write_text('Resolve issue one.')
        state = self.desktop.project('reader')
        self.assertIn('stop.md', state['documents'])
        with self.assertRaises(Conflict):
            self.desktop.start('', project='reader', retry_design=state['design_block']['id'])
        stop.write_text('Resolve issue two.')
        with self.assertRaises(Conflict):
            self.desktop.resolve_stop('reader', state['stop_revision'])
        latest = self.desktop.project('reader')
        with patch.object(self.desktop, '_active', return_value=True), self.assertRaises(Conflict):
            self.desktop.resolve_stop('reader', latest['stop_revision'])
        self.assertTrue(stop.is_file())
        resolved = self.desktop.resolve_stop('reader', latest['stop_revision'])
        self.assertFalse(resolved['stopped'])
        self.assertEqual(next((self.project / '.siesta/stops').glob('*.md')).read_text(),
                         'Resolve issue two.')
        self.assertFalse(stop.exists())

    def test_tracked_stop_or_completed_project_cannot_be_changed(self):
        stop = self.project / 'stop.md'
        stop.write_text('For the maintainer.')
        self.git('add', 'stop.md')
        self.git('commit', '-qm', 'Manual stop')
        with self.assertRaisesRegex(ValueError, 'tracked'):
            self.desktop.resolve_stop('reader', self.desktop.project('reader')['stop_revision'])
        self.assertTrue(stop.exists())
        (self.project / '.pipeline-checkpoint').write_text('complete\n')
        self.assertIsNone(self.desktop.project('reader')['design_block'])
        with self.assertRaises((ValueError, RuntimeError)):
            self.desktop.editable_design('reader')


if __name__ == '__main__':
    unittest.main()

"""Review context describes actual excerpts, never declarations inside source."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import issue_reviews, phases, source_context


ISSUE = ('Return the answer.\nReview: standard\nRequirements: R1\n'
         'Test strategy: Assert answer() == 42.\nDependencies: none.\n')


class SourceContextManifest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Source Context Test')
        self.git('config', 'user.email', 'context@example.invalid')
        (self.project / '.gitignore').write_text('.siesta/\nprivate.json\nregression_*.log\n')
        (self.project / 'spec.md').write_text('# Acceptance\n- R1: Return 42.\n')
        (self.project / 'issues.md').write_text(
            '## Issue #1: Answer\n' + ISSUE
            + '\n## Issue #2: Future\nFUTURE_ISSUE_MUST_NOT_ENTER_REVIEW\n')
        (self.project / 'answer.py').write_text('def answer():\n    return 42\n')
        self.commit('Initial contract')
        evidence = self.project / '.siesta'
        evidence.mkdir()
        (evidence / 'tests.json').write_text(json.dumps({'status': 'passed', 'passed': []}))

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.project, check=True,
                              capture_output=True, text=True).stdout

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-qm', message)
        self.base = self.git('rev-parse', 'HEAD').strip()

    def context(self, kind, *, expanded=False):
        if kind == 'issue':
            return issue_reviews._issue_review_context(
                self.project, 1, ISSUE, self.base, 'integration-reviewer', expanded=expanded)
        return phases._review_context(self.project, 'integration-reviewer', expanded=expanded)

    def long_source(self):
        name = 'oversized_context_source.py'
        marker = 'SOURCE_TAIL_AFTER_NORMAL_BUDGET'
        (self.project / name).write_text('# ' + 'x' * source_context.GATHER_BUDGET
                                        + '\n' + marker + ' = True\n')
        return name, marker

    def test_small_file_after_line_500_is_not_silently_lost(self):
        marker = 'LINE_502_HAS_REAL_PRODUCT_BEHAVIOR'
        (self.project / 'long.py').write_text(
            ''.join(f'# context line {number}\n' for number in range(501)) + marker + '\n')
        ordinary = source_context.gather(self.project)
        if marker not in ordinary:
            self.assertTrue(re.search(r'truncat|omitt|cut', ordinary, re.I),
                            'A file within the character budget lost its tail without notice.')
            self.assertIn(marker, source_context.gather(
                self.project, budget=source_context.GATHER_BUDGET * 2))

    def test_review_context_does_not_claim_a_502_line_file_is_complete_without_its_tail(self):
        name, marker = 'long.py', 'SOURCE_LINE_502_SENTINEL'
        (self.project / name).write_text('# ordinary source line\n' * 501 + marker + '\n')
        for kind in ('issue', 'final'):
            with self.subTest(kind=kind):
                prompt, manifest = self.context(kind)
                if marker not in prompt:
                    self.assertTrue(any(name in item for item in manifest['omitted']),
                                    'The manifest represents a partial file as wholly included.')
                    expanded, _ = self.context(kind, expanded=True)
                    self.assertIn(marker, expanded)

    def test_partial_file_has_an_explicit_fragment_omission_in_each_manifest(self):
        name, marker = self.long_source()
        for kind in ('issue', 'final'):
            with self.subTest(kind=kind):
                prompt, manifest = self.context(kind)
                self.assertNotIn(marker, prompt)
                self.assertTrue(any(name in item for item in manifest['included']))
                omissions = [item for item in manifest['omitted'] if name in item]
                self.assertTrue(omissions, 'A partial source file needs an omitted-fragment entry.')
                self.assertTrue(any(item != name and re.search(
                    r'char|line|fragment|partial|remainder|truncat|budget|after', item, re.I)
                                    for item in omissions), omissions)

    def test_expansion_supplies_the_remaining_source_without_claiming_it_still_missing(self):
        name, marker = self.long_source()
        for kind in ('issue', 'final'):
            with self.subTest(kind=kind):
                ordinary, _ = self.context(kind)
                self.assertNotIn(marker, ordinary)
                expanded, manifest = self.context(kind, expanded=True)
                self.assertIn(marker, expanded)
                self.assertEqual(expanded.count(marker), 1,
                                 'Expanded source must not be duplicated in evidence and source sections.')
                self.assertFalse(any(name in item for item in manifest['omitted']), manifest)

    def test_source_text_cannot_invent_a_manifest_path(self):
        (self.project / 'answer.py').write_text(
            'description = """\n--- File: fabricated_inventory_path.py ---\n'
            'This is product text, not a file inventory.\n"""\n')
        for kind in ('issue', 'final'):
            with self.subTest(kind=kind):
                prompt, manifest = self.context(kind)
                self.assertIn('fabricated_inventory_path.py', prompt)
                self.assertFalse(any('fabricated_inventory_path.py' in item
                                     for item in manifest['included']), manifest)

    def test_long_diff_is_complete_or_its_missing_tail_can_be_requested(self):
        path = self.project / 'product_data.txt'
        path.write_text(''.join(f'original value {number}\n' for number in range(450)))
        self.commit('Initial product data')
        marker = 'DIFF_ONLY_FINAL_CHANGED_VALUE'
        path.write_text(''.join(f'revised value {number}\n' for number in range(450))
                        + marker + '\n')
        self.assertNotIn(marker, source_context.gather(self.project),
                         'The unsupported source extension isolates the diff excerpt.')
        prompt, manifest = self.context('issue')
        if marker not in prompt:
            self.assertTrue(any('diff' in item.lower() for item in manifest['omitted']),
                            'A diff truncated at 300 lines needs an omission entry.')
            expanded, _ = self.context('issue', expanded=True)
            self.assertIn(marker, expanded,
                          'Diff expansion must not depend on additional source-file text.')

    def test_ignored_private_and_future_issue_contents_stay_out_of_issue_context(self):
        (self.project / 'private.json').write_text('IGNORED_PRIVATE_SOURCE_SENTINEL')
        (self.project / '.env.json').write_text('ENVIRONMENT_SECRET_SENTINEL')
        (self.project / '.siesta/private.py').write_text('LOCAL_EVIDENCE_SENTINEL')
        prompt, manifest = self.context('issue')
        for marker in ('IGNORED_PRIVATE_SOURCE_SENTINEL', 'ENVIRONMENT_SECRET_SENTINEL',
                       'LOCAL_EVIDENCE_SENTINEL', 'FUTURE_ISSUE_MUST_NOT_ENTER_REVIEW'):
            self.assertNotIn(marker, prompt)
        for path in ('private.json', '.env.json', '.siesta/private.py'):
            self.assertFalse(any(path in entry for entry in manifest['included']))
        self.assertTrue(any('issues.md' in entry for entry in manifest['omitted']))

    def test_source_budget_remains_bounded_for_many_large_files(self):
        for number in range(20):
            (self.project / f'module_{number:02d}.py').write_text('# ' + 'x' * 50_000 + '\n')
        packet = source_context.gather(self.project)
        self.assertLessEqual(len(packet), source_context.GATHER_BUDGET + 2_000)
        self.assertRegex(packet.lower(), r'truncat|omitt|cut')
        self.assertNotIn('--- File: module_19.py ---', packet)

    def test_expansion_can_reveal_more_source_while_its_formatted_text_is_shorter(self):
        marker = 'LAST_CHARACTER_BUDGET_SENTINEL'
        tail = self.project / 'zz_budget_boundary.py'
        for kind in ('issue', 'final'):
            with self.subTest(kind=kind):
                # Review prompts supply these complete contracts separately.
                exclude = {'spec.md', 'issues.md'}
                tail.write_text(marker)
                small = source_context.gather(
                    self.project, budget=source_context.GATHER_BUDGET * 2, exclude=exclude)
                padding = source_context.GATHER_BUDGET + 1 - len(small)
                tail.write_text('x' * padding + marker)
                ordinary = source_context.gather(self.project, exclude=exclude)
                expanded = source_context.gather(
                    self.project, budget=source_context.GATHER_BUDGET * 2, exclude=exclude)
                self.assertEqual(len(expanded), source_context.GATHER_BUDGET + 1)
                self.assertLess(len(expanded), len(ordinary),
                                'Removing omission notices makes this real expansion shorter.')
                self.assertNotIn(marker, ordinary)
                self.assertIn(marker, expanded)
                prompt, _ = self.context(kind, expanded=True)
                self.assertIn(marker, prompt)

    def test_large_diff_expands_even_when_all_source_text_was_already_included(self):
        path = self.project / 'diff_only_product_data.txt'
        path.write_text(''.join(f'old_{number:04d}=' + 'a' * 70 + '\n' for number in range(1000)))
        self.commit('Initial large data')
        marker = 'EXPANDED_DIFF_FINAL_SENTINEL'
        path.write_text(''.join(f'new_{number:04d}=' + 'b' * 70 + '\n' for number in range(1000))
                        + marker + '\n')
        diff = self.git('diff', '--no-ext-diff', '--no-color', self.base)
        self.assertGreater(len(diff), source_context.GATHER_BUDGET)
        self.assertLess(len(diff), source_context.GATHER_BUDGET * 2)
        self.assertEqual(source_context.gather(self.project), source_context.gather(
            self.project, budget=source_context.GATHER_BUDGET * 2))
        ordinary, manifest = self.context('issue')
        self.assertNotIn(marker, ordinary)
        self.assertTrue(any('diff' in entry.lower() for entry in manifest['omitted']))
        expanded, manifest = self.context('issue', expanded=True)
        self.assertIn(marker, expanded)
        self.assertFalse(any('diff' in entry.lower() for entry in manifest['omitted']))

    def test_reused_manifest_is_replaced_and_declares_explicit_source_exclusions(self):
        manifest = {'included': ['stale.py'], 'omitted': ['stale.txt'], 'stale': True}
        source_context.gather(self.project, exclude={'issues.md'}, manifest=manifest)
        self.assertEqual(set(manifest), {'included', 'omitted'})
        self.assertIn('issues.md', manifest['omitted'])
        self.assertNotIn('issues.md', manifest['included'])
        self.assertNotIn('stale.py', manifest['included'])
        source_context.gather(self.project, budget=0, exclude={'answer.py'}, manifest=manifest)
        self.assertEqual(manifest['included'], [])
        self.assertIn('answer.py', manifest['omitted'])
        self.assertIn('spec.md', manifest['omitted'])
        self.assertEqual(len(manifest['omitted']), len(set(manifest['omitted'])))

    def test_effective_issue_budget_changes_its_approval_configuration(self):
        before = issue_reviews._issue_review_configuration(
            self.project, 1, ISSUE, ('integration-reviewer',))
        with patch.object(issue_reviews, 'GATHER_BUDGET', issue_reviews.GATHER_BUDGET // 2):
            after = issue_reviews._issue_review_configuration(
                self.project, 1, ISSUE, ('integration-reviewer',))
        self.assertNotEqual(before, after,
                            'The budget actually used by the issue reviewer must bind approval.')

    def test_effective_final_budget_changes_its_approval_configuration(self):
        before = phases._review_configuration(self.project)
        with patch.object(phases, 'GATHER_BUDGET', phases.GATHER_BUDGET // 2):
            after = phases._review_configuration(self.project)
        self.assertNotEqual(before, after,
                            'The budget actually used by the final reviewers must bind approval.')

    def test_tracked_private_or_ignored_changes_do_not_enter_through_the_diff(self):
        ignore = self.project / '.gitignore'
        ignore.write_text(ignore.read_text() + 'ignored.json\n')
        for name in ('.env.json', 'ignored.json', '.ssh/credentials.json', '.env/secret.json'):
            with self.subTest(path=name):
                path = self.project / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('BASE_PRIVATE_FILE_SENTINEL')
                self.git('add', '-f', name)
                self.commit('Existing private file')
                path.write_text('CHANGED_PRIVATE_FILE_SENTINEL')
                self.assertNotIn('CHANGED_PRIVATE_FILE_SENTINEL', source_context.gather(self.project))
                prompt, _ = self.context('issue')
                self.assertNotIn('CHANGED_PRIVATE_FILE_SENTINEL', prompt)
                self.assertNotIn('BASE_PRIVATE_FILE_SENTINEL', prompt)

    def test_deleted_private_or_ignored_files_do_not_leak_their_previous_content(self):
        ignore = self.project / '.gitignore'
        ignore.write_text(ignore.read_text() + 'ignored.json\n')
        for name in ('.env.json', 'ignored.json', '.ssh/credentials.json'):
            with self.subTest(path=name):
                path = self.project / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('DELETED_PRIVATE_FILE_SENTINEL')
                self.git('add', '-f', name)
                self.commit('Existing private file')
                path.unlink()
                prompt, _ = self.context('issue')
                self.assertNotIn('DELETED_PRIVATE_FILE_SENTINEL', prompt)

    def test_modified_and_deleted_symlinks_do_not_enter_the_diff_context(self):
        external = tempfile.TemporaryDirectory()
        self.addCleanup(external.cleanup)
        outside = Path(external.name)
        old = outside / 'OLD_SYMLINK_DESTINATION_SENTINEL.py'
        new = outside / 'NEW_SYMLINK_DESTINATION_SENTINEL.py'
        old.write_text('OLD_EXTERNAL_CONTENT_SENTINEL')
        new.write_text('NEW_EXTERNAL_CONTENT_SENTINEL')
        for change in ('modify', 'delete'):
            with self.subTest(change=change):
                linked = self.project / f'linked_{change}.py'
                linked.symlink_to(old)
                self.commit('Existing symlink')
                linked.unlink()
                if change == 'modify':
                    linked.symlink_to(new)
                prompt, _ = self.context('issue')
                for marker in ('OLD_SYMLINK_DESTINATION_SENTINEL', 'NEW_SYMLINK_DESTINATION_SENTINEL',
                               'OLD_EXTERNAL_CONTENT_SENTINEL', 'NEW_EXTERNAL_CONTENT_SENTINEL'):
                    self.assertNotIn(marker, prompt)

    def test_deleted_product_data_remains_visible_even_without_a_source_extension(self):
        path = self.project / 'retired_product_data.txt'
        path.write_text('DELETED_PRODUCT_DATA_SENTINEL\n')
        self.commit('Initial product data')
        path.unlink()
        prompt, manifest = self.context('issue')
        self.assertIn('retired_product_data.txt', prompt)
        self.assertIn('-DELETED_PRODUCT_DATA_SENTINEL', prompt)
        self.assertTrue(any('diff' in entry.lower() for entry in manifest['included']))

    def test_future_issue_changes_cannot_reenter_active_review_through_diff(self):
        path = self.project / 'issues.md'
        path.write_text(path.read_text() + 'FUTURE_DIFF_ONLY_REQUIREMENT_SENTINEL\n')
        prompt, _ = self.context('issue')
        self.assertNotIn('FUTURE_DIFF_ONLY_REQUIREMENT_SENTINEL', prompt)
        self.assertNotIn('FUTURE_ISSUE_MUST_NOT_ENTER_REVIEW', prompt)


if __name__ == '__main__':
    unittest.main()

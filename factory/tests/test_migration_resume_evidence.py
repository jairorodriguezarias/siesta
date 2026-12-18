"""A saved migration is not a substitute for its independent review evidence."""
import json
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from pipeline import agents, migration, model_selection, repository, skill_versions
from pipeline.kb import Graph
from pipeline.pi import ROLE
from pipeline.source_context import gather


PASS = json.dumps({"version": 1, "verdict": "pass",
                   "summary": "The greeting matches the requirement and passing tests.",
                   "findings": []})


class MigrationResumeEvidence(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Migration test")
        self.git("config", "user.email", "migration@example.invalid")
        (self.project / ".gitignore").write_text(".siesta/\n")
        (self.project / "spec.md").write_text(
            "# Spec\n- R1: Return a greeting.\n- R2: Return a farewell.\n")
        (self.project / "issues.md").write_text(
            "## Issue #1: Historical greeting\nReturn a greeting.\n\n"
            "## Issue #2: Pending farewell\nReturn a farewell.\n"
            "**Review: standard**\n")
        graph = Graph(self.project / "kb/graph.json")
        graph.node("intent", "Intent", "Return a greeting and a farewell.")
        repository.commit(self.project, "Original plan")
        (self.project / "source.py").write_text("def greet():\n    return 'hello'\n")
        graph.node("decision", "Issue #1 completed", json.dumps({
            "issue_sha256": repository.issue_digest(repository.read_plan(self.project)[1]),
            "output": "Historical implementation completed."}))
        repository.commit(self.project, "Historical issue completed")
        skill_versions.pin_project(self.project)
        evidence = self.project / ".siesta"
        (evidence / "model-selection.json").write_text(json.dumps(
            model_selection.normalize_selection({}, role_defaults=ROLE)))
        (evidence / "review-policy.json").write_text('{"policy":"normal"}\n')
        self.calls = []

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.project), *args], stderr=subprocess.DEVNULL)

    def prepare(self, *, finished=False, legacy=False):
        return migration.prepare(self.project, was_existing=True,
                                 was_complete=finished, legacy_configuration=legacy)

    def revalidate(self, record):
        def suite(project, number):
            self.calls.append(("suite", number))
            (project / ".siesta/tests.json").write_text('{"status":"passed"}')
            return "passed"

        def invoke(_role, _prompt, *_args, **kwargs):
            self.calls.append(("model", kwargs["agent"]))
            return PASS

        return migration.revalidate_completed(
            self.project, record, run_regression=suite, run_pi=invoke, gather_fn=gather)

    def migrate(self):
        record = self.revalidate(self.prepare(legacy=True))
        self.assertEqual(record["status"], "complete")
        self.assertTrue(migration._approved_issue_review(self.project, 1))
        self.calls.clear()
        return next((self.project / ".siesta/reviews").glob("issue-1-*.json"))

    def history(self):
        return self.git("rev-parse", "HEAD"), repository.committed_nodes(self.project)

    def assert_lost_evidence_blocks_repeated_resume(self):
        before_history = self.history()
        migration_path = self.project / migration.MIGRATION_FILE
        index_path = self.project / ".siesta/review-index.json"
        before_record, before_index = migration_path.read_bytes(), index_path.read_bytes()
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "(?i)(review|evidence|migration)"):
                self.revalidate(self.prepare())
            self.assertEqual(self.calls, [])
            self.assertEqual(migration_path.read_bytes(), before_record)
            self.assertEqual(index_path.read_bytes(), before_index)
            self.assertEqual(self.history(), before_history)

    def test_missing_registered_review_blocks_without_new_budget_or_completion(self):
        review = self.migrate()
        review.unlink()
        self.assertFalse(migration._approved_issue_review(self.project, 1))
        self.assert_lost_evidence_blocks_repeated_resume()
        self.assertFalse(review.exists())

    def test_corrupt_approved_response_blocks_without_replacing_evidence(self):
        review = self.migrate()
        state = json.loads(review.read_text())
        state["rounds"][-1]["attempts"][0]["response"] = "not a review report"
        review.write_text(json.dumps(state))
        corrupt = review.read_bytes()
        self.assertFalse(migration._approved_issue_review(self.project, 1))
        self.assert_lost_evidence_blocks_repeated_resume()
        self.assertEqual(review.read_bytes(), corrupt)

    def assert_changed_configuration_revalidates_once(self, old_review):
        before_history = self.history()
        old_bytes = old_review.read_bytes()
        self.assertFalse(migration._approved_issue_review(self.project, 1))
        record = self.prepare()
        self.assertEqual(record["status"], "pending")
        self.assertEqual(record["pending_issue_reviews"], [1])
        self.revalidate(record)
        self.assertEqual(self.calls, [("suite", 1), ("model", "integration-reviewer"),
                                     ("model", "quality-reviewer")])
        self.assertTrue(migration._approved_issue_review(self.project, 1))
        self.assertEqual(old_review.read_bytes(), old_bytes)
        self.assertEqual(self.history(), before_history)
        self.calls.clear()
        self.revalidate(self.prepare())
        self.assertEqual(self.calls, [])
        self.assertEqual(self.history(), before_history)

    def test_model_change_revalidates_cached_migration_without_duplicate_ledger(self):
        old_review = self.migrate()
        path = self.project / ".siesta/model-selection.json"
        selection = json.loads(path.read_text())
        selection["role_defaults"]["consultant"]["model"] = "different-review-model"
        path.write_text(json.dumps(selection))
        self.assert_changed_configuration_revalidates_once(old_review)

    def test_definition_change_revalidates_cached_migration_without_duplicate_ledger(self):
        old_review = self.migrate()
        current = agents.AGENTS["integration-reviewer"]
        definition = self.project / ".siesta/revised-reviewer.md"
        definition.write_text(current.definition_path.read_text() + "\nCheck the greeting explicitly.\n")
        with patch.dict(agents.AGENTS, {current.id: replace(current, definition_path=definition)}):
            self.assert_changed_configuration_revalidates_once(old_review)

    def test_finished_project_does_not_reopen_missing_historical_review(self):
        review = self.migrate()
        review.unlink()
        before_history = self.history()
        self.revalidate(self.prepare(finished=True))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.history(), before_history)

    def test_unchanged_active_migration_reuses_review_without_extra_calls(self):
        review = self.migrate()
        before_history, before_review = self.history(), review.read_bytes()
        for _ in range(2):
            self.revalidate(self.prepare())
        self.assertEqual(self.calls, [])
        self.assertEqual(review.read_bytes(), before_review)
        self.assertEqual(self.history(), before_history)

    def test_finished_legacy_migration_revalidates_when_project_becomes_active(self):
        record = self.prepare(finished=True, legacy=True)
        self.assertEqual(record["status"], "finished")
        before_history = self.history()
        record = self.prepare()
        self.assertEqual(record["status"], "pending")
        self.assertEqual(record["pending_issue_reviews"], [1])
        self.revalidate(record)
        self.assertTrue(migration._approved_issue_review(self.project, 1))
        self.assertEqual(self.history(), before_history)


if __name__ == "__main__":
    unittest.main()

"""Skill proposal review uses independent, durable project review policy."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from pipeline import model_selection, reviews, skill_activation
from pipeline.kb import Graph


PASS = json.dumps({"version": 1, "verdict": "pass", "summary": "The gate is preserved.",
                   "findings": []})
FINDINGS = json.dumps({"version": 1, "verdict": "findings", "summary": "Unsupported change.",
    "findings": [{"id": "F1", "severity": "major", "target": "test gate",
                  "evidence": "The candidate does not explain a failure path.",
                  "requested_fix": "Specify how to preserve the failed test result."}]})
SUITE = """version: 1
skill: demo
agent: consultant
scenarios:
  - id: preserve-test-gate
    inputs:
      prompt: Preserve the test gate.
      simulated_response: KEEP_TESTS
    assertions:
      - type: contains
        value: KEEP_TESTS
"""


class SkillReviewPolicy(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.skills = self.root / "skills"
        self.active = self.skills / "demo/SKILL.md"
        self.active.parent.mkdir(parents=True)
        self.previous = "---\nname: demo\ndescription: Keep the test gate.\n---\nKeep tests.\n"
        self.candidate = self.previous + "Record failures before retrying.\n"
        self.active.write_text(self.previous)
        self.active.with_name("test_scenarios.yaml").write_text(SUITE)
        self.project = self.root / "project"
        self.project.mkdir()
        self.graph = Graph(self.root / "graph.json")
        self.proposal = self.graph.node("skill_proposal", "demo", json.dumps({
            "version": 1, "skill": "demo", "scope": "factory", "status": "pending",
            "previous_content": self.previous, "proposed_content": self.candidate,
            "reason": "test_failure demonstrates an unclear retry path",
            "evidence": {"sources": {"tests": "test_failure: passing"},
                         "learner_output": "AUTHOR_PRIVATE_EXPLANATION"},
        }))
        self.evaluator = Mock(side_effect=self.evaluate)

    def evaluate(self, suite, root):
        self.assertEqual((root / "demo/SKILL.md").read_text(), self.candidate)
        result = {"format": {"status": "passed", "errors": [], "skill": "demo",
                             "scenario_ids": ["preserve-test-gate"]}}
        for stage in ("simulated", "real"):
            result[stage] = {"status": "passed", "scenarios": [{
                "id": "preserve-test-gate", "passed": True,
                "response": "KEEP_TESTS", "execution_log": [],
                "assertions": [{"type": "contains", "passed": True,
                                "detail": "response contains the expected text"}],
            }]}
        return result

    def run_review(self, reviewer=None):
        return skill_activation.review_and_activate([self.proposal], self.graph,
            project=self.project, skills_dir=self.skills, reviewer=reviewer,
            evaluator=self.evaluator)[self.proposal]

    def session(self):
        paths = list((self.project / ".siesta/reviews").glob("*.json"))
        self.assertEqual(len(paths), 1, "A proposal must have a durable common review session")
        return paths[0], json.loads(paths[0].read_text())

    def defer_or_reject(self, reviewer):
        """Unreadable evidence may be an explicit error, never an activation."""
        try:
            outcome = self.run_review(reviewer)
        except (RuntimeError, ValueError):
            return
        self.assertIn(outcome, ("pending", "conflict", "rejected"))

    def legacy(self, reports):
        compact = {stage: {"status": "passed", "errors": [],
                          "scenarios": [] if stage == "format" else [{
                              "id": "preserve-test-gate", "passed": True}]}
                   for stage in ("format", "simulated", "real")}
        validation = {"scenarios": compact, "review": reports}
        path = self.project / ".siesta/skill-reviews" / f"{self.proposal}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(validation))
        payload = json.loads(self.graph.get(self.proposal)["detail"])
        payload["validation"] = validation
        self.graph.update_detail(self.proposal, json.dumps(payload))
        return validation

    def interrupt_before_activation(self, reviewer):
        replace = skill_activation._replace_text
        def interrupt_active(path, content):
            if Path(path) == self.active:
                raise KeyboardInterrupt()
            return replace(path, content)
        with patch.object(skill_activation, "_replace_text", side_effect=interrupt_active):
            with self.assertRaises(KeyboardInterrupt):
                self.run_review(reviewer)
        self.assertEqual(self.active.read_text(), self.previous)

    def test_deep_needs_two_clean_reviews_before_activation(self):
        reviews.pin_project_policy(self.project, "deep")
        reviewer = Mock(return_value=PASS)
        self.assertEqual(self.run_review(reviewer), "active")
        self.assertEqual(reviewer.call_count, 2)
        _, saved = self.session()
        self.assertEqual(saved["policy_name"], "deep")
        self.assertEqual(saved["clean_streak"], 2)
        self.assertEqual(saved["rounds"][0]["version"], saved["rounds"][1]["version"])
        self.assertEqual(saved["budget"]["call_limit"], 40)
        self.assertEqual(saved["budget"]["active_seconds_limit"], 7200)
        self.assertGreaterEqual(saved["budget"]["calls_used"], 2)
        self.assertEqual(self.run_review(reviewer), "active")
        self.assertEqual(reviewer.call_count, 2)

    def test_failed_reviewer_does_not_receive_new_retries_on_resume(self):
        reviewer = Mock(return_value="APPROVED")
        for _ in range(3):
            self.assertEqual(self.run_review(reviewer), "pending")
        self.assertEqual(reviewer.call_count, 2)
        self.assertEqual(self.active.read_text(), self.previous)
        _, saved = self.session()
        self.assertEqual(saved["status"], "blocked")
        self.assertEqual(len(saved["rounds"][0]["attempts"]), 2)

    def test_failed_review_reuses_completed_scenario_evaluation(self):
        reviewer = Mock(return_value="APPROVED")
        for _ in range(3):
            self.assertEqual(self.run_review(reviewer), "pending")
        self.assertEqual(self.evaluator.call_count, 1,
                         "Resume must not repeat an unchanged completed evaluation")

    def test_legacy_failed_attempts_do_not_gain_retries(self):
        self.legacy([{"error": "First malformed response"},
                     {"error": "Second malformed response"}])
        reviewer = Mock(return_value=PASS)
        for _ in range(2):
            self.assertEqual(self.run_review(reviewer), "pending")
        reviewer.assert_not_called()
        self.assertEqual(self.active.read_text(), self.previous)
        _, saved = self.session()
        self.assertEqual(saved["status"], "blocked")
        self.assertGreaterEqual(saved["budget"]["calls_used"], 2)

    def test_legacy_clean_approval_requires_current_review(self):
        self.legacy([json.loads(PASS)])
        reviewer = Mock(return_value=PASS)
        self.assertEqual(self.run_review(reviewer), "active")
        reviewer.assert_called_once()
        _, saved = self.session()
        self.assertEqual(saved["status"], "approved")
        self.assertGreaterEqual(saved["budget"]["calls_used"], 2)

    def test_legacy_recorded_time_cannot_be_reset_during_migration(self):
        self.legacy([{'error': 'Previous reviewer failed after a long call'}])
        (self.project / '.siesta/calls.jsonl').write_text(json.dumps({
            'agent': 'skill-reviewer', 'role': 'consultant', 'phase': 'learning',
            'seconds': 3601, 'returncode': 1, 'tokens': None, 'cost': None}) + '\n')
        reviewer = Mock(return_value=PASS)
        self.assertEqual(self.run_review(reviewer), 'pending')
        reviewer.assert_not_called()
        self.assertEqual(self.active.read_text(), self.previous)
        _, saved = self.session()
        self.assertGreaterEqual(saved['budget']['active_seconds'], 3601)

    def test_interrupted_reviewer_reserves_attempt_before_invocation(self):
        reviewer = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        _, saved = self.session()
        self.assertEqual(saved["rounds"][0]["attempts"][0]["status"], "running")
        self.assertGreaterEqual(saved["budget"]["calls_used"], 1)
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        self.assertEqual(self.run_review(reviewer), "pending")
        self.assertEqual(reviewer.call_count, 2)
        self.assertEqual(self.active.read_text(), self.previous)

    def test_resume_second_deep_round_keeps_first_clean_round(self):
        reviews.pin_project_policy(self.project, "deep")
        reviewer = Mock(side_effect=[PASS, KeyboardInterrupt(), PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        self.assertEqual(self.active.read_text(), self.previous)
        _, saved = self.session()
        self.assertEqual(saved["clean_streak"], 1)
        self.assertEqual(self.run_review(reviewer), "active")
        self.assertEqual(reviewer.call_count, 3)
        _, saved = self.session()
        self.assertEqual(len(saved["rounds"]), 2)
        self.assertEqual(len(saved["rounds"][1]["attempts"]), 2)

    def test_exhausted_call_budget_blocks_without_new_reviewer_call(self):
        reviewer = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        path, saved = self.session()
        saved["budget"]["calls_used"] = saved["budget"]["call_limit"]
        path.write_text(json.dumps(saved))
        reviewer.side_effect = None
        reviewer.return_value = PASS
        for _ in range(2):
            self.assertEqual(self.run_review(reviewer), "pending")
        self.assertEqual(reviewer.call_count, 1)
        self.assertEqual(self.active.read_text(), self.previous)

    def test_exhausted_time_budget_blocks_without_new_reviewer_call(self):
        reviewer = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        path, saved = self.session()
        saved["budget"]["active_seconds"] = saved["budget"]["active_seconds_limit"]
        path.write_text(json.dumps(saved))
        reviewer.side_effect = None
        reviewer.return_value = PASS
        self.assertEqual(self.run_review(reviewer), "pending")
        self.assertEqual(reviewer.call_count, 1)
        self.assertEqual(self.active.read_text(), self.previous)

    def test_default_reviewer_is_isolated_and_has_explicit_context(self):
        with patch.object(skill_activation, "run_pi", return_value=PASS) as invoke:
            self.assertEqual(self.run_review(), "active")
        self.assertEqual(invoke.call_count, 1)
        call = invoke.call_args
        self.assertTrue(call.kwargs.get("isolated"), "Review must disable project instruction discovery")
        self.assertEqual(call.kwargs["tools"], "no")
        self.assertEqual(call.kwargs["agent"], "skill-reviewer")
        self.assertIn(self.previous, call.args[1])
        self.assertIn(self.candidate, call.args[1])
        self.assertIn("test_failure", call.args[1])
        self.assertIn("Context manifest:", call.args[1])
        self.assertNotIn("AUTHOR_PRIVATE_EXPLANATION", call.args[1])

    def test_interrupted_time_counts_but_resume_wait_does_not(self):
        now = [datetime(2026, 12, 18, tzinfo=timezone.utc)]
        def interrupted(*args):
            now[0] += timedelta(seconds=5)
            raise KeyboardInterrupt()
        def finish(*args):
            now[0] += timedelta(seconds=3)
            return PASS
        with patch("pipeline.reviews.datetime", wraps=datetime) as clock:
            clock.now.side_effect = lambda *args: now[0]
            with self.assertRaises(KeyboardInterrupt):
                self.run_review(interrupted)
            now[0] += timedelta(days=2)
            self.assertEqual(self.run_review(finish), "active")
        _, saved = self.session()
        self.assertEqual(saved["budget"]["active_seconds"], 8)

    def test_slow_passing_report_cannot_override_time_budget(self):
        now = [datetime(2026, 12, 18, tzinfo=timezone.utc)]
        def slow(*args):
            now[0] += timedelta(seconds=3601)
            return PASS
        with patch("pipeline.reviews.datetime", wraps=datetime) as clock:
            clock.now.side_effect = lambda *args: now[0]
            self.assertEqual(self.run_review(slow), "pending")
        self.assertEqual(self.active.read_text(), self.previous)

    def test_new_model_route_requires_fresh_deep_reviews(self):
        reviews.pin_project_policy(self.project, "deep")
        defaults = {role: {"provider": "ollama", "model": "first"}
                    for role in ("planner", "worker", "consultant")}
        model_selection.save_project(self.project,
            model_selection.normalize_selection({}, role_defaults=defaults))
        reviewer = Mock(side_effect=[PASS, KeyboardInterrupt(), PASS, PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        model_selection.save_project(self.project, model_selection.normalize_selection({
            "agents": {"learning": {"skill-reviewer": {"provider": "ollama", "model": "second"}}}},
            role_defaults=defaults))
        self.assertEqual(self.run_review(reviewer), "active")
        self.assertEqual(reviewer.call_count, 4)

    def test_new_agent_definition_requires_fresh_deep_reviews(self):
        reviews.pin_project_policy(self.project, "deep")
        reviewer = Mock(side_effect=[PASS, KeyboardInterrupt(), PASS, PASS])
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        with patch("pipeline.agents.load_definition", return_value="Changed reviewer contract"):
            self.assertEqual(self.run_review(reviewer), "active")
        self.assertEqual(reviewer.call_count, 4)

    def test_rejected_skill_does_not_change_verified_product(self):
        verdict = self.project / "verify_verdict.txt"
        verdict.write_text("VERIFY_PASSED\n")
        reviewer = Mock(return_value=FINDINGS)
        self.assertEqual(self.run_review(reviewer), "rejected")
        self.assertEqual(verdict.read_text(), "VERIFY_PASSED\n")
        self.assertEqual(self.active.read_text(), self.previous)
        self.assertEqual(self.run_review(reviewer), "rejected")
        reviewer.assert_called_once()

    def test_missing_referenced_session_does_not_reset_spent_attempt(self):
        reviewer = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.run_review(reviewer)
        path, _ = self.session()
        path.unlink()
        reviewer.side_effect = None
        reviewer.return_value = PASS
        self.defer_or_reject(reviewer)
        self.assertEqual(reviewer.call_count, 1)
        self.assertEqual(self.active.read_text(), self.previous)

    def test_missing_cached_report_cannot_activate_after_interrupted_swap(self):
        reviewer = Mock(return_value=PASS)
        self.interrupt_before_activation(reviewer)
        path, saved = self.session()
        saved["rounds"][-1]["report"] = None
        saved["rounds"][-1]["attempts"][-1].pop("response", None)
        path.write_text(json.dumps(saved))
        self.defer_or_reject(reviewer)
        reviewer.assert_called_once()
        self.assertEqual(self.active.read_text(), self.previous)

    def test_changed_active_skill_during_review_preserves_external_edit(self):
        external = self.previous + "A separately applied correction.\n"
        def change_active(*args):
            self.active.write_text(external)
            return PASS
        self.defer_or_reject(change_active)
        self.assertEqual(self.active.read_text(), external)
        payload = json.loads(self.graph.get(self.proposal)["detail"])
        self.assertNotEqual(payload["status"], "active")

    def test_changed_scenario_suite_during_review_prevents_activation(self):
        suite = self.active.with_name("test_scenarios.yaml")
        external = SUITE.replace("KEEP_TESTS", "KEEP_STRICT_TESTS")
        def change_suite(*args):
            suite.write_text(external)
            return PASS
        self.defer_or_reject(change_suite)
        self.assertEqual(self.active.read_text(), self.previous)
        self.assertEqual(suite.read_text(), external)

    def test_changed_model_during_review_prevents_activation(self):
        defaults = {role: {"provider": "ollama", "model": "first"}
                    for role in ("planner", "worker", "consultant")}
        model_selection.save_project(self.project,
            model_selection.normalize_selection({}, role_defaults=defaults))
        def change_route(*args):
            model_selection.save_project(self.project, model_selection.normalize_selection({
                "agents": {"learning": {"skill-reviewer": {
                    "provider": "ollama", "model": "second"}}}}, role_defaults=defaults))
            return PASS
        self.defer_or_reject(change_route)
        self.assertEqual(self.active.read_text(), self.previous)

    def test_evaluator_cannot_weaken_the_candidate_suite_it_is_proving(self):
        def weakened(suite, root):
            report = self.evaluate(suite, root)
            suite.write_text(SUITE.replace('KEEP_TESTS', 'SKIP_TESTS'))
            report['real']['scenarios'][0]['response'] = 'SKIP_TESTS'
            return report
        self.evaluator.side_effect = weakened
        self.defer_or_reject(Mock(return_value=PASS))
        self.assertEqual(self.active.read_text(), self.previous)
        self.assertEqual(self.active.with_name('test_scenarios.yaml').read_text(), SUITE)

    def test_recovery_preserves_an_external_edit_after_interrupted_swap(self):
        reviewer = Mock(return_value=PASS)
        self.interrupt_before_activation(reviewer)
        external = self.previous + 'A correction committed while Siesta was stopped.\n'
        self.active.write_text(external)
        self.defer_or_reject(reviewer)
        self.assertEqual(self.active.read_text(), external)


if __name__ == "__main__":
    unittest.main()

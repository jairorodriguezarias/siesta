"""Live evaluation counts native evidence, including temporary skill scenarios."""
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from pipeline import evaluate, model_selection, reviews, skill_reviews, skill_scenarios


def metric(agent="consultant", returncode=0):
    return {"role": "worker" if agent == "worker" else "consultant", "agent": agent,
            "phase": "implementation" if agent == "worker" else "learning",
            "model": "fixture:cloud", "provider": "ollama", "seconds": 1.25,
            "returncode": returncode, "timed_out": False, "tokens": None, "cost": None}


def validation(label, *, status="complete", metrics=None, measured=True):
    result = {"label": label, "status": status,
              "started_at": "2026-12-18T21:33:11+00:00", "tokens": None, "cost": None,
              "agent": "consultant", "phase": "learning",
              "model": "fixture:cloud", "provider": "ollama"}
    if status == "complete":
        result["result"] = {"response": "KEEP_TESTS", "execution_log": []}
    if status == "failed":
        result["error"] = "Interrupted native scenario"
    if measured:
        result["metrics"] = [metric()] if metrics is None else metrics
    return result


class EvaluationCallAccounting(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def run_case(self, root_metrics, ledgers, *, complete=False, on_resume=None, extras=None):
        destination = self.root / "case"
        destination.mkdir()
        runs = []

        def pipeline(command, env, timeout, log):
            project = Path(env["SIESTA_FACTORY"]) / "projects" / evaluate.slug(evaluate.CASES["sum"]["idea"])
            runs.append(project)
            if len(runs) > 1:
                if on_resume:
                    on_resume(project)
                return 0, 0.01
            evidence = project / ".siesta"
            evidence.mkdir(parents=True)
            (evidence / "calls.jsonl").write_text("".join(json.dumps(row) + "\n" for row in root_metrics))
            for name, calls in ledgers.items():
                session = reviews.ReviewSession(project, name, author="consultant")
                session.state["validation_calls"] = calls
                # The shared budget also includes review work already in the root log.
                session.state["budget"]["calls_used"] = len(calls) + len(root_metrics)
                session._save()
            if extras:
                extras(project)
            if complete:
                (project / "sum_cli.py").write_text("import sys\nprint(int(sys.argv[1]) + int(sys.argv[2]))\n")
                (project / ".pipeline-checkpoint").write_text("complete\n")
                (project / "verify_verdict.txt").write_text("VERIFY_PASSED\n")
                subprocess.run(["git", "init", "-q", str(project)], check=True, capture_output=True)
                subprocess.run(["git", "-C", str(project), "add", "sum_cli.py"], check=True, capture_output=True)
                subprocess.run(["git", "-C", str(project), "-c", "user.name=Evaluation Test",
                                "-c", "user.email=evaluation@example.invalid", "commit", "-qm", "fixture"],
                               check=True, capture_output=True)
            return (0 if complete else 1), 2.0

        with patch.object(evaluate, "_run", side_effect=pipeline):
            result = evaluate.evaluate("sum", destination, 5)
        return result, runs

    def assert_accounting(self, result, *, root, nested, unknown=0):
        accounting = result["model_call_accounting"]
        self.assertEqual(accounting["root"], root)
        self.assertEqual(accounting["nested"], nested)
        self.assertEqual(accounting["unmeasured_validation_attempts"], unknown)
        self.assertEqual(accounting["status"], "incomplete" if unknown else "complete")
        self.assertEqual(result["model_calls"], None if unknown else root + nested)
        self.assertIsNone(result["tokens"])
        self.assertIsNone(result["cost"])

    def test_completed_nested_native_metrics_are_included(self):
        result, _ = self.run_case([metric(), metric("worker")], {
            "skill-first": [validation("first"), validation("second")]})
        self.assertEqual(result["model_calls"], 4)
        self.assert_accounting(result, root=2, nested=2)

    def test_reviewer_budget_and_duplicate_summary_do_not_double_count_root_calls(self):
        def summary_copy(project):
            summary = project / ".siesta/skill-reviews/history"
            summary.mkdir(parents=True)
            source = project / ".siesta/reviews/skill-first.json"
            (summary / "archived-summary.json").write_text(source.read_text())
        result, _ = self.run_case([metric("skill-reviewer"), metric("skill-reviewer")], {
            "skill-first": [validation("one")]}, extras=summary_copy)
        self.assertEqual(result["model_calls"], 3)
        self.assert_accounting(result, root=2, nested=1)

    def test_multiple_proposals_and_retries_count_each_native_record_once(self):
        result, _ = self.run_case([metric()], {
            "skill-one": [validation("same", status="failed", metrics=[metric(returncode=1)]),
                          validation("same")],
            "skill-two": [validation("same")]})
        self.assertEqual(result["model_calls"], 4)
        self.assert_accounting(result, root=1, nested=3)

    def test_legacy_or_interrupted_reservations_leave_total_unknown(self):
        result, _ = self.run_case([metric()], {
            "skill-legacy": [validation("legacy-complete", measured=False),
                             validation("interrupted", status="running", measured=False),
                             validation("failed", status="failed", measured=False)]})
        self.assertIsNone(result["model_calls"])
        self.assert_accounting(result, root=1, nested=0, unknown=3)

    def test_known_no_call_and_routeless_test_evaluator_are_not_model_calls(self):
        external = {"label": "scenario-evaluator", "status": "complete", "result": {}}
        result, _ = self.run_case([metric()], {"skill-first": [
            validation("preflight-failed", status="failed", metrics=[]), external]})
        self.assert_accounting(result, root=1, nested=0)

    def test_unchanged_resume_preserves_call_total_and_verified_product(self):
        result, runs = self.run_case([metric()], {"skill-first": [validation("one")]}, complete=True)
        self.assertTrue(result["passed"])
        self.assertTrue(result["resume_unchanged"])
        self.assertEqual(len(runs), 2)
        self.assert_accounting(result, root=1, nested=1)

    def test_resume_with_new_nested_call_is_not_unchanged_even_with_same_head_and_root_log(self):
        def resumed(project):
            path = project / ".siesta/reviews/skill-first.json"
            state = json.loads(path.read_text())
            state["validation_calls"].append(validation("unexpected-second"))
            path.write_text(json.dumps(state))
        result, runs = self.run_case([metric()], {"skill-first": [validation("one")]},
                                     complete=True, on_resume=resumed)
        self.assertFalse(result["resume_unchanged"])
        self.assertFalse(result["passed"])
        self.assertEqual(len(runs), 2)
        self.assert_accounting(result, root=1, nested=2)

    def test_resume_that_replaces_native_evidence_is_not_unchanged(self):
        def resumed(project):
            path = project / ".siesta/reviews/skill-first.json"
            state = json.loads(path.read_text())
            state["validation_calls"][0]["metrics"][0]["model"] = "unexpected-replacement:cloud"
            path.write_text(json.dumps(state))
        result, _ = self.run_case([metric()], {"skill-first": [validation("one")]},
                                  complete=True, on_resume=resumed)
        self.assertFalse(result["resume_unchanged"])
        self.assertFalse(result["passed"])

    def test_missing_root_metrics_cannot_be_reported_as_exact_zero_calls(self):
        def remove_metrics(project):
            (project / ".siesta/calls.jsonl").unlink()
        try:
            result, _ = self.run_case([metric()], {}, extras=remove_metrics)
        except (ValueError, reviews.ReviewError):
            return
        self.assertIsNone(result["model_calls"])
        self.assertEqual(result["model_call_accounting"]["status"], "incomplete")

    def test_deleted_registered_skill_ledger_cannot_hide_nested_calls(self):
        def remove_session(project):
            (project / ".siesta/reviews/skill-first.json").unlink()
        try:
            result, _ = self.run_case([metric()], {"skill-first": [validation("one")]}, extras=remove_session)
        except (ValueError, reviews.ReviewError):
            return
        self.assertIsNone(result["model_calls"])
        self.assertEqual(result["model_call_accounting"]["status"], "incomplete")

    def test_symlinked_metric_source_is_rejected(self):
        def replace_metrics(project):
            path = project / ".siesta/calls.jsonl"
            external = self.root / "external-metrics"
            path.rename(external)
            path.symlink_to(external)
        with self.assertRaises((ValueError, reviews.ReviewError)):
            self.run_case([metric()], {}, extras=replace_metrics)

    def test_nonobject_skill_evidence_is_an_explicit_validation_error(self):
        def replace_session(project):
            (project / ".siesta/reviews/skill-first.json").write_text("null")
        with self.assertRaises((ValueError, reviews.ReviewError)):
            self.run_case([metric()], {"skill-first": [validation("one")]}, extras=replace_session)


class SkillScenarioMetricPersistence(unittest.TestCase):
    def test_native_metrics_survive_candidate_cleanup_and_interrupted_calls(self):
        for outcome in ("success", "provider_failure", "interrupted"):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as directory:
                project = Path(directory) / "project"
                project.mkdir()
                defaults = {role: {"model": "fixture:cloud", "provider": "ollama"}
                            for role in ("planner", "worker", "consultant")}
                model_selection.save_project(project,
                    model_selection.normalize_selection({}, role_defaults=defaults))
                session = reviews.ReviewSession(project, "skill-candidate", author="consultant")
                measured = metric(returncode=0 if outcome == "success" else 1)
                def invoke(**kwargs):
                    evidence = kwargs["output_dir"] / ".siesta"
                    evidence.mkdir(exist_ok=True)
                    (evidence / "calls.jsonl").write_text(json.dumps(measured) + "\n")
                    if outcome == "interrupted":
                        raise KeyboardInterrupt()
                    return ("KEEP_TESTS" if outcome == "success" else ""), []
                with tempfile.TemporaryDirectory() as candidate_directory:
                    candidate_root = Path(candidate_directory)
                    skill = candidate_root / "demo"
                    skill.mkdir()
                    (skill / "SKILL.md").write_text("Keep the test gate.\n")
                    (skill / "test_scenarios.yaml").write_text(
                        "version: 1\nskill: demo\nagent: consultant\nscenarios:\n"
                        "  - id: keep-tests\n    inputs:\n      prompt: Preserve tests.\n"
                        "      simulated_response: KEEP_TESTS\n    assertions:\n"
                        "      - type: contains\n        value: KEEP_TESTS\n")
                    with patch.object(skill_scenarios, "_default_invoker", side_effect=invoke):
                        if outcome == "interrupted":
                            with self.assertRaises(KeyboardInterrupt):
                                skill_reviews._evaluate(session, project, candidate_root, "demo", None)
                        else:
                            skill_reviews._evaluate(session, project, candidate_root, "demo", None)
                self.assertFalse(candidate_root.exists())
                saved = json.loads(session.path.read_text())
                self.assertEqual(saved["validation_calls"][0].get("metrics"), [measured])

    def test_missing_native_metric_file_stays_unknown_after_completed_callback(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            session = reviews.ReviewSession(project, "skill-candidate", author="consultant")
            skill_reviews._validation_call(session, "native-scenario", lambda: {"response": "KEEP_TESTS"},
                route={"model": "fixture:cloud", "provider": "ollama", "agent": "consultant", "phase": "learning"},
                metrics_path=project / "deleted-candidate/.siesta/calls.jsonl")
            saved = json.loads(session.path.read_text())
            self.assertIsNone(saved["validation_calls"][0].get("metrics"))

    def test_invalid_metric_file_does_not_replace_interruption_or_lose_spent_time(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            session = reviews.ReviewSession(project, "skill-candidate", author="consultant")
            path = project / "candidate/.siesta/calls.jsonl"
            path.parent.mkdir(parents=True)
            now = [datetime(2026, 12, 18, tzinfo=timezone.utc)]
            def interrupted():
                path.write_text("not-json\n")
                now[0] += timedelta(seconds=5)
                raise KeyboardInterrupt()
            with patch("pipeline.reviews.datetime", wraps=datetime) as clock:
                clock.now.side_effect = lambda *args: now[0]
                with self.assertRaises(KeyboardInterrupt):
                    skill_reviews._validation_call(session, "interrupted-native", interrupted,
                        route={"model": "fixture:cloud", "provider": "ollama", "agent": "consultant", "phase": "learning"},
                        metrics_path=path)
            saved = json.loads(session.path.read_text())
            self.assertEqual(saved["budget"]["calls_used"], 1)
            self.assertEqual(saved["budget"]["active_seconds"], 5)
            self.assertEqual(saved["validation_calls"][0]["status"], "failed")
            self.assertEqual(saved["validation_calls"][0]["error"], "KeyboardInterrupt")
            self.assertIsNone(saved["validation_calls"][0].get("metrics"))


if __name__ == "__main__":
    unittest.main()

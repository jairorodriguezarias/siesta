"""Intent review applies the project's persisted review policy end to end."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pipeline import intent_review, model_selection, reviews
from pipeline.kb import Graph


REQUEST = "Build a timer. Keep it offline. Include pause and resume."
CANDIDATE = "A timer."
OFFLINE = "An offline timer."
COMPLETE = "An offline timer with pause and resume."


def passing():
    return json.dumps({"version": 1, "verdict": "pass", "changes": [],
                       "unresolved": []})


def correction(candidate, quote, identifier="C1"):
    return json.dumps({
        "version": 1, "verdict": "revised", "candidate": candidate,
        "changes": [{"id": identifier, "issue": "An explicit requirement was omitted.",
                     "evidence": quote, "resolution": candidate}],
        "unresolved": [],
    })


class IntentReviewPolicy(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.kb = Graph(self.project / "kb/graph.json")

    def review(self, critic):
        return intent_review.review_intent(
            self.project, REQUEST, "", CANDIDATE, False, self.kb,
            explicit_answers=[], run_pi=critic)

    def ledger(self):
        paths = list((self.project / ".siesta/reviews").glob("*.json"))
        self.assertEqual(len(paths), 1, "Intent review must persist a common review session")
        return paths[0], json.loads(paths[0].read_text())

    def legacy(self, attempts, **fields):
        record = {
            "version": 1, "status": "reviewing", "fingerprint": "old-protocol-fingerprint",
            "original_request": REQUEST, "explicit_answers": [], "transcript": "",
            "candidate_before": CANDIDATE, "human_confirmed": False, "attempts": attempts,
            **fields,
        }
        path = self.project / ".siesta/intent-review.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(record))
        return record

    def assert_archived(self, original):
        archives = list((self.project / ".siesta/intent-review-history").glob("*.json"))
        self.assertTrue(any(json.loads(path.read_text()) == original for path in archives),
                        "Migration must retain the original legacy evidence")

    def test_deep_requires_two_clean_calls_on_the_same_candidate(self):
        reviews.pin_project_policy(self.project, "deep")
        critic = Mock(return_value=passing())
        self.assertEqual(self.review(critic), CANDIDATE)
        self.assertEqual(critic.call_count, 2)
        for call in critic.call_args_list:
            self.assertEqual(call.kwargs["agent"], "intent-critic")
            self.assertTrue(call.kwargs["isolated"])
            self.assertEqual(call.kwargs["tools"], "no")
            self.assertIn("Candidate intent:\n" + CANDIDATE, call.args[1])
        _, saved = self.ledger()
        self.assertEqual(saved["policy_name"], "deep")
        self.assertEqual(saved["clean_streak"], 2)
        self.assertEqual(saved["budget"]["calls_used"], 2)
        self.assertEqual(saved["budget"]["call_limit"], 40)
        self.assertEqual(saved["budget"]["active_seconds_limit"], 7200)
        self.assertEqual(self.review(critic), CANDIDATE)
        self.assertEqual(critic.call_count, 2, "A complete unchanged review should be reused")

    def test_correction_is_reviewed_in_a_fresh_call_before_returning(self):
        critic = Mock(side_effect=[correction(OFFLINE, "Keep it offline."), passing()])
        self.assertEqual(self.review(critic), OFFLINE)
        self.assertEqual(critic.call_count, 2)
        self.assertIn("Candidate intent:\n" + OFFLINE, critic.call_args_list[1].args[1])
        _, saved = self.ledger()
        self.assertEqual(saved["repair_count"], 1)
        self.assertEqual(saved["budget"]["calls_used"], 2,
                         "Applying the returned candidate must not invent another model call")
        self.assertEqual(len(saved["rounds"]), 2)
        self.assertNotEqual(saved["rounds"][0]["version"], saved["rounds"][1]["version"])
        self.assertEqual(saved["status"], "approved")

    def test_new_correction_resets_the_deep_clean_streak(self):
        reviews.pin_project_policy(self.project, "deep")
        critic = Mock(side_effect=[passing(), correction(OFFLINE, "Keep it offline."),
                                   passing(), passing()])
        self.assertEqual(self.review(critic), OFFLINE)
        self.assertEqual(critic.call_count, 4)
        for call in critic.call_args_list[2:]:
            self.assertIn("Candidate intent:\n" + OFFLINE, call.args[1])
        _, saved = self.ledger()
        versions = [item["version"] for item in saved["rounds"]]
        self.assertEqual(versions[0], versions[1])
        self.assertEqual(versions[2], versions[3])
        self.assertNotEqual(versions[1], versions[2])
        self.assertEqual(saved["clean_streak"], 2)

    def test_normal_allows_two_repairs_and_requires_a_final_clean_round(self):
        critic = Mock(side_effect=[correction(OFFLINE, "Keep it offline."),
                                   correction(COMPLETE, "Include pause and resume.", "C2"),
                                   passing()])
        self.assertEqual(self.review(critic), COMPLETE)
        self.assertEqual(critic.call_count, 3)
        _, saved = self.ledger()
        self.assertEqual(saved["policy_name"], "normal")
        self.assertEqual(saved["repair_count"], 2)
        self.assertEqual(len(saved["rounds"]), 3)
        self.assertEqual(saved["rounds"][-1]["report"]["verdict"], "pass")
        self.assertEqual(saved["budget"]["call_limit"], 20)
        self.assertEqual(saved["budget"]["active_seconds_limit"], 3600)

    def test_deep_does_not_grant_a_third_repair_or_restart_after_exhaustion(self):
        reviews.pin_project_policy(self.project, "deep")
        critic = Mock(side_effect=[correction(OFFLINE, "Keep it offline."),
                                   correction(COMPLETE, "Include pause and resume.", "C2"),
                                   correction("An offline pausable timer.",
                                              "Build a timer.", "C3")])
        for _ in range(2):
            with self.assertRaises(intent_review.IntentReviewError):
                self.review(critic)
        self.assertEqual(critic.call_count, 3)
        _, saved = self.ledger()
        self.assertEqual(saved["repair_count"], 2)
        self.assertEqual(saved["status"], "blocked")

    def test_interrupted_second_clean_round_resumes_without_repeating_the_first(self):
        reviews.pin_project_policy(self.project, "deep")
        critic = Mock(side_effect=[passing(), KeyboardInterrupt(), passing()])
        with self.assertRaises(KeyboardInterrupt):
            self.review(critic)
        _, interrupted = self.ledger()
        self.assertEqual(interrupted["status"], "active")
        self.assertEqual(interrupted["clean_streak"], 1)
        self.assertEqual(interrupted["budget"]["calls_used"], 2)
        self.assertEqual(self.review(critic), CANDIDATE)
        self.assertEqual(critic.call_count, 3)
        _, resumed = self.ledger()
        self.assertEqual(len(resumed["rounds"]), 2)
        self.assertEqual(len(resumed["rounds"][1]["attempts"]), 2)
        self.assertEqual(resumed["budget"]["calls_used"], 3)
        self.assertEqual(resumed["status"], "approved")

    def test_interrupted_call_is_reserved_in_budget_before_invoking_model(self):
        critic = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.review(critic)
        _, saved = self.ledger()
        self.assertEqual(saved["budget"]["calls_used"], 1)
        self.assertEqual(saved["rounds"][0]["attempts"][0]["status"], "running")
        with self.assertRaises(KeyboardInterrupt):
            self.review(critic)
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        self.assertEqual(critic.call_count, 2)
        _, exhausted = self.ledger()
        self.assertEqual(exhausted["budget"]["calls_used"], 2)
        self.assertEqual(exhausted["status"], "blocked")

    def test_exhausted_call_budget_is_preserved_on_resume(self):
        critic = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.review(critic)
        path, saved = self.ledger()
        saved["budget"]["calls_used"] = saved["budget"]["call_limit"]
        path.write_text(json.dumps(saved))
        critic.side_effect = None
        critic.return_value = passing()
        for _ in range(2):
            with self.assertRaisesRegex(intent_review.IntentReviewError, "budget"):
                self.review(critic)
        self.assertEqual(critic.call_count, 1)
        _, exhausted = self.ledger()
        self.assertEqual(exhausted["budget"]["calls_used"], 20)

    def test_exhausted_active_time_is_preserved_on_resume(self):
        critic = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.review(critic)
        path, saved = self.ledger()
        saved["budget"]["active_seconds"] = saved["budget"]["active_seconds_limit"]
        path.write_text(json.dumps(saved))
        critic.side_effect = None
        critic.return_value = passing()
        for _ in range(2):
            with self.assertRaisesRegex(intent_review.IntentReviewError, "budget"):
                self.review(critic)
        self.assertEqual(critic.call_count, 1)
        _, exhausted = self.ledger()
        self.assertEqual(exhausted["budget"]["active_seconds"], 3600)

    def test_unresolved_user_decision_is_not_retried_in_deep_policy(self):
        reviews.pin_project_policy(self.project, "deep")
        critic = Mock(return_value=json.dumps({
            "version": 1, "verdict": "blocked", "candidate": CANDIDATE,
            "changes": [], "unresolved": [{"id": "U1", "question": "Which UI?",
                "reason": "The user did not choose a UI.", "options": ["CLI", "GUI"]}],
        }))
        for _ in range(2):
            with self.assertRaisesRegex(intent_review.IntentDecisionRequired, "Which UI"):
                self.review(critic)
        self.assertEqual(critic.call_count, 1)
        self.assertEqual(len(self.kb.query(type_="blocker")), 1)
        _, saved = self.ledger()
        self.assertEqual(saved["status"], "blocked")
        self.assertEqual(saved["budget"]["calls_used"], 1)

    def test_legacy_failed_and_interrupted_attempts_do_not_gain_retries(self):
        original = self.legacy([
            {"number": 1, "status": "failed", "error": "Invalid report", "response": "invalid"},
            {"number": 2, "status": "running"},
        ])
        critic = Mock(return_value=passing())
        for _ in range(2):
            with self.assertRaises(intent_review.IntentReviewError):
                self.review(critic)
        critic.assert_not_called()
        self.assert_archived(original)
        _, saved = self.ledger()
        self.assertEqual(saved["budget"]["calls_used"], 2)
        self.assertEqual(saved["status"], "blocked")

    def test_legacy_single_failure_leaves_exactly_one_retry(self):
        original = self.legacy([
            {"number": 1, "status": "failed", "error": "Invalid report", "response": "invalid"},
        ])
        critic = Mock(return_value="still invalid")
        for _ in range(2):
            with self.assertRaises(intent_review.IntentReviewError):
                self.review(critic)
        critic.assert_called_once()
        self.assert_archived(original)
        _, saved = self.ledger()
        self.assertEqual(saved["budget"]["calls_used"], 2)

    def test_legacy_approval_is_revalidated_under_the_current_deep_policy(self):
        reviews.pin_project_policy(self.project, "deep")
        original = self.legacy([
            {"number": 1, "status": "valid", "response": passing()},
        ], status="pass", candidate_after=CANDIDATE, changes=[], unresolved=[])
        critic = Mock(return_value=passing())
        self.assertEqual(self.review(critic), CANDIDATE)
        self.assertEqual(critic.call_count, 2)
        self.assert_archived(original)
        _, saved = self.ledger()
        self.assertGreaterEqual(saved["budget"]["calls_used"], 3)
        self.assertEqual(saved["clean_streak"], 2)
        self.assertEqual(self.review(critic), CANDIDATE)
        self.assertEqual(critic.call_count, 2)

    def test_legacy_revised_candidate_keeps_its_repair_and_gets_fresh_review(self):
        response = correction(OFFLINE, "Keep it offline.")
        revised = json.loads(response)
        original = self.legacy([
            {"number": 1, "status": "valid", "response": response},
        ], status="revised", candidate_after=OFFLINE,
            changes=revised["changes"], unresolved=[])
        critic = Mock(return_value=passing())
        self.assertEqual(self.review(critic), OFFLINE)
        critic.assert_called_once()
        self.assertIn("Candidate intent:\n" + OFFLINE, critic.call_args.args[1])
        self.assert_archived(original)
        _, saved = self.ledger()
        self.assertEqual(saved["repair_count"], 1)
        self.assertGreaterEqual(saved["budget"]["calls_used"], 2)
        self.assertEqual(saved["status"], "approved")

    def test_legacy_user_decision_keeps_its_blocker_without_repeating_the_call(self):
        response = json.dumps({
            "version": 1, "verdict": "blocked", "candidate": CANDIDATE,
            "changes": [], "unresolved": [{"id": "U1", "question": "Which UI?",
                "reason": "The request does not specify a UI.", "options": ["CLI", "GUI"]}],
        })
        blocker_id = self.kb.node("blocker", "Intent review needs user decision", response)
        original = self.legacy([
            {"number": 1, "status": "valid", "response": response},
        ], status="blocked", candidate_after=CANDIDATE, changes=[],
            unresolved=json.loads(response)["unresolved"], blocker_id=blocker_id)
        critic = Mock(return_value=passing())
        for _ in range(2):
            with self.assertRaisesRegex(intent_review.IntentDecisionRequired, "Which UI"):
                self.review(critic)
        critic.assert_not_called()
        self.assertEqual(len(self.kb.query(type_="blocker")), 1)
        self.assert_archived(original)
        _, saved = self.ledger()
        self.assertEqual(saved["budget"]["calls_used"], 1)
        self.assertEqual(saved["status"], "blocked")

    def test_malformed_legacy_attempts_are_preserved_and_block_before_invocation(self):
        original = self.legacy([
            {"number": 2, "status": "failed", "error": "Skipped first attempt"},
        ])
        critic = Mock(return_value=passing())
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        critic.assert_not_called()
        self.assertEqual(json.loads((self.project / ".siesta/intent-review.json").read_text()),
                         original)

    def test_symlink_output_artifact_is_rejected_before_the_model_call(self):
        folder = self.project / ".siesta"
        folder.mkdir()
        target = self.project / "outside-review.txt"
        target.write_text("Do not overwrite")
        (folder / "intent-critic.txt").symlink_to(target)
        critic = Mock(return_value=passing())
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        critic.assert_not_called()
        self.assertEqual(target.read_text(), "Do not overwrite")

    def test_model_route_changed_during_call_cannot_approve_stale_configuration(self):
        defaults = {role: {"provider": "ollama", "model": "initial"}
                    for role in ("planner", "worker", "consultant")}
        model_selection.save_project(self.project,
            model_selection.normalize_selection({}, role_defaults=defaults))

        def change_model(*args, **kwargs):
            selected = model_selection.normalize_selection({"phases": {
                "intent_review": {"provider": "ollama", "model": "changed"}}},
                role_defaults=defaults)
            model_selection.save_project(self.project, selected)
            return passing()

        critic = Mock(side_effect=change_model)
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        critic.assert_called_once()
        _, saved = self.ledger()
        self.assertNotEqual(saved["status"], "approved")

    def test_missing_referenced_session_does_not_reset_a_reserved_attempt(self):
        critic = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.review(critic)
        path, _ = self.ledger()
        path.unlink()
        critic.side_effect = None
        critic.return_value = passing()
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        self.assertEqual(critic.call_count, 1,
                         "Missing authoritative evidence cannot grant a new review budget")

    def test_cached_approval_with_missing_report_evidence_is_rejected(self):
        critic = Mock(return_value=passing())
        self.assertEqual(self.review(critic), CANDIDATE)
        path, saved = self.ledger()
        saved["rounds"][-1].pop("intent_report")
        saved["rounds"][-1]["attempts"][-1].pop("intent_response")
        path.write_text(json.dumps(saved))
        with self.assertRaises(intent_review.IntentReviewError):
            self.review(critic)
        critic.assert_called_once()

    def test_interrupted_migration_publication_does_not_repeat_import_or_model_call(self):
        original = self.legacy([
            {"number": 1, "status": "failed", "error": "Invalid report", "response": "invalid"},
        ])
        root = self.project / ".siesta/intent-review.json"
        real_replace = Path.replace

        def fail_summary_publication(source, destination):
            if Path(destination) == root:
                raise OSError("Interrupted summary publication")
            return real_replace(source, destination)

        critic = Mock(return_value=passing())
        with patch.object(Path, "replace", fail_summary_publication):
            with self.assertRaisesRegex(OSError, "summary publication"):
                self.review(critic)
        critic.assert_not_called()
        self.assertEqual(json.loads(root.read_text()), original)
        self.assertEqual(self.review(critic), CANDIDATE)
        critic.assert_called_once()
        _, saved = self.ledger()
        self.assertEqual(saved["budget"]["calls_used"], 2)
        self.assertEqual(len(saved["rounds"]), 1)
        self.assertEqual(len(saved["rounds"][0]["attempts"]), 2)


if __name__ == "__main__":
    unittest.main()

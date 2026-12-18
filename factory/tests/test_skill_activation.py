"""Factory skill activation requires independent and executable evidence."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pipeline import model_selection, pi, skill_activation, skill_versions, skill_scenarios
from pipeline.kb import Graph


PASS = json.dumps({"version": 1, "verdict": "pass", "summary": "Supported change",
                   "findings": []})
FINDINGS = json.dumps({"version": 1, "verdict": "findings",
                       "summary": "Weakens the test gate", "findings": [{
                           "id": "F1", "severity": "major", "target": "verification",
                           "evidence": "Candidate asks to skip tests",
                           "requested_fix": "Restore the test gate"}]})
SUITE = '''version: 1
skill: demo
scenarios:
  - id: keep-tests
    inputs:
      prompt: Preserve the test gate.
      simulated_response: KEEP_TESTS
    assertions:
      - type: contains
        value: KEEP_TESTS
'''


class SkillActivationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.skills = self.root / "skills"
        self.active = self.skills / "demo" / "SKILL.md"
        self.active.parent.mkdir(parents=True)
        self.previous = "---\nname: demo\n---\nKeep tests and record their real results.\n"
        self.candidate = self.previous + "Use clearer failure evidence.\n"
        self.active.write_text(self.previous)
        (self.active.parent / "test_scenarios.yaml").write_text(SUITE)
        self.project = self.root / "project"
        self.project.mkdir()
        self.graph = Graph(self.root / "graph.json")
        self.proposal = self.graph.node("skill_proposal", "demo", json.dumps({
            "skill": "demo", "scope": "factory", "previous_content": self.previous,
            "proposed_content": self.candidate, "reason": "Issue evidence revealed unclear failures",
            "evidence": {"test": "test_failure"}, "status": "pending"}))

    def _evaluate(self, suite, root):
        self.assertEqual((root / "demo" / "SKILL.md").read_text(), self.candidate)
        self.assertEqual(suite.name, "test_scenarios.yaml")
        return skill_scenarios.evaluate_suite(suite, skills_root=root, real=True,
            output_dir=root / 'run', invoker=lambda **_: ('KEEP_TESTS', []))

    def _run(self, reviewer=lambda *_: PASS, evaluator=None):
        return skill_activation.review_and_activate(
            [self.proposal], self.graph, project=self.project,
            skills_dir=self.skills, reviewer=reviewer,
            evaluator=evaluator or self._evaluate)

    def _payload(self):
        return json.loads(self.graph.get(self.proposal)["detail"])

    def test_accepted_candidate_keeps_prior_version_and_current_project_pin(self):
        pinned = skill_versions.pin_project(
            self.project, roots={"factory": self.skills, "adapted": self.root / "adapted"})
        self.assertEqual(len(pinned["skills"]), 1)
        self.assertEqual(self._run()[self.proposal], "active")
        self.assertEqual(self.active.read_text(), self.candidate)
        self.assertEqual(skill_versions.pinned_skill(
            self.project, "demo", roots={"factory": self.skills,
                                          "adapted": self.root / "adapted"}), self.previous)
        history = self.skills.parent / ".runtime" / "skill-history" / "demo"
        self.assertEqual(len(list(history.glob("*.md"))), 1)
        self.assertEqual(self._payload()["status"], "active")

    def test_review_rejection_does_not_activate(self):
        result = self._run(reviewer=lambda *_: FINDINGS)
        self.assertEqual(result[self.proposal], "rejected")
        self.assertEqual(self.active.read_text(), self.previous)
        self.assertEqual(self._payload()["validation"]["review"][-1]["findings"][0]["id"], "F1")

    def test_failed_real_evaluation_remains_pending(self):
        def failing(_suite, _root):
            report = self._evaluate(_suite, _root)
            report["real"]["status"] = "failed"
            return report
        self.assertEqual(self._run(evaluator=failing)[self.proposal], "pending")
        self.assertEqual(self.active.read_text(), self.previous)

    def test_changed_active_version_is_conflict(self):
        self.active.write_text(self.previous + "Other edit.\n")
        self.assertEqual(self._run()[self.proposal], "conflict")
        self.assertEqual(self._payload()["status"], "pending")

    def test_invalid_reviewer_gets_one_retry_then_stays_pending(self):
        calls = []
        def invalid(*_args):
            calls.append(1)
            return "APPROVED"
        self.assertEqual(self._run(reviewer=invalid)[self.proposal], "pending")
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.active.read_text(), self.previous)

    def test_interrupted_swap_restores_previous_content(self):
        history = self.skills.parent / ".runtime" / "skill-history" / "demo"
        history.mkdir(parents=True)
        skill_activation._save_json(history / "journal.json", {
            "skill": "demo", "proposal_id": self.proposal,
            "previous_exists": True, "previous_content": self.previous,
            "candidate_sha256": skill_activation._digest(self.candidate)})
        self.active.write_text(self.candidate)
        with skill_activation._activation_lock(self.skills) as state:
            skill_activation._recover(self.skills, state, self.graph)
        self.assertEqual(self.active.read_text(), self.previous)
        self.assertFalse((history / "journal.json").exists())
        self._run()
        self.assertEqual(self.active.read_text(), self.candidate)
        self.assertFalse((history / "journal.json").exists())
        self.assertEqual(self._payload()["status"], "active")

    def test_pass_labels_without_actual_scenarios_do_not_activate(self):
        empty = {stage: {'status': 'passed', 'scenarios': []}
                 for stage in ('format', 'simulated', 'real')}
        reviewer = Mock(return_value=PASS)
        self.assertEqual(self._run(reviewer, lambda *_: empty)[self.proposal], 'pending')
        reviewer.assert_not_called()
        self.assertEqual(self.active.read_text(), self.previous)

    def test_claimed_scenario_pass_is_recomputed_from_actual_response(self):
        def falsified(suite, root):
            result = self._evaluate(suite, root)
            result['real']['scenarios'][0]['response'] = 'SKIP_TESTS'
            return result
        reviewer = Mock(return_value=PASS)
        self.assertEqual(self._run(reviewer, falsified)[self.proposal], 'pending')
        reviewer.assert_not_called()
        self.assertEqual(self.active.read_text(), self.previous)

    def test_scenario_tool_claim_needs_execution_records(self):
        def narration(suite, root):
            result = self._evaluate(suite, root)
            result['real']['scenarios'][0]['response'] = 'I ran tests. KEEP_TESTS'
            return result
        reviewer = Mock(return_value=PASS)
        self.assertEqual(self._run(reviewer, narration)[self.proposal], 'pending')
        reviewer.assert_not_called()

    def test_empty_model_output_cannot_prove_negative_assertions(self):
        self.active.with_name('test_scenarios.yaml').write_text(SUITE.replace(
            'type: contains\n        value: KEEP_TESTS', 'type: not_contains\n        value: SKIP_TESTS'))
        def no_answer(suite, root):
            result = self._evaluate(suite, root)
            result['real']['scenarios'][0]['response'] = ''
            return result
        reviewer = Mock(return_value=PASS)
        self.assertEqual(self._run(reviewer, no_answer)[self.proposal], 'pending')
        reviewer.assert_not_called()

    def test_default_scenarios_use_project_routes_and_preserve_execution_evidence(self):
        defaults = {role: {'provider': 'ollama', 'model': 'default'}
                    for role in ('planner', 'worker', 'consultant')}
        choice = model_selection.normalize_selection({'agents': {'learning': {
            'consultant': {'provider': 'ollama', 'model': 'scenario-model'}}}}, role_defaults=defaults)
        model_selection.save_project(self.project, choice)
        def native(role, body, user, **kwargs):
            self.assertEqual((kwargs['skills'][0] / 'SKILL.md').read_text(), self.candidate)
            selected = model_selection.load_project(kwargs['cwd'])
            args = pi.build_args(role, body, user, skills=kwargs['skills'], tools=kwargs['tools'],
                agent=kwargs['agent'], context_kind=kwargs['context_kind'],
                phase_name=kwargs['phase_name'], isolated=kwargs.get('isolated', False), selection=selected)
            self.assertEqual(args[args.index('--model') + 1], 'scenario-model')
            self.assertIn('--skill', args)
            self.assertNotEqual(kwargs['cwd'], self.project)
            return 'KEEP_TESTS'
        with patch.object(pi, 'run_pi', side_effect=native) as invoke:
            result = skill_activation.review_and_activate([self.proposal], self.graph,
                project=self.project, skills_dir=self.skills, reviewer=lambda *_: PASS)
        self.assertEqual(result[self.proposal], 'active')
        invoke.assert_called_once()
        session = json.loads(next((self.project / '.siesta/reviews').glob('*.json')).read_text())
        self.assertEqual(session['budget']['calls_used'], 2)
        self.assertEqual(session['evaluation_report']['real']['scenarios'][0]['response'], 'KEEP_TESTS')
        self.assertEqual(session['validation_calls'][0]['model'], 'scenario-model')
        self.assertEqual(session['validation_calls'][0]['agent'], 'consultant')
        self.assertIsNone(session['validation_calls'][0]['tokens'])
        self.assertIsNone(session['validation_calls'][0]['cost'])
        self.assertEqual(model_selection.load_project(self.project), choice)

    def test_interrupted_real_suite_resumes_only_the_unfinished_scenario(self):
        suite = self.active.with_name('test_scenarios.yaml')
        suite.write_text(SUITE + SUITE.split('scenarios:\n', 1)[1].replace('keep-tests', 'keep-results'))
        invoke = Mock(side_effect=['KEEP_TESTS', KeyboardInterrupt(), 'KEEP_TESTS'])
        reviewer = Mock(return_value=PASS)
        with patch.object(pi, 'run_pi', invoke):
            with self.assertRaises(KeyboardInterrupt):
                skill_activation.review_and_activate([self.proposal], self.graph,
                    project=self.project, skills_dir=self.skills, reviewer=reviewer)
            result = skill_activation.review_and_activate([self.proposal], self.graph,
                project=self.project, skills_dir=self.skills, reviewer=reviewer)
        self.assertEqual(result[self.proposal], 'active')
        self.assertEqual(invoke.call_count, 3)
        reviewer.assert_called_once()
        session = json.loads(next((self.project / '.siesta/reviews').glob('*.json')).read_text())
        self.assertEqual(session['budget']['calls_used'], 4)
        self.assertEqual([call['status'] for call in session['validation_calls']],
                         ['complete', 'failed', 'complete'])

    def test_malformed_evaluation_remains_pending_without_reviewer_calls(self):
        reviewer = Mock(return_value=PASS)
        original = self._payload()
        for rows in ([None], 7, None, {}):
            with self.subTest(rows=rows):
                self.proposal = self.graph.node('skill_proposal', 'Malformed evaluation', json.dumps(original))
                def malformed(suite, root):
                    report = self._evaluate(suite, root)
                    report['real']['scenarios'] = rows
                    return report
                self.assertEqual(self._run(reviewer, malformed)[self.proposal], 'pending')
        reviewer.assert_not_called()
        self.assertEqual(self.active.read_text(), self.previous)


if __name__ == "__main__":
    unittest.main()

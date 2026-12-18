"""Counterevidence runs through CLI, Pi routing, real Git and real pytest."""
import json
import subprocess
import sys
import unittest

import test_recovery_gates as fixtures


class CounterevidenceCLI(unittest.TestCase):
    setUp = fixtures.RecoveryGates.setUp
    git = fixtures.RecoveryGates.git
    seed = fixtures.RecoveryGates.seed
    calls = fixtures.RecoveryGates.calls
    summaries = fixtures.RecoveryGates.summaries

    def test_dispute_uses_selected_model_before_completion_and_resume_does_not_repeat_it(self):
        self.seed()
        stub = fixtures.FAKE_PI.replace('if model == "planner-model":', '''
if "Agent identity: review-adjudicator" in prompt:
    assert "--no-tools" in args and "--no-context-files" in args and "--no-session" in args
    assert "return 42" in Path("answer.py").read_text()
    nodes = json.loads(Path("kb/graph.json").read_text())["nodes"]
    assert not any(node["summary"] == "Issue #1 completed" for node in nodes)
    answer("adjudication", review_pass("The actual source returns 42 and the test asserts 42."))
if model == "planner-model":''')
        stub = stub.replace('if scenario == "issue_review_repaired" and', '''
        if not any(call["kind"] == "issue_review_integration" for call in calls):
            answer("issue_review_integration", review_finding())
        if scenario == "issue_review_repaired" and''', 1)
        stub = stub.replace('if prompt.rstrip().endswith("Fix issue review findings"):', '''
if prompt.rstrip().endswith("Fix issue review findings"):
    answer("author_counterevidence", "REVIEW_COUNTEREVIDENCE: " + json.dumps({
        "finding_id": "integration-reviewer/F1",
        "evidence": "answer.py returns 42; tests/test_answer.py already asserts 42."}))''')
        (self.root / 'bin/pi').write_text(f'#!{sys.executable}\n' + stub)
        selection = self.root / 'selected-models.json'
        selection.write_text(json.dumps({'agents': {'issue_review': {
            'review-adjudicator': {'model': 'adjudicator-model', 'provider': 'ollama'}}}}))
        command = [sys.executable, '-B', '-m', 'pipeline', '--auto', self.idea,
                   '--model-selection', str(selection)]
        def run():
            return subprocess.run(command, cwd=self.root, capture_output=True, text=True,
                env=self.env | {'RECOVERY_SCENARIO': 'counterevidence'}, timeout=60)
        result = run()
        self.assertEqual(result.returncode, 0, result.stderr)
        adjudication, = self.calls('adjudication')
        args = adjudication['args']
        self.assertEqual(args[args.index('--model') + 1], 'adjudicator-model')
        self.assertEqual(len(self.calls('issue_review_integration')), 2)
        self.assertEqual(len(self.calls('author_counterevidence')), 1)
        self.assertEqual(self.summaries('decision').count('Issue #1 completed'), 1)
        sessions = list((self.proj / '.siesta/reviews').glob('issue-*.json'))
        self.assertEqual(len(sessions), 1)
        state = json.loads(sessions[0].read_text())
        self.assertEqual(state['status'], 'approved')
        self.assertEqual(state['repair_count'], 0)
        self.assertEqual(state['budget']['calls_used'], 4)
        tests = json.loads((self.proj / '.siesta/tests.json').read_text())
        self.assertEqual(tests['status'], 'passed')
        self.assertIn('tests/test_answer.py::test_answer', tests['passed'])
        self.assertEqual((self.proj / 'verify_verdict.txt').read_text().strip(), 'VERIFY_PASSED')
        calls, head = self.calls_file.read_bytes(), self.git('rev-parse', 'HEAD')
        resumed = run()
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(self.calls_file.read_bytes(), calls)
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)


if __name__ == '__main__':
    unittest.main()

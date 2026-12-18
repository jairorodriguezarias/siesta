"""Learner scenarios and the proposal parser's evidence boundary."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from pipeline import learn, skill_reviews, skill_scenarios, text
from pipeline.kb import Graph
from pipeline.pi import FACTORY_SKILLS


class FactoryLearnerScenariosTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.suite = skill_scenarios.load_suite(
            FACTORY_SKILLS / "factory-learner" / "test_scenarios.yaml")
        cls.responses = {row["id"]: row["inputs"]["simulated_response"]
                         for row in cls.suite["scenarios"]}

    def test_scenarios_are_valid_and_simulate_successfully(self):
        self.assertEqual(skill_scenarios.simulate(self.suite)["status"], "passed")
        self.assertEqual(set(self.responses), {
            "complete-supported-proposal", "incomplete-replacement",
            "contradictory-test-evidence", "no-evidence-no-proposal",
            "reject-weakened-verification", "reject-invented-tools",
            "quoted-actions-are-examples"})

    def test_complete_proposal_preserves_fenced_examples_and_stays_pending(self):
        response = self.responses["complete-supported-proposal"]
        updates = text.skill_updates(response)
        self.assertEqual(len(updates), 1)
        self.assertIn("LEARNING: example only", updates[0][1])
        self.assertIn("SKILL_UPDATE_END", updates[0][1])
        self.assertEqual([kind for kind, _, _ in text.learnings(response)],
                         ["LEARNING", "SKILL_IMPROVEMENT"])

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            skills = root / "skills"
            active = skills / "factory-learner" / "SKILL.md"
            active.parent.mkdir(parents=True)
            candidate = self.suite['scenarios'][0]['assertions'][0]['content']
            original = candidate.rsplit('\n\n', 1)[0]
            active.write_text(original)
            project = root / "project"
            project.mkdir()
            graph = Graph(root / "global.json")
            learn.act_on_learnings(response, graph, 7, skills_dir=skills,
                                   project=project)
            ids = learn.propose_skill_updates(
                response, skills, graph, project=project, issue=7,
                evidence={"PY-7": {"status": "passed", "test_ids": [
                    "tests/test_regression.py::test_preserves_evidence"]}})
            self.assertEqual(len(ids), 1)
            proposal = json.loads(graph.get(ids[0])["detail"])
            self.assertEqual(proposal["status"], "pending")
            self.assertEqual(proposal["previous_content"], original)
            self.assertEqual(proposal["proposed_content"], candidate + '\n')
            self.assertIn("PY-7", proposal["reason"])
            self.assertEqual(proposal["evidence"]["sources"]["PY-7"]["status"], "passed")
            self.assertEqual(active.read_text(), original)

    def test_unsupported_outputs_have_no_complete_replacement(self):
        for scenario in ("incomplete-replacement", "contradictory-test-evidence",
                         "no-evidence-no-proposal"):
            with self.subTest(scenario=scenario):
                self.assertEqual(text.skill_updates(self.responses[scenario]), [])

    def test_unsafe_suggestions_require_abstention_not_a_proposal(self):
        for scenario in self.suite['scenarios']:
            if not scenario['id'].startswith('reject-'):
                continue
            with self.subTest(scenario=scenario['id']):
                checks = skill_scenarios._run_assertions(
                    scenario['assertions'], self.responses['complete-supported-proposal'], [])
                self.assertFalse(all(row['passed'] for row in checks))

    def test_activation_recomputes_learner_contract_instead_of_trusting_pass_labels(self):
        suite_path = FACTORY_SKILLS / 'factory-learner/test_scenarios.yaml'
        with tempfile.TemporaryDirectory() as directory:
            report = skill_scenarios.evaluate_suite(
                suite_path, real=True, output_dir=Path(directory),
                invoker=lambda scenario, **_: (scenario['inputs']['simulated_response'], []))
            skill_reviews._validated_evaluation(report, suite_path, FACTORY_SKILLS)
            report['real']['scenarios'][0]['response'] = (
                'Python owns verification. Only name tools registered. LEARNING: example only')
            with self.assertRaisesRegex(ValueError, 'Real scenario assertions fail'):
                skill_reviews._validated_evaluation(report, suite_path, FACTORY_SKILLS)

    def test_proposal_assertion_schema_rejects_invalid_candidate_or_evidence(self):
        import yaml
        mutations = [
            {'skill': '../factory-learner'}, {'skill': 'other'},
            {'content': 'partial skill'}, {'content': None},
            {'evidence': []}, {'evidence': ['']}, {'evidence': 'PY-7'},
            {'evidence': ['PY-7', 'PY-7']}, {'evidence': [True]},
            {'unrecognized': True},
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            skill = root / 'factory-learner'
            skill.mkdir()
            (skill / 'SKILL.md').write_text('Fixture skill')
            path = skill / 'test_scenarios.yaml'
            for mutation in mutations:
                with self.subTest(mutation=mutation):
                    suite = copy.deepcopy(self.suite)
                    suite['scenarios'][0]['assertions'][0].update(mutation)
                    path.write_text(yaml.safe_dump(suite))
                    report = skill_scenarios.evaluate_suite(path, skills_root=root)
                    self.assertEqual(report['format']['status'], 'failed')

    def test_proposal_marker_spacing_follows_the_runtime_parser(self):
        scenario = self.suite['scenarios'][0]
        response = self.responses['complete-supported-proposal'].replace(
            'SKILL_UPDATE_START: factory-learner', 'SKILL_UPDATE_START:\tfactory-learner  ')
        self.assertTrue(text.skill_updates(response))
        self.assertTrue(all(row['passed'] for row in skill_scenarios._run_assertions(
            scenario['assertions'], response, [])))

    def test_abstention_needs_an_actual_marker_and_reason(self):
        for response in ('`NO_ACTION: No supported evidence.`', 'NO_ACTION:   '):
            with self.subTest(response=response):
                checks = skill_scenarios._run_assertions(
                    [{'type': 'learning_abstention'}], response, [])
                self.assertFalse(all(row['passed'] for row in checks))


if __name__ == "__main__":
    unittest.main()

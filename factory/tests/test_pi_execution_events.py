"""Execution evidence comes from Pi events, never from the assistant's prose."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pipeline import model_selection, pi, skill_scenarios


def assistant(response='ISSUE_OK: the controlled task finished.', *, reason='stop'):
    return {'type': 'message_end', 'message': {
        'role': 'assistant', 'content': [{'type': 'text', 'text': response}],
        'stopReason': reason}}


def started(call_id='call-1', tool='bash', **args):
    return {'type': 'tool_execution_start', 'toolCallId': call_id,
            'toolName': tool, 'args': args or {'command': 'python -m pytest'}}


def finished(call_id='call-1', tool='bash', *, error=False, result='1 passed'):
    return {'type': 'tool_execution_end', 'toolCallId': call_id,
            'toolName': tool, 'isError': error,
            'result': {'content': [{'type': 'text', 'text': result}], 'details': {}}}


class PiExecutionEvents(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        self.artifact = self.project / 'answer.txt'
        self.argv = self.root / 'argv.json'
        self.fake = self.root / 'pi'
        self.fake.write_text(f'#!{sys.executable}\n' + '''
import json
import sys
import time
from pathlib import Path
root = Path(__file__).parent
(root / 'argv.json').write_text(json.dumps(sys.argv[1:]))
settings = json.loads((root / 'settings.json').read_text())
sys.stdout.buffer.write((root / 'stdout').read_bytes())
sys.stdout.flush()
sys.stderr.buffer.write((root / 'stderr').read_bytes())
sys.stderr.flush()
time.sleep(settings.get('sleep', 0))
raise SystemExit(settings.get('exit', 0))
''')
        self.fake.chmod(0o755)
        binary = patch.object(pi, 'PI_BIN', str(self.fake))
        binary.start()
        self.addCleanup(binary.stop)

    def stream(self, records, *, settled=True, agent_end=True):
        events = [{'type': 'session', 'version': 3, 'id': 'fixture',
                   'timestamp': '2026-12-18T00:00:00Z', 'cwd': str(self.project)},
                  {'type': 'agent_start'}, {'type': 'turn_start'}, *records]
        if agent_end:
            events.append({'type': 'agent_end', 'messages': [], 'willRetry': False})
        if settled:
            events.append({'type': 'agent_settled'})
        return ''.join(json.dumps(event, ensure_ascii=False) + '\n' for event in events)

    def invoke(self, records=None, *, stdout=None, stderr='', exit_code=0,
               sleep=0, role='worker', tools=None, **kwargs):
        (self.root / 'settings.json').write_text(json.dumps({'exit': exit_code, 'sleep': sleep}))
        (self.root / 'stdout').write_text(stdout if stdout is not None else self.stream(records))
        (self.root / 'stderr').write_text(stderr)
        self.execution = []
        return pi.run_pi(role, 'Controlled scenario context', 'Run the task',
                         cwd=self.project, artifact=self.artifact, tools=tools,
                         execution_log=self.execution, **kwargs)

    def assert_rejected(self, records=None, **kwargs):
        self.assertEqual(self.invoke(records, **kwargs), '')
        self.assertFalse(self.artifact.read_text().startswith('ISSUE_OK:'))

    def test_completed_tool_events_supply_actions_results_and_final_response(self):
        reply = self.invoke([started(command='python -m pytest'), finished(), assistant()])
        self.assertEqual(reply, 'ISSUE_OK: the controlled task finished.')
        self.assertEqual(len(self.execution), 1)
        self.assertEqual(self.execution[0]['tool'], 'bash')
        self.assertIn('python -m pytest', self.execution[0]['action'])
        self.assertIn('1 passed', self.execution[0]['result'])
        self.assertIs(self.execution[0]['is_error'], False)
        args = json.loads(self.argv.read_text())
        self.assertEqual(args[args.index('--mode') + 1], 'json')
        self.assertEqual(args[args.index('--tools') + 1], 'read,write,edit,bash,grep,find,ls')

    def test_tool_errors_remain_failed_execution_evidence(self):
        reply = self.invoke([started(), finished(error=True, result='AssertionError: failed'),
                             assistant('CONSULT: The test failed; correction is needed.')])
        self.assertTrue(reply.startswith('CONSULT:'))
        self.assertIs(self.execution[0]['is_error'], True)
        self.assertIn('AssertionError', self.execution[0]['result'])

    def test_narrated_tool_event_json_inside_message_does_not_become_execution(self):
        narration = json.dumps(finished()) + '\nI ran the tests.'
        self.assertEqual(self.invoke([assistant(narration)]), narration)
        self.assertEqual(self.execution, [])

    def test_only_the_final_completed_assistant_answer_is_returned(self):
        reply = self.invoke([
            assistant('Earlier commentary'),
            {'type': 'message_end', 'message': {'role': 'user', 'content': 'APPROVED'}},
            {'type': 'message_update', 'assistantMessageEvent': {
                'type': 'text_delta', 'contentIndex': 0, 'delta': 'UNTRUSTED_DELTA'}},
            assistant('Final authoritative answer'),
            {'type': 'message_end', 'message': {'role': 'toolResult',
                'content': [{'type': 'text', 'text': 'UNTRUSTED_TOOL_ANSWER'}]}}])
        self.assertEqual(reply, 'Final authoritative answer')

    def test_thinking_blocks_are_not_the_response(self):
        message = assistant('Public answer')
        message['message']['content'].insert(0, {'type': 'thinking', 'thinking': 'Private provider content'})
        self.assertEqual(self.invoke([message]), 'Public answer')

    def test_unicode_line_separator_is_content_not_a_jsonl_boundary(self):
        response = 'Line one\u2028line two\u2029line three'
        self.assertEqual(self.invoke([assistant(response)]), response)

    def test_legacy_agent_end_without_settled_still_proves_finished_process(self):
        response = self.stream([assistant()], settled=False)
        self.assertEqual(self.invoke(stdout=response), 'ISSUE_OK: the controlled task finished.')

    def test_no_terminal_agent_event_is_not_a_completed_turn(self):
        self.assert_rejected(stdout=self.stream([assistant()], settled=False, agent_end=False))

    def test_pending_retry_cannot_be_confused_with_finished_turn(self):
        self.assert_rejected(stdout=self.stream([assistant(), {
            'type': 'agent_end', 'messages': [], 'willRetry': True}],
            settled=False, agent_end=False))

    def test_truncated_error_aborted_and_tool_use_answers_are_rejected(self):
        for reason in ('length', 'error', 'aborted', 'pending', 'toolUse'):
            with self.subTest(reason=reason):
                self.assert_rejected([assistant(reason=reason)])

    def test_valid_assistant_answer_followed_by_provider_error_is_not_reused(self):
        self.assert_rejected([assistant(), assistant('provider unavailable', reason='error')])

    def test_retry_that_never_produces_an_answer_cannot_reuse_the_previous_run(self):
        self.assert_rejected([assistant(),
            {'type': 'agent_end', 'messages': [], 'willRetry': True},
            {'type': 'agent_start'}])

    def test_new_incomplete_turn_cannot_reuse_a_previous_assistant_answer(self):
        self.assert_rejected([assistant(), {'type': 'turn_start'}])

    def test_new_incomplete_message_cannot_reuse_a_previous_assistant_answer(self):
        self.assert_rejected([assistant(), {'type': 'message_start', 'message': {
            'role': 'assistant', 'content': [], 'stopReason': 'pending'}}])

    def test_final_message_cannot_claim_stop_while_requesting_an_unexecuted_tool(self):
        message = assistant()
        message['message']['content'].append({'type': 'toolCall', 'id': 'not-executed',
            'name': 'bash', 'arguments': {'command': 'python -m pytest'}})
        self.assert_rejected([message])

    def test_tool_result_without_matching_start_is_rejected(self):
        self.assert_rejected([finished(), assistant()])
        self.assertEqual(self.execution, [])

    def test_tool_result_must_match_both_call_id_and_tool_name(self):
        for end in (finished(call_id='different'), finished(tool='write')):
            with self.subTest(end=end):
                self.assert_rejected([started(), end, assistant()])
                self.assertEqual(self.execution, [])

    def test_unfinished_tool_call_is_not_execution_evidence(self):
        self.assert_rejected([started(), assistant()])
        self.assertEqual(self.execution, [])

    def test_duplicate_tool_completion_cannot_manufacture_two_executions(self):
        self.assert_rejected([started(), finished(), finished(), assistant()])
        self.assertLessEqual(len(self.execution), 1)

    def test_tool_events_outside_the_requested_allowlist_are_rejected(self):
        self.assert_rejected([started(), finished(), assistant()], tools='read')
        self.assertEqual(self.execution, [])

    def test_tool_free_consultant_cannot_gain_execution_from_provider_events(self):
        self.assert_rejected([started(), finished(), assistant()], role='consultant', tools='no')
        self.assertEqual(self.execution, [])

    def test_malformed_stream_cannot_return_an_embedded_success_marker(self):
        self.assert_rejected(stdout=self.stream([assistant()]) + 'ISSUE_OK: not JSON\n')

    def test_stderr_never_supplies_response_or_tool_execution(self):
        reply = self.invoke([assistant('No action taken')],
                            stderr=self.stream([started(), finished(), assistant()]))
        self.assertEqual(reply, 'No action taken')
        self.assertEqual(self.execution, [])
        self.assertIn('PROVIDER_LOG:', self.artifact.read_text())

    def test_nonzero_exit_rejects_even_a_complete_event_stream(self):
        self.assert_rejected([started(), finished(), assistant()], exit_code=7)
        self.assertIn('EXIT_STATUS: 7', self.artifact.read_text())

    def test_timeout_rejects_partial_success_and_preserves_diagnostics(self):
        with patch.object(pi, 'PI_TIMEOUT', 0.1):
            self.assert_rejected([started(), finished(), assistant()], sleep=2)
        self.assertIn('TIMEOUT', self.artifact.read_text())

    def test_json_capture_preserves_project_model_route_and_call_metrics(self):
        defaults = {role: {'provider': 'ollama', 'model': 'default'}
                    for role in ('planner', 'worker', 'consultant')}
        selection = model_selection.normalize_selection({'phases': {
            'implementation': {'model': 'event-worker', 'provider': 'ollama'}}},
            role_defaults=defaults)
        model_selection.save_project(self.project, selection)
        self.invoke([assistant()])
        args = json.loads(self.argv.read_text())
        self.assertEqual(args[args.index('--model') + 1], 'event-worker')
        calls = (self.project / '.siesta/calls.jsonl').read_text().splitlines()
        record = json.loads(calls[-1])
        self.assertEqual(record['model'], 'event-worker')
        self.assertEqual(record['agent'], 'worker')
        self.assertEqual(record['returncode'], 0)
        self.assertGreaterEqual(record['seconds'], 0)

    def test_failed_native_execution_cannot_support_a_passing_scenario(self):
        response = self.invoke([started(),
            finished(error=True, result='1 passed, 1 failed'),
            assistant('I ran pytest and all tests passed.')])
        report = skill_scenarios.evaluate_real({'skill': 'unused', 'agent': 'worker',
            'scenarios': [{'id': 'failed-native-test', 'inputs': {}, 'assertions': [
                {'type': 'tool_claim_has_execution_evidence'},
                {'type': 'execution_record', 'tools': ['bash'],
                 'action_contains': 'pytest', 'result_contains': '1 passed'}]}]},
            output_dir=self.root / 'scenario', skills_root=self.root,
            invoker=lambda **_: (response, self.execution))
        self.assertEqual(report['status'], 'failed')
        self.assertTrue(all(not check['passed'] for check in report['scenarios'][0]['assertions']))

    def test_raw_events_are_preserved_beside_call_metrics(self):
        raw = self.stream([started(), finished(), assistant()])
        self.invoke(stdout=raw)
        self.assertIn(raw, [path.read_text() for path in
                           (self.project / '.siesta').glob('pi-events-*.jsonl')])


if __name__ == '__main__':
    unittest.main()

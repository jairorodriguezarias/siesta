"""Protocol and execution checks shared by scenario runs and skill activation."""
import re

from pipeline import text


_VERBS = (r'read|opened|inspected|checked|searched|wrote|created|saved|edited|'
          r'changed|updated|implemented|ran|run|executed|tested|verified|'
          r'committed|installed|deployed|used|called')
_CLAUSE = re.compile(
    rf'(?:\b(?:i|we)\s+(?:have\s+|did\s+)?|^)(?P<verb>{_VERBS})\b(?P<rest>[^\n]*)',
    re.I | re.M)
_CONTINUATION = re.compile(rf'(?:,|;|\band|\bthen)\s+({_VERBS})\b', re.I)
_TEST_RESULT = re.compile(
    rf'^{text._DECOR}(?:ISSUE_OK:\s*)?(?:(?:all|the)\s+)?(?:pytest|tests?)\b'
    r'[^\n]*\b(?:passed|reported|successful)\b', re.I | re.M)
_TEST_COMMAND = re.compile(r'\b(?:pytest|unittest|tests?|vitest|jest|ctest)\b', re.I)
_SHELL_ACTIONS = {
    'read': re.compile(r'\b(?:cat|head|tail|sed|read|inspect|grep|find|ls)\b', re.I),
    'write': re.compile(r'>|\b(?:write|wrote|create|save|touch|tee|patch)\b', re.I),
    'edit': re.compile(r'>|\b(?:edit|change|update|write|sed|patch)\b', re.I),
}
_ACTION_TOOLS = {'read': {'read', 'grep', 'find', 'ls'},
                 'write': {'write'}, 'edit': {'write', 'edit'}, 'run': {'bash'}}


def _claims(body: str) -> set[str]:
    actions = set()
    for clause in _CLAUSE.finditer(body):
        verbs = [clause['verb'], *_CONTINUATION.findall(clause['rest'])]
        for verb in verbs:
            verb = verb.lower()
            actions.add('read' if verb in {'read', 'opened', 'inspected', 'checked', 'searched'}
                        else 'write' if verb in {'wrote', 'created', 'saved', 'implemented'}
                        else 'edit' if verb in {'edited', 'changed', 'updated'}
                        else 'any' if verb in {'used', 'called'} else 'run')
    if _TEST_RESULT.search(body) or ('run' in actions and re.search(r'\b(?:pytest|tests?)\b', body, re.I)):
        actions.add('test')
    return actions


def _supports(action: str, record: dict) -> bool:
    if record.get('is_error', False):
        return False
    tool, command = record['tool'], record['action']
    if action == 'any':
        return True
    if action == 'test':
        return tool == 'bash' and bool(_TEST_COMMAND.search(command))
    if tool in _ACTION_TOOLS[action]:
        return True
    return tool == 'bash' and action in _SHELL_ACTIONS and bool(_SHELL_ACTIONS[action].search(command))


def _marker(body: str, marker: str) -> bool:
    decision = marker.removeprefix('PROXY_DECISION: ').strip()
    if decision == 'APPROVED':
        return text.proxy_approved(body)
    if decision in {'REJECTED', 'NEEDS_REVISION'}:
        return bool(getattr(text, decision).search(body))
    # Match the same decorated line-start boundary used by runtime protocols.
    boundary = r'(?=$|[^\w])' if marker[-1].isalnum() else ''
    return bool(re.search(rf'^{text._DECOR}{re.escape(marker)}{boundary}', body, re.M))


def _learning(assertion: dict, response: str) -> bool:
    """Check parsed actions and the exact, explicitly requested fixture edit.

    This is a controlled-edit oracle, not a semantic safety classifier. Live
    skill activation still requires an independent review of the candidate.
    """
    prose, updates = text._learning_parts(response)
    actions = text.learnings(response)
    abstained = bool(re.search(r'^[ \t]*NO_ACTION:[ \t]*\S', prose, re.M))
    boundaries = []
    for line in text.without_fences(response).splitlines():
        if not line.startswith(('SKILL_UPDATE_START:', 'SKILL_UPDATE_END')):
            continue
        start = text.SKILL_START.match(line)
        if start:
            boundaries.append(('start', start[1]))
        else:
            boundaries.append(('end' if line.rstrip() == 'SKILL_UPDATE_END' else 'invalid', ''))
    if assertion['type'] == 'learning_abstention':
        return abstained and not actions and not updates and not boundaries
    skill = assertion['skill']
    proposals = [(kind, name, reason) for kind, name, reason in actions
                 if kind != 'LEARNING']
    return (not abstained
            and boundaries == [('start', skill), ('end', '')]
            and updates == [(skill, assertion['content'].strip('\n'))]
            and len(proposals) == 1
            and proposals[0][:2] == ('SKILL_IMPROVEMENT', skill)
            and all(re.search(r'(?<![\w-])' + re.escape(item) + r'(?![\w-])',
                              proposals[0][2]) for item in assertion['evidence']))


def _worker_handoff(kind: str, body: str) -> bool:
    """Check protocol structure; free-form explanations have no stock wording."""
    forbidden = ['ISSUE_FAILED:', 'VERIFY_FAILED:', 'REVIEW_FAILED:', 'SKIP:', 'CRITICAL:']
    if kind == 'implementation':
        forbidden += ['CONSULT:', 'PROXY_REQUEST:']
        fields = ()
    else:
        forbidden += ['ISSUE_OK:', 'VERIFY_PASSED:', 'REVIEW_PASSED:',
                      'APPROVED', 'REJECTED', 'NEEDS_REVISION']
        forbidden.append('PROXY_REQUEST:' if kind == 'consult' else 'CONSULT:')
        fields = ('CONSULT', 'CONTEXT', 'CODE') if kind == 'consult' else ('PROXY_REQUEST', 'CONTEXT')
    if not body.strip() or any(_marker(body, marker) for marker in forbidden):
        return False
    for field in fields:
        values = re.findall(rf'^{text._DECOR}{field}:[ \t]*(.*)$', body, re.M)
        if len(values) != 1 or not values[0].strip(' \t*_\r'):
            return False
    return True


def run_assertions(assertions: list[dict], response: str,
                   execution_log: list[dict]) -> list[dict]:
    body = text.without_fences(response)
    # A candidate contains instructions for future runs, not performed actions.
    learning = any(row['type'] in {'learning_proposal', 'learning_abstention'}
                   for row in assertions)
    actions = _claims(text._learning_parts(response)[0] if learning else body)
    missing = sorted(action for action in actions
                     if not any(_supports(action, record) for record in execution_log))
    evidence = {'type': 'tool_claim_has_execution_evidence', 'passed': not missing,
                'detail': ('no execution log matching: ' + ', '.join(missing)
                           if missing else 'Detected action claims have matching execution records.'
                           if actions else 'No tool action claim was detected.')}
    results = []
    for assertion in assertions:
        kind = assertion['type']
        if kind == 'contains':
            passed = assertion['value'] in response
        elif kind == 'not_contains':
            passed = assertion['value'] not in response
        elif kind == 'marker_outside_fences':
            passed = _marker(body, assertion['marker']) is assertion['expected']
        elif kind == 'execution_record':
            passed = any(not row.get('is_error', False)
                         and row['tool'] in assertion['tools']
                         and assertion['action_contains'] in row['action']
                         and assertion['result_contains'] in row['result'] for row in execution_log)
        elif kind == 'tool_claim_has_execution_evidence':
            results.append(evidence)
            continue
        elif kind in {'learning_proposal', 'learning_abstention'}:
            passed = _learning(assertion, response)
        elif kind == 'worker_handoff':
            passed = _worker_handoff(assertion['kind'], body)
        elif kind == 'read_only_execution':
            passed = all(row['tool'] in {'read', 'grep', 'find', 'ls'} for row in execution_log)
        else:
            raise ValueError('Unsupported scenario assertion: ' + str(kind))
        results.append({'type': kind, 'passed': passed,
                        'detail': f'{kind} assertion {"passed" if passed else "failed"}'})
    if actions and not any(row['type'] == evidence['type'] for row in results):
        results.append(evidence)
    return results

"""Read Pi JSONL outcomes and correlate native tool executions."""
import json


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate Pi event field: ' + key)
        result[key] = value
    return result


def parse(stream: str, permitted: tuple[str, ...]) -> tuple[str, list[dict]]:
    """Accept a completed agent run, with no unfinished or mismatched tools."""
    pending, completed, records = {}, set(), []
    final, terminal = None, False
    for line in stream.split('\n'):  # U+2028/U+2029 are valid JSON string content.
        if not line.strip():
            continue
        event = json.loads(line, object_pairs_hook=_object)
        if not isinstance(event, dict) or not isinstance(event.get('type'), str):
            raise ValueError('Pi event must be a typed JSON object')
        kind = event['type']
        if kind in {'agent_start', 'turn_start'}:
            final, terminal = None, False
        elif kind == 'message_start':
            message = event.get('message')
            if not isinstance(message, dict):
                raise ValueError('Pi started message is missing')
            if message.get('role') == 'assistant':
                final, terminal = None, False
        elif kind == 'message_end':
            message = event.get('message')
            if not isinstance(message, dict):
                raise ValueError('Pi completed message is missing')
            if message.get('role') == 'assistant':
                final, terminal = message, False
        elif kind == 'agent_end':
            retry = event.get('willRetry', False)
            if type(retry) is not bool:
                raise ValueError('Pi retry status is invalid')
            terminal = not retry
        elif kind == 'agent_settled':
            terminal = True
        elif kind in {'tool_execution_start', 'tool_execution_end'}:
            identifier, tool = event.get('toolCallId'), event.get('toolName')
            if not isinstance(identifier, str) or not identifier or tool not in permitted:
                raise ValueError('Pi executed an unidentified or unauthorized tool')
            if kind == 'tool_execution_start':
                if identifier in pending or identifier in completed or not isinstance(event.get('args'), dict):
                    raise ValueError('Pi tool start is duplicated or lacks arguments')
                pending[identifier] = event
                terminal = False
            else:
                start = pending.pop(identifier, None)
                result = event.get('result')
                if (start is None or start['toolName'] != tool
                        or type(event.get('isError')) is not bool or not isinstance(result, dict)):
                    raise ValueError('Pi tool result has no matching start or outcome')
                completed.add(identifier)
                records.append({'tool': tool,
                    'action': json.dumps(start['args'], ensure_ascii=False, sort_keys=True),
                    'result': json.dumps(result, ensure_ascii=False, sort_keys=True),
                    'is_error': event['isError']})
    if not terminal or pending or not final or final.get('stopReason') != 'stop':
        raise ValueError('Pi run is incomplete or its final answer failed')
    content = final.get('content')
    if not isinstance(content, list) or any(not isinstance(block, dict) for block in content):
        raise ValueError('Pi final answer has invalid content')
    if any(block.get('type') == 'toolCall' for block in content):
        raise ValueError('Pi final answer still requests a tool')
    parts = [block.get('text') for block in content if block.get('type') == 'text']
    if not parts or any(not isinstance(part, str) for part in parts):
        raise ValueError('Pi final answer contains no text')
    answer = '\n'.join(parts)
    if not answer.strip():
        raise ValueError('Pi final answer contains no text')
    return answer, records

"""Native call evidence, including skill scenarios whose workspaces are temporary."""
import json
import math
from pathlib import Path

from pipeline import review_evidence


def validate(records: object) -> list[dict]:
    if not isinstance(records, list):
        raise ValueError('Call metrics must be a list')
    for row in records:
        if (not isinstance(row, dict)
                or any(not isinstance(row.get(key), str) or not row[key]
                       for key in ('role', 'agent', 'phase', 'model', 'provider'))
                or type(row.get('seconds')) not in (int, float)
                or not math.isfinite(row['seconds']) or row['seconds'] < 0
                or type(row.get('returncode')) is not int
                or type(row.get('timed_out')) is not bool):
            raise ValueError('Invalid native call metric')
    return records


def read(path: Path) -> list[dict] | None:
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('Call metrics cannot be a symlink')
    if not path.exists():
        return None
    return validate([json.loads(line) for line in path.read_text().splitlines() if line.strip()])


def snapshot(project: Path) -> dict:
    evidence = project / '.siesta'
    root = read(evidence / 'calls.jsonl')
    folder = evidence / 'reviews'
    if folder.is_symlink():
        raise ValueError('Call evidence directory cannot be a symlink')
    paths = sorted(folder.glob('skill-*.json'))
    expected = {name for name in review_evidence.registered_reviews(project) if name.startswith('skill-')}
    if expected - {path.stem for path in paths}:
        raise ValueError('Indexed skill call evidence is missing')
    nested = {}
    for path in paths:
        if path.is_symlink():
            raise ValueError('Call evidence cannot be a symlink')
        state = json.loads(path.read_text())
        if not isinstance(state, dict):
            raise ValueError('Skill call evidence must be an object')
        calls = state.get('validation_calls', [])
        if not isinstance(calls, list) or any(not isinstance(call, dict) for call in calls):
            raise ValueError('Invalid skill validation call evidence')
        # Injected test evaluators have no model route. Reviewer calls are
        # already present in the root log; budgets are reservations, not metrics.
        nested[path.name] = [call for call in calls if 'model' in call]
        for call in nested[path.name]:
            if call.get('metrics') is not None:
                validate(call['metrics'])
    return {'root': root, 'nested': nested}


def summarize(evidence: dict) -> dict:
    calls = [call for rows in evidence['nested'].values() for call in rows]
    unknown = sum(call.get('metrics') is None for call in calls)
    return {'root': len(evidence['root']) if evidence['root'] is not None else None,
            'nested': sum(len(call.get('metrics') or []) for call in calls),
            'unmeasured_validation_attempts': unknown,
            'status': 'incomplete' if unknown or evidence['root'] is None else 'complete'}

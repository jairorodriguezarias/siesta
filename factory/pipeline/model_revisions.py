"""Recoverable model changes: record, invalidate approvals, then publish routes."""
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from pipeline import model_selection as selections, repository

PENDING_FILE = '.siesta/model-selection-update.json'
REVALIDATION_KEY = 'model_revalidation'
REVISION_FIELDS = {'at', 'previous_sha256', 'current_sha256', 'previous', 'current'}
_MISSING = object()


def _guard(path: Path) -> None:
    if path.parent.is_symlink() or path.is_symlink() or path.with_suffix('.tmp').is_symlink():
        raise ValueError(f'Model revision path cannot be a symlink: {path}')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate model revision field: {key}')
        result[key] = value
    return result


def _read(path: Path, default=None):
    _guard(path)
    try:
        return json.loads(path.read_text(), object_pairs_hook=_unique_object)
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        raise ValueError(f'Cannot read model revision evidence: {path.name}') from exc


def _write(path: Path, content: str) -> None:
    _guard(path)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(content, encoding='utf-8')
    os.replace(temporary, path)


def _write_json(path: Path, value) -> None:
    _write(path, json.dumps(value, indent=2, sort_keys=True) + '\n')


def _digest(selection: dict) -> str:
    return hashlib.sha256(json.dumps(selection, sort_keys=True).encode()).hexdigest()


def _history(value) -> list:
    if not isinstance(value, list):
        raise ValueError('Model selection revision history must be a list')
    previous = None
    for row in value:
        if (not isinstance(row, dict) or set(row) != REVISION_FIELDS
                or not isinstance(row['at'], str) or not row['at'].strip()):
            raise ValueError('Invalid model selection revision')
        before = selections.normalize_selection(row['previous'])
        after = selections.normalize_selection(row['current'])
        if (row['previous_sha256'] != _digest(before) or row['current_sha256'] != _digest(after)
                or before == after or (previous is not None and before != previous)):
            raise ValueError('Model selection revision history is inconsistent')
        previous = after
    return value


def pending(project: Path) -> dict | None:
    """Read the intended update without changing files or exposing it to Pi."""
    value = _read(project / PENDING_FILE, _MISSING)
    if value is _MISSING:
        return None
    if (not isinstance(value, dict)
            or set(value) != {'version', 'history_before', 'revision', 'completed_project'}
            or type(value['version']) is not int or value['version'] != 1
            or type(value['completed_project']) is not bool):
        raise ValueError('Invalid pending model selection update')
    _history(value['history_before'])
    _history(value['history_before'] + [value['revision']])
    return value


def _approvals(project: Path) -> tuple[Path | None, dict, str | None]:
    """Preflight every invalidation target before recording a new revision."""
    state_path = repository.state_path(project) if (project / '.git').exists() else None
    state = _read(state_path, {}) if state_path else {}
    if not isinstance(state, dict):
        raise ValueError('Saved project approvals must be a JSON object')
    checkpoint = project / '.pipeline-checkpoint'
    _guard(checkpoint)
    _guard(project / 'verify_verdict.txt')
    value = checkpoint.read_text().strip() if checkpoint.exists() else None
    if value is not None and value not in repository.PHASE_ORDER:
        raise ValueError('Cannot invalidate an unknown pipeline checkpoint')
    return state_path, state, value


def _apply(project: Path, update: dict) -> None:
    path = selections.project_path(project)
    history_path = project / selections.REVISION_FILE
    _guard(path)
    state_path, state, checkpoint = _approvals(project)
    revision = update['revision']
    current = selections.load_project(project)
    if current not in (revision['previous'], revision['current']):
        raise ValueError('Pending model selection update conflicts with saved routes')
    history = _history(_read(history_path, []))
    after_history = update['history_before'] + [revision]
    if history not in (update['history_before'], after_history):
        raise ValueError('Pending model selection update conflicts with revision history')
    if history != after_history:
        _write_json(history_path, after_history)
    if state_path:
        for key in ('design', 'reviewed_product', 'reviewed_configuration', 'verified_product'):
            state.pop(key, None)
        if update['completed_project']:
            state[REVALIDATION_KEY] = True
        _write_json(state_path, state)
    if checkpoint is not None and repository.PHASE_ORDER.index(checkpoint) > repository.PHASE_ORDER.index('phase-2'):
        _write(project / '.pipeline-checkpoint', 'phase-2\n')
    (project / 'verify_verdict.txt').unlink(missing_ok=True)
    # The new route is never readable with old approvals or an absent revision.
    _write_json(path, revision['current'])
    (project / PENDING_FILE).unlink()


def save(project: Path, selection: dict) -> Path:
    project = Path(project)
    path = selections.project_path(project)
    _guard(path)
    normalized = selections.normalize_selection(selection)
    update = pending(project)
    if update is not None:
        _apply(project, update)
    previous = selections.load_project(project)
    history = _history(_read(project / selections.REVISION_FILE, []))
    if history and history[-1]['current'] != previous:
        raise ValueError('Saved model selection does not match its revision history')
    if previous == normalized:
        return path
    _, state, checkpoint = _approvals(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    if previous is None:
        _write_json(path, normalized)
        return path
    update = {
        'version': 1, 'history_before': history,
        'completed_project': checkpoint == 'complete' or state.get(REVALIDATION_KEY) is True,
        'revision': {'at': datetime.now(timezone.utc).isoformat(),
                     'previous_sha256': _digest(previous), 'current_sha256': _digest(normalized),
                     'previous': previous, 'current': normalized},
    }
    _write_json(project / PENDING_FILE, update)
    _apply(project, update)
    return path


def finish_revalidation(project: Path) -> None:
    """Clear the completed-product marker only after revalidation or new work."""
    state_path, state, _ = _approvals(project)
    if state_path and state.pop(REVALIDATION_KEY, None) is not None:
        _write_json(state_path, state)

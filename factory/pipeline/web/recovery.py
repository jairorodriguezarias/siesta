"""Explicit desktop recovery operations on saved Siesta projects."""
import hashlib
import json
from pathlib import Path
import uuid

from .. import design, design_session, repository


class Conflict(ValueError):
    """An operation does not match the current run/input state."""


def _require_root(project: Path):
    git = project / '.git'
    if (not git.exists() or git.is_symlink()
            or Path(repository.checked_git(project, 'rev-parse', '--show-toplevel')
                    .decode().strip()).resolve() != project):
        raise ValueError('Select a Siesta Git project')


def editable_design(project: Path) -> dict:
    """Load complete, committed documents. A clipped preview is never editable."""
    _require_root(project)
    checkpoint = project / '.pipeline-checkpoint'
    if (checkpoint.is_symlink() or not checkpoint.is_file()
            or checkpoint.read_text().strip() not in design_session.RETRY_CHECKPOINTS
            or (project / 'stop.md').exists()):
        raise Conflict('Resolve any stop and reopen a blocked design before editing')
    session_id = design_session.require_blocked_review(project)
    docs = {}
    for key, name in (('spec', 'spec.md'), ('plan', 'issues.md')):
        path = project / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4 * 256_000:
            raise ValueError(f'Cannot safely edit {name} in the desktop')
        content = path.read_bytes()
        if repository.checked_git(project, 'show', f'HEAD:{name}') != content:
            raise Conflict(f'{name} has local changes. Commit them before editing here.')
        docs[key] = content.decode('utf-8')
        if len(docs[key]) > 256_000 or '\x00' in docs[key]:
            raise ValueError(f'Cannot safely edit {name} in the desktop')
    head = repository.checked_git(project, 'rev-parse', 'HEAD')
    digest = hashlib.sha256(head + json.dumps([session_id, docs]).encode()).hexdigest()
    return {**docs, 'revision': digest, 'session': session_id}


def _normalized(value: str) -> str:
    # Textareas normalize line endings. Preserve the exact bytes of untouched files.
    return value.replace('\r\n', '\n').replace('\r', '\n')


def correct_design(project: Path, revision: str, spec: str, plan: str) -> dict:
    before = editable_design(project)
    if revision != before['revision']:
        raise Conflict('The design changed. Reopen the project before saving.')
    repository.require_committed_ledger(project)
    repository.require_clean(project)
    if any(not isinstance(doc, str) or '\x00' in doc for doc in (spec, plan)):
        raise ValueError('Provide both complete design documents as text')
    design.validate_correction(project, before['spec'], _normalized(before['plan']),
                               spec, _normalized(plan))
    changes = {name: (old, new) for name, old, new in (
        ('spec.md', before['spec'], spec), ('issues.md', before['plan'], plan)
    ) if _normalized(old) != _normalized(new)}
    if not changes:
        raise ValueError('No changes to save. Cancel editing to retry the saved design.')
    head = repository.checked_git(project, 'rev-parse', 'HEAD')
    written = []
    try:
        for name, (old, new) in changes.items():
            path = project / name
            if path.is_symlink() or path.read_bytes() != old.encode():
                raise Conflict(f'{name} changed while saving. Reopen the project.')
            design._write_document(path, new)
            written.append(name)
        repository.checked_git(project, 'commit', '--only', '-m',
                               'Correct blocked design from Siesta desktop', '--', *changes)
    except Exception:
        # Preserve any concurrent edits and any commit that actually landed.
        if repository.checked_git(project, 'rev-parse', 'HEAD') == head:
            for name in written:
                old, new = changes[name]
                path = project / name
                if not path.is_symlink() and path.is_file() and path.read_bytes() == new.encode():
                    design._write_document(path, old)
        raise
    return {'saved': written, 'session': before['session']}


def stop_revision(project: Path) -> str | None:
    path = project / 'stop.md'
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_stop(project: Path, revision: str) -> None:
    """Archive only the untracked marker the user has explicitly acknowledged."""
    _require_root(project)
    if not revision or revision != stop_revision(project):
        raise Conflict('The stop changed or cannot be archived here. Reopen the project.')
    if repository.checked_git(project, 'ls-files', '--', 'stop.md'):
        raise ValueError('This stop.md is tracked by Git. Resolve it in the project repository.')
    folder = project / '.siesta/stops'
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError('Stop archive cannot be a symlink')
    folder.mkdir(parents=True, exist_ok=True)
    (project / 'stop.md').rename(folder / f'{uuid.uuid4().hex}.md')

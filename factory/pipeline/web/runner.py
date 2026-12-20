"""Serialize CLI runs and explicit project changes, exposing bounded evidence."""
import json
import fcntl
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from .. import design_session, project_metadata, references, reviews
from ..kb import Graph
from . import recovery
from .recovery import Conflict

from ..__main__ import slug

DOCUMENTS = ('stop.md', 'spec.md', 'issues.md', '.siesta/design-review.md',
             '.siesta/requirements.md', 'verify_verdict.txt')
LIMIT = 65536
ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')


def read_text(path: Path, *, tail=False) -> str:
    try:
        with path.open('rb') as stream:
            if tail:
                stream.seek(0, 2)
                stream.seek(max(0, stream.tell() - LIMIT))
            return stream.read(LIMIT).decode('utf-8', errors='replace')
    except FileNotFoundError:
        return ''


class Desktop:
    def __init__(self, factory: Path):
        self.factory = factory.resolve()
        self.factory_lock = (self.factory / '.siesta-desktop.lock').open('a')
        try:
            fcntl.flock(self.factory_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            self.factory_lock.close()
            raise Conflict('Another desktop already owns this factory') from exc
        self.runtime = tempfile.TemporaryDirectory(prefix='siesta-desktop-')
        self.lock = threading.RLock()
        self.process = None
        self.run = None
        self.log = None
        self.status_file = None
        self.answered_id = None
        self.finished = None
        self.user_stopped = False

    def _project(self, name):
        if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,100}', name):
            raise ValueError('Invalid project name')
        root = (self.factory / 'projects').resolve()
        project = root / name
        if project.is_symlink() or not project.resolve().is_relative_to(root):
            raise ValueError('Project must be inside this factory')
        return project

    def _file(self, project, name):
        path = project / name
        if not path.resolve().is_relative_to(project.resolve()):
            raise ValueError('Document must be inside this project')
        return path

    def _managed_project(self, project):
        return project.is_dir() and (
            (project / '.pipeline-idea').is_file()
            or ((project / '.git').is_dir() and (project / 'kb/graph.json').is_file()))

    def _active(self):
        return self.process is not None and self.process.poll() is None

    def projects(self):
        root = self.factory / 'projects'
        if not root.exists():
            return []
        result = []
        for path in sorted(root.iterdir(), key=lambda p: p.name):
            if len(result) >= 200:
                break
            if not path.is_dir() or path.is_symlink():
                continue
            try:
                project = self._project(path.name)
                result.append(self.project(project.name))
            except (ValueError, OSError, RuntimeError):
                continue
        return result

    def project(self, name):
        project = self._project(name)
        if not project.is_dir():
            raise ValueError('Project not found')
        from .. import model_selection as selections
        try:
            defaults = json.loads((self.factory / 'config' / 'models.json').read_text())
        except FileNotFoundError:
            from ..pi import ROLE
            defaults = ROLE
        selected = selections.resume_project(project) or selections.normalize_selection(
            {}, role_defaults=defaults)
        documents = []
        for document in DOCUMENTS:
            try:
                if self._file(project, document).is_file():
                    documents.append(document)
            except ValueError:
                continue
        checkpoint = read_text(self._file(project, '.pipeline-checkpoint')).strip()
        block = None
        if checkpoint in design_session.RETRY_CHECKPOINTS:
            try:
                block = design_session.blocked_review(project)
            except RuntimeError:
                pass  # Keep inspection and normal CLI diagnostics available.
        return {
            'name': name,
            'display_name': project_metadata.read_name(project, name),
            'idea': read_text(self._file(project, '.pipeline-idea')).strip(),
            'checkpoint': checkpoint,
            'resumable': self._managed_project(project),
            'design_block': block,
            'verdict': read_text(self._file(project, 'verify_verdict.txt')).strip(),
            'stopped': self._file(project, 'stop.md').exists(),
            'stop_revision': recovery.stop_revision(project),
            'documents': documents,
            'model_selection': selected,
            'review_policy': reviews.project_policy(project),
        }

    def document(self, name, document):
        if document not in DOCUMENTS:
            raise ValueError('Unknown document')
        path = self._file(self._project(name), document)
        if not path.is_file():
            raise ValueError('Document not found')
        return read_text(path)

    def _idle_project(self, name):
        if self._active():
            raise Conflict('Wait for the active run to finish before changing a project')
        project = self._project(name)
        if not self._managed_project(project):
            raise ValueError('Project not found')
        return project

    def editable_design(self, name):
        with self.lock:
            return recovery.editable_design(self._idle_project(name))

    def correct_design(self, name, revision, spec, plan):
        with self.lock:
            return recovery.correct_design(self._idle_project(name), revision, spec, plan)

    def resolve_stop(self, name, revision):
        with self.lock:
            recovery.resolve_stop(self._idle_project(name), revision)
            return self.project(name)

    def _knowledge_graph(self, scope, project=None):
        if scope == 'global' and project is None:
            path = self.factory / 'kb/global-graph.json'
            seed = self.factory / 'kb/global-seed.json'
        elif scope == 'project' and isinstance(project, str):
            root = self._project(project)
            if not root.is_dir():
                raise ValueError('Project not found')
            path = self._file(root, 'kb/graph.json')
            if not path.is_file():
                raise ValueError('Project KB not found')
            seed = None
        else:
            raise ValueError('Choose a global or project KB')
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError('KB path cannot be a symlink')
        return Graph(path, seed=seed)

    def knowledge(self, scope, project=None, query='', type_=None, offset=0):
        if not isinstance(query, str) or len(query) > 200:
            raise ValueError('Search must be at most 200 characters')
        if type_ is not None and (not isinstance(type_, str)
                                  or not re.fullmatch(r'[a-z_]{1,40}', type_)):
            raise ValueError('Invalid KB type')
        if type(offset) is not int or not 0 <= offset <= 100000:
            raise ValueError('Invalid KB offset')
        nodes = self._knowledge_graph(scope, project).query(type_=type_, summary_only=False)
        if query:
            needle = query.casefold()
            nodes = [node for node in nodes if needle in node['summary'].casefold()
                     or needle in node['type'].casefold()
                     or needle in node['detail'].casefold()]
        nodes.reverse()
        return {'nodes': [{key: node[key] for key in ('id', 'type', 'summary', 'created_at')}
                          for node in nodes[offset:offset + 100]],
                'total': len(nodes), 'offset': offset}

    def knowledge_item(self, scope, node_id, project=None):
        if not isinstance(node_id, str) or not re.fullmatch(r'n[0-9]+_[0-9]+', node_id):
            raise ValueError('Invalid KB node')
        graph = self._knowledge_graph(scope, project)
        node = graph.get(node_id)
        if node is None:
            raise ValueError('KB node not found')
        result = dict(node)
        if len(result.get('detail', '')) > LIMIT:
            result['detail'] = result['detail'][:LIMIT]
            result['truncated'] = True
        names = {item['id']: item['summary'] for item in graph.data['nodes']}
        relations = []
        for edge in graph.data['edges']:
            outgoing = edge['from'] == node_id
            if not outgoing and edge['to'] != node_id:
                continue
            neighbor = edge['to'] if outgoing else edge['from']
            relations.append({'type': edge['type'],
                              'direction': 'out' if outgoing else 'in',
                              'id': neighbor,
                              'summary': names.get(neighbor, '(missing node)')})
            if len(relations) == 100:
                break
        result['relations'] = relations
        return result

    def add_reference(self, summary, detail):
        with self.lock:
            if self._active():
                raise Conflict('Wait for the active project before editing the KB')
            graph = self._knowledge_graph('global')
            node_id = references.add(graph, summary, detail)
            return graph.get(node_id)

    def rename_project(self, name, display_name):
        with self.lock:
            if self._active():
                raise Conflict('Wait for the active project before editing a name')
            project = self._project(name)
            if not self._managed_project(project):
                raise ValueError('Project not found')
            project_metadata.write_name(project, display_name)
            return self.project(name)

    def delete_project(self, name, confirmation):
        with self.lock:
            if self._active():
                raise Conflict('Wait for the active project before deleting')
            project = self._project(name)
            if not self._managed_project(project):
                raise ValueError('Project not found')
            if confirmation != name:
                raise Conflict('Confirm the exact project identifier before deleting')
            trash = self.factory / 'projects/.trash'
            if trash.is_symlink():
                raise ValueError('Project trash cannot be a symlink')
            trash.mkdir(parents=True, exist_ok=True)
            project.rename(trash / f'{name}-{uuid.uuid4().hex}')
            return {'deleted': name}

    def start(self, idea, *, auto=False, command=None, model_selection=None,
              review_policy=None, display_name=None, project=None, retry_design=None):
        if retry_design is not None and (not project or not isinstance(retry_design, str)
                                         or not retry_design or command is not None):
            raise ValueError('Choose a blocked design review in an existing project')
        if project is not None:
            project_path = self._project(project)
            if not self._managed_project(project_path):
                raise ValueError('Project not found')
            if display_name is not None:
                raise ValueError('Rename projects from Projects before resuming')
            saved_idea = read_text(self._file(project_path, '.pipeline-idea')).strip()
            idea = saved_idea or project
        if not isinstance(idea, str) or not idea.strip() or len(idea) > 12000 or '\x00' in idea:
            raise ValueError('Describe an idea using 1–12000 characters')
        idea = idea.strip()
        name = project if project is not None else slug(idea)
        project_path = self._project(name)
        # Early canonical projects can resume their interview by idea. Imported
        # roots use --project so the CLI validates their committed identity.
        target = (['--project', str(project_path)] if project is not None
                  and (retry_design or not saved_idea or name != slug(idea)) else ['--', idea])
        if not isinstance(auto, bool):
            raise ValueError('auto must be a boolean')
        if review_policy is not None and review_policy not in ('normal', 'deep'):
            raise ValueError('review policy must be normal or deep')
        if display_name is not None:
            display_name = project_metadata.validate_name(display_name)
        selection_file = None
        if model_selection is not None:
            if command is not None:
                raise ValueError('model selection requires the Siesta CLI runner')
            try:
                from .. import model_selection as selections
                defaults = json.loads((self.factory / 'config' / 'models.json').read_text())
                existing = selections.resume_project(project_path)
                normalized = selections.from_overrides(model_selection,
                                                       role_defaults=(existing or {}).get(
                                                           'role_defaults', defaults))
                from ..model_catalog import catalog
                available = {row['id']: row for row in catalog(self.factory)['models']}
                previous = existing or {'phases': {}, 'agents': {}}
                routes = [route for phase, route in normalized['phases'].items()
                          if route != previous['phases'].get(phase)]
                routes.extend(
                    route for phase, agents in normalized['agents'].items()
                    for agent, route in agents.items()
                    if route != previous['agents'].get(phase, {}).get(agent))
                for route in routes:
                    entry = available.get(route['model'])
                    if (route['provider'] != 'ollama' or entry is None
                            or entry['preparation'] is not None):
                        raise ValueError(f"Model {route['model']} needs Pi/Ollama preparation")
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
                raise ValueError(f'Invalid model selection: {exc}') from exc
        with self.lock:
            if self._active():
                raise Conflict('Siesta is already working on a project')
            if project is not None and (project_path / 'stop.md').exists():
                raise Conflict('Review and resolve stop.md in Projects before resuming')
            if retry_design is not None:
                block = self.project(project)['design_block']
                if not block or block['id'] != retry_design:
                    raise Conflict('The blocked design review changed. Reopen the project.')
            idea_file = project_path / '.pipeline-idea'
            if display_name is not None and (idea_file.exists() or idea_file.is_symlink()
                                             or (project_path / '.git').exists()):
                raise Conflict('This idea already has a project; resume it from Projects')
            run_id = uuid.uuid4().hex
            run_dir = Path(self.runtime.name) / run_id
            run_dir.mkdir()
            status_file = run_dir / 'status.json'
            log = run_dir / 'console.log'
            if model_selection is not None:
                selection_file = run_dir / 'model-selection.json'
                selection_file.write_text(json.dumps({
                    'phases': normalized['phases'], 'agents': normalized['agents'],
                }))
            env = {**os.environ, 'SIESTA_FACTORY': str(self.factory),
                   'SIESTA_STATUS_FILE': str(status_file), 'PYTHONUNBUFFERED': '1',
                   'PYTHONPATH': str(Path(__file__).resolve().parents[2])
                   + os.pathsep + os.environ.get('PYTHONPATH', '')}
            args = command if command is not None else (
                [sys.executable, '-u', '-m', 'pipeline.web.worker']
                + (['--name', display_name] if display_name else [])
                + (['--model-selection', str(selection_file)] if selection_file else [])
                + (['--review-policy', review_policy] if review_policy else [])
                + (['--retry-design=' + retry_design] if retry_design else [])
                + (['--auto'] if auto else []) + target)
            with log.open('wb') as output:
                process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=output,
                                           stderr=subprocess.STDOUT, env=env,
                                           cwd=self.factory, start_new_session=True)
            if self.process is not None and self.process.stdin:
                self.process.stdin.close()
            self.process = process
            self.log, self.status_file = log, status_file
            self.answered_id, self.finished = None, None
            self.user_stopped = False
            self.run = {'id': run_id, 'project': name, 'idea': idea,
                        'started': time.time()}
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            if self.run is None:
                return {'status': 'idle'}
            state = {}
            try:
                state = json.loads(read_text(self.status_file) or '{}')
            except (ValueError, OSError):
                pass
            if not isinstance(state, dict):
                state = {}
            if state.get('project'):
                self._project(state['project'])
                self.run['project'] = state['project']
            code = self.process.poll()
            input_id = state.get('input_id')
            if input_id == self.answered_id or code is not None:
                input_id = None
            status = 'waiting' if input_id else 'running'
            resume = None
            if code is not None:
                if self.finished is None:
                    self.finished = time.time()
                try:
                    project = self.project(self.run['project'])
                except (ValueError, OSError, RuntimeError):
                    project = {}
                if project.get('resumable'):
                    resume = {key: project[key] for key in ('name', 'checkpoint', 'stopped', 'design_block')}
                status = 'incomplete'
                if self.user_stopped:
                    status = 'stopped'
                elif code != 0:
                    status = 'failed'
                elif project.get('stopped'):
                    status = 'stopped'
                elif project.get('checkpoint') == 'complete' and project.get('verdict') == 'VERIFY_PASSED':
                    status = 'complete'
            return {**self.run, 'status': status, 'resume': resume, 'phase': str(state.get('phase', '')),
                    'agent': state.get('agent'), 'model': state.get('model'),
                    'provider': state.get('provider'),
                    'model_phase': state.get('model_phase'),
                    'review': state.get('review'),
                    'tokens': state.get('tokens'), 'cost': state.get('cost'),
                    'input_id': input_id, 'returncode': code,
                    'elapsed': (self.finished or time.time()) - self.run['started'],
                    'output': ANSI.sub('', read_text(self.log, tail=True))}

    def reply(self, run_id, input_id, answer):
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 12000 or any(c in answer for c in '\r\n\x00'):
            raise ValueError('Write one nonempty line, up to 12000 characters')
        with self.lock:
            state = self.snapshot()
            if state['status'] != 'waiting' or state['id'] != run_id or state['input_id'] != input_id:
                raise Conflict('This interview question is no longer waiting for an answer')
            try:
                self.process.stdin.write((answer + '\n').encode())
                self.process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise Conflict('The interview process has ended') from exc
            self.answered_id = input_id
            return self.snapshot()

    def stop(self, run_id):
        with self.lock:
            if (not self.run or self.run['id'] != run_id or self.process is None
                    or self.process.poll() is not None):
                raise Conflict('This run is no longer active')
            self.user_stopped = True
            self._terminate()
            return self.snapshot()

    def _terminate(self):
        """Try graceful shutdown, then force it; tolerate exit between signals."""
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.process.pid, sig)
            except ProcessLookupError:
                pass
            try:
                self.process.wait(timeout=3)
                return
            except subprocess.TimeoutExpired:
                if sig == signal.SIGKILL:
                    raise

    def close(self):
        with self.lock:
            if self.process is not None:
                if self._active():
                    self._terminate()
                if self.process.stdin:
                    self.process.stdin.close()
            self.runtime.cleanup()
            if not self.factory_lock.closed:
                fcntl.flock(self.factory_lock, fcntl.LOCK_UN)
                self.factory_lock.close()

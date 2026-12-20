"""Disposable real HTTP/process fixture for browser checks, using a local Pi stub."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

from pipeline.__main__ import slug
from pipeline.web.runner import Desktop
from pipeline.web.server import make_server
from test_integration import GIT_ENV, STUB


def child(idea, display_name='', project_name=''):
    from pipeline.phases import _read_answer
    from pipeline.pi import FACTORY, phase
    project = FACTORY / 'projects' / (project_name or slug(idea))
    project.mkdir(parents=True, exist_ok=True)
    if display_name:
        from pipeline.project_metadata import write_name
        write_name(project, display_name)
    checkpoint = project / '.pipeline-checkpoint'
    if checkpoint.exists() and checkpoint.read_text() == 'complete':
        print('Completed project resumed without another interview.')
        return
    (project / '.pipeline-idea').write_text(idea)
    phase(0, 'Interview')
    time.sleep(1)
    print('What should the timer count?')
    answer = _read_answer()
    print(f'Answer received: {answer}')
    phase(3, 'Build')
    time.sleep(3)
    (project / '.siesta').mkdir(exist_ok=True)
    (project / 'spec.md').write_text('# Timer\nR1: Count seconds.\n<img src=x onerror=alert(1)>')
    (project / 'issues.md').write_text('## Issue #1: Build the timer\n')
    (project / '.siesta/requirements.md').write_text('R1 → tests/test_timer.py::test_seconds → timer.py')
    (project / 'verify_verdict.txt').write_text('VERIFY_PASSED')
    (project / '.pipeline-checkpoint').write_text('complete')
    phase(6, 'Complete')
    print('Controlled fixture finished. No model was called.')


class FixtureDesktop(Desktop):
    def start(self, idea, *, auto=False, command=None, model_selection=None,
              review_policy=None, display_name=None, project=None, retry_design=None):
        if idea.startswith('Recover '):
            # Exercise the real worker, persisted block, Git and verification.
            scenario = 'ok' if retry_design else 'design_no_summary'
            with patch.dict(os.environ, FAKE_PI_SCENARIO=scenario):
                return super().start(idea, auto=auto, project=project, display_name=display_name,
                                     review_policy=review_policy, model_selection=model_selection,
                                     retry_design=retry_design)
        return super().start(idea, auto=auto,
                             command=[sys.executable, '-u', __file__, '--child', idea,
                                      display_name or '', project or ''],
                             model_selection=model_selection,
                             review_policy=review_policy, display_name=display_name,
                             project=project)


def serve():
    with tempfile.TemporaryDirectory(prefix='siesta-browser-fixture-') as directory:
        source = Path(__file__).resolve().parents[1]
        factory = Path(directory) / 'factory'
        for name in ('agents', 'config', 'skills'):
            shutil.copytree(source / name, factory / name)
        shutil.copytree(source.parent / '.agents', factory.parent / '.agents')
        (factory / 'kb').mkdir()
        for name in ('schema.json', 'global-seed.json'):
            shutil.copyfile(source / 'kb' / name, factory / 'kb' / name)
        models = factory / 'config/models.json'
        config = json.loads(models.read_text())
        for role in ('planner', 'worker', 'consultant'):
            config[role]['model'] = f'{role}-model'
        models.write_text(json.dumps(config))
        fake_pi = factory / 'pi'
        fake_pi.write_text(STUB)
        fake_pi.chmod(0o755)
        os.environ.update(GIT_ENV, PATH=f"{factory}:{os.environ['PATH']}")
        desktop = FixtureDesktop(factory)
        server = make_server(desktop, port=0)
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
            desktop.close()


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        child(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '',
              sys.argv[4] if len(sys.argv) > 4 else '')
    else:
        serve()

"""Durable policy and evidence for reviewing a factory skill candidate."""
import hashlib
import json
import math
import os
import shutil
import tempfile
from pathlib import Path

from pipeline import agents, call_metrics, model_selection, reviews, skill_scenarios, skill_versions

CONTEXT = {'included': ['previous-skill', 'candidate-skill', 'proposal-reason',
                        'source-evidence', 'scenario-results'],
           'omitted': ['learner-conversation', 'learner-verdict', 'project-instructions']}


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def save_json(path: Path, value: dict) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise RuntimeError('Skill review evidence cannot be a symlink')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     prefix='.skill-state-', delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, indent=2, ensure_ascii=False, sort_keys=True)
        stream.write('\n')
    os.replace(temporary, path)


def compact_evaluation(report: dict) -> dict:
    if not isinstance(report, dict):
        return {'format': {'status': 'failed', 'errors': ['Missing evaluation report']}}
    summary = {}
    for stage, result in report.items():
        if not isinstance(result, dict):
            continue
        rows = result.get('scenarios', [])
        summary[stage] = {'status': result.get('status'), 'errors': result.get('errors', []),
            'scenarios': [{key: row[key] for key in ('id', 'passed', 'error') if key in row}
                          for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)]}
    return summary


def fingerprint(project, payload, source, prompt_builder):
    from pipeline.pi import ROLE
    selection = model_selection.load_project(project) or model_selection.normalize_selection(
        {}, role_defaults=ROLE)
    definitions = {}
    for name, phase in (('skill-reviewer', 'learning'), ('consultant', 'learning'),
                        ('worker', 'implementation')):
        agent = agents.AGENTS[name]
        definitions[name] = {'definition': agents.load_definition(agent),
            'tools': agent.allowed_tools, 'contexts': agent.allowed_contexts,
            'response_format': agent.response_format,
            'route': model_selection.resolve_route(selection, phase, name, agent.model_role)}
    tree, _ = skill_versions._tree_hash(source)
    return digest({'protocol': 1, 'tree': tree, 'candidate': payload['proposed_content'],
                   'prompt': prompt_builder(payload, {}), 'agents': definitions,
                   'policy': reviews.project_policy(project), 'context': CONTEXT})


def _read(path):
    if path.is_symlink():
        raise RuntimeError('Skill review evidence cannot be a symlink')
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(), object_pairs_hook=reviews._unique_object)
        if not isinstance(value, dict):
            raise ValueError('expected a review object')
        if 'version' in value:
            if (type(value['version']) is not int or value['version'] != 2
                    or not isinstance(value.get('session_id'), str)
                    or not value['session_id'].startswith('skill-')
                    or not isinstance(value.get('fingerprint'), str)):
                raise ValueError('invalid skill review summary')
        elif (not isinstance(value.get('review'), list) or len(value['review']) > 2
              or any(not isinstance(item, dict) for item in value['review'])):
            raise ValueError('invalid legacy skill review')
        return value
    except (OSError, ValueError, reviews.ReviewError) as exc:
        raise RuntimeError('Cannot read saved skill review') from exc


def _migrate(session, legacy, version):
    signature = digest(legacy)
    if session.state.get('legacy_migration', {}).get('digest') == signature:
        return
    if session.state['rounds'] and (len(session.state['rounds']) != 1
            or session.state['rounds'][0]['attempts']):
        raise RuntimeError('Legacy skill review conflicts with current evidence')
    current = session.start_round(version)
    current['legacy'] = True
    for number, report in enumerate(legacy['review'], 1):
        attempt = {'number': number, 'agent': 'skill-reviewer', 'context': CONTEXT}
        if set(report) == {'error'}:
            attempt.update(status='failed', error=report['error'])
        else:
            parsed = reviews.validate_report(report)
            attempt.update(status='report', outcome=parsed['verdict'], response=json.dumps(parsed))
            current.update(report=parsed, status='clean' if parsed['verdict'] == 'pass' else 'findings')
            current['disputes'] = {item['id']: {'status': 'uncontested'} for item in parsed['findings']}
        current['attempts'].append(attempt)
    real = legacy.get('scenarios', {}).get('real', {}).get('scenarios', [])
    if not isinstance(real, list):
        raise RuntimeError('Invalid legacy scenario usage')
    session.state['budget']['calls_used'] = len(legacy['review']) + len(real)
    session.state['legacy_migration'] = {'digest': signature, 'previous_active_seconds': 'unknown'}
    metrics = session.project / '.siesta/calls.jsonl'
    if metrics.is_symlink():
        raise RuntimeError('Legacy skill call metrics cannot be a symlink')
    if metrics.is_file():
        seconds = 0.0
        for line in metrics.read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get('agent') == 'skill-reviewer':
                elapsed = row.get('seconds')
                if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
                    raise RuntimeError('Invalid legacy skill review duration')
                seconds += elapsed
        session.state['budget']['active_seconds'] = seconds
        session.state['legacy_migration']['previous_active_seconds'] = 'recorded reviewers; scenario time unknown'
    if current['attempts'] and current['attempts'][-1]['status'] == 'failed' \
            and len(current['attempts']) >= reviews.MAX_REVIEW_ATTEMPTS:
        session.block('Legacy skill reviewer exhausted its retry')
    session._save()


def _summary(session, version):
    reports = []
    for round_ in session.state['rounds']:
        for attempt in round_['attempts']:
            reports.append(reviews.validate_report(attempt['response'])
                if attempt['status'] == 'report' else {'error': attempt.get('error', 'interrupted call')})
    return {'version': 2, 'fingerprint': version, 'session_id': session.state['review_id'],
            'status': session.state['status'], 'error': session.state.get('block_reason', ''),
            'scenarios': compact_evaluation(session.state.get('evaluation_report', {})),
            'review': reports}


def _open(project, path, version):
    saved = _read(path)
    legacy = None
    if saved and saved.get('version') == 2 and saved['fingerprint'] == version:
        identifier = saved['session_id']
        if not (project / '.siesta/reviews' / f'{identifier}.json').exists():
            raise RuntimeError('Saved skill review session is missing')
    else:
        previous = digest(saved) if saved else ''
        if saved:
            save_json(path.parent / 'history' / f'{path.stem}-{previous}.json', saved)
            if 'version' not in saved:
                legacy = saved
        identifier = 'skill-' + digest([path.stem, version, previous])[:32]
    session = reviews.ReviewSession(project, identifier,
        policy=reviews.project_policy(project), author='consultant')
    if legacy:
        _migrate(session, legacy, version)
    for round_ in session.state['rounds']:
        if round_['status'] in {'clean', 'findings'}:
            if (not round_['attempts'] or round_['attempts'][-1]['status'] != 'report'
                    or reviews.validate_report(round_['attempts'][-1].get('response')) != round_['report']):
                raise RuntimeError('Saved skill review report is incomplete')
    if session.state['status'] == 'approved':
        clean = session.state['rounds'][-session.state['policy']['clean_rounds']:]
        if (len(clean) != session.state['policy']['clean_rounds']
                or any(r['status'] != 'clean' or r.get('legacy') or r['version'] != version for r in clean)):
            raise RuntimeError('Saved skill approval lacks current clean rounds')
    save_json(path, _summary(session, version))
    return session


def _validation_call(session, label, invoke, *, route=None, metrics_path=None):
    """Budget real scenario calls before execution; retain completed outcomes."""
    calls = session.state.setdefault('validation_calls', [])
    cached = next((c for c in calls if c['label'] == label and c['status'] == 'complete'), None)
    if cached:
        return cached['result']
    session._active()
    session._charge_call()
    call = {'label': label, 'status': 'running', 'started_at': reviews._now(),
            'tokens': None, 'cost': None, **(route or {})}
    calls.append(call)
    session._save()
    try:
        result = invoke()
        call.update(status='complete', result=result)
        return result
    except BaseException as exc:
        call.update(status='failed', error=str(exc) or type(exc).__name__)
        raise
    finally:
        try:
            if metrics_path is not None:
                call['metrics'] = call_metrics.read(metrics_path)
        except (OSError, ValueError) as exc:
            # Missing/corrupt measurements cannot turn an interruption into a
            # successful callback or replace its original exception.
            call.update(metrics=None, metrics_error=str(exc))
        finally:
            within_budget = session._charge_active_time(call['started_at'])
            session._save()
        if not within_budget:
            raise reviews.ReviewError('Skill validation active-time budget exhausted')


def _evaluate(session, project, candidate_root, name, evaluator):
    cached = session.state.get('evaluation_report')
    if cached is not None:
        if digest(cached) != session.state.get('evaluation_sha256'):
            raise RuntimeError('Saved skill evaluation evidence changed')
        return cached
    if 'evaluation_sha256' in session.state:
        raise RuntimeError('Saved skill evaluation report is missing')
    suite_path = candidate_root / name / 'test_scenarios.yaml'
    if evaluator is not None:
        report = _validation_call(session, 'scenario-evaluator', lambda: evaluator(suite_path, candidate_root))
    else:
        from pipeline.pi import ROLE
        selection = model_selection.load_project(project) or model_selection.normalize_selection(
            {}, role_defaults=ROLE)
        def invoke(**kwargs):
            agent = kwargs['suite']['agent']
            phase = 'implementation' if agent == 'worker' else 'learning'
            route = {'agent': agent, 'phase': phase,
                     **model_selection.resolve_route(selection, phase, agent, agent)}
            def call():
                model_selection.save_project(kwargs['output_dir'], selection)
                response, log = skill_scenarios._default_invoker(**kwargs)
                return {'response': response, 'execution_log': log}
            return _validation_call(session, kwargs['scenario']['id'], call, route=route,
                metrics_path=kwargs['output_dir'] / '.siesta/calls.jsonl')
        report = skill_scenarios.evaluate_suite(suite_path, skills_root=candidate_root,
            real=True, output_dir=candidate_root / 'run', invoker=invoke)
    session.state.update(evaluation_report=report, evaluation_sha256=digest(report))
    session._save()
    return report


def _validated_evaluation(report, suite_path, root):
    suite = skill_scenarios.load_suite(suite_path, skills_root=root)
    expected = [item['id'] for item in suite['scenarios']]
    if (not isinstance(report, dict) or not isinstance(report.get('format'), dict)
            or report['format'].get('status') != 'passed'
            or report['format'].get('skill') != suite['skill']
            or report['format'].get('scenario_ids') != expected):
        raise ValueError('Candidate evaluation lacks the complete scenario suite')
    simulated = skill_scenarios.simulate(suite)
    for stage in ('simulated', 'real'):
        result = report.get(stage, {})
        if not isinstance(result, dict):
            raise ValueError('Candidate scenario stage is malformed: ' + stage)
        rows = result.get('scenarios', [])
        if (result.get('status') != 'passed' or not isinstance(rows, list)
                or any(not isinstance(row, dict) for row in rows)
                or [row.get('id') for row in rows] != expected
                or any(row.get('passed') is not True for row in rows)):
            raise ValueError('Candidate scenarios did not all pass: ' + stage)
        if stage == 'simulated' and simulated['status'] != 'passed':
            raise ValueError('Candidate simulated assertions fail')
        if stage == 'real':
            for scenario, row in zip(suite['scenarios'], rows):
                if not isinstance(row.get('response'), str) or not row['response'].strip():
                    raise ValueError('Real scenario response is missing')
                log = skill_scenarios._execution_log(row.get('execution_log'), scenario['id'])
                checks = skill_scenarios._run_assertions(scenario['assertions'], row['response'], log)
                if not all(check['passed'] for check in checks):
                    raise ValueError('Real scenario assertions fail: ' + scenario['id'])


def review_candidate(project, proposal_id, payload, source, *, reviewer, evaluator, prompt_builder):
    """Return durable validation; only an approved, unchanged candidate may activate."""
    folder = project / '.siesta/skill-reviews'
    if (project / '.siesta').is_symlink() or folder.is_symlink():
        raise RuntimeError('Skill review directory cannot be a symlink')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{proposal_id}.json'
    version = fingerprint(project, payload, source, prompt_builder)
    session = _open(project, path, version)
    try:
        if session.state['status'] == 'blocked':
            return _summary(session, version)
        with tempfile.TemporaryDirectory(prefix='candidate-', dir=folder) as temp:
            root = Path(temp)
            candidate = root / payload['skill']
            shutil.copytree(source, candidate)
            (candidate / 'SKILL.md').write_text(payload['proposed_content'])
            candidate_tree, _ = skill_versions._tree_hash(candidate)
            report = _evaluate(session, project, root, payload['skill'], evaluator)
            if (skill_versions._tree_hash(candidate)[0] != candidate_tree
                    or fingerprint(project, payload, source, prompt_builder) != version):
                raise RuntimeError('Skill or scenarios changed during candidate evaluation')
            _validated_evaluation(report, candidate / 'test_scenarios.yaml', root)
            prompt = prompt_builder(payload, report)
            while session.state['status'] == 'active':
                current = session.start_round(version)
                if (current.get('report') or {}).get('verdict') == 'insufficient_evidence':
                    session.block('Skill review needs evidence beyond the supplied full candidate and suite')
                    break
                number = session.begin_attempt(agent='skill-reviewer', context=CONTEXT,
                    retry_reason='reviewer_failure' if current['attempts'] else None)
                try:
                    raw = reviewer(prompt, project)
                except Exception as exc:
                    session.finish_attempt(number, error=str(exc))
                except BaseException:
                    session._charge_active_time(current['attempts'][-1]['started_at'])
                    session._save()
                    raise
                else:
                    session.finish_attempt(number, response=raw)
                if fingerprint(project, payload, source, prompt_builder) != version:
                    session._block('Skill candidate or review configuration changed during validation')
                elif current['status'] == 'findings':
                    session.block('Independent skill review rejected the proposal')
            if fingerprint(project, payload, source, prompt_builder) != version:
                session._block('Skill candidate or review configuration changed before activation')
    except (reviews.ReviewError, ValueError, RuntimeError) as exc:
        session._block(str(exc))
    finally:
        save_json(path, _summary(session, version))
    return _summary(session, version)

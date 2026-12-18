"""Independent comparison of a candidate intent with user-provided evidence."""
import hashlib
import json
import math
from pathlib import Path

from pipeline import reviews
from pipeline.files import evidence_dir

MANIFEST = {'included': ['original-request', 'explicit-human-answers',
                         'interview-transcript', 'candidate-intent'],
            'omitted': ['prior-critic-reports', 'knowledge-base', 'project-source']}


class IntentReviewError(RuntimeError):
    """The intent critic could not return a valid evidence-based decision."""


class IntentDecisionRequired(RuntimeError):
    """A new product decision must come from the user before specification."""


PROMPT = """Independently compare the candidate intent with the original request.
Do not generate a specification. The original request and explicit answers
are the evidence for what the user wants. Do not treat rejected or unconfirmed
drafts as decisions. Find omitted requirements, contradictions, or scope the
candidate added without support.

Original request:
{original}

Explicit human answers:
{answers}

Interview transcript (context only; rejected drafts are marked):
{transcript}

Candidate intent:
{candidate}

If the candidate is complete and supported, return verdict "pass" and leave it
unchanged. If existing evidence resolves an omission or contradiction, return
"revised", quote an exact substring from the original request or an explicit
answer for each correction, and provide the corrected candidate. If deciding
would require a preference not stated by the user, return "blocked" and name
the question and why the evidence cannot resolve it. A report may include both
evidence-grounded corrections and unresolved questions, but unresolved
questions always block specification generation.
A revised candidate is a proposal: Python validates it and requests a fresh
independent review before accepting it.

Return exactly one JSON object, with no prose or code fence:

For pass:
{{"version":1,"verdict":"pass","changes":[],"unresolved":[]}}

For revised:
{{"version":1,"verdict":"revised","candidate":"...","changes":[{{"id":"C1","issue":"...","evidence":"exact quote from request or answer","resolution":"..."}}],"unresolved":[]}}

For blocked:
{{"version":1,"verdict":"blocked","candidate":"...","changes":[],"unresolved":[{{"id":"U1","question":"...","reason":"...","options":["...","..."]}}]}}

Change objects have exactly id, issue, evidence, resolution. Unresolved objects
have exactly id, question, reason, options. Do not invent evidence or decide
for the user."""


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate field: {key}")
        value[key] = item
    return value


def _nonempty(value, label: str, *, limit: int = 8000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label} must be nonempty and at most {limit} characters")
    return value.strip()


def _list(value, label: str, *, maximum: int = 30) -> list:
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError(f"{label} must be a list of at most {maximum} items")
    return value


def validate_report(output: str, *, original: str, explicit_answers: list[str],
                    current_candidate: str) -> dict:
    """Parse and validate the critic contract and exact evidence quotes."""
    if not isinstance(output, str) or len(output) > 128_000:
        raise IntentReviewError("intent review report is missing or too large")
    try:
        value = json.loads(output, object_pairs_hook=_unique_object)
    except (json.JSONDecodeError, ValueError) as exc:
        raise IntentReviewError("intent review response is not valid unique-key JSON") from exc
    if not isinstance(value, dict) or type(value.get("version")) is not int \
            or value.get("version") != 1:
        raise IntentReviewError("intent review report has an invalid version or shape")
    verdict = value.get("verdict")
    evidence = [original, *explicit_answers]
    allowed_change_keys = {"id", "issue", "evidence", "resolution"}
    allowed_unresolved_keys = {"id", "question", "reason", "options"}

    def validate_changes(items) -> list[dict]:
        items = _list(items, "changes")
        seen = set()
        normalized = []
        for item in items:
            if not isinstance(item, dict) or set(item) != allowed_change_keys:
                raise IntentReviewError("each correction needs id, issue, evidence and resolution")
            identifier = _nonempty(item["id"], "correction id", limit=80)
            quote = _nonempty(item["evidence"], "evidence quote", limit=2000)
            if identifier in seen:
                raise IntentReviewError("correction IDs must be unique")
            if not any(quote in source for source in evidence):
                raise IntentReviewError("correction evidence must quote the request or an explicit answer")
            seen.add(identifier)
            normalized.append({
                "id": identifier,
                "issue": _nonempty(item["issue"], "correction issue"),
                "evidence": quote,
                "resolution": _nonempty(item["resolution"], "correction resolution"),
            })
        return normalized

    def validate_unresolved(items) -> list[dict]:
        items = _list(items, "unresolved decisions")
        seen = set()
        normalized = []
        for item in items:
            if not isinstance(item, dict) or set(item) != allowed_unresolved_keys:
                raise IntentReviewError("each unresolved decision needs id, question, reason and options")
            identifier = _nonempty(item["id"], "unresolved decision id", limit=80)
            if identifier in seen:
                raise IntentReviewError("unresolved decision IDs must be unique")
            seen.add(identifier)
            options = _list(item["options"], "decision options", maximum=8)
            if any(not isinstance(option, str) or not option.strip() or len(option) > 500
                   for option in options):
                raise IntentReviewError("decision options must be nonempty strings")
            normalized.append({
                "id": identifier,
                "question": _nonempty(item["question"], "user decision question"),
                "reason": _nonempty(item["reason"], "decision evidence gap"),
                "options": [option.strip() for option in options],
            })
        return normalized

    if verdict == "pass":
        if set(value) != {"version", "verdict", "changes", "unresolved"}:
            raise IntentReviewError("pass report has unexpected fields")
        changes = validate_changes(value["changes"])
        unresolved = validate_unresolved(value["unresolved"])
        if changes or unresolved:
            raise IntentReviewError("pass report cannot contain corrections or open decisions")
        return {"version": 1, "verdict": "pass", "candidate": current_candidate,
                "changes": [], "unresolved": []}
    if verdict not in {"revised", "blocked"} or set(value) != {
            "version", "verdict", "candidate", "changes", "unresolved"}:
        raise IntentReviewError("intent review report has an unsupported verdict or shape")
    candidate = _nonempty(value["candidate"], "reviewed candidate intent")
    changes = validate_changes(value["changes"])
    unresolved = validate_unresolved(value["unresolved"])
    if verdict == "revised":
        if not changes or unresolved or candidate == current_candidate:
            raise IntentReviewError("revised intent needs a grounded change and no unresolved decision")
    elif not unresolved:
        raise IntentReviewError("blocked intent needs at least one explicit user decision")
    return {"version": 1, "verdict": verdict, "candidate": candidate,
            "changes": changes, "unresolved": unresolved}


def _save(path: Path, value: dict) -> None:
    if path.parent.is_symlink() or path.is_symlink() or path.with_suffix(".tmp").is_symlink():
        raise IntentReviewError("intent review evidence path cannot be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def _fingerprint(project: Path, inputs: dict) -> str:
    from pipeline import agents, model_selection
    from pipeline.pi import ROLE
    agent = agents.get_agent('intent-critic', model_role='consultant',
                             context_kind='intent_review')
    selection = model_selection.load_project(project) or model_selection.normalize_selection(
        {}, role_defaults=ROLE)
    configuration = {
        'definition': agents.load_definition(agent), 'response_format': agent.response_format,
        'tools': agent.allowed_tools, 'contexts': agent.allowed_contexts,
        'route': model_selection.resolve_route(selection, 'intent_review', agent.id, agent.model_role),
        'prompt': PROMPT, 'protocol_version': 3, 'context': MANIFEST,
        'policy': reviews.project_policy(project),
    }
    return hashlib.sha256(json.dumps([inputs, configuration], sort_keys=True).encode()).hexdigest()


def _read_record(path: Path) -> dict | None:
    if path.is_symlink():
        raise IntentReviewError('intent review evidence path cannot be a symlink')
    if not path.exists():
        return None
    try:
        saved = json.loads(path.read_text(), object_pairs_hook=_unique_object)
        if not isinstance(saved, dict) or type(saved.get('version')) is not int:
            raise ValueError('invalid record')
        if saved['version'] == 1:
            attempts = saved.get('attempts')
            if (not isinstance(attempts, list) or len(attempts) > reviews.MAX_REVIEW_ATTEMPTS
                    or any(not isinstance(a, dict) or type(a.get('number')) is not int
                           or a['number'] != i + 1
                           or a.get('status') not in ('running', 'failed', 'valid')
                           or (a['status'] == 'valid' and not isinstance(a.get('response'), str))
                           for i, a in enumerate(attempts))):
                raise ValueError('invalid legacy attempts')
        elif saved['version'] != 2 or not isinstance(saved.get('session_id'), str) \
                or not saved['session_id'].startswith('intent-'):
            raise ValueError('invalid session record')
        return saved
    except (OSError, ValueError) as exc:
        raise IntentReviewError('cannot read saved intent review') from exc


def _version(fingerprint: str, candidate: str) -> str:
    return hashlib.sha256(json.dumps([fingerprint, candidate]).encode()).hexdigest()


def _common_report(report: dict) -> dict:
    findings = [{
        'id': f'correction-{i}', 'severity': 'major',
        'target': 'candidate intent: ' + change['issue'],
        'evidence': change['evidence'], 'requested_fix': change['resolution'],
    } for i, change in enumerate(report['changes'], 1)]
    findings.extend({
        'id': f'decision-{i}', 'severity': 'major', 'target': 'user intent',
        'evidence': decision['reason'], 'requested_fix': decision['question'],
    } for i, decision in enumerate(report['unresolved'], 1))
    return {'version': 1, 'verdict': 'findings' if findings else 'pass',
            'summary': 'Intent compared with the original request and explicit answers.',
            'findings': findings}


def _candidate(session, initial: str) -> str:
    candidate = initial
    for round_ in session.state['rounds']:
        if round_['status'] == 'repaired':
            candidate = round_['intent_report']['candidate']
    return candidate


def _save_record(path, record, session):
    rounds = session.state['rounds']
    report = rounds[-1].get('intent_report', {}) if rounds else {}
    status = session.state['status']
    record.update(
        status=('revised' if session.state['repairs'] else 'pass') if status == 'approved'
               else 'blocked' if report.get('unresolved')
               else 'invalid' if status == 'blocked' else 'reviewing',
        candidate_after=_candidate(session, record['candidate_before']),
        changes=[change for round_ in rounds if round_['status'] == 'repaired'
                 for change in round_['intent_report']['changes']],
        unresolved=report.get('unresolved', []),
        block_reason=session.state.get('block_reason', ''),
        # Keep the human-readable summary compatible; the common session owns usage.
        attempts=[{'number': i, 'status': 'valid' if a['status'] == 'report'
                   else 'failed' if a['status'] == 'invalid' else a['status'],
                   'response': a.get('intent_response', ''), 'error': a.get('error', '')}
                  for i, a in enumerate((a for r in rounds for a in r['attempts']), 1)])
    _save(path, record)


def _migrate(session, legacy, fingerprint, inputs):
    """Import old usage without turning an old approval into a current approval."""
    digest = hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest()
    if session.state.get('legacy_migration', {}).get('digest') == digest:
        return
    if session.state['rounds'] and (len(session.state['rounds']) != 1
            or session.state['rounds'][0]['attempts']):
        raise IntentReviewError('legacy intent migration conflicts with existing review work')
    current = session.start_round(_version(fingerprint, inputs['candidate_before']))
    current['candidate_before'] = inputs['candidate_before']
    current['legacy'] = True
    for attempt in legacy['attempts']:
        imported = dict(attempt, agent='intent-critic', context=MANIFEST,
                        status='failed', error=attempt.get('error') or 'legacy call interrupted')
        if attempt['status'] == 'valid':
            validated = validate_report(attempt['response'], original=inputs['original_request'],
                explicit_answers=inputs['explicit_answers'], current_candidate=inputs['candidate_before'])
            imported.update(status='report', intent_response=attempt['response'],
                            response=json.dumps(_common_report(validated)),
                            outcome=_common_report(validated)['verdict'])
            current.update(intent_report=validated, report=_common_report(validated))
            current['status'] = 'clean' if validated['verdict'] == 'pass' else 'findings'
            current['disputes'] = {item['id']: {'status': 'uncontested'}
                                   for item in current['report']['findings']}
        current['attempts'].append(imported)
    session.state['budget']['calls_used'] = len(legacy['attempts'])
    session.state['legacy_migration'] = {'digest': digest, 'previous_active_seconds': 'unknown'}
    metrics = session.project / '.siesta/calls.jsonl'
    if metrics.is_symlink():
        raise IntentReviewError('legacy intent metrics cannot be a symlink')
    if metrics.is_file():
        seconds = 0.0
        for line in metrics.read_text().splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get('phase') == 'intent_review':
                elapsed = row.get('seconds')
                if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
                    raise IntentReviewError('invalid legacy intent call duration')
                seconds += elapsed
        session.state['budget']['active_seconds'] = seconds
        session.state['legacy_migration']['previous_active_seconds'] = 'all recorded intent calls'
    # Even a valid old pass starts with zero clean rounds under the new protocol.
    session.state['clean_streak'] = 0
    session._save()


def _validate_session(session, inputs, fingerprint):
    """Cached approval requires the same complete reports as a fresh approval."""
    try:
        for round_ in session.state['rounds']:
            if round_['status'] not in {'clean', 'findings', 'repaired'}:
                continue
            attempt = round_['attempts'][-1]
            report = validate_report(attempt['intent_response'],
                original=inputs['original_request'], explicit_answers=inputs['explicit_answers'],
                current_candidate=round_['candidate_before'])
            common = _common_report(report)
            if (attempt['status'] != 'report' or report != round_['intent_report']
                    or reviews.validate_report(attempt['response']) != common
                    or round_['report'] != common
                    or round_['version'] != _version(fingerprint, round_['candidate_before'])
                    or (round_['status'] == 'clean' and report['verdict'] != 'pass')
                    or (round_['status'] == 'repaired' and report['verdict'] != 'revised')):
                raise ValueError('saved intent reports disagree')
        if session.state['status'] == 'approved':
            clean = session.state['rounds'][-session.state['policy']['clean_rounds']:]
            if (len(clean) != session.state['policy']['clean_rounds']
                    or any(r['status'] != 'clean' or r.get('legacy')
                           or r['version'] != session.state['approved_version'] for r in clean)):
                raise ValueError('saved intent approval lacks clean current rounds')
    except (KeyError, IndexError, TypeError, ValueError, reviews.ReviewError) as exc:
        raise IntentReviewError('saved intent review evidence is incomplete or invalid') from exc


def _open_review(path, project, inputs, fingerprint):
    saved = _read_record(path)
    legacy = None
    if saved and saved['version'] == 2 and saved.get('fingerprint') == fingerprint:
        if any(saved.get(k) != v for k, v in inputs.items()):
            raise IntentReviewError('saved intent inputs do not match their fingerprint')
        if not (project / '.siesta/reviews' / f"{saved['session_id']}.json").exists():
            raise IntentReviewError('saved intent review session is missing')
        record = saved
    else:
        digest = ''
        if saved:
            digest = hashlib.sha256(json.dumps(saved, sort_keys=True).encode()).hexdigest()
            _save(path.parent / 'intent-review-history' / f'{digest}.json', saved)
            if saved['version'] == 1 and all(saved.get(k, v) == v for k, v in inputs.items()):
                legacy = saved
        # Returning to earlier inputs requires a new review, not an old cached approval.
        identifier = hashlib.sha256((fingerprint + digest).encode()).hexdigest()[:32]
        record = {'version': 2, **inputs, 'fingerprint': fingerprint,
                  'session_id': 'intent-' + identifier}
        if legacy and legacy.get('blocker_id'):
            record['blocker_id'] = legacy['blocker_id']
    session = reviews.ReviewSession(project, record['session_id'],
                                    policy=reviews.project_policy(project), author='planner')
    if legacy:
        _migrate(session, legacy, fingerprint, inputs)
    _validate_session(session, inputs, fingerprint)
    _save_record(path, record, session)
    return record, session


def _record_blocker(path: Path, record: dict, kb, summary: str) -> None:
    if not record.get('blocker_id'):
        record['blocker_id'] = kb.node('blocker', summary, json.dumps(record, sort_keys=True))
    _save(path, record)


def _review_round(project, inputs, candidate, session, run_pi):
    current = session.state['rounds'][-1]
    current['candidate_before'] = candidate
    body = PROMPT.format(original=inputs['original_request'],
        answers='\n'.join(f'- {answer}' for answer in inputs['explicit_answers']) or '(none)',
        transcript=inputs['transcript'] or '(none)', candidate=candidate)
    body += '\nContext manifest: ' + json.dumps(MANIFEST)
    number = session.begin_attempt(agent='intent-critic', context=MANIFEST,
        retry_reason='reviewer_failure' if current['attempts'] else None)
    attempt = current['attempts'][-1]
    raw = ''
    try:
        raw = run_pi('consultant', body,
            'Review the candidate intent against the request and answers',
            tools='no', isolated=True, agent='intent-critic', context_kind='intent_review',
            cwd=project, artifact=project / '.siesta/intent-critic.txt', phase_name='intent_review')
        validated = validate_report(raw, original=inputs['original_request'],
            explicit_answers=inputs['explicit_answers'], current_candidate=candidate)
    except Exception as exc:
        reviews._preserve_response(attempt, raw)
        session.finish_attempt(number, error=str(exc))
    except BaseException:
        # Count time actually spent inside Pi, excluding the wait before a resume.
        session._charge_active_time(attempt['started_at'])
        session._save()
        raise
    else:
        attempt['intent_response'] = raw
        current['intent_report'] = validated
        session.finish_attempt(number, response=json.dumps(_common_report(validated)))


def _complete_repair(session, fingerprint, inputs):
    current = session.state['rounds'][-1]
    raw = current['attempts'][-1]['intent_response']
    report = validate_report(raw, original=inputs['original_request'],
        explicit_answers=inputs['explicit_answers'], current_candidate=current['candidate_before'])
    if report != current['intent_report'] or report['verdict'] != 'revised':
        raise IntentReviewError('saved intent correction differs from its validated proposal')
    if current['status'] == 'findings':
        session.record_repair(_version(fingerprint, report['candidate']), ['grounded_corrections'],
            evidence=f"Applied validated corrections from intent-critic round {current['number']}; "
                     'complete proposals and quotes are in its intent_report.', model_call=False)
    if not session.state['repairs'][-1]['checks_complete']:
        session.record_check('grounded_corrections',
            'Revalidated complete candidate and exact request/answer quotes.', passed=True)


def review_intent(project: Path, original: str, transcript: str, candidate: str,
                  human_confirmed: bool, kb, *, explicit_answers: list[str],
                  run_pi) -> str:
    """Return an approved intent or record why specification must stop."""
    project = Path(project)
    evidence = project / ".siesta"
    if evidence.is_symlink():
        raise IntentReviewError("intent review evidence directory cannot be a symlink")
    path = evidence_dir(project) / "intent-review.json"
    if (evidence / 'intent-critic.txt').is_symlink():
        raise IntentReviewError('intent critic output cannot be a symlink')
    if (not isinstance(explicit_answers, list) or len(explicit_answers) > 100
            or any(not isinstance(answer, str) or not answer.strip()
                   or len(answer) > 8000 for answer in explicit_answers)):
        raise IntentReviewError("explicit human answers have an invalid shape")
    answers = [answer.strip() for answer in explicit_answers]
    inputs = {'human_confirmed': human_confirmed, 'original_request': original,
              'explicit_answers': answers, 'transcript': transcript,
              'candidate_before': candidate}
    try:
        fingerprint = _fingerprint(project, inputs)
        record, session = _open_review(path, project, inputs, fingerprint)
    except (reviews.ReviewError, ValueError) as exc:
        raise IntentReviewError(str(exc)) from exc
    try:
        while session.state['status'] == 'active':
            current = session.state['rounds'][-1] if session.state['rounds'] else None
            if current and current['status'] in {'findings', 'repaired'}:
                report = current['intent_report']
                if report['unresolved']:
                    session.block('Intent review needs a user decision')
                    break
                _complete_repair(session, fingerprint, inputs)
            reviewed_candidate = _candidate(session, candidate)
            session.start_round(_version(fingerprint, reviewed_candidate))
            _review_round(project, inputs, reviewed_candidate, session, run_pi)
            if _fingerprint(project, inputs) != fingerprint:
                session._block('Intent review configuration changed during the call')
            _save_record(path, record, session)
        reviewed_candidate = _candidate(session, candidate)
        if session.state['status'] == 'approved':
            if session.state['approved_version'] != _version(fingerprint, reviewed_candidate):
                raise IntentReviewError('intent approval does not match the current candidate')
            return reviewed_candidate
        if record.get('unresolved'):
            _record_blocker(path, record, kb, 'Intent review needs user decision')
            raise IntentDecisionRequired('; '.join(item['question'] for item in record['unresolved']))
        reason = session.state.get('block_reason', 'intent review is incomplete')
        attempts = record.get('attempts', [])
        if attempts and attempts[-1].get('error'):
            reason += ': ' + attempts[-1]['error']
        raise IntentReviewError(reason)
    except (reviews.ReviewError, IntentReviewError, ValueError) as exc:
        if session.state['status'] != 'blocked':
            session._block(str(exc))
        _save_record(path, record, session)
        _record_blocker(path, record, kb, 'Intent review failed')
        raise IntentReviewError(str(exc)) from exc
    finally:
        _save_record(path, record, session)

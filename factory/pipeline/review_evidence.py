"""Validate persisted review evidence before reusing any cached decision."""
import json
import math
from pathlib import Path


def _index(project: Path) -> Path:
    from pipeline.reviews import ReviewError
    path = project / '.siesta/review-index.json'
    if (path.parent.is_symlink() or path.is_symlink() or path.with_suffix('.tmp').is_symlink()):
        raise ReviewError('review index cannot be a symlink')
    return path


def registered_reviews(project: Path) -> set[str]:
    from pipeline.reviews import ReviewError, _unique_object
    path = _index(project)
    if not path.exists():
        return set()
    try:
        value = json.loads(path.read_text(), object_pairs_hook=_unique_object)
        names = value['reviews']
        if (set(value) != {'version', 'reviews'} or type(value['version']) is not int
                or value['version'] != 1 or not isinstance(names, list)
                or any(not isinstance(name, str) or not name for name in names)
                or len(names) != len(set(names))):
            raise ValueError('invalid review index')
        return set(names)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ReviewError('saved review index is unreadable') from exc


def register(project: Path, review_id: str, names: set[str]) -> None:
    if review_id in names:
        return
    path = _index(project)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'version': 1, 'reviews': sorted(names | {review_id})}) + '\n')
    temporary.replace(path)


def validate(state: dict) -> None:
    """Check original responses, required approvals, repairs and spent calls."""
    from pipeline.reviews import MAX_REVIEW_ATTEMPTS, ReviewError, _text, validate_report
    from pipeline.review_disputes import AGENT, parse_counterevidence

    def require(condition, message):
        if not condition:
            raise ReviewError('saved review evidence: ' + message)

    try:
        minimum_calls = len(state.get('validation_calls', []))
        rounds = state['rounds']
        require(len(rounds) <= state['policy']['max_rounds'], 'round limit exceeded')
        require(len(state['repairs']) <= state['policy']['max_repairs'], 'repair limit exceeded')
        for number, round_ in enumerate(rounds, 1):
            require(round_['number'] == number, 'round sequence changed')
            attempts = round_['attempts']
            require(isinstance(attempts, list), 'reviewer attempts are missing')
            minimum_calls += len(attempts)
            disputes = round_.get('disputes', {})
            require(isinstance(disputes, dict), 'disputes must be an object')
            minimum_calls += sum(len(dispute.get('adjudication_attempts', []))
                                 for dispute in disputes.values())
            for finding_id, dispute in disputes.items():
                adjudications = dispute.get('adjudication_attempts', [])
                if dispute['status'] in {'dismissed', 'upheld'}:
                    require(bool(adjudications), 'independent adjudication history is missing')
                    decision = adjudications[-1]
                    require(decision['status'] == 'report' and decision['verdict'] == dispute['status']
                            and decision['agent'] != state['author']
                            and dispute['adjudicator'] == decision['agent']
                            and dispute['adjudication_evidence'] == decision['evidence'],
                            'adjudication does not match its independent evidence')
                if 'author_response' not in dispute:
                    require(dispute.get('adjudicator') != AGENT
                            and not any(attempt.get('agent') == AGENT for attempt in adjudications),
                            'original author counterevidence is missing')
                    continue
                require(parse_counterevidence(dispute['author_response']) == {
                    'finding_id': finding_id, 'evidence': dispute.get('counterevidence')},
                    'counterevidence differs from its original response')
                minimum_calls += 1
                require(len(adjudications) <= MAX_REVIEW_ATTEMPTS, 'adjudicator retry limit exceeded')
                if dispute['status'] in {'dismissed', 'upheld'}:
                    report = validate_report(decision.get('response'))
                    verdict = {'pass': 'dismissed', 'findings': 'upheld'}.get(report['verdict'])
                    require(verdict == dispute['status']
                            and validate_report(decision['evidence']) == report,
                            'adjudication does not match its independent response')
            if round_['status'] == 'disputed_resolved':
                require(disputes and all(item['status'] == 'dismissed' for item in disputes.values()),
                        'unresolved findings cannot open a clean round')
            if round_.get('external_decision'):
                minimum_calls += 1
            reports = round_.get('reviewer_reports', {})
            require(isinstance(reports, dict), 'specialist reports are missing')
            for agent, report in reports.items():
                history = [attempt for attempt in attempts if attempt['agent'] == agent]
                require(history and history[-1]['status'] == 'report', 'specialist response is missing')
                require(validate_report(history[-1].get('response')) == validate_report(report),
                        'specialist report differs from its original response')
            if round_['status'] != 'clean':
                continue
            require(validate_report(round_['report'])['verdict'] == 'pass', 'clean round has no passing report')
            reviewers = round_.get('reviewers', [])
            if reviewers:
                require(set(reports) == set(reviewers), 'a required specialist report is missing')
                require(all(report['verdict'] == 'pass' for report in reports.values()),
                        'a required specialist did not approve')
            else:
                require(attempts and attempts[-1]['status'] == 'report', 'original reviewer response is missing')
                require(validate_report(attempts[-1].get('response')) == round_['report'],
                        'report differs from its original response')
            if round_.get('mechanical_report') is not None:
                require(validate_report(round_['mechanical_report'])['verdict'] == 'pass',
                        'mechanical findings cannot approve a round')
            if round_.get('external_approver'):
                decision = round_.get('external_decision', {})
                require(decision.get('agent') == round_['external_approver']
                        and decision.get('approved') is True, 'external approval is missing')
                _text(decision.get('evidence'), 'external approval evidence')

        budget = state.get('budget')
        if budget is not None:
            require(type(budget['active_seconds']) in (int, float)
                    and math.isfinite(budget['active_seconds']), 'active time must be finite')
            require(budget['calls_used'] >= minimum_calls, 'budget lost recorded calls')
        if state['status'] != 'approved':
            return
        clean = rounds[-state['policy']['clean_rounds']:]
        require(len(clean) == state['policy']['clean_rounds']
                and all(round_['status'] == 'clean' and not round_.get('legacy')
                        and round_['version'] == state.get('approved_version') for round_ in clean),
                'approval needs consecutive clean rounds on the approved version')
        require(state.get('clean_streak') == len(clean), 'approval clean streak is invalid')
        if budget is not None:
            require(budget['calls_used'] <= budget['call_limit']
                    and budget['active_seconds'] < budget['active_seconds_limit'], 'approval exceeded its budget')
        for repair in state['repairs']:
            if repair.get('legacy'):
                continue
            require(repair['checks_complete'] is True and repair['affected_checks'],
                    'repair checks are incomplete')
            for check in repair['affected_checks']:
                result = repair['check_results'][check][-1]
                require(result['passed'] is True, 'a required repair check failed')
                _text(result.get('evidence'), 'repair check evidence')
    except (KeyError, TypeError, IndexError, ValueError, AttributeError) as exc:
        raise ReviewError('saved review evidence is incomplete or malformed') from exc

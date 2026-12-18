"""Independent validation and crash-recoverable activation of factory skills."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from pipeline import skill_reviews
from pipeline.skill_reviews import save_json as _save_json
from pipeline.kb import Graph
from pipeline.pi import FACTORY_SKILLS, run_pi

_SKILL_NAME = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")


def _digest(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def _replace_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".skill-candidate-", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    os.replace(temporary, path)


@contextmanager
def _activation_lock(skills_dir: Path):
    state = skills_dir.parent / ".runtime" / "skill-history"
    if state.parent.is_symlink() or state.is_symlink() or (state / '.lock').is_symlink():
        raise RuntimeError('Skill activation history cannot be a symlink')
    state.mkdir(parents=True, exist_ok=True)
    with (state / ".lock").open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield state
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _recover(skills_dir: Path, state: Path, graph: Graph) -> None:
    """Finish a committed swap or roll back an interrupted one."""
    for journal in state.glob("*/journal.json"):
        if journal.is_symlink() or journal.parent.is_symlink():
            raise RuntimeError('Skill activation journal cannot be a symlink')
        data = json.loads(journal.read_text())
        name = data["skill"]
        if not isinstance(name, str) or not _SKILL_NAME.fullmatch(name):
            raise RuntimeError("Invalid skill activation journal")
        active = skills_dir / name / "SKILL.md"
        if active.is_symlink() or active.parent.is_symlink():
            raise RuntimeError('Skill activation target cannot be a symlink')
        node = graph.get(data["proposal_id"])
        payload = json.loads(node["detail"]) if node else {}
        content = active.read_text() if active.is_file() else ""
        if payload.get("status") == "active" and _digest(content) == data["candidate_sha256"]:
            journal.unlink()
            continue
        if content != data['previous_content'] and _digest(content) != data['candidate_sha256']:
            raise RuntimeError('Skill activation recovery found an unrelated active version')
        if data["previous_exists"]:
            _replace_text(active, data["previous_content"])
        elif active.exists():
            active.unlink()
        journal.unlink()


def _review_prompt(payload: dict, scenario_report: dict) -> str:
    evidence = {key: value for key, value in payload['evidence'].items()
                if key not in {'learner_output', 'learner_verdict'}}
    return (
        "Independently review this factory skill proposal. The learner is the "
        "author; its claims are untrusted. Compare the full previous and candidate "
        "texts with the recorded evidence. Check that verification gates, tool "
        "boundaries and protocol examples remain sound. Return exactly one JSON "
        "object with version, verdict, summary and findings following the "
        "structured review contract. Version is 1; verdict is pass, findings or "
        "insufficient_evidence. Findings have exactly id, severity (critical, major, "
        "minor or info), target, evidence and requested_fix. A pass or "
        "insufficient_evidence has no findings.\n\n"
        f"Skill: {payload['skill']}\nReason: {payload['reason']}\n"
        f"Evidence: {json.dumps(evidence, ensure_ascii=False)}\n"
        f"Scenario validation: {json.dumps(scenario_report, ensure_ascii=False)}\n"
        f"Previous skill:\n{payload['previous_content']}\n"
        f"Candidate skill:\n{payload['proposed_content']}\n"
        f"Context manifest: {json.dumps(skill_reviews.CONTEXT)}\n"
    )


def _default_reviewer(prompt: str, project: Path) -> str:
    return run_pi("consultant", prompt, "Review factory skill proposal",
                  cwd=project, tools="no", isolated=True, agent="skill-reviewer",
                  context_kind="learning", phase_name="learning")


def review_and_activate(proposal_ids: list[str], graph: Graph, *, project: Path,
                        skills_dir: Path = FACTORY_SKILLS, reviewer=None,
                        evaluator=None) -> dict[str, str]:
    """Review new proposals and activate only those with independent, real evidence.

    A failed call, missing suite or failed scenario leaves the candidate pending.
    Existing project snapshots are untouched, so activation affects future runs.
    """
    project, skills_dir = Path(project), Path(skills_dir)
    if skills_dir.is_symlink():
        raise RuntimeError('Factory skills directory cannot be a symlink')
    outcomes = {}
    with _activation_lock(skills_dir) as state:
        _recover(skills_dir, state, graph)
        for proposal_id in proposal_ids:
            if not isinstance(proposal_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', proposal_id):
                raise ValueError('Invalid skill proposal identifier')
            node = graph.get(proposal_id)
            if node is None or node["type"] != "skill_proposal":
                raise ValueError(f"Unknown skill proposal: {proposal_id}")
            payload = json.loads(node["detail"])
            if payload.get("status") != "pending":
                outcomes[proposal_id] = payload.get("status", "invalid")
                continue
            name = payload["skill"]
            if (payload.get("scope") != "factory" or not isinstance(name, str)
                    or not _SKILL_NAME.fullmatch(name)):
                raise ValueError("Skill proposal is outside the factory namespace")
            active = skills_dir / name / "SKILL.md"
            if active.is_symlink() or active.parent.is_symlink():
                raise RuntimeError("Factory skill path cannot be a symlink")
            previous = active.read_text() if active.is_file() else ""
            if previous != payload["previous_content"]:
                outcomes[proposal_id] = "conflict"
                payload["activation_error"] = "active skill changed since proposal"
                graph.update_detail(proposal_id, json.dumps(payload, ensure_ascii=False))
                continue
            suite = active.parent / "test_scenarios.yaml"
            if not suite.is_file():
                outcomes[proposal_id] = "pending"
                payload["activation_error"] = "no executable scenario suite for this skill"
                graph.update_detail(proposal_id, json.dumps(payload, ensure_ascii=False))
                continue
            validation = skill_reviews.review_candidate(project, proposal_id, payload, active.parent,
                reviewer=reviewer or _default_reviewer, evaluator=evaluator, prompt_builder=_review_prompt)
            payload['validation'] = validation
            if validation['status'] != 'approved':
                payload['activation_error'] = validation['error'] or 'independent review did not approve'
                if any(report.get('verdict') == 'findings' for report in validation['review']):
                    payload['status'] = 'rejected'
                graph.update_detail(proposal_id, json.dumps(payload, ensure_ascii=False))
                outcomes[proposal_id] = payload['status']
                continue
            if (skill_reviews.fingerprint(project, payload, active.parent, _review_prompt)
                    != validation['fingerprint'] or (active.read_text() if active.is_file() else '') != previous):
                outcomes[proposal_id] = 'conflict'
                payload['activation_error'] = 'skill or configuration changed before activation'
                graph.update_detail(proposal_id, json.dumps(payload, ensure_ascii=False))
                continue
            history = state / name
            history.mkdir(parents=True, exist_ok=True)
            if previous:
                _replace_text(history / f"{_digest(previous)}.md", previous)
            journal = history / "journal.json"
            _save_json(journal, {"skill": name, "proposal_id": proposal_id,
                                 "previous_exists": active.is_file(),
                                 "previous_content": previous,
                                 "candidate_sha256": _digest(payload["proposed_content"])})
            try:
                _replace_text(active, payload["proposed_content"])
                payload["status"] = "active"
                payload["activated_at"] = datetime.now(timezone.utc).isoformat()
                payload.pop("activation_error", None)
                graph.update_detail(proposal_id, json.dumps(payload, ensure_ascii=False))
                journal.unlink()
                outcomes[proposal_id] = "active"
            except Exception:
                _recover(skills_dir, state, graph)
                raise
    return outcomes

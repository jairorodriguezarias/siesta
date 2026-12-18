"""The effective instructions, permissions and routes bound to code reviews."""
from pathlib import Path

from pipeline import agents, model_selection, reviews, skill_versions


def configuration(project: Path, phase: str, agent_ids, *, context_budget: int) -> dict:
    from pipeline.pi import ROLE
    selection = model_selection.load_project(project) or model_selection.normalize_selection({}, role_defaults=ROLE)
    contracts = {}
    for name in agent_ids:
        role = agents.AGENTS[name].model_role
        agent = agents.get_agent(name, model_role=role,
                                 context_kind='pipeline' if name == 'worker' else 'review')
        contracts[name] = {
            'definition': agents.load_definition(agent), 'tools': agent.allowed_tools,
            'contexts': agent.allowed_contexts, 'response_format': agent.response_format,
            'route': model_selection.resolve_route(selection, phase, name, role),
        }
    policy_path = Path(__file__).resolve().parents[2] / '.agents/references/definition-of-done.md'
    return {'protocol': 3, 'agents': contracts,
            'context_budget': context_budget,
            'skills': skill_versions.pin_project(project),
            'review_policy': reviews.project_policy(project),
            'definition_of_done': policy_path.read_text() if policy_path.is_file() else ''}


def require_unchanged(session, expected: str, current: str) -> None:
    if current != expected:
        reason = 'Product or review configuration changed during independent review'
        session._block(reason)
        raise reviews.ReviewError(reason)

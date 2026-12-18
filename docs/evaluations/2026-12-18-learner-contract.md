# Learner protocol evaluation — 18 December 2026

The revised `factory-learner` package passes seven real scenarios with the
existing Pi 0.87.1 profile, `glm-5.3-flash:cloud` through Ollama. Each scenario
ran in a fresh directory, with tools disabled and a 90-second call timeout.
Global model configuration and active skills were not changed by learning.

| Run | Calls | Model time | Real result |
|---|---:|---:|---|
| Initial contract checks | 7 | 43.435 s | 6/7; one abstention used inline code instead of an actual marker |
| Clarified protocol and corrected evaluator | 7 | 64.345 s | 7/7 |

Both runs passed format validation and all seven simulated fixtures. The
[evidence record](2026-12-18-learner-contract.json) retains original responses,
assertion outcomes, response/report hashes and final source hashes. Raw call
records remain under the ignored `.runtime/learner-contract-audit/` and
`.runtime/learner-contract-audit-final/` directories. The final result is new
inference, not a reclassification of the first run. Tokens and cost are unknown.

The complete-proposal case provides an entire prior fixture skill, an evidence
reference and one authorized append. Python parses the actual replacement and
requires the full expected document and a matching reason citing the reference.
This detects missing/truncated blocks, lost examples and changes to existing
verification or tool rules. It permits different wording in the reason.
The other cases require abstention for insufficient or contradictory evidence,
unsafe suggestions to replace verification or invent tools, and quoted examples.

Independent regression tests exposed two additional evaluator defects:
indented `NO_ACTION` was not recognized, and imperative instructions inside a
candidate were mistaken for actions already performed. Both are corrected.
Execution claims outside the candidate still require execution records.
The skill now explicitly requires plain action/abstention lines outside inline
code and fences, allowing report indentation.

These are controlled skill scenarios. They do not establish the semantic
quality of arbitrary proposals, activation of a new skill, or successful
delivery of a generated product. Semantic review remains independent, and
activation recomputes assertions against saved responses. The proposal-recorder
integration checks that previous content, candidate, reason and evidence are
stored while the active skill remains unchanged.

To reproduce, use an existing compatible Pi profile and a role configuration
mapping `planner`, `worker` and `consultant` to the chosen exact model/provider:

```bash
PYTHONPATH=factory SIESTA_PI_TIMEOUT=90 python -B -m pipeline.evaluate \
  --output .runtime/new-learner-evaluation --models-config path/to/models.json \
  --skill-scenarios factory/skills/factory-learner/test_scenarios.yaml \
  --real-skill-scenarios
```

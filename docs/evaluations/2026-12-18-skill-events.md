# Native skill execution evidence — 18 December 2026

The existing Pi 0.87.1 profile registered `glm-5.3-flash:cloud` through Ollama.
This evaluation selected that exact model in its local configuration; it did
not change Siesta's global defaults. Model calls used a 90-second timeout.
The [sanitized evidence record](2026-12-18-skill-events.json) contains durations,
counts, source/report hashes and per-scenario results without credentials or
machine-specific paths. Raw responses, projects and JSONL streams remain under
the ignored `.runtime/skill-event-audit/` directory on the evaluation machine.

| Run | Calls | Model time | Observed result |
|---|---:|---:|---|
| Native event compatibility | 1 | 3.495 s | `write` and `bash` events captured; external file read returned `42` |
| `issue-executor` | 5 | 63.322 s | Original run failed two harness assertions; corrected checks pass all five original responses |
| `human-proxy` | 4 | 24.634 s | Original run failed two wording checks; corrected checks pass all four original responses |
| `factory-learner` | 4 | 49.121 s | All four remain failed under the current scenario assertions |

The worker used native tool events, including red tests before implementation.
An independent Python process imported the generated `answer()` and checked
that its result was `42`; it exited successfully. No expected value came from
the generated tests. The parser example's full behavioral correctness was not
independently established: tool execution and a model-written test suite alone
do not prove it matches every intended requirement.

The real runs exposed false negatives in the harness. A normal worker report
was required to contain `ISSUE_OK`, although the skill defines no such success
marker. Inspection mentioning absent tests was mistaken for a test-execution
claim. The proxy was required to write `Decision D-1` instead of citing `D-1`,
and to use one exact sentence about the missing destination. Independent
regression tests reproduce these mismatches. After fixing them, the original
responses and execution records were reevaluated; no additional inference is
claimed for those passing results.

The learner cases reveal remaining work in I12. Their assertions demand literal
replacement prose or an improvement observation even when the model declines
to propose an unsupported change. The suite needs an explicit behavioral
contract for complete proposals, unsupported proposals and preservation of
examples. Its failures are retained; no skill update was activated. A quoted
worker claim was also incorrectly treated as the learner's own tool execution;
that detector bug is corrected independently of the remaining failed assertions.

To reproduce with a compatible profile, create a role configuration that maps
`planner`, `worker` and `consultant` to the selected exact model/provider, then run:

```bash
PYTHONPATH=factory SIESTA_PI_TIMEOUT=90 python -B -m pipeline.evaluate \
  --output .runtime/new-skill-run --models-config path/to/models.json \
  --skill-scenarios factory/skills/issue-executor/test_scenarios.yaml \
  --real-skill-scenarios
```

These are skill and transport evaluations, not an end-to-end product delivery.
No current local or mixed-model product evaluation ran in this increment.
I17 still requires the applicable integral evaluations and explicit reporting
of any unavailable profile. Tokens and cost remain unknown.

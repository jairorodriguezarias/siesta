# Testing Siesta

Run from the repository root with the Python environment described in the
[setup guide](getting-started.md) active:

```bash
cd factory
python -B -m unittest discover -s tests -v
```

The suite uses temporary directories and a fake Pi executable; it does not
need model credentials or a running Ollama server. Pytest is required because
integration tests exercise generated projects with real test subprocesses.
PyYAML is a development dependency for reading declarative factory skill
scenarios; it is not imported by the desktop frontend or normal pipeline path.

The [desktop guide](desktop.md#verification) adds the Node Snake-rule tests and
an optional Playwright check using a controlled local child process. Neither
requires live model access. Backend HTTP/process tests run in the normal suite.

## What the suite covers

- Protocol parsing, fenced examples and malformed model output.
- KB updates, seeded initialization and preservation of local knowledge.
- Planner retries, worker escalation, proxy approval and review fixes.
- Mechanical test gates, runtime smoke checks and persisted verdicts.
- Real Git commits, failed commit hooks, recovery archives and residue cleanup.
- Checkpoints, issue idempotency, incomplete resumes and completed reruns.
- Model routing, tool permissions, timeouts and context warnings.
- Full skill delivery to tool-free calls, large-prompt transport, complete proxy
  decision evidence, and skill replacement examples isolated from KB actions.
- Strict factory skill YAML suites, duplicate and unknown-field rejection,
  independent format/simulation/live results, and tool-claim checks requiring
  structured execution records.
- Isolated design review, malformed replies, changed requirements and cached approvals.
  Design sessions exercise both review policies, persisted call/time limits,
  mechanical vetoes, legacy attempt migration and interrupted repair commits.
- Requirement mappings to actual passing pytest IDs, including parametrized IDs.
- Product changes during verification, failed completion commits and legacy resume gates.
- Existing-project selection, explicit adoption, append-only iterations, repeated
  requests, immutable prior issues and evidence for old and new requirement IDs.
- Persisted review call/time budgets, model picker routes, skill activation
  recovery and legacy issue revalidation without duplicate completion nodes.
- Model-selection write failures and interrupted publication of revisions,
  approvals, checkpoints and routes; pending choices restored by CLI/desktop;
  completed-product revalidation without repeated completion or learning.
- Intent review under normal/deep policy: fresh review after corrections,
  bounded retries and repairs, active time excluding resume downtime, legacy
  migration, and missing report/session evidence. A fake-Pi CLI run checks
  autonomous closeout, correction, two clean rounds and the intent sent to spec.
- Skill activation under normal/deep policy, shared evaluation/reviewer budgets,
  legacy duration migration and cached scenario resume. Tests reject fabricated
  pass labels, empty live responses, candidate-suite mutation and missing review
  evidence, and preserve external edits during interrupted activation recovery.
- Model compatibility evidence bound to installation revision and the active Pi
  endpoint, authentication and configuration. Independent regressions cover
  text-only results, malformed evidence, changed profiles during checks and
  model-specific routes. Real local HTTP tests check credentials and redirect
  refusal; browser checks show validation state and hosted-cloud availability.
- Cached review evidence, specialist/proxy mutations during review, missing
  sessions and pointers, pinned instructions, executable modes, symlink targets,
  changed intent/decisions and migration of historical issue approvals.
  Corrupted reports, checks, budgets and deep-policy versions cannot approve.
- Active CLI checkpoints validate original review evidence and current agent
  definitions, prompts, policy and pinned skills before reusing an approval.
  Changes during QA or requirement auditing veto completion. Legacy checkpoints
  can reuse intact approval evidence without new model calls; finished projects
  preserve their historical verdict unless explicitly reopened.
- Deterministic clocks verify interrupted issue/final specialists and proxies
  retain call duration, exclude downtime and exhaust persisted time/retry limits.
- Author counterevidence through issue/final review, independent adjudication,
  partial dismissals, upheld findings, fresh normal/deep rounds and preserved
  budgets across interruptions. A CLI integration uses real Git/pytest and a
  controlled Pi executable to verify routing, completion order and resume.
- Source manifests preserve content beyond line 500, report partial character
  ranges, resist forged source headers and expand evidence only once. Issue
  diffs exclude private/ignored files, symlinks and future issue descriptions;
  effective context budgets invalidate cached approvals when changed.
- New plans require an explicit review level; design repairs and iterations
  enforce it while legacy revalidation preserves completed bodies and commits.
  Specialists and document repairs receive committed completion IDs without
  author history, and changed IDs invalidate cached design approval.

When Pi and Node are installed, the native isolation test also exercises Pi's
actual argument parser and resource loader with temporary sentinel files. It
checks global/project system-prompt inheritance and confirms that a tool-free
call's skill body survives native argument parsing even though Pi omits its
skill catalog. These checks need no model calls or account credentials. They
skip when Pi is unavailable, as in offline CI.

A passing factory suite validates the orchestrator against those scenarios.
It does not establish that a particular model can finish arbitrary projects.

When a generated project's regression suite fails, inspect its
`regression_N.log` in that project directory (`N` is the issue number). Siesta
keeps the issue pending and stops before final review, verification, completion
and project-level learning. Fix the failing test or its underlying code, then
resume the project.

## Reproducible live evaluations

With Pi, Ollama access, Git identity and pytest configured, run from the root:

```bash
PYTHONPATH=factory python -B -m pipeline.evaluate \
  --output .runtime/evaluation-1 --case sum --case slug --timeout 600
```

Choose a new output directory for each run. The evaluator copies the pipeline,
configuration, factory skills and adapted skills into an isolated factory for
each case. Learning cannot modify the working repository's skills or KB.

The two cases exercise a sum CLI and a slug CLI. Their fixed input/output checks
are maintained outside the generated project, independently of model-written
tests. A passing result requires all external checks, a `VERIFY_PASSED` verdict,
a complete checkpoint and a relaunch with no additional model calls or commits.

`results.json` records model routes, elapsed time, call count, independent
checks, resume behavior and a hash of the tested pipeline sources. Console
logs and projects remain beside it. The harness is noninteractive, so its
human-intervention count is zero. Timeouts fail the case and stop its processes.

Call counts combine the root Pi log with native metrics retained in skill
validation sessions before their temporary workspaces are removed. They count
each invocation once, including failures, rather than adding reserved review
budgets. Legacy or interrupted validation attempts without metrics make the
total unknown; `model_call_accounting` reports measured root/nested counts and
unmeasured attempts separately. Resume checks both sources for new calls or
changed evidence. Tokens and cost remain unknown.

For local, cloud or mixed profiles, pass a role configuration JSON with
`--models-config PATH` and optional phase/agent overrides with
`--model-selection PATH`. Both files are copied into each isolated case, and
the exact routes are recorded with its result. The Pi profile selected by
`PI_CODING_AGENT_DIR` must contain those exact model IDs. Record cases that
cannot be run as unexecuted; registration or installation alone does not
establish tool compatibility.

Run format and simulated checks with `python -m pipeline.evaluate`, passing
`--skill-scenarios PATH_TO_FACTORY_SKILL/test_scenarios.yaml` and a fresh
`--output` directory.

Add `--real-skill-scenarios` to invoke the configured Pi model as a separate
stage. `--models-config` and `--model-selection` also apply to these runs;
the effective routes are saved with the report and in each scenario directory.
Every scenario starts in a fresh directory, including after another case fails.
Scenario files use a strict versioned YAML schema and a fixed set of assertion
types. Simulated and real results are reported independently.

Worker scenarios collect Pi JSONL `tool_execution_start`/`tool_execution_end`
events with matching call IDs, registered tools and explicit outcomes. The raw
stream stays in the scenario's `.siesta/pi-events-*.jsonl`. Narrated events,
provider stderr, unfinished calls and failed/truncated answers cannot supply
execution evidence. Advisory scenarios keep tools disabled.

`marker_outside_fences` uses runtime line-start rules, including Markdown;
an approval mixed with rejection or a revision request fails the approval check.
`tool_claim_has_execution_evidence` detects common English action claims and
requires matching action categories. For explicit requirements use
`execution_record` with `tools`, `action_contains` and `result_contains`:
all fields must match one successful event. Failed events remain recorded with
`is_error: true` and cannot satisfy a success assertion. These checks prove
recorded execution; textual command/result matches do not prove product
correctness. Keep independent filesystem, CLI and pytest checks for that.

`worker_handoff` accepts `consult`, `approval` or `implementation`. Consultations
require unique nonempty `CONSULT`, `CONTEXT` and `CODE` fields; approval requests
require `PROXY_REQUEST` and `CONTEXT`. Text must follow each marker on its line.
Fenced examples do not fill fields or create contradictory signals. The
implementation mode rejects unresolved handoffs and explicit failure markers;
execution assertions still provide its evidence. `read_only_execution` permits
only native read/grep/find/ls records, rejecting even unsuccessful write, edit
or shell attempts. Scenario prompts state that restriction explicitly.

Learner suites support `learning_proposal` with `skill`, `content` and a
non-empty `evidence` reference list. A controlled-edit prompt supplies the prior
document and the exact authorized change. The assertion checks the parsed full
candidate and a matching improvement reason citing those references; it rejects
missing, truncated or duplicate blocks. `learning_abstention` requires a plain
`NO_ACTION` reason without real actions or replacement markers. Both ignore
quoted examples; candidate instructions are not treated as performed tool
actions. These assertions test an explicit fixture contract, not semantic
quality of arbitrary learning. Independent review remains the activation gate.

Token counts and monetary cost are **unknown**, not zero: Siesta does not
aggregate reliable provider billing totals from these interfaces. Model-call
duration is not provider billing latency.
These tiny cases establish observed behavior only, not a general success rate.
See the [completed cloud evaluation](evaluations/2026-11-02.md) and the
[agent-routing evaluation](evaluations/2026-11-02-siesta-agents.md), which
also records local and mixed runs that were blocked by their verification gates.

The final requirement gate currently needs pytest IDs. Non-Python runners can
still supply mechanical results but cannot establish requirement coverage.
Legacy acceptance lists are numbered in order; absent acceptance criteria must
be added explicitly before an active legacy project can continue.

## Validate a model profile

Follow the [local Ollama guide](ollama-local.md) to confirm served context and
native Pi tool execution. Then run a small project with explicit acceptance
criteria and tests required in every issue.

Inspect the generated project rather than relying only on the final message:

1. Confirm the printed role assignments match the intended profile.
2. Check actual file edits and successful tool events.
3. Run the generated tests independently.
4. Exercise the application and check its expected output.
5. Require a passing verification verdict, no pending issues and a
   `complete` checkpoint.
6. Relaunch the same idea and confirm that completed work is not repeated.

A process remaining alive is limited evidence. A GUI requires visual and
interaction checks; a command-line program needs meaningful inputs and output
assertions. Automated smoke detection covers supported layouts, not every
possible application.

Keep transcripts, project KBs and run artifacts local. Share only selected,
reviewed evidence that contains no credentials or private project information.

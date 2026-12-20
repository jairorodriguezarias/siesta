# Getting started

Siesta is intended for small applications that run on your computer. Start
with one observable behavior and require tests in every implementation issue.

## Install

You need Python 3.10+, Git, Bash, a Node.js version supported by Pi, and Ollama.
From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
npm install -g --ignore-scripts @earendil-works/pi-coding-agent
pi --help
ollama list
```

Configure your Git name and email so generated projects can create commits.
Keep the Python environment active while running Siesta. The runtime itself
uses the standard library; pytest checks generated Python projects.

For the [retro browser desktop](desktop.md), run
`PYTHONPATH=factory python -m pipeline.web` from the repository root and open
`http://127.0.0.1:8765`. It shares the model setup below and adds project
controls, interview input, live activity and Snake for the waiting time.

## Configure models

Edit [`factory/config/models.json`](../factory/config/models.json):

| Role | Responsibility | Committed default |
| --- | --- | --- |
| Planner | Interview, specification and plan | `glm-5.2:cloud` |
| Worker | Implementation, code review and verification | `gemma4:31b-cloud` |
| Consultant | Design/evidence review, advice, proxy and learning | `glm-5.2:cloud` |

The defaults use **Ollama Cloud**, proxied through your local Ollama daemon.
Configure access before running. Register models in Pi with their actual
context windows. For inference on your own machine, use the
[local Ollama guide](ollama-local.md).

Independent reviewers require Pi's `--no-context-files`, `--no-extensions`,
`--no-skills`, `--no-prompt-templates` and `--no-session` options. Check `pi --help`;
the live evaluation record identifies the version tested.

## Run

```bash
./factory/bin/siesta.sh 'Build a small Python CLI timer with tests'
```

Answer the interview in the terminal. Confirm the final intent with `yes`, or
type `auto` to delegate the remaining decisions. For a detailed request:

```bash
./factory/bin/siesta.sh --auto \
  'Build sum_cli.py: accept two integers, print their sum, reject invalid input. Use one issue with pytest tests.'
```

The specification records acceptance bullets such as `- R1: Print the sum of
two integers.` Three independent readers review the intent, spec, plan and
committed completed-issue IDs before
implementation. After implementation, Python reruns tests and the evidence
reviewer checks each criterion against real passing test IDs and source.

## Resume or stop

Relaunch the same command to resume. `--resume` is accepted but optional:

```bash
./factory/bin/siesta.sh --auto --resume 'the exact original idea'
```

In the desktop, choose **Resume project** in Activity after an interruption,
or select the saved project under **Projects**. Completed phases are skipped.
The same actions work after reopening the desktop.

Place `stop.md` in the generated project to stop at startup or the next issue
boundary. Read it and resolve the blocker before resuming. In Projects,
**Resolve stop…** archives an untracked marker after confirmation. Tracked
markers must be resolved in the repository. A clean stop leaves the project
unfinished.

### If phase 2b stops after a reviewer retry

Choose **Retry design review** in Activity to start a fresh review from
the saved plan. If it passes, Siesta continues to implementation. To make
a correction first, choose **Review & fix** or select the project in
**Projects**. The `phase-2` checkpoint means the plan is saved. The desktop
opens `.siesta/design-review.md` with the reviewer, effective model and
reason for each rejected attempt when available. Check `.siesta/calls.jsonl`
for process exits and timeouts.

- **Edit spec & plan** opens both complete documents. **Save & retry**
  validates coverage and dependencies, preserves acceptance criteria and
  completed issues, and commits only the changed design files to the
  project's Git history before retrying.
- **Change models** takes you to the saved model settings. Choose the
  model, then click **Apply models & retry**. Other selections are preserved.

**Design Review** (`design_review`) inherits the consultant model. An agent
override takes precedence. **Design Repair** (`design_repair`) uses the planner
by default. **Code Review** (`review`) controls a later phase.

An ordinary resume with unchanged inputs keeps an exhausted review blocked.
For an explicit fresh attempt from the terminal, use the saved project folder.

```bash
./factory/bin/siesta.sh --project factory/projects/my-project --retry-design
```

This starts a separate review with the pinned policy and its own limits.
The previous session, calls and repair history remain on disk. Leave the
project's `.siesta` folder in place. A failed retry stops again for inspection.

### Design findings and verification

Design review can repair specification and plan documents before implementation,
then commits and independently rechecks them. If its two repairs are exhausted
or a proposal is invalid, inspect `.siesta/design-review.md` and the generated
project's commit history. To retry with the project's planner after a different
repair model failed, set **Design Repair** to **Inherited** before resuming.
This keeps the other phase selections. Preserve completed issue requirements
by adding a new issue for new work. Siesta also preserves uncommitted product
changes at resume for you to review.

If requirement verification fails, inspect `.siesta/requirements.md` and
`regression_0.log`. Fix the product or its tests, commit, and resume. Changes to
a reviewed product invalidate the recorded review and verification.

## Local data

Generated projects, transcripts and learning stay under `factory/` and are
ignored by the Siesta repository. `SIESTA_FACTORY` selects another factory;
`PI_CODING_AGENT_DIR` selects an isolated Pi profile. `SIESTA_PI_TIMEOUT` bounds
each model call in seconds (default: 1200).

Changing the factory alone does not change where model inference runs. Worker
tools have your process permissions; context isolation is not an OS sandbox.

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

Place `stop.md` in the generated project to stop at startup or the next issue
boundary. Remove it before resuming. A clean stop exits successfully but does
not mean the project completed.

### If phase 2b stops after a reviewer retry

Open **Projects** and select the project. At the `phase-2` checkpoint the
desktop opens `.siesta/design-review.md` when available. It lists the reviewer,
effective model and reason for each rejected attempt. Check
`.siesta/calls.jsonl` for process exits and timeouts.

**Design Review** (`design_review`) inherits the consultant model. An agent
override takes precedence. **Design Repair** (`design_repair`) uses the planner
by default. **Code Review** (`review`) controls a later phase.

Resuming with the same documents, instructions and effective routes keeps an
exhausted review blocked. After updating the review instructions or choosing a
different working reviewer model, click **Resume** or run this command from
the Siesta repository with the saved project's folder name.

```bash
./factory/bin/siesta.sh --project factory/projects/my-project
```

Siesta reuses the interview and plan, keeps the previous evidence and runs the
design checks again. Leave the project's `.siesta` folder in place.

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

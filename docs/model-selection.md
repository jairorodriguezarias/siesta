# Model selection

Siesta keeps the committed role defaults in factory/config/models.json.
Choose project-local routes with a JSON file passed to the CLI:

~~~json
{
  "phases": {
    "interview": {"model": "qwen3:latest", "provider": "ollama"},
    "planning": {"model": "glm-5.2:cloud", "provider": "ollama"}
  },
  "agents": {
    "planning": {
      "planner": {"model": "glm-5.2:cloud", "provider": "ollama"}
    }
  }
}
~~~

Each route requires an exact model and provider. An agent route applies only to
that agent in that phase. Siesta resolves routes in this order:

1. Agent route within the selected phase.
2. Phase route.
3. The project's saved snapshot of the configured planner, worker and
   consultant routes.

The available phase keys are interview, intent_review, specification, planning,
design_review, design_repair, implementation, issue_review, review, verification,
completion, learning, iteration_specification and iteration_planning. Agent keys
are the registered agent IDs.
`review-adjudicator` uses the consultant role and can be overridden separately
for `issue_review` and `review`, just like the other independent reviewers.

Start with a selection file:

~~~bash
python3 -m pipeline --auto --model-selection local-models.json "Build a small CLI"
~~~

The effective configuration is saved in the project's ignored evidence at
.siesta/model-selection.json. Resuming without --model-selection reuses that
saved selection and its role-default snapshot. Passing a new selection file
replaces the project selection for that run. Model configuration files contain
model identifiers only; provider credentials stay in the existing Pi/Ollama
configuration.

The local desktop API accepts the same object as `model_selection` when it
starts a run. The New project screen offers one selector per phase and advanced
agent overrides. Each entry shows its Local or Cloud origin; unavailable
entries remain visible with a preparation label. An advanced route's inherited
label follows the selected phase override, then the registered agent's role.
It updates when the phase, agent or phase model changes. Project detail restores
the saved routes and lets you revise them before resuming. Active runs lock the
controls. A changed selection records a revision in ignored project evidence,
invalidates design, review and verification approvals, and reruns those gates.

Changes are recorded in `.siesta/model-selection-revisions.json`. Before a
changed route is published, Siesta saves a recoverable update in
`.siesta/model-selection-update.json`, records its revision and invalidates the
old approvals, checkpoint and verification verdict. Resume finishes an
interrupted update once, without duplicating its revision. The CLI and desktop
restore the pending choice; Pi uses only the published selection. Invalid or
conflicting evidence stops recovery and is preserved for reconciliation.

Revalidating a completed project preserves its completion identity across
interruptions and failed verification. Passing revalidation restores the
complete checkpoint without another completion commit or project-learning run.

The desktop backend also exposes `GET /api/models`. It combines the exact IDs
registered by the active Pi profile (`PI_CODING_AGENT_DIR` or Pi's default
profile), its configured Ollama inventories and the role defaults. Discovery
uses the provider's `baseUrl` and any per-model endpoint/header exceptions;
it never substitutes a different daemon when that configuration is unavailable.
Pi listing disables extensions, matching the isolated compatibility calls. The
`agent_roles` mapping exposes the registered model role of each agent so the
desktop can display the same inheritance as the Python resolver. An entry
reports origin, installation, availability, Pi registration, validation and any
preparation needed. A direct `https://ollama.com/v1` inventory is advertised and
available, not installed locally. Cloud tags in a daemon inventory remain
installed proxy tags. Pi registration alone does not prove that the model is
available or can use tools. `POST /api/models/check` with the session token and a JSON body
such as `{"model":"qwen3:latest","provider":"ollama","tools":true}` runs
an explicit compatibility check. Its native write test uses a temporary
directory, and failure never selects another model. Credentials remain in the
server's Pi/Ollama configuration. The most recent validation status is local
runtime state under `factory/.runtime/model-validations.json`.

`validation.status` distinguishes `unchecked`, `text_only`, `compatible`,
`incompatible`, `stale` and `invalid` evidence. `validated` is true only for a
current successful text and native write check. A text-only request can return
`status: compatible` for its requested check, with `tools: null`; it does not
certify tool use. The selector shows these distinctions. The write check does
not establish shell compatibility or prove that a model can complete a project.
Use the [local setup checks](ollama-local.md) and full evaluations for that.

Evidence is bound to the selected profile, resolved credentials and the
[Ollama inventory digest](https://docs.ollama.com/api/tags). Replacing weights,
changing the profile or credentials, or losing the model revision requires a
new check. A change detected during a check cannot approve the new state.
Legacy evidence without those bindings is stale. Empty, malformed or partial
evidence cannot establish compatibility, and a failed Pi turn cannot pass from
a file it left behind.

Inventory requests resolve literal and `$NAME`/`${NAME}` credentials and headers
on the server; stored `auth.json` API keys remain literal. Stored credentials
take precedence over the provider key. Shell credential commands, unsupported
authentication types and unresolved profiles remain pending preparation; GET
discovery never executes credential commands or follows HTTP redirects.

Review policy is a separate run choice: `--review-policy normal` allows 20
review calls and 60 active minutes; `--review-policy deep` allows 40 calls and
120 active minutes. The policy is fixed when the project starts and stored in
`.siesta/review-policy.json`. Waiting for user input does not use active review
time. Reviewer retries, repair calls, proxy decisions and adjudications use the
same persisted budget.

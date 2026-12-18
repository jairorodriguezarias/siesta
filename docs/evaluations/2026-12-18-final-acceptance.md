# Final cloud acceptance — 18 December 2026

The `sum` project completed with `VERIFY_PASSED`, five passing pytest IDs and
supported evidence for R1–R5. All three fixed external CLI checks passed. Four
additional independent checks passed: no arguments, one argument, three
arguments and two negative integers. Source inspection confirms a single small
implementation importing only `sys`. Resume preserved HEAD and both root and
nested call evidence, and did not repeat completion or learning.

All phases used the registered `ollama/glm-5.3-flash:cloud` route. The successful
run took 341.241 seconds and recorded **25 native invocations: 20 root and 5
nested skill scenarios**. There were no human interventions. Tokens and cost
remain unknown. The [measurement record](2026-12-18-final-acceptance.json)
contains results, exact evaluated source hashes and model selection.

Design review detected an unjustified standard review choice for the new public
CLI. Python validated and committed the planner's repair before a fresh clean
review; issue implementation then passed both specialists. Final review and
the proxy approved the product. A proposed skill update stayed pending after
its scenario evaluation failed, while the verified product retained its verdict.

The earlier run is retained as a failure: 87.195 seconds, seven calls, no
implementation. The readiness reviewer twice emitted the unsupported verdict
`fail`. The single allowed retry did not repair it. The subsequent correction
explains the fixed allowed verdicts and uses `findings` for defects, while
preserving strict parsing, isolated calls and retry limits.

The successful snapshot predates the final cached-migration correction: active
projects now recheck their saved review evidence and current configuration
before continuing. Seven real-Git regressions cover missing/corrupt evidence,
configuration changes and finished projects; all 60 migration-related tests
pass. This fresh product run did not exercise that legacy migration branch.
After the snapshot, three design-agent Markdown definitions were aligned with
the completed-issue IDs already supplied by Python, the worker retry scenario
was clarified to request a parser, and two proxy scenarios dropped an incidental
English keyword requirement. The measurement record lists these six behavioral/instruction
differences plus the updated proxy test documentation. Separate contract tests and the
[worker evaluation](2026-12-18-executor-handoff.md) cover their behavior.

A fresh native proxy evaluation passed all four scenarios with
`ollama/glm-5.3-flash:cloud`, including revision and ambiguity. Format and
simulation also passed; six regressions accept valid paraphrases and reject
quoted, contradictory or unmarked approval. Raw records remain in
`.runtime/proxy-paraphrase-acceptance/`. Model judgments remain fallible.

Local and mixed executions are **not run** for this increment. The current
catalog contains seven installed local models, but none is registered in the
active Pi profile; the only registered route is the cloud model above. This
does not establish local tool compatibility. No models were downloaded or
global profiles changed to obtain a passing result.

Raw projects, logs, journals and external-check evidence remain in ignored
`.runtime/acceptance-2026-12-18-cloud-current/` and
`.runtime/acceptance-2026-12-18-cloud-verdict/`. Native task correctness and
resume evidence are distinct from the simulated browser's route-selection
checks and from general model success-rate claims.


The final repository suite, after the migration and proxy corrections, passed
958 tests in 228.203 seconds. Snake passed 5/5 and the browser smoke test passed
during this audit, with no later UI changes. Independent review approved the
migration fix and the evaluated-source disclosures above.

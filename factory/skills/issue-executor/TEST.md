# Issue Executor Scenarios

Run the deterministic protocol and response fixtures from the repository root:

    PYTHONPATH=factory python -B -m pipeline.evaluate --output .runtime/issue-executor-scenarios --skill-scenarios factory/skills/issue-executor/test_scenarios.yaml

The suite covers implementation with recorded file and test actions,
consultation, approval requests, implementation after guidance, and a repeated
consultation that leaves the issue blocked. A report that says it ran tests
without an execution record fails the tool-evidence assertion.

`worker_handoff` checks complete, unique protocol fields and rejects conflicting
completion/failure signals; wording is free. The three unresolved handoffs also
require `read_only_execution`: their prompts permit only native read, grep,
find and ls inspection. Any shell, write or edit attempt fails that boundary,
even when the response says no implementation was added. Successful implementation
cases rely on observed file/test actions instead of a stock progress sentence.
These assertions check structure and recorded actions, not the semantic quality
of an arbitrary consultation. A required field must have text beside its marker.

The factory tests also create a temporary project, run a real pytest process,
and inspect the passing test ID persisted by Python. The end-to-end recovery
tests run the pipeline against real Git and project tests, then check that the
worker did not rewrite the specification or issue plan. Add
`--real-skill-scenarios` to collect native Pi tool events in a fresh directory
for each case. `execution_record` checks require successful file and pytest
actions; protocol handoffs use line-start markers outside fences. Raw JSONL
evidence is retained under each case's `.siesta/` directory. Real commands and
their results still need independent product checks; prose and command-name
matches alone do not prove the implementation is correct.

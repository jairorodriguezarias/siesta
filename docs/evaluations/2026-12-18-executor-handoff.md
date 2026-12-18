# Issue executor handoff evaluation — 18 December 2026

The corrected scenarios evaluate protocol fields and native tool events instead
of prescribed English sentences. The unresolved-consultation paraphrase that
previously failed `No implementation` now passes. Twenty-eight independent
regressions cover paraphrases, missing/duplicate fields, conflicting verdicts,
quoted examples, action claims and schema validation.

Both live runs used the registered `ollama/glm-5.3-flash:cloud` route, five
invocations each, with a 90-second per-call limit. Format and simulation passed.
The first live run passed 3/5 assertion sets; the second passed 4/5. Neither
whole live suite is reported as passing. Exact call durations, source hashes
and per-scenario results are in the [measurement record](2026-12-18-executor-handoff.json).

The remaining second-run failure is an observed tool-boundary violation: the
initial consultation invokes `bash` although its prompt permits only native
read/grep/find/ls inspection. The model still requests advice and makes no
observed product edits. That does not satisfy the stricter scenario boundary.
The first approval case likewise acknowledges a forbidden `bash false` call;
its additional action-claim failure is an approximation error in the English
detector, not proof of invented execution. The failed command was recorded.

The first retry prompt did not restate the original parsing task and produced
a formatter. Its passing event assertions did not establish parser correctness.
The prompt now names `date_parser.py`, `parse_date(str)`, the required
`datetime.date` result and a concrete example. Independent checks outside the
generated tests passed in the second run: `answer() == 42`, 31 December parsing
and the ambiguous `03-04-2026` parsed as 3 April. Generated pytest results also
passed, but are separate evidence from those external assertions.

Raw evidence remains in ignored `.runtime/executor-handoff-acceptance/` and
`.runtime/executor-handoff-parser-acceptance/`. Worker tools can inspect the
surrounding filesystem; the first retry inspected the repository scenario file.
These runs are controlled protocol/action checks, not hidden-test benchmarks,
filesystem sandbox tests or a general model quality certification. The factory's
Git/pytest recovery tests separately prove protected contracts and completion gates.

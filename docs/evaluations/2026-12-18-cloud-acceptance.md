# Cloud product evaluation — 18 December 2026

Two fresh `sum` CLI evaluations used Pi 0.87.1 with the existing
`glm-5.3-flash:cloud` Ollama profile. Neither established a verified delivery.
The [evidence record](2026-12-18-cloud-acceptance.json) preserves results,
source hashes, external checks, nested skill-validation counts and limitations.
The isolated factories and console logs remain under ignored `.runtime/`.

| Run | Time | Actual model calls | Outcome |
|---|---:|---:|---|
| Before design feedback | 29.845 s | 5 | Design blocked after two Markdown-fenced JSON reports |
| With design feedback | 240.717 s | 20 | Implementation and final review passed; requirement evidence vetoed completion |

The second run passed three checks maintained outside generated code/tests:
`2 3` printed `5`, `-7 2` printed `-5`, and `oops 2` exited nonzero with an
explanatory stderr message. Its generated pytest suite also passed. Completion
remained `UNVERIFIED`: the specification's structural criterion R9 required
exactly two product files, but the evidence audit lacked a repository inventory
and a passing test for that criterion. The harness therefore did not perform a
successful-delivery resume check. Passing CLI examples alone did not override
the gate.

Per-issue learning proposed an `issue-executor` change. Its five real scenarios
ran, and the unresolved-consultation case failed the literal `No implementation`
assertion despite returning the actual `CONSULT:` protocol and saying no parser
implementation was added. The proposal stayed pending. This exposes remaining
wording sensitivity in I11; it does not establish that the candidate should
activate without the other required checks.

The evaluator reported 15 root calls in the second run. Five additional skill
scenario calls are retained in the skill review's validation ledger, giving 20
actual calls. Its aggregate counter needs to include nested evaluations. Tokens
and cost are unknown. The second factory was copied before the final correction
that replaces interpolated review-error text with safe categories; its recorded
source hash identifies the evaluated revision precisely.

The catalog showed seven installed local models, none registered in the active
Pi profile. Local and mixed evaluations were not run; no models were downloaded,
global routes changed or replacement models silently selected. I17 remains open
for current-revision evaluation after the remaining acceptance gaps are fixed.

```bash
PYTHONPATH=factory python -B -m pipeline.evaluate \
  --output .runtime/new-cloud-product --models-config path/to/models.json \
  --case sum --timeout 1200
```

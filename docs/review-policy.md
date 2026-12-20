# Review policy

The shared persistence and policy layer is pipeline.reviews.ReviewSession.
It stores state in .siesta/reviews/<review-id>.json; the ignored evidence
survives project resumes and does not enter product source prompts.
`.siesta/review-index.json` records created sessions. A missing registered
session or final-review pointer blocks resume rather than granting a new
budget. Preserve these files together when backing up or restoring evidence.
Reopening a session validates its original responses, required specialist and
proxy decisions, repair checks, clean versions and recorded call consumption.
Incomplete or inconsistent evidence cannot supply a cached approval, including
during migration of historical completed issues.

## Reviewer report

A reviewer returns one JSON object with exactly these fields:

~~~json
{
  "version": 1,
  "verdict": "findings",
  "summary": "The input validation misses the empty value.",
  "findings": [
    {
      "id": "F1",
      "severity": "major",
      "target": "R2 / app.py:12",
      "evidence": "The empty input reaches the parser and raises an exception.",
      "requested_fix": "Return the documented empty result."
    }
  ]
}
~~~

The verdict is pass, findings or insufficient_evidence. Findings require a
unique ID, severity (critical, major, minor or info), requirement or location,
evidence and a requested correction. A pass cannot contain findings; an
insufficient-evidence response cannot be treated as approval.

Before each reviewer call, the pipeline records the agent and a context
manifest with included and omitted paths. An empty included list is rejected.
One failed or invalid reviewer call permits one retry. A report that asks for
more evidence can be retried once only after the manifest expands; that uses
the same retry slot. Raw valid and invalid reviewer responses are retained in
the ledger; oversized responses keep a preview, character count and SHA-256.

## Policies and repairs

| Policy | Maximum rounds | Maximum repairs | Clean rounds required | Calls | Active minutes |
|---|---:|---:|---:|---:|---:|
| Normal | 3 | 2 | 1 | 20 | 60 |
| Deep | 5 | 2 | 2 consecutive rounds on the same version | 40 | 120 |

The review ledger fixes its policy and author at creation. A repair records its
old and new version identifiers, the findings it addresses, a repair evidence
note and the checks that must run again. Each required check needs a passing
result with evidence before another review round can start. Failed check
results remain in the ledger.

The policy is chosen before a project starts with `--review-policy` or in the
desktop and saved in `.siesta/review-policy.json`. Its budget persists on
resume. Reviewer attempts, retries, worker repair calls, proxy calls and
adjudications all spend calls. Active time is measured around those calls;
waiting for user input or between runs does not spend active minutes. When a
limit is exhausted, the review blocks. Token and cost data remain unknown when
Pi does not supply trustworthy totals. Managed interruptions, including desktop
Stop and keyboard interruption, persist elapsed active time before unwinding
design, intent, issue/final, proxy and skill calls. Downtime before resume does
not consume the budget. Uncatchable process termination cannot reconstruct
unrecorded elapsed time.

Activity lists every unresolved finding that blocks the review, including
minor/info severities. Independently dismissed findings disappear from that
list; a fresh review is still required before approval.

Issue and final-review workers may dispute one finding instead of editing code
by returning only a line-start `REVIEW_COUNTEREVIDENCE:` marker followed by a
JSON object with `finding_id` and concrete `evidence`. Fenced examples do not
count; malformed, repeated, unknown or mixed edit-and-dispute responses block.

The tool-free, isolated `review-adjudicator` receives contracts, current source,
test evidence, the finding and explicit counterevidence. Final adjudication also
receives intent and decisions, excluding completion bookkeeping that contains
worker narratives. Its strict review report uses `pass` to dismiss the finding,
`findings` to uphold it, or `insufficient_evidence`. It gets one retry, shared
with context expansion; unavailable additional evidence blocks adjudication.

An upheld finding needs a tested repair. Dismissed findings are omitted from
repair feedback; other findings remain blocking. Dismissing every finding
requires a fresh normal review round, or two clean rounds for deep policy,
on the unchanged version. Final approval still requires the proxy. Disputes
consume calls and active time, but do not invent a repair when no code changed.
Author responses, independent decisions and attempt history persist on resume;
missing evidence cannot supply cached approval. Completed adjudications are
not repeated after interruption, and unfinished attempts retain their limits.
Once both repairs are spent, Python disables worker tools for any remaining
counterevidence response. If the required clean rounds no longer fit within the
policy, Python blocks before requesting another author response.

## Final product review

The final review uses two required, isolated agents: `integration-reviewer`
checks requirements and integration, and `quality-reviewer` checks concrete
code defects and quality. Each receives the approved contracts, source, test
results and an included/omitted context manifest. They do not receive author
history or informal justifications, and Pi tools are disabled for both.

Source manifests come from the actual file reads and identify omitted files or
decoded character ranges. Files have no separate line-count cutoff. Context
expansion must provide additional source or diff evidence and uses the same
single retry as a failed reviewer. The effective context budget is part of the
approval configuration; old approvals with incomplete manifests are revalidated.

Both specialists must return valid passing reports before the human-proxy can
approve. The proxy receives both reports plus intent and recorded decisions.
Proxy rejection becomes a repairable finding. A repair must preserve the
requirements, change the product version and pass the regression suite before
it is committed and reviewed again.

Review evidence and call metrics are stored in `.siesta/`. The approval is
bound to product bytes, executable modes and symlink targets, plus the review
configuration: reviewer and repair routes, definitions, permissions, policy,
pinned skills, proxy intent/decisions and the Definition of Done. Review calls
recheck that binding after each specialist and proxy response. Changes during
review block approval and preserve the changed files.
The review gate and active CLI checkpoints reuse approval only when both
fingerprints and the original evidence remain valid. Finished projects preserve
their recorded verdict unless explicitly reopened. Test results,
including a failing regression log, are shown to the specialists; final
verification still determines whether delivery is verified or `UNVERIFIED`.

## Issue review

After an issue's product tests pass, Siesta opens an independent review before
writing the completion record. The integration reviewer receives the
specification, only the active issue text, the diff from its committed base,
source and test evidence, a context manifest, and approved requirements for earlier
issues identified in the committed ledger. Later issue descriptions, worker output and informal author
history are excluded. A finding repair stays uncommitted until the issue is
approved; a rejected issue is archived and restored to its committed base.

New and pending issue bodies must declare `Review: standard` or `Review: extended`.
Standard review requires the integration reviewer. Authentication or authorization,
migrations, and public APIs or interfaces require the extended declaration;
design validation rejects a sensitive issue marked standard. Extended review
also requires the independent quality reviewer. Both modes use the project's
chosen bounded policy and rerun the product regression suite after each repair. Issue
review approval is bound to the active issue, committed base, product content,
reviewer/repair definitions and permissions, pinned skills, policy and model routes.
Historical completed issues without a declaration receive both specialists
during revalidation, preserving their immutable bodies and completion records.
Diff context applies the same privacy exclusions as source collection, including
ignored paths and old or new symlinks; the complete issue plan is excluded.
The final specialist review runs only after all implementation issues have
completed. A blocked issue remains unverified and is retried on resume;
reviewers are not asked to approve its recovered, incomplete product tree.

## Intent review

At interview closeout, `intent-critic` independently compares the original
request and explicit human answers with the candidate intent. The transcript
provides context, but rejected summaries do not count as decisions. A proposed
correction must quote an exact substring from the request or an explicit
answer. A quote must belong to one source; joining separate answers cannot
manufacture evidence. Python validates the strict report and maps corrections
and unresolved decisions to blocking findings in the common review session.
A report that needs a new user decision records a
KB blocker and stops before specification generation. Interactive confirmation
is retained as interview evidence.

Each critic attempt is saved before invocation. The project's normal or deep
policy governs rounds, repairs, clean rounds, calls and active time. A reviewer
failure gets one retry in that round; restarting identical inputs cannot reset
it. Python applies a grounded correction, repeats its validation, and submits
the corrected candidate to a fresh isolated review. Deep mode requires two
consecutive clean rounds on that same candidate. Applying the critic's proposal
consumes a repair allowance; it does not invent another model call. Prior
critic reports and justifications are excluded from subsequent review prompts.

`.siesta/intent-review.json` retains the interview evidence and a summary pointing
to its authoritative `.siesta/reviews/intent-*.json` session. Cached approval
requires complete matching reports, request, answers, transcript, candidate,
agent definition, prompt, policy and effective model route. Changed inputs or
configuration trigger revalidation and preserve the previous summary under
`.siesta/intent-review-history/`. Missing or unreadable session evidence blocks
instead of silently granting new attempts. Legacy records reserve spent calls
and attempts, retain corrections and blockers, and require fresh validation of
old approvals. Historical active time without call metrics remains unknown.

## Design review and repair

Before implementation, three tool-free agents independently check
comprehension, simplicity and implementation readiness against the approved
intent, specification, issue plan and committed completed-issue IDs. The IDs
identify immutable historical issues without exposing author history. Python
also requires every acceptance ID to appear in an issue with a nonempty
`Test strategy:` line, and checks that
dependencies refer only to earlier issues that exist. Sensitive issues must
declare extended review. The readiness reviewer checks the declared level
against actual behavior, including public CLI interfaces. It also checks that
structural requirements have a strategy for passing test evidence; manual
inspection alone cannot satisfy the final requirement gate.

Blocking findings may invoke the planner with only the approved intent, current
documents, completed-issue IDs and findings. Its JSON proposal must include
`version`, `summary`, `spec` and the complete `plan`. Version 2 allows `spec: null`
to retain the original file for plan-only corrections. A specification change
requires the complete document. Version 1 still requires both complete documents.
Python rejects changed acceptance criteria, invalid coverage or dependencies,
and edits to completed issue bodies. A valid revision is recorded, written and
committed before the three reviewers run again. Each finding in a review report
identifies severity, target, evidence and a requested fix.
Python coverage failures veto approval even when all three models report a pass.

The design gate uses the project's shared review policy and budget. Normal
permits three rounds, two repairs and one clean round; deep permits five rounds,
two repairs and requires two consecutive clean rounds on identical documents
and configuration. Each reviewer gets one retry for an invalid or failed
response. An insufficient-evidence response blocks when the complete independent
context is already supplied. Calls and active model time, including repairs,
remain charged across resumes; waiting between invocations is excluded.

The retry receives a fixed explanation of the failed check and the original
documents in a fresh call. Raw rejected responses stay out of the retry prompt.
Fenced JSON, missing summaries and contradictory verdicts fail validation.
Timeouts and nonzero Pi exits discard stdout for approval purposes, even when
it contains a complete report. The readable report lists each failed attempt
with its reviewer and the effective provider and model when available.

The common session lives in `.siesta/reviews/design-*.json`. The design index
and repair journal live in `.siesta/design-review.json`, with a readable report
beside it. A validated proposal records complete before/after documents and its
base commit before Python writes anything. Resume can finish checks after an
interrupted commit without committing again. Unknown document changes are
preserved and block recovery. Approval is tied to document bytes, agent
definitions, instructions, policy, selected routes and committed completed-issue IDs.

An ordinary resume keeps a blocked session closed. **Retry design review**
or `--project PATH --retry-design` explicitly requests a new session for
the saved block. The desktop supplies the session ID so a stale tab cannot
restart a newer review. The previous session stays in `.siesta/reviews/`,
the previous index is archived in `.siesta/design-review-history/` and the
new index records `retry_of`. The new session uses the pinned policy and a
fresh budget. It starts with no approvals and must pass all mechanical and
specialist checks again. A pending validated repair must finish through the
normal resume path first.

Legacy design records are archived and revalidated with structured reports.
Previously spent rounds, repairs and reviewer attempts remain consumed; an
exhausted or blocked legacy review does not gain another retry. Recorded design
call durations count toward the budget. Historical active time is explicitly
unknown when no call metrics exist; migration cannot reconstruct missing data.

## Skill proposal review

`skill-reviewer` receives previous and candidate text, the stated reason,
source evidence and scenario results in a fresh isolated call. Learner history
and informal verdicts are omitted explicitly. Each proposal uses the project's
common policy and budget. A failed reviewer gets one retry per round; deep
requires two consecutive clean rounds on the same candidate and configuration.
Concrete findings reject the proposal. Insufficient evidence or an exhausted
budget leaves it pending, without changing the product verification verdict.

Native scenario calls spend the same budget and use the project's selected
routes in a temporary working directory. Full responses, execution records and
completed scenarios survive interruption; only unfinished calls run again.
Python checks scenario IDs and recomputes assertions from real responses before
review. Empty output, unsupported structures, tool claims without records and
changed candidate tests cannot prove a passing evaluation. Missing authoritative
review files do not reset attempts. Summary files in `.siesta/skill-reviews/`
point to the common sessions in `.siesta/reviews/skill-*.json`.

Approval is bound to the skill tree, candidate, evidence, reviewer instructions,
definitions, policy and effective model routes. Activation rechecks that binding
before the atomic swap. The previous version remains in factory history, and
current projects retain their pinned snapshots. Interrupted swaps recover only
known previous/candidate content; an unrelated edit is preserved and requires
reconciliation. Legacy review records retain attempts and known durations;
missing historical scenario time remains unknown.

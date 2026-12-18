# Architecture

Siesta is a sequential Python pipeline around Pi. Python owns state, tests,
commits and the final verdict. Models produce documents, code or review
judgments within the tools explicitly enabled for each call.

```mermaid
flowchart TD
    Interview --> IntentReview[Independent intent review]
    IntentReview --> Spec --> Plan --> DesignReview[Independent design review]
    DesignReview --> Worker[Implement an issue]
    Worker --> Tests[Mechanical tests]
    Tests --> IssueReview[Independent issue review]
    IssueReview -->|approved| Commit[Commit completion]
    IssueReview -->|rejected| Recovery[Archive and restore base]
    Commit --> More{More issues?}
    More -->|yes| Worker
    More -->|no| Review[Code review + proxy]
    Review --> Verify[Tests + runtime smoke]
    Verify --> Evidence[Requirement evidence + drift]
    Evidence --> Result[Persist verdict]
    Commit --> Learning
    Result --> Learning
    Learning --> KB
```

## Context boundaries

The planner and worker receive relevant recorded context. Design reviewers
receive the original intent, spec, plan and committed completed-issue IDs.
Evidence reviewers receive acceptance criteria, selected source and passing
test IDs. These calls disable
Pi sessions, context files and implicit extension/skill/template loading, with
tools disabled. They do not receive the authoring conversation or KB history.
Source and diff manifests identify actual included and omitted fragments;
private and ignored files remain excluded from both channels.

At interview closeout, the tool-free intent critic compares the original
request and explicit human answers with the candidate intent. It can correct
the candidate only with quotes from that evidence. An unresolved preference is
recorded as a blocker before specification; an interactive confirmation is
retained in the interview evidence. The common review session tracks attempts,
repairs and budget. Each corrected candidate gets a fresh isolated review;
deep policy requires two clean rounds on the same version before specification.

Design review has three independent lenses: comprehension, simplicity and
implementation readiness. Python also requires every acceptance ID to map to
an issue with a test strategy and rejects forward, missing or self-dependencies.
Pending issues require an explicit review level. Historical completed bodies
stay unchanged; missing declarations receive extended revalidation.
Blocking findings can trigger up to two planner-proposed document repairs. Python
keeps acceptance criteria and completed issue bodies fixed, validates and
commits each repair, then reruns all three reviews. `design_session.py` runs
these calls through the common persisted review engine, including the deep
policy's two clean rounds and call/time budgets. Approval is cached against
exact document contents, agent definitions, review instructions, policy,
model routes and committed completion IDs. Legacy attempts remain consumed during
structured revalidation.

Review is a model judgment. It can miss defects or raise a mistaken finding.
Only Python can declare the mechanical suite successful. Evidence review adds
a requirement-level check; it cannot override failed or absent tests.

## State and recovery

- `issues.md` defines work; committed KB completion nodes are its ledger.
- `.pipeline-checkpoint` records traversed phases. Pending issues invalidate
  downstream review and verification.
- `.git/siesta-state.json` binds review approval to the relevant inputs.
- `.siesta/` holds ignored design reports, test IDs, evidence and call metrics.
- `verify_verdict.txt` persists the verdict used by completion records.

An issue is complete only after passing tests and a successful commit. Known
blocked work is archived under `.git/siesta-recovery/` before restoration.
Unknown uncommitted work at resume is preserved. The source collector excludes
ignored files, private paths, dependencies, symlinks and local evidence.

Pi calls share one bounded subprocess path. Provider diagnostics drain to a
temporary file; stdout is accepted only after a successful process exit.
Timeouts preserve partial evidence and terminate the process group.

## Learning

Project and global KBs record observations and patterns. A project pins the
factory and adapted skill contents in ignored `.siesta/` evidence and verifies
those hashes on resume. The learner records complete factory skill candidates
as pending proposals with the previous version, candidate, reason and evidence;
an independent reviewer and format, simulated and real scenarios must approve
a candidate before Python atomically activates it for future projects. The
current project keeps its pinned skill. The adapted development skills remain
repository-maintained. Learning is recorded advice, not evidence that
performance improved.

The desktop exposes global and project KB nodes and their edges. A user may add
global `reference` notes while the factory is idle. A new project copies the
current references into its own committed KB when it starts. Specification and
issue prompts use that copy; the interview still asks the user to clarify intent.
Reference context has an explicit size bound and prioritizes newer notes when
it must truncate.

Project model routes resolve agent in phase, then phase, then a saved role
default. The desktop shows Pi registration and Ollama installation separately
and checks compatibility only when requested. Review budgets and policy persist
in ignored evidence. Active legacy projects revalidate missing issue review
evidence before later issues start; completed projects retain their existing
completion and learning records.

## Source map

| Module | Owns |
| --- | --- |
| `pipeline/__main__.py` | Dispatch, resume, completion and failure records |
| `pipeline/phases.py` | Prompts, issue execution, recovery and mechanical checks |
| `pipeline/issue_reviews.py` | Independent issue review, bounded repairs and approval binding |
| `pipeline/intent_review.py` | Evidence-bound interview closeout and user-decision blockers |
| `pipeline/source_context.py` | Bounded source collection with explicit path exclusions |
| `pipeline/design.py` | Independent design and requirement evidence gates |
| `pipeline/pi.py` | Model invocation, deadlines and call metrics |
| `pipeline/repository.py` | Committed ledger, product identity and Git operations |
| `pipeline/files.py` | Source selection and local evidence directory |
| `pipeline/kb.py`, `pipeline/learn.py` | Memory and learning |
| `pipeline/evaluate.py` | Isolated live-model evaluation cases |
| `pipeline/skill_scenarios.py` | Strict YAML validation, simulated assertions and optional live skill evaluation |
| `pipeline/scenario_assertions.py` | Runtime protocol markers and matching execution evidence for skill scenarios |
| `pipeline/pi_events.py` | Final Pi JSONL answers and correlated native tool outcomes |
| `pipeline/skill_reviews.py` | Independent candidate review, persisted policy and scenario evidence |
| `pipeline/skill_activation.py` | Atomic activation, version history and interrupted-swap recovery |
| `pipeline/model_catalog.py` | Ollama/Pi model catalog and explicit compatibility checks |
| `pipeline/ollama_profile.py` | Inventory endpoints and server-only credentials from the active Pi profile |
| `pipeline/migration.py` | Legacy project pinning and completed issue revalidation |

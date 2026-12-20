"""Persistent, bounded review sessions shared by pipeline review phases."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
from pathlib import Path

from pipeline import events, review_evidence


class ReviewError(RuntimeError):
    """A review transition or report violated the review contract."""


POLICIES = {
    "normal": {"max_rounds": 3, "max_repairs": 2, "clean_rounds": 1},
    "deep": {"max_rounds": 5, "max_repairs": 2, "clean_rounds": 2},
}
BUDGETS = {
    "normal": {"call_limit": 20, "active_seconds_limit": 3600},
    "deep": {"call_limit": 40, "active_seconds_limit": 7200},
}
POLICY_FILE = ".siesta/review-policy.json"
MAX_REVIEW_ATTEMPTS = 2
MAX_STORED_RESPONSE = 256_000
REPORT_FIELDS = {"version", "verdict", "summary", "findings"}
FINDING_FIELDS = {"id", "severity", "target", "evidence", "requested_fix"}
SEVERITIES = {"critical", "major", "minor", "info"}
VERDICTS = {"pass", "findings", "insufficient_evidence"}

# A validator error can contain arbitrary model output (e.g. a severity or
# duplicate ID). Only fixed explanations may enter another prompt or the KB.
REPORT_FEEDBACK = {
    "review report is not valid JSON": "review report is not valid JSON",
    "review report exceeds 256000 characters": "review report exceeds 256000 characters",
    "review report must contain exactly version, verdict, summary, and findings":
        "invalid report fields. Include exactly version, verdict, summary, and findings",
    "unsupported review report version": "invalid version. Use the integer 1",
    "unknown review verdict": "unknown review verdict. Use pass, findings or insufficient_evidence",
    "review summary must be a nonempty string of at most 12000 characters":
        "invalid summary. Supply a nonempty string of at most 12000 characters",
    "finding id must be a nonempty string of at most 80 characters":
        "invalid finding id. Use a unique nonempty string of at most 80 characters",
    "finding requirement or location must be a nonempty string of at most 12000 characters":
        "invalid target. Identify the requirement or location in a nonempty string",
    "finding evidence must be a nonempty string of at most 12000 characters":
        "invalid evidence. Describe the observed defect in a nonempty string",
    "requested correction must be a nonempty string of at most 12000 characters":
        "invalid requested_fix. Describe the correction in a nonempty string",
    "review findings must be a list": "invalid findings. Use a JSON array",
    "each finding must contain exactly id, severity, target, evidence, and requested_fix":
        "invalid finding fields. Include exactly id, severity, target, evidence, and requested_fix",
    "duplicate finding id": "duplicate finding ID. Give each finding a unique string ID",
    "unknown finding severity": "unknown finding severity. Use critical, major, minor or info",
    "a passing report cannot contain findings": "a passing report cannot contain findings",
    "a findings report must contain at least one finding":
        "a findings report must contain at least one finding",
    "insufficient evidence must be reported without findings":
        "insufficient_evidence requires an empty findings array",
}


def agent_label(attempt: dict) -> str:
    call = attempt.get("call", {})
    if call.get("provider") and call.get("model"):
        return f"{attempt['agent']} ({call['provider']}/{call['model']})"
    return attempt["agent"]


def call_failure(call: dict) -> str | None:
    if call.get("timed_out"):
        return "Pi call timed out"
    code = call.get("returncode")
    if type(code) is int and code:
        return f"Pi returned exit status {code}"
    return None


def report_feedback(attempt: dict) -> str:
    """Describe a rejected attempt without repeating provider or reviewer text."""
    if failure := call_failure(attempt.get("call", {})):
        return failure
    if attempt["status"] == "failed":
        if attempt.get("error") == "review active-time budget exhausted":
            return "review active-time budget exhausted"
        return "reviewer execution failed"
    response = attempt.get("response")
    if not isinstance(response, str) and not attempt.get("response_chars"):
        return "reviewer returned no report"
    if isinstance(response, str) and not response.strip():
        return "reviewer returned an empty response"
    if isinstance(response, str) and response.lstrip().startswith(("```", "~~~")):
        return "review report is not valid JSON. Remove the Markdown fence and return only the object"
    category = attempt.get("error", "").partition(":")[0]
    return REPORT_FEEDBACK.get(category, "invalid report. Check every required field and its type")


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ReviewError(f"duplicate JSON field: {key}")
        value[key] = item
    return value


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def project_policy(project: Path) -> str:
    path = Path(project) / POLICY_FILE
    if path.is_symlink():
        raise ReviewError("review policy file cannot be a symlink")
    try:
        value = json.loads(path.read_text())
    except FileNotFoundError:
        return "normal"
    except (OSError, ValueError) as exc:
        raise ReviewError("saved review policy is unreadable") from exc
    if not isinstance(value, dict) or set(value) != {"policy"} or value["policy"] not in POLICIES:
        raise ReviewError("saved review policy is invalid")
    return value["policy"]


def pin_project_policy(project: Path, policy: str | None = None) -> str:
    if policy is not None and policy not in POLICIES:
        raise ReviewError(f"unknown review policy: {policy}")
    path = Path(project) / POLICY_FILE
    existing = project_policy(project)
    if path.exists():
        if policy is not None and policy != existing:
            raise ReviewError("review policy is fixed for an active project")
        return existing
    chosen = policy or "normal"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    if temporary.is_symlink():
        raise ReviewError("review policy temp file cannot be a symlink")
    temporary.write_text(json.dumps({"policy": chosen}) + "\n")
    temporary.replace(path)
    return chosen


def _text(value, label: str, *, limit: int = 12000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ReviewError(f"{label} must be a nonempty string of at most {limit} characters")
    return value.strip()


def _preserve_response(attempt: dict, response: str | None) -> None:
    if not isinstance(response, str):
        return
    if len(response) <= MAX_STORED_RESPONSE:
        attempt["response"] = response
        return
    encoded = response.encode("utf-8", errors="surrogatepass")
    attempt["response_preview"] = response[:4000]
    attempt["response_chars"] = len(response)
    attempt["response_sha256"] = hashlib.sha256(encoded).hexdigest()


def _validate_context(value) -> dict:
    if not isinstance(value, dict) or set(value) != {"included", "omitted"}:
        raise ReviewError("context manifest must contain included and omitted paths")
    result = {}
    for key in ("included", "omitted"):
        paths = value[key]
        if (not isinstance(paths, list)
                or any(not isinstance(path, str) or not path.strip() or "\x00" in path
                       for path in paths)
                or len(paths) > 1000):
            raise ReviewError(f"context manifest {key} must contain unique nonempty paths")
        normalized = [path.strip() for path in paths]
        if len(normalized) != len(set(normalized)):
            raise ReviewError(f"context manifest {key} must contain unique nonempty paths")
        result[key] = normalized
    if not result["included"]:
        raise ReviewError("review context has no included evidence")
    if set(result["included"]) & set(result["omitted"]):
        raise ReviewError("context paths cannot be both included and omitted")
    return result


def validate_report(value) -> dict:
    """Validate the reviewer's strict JSON report and return a detached value."""
    if isinstance(value, str):
        if len(value) > 256_000:
            raise ReviewError("review report exceeds 256000 characters")
        try:
            value = json.loads(value, object_pairs_hook=_unique_object)
        except (ValueError, RecursionError, ReviewError) as exc:
            raise ReviewError("review report is not valid JSON") from exc
    if not isinstance(value, dict) or set(value) != REPORT_FIELDS:
        raise ReviewError("review report must contain exactly version, verdict, summary, and findings")
    if type(value["version"]) is not int or value["version"] != 1:
        raise ReviewError("unsupported review report version")
    verdict = value["verdict"]
    if not isinstance(verdict, str) or verdict not in VERDICTS:
        raise ReviewError("unknown review verdict")
    summary = _text(value["summary"], "review summary")
    findings = value["findings"]
    if not isinstance(findings, list):
        raise ReviewError("review findings must be a list")
    normalized = []
    identifiers = set()
    for item in findings:
        if not isinstance(item, dict) or set(item) != FINDING_FIELDS:
            raise ReviewError("each finding must contain exactly id, severity, target, evidence, and requested_fix")
        identifier = _text(item["id"], "finding id", limit=80)
        if identifier in identifiers:
            raise ReviewError(f"duplicate finding id: {identifier}")
        identifiers.add(identifier)
        severity = item["severity"]
        if not isinstance(severity, str) or severity not in SEVERITIES:
            raise ReviewError(f"unknown finding severity: {severity}")
        normalized.append({
            "id": identifier,
            "severity": severity,
            "target": _text(item["target"], "finding requirement or location"),
            "evidence": _text(item["evidence"], "finding evidence"),
            "requested_fix": _text(item["requested_fix"], "requested correction"),
        })
    if verdict == "pass" and normalized:
        raise ReviewError("a passing report cannot contain findings")
    if verdict == "findings" and not normalized:
        raise ReviewError("a findings report must contain at least one finding")
    if verdict == "insufficient_evidence" and normalized:
        raise ReviewError("insufficient evidence must be reported without findings")
    return {"version": 1, "verdict": verdict, "summary": summary,
            "findings": normalized}


class ReviewSession:
    """One durable review ledger, stored under the project's ignored evidence."""

    def __init__(self, project: Path, review_id: str, *, policy: str = "normal",
                 author: str = "worker"):
        if not isinstance(review_id, str) or not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", review_id):
            raise ReviewError("invalid review identifier")
        if not isinstance(policy, str) or policy not in POLICIES:
            raise ReviewError(f"unknown review policy: {policy}")
        author = _text(author, "review author", limit=80)
        self.project = Path(project)
        self.path = self.project / ".siesta" / "reviews" / f"{review_id}.json"
        self._guard_path()
        registered = review_evidence.registered_reviews(self.project)
        if review_id in registered and not self.path.exists():
            raise ReviewError('saved review session is missing; spent limits cannot be reset')
        if self.path.exists():
            self.state = self._read()
            if self.state["review_id"] != review_id:
                raise ReviewError("saved review identifier does not match its file")
            if self.state["policy_name"] != policy or self.state["author"] != author:
                raise ReviewError("review policy and author are fixed when a review starts")
            if "budget" not in self.state:
                # Legacy review sessions retain already-spent attempts and repairs.
                calls = sum(len(round_state.get("attempts", []))
                            + sum(len(dispute.get("adjudication_attempts", []))
                                  for dispute in round_state.get("disputes", {}).values())
                            + int(bool(round_state.get("external_decision")))
                            for round_state in self.state["rounds"])
                calls += len(self.state["repairs"])
                self.state["budget"] = {**BUDGETS[policy], "calls_used": calls,
                                         "active_seconds": 0.0}
                self._save()
            budget = self.state["budget"]
            interrupted = False
            for kind in ("repair", "external"):
                if budget.pop(f"{kind}_started_at", None) is not None:
                    budget[f"{kind}_recovery_charged"] = True
                    interrupted = True
            if interrupted:
                self._save()
        else:
            self.state = {
                "version": 1,
                "review_id": review_id,
                "author": author,
                "policy_name": policy,
                "policy": {**POLICIES[policy],
                           "reviewer_retries_per_round": 1},
                "status": "active",
                "clean_streak": 0,
                "repair_count": 0,
                "rounds": [],
                "repairs": [],
                "budget": {**BUDGETS[policy], "calls_used": 0,
                           "active_seconds": 0.0},
                "created_at": _now(),
                "updated_at": _now(),
            }
            self._save()
        review_evidence.register(self.project, review_id, registered)

    def _guard_path(self) -> None:
        evidence = self.project / ".siesta"
        folder = self.path.parent
        if (evidence.is_symlink() or folder.is_symlink() or self.path.is_symlink()
                or self.path.with_suffix(".tmp").is_symlink()):
            raise ReviewError(f"review evidence path cannot be a symlink: {self.path}")

    def _read(self) -> dict:
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"),
                               object_pairs_hook=_unique_object)
        except (OSError, UnicodeError, json.JSONDecodeError, ReviewError) as exc:
            raise ReviewError(f"could not read saved review state: {self.path}") from exc
        if (not isinstance(value, dict) or type(value.get("version")) is not int
                or value.get("version") != 1
                or not isinstance(value.get("status"), str)
                or value.get("status") not in {"active", "approved", "blocked"}
                or not isinstance(value.get("rounds"), list)
                or not isinstance(value.get("repairs"), list)
                or not isinstance(value.get("policy_name"), str)
                or value.get("policy_name") not in POLICIES
                or value.get("policy") != {
                    **POLICIES.get(value.get("policy_name"), {}),
                    "reviewer_retries_per_round": 1,
                }
                or not isinstance(value.get("author"), str)
                or not value["author"].strip()
                or type(value.get("repair_count")) is not int
                or value["repair_count"] != len(value["repairs"])):
            raise ReviewError(f"invalid saved review state: {self.path}")
        budget = value.get("budget")
        if budget is not None and (not isinstance(budget, dict)
                or any(budget.get(key) != expected for key, expected in
                       BUDGETS[value["policy_name"]].items())
                or type(budget.get("calls_used")) is not int
                or budget["calls_used"] < 0
                or not isinstance(budget.get("active_seconds"), (int, float))
                or budget["active_seconds"] < 0):
            raise ReviewError(f"invalid saved review budget: {self.path}")
        review_evidence.validate(value)
        return value

    def _save(self) -> None:
        self._guard_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.state, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
        temporary.replace(self.path)
        latest = self.state["rounds"][-1] if self.state["rounds"] else {}
        findings = latest.get("report", {}) or {}
        try:
            events.update(review={
                "id": self.state["review_id"], "policy": self.state["policy_name"],
                "status": self.state["status"], "round": latest.get("number", 0),
                "findings": [{"id": item["id"], "target": item["target"]}
                             for item in findings.get("findings", [])
                             if latest.get('disputes', {}).get(item['id'], {}).get('status')
                             != 'dismissed'],
                "budget": self.state.get("budget"),
            })
        except OSError:
            pass

    def _charge_call(self) -> None:
        budget = self.state["budget"]
        if budget["calls_used"] >= budget["call_limit"]:
            self._block("review call budget exhausted")
            raise ReviewError("review call budget exhausted")
        if budget["active_seconds"] >= budget["active_seconds_limit"]:
            self._block("review active-time budget exhausted")
            raise ReviewError("review active-time budget exhausted")
        budget["calls_used"] += 1

    def _charge_active_time(self, started_at: str | None) -> bool:
        if started_at:
            elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(started_at)).total_seconds()
            self.state["budget"]["active_seconds"] += max(0.0, elapsed)
        if self.state["budget"]["active_seconds"] >= self.state["budget"]["active_seconds_limit"]:
            self._block("review active-time budget exhausted")
            return False
        return True

    def begin_repair_call(self) -> None:
        self._active()
        self._charge_call()
        self.state["budget"].pop("repair_recovery_charged", None)
        self.state["budget"]["repair_started_at"] = _now()
        self._save()

    def finish_repair_call(self) -> None:
        """Charge elapsed model time even when its proposal fails validation."""
        self._finish_budget_call('repair')

    def finish_external_call(self) -> None:
        """Charge proxy time even when no decision arrives before interruption."""
        self._finish_budget_call('external')

    def _finish_budget_call(self, kind: str) -> None:
        self._active()
        started = self.state['budget'].pop(f'{kind}_started_at', None)
        if started is None:
            raise ReviewError(f'no {kind} call is running')
        self.state['budget'][f'{kind}_recovery_charged'] = True
        within_budget = self._charge_active_time(started)
        self._save()
        if not within_budget:
            raise ReviewError('review active-time budget exhausted')

    def begin_external_call(self) -> None:
        self._active()
        self._charge_call()
        self.state["budget"].pop("external_recovery_charged", None)
        self.state["budget"]["external_started_at"] = _now()
        self._save()

    def _active(self) -> None:
        if self.state["status"] != "active":
            raise ReviewError(f"review is {self.state['status']}")

    def _block(self, reason: str) -> None:
        self.state["status"] = "blocked"
        self.state["block_reason"] = reason
        self.state["updated_at"] = _now()
        self._save()

    def block(self, reason: str) -> None:
        """Persist an external hard stop without manufacturing a review result."""
        self._active()
        self._block(_text(reason, "review block reason", limit=2000))

    def _current_round(self) -> dict:
        if not self.state["rounds"]:
            raise ReviewError("review has no open round")
        return self.state["rounds"][-1]

    def start_round(self, version: str, *,
                    reviewers: tuple[str, ...] | list[str] | None = None,
                    external_approver: str | None = None) -> dict:
        """Open a round, or return its existing state when resuming it."""
        self._active()
        version = _text(version, "reviewed version", limit=256)
        reviewer_group = None
        if reviewers is not None:
            if (not isinstance(reviewers, (tuple, list)) or not reviewers
                    or any(not isinstance(agent, str) or not agent.strip()
                           for agent in reviewers)):
                raise ReviewError("reviewer group must contain unique agent IDs")
            reviewer_group = [agent.strip() for agent in reviewers]
            if len(reviewer_group) != len(set(reviewer_group)):
                raise ReviewError("reviewer group must contain unique agent IDs")
        if external_approver is not None:
            external_approver = _text(external_approver, "external approver", limit=80)
            if reviewer_group and external_approver in reviewer_group:
                raise ReviewError("external approver must be separate from specialist reviewers")
        if self.state["rounds"]:
            previous = self._current_round()
            if previous["status"] in {
                    "reviewing", "insufficient_evidence", "awaiting_external_approval"}:
                if previous["version"] != version:
                    raise ReviewError("an open review round cannot change version")
                if (reviewer_group is not None
                        and reviewer_group != previous.get("reviewers", [])):
                    raise ReviewError("reviewer group cannot change during an open round")
                if (external_approver is not None
                        and external_approver != previous.get("external_approver")):
                    raise ReviewError("external approver cannot change during an open round")
                return previous
            if previous["status"] == "repaired":
                repair = self.state["repairs"][-1]
                if repair["post_version"] != version:
                    raise ReviewError("next round must review the repaired version")
                if not repair["checks_complete"]:
                    raise ReviewError("affected checks must be rerun before the next round")
            elif previous["status"] == "findings":
                raise ReviewError("resolve findings or evidence gaps before the next round")
            elif previous["status"] not in {"clean", "disputed_resolved"}:
                raise ReviewError("previous review round is not complete")
            elif previous["status"] == "disputed_resolved" and previous["version"] != version:
                raise ReviewError("a disputed finding must be reviewed again on the same version")
        if len(self.state["rounds"]) >= self.state["policy"]["max_rounds"]:
            self._block("maximum review rounds exhausted")
            raise ReviewError("maximum review rounds exhausted")
        previous = self.state["rounds"][-1] if self.state["rounds"] else None
        if not previous or previous["version"] != version:
            self.state["clean_streak"] = 0
        round_state = {
            "number": len(self.state["rounds"]) + 1,
            "version": version,
            "status": "reviewing",
            "attempts": [],
            "report": None,
            "disputes": {},
            "reviewers": reviewer_group or [],
            "reviewer_reports": {},
            "external_approver": external_approver,
            "opened_at": _now(),
        }
        self.state["rounds"].append(round_state)
        self.state["updated_at"] = _now()
        self._save()
        return round_state

    def begin_attempt(self, *, agent: str, context: dict,
                      retry_reason: str | None = None) -> int:
        """Persist a reviewer attempt before invoking the external model."""
        self._active()
        current = self._current_round()
        if current["status"] not in {"reviewing", "insufficient_evidence"}:
            raise ReviewError("review round is not accepting reviewer attempts")
        agent = _text(agent, "reviewer identity", limit=80)
        if agent == self.state["author"]:
            raise ReviewError("reviewer must be independent of the author")
        if current["reviewers"] and agent not in current["reviewers"]:
            raise ReviewError(f"agent is not required for this review: {agent}")
        manifest = _validate_context(context)
        attempts = current["attempts"]
        if attempts and attempts[-1]["status"] == "running":
            attempts[-1]["status"] = "failed"
            attempts[-1]["error"] = "reviewer call did not finish before resume"
            attempts[-1]["finished_at"] = _now()
            self._save()
        agent_attempts = [item for item in attempts if item["agent"] == agent]
        if not agent_attempts:
            if retry_reason is not None:
                raise ReviewError("the first reviewer attempt cannot be a retry")
        else:
            previous = agent_attempts[-1]
            expected = ("expanded_context" if previous.get("outcome") == "insufficient_evidence"
                        else "reviewer_failure" if previous["status"] in {"failed", "invalid"}
                        else None)
            if expected is None or retry_reason != expected:
                raise ReviewError("review retry reason does not match the previous result")
            if expected == "expanded_context":
                old_context = previous["context"]
                if (len(set(manifest["included"]) - set(old_context["included"])) == 0
                        and len(set(old_context["omitted"]) - set(manifest["omitted"])) == 0):
                    raise ReviewError("expanded-context retry must include additional evidence")
        if len(agent_attempts) >= MAX_REVIEW_ATTEMPTS:
            self._block("reviewer retry exhausted")
            raise ReviewError("reviewer retry exhausted")
        self._charge_call()
        current["status"] = "reviewing"
        attempt = {"number": len(agent_attempts) + 1, "agent": agent,
                   "retry_reason": retry_reason, "context": manifest,
                   "status": "running", "started_at": _now()}
        attempts.append(attempt)
        self.state["updated_at"] = _now()
        self._save()
        return attempt["number"]

    def finish_attempt(self, number: int, *, response: str | None = None,
                       error: str | None = None) -> dict | None:
        """Record an invocation outcome and validate its report before use."""
        self._active()
        current = self._current_round()
        if (not current["attempts"] or current["attempts"][-1]["number"] != number
                or current["attempts"][-1]["status"] != "running"):
            raise ReviewError("review attempt is not running")
        attempt = current["attempts"][-1]
        attempt["finished_at"] = _now()
        if not self._charge_active_time(attempt["started_at"]):
            attempt["status"] = "failed"
            attempt["error"] = "review active-time budget exhausted"
            self._save()
            return None
        if error is not None:
            attempt["status"] = "failed"
            attempt["error"] = (error.strip()[:2000]
                                if isinstance(error, str) and error.strip()
                                else "reviewer call failed without details")
            self._retry_or_block(attempt)
            self._save()
            return None
        try:
            if not isinstance(response, str):
                raise ReviewError("reviewer returned no report")
            parsed = validate_report(response)
        except ReviewError as exc:
            attempt["status"] = "invalid"
            attempt["error"] = str(exc)
            _preserve_response(attempt, response)
            self._retry_or_block(attempt)
            self._save()
            return None
        attempt["status"] = "report"
        attempt["outcome"] = parsed["verdict"]
        attempt["response"] = response
        if current["reviewers"]:
            current["reviewer_reports"][attempt["agent"]] = parsed
            if parsed["verdict"] == "insufficient_evidence":
                current["status"] = "insufficient_evidence"
                self.state["clean_streak"] = 0
                if number >= MAX_REVIEW_ATTEMPTS:
                    self._block("review evidence remained insufficient after context expansion")
            else:
                current["status"] = "reviewing"
                if all(agent in current["reviewer_reports"]
                       and current["reviewer_reports"][agent]["verdict"] != "insufficient_evidence"
                       for agent in current["reviewers"]):
                    self._complete_reviewer_group(current)
            self.state["updated_at"] = _now()
            self._save()
            return parsed
        current["report"] = parsed
        if parsed["verdict"] == "pass":
            self._mark_clean(current)
        elif parsed["verdict"] == "findings":
            current["status"] = "findings"
            self.state["clean_streak"] = 0
            current["disputes"] = {item["id"]: {"status": "uncontested"}
                                    for item in parsed["findings"]}
        else:
            current["status"] = "insufficient_evidence"
            self.state["clean_streak"] = 0
            if number >= MAX_REVIEW_ATTEMPTS:
                self._block("review evidence remained insufficient after context expansion")
        self.state["updated_at"] = _now()
        self._save()
        return parsed

    def record_mechanical_report(self, report: dict) -> None:
        """Bind Python's checks to this round without inventing a model call."""
        self._active()
        current = self._current_round()
        if current['status'] not in {'reviewing', 'insufficient_evidence'}:
            raise ReviewError('mechanical checks require an open review round')
        parsed = validate_report(report)
        if parsed['verdict'] == 'insufficient_evidence':
            raise ReviewError('mechanical checks must report a result or concrete findings')
        previous = current.get('mechanical_report')
        if previous is not None and previous != parsed:
            raise ReviewError('mechanical evidence changed within the reviewed version')
        current['mechanical_report'] = parsed
        self._save()

    def _complete_reviewer_group(self, current: dict) -> None:
        reports = [current["reviewer_reports"][agent] for agent in current["reviewers"]]
        findings = [{**item, 'id': f"python/{item['id']}"}
                    for item in current.get('mechanical_report', {}).get('findings', [])]
        for agent, report in zip(current["reviewers"], reports):
            findings.extend({**item, "id": f"{agent}/{item['id']}"}
                            for item in report["findings"])
        if findings:
            summaries = [report["summary"] for report in reports]
            current["report"] = {
                "version": 1,
                "verdict": "findings",
                "summary": " | ".join(summaries),
                "findings": findings,
            }
            current["status"] = "findings"
            current["disputes"] = {item["id"]: {"status": "uncontested"}
                                   for item in findings}
            self.state["clean_streak"] = 0
        else:
            current["report"] = {
                "version": 1,
                "verdict": "pass",
                "summary": "All required reviewers approved this version.",
                "findings": [],
            }
            if current["external_approver"]:
                current["status"] = "awaiting_external_approval"
            else:
                self._mark_clean(current)

    def record_external_decision(self, agent: str, *, approved: bool,
                                 evidence: str) -> None:
        """Record a final approval or turn its feedback into a blocking finding."""
        self._active()
        current = self._current_round()
        if current["status"] != "awaiting_external_approval":
            raise ReviewError("review is not awaiting_external_approval")
        if agent != current["external_approver"]:
            raise ReviewError("decision must come from the configured external approver")
        if not isinstance(approved, bool):
            raise ReviewError("external decision must explicitly approve or reject")
        evidence = _text(evidence, "external approval evidence")
        started = self.state["budget"].pop("external_started_at", None)
        if started is None:
            if not self.state["budget"].pop("external_recovery_charged", False):
                self._charge_call()
        elif not self._charge_active_time(started):
            return
        current["external_decision"] = {
            "agent": agent, "approved": approved, "evidence": evidence,
            "recorded_at": _now(),
        }
        if approved:
            self._mark_clean(current)
        else:
            finding = {
                "id": f"{agent}/revision",
                "severity": "major",
                "target": "final approval / Definition of Done",
                "evidence": evidence,
                "requested_fix": evidence,
            }
            current["report"] = {
                "version": 1, "verdict": "findings",
                "summary": "External approval requested a revision.",
                "findings": [finding],
            }
            current["disputes"] = {finding["id"]: {"status": "uncontested"}}
            current["status"] = "findings"
            self.state["clean_streak"] = 0
        self.state["updated_at"] = _now()
        self._save()

    def _mark_clean(self, current: dict) -> None:
        current["status"] = "clean"
        prior = self.state["rounds"][-2] if len(self.state["rounds"]) > 1 else None
        if (prior and prior["status"] == "clean" and prior["version"] == current["version"]):
            self.state["clean_streak"] += 1
        else:
            self.state["clean_streak"] = 1
        if self.state["clean_streak"] >= self.state["policy"]["clean_rounds"]:
            self.state["status"] = "approved"
            self.state["approved_version"] = current["version"]
            self.state["approved_at"] = _now()

    def _retry_or_block(self, attempt: dict) -> None:
        if attempt["number"] >= MAX_REVIEW_ATTEMPTS:
            self.state["failed_reviewer"] = attempt["agent"]
            self._block(f"{agent_label(attempt)} failed after its single retry: "
                        f"{report_feedback(attempt)}")

    def record_counterevidence(self, finding_id: str, evidence: str, *,
                               response: str | None = None) -> None:
        self._active()
        finding_id = _text(finding_id, "finding id", limit=80)
        current = self._current_round()
        dispute = current["disputes"].get(finding_id)
        if current["status"] != "findings" or dispute is None:
            raise ReviewError("counterevidence must refer to a current finding")
        if dispute["status"] != "uncontested":
            raise ReviewError("counterevidence was already recorded for this finding")
        dispute.update(status="pending", counterevidence=_text(evidence, "counterevidence"))
        if response is not None:
            dispute['author_response'] = _text(response, 'author response', limit=MAX_STORED_RESPONSE)
            self.state['budget'].pop('repair_recovery_charged', None)
        self.state["updated_at"] = _now()
        self._save()

    def adjudicate(self, finding_id: str, *, verdict: str, agent: str,
                   evidence: str, context: dict) -> None:
        attempt = self.begin_adjudication(finding_id, agent=agent, context=context)
        self.finish_adjudication(finding_id, attempt, verdict=verdict, evidence=evidence)

    def begin_adjudication(self, finding_id: str, *, agent: str, context: dict) -> int:
        self._active()
        finding_id = _text(finding_id, "finding id", limit=80)
        current = self._current_round()
        dispute = current["disputes"].get(finding_id)
        if dispute is None or dispute["status"] != "pending":
            raise ReviewError("finding has no pending counterevidence")
        agent = _text(agent, "adjudicator identity", limit=80)
        if agent == self.state["author"]:
            raise ReviewError("adjudicator must be independent of the author")
        manifest = _validate_context(context)
        attempts = dispute.setdefault("adjudication_attempts", [])
        if attempts and attempts[-1]["status"] == "running":
            attempts[-1]["status"] = "failed"
            attempts[-1]["error"] = "adjudicator call did not finish before resume"
            attempts[-1]["finished_at"] = _now()
            self._save()
        if len(attempts) >= MAX_REVIEW_ATTEMPTS:
            self._block("adjudicator retry exhausted")
            raise ReviewError("adjudicator retry exhausted")
        self._charge_call()
        attempt = {"number": len(attempts) + 1, "agent": agent, "context": manifest,
                   "status": "running", "started_at": _now()}
        attempts.append(attempt)
        self.state["updated_at"] = _now()
        self._save()
        return attempt["number"]

    def finish_adjudication(self, finding_id: str, number: int, *,
                            verdict: str | None = None, evidence: str | None = None,
                            error: str | None = None,
                            response: str | None = None) -> bool:
        self._active()
        finding_id = _text(finding_id, "finding id", limit=80)
        current = self._current_round()
        dispute = current["disputes"].get(finding_id)
        if dispute is None or dispute["status"] != "pending":
            raise ReviewError("finding has no pending counterevidence")
        attempts = dispute.get("adjudication_attempts", [])
        if (not attempts or attempts[-1]["number"] != number
                or attempts[-1]["status"] != "running"):
            raise ReviewError("adjudication attempt is not running")
        attempt = attempts[-1]
        attempt["finished_at"] = _now()
        if not self._charge_active_time(attempt["started_at"]):
            attempt["status"] = "failed"
            attempt["error"] = "review active-time budget exhausted"
            self._save()
            return False
        if error is not None:
            attempt["status"] = "failed"
            _preserve_response(attempt, response)
            attempt["error"] = (error.strip()[:2000]
                                if isinstance(error, str) and error.strip()
                                else "adjudicator call failed without details")
            if number >= MAX_REVIEW_ATTEMPTS:
                self._block("adjudicator failed after its single retry")
            else:
                self.state["updated_at"] = _now()
                self._save()
            return False
        try:
            if not isinstance(verdict, str) or verdict not in {"upheld", "dismissed"}:
                raise ReviewError("adjudication verdict must be upheld or dismissed")
            evidence = _text(evidence, "adjudication evidence")
        except ReviewError as exc:
            attempt["status"] = "invalid"
            attempt["error"] = str(exc)
            _preserve_response(attempt, response)
            if number >= MAX_REVIEW_ATTEMPTS:
                self._block("adjudicator failed after its single retry")
            else:
                self.state["updated_at"] = _now()
                self._save()
            return False
        attempt["status"] = "report"
        attempt["verdict"] = verdict
        attempt["evidence"] = evidence
        _preserve_response(attempt, response)
        dispute.update(status=verdict, adjudicator=attempt["agent"],
                       adjudication_evidence=evidence)
        if all(item["status"] == "dismissed" for item in current["disputes"].values()):
            current["status"] = "disputed_resolved"
            self.state["clean_streak"] = 0
        self.state["updated_at"] = _now()
        self._save()
        return True

    def record_repair(self, new_version: str, affected_checks: list[str], *,
                      evidence: str, model_call: bool = True) -> None:
        """Record a repair; Python may apply an already-charged proposal directly."""
        self._active()
        current = self._current_round()
        if current["status"] != "findings":
            raise ReviewError("repairs require a findings report")
        if any(dispute["status"] == "pending" for dispute in current["disputes"].values()):
            raise ReviewError("counterevidence must be independently adjudicated before repair")
        if self.state["repair_count"] >= self.state["policy"]["max_repairs"]:
            self._block("maximum review repairs exhausted")
            raise ReviewError("maximum review repairs exhausted")
        new_version = _text(new_version, "repaired version", limit=256)
        if new_version == current["version"]:
            raise ReviewError("a repair must produce a new version")
        if (not isinstance(affected_checks, list) or not affected_checks
                or any(not isinstance(check, str) or not check.strip()
                       or "\x00" in check for check in affected_checks)):
            raise ReviewError("repair must identify unique affected checks to rerun")
        checks = [check.strip() for check in affected_checks]
        if len(checks) != len(set(checks)):
            raise ReviewError("repair must identify unique affected checks to rerun")
        unresolved = [key for key, item in current["disputes"].items()
                      if item["status"] != "dismissed"]
        if not unresolved:
            raise ReviewError("all findings were dismissed; no repair is required")
        if model_call:
            started = self.state["budget"].pop("repair_started_at", None)
            if started is None:
                if not self.state["budget"].pop("repair_recovery_charged", False):
                    self._charge_call()
            elif not self._charge_active_time(started):
                raise ReviewError("review active-time budget exhausted")
        elif any(key in self.state['budget'] for key in (
                'repair_started_at', 'repair_recovery_charged')):
            raise ReviewError('a model repair call must finish before a Python repair')
        repair = {
            "number": self.state["repair_count"] + 1,
            "round": current["number"],
            "pre_version": current["version"],
            "post_version": new_version,
            "findings": unresolved,
            "evidence": _text(evidence, "repair evidence"),
            "affected_checks": checks,
            "check_results": {},
            "checks_complete": False,
            "recorded_at": _now(),
        }
        self.state["repairs"].append(repair)
        self.state["repair_count"] += 1
        current["status"] = "repaired"
        self.state["clean_streak"] = 0
        self.state["updated_at"] = _now()
        self._save()

    def record_check(self, check: str, evidence: str, *, passed: bool) -> None:
        self._active()
        if not self.state["repairs"]:
            raise ReviewError("there is no repair requiring rechecks")
        repair = self.state["repairs"][-1]
        if repair["checks_complete"]:
            raise ReviewError("affected checks are already complete")
        check = _text(check, "check identifier", limit=256)
        if check not in repair["affected_checks"]:
            raise ReviewError(f"check is not required by this repair: {check}")
        if not isinstance(passed, bool):
            raise ReviewError("check result must explicitly say whether it passed")
        repair["check_results"].setdefault(check, []).append({
            "passed": passed, "evidence": _text(evidence, "check evidence"),
            "recorded_at": _now(),
        })
        repair["checks_complete"] = all(
            repair["check_results"].get(required)
            and repair["check_results"][required][-1]["passed"]
            for required in repair["affected_checks"])
        repair["checks_completed_at"] = _now() if repair["checks_complete"] else None
        self.state["updated_at"] = _now()
        self._save()

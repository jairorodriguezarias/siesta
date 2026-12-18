"""Read-only Pi/Ollama catalog and explicit model compatibility checks."""
from __future__ import annotations

import hashlib
import fcntl
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from datetime import datetime, timezone
from pathlib import Path

from pipeline import model_selection, ollama_profile
from pipeline.agents import AGENTS
from pipeline.pi import ROLE, run_pi

_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")


def _profile_path() -> Path:
    configured = os.environ.get("PI_CODING_AGENT_DIR")
    return Path(configured) if configured else Path.home() / ".pi" / "agent"


def _profile_digest() -> str | None:
    profile = _profile_path().resolve()
    digest = hashlib.sha256(str(profile).encode())
    for name in ("models.json", "auth.json"):
        digest.update(name.encode())
        try:
            digest.update((profile / name).read_bytes())
        except FileNotFoundError:
            digest.update(b"missing")
        except OSError:
            return None
    try:
        requests = ollama_profile.requests(profile)
    except ollama_profile.ProfileError:
        return None
    for model, request in sorted(requests.items(), key=lambda item: item[0] or ''):
        digest.update(json.dumps([model, request.full_url, sorted(request.header_items())]).encode())
    return digest.hexdigest()


def _registered_models() -> tuple[set[str], str | None]:
    try:
        result = subprocess.run(["pi", "--offline", "--no-extensions", "--list-models", "ollama"],
                                capture_output=True, text=True, timeout=15,
                                check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return set(), f"Pi catalog unavailable: {type(exc).__name__}"
    if result.returncode:
        return set(), f"Pi catalog exited with status {result.returncode}"
    names = set()
    for line in result.stdout.splitlines()[1:]:
        columns = line.split()
        if len(columns) >= 2 and columns[0] == "ollama":
            names.add(columns[1])
    return names, None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, 'Ollama catalog redirects are not followed', headers, fp)


def _open_catalog(request):
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=5)


def _installed_models() -> tuple[dict[str, dict], str | None]:
    """Read the configured daemon's installations or the hosted cloud inventory."""
    try:
        requests = ollama_profile.requests(_profile_path())
        names, inventories = {}, {}
        for model, request in requests.items():
            key = (request.full_url, tuple(sorted(request.header_items())))
            if key not in inventories:
                with _open_catalog(request) as stream:
                    response = json.load(stream)
                models = response.get("models") if isinstance(response, dict) else None
                if not isinstance(models, list):
                    raise ValueError("Ollama returned no model list")
                if any(not isinstance(row, dict) or not isinstance(row.get("name"), str)
                       or not _MODEL_ID.fullmatch(row['name']) for row in models):
                    raise ValueError("Ollama returned an invalid model entry")
                if len({row['name'] for row in models}) != len(models):
                    raise ValueError("Ollama returned duplicate model IDs")
                inventories[key] = models
            hosted = urlsplit(request.full_url).hostname == 'ollama.com'
            for row in inventories[key]:
                if row['name'] == model or model is None and row['name'] not in requests:
                    names[row['name']] = {**row, '_hosted': hosted}
        return names, None
    except ollama_profile.ProfileError as exc:
        return {}, str(exc)
    except (OSError, ValueError, urllib.error.URLError) as exc:
        return {}, f"Ollama catalog unavailable: {type(exc).__name__}"


def _validations_path(factory: Path) -> Path:
    return Path(factory) / ".runtime" / "model-validations.json"


def _validations(factory: Path) -> dict:
    try:
        value = json.loads(_validations_path(factory).read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_validation(factory: Path, name: str, value: dict) -> None:
    path = _validations_path(factory)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            existing = _validations(factory)
            existing[name] = value
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(existing, indent=2, sort_keys=True) + "\n")
            os.replace(temporary, path)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _model_revision(record: dict | None) -> str | None:
    if record is None or not isinstance(record.get('digest'), str) or not record['digest'].strip():
        return None
    identity = {key: record.get(key) for key in
                ('digest', 'size', 'details', 'remote_host', 'remote_model')}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def _validation(stored, *, profile, revision, ready) -> dict:
    empty = {'status': 'unchecked', 'text': None, 'tools': None, 'checked_at': None}
    if stored is None:
        return empty
    if (not isinstance(stored, dict) or type(stored.get('compatible')) is not bool
            or type(stored.get('text')) is not bool
            or 'tools' not in stored
            or stored.get('tools') is not None and type(stored['tools']) is not bool):
        return {**empty, 'status': 'invalid'}
    if (stored.get('version') != 2 or not ready or profile is None or revision is None
            or stored.get('profile') != profile or stored.get('revision') != revision):
        return {**empty, 'status': 'stale'}
    if not stored['compatible'] or not stored['text'] or stored['tools'] is False:
        status = 'incompatible'
    else:
        status = 'text_only' if stored['tools'] is None else 'compatible'
    return {'status': status, 'text': stored['text'], 'tools': stored['tools'],
            'checked_at': stored.get('checked_at')}


def catalog(factory: Path) -> dict:
    """List exact IDs from Pi, Ollama and committed role defaults."""
    registered, pi_error = _registered_models()
    installed, ollama_error = _installed_models()
    defaults = model_selection.normalize_selection({}, role_defaults=json.loads(
        (Path(factory) / "config" / "models.json").read_text()))['role_defaults']
    configured = {route["model"] for route in defaults.values()
                  if isinstance(route, dict) and route.get("provider") == "ollama"}
    validations = _validations(factory)
    profile = _profile_digest()
    entries = []
    for name in sorted(registered | installed.keys() | configured):
        record = installed.get(name)
        hosted = bool(record and record.get('_hosted'))
        if (hosted or record and record.get("remote_host")
                or name.endswith(":cloud") or name.endswith("-cloud")):
            origin = "cloud"
        elif record is not None:
            origin = "local"
        else:
            origin = "unknown"
        revision = _model_revision(record)
        validation = _validation(validations.get(name), profile=profile, revision=revision,
                                 ready=name in registered and name in installed)
        entries.append({"id": name, "provider": "ollama", "origin": origin,
                        "advertised": hosted or name in registered or name in configured,
                        "installed": name in installed and not hosted,
                        "available": name in installed,
                        "pi_registered": name in registered,
                        "validated": validation['status'] == 'compatible',
                        "validation": validation, "revision": revision,
                        "preparation": ("Register this exact ID in Pi" if name not in registered else
                                        "Make this exact ID available in the configured Ollama service" if name not in installed else
                                        "Model installation identity is unavailable" if revision is None else
                                        "Pi profile identity is unavailable" if profile is None else None)})
    return {"models": entries, "role_defaults": defaults,
            "phases": list(model_selection.PHASES), "agents": sorted(AGENTS),
            "agent_roles": {name: agent.model_role for name, agent in AGENTS.items()},
            "ollama_available": ollama_error is None,
            "pi_available": pi_error is None,
            "errors": [error for error in (pi_error, ollama_error) if error]}


def check_compatibility(factory: Path, *, model: str, provider: str = "ollama",
                        tools: bool = True) -> dict:
    """Run the selected model without falling back to another ID."""
    if (provider != "ollama" or not isinstance(model, str)
            or not _MODEL_ID.fullmatch(model) or type(tools) is not bool):
        raise ValueError("Expected an Ollama model ID and a boolean tools flag")
    profile = _profile_digest()
    entry = next((row for row in catalog(factory)["models"] if row["id"] == model), None)
    if entry is None or not entry["pi_registered"]:
        return {"model": model, "provider": provider, "status": "needs_setup",
                "reason": "The exact model is not registered in this Pi profile"}
    if not entry.get('available', entry['installed']):
        return {"model": model, "provider": provider, "status": "needs_setup",
                "reason": "The exact model is unavailable in the configured Ollama service"}
    if profile is None or entry.get('revision') is None:
        return {"model": model, "provider": provider, "status": "needs_setup",
                "reason": "The selected model or Pi profile identity is unavailable"}

    with tempfile.TemporaryDirectory(prefix="siesta-model-check-") as directory:
        root = Path(directory)
        selection = model_selection.normalize_selection({"phases": {
            "verification": {"model": model, "provider": provider},
            "implementation": {"model": model, "provider": provider},
        }}, role_defaults=ROLE)
        model_selection.save_project(root, selection)
        try:
            answer = run_pi("consultant", "Reply with only SIESTA_MODEL_READY.",
                            "Check selected model", cwd=root, tools="no",
                            isolated=True, phase_name="verification")
            text_ok = answer.strip() == "SIESTA_MODEL_READY"
            tool_ok = None
            if text_ok and tools:
                tool_answer = run_pi(
                    "worker", "Use the write tool to create model-tool-proof.txt "
                    "in the current directory containing exactly SIESTA_TOOL_READY. "
                    "Then report completion.", "Check selected model tools",
                    cwd=root, tools="write", isolated=True,
                    phase_name="implementation", context_kind="issue")
                proof = root / "model-tool-proof.txt"
                tool_ok = bool(tool_answer and not proof.is_symlink() and proof.is_file()
                               and proof.read_text().strip() == "SIESTA_TOOL_READY")
                if not tool_ok and not tool_answer:
                    reason = "Model call or authentication failed during tool check"
                elif not tool_ok:
                    reason = "Model did not perform the required native write tool action"
            if not text_ok:
                reason = "Model call or authentication failed; no expected response"
            elif tool_ok is False:
                reason = reason or "Native write tool check failed"
            else:
                reason = "Compatible with the requested checks"
        except (OSError, ValueError, RuntimeError) as exc:
            text_ok, tool_ok = False, None
            reason = f"Compatibility check failed: {type(exc).__name__}"
    compatible = text_ok and tool_ok is not False
    current = next((row for row in catalog(factory)['models'] if row['id'] == model), None)
    if (profile != _profile_digest() or current is None or not current['pi_registered']
            or not current.get('available', current['installed']) or current.get('revision') != entry['revision']):
        compatible = False
        reason = "Model installation or Pi profile changed during the check; run it again"
    _save_validation(factory, model, {
        "version": 2,
        "compatible": compatible, "text": text_ok, "tools": tool_ok,
        "profile": profile, "revision": entry['revision'],
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason})
    return {"model": model, "provider": provider,
            "status": "compatible" if compatible else "incompatible",
            "text": text_ok, "tools": tool_ok, "reason": reason}

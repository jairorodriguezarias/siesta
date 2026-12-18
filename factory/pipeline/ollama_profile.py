"""Resolve the Ollama inventory endpoint without executing profile commands."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request


class ProfileError(ValueError):
    """A public, credential-free explanation of unavailable catalog configuration."""


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ProfileError('Pi profile cannot be read for model discovery') from exc
    if not isinstance(value, dict):
        raise ProfileError('Pi profile must contain JSON objects')
    return value


def _value(value) -> str:
    if not isinstance(value, str) or value.startswith('!'):
        raise ProfileError('Catalog credentials need literal or environment values; commands are not run')
    def replace(match):
        name = match.group(1)
        if name in ('$', '!'):
            return name
        resolved = os.environ.get(name.strip('{}'))
        if not resolved:
            raise ProfileError('A Pi catalog credential environment variable is unavailable')
        return resolved
    resolved = re.sub(r'\$(\$|!|\{[A-Za-z_][A-Za-z0-9_]*\}|[A-Za-z_][A-Za-z0-9_]*)', replace, value)
    if '\n' in resolved or '\r' in resolved:
        raise ProfileError('Pi catalog credentials contain invalid header characters')
    return resolved


def _provider(profile: Path) -> dict:
    models = _read(profile / 'models.json')
    providers = models.get('providers', {})
    if not isinstance(providers, dict):
        raise ProfileError('Pi provider configuration is invalid')
    provider = providers.get('ollama')
    if not isinstance(provider, dict):
        raise ProfileError('Configure the Ollama endpoint in the active Pi profile')
    return provider


def _definitions(provider: dict) -> dict:
    models = provider.get('models', [])
    if (not isinstance(models, list) or any(not isinstance(row, dict)
            or not isinstance(row.get('id'), str) or not row['id'] for row in models)):
        raise ProfileError('Pi Ollama model definitions are invalid')
    definitions = {row['id']: row for row in models}
    if len(definitions) != len(models):
        raise ProfileError('Pi Ollama model IDs must be unique')
    return definitions


def requests(profile: Path) -> dict[str | None, Request]:
    """Default inventory plus exact model exceptions, preserving Pi precedence."""
    provider = _provider(profile)
    overrides = provider.get('modelOverrides', {})
    if not isinstance(overrides, dict):
        raise ProfileError('Pi Ollama model overrides are invalid')
    definitions = _definitions(provider)
    result = {None: request(profile)} if provider.get('baseUrl') is not None else {}
    for name in definitions.keys() | overrides.keys():
        definition = definitions.get(name, {})
        override = overrides.get(name, {})
        if not isinstance(override, dict):
            raise ProfileError('Pi Ollama model override is invalid')
        if not result or definition.get('baseUrl') is not None or 'headers' in definition or 'headers' in override:
            result[name] = request(profile, name)
    if not result:
        raise ProfileError('Set a concrete Ollama baseUrl in the active Pi profile')
    return result


def request(profile: Path, model: str | None = None) -> Request:
    provider = _provider(profile)
    definition = _definitions(provider).get(model, {})
    overrides = provider.get('modelOverrides', {})
    if not isinstance(overrides, dict) or not isinstance(overrides.get(model, {}), dict):
        raise ProfileError('Pi Ollama model overrides are invalid')
    base = definition.get('baseUrl')
    if base is None:
        base = provider.get('baseUrl')
    if not isinstance(base, str):
        raise ProfileError('Set a concrete Ollama baseUrl in the active Pi profile')
    try:
        url = urlsplit(base)
        valid_port = url.port is None or 0 < url.port < 65536
    except ValueError as exc:
        raise ProfileError('Pi Ollama baseUrl is invalid') from exc
    if (url.scheme not in ('http', 'https') or not url.hostname or not valid_port
            or url.username or url.password or url.query or url.fragment
            or not url.path.rstrip('/').endswith('/v1')):
        raise ProfileError('Pi Ollama baseUrl must be an HTTP(S) endpoint ending in /v1')
    endpoint = urlunsplit((url.scheme, url.netloc, url.path.rstrip('/')[:-3] + '/api/tags', '', ''))
    headers = {}
    for configured in (provider, overrides.get(model, {}), definition):
        configured_headers = configured.get('headers', {})
        if not isinstance(configured_headers, dict):
            raise ProfileError('Pi Ollama headers must be an object')
        for name, value in configured_headers.items():
            if not re.fullmatch(r'[A-Za-z0-9-]+', name):
                raise ProfileError('Pi Ollama header name is invalid')
            headers[name.lower()] = _value(value)
    auth = _read(profile / 'auth.json').get('ollama')
    if auth is not None:
        if not isinstance(auth, dict) or auth.get('type') != 'api_key':
            raise ProfileError('Catalog discovery needs an API key for this Pi authentication type')
        key = auth.get('key')
    else:
        key = _value(provider['apiKey']) if 'apiKey' in provider else os.environ.get('OLLAMA_API_KEY', '')
    if not isinstance(key, str) or '\n' in key or '\r' in key:
        raise ProfileError('Pi Ollama API key is invalid')
    if key and 'authorization' not in headers:
        headers['authorization'] = 'Bearer ' + key
    return Request(endpoint, headers=headers)

"""Safe, local-only .env / .env.local loader for personal workstation startups.

Never loads files in cloud/CI/Codespaces environments, never overwrites already
exported shell variables, and never logs or returns secret values.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import MutableMapping

from terminal.providers.supervisor import is_local_only_environment

_ALIAS_MAP = (
    ('ALPACA_API_KEY', 'APCA_API_KEY_ID'),
    ('ALPACA_SECRET_KEY', 'APCA_API_SECRET_KEY'),
)


def parse_dotenv_line(raw_line: str) -> tuple[str, str] | None:
    line = raw_line.strip()
    if not line or line.startswith('#'):
        return None
    if line.startswith('export '):
        line = line[7:].strip()
    if '=' not in line:
        return None
    key, value = line.split('=', 1)
    key = key.strip()
    if not key or any(c.isspace() for c in key):
        return None
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1]
    elif ' #' in value:
        value = value.split(' #', 1)[0].rstrip()
    return key, value


def load_local_env(
    root: Path | None = None,
    environ: MutableMapping[str, str] | None = None,
) -> dict[str, object]:
    """Load .env and .env.local from repo root on local workstations only."""
    env = os.environ if environ is None else environ
    if not is_local_only_environment(env):
        return {'loaded': False, 'reason': 'non_local_environment', 'files': [], 'keys_loaded': 0}

    base = Path(__file__).resolve().parents[2] if root is None else Path(root)
    loaded_files: list[str] = []
    keys_loaded = 0

    for filename in ('.env', '.env.local'):
        path = base / filename
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except OSError:
            continue
        loaded_files.append(filename)
        for raw_line in text.splitlines():
            parsed = parse_dotenv_line(raw_line)
            if parsed is None:
                continue
            key, value = parsed
            if key not in env or env[key] == '':
                env[key] = value
                keys_loaded += 1

    # Map common Alpaca key aliases only if neither canonical prefix is already set.
    has_alpaca = bool(env.get('APCA_API_KEY_ID') or env.get('ALPACA_API_KEY_ID'))
    for alias, canonical in _ALIAS_MAP:
        if not has_alpaca and alias in env and env[alias] and not env.get(canonical):
            env[canonical] = env[alias]
            keys_loaded += 1

    # Map EDGAR_USER_AGENT -> GIG_SEC_USER_AGENT if canonical name is not set.
    if env.get('EDGAR_USER_AGENT') and not env.get('GIG_SEC_USER_AGENT'):
        env['GIG_SEC_USER_AGENT'] = env['EDGAR_USER_AGENT']
        keys_loaded += 1

    return {
        'loaded': bool(loaded_files),
        'reason': 'ok' if loaded_files else 'no_env_file',
        'files': loaded_files,
        'keys_loaded': keys_loaded,
    }

"""Least-privilege credential scopes for archive/inventory operator CLIs.

``cks_picks_cfb.data.base`` calls ``load_dotenv()`` at import time, and
``find_dotenv`` walks up from that file, so a worktree run silently inherits every
credential in the main checkout's ``.env``. ``scripts/ops/run_scoped.py`` closes that
by exec'ing the CLI with an environment built here (``build_scoped_env``) that
already omits out-of-scope keys and sets ``PYTHON_DOTENV_DISABLED=1``. Each CLI then
calls ``enforce_credential_scope`` before its project imports to fail closed if it
was started outside the runner.

This module must stay import-light: it may not import ``cks_picks_cfb.data`` or
anything else that can call ``load_dotenv``.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from typing import Mapping

from dotenv import dotenv_values

SCOPE_ENV_VAR = "CKS_CREDENTIAL_SCOPE"
DOTENV_DISABLED_ENV_VAR = "PYTHON_DOTENV_DISABLED"
BASE_ENV_KEYS = ("PATH", "HOME", "LANG", "TMPDIR")

_TRUTHY = {"1", "true", "t", "yes", "y"}
_CREDENTIAL_SHAPED = re.compile(
    r"^CFB_R2|SECRET|PASSWORD|TOKEN|_KEY$|DATABASE_URL|^PG|ACCOUNT_ID", re.IGNORECASE
)


@dataclass(frozen=True)
class CredentialScope:
    """``.env`` names/prefixes a scope may load and parent variables it may inherit."""

    dotenv_prefixes: tuple[str, ...] = ()
    dotenv_names: tuple[str, ...] = ()
    inherited_names: tuple[str, ...] = ()

    def allows(self, key: str) -> bool:
        return (
            key in self.dotenv_names
            or key in self.inherited_names
            or key.startswith(self.dotenv_prefixes)
        )


_READ = CredentialScope(dotenv_prefixes=("CFB_R2_ARCHIVE_READ_",))
_LAKE_BUCKET_NAMES = ("CFB_R2_BUCKET", "CFB_R2_PREVIEW_BUCKET", "CFB_R2_SOURCE_BUCKET")
# Exact names, never a prefix: a lookalike such as CFB_R2_LAKE_READ_EXTRA is refused.
_LAKE_READ_CREDENTIALS = (
    "CFB_R2_LAKE_READ_ACCOUNT_ID",
    "CFB_R2_LAKE_READ_ACCESS_KEY",
    "CFB_R2_LAKE_READ_SECRET_KEY",
)
# Lake bucket names are loaded only so the archive writer can refuse them
# (r2_store.LAKE_ENV_PREFIXES). Lake credentials are never in scope for the writer.
_WRITE = CredentialScope(
    dotenv_prefixes=("CFB_R2_ARCHIVE_READ_", "CFB_R2_ARCHIVE_WRITE_"),
    dotenv_names=_LAKE_BUCKET_NAMES,
)

SCOPES: dict[str, CredentialScope] = {
    "offline": CredentialScope(),
    "archive-read": _READ,
    "archive-write": _WRITE,
    # The rehearsal CLI loads reader and writer configs under --confirm-rehearsal.
    "restore-rehearsal": _WRITE,
    # Database URLs come from the Preview/Production Keychain wrappers (parent env),
    # never from .env. Only the read-only lake token (CFB_R2_LAKE_READ_*) and the
    # lake bucket names are in scope; the existing lake read/write credentials
    # (CFB_R2_ACCESS_KEY/SECRET_KEY/ACCOUNT_ID and the PREVIEW/SOURCE variants)
    # never enter any scope.
    # Legacy-forecast Neon export: the Production DATABASE_URL from the parent env and
    # nothing else. No .env values, no R2 (archive or lake) credentials, so Neon and R2
    # credentials never share a process.
    "legacy-forecast-read": CredentialScope(inherited_names=("DATABASE_URL",)),
    # Step 1.5 Track L Neon adapters (markets, catalog): same shape as
    # ``legacy-forecast-read``. R2-reading adapters (legacy, releases, schedule) run under
    # ``archive-read`` in a separate process.
    "history-read": CredentialScope(inherited_names=("DATABASE_URL",)),
    # Step 1.5 Track L lake stage: the read-only lake token and lake bucket names only.
    # No database URL (parent or .env) and no archive keys, so lake and Neon or archive
    # credentials never share a process.
    "lake-read": CredentialScope(
        dotenv_names=_LAKE_READ_CREDENTIALS + _LAKE_BUCKET_NAMES
    ),
    "inventory-read": CredentialScope(
        dotenv_prefixes=_READ.dotenv_prefixes,
        dotenv_names=_LAKE_READ_CREDENTIALS + _LAKE_BUCKET_NAMES,
        inherited_names=("PREVIEW_DATABASE_URL", "DATABASE_URL"),
    ),
}


def _get_scope(scope: str) -> CredentialScope:
    try:
        return SCOPES[scope]
    except KeyError:
        raise ValueError(
            f"unknown credential scope {scope!r}; expected one of {sorted(SCOPES)}"
        ) from None


def build_scoped_env(
    scope: str,
    dotenv_path: str | os.PathLike[str] | None,
    parent_env: Mapping[str, str],
) -> dict[str, str]:
    """Return the complete child environment for ``scope``; never touches ``os.environ``."""
    spec = _get_scope(scope)
    env = {k: parent_env[k] for k in BASE_ENV_KEYS if k in parent_env}
    env.update({k: parent_env[k] for k in spec.inherited_names if k in parent_env})
    if dotenv_path is not None:
        # interpolate=False: ``${VAR}`` stays literal so an allowed key can never
        # expand to a disallowed key's value or to the parent environment.
        for key, value in dotenv_values(dotenv_path, interpolate=False).items():
            if (
                value is not None
                and spec.allows(key)
                and key not in spec.inherited_names
            ):
                env[key] = value
    env[DOTENV_DISABLED_ENV_VAR] = "1"
    env[SCOPE_ENV_VAR] = scope
    return env


def enforce_credential_scope(environ: Mapping[str, str] | None = None) -> None:
    """Exit 2 unless the process environment matches its declared scope.

    No-op when ``CKS_CREDENTIAL_SCOPE`` is unset. Messages carry key names only.
    """
    env = os.environ if environ is None else environ
    scope = env.get(SCOPE_ENV_VAR)
    if scope is None:
        return
    problems: list[str] = []
    try:
        spec = _get_scope(scope)
    except ValueError as exc:
        sys.exit(f"credential scope violation: {exc}")
    if env.get(DOTENV_DISABLED_ENV_VAR, "").casefold() not in _TRUTHY:
        problems.append(f"{DOTENV_DISABLED_ENV_VAR} is not set to a truthy value")
    extras = sorted(
        k for k in env if _CREDENTIAL_SHAPED.search(k) and not spec.allows(k)
    )
    if extras:
        problems.append(
            f"out-of-scope credential variables present: {', '.join(extras)}"
        )
    if problems:
        print(
            f"credential scope violation (scope={scope}): " + "; ".join(problems),
            file=sys.stderr,
        )
        sys.exit(2)

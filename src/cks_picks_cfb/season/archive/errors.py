"""Typed exception hierarchy for local prepared season-release archives (N1a)."""

from __future__ import annotations


class SeasonArchiveError(Exception):
    """Base error for all season release archive operations."""


class ArchiveValidationError(SeasonArchiveError):
    """Candidate, manifest, schema, or inventory validation failed."""


class ArchiveJsonError(ArchiveValidationError):
    """JSON input violated strict UTF-8, duplicate-key, or finite-number rules."""


class ArchiveSchemaError(ArchiveValidationError):
    """An archive or control document used an unknown or malformed schema."""


class ArchiveInventoryError(ArchiveValidationError):
    """Prepared or archived artifact inventory is incomplete, unexpected, or inconsistent."""


class UnsupportedCodecError(ArchiveValidationError):
    """Storage codec or codec parameter metadata is unsupported."""


class ArchiveResourceLimitError(SeasonArchiveError):
    """An operation exceeded a configured archive resource budget."""


class ArchivePathSafetyError(SeasonArchiveError):
    """Filesystem path validation, symlink refusal, or fstat stability check failed."""


class ArchiveCodecError(SeasonArchiveError):
    """Compressed stream is corrupt, truncated, or carries trailing/unexpected bytes."""


class ArchiveIntegrityError(SeasonArchiveError):
    """Stored archive representation or decompressed content failed integrity verification."""


class ArchiveNotFoundError(SeasonArchiveError):
    """Requested archive bundle, run record, blob, or release binding does not exist."""


class ArchiveConflictError(SeasonArchiveError):
    """Concurrent or pre-existing archive state conflicts with the requested operation."""


class ScientificPayloadDivergenceError(ArchiveConflictError):
    """Class C: Same run_id claims differing scientific or serving payload content."""

    def __init__(
        self,
        message: str,
        *,
        run_id: str,
        differing_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.run_id = run_id
        self.differing_fields = differing_fields


class ProvenanceVariantError(ArchiveConflictError):
    """Class B: Same run_id differs in correction-report or non-allowlisted control fields."""

    def __init__(
        self,
        message: str,
        *,
        run_id: str,
        differing_fields: tuple[str, ...],
    ) -> None:
        super().__init__(message)
        self.run_id = run_id
        self.differing_fields = differing_fields


class RunUriVariantError(ArchiveConflictError):
    """Class A: Same run_id differs only in allowlisted local URIs while allow_uri_variant=False."""

    def __init__(
        self,
        message: str,
        *,
        run_id: str,
        existing_bundle_id: str,
        candidate_bundle_id: str,
    ) -> None:
        super().__init__(message)
        self.run_id = run_id
        self.existing_bundle_id = existing_bundle_id
        self.candidate_bundle_id = candidate_bundle_id


class ReleaseBundleConflictError(ArchiveConflictError):
    """Release environment binding already exists for a conflicting bundle or digest set."""


class AmbiguousRunArchiveError(ArchiveConflictError):
    """Run resolves to multiple URI-variant bundles without an explicit bundle_id or anchor."""


class ArchiveIncompleteStateError(SeasonArchiveError):
    """Archive store contains an uncommitted or interrupted publication state."""


class IncompleteBundleRegistrationError(ArchiveIncompleteStateError):
    """Bundle manifest exists without a committed run-to-bundle registration record."""


class IncompleteRunPublicationError(ArchiveIncompleteStateError):
    """Run claimed scientific-identity.json without any committed bundle registration."""


class UntrustedArchiveError(SeasonArchiveError):
    """Archive failed authentication against a supplied TrustedArchiveAnchor."""


class ArchiveAuthError(SeasonArchiveError):
    """Remote archive authentication or authorization failed (401/403/AccessDenied)."""


class ArchiveTransportError(SeasonArchiveError):
    """Remote archive transport, protocol, or exhausted-retry failure."""

    def __init__(
        self,
        message: str,
        *,
        operation: str,
        key: str | None = None,
        attempts: int = 1,
        status_code: int | None = None,
        error_code: str | None = None,
        ambiguous_write: bool = False,
    ) -> None:
        super().__init__(message)
        self.operation = operation
        self.key = key
        self.attempts = attempts
        self.status_code = status_code
        self.error_code = error_code
        self.ambiguous_write = ambiguous_write


class ArchiveAmbiguousWriteError(ArchiveTransportError):
    """Remote write outcome could not be resolved after timeout or empty-ETag response."""

    def __init__(
        self,
        message: str,
        *,
        operation: str,
        key: str | None = None,
        attempts: int = 1,
        status_code: int | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(
            message,
            operation=operation,
            key=key,
            attempts=attempts,
            status_code=status_code,
            error_code=error_code,
            ambiguous_write=True,
        )


class ArchiveRestoreError(SeasonArchiveError):
    """Base error for disposable PostgreSQL restoration and equivalence verification (N1c)."""


class ArchiveRestoreClusterError(ArchiveRestoreError):
    """Disposable PostgreSQL cluster lifecycle, isolation, or provenance guard failed."""


class PgBinaryNotFoundError(ArchiveRestoreClusterError):
    """Required local PostgreSQL server binaries (initdb, pg_ctl, postgres) were not found."""


class ArchiveRestoreSchemaError(ArchiveRestoreError):
    """Disposable PostgreSQL schema migration, trigger, or role-privilege check failed."""


class ArchiveRestoreStageError(ArchiveRestoreError):
    """Staging, policy authorization, activation, or rollback failed in disposable Postgres."""


class ArchiveRestoreEquivalenceError(ArchiveRestoreError):
    """Restored PostgreSQL serving state failed readback or equivalence verification."""

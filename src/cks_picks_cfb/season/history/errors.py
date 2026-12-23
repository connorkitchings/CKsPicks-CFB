"""Typed errors for the append-only game-history ledger."""

from __future__ import annotations

from cks_picks_cfb.season.archive.coverage import ForbiddenReadError
from cks_picks_cfb.season.archive.errors import (
    ArchiveConflictError,
    ArchiveIntegrityError,
    ArchiveResourceLimitError,
    ArchiveValidationError,
    SeasonArchiveError,
)


class HistoryError(SeasonArchiveError):
    """Base error for the game-history ledger."""


class HistoryValidationError(HistoryError, ArchiveValidationError):
    """An event, correction chain, manifest or finalization record is malformed."""


class LedgerPrefixError(HistoryError, ArchiveValidationError):
    """A store outside the game-history ledger prefix was supplied."""


class LedgerIntegrityError(HistoryError, ArchiveIntegrityError):
    """Stored ledger bytes failed digest, size or chain verification (tamper or loss)."""


class LedgerForkError(LedgerIntegrityError):
    """Different manifest content exists for one sequence. Stop; never repair."""


class FinalizationLostError(HistoryError, ArchiveConflictError):
    """Another actor already finalized this sequence; the loser aborts.

    ``winner`` is the decision found in the existing record.
    """

    def __init__(self, message: str, *, seq: int, winner: str) -> None:
        super().__init__(message)
        self.seq = seq
        self.winner = winner


class ConditionalCreateUnavailableError(HistoryError):
    """Create-only (If-None-Match) writes could not be established. Fail closed."""


class LedgerBudgetError(HistoryError, ArchiveResourceLimitError):
    """A commit would exceed the configured ledger size budget."""


class HistoryForbiddenReadError(ForbiddenReadError):
    """A read touched a non-allowlisted table, column, held key or outcome source."""

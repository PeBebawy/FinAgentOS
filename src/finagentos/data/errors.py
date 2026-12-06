"""Error taxonomy for the persistence layer.

The storage layer has its own failure modes — a schema that is newer than the
code, a foreign key that does not resolve, a workspace path that escapes its
root — and those are distinct from the financial errors raised by
:mod:`finagentos.domain`.  Keeping them apart means a caller can distinguish
"this amount cannot be represented exactly" (a domain condition) from "this
row violates a storage constraint" (a data-integrity condition).

Every error derives from :class:`DataError`, so a caller that does not care
about the distinction can catch one type.  The classes that map onto an
existing domain condition (currency mismatch, precision loss) reuse the
domain exceptions directly rather than wrapping them, so a single ``except``
clause covers both producers.
"""

from __future__ import annotations

__all__ = [
    "AmountOverflowError",
    "BackupError",
    "ConstraintViolationError",
    "DataError",
    "DuplicateImportError",
    "MutationNotAllowedError",
    "PathEscapeError",
    "SchemaVersionError",
    "SnapshotIntegrityError",
    "WorkspaceExistsError",
    "WorkspaceNotFoundError",
]


class DataError(Exception):
    """Base class for every error raised by the storage layer."""


class WorkspaceExistsError(DataError):
    """Raised when creating a workspace whose directory already holds one."""


class WorkspaceNotFoundError(DataError):
    """Raised when opening a workspace directory that holds no database."""


class PathEscapeError(DataError):
    """Raised when a path resolves outside the authorised workspace root.

    The workspace is the only directory the product writes to by default
    (PRD §9.3).  A path that escapes it — through ``..``, a symlink or an
    absolute path on another drive — is refused rather than followed.
    """


class SchemaVersionError(DataError):
    """Raised when the stored schema is unknown, newer or has drifted.

    A checksum mismatch means the SQL of an already-applied migration changed
    in the code, which would make two databases with the same version number
    behave differently.  That is a hard stop, not a warning.
    """


class ConstraintViolationError(DataError):
    """Raised when a write violates a declared database constraint.

    Foreign-key, uniqueness and check-constraint failures are reported through
    this type, so a caller never has to parse an SQLite message.
    """


class DuplicateImportError(DataError):
    """Raised when a source file has already been imported into a workspace.

    AC-2.2 requires that re-importing the same file is *detected* rather
    than silently duplicated.  The writer refuses the second import unless
    the caller explicitly asks for a re-apply, which reuses the original
    batch and therefore reproduces the original row ids.
    """


class AmountOverflowError(DataError):
    """Raised when a monetary amount does not fit the storage integer range.

    Amounts are stored as integer minor units in a 64-bit SQLite column.
    Python integers are unbounded, so a value beyond the 64-bit range would
    be rejected by the driver with an opaque message — or, worse, be
    truncated by a careless cast.  It is refused explicitly instead.
    """


class MutationNotAllowedError(DataError):
    """Raised when an operation the storage API does not permit is attempted.

    The change log is append-only through the application interface: the
    writer offers no update or delete operation for it, and the database
    refuses such statements with a trigger.
    """


class SnapshotIntegrityError(DataError):
    """Raised when a stored snapshot does not match its recorded digest."""


class BackupError(DataError):
    """Raised when a workspace backup or restore cannot be completed safely."""

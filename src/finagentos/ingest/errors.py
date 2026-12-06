"""Error taxonomy for the ingest layer.

Import failures split into two families:

* **Configuration errors** (bad mapping, unknown mapping version) — the
  import cannot even start; nothing is read and nothing is written.
* **Source errors** (unreadable file, size limits, unsafe workbook content,
  malformed rows) — the file is read but the pipeline refuses to commit any
  financial row while a *blocking* condition stands.

Blocking row-level conditions are *not* raised as exceptions: they are
recorded in the data-quality report (AC-2.4, AC-2.6) and the pipeline
commits nothing.  Only file-level refusals (an unreadable file, a macro
workbook, an unsupported mapping) raise, because the report cannot be
produced at all in that state.
"""

from __future__ import annotations

__all__ = [
    "IngestError",
    "LimitsExceededError",
    "MappingError",
    "MappingVersionError",
    "SourceFileError",
    "UnsafeWorkbookError",
]


class IngestError(Exception):
    """Base class for every error raised by the ingest layer."""


class MappingError(IngestError):
    """Raised when a mapping file is structurally invalid."""


class MappingVersionError(MappingError):
    """Raised when a mapping declares an unsupported ``schema_version``.

    Unknown versions fail loudly with a clear message rather than being
    guessed at (AC-2.7).  The mapping is committed to the repository, so a
    new version requires a deliberate code change, not silent acceptance.
    """


class SourceFileError(IngestError):
    """Raised when the source file cannot be read at all.

    The source file is opened read-only and never written to (PRD §7.6);
    this error covers unreadable paths, undecodable text and headers that
    do not match the mapping.
    """


class LimitsExceededError(SourceFileError):
    """Raised when a source file exceeds the declared import limits.

    Import sizes are bounded (PRD §9.3): the source file size, the CSV row
    count and the XLSX archive size are checked *before* any row is parsed,
    so a hostile archive cannot exhaust memory through decompression.
    """


class UnsafeWorkbookError(SourceFileError):
    """Raised when a workbook carries content this importer refuses to read.

    Macros, external links and worksheet values that would have to be
    *evaluated* are never executed (PRD §9.3).  A macro workbook or a
    workbook with external links is refused whole; a formula cell is a
    row-level blocking condition unless the mapping explicitly allows
    cached values under a documented policy.
    """

"""Row and file limits for imports (PRD §9.3).

Import sizes are bounded *before* any row is parsed, so a hostile file — a
giant CSV or a zip bomb dressed up as a workbook — cannot exhaust memory.
The limits are generous enough for the largest legitimate import the PRD
describes (NFR-8: a 100 000-row CSV) and small enough that an accidental
or deliberate oversized file is refused with a clear message.
"""

from __future__ import annotations

from typing import Final

__all__ = [
    "MAX_ROWS",
    "MAX_SOURCE_BYTES",
    "MAX_XLSX_MEMBERS",
    "MAX_XLSX_UNCOMPRESSED_BYTES",
]

#: Largest source file accepted, in bytes (256 MiB).
MAX_SOURCE_BYTES: Final[int] = 256 * 1024 * 1024

#: Largest number of data rows accepted from one source file.
MAX_ROWS: Final[int] = 2_000_000

#: Largest number of archive members accepted inside an XLSX file.
MAX_XLSX_MEMBERS: Final[int] = 4096

#: Largest total *uncompressed* archive size accepted inside an XLSX file,
#: in bytes (512 MiB).  A compressed archive that expands beyond this is
#: refused before openpyxl ever sees it (zip-bomb protection).
MAX_XLSX_UNCOMPRESSED_BYTES: Final[int] = 512 * 1024 * 1024

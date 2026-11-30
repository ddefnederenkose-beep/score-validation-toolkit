"""CSV reading and writing that survives real-world exports.

Input files (ticker lists, trade logs, benchmark levels) are often typed or exported by people,
most often through Excel. Excel on a Mac set to an Italian (or most European) locale writes:

- a UTF-8 byte-order mark at the start of "CSV UTF-8" files, which turns the first header into
  ``\\ufeffticker``;
- ``;`` as the column separator, because ``,`` is the decimal separator;
- numbers like ``1.030,50``.

:func:`read_rows` and :func:`parse_number` accept both that format and the plain one.
:func:`atomic_write_text` makes sure a crash mid-write never leaves a half-written file behind.
"""

from __future__ import annotations

import csv
import os
import re
import tempfile
from pathlib import Path

_DOT_THOUSANDS = re.compile(r"-?\d{1,3}(\.\d{3})+")


def read_rows(path: Path, required: tuple[str, ...]) -> tuple[list[dict[str, str]], str]:
    """Rows as dicts (header names stripped of spaces/BOM) and the detected delimiter.

    Raises ``ValueError`` naming the file when a required column is missing.
    """
    text = path.read_text(encoding="utf-8-sig")
    first_line = text.splitlines()[0] if text else ""
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
    fieldnames = [(f or "").strip() for f in (reader.fieldnames or [])]
    reader.fieldnames = fieldnames
    missing = [c for c in required if c not in fieldnames]
    if missing:
        raise ValueError(f"{path}: missing columns {missing} (found {fieldnames})")
    rows = [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]
    return rows, delimiter


def parse_number(value: str, delimiter: str = ",") -> float:
    """Parse ``1030.50``, ``1,030.50``, ``1030,50`` or ``1.030,50``. Raises ``ValueError``.

    When both ``,`` and ``.`` appear, the last one is the decimal separator. A lone ``,`` is a
    decimal separator in a ``;``-delimited file and a thousands separator otherwise. In a
    ``;``-delimited file, dots in groups of three (``1.030``, ``12.345.678``) are thousands
    separators; any other lone dot (``1.03``) is a decimal point.
    """
    s = value.strip().replace(" ", "").replace("\u00a0", "")
    if not s:
        raise ValueError("empty number")
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if delimiter == ";" else s.replace(",", "")
    elif delimiter == ";" and _DOT_THOUSANDS.fullmatch(s):
        # European export: "1.030" is one thousand and thirty (decimals would use a comma).
        s = s.replace(".", "")
    return float(s)


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` via a temporary file and rename, so readers never see a
    partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise

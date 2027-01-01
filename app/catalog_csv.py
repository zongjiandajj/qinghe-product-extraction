"""The catalog CSV interchange format, independent of HTTP and storage."""

import csv
from io import StringIO

from app.domain import COMMON, EXTRA


def columns(resolved):
    return (["原条目"] if resolved else []) + ["id", "类目"] + COMMON + sum(EXTRA.values(), [])


def safe_cell(value):
    if value.lstrip().startswith(("=", "-", "+", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def encode(rows, *, resolved):
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns(resolved))
    writer.writeheader()
    for row in rows:
        writer.writerow({k: safe_cell(str(v)) for k, v in row.items()})
    return stream.getvalue().encode("utf-8-sig")

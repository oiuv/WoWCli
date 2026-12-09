"""Read an offline world SQL dump or the world member of a database ZIP."""

import csv
import re
import zipfile


def read_world_dump(path, consume):
    if path.suffix.lower() != ".zip":
        with path.open("rb") as source:
            return consume(source)
    try:
        with zipfile.ZipFile(path) as archive:
            worlds = [name for name in archive.namelist() if name.rsplit("/", 1)[-1] == "world.sql"]
            if len(worlds) != 1:
                raise ValueError("the archive must contain one world.sql dump")
            with archive.open(worlds[0]) as source:
                return consume(source)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"invalid world SQL archive: {path}") from exc


INSERT = re.compile(rb"^\s*INSERT\s+INTO\s+\x60?([a-z_0-9]+)\x60?\s+VALUES\b", re.I)
ROW = re.compile(rb"\(((?:'(?:\\.|''|[^'\\])*'|[^()'])*)\)")


def iter_insert_rows(lines, tables):
    table = None
    for line in lines:
        match = INSERT.match(line)
        if match:
            name = match[1].lower()
            table = name if name in tables else None
        if table is None:
            continue
        for row in ROW.finditer(line):
            fields = row[1].decode("utf-8", errors="replace")
            yield table, next(csv.reader([fields], quotechar="'", escapechar="\\"))
        if line.rstrip().endswith(b";"):
            table = None

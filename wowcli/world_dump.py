"""Read an offline world SQL dump or the world member of a database ZIP."""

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

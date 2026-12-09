"""Export 18414 scenario marker metadata from an offline world SQL dump."""

from collections import defaultdict
import json
import re
import zipfile


BUILD = 18414
FILENAME = "scenario-pois.json"
INSERT = re.compile(rb"^\s*INSERT\s+INTO\s+\x60?(scenario_poi(?:_points)?)\x60?\s+VALUES\b", re.I)
ROW = re.compile(rb"\(([-0-9,\s]+)\)")


def export_markers(lines):
    definitions = []
    points = defaultdict(list)
    table = None
    for line in lines:
        match = INSERT.match(line)
        if match:
            table = match.group(1).lower()
        if table is None:
            continue
        for match in ROW.finditer(line):
            values = [int(field) for field in match.group(1).split(b",")]
            if table == b"scenario_poi":
                if len(values) not in (10, 11):
                    raise ValueError("expected positional 18414 scenario_poi rows")
                definitions.append(values[:10])
            else:
                if len(values) not in (5, 6):
                    raise ValueError("expected positional 18414 scenario_poi_points rows")
                tree, marker, sequence, x, y = values[:5]
                points[tree, marker].append((sequence, x, y))
        if line.rstrip().endswith(b";"):
            table = None

    markers = defaultdict(list)
    for tree, blob, index, map_id, area, floor, _priority, _flags, effect, condition in sorted(definitions):
        vertices = points.get((tree, index))
        if vertices:
            markers[str(tree)].append({
                "blob_index": blob, "floor": floor, "world_effect_id": effect, "map_id": map_id,
                "world_map_area_id": area, "player_condition_id": condition,
                "points": [{"x": x, "y": y} for _, x, y in sorted(vertices)],
            })
    if not markers:
        raise ValueError("no scenario markers found in the 18414 world SQL dump")
    return {"build": BUILD, "markers": dict(markers)}


def read_dump(path):
    if path.suffix.lower() != ".zip":
        with path.open("rb") as source:
            return export_markers(source)
    try:
        with zipfile.ZipFile(path) as archive:
            worlds = [name for name in archive.namelist() if name.rsplit("/", 1)[-1] == "world.sql"]
            if len(worlds) != 1:
                raise ValueError("the archive must contain one world.sql dump")
            with archive.open(worlds[0]) as source:
                return export_markers(source)
    except zipfile.BadZipFile as exc:
        raise ValueError(f"invalid world SQL archive: {path}") from exc


def load_markers(directory):
    try:
        data = json.loads((directory / FILENAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or data.get("build") != BUILD or not isinstance(data.get("markers"), dict):
        raise ValueError(f"expected build {BUILD} scenario marker data in {FILENAME}")
    markers = data["markers"]
    if any(not key.isdecimal() or not isinstance(rows, list) for key, rows in markers.items()):
        raise ValueError(f"invalid marker groups in {FILENAME}")
    return {int(key): rows for key, rows in markers.items()}

"""Static destination data for natural area-trigger portals in build 18414."""

from dataclasses import dataclass
import json
import math
import re

from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.world_dump import read_world_dump


FILENAME = "travel-portals.json"
BUILD = 18414
INSERT = re.compile(rb"^\s*INSERT\s+INTO\s+\x60?areatrigger_teleport\x60?\s+VALUES\b", re.I)
NUMBER = rb"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
ROW = re.compile(
    rb"\(\s*(\d+)\s*,\s*(?:'((?:\\.|''|[^'\\])*)'|NULL)\s*,\s*(\d+)"
    + (rb"\s*,\s*(" + NUMBER + rb")") * 4 + rb"\s*\)"
)


@dataclass(frozen=True)
class Portal:
    trigger: AreaTrigger
    name: str
    target_map: int
    destination: tuple[float, float, float]


def export_portals(lines):
    portals = []
    in_insert = False
    for line in lines:
        if INSERT.match(line):
            in_insert = True
        if not in_insert:
            continue
        for match in ROW.finditer(line):
            trigger, label, map_id, x, y, z, _orientation = match.groups()
            destination = [float(point) for point in (x, y, z)]
            if not any(destination) or not all(math.isfinite(point) for point in destination):
                continue
            name = re.sub(rb"\\(.)", rb"\1", label or b"").replace(b"''", b"'").decode("utf-8", "replace")
            portals.append({"trigger_id": int(trigger), "name": name,
                            "target_map": int(map_id), "destination": destination})
        if line.rstrip().endswith(b";"):
            in_insert = False
    if not portals:
        raise ValueError("no area-trigger portal destinations found in the world SQL dump")
    return {"build": BUILD, "portals": portals}


def read_dump(path):
    return read_world_dump(path, export_portals)


def load_portals(directory, triggers):
    try:
        data = json.loads((directory / FILENAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, dict) or data.get("build") != BUILD or not isinstance(data.get("portals"), list):
        raise ValueError(f"expected build {BUILD} portal destinations in {FILENAME}")
    by_id = {trigger.id: trigger for trigger in triggers if trigger.shape in {0, 1, 4}}
    portals = []
    for row in data["portals"]:
        try:
            trigger_id, name, map_id, coordinates = (
                int(row["trigger_id"]), str(row["name"]), int(row["target_map"]), tuple(map(float, row["destination"])),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid portal row in {FILENAME}") from exc
        if len(coordinates) != 3 or not all(math.isfinite(point) for point in coordinates) or map_id < 0:
            raise ValueError(f"invalid portal destination in {FILENAME}")
        trigger = by_id.get(trigger_id)
        if trigger_id > 0 and trigger is not None and trigger.map_id != map_id:
            portals.append(Portal(trigger, name, map_id, coordinates))
    return portals

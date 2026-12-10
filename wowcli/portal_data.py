"""Static destination data for build 18414 portal and conversation routes."""

from dataclasses import dataclass
import json
import math
import re

from wowcli.gameobject_portals import export_objects
from wowcli.gossip_portals import export_gossip_portals, load_gossip_portals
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


    @property
    def key(self):
        return "area_trigger", self.trigger.id

    @property
    def source_map(self):
        return self.trigger.map_id

    @property
    def entrance(self):
        return self.trigger.center


@dataclass(frozen=True)
class GameObjectPortal:
    spawn_id: int
    entry: int
    spell_id: int
    name: str
    source_map: int
    entrance: tuple[float, float, float]
    target_map: int
    destination: tuple[float, float, float]

    @property
    def key(self):
        return "gameobject", self.spawn_id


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
    result = read_world_dump(path, export_portals)
    result["gameobjects"] = read_world_dump(path, export_objects)
    result["gossip"] = read_world_dump(path, export_gossip_portals)
    return result


def _gameobject_portals(rows, teleport_effects):
    for row in rows:
        spell, map_id = row["spell_id"], row["map_id"]
        destinations = {(target["target_map"], tuple(target["destination"])) for target in row["targets"]
                        if (spell, target["effect_index"]) in teleport_effects}
        if len(destinations) == 1:
            target_map, destination = destinations.pop()
            if target_map != map_id:
                yield GameObjectPortal(row["spawn_id"], row["entry"], spell, row["name"], map_id,
                                       tuple(row["entrance"]), target_map, destination)


def load_portals(directory, triggers, teleport_effects=()):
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
    try:
        portals.extend(_gameobject_portals(data.get("gameobjects", ()), teleport_effects))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid gameobject portal row in {FILENAME}") from exc
    try:
        portals.extend(load_gossip_portals(data.get("gossip", ()), teleport_effects))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid gossip portal row in {FILENAME}") from exc
    return portals

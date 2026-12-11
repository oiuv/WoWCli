"""Static destination data for build 18414 portal and conversation routes."""

from dataclasses import dataclass
import json
import math
import re

from wowcli.creature_portals import export_creature_portals, load_creature_portals
from wowcli.gameobject_portals import export_objects
from wowcli.gossip_portals import export_gossip_portals, load_gossip_portals
from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.world_dump import iter_insert_rows, read_world_dump


FILENAME = "travel-portals.json"
BUILD = 18414
ICECROWN_SPIRE_ENTRANCE = 5698
ICECROWN_SPIRE_EXIT = 5700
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
    blocked_destination: tuple[float, float, float] | None = None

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


def _spire_trigger_scripts(lines):
    return {int(trigger): script for _, (trigger, script) in iter_insert_rows(lines, {b"areatrigger_scripts"})
            if int(trigger) in (ICECROWN_SPIRE_ENTRANCE, ICECROWN_SPIRE_EXIT)}


def _export_spire_transfers(portals, scripts):
    for portal in portals:
        if portal["target_map"] != 631:
            continue
        trigger = portal["trigger_id"]
        if trigger == ICECROWN_SPIRE_ENTRANCE and scripts.get(trigger) == "at_icc_saurfang_portal":
            # The script takes precedence over areatrigger_teleport.
            portal.update(same_map=True, destination=(4126.35, 2769.23, 350.963),
                          blocked_destination=(-549.5, 2211.5, 539.3))
        elif trigger == ICECROWN_SPIRE_EXIT and trigger not in scripts:
            portal["same_map"] = True


def read_dump(path):
    result = read_world_dump(path, export_portals)
    _export_spire_transfers(result["portals"], read_world_dump(path, _spire_trigger_scripts))
    result["gameobjects"] = read_world_dump(path, export_objects)
    result["gossip"] = read_world_dump(path, export_gossip_portals)
    result.update(read_world_dump(path, export_creature_portals))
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
        try:
            blocked = tuple(map(float, row["blocked_destination"])) if "blocked_destination" in row else None
        except (TypeError, ValueError) as exc:
            raise ValueError(f"invalid blocked portal destination in {FILENAME}") from exc
        points = (coordinates,) if blocked is None else (coordinates, blocked)
        if map_id < 0 or any(len(point) != 3 or not all(map(math.isfinite, point)) for point in points):
            raise ValueError(f"invalid portal destination in {FILENAME}")
        trigger = by_id.get(trigger_id)
        if trigger_id > 0 and trigger is not None and (trigger.map_id != map_id or row.get("same_map") is True):
            portals.append(Portal(trigger, name, map_id, coordinates, blocked))
    try:
        portals.extend(_gameobject_portals(data.get("gameobjects", ()), teleport_effects))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid gameobject portal row in {FILENAME}") from exc
    try:
        portals.extend(load_gossip_portals(data.get("gossip", ()), teleport_effects))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid gossip portal row in {FILENAME}") from exc
    try:
        for interaction in ("spellclick", "gossip_hello", "vehicle_ride"):
            portals.extend(load_creature_portals(data.get(interaction, ()), interaction))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid creature portal row in {FILENAME}") from exc
    return portals

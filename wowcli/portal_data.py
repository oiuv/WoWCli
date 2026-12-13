"""Static destination data for build 18414 portal and conversation routes."""

from dataclasses import dataclass, replace
import json
import math
import re

from wowcli.creature_portals import export_creature_portals, load_creature_portals, load_taxi_rides
from wowcli.factions import FACTION_BY_RACE
from wowcli.gameobject_portals import (
    FORCED_PORTALS, LOCAL_DEVICES, OBJECT_QUESTS, QUEST_PORTALS, RETURN_PHASES, SERVER_TELEPORTS,
    QuestLanding, export_objects,
)
from wowcli.gossip_portals import export_gossip_portals, load_gossip_portals
from wowcli.gameplay import frozen_throne, portal_jump
from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.world_dump import iter_insert_rows, read_world_dump


FILENAME = "travel-portals.json"
BUILD = 18414
ICECROWN_SPIRE_ENTRANCE = 5698
ICECROWN_SPIRE_EXIT = 5700
LEGION_TELEPORTER = 4560
LAST_RITES_TRIGGERS = {5332, 5334, 5338, 5340}
VOLTARUS_EXITS = {5061, 5080}
# Static, walk-in area triggers with known landings on the source map.
# Other local rows can be arena recovery points or scripted quest transitions.
LOCAL_TRIGGER_MAPS = {
    527: 1, 542: 1,          # Darnassus and Rut'theran Village
    702: 0, 704: 0,          # Stormwind Mage Tower
    4311: 534, 4312: 534, 4313: 534,  # Battle for Mount Hyjal camps
    4523: 530, 4561: 530, 4562: 530,  # Socrethar's Seat and Invasion Point returns
    5051: 571, 5079: 571,    # Voltarus upper landings
    5128: 0, 5130: 0, 5132: 0, 5134: 0,  # Ebon Hold upper floor to the four wings
    5135: 0, 5136: 0, 5137: 0, 5138: 0,  # Lower floors and the ground
    5187: 571, 5190: 571,    # Garm's Rise and K3
    portal_jump.WELL: 571,    # Dalaran well
    5339: 571, 5341: 571,    # Naxxanar, Breaking Through
    5879: 1, 5880: 1,        # Firelands Forgeworks
    5893: 1, 5895: 1,        # The Inner Spire
    5931: 1, 5937: 1,        # The Crucible of Flame
    6215: 1,                  # The Hatchery
    6321: 0, 6322: 0,        # Badlands cliff and dock
    8886: 1064, 8887: 1064,  # Bleak Hollow
}
# AreaTrigger_at_legion_teleporter checks these quest and spell IDs.
LEGION_RETURNS = {"alliance": (10589, 37387), "horde": (10604, 37389)}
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
    required_faction: str | None = None
    required_quest: int | None = None
    spell_id: int | None = None

    @property
    def approach_point(self):
        return portal_jump.WELL_RIM if portal_jump.is_well(self) else None

    @property
    def transfer_on_exit(self):
        return self.trigger.id in VOLTARUS_EXITS and self.source_map == self.target_map == 571

    @property
    def key(self):
        base = "area_trigger", self.trigger.id
        return (*base, self.required_faction) if self.required_faction is not None else base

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
    spell_id: int | None
    name: str
    source_map: int
    entrance: tuple[float, float, float]
    target_map: int
    destination: tuple[float, float, float]
    required_quest: int | None = None
    quest_states: tuple[str, ...] = ()
    required_level: int | None = None
    teleport_spell_id: int | None = None
    required_faction: str | None = None
    landing: QuestLanding | None = None

    def for_player(self, play):
        # Gates available before a quest disappear with the old phase.
        # They cannot be unlocked by completing another prerequisite.
        if "none" in self.quest_states and play.quest_status(self.required_quest) not in self.quest_states:
            return None
        if self.landing is None:
            return self
        point = self.landing.for_status(play.quest_status(self.landing.quest))
        return replace(self, destination=point) if point != self.destination else self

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


def _scripted_trigger_data(lines):
    scripts, positions = {}, {}
    spell_ids = {spell for _, spell in LEGION_RETURNS.values()} | {frozen_throne.SPELL}
    throne_aura = False
    tables = {b"areatrigger_scripts", b"spell_target_position", b"spell_script_names"}
    for table, fields in iter_insert_rows(lines, tables):
        if table == b"areatrigger_scripts":
            scripts[int(fields[0])] = fields[1]
        elif table == b"spell_script_names":
            if fields[:2] == [str(frozen_throne.SPELL), "spell_frozen_throne_teleport_hack"]:
                throne_aura = True
        else:
            spell = int(fields[0])
            if spell in spell_ids and fields[1] == "0":
                point = list(map(float, fields[3:6]))
                if len(point) == 3 and all(map(math.isfinite, point)) and any(point):
                    positions[spell] = (int(fields[2]), point)
    if not throne_aura:
        positions.pop(frozen_throne.SPELL, None)
    return scripts, positions


def _export_local_transfers(portals, scripts, positions):
    for portal in portals:
        trigger = portal["trigger_id"]
        if LOCAL_TRIGGER_MAPS.get(trigger) == portal["target_map"] and trigger not in scripts:
            portal["same_map"] = True
        if portal["target_map"] == 571 and trigger in VOLTARUS_EXITS and scripts.get(trigger) == "SmartTrigger":
            # SmartTrigger consumes entry. The normal leave event reaches areatrigger_teleport.
            portal["same_map"] = True
        if portal["target_map"] == 571 and trigger in LAST_RITES_TRIGGERS and scripts.get(trigger) == "at_last_rites":
            # The quest script returns false after TeleportTo. The static transfer sets the final landing.
            portal["same_map"] = True
        if portal["target_map"] != 631:
            continue
        if trigger == ICECROWN_SPIRE_ENTRANCE and scripts.get(trigger) == "at_icc_saurfang_portal":
            # The script takes precedence over areatrigger_teleport.
            portal.update(same_map=True, destination=(4126.35, 2769.23, 350.963),
                          blocked_destination=(-549.5, 2211.5, 539.3))
        elif trigger == ICECROWN_SPIRE_EXIT and trigger not in scripts:
            portal["same_map"] = True
        elif trigger == frozen_throne.TRIGGER and scripts.get(trigger) == "at_frozen_throne_teleport":
            # The scripted stun removal uses spell_target_position, below the static trigger destination.
            target = positions.get(frozen_throne.SPELL)
            if target and target[0] == frozen_throne.MAP:
                portal.update(same_map=True, destination=target[1], spell_id=frozen_throne.SPELL)


def _export_legion_returns(portals, scripts, positions):
    if scripts.get(LEGION_TELEPORTER) != "at_legion_teleporter":
        return
    if any(portal["trigger_id"] == LEGION_TELEPORTER for portal in portals):
        return  # A realm with a static fallback needs to retain that route.
    for faction, (quest, spell) in LEGION_RETURNS.items():
        if spell in positions:
            target_map, destination = positions[spell]
            portals.append({"trigger_id": LEGION_TELEPORTER, "name": "Legion Teleporter",
                            "target_map": target_map, "destination": destination, "same_map": True,
                            "required_faction": faction, "required_quest": quest, "spell_id": spell})


def read_dump(path):
    result = read_world_dump(path, export_portals)
    scripts, positions = read_world_dump(path, _scripted_trigger_data)
    _export_local_transfers(result["portals"], scripts, positions)
    _export_legion_returns(result["portals"], scripts, positions)
    result["gameobjects"] = read_world_dump(path, export_objects)
    result["gossip"] = read_world_dump(path, export_gossip_portals)
    result.update(read_world_dump(path, export_creature_portals))
    return result


def _gameobject_portals(rows, teleport_effects, script_effects=(), force_casts=()):
    for row in rows:
        spell, map_id = row["spell_id"], row["map_id"]
        key = map_id, row["entry"]
        forced = FORCED_PORTALS.get(key)
        delivery = QUEST_PORTALS.get(key)
        link = forced or delivery
        device = LOCAL_DEVICES.get(row["entry"])
        teleport = row.get("teleport_spell_id")
        if link:
            if (spell, teleport) != (link.cast_spell, link.teleport_spell):
                continue
            if delivery:
                if (spell, 0) not in script_effects or row.get("phase_mask") != delivery.phase_mask:
                    continue
            elif (spell, teleport) not in force_casts:
                continue
        elif teleport is not None:
            continue
        effects = script_effects if row["entry"] == 191230 else teleport_effects
        if spell in SERVER_TELEPORTS:
            if not device or device.spell != spell or row.get("server_teleport") is not True:
                continue
            effects = {(spell, 0)}
        destinations = {(target["target_map"], tuple(target["destination"])) for target in row["targets"]
                        if (teleport or spell, target["effect_index"]) in effects
                        and (not delivery or target["effect_index"] == 0)}
        if len(destinations) != 1:
            continue
        target_map, destination = destinations.pop()
        landing = forced.landing if forced else None
        if link:
            if target_map != link.target_map or (landing and destination != landing.ship):
                continue
        elif device:
            if not device.accepts(map_id, spell, target_map):
                continue
            destination = device.landing or destination
        elif target_map == map_id:
            continue
        level = row.get("required_level")
        if level is not None and (type(level) is not int or level <= 0):
            raise ValueError("invalid portal level")
        if delivery:
            quest, states = delivery.quest, ("complete",)
        elif device and device.rewarded_quest:
            quest, states = device.rewarded_quest, ("rewarded",)
        elif link and row["entry"] in RETURN_PHASES:
            rule = RETURN_PHASES[row["entry"]].get(row.get("phase_mask"))
            if rule is None:
                continue
            quest, states = rule
        else:
            quest, states = OBJECT_QUESTS.get(row["entry"], (None, ()))
        yield GameObjectPortal(row["spawn_id"], row["entry"], spell, row["name"], map_id,
                               tuple(row["entrance"]), target_map, destination, quest, states, level, teleport,
                               required_faction=getattr(link or device, "required_faction", None),
                               landing=landing)


def load_portals(directory, triggers, teleport_effects=(), flight_lookup=None, *, script_effects=(), force_casts=()):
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
        faction, quest, spell = (row.get(key) for key in ("required_faction", "required_quest", "spell_id"))
        if faction is not None and faction not in FACTION_BY_RACE.values():
            raise ValueError(f"invalid portal faction in {FILENAME}")
        if quest is not None and (type(quest) is not int or quest <= 0):
            raise ValueError(f"invalid portal quest in {FILENAME}")
        if spell is not None:
            if type(spell) is not int or spell <= 0:
                raise ValueError(f"invalid area-trigger teleport spell in {FILENAME}")
            # 70860 is resolved by the aura script, not a TARGET_DEST_DB effect.
            if spell == frozen_throne.SPELL:
                if trigger_id != frozen_throne.TRIGGER or map_id != frozen_throne.MAP or row.get("same_map") is not True:
                    continue
            elif (spell, 0) not in teleport_effects:
                continue
        trigger = by_id.get(trigger_id)
        if trigger_id > 0 and trigger is not None and (trigger.map_id != map_id or row.get("same_map") is True):
            portals.append(Portal(trigger, name, map_id, coordinates, blocked, faction, quest, spell))
    try:
        portals.extend(_gameobject_portals(data.get("gameobjects", ()), teleport_effects, script_effects, force_casts))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid gameobject portal row in {FILENAME}") from exc
    try:
        portals.extend(load_gossip_portals(data.get("gossip", ()), teleport_effects))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid gossip portal row in {FILENAME}") from exc
    try:
        for interaction in ("spellclick", "gossip_hello", "vehicle_ride", "spell_area"):
            for portal in load_creature_portals(data.get(interaction, ()), interaction):
                if interaction == "spellclick" and portal.activation_spell is not None:
                    if (portal.activation_spell, 0) not in teleport_effects:
                        continue
                portals.append(portal)
        if flight_lookup and (rides := data.get("taxi_ride")):
            flights = flight_lookup({row["activation_spell"] for row in rides})
            portals.extend(load_taxi_rides(rides, flights))
        pads = load_creature_portals(data.get("proximity", ()), "proximity")
        portals.extend(pad for pad in pads if (pad.activation_spell, 0) in teleport_effects)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid creature portal row in {FILENAME}") from exc
    return portals

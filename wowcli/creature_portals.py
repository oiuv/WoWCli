"""Travel through NPC teleports, scripted rides and spell areas."""

from collections import defaultdict
from dataclasses import dataclass
import math

from wowcli import portal_visibility
from wowcli.world_dump import iter_insert_rows


# The caster on each floor pulses a teleport from its template aura.
# Values are (map, creature_template_addon aura, SpellEffect trigger spell).
ACHERUS_MAP = 609
ACHERUS_PADS = {
    29580: (ACHERUS_MAP, 54700, 54699), 29581: (ACHERUS_MAP, 54724, 54725),
    29588: (0, 54742, 54744), 29589: (0, 54745, 54746),
}
ACHERUS_GRYPHONS = {29488: 54568, 29501: 54575}
TAXI_SPEED = 32.0  # PLAYER_FLIGHT_SPEED in WaypointMovementGenerator.cpp


THRONE_SCRIPT = "npc_throne_of_the_tides_teleporter"
STONECORE_SCRIPT = "npc_stonecore_instance_portal"
FIRELANDS_SCRIPT = "npc_firelands_instance_portal"
CIRCLE_OF_THORNS = 54247
THORNS_SCRIPT = "npc_firelands_circle_of_thorns_portal"
# Value = (spell, cast flags, user type) in npc_spellclick_spells.
# Read the landing from spell_target_position and check the effect in the DBC.
SPELLCLICK_TELEPORTS = {
    (1136, "npc_siege_of_orgrimmar_portal_to_galakras", 73536): (148032, 3, 0),
    (0, "", 45731): (85317, 1, 0),
    (0, "", 45732): (85318, 1, 0),
    (571, "", 30841): (57897, 2, 1),
    (571, "", 30850): (57897, 2, 1),
    (571, "", 30852): (57897, 2, 1),
}
# Detection or phasing aura and the zone/subzone covering the spawn.
VISIBILITY_AURAS = {
    45731: (85320, 130),  # The Sepulcher
    45732: (85320, 279),  # Dalaran Crater
    30841: (57675, 4593),  # The Pit of Fiends
    30850: (57675, 4506),  # Scourgeholme
    30852: (57674, 4506),
}
# Phase masks of the three Death Gate spawns, from the visibility spells above.
DEATH_GATE_PHASES = {30841: 1, 30850: 1, 30852: 128}
# OnSpellClick defines each landing in C++. The realm checks boss progress.
SPELLCLICK_DESTINATIONS = {
    (643, THRONE_SCRIPT, 51391): (-14.72, 796.57, 808.12),
    (643, THRONE_SCRIPT, 51395): (-560.25, 819.19, 245.28),
    (725, STONECORE_SCRIPT, 51396): (1313.197, 1236.351, 246.957),
    (725, STONECORE_SCRIPT, 51397): (853.575, 999.710, 317.326),
    (720, FIRELANDS_SCRIPT, 54348): (362.498, -97.7795, 78.3288),
    (720, FIRELANDS_SCRIPT, 54367): (-359.944, 206.012, 52.32),
}


VORTEX_MAP = 657
SLIPSTREAM = 45455
SLIPSTREAM_SCRIPT = "npc_vortex_pinnacle_slipsteam"
VORTEX_RIDES = {
    371473: ((-906.08, -176.514, 665.6), 11.0),
    371471: ((-1193.67, 472.835, 634.8), 17.0),
}
# Native summons near the entrance. Once Altairus is defeated both send riders onward.
VORTEX_SHORTCUT_LANDINGS = ((-906.08, -176.51, 674.5), (-1193.67, 472.83, 644.86))
VORTEX_SHORTCUTS = (
    ((-313.26, -28.47, 626.23), (-318.152, -26.447, 627.147), VORTEX_SHORTCUT_LANDINGS),
    ((-381.66, 38.43, 625.29), (-379.0, 34.0, 627.147), VORTEX_SHORTCUT_LANDINGS[1:]),
)


GATE_MAP = 962
GATE_ROPE = 64710
GATE_ROPE_SEAT = 64740
GATE_ROPE_SCRIPT = "npc_gss_rope"
GATE_WALL_ARTILLERY = 66904
GATE_WALL_ARTILLERY_SCRIPT = "vehicle_artillery_to_wall"
GATE_JUMP_LANDING = 59481  # Jump to Wall (131497) targets the nearest landing marker.
GATE_ROPE_APPROACH_DISTANCE = 4.0


def _gate_wall_ride(entry, script, entrance, orientation, jump_landings, clickable):
    route = {"ride_trigger": "spellclick"}
    if entry == GATE_ROPE and script == GATE_ROPE_SCRIPT:
        # npc_gss_rope offsets the seat. npc_gss_rope_seat ejects 10 yards east.
        x, y, z = entrance
        orientation = float(orientation)
        dx, dy = math.cos(orientation), math.sin(orientation)
        destination = x + 1.85 * dx + 10, y + 1.85 * dy, 296.1
        # The ropes hover beyond the walkable wall. Approach from the inside lip.
        route["approach_point"] = x - GATE_ROPE_APPROACH_DISTANCE * dx, y - GATE_ROPE_APPROACH_DISTANCE * dy, z
        carrier, seconds = GATE_ROPE_SEAT, 10.0
    elif entry == GATE_WALL_ARTILLERY and script == GATE_WALL_ARTILLERY_SCRIPT and clickable and jump_landings:
        destination = min(jump_landings, key=lambda point: math.dist(entrance, point))
        carrier, seconds = GATE_WALL_ARTILLERY, 4.0
    else:
        return None
    return dict(route, destination=destination, ride_seconds=seconds, ride_carrier_entry=carrier)


# The post-Ji-Kun exit NPC casts a server-side area (141014) at its spawn.
SPELL_AREAS = {(1098, 70734): (141014, (6099.95, 4213.05, -6.35))}


DRAGON_SOUL_SCRIPT = "npc_dragon_soul_teleport"
# Immediate OnGossipHello landings in dragon_soul.cpp and dragon_soul.h.
DRAGON_SOUL_LANDINGS = {
    57287: (-1781.1884, -2375.1225, 341.350),  # Nethestrasz to the summit
    57288: (-1854.2331, -3068.6586, -178.339),  # Eiendormi to Yor'sahj
    57289: (-1743.6478, -1835.1325, -220.509),  # Valeera to Zon'ozz
    57377: (13629.356, 13612.099, 123.485),  # To the Eye of Eternity
    57378: (13444.900, -12133.299, 151.136),  # To the Skyfire
    57379: (-1811.4489, -2406.3552, 340.790),  # From the Eye to the summit
    57443: (-12109.200, 12165.965, -2.73490),  # To the Maelstrom
}


def _dragon_soul_landing(entry, height):
    if entry == 57328:  # Wyrmrest Temple returns from the two boss wings.
        if height < -200.0:
            return -1788.1086, -2374.2214, 45.6464
        return -1784.1575, -2413.6674, 45.6492
    if entry == 57882:  # Wyrmrest Base, with distinct entrance and upper returns.
        if 50.0 < height < 100.0:
            return -1810.5516, -2396.0664, 45.6659
        if height < 50.0 or height > 100.0:
            return -1768.1762, -2391.7094, 45.6463
        return None
    return DRAGON_SOUL_LANDINGS.get(entry)


@dataclass(frozen=True)
class CreaturePortal:
    spawn_id: int | None
    entry: int
    name: str
    source_map: int
    entrance: tuple[float, float, float]
    destination: tuple[float, float, float]
    interaction: str
    ride_seconds: float = 0.0
    possible_arrivals: tuple[tuple[float, float, float], ...] = ()
    approach_point: tuple[float, float, float] | None = None
    ride_trigger: str = "gossip_hello"
    ride_carrier_entry: int | None = None
    activation_spell: int | None = None
    taxi_path_id: int | None = None
    required_quest: int | None = None
    required_class: int | None = None
    visibility: tuple[tuple[portal_visibility.QuestState, ...], ...] = ()

    @property
    def target_map(self):
        return self.source_map

    @property
    def key(self):
        if self.spawn_id is None:
            return self.interaction, self.source_map, self.entry, self.entrance, self.destination
        return self.interaction, self.spawn_id


def export_creature_portals(lines):
    click_entries = {entry for _, _, entry in SPELLCLICK_DESTINATIONS.keys() | SPELLCLICK_TELEPORTS.keys()}
    entries = (click_entries | DRAGON_SOUL_LANDINGS.keys()
               | {57328, 57882, CIRCLE_OF_THORNS, SLIPSTREAM, GATE_ROPE, GATE_WALL_ARTILLERY, GATE_JUMP_LANDING}
               | {entry for _, entry in SPELL_AREAS} | ACHERUS_PADS.keys() | ACHERUS_GRYPHONS.keys())
    templates, clickable, spawns = {}, set(), []
    flights, conditions = set(), {}
    vortex_instance = False
    pad_casters, clicks, teleport_targets = {}, set(), {}
    visibility = defaultdict(list)
    visibility_keys = set(VISIBILITY_AURAS.values())
    teleports = {(map_id, spell) for map_id, _, spell in ACHERUS_PADS.values()}
    teleports.update((m, click[0]) for (m, _, _), click in SPELLCLICK_TELEPORTS.items())
    tables = {b"creature", b"creature_template", b"npc_spellclick_spells", b"instance_template",
              b"creature_template_addon", b"spell_target_position", b"conditions", b"spell_area"}
    for table, fields in iter_insert_rows(lines, tables):
        if table == b"spell_area":
            key = int(fields[0]), int(fields[1])
            if key in visibility_keys:
                visibility[key].append(portal_visibility.from_spell_area(fields))
            continue
        if table == b"conditions":
            # Only record positive conditions on the player for these two spell clicks.
            if fields[0] == "18" and ACHERUS_GRYPHONS.get(int(fields[1])) == int(fields[2]):
                if fields[6] == "0" and fields[10] == "0":
                    conditions.setdefault(int(fields[1]), set()).add((int(fields[5]), int(fields[7])))
            continue
        if table == b"instance_template":
            if fields[0] == str(VORTEX_MAP):
                vortex_instance = fields[2] == "instance_the_vortex_pinnacle"
            continue
        entry = int(fields[1] if table == b"creature" else fields[0])
        if table == b"creature_template_addon":
            if entry in ACHERUS_PADS:
                pad_map, aura, spell = ACHERUS_PADS[entry]
                if str(aura) in fields[-1].split():
                    pad_casters[pad_map, entry] = spell
            continue
        if table == b"spell_target_position":
            key = int(fields[2]), entry
            if key in teleports and fields[1] == "0":
                teleport_targets[key] = _point(fields[3:6])
            continue
        if entry not in entries:
            continue
        if table == b"creature_template":
            templates[entry] = fields[8], fields[80]
        elif table == b"npc_spellclick_spells":
            clickable.add(entry)
            spell, flags, user = map(int, fields[1:4])
            clicks.add((entry, spell, flags, user))
            if ACHERUS_GRYPHONS.get(entry) == spell and flags == 3:
                flights.add(entry)
        elif int(fields[5]):
            if entry in DEATH_GATE_PHASES and int(fields[6]) != DEATH_GATE_PHASES[entry]:
                continue
            spawns.append((int(fields[0]), entry, int(fields[2]), fields[27], fields[11:14], fields[14]))

    routes = {"spellclick": [], "gossip_hello": [], "vehicle_ride": [], "spell_area": [],
              "proximity": [], "taxi_ride": []}
    jump_landings = [_point(position) for _, entry, map_id, _, position, _ in spawns
                     if map_id == GATE_MAP and entry == GATE_JUMP_LANDING]
    for spawn, entry, map_id, spawn_script, position, orientation in spawns:
        if entry not in templates:
            continue
        name, template_script = templates[entry]
        script = spawn_script or template_script
        entrance = _point(position)
        if map_id == ACHERUS_MAP and entry in flights:
            row = {"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                   "entrance": entrance, "activation_spell": ACHERUS_GRYPHONS[entry]}
            if conditions.get(entry) == {(8, 12657), (28, 12657)}:
                row["required_quest"] = 12657  # Rewarded or complete, pending turn-in.
            if conditions.get(entry) == {(15, 32)}:
                row["required_class"] = 6
            routes["taxi_ride"].append(row)
            continue
        if spell := pad_casters.get((map_id, entry)):
            if (map_id, spell) in teleport_targets:
                routes["proximity"].append({"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                                            "entrance": entrance, "destination": teleport_targets[map_id, spell],
                                            "activation_spell": spell})
            continue
        if click := SPELLCLICK_TELEPORTS.get((map_id, script, entry)):
            spell = click[0]
            target = teleport_targets.get((map_id, spell))
            if target and (entry, *click) in clicks:
                row = {"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                       "entrance": entrance, "destination": target, "activation_spell": spell}
                if aura := VISIBILITY_AURAS.get(entry):
                    rules = visibility.get(aura)
                    if not rules or not all(rules):
                        continue
                    row["visibility"] = rules
                routes["spellclick"].append(row)
            continue
        if area := SPELL_AREAS.get((map_id, entry)):
            spell, destination = area
            routes["spell_area"].append({"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                                         "entrance": entrance, "destination": destination, "activation_spell": spell})
            continue
        if map_id == 720 and entry == CIRCLE_OF_THORNS and script == THORNS_SCRIPT:
            # Both spawns have a spell click, but firelands.cpp teleports on gossip after the event.
            interaction = "gossip_hello"
            destination = ((504.063416, 476.256317, 246.745483) if entrance[2] <= 100.0
                           else (173.153091, 283.155334, 84.603622))
        elif map_id == 967 and script == DRAGON_SOUL_SCRIPT:
            interaction = "gossip_hello"
            destination = _dragon_soul_landing(entry, entrance[2])
        elif vortex_instance and map_id == VORTEX_MAP and script == SLIPSTREAM_SCRIPT and spawn in VORTEX_RIDES:
            destination, seconds = VORTEX_RIDES[spawn]
            routes["vehicle_ride"].append({"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                                           "entrance": entrance, "destination": destination, "ride_seconds": seconds})
            continue
        elif map_id == GATE_MAP and (ride := _gate_wall_ride(entry, script, entrance, orientation,
                                                             jump_landings, entry in clickable)):
            routes["vehicle_ride"].append({"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                                           "entrance": entrance, **ride})
            continue
        elif entry in clickable:
            interaction = "spellclick"
            destination = SPELLCLICK_DESTINATIONS.get((map_id, script, entry))
        else:
            continue
        if destination is not None:
            routes[interaction].append({"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                                        "entrance": entrance, "destination": destination})
    if vortex_instance and SLIPSTREAM in templates and templates[SLIPSTREAM][1] == SLIPSTREAM_SCRIPT:
        name = templates[SLIPSTREAM][0]
        for entrance, approach, landings in VORTEX_SHORTCUTS:
            for destination in landings:
                routes["gossip_hello"].append({"spawn_id": None, "entry": SLIPSTREAM, "name": name, "map_id": VORTEX_MAP,
                                               "entrance": entrance, "destination": destination, "approach_point": approach,
                                               "possible_arrivals": landings if len(landings) > 1 else ()})
    return routes


def _point(values):
    coordinates = tuple(map(float, values))
    if len(coordinates) != 3 or not all(map(math.isfinite, coordinates)):
        raise ValueError("invalid creature portal position")
    return coordinates


def load_taxi_rides(rows, flights):
    """Join realm spell clicks to the client's actual single-map taxi paths."""
    for row in rows:
        entry, spell = row["entry"], row["activation_spell"]
        if (row["map_id"] != ACHERUS_MAP or entry not in ACHERUS_GRYPHONS
                or ACHERUS_GRYPHONS[entry] != spell or spell not in flights):
            continue
        path_id, nodes = flights[spell]
        if len(nodes) < 2 or any(node.map_id != row["map_id"] for node in nodes):
            continue
        entrance = _point(row["entrance"])
        points = [entrance, *(_point(node.position) for node in nodes)]
        length = sum(math.dist(start, end) for start, end in zip(points, points[1:]))
        yield CreaturePortal(int(row["spawn_id"]), entry, str(row["name"]), ACHERUS_MAP, entrance,
                             points[-1], "taxi_ride", ride_seconds=round(length / TAXI_SPEED, 1),
                             ride_trigger="spellclick", activation_spell=spell, taxi_path_id=path_id,
                             required_quest=row.get("required_quest"), required_class=row.get("required_class"))


def load_creature_portals(rows, interaction):
    for row in rows:
        spawn = int(row["spawn_id"]) if row["spawn_id"] is not None else None
        entry, map_id = int(row["entry"]), int(row["map_id"])
        if entry < 1 or map_id < 0 or (spawn is not None and spawn < 1):
            raise ValueError("invalid creature portal identity")
        seconds = float(row.get("ride_seconds", 0))
        if interaction == "vehicle_ride" and (not math.isfinite(seconds) or seconds <= 0):
            raise ValueError("invalid vehicle ride duration")
        possible_arrivals = tuple(_point(point) for point in row.get("possible_arrivals", ()))
        approach = row.get("approach_point")
        ride_trigger = row.get("ride_trigger", "gossip_hello")
        carrier_entry = row.get("ride_carrier_entry")
        carrier_entry = int(carrier_entry) if carrier_entry is not None else None
        activation_spell = row.get("activation_spell")
        if interaction in ("spell_area", "proximity") or activation_spell is not None:
            if type(activation_spell) is not int or activation_spell <= 0:
                raise ValueError("invalid creature portal activation spell")
        if ride_trigger not in ("gossip_hello", "spellclick") or (carrier_entry is not None and carrier_entry < 1):
            raise ValueError("invalid vehicle ride interaction")
        yield CreaturePortal(spawn, entry, str(row["name"]), map_id, _point(row["entrance"]),
                             _point(row["destination"]), interaction, seconds, possible_arrivals,
                             _point(approach) if approach is not None else None, ride_trigger, carrier_entry, activation_spell,
                             visibility=portal_visibility.load_rules(row.get("visibility", ())))

"""In-instance travel through native spell clicks and immediate NPC interactions."""

from dataclasses import dataclass
import math

from wowcli.world_dump import iter_insert_rows


THRONE_SCRIPT = "npc_throne_of_the_tides_teleporter"
# OnSpellClick in throne_of_the_tides.cpp defines both landings in map 643.
SPELLCLICK_DESTINATIONS = {
    (643, THRONE_SCRIPT, 51391): (-14.72, 796.57, 808.12),
    (643, THRONE_SCRIPT, 51395): (-560.25, 819.19, 245.28),
}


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
    spawn_id: int
    entry: int
    name: str
    source_map: int
    entrance: tuple[float, float, float]
    destination: tuple[float, float, float]
    interaction: str

    @property
    def target_map(self):
        return self.source_map

    @property
    def key(self):
        return self.interaction, self.spawn_id


def export_creature_portals(lines):
    entries = {entry for _, _, entry in SPELLCLICK_DESTINATIONS} | DRAGON_SOUL_LANDINGS.keys() | {57328, 57882}
    templates, clickable, spawns = {}, set(), []
    tables = {b"creature", b"creature_template", b"npc_spellclick_spells"}
    for table, fields in iter_insert_rows(lines, tables):
        entry = int(fields[1] if table == b"creature" else fields[0])
        if entry not in entries:
            continue
        if table == b"creature_template":
            templates[entry] = fields[8], fields[80]
        elif table == b"npc_spellclick_spells":
            clickable.add(entry)
        elif int(fields[5]):
            spawns.append((int(fields[0]), entry, int(fields[2]), fields[27], fields[11:14]))

    routes = {"spellclick": [], "gossip_hello": []}
    for spawn, entry, map_id, spawn_script, position in spawns:
        if entry not in templates:
            continue
        name, template_script = templates[entry]
        script = spawn_script or template_script
        entrance = _point(position)
        if map_id == 967 and script == DRAGON_SOUL_SCRIPT:
            interaction = "gossip_hello"
            destination = _dragon_soul_landing(entry, entrance[2])
        elif entry in clickable:
            interaction = "spellclick"
            destination = SPELLCLICK_DESTINATIONS.get((map_id, script, entry))
        else:
            continue
        if destination is not None:
            routes[interaction].append({"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                                        "entrance": entrance, "destination": destination})
    return routes


def _point(values):
    coordinates = tuple(map(float, values))
    if len(coordinates) != 3 or not all(map(math.isfinite, coordinates)):
        raise ValueError("invalid creature portal position")
    return coordinates


def load_creature_portals(rows, interaction):
    for row in rows:
        spawn, entry, map_id = (int(row[field]) for field in ("spawn_id", "entry", "map_id"))
        if min(spawn, entry) < 1 or map_id < 0:
            raise ValueError("invalid creature portal identity")
        yield CreaturePortal(spawn, entry, str(row["name"]), map_id,
                             _point(row["entrance"]), _point(row["destination"]), interaction)

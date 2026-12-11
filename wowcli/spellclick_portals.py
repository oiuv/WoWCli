"""Fixed in-instance travel through a 5.4.8 creature's native spell click."""

from dataclasses import dataclass
import math

from wowcli.world_dump import iter_insert_rows


THRONE_SCRIPT = "npc_throne_of_the_tides_teleporter"
# OnSpellClick in throne_of_the_tides.cpp defines both landings in map 643.
DESTINATIONS = {
    (643, THRONE_SCRIPT, 51391): (-14.72, 796.57, 808.12),
    (643, THRONE_SCRIPT, 51395): (-560.25, 819.19, 245.28),
}


@dataclass(frozen=True)
class SpellClickPortal:
    spawn_id: int
    entry: int
    name: str
    source_map: int
    entrance: tuple[float, float, float]
    destination: tuple[float, float, float]

    @property
    def target_map(self):
        return self.source_map

    @property
    def key(self):
        return "spellclick", self.spawn_id


def export_spellclick_portals(lines):
    entries = {entry for _, _, entry in DESTINATIONS}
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

    routes = []
    for spawn, entry, map_id, spawn_script, position in spawns:
        if entry not in templates or entry not in clickable:
            continue
        name, template_script = templates[entry]
        destination = DESTINATIONS.get((map_id, spawn_script or template_script, entry))
        if destination is not None:
            routes.append({"spawn_id": spawn, "entry": entry, "name": name, "map_id": map_id,
                           "entrance": _point(position), "destination": destination})
    return routes


def _point(values):
    coordinates = tuple(map(float, values))
    if len(coordinates) != 3 or not all(map(math.isfinite, coordinates)):
        raise ValueError("invalid spell-click portal position")
    return coordinates


def load_spellclick_portals(rows):
    for row in rows:
        spawn, entry, map_id = (int(row[field]) for field in ("spawn_id", "entry", "map_id"))
        if min(spawn, entry) < 1 or map_id < 0:
            raise ValueError("invalid spell-click portal identity")
        yield SpellClickPortal(spawn, entry, str(row["name"]), map_id, _point(row["entrance"]), _point(row["destination"]))

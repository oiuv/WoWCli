"""Fixed world portal candidates from a 5.4.8 realm's SQL tables."""

from collections import defaultdict
import math
from typing import NamedTuple

from wowcli.world_dump import iter_insert_rows


class LocalDevice(NamedTuple):
    map_id: int
    kind: int
    spell: int
    script: str
    landing: tuple[float, float, float] | None = None


# Accept only verified local links. go_nexus_portal teleports before the spell
# fires, so its C++ landing takes precedence over spell_target_position.
LOCAL_DEVICES = {
    189985: LocalDevice(578, 22, 49305, "go_nexus_portal", (985.33, 1057.04, 359.97)),
    204979: LocalDevice(644, 10, 82916, "go_halls_of_origination_transit_device_2"),
}

# go_orb_of_command casts this spell after quest 7761 has been rewarded.
SCRIPTED_TELEPORT_SPELLS = {(179879, "go_orb_of_command"): 23460}


def _spellcaster(template):
    entry, kind, script = int(template[0]), int(template[1]), template[48]
    if device := LOCAL_DEVICES.get(entry):
        if kind != device.kind or script != device.script:
            return 0
    elif script:
        return SCRIPTED_TELEPORT_SPELLS.get((entry, script), 0)
    if kind == 22 and template[16] == "0":  # A static caster with no party-owner requirement.
        return int(template[14] or 0) if template[14].isdigit() else 0
    if kind == 10 and template[33] == "0":  # A goober that casts directly rather than opening gossip.
        return int(template[24])
    return 0


def export_objects(lines):
    templates, targets = {}, defaultdict(list)
    spawns = []
    for table, fields in iter_insert_rows(lines, {b"gameobject", b"gameobject_template", b"spell_target_position"}):
        if table == b"gameobject_template":
            if len(fields) < 50:
                raise ValueError("expected positional 18414 gameobject_template rows")
            spell = _spellcaster(fields)
            if spell:
                templates[int(fields[0])] = (fields[3], spell)
        elif table == b"spell_target_position":
            if len(fields) != 7:
                raise ValueError("expected positional 18414 spell_target_position rows")
            spell, effect, map_id = map(int, fields[:3])
            destination = list(map(float, fields[3:6]))
            if any(destination) and all(math.isfinite(point) for point in destination):
                targets[spell].append({"effect_index": effect, "target_map": map_id, "destination": destination})
        else:
            if len(fields) < 22:
                raise ValueError("expected positional 18414 gameobject rows")
            if not fields[20]:
                spawns.append((int(fields[0]), int(fields[1]), int(fields[2]), tuple(map(float, fields[9:12]))))

    objects = []
    for spawn, entry, map_id, entrance in spawns:
        if entry in templates:
            name, spell = templates[entry]
            spell_targets = targets.get(spell, ())
            device = LOCAL_DEVICES.get(entry)
            if device:
                if (map_id, spell) != (device.map_id, device.spell) or not spell_targets:
                    continue
            elif not any(target["target_map"] != map_id for target in spell_targets):
                continue
            objects.append({"spawn_id": spawn, "entry": entry, "name": name, "spell_id": spell,
                            "map_id": map_id, "entrance": entrance, "targets": spell_targets})
    return objects

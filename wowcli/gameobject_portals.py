"""Fixed world portal candidates from a 5.4.8 realm's SQL tables."""

from collections import defaultdict
import math


from wowcli.world_dump import iter_insert_rows


# go_orb_of_command casts this spell after quest 7761 has been rewarded.
SCRIPTED_TELEPORT_SPELLS = {(179879, "go_orb_of_command"): 23460}


def _spellcaster(template):
    script = template[48]
    if script:
        return SCRIPTED_TELEPORT_SPELLS.get((int(template[0]), script), 0)
    kind = int(template[1])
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
            if any(target["target_map"] != map_id for target in spell_targets):
                objects.append({"spawn_id": spawn, "entry": entry, "name": name, "spell_id": spell,
                                "map_id": map_id, "entrance": entrance, "targets": spell_targets})
    return objects

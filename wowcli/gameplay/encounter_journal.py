"""Browse dungeon and raid reference data in the current play session."""

import struct

from wowcli.gameplay.instance_progress import instance_context
from wowcli.journal_data import ROLE_BITS, SOURCE
from wowcli.session import emit_data


USAGE = (
    "usage: encounter-journal [instances [name=TEXT] | map MAP_ID [difficulty=ID] | "
    "instance INSTANCE_ID [difficulty=ID] | boss ENCOUNTER_ID [difficulty=ID] "
    "[role=tank|healer|damage] | loot ENCOUNTER_ID [difficulty=ID]]"
)


def query(catalog, args, context=None):
    positional = []
    options = {}
    for arg in args:
        name, sep, value = arg.partition("=")
        if not sep:
            positional.append(arg)
        elif name in options or not value:
            raise ValueError(USAGE)
        else:
            options[name] = value
    view = positional[0] if positional else ("current" if context and context["instance_type"] else "instances")
    expected = {"current": set(), "instances": {"name"}, "map": {"difficulty"},
                "instance": {"difficulty"}, "boss": {"difficulty", "role"}, "loot": {"difficulty"}}
    if view not in expected or options.keys() - expected[view]:
        raise ValueError(USAGE)
    if view in {"instances", "current"}:
        if len(positional) > 1 or (view == "current" and positional):
            raise ValueError(USAGE)
        identifier = None
    elif len(positional) == 2 and positional[1].isdecimal():
        identifier = int(positional[1])
    else:
        raise ValueError(USAGE)
    difficulty, role = options.get("difficulty"), options.get("role")
    if difficulty is not None and (not difficulty.isdecimal() or int(difficulty) <= 0):
        raise ValueError(USAGE)
    if role is not None and role not in ROLE_BITS:
        raise ValueError(USAGE)
    difficulty = int(difficulty) if difficulty else None
    difficulty_source = "explicit" if difficulty is not None else None
    if view == "current":
        difficulty = context["difficulty_id"]
        difficulty_source = context.get("difficulty_source")
    result = {"status": "observed", "view": view, "source": SOURCE, "client_build": 18414,
              "difficulty_id": difficulty, "difficulty_source": difficulty_source}
    journal = catalog.encounter_journal
    if view == "instances":
        name = options.get("name", "").casefold()
        instances = [row for row in journal.instances.values() if name in row["name"].casefold()]
        return dict(result, instances=sorted(instances, key=lambda row: row["name"].casefold()))
    if view in {"current", "map"}:
        map_id = context["map_id"] if view == "current" else identifier
        rows = journal.instances_for_map(map_id)
        if not rows:
            return dict(result, status="not_found", map_id=map_id, instances=[])
        if not journal.supports_difficulty(map_id, difficulty):
            return dict(result, status="difficulty_unavailable", map_id=map_id, instances=[])
        instances = [journal.instance(row["instance_id"], difficulty) for row in rows]
        return dict(result, map_id=map_id, instances=instances)
    try:
        if view == "instance":
            map_id = journal.instances[identifier]["map_id"]
            if not journal.supports_difficulty(map_id, difficulty):
                return dict(result, status="difficulty_unavailable", instance_id=identifier)
            return dict(result, instance=journal.instance(identifier, difficulty))
        detail = journal.boss(identifier, difficulty, role) if view == "boss" else journal.loot(identifier, difficulty)
    except KeyError:
        return dict(result, status="not_found", id=identifier)
    if detail is None:
        return dict(result, status="difficulty_unavailable", encounter_id=identifier)
    return dict(result, encounter=detail, **({"role": role} if view == "boss" else {}))


def execute(world, args):
    context = instance_context(world) if not args else None
    try:
        result = query(world.client_catalog, args, context)
    except (OSError, struct.error) as exc:
        result = {"status": "data_unavailable", "source": SOURCE, "error": str(exc)}
    emit_data(world, "encounter_journal", result)

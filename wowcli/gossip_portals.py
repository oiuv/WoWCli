"""Cross-map destinations offered through ordinary 18414 SmartAI conversations."""

from collections import defaultdict, deque
from dataclasses import dataclass
from functools import cache
import math

from wowcli.world_dump import iter_insert_rows


GOSSIP_SELECT, LINK = 62, 61
TELEPORT, CAST, INVOKER_CAST = 62, 11, 85
ACTION_INVOKER = 7
SPAWN_TABLES = {b"creature": ("unit", 11, 27), b"gameobject": ("go", 9, 20)}
SCRIPT_KINDS = {"0": "unit", "1": "go"}


@dataclass(frozen=True)
class GossipPortal:
    source_kind: str
    spawn_id: int
    entry: int
    name: str
    source_map: int
    entrance: tuple[float, float, float]
    choices: tuple[tuple[int, int], ...]
    target_map: int
    destination: tuple[float, float, float]

    @property
    def key(self):
        return "gossip", self.source_kind, self.spawn_id, self.choices


def _coordinates(values):
    point = tuple(map(float, values))
    if len(point) != 3 or not all(math.isfinite(axis) for axis in point):
        raise ValueError("invalid gossip portal coordinates")
    return point


def _template(table, fields):
    if table == b"creature_template":
        if len(fields) != 82:
            raise ValueError("expected positional 18414 creature_template rows")
        if fields[60] == "SmartAI" and not fields[80]:
            return "unit", fields[8], int(fields[12])
    else:
        if len(fields) != 50:
            raise ValueError("expected positional 18414 gameobject_template rows")
        menu_column = {"2": 17, "10": 33}.get(fields[1])
        if fields[47] == "SmartGameObjectAI" and not fields[48] and menu_column is not None:
            return "go", fields[3], int(fields[menu_column])
    return None


def _menu_paths(options, root):
    paths = {root: ()}
    pending = deque([root])
    while pending:
        menu = pending.popleft()
        for option, submenu in sorted(options.get(menu, {}).items()):
            if submenu > 0 and submenu not in paths:
                paths[submenu] = (*paths[menu], (menu, option))
                pending.append(submenu)
    return paths


def _actions(scripts, start):
    yield start
    seen = {int(start[2])}
    follow = int(start[3])
    while follow and follow not in seen:
        seen.add(follow)
        fields = scripts.get(follow)
        if fields is None or int(fields[4]) != LINK:
            break
        yield fields
        follow = int(fields[3])


def _destinations(scripts, row, spell_targets):
    for action in _actions(scripts, row):
        opcode, parameter, target = map(int, (action[13], action[14], action[20]))
        if target != ACTION_INVOKER or action[6] != "100":
            continue
        if opcode == TELEPORT:
            position = _coordinates(action[25:28])
            if any(position):
                yield parameter, position, None
        elif opcode in (CAST, INVOKER_CAST):
            for map_id, position, effect in spell_targets.get(parameter, ()):
                yield map_id, position, (parameter, effect)


def export_gossip_portals(lines):
    templates, spawns = {}, []
    scripts, options, targets = defaultdict(dict), defaultdict(dict), defaultdict(list)
    tables = {b"creature_template", b"gameobject_template", b"gossip_menu_option",
              b"smart_scripts", b"spell_target_position", *SPAWN_TABLES}
    for table, fields in iter_insert_rows(lines, tables):
        if table in SPAWN_TABLES:
            kind, position, script = SPAWN_TABLES[table]
            if len(fields) <= script:
                raise ValueError("expected positional 18414 spawn rows")
            if not fields[script]:
                spawns.append((kind, *map(int, fields[:3]), *fields[position:position + 3]))
        elif table in {b"creature_template", b"gameobject_template"}:
            template = _template(table, fields)
            if template and template[2] > 0:
                kind, name, root = template
                templates[kind, int(fields[0])] = name, root
        elif table == b"smart_scripts":
            if len(fields) != 30:
                raise ValueError("expected positional 18414 smart_scripts rows")
            kind = SCRIPT_KINDS.get(fields[1])
            if kind:
                rows = scripts[kind, int(fields[0])]
                if int(fields[4]) in (GOSSIP_SELECT, LINK):
                    rows[int(fields[2])] = fields
        elif table == b"gossip_menu_option":
            if len(fields) != 14:
                raise ValueError("expected positional 18414 gossip_menu_option rows")
            if fields[5] == "1" and fields[9:11] == ["0", "0"]:
                options[int(fields[0])][int(fields[1])] = int(fields[7])
        else:
            if len(fields) != 7:
                raise ValueError("expected positional 18414 spell_target_position rows")
            spell, effect, map_id = map(int, fields[:3])
            point = _coordinates(fields[3:6])
            if any(point):
                targets[spell].append((map_id, point, effect))

    @cache
    def choices_for(reference, root):
        paths = _menu_paths(options, root)
        rows = scripts.get(reference, {})
        selections = defaultdict(set)
        for row in rows.values():
            if int(row[4]) != GOSSIP_SELECT:
                continue
            menu, option = map(int, row[8:10])
            if menu in paths and option in options.get(menu, {}):
                choices = (*paths[menu], (menu, option))
                selections[choices].update(_destinations(rows, row, targets))
        return selections

    result = []
    for kind, spawn, entry, source, x, y, z in spawns:
        template = templates.get((kind, entry))
        if template is None:
            continue
        name, root = template
        reference = (kind, -spawn) if (kind, -spawn) in scripts else (kind, entry)
        for choices, destinations in choices_for(reference, root).items():
            if any(target != source for target, _, _ in destinations):
                rows = [
                    {"target_map": target, "destination": point, "spell_effect": effect}
                    for target, point, effect in sorted(destinations, key=lambda row: (row[0], row[1], row[2] or (0, 0)))
                ]
                result.append(dict(source_kind=kind, spawn_id=spawn, entry=entry, name=name, map_id=source,
                                   entrance=_coordinates((x, y, z)), choices=choices, targets=rows))
    return result


def load_gossip_portals(rows, teleport_effects):
    for row in rows:
        source, kind = int(row["map_id"]), row["source_kind"]
        spawn, entry = int(row["spawn_id"]), int(row["entry"])
        choices = tuple((int(menu), int(option)) for menu, option in row["choices"])
        if (source < 0 or kind not in ("unit", "go") or min(spawn, entry) < 1
                or not choices or any(menu < 1 or option < 0 for menu, option in choices)):
            raise ValueError("invalid gossip portal fields")
        destinations = {
            (int(target["target_map"]), _coordinates(target["destination"])) for target in row["targets"]
            if target["spell_effect"] is None or tuple(target["spell_effect"]) in teleport_effects
        }
        if len(destinations) != 1:
            continue
        map_id, position = destinations.pop()
        if map_id >= 0 and map_id != source:
            yield GossipPortal(kind, spawn, entry, str(row["name"]), source, _coordinates(row["entrance"]),
                               choices, map_id, position)

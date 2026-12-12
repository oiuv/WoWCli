"""Travel destinations offered through ordinary 18414 conversations."""

from collections import defaultdict, deque
from dataclasses import dataclass
from functools import cache
import math

from wowcli.portal_visibility import QuestState, load_rules
from wowcli.world_dump import iter_insert_rows


GOSSIP_SELECT, LINK = 62, 61
TELEPORT, CAST, INVOKER_CAST = 62, 11, 85
ACTION_INVOKER = 7
SPAWN_TABLES = {b"creature": ("unit", 11, 27), b"gameobject": ("go", 9, 20)}
SCRIPT_KINDS = {"0": "unit", "1": "go"}
# Fixed cross-map choices defined by C++ rather than the SQL gossip tables.
SCRIPTED_CHOICES = {
    ("unit", "npc_shang_xi_choose_faction", 860): (
        (25, "I would like to go to Stormwind", 0, (-8866.55, 671.93, 97.90)),
        (26, "I would like to go to Orgrimmar", 1, (1577.30, -4453.64, 15.68)),
    ),
}

# These C++ choices use a native menu option and a spell destination stored in the dump.
SCRIPTED_SPELL_CHOICES = {
    ("unit", "npc_zephyr", 530): (9205, 0, 37778),
}

# Native menu -> (option, incomplete quest, same-map landing). The script
# grants objective credit and teleports directly without a travel spell.
SCRIPTED_QUEST_CHOICES = {
    ("unit", "npc_mostrasz_56314", 0, 56314, 56314): (0, 29934, (14.685211, -1463.118896, 173.92)),
}

# These scripts share a progress-dependent menu across their instance checkpoints.
# Ulduar's database destinations follow the 18414 server spell corrections.
INSTANCE_CHECKPOINTS = {
    # Spirit of Olum offers one database option once Naj'entus and Supremus are defeated.
    ("unit", "npc_spirit_of_olum", 564): {41566: 0},
    # Berthold adds the library option after Shade of Aran is defeated.
    ("unit", "npc_berthold", 532): {39567: 3},
    ("go", "go_ulduar_teleporter", 603): {
        64014: "Teleport to the Expedition Base Camp.",
        64032: "Teleport to the Formation Grounds.",
        64028: "Teleport to the Colossal Forge.",
        64031: "Teleport to the Scrapyard.",
        64030: "Teleport to the Antechamber of Ulduar.",
        64029: "Teleport to the Shattered Walkway.",
        64024: "Teleport to the Conservatory of Life.",
        64025: "Teleport to the Spark of Imagination.",
        64027: "Teleport to the Prison of Yogg-Saron.",
    },
    ("go", "go_well_of_eternity_teleport", 939): {
        107934: "Teleport to Start.",
        107979: "Teleport to Azshara's Palace.",
        107691: "Teleport to Well of Eternity.",
    },
    ("go", "go_end_time_teleport", 938): {
        102564: "Entryway of Time.",
        102579: "Ruby Dragonshrine.",
        104761: "Emerald Dragonshrine.",
        102126: "Azure Dragonshrine.",
        103868: "Obsidian Dragonshrine.",
        104764: "Bronze Dragonshrine.",
    },
}


# Native NearTeleportTo landings are defined by the corresponding instance scripts.
DIRECT_INSTANCE_CHECKPOINTS = {
    ("unit", "npc_chromie", 595): {
        "Take me to the entrance of Stratholme.": ((1810.29, 1280.57, 142.325),),
    },
    ("go", "go_halls_of_origination_transit_device", 644): {
        "Teleport to Chamber of Prophecy.": ((-536.372, 193.001, 80.238),),
        # The live C++ menu uses this spelling.
        "Teleport to Tobm of the Earthrager.": ((-506.194, -337.028, 162.363),),
        "Teleport to The Vaults of Lights.": ((-276.288, 366.781, 75.8439),),
    },
    ("go", "go_deadmines_teleport", 36): {
        "Teleport to entrance.": ((-64.1528, -385.99, 53.192),),
        "Teleport to The Mast Room.": ((-305.321, -491.292, 49.232),),
        "Teleport to The Foundry.": ((-201.096, -606.05, 19.3022),),
        "Teleport to Ironclad Cove.": ((-129.915, -788.898, 17.3409),),
    },
    ("unit", "npc_haunted_stable_hand_portal", 33): {
        # Ashbury and Springvale unlock different landings with identical menu text.
        "Teleport to The Courtyard.": ((-224.482, 2199.782, 79.761), (-249.633, 2261.914, 100.890)),
        "Teleport to Dining Hall.": ((-254.083, 2283.067, 74.9995),),
        "Teleport to Lower Observatory.": ((-166.63, 2180.783, 129.255),),
    },
}


CHECKPOINT_APPROACH_DETOURS = {
    # The entrance device's shortest mesh approach crosses the dungeon exit.
    (644, 542237): (6487, (-942.0, 479.0, 52.682)),
}


ICECROWN_CHECKPOINT_SCRIPT = ("go", "icecrown_citadel_teleport", 631)
# These database gossip option IDs stay fixed as the raid unlocks choices.
ICECROWN_CHECKPOINTS = (
    (0, 70781, 202242),  # Light's Hammer
    (1, 70856, 202243),  # Oratory of the Damned
    (2, 70857, 202244),  # Rampart of Skulls
    (3, 70858, 202245),  # Deathbringer's Rise
    (4, 70859, 202235),  # Upper Spire
    (5, 70861, 202246),  # Sindragosa's Lair
)


@dataclass(frozen=True)
class GossipPortal:
    source_kind: str
    spawn_id: int
    entry: int
    name: str
    source_map: int
    entrance: tuple[float, float, float]
    choices: tuple[tuple[int | None, int | str], ...]
    target_map: int
    destination: tuple[float, float, float]

    required_race: int | None = None
    checkpoint_network: str | None = None
    possible_arrivals: tuple[tuple[float, float, float], ...] = ()
    approach_detour: tuple[int, tuple[float, float, float]] | None = None
    required_faction: str | None = None
    visibility: tuple[tuple[QuestState, ...], ...] = ()

    @property
    def key(self):
        base = "gossip", self.source_kind, self.spawn_id, self.choices
        return (*base, self.destination) if self.possible_arrivals else base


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


def _checkpoint_destinations(script_key, entry, targets):
    source = script_key[2]
    if script_key == ICECROWN_CHECKPOINT_SCRIPT:
        spells = ((spell, option) for option, spell, destination_pad in ICECROWN_CHECKPOINTS if entry != destination_pad)
    else:
        spells = INSTANCE_CHECKPOINTS.get(script_key, {}).items()
    for spell, option in spells:
        positions = [position for target, position, effect in targets.get(spell, ()) if target == source and effect == 0]
        yield option, positions, False
    for option, positions in DIRECT_INSTANCE_CHECKPOINTS.get(script_key, {}).items():
        yield option, positions, len(positions) > 1


def _menu_rewards(choices, conditions):
    """A single, positive QUESTREWARDED condition on a native menu option."""
    for choice in choices:
        rules = conditions.get(choice, ())
        if len(rules) != 1:
            continue  # Other groups can allow this option without the reward.
        rule = rules[0]
        if rule[3:7] == ["0", "0", "8", "0"] and rule[8:11] == ["0", "0", "0"]:
            yield int(rule[7]), 64  # QuestStatus rewarded bit


def export_gossip_portals(lines):
    templates, scripted_templates, spawns = {}, {}, []
    scripts, options, targets = defaultdict(dict), defaultdict(dict), defaultdict(list)
    conditions = defaultdict(list)
    tables = {b"creature_template", b"gameobject_template", b"gossip_menu_option", b"conditions",
              b"smart_scripts", b"spell_target_position", *SPAWN_TABLES}
    for table, fields in iter_insert_rows(lines, tables):
        if table in SPAWN_TABLES:
            kind, position, script = SPAWN_TABLES[table]
            if len(fields) <= script:
                raise ValueError("expected positional 18414 spawn rows")
            spawn_mask = int(fields[5])
            spawns.append((kind, *map(int, fields[:3]), spawn_mask, fields[script], fields[position:position + 3]))
        elif table in {b"creature_template", b"gameobject_template"}:
            template = _template(table, fields)
            if template and template[2] > 0:
                kind, name, root = template
                templates[kind, int(fields[0])] = name, root
            kind, label, script = ("unit", 8, 80) if table == b"creature_template" else ("go", 3, 48)
            menu = int(fields[12]) if kind == "unit" else None
            scripted_templates[kind, int(fields[0])] = fields[label], fields[script], menu
        elif table == b"smart_scripts":
            if len(fields) != 30:
                raise ValueError("expected positional 18414 smart_scripts rows")
            kind = SCRIPT_KINDS.get(fields[1])
            if kind:
                rows = scripts[kind, int(fields[0])]
                if int(fields[4]) in (GOSSIP_SELECT, LINK):
                    rows[int(fields[2])] = fields
        elif table == b"conditions":
            if fields[0] == "15":  # CONDITION_SOURCE_TYPE_GOSSIP_MENU_OPTION
                conditions[int(fields[1]), int(fields[2])].append(fields)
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
    for kind, spawn, entry, source, spawn_mask, spawn_script, coordinates in spawns:
        scripted = scripted_templates.get((kind, entry))
        if scripted is not None and spawn_mask:
            name, template_script, root_menu = scripted
            script_key = kind, spawn_script or template_script, source
            for option, positions, alternative_landings in _checkpoint_destinations(script_key, entry, targets):
                entrance = _coordinates(coordinates)
                destinations = [
                    {"target_map": source, "destination": position, "spell_effect": None}
                    for position in positions if alternative_landings or math.dist(entrance, position) > 2.0
                ]
                if destinations:
                    checkpoint = dict(source_kind=kind, spawn_id=spawn, entry=entry, name=name, map_id=source,
                                      entrance=entrance, choices=[(None, option)], targets=destinations,
                                      instance_checkpoint=True)
                    if script_key in INSTANCE_CHECKPOINTS or script_key in DIRECT_INSTANCE_CHECKPOINTS:
                        checkpoint["checkpoint_network"] = script_key[1]
                    if alternative_landings:
                        checkpoint["alternative_landings"] = True
                    detour = CHECKPOINT_APPROACH_DETOURS.get((source, spawn))
                    if detour is not None:
                        trigger_id, waypoint = detour
                        checkpoint["approach_detour"] = {"avoid_trigger_id": trigger_id, "waypoint": waypoint}
                    result.append(checkpoint)
        if scripted is not None and spawn_mask & 1:
            for race, option, target, position in SCRIPTED_CHOICES.get(script_key, ()):
                result.append(dict(source_kind=kind, spawn_id=spawn, entry=entry, name=name, map_id=source,
                                   entrance=_coordinates(coordinates), choices=[(None, option)], required_race=race,
                                   targets=[{"target_map": target, "destination": position, "spell_effect": None}]))
            quest_choice = SCRIPTED_QUEST_CHOICES.get((*script_key, entry, root_menu))
            if quest_choice:
                option, quest, position = quest_choice
                if options.get(root_menu, {}).get(option) == 0:
                    result.append(dict(source_kind=kind, spawn_id=spawn, entry=entry, name=name, map_id=source,
                                       entrance=_coordinates(coordinates), choices=[(root_menu, option)],
                                       required_quest=quest, targets=[
                                           {"target_map": source, "destination": position, "spell_effect": None}
                                       ]))
            spell_choice = SCRIPTED_SPELL_CHOICES.get(script_key)
            if spell_choice:
                menu, option, spell = spell_choice
                destinations = targets.get(spell, ())
                if options.get(menu, {}).get(option) == 0 and any(target != source for target, _, _ in destinations):
                    result.append(dict(source_kind=kind, spawn_id=spawn, entry=entry, name=name, map_id=source,
                                       entrance=_coordinates(coordinates), choices=[(menu, option)], targets=[
                                           {"target_map": target, "destination": position, "spell_effect": (spell, effect)}
                                           for target, position, effect in destinations
                                       ]))
        if spawn_script:
            continue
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
                portal = dict(source_kind=kind, spawn_id=spawn, entry=entry, name=name, map_id=source,
                              entrance=_coordinates(coordinates), choices=choices, targets=rows)
                if rewards := list(_menu_rewards(choices, conditions)):
                    portal["visibility"] = [rewards]
                result.append(portal)
    return result


def load_gossip_portals(rows, teleport_effects):
    for row in rows:
        source, kind = int(row["map_id"]), row["source_kind"]
        spawn, entry = int(row["spawn_id"]), int(row["entry"])
        race = row.get("required_race")
        if race is not None:
            race = int(race)
        checkpoint = row.get("instance_checkpoint") is True
        network = row.get("checkpoint_network") if checkpoint else None
        quest = row.get("required_quest")
        if quest is not None and (type(quest) is not int or quest <= 0 or checkpoint or race is not None):
            raise ValueError("invalid gossip portal quest")
        if race is not None or checkpoint:
            choices = tuple((menu, option) for menu, option in row["choices"])
            valid_choices = False
            if len(choices) == 1 and choices[0][0] is None:
                selector = choices[0][1]
                valid_choices = (isinstance(selector, str) and bool(selector.strip())
                                 or (checkpoint and type(selector) is int and selector >= 0))
        else:
            choices = tuple((int(menu), int(option)) for menu, option in row["choices"])
            valid_choices = choices and all(menu > 0 and option >= 0 for menu, option in choices)
        if source < 0 or kind not in ("unit", "go") or min(spawn, entry) < 1 or not valid_choices:
            raise ValueError("invalid gossip portal fields")
        destinations = {
            (int(target["target_map"]), _coordinates(target["destination"])) for target in row["targets"]
            if target["spell_effect"] is None or tuple(target["spell_effect"]) in teleport_effects
        }
        possible_arrivals = ()
        if checkpoint and row.get("alternative_landings") is True:
            if len(destinations) > 1 and all(map_id == source for map_id, _ in destinations):
                possible_arrivals = tuple(sorted(position for _, position in destinations))
        if len(destinations) != 1 and not possible_arrivals:
            continue
        entrance = _coordinates(row["entrance"])
        detour = row.get("approach_detour")
        approach_detour = None
        if detour is not None:
            trigger_id = int(detour["avoid_trigger_id"])
            if trigger_id <= 0:
                raise ValueError("invalid gossip portal approach trigger")
            approach_detour = trigger_id, _coordinates(detour["waypoint"])
        for map_id, position in sorted(destinations):
            if possible_arrivals and math.dist(entrance, position) <= 2.0:
                continue
            if map_id >= 0 and (map_id == source) == (checkpoint or quest is not None):
                faction, visibility = None, load_rules(row.get("visibility", ()))
                if quest is not None:
                    visibility = ((QuestState(quest, ("incomplete",)),),)
                if (kind, source, entry, map_id) == ("unit", 0, 66292, 870) and choices[0][0] == 14971:
                    # Sky Admiral Rogers is in phase 1686. Both menu paths end
                    # in a choice that requires The Mission in progress.
                    faction = "alliance"
                    phase = (QuestState(29547, ("rewarded",)), QuestState(29548, ("incomplete",)))
                    visibility = tuple((*phase, *rules) for rules in visibility) or (phase,)
                yield GossipPortal(kind, spawn, entry, str(row["name"]), source, entrance,
                                   choices, map_id, position, race, network, possible_arrivals, approach_detour,
                                   required_faction=faction, visibility=visibility)

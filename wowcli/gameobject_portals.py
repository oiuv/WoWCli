"""Fixed world portal candidates from a 5.4.8 realm's SQL tables."""

from collections import defaultdict
import math
from typing import NamedTuple

from wowcli.world_dump import iter_insert_rows


class QuestLanding(NamedTuple):
    quest: int
    ship: tuple[float, float, float]
    base: tuple[float, float, float]

    def for_status(self, status):
        return self.ship if status in ("none", "incomplete") else self.base


class ForcedPortal(NamedTuple):
    cast_spell: int
    teleport_spell: int
    target_map: int
    required_faction: str | None = None
    landing: QuestLanding | None = None


class QuestPortal(NamedTuple):
    cast_spell: int
    teleport_spell: int
    target_map: int
    required_faction: str
    quest: int
    phase_mask: int


# Spell::EffectScriptEffect reads the next spell from effect 0 and checks
# the quest in effect 1. The letter is delivered in the Acherus quest phase.
QUEST_PORTALS = {
    (0, 193052): QuestPortal(58418, 58419, 1, "horde", 13189, 256),
    (0, 193053): QuestPortal(58420, 58421, 0, "alliance", 13188, 256),
}


# The object makes its user cast a second spell (SPELL_EFFECT_FORCE_CAST).
# Only join verified routes. The DBC must confirm both effects at load time.
FORCED_PORTALS = {
    (870, 212558): ForcedPortal(122716, 122717, 870),
    (870, 212634): ForcedPortal(122727, 122726, 870),
    # Eastern Kingdoms
    (0, 206594): ForcedPortal(88339, 121860, 732, "alliance"),
    (0, 215457): ForcedPortal(130703, 130702, 870, "alliance"),
    # Kalimdor
    (1, 206595): ForcedPortal(88341, 121861, 732, "horde"),
    (1, 207995): ForcedPortal(32268, 121850, 530, "alliance"),
    (1, 215424): ForcedPortal(130698, 130696, 870, "horde"),
    # Outland and the Exodar
    (530, 183323): ForcedPortal(17609, 121852, 1, "horde"),
    (530, 183325): ForcedPortal(17334, 121857, 0, "alliance"),
    (530, 195139): ForcedPortal(17334, 121857, 0, "alliance"),
    (530, 195140): ForcedPortal(17609, 121852, 1, "horde"),
    (530, 207996): ForcedPortal(17608, 121849, 1, "alliance"),
    # Dalaran
    (571, 190960): ForcedPortal(17334, 121857, 0, "alliance"),
    (571, 191009): ForcedPortal(17609, 121852, 1, "horde"),
    # Pandaria
    (870, 183317): ForcedPortal(17608, 121849, 1, "alliance"),
    (870, 183325): ForcedPortal(17334, 121857, 0, "alliance"),
    (870, 190960): ForcedPortal(17334, 121857, 0, "alliance"),
    (870, 207995): ForcedPortal(32268, 121850, 530, "alliance"),
    (870, 207996): ForcedPortal(17608, 121849, 1, "alliance"),
    (870, 210804): ForcedPortal(123074, 123073, 1, "horde"),
    (870, 210805): ForcedPortal(123072, 123071, 0, "alliance"),
    (870, 215112): ForcedPortal(53141, 121847, 571, "horde"),
    (870, 215113): ForcedPortal(35718, 121854, 530, "horde"),
    (870, 215116): ForcedPortal(17608, 121849, 1, "alliance"),
    (870, 215117): ForcedPortal(32268, 121850, 530, "alliance"),
    (870, 215118): ForcedPortal(44089, 121851, 0, "alliance"),
    (870, 215119): ForcedPortal(17334, 121857, 0, "alliance"),
    (870, 215120): ForcedPortal(33728, 121853, 530, "alliance"),
    (870, 215121): ForcedPortal(53141, 121847, 571, "alliance"),
    (870, 215124): ForcedPortal(17611, 121862, 0, "horde"),
    (870, 215125): ForcedPortal(17610, 121859, 1, "horde"),
    (870, 215126): ForcedPortal(32270, 121855, 530, "horde"),
    (870, 215127): ForcedPortal(123074, 123073, 1, "horde"),
    # spell_gen_portal_to_isle_of_thunder chooses one of two faction landings.
    (870, 218462): ForcedPortal(138022, 138021, 1064, "horde", QuestLanding(
        32212, (6707.11, 6487.88, 4.7136), (7253.94, 6279.22, 19.381))),
    (870, 218463): ForcedPortal(138024, 138023, 1064, "alliance", QuestLanding(
        32644, (5672.19, 6215.18, 12.967), (6122.92, 4981.45, 36.893))),
    (1064, 218638): ForcedPortal(138816, 138815, 870, "horde"),
    (1064, 218639): ForcedPortal(138819, 138818, 870, "alliance"),
}


class LocalDevice(NamedTuple):
    map_id: int
    kind: int
    spell: int
    script: str = ""
    landing: tuple[float, float, float] | None = None
    allow_cross_map: bool = False
    required_faction: str | None = None
    target_map: int | None = None
    rewarded_quest: int | None = None
    extra_sources: tuple[int, ...] = ()

    def accepts(self, source, spell, target):
        if self.target_map is not None:
            return source in (self.map_id, *self.extra_sources) and (spell, target) == (self.spell, self.target_map)
        return self.spell == spell and (self.allow_cross_map if source != target else source == self.map_id)


def _capital(source, spell, target, quest):
    faction = "alliance" if source == 0 else "horde"
    return LocalDevice(source, 22, spell, required_faction=faction, target_map=target, rewarded_quest=quest)


# Vashj'ir and capital return spells exist only in the realm's spell tables.
SERVER_TELEPORTS = {84505, 84506, 90244, 90245}


# Accept only verified local links. go_nexus_portal teleports before the spell
# fires, so its C++ landing takes precedence over spell_target_position.
LOCAL_DEVICES = {
    191229: LocalDevice(571, 10, 42953, "go_tele_to_violet_stand"),
    191230: LocalDevice(571, 10, 54620, "go_tele_to_dalaran_crystal"),
    189985: LocalDevice(578, 22, 49305, "go_nexus_portal", (985.33, 1057.04, 359.97)),
    204979: LocalDevice(644, 10, 82916, "go_halls_of_origination_transit_device_2"),
    # Static spellcasters and goober pairs with one matching DBC/SQL destination.
    # Naxxramas wing returns and central orbs.
    181575: LocalDevice(533, 10, 28444),
    181576: LocalDevice(533, 10, 28444),
    181577: LocalDevice(533, 10, 28444),
    181578: LocalDevice(533, 10, 28444),
    202277: LocalDevice(533, 10, 72613),
    202278: LocalDevice(533, 10, 72617),
    # Northrend
    193952: LocalDevice(571, 22, 60905),
    194011: LocalDevice(571, 22, 61419),
    194012: LocalDevice(571, 22, 61420),
    # Blasted Lands. The same capital portals occur on three continents.
    195141: LocalDevice(0, 22, 65728, allow_cross_map=True),
    195142: LocalDevice(0, 22, 65729, allow_cross_map=True),
    203180: LocalDevice(0, 10, 76897),
    203181: LocalDevice(0, 10, 76896),
    203752: LocalDevice(0, 10, 78923),
    203753: LocalDevice(0, 10, 78924),
    # Capital portal rings. object_visibility_state requires a rewarded quest.
    207686: _capital(1, 82621, 0, 28717),    # Twilight Highlands
    207687: _capital(1, 94564, 1, 28557),    # Uldum
    207688: _capital(1, 94565, 1, 25316),    # Hyjal
    207689: _capital(1, 84513, 646, 27123),  # Deepholm
    207690: _capital(1, 90244, 0, 25924),    # Vashj'ir
    207691: _capital(0, 90245, 0, 14482),
    207692: _capital(0, 94565, 1, 25316),
    207693: _capital(0, 84515, 646, 27123),
    207694: _capital(0, 85545, 0, 28716),
    207695: _capital(0, 94564, 1, 28558),
    # Capital returns. Hour of Twilight uses the same Horde gate as Mount Hyjal.
    205272: LocalDevice(646, 22, 84505, required_faction="alliance", target_map=0),
    205273: LocalDevice(646, 22, 84506, required_faction="horde", target_map=1),
    209080: LocalDevice(1, 22, 84505, required_faction="alliance", target_map=0),
    209081: LocalDevice(1, 22, 84506, required_faction="horde", target_map=1, extra_sources=(940,)),
    # Deepholm
    205359: LocalDevice(646, 22, 84699),
    205360: LocalDevice(646, 22, 84700),
    # Pandaria
    215766: LocalDevice(870, 22, 131469),
    215834: LocalDevice(870, 22, 131603),
    # From the faction ships on the Isle of Thunder.
    218837: LocalDevice(1064, 22, 139553, required_faction="alliance"),
    218839: LocalDevice(1064, 22, 139556, required_faction="horde"),
    223664: LocalDevice(1136, 10, 149407),
}

OBJECT_QUESTS = {
    # Dalaran checks quest status on the way down and the hidden reward on the way up.
    191229: (12790, ("incomplete", "rewarded")),
    191230: (12845, ("rewarded",)),
    # Stormwind phase 1706 requires The King's Command, including before turn-in.
    215457: (29547, ("complete", "rewarded")),
    # The garrison's detection auras (65053 / 65497) require The Storm Gathers.
    218462: (32680, ("rewarded",)),
    218463: (32681, ("rewarded",)),
    # Both shipboard devices disappear when the assault opens the base.
    218837: (32644, ("none", "incomplete")),
    218839: (32212, ("none", "incomplete")),
}

# Phased return portals. The same Alliance template appears aboard ship
# (phase mask 2) and at the established base (mask 1).
RETURN_PHASES = {
    218638: {1: (32212, ("complete", "rewarded"))},
    218639: {1: (32644, ("complete", "rewarded")), 2: (32644, ("none", "incomplete"))},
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


def _required_level(conditions):
    # A single positive CONDITION_LEVEL >= N on the caster. Leave compound
    # conditions and other comparisons to the realm.
    if len(conditions) != 1:
        return None
    fields = conditions[0]
    if (len(fields) < 11 or fields[1] != "0" or fields[3:7] != ["0", "0", "27", "0"]
            or fields[8:11] != ["3", "0", "0"]):
        return None
    level = int(fields[7])
    return level if level > 0 else None


def export_objects(lines):
    templates, targets = {}, defaultdict(list)
    spawns = []
    tables = {b"gameobject", b"gameobject_template", b"spell_target_position", b"spell_scripts",
              b"spell_script_names", b"conditions", b"object_visibility_state", b"spell_dbc", b"spelleffect_dbc"}
    visibility = defaultdict(list)
    server_spells, server_teleports = set(), set()
    island_spells = set()
    conditions = defaultdict(list)
    crystal_returns = []
    for table, fields in iter_insert_rows(lines, tables):
        if table == b"gameobject_template":
            if len(fields) < 50:
                raise ValueError("expected positional 18414 gameobject_template rows")
            spell = _spellcaster(fields)
            if spell:
                templates[int(fields[0])] = (fields[3], spell, int(fields[1]))
        elif table == b"conditions":
            if fields[0] == "17" and fields[2] in {"65728", "65729"}:  # CONDITION_SOURCE_TYPE_SPELL
                conditions[int(fields[2])].append(fields)
        elif table == b"object_visibility_state":
            if len(fields) == 4 and fields[0] == "GameObject":
                visibility[int(fields[1])].append(fields[2:])
        elif table == b"spell_dbc":
            server_spells.add(int(fields[0]))
        elif table == b"spelleffect_dbc":
            # SPELL_EFFECT_TELEPORT_UNITS, target any unit, destination from
            # spell_target_position, effect 0 on the default difficulty.
            if (len(fields) == 26 and fields[1] == "5" and fields[21:23] == ["25", "17"]
                    and fields[24:] == ["0", "0"]):
                server_teleports.add(int(fields[23]))
        elif table == b"spell_script_names":
            if fields[1] == "spell_gen_portal_to_isle_of_thunder":
                island_spells.add(int(fields[0]))
        elif table == b"spell_scripts":
            # Effect 0 of 54620 uses an immediate SCRIPT_COMMAND_TELEPORT_TO for the player.
            if fields[:7] == ["54620", "0", "0", "6", "571", "0", "0"] and len(fields) == 11:
                point = list(map(float, fields[7:10]))
                if any(point) and all(map(math.isfinite, point)):
                    crystal_returns.append({"effect_index": 0, "target_map": 571, "destination": point})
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
                spawns.append((int(fields[0]), int(fields[1]), int(fields[2]), fields[6],
                               tuple(map(float, fields[9:12]))))

    objects = []
    for spawn, entry, map_id, phase_mask, entrance in spawns:
        if entry in templates:
            name, spell, kind = templates[entry]
            forced = FORCED_PORTALS.get((map_id, entry))
            delivery = QUEST_PORTALS.get((map_id, entry))
            link = forced or delivery
            effect_spell = link.teleport_spell if link else spell
            spell_targets = crystal_returns if entry == 191230 else targets.get(effect_spell, ())
            device = LOCAL_DEVICES.get(entry)
            if forced and forced.landing:
                if effect_spell not in island_spells:
                    continue
                spell_targets = [{"effect_index": 0, "target_map": forced.target_map, "destination": forced.landing.ship}]
            if link:
                if kind != 22 or spell != link.cast_spell or not any(t["target_map"] == link.target_map for t in spell_targets):
                    continue
            elif device:
                if not any(device.accepts(map_id, spell, target["target_map"]) for target in spell_targets):
                    continue
            elif not any(target["target_map"] != map_id for target in spell_targets):
                continue
            row = {"spawn_id": spawn, "entry": entry, "name": name, "spell_id": spell,
                   "map_id": map_id, "entrance": entrance, "targets": spell_targets}
            if device and device.rewarded_quest:
                if visibility[entry] != [[str(device.rewarded_quest), "6"]]:
                    continue
            if spell in SERVER_TELEPORTS:
                if not device or spell not in server_spells or spell not in server_teleports:
                    continue
                if not device.rewarded_quest and visibility[entry]:
                    continue
                row["server_teleport"] = True
            if link:
                row["teleport_spell_id"] = link.teleport_spell
                if delivery:
                    if int(phase_mask) != delivery.phase_mask:
                        continue
                    row["phase_mask"] = delivery.phase_mask
                elif entry in RETURN_PHASES:
                    if int(phase_mask) not in RETURN_PHASES[entry]:
                        continue
                    row["phase_mask"] = int(phase_mask)
            if level := _required_level(conditions.get(spell, ())):
                row["required_level"] = level
            objects.append(row)
    return objects

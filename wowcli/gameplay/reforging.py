"""Inspect, apply, and remove 5.4.8 item reforges."""

import math
import struct

from wowcli.gameplay import equipment
from wowcli.session import emit_data


REQUEST = 0x0C4F
RESULT = 0x141E
NPC_FLAG = 0x08000000
COMMANDS = {"reforge-options", "reforge-item", "reforge-remove"}
STAT_NAMES = {
    6: "spirit", 13: "dodge", 14: "parry", 31: "hit", 32: "crit",
    36: "haste", 37: "expertise", 49: "mastery",
}


def encode_request(encode_guid, npc_guid, rule_id, bag, slot):
    return struct.pack("<3I", rule_id, bag, slot) + encode_guid(
        npc_guid, (1, 0, 5, 3, 4, 2, 7, 6), (4, 6, 3, 1, 2, 7, 0, 5)
    )


def stat_id(value):
    value = value.casefold()
    for stat, name in STAT_NAMES.items():
        if value in (name, str(stat)):
            return stat
    raise ValueError(f"unknown reforge stat {value}; choose {', '.join(STAT_NAMES.values())}")


def describe_rule(rule_id, rules):
    if not rule_id:
        return None
    rule = rules.get(rule_id)
    if rule is None:
        return {"id": rule_id}
    source, source_multiplier, destination, destination_multiplier = rule
    return {"id": rule_id, "from": STAT_NAMES[source], "to": STAT_NAMES[destination],
            "fraction": round(source_multiplier, 4), "gain_multiplier": destination_multiplier}


def stat_options(template, random_stats, rules, amounts_scaled):
    # Preserve the first match when the server template repeats a stat.
    base = {}
    for stat, value in template.stats:
        base.setdefault(stat, value)
    stats = base | {stat: value for stat, value in random_stats.items() if stat not in base}
    present = [STAT_NAMES[stat] for stat in STAT_NAMES if stats.get(stat)]
    options = []
    for rule_id, (source, fraction, destination, multiplier) in rules.items():
        if not stats.get(source) or stats.get(destination):
            continue
        option = describe_rule(rule_id, rules)
        # Item-level scaling can change template amounts. Random suffix stats use the item's actual seed.
        if not amounts_scaled or source not in base:
            removed = math.floor(stats[source] * fraction)
            option.update(source_amount=stats[source], converted=removed, gained=math.floor(removed * multiplier))
        options.append(option)
    return present, options


class Reforging:
    def __init__(self):
        self.result = None

    def receive(self, reader):
        if reader.remaining() != 1:
            raise ValueError("expected a one-byte reforge result")
        self.result = bool(reader.read_bit())

    def options(self, world, writer, target, rules, enchant_field, seed_field, random_field):
        world.item_templates.fetch(world, writer, [(target.guid, target.obj.entry)])
        item = target.obj
        template = world.item_templates.records[item.entry]
        raw = item.u32(random_field)
        random_id = raw - (1 << 32) if raw & (1 << 31) else raw
        random_stats = {}
        if random_id:
            suffix_slots = (item.u32(enchant_field + 3 * slot) for slot in range(8, 13))
            random_stats = world.client_catalog.reforge_random_stats(random_id, item.u32(seed_field), suffix_slots)
        # Upgrade tracks can have a base row with zero item levels of improvement.
        upgrade_id = item.item_modifier(2)
        upgrade_bonus = 0
        if upgrade_id:
            try:
                upgrade_bonus = world.client_catalog.item_upgrade_bonus(upgrade_id)
            except (OSError, ValueError, struct.error):
                upgrade_bonus = None
        amounts_scaled = (upgrade_id is None or upgrade_bonus != 0 or world.dungeon_difficulty == 8)
        present, options = stat_options(template, random_stats, rules, amounts_scaled)
        active = item.item_modifier(0)
        return {"item": {"guid": str(target.guid), "entry": item.entry, "name": template.name or None},
                "active": describe_rule(active, rules), "current_modifier_observed": active is not None,
                "present": present, "options": options}

    def apply(self, world, encode_guid, target, npc, coinage_field, rule_id, rules):
        player = world.play
        before = target.obj.item_modifier(0)
        if before is None:
            raise ValueError("the item's current reforge has not arrived")
        details = {"item_guid": str(target.guid), "npc_entry": npc.entry,
                   "requested": describe_rule(rule_id, rules), "previous": describe_rule(before, rules)}
        if not rule_id and not before:
            return dict(details, status="already_original", active=None, cost_copper=0)
        if rule_id and before:
            raise ValueError("the item already has a reforge; use reforge-remove first")
        money = player.me().u64(coinage_field)
        self.result = None
        world.send_packet(REQUEST, encode_request(encode_guid, npc.guid, rule_id, target.bag, target.slot))

        def confirmed():
            item = player.objs.get(target.guid)
            return (self.result is True and item is not None and item.item_modifier(0) == rule_id
                    and (not rule_id or player.me().u64(coinage_field) < money))

        player._wait(lambda: self.result is False or confirmed(), 5.0)
        if confirmed():
            return dict(details, status="reforged" if rule_id else "removed",
                        active=describe_rule(rule_id, rules), cost_copper=money - player.me().u64(coinage_field))
        return dict(details, status="rejected" if self.result is False else "unconfirmed")

    def execute(self, world, writer, encode_guid, fields, command, args):
        inventory_field, npc_flags, coinage, enchantments, seed, random_property = fields
        usage = {"reforge-options": "reforge-options ITEM_GUID|EQUIPMENT_SLOT",
                 "reforge-item": "reforge-item NPC_ENTRY ITEM_GUID|EQUIPMENT_SLOT FROM TO",
                 "reforge-remove": "reforge-remove NPC_ENTRY ITEM_GUID|EQUIPMENT_SLOT"}
        if len(args) != {"reforge-options": 1, "reforge-item": 4, "reforge-remove": 2}[command]:
            raise ValueError(f"usage: {usage[command]}")
        if world.play.me() is None:
            raise ValueError("the player must be in the world")
        target = equipment.owned_item(world.play, inventory_field, args[0 if command == "reforge-options" else 1])
        try:
            rules = {id_: rule for id_, rule in world.client_catalog.reforge_rules.items()
                     if rule[0] in STAT_NAMES and rule[2] in STAT_NAMES}
        except (OSError, ValueError, struct.error) as exc:
            if command != "reforge-remove":
                raise ValueError(f"18414 reforge data unavailable: {exc}") from None
            rules = {}
        if command == "reforge-options":
            emit_data(world, "reforge_options",
                      self.options(world, writer, target, rules, enchantments, seed, random_property))
            return
        npc_entry = int(args[0])
        if not 0 < npc_entry <= 0xFFFFFFFF:
            raise ValueError("reforge NPC entry must be a positive ID")
        if world.play.is_dead():
            raise ValueError("the player must be alive to reforge equipment")

        rule_id = 0
        if command == "reforge-item":
            source, destination = map(stat_id, args[2:])
            rule_id = next((id_ for id_, rule in rules.items() if (rule[0], rule[2]) == (source, destination)), 0)
            if not rule_id:
                raise ValueError("no reforge rule for that stat pair")
        npc = world.play.goto_object(command, args, npc_entry, ("unit",), 3.5, 90.0, 15.0,
                                     pred=lambda obj: bool(obj.u32(npc_flags) & NPC_FLAG))
        target = equipment.owned_item(world.play, inventory_field, str(target.guid))
        emit_data(world, "reforge_result", self.apply(world, encode_guid, target, npc, coinage, rule_id, rules))

"""Inspect item enchants and apply known spells or carried enhancements."""

import math
import struct
import time
from collections import deque

from wowcli.gameplay import equipment, inventory
from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


ENCHANTMENT_LOG = 0x12A3
TIME_UPDATE = 0x10A2
CANCEL_TEMP = 0x024B
COMMANDS = {"item-enchants", "enchant-log", "enchant-cancel-temp", "enchant-preview", "enchant-spell",
            "enchant-scroll", "enchant-vellum"}
SLOTS = ("permanent", "temporary", "gem-1", "gem-2", "gem-3", "socket-bonus", "extra-socket",
         "engineering", "random-1", "random-2", "random-3", "random-4", "random-5")
TEMPORARY = SLOTS.index("temporary")
# GUIDs in SMSG_ENCHANTMENT_LOG are interleaved (item, owner, caster).
_LOG_MASKS = (
    (0, 6), (0, 7), (1, 6), (1, 4), (0, 5), (2, 7), (2, 2), (2, 3),
    (0, 4), (0, 3), (2, 6), (1, 1), (0, 2), (1, 5), (2, 4), (1, 0),
    (2, 1), (0, 0), (1, 3), (1, 7), (2, 5), (2, 0), (1, 2), (0, 1),
)
_LOG_BYTES = (
    (0, 0), (1, 2), (2, 7), (0, 1), (1, 4), (2, 5), (0, 4), (2, 2),
    (1, 6), (1, 0), (2, 0), (2, 4), (0, 3), (1, 5), (2, 1), (1, 3),
    (1, 7), (0, 7), (2, 3), (0, 6), (0, 2), (0, 5), (2, 6), (1, 1),
)
_TIMER_MASKS = (
    (0, 4), (0, 0), (1, 3), (0, 3), (1, 2), (1, 6), (1, 7), (0, 1),
    (1, 4), (0, 6), (0, 5), (1, 0), (0, 2), (1, 5), (1, 1), (0, 7),
)
_TIMER_BYTES = (
    (1, 4), (1, 2), (0, 5), (0, 4), (1, 6), (0, 1), (1, 0), (1, 1),
    (0, 6), (0, 2), (1, 7), (0, 0), (0, 3), (0, 7), (1, 3), (1, 5),
)


def decode_enchantment(reader):
    enchant, slot, entry = reader.read_u32(), reader.read_u32(), reader.read_u32()
    guids = PacketGuid(), PacketGuid(), PacketGuid()
    for guid, index in _LOG_MASKS:
        guids[guid].masks(reader, (index,))
    for guid, index in _LOG_BYTES:
        guids[guid].seqs(reader, (index,))
    item, owner, caster = (guid.value() for guid in guids)
    if not item or not owner or not enchant or not entry or slot >= 8 or reader.remaining():
        raise ValueError("invalid enchantment log")
    # An empty caster can accompany a removal or a copied enchant.
    return {"item_guid": str(item), "entry": entry, "owner_guid": str(owner),
            "caster_guid": str(caster) if caster else None, "enchantment_id": enchant, "slot": SLOTS[slot]}


def decode_timer(reader):
    guids = PacketGuid(), PacketGuid()
    for guid, index in _TIMER_MASKS:
        guids[guid].masks(reader, (index,))
    slot = reader.read_u32()
    for guid, index in _TIMER_BYTES:
        guids[guid].seqs(reader, (index,))
    seconds = reader.read_u32()
    if slot >= len(SLOTS) or reader.remaining():
        raise ValueError("invalid enchantment time update")
    return guids[0].value(), guids[1].value(), slot, seconds


def natural_slot(effect, details):
    if effect == 54:
        return 1
    if effect == 156:
        return 6
    # Engineering use effects occupy their own slot alongside the permanent enchant.
    if details["skill_id"] == 202 and any(row["index"] == 1 and row["type"] == 7 for row in details["effects"]):
        return 7
    return 0


def spell_recipe(catalog, spells, level):
    candidates = [(spell, effect, enchantment, product) for spell in spells
                  for effect, enchantment, product in catalog.spell_enchantments.get(spell, ())]
    if len(candidates) != 1:
        raise ValueError("the source must apply exactly one identified enchantment")
    spell, effect, enchantment, product = candidates[0]
    details = catalog.enchantment_details(enchantment, level)
    if not details:
        raise ValueError(f"18414 enchantment entry {enchantment} is missing")
    slot = natural_slot(effect, details)
    return {"spell_id": spell, "slot": SLOTS[slot], "scroll_entry": product or None, **details}, slot


def enchantment_field(item, field, slot):
    return tuple(item.u32(field + slot * 3 + offset) for offset in range(3))


def item_charges(item, field):
    values = (item.u32(field + index) for index in range(5))
    return tuple(abs(value - 0x100000000 if value & 0x80000000 else value) for value in values)


class Enchantments:
    def __init__(self):
        self.timers = {}
        self.timer_sequence = 0
        self.history = deque(maxlen=50)
        self.sequence = 0

    def observe_enchantment(self, world, reader):
        row = decode_enchantment(reader)
        self.sequence += 1
        row.update(sequence=self.sequence, own_item=row["owner_guid"] == str(world.char_guid))
        self.history.append(row)
        emit_data(world, "enchant_notice", row)

    def receive(self, world, reader):
        item, player, slot, seconds = decode_timer(reader)
        if player == world.char_guid:
            self.timer_sequence += 1
            self.timers[item, slot] = self.timer_sequence, time.monotonic() + seconds

    def read_scroll(self, world, writer, inventory_field, selector):
        scroll = equipment.owned_item(world.play, inventory_field, selector)
        if not any(row[2] == scroll.guid for row in world.play.inventory()):
            raise ValueError("the enhancement source must be in a carried bag")
        world.item_templates.fetch(world, writer, [(scroll.guid, scroll.obj.entry)])
        return scroll, world.item_templates.records[scroll.obj.entry].use_spells

    def inspect(self, world, item, field, level):
        rows = []
        equipped = item.bag == inventory.BACKPACK and item.slot < len(inventory.GEAR_NAMES)
        for index, slot in enumerate(SLOTS):
            id_, duration_ms, charges = enchantment_field(item.obj, field, index)
            if not id_:
                continue
            try:
                details = world.client_catalog.enchantment_details(id_, level)
            except (OSError, ValueError, struct.error):
                details = None
            timer = self.timers.get((item.guid, index))
            if timer and equipped:
                remaining = max(0, math.ceil(timer[1] - time.monotonic()))
            else:
                remaining = duration_ms // 1000 if duration_ms else None
            rows.append({"slot": slot, "enchantment_id": id_, "duration_ms": duration_ms,
                         "remaining_seconds": remaining, "charges": charges, "details": details})
        return {"item": inventory.describe_item(world, item.guid, item.obj.entry, item.count),
                "character_level": level, "enchantments": rows}

    def cancel_temporary(self, world, inventory_field, field, level, args):
        if not args or list(args[1:]) not in ([], ["confirm=1"]):
            raise ValueError("usage: enchant-cancel-temp ITEM_GUID|EQUIPMENT_SLOT [confirm=1]")
        item = equipment.owned_item(world.play, inventory_field, args[0])
        if item.bag != inventory.BACKPACK or item.slot >= len(inventory.GEAR_NAMES):
            raise ValueError("temporary enchantment cancellation requires equipped gear")

        preview = self.inspect(world, item, field, level)
        temporary = next((row for row in preview["enchantments"] if row["slot"] == "temporary"), None)
        result = {"item": preview["item"], "equipment_slot": inventory.GEAR_NAMES[item.slot],
                  "temporary": temporary, "request_sent": False}
        if not temporary:
            return dict(result, status="no_temporary_enchant")
        if len(args) == 1:
            return dict(result, status="preview", command=f"enchant-cancel-temp {item.guid} confirm=1")

        def removed():
            current = world.play.objs.get(item.guid)
            return (current is not None and inventory.equipment_slots(world.play, inventory_field).get(item.slot) == item.guid
                    and not enchantment_field(current, field, TEMPORARY)[0])

        # This request carries the equipment position, not the enchantment slot.
        world.send_packet(CANCEL_TEMP, struct.pack("<I", item.slot))
        confirmed = world.play._wait(removed, 5.0)
        if confirmed:
            self.timers.pop((item.guid, TEMPORARY), None)
        return dict(result, status="removed" if confirmed else "unconfirmed", request_sent=True)

    def apply(self, world, target, source, recipe, slot, field, replace, charge_field):
        player = world.play
        spell, id_ = recipe["spell_id"], recipe["id"]
        before, duration, _ = enchantment_field(target.obj, field, slot)
        info = {"item_guid": str(target.guid), "enchantment_id": id_,
                "slot": recipe["slot"], "previous_enchantment_id": before or None, "spell_id": spell,
                "scroll_guid": str(source.guid) if source else None}
        if before == id_ and (slot != 1 or not replace):
            return dict(info, status="already_applied")
        if before and not replace:
            raise ValueError(f"{recipe['slot']} already has enchantment {before}; use replace=1")
        if source and source.guid == target.guid:
            raise ValueError("the enhancement source and target must be different items")
        if source:
            cooldown = player.combat.blocking_cooldown(world.char_guid, item_id=source.obj.entry)
        else:
            cooldown = player.combat.blocking_cooldown(world.char_guid, spell_id=spell)
        if cooldown:
            return dict(info, status="cooldown", cooldown=cooldown)

        timer_sequence = self.timers.get((target.guid, slot), (0,))[0]
        world.inventory_failure = None

        charges_before = item_charges(source.obj, charge_field) if source else ()

        def spent():
            if source is None:
                return 0, 0
            observed = next((row[4] for row in player.inventory() if row[2] == source.guid), 0)
            if observed == source.count - 1:
                return 1, 0
            current = player.objs.get(source.guid)
            if current is not None and observed == source.count:
                charges = item_charges(current, charge_field)
                if any(old > 0 and old - new == 1 for old, new in zip(charges_before, charges)):
                    return 0, 1
            return 0, 0

        def confirmed():
            current = player.objs.get(target.guid)
            if current is None:
                return False
            current_id, current_duration, _ = enchantment_field(current, field, slot)
            refreshed = (self.timers.get((target.guid, slot), (0,))[0] > timer_sequence
                         or current_duration > duration)

            return current_id == id_ and (before != id_ or refreshed) and (source is None or any(spent()))

        def rejected():
            failure = world.inventory_failure
            if failure and failure[0] and (target.guid in failure[1] or (source and source.guid in failure[1])):
                return dict(inventory.failure_details(failure[0]), status="rejected")
            reply = world.casts.result
            return reply if reply and reply["status"] != "executed" else None

        with world.casts.expect(spell=spell if not source else None, item_guid=source.guid if source else None) as seq:
            if source:
                world.use_item_on(source.bag, source.slot, source.guid, target.bag, target.slot, target.guid, cast_count=seq)
            else:
                world.cast(spell, item_guid=target.guid, sequence=seq)
            player._wait(lambda: confirmed() or rejected() is not None, 15.0)
            if confirmed():
                if source:
                    player.combat.observe_item_cast(world.char_guid, source.obj.entry, spell, world.client_catalog)
                consumed, charges_spent = spent()
                result = {"status": "applied", "consumed": consumed, "charges_spent": charges_spent}
            else:
                result = rejected() or {"status": "unconfirmed"}
        return dict(info, **result)

    def craft_scroll(self, world, writer, inventory_field, spell, selector, level):
        player = world.play
        if spell not in player.known_spells:
            raise ValueError(f"the character has not learned spell {spell}")
        recipe, _ = spell_recipe(world.client_catalog, (spell,), level)
        product = recipe["scroll_entry"]
        if not product:
            raise ValueError("the spell has no enchanting vellum recipe")
        vellum = equipment.owned_item(player, inventory_field, selector)
        if not any(row[2] == vellum.guid for row in player.inventory()):
            raise ValueError("the vellum must be in a carried bag")
        world.item_templates.fetch(world, writer, [(vellum.guid, vellum.obj.entry)], appearance=True)
        category = world.item_templates.appearances[vellum.obj.entry]
        if (category.item_class, category.subclass) != (7, 14):
            raise ValueError("the target must be enchanting vellum")
        vellum = equipment.owned_item(player, inventory_field, str(vellum.guid))
        before = player.item_count(product)
        result = {"spell_id": spell, "vellum_guid": str(vellum.guid), "scroll_entry": product}
        cooldown = player.combat.blocking_cooldown(world.char_guid, spell_id=spell)
        if cooldown:
            return dict(result, status="cooldown", cooldown=cooldown)

        def confirmed():
            count = next((row[4] for row in player.inventory() if row[2] == vellum.guid), 0)
            return count == vellum.count - 1 and player.item_count(product) == before + 1

        def failed():
            reply = world.casts.result
            return reply if reply and reply["status"] != "executed" else None

        with world.casts.expect(spell=spell) as sequence:
            world.cast(spell, item_guid=vellum.guid, sequence=sequence)
            player._wait(lambda: confirmed() or failed() is not None, 15.0)
            if confirmed():
                return dict(result, status="crafted", count=1)
            return dict(result, **(failed() or {"status": "unconfirmed"}))

    def execute(self, world, writer, fields, command, args):
        if command == "enchant-log":
            rows = self.history
            if args and not args[0].startswith("limit="):
                if not args[0].isdecimal() or not 0 < int(args[0]) < 1 << 64:
                    raise ValueError("enchant-log requires a valid item GUID")
                guid = str(int(args[0]))
                rows = deque((row for row in rows if row["item_guid"] == guid), maxlen=rows.maxlen)
                args = args[1:]
            emit_data(world, "enchant_log", {"events": recent_events(rows, command, args)})
            return
        inventory_field, enchantment_field_index, level_field, charge_field = fields
        me = world.play.me()
        if me is None:
            raise ValueError("the player must be in the world")
        level = me.u32(level_field)
        if command == "enchant-cancel-temp":
            result = self.cancel_temporary(world, inventory_field, enchantment_field_index, level, args)
            emit_data(world, "enchant_cancel_temp", result)
            return
        if command == "item-enchants":
            if len(args) != 1:
                raise ValueError("usage: item-enchants ITEM_GUID|EQUIPMENT_SLOT")
            target = equipment.owned_item(world.play, inventory_field, args[0])
            emit_data(world, "item_enchants", self.inspect(world, target, enchantment_field_index, level))
            return
        if command == "enchant-preview":
            if len(args) == 2 and args[1].startswith("level="):
                level = int(args[1][6:])
                args = args[:1]
            if len(args) != 1 or not 1 <= level <= 90:
                raise ValueError("usage: enchant-preview ENCHANT_ID|spell=SPELL_ID|scroll=ITEM_GUID [level=1..90]")
            if args[0].startswith("spell="):
                record, _ = spell_recipe(world.client_catalog, (int(args[0][6:]),), level)
            elif args[0].startswith("scroll="):
                _, spells = self.read_scroll(world, writer, inventory_field, args[0][7:])
                record, _ = spell_recipe(world.client_catalog, spells, level)
            else:
                record = world.client_catalog.enchantment_details(int(args[0]), level)
                if record is None:
                    raise ValueError("unknown enchantment ID")
            emit_data(world, "enchant_preview", dict(record, character_level=level))
            return

        if world.play.is_dead():
            raise ValueError("the player must be alive to enchant equipment")
        if command == "enchant-vellum":
            if len(args) != 2:
                raise ValueError("usage: enchant-vellum SPELL_ID VELLUM_GUID")
            result = self.craft_scroll(world, writer, inventory_field, int(args[0]), args[1], level)
            emit_data(world, "enchant_vellum_result", result)
            return

        replace = args[-1:] == ["replace=1"]
        if replace:
            args = args[:-1]
        if len(args) != 2:
            source_kind = "SCROLL_GUID" if command == "enchant-scroll" else "SPELL_ID"
            raise ValueError(f"usage: {command} {source_kind} ITEM_GUID|EQUIPMENT_SLOT [replace=1]")
        target = equipment.owned_item(world.play, inventory_field, args[1])
        world.item_templates.fetch(world, writer, [(target.guid, target.obj.entry)])
        if world.item_templates.records[target.obj.entry].inventory_type == 0:
            raise ValueError("the enchantment target must be equipment; use enchant-vellum to craft a scroll")
        source = None
        if command == "enchant-scroll":
            source, spells = self.read_scroll(world, writer, inventory_field, args[0])
            target = equipment.owned_item(world.play, inventory_field, str(target.guid))
            source = equipment.owned_item(world.play, inventory_field, str(source.guid))
        else:
            spell = int(args[0])
            if spell not in world.play.known_spells:
                raise ValueError(f"the character has not learned spell {spell}")
            spells = (spell,)
        recipe, slot = spell_recipe(world.client_catalog, spells, level)
        result = self.apply(world, target, source, recipe, slot, enchantment_field_index, replace, charge_field)
        emit_data(world, "enchant_result", result)

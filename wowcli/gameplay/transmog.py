"""Inspect and change equipped appearances through the 5.4.8 transmog service."""

from dataclasses import dataclass
import struct

from wowcli.gameplay import equipment, inventory, item_prices, void_storage
from wowcli.session import emit_data


REQUEST = 0x06D7
NPC_FLAG = void_storage.TRANSMOG_FLAG
COMMANDS = {"transmog-state", "transmog-options", "transmog-item", "transmog-remove", "transmog-set"}
APPEARANCE_MODIFIER = 1
CANNOT_CHANGE_LOOK = 0x00400000
CAN_USE_LOOK = 0x00800000
CANNOT_SOURCE_LOOK = 0x00200000
WEAPON, ARMOR = 2, 4
RANGED_SUBCLASSES = {2, 3, 18}
COMPATIBLE_SUBCLASSES = ({0, 4, 7}, {1, 5, 8}, RANGED_SUBCLASSES, {6, 10})
INVALID_SOURCE_TYPES = {4, 11, 12, 18, 24, 27, 28}


@dataclass(frozen=True)
class Source:
    guid: int
    entry: int
    location: str


def encode_request(writer_type, npc_guid, slot, source=None):
    npc = npc_guid.to_bytes(8, "little")
    item = source.guid.to_bytes(8, "little") if source else bytes(8)
    bits = writer_type()
    for pos in (5, 6, 1, 2, 3, 4):
        bits.bit(npc[pos])
    bits.bits(1, 21)
    bits.bit(False)  # HasItemBonus
    bits.bit(source is not None)  # HasModifications carries the appearance item's GUID.
    for pos in (0, 7):
        bits.bit(npc[pos])
    if source:
        for pos in (5, 6, 1, 3, 0, 4, 7, 2):
            bits.bit(item[pos])

    result = bytearray(bits.flush())
    result.extend(struct.pack("<II", slot, source.entry if source else 0))
    result.extend(npc[pos] ^ 1 for pos in (5, 0, 1, 2, 3, 4, 6, 7) if npc[pos])
    result.extend(item[pos] ^ 1 for pos in (2, 5, 4, 3, 6, 0, 7, 1) if item[pos])
    return bytes(result)


def valid_gear(template, appearance):
    return (template.quality != 5 and appearance.item_class in {ARMOR, WEAPON}
            and (appearance.item_class != WEAPON or appearance.subclass != 20))


def compatible(target, target_type, source, source_type):
    if (target_type.item_class != source_type.item_class
            or not valid_gear(target, target_type) or not valid_gear(source, source_type)):
        return False
    if target.flags2 & CANNOT_CHANGE_LOOK or not (target.flags2 & CAN_USE_LOOK or target.has_stats):
        return False
    if not source.flags2 & CAN_USE_LOOK:
        if source.flags2 & CANNOT_SOURCE_LOOK or (source.quality < 3 and not source.has_stats):
            return False
    if source.inventory_type in INVALID_SOURCE_TYPES:
        return False
    old, new = target_type.subclass, source_type.subclass
    both_ranged = (source_type.item_class == target_type.item_class == WEAPON
                   and new in RANGED_SUBCLASSES and old in RANGED_SUBCLASSES)
    if both_ranged:
        return True
    if new != old:
        if source_type.item_class == ARMOR and new != 5:
            return False
        if source_type.item_class == WEAPON and not any({old, new} <= group for group in COMPATIBLE_SUBCLASSES):
            return False
    if target.inventory_type == source.inventory_type:
        return True
    if source_type.item_class == WEAPON and target.inventory_type in {21, 22}:
        return True
    return source_type.item_class == ARMOR and (
        target.inventory_type in {5, 20} and source.inventory_type in {5, 20}
    )


def equipped_target(player, inventory_field, requested):
    target = equipment.owned_item(player, inventory_field, requested)
    if target.bag != inventory.BACKPACK or target.slot >= len(inventory.GEAR_NAMES):
        raise ValueError("transmog target must be an equipped item")
    return target


def item_source(world, inventory_field, token, vault_items):
    if token.startswith("void:"):
        key = token[5:]
        found = next((row for row in vault_items if row["guid"] == key), None)
        if found is None:
            raise ValueError("the source is absent from the current void storage contents")
        return Source(int(key), found["entry"], "void")
    item = equipment.owned_item(world.play, inventory_field, token)
    return Source(item.guid, item.obj.entry, "inventory")


def inventory_sources(world, inventory_field):
    for _, _, guid, entry, _ in world.play.inventory():
        if entry:
            yield Source(guid, entry, "inventory")
    for guid in inventory.equipment_slots(world.play, inventory_field).values():
        item = world.play.objs.get(guid)
        if item is not None and item.entry:
            yield Source(guid, item.entry, "inventory")
    for row in world.void_storage.items or ():
        yield Source(int(row["guid"]), row["entry"], "void")


def appearance_state(world, target, visible_field, template):
    modifier = target.obj.item_modifier(APPEARANCE_MODIFIER)
    visible = world.play.me().u32(visible_field + 2 * target.slot)
    appearance = world.item_templates.appearances.get(visible)
    shown_template = world.item_templates.records.get(visible)
    return {"item": {"guid": str(target.guid), "entry": target.obj.entry, "name": template.name or None},
            "slot": inventory.GEAR_NAMES[target.slot], "override_entry": modifier or None,
            "visible_entry": visible or None, "visible_name": shown_template.name if shown_template else None,
            "display_id": appearance.display_id if appearance else None, "modifier_observed": modifier is not None}


def quote(world, template, appearance):
    try:
        return item_prices.equipment_service_price(world.client_catalog, template, appearance)
    except (OSError, ValueError, struct.error, OverflowError) as exc:
        raise ValueError(f"unable to verify the transmog fee: {exc}") from None


def apply(world, writer, target, npc, source, visible_field, quoted_price):
    player = world.play
    before = target.obj.item_modifier(APPEARANCE_MODIFIER)
    if before is None:
        raise ValueError("the item's current appearance modifier has not arrived")
    entry = source.entry if source else 0
    details = {"item_guid": str(target.guid), "slot": inventory.GEAR_NAMES[target.slot],
               "npc_entry": npc.entry, "source_guid": str(source.guid) if source else None,
               "source_location": source.location if source else None,
               "requested_entry": entry or None, "previous_entry": before or None}
    if entry == before:
        return dict(details, status="already_applied" if source else "already_original", cost_copper=0)

    money = player.money_copper()
    if money is None:
        raise ValueError("wallet balance has not arrived")
    if money < quoted_price:
        return dict(details, status="insufficient_money", quoted_price_copper=quoted_price, money_copper=money)

    world.send_packet(REQUEST, encode_request(writer, npc.guid, target.slot, source))

    def observed():
        item = player.objs.get(target.guid)
        money_after = player.money_copper()
        return (item is not None and item.item_modifier(APPEARANCE_MODIFIER) == entry
                and player.me().u32(visible_field + 2 * target.slot) == (entry or target.obj.entry)
                and (not source or (money_after is not None and money - money_after == quoted_price)))

    player._wait(observed, 5.0)
    if not observed():
        return dict(details, status="unconfirmed", quoted_price_copper=quoted_price)
    return dict(details, status="applied" if source else "removed", cost_copper=quoted_price,
                visible_entry=entry or target.obj.entry)


SET_USAGE = "usage: transmog-set NPC_ENTRY SLOT=SOURCE_GUID|void:GUID|original [...] [confirm=1]"


def _set_arguments(args):
    if len(args) < 2 or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
        raise ValueError(SET_USAGE)
    slots = {}
    confirmed = False
    for token in args[1:]:
        slot, equal, source = token.partition("=")
        if token == "confirm=1" and not confirmed:
            confirmed = True
        elif equal and slot in inventory.GEAR_NAMES and slot not in slots and source:
            slots[slot] = source
        else:
            raise ValueError(SET_USAGE)
    if not slots:
        raise ValueError(SET_USAGE)
    return int(args[0]), slots, confirmed


def _set_plan(world, writer, inventory_field, slots, vault_items):
    targets, sources, items = {}, {}, []
    for slot, selector in slots.items():
        target = equipped_target(world.play, inventory_field, slot)
        source = None if selector == "original" else item_source(world, inventory_field, selector, vault_items)
        targets[slot] = target
        sources[slot] = source
        if source:
            items.extend(((target.guid, target.obj.entry), (source.guid, source.entry)))

    world.item_templates.fetch(world, writer, items, appearance=True)
    records, types = world.item_templates.records, world.item_templates.appearances
    plan = []
    for slot, before in targets.items():
        target = equipped_target(world.play, inventory_field, slot)
        source = sources[slot]
        selector = slots[slot]
        if target.guid != before.guid:
            raise ValueError(f"{slot}: equipped item changed during the preview")
        if source and source != item_source(world, inventory_field, selector, vault_items):
            raise ValueError(f"{slot}: appearance source changed during the preview")
        modifier = target.obj.item_modifier(APPEARANCE_MODIFIER)
        if modifier is None:
            raise ValueError(f"{slot}: the item's current appearance modifier has not arrived")
        cost = 0
        if source:
            entry = target.obj.entry
            if entry == source.entry or not compatible(records[entry], types[entry],
                                                        records[source.entry], types[source.entry]):
                raise ValueError(f"{slot}: choose a compatible source from transmog-options")
            if source.entry != modifier:
                cost = quote(world, records[entry], types[entry])
        plan.append((target, source, modifier, cost))
    return plan


def execute_set(world, writer, encode_guid, fields, args, *, profile_name=None):
    inventory_field, visible_field, npc_flags, player_flags = fields
    npc_entry, slots, confirmed = _set_arguments(args)
    vault_items = world.void_storage.items or ()
    npc = None
    if confirmed:
        if world.play.is_dead():
            raise ValueError("the player must be alive to use the service")
        npc = world.play.goto_object("transmog-set", args, npc_entry, ("unit",), 3.5, 90.0, 15.0,
                                    pred=lambda obj: bool(obj.u32(npc_flags) & NPC_FLAG))
        if any(selector.startswith("void:") for selector in slots.values()):
            vault_items = world.void_storage.refresh(world, encode_guid, npc, player_flags)

    plan = _set_plan(world, writer, inventory_field, slots, vault_items)
    total = sum(cost for _, _, _, cost in plan)
    balance = world.play.money_copper()
    rows = []
    for target, source, previous, cost in plan:
        rows.append({"slot": inventory.GEAR_NAMES[target.slot], "item_guid": str(target.guid),
                     "source_guid": str(source.guid) if source else None,
                     "source_location": source.location if source else None,
                     "previous_entry": previous or None, "requested_entry": source.entry if source else None,
                     "quoted_price_copper": cost, "status": "planned" if not confirmed else "not_attempted"})
    result = {"npc_entry": npc_entry, "preview": not confirmed, "quoted_price_copper": total,
              "money_copper": balance, "spent_copper": 0, "slots": rows}
    if profile_name is not None:
        result["profile"] = profile_name
    if balance is None or balance < total:
        result["status"] = "insufficient_money" if balance is not None else "balance_unavailable"
    elif not confirmed:
        result["status"] = "preview"
    else:
        result["status"] = "confirmed"
        for row, (target, source, previous, cost) in zip(rows, plan):
            try:
                current = equipped_target(world.play, inventory_field, row["slot"])
                if current.guid != target.guid or current.obj.item_modifier(APPEARANCE_MODIFIER) != previous:
                    raise ValueError("equipped item or appearance changed")
                if source and source.location == "inventory":
                    if item_source(world, inventory_field, str(source.guid), ()) != source:
                        raise ValueError("appearance source changed")
                receipt = apply(world, writer, current, npc, source, visible_field, cost)
            except ValueError as exc:
                receipt = {"status": "stopped", "reason": str(exc)}
            row.update(receipt)
            result["spent_copper"] += receipt.get("cost_copper", 0)
            if row["status"] not in {"applied", "removed", "already_applied", "already_original"}:
                result["status"] = "stopped"
                break
    emit_data(world, "transmog_set_result", result)


def execute(world, writer, encode_guid, fields, command, args):
    if command == "transmog-set":
        if world.play.me() is None:
            raise ValueError("the player must be in the world")
        execute_set(world, writer, encode_guid, fields, args)
        return
    inventory_field, visible_field, npc_flags, player_flags = fields
    usage = {"transmog-state": "SLOT", "transmog-options": "SLOT", "transmog-item": "NPC_ENTRY SLOT SOURCE_GUID|void:GUID",
             "transmog-remove": "NPC_ENTRY SLOT"}
    if len(args) != {"transmog-state": 1, "transmog-options": 1, "transmog-item": 3, "transmog-remove": 2}[command]:
        raise ValueError(f"usage: {command} {usage[command]}")
    if world.play.me() is None:
        raise ValueError("the player must be in the world")

    if command in {"transmog-state", "transmog-options"}:
        target = equipped_target(world.play, inventory_field, args[0])
        items = [(target.guid, target.obj.entry)]
        visible = world.play.me().u32(visible_field + 2 * target.slot)
        if visible and visible != target.obj.entry:
            items.append((0, visible))
        choices = []
        if command == "transmog-options":
            choices = [src for src in inventory_sources(world, inventory_field) if src.entry != target.obj.entry]
            items.extend((src.guid, src.entry) for src in choices)
        world.item_templates.fetch(world, writer, items, appearance=True)
        template = world.item_templates.records[target.obj.entry]
        data = appearance_state(world, target, visible_field, template)
        if command == "transmog-options":
            target_type = world.item_templates.appearances[target.obj.entry]
            data["cost_copper"] = quote(world, template, target_type) if valid_gear(template, target_type) else None
            data["sources"] = [
                {"guid": str(src.guid), "entry": src.entry, "location": src.location,
                 "name": world.item_templates.records[src.entry].name,
                 "display_id": world.item_templates.appearances[src.entry].display_id,
                 "selector": f"void:{src.guid}" if src.location == "void" else str(src.guid)}
                for src in choices if compatible(template, target_type, world.item_templates.records[src.entry],
                                                  world.item_templates.appearances[src.entry])
            ]
        emit_data(world, command.replace("-", "_"), data)
        return

    if world.play.is_dead():
        raise ValueError("the player must be alive to use the service")
    npc_entry = int(args[0])
    if not 0 < npc_entry <= 0xFFFFFFFF:
        raise ValueError("NPC entry must be a positive ID")
    target = equipped_target(world.play, inventory_field, args[1])
    npc = world.play.goto_object(command, args, npc_entry, ("unit",), 3.5, 90.0, 15.0,
                                 pred=lambda obj: bool(obj.u32(npc_flags) & NPC_FLAG))

    target = equipped_target(world.play, inventory_field, str(target.guid))
    source = None
    price = 0
    if command == "transmog-item":
        available = (world.void_storage.refresh(world, encode_guid, npc, player_flags)
                     if args[2].startswith("void:") else ())
        source = item_source(world, inventory_field, args[2], available)
        if source.entry == target.obj.entry:
            raise ValueError("the source and target have the same item entry")
        world.item_templates.fetch(world, writer, [(target.guid, target.obj.entry), (source.guid, source.entry)],
                                   appearance=True)
        records, types = world.item_templates.records, world.item_templates.appearances
        if not compatible(records[target.obj.entry], types[target.obj.entry], records[source.entry], types[source.entry]):
            raise ValueError("the source item is incompatible with the equipped item")
        price = quote(world, records[target.obj.entry], types[target.obj.entry])
        if source.location == "inventory":
            source = item_source(world, inventory_field, str(source.guid), ())
    target = equipped_target(world.play, inventory_field, str(target.guid))
    emit_data(world, "transmog_result", apply(world, writer, target, npc, source, visible_field, price))

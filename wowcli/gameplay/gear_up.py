"""Choose ordinary level upgrades and verify each change in the live inventory."""

from dataclasses import dataclass
import math

from wowcli.gameplay import equipment, inventory, item_info, item_limits, item_sets, item_sockets
from wowcli.gameplay import merchant, professions, socket_limits, vendor_sales
from wowcli.session import emit_data


# Item::GetSkill in the 18414 realm. Zero means no proficiency check.
WEAPON_SKILLS = (44, 172, 45, 46, 54, 160, 229, 43, 55, 0, 136, 0, 0, 473, 0, 173, 176, 253, 226, 228, 356)
ARMOR_SKILLS = (0, 415, 414, 413, 293, 0, 433)
UNIQUE_EQUIPPED = item_limits.UNIQUE_EQUIPPED
MAIN_HAND, OFF_HAND = 15, 16
USAGE = "usage: gear-up [preview=1] [keep-sets=1] [bind=1] [junk-below=N]"


@dataclass(frozen=True)
class Options:
    preview: bool = False
    bind: bool = False
    junk_below: int = 0
    keep_sets: bool = False


def parse(args, options):
    allowed = {"preview", "keep-sets", "bind", "junk-below", "near", "deaths", "dry", "careful", "crowd",
               "within", "onlyif", "stuck", "timeout", "quest"}
    if (len(args) != len(options) or options.keys() - allowed or not options.get("junk-below", "0").isdecimal()
            or any(options.get(key, "0") not in ("0", "1") for key in ("bind", "preview", "keep-sets"))):
        raise ValueError(USAGE)
    return Options(preview=options.get("preview") == "1", bind=options.get("bind") == "1",
                   junk_below=int(options.get("junk-below", 0)), keep_sets=options.get("keep-sets") == "1")


def _restriction(world, template, base, skills, skills_field):
    req = item_info.requirements(world, template, skills_field)
    if req["unmet"]:
        return req["unmet"][0]
    if template.required_faction and req["current_reputation_rank"] is None:
        return "unknown_reputation"
    if template.quality == 7:
        return "scaling_item"
    if base.item_class == 1:
        if base.subclass != 0 or not template.container_slots:
            return "special_bag"
    if base.item_class == 2:
        if base.subclass == 20:
            return "fishing_pole"
        if base.subclass in (2, 3, 16, 18) and world.play.char_class != 3:
            return "ranged_weapon"
        if world.play.char_class == 3 and base.subclass not in (2, 3, 18):
            return "hunter_requires_ranged"
        if template.inventory_type == 22 and 118 not in skills:
            return "dual_wield"
    proficiencies = {2: WEAPON_SKILLS, 4: ARMOR_SKILLS}.get(base.item_class, ())
    if 0 <= base.subclass < len(proficiencies):
        needed = proficiencies[base.subclass]
        if needed and needed not in skills:
            return "proficiency"
    return None


def _bonus_loss(changes):
    for change in changes:
        if change["before"] > change["after"]:
            if change["lost_spell_ids"] is None:
                return "set_data_unavailable"
            if change["lost_spell_ids"]:
                return "set_bonus"
    return None


def _blocks_offhand(template, base):
    return template.inventory_type == 17 or (base.item_class == 2 and base.subclass in (2, 3, 16, 18))


def plan(world, writer, options, inventory_field, skills_field, item_fields, *, enchantment_field):
    play = world.play
    if not play.player_level() or not play.char_class or not world.char_race:
        raise ValueError("wait for character details")
    flags, durability, maximum = item_fields
    skills = {r["skill_id"] for r in professions.skill_ranks(play.me(), skills_field) if r["rank"]}
    worn = inventory.equipment_slots(play, inventory_field)
    carried = play.inventory()
    items = {guid: play.objs.get(guid) for guid in [*worn.values(), *(r[2] for r in carried)]}
    if any(not obj or not obj.entry for obj in items.values()):
        raise ValueError("wait for complete inventory data")
    templates = world.item_templates
    templates.fetch(world, writer, [(guid, obj.entry) for guid, obj in items.items()], appearance=True)
    records, bases = templates.records, templates.appearances
    current = {slot: items[guid].entry for slot, guid in worn.items()}
    # Two copies of the same item may hold different gems.
    gems = {guid: item_sockets.socket_entries(world.client_catalog, obj, enchantment_field)
            for guid, obj in items.items()}
    current_gems = {slot: gems[guid] for slot, guid in worn.items()}
    levels = {slot: item_info.item_level(world, records[current[slot]], items[guid])
              for slot, guid in worn.items()}
    skipped, candidates, moves = [], [], []
    for bag, slot, guid, entry, count in carried:
        obj = items[guid]
        t, base = records[entry], bases[entry]
        if (base.item_class not in (1, 2, 4) or t.inventory_type not in item_info.SLOTS
                or t.inventory_type in (4, 19, 28)):
            continue
        level = item_info.item_level(world, t, obj)
        binds = t.bonding == 2 and not obj.u32(flags) & item_info.SOULBOUND
        reason = _restriction(world, t, base, skills, skills_field)
        if not reason and binds and not options.bind:
            reason = "bind_on_equip"
        if not reason and (count != 1 or level is None):
            reason = "unknown_item"
        if not reason and obj.u32(maximum) and not obj.u32(durability):
            reason = "broken"
        row = {"entry": entry, "guid": str(guid), "name": t.name, "item_level": level,
               "bag": bag, "source_slot": slot, "container_slots": t.container_slots, "binds": binds}
        if reason:
            skipped.append(dict(row, reason=reason))
        else:
            candidates.append(row)

    if any(gems[int(row["guid"])] for row in candidates):
        entries = {entry for sockets in gems.values() for entry in sockets.values()}
        socket_limits.fetch_missing(world, templates, writer, entries)

    # Pick larger bags first and resolve main-hand restrictions before off-hand choices.
    def order(row):
        slots = item_info.SLOTS[records[row["entry"]].inventory_type]
        return slots[0] == OFF_HAND, -row["container_slots"], -row["item_level"]

    reserved = set()
    for row in sorted(candidates, key=order):
        entry = row["entry"]
        t, base = records[entry], bases[entry]
        slots = item_info.SLOTS[t.inventory_type]
        if t.flags & UNIQUE_EQUIPPED and entry in current.values():
            skipped.append(dict(row, reason="unique_equipped"))
            continue
        main = current.get(MAIN_HAND)
        if ((_blocks_offhand(t, base) and OFF_HAND in current)
                or (slots[0] == OFF_HAND and main and _blocks_offhand(records[main], bases[main]))):
            skipped.append(dict(row, reason="hand_conflict"))
            continue
        choices = []
        for slot in slots:
            if slot in reserved:
                continue
            if slot not in current:
                choices.append((-1, slot))
            elif (not t.container_slots and levels[slot] is not None and records[current[slot]].quality != 7
                  and row["item_level"] > levels[slot]):
                choices.append((levels[slot], slot))
        if not choices:
            skipped.append(dict(row, reason="no_upgrade"))
            continue
        # Plan in execution order. A different ring or trinket slot may keep the bonus.
        blocked = []
        limit = item_limits.definition(world.client_catalog, t.limit_category_id) if t.limit_category_id else None
        proposed = gems[int(row["guid"])]
        for old, slot in sorted(choices):
            conflict = item_limits.conflict(limit, records, current, slot)
            if conflict:
                blocked.append(dict(row, slot=slot, slot_name=inventory.SLOT_NAMES[slot], **conflict))
                continue
            if proposed:
                other = {i: [value, *current_gems[i].values()] for i, value in current.items()
                         if i != slot and i < len(inventory.GEAR_NAMES)}
                limits = socket_limits.evaluate(world.client_catalog, records, proposed.values(), proposed,
                                                other, worn=True, equipping=True)
                if limits["status"] != "clear":
                    reason = "gem_limit" if limits["status"] == "blocked" else "gem_data_unavailable"
                    blocked.append(dict(row, slot=slot, slot_name=inventory.SLOT_NAMES[slot], reason=reason,
                                        gem_limits=limits))
                    continue
            changes = item_sets.changes(world, current, {**current, slot: entry}, skills_field)
            if options.keep_sets:
                reason = _bonus_loss(changes)
                if reason:
                    blocked.append(dict(row, reason=reason, slot=slot, slot_name=inventory.SLOT_NAMES[slot],
                                        set_changes=changes))
                    continue
            break
        else:
            skipped.append(blocked[0])
            continue
        moves.append(dict(row, slot=slot, slot_name=inventory.SLOT_NAMES[slot], set_changes=changes,
                          current_guid=str(worn[slot]) if slot in worn else None,
                          current_entry=current.get(slot), current_level=old if old >= 0 else None))
        reserved.add(slot)
        current[slot] = entry
        current_gems[slot] = proposed
    return moves, skipped


def _apply(world, inventory_field, moves, expected=None):
    for row in moves:
        target, guid = row["slot"], int(row["guid"])
        slots = inventory.equipment_slots(world.play, inventory_field)
        if expected is not None and slots != expected:
            row["status"] = "inventory_changed"
            return row["status"]
        old = slots.get(target)
        carried = (row["bag"], row["source_slot"], guid, row["entry"], 1)
        if (str(old) if old else None) != row["current_guid"] or carried not in world.play.inventory():
            row["status"] = "inventory_changed"
        else:
            result = equipment.equip_carried(world, inventory_field, carried, target)
            for key in ("status", "reason_code", "inventory_reason"):
                if key in result:
                    row[key] = result[key]
        if row["status"] != "equipped":
            return row["status"]
        if expected is not None:
            expected[target] = guid
    return "equipped" if moves else "unchanged"


def _cleanup(world, writer, encode, args, limit, item_fields, merchant_fields):
    play = world.play
    free = play.free_bag_slots()
    if free is None or free >= limit:
        return {"status": "unknown_space" if free is None else "enough_space"}
    flags, money, prices = merchant_fields
    start = tuple(world.pos)
    nearby = [obj for obj in play.objs.values() if obj.typeid == 3 and obj.alive() and obj.u32(flags) & merchant.VENDOR_FLAG
              and obj.position() and math.dist(obj.position(), start) <= 60]
    if not nearby:
        return {"status": "no_vendor"}
    vendor = min(nearby, key=lambda obj: math.dist(obj.position(), start))
    sale = vendor_sales.Selection(vendor.entry, "junk")
    rows = vendor_sales.plan(world, writer, sale, item_fields)
    if not rows:
        return {"status": "empty"}
    if play.walk_to(vendor.position, 3.0, "gear-up", args, timeout=60, stuck_s=15, fail="return") != "ok":
        return {"status": "unreachable"}
    result = vendor_sales.execute(world, writer, encode, sale, rows, lambda: vendor, money, prices)
    returned = play.walk_to(lambda: start, 2.0, "gear-up", args, timeout=60, stuck_s=15, fail="return")
    return {"status": result["status"], "vendor": vendor.entry, "sold_stacks": result["sold_stacks"],
            "received_copper": result["received_copper"], "returned": returned == "ok"}


def execute(world, writer, encode, args, options, inventory_field, skills_field, item_fields, merchant_fields,
            *, enchantment_field):
    expected = inventory.equipment_slots(world.play, inventory_field)
    moves, skipped = plan(world, writer, options, inventory_field, skills_field, item_fields,
                          enchantment_field=enchantment_field)
    status = "preview" if options.preview else _apply(world, inventory_field, moves, expected)
    result = {"status": status, "moves": moves, "skipped": skipped, "keep_sets": options.keep_sets,
              "equipped": [row["entry"] for row in moves if row.get("status") == "equipped"],
              "junk_below": options.junk_below, "cleanup": None}
    if options.junk_below and status in ("equipped", "unchanged"):
        try:
            result["cleanup"] = _cleanup(world, writer, encode, args, options.junk_below, item_fields, merchant_fields)
        except ValueError as exc:
            result["cleanup"] = {"status": "unavailable", "reason": str(exc)}
    result["free_slots"] = world.play.free_bag_slots()
    emit_data(world, "gear_up", result)
    return result

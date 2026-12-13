"""Named, realm-backed equipment sets for normal player sessions."""

from dataclasses import replace
import shlex

from wowcli.gameplay import equipment, gear_set_packets as packets, inventory, item_sets
from wowcli.session import emit_data


COMMANDS = {"gear-sets", "gear-set-save", "gear-set-use", "gear-set-delete"}
REPLIES = {packets.LOAD, packets.ASSIGNED_ID, packets.USE_RESULT}
SLOTS = inventory.GEAR_NAMES


def _ignore_slots(value):
    if value == "none":
        return set()
    slots = {equipment.slot_number(token) for token in value.split(",")}
    if any(slot >= len(SLOTS) for slot in slots) or len(slots) == len(SLOTS):
        raise ValueError("choose up to 18 wearable slots to ignore")
    return slots


def _summary(gear, worn, pending=None):
    different = [SLOTS[i] for i, item in enumerate(gear.items)
                 if item != packets.IGNORE and worn.get(i, 0) != item]
    return {"index": gear.index, "guid": str(gear.guid) if gear.guid else None, "name": gear.name,
            "icon": gear.icon, "matches": not different, "different_slots": different,
            "ignored_slots": [SLOTS[i] for i, item in enumerate(gear.items) if item == packets.IGNORE],
            "pending": pending}


def _details(world, gear, worn):
    rows = []
    for slot, item in enumerate(gear.items):
        action = "ignore" if item == packets.IGNORE else "equip" if item else "clear"
        obj = world.play.objs.get(item) if action == "equip" else None
        target = inventory.describe_item(world, item, obj.entry if obj else 0, 1) if action == "equip" else None
        rows.append({"slot": slot, "slot_name": SLOTS[slot], "action": action, "item": target,
                     "current_guid": str(worn[slot]) if slot in worn else None})
    return rows


def _plan(play, gear, worn):
    carried = list(play.inventory())
    locations = {item: (bag, slot) for bag, slot, item, _, _ in carried}
    locations.update({item: (inventory.BACKPACK, slot) for slot, item in worn.items() if slot < len(SLOTS)})
    missing, blocked = [], []
    for slot, item in enumerate(gear.items):
        if item <= packets.IGNORE:
            continue
        # A missing item would be interpreted by the server as "clear".
        if item not in locations:
            missing.append({"slot": SLOTS[slot], "guid": str(item)})
            continue
        bag, source = locations[item]
        if bag == inventory.BACKPACK and source < len(SLOTS) and gear.items[source] == packets.IGNORE:
            blocked.append(SLOTS[source])
    free = inventory.carried_space(play, carried, worn)["free"]
    # The realm processes slots in order. An early removal may require
    # space even when a later equip would release a bag slot.
    slots = [worn.get(i, 0) for i in range(len(SLOTS))]
    used = needed = 0
    for i, item in enumerate(gear.items):
        if item == packets.IGNORE or slots[i] == item:
            continue
        if not item:
            used += 1
            needed = max(needed, used)
        elif item in slots:
            slots[slots.index(item)] = slots[i]
        elif not slots[i]:
            used -= 1
        slots[i] = item
    return locations, {"missing_items": missing, "blocked_slots": blocked,
                       "free_bag_slots": free, "extra_bag_slots_needed": needed}


def _set_changes(world, writer, field, skills_field, worn, expected):
    before = {i: guid for i, guid in worn.items() if i < len(SLOTS)}
    after = {i: guid for i, guid in enumerate(expected) if guid}
    entries = {}
    for guid in dict.fromkeys((*before.values(), *after.values())):
        obj = world.play.objs.get(guid)
        if not obj or not obj.entry:
            return None
        entries[guid] = obj.entry
    try:
        world.item_templates.fetch(world, writer, entries.items())
    except ValueError:
        return None
    if inventory.equipment_slots(world.play, field) != worn:
        raise ValueError("equipment changed, repeat the equipment set preview")
    return item_sets.changes(world, {i: entries[guid] for i, guid in before.items()},
                             {i: entries[guid] for i, guid in after.items()}, skills_field)


class EquipmentSets:
    def __init__(self):
        self.sets = None
        self.pending = {}
        self.use_result = None

    def receive(self, opcode, reader):
        if opcode == packets.LOAD:
            self.sets = packets.decode_sets(reader)
            self.pending.clear()
        elif opcode == packets.USE_RESULT:
            if reader.remaining() != 1:
                raise ValueError("invalid equipment set response")
            self.use_result = reader.read_u8()
        elif opcode == packets.ASSIGNED_ID:
            index, guid = packets.decode_id(reader)
            if self.pending.get(index) == "create":
                self.sets[index] = replace(self.sets[index], guid=guid)
                del self.pending[index]

    def _match(self, name):
        if name.isdecimal():
            return self.sets.get(int(name))
        matches = [gear for gear in self.sets.values() if gear.name.casefold() == name.casefold()]
        if len(matches) > 1:
            raise ValueError("duplicate equipment set name, use the index")
        return matches[0] if matches else None

    def _save(self, world, writer, worn, name, flags):
        if not name.strip() or len(name) > 31 or any(not c.isprintable() for c in name):
            raise ValueError("equipment set names require 1 to 31 printable characters")
        if set(flags) - {"ignore", "replace"} or flags.get("replace", "1") != "1":
            raise ValueError("usage: gear-set-save NAME [ignore=SLOT,...] [replace=1]")
        prior = self._match(name)
        if prior is None:
            if name.isdecimal() or "replace" in flags:
                raise ValueError("use a nonnumeric name for a new equipment set")
            index = next((i for i in range(packets.MAX_SETS) if i not in self.sets), None)
            if index is None:
                return {"status": "set_limit", "limit": packets.MAX_SETS}
            prior = packets.GearSet(index, 0, name, "INV_Misc_QuestionMark", ())
        else:
            info = _summary(prior, worn, self.pending.get(prior.index))
            if self.pending.get(prior.index) in ("create", "delete"):
                return dict(info, status="pending")
            if "replace" not in flags:
                return dict(info, status="already_exists")
        ignored = (_ignore_slots(flags["ignore"]) if "ignore" in flags
                   else {i for i, item in enumerate(prior.items) if item == packets.IGNORE})
        items = tuple(packets.IGNORE if i in ignored else worn.get(i, 0) for i in range(len(SLOTS)))
        gear = replace(prior, items=items)
        if gear == prior:
            return dict(_summary(gear, worn, self.pending.get(gear.index)), status="unchanged")

        # The server issues an ID only on creation. Updates and deletions
        # remain pending until a fresh list is received on login.
        payload = packets.encode_save(writer, gear)
        index = gear.index
        self.sets[index] = gear
        self.pending[index] = "update" if gear.guid else "create"
        world.send_packet(packets.SAVE, payload)
        if gear.guid:
            status = "update_sent"
        else:
            saved = world.play._wait(lambda: index in self.sets and bool(self.sets[index].guid), 5.0)
            status = "saved" if saved else "unconfirmed"
        return dict(_summary(self.sets.get(index, gear), worn, self.pending.get(index)), status=status)

    def _use(self, world, writer, field, gear, worn, flags, skills_field):
        if flags and flags != {"preview": "1"}:
            raise ValueError("usage: gear-set-use NAME_OR_INDEX [preview=1]")
        result = _summary(gear, worn, self.pending.get(gear.index))
        if result["pending"] in ("create", "delete"):
            return dict(result, status="pending")
        play = world.play
        locations, plan = _plan(play, gear, worn)
        result.update(plan, planned_slots=result["different_slots"])
        if result["matches"]:
            return dict(result, status="already_equipped", set_changes=[])
        if plan["missing_items"]:
            return dict(result, status="missing_items")
        if plan["blocked_slots"]:
            return dict(result, status="ignored_slot_conflict")
        if plan["free_bag_slots"] is not None and plan["extra_bag_slots_needed"] > plan["free_bag_slots"]:
            return dict(result, status="bag_full")
        expected = tuple(worn.get(i, 0) if item == packets.IGNORE else item for i, item in enumerate(gear.items))
        if flags:
            changes = _set_changes(world, writer, field, skills_field, worn, expected)
            return dict(result, status="preview", set_changes=changes)
        if play.is_dead() or play.in_combat() or play.pending_worldport is not None or world.wild_battle.active:
            return dict(result, status="character_unavailable")

        def actual():
            slots = inventory.equipment_slots(play, field)
            return tuple(slots.get(i, 0) for i in range(len(SLOTS)))

        affected = (set(gear.items) | set(worn.values())) - {0, packets.IGNORE}

        def failed():
            failure = world.inventory_failure
            return bool(failure and failure[0] and affected.intersection(failure[1]))

        # HandleEquipmentSetUse can return zero after an individual swap failed.
        self.use_result = world.inventory_failure = None
        world.send_packet(packets.USE, packets.encode_use(writer, gear.items, locations))
        play._wait(lambda: self.use_result is not None and
                   (self.use_result or failed() or actual() == expected), 6.0)
        current = actual()
        changed = [SLOTS[i] for i, item in enumerate(current) if item != worn.get(i, 0)]
        remaining = [SLOTS[i] for i, item in enumerate(current) if item != expected[i]]
        if failed():
            result.update(inventory.failure_details(world.inventory_failure[0]))
        if not remaining and self.use_result == 0:
            status = "equipped"
        elif changed and remaining:
            status = "partial"
        elif self.use_result or failed():
            status = "rejected"
        else:
            status = "unconfirmed"
        return dict(result, status=status, result_code=self.use_result, matches=not remaining,
                    changed_slots=changed, different_slots=remaining)

    def _delete(self, world, packed, gear, worn, flags):
        if flags and flags != {"confirm": "1"}:
            raise ValueError("usage: gear-set-delete NAME_OR_INDEX [confirm=1]")
        result = _summary(gear, worn, self.pending.get(gear.index))
        if self.pending.get(gear.index) in ("create", "delete"):
            return dict(result, status="pending")
        if not flags:
            return dict(result, status="confirmation_required")
        world.send_packet(packets.DELETE, packets.encode_delete(packed, gear.guid))
        # Reusing the index before the deletion has been saved can lose a new set.
        self.pending[gear.index] = "delete"
        return dict(result, status="delete_sent", pending="delete")

    def execute(self, world, writer, packed, field, verb, line, *, skills_field):
        if self.sets is None or world.play.me() is None:
            raise ValueError("wait for the character and equipment set list")
        args = shlex.split(line)[1:]
        worn = inventory.equipment_slots(world.play, field)
        if verb == "gear-sets" and not args:
            sets = [_summary(gear, worn, self.pending.get(i)) for i, gear in sorted(self.sets.items())]
            emit_data(world, "gear_sets", {"sets": sets, "limit": packets.MAX_SETS})
            return
        if not args:
            raise ValueError(f"{verb} requires an equipment set name or index")
        name, *options = args
        flags = {}
        for option in options:
            key, sep, value = option.partition("=")
            if not sep or key in flags:
                raise ValueError("use a quoted name for spaces and supply each key=value option once")
            flags[key] = value
        if verb == "gear-set-save":
            emit_data(world, "gear_set_save", self._save(world, writer, worn, name, flags))
            return
        gear = self._match(name)
        if gear is None:
            raise ValueError("unknown equipment set, use gear-sets to list names and indices")
        if verb == "gear-sets":
            if flags:
                raise ValueError("usage: gear-sets [NAME_OR_INDEX]")
            info = _summary(gear, worn, self.pending.get(gear.index))
            emit_data(world, "gear_sets", {"sets": [dict(info, slots=_details(world, gear, worn))],
                                           "limit": packets.MAX_SETS})
            return
        if verb == "gear-set-use":
            emit_data(world, "gear_set_use", self._use(world, writer, field, gear, worn, flags, skills_field))
            return
        emit_data(world, "gear_set_delete", self._delete(world, packed, gear, worn, flags))

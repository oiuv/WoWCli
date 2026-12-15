"""Place, observe and dismiss owner-specific elemental totems."""

import math
import struct
import time

from wowcli.gameplay import spellbook
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


CREATED, DESTROY = 0x1C8F, 0x1263
COMMANDS = {"totems", "totem-place", "totem-dismiss"}
ELEMENTS = {1: "fire", 2: "earth", 3: "water", 4: "air"}
DEFAULT_TIMEOUT = 6.0
PLACE_USAGE = "usage: totem-place SPELL_ID [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def decode_created(reader):
    guid = PacketGuid()
    guid.masks(reader, (6, 1, 2, 5, 3, 4, 7, 0))
    duration = reader.read_u32()
    spell = reader.read_u32()
    guid.seqs(reader, (3, 4, 5, 6, 0, 2))
    slot = reader.read_u8() + 1
    guid.seqs(reader, (1, 7))
    if slot > 4 or not guid.value() or reader.remaining():
        raise ValueError("invalid totem creation")
    return {"slot": slot, "guid": str(guid.value()), "spell_id": spell, "duration_ms": duration}


class Totems:
    def __init__(self):
        self.slots = {}
        self.last_created = {}
        self.last_by_spell = {}

    def receive(self, world, reader):
        row = decode_created(reader)
        row["name"] = spellbook.describe_spell(world, row["spell_id"], [])["name"]
        received = (time.monotonic(), row)
        self.slots[row["slot"]] = received
        self.last_created[row["slot"]] = received
        self.last_by_spell[row["spell_id"]] = received
        emit_data(world, "totem_created", row)
        return row

    def forget(self, guid):
        # The new summon can arrive before the old object's removal.
        for slot, (_, row) in self.slots.items():
            if int(row["guid"]) == guid:
                del self.slots[slot]
                break

    def describe(self, world, slot):
        start, row = self.slots[slot]
        elapsed = int((time.monotonic() - start) * 1000)
        remaining = max(0, row["duration_ms"] - elapsed) if row["duration_ms"] else None
        obj = world.play.objs.get(int(row["guid"]))
        return dict(row, element=ELEMENTS[slot], remaining_ms=remaining, visible=obj is not None,
                    entry=obj.entry if obj else None, position=obj.position() if obj else None)

    def learned(self, world):
        if not world.play.spellbook_seen:
            return {"status": "spellbook_unavailable", "totems": []}
        try:
            summons = world.client_catalog.totem_summons
        except (OSError, ValueError, struct.error):
            return {"status": "client_data_unavailable", "totems": []}
        rows = []
        for spell in sorted(world.play.known_spells):
            override = spell_override(world, spell)
            effective = override["spell_id"] if override else spell
            if effective in summons:
                slot, entry = summons[effective]
                rows.append({"spell_id": spell, "effective_spell_id": effective,
                             "name": spellbook.describe_spell(world, effective, [])["name"],
                             "slot": slot, "element": ELEMENTS[slot], "entry": entry})
        return {"status": "observed", "totems": rows}

    def place(self, world, spell, preview, timeout, wait):
        play, caster, map_id = world.play, world.char_guid, world.map_id
        result = {"requested_spell_id": spell, "preview": preview, "request_sent": False}
        if (play.me() is None or map_id is None or play.pending_worldport is not None
                or play.is_dead() or play.on_taxi() or world._mguid() != caster):
            return dict(result, status="unavailable")
        if spell not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
        override = spell_override(world, spell)
        effective = override["spell_id"] if override else spell
        try:
            summon = world.client_catalog.totem_summons.get(effective)
        except (OSError, ValueError, struct.error):
            return dict(result, status="client_data_unavailable")
        if summon is None:
            return dict(result, status="not_totem")

        slot, entry = summon
        previous = self.describe(world, slot) if slot in self.slots else None
        result.update(spell_id=effective, slot=slot, element=ELEMENTS[slot], expected_entry=entry,
                      previous_slot_guid=previous["guid"] if previous and previous["remaining_ms"] != 0 else None)
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        if cooldown:
            return dict(result, status="cooldown", cooldown=cooldown)
        if preview:
            return dict(result, status="ready")

        def same_session():
            return world.play is play and world.char_guid == caster and world.map_id == map_id

        baseline = self.last_created.get(slot)
        sequence = world.combat_log.sequence
        deadline = time.monotonic() + timeout
        cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
        result.update(cast=cast, request_sent=cast["status"] != "cooldown")
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])

        def confirmed():
            current = self.last_created.get(slot)
            return (current is not None and current is not baseline and current[1]["spell_id"] == cast["spell_id"]
                    and (baseline is None or current[1]["guid"] != baseline[1]["guid"]))

        if not confirmed():
            play._wait(lambda: not same_session() or confirmed(), max(0.0, deadline - time.monotonic()))
        if not same_session():
            return dict(result, status="session_changed")
        if not confirmed():
            return dict(result, status="summon_unconfirmed")

        received = self.last_created[slot]
        row = received[1]
        guid = row["guid"]
        if wait:
            play._wait(lambda: not same_session(), wait)
            if not same_session():
                return dict(result, status="session_changed")
            events = [event for event in world.combat_log.events
                      if event["sequence"] > sequence and event["source_guid"] == guid]
            auras = [{"target_guid": str(unit.guid), "aura": aura}
                     for unit in play.objs.values() if unit.kind in ("unit", "player")
                     for aura in play.combat.snapshot(unit.guid)["auras"]
                     if aura["caster_guid"] == guid and aura["remaining_ms"] != 0]
            result.update(effects={"combat_log": events, "active_auras": auras, "wait_seconds": wait})
        totem = self.describe(world, slot) if self.slots.get(slot) is received else dict(row, element=ELEMENTS[slot])
        return dict(result, status="placed", totem=totem, slot_current=self.slots.get(slot) is received)

    def dismiss(self, world, pack, args):
        if len(args) not in (1, 2) or (len(args) == 2 and not args[1].startswith("guid=")):
            raise ValueError("usage: totem-dismiss SLOT [guid=GUID]")
        slot = int(args[0])
        if not 1 <= slot <= 4:
            raise ValueError("totem slot must be between 1 and 4")
        expected = int(args[1][5:]) if len(args) == 2 else None
        if slot not in self.slots:
            return {"slot": slot, "status": "empty"}
        current = self.slots[slot]
        row = self.describe(world, slot)
        guid = int(row["guid"])
        if expected is not None and expected != guid:
            return dict(row, status="different_totem")
        if world.play.vehicle or world.play.is_dead() or world.play.me() is None:
            return dict(row, status="not_controlled")
        if not row["visible"] or row["remaining_ms"] == 0:
            return dict(row, status="not_active")

        payload = pack(guid, (4, 2, 1, 3, 0, 6, 7, 5), (6, 2, 4, 1, 5, 0, 3, 7))
        map_id = world.map_id
        world.send_packet(DESTROY, bytes([slot - 1]) + payload)
        changed = world.play._wait(lambda: self.slots.get(slot) is not current, 3.0)
        status = "unconfirmed"
        if changed and world.map_id == map_id:
            status = "replaced" if slot in self.slots else "removed"
        return dict(row, status=status)

    def execute(self, world, pack, verb, args):
        if verb == "totem-dismiss":
            emit_data(world, "totem_dismiss", self.dismiss(world, pack, args))
            return
        if verb == "totem-place":
            if not args or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
                raise ValueError(PLACE_USAGE)
            options = dict(word.split("=", 1) for word in args[1:] if "=" in word)
            if (len(options) != len(args) - 1 or set(options) - {"preview", "timeout", "wait"}
                    or options.get("preview", "1") != "1"):
                raise ValueError(PLACE_USAGE)
            timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
            wait = float(options.get("wait", 0))
            if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
                raise ValueError("timeout must be positive and wait must be nonnegative")
            result = self.place(world, int(args[0]), "preview" in options, timeout, wait)
            emit_data(world, "totem_place", result)
            return
        if args == ["learned"]:
            emit_data(world, "totems", self.learned(world))
        elif not args:
            emit_data(world, "totems", {"totems": [self.describe(world, i) for i in sorted(self.slots)]})
        else:
            raise ValueError("usage: totems [learned]")

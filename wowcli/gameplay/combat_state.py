"""Combat observations from 5.4.8 server packets, independent of combat policy."""

import struct
import time
from collections import deque
from typing import NamedTuple

from wowcli.gameplay import dark_soul, spell_costs, unending_resolve
from wowcli.packet import PacketGuid


POWER_UPDATE = 0x109F
AURA_UPDATE = 0x0072
SPELL_COOLDOWN = 0x0452
ITEM_COOLDOWN = 0x1904
EQUIP_DELAY_MS = 30_000  # Player::ApplyEquipCooldown sends the item and spell but no duration.
SPELL_HISTORY, MODIFY_COOLDOWN, COOLDOWN_EVENT = 0x0050, 0x1E2E, 0x1163
CLEAR_COOLDOWN = 0x162A
CLEAR_COOLDOWNS = 0x1458
REQUEST_MODIFIERS, CATEGORY_MODIFIERS = 0x1203, 0x01DB
WARRIOR_TAUNT = 355
VIGILANCE = 114030
VIGILANCE_TAUNT_EFFECT = 1 << 1


def decode_power(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 6, 7, 5, 2, 3, 0, 1))
    count = reader.read_bits(21)
    guid.seqs(reader, (7, 0, 5, 3, 1, 2, 4))
    if count > reader.remaining() // 5:
        raise ValueError("invalid power count")
    values = {reader.read_u8(): reader.read_i32() for _ in range(count)}
    guid.seqs(reader, (6,))
    return guid.value(), values


def merge_player_power(play, values, first_slot):
    """Merge only the entries from this packet. Later object fields supersede them."""
    player = play.me()
    if player is None or not play.char_class:
        return
    slots = play.w.client_catalog.reported_power_slots.get(play.char_class, {})
    for kind, amount in values.items():
        slot = slots.get(kind)
        if slot is not None and 0 <= slot < 5:
            player.fields[first_slot + slot] = amount & 0xFFFFFFFF


def decode_auras(reader):
    target = PacketGuid()
    target.masks(reader, (7,))
    full = bool(reader.read_bit())
    count = reader.read_bits(24)
    target.masks(reader, (6, 1, 3, 0, 4, 2, 5))
    if count > 256:
        raise ValueError("invalid aura slot count")

    headers = []
    for _ in range(count):
        if not reader.read_bit():
            headers.append(None)
            continue
        effects = reader.read_bits(22)
        caster = PacketGuid() if reader.read_bit() else None
        if caster is not None:
            caster.masks(reader, (3, 4, 6, 1, 5, 2, 0, 7))
        extra_effects = reader.read_bits(22)
        duration, max_duration = bool(reader.read_bit()), bool(reader.read_bit())
        if effects > 32 or extra_effects:
            raise ValueError("unsupported aura effects")
        headers.append((effects, caster, duration, max_duration))

    slots = {}
    for header in headers:
        if header is None:
            slots[reader.read_u8()] = None
            continue

        effects, caster, duration, max_duration = header
        if caster is not None:
            caster.seqs(reader, (3, 2, 1, 6, 4, 0, 5, 7))
        flags = reader.read_u8()
        caster_level_or_item_level = reader.read_u16()
        spell = reader.read_u32()
        maximum = reader.read_u32() if max_duration else None
        remaining = reader.read_u32() if duration else None
        stacks = reader.read_u8()
        effect_mask = reader.read_u32()
        amounts = [reader.read_f32() for _ in range(effects)]
        slots[reader.read_u8()] = {
            "spell_id": spell, "flags": flags, "source_level": caster_level_or_item_level,
            "caster_guid": str(caster.value()) if caster is not None else None,
            "max_duration_ms": maximum, "remaining_ms": remaining, "stacks_or_charges": stacks,
            "effect_mask": effect_mask, "effect_amounts": amounts,
        }

    target.seqs(reader, (2, 6, 7, 1, 3, 4, 0, 5))
    guid = target.value()
    for aura in slots.values():
        if aura is not None and aura["caster_guid"] is None:
            aura["caster_guid"] = str(guid)
    return guid, full, slots


def decode_modifiers(reader):
    count = reader.read_bits(21)
    if count * 8 != reader.remaining():
        raise ValueError("invalid cooldown modifier count")
    modifiers = {}
    for _ in range(count):
        # The handler negates the summed aura amount. Report the signed
        # duration change that SpellHistory adds to a positive recovery.
        adjustment = -reader.read_i32()
        category = reader.read_u32()
        if category in modifiers:
            raise ValueError("duplicate cooldown category")
        modifiers[category] = adjustment
    return modifiers


def decode_cooldowns(reader):
    guid = PacketGuid()
    guid.masks(reader, (0, 6))
    flags_missing = reader.read_bit()
    guid.masks(reader, (7, 3, 1, 5))
    count = reader.read_bits(21)
    guid.masks(reader, (2, 4))
    if not flags_missing or count > reader.remaining() // 8:
        raise ValueError("unsupported spell cooldown packet")
    spells = {reader.read_u32(): reader.read_u32() for _ in range(count)}
    guid.seqs(reader, (5, 3, 7, 4, 1, 0, 2, 6))
    return guid.value(), spells


def decode_clear_cooldown(reader):
    guid = PacketGuid()
    guid.masks(reader, (3, 6, 2))
    reader.read_bit()
    guid.masks(reader, (7, 0, 1, 5, 4))
    guid.seqs(reader, (0, 1, 2, 7, 3, 6, 5))
    spell = reader.read_u32()
    guid.seqs(reader, (4,))
    return guid.value(), [spell]


def decode_clear_cooldowns(reader):
    guid = PacketGuid()
    guid.masks(reader, (5, 6, 7, 3, 2))
    count = reader.read_bits(22)
    guid.masks(reader, (1, 0, 4))
    guid.seqs(reader, (0, 1, 7, 4, 3, 5, 6))
    if count > reader.remaining() // 4:
        raise ValueError("invalid cooldown clear count")
    spells = [reader.read_u32() for _ in range(count)]
    guid.seqs(reader, (2,))
    return guid.value(), spells


class Cooldown(NamedTuple):
    item_id: int
    category: int
    spell_end: float
    category_end: float
    on_hold: bool = False
    equipped_guid: int = 0


def decode_spell_history(reader):
    count = reader.read_bits(19)
    if count * 20 > reader.remaining():
        raise ValueError("invalid spell history count")
    for _ in range(count):
        if reader.read_bit():
            raise ValueError("unexpected spell history extra data")
    if reader.remaining() != count * 20:
        raise ValueError("invalid spell history payload")
    rows = {}
    for _ in range(count):
        category_ms, item_id, spell_ms, category, spell_id = (reader.read_u32() for _ in range(5))
        rows[spell_id] = (item_id, category, spell_ms, category_ms, category_ms == 0x80000000)
    return rows


def decode_modify_cooldown(reader):
    guid = PacketGuid()
    guid.masks(reader, (2, 1, 0, 4, 7, 3, 6, 5))
    guid.seqs(reader, (4, 1))
    delta = reader.read_i32()
    guid.seqs(reader, (3, 6, 7, 5, 0))
    spell = reader.read_u32()
    guid.seqs(reader, (2,))
    if reader.remaining():
        raise ValueError("invalid cooldown change trailer")
    return guid.value(), spell, delta


def decode_cooldown_event(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 7, 1, 5, 6, 0, 2, 3))
    guid.seqs(reader, (5, 7))
    spell = reader.read_u32()
    guid.seqs(reader, (3, 1, 2, 4, 6, 0))
    if reader.remaining():
        raise ValueError("invalid cooldown event trailer")
    return guid.value(), spell


class CombatState:
    def __init__(self):
        self.power = {}
        self.spell_costs = spell_costs.SpellCosts()
        self.power_seen_at = {}
        self.auras = {}
        self.complete_auras = set()
        self.cooldowns = {}
        self.cooldown_clear_sequence = 0
        self.cooldown_clears = deque(maxlen=64)
        self.history = {}
        self.item_estimates = {}
        self.spell_estimates = {}
        self.last_cast_failure = None
        self.global_cooldowns = {}
        self.category_modifiers = None

    def forget(self, guid):
        self.power.pop(guid, None)
        self.power_seen_at.pop(guid, None)
        self.auras.pop(guid, None)
        self.complete_auras.discard(guid)
        self.cooldowns.pop(guid, None)
        self.history.pop(guid, None)
        self.item_estimates.pop(guid, None)
        self.spell_estimates.pop(guid, None)
        self.global_cooldowns.pop(guid, None)

    def receive_history(self, guid, reader):
        rows = decode_spell_history(reader)
        now = time.monotonic()
        self.history[guid] = {
            spell: Cooldown(item_id, category, now + spell_ms / 1000, now + category_ms / 1000, hold)
            for spell, (item_id, category, spell_ms, category_ms, hold) in rows.items()
        }
        self.cooldowns.pop(guid, None)
        self.item_estimates.pop(guid, None)
        self.spell_estimates.pop(guid, None)

    def observe_spell_cast(self, guid, cast, catalog, *, talent_layout=None):
        """Estimate spell recovery from the unit's own release packet."""
        if (cast["caster_guid"] != str(guid) or cast.get("cast_source_guid") != str(guid)
                or not cast["cast_sequence"] or cast["flags"] & 1):
            return
        spell = cast["spell_id"]
        if spell == WARRIOR_TAUNT and any(
            aura["spell_id"] == VIGILANCE and aura["caster_guid"] == str(guid)
            and aura["effect_mask"] & VIGILANCE_TAUNT_EFFECT and aura["remaining_ms"] != 0
            for aura in self.snapshot(guid)["auras"]
        ):
            # The caster aura removes recovery from Taunts cast while it is active.
            return
        try:
            # Dark Soul has both a personal cooldown and a charge category.
            if catalog.spell_charge_category(spell) and spell not in dark_soul.SPELL_IDS:
                return
            spell_ms = catalog.spell_recovery_ms(spell) or 0
            category, category_ms = catalog.spell_category_recovery(spell) or (0, 0)
            if spell in dark_soul.SPELL_IDS and dark_soul.archimondes_darkness(self.auras.get(guid, {}), guid):
                spell_ms = max(0, spell_ms - dark_soul.COOLDOWN_REDUCTION_MS)
            if spell == unending_resolve.SPELL:
                reduction = unending_resolve.cooldown_reduction_ms(self.auras.get(guid, {}), guid, talent_layout)
                spell_ms = max(0, spell_ms - reduction)
        except (OSError, ValueError, struct.error):
            return
        if not (spell_ms or category_ms) or self.blocking_cooldown(guid, spell_id=spell):
            return
        now = time.monotonic()
        self.spell_estimates.setdefault(guid, {})[spell] = Cooldown(
            0, category, now + spell_ms / 1000, now + category_ms / 1000)

    def observe_equip(self, guid, item_guid, item_id, spell_id):
        if not item_guid or not spell_id:
            raise ValueError("missing item or spell in equip cooldown")
        # The realm has indicated a delay. Only a separate timer can confirm its duration.
        estimate = None
        if not self.blocking_cooldown(guid, spell_id=spell_id):
            estimate = EQUIP_DELAY_MS
            self.item_estimates.setdefault(guid, {})[spell_id] = Cooldown(
                item_id, 0, time.monotonic() + estimate / 1000, 0, equipped_guid=item_guid)
        return {"item_guid": str(item_guid), "item_id": item_id or None,
                "spell_id": spell_id, "estimated_ms": estimate}

    def observe_item_cast(self, guid, item_id, spell_id, catalog):
        self.item_estimates.get(guid, {}).pop(spell_id, None)
        try:
            data = catalog.item_use_cooldown(item_id, spell_id)
        except (OSError, ValueError, struct.error):
            return
        if data is None:
            return
        category, spell_ms, category_ms = data
        now = time.monotonic()
        self.item_estimates.setdefault(guid, {})[spell_id] = Cooldown(
            item_id, category, now + (spell_ms or category_ms) / 1000, now + category_ms / 1000)

    def cleared_since(self, guid, sequence):
        return {spell for serial, target, spells in self.cooldown_clears
                if serial > sequence and target == guid for spell in spells}

    def _clear_cooldown(self, guid, spell):
        self.cooldowns.get(guid, {}).pop(spell, None)
        self.history.get(guid, {}).pop(spell, None)
        self.item_estimates.get(guid, {}).pop(spell, None)
        self.spell_estimates.get(guid, {}).pop(spell, None)

    def _modify_cooldown(self, guid, spell, delta):
        now = time.monotonic()
        for table in (self.spell_estimates, self.item_estimates):
            estimates = table.get(guid, {})
            estimate = estimates.get(spell)
            if estimate:
                direct, shared = estimate.spell_end, estimate.category_end
                if direct > now:
                    direct += delta / 1000
                if shared > now:
                    shared += delta / 1000
                if max(direct, shared) > now:
                    estimates[spell] = estimate._replace(spell_end=direct, category_end=shared)
                else:
                    del estimates[spell]
        history = self.history.get(guid, {})
        entry = history.get(spell)
        explicit = self.cooldowns.get(guid, {})
        end = explicit.get(spell, entry.spell_end if entry else 0)
        if (entry and entry.on_hold) or end <= now:
            return
        updated = end + delta / 1000
        if updated <= now:
            self._clear_cooldown(guid, spell)
        else:
            if spell in explicit:
                explicit[spell] = updated
            if entry:
                category_end = entry.category_end + delta / 1000 if entry.category else entry.category_end
                history[spell] = entry._replace(spell_end=updated, category_end=category_end)

    def query_modifiers(self, world, args):
        usage = "usage: cooldown-modifiers [spell=ID|category=ID]"
        category_id = spell_id = None
        if args:
            key, _, value = args[0].partition("=")
            if len(args) != 1 or key not in {"spell", "category"} or not value.isdecimal() or not 0 < int(value) <= 0xFFFFFFFF:
                raise ValueError(usage)
            if key == "category":
                category_id = int(value)
            else:
                spell_id = int(value)
                try:
                    category_id = world.client_catalog.spell_cooldown_category(spell_id)
                except (OSError, ValueError, struct.error) as exc:
                    raise ValueError("spell filter requires Spell and SpellCategories client data") from exc
                if not category_id:
                    raise ValueError("no cooldown category found for this spell in client data")

        self.category_modifiers = None
        world.send_packet(REQUEST_MODIFIERS)
        world.play._wait(lambda: self.category_modifiers is not None, 3.0)
        result = {"spell_id": spell_id, "category_id": category_id}
        if self.category_modifiers is None:
            return dict(result, status="unconfirmed", modifiers=None)
        rows = [{"category_id": key, "adjustment_ms": value}
                for key, value in sorted(self.category_modifiers.items()) if category_id in (None, key)]
        return dict(result, status="received", modifiers=rows)

    def _global_timers(self, guid, now, spell_id=None, catalog=None):
        timers = [
            {"spell_id": source, "category": category, "remaining_ms": max(1, int((end - now) * 1000))}
            for category, (source, end) in sorted(self.global_cooldowns.get(guid, {}).items())
            if end > now
        ]
        if not timers or spell_id is None:
            return timers
        if catalog is None:
            return []
        try:
            category = catalog.spell_global_category(spell_id)
        except (OSError, ValueError, struct.error):
            return []
        return [row for row in timers if row["category"] == category]

    def cooldown_snapshot(self, guid, *, item_id=None, spell_id=None, catalog=None):
        now = time.monotonic()
        history = dict(self.history.get(guid, {}))
        for spell, end in self.cooldowns.get(guid, {}).items():
            if end > now:
                row = history.get(spell, Cooldown(0, 0, end, 0))
                history[spell] = row._replace(spell_end=end, on_hold=False)

        # SpellHistory::IsReady checks the requested spell and its category separately.
        shared_category = None
        if (spell_id is not None and item_id is None and catalog is not None
                and (history or self.spell_estimates.get(guid))):
            try:
                shared_category = catalog.spell_cooldown_category(spell_id)
            except (OSError, ValueError, struct.error):
                pass

        def rows(entries):
            active = []
            for spell, row in sorted(entries.items()):
                if item_id is not None and row.item_id != item_id:
                    continue
                shared = spell_id is not None and spell != spell_id
                if shared and (not shared_category or row.category != shared_category):
                    continue
                direct = 0 if shared else max(0, int((row.spell_end - now) * 1000))
                category = max(0, int((row.category_end - now) * 1000))
                if row.on_hold or direct or category:
                    active.append({"spell_id": spell, "item_id": row.item_id or None,
                                   "category": row.category or None, "on_hold": row.on_hold,
                                   "remaining_ms": None if row.on_hold else max(direct, category),
                                   "spell_remaining_ms": None if row.on_hold else direct,
                                   "category_remaining_ms": None if row.on_hold else category})
                    if shared:
                        active[-1].update(spell_id=spell_id, shared_from_spell_id=spell)
                    if row.equipped_guid:
                        active[-1].update(source="equip", item_guid=str(row.equipped_guid))
            return active

        global_timers = [] if item_id is not None else self._global_timers(guid, now, spell_id, catalog)
        return {"history_received": guid in self.history, "observed": rows(history),
                "estimated_global_cooldowns": global_timers,
                "estimated_spells": rows(self.spell_estimates.get(guid, {})),
                "estimated_items": rows(self.item_estimates.get(guid, {}))}

    def blocking_cooldown(self, guid, *, include_spell_estimates=False, **filters):
        snapshot = self.cooldown_snapshot(guid, **filters)
        if snapshot["observed"]:
            return max(snapshot["observed"], key=lambda row: (row["on_hold"], row["remaining_ms"] or 0))
        if include_spell_estimates and snapshot["estimated_spells"]:
            timer = max(snapshot["estimated_spells"], key=lambda row: row["remaining_ms"])
            return dict(timer, estimated=True)
        if include_spell_estimates and filters.get("spell_id") and snapshot["estimated_global_cooldowns"]:
            return dict(snapshot["estimated_global_cooldowns"][0], estimated=True, global_cooldown=True)
        return None

    def observe_cast_start(self, guid, cast, catalog):
        if not cast["cast_sequence"] or cast["flags"] & 1:  # CAST_FLAG_PENDING
            return
        spell_id = cast["spell_id"]
        try:
            recovery = catalog.spell_global_recovery(spell_id)
        except (OSError, ValueError, struct.error):
            return
        if recovery is None:
            return
        category, duration = recovery
        group = self.global_cooldowns.setdefault(guid, {})
        group[category] = (spell_id, time.monotonic() + duration / 1000)

    def handle(self, opcode, reader, is_visible, *, on_auras=None):
        """Update combat history and return fresh power deltas for a visible unit."""
        if opcode in (spell_costs.FLAT, spell_costs.PERCENT):
            self.spell_costs.receive(opcode, reader)
        elif opcode == CATEGORY_MODIFIERS:
            self.category_modifiers = decode_modifiers(reader)
        elif opcode == POWER_UPDATE:
            guid, values = decode_power(reader)
            if is_visible(guid):
                self.power.setdefault(guid, {}).update(values)
                self.power_seen_at.setdefault(guid, {}).update(dict.fromkeys(values, time.monotonic()))
                return guid, values
        elif opcode == AURA_UPDATE:
            guid, full, slots = decode_auras(reader)
            if is_visible(guid):
                previous = self.auras.get(guid, {}).copy() if on_auras is not None else None
                if full:
                    self.auras[guid] = {}
                    self.complete_auras.add(guid)
                observed = self.auras.setdefault(guid, {})
                now = time.monotonic()
                for slot, aura in slots.items():
                    if aura is None:
                        observed.pop(slot, None)
                    else:
                        observed[slot] = (now, aura)
                if on_auras is not None:
                    on_auras(guid, previous, observed)
        elif opcode == MODIFY_COOLDOWN:
            guid, spell, delta = decode_modify_cooldown(reader)
            if is_visible(guid):
                self._modify_cooldown(guid, spell, delta)
        elif opcode == COOLDOWN_EVENT:
            guid, spell = decode_cooldown_event(reader)
            history = self.history.get(guid, {})
            if is_visible(guid) and spell in history and history[spell].on_hold:
                self._clear_cooldown(guid, spell)
        else:
            if opcode == SPELL_COOLDOWN:
                guid, spells = decode_cooldowns(reader)
            else:
                decoder = decode_clear_cooldown if opcode == CLEAR_COOLDOWN else decode_clear_cooldowns
                guid, cleared = decoder(reader)
                spells = dict.fromkeys(cleared, 0)
            if is_visible(guid):
                if opcode in (CLEAR_COOLDOWN, CLEAR_COOLDOWNS):
                    self.cooldown_clear_sequence += 1
                    self.cooldown_clears.append((self.cooldown_clear_sequence, guid, tuple(spells)))
                observed = self.cooldowns.setdefault(guid, {})
                now = time.monotonic()
                for spell in list(observed):
                    if observed[spell] <= now:
                        del observed[spell]
                for spell, delay in spells.items():
                    if delay > 0:
                        end = now + delay / 1000
                        observed[spell] = end
                        self.spell_estimates.get(guid, {}).pop(spell, None)
                        items = self.item_estimates.get(guid, {})
                        if spell in items and items[spell].equipped_guid:
                            del items[spell]
                        history = self.history.get(guid, {})
                        if spell in history:
                            history[spell] = history[spell]._replace(spell_end=end, on_hold=False)
                    else:
                        self._clear_cooldown(guid, spell)

    def snapshot(self, guid):
        now = time.monotonic()
        auras = []
        for slot, (updated, data) in sorted(self.auras.get(guid, {}).items()):
            aura = dict(data, slot=slot)
            if aura["remaining_ms"] is not None:
                aura["remaining_ms"] = max(0, aura["remaining_ms"] - int((now - updated) * 1000))
            auras.append(aura)
        cooldowns = [
            {"spell_id": spell, "remaining_ms": max(0, int((until - now) * 1000))}
            for spell, until in sorted(self.cooldowns.get(guid, {}).items()) if until > now
        ]
        return {"guid": str(guid), "power_by_type": self.power.get(guid, {}),
                "estimated_global_cooldowns": self._global_timers(guid, now),
                "aura_baseline_received": guid in self.complete_auras,
                "auras": auras, "observed_cooldowns": cooldowns}


OPCODES = {POWER_UPDATE, AURA_UPDATE, SPELL_COOLDOWN, CLEAR_COOLDOWN, CLEAR_COOLDOWNS,
           MODIFY_COOLDOWN, COOLDOWN_EVENT, CATEGORY_MODIFIERS, spell_costs.FLAT, spell_costs.PERCENT}

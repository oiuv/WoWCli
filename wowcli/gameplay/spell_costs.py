"""Build 18414 player spell costs from client data and live spell modifiers."""

import math
import struct

from wowcli.client_data import ConditionalCosts, RuneCost
from wowcli.gameplay import runes
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


FLAT, PERCENT = 0x10F2, 0x09D3
COST = 14
POWER_NAMES = {
    0: "mana", 1: "rage", 2: "focus", 3: "energy", 6: "runic_power", 7: "soul_shards",
    9: "holy_power", 12: "chi", 13: "shadow_orbs", 14: "burning_embers", 15: "demonic_fury",
}


def _f32(value):
    # Match the realm's single-precision arithmetic before truncating to int.
    return struct.unpack("<f", struct.pack("<f", value))[0]


class SpellCosts:
    def __init__(self):
        self.flat = {}
        self.multipliers = {}
        self._data = {}

    def receive(self, opcode, reader):
        # Player::AddSpellMod writes one operation. The percentage packet
        # puts the operation last, and its values are already multipliers.
        if reader.read_bits(22) != 1:
            raise ValueError("expected one modifier operation")
        count = reader.read_bits(21)
        if count > 128 or reader.remaining() != count * 5 + 1:
            raise ValueError("invalid spell modifier count")
        operation = reader.read_u8() if opcode == FLAT else None
        changes = {}
        for _ in range(count):
            value, bit = reader.read_f32(), reader.read_u8()
            if not math.isfinite(value) or bit >= 128:
                raise ValueError("invalid spell modifier")
            changes[bit] = value
        if opcode == PERCENT:
            operation = reader.read_u8()
        if operation == COST:
            # Each packet replaces the total for these bits, including on removal.
            (self.flat if opcode == FLAT else self.multipliers).update(changes)

    def _lookup(self, world, spell):
        key = (spell, world.play.char_class)
        if key not in self._data:
            try:
                row = world.client_catalog.spell_power(*key)
            except (OSError, ValueError, struct.error):
                self._data[key] = ("data_unavailable", None)
            else:
                self._data[key] = ("unsupported_cost" if row is None else None, row)
        return self._data[key]

    def _modifiers(self, bits):
        # A modifier may cover multiple bits. Never apply it twice or guess
        # how different non-neutral totals overlap.
        flat = {self.flat[i] for i in bits if self.flat.get(i, 0.) != 0.}
        factors = {self.multipliers[i] for i in bits if self.multipliers.get(i, 1.) != 1.}
        if len(flat) > 1 or len(factors) > 1:
            return None
        return next(iter(flat), 0.), next(iter(factors), 1.)

    def _rune_estimate(self, world, result, row):
        result.update(resource="runes", power_type=5, base_cost=sum(row.counts),
                      base_runes=dict(zip(runes.NAMES, row.counts)), base_runic_power_gain=row.runic_power_gain)
        modifiers = self._modifiers(row.flags)
        if modifiers is None:
            return dict(result, status="ambiguous_modifiers")
        flat, factor = modifiers
        counts = [max(0, int(_f32((value + int(flat)) * factor))) if value else 0 for value in row.counts]
        view = world.play.runes.snapshot(world)
        enough, chosen = runes.allocation(view["slots"], counts)
        return dict(result, status="estimated", cost=sum(counts), rune_cost=dict(zip(runes.NAMES, counts)),
                    flat=flat, multiplier=factor, sufficient=enough, estimated_slots=chosen,
                    report_age_ms=view["age_ms"])

    def estimate(self, world, spell, unit_start):
        override = spell_override(world, spell) if spell in world.play.known_spells else None
        return self.estimate_action(world, spell, unit_start, override)

    def estimate_action(self, world, spell, unit_start, override):
        """Price the actual action using its own family, resource and stance rows."""
        result = {"spell_id": spell}
        play = world.play
        if spell not in play.known_spells:
            return dict(result, status="not_known")
        if override:
            result.update(override, requested_spell_id=spell)
            spell = override["spell_id"]
        player = play.me()
        if player is None or not play.char_class:
            return dict(result, status="character_unavailable")
        error, row = self._lookup(world, spell)
        if error:
            return dict(result, status=error)
        if isinstance(row, ConditionalCosts):
            # Cache static DBC alternatives only. The caster's stance can change
            # between two calls, including inside an automatic combat loop.
            options = row.by_aura
            slots = play.combat.auras.get(world.char_guid, {})
            active = {data["spell_id"] for _, data in slots.values()}
            matches = active.intersection(options)
            if len(matches) > 1:
                return dict(result, status="ambiguous_auras", matching_aura_ids=sorted(matches))
            if not matches and world.char_guid not in play.combat.complete_auras:
                return dict(result, status="auras_unavailable")
            aura = next(iter(matches), 0)
            if aura not in options:
                return dict(result, status="no_matching_aura", required_aura_ids=sorted(options))
            result["cost_aura_id"] = aura or None
            row = options[aura]
            if row is None:
                return dict(result, status="unsupported_cost")
        if isinstance(row, RuneCost):
            return self._rune_estimate(world, result, row)
        slot, power, fixed, percent, bits = row
        if power not in POWER_NAMES:
            return dict(result, status="unsupported_cost")
        current = player.fields.get(unit_start + 0x01A + slot)
        maximum = player.u32(unit_start + 0x020 + slot)
        base = player.u32(unit_start + 0x076) if power == 0 else maximum
        result.update(power_type=power, resource=POWER_NAMES[power], slot=slot, current=current, maximum=maximum)
        if not maximum or (percent and not base):
            return dict(result, status="power_unavailable")
        base_cost = fixed + int(_f32(_f32(base * percent) / 100.))
        result["base_cost"] = base_cost
        modifiers = self._modifiers(bits)
        if modifiers is None:
            return dict(result, status="ambiguous_modifiers")
        delta, factor = modifiers
        adjusted = base_cost + int(delta)
        cost = max(0, int(_f32(adjusted * factor)) if base_cost else adjusted)
        return dict(result, status="estimated", flat=delta, multiplier=factor, cost=cost,
                    sufficient=current >= cost if current is not None else None)

    def execute(self, world, args, unit_start):
        if len(args) != 1 or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
            raise ValueError("usage: spell-cost SPELL_ID")
        emit_data(world, "spell_cost", self.estimate(world, int(args[0]), unit_start))

"""Native damage, healing, power gains, and other combat events from a player session."""

from collections import deque
import struct
import time

from wowcli.gameplay.spell_results import MISS_NAMES
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


HEAL, PERIODIC, PARTY_KILL = 0x09FB, 0x0CF2, 0x048A
SPELL_EXECUTE = 0x00D8
ENERGIZE = 0x0D79
ATTACK_STOP = 0x12AF
DAMAGE_SHIELD = 0x05F3
IMMUNITY, SPELL_MISS = 0x08FB, 0x1570
INSTANT_KILL = 0x09F8
BUILDING = 0x14BF
# VictimState in the realm's melee attack-state packet.
MELEE_OUTCOMES = dict(enumerate(("MISS", "HIT", "DODGE", "PARRY", "INTERRUPT", "BLOCK", "EVADE", "IMMUNE", "DEFLECT")))
TYPES = {"damage", "heal", "energize", "kill", "summon", "miss", "reflect", "instakill", "building"}


def receive_attack_stop(world, reader):
    attacker, victim = PacketGuid(), PacketGuid()
    victim.masks(reader, (5, 6))
    attacker.masks(reader, (3, 6, 7, 2, 5))
    victim.masks(reader, (4,))
    dead = bool(reader.read_bit())
    victim.masks(reader, (3, 0, 2, 7))
    attacker.masks(reader, (4, 1, 0))
    victim.masks(reader, (1,))
    victim.seqs(reader, (0, 3, 5, 2))
    attacker.seqs(reader, (0, 6, 3))
    victim.seqs(reader, (4,))
    attacker.seqs(reader, (1, 4))
    victim.seqs(reader, (6,))
    attacker.seqs(reader, (5, 7, 2))
    victim.seqs(reader, (1, 7))
    source = attacker.value()
    if reader.remaining() or not source:
        raise ValueError("invalid attack stop")
    # Nearby attacks share this broadcast. Only our own stop should restart
    # the player's swing loop after a stun.
    if source == world.char_guid:
        world.attackstop_t = time.time()
    elif source == world.play.controlled_guid():
        world.pet_attack_stop = (source, victim.value(), dead)
    return source, victim.value(), dead


def decode_building(reader):
    # GameObject::ModifyHealth sends this only to the responsible player.
    source, target, player = PacketGuid(), PacketGuid(), PacketGuid()
    source.masks(reader, (2,))
    target.masks(reader, (2,))
    player.masks(reader, (7,))
    target.masks(reader, (4,))
    player.masks(reader, (3, 5))
    target.masks(reader, (0,))
    player.masks(reader, (2, 6))
    source.masks(reader, (4,))
    target.masks(reader, (5,))
    player.masks(reader, (0, 1))
    target.masks(reader, (1,))
    source.masks(reader, (0, 3, 6))
    target.masks(reader, (7,))
    source.masks(reader, (7, 5))
    target.masks(reader, (6,))
    player.masks(reader, (4,))
    source.masks(reader, (1,))
    target.masks(reader, (3,))

    source.seqs(reader, (2,))
    spell = reader.read_u32()
    player.seqs(reader, (5, 6))
    target.seqs(reader, (7,))
    player.seqs(reader, (1,))
    target.seqs(reader, (1,))
    player.seqs(reader, (2,))
    source.seqs(reader, (7, 5))
    target.seqs(reader, (0, 2, 6))
    source.seqs(reader, (1, 6))
    damage = reader.read_i32()
    target.seqs(reader, (5,))
    player.seqs(reader, (0,))
    source.seqs(reader, (0,))
    player.seqs(reader, (7, 4))
    target.seqs(reader, (3,))
    source.seqs(reader, (3,))
    target.seqs(reader, (4,))
    source.seqs(reader, (4,))
    player.seqs(reader, (3,))
    if not (source.value() and target.value() and player.value()):
        raise ValueError("missing building event GUID")
    # The signed amount precedes clamping to the building's actual health.
    return source.value(), target.value(), {
        "type": "building", "spell_id": spell, "player_guid": str(player.value()),
        "amount": abs(damage), "health_delta": -damage,
        "method": "damage" if damage > 0 else "repair" if damage < 0 else "unchanged",
    }


def decode_damage_shield(reader):
    # Unit::DealMeleeDamage calls the original attacker guid and the
    # shield wearer victimGuid. For the return hit their roles reverse.
    target, source = PacketGuid(), PacketGuid()
    target.masks(reader, (1,))
    source.masks(reader, (2,))
    if reader.read_bit():
        raise ValueError("unexpected damage shield fields")
    source.masks(reader, (6,))
    target.masks(reader, (3,))
    source.masks(reader, (4,))
    target.masks(reader, (2, 5, 6))
    source.masks(reader, (3,))
    target.masks(reader, (0,))
    source.masks(reader, (5, 1, 0))
    target.masks(reader, (7, 4))
    source.masks(reader, (7,))
    target.seqs(reader, (2,))
    source.seqs(reader, (6,))
    target.seqs(reader, (6, 4))
    source.seqs(reader, (3,))
    target.seqs(reader, (7,))
    resisted = reader.read_i32()
    source.seqs(reader, (4,))
    target.seqs(reader, (1,))
    amount = reader.read_u32()
    source.seqs(reader, (7,))
    spell = reader.read_u32()
    overkill = max(0, reader.read_i32())  # -1 when the damage does not exceed health.
    target.seqs(reader, (5,))
    source.seqs(reader, (5,))
    target.seqs(reader, (0,))
    source.seqs(reader, (1, 0, 2))
    school = reader.read_u32()
    target.seqs(reader, (3,))
    return source.value(), target.value(), {
        "type": "damage", "method": "damage_shield", "spell_id": spell, "school_mask": school,
        "amount": amount, "overkill": overkill, "effective_amount": max(0, amount - overkill),
        "reported_resisted": resisted,  # This realm always writes zero here.
    }


def decode_immunity(reader):
    """Unit::SendSpellDamageImmune includes no numeric SpellMissInfo."""
    source, target = PacketGuid(), PacketGuid()
    source.masks(reader, (5, 0))
    target.masks(reader, (6,))
    debug = bool(reader.read_bit())
    source.masks(reader, (7,))
    target.masks(reader, (5, 2))
    source.masks(reader, (2, 1, 3))
    target.masks(reader, (4,))
    source.masks(reader, (4,))
    target.masks(reader, (7,))
    source.masks(reader, (6,))
    target.masks(reader, (3, 1, 0))
    target.seqs(reader, (4, 3))
    source.seqs(reader, (2,))
    target.seqs(reader, (6, 5))
    source.seqs(reader, (3,))
    target.seqs(reader, (7, 2, 0))
    source.seqs(reader, (7, 5, 0, 1, 4))
    spell = reader.read_u32()
    target.seqs(reader, (1,))
    source.seqs(reader, (6,))
    return source.value(), target.value(), {
        "type": "miss", "method": "immunity", "spell_id": spell,
        "reason": None, "reason_name": "IMMUNE", "debug_format": debug,
    }


def decode_spell_miss(reader):
    source, target = PacketGuid(), PacketGuid()
    source.masks(reader, (5, 1, 4, 0, 7, 3, 2, 6))
    # Unit::SendSpellMiss always writes one target and no optional floats.
    if reader.read_bits(23) != 1:
        raise ValueError("expected a single spell miss")
    target.masks(reader, (0, 1, 6, 2, 5, 3, 4, 7))
    if reader.read_bit():
        raise ValueError("unexpected spell miss fields")
    reason = reader.read_u8()
    target.seqs(reader, (7, 5, 0, 6, 3, 2, 1, 4))
    source.seqs(reader, (6, 4, 2, 0, 1))
    spell = reader.read_u32()
    source.seqs(reader, (3, 7, 5))
    return source.value(), target.value(), {
        "type": "miss", "method": "spell_miss", "spell_id": spell,
        "reason": reason, "reason_name": MISS_NAMES.get(reason, "UNKNOWN"),
    }


def decode_heal(reader):
    spell, absorbed, amount, overheal = (reader.read_u32() for _ in range(4))
    source, target = PacketGuid(), PacketGuid()
    target.masks(reader, (0,))
    source.masks(reader, (2, 6))
    target.masks(reader, (2,))
    critical = bool(reader.read_bit())
    source.masks(reader, (3, 0, 5))
    target.masks(reader, (3,))
    if reader.read_bit():
        raise ValueError("unexpected power data in heal")
    target.masks(reader, (7, 5))
    source.masks(reader, (7,))
    target.masks(reader, (4,))
    reader.read_bits(2)
    source.masks(reader, (4, 1))
    target.masks(reader, (1, 6))
    for guid, index in ((source, 2), (target, 6), (source, 5), (source, 3), (target, 7),
                        (source, 7), (source, 6), (source, 1), (target, 2), (target, 4),
                        (target, 3), (target, 0), (target, 5), (source, 0), (target, 1), (source, 4)):
        guid.seqs(reader, (index,))
    return source.value(), target.value(), {
        "type": "heal", "method": "spell", "spell_id": spell, "amount": amount,
        "effective_amount": max(0, amount - overheal), "overheal": overheal,
        "absorbed": absorbed, "critical": critical,
    }


def decode_energize(reader):
    source, target = PacketGuid(), PacketGuid()
    target.masks(reader, (7, 3))
    source.masks(reader, (1,))
    target.masks(reader, (4, 2))
    source.masks(reader, (3,))
    target.masks(reader, (5,))
    if reader.read_bit():
        raise ValueError("unexpected supplemental power data in energize")
    source.masks(reader, (7, 0, 2, 4, 6))
    target.masks(reader, (6, 1, 0))
    source.masks(reader, (5,))
    target.seqs(reader, (0,))
    source.seqs(reader, (5,))
    target.seqs(reader, (6,))
    source.seqs(reader, (6,))
    target.seqs(reader, (2,))
    source.seqs(reader, (0,))
    target.seqs(reader, (1,))
    amount = reader.read_i32()
    for guid, index in ((target, 4), (source, 1), (source, 7), (target, 5),
                        (source, 2), (source, 3), (target, 7), (source, 4), (target, 3)):
        guid.seqs(reader, (index,))
    return source.value(), target.value(), {
        "type": "energize", "method": "spell", "amount": amount,
        "spell_id": reader.read_u32(), "power_type": reader.read_u32(),
    }


def decode_periodic(reader):
    source, target = PacketGuid(), PacketGuid()
    target.masks(reader, (7,))
    source.masks(reader, (0, 7))
    target.masks(reader, (1,))
    if reader.read_bits(21) != 1:
        raise ValueError("expected a single periodic aura")
    target.masks(reader, (0,))
    has_overheal, has_absorb = not reader.read_bit(), not reader.read_bit()
    critical, has_overkill, has_school = bool(reader.read_bit()), not reader.read_bit(), not reader.read_bit()
    target.masks(reader, (5, 3))
    source.masks(reader, (1,))
    target.masks(reader, (2,))
    source.masks(reader, (6, 3, 4))
    if reader.read_bit():
        raise ValueError("unexpected power data in periodic aura")
    source.masks(reader, (2,))
    target.masks(reader, (6,))
    source.masks(reader, (5,))
    target.masks(reader, (4,))

    overheal = reader.read_u32() if has_overheal else 0
    amount, aura_type = reader.read_u32(), reader.read_u32()
    overkill = reader.read_u32() if has_overkill else 0
    absorbed = reader.read_u32() if has_absorb else 0
    school_or_power = reader.read_u32() if has_school else None
    source.seqs(reader, (5, 3))
    target.seqs(reader, (4,))
    spell = reader.read_u32()
    for guid, index in ((target, 6), (source, 7), (source, 1), (target, 5), (source, 0),
                        (target, 1), (target, 7), (source, 4), (target, 3), (source, 2),
                        (target, 0), (target, 2), (source, 6)):
        guid.seqs(reader, (index,))

    row = {"method": "periodic", "spell_id": spell, "amount": amount,
           "absorbed": absorbed, "critical": critical, "aura_type": aura_type}
    if aura_type in (3, 89):
        row.update(type="damage", overkill=overkill, effective_amount=max(0, amount - overkill),
                   school_mask=school_or_power)
    elif aura_type in (8, 20):
        row.update(type="heal", overheal=overheal, effective_amount=max(0, amount - overheal))
    elif aura_type in (21, 24):
        # The percentage-based power tick omits the power type. The flat
        # energize packet uses an absent mask to represent mana (type 0).
        row.update(type="energize", power_type=None if aura_type == 21 else (school_or_power or 0))
    else:
        return None
    return source.value(), target.value(), row


def decode_instakill(reader):
    # Spell::EffectInstaKill sends this before damage or any party kill credit.
    caster, target = PacketGuid(), PacketGuid()
    caster.masks(reader, (6,))
    target.masks(reader, (0,))
    caster.masks(reader, (7,))
    target.masks(reader, (2,))
    caster.masks(reader, (3, 1, 2, 0, 4))
    target.masks(reader, (4, 7, 1, 6, 5))
    caster.masks(reader, (5,))
    target.masks(reader, (3,))
    caster.seqs(reader, (0,))
    target.seqs(reader, (1,))
    caster.seqs(reader, (3, 4, 5, 7))
    target.seqs(reader, (0,))
    caster.seqs(reader, (6,))
    target.seqs(reader, (2, 4))
    caster.seqs(reader, (1,))
    spell = reader.read_i32()
    target.seqs(reader, (3,))
    caster.seqs(reader, (2,))
    target.seqs(reader, (7, 6, 5))
    if not caster.value() or not target.value() or spell <= 0:
        raise ValueError("invalid instant-kill effect")
    return caster.value(), target.value(), {"type": "instakill", "spell_id": spell}


def decode_kill(reader):
    source, target = PacketGuid(), PacketGuid()
    for guid, index in ((source, 7), (source, 2), (target, 1), (source, 4), (target, 2),
                        (target, 5), (source, 3), (source, 1), (source, 0), (target, 3),
                        (target, 0), (target, 4), (source, 6), (target, 7), (source, 5), (target, 6)):
        guid.masks(reader, (index,))
    for guid, index in ((source, 0), (source, 5), (target, 0), (target, 2), (source, 7),
                        (source, 6), (source, 1), (source, 4), (target, 4), (target, 1),
                        (source, 2), (target, 6), (target, 3), (target, 5), (target, 7), (source, 3)):
        guid.seqs(reader, (index,))
    return source.value(), target.value(), {"type": "kill"}


def _effect_guids(reader, count, order):
    if count > reader.remaining():
        raise ValueError("invalid spell execution GUID count")
    guids = [PacketGuid() for _ in range(count)]
    for guid in guids:
        guid.masks(reader, order)
    return guids


def decode_spell_summons(reader):
    caster = PacketGuid()
    caster.masks(reader, (0, 6, 5, 7, 2))
    count = reader.read_bits(19)
    caster.masks(reader, (4,))
    if count > 32:
        raise ValueError("invalid executed spell effect count")
    effects = []
    for _ in range(count):
        attacks = _effect_guids(reader, reader.read_bits(21), (5, 4, 2, 3, 1, 0, 6, 7))
        energizes = _effect_guids(reader, reader.read_bits(20), (0, 3, 1, 5, 6, 4, 7, 2))
        if reader.read_bits(21):
            raise ValueError("unsupported spell execution effect data")
        pet_feed = reader.read_bits(22)
        items = reader.read_bits(22)
        targets = _effect_guids(reader, reader.read_bits(24), (6, 5, 1, 0, 3, 4, 7, 2))
        effects.append((attacks, energizes, pet_feed, items, targets))
    caster.masks(reader, (1, 3))
    if reader.read_bit():
        raise ValueError("unsupported spell execution header")

    summoned = []
    for attacks, energizes, pet_feed, items, targets in effects:
        for target in targets:
            target.seqs(reader, (7, 5, 1, 2, 6, 4, 0, 3))
        # Only the length of the other effects is needed to read the summon effect.
        reader.skip(sum(12 + sum(guid.parts) for guid in energizes)
                    + sum(4 + sum(guid.parts) for guid in attacks) + 4 * pet_feed)
        effect = reader.read_u32()
        reader.skip(4 * items)
        if effect == 28:
            summoned.extend(target.value() for target in targets)
    spell = reader.read_u32()
    caster.seqs(reader, (5, 7, 1, 6, 2, 0, 4, 3))
    return caster.value(), spell, summoned


DECODERS = {HEAL: decode_heal, ENERGIZE: decode_energize, PERIODIC: decode_periodic, PARTY_KILL: decode_kill, INSTANT_KILL: decode_instakill,
            BUILDING: decode_building, IMMUNITY: decode_immunity,
            SPELL_MISS: decode_spell_miss, DAMAGE_SHIELD: decode_damage_shield}


def summon_owner(log, unit, owner_fields, spells):
    owner = unit.u64(owner_fields[0]) or unit.u64(owner_fields[1])
    if owner:
        return owner
    caster, spell = log.summons.get(unit.guid, (0, 0))
    return caster if spell in spells else 0


def healing_totals(heals):
    amounts = ("effective_amount", "overheal", "absorbed")
    totals = dict.fromkeys(amounts, 0)
    recipients = {}
    for event in heals:
        guid = event["target_guid"]
        row = recipients.setdefault(guid, {"guid": guid, "tick_count": 0, **dict.fromkeys(amounts, 0)})
        row["tick_count"] += 1
        for key in amounts:
            row[key] += event[key]
            totals[key] += event[key]
    return dict(totals, recipients=list(recipients.values()))


class CombatLog:
    def __init__(self):
        self.started = time.monotonic()
        self.events = deque(maxlen=512)
        self.summons = {}
        self.spell_names = {}
        self.sequence = 0

    def spell_damage_since(self, caster, spell, after, *, targets=None, method=None):
        """Return matching damage events in receipt order, including repeat hits."""
        source = str(caster)
        rows = []
        for row in reversed(self.events):
            if row["sequence"] <= after:
                break
            if (row["type"] == "damage" and row["spell_id"] == spell and row["source_guid"] == source
                    and (targets is None or row["target_guid"] in targets)
                    and (method is None or row["method"] == method)):
                rows.append(row)
        return list(reversed(rows))

    def direct_spell_damage(self, caster, spell, targets, after):
        """Return the first direct damage receipt for each intended victim."""
        source = str(caster)
        damage = {}
        for row in self.events:
            if (row["sequence"] > after and row["type"] == "damage" and row["method"] == "spell"
                    and row["spell_id"] == spell and row["source_guid"] == source
                    and row["target_guid"] in targets):
                damage.setdefault(row["target_guid"], row)
        return damage

    def receive(self, world, opcode, reader):
        if opcode == SPELL_EXECUTE:
            caster, spell, summoned = decode_spell_summons(reader)
            if reader.remaining():
                raise ValueError("unexpected spell execution log trailer")
            for guid in summoned:
                self.summons[guid] = (caster, spell)
                if len(self.summons) > self.events.maxlen:
                    self.summons.pop(next(iter(self.summons)))
                self.record(world, caster, guid, {"type": "summon", "spell_id": spell})
            return None
        result = DECODERS[opcode](reader)
        if reader.remaining():
            raise ValueError("unexpected combat log trailer")
        if result is not None:
            source, target, detail = result
            return self.record(world, source, target, detail)
        return None

    def observe_cast_outcomes(self, world, cast):
        for miss in cast.get("misses", ()):
            reason = miss["reason"]
            incoming = int(miss["guid"]) == world.char_guid and int(cast["caster_guid"]) != world.char_guid
            if reason not in (9, 11) and not (incoming and reason in (1, 2, 7, 8)):
                continue
            detail = {"method": "spell_go", "spell_id": cast["spell_id"],
                      "cast_sequence": cast["cast_sequence"], "server_time_ms": cast["server_time_ms"]}
            if miss["reason"] == 11:
                detail.update(type="reflect", reflected_result=miss["reflected_result"],
                              reflected_result_name=miss["reflected_result_name"])
            else:
                detail.update(type="miss", reason=reason, reason_name=MISS_NAMES[reason])
            self.record(world, int(cast["caster_guid"]), int(miss["guid"]), detail)

    def damage(self, world, hit, method):
        spell = hit.get("spell")
        if method == "spell":
            school = hit["school"]
            overkill = hit["overkill"]
            critical = bool(hit["hit"] & 0x2)
        else:
            school = 0
            for mask, _, _ in hit["subs"]:
                school |= mask
            overkill = hit["over"]
            critical = bool(hit["hit"] & 0x200)
        amount = hit["dmg"]
        row = {
            "type": "damage", "method": method, "spell_id": spell, "school_mask": school,
            "amount": amount, "effective_amount": max(0, amount - overkill), "overkill": overkill,
            "absorbed": hit["absorb"], "resisted": hit["resist"], "blocked": hit["blocked"],
            "critical": critical, "hit_flags": hit["hit"],
        }
        if method == "melee" and "state" in hit:
            row["melee_outcome"] = MELEE_OUTCOMES.get(hit["state"], "UNKNOWN")
        self.record(world, hit["attacker"], hit["victim"], row)

    def record(self, world, source, target, detail):
        self.sequence += 1
        received = time.monotonic()
        row = dict(detail, sequence=self.sequence, time_ms=int((received - self.started) * 1000),
                   source_guid=str(source) if source else None, target_guid=str(target) if target else None)
        for name, guid in (("source_entry", source), ("target_entry", target)):
            obj = world.play.objs.get(guid)
            row[name] = (obj.entry or None) if obj is not None else None
        spell = detail.get("spell_id")
        if spell:
            if spell not in self.spell_names:
                try:
                    item = world.client_catalog.lookup("spell", spell)
                except (OSError, ValueError, struct.error):
                    item = None
                self.spell_names[spell] = item["name"] if item else None
            row["spell_name"] = self.spell_names[spell]
        self.events.append(row)
        if row["type"] in {"kill", "instakill"} and (encounters := getattr(world, "instance_encounters", None)):
            encounters.attempts.observe_defeat(world, row["target_guid"], row["type"])
        death = getattr(world.play, "death", None)
        if target == world.char_guid and death is not None:
            death.recap.observe_event(world, row, received)
        if world.char_guid and (world.char_guid in (source, target)
                                or row.get("player_guid") == str(world.char_guid)):
            emit_data(world, "combat_event", row)
        return row

    def kill_since(self, entry, guid, since):
        """Find a fresh party-kill event for exactly this target, including a vanished summon."""
        for event in reversed(self.events):
            if event["sequence"] <= since:
                break
            if (event["type"] == "kill" and event["target_guid"] == str(guid)
                    and event["target_entry"] in (None, entry)):
                return event
        return None

    def execute(self, world, args, options):
        if len(args) > 1 or options.keys() - {"limit", "type"}:
            raise ValueError("usage: combat-log [GUID|all] [limit=N] [type=damage|heal|energize|kill|summon|miss|reflect|instakill|building]")
        limit = int(options.get("limit", 25))
        if not 1 <= limit <= 200:
            raise ValueError("combat-log limit must be between 1 and 200")
        kind = options.get("type")
        if kind and kind not in TYPES:
            raise ValueError("combat-log type must be damage, heal, energize, kill, summon, miss, reflect, instakill, or building")
        scoped = not args or args[0].lower() != "all"
        guid = str(int(args[0], 0)) if scoped and args else str(world.char_guid) if scoped else None
        matches = [row for row in self.events
                   if (guid is None or guid in (row["source_guid"], row["target_guid"], row.get("player_guid")))
                   and (not kind or kind == row["type"])]
        emit_data(world, "combat_log", {"guid": guid, "type": kind, "events": matches[-limit:]})

"""Confirmed currency-funded bonus loot from the native 18414 raid prompt."""

import struct
import time

from wowcli.gameplay import inventory
from wowcli.session import emit_data


TOAST = 0x001B
COMMANDS = {"bonus-rolls", "bonus-roll"}


def decode_reward(reader):
    if not reader.read_bit():
        return None
    kind = reader.read_bits(2)
    default_display = reader.read_bit()
    if kind == 0:
        reader.read_bit()
        reader.skip(16)  # Upgrade, suffix, random property, and display model.
        entry = reader.read_u32()
        reader.read_u32()  # Loot specialization.
        reader.read_u32()  # Native item toasts send zero here.
        reward = {"kind": "items", "entry": entry, "count": 1}
    elif kind == 3:
        reward = {"kind": "money", "received_copper": reader.read_u32()}
    else:
        return None
    if not default_display:
        reader.read_u8()
    if reader.remaining():
        raise ValueError("unexpected bonus-roll reward trailer")
    return reward


def _catalog(world):
    try:
        return world.client_catalog.bonus_roll_templates
    except (OSError, ValueError, struct.error):
        return None


def _source_key(world, guid):
    if guid is None:
        return None
    value = int(guid)
    kind = {0xF13: "unit", 0xF15: "unit", 0xF11: "go"}.get(value >> 52)
    if kind:
        obj = world.play.objs.get(value)
        return kind, obj.entry if obj is not None else (value >> 32) & 0xFFFFF
    return None


class BonusRolls:
    def __init__(self):
        self.active = {}
        self.recent = None
        self.pending = None
        self.next_offer = 1
        self.world_entered_at = 0.0

    def leave_map(self):
        self.active.clear()
        self.pending = None
        self.world_entered_at = time.monotonic()

    def observe_auras(self, world):
        catalog = _catalog(world)
        if not catalog or world.play.pending_worldport is not None:
            return
        now = time.monotonic()
        active = {}
        for slot, (observed_at, aura) in world.play.combat.auras.get(world.char_guid, {}).items():
            aura_id = aura["spell_id"]
            if aura_id not in catalog or observed_at < self.world_entered_at:
                continue
            remaining = aura["remaining_ms"]
            deadline = None if remaining is None else observed_at + remaining / 1000
            if deadline is not None and deadline <= now:
                continue
            caster = aura["caster_guid"]
            options = catalog[aura_id]
            source_key = _source_key(world, caster)
            direct = next((row for row in options if (row["source_kind"], row["source_entry"]) == source_key), None)
            template = direct if direct is not None else options[0] if len(options) == 1 else None
            if template is None:
                continue

            old = self.active.get(slot)
            if old is None or (old["aura_spell_id"], old["caster_guid"]) != (aura_id, caster):
                old = dict(template, offer_id=self.next_offer, aura_spell_id=aura_id,
                           caster_guid=caster, source_guid=caster if direct else None,
                           roll_spell_id=world.client_catalog.bonus_roll_trigger(aura_id), submitted=False)
                self.next_offer += 1
                active[slot] = dict(old, deadline=deadline)
                world.events.append(("bonus_roll_offered", old["offer_id"]))
                emit_data(world, "bonus_roll_offered", self._describe(world, active[slot], now))
            else:
                active[slot] = dict(old, deadline=deadline)
        self.active = active

    def _describe(self, world, offer, now):
        result = {key: value for key, value in offer.items() if key != "deadline"}
        balance, _ = world.currency_wallet.observation(offer["currency_id"])
        deadline = offer["deadline"]
        return dict(result, currency_balance=balance, cost=1,
                    remaining_ms=None if deadline is None else max(0, int((deadline - now) * 1000)))

    def receive(self, world, reader):
        if self.pending is not None and self.pending["reward"] is None:
            reward = decode_reward(reader)
            if reward is not None:
                self.pending["reward"] = reward
                self.check_receipt(world)

    def check_receipt(self, world):
        pending = self.pending
        if pending is None or pending["reward"] is None or world.play.pending_worldport is not None:
            return
        offer, reward = pending["offer"], pending["reward"]
        balance, update = world.currency_wallet.observation(offer["currency_id"])
        if update <= pending["currency_update"] or balance != pending["balance"] - 1:
            return
        if reward["kind"] == "items":
            entry = reward["entry"]
            if inventory.carried_counts(world.play)[entry] < pending["items"][entry] + reward["count"]:
                return
            reward["name"] = inventory.describe_item(world, 0, entry, reward["count"])["name"]
        elif pending["money"] is None or world.play.money_copper() != pending["money"] + reward["received_copper"]:
            return

        result = dict(reward, status="received", source="bonus_roll", offer_id=offer["offer_id"],
                      source_guid=offer["source_guid"], source_entry=offer["source_entry"],
                      currency_id=offer["currency_id"], currency_spent=1)
        pending["result"] = result
        self.recent = result
        self.pending = None
        world.instance_progress.observe_loot(world, pending["visit"], reward["kind"], [result])
        world.events.append(("bonus_roll_received", offer["offer_id"]))
        emit_data(world, "bonus_roll_received", result)

    def execute(self, world, verb, args):
        self.observe_auras(world)
        if verb == "bonus-rolls":
            if args:
                raise ValueError("usage: bonus-rolls")
            now = time.monotonic()
            emit_data(world, "bonus_rolls", {
                "status": "observed" if _catalog(world) is not None else "bonus_roll_data_unavailable",
                "offers": [self._describe(world, offer, now) for offer in self.active.values()],
                "last_result": self.recent,
            })
            return
        if len(args) != 2 or not args[0].isdecimal() or args[1] != "confirm=1":
            raise ValueError("usage: bonus-roll OFFER_ID confirm=1")
        offer_id = int(args[0])
        offer = next((row for row in self.active.values() if row["offer_id"] == offer_id), None)
        result = self._roll(world, offer)
        emit_data(world, "bonus_roll_result", dict(result, offer_id=offer_id))

    def _roll(self, world, offer):
        if offer is None or world.play.pending_worldport is not None:
            return {"status": "not_offered"}
        if offer["submitted"]:
            return {"status": "already_submitted"}
        spell = offer["roll_spell_id"]
        if spell is None:
            return {"status": "spell_data_unavailable"}
        balance, update = world.currency_wallet.observation(offer["currency_id"])
        if balance is None:
            return {"status": "currency_unobserved"}
        if balance < 1:
            return {"status": "insufficient_currency", "currency_id": offer["currency_id"]}
        pending = dict(offer=offer, balance=balance, currency_update=update,
                       items=inventory.carried_counts(world.play), money=world.play.money_copper(),
                       visit=world.instance_progress.visit_token, reward=None, result=None)
        offer["submitted"] = True
        self.pending = pending
        try:
            with world.casts.expect(spell=spell) as sequence:
                world.cast(spell, sequence=sequence)
                world.play._wait(lambda: self.pending is not pending
                                 or (world.casts.result or {}).get("status") == "rejected", 8)
            cast = world.casts.result
        finally:
            self.pending = None
        if pending["result"] is not None:
            return pending["result"]
        if cast and cast["status"] == "rejected":
            return {"status": "rejected", "reason": cast["reason"]}
        return {"status": "unconfirmed", "reward_observed": pending["reward"] is not None}

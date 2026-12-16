"""Player-to-player trade observations and commands for build 18414."""

import struct
from collections import Counter

from wowcli.gameplay import character_stats, enchantments, inventory
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


STATUS, OFFER = 0x1963, 0x181E
OPEN, BEGIN, ACCEPT, UNACCEPT, CANCEL = 0x0267, 0x1CE3, 0x144D, 0x0023, 0x1941
SET_ITEM, CLEAR_ITEM, SET_GOLD = 0x03D5, 0x00A7, 0x14E3
SLOT_COUNT, TRANSFER_SLOTS = 7, 6
NONTRADED_SLOT = TRANSFER_SLOTS
TEMPORARY_TRADE_SECONDS = 2 * 60 * 60
CAST_DEFERRED = 29  # SPELL_FAILED_DONT_REPORT after the realm queues the spell for trade completion.
COMMANDS = {"trade-state", "trade-open", "trade-begin", "trade-item", "trade-clear", "trade-gold",
            "trade-accept", "trade-unaccept", "trade-cancel", "trade-enchant"}

STATUS_NAMES = {
    0: "failed", 1: "target_stunned", 2: "initiated", 3: "currency_not_tradable",
    4: "player_not_found", 5: "too_far_away", 6: "accepted", 7: "dead",
    9: "state_changed", 10: "wrong_faction", 11: "already_trading",
    13: "restricted_account", 14: "complete", 15: "logging_out",
    16: "player_ignored", 17: "target_logging_out", 18: "petition",
    20: "stunned", 21: "player_busy", 22: "wrong_realm",
    23: "not_enough_currency", 24: "proposed", 27: "unaccepted",
    28: "target_dead", 30: "cancelled", 31: "not_on_taplist",
}
PROPOSED, INITIATED, ACCEPTED, UNACCEPTED, STATE_CHANGED, COMPLETE, CANCELLED = 24, 2, 6, 27, 9, 14, 30
ACTIVE = {"incoming", "requested", "open"}


def decode_status(reader):
    reader.read_bit()
    code = reader.read_bits(5)
    proposer = None
    if code == PROPOSED:
        guid = PacketGuid()
        guid.masks(reader, (6, 2, 1, 4, 7, 3, 0, 5))
        guid.seqs(reader, (6, 2, 1, 7, 5, 4, 0, 3))
        proposer = guid.value() or None
    return code, proposer


def _decode_item_header(reader):
    unwrapped = bool(reader.read_bit())
    gift, creator = PacketGuid(), PacketGuid()
    gift.masks(reader, (2,))
    locked = False
    if unwrapped:
        creator.masks(reader, (3, 5, 1, 6, 0))
        locked = bool(reader.read_bit())
        creator.masks(reader, (4, 7, 2))
    gift.masks(reader, (0, 4, 7, 3, 6, 1, 5))
    return gift, creator, unwrapped, locked


def _decode_item(reader, header):
    gift, creator, unwrapped, locked = header
    item = {"wrapped": not unwrapped}
    if unwrapped:
        creator.seqs(reader, (3,))
        maximum = reader.read_u32()
        reader.read_u32()
        reforge = reader.read_u32()
        creator.seqs(reader, (1, 5, 7, 6, 0))
        enchant, durability = reader.read_u32(), reader.read_u32()
        creator.seqs(reader, (2,))
        gems = [reader.read_u32() for _ in range(3)]
        property_id, charges, suffix = reader.read_i32(), reader.read_i32(), reader.read_u32()
        creator.seqs(reader, (4,))
        item.update(locked=locked, durability=durability, max_durability=maximum, reforge_id=reforge,
                    enchantment_id=enchant, gems=gems, random_property_id=property_id, spell_charges=charges,
                    suffix_factor=suffix, creator_guid=str(creator.value()) if creator.value() else None)

    gift.seqs(reader, (4,))
    slot = reader.read_u8()
    gift.seqs(reader, (5, 1, 2, 3))
    entry = reader.read_u32()
    gift.seqs(reader, (7, 0))
    count = reader.read_u32()
    gift.seqs(reader, (6,))
    return dict(item, slot=slot, entry=entry, count=count, transfers=slot < TRANSFER_SLOTS,
                gift_creator_guid=str(gift.value()) if gift.value() else None)


def decode_offer(reader):
    reader.read_u32()
    reader.read_u32()
    spell_id = reader.read_u32()
    side, copper = reader.read_u8(), reader.read_u64()
    slots = reader.read_u32()
    reader.read_u32()
    reader.read_u32()
    count = reader.read_bits(20)
    if side not in (0, 1) or slots != SLOT_COUNT or count > slots:
        raise ValueError("invalid trade offer layout")
    headers = [_decode_item_header(reader) for _ in range(count)]
    items = [_decode_item(reader, header) for header in headers]
    if reader.remaining() or len({item["slot"] for item in items}) != count or any(
        not 0 <= item["slot"] < slots or not item["entry"] or not item["count"] for item in items
    ):
        raise ValueError("invalid trade offer contents")
    return bool(side), {"money_copper": copper, "spell_id": spell_id, "items": items}


def _empty_offer():
    return {"money_copper": 0, "spell_id": 0, "items": []}


def _binding(item, flags_field):
    if item is None or flags_field is None:
        return "unknown"
    flags = item.u32(flags_field)
    if not flags & inventory.SOULBOUND:
        return "unbound"
    return "temporarily_tradeable" if flags & inventory.BOP_TRADEABLE else "soulbound"


def nontraded_item(offer):
    return next((item for item in offer["items"] if item["slot"] == NONTRADED_SLOT), None)


def enchant_preview(world, spell, level=None):
    try:
        recipe, slot = enchantments.spell_recipe(world.client_catalog, (spell,), level)
    except (AttributeError, OSError, ValueError, struct.error):
        return {"spell_id": spell}
    description = recipe["description"] if level else recipe["template"]
    return {"spell_id": spell, "enchantment_id": recipe["id"], "slot": recipe["slot"],
            "slot_index": slot, "description": description, "target_level": level}


class TradeSession:
    def __init__(self, *, level_field=None):
        self.level_field = level_field
        self.revision = 0
        self._start("idle", None)

    def _start(self, phase, partner):
        self.phase = phase
        self.partner_guid = partner
        self.last_status = None
        self.own = _empty_offer()
        self.partner = _empty_offer()
        self._offer_changed()

    def _offer_changed(self):
        self.revision += 1
        self.accept_sent = False
        self.partner_accepted = False
        self.plan = None
        self.receipt = None

    def receive_status(self, world, code, proposer):
        if code == PROPOSED and proposer:
            self._start("incoming", proposer)
        elif code == INITIATED and self.phase in {"incoming", "requested"}:
            self.phase = "open"
        elif code == ACCEPTED and self.phase == "open":
            self.partner_accepted = True
        elif code == UNACCEPTED and self.phase == "open":
            # This notification can also mean only the partner withdrew.
            self.partner_accepted = False
        elif code == STATE_CHANGED and self.phase == "open":
            self._offer_changed()
        elif code == COMPLETE and self.phase == "open":
            self.phase = "complete"
        elif code == CANCELLED and self.phase in ACTIVE:
            self.phase = "cancelled"
        elif code not in {PROPOSED, INITIATED, ACCEPTED, UNACCEPTED, STATE_CHANGED, COMPLETE, CANCELLED}:
            if self.phase == "requested":
                self.phase = "rejected"
        status = STATUS_NAMES.get(code, str(code))
        self.last_status = status
        world.emit("trade", status=status, code=code, partner=self.partner_guid or 0)

    def receive_offer(self, world, from_partner, offer):
        if self.phase != "open":
            return
        if from_partner:
            if offer != self.partner:
                self.partner = offer
                self._offer_changed()
        else:
            # Some realms send their own offer after a spell update. Retain
            # locally selected item identifiers, which are absent on the wire.
            selected = {row["slot"]: row for row in self.own["items"]}
            for row in offer["items"]:
                prior = selected.get(row["slot"])
                if prior and (prior["entry"], prior["count"]) == (row["entry"], row["count"]):
                    row.update({k: prior[k] for k in ("guid", "bag", "bag_slot") if k in prior})
            if offer != self.own:
                self.own = offer
                self._offer_changed()
        emit_data(world, "trade_offer", {"side": "partner" if from_partner else "own",
                                         "revision": self.revision, **self._offer_view(world, offer, from_partner)})

    def _offer_view(self, world, offer, from_partner):
        shown = dict(offer, items=[
            dict(row, name=inventory.describe_item(world, int(row.get("guid", 0)), row["entry"], row["count"])["name"])
            for row in sorted(offer["items"], key=lambda row: row["slot"])
        ])
        if offer["spell_id"]:
            level = None
            if self.level_field is not None:
                target = world.play.me() if from_partner else world.play.objs.get(self.partner_guid)
                if target is not None:
                    level = target.u32(self.level_field) or None
            shown["enchant"] = enchant_preview(world, offer["spell_id"], level)
        return shown

    def snapshot(self, world, money_field):
        receipt = None
        if self.phase == "complete":
            self.confirm_settlement(world, money_field)
            receipt = self.receipt or {"status": "unconfirmed"}
        return {"phase": self.phase, "revision": self.revision,
                "partner_guid": str(self.partner_guid) if self.partner_guid else None,
                "own": dict(self._offer_view(world, self.own, False), source="local_selection"),
                "partner": dict(self._offer_view(world, self.partner, True), source="realm"),
                "accept_sent": self.accept_sent, "partner_accepted": self.partner_accepted,
                "server_status": self.last_status, "settlement": receipt}

    def capture_plan(self, player, money_field, flags_field=None):
        me = player.me()
        if me is None:
            raise ValueError("player state has not arrived yet")
        carried = {str(guid): (entry, count) for _, _, guid, entry, count in player.inventory()}
        for row in self.own["items"]:
            guid = row.get("guid")
            if guid is None:
                continue
            if carried.get(guid) != (row["entry"], row["count"]):
                raise ValueError("an offered item changed in the bags. Clear its trade slot and offer it again")
            if flags_field is not None and row["transfers"]:
                if _binding(player.objs.get(int(guid)), flags_field) == "soulbound":
                    raise ValueError("an offered item is now soulbound. Clear its trade slot before accepting")

        items = Counter()
        for direction, offer in ((1, self.partner), (-1, self.own)):
            for item in offer["items"]:
                if item["transfers"]:
                    items[item["entry"]] += direction * item["count"]
        balance = me.u64(money_field)
        if self.own["money_copper"] > balance:
            raise ValueError("the offered copper exceeds the current balance")
        return {"before_copper": balance,
                "copper_delta": self.partner["money_copper"] - self.own["money_copper"],
                "items": {entry: (player.item_count(entry), count) for entry, count in sorted(items.items())},
                "outgoing_guids": {int(row["guid"]) for row in self.own["items"] if row["transfers"] and "guid" in row}}

    def record_enchant_plan(self, world, plan, field):
        if self.own["spell_id"]:
            plan["offered_enchant_spell"] = self.own["spell_id"]
        spell = self.partner["spell_id"]
        if not spell:
            return
        target = nontraded_item(self.own)
        if target is None or not target.get("guid"):
            raise ValueError("select your own item in trade slot 6 before accepting the enchantment")
        guid = int(target["guid"])
        item = world.play.objs.get(guid)
        if item is None or item.entry != target["entry"]:
            raise ValueError("the item in trade slot 6 is no longer available")
        planned = enchant_preview(world, spell)
        expected = {"spell_id": spell, "item_guid": str(guid)}
        if field is not None and "slot_index" in planned:
            slot = planned["slot_index"]
            previous = enchantments.enchantment_field(item, field, slot)[0]
            expected.update(enchantment_id=planned["enchantment_id"], slot=planned["slot"],
                            previous_enchantment_id=previous or None)
            plan["enchant_field"] = field + slot * 3
        plan["received_enchant"] = expected

    def confirm_settlement(self, world, money_field):
        if self.receipt is not None:
            return True
        plan = self.plan
        player = world.play
        me = player.me()
        if self.phase != "complete" or plan is None or me is None:
            return False
        copper = me.u64(money_field) - plan["before_copper"]
        observed = [{"entry": entry, "quantity_delta": player.item_count(entry) - baseline}
                    for entry, (baseline, _) in plan["items"].items()]
        if copper != plan["copper_delta"] or any(
            row["quantity_delta"] != plan["items"][row["entry"]][1] for row in observed
        ):
            return False
        carried = {row[2] for row in player.inventory()}
        if plan["outgoing_guids"] & carried:
            return False
        result = {"status": "verified", "copper_delta": copper, "items": observed}
        if plan.get("offered_enchant_spell"):
            result["offered_enchant_spell"] = plan["offered_enchant_spell"]
        expected = plan.get("received_enchant")
        if expected:
            guid = int(expected["item_guid"])
            item = player.objs.get(guid)
            if guid not in carried or item is None:
                return False
            if "enchant_field" in plan:
                if item.u32(plan["enchant_field"]) != expected["enchantment_id"]:
                    return False
                result["received_enchant"] = dict(expected, status="verified")
            else:
                result["received_enchant"] = dict(expected, status="unverified")
        self.receipt = result
        return True


def _set_item(world, session, seat, bag, slot, item_fields, *, preview):
    player = world.play
    item = next((row for row in player.inventory() if row[:2] == (bag, slot)), None)
    if item is None or not item[3]:
        raise ValueError("the selected bag slot has no loaded item")
    _, _, guid, entry, count = item
    flags_field, played_field = item_fields
    obj = player.objs.get(guid)
    binding = _binding(obj, flags_field)
    transfers = seat < TRANSFER_SLOTS
    selection = {"slot": seat, "bag": bag, "bag_slot": slot, "guid": str(guid), "entry": entry, "count": count,
                 "transfers": transfers}
    result = dict(selection, binding=binding, sent=False)
    if transfers and binding == "soulbound":
        return dict(result, status="blocked", reason="soulbound")
    if transfers and binding == "temporarily_tradeable":
        result["recipient_check"] = "realm_on_accept"
        if preview:
            started = obj.u32(played_field)
            try:
                elapsed = character_stats.played_time(world)["total_seconds"] - started
            except ValueError:
                elapsed = None
            remaining = None
            if elapsed is not None and elapsed >= 0:
                remaining = max(0, TEMPORARY_TRADE_SECONDS - elapsed)
            result["trade_seconds_remaining"] = remaining

    current_slot = next((row["slot"] for row in session.own["items"] if row.get("guid") == str(guid)), None)
    if current_slot is not None:
        if current_slot == seat:
            return dict(result, status="already_selected")
        return dict(result, status="blocked", reason="already_offered", current_slot=current_slot)
    if preview:
        return dict(result, status="preview")
    world.send_packet(SET_ITEM, struct.pack("<BBB", seat, slot, bag))
    session.own["items"] = [row for row in session.own["items"] if row["slot"] != seat] + [selection]
    session._offer_changed()
    return dict(result, status="selection_sent", sent=True)


def propose_enchant(world, session, spell, replace):
    player = world.play
    if player.me() is None or player.is_dead():
        raise ValueError("the player must be alive and in the world")
    if spell not in player.known_spells:
        raise ValueError(f"the character has not learned spell {spell}")
    original = nontraded_item(session.partner)
    if original is None or original.get("wrapped") or original.get("locked") or original["count"] != 1:
        raise ValueError("your partner must display one usable item in trade slot 6")
    recipe, slot = enchantments.spell_recipe(world.client_catalog, (spell,), None)
    if session.own["spell_id"] and session.own["spell_id"] != spell:
        raise ValueError("there is already a different enchantment proposed for this trade")
    details = {"spell_id": spell, "enchantment_id": recipe["id"], "item_entry": original["entry"],
               "slot": recipe["slot"], "partner_guid": str(session.partner_guid)}
    if session.own["spell_id"] == spell:
        return dict(details, status="already_proposed", revision=session.revision)
    if slot != 0 and not replace:
        raise ValueError("this enchantment uses a slot the trade window does not show; use replace=1")
    if slot == 0 and original.get("enchantment_id") and not replace:
        raise ValueError("the item already has a permanent enchantment; use replace=1")

    def observed():
        return session.phase == "open" and session.own["spell_id"] == spell and nontraded_item(session.partner) == original

    def rejected():
        reply = world.casts.result
        return (reply if reply and reply["status"] == "rejected" and reply["reason"] != CAST_DEFERRED else None)

    with world.casts.expect(spell=spell) as sequence:
        world.cast(spell, sequence=sequence, trade_item=True)
        player._wait(lambda: observed() or rejected() is not None or session.phase != "open"
                     or nontraded_item(session.partner) != original, 15.0)
        if observed():
            return dict(details, status="proposed", revision=session.revision)
        if rejected():
            return dict(details, status="rejected", reason=rejected()["reason"])
        return dict(details, status="unconfirmed", revision=session.revision)


def execute(world, encode, command, args, money_field, *, enchant_field=None, item_fields=(None, None)):
    session = world.trade_session
    forms = {"trade-state": "", "trade-open": "TARGET", "trade-begin": "PARTNER_GUID",
             "trade-item": "TRADE_SLOT BAG SLOT [preview=1]", "trade-clear": "TRADE_SLOT", "trade-gold": "COPPER",
             "trade-accept": "[REVISION]", "trade-unaccept": "", "trade-cancel": "",
             "trade-enchant": "SPELL_ID [replace=1]"}
    if command == "trade-enchant":
        valid = len(args) == 1 or len(args) == 2 and args[1] == "replace=1"
    elif command == "trade-item":
        valid = len(args) == 3 or len(args) == 4 and args[3] == "preview=1"
    elif command == "trade-accept":
        valid = len(args) <= 1
    else:
        valid = len(args) == len(forms[command].split())
    if not valid:
        raise ValueError(f"usage: {command} {forms[command]}".rstrip())

    if command == "trade-open":
        if session.phase in ACTIVE:
            raise ValueError("finish or cancel the active trade first")
        target = world.resolve_target(args[0])
        if target is None or not 0 < target <= 0xFFFFFFFFFFFFFFFF or target == world.char_guid:
            raise ValueError("trade-open requires another player's GUID or a known group member name")
        session._start("requested", target)
        world.send_packet(OPEN, encode(target, (5, 1, 4, 2, 3, 7, 0, 6), (4, 6, 2, 0, 3, 7, 5, 1)))
        world.emit("trade_open", target=target)
    elif command == "trade-begin":
        if session.phase != "incoming" or int(args[0]) != session.partner_guid:
            raise ValueError("trade-begin requires the GUID of the pending trade invitation")
        world.send_packet(BEGIN)
        world.play._wait(lambda: session.phase != "incoming", 5.0)
    elif command == "trade-cancel":
        world.send_packet(CANCEL)
        if session.phase in ACTIVE:
            world.play._wait(lambda: session.phase not in ACTIVE, 5.0)
    elif command == "trade-state":
        if session.phase == "complete" and session.plan is not None:
            world.play._wait(lambda: session.confirm_settlement(world, money_field), 5.0)
    else:
        if session.phase != "open":
            raise ValueError("the trade window has not opened")
        if command == "trade-enchant":
            world.pump(0.15)
            if session.phase != "open":
                raise ValueError("the trade ended before the enchantment was proposed")
            spell = int(args[0])
            if not 0 < spell <= 0xFFFFFFFF:
                raise ValueError("spell ID must be a positive 32-bit integer")
            emit_data(world, "trade_enchant", propose_enchant(world, session, spell, len(args) == 2))
        elif command in {"trade-item", "trade-clear"}:
            seat = int(args[0])
            if not 0 <= seat < SLOT_COUNT:
                raise ValueError("trade slot must be between 0 and 6")
            if command == "trade-item":
                result = _set_item(world, session, seat, int(args[1]), int(args[2]), item_fields,
                                   preview=len(args) == 4)
                emit_data(world, "trade_item", result)
            elif any(row["slot"] == seat for row in session.own["items"]):
                world.send_packet(CLEAR_ITEM, bytes((seat,)))
                session.own["items"] = [row for row in session.own["items"] if row["slot"] != seat]
                session._offer_changed()
        elif command == "trade-gold":
            amount = int(args[0])
            me = world.play.me()
            if me is None or not 0 <= amount <= me.u64(money_field):
                raise ValueError("offered copper must be between zero and the current balance")
            if amount != session.own["money_copper"]:
                world.send_packet(SET_GOLD, struct.pack("<Q", amount))
                session.own["money_copper"] = amount
                session._offer_changed()
        elif command == "trade-unaccept":
            world.send_packet(UNACCEPT)
            session.accept_sent = False
            session.plan = None
        else:
            world.pump(0.15)
            if session.phase != "open":
                raise ValueError("the trade ended before acceptance")
            if args and int(args[0]) != session.revision:
                raise ValueError("the offer changed. Read trade-state before accepting")
            if not args and (session.own["spell_id"] or session.partner["spell_id"]):
                raise ValueError("inspect the enchantment in trade-state and supply its revision to trade-accept")
            plan = session.capture_plan(world.play, money_field, item_fields[0])
            session.record_enchant_plan(world, plan, enchant_field)
            session.plan = plan
            session.accept_sent = True
            world.send_packet(ACCEPT)
            if session.partner_accepted:
                world.play._wait(lambda: session.phase != "open" or not session.partner_accepted, 5.0)
                if session.phase == "complete":
                    world.play._wait(lambda: session.confirm_settlement(world, money_field), 5.0)
    emit_data(world, "trade_state", session.snapshot(world, money_field))

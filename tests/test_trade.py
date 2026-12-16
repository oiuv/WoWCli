import json
import struct
from contextlib import nullcontext
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, CMSG_CAST_SPELL, WorldClient, packed_guid
from wowcli.gameplay import inventory, trade


class TradeTests(unittest.TestCase):
    def test_trade_proposal_reports_the_partner_guid(self):
        self.assertEqual(trade.decode_status(ByteReader(bytes.fromhex("60 28 06 25"))),
                         (trade.PROPOSED, 0x0700000000000024))

    def test_offer_decodes_unwrapped_and_wrapped_items_and_the_non_transfer_slot(self):
        headers = BitWriter()
        headers.bits(2, 20)
        headers.bit(True)
        headers.bits(0, 17)
        headers.bit(False)
        headers.bits(0, 8)
        payload = (
            struct.pack("<IIIBQIII", 0, 0, 0, 1, 11, 7, 0, 7) + headers.flush()
            + struct.pack("<11IBII", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 159, 2)
            + struct.pack("<BII", 6, 123, 1)
        )
        peer, offer = trade.decode_offer(ByteReader(payload))
        self.assertTrue(peer)
        self.assertEqual(offer["money_copper"], 11)
        self.assertEqual([(row["slot"], row["entry"], row["count"], row["wrapped"], row["transfers"])
                          for row in offer["items"]], [(0, 159, 2, False, True), (6, 123, 1, True, False)])

    def test_partner_offer_change_invalidates_an_earlier_acceptance(self):
        tracked = trade.TradeSession()
        world = SimpleNamespace(trade_session=tracked, client_catalog=SimpleNamespace(lookup=lambda *_: None),
                                emit=Mock(), pump=Mock(), send_packet=Mock())
        tracked.receive_status(world, trade.PROPOSED, 42)
        tracked.receive_status(world, trade.INITIATED, None)
        revision = tracked.revision
        tracked.accept_sent = True
        tracked.receive_offer(world, True, {"money_copper": 11, "spell_id": 0, "items": []})
        self.assertFalse(tracked.accept_sent)
        with self.assertRaisesRegex(ValueError, "offer changed"):
            trade.execute(world, packed_guid, "trade-accept", [str(revision)], 0)
        world.send_packet.assert_not_called()

    def test_completion_requires_the_copper_and_outgoing_item_changes(self):
        balance, carried = 100, [(255, 27, 81, 159, 2)]
        player = SimpleNamespace(
            me=lambda: SimpleNamespace(u64=lambda _: balance),
            inventory=lambda: carried,
            item_count=lambda entry: sum(row[4] for row in carried if row[3] == entry),
        )
        world = SimpleNamespace(play=player, emit=Mock())
        tracked = trade.TradeSession()
        tracked.receive_status(world, trade.PROPOSED, 42)
        tracked.receive_status(world, trade.INITIATED, None)
        tracked.own["items"] = [{"slot": 0, "entry": 159, "count": 2, "guid": "81", "transfers": True}]
        tracked.partner["money_copper"] = 11
        tracked.plan = tracked.capture_plan(player, 0)
        tracked.receive_status(world, trade.COMPLETE, None)
        balance += 11
        self.assertFalse(tracked.confirm_settlement(world, 0))
        carried.clear()
        self.assertTrue(tracked.confirm_settlement(world, 0))
        self.assertEqual(tracked.receipt, {"status": "verified", "copper_delta": 11,
                                          "items": [{"entry": 159, "quantity_delta": -2}]})

    def test_item_binding_preview_and_confirmation_keep_the_trade_open(self):
        flags = {1: inventory.SOULBOUND, 2: 6000}
        item = SimpleNamespace(u32=flags.get)
        player = SimpleNamespace(inventory=lambda: [(255, 27, 81, 159, 1)], objs={81: item},
                                 me=lambda: SimpleNamespace(u64=lambda _: 0))
        session = trade.TradeSession()
        session._start("open", 42)
        world = SimpleNamespace(trade_session=session, play=player, emit=Mock(), send_packet=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))
        before = session.revision

        def set_item(*args):
            trade.execute(world, packed_guid, "trade-item", list(args), 0, item_fields=(1, 2))
            event, state = world.emit.call_args_list[-2:]
            self.assertEqual((event.args[0], state.args[0]), ("trade_item", "trade_state"))
            return json.loads(event.kwargs["data"])

        blocked = set_item("0", "255", "27")
        self.assertEqual((blocked["status"], blocked["reason"], blocked["sent"]), ("blocked", "soulbound", False))
        self.assertEqual((session.phase, session.revision), ("open", before))
        world.send_packet.assert_not_called()

        displayed = set_item("6", "255", "27")
        self.assertTrue(displayed["sent"])
        self.assertFalse(displayed["transfers"])
        world.send_packet.assert_called_once_with(trade.SET_ITEM, bytes((6, 27, 255)))

        session.own["items"].clear()
        flags[1] |= inventory.BOP_TRADEABLE
        with patch("wowcli.gameplay.trade.character_stats.played_time", return_value={"total_seconds": 9000}):
            preview = set_item("0", "255", "27", "preview=1")
        self.assertEqual(preview["recipient_check"], "realm_on_accept")
        self.assertEqual((preview["status"], preview["trade_seconds_remaining"]), ("preview", 4200))
        self.assertEqual(world.send_packet.call_count, 1)

        outgoing = set_item("0", "255", "27")
        self.assertEqual((outgoing["status"], outgoing["binding"]), ("selection_sent", "temporarily_tradeable"))
        self.assertEqual(world.send_packet.call_count, 2)
        flags[1] = inventory.SOULBOUND
        with self.assertRaisesRegex(ValueError, "now soulbound"):
            session.capture_plan(player, 0, flags_field=1)

    def test_trade_cast_encodes_slot_six_and_the_trade_target_mask(self):
        world = WorldClient.__new__(WorldClient)
        world.send_packet = Mock()
        world.emit = Mock()
        world.cast(7418, sequence=9, trade_item=True)
        world.send_packet.assert_called_once_with(CMSG_CAST_SPELL, bytes.fromhex("40360080020000 07 09 fa1c0000"))
        world.emit.assert_called_once_with("cast", spell=7418, trade_slot=6)
        with self.assertRaisesRegex(ValueError, "only cast target"):
            world.cast(7418, item_guid=123, trade_item=True)

    def test_enchant_proposal_waits_for_offer_and_does_not_accept_trade(self):
        session = trade.TradeSession()
        session._start("open", 77)
        session.partner["items"] = [{"slot": 6, "entry": 86183, "count": 1, "enchantment_id": 4414}]
        recipe = {"id": 4720, "skill_id": 0, "effects": [], "description": "+4 Health", "template": "+$k1 Health"}
        catalog = SimpleNamespace(spell_enchantments={7418: ((53, 4720, 38679),)},
                                  enchantment_details=lambda *_: recipe)
        player = SimpleNamespace(me=lambda: object(), is_dead=lambda: False, known_spells={7418})
        casts = SimpleNamespace(result=None, expect=Mock(return_value=nullcontext(2)))
        world = SimpleNamespace(play=player, client_catalog=catalog, casts=casts, cast=Mock())

        def wait(predicate, timeout):
            casts.result = {"status": "rejected", "reason": trade.CAST_DEFERRED}
            self.assertFalse(predicate())
            session.own["spell_id"] = 7418
            session._offer_changed()
            self.assertTrue(predicate())

        player._wait = wait
        with self.assertRaisesRegex(ValueError, "replace=1"):
            trade.propose_enchant(world, session, 7418, False)
        world.cast.assert_not_called()
        result = trade.propose_enchant(world, session, 7418, True)
        self.assertEqual((result["status"], result["enchantment_id"]), ("proposed", 4720))
        self.assertFalse(session.accept_sent)
        world.cast.assert_called_once_with(7418, sequence=2, trade_item=True)

    def test_incoming_enchant_receipt_keeps_ownership_and_waits_for_enchant_update(self):
        session = trade.TradeSession()
        session._start("open", 42)
        session.own["items"] = [{"slot": 6, "entry": 86183, "count": 1, "guid": "8", "transfers": False}]
        session.partner["spell_id"] = 7418
        current = [4414]
        item = SimpleNamespace(entry=86183, u32=lambda _: current[0])
        player = SimpleNamespace(me=lambda: SimpleNamespace(u64=lambda _: 100),
                                 inventory=lambda: [(255, 27, 8, 86183, 1)], objs={8: item})
        catalog = SimpleNamespace(spell_enchantments={7418: ((53, 4720, 38679),)},
                                  enchantment_details=lambda *_: {"id": 4720, "skill_id": 0,
                                                                   "effects": [], "description": "+4 Health",
                                                                   "template": "+$k1 Health"})
        world = SimpleNamespace(play=player, client_catalog=catalog)
        plan = session.capture_plan(player, 0)
        session.record_enchant_plan(world, plan, 10)
        session.plan, session.phase = plan, "complete"
        self.assertFalse(session.confirm_settlement(world, 0))
        current[0] = 4720
        self.assertTrue(session.confirm_settlement(world, 0))
        self.assertEqual(session.receipt["received_enchant"],
                         {"spell_id": 7418, "item_guid": "8", "enchantment_id": 4720, "slot": "permanent",
                          "previous_enchantment_id": 4414, "status": "verified"})

    def test_preview_uses_the_owner_of_the_item_being_enchanted(self):
        tracked = trade.TradeSession(level_field=100)
        tracked._start("open", 42)
        owner = SimpleNamespace(u32=lambda _: 90)
        partner = SimpleNamespace(u32=lambda _: 60)
        play = SimpleNamespace(me=lambda: owner, objs={42: partner})
        catalog = SimpleNamespace(
            spell_enchantments={7418: ((53, 4720, 38679),)},
            enchantment_details=lambda _, level: {
                "id": 4720, "skill_id": 0, "effects": [], "template": "+$k1 Health", "description": f"+{level} Health",
            },
        )
        world = SimpleNamespace(play=play, client_catalog=catalog)
        offer = {"spell_id": 7418, "money_copper": 0, "items": []}
        self.assertEqual(tracked._offer_view(world, offer, True)["enchant"]["description"], "+90 Health")
        self.assertEqual(tracked._offer_view(world, offer, False)["enchant"]["description"], "+60 Health")
        play.objs.clear()
        self.assertEqual(tracked._offer_view(world, offer, False)["enchant"]["description"], "+$k1 Health")

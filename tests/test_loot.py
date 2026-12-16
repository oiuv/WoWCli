import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import loot, loot_packets as packets


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        self.state = loot.LootSession()
        self.me, self.friend = 0x0700000000000001, 0x0700000000000002
        self.source = 0x0807060504030201
        self.creature = bytes.fromhex("07 03 06 02 05 00 09 04")
        self.world = SimpleNamespace(
            emit=Mock(), loot_state=self.state, char_guid=self.me,
            play=SimpleNamespace(objs={self.source: SimpleNamespace(entry=40)}),
            party=SimpleNamespace(group={"loot_method": 2, "looter_guid": str(self.friend), "members": [
                {"guid": str(self.me), "name": "A"}, {"guid": str(self.friend), "name": "B"}]}))

    def receive(self, header):
        self.state.receive(self.world, 0x1C3F, ByteReader, bytes.fromhex(header) + self.creature)
        self.assertEqual(self.world.emit.call_args.args, ("loot_assignment",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_looters_master_and_undesignated_broadcasts(self):
        master = self.receive("cc 2f c0 06 03")
        self.assertEqual(master, {"source_guid": str(self.source), "entry": 40,
                                  "looter_guid": None, "master_guid": str(self.friend),
                                  "roster_master_guid": str(self.friend), "name": "B", "is_self": False})
        self.world.party.group["loot_method"] = 1
        me = self.receive("be 0b c0 06 00")
        self.assertEqual((me["looter_guid"], me["name"], me["is_self"]), (str(self.me), "A", True))
        self.assertIsNone(me["roster_master_guid"])
        self.world.play.objs.clear()
        self.world.party.group = None
        solo = self.receive("af c0")
        self.assertIsNone(solo["is_self"])
        self.assertIsNone(solo["entry"])
        self.assertIsNone(solo["looter_guid"])
        self.assertIsNone(solo["master_guid"])
        self.assertFalse(self.state.windows)
        loot.execute(self.world, BitWriter, "loot-assignments", ["limit=2"], 0)
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {"assignments": [me, solo]})
        self.state.leave_map()
        self.assertFalse(self.state.assignments)

    def test_specific_corpse_matches_before_applying_the_limit(self):
        original = self.receive("af c0")
        self.state.assignments.append(dict(original, source_guid="9"))
        loot.execute(self.world, BitWriter, "loot-assignments", [str(self.source), "limit=1"], 0)
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {"assignments": [original]})
        self.assertEqual(len(self.state.assignments), 2)
        for args in (["0"], ["bad"], [str(1 << 64)], ["9", "limit=51"]):
            with self.assertRaises(ValueError):
                loot.execute(self.world, BitWriter, "loot-assignments", args, 0)

    def test_rejects_bad_notices_without_mutating_the_history(self):
        for body in (bytes(2), bytes.fromhex("af c0") + self.creature + bytes(1)):
            with self.assertRaises(ValueError):
                self.state.receive(self.world, 0x1C3F, ByteReader, body)
        self.assertFalse(self.state.assignments)
        self.world.emit.assert_not_called()


class LootTests(unittest.TestCase):
    def test_view_preserves_availability_slot_and_currency_separately(self):
        bits = BitWriter()
        bits.bits(0b10, 2)
        bits.bit(0)
        bits.bits(1, 20)
        bits.bits(0, 6)
        bits.bits(0b0110, 4)  # copper present, personal loot, reserved, single source
        bits.bits(0, 2)
        bits.bits(1, 19)
        bits.bit(1)  # loot GUID byte 0
        bits.bits(7, 3)  # need/greed roll in progress
        bits.bits(0b01000, 5)
        bits.bits(0b01, 2)  # source GUID byte 0
        bits.bits(4, 3)
        bits.bits(0b00010, 5)
        payload = (
            bits.flush() + struct.pack("<5IiBI", 3, 2, 159, 4, 0, -2, 5, 18084)
            + struct.pack("<IBIBI", 9, 1, 100, 6, 396) + bytes((0x22, 0x44))
        )
        view = packets.decode_response(ByteReader, payload)
        self.assertEqual((view["source_guid"], view["loot_guid"], view["money_copper"]), (0x23, 0x45, 9))
        item, = view["items"]
        self.assertEqual((item["slot"], item["entry"], item["count"], item["available"]), (5, 159, 2, False))
        self.assertEqual(view["currencies"], [{"slot": 6, "currency_id": 396, "count": 100, "slot_type": 4}])

    def test_open_item_queries_the_realm_and_matches_the_bag_source(self):
        guid = 0x4000000000000002
        state = loot.LootSession()
        player = SimpleNamespace(inventory=lambda: [(255, 24, guid, 68689, 1)],
                                 objs={}, _wait=lambda predicate, _: predicate())
        world = SimpleNamespace(play=player, loot_state=state, inventory_failure=None,
                                send_packet=Mock(), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))

        def receive(op, body):
            if op != packets.OPEN_ITEM:
                payload = struct.pack("<7I", 68689, 0, packets.ITEM_SPARSE_HASH, 12, 68689, 1, 4)
                state.receive_item_flags(ByteReader(payload))
            else:
                self.assertEqual(body, bytes((255, 24)))
                self.assertEqual(state.requested, guid)
                state._opened(world, {"source_guid": guid, "loot_guid": 6,
                                      "permitted": True, "items": [], "money_copper": 0,
                                      "loot_type": 1, "personal": True, "area": False, "currencies": []})

        world.send_packet.side_effect = receive
        run_verb(world, None, "open-item 255 24", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["windows"][0]["loot_guid"]), ("opened", "6"))
        run_verb(world, None, "open-item 255 24", strict=True)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "already_open")
        self.assertEqual(world.send_packet.call_count, 2)

    def test_item_flags_from_the_realm_override_static_loot_flags(self):
        state = loot.LootSession()
        state.item_flags[117] = 0
        player = SimpleNamespace(inventory=lambda: [(255, 24, 42, 117, 1)], objs={})
        world = SimpleNamespace(play=player, loot_state=state, send_packet=Mock(),
                                client_catalog=SimpleNamespace(lookup=Mock(return_value={"opens_loot": True})))
        with self.assertRaisesRegex(ValueError, "does not open a loot window"):
            run_verb(world, None, "open-item 255 24", strict=True)
        world.send_packet.assert_not_called()

    def test_open_rechecks_slot_after_closing_another_loot_window(self):
        state = loot.LootSession()
        state.item_flags[68689] = 4
        state.windows[56] = {"source_guid": 57}
        current = (255, 24, 42, 68689, 1)
        player = SimpleNamespace(inventory=lambda: [current], objs={}, _wait=lambda predicate, _: predicate())

        def close(source):
            nonlocal current
            state._released(source, 56)
            current = (255, 24, 43, 117, 3)

        world = SimpleNamespace(play=player, loot_state=state, send_packet=Mock(), loot_release=Mock(side_effect=close))
        with self.assertRaisesRegex(ValueError, "requested slot changed"):
            run_verb(world, None, "open-item 255 24", strict=True)
        world.loot_release.assert_called_once_with(57)
        world.send_packet.assert_not_called()

    def test_unwraps_an_observed_gift_without_closing_another_window(self):
        state = loot.LootSession()
        state.windows[56] = {"source_guid": 57}
        gift = SimpleNamespace(entry=5043, u32=Mock(return_value=8))
        player = SimpleNamespace(inventory=lambda: [(255, 28, 42, gift.entry, 1)],
                                 objs={42: gift}, _wait=lambda predicate, _: predicate())
        world = SimpleNamespace(play=player, loot_state=state, inventory_failure=None, send_packet=Mock(),
                                emit=Mock(), loot_release=Mock())

        def unwrap_request(_op, _body):
            gift.entry = 117
            gift.u32.return_value = 0

        world.send_packet.side_effect = unwrap_request
        run_verb(world, None, "open-item 255 28", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["unwrapped_item_id"], result["windows"]), ("unwrapped", 117, []))
        world.send_packet.assert_called_once_with(packets.OPEN_ITEM, bytes((255, 28)))
        world.loot_release.assert_not_called()
        self.assertIn(56, state.windows)

    def test_item_is_confirmed_after_both_slot_removal_and_bag_update(self):
        window = {"loot_guid": 44, "source_guid": 30, "loot_type": 1, "removed": set()}
        item = {"slot": 2, "entry": 159, "count": 2}
        carried = [(255, 23, 58, 159, 5)]

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            window["removed"].add(2)
            self.assertFalse(predicate())
            carried[0] = (255, 23, 58, 159, 7)
            return predicate()

        tracker = SimpleNamespace(visit_token=object(), observe_loot=Mock())
        world = SimpleNamespace(
            play=SimpleNamespace(inventory=lambda: carried, _wait=wait, objs={30: SimpleNamespace(kind="unit")}),
            inventory_failure=None, send_packet=Mock(), instance_journal=True, instance_progress=tracker,
            client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Refreshing Spring Water"}),
        )
        (result,), error = loot._take(world, BitWriter, [(window, item)])
        self.assertIsNone(error)
        world.send_packet.assert_called_once_with(packets.STORE, bytes.fromhex("00 00 02 40 2d 02"))
        self.assertEqual((result["status"], result["count"]), ("taken", 2))
        tracker.observe_loot.assert_called_once_with(
            world, tracker.visit_token, "items", [dict(result, name="Refreshing Spring Water")],
        )
        world.play.objs[30].kind = "item"
        self.assertEqual(loot._history_sources(world, [window])[1], set())

    def test_bulk_inventory_failure_preserves_later_success_and_the_open_window(self):
        state = loot.LootSession()
        window = {"loot_guid": 44, "source_guid": 30, "loot_type": 1, "removed": set(), "money_copper": 0,
                  "items": [{"entry": 117, "count": 1, "slot": 1, "available": True},
                            {"entry": 159, "count": 1, "slot": 2, "available": True}]}
        state.windows[44] = window
        carried = [(255, 23, 58, 159, 5)]

        def wait(predicate, _timeout):
            if predicate():  # loot window is already open
                return True
            world.inventory_failure = (50, (0, 0))
            self.assertFalse(predicate())
            window["removed"].add(2)
            carried[0] = (255, 23, 58, 159, 6)
            return predicate()

        world = SimpleNamespace(
            play=SimpleNamespace(inventory=lambda: carried, _wait=wait), loot_state=state,
            inventory_failure=None, send_packet=Mock(), loot_release=Mock(), emit=Mock(),
        )
        run_verb(world, None, "loot-all", strict=True)
        event = next(call for call in world.emit.call_args_list if call.args == ("loot_all_result",))
        result = json.loads(event.kwargs["data"])
        self.assertEqual((result["status"], result["close_status"]), ("partial", "open"))
        self.assertEqual([row["status"] for row in result["items"]], ["unconfirmed", "taken"])
        self.assertEqual(result["inventory_errors"], [{"inventory_error": 50, "inventory_reason": "inventory_full"}])
        self.assertNotIn("inventory_error", result["items"][0])
        world.loot_release.assert_not_called()

    def test_currency_take_requires_that_slot_to_disappear_and_a_fresh_wallet_credit(self):
        from wowcli.gameplay.currencies import Currency, CurrencyWallet, UPDATE

        state = loot.LootSession()
        wallet = CurrencyWallet()
        wallet.currencies[395] = Currency(balance=3999)
        row = {"slot": 7, "currency_id": 395, "count": 13, "slot_type": 4}
        window = {"loot_guid": 44, "source_guid": 30, "items": [], "currencies": [row], "removed": set()}
        state.windows[44] = window
        world = SimpleNamespace(loot_state=state, currency_wallet=wallet, inventory_failure=None, send_packet=Mock(),
                                emit=Mock(), client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Justice Points"}))

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            wallet.receive(world, UPDATE, ByteReader(struct.pack("<III", 395, 0, 4000) + b"\x00"))
            self.assertFalse(predicate())
            window["removed"].add(7)
            self.assertTrue(predicate())

        world.play = SimpleNamespace(_wait=wait)
        run_verb(world, None, "loot-take 44 7", strict=True)
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(world.emit.call_args.args, ("loot_take",))
        self.assertEqual((data["status"], data["currency_id"], data["name"]), ("taken", 395, "Justice Points"))
        self.assertEqual((data["count"], data["received_count"], data["slot_removed"]), (13, 1, True))
        world.send_packet.assert_called_once_with(packets.STORE, packets.take_packet(BitWriter, [(44, 7)]))

    def test_currency_without_a_wallet_update_is_consumed_without_confirmed_credit(self):
        from wowcli.gameplay.currencies import Currency, CurrencyWallet

        wallet = CurrencyWallet()
        wallet.currencies[395] = Currency(balance=4000)
        state = loot.LootSession()
        currency = {"slot": 7, "currency_id": 395, "count": 13, "slot_type": 4}
        window = {"loot_guid": 44, "source_guid": 30, "items": [], "currencies": [currency], "removed": set()}
        state.windows[44] = window
        world = SimpleNamespace(loot_state=state, currency_wallet=wallet, inventory_failure=None,
                                send_packet=Mock(), emit=Mock(), client_catalog=SimpleNamespace(lookup=lambda *_: None))

        def wait(predicate, _timeout):
            window["removed"].add(7)
            self.assertFalse(predicate())

        world.play = SimpleNamespace(_wait=wait)
        run_verb(world, None, "loot-take 44 7", strict=True)
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((data["status"], data["slot_removed"]), ("consumed", True))
        self.assertIsNone(data["received_count"])
        self.assertEqual((data["balance_before"], data["balance_after"]), (4000, 4000))

    def test_money_waits_for_the_actual_shared_award_instead_of_the_shown_total(self):
        state = loot.LootSession()
        state.windows[44] = {"money_copper": 9, "source_guid": 30, "loot_type": 1}
        balance = 30
        me = SimpleNamespace(u64=lambda _: balance)

        def wait(predicate, _timeout):
            nonlocal balance
            self.assertFalse(predicate())
            state.windows[44]["money_copper"] = 0
            state.payouts.append({"received_copper": 4, "shared": True})
            self.assertFalse(predicate())
            balance += 4
            return predicate()

        tracker = SimpleNamespace(visit_token=object(), observe_loot=Mock())
        world = SimpleNamespace(
            loot_state=state, send_packet=Mock(), instance_journal=True, instance_progress=tracker,
            play=SimpleNamespace(me=lambda: me, _wait=wait, objs={30: SimpleNamespace(kind="unit")}),
        )
        result = loot._money(world, 1)
        world.send_packet.assert_called_once_with(packets.MONEY)
        self.assertEqual((result["status"], result["offered_copper"], result["received_copper"]), ("taken", 9, 4))
        tracker.observe_loot.assert_called_once_with(
            world, tracker.visit_token, "money", [dict(result, source_guids=["30"])],
        )

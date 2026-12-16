import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import SPLINEFLAG_FLYING, BitWriter, ByteReader, CMSG_MOVE_SPLINE_DONE, PlayState, packed_guid
from wowcli.gameplay import offer_query, services


class NpcServiceTests(unittest.TestCase):
    def test_trainer_cost_requirements_and_state(self):
        bits = BitWriter()
        bits.bits(0, 2)
        bits.bits(1, 19)
        bits.bits(4, 11)
        bits.bits(0, 6)
        payload = struct.pack("<B7IB", 10, 123, 7, 8, 0, 0, 33, 75, 1)
        result = services.decode_trainer(ByteReader(bits.flush() + payload + b"Test" + struct.pack("<II", 99, 2)))
        self.assertEqual((result["entry"], result["title"], result["trainer_type"]), (99, "Test", 2))
        self.assertEqual(result["spells"][0], {
            "spell_id": 7, "cost_copper": 123, "required_level": 10, "required_spells": [8],
            "required_skill": 33, "required_rank": 75, "state": 1,
        })

    def test_trainer_filters_keep_eligibility_separate_from_price(self):
        rows = [{"state": flag, "cost_copper": cost, "spell_id": i}
                for i, (flag, cost) in enumerate([(0, 0), (1, 10), (1, 25), (2, 5), (1, 5)], 1)]
        menu = {"spells": rows, "entry": 514, "guid": "44"}
        names = {1: "Known", 2: "First Aid", 4: "Artisan First Aid", 5: "Mining"}
        label = Mock(side_effect=lambda r: names.get(r["spell_id"]))

        def search(query, money=10):
            return offer_query.trainer_list(menu, offer_query.trainer_options(query.split()), money, label)

        result = search("state=available affordable=1 limit=1")
        self.assertEqual([result[k] for k in ("total", "matched", "next_page", "balance_copper")], [5, 2, 2, 10])
        self.assertEqual(result["spells"][0], dict(rows[1], name="First Aid", availability="available", affordable=True))
        label.assert_called_once()
        self.assertEqual(search("state=available affordable=1 limit=1 page=2")["spells"][0]["spell_id"], 5)
        self.assertEqual(search("state=available affordable=0")["spells"][0]["spell_id"], 3)
        self.assertEqual(search("state=unavailable name=FIRST Aid")["spells"][0]["spell_id"], 4)
        self.assertEqual(search("state=known spell=2")["matched"], 0)
        self.assertEqual(search("name=aid")["unnamed"], 1)
        self.assertEqual(search("affordable=0", None)["matched"], 0)
        self.assertIsNone(search("spell=4", None)["spells"][0]["affordable"])
        self.assertNotIn("name", rows[1])
        self.assertEqual(len(menu["spells"]), 5)

    def test_trainer_validation_precedes_movement(self):
        service = services.NpcServices()
        world = Mock()
        for query in ("", "0", "4294967296", "514 spell=0", "514 state=red", "514 affordable=2",
                      "514 affordable=0 affordable=1", "514 item=1", "514 limit=-1"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                service.execute(world, packed_guid, 1, "trainer-list", query.split())
        world.play.goto_object.assert_not_called()
        world.send_packet.assert_not_called()

    def test_trainer_purchase_confirms_offers_that_grant_a_different_spell(self):
        state = services.NpcServices()
        offer = {"spell_id": 7, "cost_copper": 10, "state": services.TRAINER_AVAILABLE}
        npc = SimpleNamespace(guid=44)
        world = SimpleNamespace(play=SimpleNamespace(known_spells={1}), send_packet=Mock())
        encode = Mock(return_value=b"guid")

        def refresh(*args):
            world.play.known_spells.add(8)
            return {"spells": [dict(offer, state=services.TRAINER_KNOWN)]}

        state.open_trainer = Mock(side_effect=refresh)
        result = state.learn(world, encode, npc, {"entry": 99, "spells": [offer]}, 7)
        world.send_packet.assert_called_once_with(services.TRAINER_BUY, struct.pack("<II", 7, 99) + b"guid")
        self.assertEqual((result["status"], result["observed_new_spells"]), ("learned", [8]))

    def test_trainer_failure_takes_priority_over_an_unconfirmed_purchase(self):
        state = services.NpcServices()
        offer = {"spell_id": 7, "cost_copper": 10, "state": services.TRAINER_AVAILABLE}
        npc = SimpleNamespace(guid=44)
        world = SimpleNamespace(play=SimpleNamespace(known_spells=set()), send_packet=Mock())

        def refresh(*args):
            state.receive(services.TRAINER_BUY_FAILED, ByteReader(struct.pack("<BBII", 0x40, 45, 1, 7)))
            return {"spells": [offer]}

        state.open_trainer = Mock(side_effect=refresh)
        result = state.learn(world, Mock(return_value=b"guid"), npc, {"entry": 99, "spells": [offer]}, 7)
        self.assertEqual((result["status"], result["reason"]), ("rejected", 1))
        world.send_packet.assert_called_once()

    def test_bind_home_requires_fresh_location_and_confirmation_for_this_innkeeper(self):
        state = services.NpcServices()
        location_payload = struct.pack("<3fII", 11.0, -23.0, 10.0, 5148, 0)
        state.receive(services.BIND_POINT_UPDATE, ByteReader(location_payload))
        previous = state.replies[services.BIND_POINT_UPDATE]

        def reply(*args):
            # The packed GUID has only byte zero, which is written last.
            state.receive(services.PLAYER_BOUND, ByteReader(bytes([0x20, 45]) + struct.pack("<I", 5148)))
            self.assertIs(state.replies[services.BIND_POINT_UPDATE], previous)
            state.receive(services.BIND_POINT_UPDATE, ByteReader(location_payload))

        world = SimpleNamespace(send_packet=Mock(side_effect=reply),
                                play=SimpleNamespace(_wait=lambda predicate, timeout: predicate()),
                                client_catalog=SimpleNamespace(lookup=Mock(return_value={"name": "Trade District"})))
        encode = Mock(return_value=b"guid")
        result = state.bind_home(world, encode, SimpleNamespace(guid=44, entry=6740))
        encode.assert_called_once_with(44, (0, 5, 4, 7, 6, 2, 1, 3), (0, 4, 2, 3, 7, 1, 5, 6))
        world.send_packet.assert_called_once_with(services.BINDER_ACTIVATE, b"guid")
        self.assertEqual(result, {"status": "bound", "npc_entry": 6740, "npc_guid": "44",
                                  "home": {"status": "known", "area_name": "Trade District",
                                           "area_id": 5148, "map_id": 0, "position": [11.0, -23.0, 10.0]}})
        world.send_packet.side_effect = None
        self.assertEqual(state.bind_home(world, encode, SimpleNamespace(guid=44, entry=6740))["status"],
                         "unconfirmed")
        self.assertEqual(state.home_location(world), result["home"])

    def test_vendor_slots_and_extended_cost_are_read_from_the_packet(self):
        bits = BitWriter()
        bits.bits(0, 5)
        bits.bits(1, 18)
        bits.bits(0b001, 3)
        bits.bits(0, 3)
        payload = struct.pack("<BiIIi6I", 0, -1, 45, 1, -1, 77, 3, 500, 12, 0, 14)
        result = services.decode_vendor(ByteReader(bits.flush() + payload))
        offer = result["offers"][0]
        self.assertEqual((offer["entry"], offer["slot"], offer["price_copper"]), (500, 14, 45))
        self.assertEqual((offer["stock"], offer["extended_cost"], offer["bundle_count"]), (-1, 12, 3))

    def test_selector_reaches_each_service_without_becoming_part_of_the_destination(self):
        world, npc = Mock(), SimpleNamespace(guid=88, entry=514)
        world.play.goto_object.return_value = npc
        service = services.NpcServices()
        service.open_trainer = Mock(return_value={"spells": []})
        service.learn = Mock(return_value={})
        service.bind_home = Mock(return_value={})
        service.open_taxi = Mock(return_value={"known_nodes": []})
        service.taxi_route = Mock(return_value={})
        service.take_taxi = Mock(return_value={})
        with patch.object(services, "emit_data") as emit:
            for line in ("trainer-list 514 state=known", "trainer-learn 514 22", "bind-home 514",
                         "taxi-list 514", "taxi-route 514 Gold Shire", "taxi-take 514 Gold Shire"):
                with self.subTest(line=line):
                    verb, *args = line.split()
                    service.execute(world, packed_guid, 1, verb, args + ["guid=0x58"])
                    self.assertEqual(world.play.goto_object.call_args.kwargs["target_guid"], 88)
                    self.assertEqual(emit.call_args.args[2]["requested_guid"], "88")
            service.taxi_route.assert_called_with(world, {"known_nodes": []}, "Gold Shire", allow_direct=True)
            self.assertEqual(service.learn.call_args.args[-1], 22)

    def test_duplicate_and_invalid_selectors_do_not_walk_or_interact(self):
        world = Mock()
        service = services.NpcServices()
        for args in (["guid=1", "guid=1"], ["guid=0"], ["guid=-3"], ["guid=" + str(1 << 64)]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                service.execute(world, packed_guid, 1, "bind-home", ["295", *args])
        world.play.goto_object.assert_not_called()
        world.send_packet.assert_not_called()

    def test_flight_map_ignores_an_unrelated_reply(self):
        service = services.NpcServices()
        world = Mock()

        def wait(ready, seconds):
            service.replies[services.TAXI_LIST] = {"guid": "8"}
            self.assertFalse(ready())
            service.replies[services.TAXI_LIST] = {"guid": "9"}
            return ready()

        world.play._wait.side_effect = wait
        result = service.open_taxi(world, packed_guid, SimpleNamespace(guid=9))
        self.assertEqual(result["guid"], "9")
        world.send_packet.assert_called_once()

    def test_flight_master_status_observes_a_visible_npc_without_learning(self):
        state = services.NpcServices()
        npc = SimpleNamespace(guid=0x0807060504030201, u32=lambda _: services.FLIGHT_MASTER_FLAG)
        play = SimpleNamespace(nearest=Mock(return_value=npc), _wait=lambda predicate, _: predicate())
        world = SimpleNamespace(play=play, send_packet=Mock())

        def reply(code, low=0):
            data = bytes([0xFC | code, 0xC0, low, 7, 2, 3, 4, 6, 9, 5])
            state.receive(0x169E, ByteReader(data))

        def query():
            return state.taxi_status(world, packed_guid, 123, 352)

        reply(1)
        self.assertEqual(query()["status"], "unconfirmed")
        world.send_packet.assert_called_once_with(0x02E1, bytes.fromhex("ff 09 03 07 02 04 00 06 05"))
        world.send_packet.side_effect = lambda *_: reply(3, 8)
        self.assertIsNone(query()["known"])
        world.send_packet.side_effect = lambda *_: reply(3)
        self.assertEqual(query()["learn_command"], "taxi-learn 352")
        result = state.taxi_status(world, packed_guid, 123, 352, npc.guid)
        matches = play.nearest.call_args.kwargs["pred"]
        self.assertTrue(matches(npc))
        self.assertFalse(matches(SimpleNamespace(guid=8)))
        self.assertEqual(result["learn_command"], f"taxi-learn 352 guid={npc.guid}")
        world.send_packet.side_effect = lambda *_: reply(1)
        self.assertTrue(query()["known"])
        play.nearest.return_value = None
        self.assertEqual(query()["status"], "not_visible")
        self.assertEqual(world.send_packet.call_count, 5)
        with self.assertRaises(ValueError):
            services.decode_taxi_status(ByteReader(bytes(2)))

    def test_taxi_learn_uses_the_matching_status_and_never_opens_the_flight_map(self):
        state = services.NpcServices()
        npc = SimpleNamespace(guid=0x0807060504030201, u32=lambda _: services.FLIGHT_MASTER_FLAG)
        play = SimpleNamespace(nearest=Mock(return_value=npc), goto_object=Mock(return_value=npc),
                               _wait=lambda condition, _: condition())
        world = SimpleNamespace(play=play, send_packet=Mock())

        def learn():
            return state.learn_taxi(world, packed_guid, 123, 352)

        def reply(op, payload):
            if op == services.TAXI_STATUS_REQUEST:
                code, low = 3, 0
            else:
                self.assertEqual((op, payload), (0x0741, bytes.fromhex("ff 03 06 05 00 04 07 09 02")))
                state.receive(services.NEW_TAXI_PATH, ByteReader(b""))
                code, low = 1, response
            state.receive(services.TAXI_STATUS, ByteReader(bytes([0xFC | code, 0xC0, low, 7, 2, 3, 4, 6, 9, 5])))

        world.send_packet.side_effect = reply
        response = 8
        self.assertEqual(learn()["status"], "unconfirmed")
        response = 0
        self.assertEqual(learn(), {"status": "learned", "entry": 352, "guid": str(npc.guid),
                                   "request_sent": True, "new_path": True, "known": True})
        self.assertTrue(play.goto_object.call_args.kwargs["pred"](npc))
        self.assertFalse(play.goto_object.call_args.kwargs["pred"](SimpleNamespace(guid=8)))
        self.assertEqual(world.send_packet.call_count, 4)

    def test_taxi_learn_only_moves_for_a_confirmed_unknown_node(self):
        state = services.NpcServices()
        world = Mock()
        for before, expected in (({"known": True}, "already_known"),
                                 ({"known": None, "status": "not_visible"}, "not_visible"),
                                 ({"known": None, "status": "unconfirmed"}, "unconfirmed")):
            state.taxi_status = Mock(return_value=before)
            result = state.learn_taxi(world, packed_guid, 123, 352)
            self.assertEqual(result["status"], expected)
            self.assertFalse(result["request_sent"])
        world.play.goto_object.assert_not_called()
        world.send_packet.assert_not_called()
        for invalid in ([], ["0"], ["-1"], ["523", "extra"]):
            with self.assertRaises(ValueError):
                state.execute(world, packed_guid, 123, "taxi-learn", invalid)

    def test_taxi_node_mask_keeps_one_based_node_ids(self):
        bits = BitWriter()
        bits.bit(1)
        bits.bits(0, 8)
        bits.bits(2, 24)
        payload = struct.pack("<IBB", 5, 0x10, 0x80)
        result = services.decode_taxi(ByteReader(bits.flush() + payload))
        self.assertEqual((result["source"], result["known_nodes"]), (5, [5, 16]))


    def test_taxicode_eight_is_a_confirmed_acceptance(self):
        state = services.NpcServices()

        def reply(*args):
            state.receive(services.TAXI_REPLY, ByteReader(bytes([0x80])))

        taxi = Mock(side_effect=reply)
        world = SimpleNamespace(taxi=taxi, play=SimpleNamespace(_wait=lambda predicate, timeout: predicate()),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None, taxi_path_end=lambda *_: None))
        npc = SimpleNamespace(guid=44)
        result = state.take_taxi(world, npc, {"source": 582, "destination": 2, "path": [582, 2]})
        taxi.assert_called_once_with(582, 2, 44)
        self.assertEqual((result["status"], result["result"]), ("accepted", 8))


class TaxiWaitTests(unittest.TestCase):
    def setUp(self):
        self.state = services.NpcServices()
        self.play = SimpleNamespace(on_taxi=Mock(return_value=True), taxi_grounded=Mock(return_value=False),
                                    taxi_position=Mock(return_value={"taxi": {"status": "in_flight"}}),
                                    _wait=Mock(side_effect=lambda predicate, timeout: predicate()))
        self.world = SimpleNamespace(play=self.play, map_id=0, pos=(0, 0, 0), emit=Mock(),
                                     taxi=Mock(), taxi_express=Mock(), client_catalog=Mock())
        self.world.client_catalog.lookup.return_value = {"map": 0, "position": (45, 0, 0), "name": "Goldshire"}
        self.world.client_catalog.taxi_path_end.return_value = {"map": 0, "position": (100, 0, 0)}
        self.state.take_taxi(self.world, SimpleNamespace(guid=44), {"path": [2, 3, 4]})
        self.world.client_catalog.taxi_path_end.assert_called_once_with(3, 4)
        self.state.receive(services.TAXI_REPLY, ByteReader(bytes([0x80])))

    def test_wait_can_time_out_between_splines_and_then_confirm_the_landing(self):
        self.state.finish_taxi_spline(0, (50, 0, 0))
        self.assertTrue(self.state.awaiting_taxi_spline())
        self.play._wait.reset_mock()
        waiting = self.state.wait_taxi(self.world, ["timeout=0.2"])
        self.assertEqual((waiting["status"], waiting["destination"], waiting["taxi"]["status"]),
                         ("timed_out", 4, "in_flight"))
        self.play._wait.assert_called_once_with(self.play.taxi_grounded, 0.2)

        self.state.finish_taxi_spline(0, (99, 0, 0))
        self.play.taxi_grounded.return_value = True
        self.play.on_taxi.return_value = False
        self.world.pos = (50, 25, 0)
        result = self.state.wait_taxi(self.world, [])
        self.assertEqual(result["status"], "landed")
        self.assertTrue(result["destination_confirmed"])
        self.assertEqual(result["landing_position"], (99, 0, 0))
        self.assertEqual(result["distance_to_destination"], 1)
        self.assertEqual(result["destination_position_source"], "taxi_path")
        self.assertEqual(self.state.wait_taxi(self.world, [])["status"], "not_in_flight")

    def test_wait_distinguishes_missing_spline_from_landing_elsewhere(self):
        self.play.taxi_grounded.return_value = True
        self.play.on_taxi.return_value = False
        self.assertEqual(self.state.wait_taxi(self.world, [])["status"], "landing_unconfirmed")
        self.state.take_taxi(self.world, SimpleNamespace(guid=44), {"path": [2, 4]})
        self.state.finish_taxi_spline(1, (100, 0, 0))
        result = self.state.wait_taxi(self.world, [])
        self.assertEqual(result["status"], "landed_elsewhere")
        self.assertFalse(result["destination_confirmed"])
        self.assertEqual((result["landing_map_id"], result["destination_map_id"]), (1, 0))


class TaxiMovementTests(unittest.TestCase):
    def test_finished_client_spline_sends_ack_to_server(self):
        w = SimpleNamespace(map_id=0, char_guid=55, orientation=0.5, send_packet=Mock(), emit=Mock(),
                            _move_ts=lambda: 1000, npc_services=services.NpcServices())
        player = PlayState(w)
        player.taxi_spline = (0, 0, 42, (10.0, 20.0, 30.0))
        player.tick()
        self.assertEqual(w.pos, (10.0, 20.0, 30.0))
        self.assertIsNone(player.taxi_spline)
        self.assertFalse(w.npc_services.awaiting_taxi_spline())
        opcode, body = w.send_packet.call_args.args
        self.assertEqual(opcode, CMSG_MOVE_SPLINE_DONE)
        self.assertEqual(struct.unpack_from("<I3f", body), (42, 30.0, 20.0, 10.0))


    def test_express_waits_for_next_spline_when_unit_flight_flag_is_between_legs(self):
        service = services.NpcServices()
        service.taxi_legs_remaining = 2
        service.taxi_arrival = {"map": 0, "position": [100.0, 0.0, 0.0]}
        world = SimpleNamespace(map_id=0, char_guid=55, orientation=0.5,
                                send_packet=Mock(), emit=Mock(), _move_ts=lambda: 1000,
                                npc_services=service)
        player = PlayState(world)
        player.taxi_spline = (0, 0, 42, (50.0, 0.0, 0.0))
        player.tick()
        self.assertTrue(player.on_taxi())
        self.assertEqual(player.taxi_position()["taxi"]["status"], "awaiting_spline")

        player._own_spline({"flags": SPLINEFLAG_FLYING, "transport": None, "duration": 1000,
                            "id": 43, "pts": [world.pos, (100.0, 0.0, 0.0)]})
        self.assertEqual(player.taxi_spline[2], 43)
        self.assertEqual(player.taxi_position()["taxi"]["spline_id"], 43)
        _, map_id, spline, position = player.taxi_spline
        player.taxi_spline = (0, map_id, spline, position)
        player.tick()
        self.assertFalse(player.on_taxi())
        self.assertEqual(player.taxi_position(), {})
        self.assertEqual(world.pos, (100.0, 0.0, 0.0))
        self.assertEqual([struct.unpack_from("<I", call.args[1])[0]
                          for call in world.send_packet.call_args_list], [42, 43])

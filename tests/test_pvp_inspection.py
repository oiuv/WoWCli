import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import pvp_inspection as pvp
from wowcli.packet import ByteReader, packed_guid


def honor(guid):
    return ByteReader(struct.pack("<IHHB", 70000, 9, 5, 0) + packed_guid(
        guid, (2, 1, 6, 4, 5, 3, 7, 0), (1, 3, 6, 7, 2, 4, 5, 0)))


def rated(guid, slots, trailer=b""):
    target = packed_guid(guid, (4, 2, 3, 6, 0, 5, 7, 1), (1, 7, 3, 2, 0, 5, 6, 4))
    rows = b"".join(struct.pack("<7IB", 7, 1234, 12, 0, 0, 0, 0, slot) for slot in slots)
    return ByteReader(target[:1] + bytes([len(slots) << 5]) + rows + target[1:] + trailer)


class PvpInspectionTests(unittest.TestCase):
    def setUp(self):
        self.query = pvp.PvpInspection()
        self.guid = 0x0702030405060708
        self.world = SimpleNamespace(
            char_guid=44, char_name="Ada", send_packet=Mock(),
            play=SimpleNamespace(objs={self.guid: SimpleNamespace(kind="player")}, _wait=Mock()),
            resolve_target=lambda name: self.guid if name == "Rin" else int(name),
            social=SimpleNamespace(names={self.guid: "Rin"}))

    def test_out_of_order_sparse_seasons_and_honor_for_the_selected_player(self):
        def respond(done, timeout):
            self.query.receive(pvp.RATED, rated(self.guid, [3, 0]))
            self.query.receive(pvp.HONOR, honor(44))
            self.assertFalse(done())
            self.query.receive(pvp.HONOR, honor(self.guid))
            return done()

        self.world.play._wait.side_effect = respond
        data = self.query.query(self.world, 4, ["Rin"])
        self.assertEqual((data["status"], data["guid"], data["name"]), ("received", str(self.guid), "Rin"))
        self.assertEqual(data["honorable_kills"], {"today": 5, "yesterday": 9, "lifetime": 70000})
        self.assertEqual(set(data["brackets"]), {"arena_2v2", "rated_battleground"})
        self.assertEqual(data["brackets"]["arena_2v2"], {"rating": 1234, "season": {"games": 12, "wins": 7}})
        sent = [call.args for call in self.world.send_packet.call_args_list]
        self.assertEqual(sent, [(pvp.REQUEST_HONOR, bytes.fromhex("ff 09 02 06 05 07 03 06 04")),
                                (pvp.REQUEST_RATED, bytes.fromhex("04 00 00 00 ff 06 04 06 02 05 09 07 03"))])

    def test_empty_record_is_distinct_from_missing_or_late_reply(self):
        self.world.play._wait.side_effect = lambda done, t: self.query.receive(pvp.RATED, rated(44, []))
        data = self.query.query(self.world, 1, [])
        self.assertEqual((data["status"], data["honorable_kills"], data["brackets"]), ("partial", None, {}))
        self.query.receive(pvp.HONOR, honor(44))
        self.world.play._wait.side_effect = None
        data = self.query.query(self.world, 1, ["self"])
        self.assertEqual((data["status"], data["honorable_kills"], data["brackets"]), ("unconfirmed", None, None))

    def test_party_lookup_and_visibility_are_checked_before_requesting_stats(self):
        world = self.world
        world.social.names.clear()
        world.social.resolve_names = Mock(side_effect=lambda w, ids: w.social.names.update({ids[0]: "Rin"}))
        self.assertEqual(self.query.query(world, 1, ["Rin"])["name"], "Rin")
        world.social.resolve_names.assert_called_once_with(world, [self.guid])
        world.send_packet.reset_mock()
        world.social.names.clear()
        world.social.resolve_names.side_effect = lambda w, ids: w.play.objs.clear()
        with self.assertRaisesRegex(ValueError, "no longer visible"):
            self.query.query(world, 1, ["Rin"])
        world.send_packet.assert_not_called()

    def test_missing_or_non_player_never_requests_a_report(self):
        self.world.play.objs[12] = SimpleNamespace(kind="unit")
        for args in (["12"], ["13"], ["Ada", "Rin"], ["name=Ada"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.query.query(self.world, 1, args)
        self.world.send_packet.assert_not_called()

    def test_invalid_counts_slots_and_trailers_cannot_complete_an_inspection(self):
        self.query.pending = 44
        for body in (rated(44, [0] * 5), rated(44, [4]), rated(44, [0, 0]), rated(44, [], b"x")):
            with self.assertRaises(ValueError):
                self.query.receive(pvp.RATED, body)
        self.assertFalse(self.query.replies)

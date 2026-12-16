import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import lfg_eligibility as lfg


def player_reply(entry=0x06000102):
    bits = BitWriter()
    bits.bits(1, 20)
    bits.bit(1)
    bits.bits(1, 17)
    bits.bit(1)
    bits.bit(1)
    for size, count in ((21, 0), (19, 1), (20, 1), (21, 0), (20, 1), (21, 0), (21, 1)):
        bits.bits(count, size)
    bits.bits(0x44, 8)  # Character GUID 0x1234.
    fields = [
        800, 0, 124, 2, 1003, 4, 0,    # XP and one shortage reward.
        0, 0, 150, 2, 1005, 125,       # Copper and one ordinary reward item.
        0, 0, 1, 1, 0, entry,         # Displayed Finder entry.
        396, 200, 0, 0, 0, 1, 1, 14, 1,
        0x01000001, 2, 100, 70,        # Wailing Caverns lock.
    ]
    return bits.flush() + b"\x35\x13" + struct.pack("<" + "I" * len(fields), *fields)


def party_reply():
    bits = BitWriter()
    bits.bits(1, 22)
    bits.bit(1)
    bits.bits(0x21, 8)  # Character GUID 0x1234.
    bits.bits(1, 20)
    return bits.flush() + struct.pack("<IIII", 70, 0x01000001, 100, 4) + b"\x35\x13"


class LfgEligibilityTests(unittest.TestCase):
    def test_player_rewards_and_lock(self):
        guid, options, locks = lfg.decode_player_info(ByteReader(player_reply()))
        self.assertEqual(guid, str(0x1234))
        option, = options
        self.assertEqual((option["id"], option["type_id"], option["experience"], option["encounter_mask"]),
                         (258, 6, 800, 14))
        self.assertEqual(option["items"], [{"id": 1005, "count": 2, "display_id": 125}])
        self.assertEqual(option["currencies"], [{"id": 396, "amount": 2}])
        self.assertEqual(option["shortages"], [
            {"tier": 0, "role_mask": 4, "items": [{"id": 124, "count": 2, "display_id": 1003}]}
        ])
        self.assertEqual(locks, [{"id": 1, "type_id": 1, "code": 2, "reason": "level_too_low",
                                  "required_item_level": 100, "current_item_level": 70}])
        with self.assertRaises(ValueError):
            lfg.decode_player_info(ByteReader(player_reply() + b"\0"))

    def test_party_filters_and_uses_distinct_request(self):
        client = lfg.LfgEligibility()
        world = SimpleNamespace(lfg_eligibility=client, send_packet=Mock(), emit=Mock(),
                                party=SimpleNamespace(group=None),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Wailing Caverns"}))
        run_verb(world, None, "lfg-party-locks 1", strict=True)
        world.send_packet.assert_not_called()
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "not_in_group")

        def wait(condition, timeout):
            self.assertFalse(condition())
            client.receive(lfg.PARTY_INFO, ByteReader(party_reply()))
            return condition()

        world.play = SimpleNamespace(_wait=wait)
        world.party.group = {"members": [{"guid": str(0x1234), "name": "Starwillow"}]}
        run_verb(world, None, "lfg-party-locks wAiling caVerns", strict=True)
        world.send_packet.assert_called_once_with(lfg.REQUEST, b"\x00\x00")
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(result["status"], "confirmed")
        member, = result["members"]
        self.assertEqual(member["name"], "Starwillow")
        lock, = member["locks"]
        self.assertEqual((lock["reason"], lock["required_item_level"], lock["current_item_level"]),
                         ("item_level_too_low", 100, 70))

    def test_join_preview_keeps_missing_replies_distinct_from_empty_locks(self):
        client = lfg.LfgEligibility()
        group = {"guid": "500", "lfg": False, "leader_guid": "67", "members": [
            {"guid": "67", "name": "Moonbranch"}, {"guid": "4660", "name": "Starwillow"}]}
        world = SimpleNamespace(char_guid=67, char_name="Moonbranch", send_packet=Mock(),
                                party=SimpleNamespace(group=group),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Wailing Caverns"}))

        def wait(condition, _):
            client.player_info = ("67", [], [])
            self.assertFalse(condition())
            client.receive(lfg.PARTY_INFO, ByteReader(party_reply()))
            self.assertTrue(condition())

        world.play = SimpleNamespace(_wait=wait)
        result = client.preview_join(world, 1)
        self.assertEqual([call.args for call in world.send_packet.call_args_list],
                         [(lfg.REQUEST, b"\x00\x80"), (lfg.REQUEST, b"\x00\x00")])
        self.assertEqual(result["status"], "blocked")
        self.assertFalse(result["listed_for_rewards"])
        own, party_member = result["members"]
        self.assertEqual(own["locks"], [])
        self.assertEqual(party_member["locks"][0]["reason"], "item_level_too_low")

        def missing_party(condition, _):
            client.player_info = ("67", [], [])
            self.assertFalse(condition())

        world.play._wait = missing_party
        result = client.preview_join(world, 1)
        self.assertEqual(result["status"], "unconfirmed")
        self.assertIsNone(result["members"][1]["locks"])

        def leave_party(condition, _):
            world.party.group = None
            self.assertTrue(condition())

        world.play._wait = leave_party
        result = client.preview_join(world, 1)
        self.assertEqual(result["status"], "roster_changed")
        self.assertIsNone(result["members"])

    def test_player_requires_matching_character_reply(self):
        client = lfg.LfgEligibility()
        world = SimpleNamespace(lfg_eligibility=client, char_guid=100,
                                send_packet=Mock(), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))

        def wait(condition, timeout):
            self.assertFalse(condition())
            client.receive(lfg.PLAYER_INFO, ByteReader(player_reply()))
            return condition()

        world.play = SimpleNamespace(_wait=wait)
        run_verb(world, None, "lfg-list", strict=True)
        world.send_packet.assert_called_once_with(lfg.REQUEST, b"\x00\x80")
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), {"status": "unconfirmed", "entries": None})

        world.char_guid = 0x1234
        run_verb(world, None, "lfg-locks 1", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(result["status"], "confirmed")
        lock, = result["entries"]
        self.assertEqual((lock["id"], lock["name"]), (1, None))

    def test_raid_finder_keeps_map_loot_locks_separate_from_wing_rewards(self):
        client = lfg.LfgEligibility()
        catalog = SimpleNamespace(
            lookup=Mock(side_effect=[
                {"name": "Guardians of Mogu'shan", "map_id": 1008, "difficulty_id": 7},
                {"name": "Mogu'shan Vaults"},
            ]),
            dungeon_encounter_names=Mock(return_value={
                1: (1395, "The Stone Guard"),
                2: (1407, "Will of the Emperor"),
            }),
        )
        world = SimpleNamespace(
            lfg_eligibility=client, char_guid=0x1234, send_packet=Mock(), emit=Mock(),
            client_catalog=catalog,
        )

        def wait(condition, timeout):
            client.receive(lfg.PLAYER_INFO, ByteReader(player_reply(0x0200020F)))
            return condition()

        world.play = SimpleNamespace(_wait=wait)
        run_verb(world, None, "lfr-progress 527", strict=True)
        self.assertEqual(world.emit.call_args.args, ("lfr_progress",))
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(result["status"], "confirmed")
        row, = result["entries"]
        self.assertEqual((row["id"], row["map_id"], row["difficulty_id"]), (527, 1008, 7))
        self.assertEqual(row["personal_loot"], {
            "scope": "map", "encounter_mask": 14,
            "locked_encounters": [
                {"index": 1, "encounter_id": 1395, "name": "The Stone Guard"},
                {"index": 2, "encounter_id": 1407, "name": "Will of the Emperor"},
                {"index": 3, "encounter_id": None, "name": None},
            ],
        })
        self.assertEqual(row["reward_preview"]["experience"], 800)
        self.assertIsNone(row["lock"])
        catalog.dungeon_encounter_names.assert_called_once_with(1008, 7)

    def test_missing_finder_metadata_is_reported_for_name_searches(self):
        _, options, _ = lfg.decode_player_info(ByteReader(player_reply(0x0100020F)))
        catalog = SimpleNamespace(lookup=Mock(side_effect=FileNotFoundError))
        result = lfg._raid_progress(catalog, options, [], "guardians of mogu'shan")
        self.assertEqual(result, {"status": "partial", "entries": [], "unresolved_entry_ids": [527]})

import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import (BitWriter, ByteReader, TrackedObject, UF_PLAYER_LFG_BONUS_FACTION_ID,
                        UF_PLAYER_WATCHED_FACTION_INDEX, run_verb)
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import reputation


def _initial():
    records = [struct.pack("<Bi", 0, 0) for _ in range(256)]
    records[19] = struct.pack("<Bi", 1, 100)
    records[23] = struct.pack("<Bi", 6, -250)
    bonuses = bytearray(32)
    bonuses[19 // 8] = 0x80 >> (19 % 8)
    return ByteReader(b"".join(records) + bytes(bonuses))


def _changed():
    header = BitWriter()
    header.bit(1)
    header.bits(1, 21)
    return ByteReader(header.flush() + struct.pack("<iIff", 150, 19, 0, 0))


def _catalog_with_factions():
    rows = [
        {0: 72, 1: 19, 2: 1, 3: 2, 10: 4000, 11: -42000, 23: 1, 26: 1},
        {0: 100, 1: 23, 6: 8, 10: -3000, 23: 11},
        {0: 101, 1: 24, 10: 7000, 23: 11},
        {0: 102, 1: -1, 23: 11},
    ]
    strings = b"\x00Stormwind\x00Other\x00"
    header = struct.pack("<4s4I", b"WDBC", len(rows), 28, 28 * 4, len(strings))
    data = b"".join(struct.pack("<28I", *(row.get(i, 0) & 0xFFFFFFFF for i in range(28))) for row in rows)
    catalog = ClientCatalog()
    catalog.tables["faction"] = (ClientTable(header + data + strings), "Faction.dbc")
    return catalog


class ReputationTests(unittest.TestCase):
    def test_initial_snapshot_preserves_signed_values_and_bonus_bits(self):
        states = reputation.decode_initial(_initial())
        self.assertEqual(len(states), 256)
        self.assertEqual(states[19], reputation.Standing(1, 100, True))
        self.assertEqual(states[23], reputation.Standing(6, -250, False))
        self.assertEqual(states[255], reputation.Standing(0, 0, False))

    def test_forced_reactions_include_hidden_factions_and_preserve_standing(self):
        tracker = reputation.Reputation()
        world = SimpleNamespace(client_catalog=_catalog_with_factions(), char_race=1, char_class=1,
                                emit=Mock(), send_packet=Mock(), play=SimpleNamespace(_wait=lambda cond, _: cond()))
        tracker.receive(world, reputation.INITIALIZE, _initial())
        reply = ByteReader(b"\x08" + struct.pack("<IIII", 102, 0, 72, 1))
        world.send_packet.side_effect = lambda *_: tracker.receive(world, 0x068F, reply)
        result = tracker.query_reactions(world, [])
        world.send_packet.assert_called_once_with(0x06F5, b"")
        self.assertEqual(result["status"], "received")
        self.assertEqual([r["name"] for r in result["factions"]], ["Stormwind", "Other"])
        self.assertEqual(result["factions"][1]["forced_rank"], "Hated")
        faction = tracker.for_faction(world, 72)
        self.assertEqual((faction["standing"], faction["rank"], faction["forced_rank"]), (4100, "Friendly", "Hostile"))
        world.send_packet.side_effect = None
        self.assertEqual(tracker.query_reactions(world, []), {"status": "unconfirmed", "factions": None})
        tracker.receive(world, 0x068F, ByteReader(b"\0"))
        self.assertNotIn("forced_rank", tracker.for_faction(world, 72))
        self.assertEqual(world.emit.call_args.args[0], "reputation_reactions_changed")
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), {"factions": []})
        world.send_packet.side_effect = lambda *_: tracker.receive(world, 0x068F, ByteReader(b"\0"))
        self.assertEqual(tracker.query_reactions(world, []), {"status": "received", "factions": []})
        self.assertEqual(world.emit.call_count, 2)
        with self.assertRaises(ValueError):
            tracker.query_reactions(world, ["72"])

    def test_unknown_reaction_faction_and_invalid_reply(self):
        tracker = reputation.Reputation()
        world = SimpleNamespace(emit=Mock(), client_catalog=SimpleNamespace(lookup=Mock(side_effect=FileNotFoundError)))
        pair = struct.pack("<II", 99999, 7)
        tracker.receive(world, 0x068F, ByteReader(b"\x04" + pair))
        row, = json.loads(world.emit.call_args.kwargs["data"])["factions"]
        self.assertEqual(row, {"faction_id": 99999, "rank_id": 7, "forced_rank": "Exalted", "name": None})
        for raw in (b"\x04", b"\x00X", b"\x08" + pair * 2, b"\x04" + struct.pack("<II", 72, 8)):
            with self.assertRaises(ValueError):
                tracker.receive(world, 0x068F, ByteReader(raw))
        self.assertEqual(tracker.reactions, {99999: 7})

    def test_class_race_base_is_matched_in_order_and_signed(self):
        catalog = _catalog_with_factions()
        self.assertEqual(catalog.reputation_factions(1, 1)[19]["base_standing"], 4000)
        by_index = catalog.reputation_factions(2, 4)
        self.assertEqual(by_index[19]["base_standing"], -42000)
        self.assertEqual(by_index[23]["base_standing"], -3000)
        self.assertEqual(by_index[24]["base_standing"], 0)
        self.assertNotIn(-1, by_index)
        self.assertEqual(catalog.lookup("faction", 102)["reputation_index"], -1)

    def test_standing_update_replaces_offset_and_reports_only_actual_change(self):
        tracker = reputation.Reputation()
        world = SimpleNamespace(client_catalog=_catalog_with_factions(), char_race=1, char_class=1, emit=Mock())
        tracker.receive(world, reputation.INITIALIZE, _initial())
        initial = tracker.query(world, [])["factions"]
        self.assertEqual([(row["faction_id"], row["standing"]) for row in initial], [(72, 4100)])
        self.assertEqual(tracker.query(world, ["index=23"])["factions"][0]["standing"], -250)

        tracker.receive(world, reputation.STANDING, _changed())
        tracker.receive(world, reputation.STANDING, _changed())

        world.emit.assert_called_once()
        self.assertEqual(world.emit.call_args.args[0], "reputation_changed")
        response = json.loads(world.emit.call_args.kwargs["data"])
        self.assertTrue(response["show_increase"])
        row, = response["factions"]
        self.assertEqual((row["change"], row["standing"], row["rank"]), (50, 4150, "Friendly"))
        self.assertEqual(row["rank_progress"], {"current": 1150, "total": 6000})
        self.assertEqual(tracker.query(world, ["Stormwind"])["factions"][0]["standing"], 4150)

    def test_visibility_does_not_reset_standing(self):
        tracker = reputation.Reputation()
        world = SimpleNamespace(client_catalog=_catalog_with_factions(), char_race=1, char_class=1, emit=Mock())
        tracker.receive(world, reputation.INITIALIZE, _initial())
        tracker.receive(world, reputation.VISIBLE, ByteReader(struct.pack("<I", 24)))
        self.assertEqual([row["index"] for row in tracker.query(world, [])["factions"]], [19, 24])
        self.assertEqual(tracker.query(world, ["index=24"])["factions"][0]["standing_offset"], 0)

    def watch_world(self):
        me = TrackedObject(2, 4)
        me.fields[UF_PLAYER_WATCHED_FACTION_INDEX] = 0xFFFFFFFF
        play = SimpleNamespace(me=lambda: me, _wait=lambda predicate, seconds: predicate())
        world = SimpleNamespace(play=play, client_catalog=_catalog_with_factions(), char_race=1, char_class=1,
                                reputation=reputation.Reputation(), send_packet=Mock(), emit=Mock())
        world.reputation.receive(world, reputation.INITIALIZE, _initial())
        return world, me

    def test_watch_uses_the_reputation_index_and_confirms_the_player_field(self):
        world, me = self.watch_world()

        def reply(opcode, data):
            me.fields[UF_PLAYER_WATCHED_FACTION_INDEX] = struct.unpack("<I", data)[0]

        world.send_packet.side_effect = reply
        run_verb(world, None, "reputation-watch 72", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["index"], result["faction"]["name"]), ("changed", 19, "Stormwind"))
        for args in (["index=19"], ["Stormwind"]):
            self.assertEqual(world.reputation.watch(world, UF_PLAYER_WATCHED_FACTION_INDEX, args)["status"], "unchanged")
        world.send_packet.assert_called_once_with(0x06C9, struct.pack("<I", 19))
        result = world.reputation.watch(world, UF_PLAYER_WATCHED_FACTION_INDEX, ["off"])
        self.assertEqual((result["status"], result["index"], result["faction"]), ("cleared", None, None))
        world.send_packet.assert_called_with(0x06C9, bytes.fromhex("ffffffff"))

    def test_watch_never_changes_unknown_hidden_or_ambiguous_factions(self):
        world, me = self.watch_world()
        for arg in ("100", "index=255", "all=1", "Other", "999999"):
            with self.assertRaises(ValueError):
                world.reputation.watch(world, UF_PLAYER_WATCHED_FACTION_INDEX, [arg])
        world.send_packet.assert_not_called()
        result = world.reputation.watch(world, UF_PLAYER_WATCHED_FACTION_INDEX, ["72"])
        self.assertEqual((result["status"], result["index"], result["requested_index"]), ("unconfirmed", None, 19))
        me.fields[UF_PLAYER_WATCHED_FACTION_INDEX] = 0
        self.assertEqual(world.reputation.watch(world, UF_PLAYER_WATCHED_FACTION_INDEX, [])["index"], 0)

    def test_war_and_inactive_requests_never_replace_observed_flags(self):
        world, _ = self.watch_world()
        run_verb(world, None, "reputation-flag Stormwind war on", strict=True)
        reply = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((reply["status"], reply["observed"], reply["requested"]), ("requested", False, True))
        world.send_packet.assert_called_once_with(0x027B, bytes([19]))
        self.assertEqual(world.reputation.change_flag(world, ["72", "war", "on"])["status"], "pending")
        world.send_packet.assert_called_once()
        world.reputation.change_flag(world, ["index=19", "inactive", "on"])
        world.send_packet.assert_called_with(0x0778, struct.pack("<IB", 19, 1))
        world.reputation.receive(world, reputation.STANDING, _changed())
        row = world.reputation.for_faction(world, 72)
        self.assertEqual(row["pending_flags"], {"at_war": True, "inactive": True})
        self.assertFalse(row["at_war"] or row["inactive"])
        world.reputation.change_flag(world, ["72", "war", "off"])
        world.send_packet.assert_called_with(0x064B, bytes([19]))
        world.reputation.receive(world, reputation.INITIALIZE, _initial())
        self.assertNotIn("pending_flags", world.reputation.for_faction(world, 72))

    def test_faction_guards_only_send_eligible_changes(self):
        world, _ = self.watch_world()
        tracker = world.reputation
        tracker.standings[19] = reputation.Standing(17, 100)
        self.assertEqual(tracker.change_flag(world, ["72", "war", "on"])["status"], "peace_forced")
        self.assertEqual(tracker.change_flag(world, ["72", "inactive", "off"])["status"], "unchanged")
        for args in (["100", "war", "on"], ["72", "war"], ["72", "war", "yes"], ["72", "bonus", "on"]):
            with self.assertRaises(ValueError):
                tracker.change_flag(world, args)
        world.send_packet.assert_not_called()

    def test_lfg_bonus_uses_faction_ids_not_watch_indices(self):
        world, me = self.watch_world()
        catalog = world.client_catalog.reputation_factions(1, 1)
        self.assertTrue(catalog[19]["lfg_bonus"])
        self.assertFalse(catalog[24]["lfg_bonus"])
        world.reputation.standings[24] = reputation.Standing(1, 0)
        field = UF_PLAYER_LFG_BONUS_FACTION_ID

        def reply(opcode, data):
            me.fields[field] = struct.unpack("<I", data)[0]

        world.send_packet.side_effect = reply
        run_verb(world, None, "lfg-bonus index=19", strict=True)
        row = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(row["status"], "changed")
        self.assertEqual([r["faction_id"] for r in row["choices"]], [72])
        self.assertEqual(row["faction"]["index"], 19)
        self.assertEqual(world.reputation.lfg_bonus(world, field, ["72"])["status"], "unchanged")
        world.send_packet.assert_called_once_with(0x0247, struct.pack("<I", 72))
        self.assertEqual(me.u32(UF_PLAYER_WATCHED_FACTION_INDEX), 0xFFFFFFFF)
        self.assertEqual(world.reputation.lfg_bonus(world, field, ["off"])["status"], "cleared")
        world.send_packet.assert_called_with(0x0247, bytes(4))

    def test_lfg_bonus_guards_and_unconfirmed_choice(self):
        world, me = self.watch_world()
        field = UF_PLAYER_LFG_BONUS_FACTION_ID
        world.reputation.standings[24] = reputation.Standing(1, 0)
        for args in (["101"], ["100"], ["index=24"]):
            with self.assertRaises(ValueError):
                world.reputation.lfg_bonus(world, field, args)
        world.send_packet.assert_not_called()
        result = world.reputation.lfg_bonus(world, field, ["72"])
        self.assertEqual((result["status"], result["faction_id"], result["requested_faction_id"]),
                         ("unconfirmed", None, 72))
        me.fields[field] = 72
        world.client_catalog = Mock()
        world.client_catalog.reputation_factions.side_effect = OSError
        result = world.reputation.lfg_bonus(world, field, [])
        self.assertEqual((result["faction_id"], result["choices"], result["faction_data_available"]), (72, [], False))

    def test_rank_thresholds_match_the_server(self):
        for standing, expected in ((-42000, "Hated"), (-6001, "Hated"), (-6000, "Hostile"), (-1, "Unfriendly"),
                                   (0, "Neutral"), (3000, "Friendly"), (9000, "Honored"),
                                   (21000, "Revered"), (42000, "Exalted"), (42999, "Exalted")):
            with self.subTest(standing=standing):
                self.assertEqual(reputation.rank_progress(standing)["rank"], expected)

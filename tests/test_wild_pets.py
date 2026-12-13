import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader
from wowcli.client_data import ClientCatalog
from wowcli.gameplay.pets import battle, wild


def rabbit(guid, x):
    return SimpleNamespace(kind="unit", guid=guid, entry=61080, alive=lambda: True,
                           position=lambda: (x, 0, 0), npc_flags=battle.WILD_PET_FLAG,
                           u32=lambda field: 2 if field == 157 else 1)


class WildPetsTest(unittest.TestCase):
    def setUp(self):
        self.near, self.far = rabbit(7, 4), rabbit(9, 11)
        self.play = SimpleNamespace(objs={9: self.far, 7: self.near}, is_dead=lambda: False, in_combat=lambda: False,
                                    walk_to=Mock(return_value="ok"))
        catalog = ClientCatalog()
        table = SimpleNamespace(fields=9, records={378: (378, 61080, 0, 0, 4, 0, 0, 0, 0)}, number=lambda row, i: row[i])
        catalog.tables["pet"] = (table, "test")
        self.world = SimpleNamespace(play=self.play, emit=Mock(), wild_battle=battle.WildBattle(), client_catalog=catalog,
                                     map_id=0, pos=(0, 0, 0), quest_discovery=Mock())
        self.world.quest_discovery.creature.return_value = {"name": "Rabbit"}

    def test_filter_collection_before_limit_and_keep_best_owned_quality(self):
        self.world.client_catalog.battle_pet_species_by_creature = {61080: (378, 4), 62664: (646, 2)}
        self.world.client_catalog.battle_pet_species_flags = {378: 0, 646: 0x40}
        self.near.entry = 62664
        roster = [{"species": 646, "quality": 3}]
        with patch.object(wild.journal, "read", return_value=(roster, [])) as read:
            data = wild.find(self.world, 157, [], {"collection": "missing", "limit": "1"})
            row, = data["pets"]
            self.assertEqual((data["matched"], row["guid"]), (1, "9"))
            self.assertEqual(row["collection"], {"owned": 0, "species_limit": 3, "remaining": 3,
                                                 "best_quality": None, "best_quality_name": None})
            read.assert_called_once()
            full = wild.find(self.world, 157, [], {"collection": "full"})["pets"]
            self.assertEqual([row["guid"] for row in full], ["7"])
            self.assertEqual(full[0]["collection"]["remaining"], 0)
            roster.extend([{"species": 378, "quality": 0}, {"species": 378, "quality": 2}])
            room, = wild.find(self.world, 157, [], {"collection": "room"})["pets"]
            self.assertEqual((room["collection"]["owned"], room["collection"]["best_quality_name"]), (2, "uncommon"))
            self.assertEqual(wild.find(self.world, 157, [], {"collection": "owned"})["matched"], 2)
        self.play.walk_to.assert_not_called()

    def test_unknown_species_do_not_appear_as_missing(self):
        self.world.client_catalog._table = Mock(side_effect=FileNotFoundError)
        with patch.object(wild.journal, "read", return_value=([], [])):
            self.assertEqual(wild.find(self.world, 157, [], {"collection": "missing"})["matched"], 0)
            self.assertIsNone(wild.find(self.world, 157, [], {"collection": "all"})["pets"][0]["collection"])
        with self.assertRaises(ValueError):
            wild.find(self.world, 157, [], {"collection": "rare"})

    def test_filter_before_limit_and_report_battle_level(self):
        self.play.objs[10] = rabbit(10, 1)
        self.play.objs[10].entry = 62664
        self.play.objs[11] = rabbit(11, 2)
        self.play.objs[11].npc_flags = 0
        self.play.objs[12] = rabbit(12, 3)
        self.play.objs[12].alive = lambda: False
        data = wild.find(self.world, 157, ["11"], {"entry": "61080", "limit": "1"})
        self.assertEqual(data, {"map": 0, "matched": 2, "pets": [
            {"guid": "7", "entry": 61080, "species": 378, "family": 4, "family_name": "critter", "name": "Rabbit",
             "level": 2, "position": (4, 0, 0), "distance": 4.0}]})
        self.play.walk_to.assert_not_called()

    def test_preview_uses_equipped_choices_and_direct_damage_only(self):
        cat = self.world.client_catalog
        cat.battle_pet_species_families = {40: 7, 378: 4}
        cat.battle_pet_abilities = {40: {0: [(429, 1), (430, 10)], 1: [(431, 2)], 2: [(432, 4)]}}
        cat.battle_pet_ability_names = {429: "Claw"}
        cat.battle_pet_effect_properties = {429: {24}, 431: {31}}
        cat.battle_pet_skill_types = {429: (7, 0), 431: (7, 2)}
        cat.battle_pet_damage_modifiers = {(4, 7): 1.5}
        pet = {"pet_id": 99, "level": 2, "nickname": "Moon", "flags": 16,
               "health": 110, "max_health": 120, "species": 40}
        slots = [{"slot": 1, "pet_id": 99, "unlocked": 1}, {"slot": 2, "pet_id": 17, "unlocked": 0}]
        with patch.object(wild.journal, "read", return_value=([pet, dict(pet, pet_id=17)], slots)):
            result = wild.preview(self.world, ByteReader, 157, ["guid=9"])
        self.assertEqual((result["map"], result["wild"]["guid"]), (0, "9"))
        player, = result["lineup"]
        self.assertEqual((player["slot"], player["pet_id"], player["family_name"]), (1, "99", "beast"))
        claw, other = player["abilities"]
        self.assertEqual(claw["ability_id"], 429)
        self.assertEqual(claw["damage_vs_wild"], {"matchup": "strong", "multiplier": 1.5})
        self.assertIsNone(other["damage_vs_wild"])
        self.play.walk_to.assert_not_called()

    def test_preview_keeps_target_identity_while_reading_the_journal(self):
        def swap(*_):
            self.play.objs[7] = rabbit(7, 3)
            return [], []
        with patch.object(wild.journal, "read", side_effect=swap):
            with self.assertRaisesRegex(ValueError, "no longer in sight"):
                wild.preview(self.world, ByteReader, 157, ["61080"])
        self.play.walk_to.assert_not_called()

    def test_preview_works_without_pet_data_or_lineup(self):
        self.world.client_catalog._table = Mock(side_effect=FileNotFoundError)
        with patch.object(wild.journal, "read", return_value=([], [])):
            result = wild.preview(self.world, ByteReader, 157, [])
        self.assertEqual(result["wild"]["guid"], "7")
        self.assertIsNone(result["wild"]["family"])
        self.assertEqual(result["lineup"], [])

    def test_missing_data_preserves_known_fields(self):
        self.world.client_catalog._table = Mock(side_effect=FileNotFoundError)
        self.world.quest_discovery.creature.return_value = None
        data = wild.find(self.world, 157, ["5"], {})
        self.assertEqual(data["matched"], 1)
        row = data["pets"][0]
        self.assertEqual((row["guid"], row["name"], row["species"], row["family"]), ("7", None, None, None))

    def test_reject_bad_search_and_stale_ids_before_moving(self):
        for args, options in [(["nan"], {}), (["0"], {}), ([], {"limit": "-1"}), ([], {"entry": "0"}),
                              ([], {"quality": "3"}), (["10", "20"], {})]:
            with self.assertRaises(ValueError):
                wild.find(self.world, 157, args, options)
        for args in (["guid=8"], ["guid=0"], ["guid=18446744073709551616"], ["0"], ["7", "9"]):
            with self.assertRaises(ValueError):
                wild.approach(self.world, args)
        self.play.walk_to.assert_not_called()

    def test_combat_stops_approach_before_or_during_a_walk(self):
        self.play.in_combat = lambda: True
        with self.assertRaisesRegex(ValueError, "already_in_combat"):
            wild.approach(self.world, ["guid=9"])
        self.play.walk_to.assert_not_called()
        self.assertEqual(self.world.emit.call_args.args, ("pet_battle_blocked",))
        event = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((event["source"], event["code"], event["requested_guid"]), ("client", None, "9"))

        def attacked(*args, abort_fn, **kwargs):
            self.assertFalse(abort_fn())
            self.play.in_combat = lambda: True
            self.assertTrue(abort_fn())
            return "abort"

        self.play.in_combat = lambda: False
        self.play.walk_to.side_effect = attacked
        with self.assertRaisesRegex(ValueError, "already_in_combat"):
            wild.approach(self.world, [])
        event = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(event["requested_guid"], "7")

    def test_server_refusal_retains_code_guid_and_history(self):
        game = self.world.wild_battle
        game.result = {"status": "finished", "winner": "player"}
        self.world.send_packet = Mock()
        for code, reason in ((5, "already_in_combat"), (9, "too_far"), (15, "all_pets_dead"),
                             (16, "empty_first_slot"), (255, "unknown")):
            self.world.pump = lambda _: game.receive(self.world, ByteReader, battle.REQUEST_FAILED, bytes([0, code]))
            with self.assertRaisesRegex(ValueError, f"code {code}.*{reason}"):
                game.start(self.world, ByteReader, BitWriter, 9, self.far.position())
            event = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual((event["source"], event["code"], event["reason"]), ("server", code, reason))
            self.assertEqual(event["requested_guid"], "9")
            self.assertTrue(event["hint"])
            self.assertFalse(game.active)
            self.assertEqual(game.result["winner"], "player")

    def test_defaults_and_specific_wandering_creature(self):
        self.assertEqual(wild.approach(self.world, [])[0], 7)
        self.assertEqual(wild.approach(self.world, ["61080"])[0], 7)

        def moved(goal, *args, **kwargs):
            self.assertEqual(goal(), (11, 0, 0))
            self.far.position = lambda: (12, 1, 0)
            return "ok"

        self.play.walk_to.side_effect = moved
        self.assertEqual(wild.approach(self.world, ["guid=0x9"]), (9, (12, 1, 0)))

    def test_no_retarget_when_selected_pet_leaves_or_loses_flag(self):
        def vanished(goal, *args, **kwargs):
            self.play.objs.pop(9)
            self.assertIsNone(goal())
            return "gone"

        self.play.walk_to.side_effect = vanished
        with self.assertRaisesRegex(ValueError, "selected"):
            wild.approach(self.world, ["guid=9"])

        def occupied(*args, **kwargs):
            self.near.npc_flags = 0
            return "ok"

        self.play.walk_to.side_effect = occupied
        with self.assertRaisesRegex(ValueError, "selected"):
            wild.approach(self.world, [])

    def test_world_guid_in_initial_packet(self):
        for guid in (0, 0xF13000EE98000001):
            bits = BitWriter()
            bits.bits(0, 126)  # Three empty environments
            for _ in range(2):
                bits.bits(0b1000110000000, 13)  # Empty team, no trap, front or timer
            bits.bits(0b100111, 6)
            bits.bit(not guid)
            octets = guid.to_bytes(8, "little")
            for i in (2, 4, 5, 1, 3, 6, 7, 0):
                bits.bit(bool(octets[i]))
            bits.bits(0b10, 2)
            data = bits.flush() + bytes(11)  # Two team records and one battle state byte
            data += bytes(octets[i] ^ 1 for i in (5, 4, 3, 2, 7, 0, 1, 6) if octets[i])
            data += struct.pack("<I", 1)
            opening = battle.decode_initial(ByteReader(data))
            self.assertEqual(opening, ([], [None, None], 1, guid or None, None, None))

    def test_opening_reads_our_trap_and_the_forfeit_penalty(self):
        bits = BitWriter()
        bits.bits(0, 126)
        bits.bits(0b0000110000000, 13)
        bits.bits(0b1000110000000, 13)
        bits.bits(0b0001111, 7)
        bits.bits(0, 8)
        bits.bits(0b10, 2)
        data = bits.flush() + struct.pack("<IIBIBBBI", 4, 427, 6, 88, 6, 10, 0, 1)
        opening = battle.decode_initial(ByteReader(data))
        self.assertEqual((opening.trap_ability, opening.forfeit_penalty), (427, 10))

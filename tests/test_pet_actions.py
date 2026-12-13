import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import combat_log, control_bar
from wowcli.gameplay.combat_state import CombatState
from wowcli.gameplay.control_bar import ControlBar, ControlCooldown
from wowcli.gameplay.pets import actions, hunter


class PetActionTests(unittest.TestCase):
    def setUp(self):
        self.pet = {"status": "active", "guid": "21", "pet_id": 31, "alive": True}
        self.buttons = ((2, 7), (0, 7), (1, 6), (35290, 129), (2649, 193))
        self.bar = ControlBar(21, self.buttons, 0, 79, ((35290, 129), (2649, 193), (61684, 1)))
        self.play = SimpleNamespace(vehicle=False, controlled_guid=lambda: 21, control_bar=None,
                                    _wait=lambda check, seconds: check())
        names = {35290: "Gore", 2649: "Growl", 61684: "Dash"}
        catalog = SimpleNamespace(lookup=lambda kind, value: {"name": names[value]},
                                  spell_passive=lambda spell: False)
        self.world = SimpleNamespace(play=self.play, send_packet=Mock(), emit=Mock(),
                                     client_catalog=catalog, hunter_pets=Mock())
        self.world.hunter_pets.active.return_value = self.pet
        self.world.send_packet.side_effect = lambda *_: setattr(self.play, "control_bar", self.bar._replace())

    def command(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_pet_aura_query_and_cancel_address_only_the_controlled_pet(self):
        guid = 0x0700000000000201
        self.play.controlled_guid = lambda: guid
        self.play.objs = {guid: SimpleNamespace(alive=lambda: True)}
        self.play.combat = CombatState()
        self.play.combat.complete_auras.add(guid)
        aura = {"spell_id": 61684, "flags": 3, "remaining_ms": None}
        self.play.combat.auras[guid] = {7: (1, aura)}
        self.play.combat.auras[45] = {9: (1, aura)}
        self.world.char_guid = 45
        result = self.command("pet-auras")
        self.assertTrue(result["aura_baseline_received"])
        self.assertEqual(result["auras"][0]["name"], "Dash")
        self.assertEqual(result["auras"][0]["slot"], 7)
        self.assertTrue(result["auras"][0]["beneficial"])
        self.assertNotIn("slot", aura)
        self.assertEqual(self.command("pet-aura-cancel 1742")["status"], "not_active")
        self.world.send_packet.assert_not_called()
        self.world.send_packet.side_effect = lambda *_: self.play.combat.auras[guid].clear()
        result = self.command("pet-aura-cancel Dash")
        self.assertEqual((result["status"], result["pet_guid"]), ("removed", str(guid)))
        self.assertIn(9, self.play.combat.auras[45])
        self.world.send_packet.assert_called_once_with(0x12DA, struct.pack("<I", 61684) + bytes.fromhex("a2000603"))

    def test_pet_aura_cancel_rejects_harmful_effects_and_pet_loss_is_not_a_receipt(self):
        self.play.objs = {21: SimpleNamespace(alive=lambda: True)}
        self.play.combat = CombatState()
        aura = {"spell_id": 61684, "flags": 1}
        self.play.combat.auras[21] = {0: (1, aura)}
        self.assertEqual(self.command("pet-aura-cancel 61684")["status"], "not_beneficial")
        self.play.vehicle = True
        self.assertEqual(self.command("pet-aura-cancel Dash")["status"], "not_controlled")
        for line in ("pet-auras 1", "pet-aura-cancel"):
            with self.assertRaises(ValueError):
                self.command(line)
        self.world.send_packet.assert_not_called()
        self.play.vehicle = False
        aura["flags"] = 3

        def dismiss(*_):
            self.play.objs.clear()
            self.play.combat.auras.clear()

        self.world.send_packet.side_effect = dismiss
        self.assertEqual(self.command("pet-aura-cancel 61684")["status"], "unconfirmed")

    def test_stop_requires_a_fresh_stop_from_the_controlled_pet_and_target(self):
        self.world.char_guid = 17
        self.world.attackstop_t = 0.0
        self.world.pet_attack_stop = (21, 42, True)
        self.play.objs = {21: SimpleNamespace(alive=lambda: True, u64=lambda field: 42)}

        def wait(check, seconds):
            self.assertFalse(check())
            for actor, victim in ((22, 42), (21, 43), (21, 42)):
                wire = bytes([0, 0x21, 0, victim ^ 1, actor ^ 1])
                combat_log.receive_attack_stop(self.world, cli.ByteReader(wire))
                self.assertEqual(check(), (actor, victim) == (21, 42))
                self.assertEqual(self.world.attackstop_t, 0.0)
            return check()

        self.play._wait = wait
        row = self.command("pet-stop")
        self.world.send_packet.assert_called_once_with(0x065B, bytes([8, 20]))
        self.assertEqual(row, {"status": "stopped", "pet_guid": "21", "target_guid": "42", "target_dead": False})
        combat_log.receive_attack_stop(self.world, cli.ByteReader(bytes.fromhex("0021002b10")))
        self.assertGreater(self.world.attackstop_t, 0)
        with self.assertRaises(ValueError):
            combat_log.receive_attack_stop(self.world, cli.ByteReader(bytes.fromhex("0021002b1001")))

    def test_stop_idle_pet_or_vehicle_sends_nothing_and_timeout_is_not_success(self):
        self.play.objs = {21: SimpleNamespace(alive=lambda: True, u64=lambda field: 0)}
        self.assertEqual(self.command("pet-stop")["status"], "idle")
        self.play.vehicle = True
        self.assertEqual(self.command("pet-stop")["status"], "not_controlled")
        self.play.vehicle = False
        with self.assertRaises(ValueError):
            self.command("pet-stop 42")
        self.world.send_packet.assert_not_called()
        self.play.objs[21].u64 = lambda field: 42
        self.assertEqual(self.command("pet-stop")["status"], "unconfirmed")
        self.world.send_packet.assert_called_once()

    def test_move_acceptance_and_position_are_separate(self):
        self.play.pet_action = Mock()
        pet = SimpleNamespace(alive=lambda: True, spline=None, position=lambda: (1., 2., 3.))
        self.play.objs = {21: pet}
        self.bar = self.bar._replace(command=4, reaction=0)
        row = self.command("pet-move 1,2,3 timeout=2")
        self.assertEqual((row["status"], row["distance"], row["control"]["command"]), ("arrived", 0., "move_to"))
        self.play.pet_action.assert_called_once_with(21, 0x07000004, pos=(1., 2., 3.))
        self.assertEqual(self.command("pet-move 1,2,10")["status"], "timed_out")
        pet.spline = SimpleNamespace(end_t=lambda: float("inf"))
        self.assertEqual(self.command("pet-move 1,2,3")["status"], "timed_out")
        pet.spline = None
        self.bar = self.bar._replace(command=1)
        self.assertEqual(self.command("pet-move 1,2,3")["status"], "unconfirmed")
        self.world.send_packet.side_effect = lambda *_: self.play.objs.clear()
        self.assertEqual(self.command("pet-move 1,2,3")["status"], "control_lost")

    def test_pet_destination_validates_input_and_does_not_control_a_vehicle(self):
        self.play.pet_action = Mock()
        for args in ("", "1,2", "3,4,inf", "-18000,0,0", "0,17070,0", "1,2,3 timeout=nan", "1,2,3 4"):
            with self.assertRaises(ValueError):
                self.command("pet-move " + args)
        self.play.vehicle = True
        self.assertFalse(self.command("pet-move 0,0,0")["request_sent"])
        self.play.vehicle = False
        self.pet["alive"] = False
        self.assertEqual(self.command("pet-move 1,2,3")["status"], "not_active")
        self.world.send_packet.assert_not_called()
        self.play.pet_action.assert_not_called()

    def test_combat_pet_refresh_separates_last_order_from_reaction(self):
        self.world.hunter_pets = hunter.HunterPets()
        self.bar = self.bar._replace(reaction=3, command=0)
        self.play.me = lambda: SimpleNamespace(u64=lambda _: 21)
        self.world.pos = (1, 1, 1)
        self.play.objs = {21: SimpleNamespace(entry=42719, kind="unit", u32=lambda _: 0, health=40, max_health=50,
                                              u64=lambda _: 0, fields={}, position=lambda: (1, 5, 4), alive=lambda: True)}
        self.assertIsNone(self.command("combat-pet")["control"])
        with self.assertRaises(ValueError):
            self.command("combat-pet stale")
        self.world.send_packet.assert_not_called()
        row = self.command("combat-pet refresh")
        self.assertEqual((row["status"], row["refresh_status"]), ("active", "ok"))
        self.assertEqual((row["position"], row["distance"], row["target_guid"]), ([1, 5, 4], 5, None))
        self.assertEqual(row["control"], {"reaction": "assist", "reaction_id": 3,
                                          "command": "stay", "command_id": 0})
        cached = self.command("combat-pet")
        self.assertEqual(cached["control"], row["control"])
        self.assertEqual(cached["refresh_status"], "not_requested")
        self.world.send_packet.assert_called_once_with(control_bar.REQUEST_PET_INFO, b"")
        self.world.send_packet.side_effect = None
        missing = self.command("combat-pet refresh")
        self.assertIsNone(missing["control"])
        self.assertEqual(missing["refresh_status"], "unconfirmed")

    def test_unknown_reaction_and_order_preserve_the_wire_ids(self):
        unknown = actions.control_state(self.bar._replace(reaction=60, command=70))
        self.assertEqual(unknown, {"reaction": "unknown", "reaction_id": 60, "command": "unknown", "command_id": 70})
        self.assertIsNone(actions.control_state(self.bar))

    def test_cooldowns_read_a_new_bar_and_keep_longer_category_timers(self):
        self.bar = self.bar._replace(cooldowns=(ControlCooldown(1700, 35290, 51, 600),
                                                ControlCooldown(0, 61684, 0, 0),
                                                ControlCooldown(0, 2649, 0, 5000)))
        result = self.command("pet-cooldowns")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["pet_guid"], "21")
        self.assertEqual([row["spell_id"] for row in result["cooldowns"]], [2649, 35290])
        self.assertIsNone(result["cooldowns"][0]["category"])
        self.assertEqual(self.command("pet-cooldowns 35290")["cooldowns"], [
            {"spell_id": 35290, "name": "Gore", "category": 51, "remaining_ms": 1700,
             "category_remaining_ms": 1700, "spell_remaining_ms": 600}])
        self.assertEqual(self.command("pet-cooldowns 61684")["cooldowns"], [])
        self.world.send_packet.side_effect = None
        missing = self.command("pet-cooldowns 35290")
        self.assertEqual(missing["status"], "unconfirmed")
        self.assertIsNone(missing["cooldowns"])

    def test_cooldown_query_rejects_invalid_input_and_pet_changes(self):
        for args in ("0", "1 2", "abc", "-4", "4294967296"):
            with self.assertRaises(ValueError):
                self.command("pet-cooldowns " + args)
        self.world.send_packet.assert_not_called()
        self.world.hunter_pets.active.side_effect = [self.pet, dict(self.pet, guid="52")]
        row = self.command("pet-cooldowns")
        self.assertEqual((row["status"], row["cooldowns"]), ("unconfirmed", None))

    def test_spellbook_includes_unassigned_spells_and_autocast_states(self):
        result = self.command("pet-spells")
        self.world.send_packet.assert_called_once_with(0x135B, b"")
        self.assertEqual(result["status"], "ok")
        self.assertEqual([(s["spell_id"], s["autocast"], s["action_slots"]) for s in result["spells"]],
                         [(2649, True, [5]), (35290, False, [4]), (61684, None, [])])
        self.assertEqual(self.command("pet-spells GROw")["spells"][0]["spell_id"], 2649)
        self.assertEqual(self.command("pet-spells 35290")["spells"][0]["name"], "Gore")
        self.assertEqual(self.command("pet-spells missing")["spells"], [])

    def test_missing_catalog_never_loses_a_spell_id(self):
        self.world.client_catalog.lookup = Mock(side_effect=OSError)
        self.world.client_catalog.spell_passive = Mock(side_effect=OSError)
        row = self.command("pet-spells 2649")["spells"][0]
        self.assertEqual((row["spell_id"], row["name"], row["passive"]), (2649, None, None))

    def test_no_pet_or_vehicle_does_not_refresh(self):
        self.play.vehicle = True
        self.assertEqual(self.command("pet-spells")["status"], "not_controlled")
        self.pet["status"] = "none"
        self.assertEqual(self.command("pet-spells")["status"], "no_pet")
        self.world.send_packet.assert_not_called()

    def test_rejects_a_stale_or_different_pet_bar(self):
        self.play.control_bar = self.bar
        self.world.send_packet.side_effect = None
        self.assertEqual(self.command("pet-spells")["status"], "unconfirmed")
        self.world.send_packet.side_effect = lambda *_: setattr(self.play, "control_bar", self.bar._replace(owner=99))
        result = self.command("pet-spells")
        self.assertEqual((result["status"], result["spells"]), ("unconfirmed", []))

    def test_pet_bar_reads_empty_slots_and_protects_nonspell_buttons(self):
        self.bar = self.bar._replace(buttons=self.buttons + ((0, 1), (0, 1), (3, 6), (1, 6), (0, 6)))
        slots = self.command("pet-bar")["slots"]
        self.assertEqual([(r["slot"], r["spell_id"]) for r in slots], [(4, 35290), (5, 2649), (6, None), (7, None)])
        self.assertEqual(self.command("pet-bar 4 2649")["assigned_slot"], 5)
        self.assertEqual(self.command("pet-bar 6 clear")["status"], "unchanged")
        self.assertEqual(self.command("pet-bar 7 99999")["status"], "unknown_spell")
        for line in ("pet-bar 8 2649", "pet-bar 1 clear", "pet-bar 4", "pet-bar 4 0"):
            with self.assertRaisesRegex(ValueError, "usage"):
                self.command(line)
        self.assertTrue(all(c.args[0] == 0x135B for c in self.world.send_packet.call_args_list))

    def test_pet_bar_preserves_autocast_and_checks_the_result(self):
        self.bar = self.bar._replace(buttons=self.buttons[:4] + ((0, 1),) * 6)

        def respond(op, data):
            if op == 0x12E9:
                self.assertEqual(data[8:], bytes.fromhex("40 14"))
                index, action = struct.unpack("<II", data[:8])
                self.assertEqual(index, 4)
                buttons = list(self.bar.buttons)
                buttons[index] = (action & 0xFFFFFF, action >> 24)
                self.bar = self.bar._replace(buttons=tuple(buttons))
            else:
                self.play.control_bar = self.bar._replace()

        self.world.send_packet.side_effect = respond
        row = self.command("pet-bar 5 2649")
        self.assertEqual(row["status"], "assigned")
        self.assertTrue(row["slots"][1]["autocast"])
        self.assertEqual(self.command("pet-bar 5 clear")["status"], "cleared")
        self.assertEqual(self.command("pet-bar 5 61684")["status"], "assigned")

    def test_pet_bar_distinguishes_manual_spells_and_true_passives(self):
        self.bar = self.bar._replace(buttons=self.buttons + ((0, 1),) * 5)
        self.world.client_catalog.spell_passive = lambda spell: True
        self.assertEqual(self.command("pet-bar 4 61684")["status"], "passive_spell")
        self.world.client_catalog.spell_passive = lambda spell: None
        self.assertEqual(self.command("pet-bar 4 61684")["status"], "passive_unknown")
        self.world.client_catalog.spell_passive = lambda spell: False
        self.assertEqual(self.command("pet-bar 4 61684")["status"], "unconfirmed")

    def test_autocast_confirms_a_fresh_spell_and_button_update(self):
        def respond(op, data):
            if op == 0x06F0:
                self.assertEqual(data, bytes.fromhex("590a0000 80 00 14"))
                self.bar = self.bar._replace(buttons=self.buttons[:-1] + ((2649, 129),),
                                             spells=((2649, 129),))
            else:
                self.play.control_bar = self.bar._replace()

        self.world.send_packet.side_effect = respond
        result = self.command("pet-autocast 2649 off")
        self.assertEqual((result["status"], result["previous"], result["autocast"]), ("changed", True, False))
        self.assertEqual([call.args[0] for call in self.world.send_packet.call_args_list], [0x135B, 0x06F0, 0x135B])
        self.assertEqual(self.command("pet-autocast 2649 off")["status"], "unchanged")

    def test_autocast_ignores_unknown_and_fixed_spells(self):
        for line in ("pet-autocast", "pet-autocast 1", "pet-autocast 0 on", "pet-autocast 4 2"):
            with self.assertRaises(ValueError):
                self.command(line)
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.command("pet-autocast 9 on")["status"], "unknown_spell")
        self.assertEqual(self.command("pet-autocast 61684 on")["status"], "not_toggleable")
        self.assertEqual(self.command("pet-autocast 2649 on")["status"], "unchanged")
        self.assertEqual([call.args[0] for call in self.world.send_packet.call_args_list], [0x135B] * 3)

    def test_autocast_rejects_missing_or_partial_confirmation(self):
        result = self.command("pet-autocast 35290 on")
        self.assertEqual((result["status"], result["autocast"]), ("unconfirmed", False))
        self.assertEqual(self.world.send_packet.call_args_list[1].args[1][4:], bytes.fromhex("80 80 14"))
        self.bar = self.bar._replace(spells=((35290, 193),))
        self.assertEqual(self.command("pet-autocast 35290 on")["status"], "unconfirmed")

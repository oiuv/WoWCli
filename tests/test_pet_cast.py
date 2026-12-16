import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import controlled_cast, melee
from wowcli.gameplay.pets import orders
from wowcli.gameplay.control_bar import ControlBar


class PetCastTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.send_packet = Mock(), Mock()
        w.char_guid, w.pos = cli.player_guid(4), (0., 0., 0.)
        me = cli.TrackedObject(w.char_guid, 4)
        self.pet = pet = cli.TrackedObject(0xF1400000000011AB, 3)
        self.enemy = enemy = cli.TrackedObject(0xF130000000001234, 3)
        w.play.objs = {o.guid: o for o in (me, pet, enemy)}
        for index, obj in ((cli.UF_UNIT_SUMMON, pet), (cli.UF_UNIT_TARGET, enemy)):
            me.fields[index], me.fields[index + 1] = obj.guid & 0xFFFFFFFF, obj.guid >> 32
            obj.fields[cli.UF_UNIT_HEALTH] = 100
        enemy.pos = (1., 1., 1.)
        enemy.fields[cli.UF_ENTRY] = 31146
        buttons = ((2, 7), (1, 7), (0, 7), (17253, 129), (0, 1)) + ((0, 0),) * 5
        w.play.control_bar = ControlBar(pet.guid, buttons, 0, 0, ((17253, 129), (1742, 1), (8875, 1)))
        w.client_catalog = Mock()
        w.client_catalog.lookup.return_value = {"name": "test"}
        w.client_catalog.spell_passive.side_effect = lambda spell: spell == 8875
        w.play._wait = lambda done, _timeout: done()

    def cast(self, args):
        cli.run_verb(self.world, None, "pet-cast-confirm " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("pet_cast_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def attack(self, token="@target"):
        cli.run_verb(self.world, None, "pet-attack-confirm " + token, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("pet_attack_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_pet_orders_share_the_original_guid_and_coordinate_layout(self):
        self.assertEqual(orders.action_packet(self.pet.guid, 0x07000002, self.enemy.guid, (0, 0, 0)),
                         bytes.fromhex("02000007000000000000000000000000f4a1f041103513f031aa"))
        self.assertEqual(orders.action_packet(self.pet.guid, 0x07000004, 0, (2., 3., 4.)),
                         bytes.fromhex("04000007000040400000804000000040f000f04110aa"))

    def test_pet_attack_ignores_old_damage_other_creatures_and_owner_hits(self):
        w = self.world
        def hit(actor, victim, method="melee", amount=42):
            w.combat_log.record(w, actor, victim, {"type": "damage", "method": method, "amount": amount})

        hit(self.pet.guid, self.enemy.guid)
        def unrelated(check, timeout, step):
            hit(self.pet.guid, self.enemy.guid + 1)
            hit(self.pet.guid, self.enemy.guid, "damage_shield")
            hit(w.char_guid, self.enemy.guid)
            return check()

        w.play._wait = unrelated
        result = self.attack()
        self.assertEqual((result["status"], result["request_sent"]), ("unconfirmed", True))
        w.send_packet.assert_called_once_with(0x025B, bytes.fromhex("02000007000000000000000000000000f4a1f041103513f031aa"))
        w.play.melee.latest[self.pet.guid] = melee.Swing(self.enemy.guid, True)
        def matching(check, timeout, step):
            hit(self.pet.guid, self.enemy.guid, "spell", 0)
            return check()
        w.play._wait = matching
        repeat = self.attack("target=31146")
        self.assertEqual((repeat["status"], repeat["request_sent"]), ("no_damage", False))
        self.assertEqual(repeat["damage"]["source_guid"], str(self.pet.guid))
        self.assertEqual(repeat["damage"]["target_guid"], str(self.enemy.guid))
        self.assertEqual(w.send_packet.call_count, 1)

    def test_pet_attack_uses_the_controlled_creature_when_charmed(self):
        me = self.world.play.me()
        for offset in range(2):
            me.fields[cli.UF_UNIT_CHARM + offset] = me.fields.pop(cli.UF_UNIT_SUMMON + offset)
        self.world.play._wait = lambda check, timeout, step: check()
        result = self.attack()
        self.assertEqual(result["pet_guid"], str(self.pet.guid))
        self.assertTrue(result["request_sent"])
        self.world.send_packet.assert_called_once_with(
            cli.CMSG_PET_ACTION, orders.action_packet(self.pet.guid, orders.ATTACK, self.enemy.guid, (0, 0, 0)))

    def test_pet_attack_protects_invalid_targets_and_detects_control_loss(self):
        for token in ("@self", "@pet"):
            self.assertEqual(self.attack(token)["status"], "invalid_target")
        for args in ("", "target=0", "@target timeout=nan", "@target @pet"):
            with self.assertRaises(ValueError):
                self.attack(args)
        self.world.send_packet.assert_not_called()
        def lost(check, timeout, step):
            self.world.play.objs.pop(self.pet.guid)
            return check()
        self.world.play._wait = lost
        self.assertEqual(self.attack()["status"], "control_lost")

    def test_slot_and_sequence_distinguish_other_casts(self):
        w = self.world

        def observe(opcode, body):
            self.assertEqual(opcode, controlled_cast.PET_CAST_SPELL)
            sequence, spell = struct.unpack("<BI", body[-5:])
            self.assertEqual((sequence, spell), (2, 17253))
            reply = {"spell_id": spell, "cast_sequence": sequence, "caster_guid": str(self.pet.guid),
                     "target_guid": str(self.enemy.guid), "hits": [str(self.enemy.guid)]}
            for other in ({"caster_guid": str(w.char_guid)}, {"cast_sequence": 0}, {"spell_id": 1742}):
                w.casts.match_success(w.char_guid, dict(reply, **other))
            w.casts.receive_failure(struct.pack("<IIB", spell, 100, sequence))
            self.assertIsNone(w.casts.result)
            w.casts.match_success(w.char_guid, reply)

        w.send_packet.side_effect = observe
        row = self.cast("4 @target")
        self.assertEqual((row["status"], row["slot"], row["spell_id"]), ("executed", 4, 17253))
        self.assertEqual(row["caster_guid"], row["pet_guid"])
        self.assertEqual(row["target_guid"], row["requested_target_guid"])
        self.assertFalse(w.casts.pet_only)
        self.assertIsNone(w.casts.pending)

    def test_pet_failure_field_order_and_stale_event(self):
        def fail(op, body):
            for count in (1, 2):
                self.world.casts.receive_failure(struct.pack("<IIB", 100, 17253, count), pet=True)
        self.world.send_packet.side_effect = fail
        row = self.cast("17253 target=31146 timeout=1")
        self.assertEqual((row["status"], row["reason_name"]), ("rejected", "OUT_OF_RANGE"))
        self.assertEqual(row["cast_sequence"], 2)
        self.assertEqual(row["requested_target_guid"], str(self.enemy.guid))

    def test_validation_and_non_spell_buttons_never_send(self):
        for args in ("", "0", "16777216", "-4", "4 at=1,nan,3", "4 timeout=inf", "4 @pet @target",
                     "4 target=0", "4 target=456"):
            with self.assertRaises(ValueError):
                self.cast(args)
        for args, why in (("1", "not_spell_slot"), ("5", "not_spell_slot"), ("8875", "passive"),
                          ("29999", "not_known")):
            row = self.cast(args)
            self.assertFalse(row["request_sent"])
            self.assertEqual(row["status"], why)
        self.world.play.control_bar = self.world.play.control_bar._replace(owner=1)
        self.assertEqual(self.cast("4")["status"], "no_pet_bar")
        self.pet.fields[cli.UF_UNIT_HEALTH] = 0
        self.assertEqual(self.cast("4")["status"], "not_active")
        self.world.play.me().fields.clear()
        self.assertEqual(self.cast("4")["status"], "no_pet")
        self.world.send_packet.assert_not_called()

    def test_off_bar_spell_timeout_and_loss_of_control(self):
        result = self.cast("1742")
        self.assertEqual(result["status"], "timed_out")
        self.assertTrue(result["request_sent"])
        self.world.send_packet.side_effect = lambda *_: self.world.play.me().fields.clear()
        result = self.cast("4 at=3,4,5")
        self.assertEqual((result["status"], result["destination"]), ("control_lost", [3, 4, 5]))
        self.assertIsNone(self.world.casts.pending)

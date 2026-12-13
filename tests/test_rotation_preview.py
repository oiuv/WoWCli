import json
import time
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog


class RotationPreviewTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        w.client_catalog = ClientCatalog(tmp.name)
        w.emit, w.cast, w.send_packet, w.set_selection = Mock(), Mock(), Mock(), Mock()
        w.char_guid, w.pos = cli.player_guid(1), (0., 0., 0.)
        self.play = play = w.play
        play._cast_result = Mock(return_value=None)
        play.char_class, play.known_spells, play.spellbook_seen = 4, {1329, 2098, 111240}, True
        me = cli.TrackedObject(w.char_guid, 4)
        self.target = target = cli.TrackedObject(0xF130000100000009, 3)
        self.focus = focus = cli.TrackedObject(0xF130000100000008, 3)
        play.objs = {obj.guid: obj for obj in [me, target, focus]}
        for obj in play.objs.values():
            obj.fields.update({cli.UF_UNIT_HEALTH: 90, cli.UF_UNIT_MAX_HEALTH: 100})
        me.fields.update({cli.UF_UNIT_TARGET: target.guid & 0xFFFFFFFF,
                          cli.UF_UNIT_TARGET + 1: target.guid >> 32, cli.UF_UNIT_POWER: 100})
        target.pos, focus.pos = (3., 0., 0.), (7., 0., 0.)
        w.unit_focus_guid = focus.guid

    def preview(self, args=""):
        cli.run_verb(self.world, None, "rotation-preview " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args[0], "rotation_preview")
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_no_side_effects_and_same_next_action(self):
        current = self.preview()
        self.assertEqual(current["selected_spell_id"], 1329)
        self.assertEqual(current["target_guid"], str(self.target.guid))
        self.assertEqual([row["reason"] for row in current["actions"]], ["combo_points", "target_state", None])
        self.assertEqual(current, self.preview("@target"))
        self.assertEqual(self.preview("@focus")["status"], "none")
        self.assertEqual(self.preview(str(self.focus.guid))["actions"][-1]["reason"], "out_of_range")
        self.assertFalse(current["request_sent"])
        self.assertFalse(self.play.spell_cd or self.play.dot_until or self.play.auto_shot)
        self.world.set_selection.assert_not_called()
        self.world.cast.assert_not_called()
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", current["selected_spell_id"]))
        self.assertEqual(self.preview()["reason"], "rotation_delay")

    def test_combo_target_and_refreshable_delays(self):
        self.play.combo_points.latest = self.world.char_guid, self.focus.guid, 2
        self.target.fields[cli.UF_UNIT_AURA_STATE] = 1 << 12
        self.assertEqual(self.preview()["selected_spell_id"], 111240)
        self.focus.pos = self.target.pos
        self.assertEqual(self.preview("@focus")["selected_spell_id"], 2098)
        self.play.spell_cd[111240] = time.time() + 6
        row = self.preview()
        self.assertEqual(row["selected_spell_id"], 1329)
        self.assertEqual(row["actions"][1]["reason"], "spell_delay")
        self.assertGreater(row["actions"][1]["remaining_ms"], 0)
        self.play.spell_equipment = lambda spell: {"status": "mismatch"}
        self.assertEqual(self.preview()["actions"][-1]["reason"], "equipment")
        self.assertIsNone(self.play.rotation_step(self.target, 3.))

    def test_warrior_area_priority_and_fallback(self):
        self.play.char_class, self.play.known_spells = 1, {6343, 78}
        self.play.me().fields[cli.UF_UNIT_POWER] = 310
        self.assertEqual(self.preview()["actions"][0]["reason"], "too_few_attackers")
        self.play.attackers = lambda: [self.target, self.focus]
        self.assertEqual(self.preview()["selected_spell_id"], 6343)
        self.play._cast_result.side_effect = [70, None]
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 78))

    def test_control_messages_and_live_flags_block_preview_and_cast_until_both_clear(self):
        w = self.world
        control = self.play.control.movement
        player = self.play.me()
        control.update(w, w.char_guid, False)
        for flag, reason in ((0, "movement_locked"), (0x400000, "confused"), (0x800000, "fleeing")):
            with self.subTest(flag=flag):
                player.fields[cli.UF_UNIT_FLAGS] = flag
                row = self.preview()
                self.assertEqual((row["status"], row["reason"]), ("waiting", reason))
                self.assertEqual(row["actions"], [])
                self.assertIsNone(self.play.rotation_step(self.target, 3.))
        control.update(w, w.char_guid, True)
        control.update(w, w.char_guid)
        self.assertEqual(self.preview()["reason"], "fleeing")
        w.cast.assert_not_called()
        self.assertEqual(self.play.spell_cd, {})
        player.fields[cli.UF_UNIT_FLAGS] = 0
        self.assertEqual(self.preview()["selected_spell_id"], 1329)

    def test_unavailable_unit_and_busy_status(self):
        for args in ("@target extra", "@self", "@pet"):
            with self.assertRaises(ValueError):
                self.preview(args)
        self.play.me().fields[cli.UF_UNIT_FLAGS] = cli.UNIT_FLAG_STUNNED
        self.assertEqual(self.preview()["reason"], "stunned")
        self.play.me().fields[cli.UF_UNIT_FLAGS] = 0
        self.play.cast_control.active = Mock()
        self.play.cast_control.active.remaining_ms.return_value = 830
        self.assertEqual(self.preview()["remaining_ms"], 830)
        self.play.cast_control.active = None
        self.play.known_spells.clear()
        self.assertEqual(self.preview()["reason"], "no_learned_spell")
        self.target.pos = None
        self.assertEqual(self.preview()["reason"], "position")
        self.target.fields[cli.UF_UNIT_HEALTH] = 0
        self.assertEqual(self.preview()["reason"], "invalid_target")
        self.play.spellbook_seen = False
        self.assertEqual(self.preview()["reason"], "player_state")
        self.world.send_packet.assert_not_called()

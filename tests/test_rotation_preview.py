import json
import struct
import time
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, SpellControlLimits
from wowcli.gameplay import rotation
from wowcli.gameplay.combat_state import Cooldown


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

    def test_opening_swing_is_a_melee_creature_hint_only(self):
        player = self.play.me()
        field = cli.UF_OBJECT_END + 0x040
        self.assertNotIn("opening_swing", self.preview())
        player.fields[field] = struct.unpack("<I", struct.pack("<f", 90.5))[0]
        hint = self.preview()
        self.assertEqual(hint["opening_swing"], {"target_health": 90, "main_hand_min": 90.5, "wait_ticks": 1})
        self.assertEqual(hint["selected_spell_id"], 1329)
        self.assertNotIn("opening_swing", self.preview("@focus"))
        self.target.fields[cli.UF_UNIT_HEALTH] = 91
        self.assertNotIn("opening_swing", self.preview())
        self.target.fields[cli.UF_UNIT_HEALTH] = 42
        self.play.char_class = 3
        self.assertNotIn("opening_swing", self.preview())
        self.play.char_class = 4
        self.target.typeid = 4
        self.assertNotIn("opening_swing", self.preview())
        self.target.typeid = 3
        player.fields[cli.UF_UNIT_FLAGS] = rotation.UNIT_FLAG_PACIFIED
        self.assertNotIn("opening_swing", self.preview())
        self.world.send_packet.assert_not_called()

    def test_opening_swing_defers_only_one_tick_and_never_assumes_a_kill(self):
        w, play = self.world, self.play
        play.me().fields[cli.UF_OBJECT_END + 0x040] = struct.unpack("<I", struct.pack("<f", 150.))[0]
        play.face, play.pet_attack, w.attack = Mock(), Mock(), Mock()
        ticks = []

        def tick(seconds):
            ticks.append((w.attack.call_count, w.cast.call_count))
            if len(ticks) == 2:
                self.target.fields[cli.UF_UNIT_HEALTH] = 0

        w.pump = tick
        self.assertEqual(play.fight("kill", [], self.target.guid, 10), "dead")
        self.assertEqual(ticks, [(1, 0), (1, 1)])
        w.cast.assert_called_once_with(1329, self.target.guid)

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

    def test_partial_control_uses_the_effective_spell_and_keeps_allowed_actions(self):
        self.play.char_class, self.play.known_spells = 2, {35395, 879}
        player = self.play.me()
        player.fields[cli.UF_UNIT_FLAGS] = rotation.UNIT_FLAG_SILENCED
        # Without the tables the realm can still decide.
        self.assertEqual(self.preview()["selected_spell_id"], 35395)

        def limits(spell):
            return SpellControlLimits(1 if spell == 879 else 2, False, False, False, False, False)

        self.world.client_catalog.spell_control_limits = limits
        self.assertEqual([x["reason"] for x in self.preview()["actions"]], [None, "silenced"])
        player.fields[cli.UF_UNIT_FLAGS] = rotation.UNIT_FLAG_PACIFIED
        r = self.preview()
        self.assertEqual([x["reason"] for x in r["actions"]], ["pacified", None])
        self.assertEqual(r["selected_spell_id"], 879)
        with patch.object(rotation, "spell_override", return_value={"spell_id": 35395}):
            self.play.known_spells = {879}
            self.assertEqual(self.preview()["actions"][0]["reason"], "pacified")
        self.play.known_spells = {35395, 879}
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 879))
        self.world.cast.assert_called_once_with(879, self.target.guid)

    def test_pacified_warrior_defers_charge_and_starts_auto_attack_on_recovery(self):
        w, play = self.world, self.play
        play.char_class, play.known_spells = 1, {100, 6673}
        player = play.me()
        player.fields[cli.UF_UNIT_FLAGS] = rotation.UNIT_FLAG_PACIFIED
        w.client_catalog.spell_control_limits = lambda spell: SpellControlLimits(
            2 if spell == 100 else 1, False, False, False, False, False)
        play.face, play.pet_attack, w.attack = Mock(), Mock(), Mock()
        self.target.pos = (13., 0., 0.)

        def walk(*args, **kwargs):
            self.target.pos = (3., 0., 0.)

        play.walk_to = Mock(side_effect=walk)
        observed = []

        def tick(seconds):
            if seconds == .25:
                observed.append(w.attack.call_count)
                if len(observed) == 2:
                    player.fields[cli.UF_UNIT_FLAGS] = 0

        w.pump = tick
        self.assertEqual(play.fight("kill", [], self.target.guid, 10, abort_fn=lambda: len(observed) >= 4), "abort")
        self.assertEqual(observed, [0, 0, 1, 1])
        play.walk_to.assert_called_once()
        w.cast.assert_called_once_with(6673)
        play.pet_attack.assert_called_once_with(self.target.guid)
        w.attack.assert_called_once_with(self.target.guid)

    def test_preview_and_step_carry_a_manual_cast_into_the_rotation(self):
        w, play = self.world, self.play
        play.char_class, play.known_spells = 2, {35395, 879}
        w.client_catalog.spell_cooldown_category = {35395: 1264}.get
        now = time.monotonic()
        play.combat.spell_estimates[w.char_guid] = {53595: Cooldown(0, 1264, now + 60, now + 4)}
        preview = self.preview()
        first = preview["actions"][0]
        self.assertEqual((first["reason"], preview["selected_spell_id"]), ("estimated_cooldown", 879))
        self.assertTrue(0 < first["remaining_ms"] <= 4000)
        play.combat.history[w.char_guid] = {35395: Cooldown(0, 0, now + 2, 0)}
        first = self.preview()["actions"][0]
        self.assertEqual(first["reason"], "cooldown")
        self.assertTrue(0 < first["remaining_ms"] <= 2000)
        self.assertEqual(play.rotation_step(self.target, 3.), ("cast", 879))
        w.cast.assert_called_once_with(879, self.target.guid)

    def test_warrior_charge_uses_both_reaches_and_an_exclusive_maximum(self):
        self.play.char_class = 1
        self.play.known_spells = {100}
        for unit, reach in ((self.play.me(), 1.5), (self.target, 2.)):
            unit.fields[cli.UF_UNIT_COMBAT_REACH] = struct.unpack("<I", struct.pack("<f", reach))[0]
        self.play.face = Mock()
        self.world.pump = Mock()
        for distance, expected in ((10., "too_close"), (11.499, "too_close"), (11.5, "in_range"),
                                   (27., "in_range"), (28.5, "too_far")):
            with self.subTest(distance=distance):
                self.world.cast.reset_mock()
                self.play.spell_cd.clear()
                self.target.pos = distance, 0., 0.
                status = self.preview()["charge_range"]
                self.assertEqual(status, {"status": expected, "min_distance": 11.5,
                                          "max_distance_exclusive": 28.5, "combined_reach": 3.5})
                self.world.cast.assert_not_called()
                result = rotation.warrior_opener(self.play, self.target, distance, opening=True)
                if expected == "in_range":
                    self.assertEqual(result, 100)
                    self.world.cast.assert_called_once_with(100, self.target.guid)
                else:
                    self.assertIsNone(result)
                    self.world.cast.assert_not_called()

    def test_too_close_for_charge_allows_battle_shout(self):
        play = self.play
        play.char_class, play.known_spells = 1, {100, 6673}
        self.target.fields[cli.UF_UNIT_COMBAT_REACH] = 0x40000000
        self.assertEqual(rotation.warrior_opener(play, self.target, 9., opening=True), 6673)
        self.world.cast.assert_called_once_with(6673)
        self.assertNotIn(100, play.spell_cd)

    def test_warrior_reads_both_openers_recovery_before_approaching(self):
        w, play = self.world, self.play
        play.char_class, play.known_spells = 1, {100, 6673}
        w.client_catalog.spell_cooldown_category = {6673: 1261}.get
        until = time.monotonic() + 10
        play.combat.history[w.char_guid] = {100: Cooldown(0, 0, until, 0)}
        play.combat.spell_estimates[w.char_guid] = {469: Cooldown(0, 1261, 0, until)}
        self.assertIsNone(rotation.warrior_opener(play, self.target, 15., opening=True))
        w.cast.assert_not_called()
        play.combat.history[w.char_guid].clear()
        play.face, w.pump = Mock(), Mock()
        self.assertEqual(rotation.warrior_opener(play, self.target, 15., opening=True), 100)
        self.assertIsNone(rotation.warrior_opener(play, self.target, 15., opening=True))
        w.cast.assert_called_once_with(100, self.target.guid)
        self.assertGreater(play.spell_cd[100], time.time() + 19)
        play.combat.spell_estimates.clear()
        self.assertIsNone(rotation.warrior_opener(play, self.target, 3., opening=False))
        self.assertEqual(rotation.warrior_opener(play, self.target, 3., opening=True), 6673)

    def test_global_recovery_only_defers_actions_in_the_same_group(self):
        play, w = self.play, self.world
        play.char_class, play.known_spells = 1, {6343, 78, 6673}
        play.me().fields[cli.UF_UNIT_POWER] = 310
        play.attackers = lambda: [self.target, self.focus]
        w.client_catalog.spell_global_category = {6343: 133, 6673: 133}.get
        play.combat.global_cooldowns[w.char_guid] = {133: (469, time.monotonic() + 1.5)}
        self.assertIsNone(rotation.warrior_opener(play, self.target, 3., opening=True))
        result = self.preview()
        self.assertEqual(result["actions"][0]["reason"], "global_cooldown")
        self.assertTrue(0 < result["actions"][0]["remaining_ms"] <= 1500)
        self.assertEqual(result["selected_spell_id"], 78)
        self.assertEqual(play.rotation_step(self.target, 3.), ("cast", 78))
        w.cast.assert_called_once_with(78, self.target.guid)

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

import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import TrackedObject
from wowcli.gameplay import specializations, talents
from wowcli.gameplay.casting import CastConfirmation


class SpecializationTests(unittest.TestCase):
    def setUp(self):
        self.level, self.loot = 1, 2
        self.player = TrackedObject(guid=1, typeid=4)
        self.player.fields[self.level] = 20
        self.choices = [{"id": 71, "tab": 0, "name": "Arms", "role": "damage"},
                        {"id": 73, "tab": 2, "name": "Protection", "role": "tank"}]
        self.world = SimpleNamespace(
            client_catalog=SimpleNamespace(specialization_choices=lambda _: self.choices),
            play=SimpleNamespace(me=lambda: self.player, talent_layout=self.layout(0),
                                 known_spells={100}, char_class=1, _wait=lambda done, timeout: done()),
            send_packet=Mock(), pump=Mock(), emit=Mock(),
        )

    @staticmethod
    def layout(spec):
        return talents.TalentLayout(0, (talents.TalentGroup(spec, (), (0,) * 6),))

    def command(self, verb, *args):
        specializations.execute(self.world, self.level, self.loot, verb, args)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_primary_uses_tab_and_requires_the_observed_specialization(self):
        self.assertEqual(self.command("spec-select", "Protection")["status"], "unconfirmed")
        self.world.send_packet.assert_called_once_with(specializations.SELECT_PRIMARY, struct.pack("<I", 2))

        def realm_reply(*args):
            self.world.play.talent_layout = self.layout(73)
            self.world.play.known_spells.add(23922)

        self.world.send_packet.side_effect = realm_reply
        result = self.command("spec-select", "73")
        self.assertEqual((result["status"], result["active_id"], result["learned_spell_ids"]),
                         ("selected", 73, [23922]))

    def test_primary_does_not_request_locked_or_already_assigned_groups(self):
        self.player.fields[self.level] = 5
        self.assertEqual(self.command("spec-select", "Arms")["status"], "locked")
        self.player.fields[self.level] = 20
        self.world.play.talent_layout = self.layout(71)
        self.assertEqual(self.command("spec-select", "71")["status"], "already_selected")
        self.assertEqual(self.command("spec-select", "Protection")["status"], "trainer_required")
        self.world.send_packet.assert_not_called()

    def test_loot_preference_uses_spec_id_and_can_follow_current_combat_spec(self):
        self.world.play.talent_layout = self.layout(71)

        def realm_reply(opcode, body):
            self.assertEqual(opcode, specializations.SET_LOOT_SPECIALIZATION)
            self.player.fields[self.loot], = struct.unpack("<I", body)

        self.world.send_packet.side_effect = realm_reply
        override = self.command("loot-spec", "Protection")
        self.assertEqual((override["status"], override["mode"], override["effective_id"]), ("selected", "fixed", 73))
        self.assertEqual(self.command("specializations")["active_id"], 71)
        follow = self.command("loot-spec", "current")
        self.assertEqual((follow["status"], follow["mode"], follow["effective_id"]), ("selected", "current", 71))

    def dual(self):
        self.groups = (self.layout(71).groups[0], self.layout(73).groups[0])
        play = self.world.play
        play.talent_layout = talents.TalentLayout(0, self.groups)
        play.known_spells.update({12294, 63644, 63645})
        play.spellbook_seen = True
        play.is_dead = play.in_combat = play.on_taxi = lambda: False
        play.vehicle = play.pending_worldport = None
        self.world.wild_battle = SimpleNamespace(active=False)
        self.world.player_actions = SimpleNamespace(buttons={99: (12294, 0)}, state=1)
        self.world.casts = CastConfirmation()
        self.world.cast = Mock()
        return play

    def test_switch_requires_an_unlocked_inactive_group_and_usable_spell(self):
        play = self.dual()
        for args in [(), ("primary", "1"), ("2",), ("73",)]:
            with self.assertRaisesRegex(ValueError, "spec-switch"):
                self.command("spec-switch", *args)
        self.assertEqual(self.command("spec-switch", "0")["status"], "already_active")
        play.in_combat = lambda: True
        self.assertEqual(self.command("spec-switch", "1")["status"], "character_unavailable")
        play.known_spells.remove(63644)
        self.assertEqual(self.command("spec-switch", "secondary")["status"], "spell_unavailable")
        play.talent_layout = self.layout(71)
        self.assertEqual(self.command("spec-switch", "secondary")["status"], "group_locked")
        self.world.cast.assert_not_called()

    def test_switch_waits_for_both_group_and_fresh_action_bar(self):
        play = self.dual()
        bar = self.world.player_actions

        def wait(done, timeout):
            play.talent_layout = talents.TalentLayout(1, self.groups)
            self.assertFalse(done())  # An earlier switch left bar.state at 1.
            bar.buttons, bar.state = None, 2
            self.assertFalse(done())
            play.known_spells.remove(12294)
            play.known_spells.add(23922)
            bar.buttons, bar.state = {}, 1
            return done()

        play._wait = wait
        result = self.command("spec-switch", "secondary")
        self.world.cast.assert_called_once_with(63644, sequence=2)
        self.assertEqual((result["status"], result["active_group"], result["active_id"]), ("switched", 1, 73))
        self.assertTrue(result["action_bar_refreshed"])
        self.assertEqual((result["learned_spell_ids"], result["removed_spell_ids"]), ([23922], [12294]))

        play._wait = lambda done, timeout: done()
        result = self.command("spec-switch", "primary")
        self.world.cast.assert_called_with(63645, sequence=3)
        self.assertEqual(result["status"], "unconfirmed")
        self.assertFalse(result["action_bar_refreshed"])

    def test_switch_rejection_reports_reason_and_actual_group(self):
        self.dual()

        def reject(spell, *, sequence):
            self.world.casts.receive_failure(struct.pack("<IIB", spell, 42, sequence))

        self.world.cast.side_effect = reject
        result = self.command("spec-switch", "1")
        self.assertEqual((result["status"], result["cast"]["reason"], result["active_group"]), ("rejected", 42, 0))

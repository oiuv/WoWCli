import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import TrackedObject
from wowcli.gameplay import specializations, talents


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

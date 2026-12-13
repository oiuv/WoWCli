import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import targeting


ME, ALLY, NPC = cli.player_guid(3), cli.player_guid(5), 0xF130000001000007
FIELD = cli.UF_UNIT_TARGET


class TargetingTests(unittest.TestCase):
    def setUp(self):
        w = cli.WorldClient.__new__(cli.WorldClient)
        w.char_guid, w.char_name, w.pos = ME, "Kargan", (0, 0, 0)
        w.group_members = {"gorvash": ALLY}
        w.social = SimpleNamespace(names={ALLY: "Gorvash"})
        w.play = SimpleNamespace(objs={g: cli.TrackedObject(g, 4 if g != NPC else 3) for g in (ME, ALLY, NPC)},
                                 _wait=lambda condition, timeout: condition())
        w.play.objs[NPC].pos = (3, 4, 0)
        w.set_selection, w.emit = Mock(), Mock()
        self.world = w

    def select(self, guid, target):
        self.world.play.objs[guid].fields.update({FIELD: target & 0xFFFFFFFF, FIELD + 1: target >> 32})

    def run_command(self, line):
        command, *args = line.split()
        targeting.execute(self.world, FIELD, command, args)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_assist_copies_the_visible_target_once_and_never_starts_an_attack(self):
        self.select(ALLY, NPC)
        self.select(NPC, ALLY)
        self.world.set_selection.side_effect = lambda guid: self.select(ME, guid)
        for arg in ("Gorvash", str(ALLY), "5"):
            view = self.run_command("target-state " + arg)
            self.assertEqual(view["source_guid"], str(ALLY))
            self.assertEqual(view["target"]["target_guid"], str(ALLY))
            self.assertEqual(view["target"]["distance"], 5)
        self.world.set_selection.assert_not_called()
        self.assertEqual(self.run_command("assist Gorvash")["status"], "selected")
        self.assertEqual(self.run_command("assist 5")["status"], "unchanged")
        self.world.set_selection.assert_called_once_with(NPC)
        self.assertEqual(self.run_command("assist")["target"]["guid"], str(ALLY))
        self.assertEqual(self.run_command("target clear")["status"], "cleared")
        self.assertEqual(self.run_command("target-state")["status"], "no_target")

    def test_hidden_or_missing_targets_keep_the_selection(self):
        self.assertEqual(self.run_command("assist")["status"], "no_source")
        self.select(ME, ALLY)
        for arg, reason in (("Missing", "unknown_source"), ("7", "source_not_visible"), ("5", "no_target")):
            self.assertEqual(self.run_command("assist " + arg)["status"], reason)
        self.select(ALLY, 123)
        self.assertEqual(self.run_command("assist")["status"], "target_not_visible")
        self.assertEqual(self.run_command("target-state 5")["target"], {"guid": "123", "visible": False})
        self.assertEqual(self.run_command("target-state")["target"]["guid"], str(ALLY))
        self.world.set_selection.assert_not_called()

    def test_confirmation_uses_the_local_selection_field(self):
        self.select(ALLY, NPC)
        for text in ("target self", "target Gorvash", "target " + str(NPC), "assist Gorvash"):
            result = self.run_command(text)
            self.assertTrue(result["request_sent"])
            self.assertEqual(result["status"], "unconfirmed")
            self.assertIsNone(result["target"])
        self.world.set_selection.assert_called_with(NPC)
        self.assertEqual(self.run_command("target Missing")["status"], "unknown_target")
        for bad in ("target", "assist 3 4", "target-state 2 3", "target -1", "target " + str(1 << 64)):
            with self.assertRaises(ValueError):
                self.run_command(bad)

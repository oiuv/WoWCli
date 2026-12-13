import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import run_verb
from wowcli.gameplay import party


class LootMethodTests(unittest.TestCase):
    def setUp(self):
        self.party = party.Party()
        self.group = {"guid": "40", "leader_guid": "10", "loot_method": 1,
                      "looter_guid": "10", "loot_threshold": 3,
                      "members": [{"name": "Aldric", "guid": "10"}, {"name": "Selia", "guid": "20"}]}
        self.party.rosters[0] = self.group
        self.world = SimpleNamespace(char_guid=10, party=self.party, group_loot_method=Mock(), emit=Mock(),
                                     play=SimpleNamespace(_wait=Mock(side_effect=lambda check, _: check())))

    def command(self, options=""):
        run_verb(self.world, None, "loot-method " + options, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("loot_method",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_read_only_and_redundant_commands_do_not_send(self):
        result = self.command()
        self.assertEqual(result, self.command("status"))
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["current"]["method"], "roundrobin")
        self.assertEqual(result["current"]["threshold"], "rare")
        self.assertIsNone(result["current"]["master_guid"])
        self.assertEqual(self.command("roundrobin")["status"], "unchanged")
        self.assertEqual(self.command("threshold=rare")["status"], "unchanged")
        self.world.group_loot_method.assert_not_called()

    def test_mistakes_never_change_loot_rules(self):
        for options in ("gruop", "group Aldric", "master", "master threshold=3", "group threshold=8",
                        "threshold=2 threshold=4", "master Aldric threshold=", "status threshold=rare"):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.command(options)
        self.assertEqual(self.command("master 30")["status"], "unknown_member")
        self.group["loot_threshold"] = None
        self.assertEqual(self.command("group")["status"], "settings_unknown")
        self.assertIsNone(self.command()["current"]["threshold"])
        self.world.char_guid = 20
        self.assertEqual(self.command("group")["status"], "not_leader")
        self.party.rosters.clear()
        self.assertEqual(self.command()["status"], "not_grouped")
        self.world.group_loot_method.assert_not_called()

    def test_preserve_master_or_threshold_and_clear_master_for_other_methods(self):
        def reply(method, master, threshold):
            self.party.rosters[0] = dict(self.group, loot_method=method, loot_threshold=threshold,
                                         looter_guid=str(master) if master else None)
        self.world.group_loot_method.side_effect = reply
        result = self.command("master SELIA")
        self.world.group_loot_method.assert_called_with(2, 20, 3)
        self.assertEqual(result["status"], "changed")
        self.assertEqual(result["current"]["master_name"], "Selia")
        self.assertEqual(result["current"], result["requested"])
        self.assertFalse(self.command("master 20")["request_sent"])
        self.assertEqual(self.command("threshold=epic")["status"], "changed")
        self.world.group_loot_method.assert_called_with(2, 20, 4)
        self.assertEqual(self.command("group threshold=0")["status"], "changed")
        self.world.group_loot_method.assert_called_with(3, 0, 0)

    def test_only_the_expected_update_for_this_group_confirms(self):
        self.assertEqual(self.command("needbeforegreed")["status"], "unconfirmed")
        for changes, status in (({"loot_method": 2, "looter_guid": "10"}, "unconfirmed"),
                                ({"loot_method": 2, "looter_guid": "20", "loot_threshold": 2}, "unconfirmed"),
                                ({"guid": "41", "loot_method": 2, "looter_guid": "20"}, "group_changed")):
            self.party.rosters[0] = self.group
            self.world.group_loot_method.side_effect = lambda *_: self.party.rosters.update({0: dict(self.group, **changes)})
            result = self.command("master 20")
            self.assertTrue(result["request_sent"])
            self.assertEqual(result["status"], status)
        self.world.group_loot_method.side_effect = lambda *_: self.party.rosters.clear()
        self.assertEqual(self.command("freeforall")["status"], "group_changed")

import unittest
from unittest.mock import Mock, patch

from wowcli import cli, command_help
from wowcli.gameplay import unit_references


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.world = w = cli.WorldClient.__new__(cli.WorldClient)
        w.char_guid, w.leader_guid = cli.player_guid(3), cli.player_guid(4)
        self.npc, self.pet = 0xF130000001000007, 0xF140000002000009
        w.group_members, w.play = {}, Mock()
        w.play.objs = {g: cli.TrackedObject(g, kind) for g, kind in
                       ((w.char_guid, 4), (w.leader_guid, 4), (self.npc, 3), (self.pet, 3))}
        self.select(w.char_guid, w.leader_guid)
        self.select(w.leader_guid, self.npc)
        self.select(w.char_guid, self.pet, cli.UF_UNIT_SUMMON)
        w.cast, w.attack, w.emit, w.casts = Mock(), Mock(), Mock(), Mock()

    def select(self, source, guid, field=cli.UF_UNIT_TARGET):
        self.world.play.objs[source].fields.update({field: guid & 0xFFFFFFFF, field + 1: guid >> 32})

    def run_command(self, command):
        cli.run_verb(self.world, None, command, strict=True)

    def test_references_follow_selection_changes_and_preserve_non_target_arguments(self):
        w = self.world
        self.run_command("cast-confirm 123 @targettarget timeout=3")
        w.casts.execute.assert_called_once_with(w, ["123", str(self.npc), "timeout=3"])
        self.run_command("cast 111 @self")
        w.cast.assert_called_once_with(111, w.char_guid)
        self.run_command("attack @targettarget")
        w.attack.assert_called_once_with(self.npc)
        self.run_command("cast 222 @pet")
        w.cast.assert_called_with(222, self.pet)
        self.run_command("cast 333 @LEADER")
        w.cast.assert_called_with(333, w.leader_guid)
        self.select(w.char_guid, self.npc)
        self.run_command("cast 444 @target")
        w.cast.assert_called_with(444, self.npc)
        self.run_command("cast 555")
        w.cast.assert_called_with(555, None)

    def test_gone_or_invalid_references_never_fall_back_to_an_untargeted_cast(self):
        self.world.play.objs.pop(self.npc)
        with patch.object(cli, "log"):
            for line in ("cast 222 @targettarget", "cast 222 @other", "cast 222 Unknown",
                         "cast 222 @self item=1", "cast @self", "cast-confirm 111 @targettarget"):
                with self.assertRaises(ValueError):
                    self.run_command(line)
        self.select(self.world.char_guid, 0)
        with self.assertRaises(ValueError):
            self.run_command("attack @target")
        self.world.attack.assert_not_called()
        self.world.cast.assert_not_called()
        self.world.casts.execute.assert_not_called()

    def test_lookup_lists_only_commands_accepting_unit_references(self):
        reply = command_help.lookup(["@target"])
        verbs = {row.split()[0] for rows in reply["commands"].values() for row in rows}
        self.assertEqual(verbs, set(unit_references.COMMANDS))
        self.assertIn("@pet", command_help.lookup(["cast-confirm"])["target_references"])
        self.assertNotIn("target_references", command_help.lookup(["say"]))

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

    def test_moving_cast_resolves_its_target_slot(self):
        world = self.world
        with patch.object(cli, "nav_module", return_value=None), patch.object(cli.cast_move, "execute") as execute:
            self.run_command("cast-move 331 left 18 @self preview=1")
            args = ["331", "left", "18", str(world.char_guid)]
            execute.assert_called_once_with(world, None, [*args, "preview=1"], args, {"preview": "1"})

    def test_grips_resolve_the_live_target_and_party_anchor(self):
        w = self.world
        w.party = cli.party.Party()
        w.party.rosters[0] = {"raid": False, "members": [
            {"guid": str(w.leader_guid), "role_names": ["tank"], "online": True},
        ]}
        self.select(w.char_guid, self.npc)
        with patch.object(cli.grip, "execute") as grip:
            self.run_command("death-grip @target preview=1")
            grip.assert_called_with(w, "death-grip", [str(self.npc), "preview=1"],
                                    [str(self.npc)], {"preview": "1"})
            self.run_command("gorefiends-grasp @tank")
            grip.assert_called_with(w, "gorefiends-grasp", [str(w.leader_guid)], [str(w.leader_guid)], {})

    def test_class_area_spells_resolve_the_documented_targets(self):
        w = self.world
        self.select(w.char_guid, self.npc)
        with (patch.object(cli.solar_beam, "execute") as beam,
              patch.object(cli.ring_of_frost, "execute") as ring,
              patch.object(cli.wild_mushroom, "execute") as mushroom):
            self.run_command("solar-beam cast @target if-spell=133")
            self.assertEqual(beam.call_args.args[2], ["cast", str(self.npc)])
            self.assertEqual(beam.call_args.args[3], {"if-spell": "133"})
            self.run_command("ring-of-frost place on=@target preview=1")
            self.assertEqual(ring.call_args.args[2], ["place"])
            self.assertEqual(ring.call_args.args[3], {"on": str(self.npc), "preview": "1"})
            self.run_command("wild-mushroom plant @self")
            self.assertEqual(mushroom.call_args.args[2], ["plant", str(w.char_guid)])
            with self.assertRaisesRegex(ValueError, "expected one on="):
                self.run_command("ring-of-frost place on=@self on=@target")

    def test_warlock_spells_resolve_the_documented_target_positions(self):
        self.select(self.world.char_guid, self.npc)
        with (patch.object(cli.shadowburn, "execute") as shadowburn,
              patch.object(cli.havoc, "execute") as havoc):
            self.run_command("shadowburn @target preview=1")
            self.assertEqual(shadowburn.call_args.args[2], [str(self.npc)])
            self.run_command("havoc mark @target preview=1")
            self.assertEqual(havoc.call_args.args[2], ["mark", str(self.npc)])
            self.run_command("havoc strike 17877 @target timeout=6")
            self.assertEqual(havoc.call_args.args[2], ["strike", "17877", str(self.npc)])
            self.assertEqual(havoc.call_args.args[3], {"timeout": "6"})
        with patch.object(cli.brimstone, "execute") as brimstone:
            self.run_command("fire-and-brimstone cast 17962 @target preview=1")
            self.assertEqual(brimstone.call_args.args[2], ["cast", "17962", str(self.npc)])
            self.assertEqual(brimstone.call_args.args[3], {"preview": "1"})

    def test_soul_swap_resolves_both_unit_positions(self):
        self.world.unit_focus_guid = self.npc
        self.world.play.soul_swap = Mock()
        self.select(self.world.char_guid, self.pet)
        self.run_command("soul-swap copy @focus @target preview=1")
        execute = self.world.play.soul_swap.execute
        self.assertEqual(execute.call_args.args[2], ["copy", str(self.npc), str(self.pet)])
        self.assertEqual(execute.call_args.args[3], {"preview": "1"})

    def test_pet_target_tracks_pet_selection_independently(self):
        w = self.world
        self.select(self.pet, self.npc)
        self.run_command("cast-confirm 123 @pettarget")
        w.casts.execute.assert_called_once_with(w, ["123", str(self.npc)])
        self.select(self.pet, w.char_guid)
        self.run_command("cast 123 @pettarget")
        w.cast.assert_called_once_with(123, w.char_guid)
        self.select(self.pet, 0)
        with self.assertRaisesRegex(ValueError, "@pettarget"):
            self.run_command("attack @pettarget")
        w.attack.assert_not_called()

    def test_vehicle_requires_boarding_and_current_visibility(self):
        w = self.world
        w.play.vehicle_guid = self.npc
        w.play.vehicle = False
        with self.assertRaisesRegex(ValueError, "@vehicle"):
            self.run_command("cast 123 @vehicle")
        w.play.vehicle = True
        w.play.vehicle_control_guid = None
        self.run_command("cast 123 @vehicle")
        w.cast.assert_called_once_with(123, self.npc)
        w.play.objs.pop(self.npc)
        with self.assertRaisesRegex(ValueError, "@vehicle"):
            self.run_command("cast 123 @vehicle")
        self.assertEqual(w.cast.call_count, 1)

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

    def test_focus_does_not_follow_a_change_of_selection(self):
        w = self.world
        w.pos, w.social = None, Mock()
        w.social.names = {w.leader_guid: "Seryne"}
        self.run_command("focus @target")
        self.select(w.char_guid, self.pet)
        self.run_command("cast 111 @focus")
        w.cast.assert_called_once_with(111, w.leader_guid)
        self.run_command("cast 112 @focustarget")
        w.cast.assert_called_with(112, self.npc)
        self.select(w.leader_guid, self.pet)
        self.run_command("cast 113 @focustarget")
        w.cast.assert_called_with(113, self.pet)
        w.play.objs.pop(w.leader_guid)
        with self.assertRaisesRegex(ValueError, "@focus"):
            self.run_command("cast 114 @focus")
        self.run_command("focus clear")
        with self.assertRaisesRegex(ValueError, "@focustarget"):
            self.run_command("cast 115 @focustarget")
        self.assertEqual(w.cast.call_count, 3)

    def test_party_order_skips_self_and_keeps_offline_slots(self):
        w = self.world
        w.party = cli.party.Party()
        away = {"guid": "12", "role_names": [], "online": False}
        me = {"guid": str(w.char_guid), "role_names": ["healer"], "online": True}
        tank = {"guid": str(w.leader_guid), "role_names": ["leader", "tank"], "online": True}
        w.party.rosters[0] = {"raid": False, "members": [away, me, tank]}
        self.run_command("cast 111 @PARTY2")
        w.cast.assert_called_with(111, w.leader_guid)
        self.run_command("cast 222 @healer")
        w.cast.assert_called_with(222, w.char_guid)
        self.run_command("cast 333 @Tank")
        w.cast.assert_called_with(333, w.leader_guid)
        with self.assertRaisesRegex(ValueError, "offline"):
            self.run_command("cast 444 @party1")
        with self.assertRaisesRegex(ValueError, "@party3"):
            self.run_command("cast 444 @party3")
        away["online"] = True
        with self.assertRaisesRegex(ValueError, "visible"):
            self.run_command("cast 444 @party1")
        w.party.rosters[0]["members"].remove(away)
        self.run_command("cast 444 @party1")
        w.cast.assert_called_with(444, w.leader_guid)
        self.assertEqual(w.cast.call_count, 4)

    def test_only_unique_roles_in_the_active_roster_can_be_used(self):
        w = self.world
        w.party = cli.party.Party()
        me = {"guid": str(w.char_guid), "role_names": ["tank"], "online": True}
        other = {"guid": str(w.leader_guid), "role_names": ["tank"], "online": False}
        w.party.rosters[0] = {"raid": False, "members": [me]}
        w.party.rosters[1] = {"raid": True, "members": [other, me]}
        for ref in ("@tank", "@healer", "@party1"):
            with self.assertRaisesRegex(ValueError, ref):
                self.run_command("cast 123 " + ref)
        other.update(role_names=["healer", "dps"], online=True)
        with self.assertRaisesRegex(ValueError, "@healer"):
            self.run_command("cast 123 @healer")
        w.cast.assert_not_called()
        other["role_names"] = ["healer"]
        self.run_command("cast 123 @healer")
        w.cast.assert_called_once_with(123, w.leader_guid)
        w.party.rosters.clear()
        with self.assertRaisesRegex(ValueError, "requires a group"):
            self.run_command("cast 123 @healer")
        self.assertEqual(w.cast.call_count, 1)

    def test_lookup_lists_only_commands_accepting_unit_references(self):
        reply = command_help.lookup(["@target"])
        verbs = {row.split()[0] for rows in reply["commands"].values() for row in rows}
        self.assertEqual(verbs, set(unit_references.COMMANDS))
        for ref in ("@pet", "@pettarget", "@vehicle", "@tank", "@healer", "@party1", "@party4"):
            self.assertIn(ref, command_help.lookup(["cast-confirm"])["target_references"])
            self.assertIn("follow-member", {line.split()[0] for lines in command_help.lookup([ref])["commands"].values()
                                            for line in lines})
        self.assertNotIn("target_references", command_help.lookup(["say"]))

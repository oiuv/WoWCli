import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import combat_log, group_combat


class GroupCombatTests(unittest.TestCase):
    def setUp(self):
        self.world = w = cli.WorldClient.__new__(cli.WorldClient)
        w.char_guid = cli.player_guid(1)
        w.pos, w.emit, w.send_packet = (0, 0, 0), Mock(), Mock()
        w.combat_log = combat_log.CombatLog()
        w.play = SimpleNamespace(objs={})
        w.party = SimpleNamespace(group={"guid": "900", "members": []})
        self.me = self.member(1, "Paladin", 900, 1000, (50, 0, 0))
        self.ally = self.member(2, "Tank", 500, 1000, (3, 4, 0))
        self.remote = self.member(3, "Away", 100, 300, None)
        del w.play.objs[self.remote.guid]

    def member(self, number, name, hp, maximum, pos):
        guid = cli.player_guid(number)
        player = cli.TrackedObject(guid, 4)
        player.pos = pos
        player.fields.update({cli.UF_UNIT_HEALTH: hp, cli.UF_UNIT_MAX_HEALTH: maximum})
        self.world.play.objs[guid] = player
        self.world.party.group["members"].append({"guid": str(guid), "name": name, "role_names": [],
                                                  "subgroup_number": 1, "online": True})
        return player

    def read(self, *args):
        cli.run_verb(self.world, None, " ".join(("group-combat", *args)), strict=True)
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.world.emit.call_args.args, ("group_combat",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_group_snapshot_respects_visibility_actual_health_and_selection(self):
        me = self.me.guid
        self.ally.fields.update({cli.UF_UNIT_TARGET: me & 0xFFFFFFFF, cli.UF_UNIT_TARGET + 1: me >> 32,
                                 cli.UF_UNIT_FLAGS: cli.UNIT_FLAG_IN_COMBAT})
        a, b, c = self.read()["members"]
        self.assertEqual((a["self"], a["distance"], a["health_pct"]), (True, 0, 90))
        self.assertEqual((b["distance"], b["missing_health"], b["health_pct"]), (5, 500, 50))
        self.assertTrue(b["in_combat"])
        self.assertEqual(b["target_guid"], str(me))
        self.assertEqual(b["recent"]["damage_sources"], [])
        self.assertFalse(c["visible"])
        self.assertNotIn("health", c)
        self.assertEqual(self.read("range=4")["members"], [a])
        self.assertEqual(self.read("injured", "range=5")["members"], [b, a])

    def test_injured_excludes_dead_ghost_full_unknown_offline_and_unlocated_members(self):
        self.member(4, "Dead", 0, 100, (0, 0, 0))
        ghost = self.member(5, "Ghost", 1, 100, (0, 0, 0))
        ghost.fields[cli.UF_PLAYER_FLAGS] = cli.PLAYER_FLAGS_GHOST
        self.member(6, "Full", 100, 100, (0, 0, 0))
        self.member(7, "Unknown", 0, 0, (0, 0, 0))
        self.member(8, "Unlocated", 2, 100, None)
        self.member(9, "Offline", 20, 100, (0, 0, 0))
        self.world.party.group["members"][-1]["online"] = False
        rows = self.read("injured", "range=20")["members"]
        self.assertEqual([row["name"] for row in rows], ["Tank", "Paladin"])
        self.assertEqual(self.read("injured")["members"][0]["name"], "Unlocated")

    def test_group_references_are_assigned_before_filtering(self):
        group = self.world.party.group
        me, tank, remote = group["members"]
        me["role_names"] = ["healer"]
        tank["role_names"] = ["tank"]
        group["members"] = [remote, me, tank]
        a, b, c = self.read()["members"]
        self.assertEqual(a["group_references"], [])
        self.assertEqual(b["group_references"], ["@healer"])
        self.assertEqual(c["group_references"], ["@party2", "@tank"])
        remote["role_names"] = ["tank"]
        self.assertEqual(self.read("injured", "range=5")["members"][0]["group_references"], ["@party2"])
        group["raid"] = True
        self.assertEqual(self.read("injured")["members"][0]["group_references"], [])

    def test_only_recent_effective_health_changes_are_counted(self):
        w = self.world
        log = w.combat_log
        with patch.object(group_combat.time, "monotonic", return_value=log.started + 1):
            log.record(w, 42, self.ally.guid, {"type": "damage", "effective_amount": 999})
        with patch.object(group_combat.time, "monotonic", return_value=log.started + 7):
            for amount in (25, 50):
                log.record(w, 41, self.ally.guid, {"type": "damage", "effective_amount": amount})
            log.record(w, 40, self.ally.guid, {"type": "damage", "effective_amount": 0})
            log.record(w, self.me.guid, self.ally.guid, {"type": "heal", "effective_amount": 11})
            log.record(w, self.me.guid, self.ally.guid, {"type": "summon"})
            recent = self.read()["members"][1]["recent"]
        self.assertEqual(recent, {"damage": 75, "damage_sources": ["41"], "healing": 11})

    def test_solo_and_invalid_filters(self):
        self.world.party.group = None
        self.assertEqual(self.read()["status"], "not_grouped")
        for line in ("range=0", "range=nan", "range=inf", "range=5 range=8", "injured injured", "abc"):
            with self.assertRaises(ValueError):
                self.read(line)

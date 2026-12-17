import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import instance_regroup, places, play_notes, quest_focus
from wowcli.gameplay.pets import collection_gaps


class ContinuityTests(unittest.TestCase):
    def test_quest_focus_reads_live_status_across_sessions_and_does_not_cross_characters(self):
        with tempfile.TemporaryDirectory() as folder:
            cli = SimpleNamespace(host="localhost", auth_port=3724, world_port=8085, realm=1,
                                  play_notes=Path(folder) / "play.sqlite")
            world = SimpleNamespace(char_guid=55, play=SimpleNamespace(me=Mock(return_value=object())), emit=Mock())
            with patch.object(quest_focus, "report", return_value={"quest": 62, "title": "Mine",
                                                                  "quest_status": "incomplete"}) as report:
                quest_focus.execute(world, None, cli, ["set", "62"])
                report.return_value = {"quest": 62, "title": "Mine", "quest_status": "complete"}
                with patch.object(quest_focus, "emit_data") as emit:
                    quest_focus.execute(world, None, cli, ["show"])
                    self.assertEqual(emit.call_args.args[2]["quest_status"], "complete")
                    world.char_guid = 56
                    quest_focus.execute(world, None, cli, ["show"])
                    self.assertEqual(emit.call_args.args[2], {"status": "not_set"})
            world.char_guid = 55
            self.assertEqual(play_notes.access(world, cli, "quest-focus", "show", "quest-focus")["slots"], {"quest": 62})

    def test_place_cross_map_go_defaults_to_read_only_route(self):
        world = SimpleNamespace(map_id=0, emit=Mock())
        dispatch = Mock()
        with patch.object(places.play_notes, "access", return_value={
                "status": "ok", "name": "Camp", "slots": {"map_id": 1, "position": [2, 3, 4]}}):
            places.execute(world, None, 'place go "Camp"', dispatch)
            dispatch.assert_called_once_with("travel-route 1 2,3,4")

    def test_pet_collection_quality_distinguishes_an_empty_collection(self):
        self.assertEqual(collection_gaps.state(0, None, True), "missing")
        self.assertEqual(collection_gaps.state(1, 0, True), "upgrade")
        self.assertEqual(collection_gaps.state(2, 3, True), "blue")
        self.assertEqual(collection_gaps.state(1, 1, False), "owned")

    def test_regroup_requires_living_group_members_and_current_boss_state(self):
        leader = {"guid": "1", "name": "Hero", "role_names": [], "online": True}
        bot = {"guid": "2", "name": "Bot", "role_names": [], "online": True}
        unit = SimpleNamespace(kind="player", position=lambda: (1, 0, 0), unit_flags=0,
                               is_ghost=lambda: False, alive=lambda: True, max_health=100)
        play = SimpleNamespace(me=lambda: unit, pending_worldport=None, objs={2: unit},
                               death=SimpleNamespace(state=lambda _: "alive"))
        encounter = SimpleNamespace(active={}, last_update=None, attempts=SimpleNamespace(closed=[]))
        world = SimpleNamespace(char_guid=1, char_name="Hero", play=play, map_id=1004, pos=(0, 0, 0),
                                party=SimpleNamespace(group={"guid": "7", "members": [leader, bot]}),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"instance_type": 1}),
                                instance_encounters=encounter, quest_discovery=SimpleNamespace(creatures={}))
        with patch.object(instance_regroup.playerbots, "roster_report", return_value={
                "status": "ok", "bots": [{"guid": "2", "in_group": True}]}):
            result = instance_regroup.report(world, 0x80000, [])
            self.assertEqual(result["status"], "regrouped")
            self.assertTrue(result["members"][1]["playerbot"])
            encounter.active["9"] = {"event": "engaged"}
            self.assertEqual(instance_regroup.report(world, 0x80000, [])["status"], "recovering")
            unit.is_ghost = lambda: True
            result = instance_regroup.report(world, 0x80000, [])
            self.assertEqual(result["members"][1]["life"], "ghost")

    def test_remote_same_map_does_not_establish_same_instance_or_distance(self):
        member = {"guid": "3"}
        stats = SimpleNamespace(query=Mock(return_value={"status": "online", "dead": False,
                                                          "ghost": True, "area_id": 44}))
        world = SimpleNamespace(party=SimpleNamespace(stats=stats),
                                client_catalog=SimpleNamespace(lookup=Mock(return_value={"map": 1004})))
        with patch.object(instance_regroup.time, "monotonic", return_value=1):
            report = instance_regroup._remote(world, {"distance": None}, member, 1004, 6)
        self.assertEqual((report["life"], report["presence"], report["distance"]),
                         ("ghost", "same_map_unverified", None))


if __name__ == "__main__":
    unittest.main()

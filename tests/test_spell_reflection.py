import json
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameplay import combat_log, spell_reflection
from wowcli.gameplay.spell_results import miss_details


class ReflectionTests(unittest.TestCase):
    def setUp(self):
        player = SimpleNamespace(me=Mock(), pending_worldport=None, is_dead=lambda: False, on_taxi=lambda: False,
                                 spellbook_seen=True, known_spells={23920, 114028}, objs={},
                                 cast_control=SimpleNamespace(active=None), spell_equipment=Mock(return_value={}),
                                 combat=SimpleNamespace(auras={}, blocking_cooldown=Mock(return_value=None)),
                                 _wait=lambda condition, timeout, **_: condition())
        player.objs = {guid: SimpleNamespace(kind="player", entry=0) for guid in (10, 11, 12)}
        self.world = SimpleNamespace(char_guid=10, char_name="Warrior", map_id=0, pos=(0, 0, 0),
                                     party=SimpleNamespace(group={"members": [
                                         {"guid": "11", "name": "Priest", "online": True},
                                         {"guid": "12", "name": "Mage", "online": True},
                                     ]}), play=player, combat_log=combat_log.CombatLog(), emit=Mock(),
                                     casts=Mock(), resolve_target=lambda token: int(token), client_catalog=Mock(lookup=lambda *_: None))

    def call(self, *args):
        positional = [arg for arg in args if "=" not in arg]
        options = dict(arg.split("=", 1) for arg in args if "=" in arg)
        spell_reflection.execute(self.world, args, positional, options)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_incoming_reflection_records_original_direction_and_return_miss(self):
        self.world.combat_log.observe_cast_outcomes(self.world, {
            "caster_guid": "50", "spell_id": 20823, "cast_sequence": 0, "server_time_ms": 345,
            "misses": [miss_details(10, 11, 2), miss_details(11, 7, None)],
        })
        row, = self.world.combat_log.events
        self.assertEqual((row["type"], row["source_guid"], row["target_guid"]), ("reflect", "50", "10"))
        self.assertEqual((row["reflected_result"], row["reflected_result_name"]), (2, "RESIST"))

    def test_group_only_reports_new_auras_and_reflections_on_confirmed_recipients(self):
        player = self.world.play
        aura = {"spell_id": 114028, "caster_guid": "10", "remaining_ms": 5000}
        player.combat.auras[12] = {1: (monotonic(), aura)}
        self.world.combat_log.record(self.world, 50, 11, {"type": "reflect", "spell_id": 20823})
        self.assertEqual(self.call("group", "preview=1")["status"], "ready")
        self.world.casts.run.assert_not_called()

        def cast(*_, **__):
            for guid in (10, 11):
                player.combat.auras[guid] = {1: (monotonic(), aura)}
            return {"status": "executed", "hits": ["10", "11", "12"]}

        def wait(condition, timeout, **_):
            if timeout == 1:
                self.world.combat_log.record(self.world, 51, 12, {"type": "reflect", "spell_id": 20823})
                self.world.combat_log.record(self.world, 51, 10, {"type": "reflect", "spell_id": 20823})
                self.assertFalse(condition())
                self.world.combat_log.record(self.world, 51, 11, {"type": "reflect", "spell_id": 20822})
            return condition()

        player._wait = wait
        self.world.casts.run.side_effect = cast
        result = self.call("group", "wait=1", "watch=11")
        self.assertEqual(result["status"], "reflected")
        self.assertEqual({row["guid"] for row in result["recipients"]}, {"10", "11"})
        self.assertEqual(result["unconfirmed_guids"], ["12"])
        self.assertEqual(result["watch_target_guid"], "11")
        reflected, = [row for row in result["reflections"] if row["target_guid"] == "11"]
        self.assertEqual((reflected["target_guid"], reflected["spell_id"]), ("11", 20822))

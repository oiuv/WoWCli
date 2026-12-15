import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import ground_healing


class GroundHealingTests(unittest.TestCase):
    def test_observation_uses_cast_boundary_and_totals_repeated_heals(self):
        def heal(sequence, target, effective, overheal, *, source="7", spell=73921):
            return {"type": "heal", "sequence": sequence, "spell_id": spell,
                    "source_guid": source, "target_guid": target,
                    "effective_amount": effective, "overheal": overheal, "absorbed": 0}

        # An old tick can arrive while the next Rain is casting.
        log = SimpleNamespace(events=[heal(3, "20", 50, 0)], sequence=3)

        def pump(collect, wait, step):
            self.assertEqual(wait, 5)
            log.events.extend([heal(4, "20", 9, 1), heal(5, "30", 99, 0, source="8")])
            log.sequence = 5
            self.assertFalse(collect())
            log.events.extend([heal(6, "20", 6, 4), heal(7, "30", 0, 10),
                               heal(8, "30", 99, 0, spell=88686)])
            log.sequence = 8
            self.assertFalse(collect())
            self.assertFalse(collect())

        world = SimpleNamespace(combat_log=log, play=SimpleNamespace(_wait=pump))
        heals = ground_healing._observe(world, lambda: True, "7", 73921, 3, 5)
        self.assertEqual([row["sequence"] for row in heals], [4, 6, 7])
        result = ground_healing._summarize(heals)
        self.assertEqual(result["status"], "healed")
        self.assertEqual((result["effective_amount"], result["overheal"]), (15, 15))
        self.assertEqual(result["recipients"], [
            {"guid": "20", "tick_count": 2, "effective_amount": 15, "overheal": 5, "absorbed": 0},
            {"guid": "30", "tick_count": 1, "effective_amount": 0, "overheal": 10, "absorbed": 0},
        ])

    def test_preview_uses_fixed_ground_center_and_does_not_cast(self):
        caster = SimpleNamespace(guid=7, kind="player", position=lambda: (0, 0, 0),
                                 health=100, max_health=100, combat_reach=1.5, alive=lambda: True)
        tank = SimpleNamespace(guid=9, kind="player", position=lambda: (20, 0, 0),
                               health=60, max_health=100, combat_reach=1.5, alive=lambda: True)
        play = SimpleNamespace(me=lambda: caster, pending_worldport=None, is_dead=lambda: False,
                               on_taxi=lambda: False, known_spells={73920}, combat=Mock(), objs={7: caster, 9: tank})
        play.combat.blocking_cooldown.return_value = None
        world = SimpleNamespace(play=play, char_guid=7, char_name="Healer", map_id=0, pos=(0, 0, 0),
                                _mguid=lambda: 7, client_catalog=None, casts=Mock(),
                                party=SimpleNamespace(group={"members": [{"guid": "9", "online": True, "name": "Tank"}]}))
        result = ground_healing._run(world, 73920, None, (24, 0, 0), True, 8, 5)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["center"], (24, 0, 0))
        self.assertEqual([(row["name"], row["missing_health"]) for row in result["candidates"]], [("Tank", 40)])
        self.assertEqual(ground_healing._run(world, 73920, None, (45, 0, 0), False, 8, 5)["status"],
                         "out_of_range")
        world.casts.run.assert_not_called()

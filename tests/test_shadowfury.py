import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import shadowfury


class ShadowfuryTests(unittest.TestCase):
    def test_ground_receipt_separates_fresh_stuns_from_immune_and_unconfirmed_hits(self):
        caster = 1
        player = object()
        units = {guid: SimpleNamespace(kind="unit", entry=94, alive=lambda: True) for guid in (2, 3, 4, 5)}
        combat = Mock()
        combat.blocking_cooldown.return_value = None

        def stun(owner):
            return {"spell_id": shadowfury.SPELL, "caster_guid": str(owner), "remaining_ms": 3000}

        def receive_cast(*args, **kwargs):
            now = time.monotonic()
            combat.auras = {2: {0: (now, stun(caster))}, 3: {0: (now, stun(99))},
                            4: {0: (now - 1, stun(caster))}}
            return {"status": "executed", "hits": ["2", "3", "4", "1"],
                    "misses": [{"guid": "5", "reason_name": "IMMUNE"}]}

        play = SimpleNamespace(me=lambda: player, pending_worldport=None, spellbook_seen=True,
                               known_spells={shadowfury.SPELL}, is_dead=lambda: False, on_taxi=lambda: False,
                               cast_control=SimpleNamespace(active=None), combat=combat, objs=units,
                               _wait=lambda callback, timeout, step: callback())
        world = SimpleNamespace(play=play, pos=(0, 0, 0), map_id=0, char_guid=caster,
                                _mguid=lambda: caster, client_catalog=None, casts=Mock())
        world.casts.run.side_effect = receive_cast
        center = (1, 2, 3)

        result = shadowfury._run(world, False, center, None, False, 5, ())

        world.casts.run.assert_called_once_with(
            world, shadowfury.SPELL, None, 5, destination=center, check_cooldown=True)
        self.assertEqual(result["status"], "partially_stunned")
        self.assertEqual([row["guid"] for row in result["stunned"]], ["2"])
        self.assertEqual(result["unconfirmed_guids"], ["3", "4"])
        self.assertEqual(result["misses"], [{"guid": "5", "reason_name": "IMMUNE"}])

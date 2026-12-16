import time
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import dark_bargain


class DarkBargainTests(unittest.TestCase):
    def test_absorbs_stop_with_shield_and_repayment_requires_own_periodic_spell(self):
        now = time.monotonic()
        shield = (0, now, {"spell_id": dark_bargain.SPELL, "caster_guid": "1", "remaining_ms": 8000})
        debt = {"spell_id": dark_bargain.REPAYMENT, "caster_guid": "1", "remaining_ms": 8000}
        log = SimpleNamespace(started=now - 1, sequence=0, events=deque(maxlen=20))
        play = SimpleNamespace(combat=SimpleNamespace(auras={1: {0: shield[1:]}}), self_aura_observer=None)
        world = SimpleNamespace(play=play, char_guid=1, combat_log=log)

        def event(spell, source, amount, absorbed, method="spell"):
            log.sequence += 1
            log.events.append({"sequence": log.sequence, "type": "damage", "target_guid": "1",
                               "source_guid": source, "spell_id": spell, "method": method, "time_ms": 1100,
                               "amount": amount, "effective_amount": amount, "absorbed": absorbed})

        def wait(collect, timeout, step):
            event(133, "2", 0, 100)
            play.self_aura_observer({})
            play.self_aura_observer({1: (now + 1, debt)})
            event(133, "2", 20, 50)
            event(dark_bargain.REPAYMENT, "2", 40, 0, "periodic")
            event(dark_bargain.REPAYMENT, "1", 25, 0, "periodic")
            play.self_aura_observer({})
            self.assertTrue(collect())

        play._wait = wait
        with patch.object(dark_bargain, "SETTLE_SECONDS", 0):
            result = dark_bargain._observe(world, shield, None, 0, 17, lambda: True)

        self.assertTrue(result["shield_ended"])
        self.assertTrue(result["repayment_aura_observed"])
        self.assertEqual(result["absorbed_during_protection"], 100)
        self.assertEqual(result["repayment_damage_taken"], 25)
        self.assertEqual(result["end_reason"], "repayment_ended")
        self.assertIsNone(play.self_aura_observer)


    def test_status_reads_remaining_cooldown_after_waiting(self):
        caster, player = 1, object()
        aura = {"spell_id": dark_bargain.SPELL, "caster_guid": str(caster), "remaining_ms": 8000}
        slots = {0: (time.monotonic(), aura)}
        remaining = 170000
        play = SimpleNamespace(me=lambda: player, pending_worldport=None, known_spells={dark_bargain.SPELL},
                               combat=SimpleNamespace(auras={caster: slots},
                                                      blocking_cooldown=lambda *a, **k: {"remaining_ms": remaining}))
        world = SimpleNamespace(play=play, char_guid=caster, map_id=0, client_catalog=None,
                                combat_log=SimpleNamespace(sequence=10))

        def finish_wait(*args):
            nonlocal remaining
            slots.clear()
            remaining -= 10000
            return {"end_reason": "repayment_ended"}

        with patch.object(dark_bargain, "_observe", side_effect=finish_wait):
            result = dark_bargain._run(world, True, False, 5, 10)

        self.assertFalse(result["request_sent"])
        self.assertEqual(result["phase"], "inactive")
        self.assertEqual(result["cooldown"]["remaining_ms"], 160000)

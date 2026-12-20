import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import seed_of_corruption as seed
from wowcli.gameplay.combat_log import CombatLog


class SeedOfCorruptionTests(unittest.TestCase):
    @patch.object(seed, "time", SimpleNamespace(monotonic=lambda: 100.0))
    def test_detonation_uses_the_cast_anchor_and_its_receipt_window(self):
        planted = seed.SeedOfCorruption()
        log = CombatLog()
        world = SimpleNamespace(char_guid=7, combat_log=log)
        own = {"spell_id": 27285, "caster_guid": "7", "target_guid": "20", "hits": ["21"], "misses": []}
        planted.observe_cast(world, dict(own, caster_guid="8"))
        self.assertIsNone(planted._latest(20, since=0))
        planted.observe_cast(world, own)
        for target in ("21", "22"):
            log.sequence += 1
            log.events.append({"type": "damage", "method": "spell", "spell_id": 27285, "source_guid": "7",
                               "target_guid": target, "sequence": log.sequence})
        planted.observe_cast(world, dict(own, target_guid="30"))
        log.sequence += 1
        log.events.append(dict(log.events[0], sequence=log.sequence))

        first = planted._latest(20, since=0)
        report = planted._report_detonation(world, first)
        self.assertEqual(report["source_target_guid"], "20")
        self.assertEqual(report["hit_guids"], ["21"])
        self.assertEqual([row["sequence"] for row in report["damage"]], [1])
        self.assertIsNone(planted._latest(20, since=101.0))

    def test_destination_only_detonation_correlates_with_the_removed_seed(self):
        tracker = seed.SeedOfCorruption()
        target = SimpleNamespace(position=lambda: (10, 22, 4))
        world = SimpleNamespace(char_guid=7, combat_log=CombatLog(), play=SimpleNamespace(objs={20: target}))
        cast = {"spell_id": 87385, "caster_guid": "7", "target_guid": "0",
                "destination": {"xyz": (10, 22, 4)}, "hits": ["21"], "misses": []}
        own_seed = {0: (0., {"spell_id": 114790, "caster_guid": "7"})}
        tracker.observe_cast(world, cast)
        self.assertIsNone(tracker._latest(20, since=0))
        tracker.observe_auras(world, 20, own_seed, {})
        detonation = tracker._latest(20, since=0)
        self.assertEqual(detonation.anchor_source, "seed_removal")

    def test_reported_threshold_is_read_from_the_realms_aura_amount(self):
        start = time.monotonic()
        aura = {"remaining_ms": 18000, "effect_mask": 7, "effect_amounts": [128., 128., 1985.]}
        self.assertEqual(seed._seed_view((1, start, aura))["damage_to_detonate"], 1985.)
        self.assertIsNone(seed._seed_view((1, start, dict(aura, effect_mask=3)))["damage_to_detonate"])

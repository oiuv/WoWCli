import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import auras, healing


CASTER, ALLY = 10, 20
SPELL = 774


def aura(stamp, remaining=12000, stacks=1, slot=2):
    return slot, stamp, {"spell_id": SPELL, "caster_guid": str(CASTER), "remaining_ms": remaining,
                         "stacks_or_charges": stacks}


class PeriodicHealingTests(unittest.TestCase):
    def test_catalog_excludes_area_talents_and_nonhealing_auras(self):
        rows = [(0, 6, 8, 21, 0), (0, 6, 8, 57, 0), (0, 6, 8, 63, 31), (0, 6, 3, 21, 0),
                (1, 6, 8, 21, 0), (0, 10, 0, 21, 0)]
        data = struct.pack("<4s4I", b"WDBC", len(rows), 30, 120, 0)
        for i, (difficulty, effect, kind, target, other) in enumerate(rows, 1):
            cols = [0] * 30
            cols[0], cols[1], cols[2], cols[4], cols[25], cols[26], cols[27] = i, difficulty, effect, kind, target, other, i
            data += struct.pack("<30I", *cols)
        catalog = ClientCatalog()
        catalog.tables["spell-effects"] = ClientTable(data), "mock"
        self.assertEqual(catalog.periodic_heals, {1, 2})

    def test_countdown_refresh_and_stack_classification(self):
        original = aura(101.0)
        self.assertEqual(auras.observed_change(None, original), "applied")
        self.assertIsNone(auras.observed_change(original, original))
        self.assertIsNone(auras.observed_change(original, aura(103.0, remaining=10000)))
        self.assertEqual(auras.observed_change(original, aura(103.0)), "refreshed")
        self.assertEqual(auras.observed_change(original, aura(103.0, stacks=2)), "stacked")

    def test_tick_must_follow_confirmed_aura_and_match_its_source_and_target(self):
        unit = SimpleNamespace(guid=ALLY)
        play = Mock(objs={ALLY: unit})
        _, _, initial = aura(101.0)
        _, _, update = aura(104.0)
        play.combat.auras = {ALLY: {2: (101.0, initial)}}
        combat = SimpleNamespace(started=100.0, events=[])
        world = SimpleNamespace(play=play, combat_log=combat, char_guid=CASTER)

        def heal_log(ms, caster=CASTER, target=ALLY, method="periodic"):
            combat.events.append({"time_ms": ms, "type": "heal", "method": method, "spell_id": SPELL,
                                  "source_guid": str(caster), "target_guid": str(target), "effective_amount": 12})

        def wait(check, seconds, step):
            if play._wait.call_count == 1:
                self.assertFalse(check())
                heal_log(3999)
                play.combat.auras[ALLY][2] = (104.0, update)
                self.assertTrue(check())
            else:
                heal_log(4100, caster=99)
                heal_log(4200, target=99)
                heal_log(4300, method="spell")
                self.assertFalse(check())
                heal_log(4500)
                self.assertTrue(check())

        play._wait.side_effect = wait
        result = healing._periodic_result(
            world, unit, aura(101.0), 105.0, 5.0, {"spell_id": SPELL, "cast": {"hits": [str(ALLY)]}}, lambda: True)
        self.assertEqual(result["status"], "refreshed")
        self.assertEqual(result["tick_status"], "observed")
        self.assertEqual(result["tick"]["time_ms"], 4500)
        self.assertEqual(result["tick_delay_ms"], 500)

    def test_batch_accounts_for_tick_observation_per_cast(self):
        args = SimpleNamespace(hold=0)
        step = "heal 774 @party1 periodic=1 wait-tick=30"
        self.assertEqual(cli._session_budget(args, [step, step]), cli._session_budget(args, ["heal 774 @party1"] * 2)+60)

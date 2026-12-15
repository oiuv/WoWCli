import struct
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import healing, spirit_shell


HEALER, ALLY, OTHER = 10, 20, 30
REGROWTH, FLASH, REJUVENATION = 8936, 2061, 774


class HealingTests(unittest.TestCase):
    def setUp(self):
        play = self.play = Mock(spellbook_seen=True, known_spells={REGROWTH, FLASH, REJUVENATION}, pending_worldport=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.objs = {guid: Mock(guid=guid, kind="player", health=88, max_health=100, alive=Mock(return_value=True))
                     for guid in (HEALER, ALLY, OTHER)}
        play.me.return_value = play.objs[HEALER]
        play.combat.blocking_cooldown.return_value = None
        play.combat.auras = {}
        catalog = Mock(direct_heals={REGROWTH, FLASH})
        catalog.spell_details.return_value = {"name": "Regrowth", "base_cast_ms": 1500}
        self.log = SimpleNamespace(events=[], sequence=4)
        self.world = SimpleNamespace(play=play, map_id=0, char_guid=HEALER, char_name="Druid",
                                     _mguid=lambda: HEALER, resolve_target={"Ally": ALLY, "Guest": OTHER}.get,
                                     party=SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Ally"}]}),
                                     client_catalog=catalog, casts=Mock(), combat_log=self.log)
        self.world.casts.run.return_value = {"status": "executed", "spell_id": REGROWTH, "hits": [str(ALLY)]}
        override = patch.object(healing, "spell_override", return_value=None)
        target_range = patch.object(healing.spell_info, "target_range", return_value={"friendly": {"status": "in_range"}})
        override.start()
        target_range.start()
        self.addCleanup(override.stop)
        self.addCleanup(target_range.stop)

    def log_heal(self, seq, *, caster=HEALER, target=ALLY, method="spell", overheal=28, absorbed=0):
        self.log.events.append({"sequence": seq, "source_guid": str(caster), "target_guid": str(target),
                                "type": "heal", "method": method, "spell_id": REGROWTH,
                                "amount": 40, "overheal": overheal, "effective_amount": 40-overheal,
                                "absorbed": absorbed})

    def test_catalog_requires_base_direct_heal_on_explicit_friendly_target(self):
        rows = [(0, 10, 21, 0), (0, 67, 21, 0), (0, 136, 57, 0), (0, 6, 21, 0),
                (1, 10, 21, 0), (0, 10, 31, 0), (0, 10, 21, 31)]
        data = struct.pack("<4s4I", b"WDBC", len(rows), 30, 120, 0)
        for i, (difficulty, effect, target, secondary) in enumerate(rows, 1):
            cols = [0] * 30
            cols[0], cols[1], cols[2], cols[25], cols[26], cols[27] = i, difficulty, effect, target, secondary, i
            data += struct.pack("<30I", *cols)
        catalog = ClientCatalog()
        catalog.tables["spell-effects"] = ClientTable(data), "mock"
        self.assertEqual(catalog.direct_heals, {1, 2, 3})

    def test_preview_reports_health_and_rejects_nondirect_or_outside_group(self):
        found = healing._list(self.world)["spells"]
        self.assertEqual([row["spell_id"] for row in found], [FLASH, REGROWTH])
        preview = healing._run(self.world, REGROWTH, "Ally", True, 3)
        self.assertEqual(preview["status"], "ready")
        self.assertEqual(preview["missing_health"], 12)
        self.assertEqual(healing._run(self.world, REGROWTH, "Guest", False, 3)["status"], "outside_group")
        self.assertEqual(healing._run(self.world, REJUVENATION, "Ally", False, 3)["status"], "not_direct_heal")
        self.world.casts.run.assert_not_called()

    def test_only_fresh_direct_healing_from_this_caster_and_target_confirms(self):
        self.log_heal(4)

        def wait(check, timeout, step):
            self.log_heal(5, method="periodic")
            self.log_heal(6, caster=OTHER)
            self.log_heal(7, target=OTHER)
            self.assertFalse(check())
            self.log_heal(8)
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        result = healing._run(self.world, REGROWTH, "Ally", False, 3)
        self.assertEqual(result["status"], "healed")
        self.assertEqual(result["heal"]["sequence"], 8)
        self.assertEqual(result["heal"]["effective_amount"], 12)
        self.assertEqual(result["heal"]["overheal"], 28)

    def test_spirit_shell_ignores_consumption_then_reports_a_new_capacity(self):
        stamp = time.monotonic() - 1
        self.play.combat.auras[HEALER] = {
            1: (stamp, {"spell_id": spirit_shell.ACTIVATION, "caster_guid": str(HEALER), "remaining_ms": 15000}),
        }
        shell = {"spell_id": spirit_shell.SHIELD, "caster_guid": str(HEALER), "remaining_ms": 15000,
                 "stacks_or_charges": 0, "effect_mask": 1, "effect_amounts": [1000.0]}
        slots = self.play.combat.auras[ALLY] = {2: (stamp, shell)}
        self.world.casts.run.return_value = {"status": "executed", "spell_id": FLASH, "hits": [str(ALLY)]}

        def wait(check, timeout, step):
            slots[2] = (stamp + 1, dict(shell, remaining_ms=14000, effect_amounts=[600.0]))
            self.assertFalse(check())
            slots[2] = (stamp + 1.25, dict(shell, effect_amounts=[1700.0]))
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        result = healing._run(self.world, FLASH, "Ally", False, 3)
        self.assertEqual(result["status"], "shielded")
        self.assertEqual(result["shield"]["previous_absorb"], 1000)
        self.assertEqual(result["shield"]["remaining_absorb"], 1700)
        self.assertEqual(result["shield"]["capacity_delta"], 700)

    def test_positive_heal_still_confirms_if_spirit_shell_was_active_before_cast(self):
        self.play.combat.auras[HEALER] = {
            1: (time.monotonic(), {"spell_id": spirit_shell.ACTIVATION, "caster_guid": str(HEALER),
                                   "remaining_ms": 1000}),
        }
        self.world.casts.run.return_value = {"status": "executed", "spell_id": FLASH, "hits": [str(ALLY)]}

        def wait(check, timeout, step):
            self.log_heal(5)
            self.log.events[-1]["spell_id"] = FLASH
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        result = healing._run(self.world, FLASH, "Ally", False, 3)
        self.assertEqual(result["status"], "healed")
        self.assertNotIn("shield", result)

    def test_full_overheal_is_a_confirmed_cast(self):
        self.play.objs[ALLY].health = self.play.objs[ALLY].max_health

        def wait(check, timeout, step):
            self.log_heal(5, overheal=40)
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        result = healing._run(self.world, REGROWTH, "Ally", False, 3)
        self.assertEqual(result["status"], "overhealed")
        self.assertEqual(result["heal"]["effective_amount"], 0)

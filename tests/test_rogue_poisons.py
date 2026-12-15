import json
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import rogue_poisons


class RoguePoisonTests(unittest.TestCase):
    def setUp(self):
        self.target = SimpleNamespace(guid=41, entry=94, kind="unit")
        self.combat = SimpleNamespace(auras={}, blocking_cooldown=lambda *_, **__: None)
        player = SimpleNamespace(combat=self.combat, objs={41: self.target}, me=Mock(), pending_worldport=None,
                                 is_dead=lambda: False, on_taxi=lambda: False, cast_control=SimpleNamespace(active=None),
                                 spellbook_seen=True, known_spells={2823, 8679, 3408},
                                 _wait=lambda condition, timeout, **_: condition())
        self.world = SimpleNamespace(play=player, char_guid=10, map_id=0, client_catalog=None, casts=Mock(),
                                     combat_log=SimpleNamespace(events=[], sequence=3), emit=Mock())

    def aura(self, target, slot, spell, caster=10):
        self.combat.auras.setdefault(target, {})[slot] = (monotonic(),
            {"spell_id": spell, "caster_guid": str(caster), "remaining_ms": 5000})

    def run_command(self, *args):
        positional = [arg for arg in args if "=" not in arg]
        options = dict(arg.split("=", 1) for arg in args if "=" in arg)
        rogue_poisons.execute(self.world, args, positional, options)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preview_and_actual_switch_keep_other_category(self):
        self.aura(10, 1, 2823)
        self.aura(10, 2, 3408)
        preview = self.run_command("apply", "wound", "preview=1")
        self.assertEqual((preview["status"], preview["replaces"]), ("ready", ["deadly"]))
        self.world.casts.run.assert_not_called()

        def apply(*_, **__):
            self.aura(10, 1, 8679)
            return {"status": "executed"}

        self.world.casts.run.side_effect = apply
        result = self.run_command("apply", "wound")
        self.assertEqual((result["status"], result["replaced"]), ("applied", ["deadly"]))
        self.assertEqual([p["key"] for p in result["lethal"] if p["aura"]], ["wound"])
        self.assertEqual([p["key"] for p in result["nonlethal"] if p["aura"]], ["crippling"])

    def test_missing_replacement_is_not_confirmed(self):
        self.aura(10, 1, 2823)

        def apply(*_, **__):
            self.aura(10, 2, 8679)
            return {"status": "executed"}

        self.world.casts.run.side_effect = apply
        result = self.run_command("apply", "wound")
        self.assertEqual((result["status"], result["replaced"]), ("replacement_unconfirmed", []))

    def test_effects_require_local_rogue_source_and_fresh_evidence(self):
        self.aura(41, 1, 2818, caster=99)
        self.aura(41, 2, 3409)
        row = {"type": "damage", "spell_id": 113780, "source_guid": "10", "target_guid": "41"}
        self.world.combat_log.events = [dict(row, sequence=2), dict(row, sequence=4, source_guid="99"),
                                        dict(row, sequence=5, target_guid="42"), dict(row, sequence=6)]
        with patch.object(rogue_poisons.targeting, "visible_unit", return_value=self.target):
            result = self.run_command("effects", "@target", "wait=1")
        self.assertEqual(result["status"], "observed")
        self.assertEqual([(a["spell_id"], a["poison"]) for a in result["auras"]], [(3409, "crippling")])
        self.assertEqual([(r["sequence"], r["poison"]) for r in result["events"]], [(6, "deadly")])

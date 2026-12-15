import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import combat_escape


def make_world(states):
    state = {"combat": True, "auras": []}

    def wait(predicate, _timeout, **_options):
        if predicate():
            return True
        for in_combat, effects in states:
            state.update(combat=in_combat, auras=[
                {"spell_id": spell, "remaining_ms": duration, "caster_guid": caster}
                for spell, duration, caster in effects
            ])
            if predicate():
                return True
        return False

    combat = SimpleNamespace(snapshot=lambda guid: {"auras": state["auras"]},
                             blocking_cooldown=lambda *args, **kwargs: None)
    play = SimpleNamespace(me=lambda: object(), in_combat=lambda: state["combat"], is_dead=lambda: False,
                           on_taxi=lambda: False, pending_worldport=None, spellbook_seen=True,
                           known_spells={66, 5384}, combat=combat, _wait=wait)
    return SimpleNamespace(play=play, char_guid=21, map_id=0, client_catalog=SimpleNamespace(),
                           casts=SimpleNamespace(run=Mock(return_value={"status": "executed"})), _mguid=lambda: 21)


class CombatEscapeTests(unittest.TestCase):
    def test_fade_waits_for_personal_aura_and_combat_exit(self):
        world = make_world([
            (True, [(66, 2000, "21")]),
            (True, []),
            (True, [(32612, 19000, "21")]),
            (False, [(32612, 18000, "21")]),
        ])
        result = combat_escape._run(world, 66, False, 8)
        self.assertEqual(result["status"], "escaped")
        self.assertEqual(result["observed_aura_ids"], [66, 32612])
        self.assertFalse(result["in_combat_after"])

    def test_combat_drop_without_personal_effect_does_not_confirm_escape(self):
        world = make_world([(False, [(5384, 4000, "23")])])
        result = combat_escape._run(world, 5384, False, 8)
        self.assertEqual(result["status"], "effect_unconfirmed")
        self.assertFalse(result["in_combat_after"])

    def test_preview_and_active_effect_are_reported_separately(self):
        world = make_world([(True, [(5384, 4000, "21")])])
        preview = combat_escape._run(world, 5384, True, 8)
        self.assertEqual(preview["status"], "ready")
        world.casts.run.assert_not_called()
        result = combat_escape._run(world, 5384, False, 8)
        self.assertEqual(result["status"], "combat_continues")
        self.assertTrue(result["in_combat_after"])

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import ice_block


class IceBlockTests(unittest.TestCase):
    def test_followup_requires_fresh_immunity_aura(self):
        aura = {"spell_id": ice_block.GLYPH_IMMUNITY, "caster_guid": "30", "remaining_ms": None,
                "stacks_or_charges": 0}
        before = (4, 15.0, aura)
        after = (5, 19.0, aura)

        def wait(ready, *_args, **_kwargs):
            self.assertFalse(ready())
            self.assertTrue(ready())
            return True

        world = SimpleNamespace(play=SimpleNamespace(_wait=wait))
        with patch.object(ice_block.auras, "active_self_aura", side_effect=[before, after]):
            observed = ice_block.followup(world, True, before, lambda: None)
        self.assertEqual(observed["status"], "observed")
        self.assertEqual(observed["aura"]["slot"], 5)

    def test_unglyphed_followup_returns_without_waiting_for_an_aura(self):
        def wait(ready, timeout, **_kwargs):
            self.assertEqual(timeout, 0)
            self.assertFalse(ready())
            return False

        world = SimpleNamespace(play=SimpleNamespace(_wait=wait))
        with patch.object(ice_block.auras, "active_self_aura", return_value=None):
            result = ice_block.followup(world, False, None, lambda: None)
        self.assertEqual(result, {"status": "not_glyphed", "aura": None})

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import loot, pickpocket


class PickPocketTests(unittest.TestCase):
    GUID = 0xF130000500000021

    def setUp(self):
        self.obj = SimpleNamespace(kind="unit", entry=5, guid=self.GUID, alive=lambda: True,
                                   attackable=lambda: True, position=lambda: (9., 0., 0.))
        self.player = SimpleNamespace(objs={self.GUID: self.obj}, me=object, is_dead=lambda: False,
                                      known_spells={921}, face=Mock(), _wait=lambda test, timeout: test())
        self.loot = loot.LootSession()
        self.world = SimpleNamespace(play=self.player, map_id=0, char_guid=7, pos=(0., 0., 0.),
                                     resolve_target=int, emit=Mock(), loot_state=self.loot, on_transport=False,
                                     quest_discovery=SimpleNamespace(creature=Mock(return_value={
                                         "name": "Humanoid", "type": 7})), casts=Mock())
        p = patch.object(pickpocket.spell_requirements, "form_requirements", return_value={"status": "met"})
        self.forms = p.start()
        self.addCleanup(p.stop)

    def use(self, suffix=""):
        cli.run_verb(self.world, None, f"pickpocket {self.GUID} {suffix}".rstrip(), strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("pickpocket_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preserves_exact_target_during_approach_and_checks_its_pickpocket_loot(self):
        preview = self.use("preview=1")
        self.assertTrue(preview["approach_needed"])
        self.assertFalse(preview["request_sent"])

        def walk(goal, stop_range, *args, **kwargs):
            self.assertEqual(goal(), self.obj.position())
            self.assertTrue(kwargs["require_path"])
            self.world.pos = (5., 0., 0.)
            return "ok"

        def cast(world, spell, guid, timeout, **kwargs):
            self.assertEqual((spell, guid), (921, self.GUID))
            self.loot.windows[2] = {"loot_type": 2, "source_guid": self.GUID}
            return {"status": "executed"}

        self.player.walk_to = Mock(side_effect=walk)
        self.world.casts.run.side_effect = cast
        summary = {"items": [], "money": {"status": "taken", "received_copper": 10}, "close_status": "closed"}
        with patch.object(loot, "collect_all", return_value=summary) as collect:
            result = self.use()
        self.assertEqual(result["status"], "looted")
        self.assertEqual(result["loot_source_guid"], str(self.GUID))
        self.assertEqual(result["distance"], 4.)
        collect.assert_called_once()

    def test_stealth_and_loot_type_guard_the_operation(self):
        self.forms.return_value = {"status": "unmet"}
        self.assertEqual(self.use()["status"], "stealth_required")
        self.world.casts.run.assert_not_called()

        self.forms.return_value = {"status": "met"}
        self.world.pos = (5., 0., 0.)

        def cast(*args, **kwargs):
            self.loot.windows[2] = {"loot_type": 1, "source_guid": self.GUID}
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        with patch.object(loot, "collect_all") as collect:
            self.assertEqual(self.use()["status"], "different_loot_source")
        collect.assert_not_called()

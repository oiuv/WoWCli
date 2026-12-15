import json
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import consumables, first_aid
from wowcli.gameplay.cast_control import SpellActivity


GUID = 0x4000000000000003
ALLY = 43
SPELL = 102695


class FirstAidTests(unittest.TestCase):
    def setUp(self):
        self.ally = SimpleNamespace(guid=ALLY, kind="player", health=100, max_health=500,
                                   alive=lambda: True)
        self.row = (255, 23, GUID, 72986, 2)
        self.player = SimpleNamespace(me=lambda: self.ally, inventory=lambda: [self.row], is_dead=lambda: False,
                                      objs={ALLY: self.ally}, cast_control=SimpleNamespace(active=None, ended_channel=None),
                                      combat=SimpleNamespace(auras={}, cooldown_snapshot=lambda *_: {}))
        self.player._wait = lambda condition, timeout, **_: condition()
        party = SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Medic"}]})
        self.world = SimpleNamespace(play=self.player, char_guid=42, party=party, item_templates=Mock(),
                                     combat_log=SimpleNamespace(sequence=5, events=[]), emit=Mock(),
                                     client_catalog=Mock(spell_details=lambda _: None), pos=None)
        self.description = {"kind": "bandage", "status": "ready", "spell_ids": [SPELL]}

    def bandage(self, *args):
        positional = [arg for arg in args if "=" not in arg]
        options = dict(arg.split("=", 1) for arg in args if "=" in arg)
        with patch.object(first_aid.targeting, "resolve", return_value=ALLY), patch.object(
                consumables, "describe", return_value=dict(self.description)), patch.object(
                first_aid.spell_info, "target_range", return_value={}):
            first_aid.execute(self.world, Mock(), (100, 10), args, positional, options)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    @patch.object(first_aid.item_use, "confirm")
    def test_preview_and_recently_bandaged_do_not_use_the_item(self, confirm):
        initial = self.bandage(str(GUID), "target=@party1")
        self.assertEqual((initial["target_guid"], initial["preview"], initial["status"]), ("43", True, "ready"))
        self.player.combat.auras[ALLY] = {1: (monotonic(),
                                            {"spell_id": 11196, "caster_guid": "78", "remaining_ms": 60000})}
        blocked = self.bandage(str(GUID), "target=@party1", "confirm=1")
        self.assertEqual(blocked["status"], "recently_bandaged")
        self.assertGreater(blocked["recently_bandaged"]["remaining_ms"], 0)
        confirm.assert_not_called()

    @patch.object(first_aid.item_use, "confirm")
    def test_wait_end_uses_selected_target_and_matches_current_channel_heals(self, confirm):
        previous = SpellActivity("channel", SPELL, None, 8000, monotonic(), outcome="ended")
        self.player.cast_control.ended_channel = previous

        def used(*args, **kwargs):
            channel = SpellActivity("channel", SPELL, 8, 8000, monotonic() + 8)
            self.player.cast_control.active = channel
            base = {"source_guid": "42", "target_guid": str(ALLY), "type": "heal",
                    "method": "periodic", "spell_id": SPELL, "effective_amount": 25}
            self.world.combat_log.events = [
                dict(base, sequence=4), dict(base, sequence=6, source_guid="9"),
                dict(base, sequence=7, method="spell"), dict(base, sequence=8),
            ]
            self.player.combat.auras[ALLY] = {1: (monotonic(),
                                                 {"spell_id": 11196, "caster_guid": "42", "remaining_ms": 60000})}
            def wait(condition, timeout, **_):
                self.assertFalse(condition())
                channel.outcome = "ended"
                self.world.combat_log.events.append(dict(base, sequence=9))
                return condition()

            self.player._wait = wait
            return {"status": "executed", "cast_sequence": 8, "spell_id": SPELL, "consumed": 1}

        confirm.side_effect = used
        result = self.bandage(str(GUID), "target=@party1", "confirm=1", "wait=end")
        self.assertEqual(confirm.call_args.kwargs["target_guid"], ALLY)
        self.assertEqual((result["status"], result["channel_status"], result["effective_healing"]),
                         ("healing_observed", "ended", 50))
        self.assertEqual([row["sequence"] for row in result["healing_events"]], [8, 9])

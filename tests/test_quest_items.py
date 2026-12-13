import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import run_verb
from wowcli.gameplay.casting import CastConfirmation
from wowcli.gameplay.combat_state import CombatState


QUEST = 25134
ITEM = 16114
ITEM_GUID = 0x4000000000001C02
TARGET = 0xF13000293C000092
PLAYER = 0x0700000000000752


class QuestItemTests(unittest.TestCase):
    def setUp(self):
        self.definition = {"title": "Lazy Peons", "source_item": ITEM, "objectives": [
            {"id": 265116, "type": 0, "object": 10556, "amount": 4, "storage": 0},
        ]}
        self.log = {QUEST: {"state": 0, "counts": [0], "slot": 0}}
        self.player = SimpleNamespace(
            me=lambda: object(), quest_status=Mock(return_value="incomplete"),
            quest_log=lambda: self.log, known_spells=set(),
            find_item=Mock(return_value=(255, 27, ITEM_GUID)), item_count=Mock(return_value=1),
            combat=CombatState(), use_item_target=Mock(), is_dead=lambda: False,
            objs={TARGET: SimpleNamespace(kind="unit", position=lambda: (1, 2, 3))},
        )
        self.world = SimpleNamespace(
            play=self.player, char_guid=PLAYER, resolve_target=int,
            quest_discovery=SimpleNamespace(quest=Mock(return_value=self.definition)),
            casts=CastConfirmation(), inventory_failure=None, use_item=Mock(), emit=Mock(), pump=Mock(),
            client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Foreman's Blackjack"},
                                           item_use_cooldown=lambda *_: None),
        )

    def command(self, line):
        run_verb(self.world, None, line, strict=True)
        event = self.world.emit.call_args.args[0]
        return event, json.loads(self.world.emit.call_args.kwargs["data"])

    def test_quest_item_can_use_the_saved_focus(self):
        self.world.unit_focus_guid = TARGET
        self.player.objs[TARGET].guid = TARGET
        self.player._wait = Mock()
        _, result = self.command(f"quest-use {QUEST} @focus timeout=1")
        self.assertEqual(result["target_guid"], str(TARGET))
        self.assertEqual(result["item_use"]["requested_target_guid"], str(TARGET))
        self.assertEqual(result["item_use"]["status"], "timed_out")

    def test_reports_the_carried_source_item_and_quest(self):
        event, result = self.command(f"quest-item {QUEST}")
        self.assertEqual((event, result["status"], result["quest"]), ("quest_item", "ready", QUEST))
        item = result["item"]
        self.assertEqual((item["entry"], item["bag"], item["slot"], item["count"]), (ITEM, 255, 27, 1))
        self.world.use_item.assert_not_called()
        self.player.use_item_target.assert_not_called()

    def test_targeted_use_matches_item_source_and_keeps_quest_progress_separate(self):
        def wait(predicate, timeout):
            reply = {"spell_id": 19938, "cast_sequence": 2, "caster_guid": str(PLAYER),
                     "cast_source_guid": str(ITEM_GUID + 1)}
            self.world.casts.match_success(PLAYER, reply)
            self.assertFalse(predicate())
            reply["cast_source_guid"] = str(ITEM_GUID)
            self.world.casts.match_success(PLAYER, reply)
            self.assertTrue(predicate())

        self.player._wait = wait
        self.world.pump.side_effect = lambda _: self.log[QUEST]["counts"].__setitem__(0, 1)
        event, result = self.command(f"quest-use {QUEST} {TARGET}")
        self.player.use_item_target.assert_called_once_with(255, 27, ITEM_GUID, target_guid=TARGET, dest=None, sequence=2)
        self.assertEqual((event, result["status"], result["target_guid"]), ("quest_use_result", "executed", str(TARGET)))
        self.assertTrue(result["quest_progress_changed"])
        self.assertEqual(result["quest_before"]["objectives"][0]["progress"], 0)
        self.assertEqual(result["quest_after"]["objectives"][0]["progress"], 1)
        self.assertEqual(result["item_use"]["consumed"], 0)

    def test_does_not_send_when_source_item_or_quest_is_missing(self):
        self.player.find_item.return_value = None
        self.player.item_count.return_value = 0
        self.assertEqual(self.command(f"quest-use {QUEST}")[1]["status"], "item_missing")
        self.definition["source_item"] = 0
        self.assertEqual(self.command(f"quest-use {QUEST}")[1]["status"], "no_source_item")
        self.player.quest_status.return_value = "none"
        self.assertEqual(self.command(f"quest-use {QUEST}")[1]["status"], "not_in_log")
        self.world.use_item.assert_not_called()
        self.player.use_item_target.assert_not_called()

    def test_invalid_target_and_ambiguous_ground_use_send_nothing(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            self.command(f"quest-use {QUEST} {TARGET + 1}")
        with self.assertRaisesRegex(ValueError, "usage"):
            self.command(f"quest-use {QUEST} {TARGET} at=1,2,3")
        self.player.use_item_target.assert_not_called()

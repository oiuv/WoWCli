import json
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import _session_budget, run_verb
from wowcli.gameplay.casting import CastConfirmation
from wowcli.gameplay.combat_state import CombatState
from wowcli.session import ActionDeadlineExceeded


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

    def test_quest_starters_reports_current_slots_and_unresolved_item_templates(self):
        stacks = [(255, 25, ITEM_GUID, 1357, 1), (255, 26, ITEM_GUID + 1, 5179, 1),
                  (255, 27, ITEM_GUID + 2, 117, 2), (255, 28, ITEM_GUID + 3, 49399, 1)]
        self.player.inventory = lambda: stacks
        self.player.quest_status.side_effect = {26353: "none", 927: "complete"}.get
        self.world.item_templates = SimpleNamespace(
            records={1357: SimpleNamespace(name="Treasure map", start_quest=26353),
                     5179: SimpleNamespace(name="Moss-twined heart", start_quest=927),
                     117: SimpleNamespace(name="Jerky", start_quest=0)},
            fetch=Mock(),
        )
        self.world.quest_discovery.quests = {927: {"title": "The Moss-twined Heart", "min_level": 3}}
        self.world.quest_accept = Mock()

        def prime(world, ids):
            self.assertIs(world, self.world)
            self.assertEqual(ids, [26353, 927])
            stacks.pop(0)
            stacks[0] = (255, 30, ITEM_GUID + 1, 5179, 1)

        self.world.quest_discovery.prime_quests = Mock(side_effect=prime)
        event, reply = self.command("quest-starters")
        self.assertEqual(event, "quest_starters")
        self.assertEqual(reply["status"], "partial")
        self.assertEqual(reply["unresolved_item_entries"], [49399])
        self.assertEqual(reply["matched"], 1)
        starter, = reply["starters"]
        self.assertEqual((starter["item"]["slot"], starter["quest_status"], starter["title"]),
                         (30, "complete", "The Moss-twined Heart"))
        self.world.quest_accept.assert_not_called()
        self.world.use_item.assert_not_called()

    def test_quest_starter_filter_skips_quest_queries_when_titles_are_disabled(self):
        self.player.inventory = lambda: [(255, 24, ITEM_GUID, 1357, 1), (255, 25, ITEM_GUID + 1, 5179, 1)]
        self.player.quest_status.side_effect = {26353: "none", 927: "complete"}.get
        self.world.item_templates = SimpleNamespace(
            records={1357: SimpleNamespace(name="Treasure map", start_quest=26353),
                     5179: SimpleNamespace(name="Moss-twined heart", start_quest=927)},
            fetch=Mock(),
        )
        self.world.quest_discovery.prime_quests = Mock()
        event, reply = self.command("quest-starters state=none titles=0 limit=1")
        self.assertEqual(event, "quest_starters")
        self.assertEqual(reply["status"], "ok")
        self.assertEqual(reply["matched"], 1)
        self.assertEqual([(row["quest"], row["title"]) for row in reply["starters"]], [(26353, None)])
        self.world.quest_discovery.prime_quests.assert_not_called()

    def test_script_budget_includes_search_and_movement_only_for_guided_use(self):
        args = SimpleNamespace(hold=0)
        for target in ("on=npc:1", "at=go:2"):
            self.assertEqual(_session_budget(args, [f"quest-use 1 {target}"]), 364)
            self.assertEqual(_session_budget(args, [f"quest-use 1 {target} timeout=42"]), 106)
        self.assertEqual(_session_budget(args, ["quest-use 1 self"]), 74)

    def guided_world(self):
        self.world.action_budget = Mock(return_value=nullcontext())
        self.world.check_action_budget = Mock()
        self.world.client_catalog.spell_dispel_type = lambda _: None
        self.player.face = Mock()
        self.player._wait = Mock()
        self.player.used_targets = {}
        peon = self.player.objs[TARGET]
        peon.guid, peon.alive = TARGET, lambda: True
        self.player.combat.auras[TARGET] = {0: (0, {"spell_id": 17743, "caster_guid": str(TARGET),
                                                 "flags": 2, "remaining_ms": None})}
        self.player.goto_object = Mock(return_value=peon)
        return peon

    def test_guided_quest_item_checks_aura_and_reports_actual_quest_credit(self):
        peon = self.guided_world()

        def wait(check, _):
            self.world.casts.match_success(PLAYER, {"spell_id": 19938, "cast_sequence": 2,
                                                     "caster_guid": str(PLAYER), "cast_source_guid": str(ITEM_GUID)})
            self.assertTrue(check())
            self.log[QUEST]["counts"][0] = 1

        self.player._wait.side_effect = wait
        line = f"quest-use {QUEST} on=npc:10556 guid={TARGET} aura=17743 range=3 timeout=27"
        event, reply = self.command(line)
        self.assertEqual(event, "quest_use_result")
        self.assertEqual(reply["status"], "executed")
        self.assertEqual(reply["target_guid"], str(TARGET))
        self.assertEqual(reply["aura_filter"], {"spell_id": 17743, "without": False})
        self.assertTrue(reply["quest_progress_changed"])
        self.world.action_budget.assert_called_once_with(27)
        self.assertEqual(self.player.goto_object.call_args.args[0], "quest-use")
        self.assertEqual(self.player.goto_object.call_args.args[2:5], (10556, ("unit",), 3))
        self.assertEqual(self.player.goto_object.call_args.kwargs["target_guid"], TARGET)
        self.assertTrue(self.player.goto_object.call_args.kwargs["pred"](peon))
        self.assertEqual(self.player.use_item_target.call_args.kwargs["target_guid"], TARGET)

    def test_guided_quest_item_rechecks_inventory_after_walking(self):
        peon = self.guided_world()

        def approach(*args, **options):
            self.player.find_item.return_value = (255, 29, ITEM_GUID + 1)
            return peon

        self.player.goto_object.side_effect = approach
        _, result = self.command(f"quest-use {QUEST} on=npc:10556")
        self.assertEqual(result["status"], "inventory_changed")
        self.player.use_item_target.assert_not_called()
        self.world.use_item.assert_not_called()

    def test_guided_use_aims_above_the_selected_object(self):
        obj = self.guided_world()
        obj.kind = "go"
        _, result = self.command(f"quest-use {QUEST} at=go:123 guid={TARGET} wait=2")
        self.assertEqual(result["destination"], [1, 2, 5])
        self.assertIsNone(result["target_guid"])
        self.assertEqual(result["approach_guid"], str(TARGET))
        self.assertEqual(self.player.use_item_target.call_args.kwargs["dest"], (1, 2, 5))
        self.assertGreater(self.player._wait.call_args.args[1], 0)
        self.assertLessEqual(self.player._wait.call_args.args[1], 2)

    def test_changed_quest_or_aura_stops_before_casting(self):
        peon = self.guided_world()

        def changed_aura(*args, **options):
            self.player.combat.auras.clear()
            self.log[QUEST]["counts"][0] = 1
            return peon

        self.player.goto_object.side_effect = changed_aura
        event, result = self.command(f"quest-use {QUEST} on=npc:10556 aura=17743")
        self.assertEqual((event, result["status"], result["sent"]), ("quest_use_result", "target_changed", False))
        self.assertTrue(result["approach_progress_changed"])
        self.assertTrue(result["quest_progress_changed"])
        self.assertEqual(result["quest_after"]["objectives"][0]["progress"], 1)
        self.player.quest_status.side_effect = ["incomplete", "incomplete", "complete"]
        _, result = self.command(f"quest-use {QUEST} on=npc:10556")
        self.assertEqual(result["status"], "quest_changed")
        self.player.use_item_target.assert_not_called()
        self.world.use_item.assert_not_called()

    def test_delayed_credit_after_cast_is_distinct_from_progress_while_walking(self):
        peon = self.guided_world()

        def approach(*args, **kwargs):
            self.log[QUEST]["counts"][0] = 1
            return peon

        def wait(check, timeout, step=None):
            if step is None:
                self.world.casts.match_success(PLAYER, {"spell_id": 19938, "cast_sequence": 2,
                                                        "caster_guid": str(PLAYER), "cast_source_guid": str(ITEM_GUID)})
            else:
                self.assertFalse(check())
                self.assertLessEqual(timeout, 1.5)
                self.log[QUEST]["counts"][0] = 2
            self.assertTrue(check())

        self.player.goto_object.side_effect = approach
        self.player._wait.side_effect = wait
        _, result = self.command(f"quest-use {QUEST} on=npc:10556")
        self.assertEqual(result["status"], "executed")
        self.assertTrue(result["approach_progress_changed"])
        self.assertEqual([result[k]["objectives"][0]["progress"]
                          for k in ("quest_before", "quest_on_arrival", "quest_after")], [0, 1, 2])
        self.player.use_item_target.assert_called_once()

    def test_guided_use_preserves_cast_and_quest_credit_when_the_bag_wait_expires(self):
        self.guided_world()

        def wait(check, timeout):
            self.world.casts.match_success(PLAYER, {"spell_id": 19938, "cast_sequence": 2,
                                                    "caster_guid": str(PLAYER), "cast_source_guid": str(ITEM_GUID)})
            self.log[QUEST]["counts"][0] = 1

        self.player._wait.side_effect = wait
        self.world.pump.side_effect = ActionDeadlineExceeded()
        _, result = self.command(f"quest-use {QUEST} on=npc:10556 wait=4 timeout=0.32")
        self.assertEqual(result["status"], "executed")
        self.assertTrue(result["sent"])
        self.assertTrue(result["item_use"]["budget_expired"])
        self.assertTrue(result["quest_progress_changed"])
        self.player._wait.assert_called_once()
        self.player.use_item_target.assert_called_once()

    def test_expired_followup_keeps_the_confirmed_cast_without_inventing_credit(self):
        self.guided_world()

        def wait(check, timeout, step=None):
            if step is not None:
                self.assertLessEqual(timeout, 0.8)
                raise ActionDeadlineExceeded()
            self.world.casts.match_success(PLAYER, {"spell_id": 19938, "cast_sequence": 2,
                                                    "caster_guid": str(PLAYER), "cast_source_guid": str(ITEM_GUID)})

        self.player._wait.side_effect = wait
        _, result = self.command(f"quest-use {QUEST} on=npc:10556 wait=0.8")
        self.assertEqual(self.player._wait.call_count, 2)
        self.assertEqual(result["status"], "executed")
        self.assertFalse(result["approach_progress_changed"])
        self.assertFalse(result["quest_progress_changed"])
        self.player.use_item_target.assert_called_once()

    def test_invalid_guided_quest_targets_do_not_move_or_cast(self):
        self.guided_world()
        for spec in ("guid=1", "range=2", "aura=5", "on=go:7 aura=5", "on=npc:7 aura=3 aura=4",
                     "on=go:1 guid=1 guid=2", "on=npc:7 at=1,2,3", "self on=go:7", "on=npc:1 range=nan",
                     "on=npc:1 on=npc:2", "on=go:5 wait=0", "at=go:2 aura=7"):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.command(f"quest-use {QUEST} {spec}")
        self.player.goto_object.assert_not_called()
        self.player.use_item_target.assert_not_called()
        self.world.use_item.assert_not_called()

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

    def test_short_timeout_covers_confirmation_bag_update_and_quest_credit(self):
        now = 10.0

        def wait(check, timeout):
            nonlocal now
            self.assertAlmostEqual(timeout, 0.25)
            now += 0.18
            self.world.casts.match_success(PLAYER, {"spell_id": 19938, "cast_sequence": 2,
                                                    "caster_guid": str(PLAYER), "cast_source_guid": str(ITEM_GUID)})
            self.assertTrue(check())

        def pump(seconds):
            nonlocal now
            self.assertAlmostEqual(seconds, 0.07)
            self.log[QUEST]["counts"][0] = 1
            now += seconds

        self.player._wait = Mock(side_effect=wait)
        self.world.pump.side_effect = pump
        with patch("time.monotonic", side_effect=lambda: now):
            event, result = self.command(f"quest-use {QUEST} {TARGET} timeout=0.25")
        self.assertEqual((event, result["status"]), ("quest_use_result", "executed"))
        self.assertEqual(result["quest_after"]["objectives"][0]["progress"], 1)
        self.assertTrue(result["quest_progress_changed"])
        self.player._wait.assert_called_once()
        self.assertAlmostEqual(now, 10.25)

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

from contextlib import nullcontext
import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay.casting import CastConfirmation
from wowcli.gameplay.combat_state import CombatState
from wowcli.session import ActionDeadlineExceeded


ITEM_GUID = 4611686018444644096


class ItemUseTests(unittest.TestCase):
    def build_world(self):
        player = SimpleNamespace(objs={}, inventory=Mock(return_value=[(255, 28, ITEM_GUID, 117, 3)]),
                                 item_count=Mock(return_value=3), combat=CombatState())
        world = SimpleNamespace(play=player, casts=CastConfirmation(), char_guid=71,
                                inventory_failure=(23, (0, 0)), use_item=Mock(), pump=Mock(), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Tough Jerky"},
                                                               item_use_cooldown=lambda *_: None))
        return world

    def entry_world(self):
        world = self.build_world()
        world.action_budget = lambda seconds: nullcontext()
        world.check_action_budget = Mock()
        p = world.play
        p.find_item = Mock(return_value=(255, 28, ITEM_GUID))
        p.char_class = 1
        p.vehicle = False
        p.is_dead = Mock(return_value=False)
        p.stuck = Mock(side_effect=RuntimeError("command stopped"))
        p.quest_state_str = Mock(return_value="-")
        p.ok, p.use_item_target, p.face, p.walk_to = Mock(), Mock(), Mock(), Mock()
        p.used_targets = {}
        p.goto_object = Mock(return_value=SimpleNamespace(guid=516, position=lambda: (1., 2., 3.)))
        return world

    def test_entry_reports_inventory_rejection_before_stopping_or_continuing(self):
        for on_error in ("", " fail=ok"):
            world = self.entry_world()

            def wait(check, _timeout):
                world.inventory_failure = (39, (ITEM_GUID, 0))
                self.assertTrue(check())

            world.play._wait = wait
            if on_error:
                run_verb(world, None, "use-item 117 self" + on_error, strict=True)
                world.play.stuck.assert_not_called()
            else:
                with self.assertRaisesRegex(RuntimeError, "command stopped"):
                    run_verb(world, None, "use-item 117 self", strict=True)
                self.assertEqual(world.play.stuck.call_args.args[2], "inventory-error=39(item_unavailable)")
            result = json.loads(world.emit.call_args.kwargs["data"])
            self.assertEqual((result["status"], result["inventory_error"], result["requested_target_guid"]),
                             ("rejected", 39, "71"))

    def test_entry_approach_reuses_the_matched_cast_and_ignores_other_failure_sequences(self):
        for args, target, dest in (("on=npc:10556", 516, None), ("at=go:123 lift=1", None, (1., 2., 4.)),
                                   ("at=4,5,6", None, (4., 5., 6.)), ("@target", 0x0700000000000204, None)):
            world = self.entry_world()
            world.resolve_target = int
            guid = 0x0700000000000204
            world.play.objs[71] = SimpleNamespace(guid=71, kind="player", u64=lambda _: guid)
            world.play.objs[guid] = SimpleNamespace(guid=guid, kind="unit", position=lambda: (1., 2., 3.))

            def wait(check, timeout):
                self.assertGreater(timeout, 0)
                self.assertLessEqual(timeout, 5)
                world.casts.receive_failure(struct.pack("<IIB", 138162, 13, 0))
                self.assertFalse(check())
                world.casts.match_success(71, {"spell_id": 19938, "cast_sequence": 2, "caster_guid": "71",
                                               "cast_source_guid": str(ITEM_GUID)})
                self.assertTrue(check())

            world.play._wait = wait
            run_verb(world, None, "use-item 117 wait=5 " + args, strict=True)
            world.play.use_item_target.assert_called_once_with(255, 28, ITEM_GUID, target_guid=target,
                                                                dest=dest, sequence=2)
            result = json.loads(world.emit.call_args.kwargs["data"])
            self.assertEqual((result["status"], result["spell_id"]), ("executed", 19938))
            self.assertEqual(world.play.used_targets, {})

    def test_entry_rechecks_the_stack_after_approaching_an_object_or_location(self):
        for target in ("on=npc:10556", "at=go:123", "at=4,5,6"):
            for changed in (None, (255, 28, ITEM_GUID + 1), (255, 29, ITEM_GUID)):
                with self.subTest(target=target, changed=changed):
                    w = self.entry_world()
                    w.play.find_item.side_effect = [(255, 28, ITEM_GUID), changed]
                    run_verb(w, None, "use-item 117 " + target + " fail=ok", strict=True)
                    result = json.loads(w.emit.call_args.kwargs["data"])
                    self.assertEqual((result["status"], result["sent"], result["item_guid"]),
                                     ("inventory_changed", False, str(ITEM_GUID)))
                    w.use_item.assert_not_called()
                    w.play.use_item_target.assert_not_called()
                    w.play.stuck.assert_not_called()

    def test_entry_keeps_only_observed_evidence_at_the_deadline(self):
        for status in ("executed", "rejected", "consumed", "timed_out"):
            with self.subTest(status=status):
                w = self.entry_world()

                def wait(check, _timeout):
                    if status == "executed":
                        w.casts.match_success(71, {"spell_id": 19938, "cast_sequence": 2, "caster_guid": "71",
                                                   "cast_source_guid": str(ITEM_GUID)})
                    elif status == "rejected":
                        w.inventory_failure = (39, (ITEM_GUID, 0))
                    elif status == "consumed":
                        w.play.item_count.return_value = 2
                    raise ActionDeadlineExceeded()

                w.play._wait = wait
                run_verb(w, None, "use-item 117 on=npc:10556 fail=ok", strict=True)
                result = json.loads(w.emit.call_args.kwargs["data"])
                self.assertEqual((result["status"], result["sent"], result["budget_expired"]), (status, True, True))
                self.assertEqual(result.get("inventory_error"), 39 if status == "rejected" else None)
                self.assertEqual(result.get("spell_id"), 19938 if status == "executed" else None)
                self.assertEqual(result["consumed"], int(status == "consumed"))
                w.play.use_item_target.assert_called_once()
                w.pump.assert_not_called()

    def test_entry_expiry_before_dispatch_never_sends(self):
        w = self.entry_world()
        w.check_action_budget.side_effect = [None, ActionDeadlineExceeded()]
        with self.assertRaisesRegex(RuntimeError, "command stopped"):
            run_verb(w, None, "use-item 117 on=npc:10556", strict=True)
        w.play.use_item_target.assert_not_called()
        w.use_item.assert_not_called()

    def test_bag_and_slot_remain_a_direct_request(self):
        world = self.entry_world()
        run_verb(world, None, "use-item 255 28", strict=True)
        world.use_item.assert_called_once_with(255, 28, ITEM_GUID)
        world.play.find_item.assert_not_called()

    def peons(self, world):
        world.client_catalog.spell_dispel_type = lambda _: None
        world.play.combat.complete_auras.add(516)
        world.play.combat.auras[517] = {0: (0, {"spell_id": 17743, "caster_guid": "517",
                                                       "flags": 2, "remaining_ms": None})}
        return [SimpleNamespace(guid=x, kind="unit", position=lambda: (1., 2., 3.), alive=lambda: True)
                for x in (515, 516, 517)]

    def test_aura_item_selects_a_confirmed_match_and_allows_a_changed_spawn(self):
        for selector, expected in (("aura", 517), ("without-aura", 516)):
            world = self.entry_world()
            peons = self.peons(world)
            world.play.used_targets[("use-item-failed", 10556)] = {expected}

            def select(*args, **kwargs):
                matched = [p for p in peons if kwargs["pred"](p)]
                self.assertEqual([p.guid for p in matched], [expected])
                self.assertIsNone(kwargs["fresh_key"])
                return matched[0]

            world.play.goto_object = select
            world.play._wait = lambda *_: world.casts.receive_failure(struct.pack("<IIB", 19938, 13, 2))
            with self.subTest(selector=selector):
                run_verb(world, None, f"use-item 117 on=npc:10556 {selector}=17743 fail=ok", strict=True)
                self.assertEqual(world.play.use_item_target.call_args.kwargs["target_guid"], expected)
                result = json.loads(world.emit.call_args.kwargs["data"])
                self.assertEqual(result["aura_filter"], {"spell_id": 17743, "without": expected == 516})
                self.assertEqual(result["status"], "rejected")

    def test_changed_aura_after_walk_never_uses_the_item(self):
        for allow in (False, True):
            world = self.entry_world()
            peon = self.peons(world)[2]

            def approach(*args, **kwargs):
                self.assertTrue(kwargs["pred"](peon))
                world.play.combat.auras.clear()
                return peon

            world.play.goto_object = approach
            line = "use-item 117 on=npc:10556 aura=17743"
            if allow:
                run_verb(world, None, line + " fail=ok", strict=True)
                world.play.stuck.assert_not_called()
            else:
                with self.assertRaisesRegex(RuntimeError, "command stopped"):
                    run_verb(world, None, line, strict=True)
            result = json.loads(world.emit.call_args.kwargs["data"])
            self.assertEqual((result["status"], result["sent"]), ("target_changed", False))
            world.play.use_item_target.assert_not_called()
            world.play.face.assert_not_called()

    def test_guid_pins_a_target_even_when_previously_tried_and_retains_ground_aim(self):
        for how in ("on=npc:10556", "at=npc:10556 lift=0"):
            world = self.entry_world()
            p = world.play
            obj = SimpleNamespace(kind="unit", alive=lambda: True, guid=516, position=lambda: (1., 2., 3.))
            p.goto_object.return_value = obj
            p.used_targets[("use-item-failed", 10556)] = {516}
            p._wait = lambda *_: world.casts.receive_failure(struct.pack("<IIB", 19938, 13, 2))
            run_verb(world, None, f"use-item 117 {how} guid=0x204 fail=ok", strict=True)
            kwargs = p.goto_object.call_args.kwargs
            self.assertEqual(kwargs["target_guid"], 516)
            self.assertIsNone(kwargs["fresh_key"])
            result = json.loads(world.emit.call_args.kwargs["data"])
            self.assertEqual(result["approach_guid"], "516")
            use = p.use_item_target.call_args.kwargs
            if how.startswith("on"):
                self.assertTrue(kwargs["pred"](obj))
                self.assertEqual(use["target_guid"], 516)
            else:
                self.assertIsNone(use["target_guid"])
                self.assertEqual(use["dest"], obj.position())

    def test_guid_requires_an_unambiguous_object_selector(self):
        world = self.entry_world()
        for bad in ("guid=1", "self guid=2", "at=1,2,3 guid=1", "on=1 guid=0", "on=1 guid=4 guid=3"):
            with self.subTest(args=bad), self.assertRaises(ValueError):
                run_verb(world, None, "use-item 117 " + bad, strict=True)
        world.play.goto_object.assert_not_called()
        world.play.use_item_target.assert_not_called()

    def test_invalid_aura_selectors_stop_before_item_or_movement(self):
        for args in ("self aura=1", "on=go:10556 aura=1", "at=npc:10556 aura=1", "on=10556 aura=1",
                     "on=npc:10556 aura=0", "on=npc:10556 without-aura=4294967296",
                     "on=npc:10556 aura=1 without-aura=4", "on=npc:10556 aura=1 aura=2"):
            world = self.entry_world()
            with self.subTest(args=args), self.assertRaises(ValueError):
                run_verb(world, None, "use-item 117 " + args, strict=True)
            world.play.goto_object.assert_not_called()
            world.play.use_item_target.assert_not_called()

    def test_only_a_matched_bad_target_excludes_the_spawn(self):
        for reason in (13, 70):
            world = self.entry_world()
            world.play._wait = lambda *_: world.casts.receive_failure(struct.pack("<IIB", 19938, reason, 2))
            run_verb(world, None, "use-item 117 on=10556 fail=ok", strict=True)
            failed = world.play.used_targets.get(("use-item-failed", 10556), set())
            self.assertEqual(failed, {516} if reason == 13 else set())

    def test_ambiguous_item_target_and_invalid_wait_do_not_move_or_use(self):
        for args in ("self on=12", "on=12 at=1,2,3", "wait=nan", "wait=0", "at=nan,2,3"):
            world = self.entry_world()
            with self.subTest(args=args), self.assertRaises(ValueError):
                run_verb(world, None, "use-item 117 " + args, strict=True)
            world.play.goto_object.assert_not_called()
            world.play.walk_to.assert_not_called()
            world.play.use_item_target.assert_not_called()
            world.use_item.assert_not_called()

    def test_item_match_uses_its_own_source_guid_and_sequence(self):
        world = self.build_world()

        def wait(predicate, _timeout):
            self.assertIsNone(world.inventory_failure)
            reply = {"spell_id": 433, "cast_sequence": 2, "caster_guid": "71", "cast_source_guid": "71"}
            with patch("wowcli.gameplay.casting.decode_spell_go", return_value=reply):
                world.casts.receive_success(world.char_guid, None)
                self.assertFalse(predicate())
                reply.update(cast_source_guid=str(ITEM_GUID), cast_sequence=3)
                world.casts.receive_success(world.char_guid, None)
                self.assertFalse(predicate())
                reply.update(cast_sequence=2)
                world.casts.receive_success(world.char_guid, None)
                self.assertTrue(predicate())
            world.play.item_count.return_value = 2

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        world.use_item.assert_called_once_with(255, 28, ITEM_GUID, sequence=2)
        world.pump.assert_called_once_with(0.5)
        self.assertIsNone(world.casts.pending)
        self.assertIsNone(world.casts.item_guid)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(world.emit.call_args.args, ("item_use_result",))
        self.assertEqual((result["status"], result["spell_id"], result["consumed"], result["remaining_in_bags"]),
                         ("executed", 433, 1, 2))

    def test_unit_reference_or_object_requires_a_visible_target_and_preserves_reply(self):
        for arg, kind in (("@focus", "player"), ("999", "go"), ("Friend", "player"), ("self", "player")):
            with self.subTest(arg=arg):
                w = self.build_world()
                w.play.use_item_target = Mock()
                target = 71 if arg == "self" else 999
                w.unit_focus_guid = target
                w.resolve_target = lambda token: int(token) if token.isdecimal() else None
                w.social = SimpleNamespace(names={target: "Friend"})
                w.play.objs[target] = SimpleNamespace(kind=kind, guid=target, position=lambda: (3, 0, 0))

                def wait(predicate, _timeout):
                    reply = {"spell_id": 433, "cast_sequence": 2, "caster_guid": "71",
                             "cast_source_guid": str(ITEM_GUID), "target_guid": "0", "hits": []}
                    w.casts.match_success(71, reply)
                    self.assertTrue(predicate())

                w.play._wait = wait
                run_verb(w, None, f"use-item-confirm 255 28 {arg}", strict=True)
                w.play.use_item_target.assert_called_once_with(255, 28, ITEM_GUID, target_guid=target,
                                                               dest=None, sequence=2)
                report = json.loads(w.emit.call_args.kwargs["data"])
                self.assertEqual((report["requested_target_guid"], report["target_guid"], report["hits"]),
                                 (str(target), "0", []))
                w.use_item.assert_not_called()

    def test_invalid_or_incompatible_targets_never_send_an_item_request(self):
        w = self.build_world()
        w.resolve_target = int
        w.play.use_item_target = Mock()
        w.play.objs[999] = SimpleNamespace(kind="item")
        for arg in ("999", "23423", "self at=1,2,3", "999 self", "-5", "123456789012345678901234"):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                run_verb(w, None, "use-item-confirm 255 28 " + arg, strict=True)
        w.use_item.assert_not_called()
        w.play.use_item_target.assert_not_called()

    def test_ground_use_preserves_request_and_matches_the_item_cast(self):
        world = self.build_world()
        world.play.use_item_target = Mock()

        def wait(predicate, timeout):
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, 6)
            reply = {"spell_id": 42628, "cast_sequence": 2, "caster_guid": "71", "cast_source_guid": str(ITEM_GUID)}
            world.casts.match_success(world.char_guid, reply)
            self.assertTrue(predicate())

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28 at=1603.47,-2270.64,13.07 timeout=6", strict=True)
        world.use_item.assert_not_called()
        world.play.use_item_target.assert_called_once_with(
            255, 28, ITEM_GUID, target_guid=None, dest=(1603.47, -2270.64, 13.07), sequence=2)
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(data["requested_destination"], [1603.47, -2270.64, 13.07])
        self.assertEqual((data["status"], data["consumed"], data["cast_sequence"]), ("executed", 0, 2))

    def test_invalid_ground_use_fails_before_dispatch(self):
        world = self.build_world()
        world.play.use_item_target = Mock()
        for at in ("1,2", "1,2,3,4", "1,nan,3", "inf,1,1", "1,2,1e100", "a,2,3"):
            with self.subTest(at=at), self.assertRaises(ValueError):
                run_verb(world, None, f"use-item-confirm 255 28 at={at}", strict=True)
        world.use_item.assert_not_called()
        world.play.use_item_target.assert_not_called()

    def test_confirm_spends_only_the_remaining_time_on_bag_updates(self):
        world = self.build_world()
        now = 10.0

        def wait(check, timeout):
            nonlocal now
            self.assertAlmostEqual(timeout, 0.25)
            now += 0.20
            world.casts.match_success(71, {"spell_id": 433, "cast_sequence": 2, "caster_guid": "71",
                                           "cast_source_guid": str(ITEM_GUID)})
            self.assertTrue(check())

        world.play._wait = wait
        with patch("time.monotonic", side_effect=lambda: now):
            run_verb(world, None, "use-item-confirm 255 28 timeout=0.25", strict=True)
        world.pump.assert_called_once()
        self.assertAlmostEqual(world.pump.call_args.args[0], 0.05)
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((data["status"], data["sent"]), ("executed", True))

    def test_item_reports_matched_rejection_without_a_stack_change(self):
        world = self.build_world()

        def wait(predicate, _timeout):
            world.inventory_failure = (23, (ITEM_GUID + 1, 0))
            world.casts.receive_failure(struct.pack("<IIB", 433, 70, 1))
            self.assertFalse(predicate())
            world.casts.receive_failure(struct.pack("<IIB", 433, 70, 2))
            self.assertTrue(predicate())

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28 timeout=1", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["reason"], result["consumed"]), ("rejected", 70, 0))
        world.pump.assert_not_called()

    def test_history_blocks_an_item_without_sending_a_cast(self):
        world = self.build_world()
        packed = b"\x00\x00\x20" + struct.pack("<5I", 30000, 117, 30000, 11, 433)
        world.play.combat.receive_history(world.char_guid, ByteReader(packed))
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["cast_sequence"], result["consumed"]), ("cooldown", None, 0))
        self.assertGreater(result["cooldown"]["remaining_ms"], 27000)
        world.use_item.assert_not_called()

    def test_estimate_explains_timeout_without_blocking_the_request(self):
        world = self.build_world()
        world.client_catalog.item_use_cooldown = lambda *_: (11, 10_000, 10_000)
        world.play.combat.observe_item_cast(world.char_guid, 117, 433, world.client_catalog)
        world.play._wait = lambda predicate, _: predicate()
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["estimated_cooldown"]["spell_id"]), ("timed_out", 433))
        world.use_item.assert_called_once_with(255, 28, ITEM_GUID, sequence=2)

    def test_consumption_alone_is_distinct_from_confirmed_spell_execution(self):
        world = self.build_world()

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            world.play.item_count.return_value = 2
            self.assertFalse(predicate())

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["consumed"]), ("consumed", 1))
        self.assertNotIn("spell_id", result)

    def test_ground_item_uses_the_observed_guid_in_both_coordinate_formats(self):
        for coordinates in ("10 20 30", "10,20,30"):
            with self.subTest(coordinates=coordinates):
                world = self.build_world()
                run_verb(world, None, f"use-item-at 255 28 {coordinates}", strict=True)
                world.use_item.assert_called_once_with(255, 28, ITEM_GUID, dest=(10.0, 20.0, 30.0))

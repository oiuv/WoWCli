import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import (BitWriter, ByteReader, PlayState, SMSG_QUESTGIVER_QUEST_FAILED,
                        SMSG_QUESTUPDATE_FAILEDTIMER, UF_PLAYER_QUEST_LOG, WorldClient)
from wowcli.gameplay import currencies, quest_acceptance, quest_progress, quest_rewards, quests, reputation


class QuestFlowTests(unittest.TestCase):
    def test_login_bitmap_and_subsequent_changes_use_one_based_quest_bits(self):
        state = quest_progress.QuestProgress(SimpleNamespace(quest_completion_bit=lambda _: 9))
        self.assertIsNone(state.completed(25152))
        bits = BitWriter()
        bits.bit(0)
        bits.bits(2, 24)
        body = bits.flush() + struct.pack("<IBI", 3, 0, 1135753200) + bytes((0, 1, 4))
        state.receive(quest_progress.INITIAL_SETUP, ByteReader(body))
        self.assertTrue(state.completed(25152))
        state.receive(quest_progress.CLEAR_BIT, ByteReader(struct.pack("<I", 9)))
        self.assertFalse(state.completed(25152))
        state.receive(quest_progress.SET_BIT, ByteReader(struct.pack("<I", 9)))
        self.assertTrue(state.completed(25152))

    def test_quest_history_groups_shared_bits_and_pages_before_querying_titles(self):
        state = quest_progress.QuestProgress(SimpleNamespace(quest_completion_bits={42: 1, 43: 1, 60: 9, 80: 3}))
        state.bits = bytearray([0b00000011, 1])
        world = Mock(char_guid=7)
        world.quest_discovery.quests = {43: {"title": "Second variant"}}

        page = state.history(world, ["min-id=43", "limit=1"], {"min-id": "43", "limit": "1"})
        self.assertEqual((page["status"], page["total_entries"], page["unmapped_set_bits"]), ("partial", 2, 1))
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(page["entries"], [
            {"completion_bit": 1, "shared": True, "mapped_quest_count": 2,
             "quests": [{"quest": 43, "title": "Second variant"}]},
        ])
        world.quest_discovery.prime_quests.assert_called_once_with(world, [])

        world.quest_discovery.prime_quests.reset_mock()
        later = state.history(world, ["offset=1", "limit=1", "titles=0"],
                              {"offset": "1", "limit": "1", "titles": "0"})
        self.assertIsNone(later["next_offset"])
        self.assertEqual(later["entries"][0]["quests"], [{"quest": 60, "title": None}])
        world.quest_discovery.prime_quests.assert_not_called()

    def test_quest_history_tracks_cleared_flags_and_distinguishes_missing_baseline(self):
        state = quest_progress.QuestProgress(SimpleNamespace(quest_completion_bits={42: 1, 80: 3}))
        world = Mock(char_guid=7)
        world.play._wait.side_effect = lambda check, _: check()
        unavailable = state.history(world, [], {})
        self.assertEqual(unavailable["reason"], "completion_bitmap_unavailable")
        self.assertIsNone(unavailable["total_entries"])

        state.bits = bytearray([5])
        state.receive(quest_progress.CLEAR_BIT, ByteReader(struct.pack("<I", 3)))
        remaining = state.history(world, ["titles=0"], {"titles": "0"})
        self.assertEqual(remaining["total_entries"], 1)
        self.assertEqual(remaining["entries"][0]["quests"], [{"quest": 42, "title": None}])

    def test_reset_packet_invalidates_session_receipts_for_the_cleared_bits_only(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = WorldClient("localhost", 8085, b"test" * 10, "test")
        mapping = {42: 1, 43: 1, 80: 3}
        world.quest_progress.catalog = SimpleNamespace(quest_completion_bits=mapping,
                                                       quest_completion_bit=mapping.get)
        world.quest_progress.bits = bytearray([5])
        world.emit = Mock()
        player = world.play
        player.quest_rewarded.update((42, 43, 80, 99))
        player.quest_receipts.update({quest: {"quest": quest} for quest in player.quest_rewarded})

        write_count = BitWriter()
        write_count.bits(2, 22)
        body = write_count.flush() + struct.pack("<II", 1, 2)
        world.auto(quest_progress.CLEAR_BITS, body)
        self.assertEqual((player.quest_status(42), player.quest_status(43)), ("none", "none"))
        self.assertEqual((player.quest_status(80), player.quest_status(99)), ("rewarded", "rewarded"))
        self.assertEqual(set(player.quest_receipts), {80, 99})
        self.assertEqual(world.emit.call_args.args, ("quest_completion_reset",))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), {
            "entries": [{"completion_bit": 1, "quest_ids": [42, 43]}, {"completion_bit": 2, "quest_ids": []}],
            "invalidated_receipts": [42, 43],
        })
        world.auto(quest_progress.SET_BIT, struct.pack("<I", 1))
        self.assertEqual(player.quest_status(42), "rewarded")

    def test_quest_chain_reports_the_limit_and_cycles_without_requerying(self):
        discovery = quests.QuestDiscovery(None)
        discovery.quests = {
            42: {"found": True, "title": "First", "min_level": 1, "next_quest": 43},
            43: {"found": True, "title": "Second", "min_level": 2, "next_quest": 42},
        }
        world = Mock()
        world.play.quest_log.return_value = {43: {}}
        world.play.quest_status.side_effect = {42: "rewarded", 43: "incomplete"}.get
        short = discovery.execute(world, BitWriter, "quest-chain", ["42", "limit=1"])
        self.assertEqual((short["status"], short["stop_reason"], short["continuation_quest"]), ("partial", "limit", 43))
        self.assertEqual(short["steps"][0]["quest_status"], "rewarded")
        cycle = discovery.execute(world, BitWriter, "quest-chain", ["42"])
        self.assertEqual((cycle["stop_reason"], cycle["continuation_quest"]), ("cycle", 42))
        self.assertTrue(cycle["steps"][1]["in_log"])
        world.send_packet.assert_not_called()

    def test_quest_chain_keeps_observed_steps_if_next_reply_is_missing(self):
        discovery = quests.QuestDiscovery(None)
        discovery.quests[42] = {"found": True, "title": "First", "min_level": 1, "next_quest": 43}
        world = Mock()
        world.play.quest_log.return_value = {}
        world.play.quest_status.return_value = "none"
        result = discovery.execute(world, BitWriter, "quest-chain", ["42", "timeout=2"])
        self.assertEqual((result["status"], result["stop_reason"], result["continuation_quest"]),
                         ("partial", "no_reply", 43))
        self.assertEqual([step["quest"] for step in result["steps"]], [42])
        world.send_packet.assert_called_once_with(quests.QUEST_QUERY, struct.pack("<IB", 43, 0))

    def test_wait_for_partial_progress_uses_log_and_objective_id(self):
        world = Mock()
        objective = {"id": 123, "type": 0, "storage": 1, "amount": 4, "object": 456}
        world.quest_discovery.quest.return_value = {"found": True, "objectives": [objective]}
        log = {"state": 0, "counts": [3, 0]}
        world.play.quest_log.return_value = {42: log}
        world.play.quest_status.return_value = "incomplete"

        def wait(check, timeout):
            self.assertEqual(timeout, 3)
            self.assertFalse(check())
            log["counts"][0] += 1
            self.assertFalse(check())
            log["counts"][1] = 2
            return check()

        world.play._wait.side_effect = wait
        result = quest_progress.wait_objective(world, ["42"], {"objective": "123", "count": "2", "timeout": "3"})
        self.assertEqual(result["status"], "reached")
        self.assertEqual((result["initial_progress"], result["objective"]["progress"]), (0, 2))
        self.assertFalse(result["objective"]["complete"])
        self.assertEqual(world.emit.call_args.args, ("quest_objective_wait",))
        world.play._wait.side_effect = lambda check, timeout: check()
        result = quest_progress.wait_objective(world, ["42"], {"objective": "123"})
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(result["objective"]["progress"], 2)
        log["counts"][1] = 4
        self.assertEqual(quest_progress.wait_objective(world, ["42"], {"objective": "123"})["status"], "reached")

    def test_wait_for_trigger_and_terminal_quest_states(self):
        world = Mock()
        definition = {"id": 30, "type": 10, "object": 197, "storage": 1, "amount": 1}
        world.quest_discovery.quest.return_value = {"found": True, "objectives": [definition]}
        world.play.quest_log.return_value = {21: {"counts": [0, 0], "state": 0x200}}
        world.play.quest_status.return_value = "incomplete"
        world.play._wait.side_effect = lambda check, timeout: check()

        def result(**extra):
            return quest_progress.wait_objective(world, ["21"], {"objective": "30", **extra})

        self.assertEqual(result()["status"], "reached")
        world.play.quest_status.return_value = "failed"
        self.assertEqual(result()["status"], "failed")
        world.play.quest_log.return_value = {}
        world.play.quest_status.return_value = "rewarded"
        self.assertEqual(result()["status"], "not_in_log")
        for options in ({"count": "1"}, {"objective": "197"}, {"timeout": "nan"}, {"timeout": "0"}, {"other": "1"}):
            with self.assertRaises(ValueError):
                result(**options)
        definition["type"] = 0
        for count in ("0", "-1", "2"):
            with self.assertRaises(ValueError):
                result(count=count)

    def test_item_objectives_count_what_can_be_turned_in_and_keep_the_log_value(self):
        world = Mock()
        player = world.play
        player.item_count.return_value = 1
        player.equipped_inventory.return_value = [(255, 15, 771, 16114, 1), (255, 16, 772, 567, 1)]
        player.bank_inventory.return_value = [(255, 40, 773, 16114, 5)]
        objective = {"type": 1, "object": 16114, "storage": 1, "amount": 1}
        log = {"counts": [3, 0], "state": 0}
        self.assertEqual(quest_progress.objective_progress(world, objective, log),
                         {"progress": 1, "progress_source": "inventory", "complete": True,
                          "carried_count": 2, "quest_log_progress": 0})
        player.item_count.assert_called_once_with(16114)
        player.bank_inventory.assert_not_called()
        self.assertIsNone(quest_progress.objective_progress(world, objective, None)["progress"])
        player.equipped_inventory.return_value = []
        player.item_count.return_value = 0
        log["counts"][1] = 1
        row = quest_progress.objective_progress(world, objective, log)
        self.assertEqual((row["progress"], row["quest_log_progress"], row["complete"]), (0, 1, False))
        objective["storage"] = -1
        self.assertIsNone(quest_progress.objective_progress(world, objective, log)["quest_log_progress"])

    def test_wait_for_item_uses_live_bags_with_unchanged_quest_slot(self):
        world = Mock()
        objective = {"type": 1, "id": 265117, "amount": 3, "object": 16114, "storage": 1}
        world.quest_discovery.quest.return_value = {"found": True, "objectives": [objective]}
        world.play.quest_log.return_value = {25134: {"counts": [0, 0], "state": 0}}
        world.play.quest_status.return_value = "incomplete"
        world.play.equipped_inventory.return_value = []
        world.play.item_count.side_effect = [1, 2]
        world.play._wait.side_effect = lambda check, timeout: check() or check()
        result = quest_progress.wait_objective(world, ["25134"], {"objective": "265117", "count": "2"})
        self.assertEqual((result["status"], result["initial_progress"]), ("reached", 1))
        self.assertEqual(result["objective"]["progress"], 2)
        self.assertFalse(result["objective"]["complete"])

    def test_area_objective_uses_live_flag_or_saved_counter(self):
        objective = {"type": 10, "object": 197, "storage": 3, "amount": 1}
        live = {"counts": [0, 0, 0, 0], "state": 0x100 << 3}
        saved = {"counts": [0, 0, 0, 1], "state": 0}
        for log in (live, saved):
            with self.subTest(log=log):
                self.assertEqual(quest_progress.objective_progress(None, objective, log),
                                 {"progress": 1, "progress_source": "quest_log", "complete": True})

    def test_quest_resource_requirements_use_character_state_without_a_log_slot(self):
        catalog = SimpleNamespace(
            lookup=lambda _, key: {"name": "Token", "category_id": 1, "precision": 1} if key == 81 else None,
            reputation_factions=lambda *_: {3: {"faction_id": 69, "base_standing": -310, "name": "Darnassus"}},
        )
        world = SimpleNamespace(client_catalog=catalog, char_race=4, char_class=11,
                                currency_wallet=currencies.CurrencyWallet(), reputation=reputation.Reputation(),
                                play=SimpleNamespace(money_copper=lambda: 550))

        def progress(kind, target, amount):
            objective = {"type": kind, "object": target, "storage": -1, "amount": amount}
            return quest_progress.objective_progress(world, objective, None)

        self.assertEqual(progress(8, 0, 500), {"progress": 550, "progress_source": "money",
                                                  "complete": True, "comparison": "at_least"})
        self.assertIsNone(progress(6, 69, -300)["complete"])
        world.reputation.standings[3] = reputation.Standing(offset=10)
        self.assertEqual(progress(6, 69, -300)["progress"], -300)
        self.assertTrue(progress(6, 69, -300)["complete"])
        self.assertFalse(progress(6, 69, -299)["complete"])
        self.assertTrue(progress(7, 69, -300)["complete"])
        self.assertFalse(progress(7, 69, -301)["complete"])
        self.assertEqual(progress(7, 69, -300)["comparison"], "at_most")
        self.assertIsNone(progress(4, 81, 1)["progress"])
        world.currency_wallet.received = True
        self.assertEqual(progress(4, 81, 1)["progress"], 0)
        self.assertFalse(progress(4, 81, 1)["complete"])
        world.currency_wallet.currencies[81] = currencies.Currency(balance=2)
        self.assertEqual(progress(4, 81, 1)["progress"], 2)
        self.assertTrue(progress(4, 81, 1)["complete"])

    def test_high_precision_currency_only_passes_or_fails_a_confirmed_threshold(self):
        wallet = currencies.CurrencyWallet()
        world = SimpleNamespace(currency_wallet=wallet, client_catalog=SimpleNamespace(
            lookup=lambda *_: {"name": "Honor", "category_id": 2, "precision": 100}))
        wallet.currencies[392] = currencies.Currency(balance=2)
        for amount, complete in ((200, True), (201, None), (299, None), (300, False)):
            objective = {"type": 4, "object": 392, "storage": -1, "amount": amount}
            with self.subTest(amount=amount):
                result = quest_progress.objective_progress(world, objective, None)
                self.assertIsNone(result["progress"])
                self.assertEqual(result["progress_range"], {"min": 200, "max": 299})
                self.assertIs(result["complete"], complete)

    def test_quest_journal_reads_and_counts_down_the_realm_deadline(self):
        quest, start = 3522, 1800000000
        world = SimpleNamespace(emit=Mock(), quest_discovery=SimpleNamespace(prime_quests=Mock(), quests={}))
        world.quest_progress = quest_progress.QuestProgress(None)
        player = world.play = PlayState(world)
        fields = {UF_PLAYER_QUEST_LOG: quest, UF_PLAYER_QUEST_LOG + 14: start + 300}
        player.me = lambda: SimpleNamespace(fields=fields)
        with patch("wowcli.gameplay.quest_progress.time.time", side_effect=(start, start + 13, start + 301)):
            for remaining in (300, 287, 0):
                world.quest_progress.journal(world, [str(quest)])
                result = json.loads(world.emit.call_args.kwargs["data"])["quests"][0]
                self.assertEqual(result["timer"], {"deadline_unix": start + 300,
                                                    "remaining_seconds": remaining, "source": "quest_log"})
                self.assertEqual(result["status"], "incomplete")
        for sentinel in (0, 1):
            fields[UF_PLAYER_QUEST_LOG + 14] = sentinel
            self.assertIsNone(quest_progress.timer_snapshot(player.quest_log()[quest]))

    def test_timer_failure_updates_status_without_confusing_a_reward_rejection(self):
        quest, end = 3522, 1800000300
        world = SimpleNamespace(emit=Mock())
        player = PlayState(world)
        player.quest_log = lambda: {quest: {"state": 0, "deadline_unix": end}}
        player._on_packet(SMSG_QUESTGIVER_QUEST_FAILED, struct.pack("<II", quest, 50))
        self.assertEqual(player.quest_status(quest), "incomplete")
        world.emit.assert_not_called()

        player._on_packet(SMSG_QUESTUPDATE_FAILEDTIMER, struct.pack("<I", quest))
        self.assertEqual(player.quest_status(quest), "failed")
        self.assertEqual(world.emit.call_args.args, ("quest_timer_failed",))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), {"quest": quest, "deadline_unix": end})

    def test_offer_keeps_server_giver_and_each_reward_quantity(self):
        values = [0] * 72
        values[1], values[59], values[53], values[64] = 25152, 3143, 80, 7
        values[25], values[37], values[61], values[40], values[30] = 2, 159, 2, 117, 3
        values[56], values[70], values[19] = 1, 6948, 1
        bits = BitWriter()
        bits.bits(0, 42)
        bits.bits(5, 9)
        bits.bits(0, 19)
        bits.bits(4, 12)
        bits.bits(0b00101, 5)
        body = struct.pack("<72I", *values) + bits.flush() + b"QuestDone\x10"
        offer = quest_rewards.decode_offer(ByteReader(body))
        self.assertEqual((offer["giver_guid"], offer["title"], offer["reward_text"], offer["xp"], offer["money_copper"]),
                         ("17", "Quest", "Done", 80, 7))
        self.assertEqual(offer["choices"], [{"entry": 159, "count": 2}, {"entry": 117, "count": 3}])
        self.assertEqual(offer["items"], [{"entry": 6948, "count": 1}])

    def test_claim_waits_for_a_new_receipt_and_log_removal(self):
        quest, cash = 25152, 100
        active = {quest: {}}
        before = {"quest": quest, "xp": 25}
        player = SimpleNamespace(
            me=lambda: SimpleNamespace(u64=lambda _: cash), quest_log=lambda: active,
            offer={"quest": quest, "giver_guid": "17", "choices": [{"entry": 159, "count": 2}], "items": []},
            quest_receipts={quest: before}, item_count=lambda _: 1 if active else 3,
        )
        world = SimpleNamespace(play=player, quest_reward=Mock(), emit=Mock())

        def wait(predicate, _timeout):
            nonlocal cash
            self.assertFalse(predicate())
            player.quest_receipts[quest] = dict(before)
            self.assertFalse(predicate())
            active.clear()
            cash += 7
            return predicate()

        player._wait = wait
        result = quest_rewards.claim(world, quest, 159, 0)
        world.quest_reward.assert_called_once_with(quest, 159, 17)
        self.assertEqual((result["status"], result["wallet_delta"]), ("rewarded", 7))
        self.assertEqual(result["item_deltas"], [{"entry": 159, "count_delta": 2}])
        self.assertIsNone(player.offer)

    def test_claim_waits_for_a_fresh_same_giver_followup_and_checks_the_log(self):
        quest, following = 25152, 25126
        active = {quest: {}}
        promised = {"quest": following, "giver_guid": "17", "title": "Cutting Teeth",
                    "flags": quest_acceptance.QUEST_FLAGS_AUTO_ACCEPT}
        player = SimpleNamespace(
            me=lambda: SimpleNamespace(u64=lambda _: 0), item_count=lambda _: 0, quest_log=lambda: active,
            quest_status=lambda q: "incomplete" if q in active else "none",
            offer={"quest": quest, "giver_guid": "17", "items": [], "choices": [], "may_offer_next_quest": True},
            quest_details=promised, quest_receipts={},
        )
        world = SimpleNamespace(play=player, quest_reward=Mock(), emit=Mock())

        def receipt():
            player.quest_receipts[quest] = {"quest": quest}
            active.clear()
            # A dialog from a different giver is not a follow-up to this reward.
            player.quest_details = dict(promised, giver_guid="99")

        def same_giver():
            player.quest_details = dict(promised)

        def auto_accept():
            active[following] = {}

        updates = iter((receipt, same_giver, auto_accept))

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            next(updates)()
            return predicate()

        player._wait = wait
        result = quest_rewards.claim(world, quest, None, 0)
        self.assertEqual(result["status"], "rewarded")
        self.assertEqual(result["followup"], {"quest": following, "title": "Cutting Teeth", "giver_guid": "17",
                                             "status": "accepted", "quest_status": "incomplete",
                                             "added_to_log": True})
        world.quest_reward.assert_called_once_with(quest, 0, 17)

    def test_full_inventory_claim_keeps_the_offer_available_for_retry(self):
        quest = 25152
        active = {quest: {}}
        offer = {"quest": quest, "giver_guid": "17", "choices": [], "items": [{"entry": 159, "count": 1}]}
        player = SimpleNamespace(
            me=lambda: SimpleNamespace(u64=lambda _: 0), quest_log=lambda: active,
            offer=offer, quest_receipts={}, item_count=lambda _: 0 if active else 1,
            _wait=lambda check, _: check(),
        )
        world = SimpleNamespace(play=player, quest_reward=Mock(), emit=Mock())

        def reject(*_):
            player.quest_reward_error = (1, quest, 50)
            player.offer = dict(offer)

        world.quest_reward.side_effect = reject
        failed = quest_rewards.claim(world, quest, None, 0)
        self.assertEqual((failed["status"], failed["inventory_reason"]), ("rejected", "inventory_full"))
        self.assertTrue(failed["offer_open"])
        self.assertIn(quest, active)

        def accept(*_):
            active.clear()
            player.quest_receipts[quest] = {"quest": quest}

        world.quest_reward.side_effect = accept
        retried = quest_rewards.claim(world, quest, None, 0)
        self.assertEqual(retried["status"], "rewarded")
        self.assertFalse(retried["offer_open"])
        self.assertEqual(retried["item_deltas"], [{"entry": 159, "count_delta": 1}])

    def test_outside_choice_is_rejected_before_sending(self):
        player = SimpleNamespace(offer={"quest": 25152, "choices": [{"entry": 159}]})
        world = SimpleNamespace(play=player, quest_reward=Mock())
        with self.assertRaisesRegex(ValueError, "outside the offered choices"):
            quest_rewards.claim(world, 25152, 117, 0)
        world.quest_reward.assert_not_called()

    def test_abandon_waits_for_the_slot_update_and_subsequent_call_is_a_noop(self):
        quest = 25172
        active = {quest: {"slot": 4}}
        player = SimpleNamespace(me=lambda: object(), quest_log=lambda: active)
        world = SimpleNamespace(play=player, send_packet=Mock(), emit=Mock())

        def wait(predicate, timeout):
            self.assertEqual(timeout, 8)
            self.assertFalse(predicate())
            active.clear()
            return predicate()

        player._wait = wait
        result = quest_progress.abandon(world, [str(quest)], {})
        self.assertEqual(result, {"quest": quest, "slot": 4, "status": "abandoned"})
        self.assertEqual(quest_progress.abandon(world, [str(quest)], {}),
                         {"quest": quest, "status": "not_in_log"})
        world.send_packet.assert_called_once_with(quest_progress.REMOVE_QUEST, bytes((4,)))

    def test_log_removal_discards_only_the_ended_quest_attempt(self):
        removed, active = 25172, 25127
        player = PlayState(SimpleNamespace())
        player.quest_log = lambda: {active: {"state": 0, "counts": [0]}}
        player.quest_prev = {removed: (0, (4,)), active: (0, (0,))}
        player.quest_credit = {(removed, 39317): (4, 7), (active, 4862): (1, 8)}
        player.quest_completed_pkt.add(removed)
        player.quest_failed.add(removed)
        player.offer = {"quest": removed}
        outstanding = {"quest": active}
        player.request_items = outstanding

        player._quest_diff()

        self.assertEqual(player.quest_credit, {(active, 4862): (1, 8)})
        self.assertNotIn(removed, player.quest_completed_pkt)
        self.assertNotIn(removed, player.quest_failed)
        self.assertIsNone(player.offer)
        self.assertIs(player.request_items, outstanding)


    def test_raid_warning_is_limited_to_unfinished_kill_credit_on_non_raid_quests(self):
        world = SimpleNamespace(party=SimpleNamespace(group={"raid": True}), play=Mock())
        world.play.item_count.return_value = 0
        world.play.equipped_inventory.return_value = []
        log = {"counts": [0, 0, 0, 1, 0]}
        definition = {"quest": 30143, "flags": 0, "category": 0, "objectives": [
            {"type": kind, "amount": 1, "storage": index, "object": 512} for index, kind in enumerate((0, 9, 1, 0, 3))
        ]}

        def warnings(status="incomplete", **overrides):
            rows = quest_progress.quest_objectives(world, dict(definition, **overrides), log, status)
            return [(row["storage"], row["credit_warning"]) for row in rows if "credit_warning" in row]

        self.assertEqual(warnings(), [(0, "raid_group"), (1, "raid_group")])
        self.assertNotIn("credit_warning", definition["objectives"][0])
        for category in (62, 88, 89):
            self.assertEqual(warnings(category=category), [])
        self.assertEqual(warnings(category=83, quest=32431), [])
        self.assertEqual(warnings(flags=0x40), [])
        self.assertEqual(warnings("failed"), [])
        self.assertEqual(warnings("complete"), [])
        world.party.group["raid"] = False
        self.assertEqual(warnings(), [])
        world.party.group = None
        self.assertEqual(warnings(), [])

    def test_group_updates_refresh_tracking_without_changing_quest_counts(self):
        from wowcli.cli import QUEST_TRACKING_UPDATES
        from wowcli.gameplay import party_packets

        self.assertIn(party_packets.ROSTER, QUEST_TRACKING_UPDATES)
        quest = 30143
        objective = {"id": 263868, "type": 0, "storage": 0, "object": 58572, "amount": 1, "flags": 0}
        definition = {"found": True, "quest": quest, "category": 0, "flags": 0, "objectives": [objective]}
        discovery = SimpleNamespace(quest=Mock(return_value=definition), quests={quest: definition})
        progress = quest_progress.QuestProgress(None)
        world = SimpleNamespace(emit=Mock(), quest_discovery=discovery, party=SimpleNamespace(group=None))
        player = world.play = PlayState(world)
        player.me = lambda: SimpleNamespace(fields={UF_PLAYER_QUEST_LOG: quest})
        progress.track(world, [str(quest)])

        for group, warning in [({"raid": True}, "raid_group"), ({"raid": False}, None)]:
            world.party.group = group
            world.emit.reset_mock()
            progress.observe_tracking(world)
            self.assertEqual(world.emit.call_args.args, ("quest_progress_changed",))
            update = json.loads(world.emit.call_args.kwargs["data"])
            self.assertEqual(update["changed_objectives"], [263868])
            row = update["progress"]["objectives"][0]
            self.assertEqual((row["progress"], row["complete"], row.get("credit_warning")), (0, False, warning))

    def test_tracking_reports_event_credit_and_waits_for_other_required_objectives(self):
        quest, event_id, kill_id, optional_id = 27152, 261620, 261619, 266666
        objectives = [
            {"id": event_id, "type": 10, "storage": 1, "object": 0xFFFFFFFF, "amount": 0, "flags": 0},
            {"id": kill_id, "type": 0, "storage": 0, "object": 45155, "amount": 1, "flags": 0},
            {"id": optional_id, "type": 0, "storage": 2, "object": 45156, "amount": 1, "flags": 4},
        ]
        definition = {"found": True, "title": "Test quest", "next_quest": 27153, "objectives": objectives}
        discovery = SimpleNamespace(quest=Mock(return_value=definition), quests={quest: definition})
        progress = quest_progress.QuestProgress(None)
        world = SimpleNamespace(emit=Mock(), quest_discovery=discovery, quest_progress=progress)
        player = world.play = PlayState(world)
        fields = {}
        player.me = lambda: SimpleNamespace(fields=fields)
        progress.track(world, [str(quest)])
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["progress"]["status"]), ("tracking", "none"))

        fields[UF_PLAYER_QUEST_LOG] = quest
        progress.observe_tracking(world)
        accepted = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(accepted["progress"]["remaining_objectives"], [event_id, kill_id])

        fields[UF_PLAYER_QUEST_LOG + 1] = 0x100 << 1
        progress.observe_tracking(world)
        first = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((first["progress"]["status"], first["changed_objectives"]), ("incomplete", [event_id]))
        self.assertEqual(first["progress"]["remaining_objectives"], [kill_id])
        world.emit.reset_mock()
        progress.observe_tracking(world)
        world.emit.assert_not_called()

        fields[UF_PLAYER_QUEST_LOG + 2] = 1
        fields[UF_PLAYER_QUEST_LOG + 1] |= 1
        progress.observe_tracking(world)
        done = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((done["previous_status"], done["progress"]["status"]), ("incomplete", "complete"))
        self.assertEqual(done["changed_objectives"], [kill_id])
        self.assertEqual(done["progress"]["remaining_objectives"], [])
        self.assertEqual(done["progress"]["next_quest"], 27153)

        progress.track(world, ["off"])
        world.emit.reset_mock()
        progress.observe_tracking(world)
        world.emit.assert_not_called()

    def test_player_kill_counts_arrive_before_the_slot_and_do_not_count_creature_kills(self):
        quest = 13233
        objectives = [{"type": 0, "object": 329, "amount": 2},
                      {"type": 9, "object": 329, "amount": 15}]
        world = SimpleNamespace(emit=Mock(), quest_discovery=SimpleNamespace(quests={quest: {"objectives": objectives}}))
        player = PlayState(world)
        player.quest_credit[(quest, 329)] = (1, 2)
        for count in (5, 6):
            player.on_packet(0x0256, struct.pack("<II", quest, count))
            self.assertEqual(world.emit.call_args.args, ("quest_credit",))
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]),
                             {"quest": quest, "type": 9, "object": 329, "count": count, "required": 15})
        self.assertEqual(player.quest_credit, {(quest, 329): (1, 2)})
        self.assertEqual(world.emit.call_count, 2)

    def test_player_kill_credit_without_cached_quest_keeps_unknown_fields_null(self):
        world = SimpleNamespace(emit=Mock(), quest_discovery=SimpleNamespace(quests={}))
        quest_progress.player_kill_credit(world, struct.pack("<II", 13234, 3))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]),
                         {"quest": 13234, "type": 9, "object": None, "count": 3, "required": None})

    def test_malformed_player_kill_credit_never_updates_the_session(self):
        world = SimpleNamespace(emit=Mock(), quest_discovery=SimpleNamespace(quests={}))
        player = PlayState(world)
        valid = struct.pack("<II", 13233, 1)
        with patch("wowcli.cli.log"):
            for body in (valid[:-1], valid + b"x", bytes(8), struct.pack("<II", 13233, 0)):
                player.on_packet(quest_progress.PLAYER_KILL_CREDIT, body)
        world.emit.assert_not_called()

    def test_quest_log_can_revoke_completion_after_progress_is_lost(self):
        quest = 27152
        player = PlayState(SimpleNamespace())
        player.quest_log = lambda: {quest: {"state": 0, "counts": [0]}}
        player.quest_prev = {quest: (1, (0,))}
        player.quest_completed_pkt.add(quest)
        player._quest_diff()
        self.assertEqual(player.quest_status(quest), "incomplete")

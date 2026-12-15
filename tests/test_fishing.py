import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import fishing, loot


GUID = 0xF11000000012ABCD
OWNER = 0x0700000000000041


def _animation(guid, despawn=False):
    value = guid.to_bytes(8, "little")
    masks = BitWriter()
    for index in (4, 7, 1, 0, 5, 3, 2):
        masks.bit(bool(value[index]))
    masks.bit(despawn)
    masks.bit(bool(value[6]))
    seq = bytes(value[index] ^ 1 for index in (5, 6, 7, 3, 4, 0, 2, 1) if value[index])
    return ByteReader(masks.flush() + struct.pack("<I", 100) + seq)


def _bobber(guid=GUID, owner=OWNER):
    return SimpleNamespace(kind="go", guid=guid, u32=lambda _: 17 << 8,
                           u64=lambda _: owner, position=lambda: (10, 20, 30))


class FishingTests(unittest.TestCase):
    def test_bite_requires_the_players_new_bobber_and_a_non_despawn_animation(self):
        attempt = fishing.Fishing(8, 18)
        attempt.phase = "casting"
        world = SimpleNamespace(play=SimpleNamespace(objs={GUID: _bobber(owner=123)}), char_guid=OWNER, emit=Mock())
        attempt.receive(world, fishing.CUSTOM_ANIM, _animation(GUID))
        self.assertEqual(attempt.phase, "casting")
        world.play.objs[GUID] = _bobber()
        attempt.previous_bobbers.add(GUID)
        attempt.receive(world, fishing.CUSTOM_ANIM, _animation(GUID))
        self.assertEqual(attempt.phase, "casting")
        attempt.previous_bobbers.clear()
        attempt.receive(world, fishing.CUSTOM_ANIM, _animation(GUID, despawn=True))
        self.assertEqual(attempt.phase, "casting")
        attempt.receive(world, fishing.CUSTOM_ANIM, _animation(GUID))
        self.assertEqual((attempt.phase, attempt.bobber), ("bite", GUID))
        world.emit.assert_called_once()

    def test_one_attempt_reels_after_bite_and_reports_verified_loot(self):
        attempt = fishing.Fishing(8, 18)
        windows = loot.LootSession()
        player = SimpleNamespace(me=lambda: object(), is_dead=lambda: False,
                                 known_spells={131474, 7620}, objs={})
        world = SimpleNamespace(play=player, char_guid=OWNER, loot_state=windows, emit=Mock())

        def wait(check, _timeout):
            if attempt.phase == "casting":
                player.objs[GUID] = _bobber()
                self.assertFalse(check())
                self.assertEqual(attempt.phase, "waiting")
                attempt.receive(world, fishing.CUSTOM_ANIM, _animation(GUID))
            return check()

        def use(guid):
            self.assertEqual(guid, GUID)
            self.assertEqual(attempt.phase, "reeling")
            windows.windows[GUID] = {}

        player._wait = wait
        world.casts = SimpleNamespace(run=Mock(return_value={"status": "executed"}))
        world.gameobject_use = Mock(side_effect=use)
        summary = {"items": [{"entry": 6291, "count": 1, "status": "taken"}],
                   "money": {"status": "empty"}, "close_status": "closed"}
        with patch.object(loot, "collect_all", return_value=summary) as collect:
            result = attempt.run(world, BitWriter, 985, 30)
        world.casts.run.assert_called_once_with(world, 131474, None, 5.0)
        world.gameobject_use.assert_called_once_with(GUID)
        collect.assert_called_once_with(world, BitWriter, 0.0, 985, keep_incomplete=True)
        self.assertEqual((result["status"], result["items_caught"], result["loot"]), ("caught", 1, summary))

    def test_escape_ends_attempt_without_reeling_or_collecting(self):
        attempt = fishing.Fishing(8, 18)
        player = SimpleNamespace(me=lambda: object(), is_dead=lambda: False,
                                 known_spells={131474}, objs={})
        world = SimpleNamespace(play=player, char_guid=OWNER, loot_state=loot.LootSession(), emit=Mock(),
                                casts=SimpleNamespace(run=Mock(return_value={"status": "executed"})),
                                gameobject_use=Mock())

        def wait(check, _timeout):
            attempt.receive(world, fishing.ESCAPED, ByteReader(b""))
            return check()

        player._wait = wait
        with patch.object(loot, "collect_all") as collect:
            self.assertEqual(attempt.run(world, BitWriter, 985, 30)["status"], "escaped")
        collect.assert_not_called()
        world.gameobject_use.assert_not_called()

    def test_partial_collection_can_keep_the_loot_window_open(self):
        window = {"money_copper": 0, "source_guid": GUID, "loot_guid": GUID,
                  "items": [{"available": True, "entry": 6291, "slot": 0, "count": 1}]}
        state = loot.LootSession()
        state.windows[GUID] = window
        world = SimpleNamespace(play=SimpleNamespace(_wait=lambda check, _timeout: check()), loot_state=state,
                                emit=Mock())
        failed = [{"entry": 6291, "status": "rejected", "inventory_error": 50}]
        with patch.object(loot, "_take", return_value=(failed, None)), patch.object(loot, "_close") as close:
            result = loot.collect_all(world, BitWriter, 0, 985, keep_incomplete=True)
        close.assert_not_called()
        self.assertEqual((result["close_status"], result["items"]), ("open", failed))

class FishingPoolTests(unittest.TestCase):
    POOL = 0xF110000000000025
    OTHER = 0xF11000000000002A

    def setup_attempt(self, *, landing=(10, 20, 30), source=POOL):
        self.attempt = attempt = fishing.Fishing(8, 18)
        self.pool = pool = SimpleNamespace(kind="go", guid=self.POOL, entry=3100, u32=lambda _: 25 << 8,
                                           position=lambda: (10, 20, 30))
        player = SimpleNamespace(me=lambda: object(), is_dead=lambda: False, known_spells={131474},
                                 objs={pool.guid: pool}, cast_control=SimpleNamespace(active=None))
        discovery = SimpleNamespace(game_objects={3100: {"name": "School", "fishing_radius": 4}}, prime_givers=Mock())
        self.world = world = SimpleNamespace(play=player, map_id=0, pos=(0, 20, 30), char_guid=OWNER,
                                            _mguid=lambda: OWNER, quest_discovery=discovery,
                                            casts=SimpleNamespace(run=Mock(return_value={"status": "executed"})),
                                            emit=Mock(), loot_state=loot.LootSession(), move_face=Mock(),
                                            send_packet=Mock())

        def wait(check, _timeout):
            if attempt.phase == "casting":
                player.objs[GUID] = bobber = _bobber()
                bobber.position = lambda: landing
                if check():
                    return True
                attempt.receive(world, fishing.CUSTOM_ANIM, _animation(GUID))
            return check()

        def use(guid):
            self.assertEqual(guid, GUID)
            world.loot_state.windows[source] = {"source_guid": source, "loot_type": fishing.FISHING_LOOT}

        player._wait = wait
        world.gameobject_use = Mock(side_effect=use)

    def test_named_pool_confirms_its_source_and_interacts_only_with_the_bobber(self):
        self.setup_attempt()
        world = self.world
        summary = {"items": [{"status": "taken", "count": 1}], "close_status": "closed"}
        with patch.object(loot, "collect_all", return_value=summary) as collect:
            result = self.attempt.run(world, BitWriter, 985, 30, pool_guid=self.POOL)
        self.assertEqual(result["status"], "caught")
        self.assertEqual(result["loot_source_guid"], str(self.POOL))
        self.assertEqual(result["pool"]["guid"], str(self.POOL))
        world.move_face.assert_called_once_with(0.)
        world.casts.run.assert_called_once_with(world, 131474, None, 5.)
        world.gameobject_use.assert_called_once_with(GUID)
        collect.assert_called_once()

    def test_missed_school_cancels_only_the_observed_fishing_channel(self):
        self.setup_attempt(landing=(10, 28, 30))
        self.world.play.cast_control.active = SimpleNamespace(kind="channel", spell_id=131476)
        result = self.attempt.run(self.world, BitWriter, 985, 30, pool_guid=self.POOL)
        self.assertEqual(result["status"], "missed_pool")
        self.assertTrue(result["cancel_requested"])
        self.world.send_packet.assert_called_once_with(fishing.CANCEL_CHANNELING, struct.pack("<I", 131476))
        self.world.gameobject_use.assert_not_called()

    def test_preview_and_unexpected_source_leave_loot_untouched(self):
        self.setup_attempt(source=self.OTHER)
        with patch.object(loot, "collect_all") as collect:
            preview = self.attempt.run(self.world, BitWriter, 985, 30, pool_guid=self.POOL, preview=True)
            self.assertEqual(preview["status"], "ready")
            self.world.move_face.assert_not_called()
            self.world.casts.run.assert_not_called()
            result = self.attempt.run(self.world, BitWriter, 985, 30, pool_guid=self.POOL)
        self.assertEqual(result["status"], "different_loot_source")
        self.assertEqual(result["loot_source_guid"], str(self.OTHER))
        collect.assert_not_called()

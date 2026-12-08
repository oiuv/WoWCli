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
        with patch.object(loot, "_take", return_value=failed), patch.object(loot, "_close") as close:
            result = loot.collect_all(world, BitWriter, 0, 985, keep_incomplete=True)
        close.assert_not_called()
        self.assertEqual((result["close_status"], result["items"]), ("open", failed))

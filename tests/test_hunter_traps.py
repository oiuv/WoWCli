import json
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameplay import hunter_traps


class HunterTrapTests(unittest.TestCase):
    def setUp(self):
        self.target = SimpleNamespace(guid=41, entry=94, kind="unit", u64=lambda _: 0, position=lambda: (15.0, 0.0, 4.0))
        self.traps = []
        self.auras = {}
        player = SimpleNamespace(known_spells={1499, 13813, 77769}, spellbook_seen=True, me=Mock(),
                                 is_dead=lambda: False, on_taxi=lambda: False, pending_worldport=None,
                                 combat=SimpleNamespace(auras=self.auras, blocking_cooldown=lambda *_, **__: None),
                                 objs={41: self.target}, _wait=lambda condition, *_args, **_kw: condition(),
                                 objects_of=lambda entry, kinds: [obj for obj in self.traps if obj.entry == entry])
        self.world = SimpleNamespace(play=player, char_guid=10, pos=(0.0, 0.0, 4.0), map_id=0,
                                     client_catalog=None, casts=Mock(), emit=Mock(),
                                     combat_log=SimpleNamespace(events=[], sequence=3))

    def call(self, *args):
        positions = [arg for arg in args if "=" not in arg]
        options = dict(arg.split("=", 1) for arg in args if "=" in arg)
        hunter_traps.execute(self.world, Mock(), 100, (101, 102), args, positions, options)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def trap(self, guid, owner):
        return SimpleNamespace(guid=guid, entry=2561, u64=lambda _: owner,
                               position=lambda: (15.0, 0.0, 4.0), go_state=1)

    def test_remote_requires_launcher_and_preview_stays_read_only(self):
        blocked = self.call("place", "freezing", "at=15,0,4")
        self.assertEqual(blocked["status"], "launcher_required")
        self.auras[10] = {1: (monotonic(), {"spell_id": 77769, "caster_guid": "10"})}
        preview = self.call("place", "freezing", "at=15,0,4", "preview=1")
        far = self.call("place", "freezing", "at=41,0,4")
        self.assertEqual((preview["status"], preview["effective_spell_id"], far["status"]),
                         ("ready", 60192, "out_of_range"))
        self.world.casts.run.assert_not_called()

    def test_placement_matches_new_owned_trap_and_preserves_base_cast(self):
        self.auras[10] = {1: (monotonic(), {"spell_id": 77769, "caster_guid": "10"})}
        self.traps.append(self.trap(50, 10))

        def cast(*_, **__):
            self.traps.extend((self.trap(51, 99), self.trap(52, 10)))
            return {"status": "executed", "spell_id": 60192}

        self.world.casts.run.side_effect = cast
        result = self.call("place", "freezing", "at=15,0,4")
        self.assertEqual((result["status"], result["placement"]["guid"], result["placement_offset_yards"]),
                         ("placed", "52", 0))
        self.assertEqual(self.world.casts.run.call_args.args[1], 1499)
        self.assertEqual(self.world.casts.run.call_args.kwargs["fallback_override"]["spell_id"], 60192)

    def test_target_cast_ice_reports_missing_owner_identity(self):
        self.world.resolve_target = lambda value: int(value)
        self.auras[41] = {
            3: (monotonic(), {"spell_id": 135299, "caster_guid": "41", "remaining_ms": 5000}),
            4: (monotonic(), {"spell_id": 135299, "caster_guid": "99", "remaining_ms": 5000}),
        }
        result = self.call("effects", "ice", "41")
        aura, = result["auras"]
        self.assertEqual((aura["caster_guid"], aura["owner_verified"]), ("41", False))

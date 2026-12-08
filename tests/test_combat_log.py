import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import combat_log


class CombatLogTests(unittest.TestCase):
    def test_direct_heal_has_independent_caster_target_and_effective_amount(self):
        healer = 0x0700000000011322
        target = 0x0700000011240003
        caster_bytes, target_bytes = (guid.to_bytes(8, "little") for guid in (healer, target))
        bits = BitWriter()
        mask = ((target_bytes, 0), (caster_bytes, 2), (caster_bytes, 6), (target_bytes, 2), True,
                (caster_bytes, 3), (caster_bytes, 0), (caster_bytes, 5), (target_bytes, 3), False,
                (target_bytes, 7), (target_bytes, 5), (caster_bytes, 7), (target_bytes, 4), False,
                False, (caster_bytes, 4), (caster_bytes, 1), (target_bytes, 1), (target_bytes, 6))
        for entry in mask:
            bits.bit(entry if isinstance(entry, bool) else bool(entry[0][entry[1]]))
        order = ((caster_bytes, 2), (target_bytes, 6), (caster_bytes, 5), (caster_bytes, 3),
                 (target_bytes, 7), (caster_bytes, 7), (caster_bytes, 6), (caster_bytes, 1),
                 (target_bytes, 2), (target_bytes, 4), (target_bytes, 3), (target_bytes, 0),
                 (target_bytes, 5), (caster_bytes, 0), (target_bytes, 1), (caster_bytes, 4))
        packed = bytes(parts[index] ^ 1 for parts, index in order if parts[index])
        packet = ByteReader(struct.pack("<4I", 2061, 10, 110, 35) + bits.flush() + packed)
        source_id, target_id, heal = combat_log.decode_heal(packet)
        self.assertEqual((source_id, target_id, packet.remaining()), (healer, target, 0))
        self.assertEqual(heal, {"type": "heal", "method": "spell", "spell_id": 2061, "amount": 110,
                                "effective_amount": 75, "overheal": 35, "absorbed": 10, "critical": True})

    def test_queries_filter_observed_rows_and_only_own_combat_streams(self):
        journal = combat_log.CombatLog()
        world = SimpleNamespace(char_guid=1, play=SimpleNamespace(objs={}), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))
        journal.record(world, 3, 4, {"type": "heal"})
        journal.record(world, 2, 1, {"type": "damage"})
        journal.record(world, 1, 2, {"type": "kill"})
        self.assertEqual(world.emit.call_count, 2)

        journal.execute(world, [], {"limit": "1"})
        event = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual([row["type"] for row in event["events"]], ["kill"])
        journal.execute(world, ["all"], {"type": "heal"})
        event = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual([row["source_guid"] for row in event["events"]], ["3"])
        journal.execute(world, ["2"], {"type": "damage"})
        event = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual([row["target_guid"] for row in event["events"]], ["1"])

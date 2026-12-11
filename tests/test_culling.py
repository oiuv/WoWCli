import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import culling, world_states


class CullingProgressTests(unittest.TestCase):
    def test_reports_initial_count_and_live_updates_until_the_counter_closes(self):
        progress = culling.CrateProgress()
        world = SimpleNamespace(map_id=culling.MAP_ID, culling=progress, emit=Mock())
        count = BitWriter()
        count.bits(2, 21)
        packet = struct.pack("<III", 595, 4100, 4100) + count.flush() + struct.pack("<iIiI", 1, 3479, 0, 3480)
        zone, fields = world_states.decode_initial(ByteReader(packet), world.map_id)
        self.assertEqual(zone, 4100)
        progress.observe(world, fields)
        run_verb(world, None, "culling-crates", strict=True)
        initial = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(initial, {"status": "in_progress", "map_id": 595, "revealed": 0,
                                   "required": 5, "displayed": True})

        progress.observe(world, {3480: 5})
        progress.observe(world, {3479: 0})
        complete = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((complete["status"], complete["revealed"], complete["displayed"]), ("complete", 5, False))
        progress.reset()
        self.assertIsNone(progress.snapshot(595)["revealed"])
        self.assertEqual(progress.snapshot(1)["status"], "outside_instance")

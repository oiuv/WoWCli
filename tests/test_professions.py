import unittest
from types import SimpleNamespace

from wowcli.gameplay.professions import skill_ranks


class ProfessionTests(unittest.TestCase):
    def test_rank_and_cap_reads_both_packed_skill_lanes(self):
        base = 42
        values = {
            base: 129 | (164 << 16),
            base + 64: 1 | (2 << 16),
            base + 128: 4 | (100 << 16),
            base + 192: 12345,
            base + 256: 75 | (150 << 16),
        }
        player = SimpleNamespace(u32=lambda field: values.get(field, 0))
        self.assertEqual(list(skill_ranks(player, base)), [
            {"skill_id": 129, "tier": 1, "rank": 4, "max_rank": 75},
            {"skill_id": 164, "tier": 2, "rank": 100, "max_rank": 150},
        ])

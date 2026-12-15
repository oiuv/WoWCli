import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import combat_log


class CombatLogTests(unittest.TestCase):
    def test_building_receipts_keep_vehicle_player_and_gate_distinct(self):
        player, source, target = 0x0700000000000004, 0xF13000706D0049F4, 0xF11002E6C100084A
        world = SimpleNamespace(char_guid=player, emit=Mock(),
                                play=SimpleNamespace(objs={source: SimpleNamespace(entry=28781)}),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))
        wire = bytes.fromhex("32 77 eb c0 bb 00 00 f0 09 f0 4b 11 48 31 a0 0f 00 00 03 05 f5 06 c0 6c e7 71")
        log = combat_log.CombatLog()
        row = log.receive(world, 0x14BF, ByteReader(wire))
        self.assertEqual((row["source_guid"], row["player_guid"], row["target_guid"]),
                         (str(source), str(player), str(target)))
        self.assertEqual((row["source_entry"], row["target_entry"], row["spell_id"]), (28781, None, 48064))
        self.assertEqual((row["method"], row["amount"], row["health_delta"]), ("damage", 4000, -4000))
        self.assertNotIn("effective_amount", row)
        self.assertEqual(world.emit.call_args.args, ("combat_event",))
        for args in ([], [str(player)], [str(source)], [str(target)], ["all"], [str(player + 1)]):
            log.execute(world, args, {"type": "building"})
            rows = json.loads(world.emit.call_args.kwargs["data"])["events"]
            self.assertEqual(rows, [] if args == [str(player + 1)] else [row])
        for invalid in (wire[:-1], wire + b"!", bytes(11)):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                log.receive(world, 0x14BF, ByteReader(invalid))
        self.assertEqual(len(log.events), 1)

    def test_negative_wire_damage_is_a_building_repair_without_unit_healing(self):
        wire = (bytes.fromhex("ff ff ff 02") + struct.pack("<I", 50003)
                + bytes.fromhex("27 26 19 23 13 22 09 07 10 12 16 03 06") + struct.pack("<i", -2700)
                + bytes.fromhex("17 20 00 29 24 15 05 14 04 25"))
        source, target, row = combat_log.decode_building(ByteReader(wire))
        self.assertEqual((source, target, row["player_guid"]),
                         (0x0807060504030201, 0x1817161514131211, str(0x2827262524232221)))
        self.assertEqual((row["type"], row["method"], row["amount"], row["health_delta"]),
                         ("building", "repair", 2700, 2700))

    def test_energize_preserves_source_target_power_type_and_signed_amount(self):
        source, target = 0x0807060504030201, 0x1817161514131211
        world = SimpleNamespace(char_guid=target, play=SimpleNamespace(objs={}), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))
        wire = (bytes.fromhex("fe ff 80 10 07 16 06 12 00 13") + struct.pack("<i", -15)
                + bytes.fromhex("14 03 09 17 02 05 19 04 15") + struct.pack("<II", 49088, 6))
        log = combat_log.CombatLog()
        row = log.receive(world, combat_log.ENERGIZE, ByteReader(wire))
        self.assertEqual((row["source_guid"], row["target_guid"]), (str(source), str(target)))
        self.assertEqual((row["type"], row["spell_id"], row["power_type"], row["amount"]),
                         ("energize", 49088, 6, -15))
        log.execute(world, [], {"type": "energize"})
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["events"], [row])
        self.assertNotIn("effective_amount", row)

    def test_periodic_energize_keeps_reported_amount_when_power_type_is_absent(self):
        for aura, power in ((21, None), (24, 0), (24, 6)):
            bits = BitWriter()
            for _ in range(4):
                bits.bit(False)
            bits.bits(1, 21)
            bits.bit(False)
            for flag in (True, True, False, True, not power):
                bits.bit(flag)
            for _ in range(11):
                bits.bit(False)
            payload = struct.pack("<II", 7340, aura)
            if power:
                payload += struct.pack("<I", power)
            payload += struct.pack("<I", 12051)
            _, _, row = combat_log.decode_periodic(ByteReader(bits.flush() + payload))
            self.assertEqual((row["spell_id"], row["type"], row["amount"], row["power_type"]),
                             (12051, "energize", 7340, power))
            self.assertNotIn("effective_amount", row)

    def test_instant_kill_reports_a_spell_without_inferring_damage_or_credit(self):
        caster, target = 0x0807060504030201, 0x1817161514131211
        world = SimpleNamespace(char_guid=caster, play=SimpleNamespace(objs={}), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Grimoire of Sacrifice"}))
        wire = (bytes.fromhex("ff ff 00 13 05 04 07 09 10 06 12 14 03") + struct.pack("<i", 108503)
                + bytes.fromhex("15 02 19 16 17"))
        log = combat_log.CombatLog()
        row = log.receive(world, 0x09F8, ByteReader(wire))
        self.assertEqual((row["type"], row["source_guid"], row["target_guid"]),
                         ("instakill", str(caster), str(target)))
        self.assertEqual((row["spell_id"], row["spell_name"]), (108503, "Grimoire of Sacrifice"))
        self.assertNotIn("amount", row)
        self.assertEqual(world.emit.call_args.args, ("combat_event",))
        log.execute(world, [str(target)], {"type": "instakill"})
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["events"], [row])
        for kind in ("damage", "kill"):
            log.execute(world, [], {"type": kind})
            self.assertFalse(json.loads(world.emit.call_args.kwargs["data"])["events"])
        for malformed in (wire + b"!", bytes(6), wire[:14]):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                log.receive(world, 0x09F8, ByteReader(malformed))
        self.assertEqual(len(log.events), 1)

    def test_an_instant_effect_can_target_the_caster(self):
        wire = bytes.fromhex("61 20 02 06 02 07 00 00 00 06")
        caster, target, details = combat_log.decode_instakill(ByteReader(wire))
        self.assertEqual((caster, target, details["spell_id"]), (0x0700000000000003, caster, 7))

    def test_shield_wearer_damages_attacker_and_overkill_has_a_signed_sentinel(self):
        attacker, wearer = 0x0807060504030201, 0x1817161514131211
        world = SimpleNamespace(char_guid=attacker, play=SimpleNamespace(objs={}), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Burning Spikes"}))
        journal = combat_log.CombatLog()
        for excess, effective in ((-1, 15), (4, 11)):
            payload = (bytes.fromhex("df ff 80 02 16 06 04 15 09") + struct.pack("<iBBIBIi", 0, 20, 3, 15, 25, 33908, excess)
                       + bytes([7, 23, 0, 19, 16, 18]) + struct.pack("<IB", 4, 5))
            row = journal.receive(world, 0x05F3, ByteReader(payload))
            self.assertEqual((row["source_guid"], row["target_guid"]), (str(wearer), str(attacker)))
            self.assertEqual((row["method"], row["type"], row["spell_id"]), ("damage_shield", "damage", 33908))
            self.assertEqual((row["school_mask"], row["reported_resisted"]), (4, 0))
            self.assertEqual((row["amount"], row["overkill"], row["effective_amount"]), (15, max(0, excess), effective))
        for bad in (payload + b"x", b"\xff" + payload[1:], payload[:-1]):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                journal.receive(world, 0x05F3, ByteReader(bad))
        self.assertEqual(len(journal.events), 2)

    def test_immunity_and_late_spell_miss_preserve_distinct_targets_and_reasons(self):
        caster, target = 0x0807060504030201, 0x1817161514131211
        world = SimpleNamespace(char_guid=target, play=SimpleNamespace(objs={}), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))
        journal = combat_log.CombatLog()
        immune = bytes.fromhex("ef ff 80 14 15 02 16 17 05 19 12 10 09 07 00 03 04 ac000000 13 06")
        late = bytes.fromhex("ff 000003 fe 07 19 17 10 16 15 12 13 14 06 04 02 00 03 85000000 05 09 07")
        for op, data, spell, method, code in ((0x08FB, immune, 172, "immunity", None),
                                             (0x1570, late, 133, "spell_miss", 7)):
            row = journal.receive(world, op, ByteReader(data))
            self.assertEqual((row["type"], row["method"], row["spell_id"]), ("miss", method, spell))
            self.assertEqual((row["source_guid"], row["target_guid"]), (str(caster), str(target)))
            self.assertEqual((row["reason"], row["reason_name"]), (code, "IMMUNE"))
            self.assertNotIn("amount", row)
        self.assertEqual(world.emit.call_count, 2)
        journal.execute(world, [str(caster)], {"type": "miss"})
        self.assertEqual(len(json.loads(world.emit.call_args.kwargs["data"])["events"]), 2)
        journal.execute(world, [], {"type": "damage"})
        self.assertFalse(json.loads(world.emit.call_args.kwargs["data"])["events"])
        for bad in (late + b"x", bytes(4), late[:4] + b"\xff" + late[5:]):
            with self.assertRaises(ValueError):
                journal.receive(world, 0x1570, ByteReader(bad))
        self.assertEqual(len(journal.events), 2)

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

    def test_spell_execution_reads_only_summon_targets_after_mixed_effects(self):
        caster = 0x0700000000011322
        summon = 0xF130F08B00012345
        caster_bytes = caster.to_bytes(8, "little")
        summon_bytes = summon.to_bytes(8, "little")
        bits = BitWriter()

        def mask(guid, order):
            for position in order:
                bits.bit(bool(guid[position]))

        mask(caster_bytes, (0, 6, 5, 7, 2))
        bits.bits(2, 19)
        mask(caster_bytes, (4,))
        bits.bits(1, 21)
        mask(caster_bytes, (5, 4, 2, 3, 1, 0, 6, 7))
        bits.bits(1, 20)
        mask(caster_bytes, (0, 3, 1, 5, 6, 4, 7, 2))
        for value, size in ((0, 21), (1, 22), (1, 22), (0, 24)):
            bits.bits(value, size)
        for value, size in ((0, 21), (0, 20), (0, 21), (0, 22), (0, 22), (1, 24)):
            bits.bits(value, size)
        mask(summon_bytes, (6, 5, 1, 0, 3, 4, 7, 2))
        mask(caster_bytes, (1, 3))
        bits.bit(False)

        def sequence(guid, order):
            return bytes(guid[position] ^ 1 for position in order if guid[position])

        count = sum(byte != 0 for byte in caster_bytes)
        first = bytes(12 + count + 4 + count + 4) + struct.pack("<2I", 24, 12345)
        second = sequence(summon_bytes, (7, 5, 1, 2, 6, 4, 0, 3)) + struct.pack("<I", 28)
        payload = bits.flush() + first + second + struct.pack("<I", 123112)
        payload += sequence(caster_bytes, (5, 7, 1, 6, 2, 0, 4, 3))

        journal = combat_log.CombatLog()
        world = SimpleNamespace(char_guid=caster, play=SimpleNamespace(objs={}), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: None))
        journal.receive(world, combat_log.SPELL_EXECUTE, ByteReader(payload))
        self.assertEqual(len(journal.events), 1)
        row = journal.events[0]
        self.assertEqual((row["type"], row["source_guid"], row["target_guid"], row["spell_id"]),
                         ("summon", str(caster), str(summon), 123112))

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

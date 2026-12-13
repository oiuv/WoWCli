import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli, realm_notices as notices
from wowcli.packet import BitWriter


class RealmNoticeTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit = Mock()

    def event(self, name):
        self.assertEqual(self.world.emit.call_args.args, (name,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def query(self, args=""):
        cli.run_verb(self.world, None, "server-notices " + args, strict=True)
        return self.event("server_notices")

    def message(self, code, text=None):
        payload = struct.pack("<I", code)
        if text is not None:
            payload += text.encode() + b"\0"
        self.world.auto(0x0302, payload)
        return self.event("server_notice")

    def test_multiline_greeting_and_notification_use_byte_lengths(self):
        lines = ["Welcome", "\u6b22\u8fce"]
        bits = BitWriter()
        bits.bits(len(lines), 4)
        for line in lines:
            bits.bits(len(line.encode()), 7)
        self.world.auto(0x183B, bits.flush() + "".join(lines).encode())
        self.assertEqual(self.event("server_notice")["text"], "\n".join(lines))
        text = "\u4efb\u52a1\n42".encode()
        self.world.auto(0x0C2A, struct.pack(">H", len(text) << 4) + text)
        self.assertEqual(self.event("server_notice")["text"], text.decode())
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        result = self.query("limit=1")
        self.assertEqual(result["motd"], lines)
        self.assertEqual([r["kind"] for r in result["recent"]], ["notification"])

    def test_maintenance_uses_latest_countdown_and_matching_cancellation(self):
        with patch("wowcli.realm_notices.time.monotonic", return_value=80) as clock:
            row = self.message(2, "1 Day(s) 1 Hour(s) 1 Minute(s) 3 Second(s).")
            self.assertEqual(row["announced_seconds"], 90063)
            self.message(2, "1 Minute(s) ")
            self.message(3, "10 Second(s).")
            self.message(4)
            clock.return_value = 84.4
            current = self.query("limit=0")
            self.assertEqual(current["recent"], [])
            self.assertEqual(current["maintenance"]["estimated_seconds"], 56)
            clock.return_value = 170
            self.assertEqual(self.query()["maintenance"]["estimated_seconds"], 0)
        self.message(5)
        self.assertIsNone(self.query()["maintenance"])

    def test_unparsed_warning_is_visible_without_guessing_a_deadline(self):
        row = self.message(1, "2 min")
        self.assertEqual(row["text"], "2 min")
        self.assertIsNone(self.query()["maintenance"]["estimated_seconds"])
        self.message(4)
        self.assertIsNone(self.query()["maintenance"])
        self.assertEqual(notices.duration_seconds("0 Second(s)."), 0)
        for bad in ("", "1 Minute(s) extra", "75 Second(s).", "2 hours"):
            self.assertIsNone(notices.duration_seconds(bad))

    def test_malformed_messages_cannot_clear_a_valid_warning(self):
        self.message(1, "1 Hour(s) ")
        with patch("wowcli.cli.log"):
            for op, body in ((notices.MOTD, b"\x10"), (notices.NOTIFICATION, b"\x00\x40x"),
                             (notices.SERVER_MESSAGE, struct.pack("<I", 3) + b"x"),
                             (notices.SERVER_MESSAGE, struct.pack("<I", 4) + b"x")):
                self.world.auto(op, body)
        self.assertEqual(self.world.emit.call_count, 1)
        self.assertEqual(self.query()["maintenance"]["kind"], "shutdown")

    def test_bounded_history_keeps_sequence(self):
        for n in range(52):
            self.message(3, str(n))
        recent = self.query("limit=50")["recent"]
        self.assertEqual([row["sequence"] for row in recent], list(range(3, 53)))
        self.assertEqual(len(self.query()["recent"]), 10)
        for bad in ("-1", "limit=51", "limit=two", "limit=1 limit=2"):
            with self.assertRaises(ValueError):
                self.query(bad)

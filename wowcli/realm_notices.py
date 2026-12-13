"""Login greetings, on-screen notifications and realm maintenance messages."""

from collections import deque
import math
import re
import time

from wowcli.session import emit_data, recent_events


MOTD, NOTIFICATION, SERVER_MESSAGE = 0x183B, 0x0C2A, 0x0302
MESSAGES = {MOTD, NOTIFICATION, SERVER_MESSAGE}
KINDS = {
    1: "shutdown", 2: "restart", 3: "announcement",
    4: "shutdown_cancelled", 5: "restart_cancelled",
    6: "battleground_shutdown", 7: "battleground_restart",
    8: "instance_shutdown", 9: "instance_restart", 10: "content_ready",
    11: "ticket_serviced_soon", 12: "wait_time_unavailable", 13: "ticket_wait_time",
}
# World::ShutdownMsg uses the long form of secsToTimeString.
DURATION = re.compile(
    r"(?:(\d{1,5}) Day\(s\)\s*)?(?:(\d{1,2}) Hour\(s\)\s*)?"
    r"(?:(\d{1,2}) Minute\(s\)\s*)?(?:(\d{1,2}) Second\(s\)\.?)?"
)


def duration_seconds(text):
    match = DURATION.fullmatch(text.strip())
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = map(int, match.groups("0"))
    if hours >= 24 or minutes >= 60 or seconds >= 60:
        return None
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def decode(op, reader):
    if op == MOTD:
        sizes = [reader.read_bits(7) for _ in range(reader.read_bits(4))]
        lines = [reader.read_string(size).decode("utf-8", "replace") for size in sizes]
        row = {"kind": "motd", "text": "\n".join(lines), "lines": lines}
    elif op == NOTIFICATION:
        size = reader.read_bits(12)
        row = {"kind": "notification", "text": reader.read_string(size).decode("utf-8", "replace")}
    else:
        code = reader.read_u32()
        text = reader.read_cstr().decode("utf-8", "replace") if code in (1, 2, 3) else None
        row = {"type": code, "kind": KINDS.get(code, "unknown"), "text": text}
        if code in (1, 2):
            row["announced_seconds"] = duration_seconds(text)
    if reader.remaining():
        raise ValueError("unexpected realm notice size")
    return row


class RealmNotices:
    def __init__(self):
        self.history = deque(maxlen=50)
        self.sequence = 0
        self.motd = None
        self.maintenance = None

    def receive(self, world, op, reader):
        row = decode(op, reader)
        self.sequence += 1
        row["sequence"] = self.sequence
        kind = row["kind"]
        if kind == "motd":
            self.motd = row["lines"]
        elif kind in ("shutdown", "restart"):
            self.maintenance = (row, time.monotonic())
        elif self.maintenance and kind == self.maintenance[0]["kind"] + "_cancelled":
            self.maintenance = None
        self.history.append(row)
        emit_data(world, "server_notice", row)

    def query(self, args):
        recent = recent_events(self.history, "server-notices", args)
        maintenance = None
        if self.maintenance:
            row, received = self.maintenance
            seconds = row["announced_seconds"]
            if seconds is not None:
                seconds = max(0, math.ceil(seconds - (time.monotonic() - received)))
            maintenance = dict(row, estimated_seconds=seconds)
        return {"motd": self.motd, "maintenance": maintenance, "recent": recent}

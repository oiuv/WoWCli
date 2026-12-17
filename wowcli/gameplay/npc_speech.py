"""Observe dialogue and encounter cues delivered in world chat."""

from collections import deque
import math
import shlex

from wowcli.gameplay.story_journal import emit_story
from wowcli.session import emit_data


COMMANDS = {"npc-speech", "wait-npc-speech"}
CHAT_KINDS = {12: "say", 13: "party", 14: "yell", 15: "whisper", 16: "emote",
              41: "boss-emote", 42: "boss-whisper"}
HISTORY_SIZE = 100
FILTERS = "[guid=GUID] [entry=ID] [kind=TYPE] [text=TEXT] [after=SEQUENCE]"
COMMON_OPTIONS = {"guid", "entry", "kind", "text", "after"}


def _entry(world, guid):
    speaker = world.play.objs.get(guid)
    if speaker is not None and speaker.entry:
        return speaker.entry
    # Build 18414 map-specific GUIDs carry the entry even outside object visibility.
    if (guid >> 52) in (0xF11, 0xF13, 0xF14, 0xF15):
        return ((guid >> 32) & 0xFFFFF) or None
    return None


def _options(verb, line):
    waiting = verb == "wait-npc-speech"
    last_arg = "[timeout=SECONDS]" if waiting else "[limit=N]"
    usage = f"usage: {verb} {FILTERS} {last_arg}"
    allowed = COMMON_OPTIONS | ({"timeout"} if waiting else {"limit"})
    opts = {}
    for token in shlex.split(line)[1:]:
        key, sep, value = token.partition("=")
        if not sep or key not in allowed or key in opts or not value.strip():
            raise ValueError(usage)
        opts[key] = value

    guid = int(opts["guid"], 0) if "guid" in opts else None
    entry = int(opts["entry"]) if "entry" in opts else None
    kind = opts.get("kind")
    after = int(opts["after"]) if "after" in opts else None
    if ((guid is not None and not 0 < guid < 1 << 64)
            or (entry is not None and not 0 < entry < 1 << 32)
            or (kind is not None and kind not in CHAT_KINDS.values())
            or (after is not None and after < 0)):
        raise ValueError(usage)
    text = opts.get("text", "").casefold()

    def matches(row):
        return ((guid is None or row["sender_guid"] == str(guid))
                and (entry is None or row["entry"] == entry)
                and (kind is None or row["kind"] == kind)
                and (not text or text in row["text"].casefold()))

    return opts, after, matches


class SpeechHistory:
    def __init__(self):
        self.lines = deque(maxlen=HISTORY_SIZE)
        self.sequence = 0

    def receive(self, world, packet):
        kind = CHAT_KINDS.get(packet["type"])
        if kind is None:
            return
        guid = packet["sender_guid"]
        self.sequence += 1
        row = {
            "sequence": self.sequence, "kind": kind, "map_id": world.map_id,
            "sender_guid": str(guid) if guid else None, "entry": _entry(world, guid),
            "sender_name": packet["sender_name"] or None,
            "receiver_guid": str(packet["receiver_guid"]) if packet["receiver_guid"] else None,
            "text": packet["message"],
        }
        self.lines.append(row)
        emit_story(world, "npc_speech", row)

    def execute(self, world, verb, line):
        opts, after, matches = _options(verb, line)
        if after is not None and after > self.sequence:
            raise ValueError("speech sequence exceeds this session's latest sequence")
        if verb == "npc-speech":
            limit = int(opts.get("limit", 10))
            if not 1 <= limit <= HISTORY_SIZE:
                raise ValueError(f"npc-speech limit must be from 1 to {HISTORY_SIZE}")
            rows = [row for row in self.lines
                    if (after is None or row["sequence"] > after) and matches(row)]
            if after is None:
                rows = rows[-limit:]
            else:
                rows = rows[:limit]
            emit_data(world, "npc_speech_history", {"lines": rows, **self._bounds()})
            return

        timeout = float(opts.get("timeout", 15))
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError("wait-npc-speech timeout must be finite and non-negative")
        cursor = self.sequence if after is None else after
        matched = None

        def observed():
            nonlocal cursor, matched
            matched = next((row for row in self.lines if row["sequence"] > cursor and matches(row)), None)
            cursor = self.sequence
            return matched is not None

        world.play._wait(observed, timeout, step=0.1)
        emit_data(world, "npc_speech_wait", {
            "status": "matched" if matched is not None else "timeout",
            "line": matched, **self._bounds(),
        })

    def _bounds(self):
        return {"oldest_sequence": self.lines[0]["sequence"] if self.lines else None,
                "latest_sequence": self.sequence}

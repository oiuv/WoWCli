"""Free-form player emotes and public shouts in build 18414."""

from wowcli.session import emit_data


# Inbound CHAT_MSG_* values. A custom /me differs from a numbered text emote.
CHAT_TYPES = {"me": 10, "yell": 6}


class Speech:
    def __init__(self):
        self.pending = None

    def receive_message(self, packet):
        if self.pending is not None and self.pending == (packet["sender_guid"], packet["type"], packet["message"]):
            self.pending = None

    def execute(self, world, verb, line):
        words = line.strip().split(maxsplit=1)
        if len(words) != 2:
            raise ValueError(f"usage: {verb} TEXT")
        text = words[1]
        if any(char in text for char in "\x00\r\n") or len(text.encode("utf-8")) > 255:
            raise ValueError(f"{verb} requires 1 to 255 UTF-8 bytes and no NUL or newline")
        # The realm parses chat commands before broadcasting the message.
        if text.startswith((".", "!")):
            raise ValueError(f"{verb} text cannot start with a server command prefix (. or !)")

        self.pending = world.char_guid, CHAT_TYPES[verb], text
        try:
            world.send_chat(verb, text)
            world.play._wait(lambda: self.pending is None, 3.0)
            status = "confirmed" if self.pending is None else "unconfirmed"
        finally:
            self.pending = None
        emit_data(world, "speech_result", {"action": verb, "text": text, "status": status})

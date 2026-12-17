from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from wowcli.gameplay import playerbots


class PlayerBotsTests(TestCase):
    def test_roster_parses_server_rows_and_rejects_unrelated_text(self):
        result = playerbots.parse_roster("Bot roster: +Botone Warrior, +Bottwo Death Knight")
        self.assertEqual(result["bottwo"], {"name": "Bottwo", "class": "Death Knight", "online": True})
        self.assertEqual(playerbots.parse_roster("Bot roster:"), {})
        self.assertIsNone(playerbots.parse_roster("Server announcement"))
        self.assertIsNone(playerbots.parse_roster("Bot roster: malformed"))

    def test_order_does_not_count_other_players_or_outgoing_echoes_as_replies(self):
        member = {"name": "Botone", "online": True, "guid": "22"}
        world = SimpleNamespace(party=SimpleNamespace(group={"members": [member], "raid": False}),
                                whispers=SimpleNamespace(sequence=3, messages=[]),
                                send_chat=Mock(), play=SimpleNamespace())

        def wait(predicate, seconds):
            world.whispers.messages.extend([(3, "received", 22, "old"), (4, "sent", 22, "who"),
                                            (5, "received", 55, "unrelated")])
            return predicate()

        world.play._wait = wait
        with patch.object(playerbots, "_roster", return_value=({"botone": {}}, None)):
            result = playerbots.order(world, ["who", "Botone"])
        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["replies"], [])
        world.send_chat.assert_called_once_with("whisper", "who", target="Botone")

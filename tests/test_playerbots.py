from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from wowcli.gameplay import playerbots


class PlayerBotsTests(TestCase):
    def test_rejoin_requires_a_known_group_member_and_confirms_the_bot_roster(self):
        member = {"name": "Botone", "guid": "22", "online": False}
        group = {"guid": "5", "leader_guid": "11", "members": [member], "lfg": False, "group_type": 0}
        world = SimpleNamespace(char_guid=11, party=SimpleNamespace(group=group),
                                play=SimpleNamespace(_wait=lambda check, seconds: check()))

        def send(*args):
            member["online"] = True
            return "add: Botone - ok"

        with (patch.object(playerbots, "_system", side_effect=send) as request,
              patch.object(playerbots, "_roster", return_value=({"botone": {"online": True}}, None))):
            self.assertEqual(playerbots.rejoin(world, ["botone"])["status"], "rejoined")
            request.assert_called_once()
            self.assertEqual(request.call_args.args[1], ".npcbot add Botone")
            self.assertEqual(playerbots.rejoin(world, ["Botone"])["status"], "already_online")
            self.assertEqual(playerbots.rejoin(world, ["Other"])["status"], "member_not_found")
        member["online"] = False
        with (patch.object(playerbots, "_system", side_effect=send),
              patch.object(playerbots, "_roster", return_value=({}, None))):
            self.assertEqual(playerbots.rejoin(world, ["Botone"])["status"], "unconfirmed")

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
        self.assertEqual(result["missing_reply_guids"], ["22"])
        world.send_chat.assert_called_once_with("whisper", "who", target="Botone")

    def test_party_order_waits_for_distinct_bots_within_the_requested_window(self):
        members = [{"name": name, "online": True, "guid": guid}
                   for name, guid in (("Botone", "22"), ("Bottwo", "23"))]
        world = SimpleNamespace(party=SimpleNamespace(group={"members": members, "raid": False}),
                                whispers=SimpleNamespace(sequence=0, messages=[]),
                                send_chat=Mock(), play=SimpleNamespace())

        def wait(predicate, seconds):
            self.assertEqual(seconds, 15.0)
            world.whispers.messages.extend([(1, "received", 22, "Following"), (2, "received", 22, "Following"),
                                            (3, "received", 23, "Hello")])
            self.assertFalse(predicate())
            world.whispers.messages.append((4, "received", 23, "Te sigo"))
            self.assertTrue(predicate())

        world.play._wait = wait
        with patch.object(playerbots, "_roster", return_value=({"botone": {}, "bottwo": {}}, None)):
            result = playerbots.order(world, ["follow", "wait=15"])
        self.assertEqual(result["status"], "reply_observed")
        self.assertEqual(result["missing_reply_guids"], [])
        self.assertEqual([row["text"] for row in result["replies"]], ["Following", "Following", "Te sigo"])
        world.send_chat.assert_called_once_with("party", "follow", target=None)

    def test_raid_orders_target_only_online_bots_in_the_requested_subgroup(self):
        members = [{"name": name, "online": online, "guid": guid, "subgroup_number": subgroup}
                   for name, online, guid, subgroup in (
                       ("Botone", True, "22", 2), ("Bottwo", False, "23", 2),
                       ("Someone", True, "24", 2), ("Botthree", True, "25", 1))]
        world = SimpleNamespace(party=SimpleNamespace(group={"members": members, "raid": True}),
                                whispers=SimpleNamespace(sequence=0, messages=[]), send_chat=Mock())
        with patch.object(playerbots, "_roster", return_value=({"botone": {}, "bottwo": {}, "botthree": {}}, None)):
            result = playerbots.order(world, ["stay", "subgroup=2", "wait=0"])
        self.assertEqual(result["subgroup"], 2)
        self.assertEqual(result["targets"], [{"guid": "22", "name": "Botone"}])
        world.send_chat.assert_called_once_with("whisper", "stay", target="Botone")

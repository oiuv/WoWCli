import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter
from wowcli.gameplay import calendar, calendar_packets as wire


class CalendarTests(unittest.TestCase):
    def test_realm_time_uses_calendar_weekday_and_validates_input(self):
        value = wire.encode_time("2028-02-29T23:59")
        self.assertEqual((value >> 11) & 7, 2)
        self.assertEqual(wire.decode_time(value), "2028-02-29T23:59")
        self.assertIsNone(wire.decode_time(0))
        for invalid in ("2027-02-29T12:00", "2028-02-29T23:59Z", "2032-01-01T00:00"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                wire.encode_time(invalid)

    def test_event_markup_uses_utf8_byte_limits(self):
        self.assertEqual(calendar._options(["title=" + "团" * 85], {"title"})["title"], "团" * 85)
        with self.assertRaises(ValueError):
            calendar._options(["title=" + "团" * 86], {"title"})
        with self.assertRaises(ValueError):
            calendar._options(["title=One", "title=Two"], {"title"})

    def test_list_visibility_restricts_personal_and_guild_events(self):
        def event(event_id, creator, guild):
            return {"event_id": event_id, "creator_guid": creator, "guild_guid": guild, "at": None}

        data = {
            "events": [event("1", "432", "0"), event("2", "432", "12"),
                       event("3", "432", "55"), event("4", "123", "0")],
            "invitations": [{"event_id": "1", "invite_id": "51"}, {"event_id": "9", "invite_id": "99"}],
        }
        result = calendar._visible_calendar(data, "123", "12")
        self.assertEqual([row["event_id"] for row in result["events"]], ["1", "2", "4"])
        self.assertEqual([row["invite_id"] for row in result["invitations"]], ["51"])
        guest = calendar._visible_calendar(data, "321", "0")
        self.assertEqual([row["event_id"] for row in guest["events"]], ["1"])

    def test_organizer_and_visibility_checks_precede_requests(self):
        world = SimpleNamespace(char_guid=17, send_packet=Mock())
        client = calendar.Calendar()
        snapshot = {
            "events": [{"event_id": "12", "creator_guid": "19", "guild_guid": "0"}],
            "invitations": [{"event_id": "12", "invite_id": "55"}],
        }
        with patch.object(client, "_list", return_value=snapshot):
            with self.assertRaisesRegex(calendar.CalendarOutcome, "event_not_visible"):
                client._choose_event(world, 0, "13")
            with self.assertRaisesRegex(calendar.CalendarOutcome, "organizer_required"):
                client._choose_event(world, 0, "12", organizer=True)
        world.send_packet.assert_not_called()

    def test_rsvp_uses_only_the_realm_confirmed_own_invitation(self):
        world = SimpleNamespace(char_guid=17, send_packet=Mock())
        client = calendar.Calendar()
        event = {"event_id": "12", "creator_guid": "19", "guild_guid": "0", "flags": 0}
        snapshot = {"events": [event], "invitations": [{"event_id": "12", "invite_id": "55"}]}
        confirmed = dict(event, invites=[
            {"invite_id": "55", "invitee_guid": "19", "invite_status": "invited"},
            {"invite_id": "56", "invitee_guid": "17", "invite_status": "invited"},
        ])
        with (patch.object(client, "_list", return_value=snapshot),
              patch.object(client, "_detail", return_value=confirmed),
              patch.object(calendar, "membership", return_value=0)):
            with self.assertRaisesRegex(calendar.CalendarOutcome, "event_not_visible"):
                client._event_command(world, BitWriter, 0, "calendar-rsvp", "12", ["accept"])
        world.send_packet.assert_not_called()

        snapshot["invitations"] = [{"event_id": "12", "invite_id": "56", "invite_status": "invited"}]
        accepted = dict(confirmed, invites=[dict(confirmed["invites"][1], invite_status="accepted")])
        with (patch.object(client, "_list", return_value=snapshot),
              patch.object(client, "_detail", side_effect=[confirmed, accepted]),
              patch.object(calendar, "membership", return_value=0)):
            result = client._event_command(world, BitWriter, 0, "calendar-rsvp", "12", ["accept"])
        self.assertEqual(result["status"], "responded")
        world.send_packet.assert_called_once_with(wire.RSVP, struct.pack("<QQB", 12, 56, 1))

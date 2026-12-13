import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import calendar, calendar_packets as wire, holidays
from wowcli.packet import ByteReader


class HolidayTests(unittest.TestCase):
    def packet(self):
        values = [0] * 51
        values[32] = 423
        values[8] = 0xFFFFFFFF
        values[26], values[22], values[50] = 336, 15, 42
        values[1] = wire.encode_time("2026-02-03T10:00")
        values[35] = wire.encode_time("2027-02-03T10:00")
        values[29] = wire.encode_time("2028-02-03T10:00")
        values[38] = values[1]
        values[25] = 0x20000001
        values[43] = 0x1FFFFFFF
        return struct.pack("<35I", *values[:35]) + b"Icon" + struct.pack("<16I", *values[35:])

    def setUp(self):
        self.catalog = Mock()
        self.catalog.holiday_text.return_value = {"name": "Love is in the Air", "description": "Festival"}
        reader = ByteReader(self.packet())
        self.row = wire._holiday(reader, 4)
        self.assertEqual(reader.remaining(), 0)
        self.data = {"realm_time": "2026-12-14T10:21", "holidays": [self.row]}

    def test_interleaved_words_and_texture_leave_unusable_dates_out_of_the_calendar(self):
        query, limit = holidays.parse(["In The Air", "limit=5"])
        found = holidays.search(self.catalog, self.data, query, limit)
        row, = found["holidays"]
        self.assertEqual((row["holiday_id"], row["texture"], row["filter_type"]), (423, "Icon", -1))
        self.assertEqual((row["duration_hours"], row["durations_hours"][1], row["durations_hours"][5]),
                         (336, 15, 42))
        self.assertEqual(row["next_listed_start"], "2027-02-03T10:00")
        self.assertEqual(row["listed_starts"], ["2026-02-03T10:00", "2027-02-03T10:00", "2028-02-03T10:00"])
        self.assertEqual(row["unresolved_packed_dates"], [0x20000001, 0x1FFFFFFF])
        self.assertEqual(row["description"], "Festival")
        self.assertEqual(holidays.search(self.catalog, self.data, 42, 1)["matched"], 0)

    def test_weekly_wildcards_no_future_date_and_limit_after_sorting(self):
        weekly = dict(self.row, holiday_id=301, filter_type=0, packed_dates=[0x1FFFC380], durations=[2])
        self.data["holidays"].insert(0, weekly)
        result = holidays.search(self.catalog, self.data, None, 1)
        self.assertEqual(result["matched"], 2)
        self.assertEqual(result["holidays"][0]["holiday_id"], 423)
        self.assertNotIn("listed_starts", result["holidays"][0])
        self.catalog.holiday_text.return_value = {"name": None, "description": None}
        row, = holidays.search(self.catalog, self.data, 301, 10)["holidays"]
        self.assertIsNone(row["name"])
        self.assertEqual(row["weekly"], [{"weekday": "sun", "time": "14:00"}])
        self.assertIsNone(row["next_listed_start"])
        self.data["realm_time"] = "2028-02-03T10:00"
        self.assertIsNone(holidays.search(self.catalog, self.data, 423, 1)["holidays"][0]["next_listed_start"])

    def test_invalid_filters_do_not_request_the_calendar(self):
        world = Mock()
        for invalid in ("limit=0", "limit=-1", "id=42", "0", "1 2", "limit=1 limit=2"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                calendar.Calendar().execute(world, None, (), "calendar-holidays", "calendar-holidays " + invalid)
        world.send_packet.assert_not_called()

    def test_plain_list_stays_compact_and_holiday_query_keeps_events_private(self):
        client = calendar.Calendar()
        world = Mock(client_catalog=self.catalog)
        with patch.object(client, "_list", return_value=self.data):
            client.execute(world, None, (0,), "calendar-list", "calendar-list")
        listed = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(listed["holidays"], [{"holiday_id": 423, "texture": "Icon"}])
        with patch.object(client, "_request", return_value=dict(self.data, events=[{}])) as request:
            client.execute(world, None, (), "calendar-holidays", 'calendar-holidays "Love is"')
        request.assert_called_once_with(world, wire.GET_CALENDAR, wire.CALENDAR)
        found = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(found["matched"], 1)
        self.assertNotIn("events", found)

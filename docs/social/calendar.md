# In-game calendar

Use the calendar from a normal logged-in character in an interactive session or script.

```text
calendar-list
calendar-holidays [ID|TEXT] [limit=N]
calendar-event EVENT_ID
calendar-pending
calendar-create "Raid practice" at=YYYY-MM-DDTHH:MM type=raid description="Meet at the entrance"
calendar-invite EVENT_ID PLAYER
calendar-create "Guild raid practice" at=YYYY-MM-DDTHH:MM type=raid scope=guild
calendar-signup EVENT_ID [tentative]
calendar-rsvp EVENT_ID accept
calendar-edit EVENT_ID at=YYYY-MM-DDTHH:MM description="Meet at the second gate"
calendar-uninvite EVENT_ID INVITE_ID
calendar-cancel EVENT_ID confirm=1
```

Use `observed_utc_offset_minutes` to read the difference between the
local calendar and UTC at the time of this reply. For example, 480 means
the local clock is eight hours ahead of UTC. The field is null when the
two timestamps are missing or inconsistent. This is a single observation.
Check again after a daylight saving change.

Enter calendar times in the realm's local time. Use the `realm_time` from `calendar-list` as a reference. Event types are `raid`, `dungeon`, `pvp`, `meeting`, `other`, and `heroic`. Use `dungeon=ID` to associate an activity with a dungeon and `dungeon=-1` to clear it. Quote titles and option values that contain spaces.

Create a personal event, then use its `event_id` to invite players individually. For an invitation, use `calendar-rsvp` with `accept`, `tentative`, or `decline`. Organizers can find invitation IDs and available character names in the `calendar-event` response.

Choose `scope=guild` to publish an activity to your guild. Your guild rank needs permission to create guild events. Members can find the activity in `calendar-list` and sign up with `calendar-signup`. Add `tentative` for a tentative signup and use `calendar-rsvp` to update an existing response.

Commands emit `calendar_result` with the server-confirmed outcome or a status explaining why confirmation was unavailable. Check `calendar-list` or `calendar-event` before retrying an `unconfirmed` change. Online sessions also receive `calendar_invitation`, `calendar_guild_event_published`, `calendar_event_updated`, `calendar_invitation_removed`, and `calendar_event_removed` notices.

`calendar-list` includes visible personal and guild events and the character's invitations. It also includes the realm's holiday IDs and available lockout and reset data.

## Look up a holiday

```text
calendar-holidays limit=5
calendar-holidays 423
calendar-holidays "Love is"
calendar-holidays 301
```

Use a `holiday_id` from [item-info](../items/equipment.md#check-an-items-map-zone-and-holiday)
or a case-insensitive part of the localized holiday name. The command
requests a fresh calendar and returns only the holiday records. It works
by ID even without local names. By default it shows up to ten matches,
ordered by the next listed start. `matched` counts all results.

The dates use realm-local time. A search adds the description, the
distinct `listed_starts`, the duration fields in hours and unrecognized
packed values. The first stage length is `duration_hours`. A `weekly` row
can give a weekday and time with no calendar date. `next_listed_start`
stays null when no later date is listed. The realm can list past or
expired schedules. Check event availability in game before using
holiday items or travelling to an event.

The local realm returned 42 records. Both searches for 423 returned
11 dates and a 336-hour duration. Holiday 301 reported Sunday at 14:00.
The realm spaced annual starts 360 days apart for holidays 141 and 423.
WoWCli preserves those dates and makes no yearly projections.

## Match a dungeon or raid save

```text
instance-lockouts notices
calendar-list
instance-lockouts 542
```

Match `instance_id` across these commands. The realm sends a numeric
counter to the calendar and a typed GUID to the instance list. Each
`instance_guid` field preserves the original value as a decimal string.

The `calendar_lockout_change` event includes the action (`added` or
`removed`), map, difficulty and instance ID. Additions also include the
realm time and seconds to reset. The latest change is available in
[save notices](../instances/lockouts.md#read-instance-save-notices) until logout.
Refresh either list to check current membership.

On an isolated 5.4.8 realm, defeating The Maker in heroic Blood Furnace
added instance 8. The calendar returned `8` and the instance list returned
`1170935903116328968`. Both reported `instance_id=8`. The test fixture
then unbound only this save. The removal event identified instance 8
and both queries still showed heroic Hellfire Ramparts, instance 7.

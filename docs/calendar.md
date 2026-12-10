# In-game calendar

Use the calendar from a normal logged-in character in an interactive session or script.

```text
calendar-list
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

Enter calendar times in the realm's local time. Use the `realm_time` from `calendar-list` as a reference. Event types are `raid`, `dungeon`, `pvp`, `meeting`, `other`, and `heroic`. Use `dungeon=ID` to associate an activity with a dungeon and `dungeon=-1` to clear it. Quote titles and option values that contain spaces.

Create a personal event, then use its `event_id` to invite players individually. For an invitation, use `calendar-rsvp` with `accept`, `tentative`, or `decline`. Organizers can find invitation IDs and available character names in the `calendar-event` response.

Choose `scope=guild` to publish an activity to your guild. Your guild rank needs permission to create guild events. Members can find the activity in `calendar-list` and sign up with `calendar-signup`. Add `tentative` for a tentative signup and use `calendar-rsvp` to update an existing response.

Commands emit `calendar_result` with the server-confirmed outcome or a status explaining why confirmation was unavailable. Check `calendar-list` or `calendar-event` before retrying an `unconfirmed` change. Online sessions also receive `calendar_invitation`, `calendar_guild_event_published`, `calendar_event_updated`, `calendar_invitation_removed`, and `calendar_event_removed` notices.

`calendar-list` includes visible personal and guild events and the character's invitations. It also includes the realm's holiday IDs and available lockout and reset data.

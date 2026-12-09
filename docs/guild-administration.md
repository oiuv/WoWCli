# Guild administration

Use `guild-ranks` to see the guild's rank names, stable IDs, order, permission masks, and bank allowances. Members can read this list. The guild leader manages rank definitions and can disband the guild.

| Command | Result |
| --- | --- |
| `guild-ranks [RANK_ID]` | Read the current rank definitions from the realm. |
| `guild-rank-add "NAME"` | Add a rank at the bottom of the hierarchy. |
| `guild-rank-edit RANK_ID name="NAME"` | Rename a rank. The same command can set guild and bank permissions. |
| `guild-rank-move RANK_ID up\|down` | Move a rank one position while preserving its ID. |
| `guild-rank-delete RANK_ID confirm=1` | Delete an unoccupied rank. Use `guild-rank MEMBER RANK_ID` to reassign its members first. |
| `guild-disband confirm=1` | Disband the current guild and remove its bank, members, and rank definitions. |

The rank ID comes from `guild-ranks`. The leader's rank stays at the top. Rank names can use up to 15 UTF-8 bytes.

```text
guild-rank-edit 5 name="Quartermaster" rights=chat_listen,chat_speak,view_officer_note,withdraw_gold gold=2 tab=1:view,deposit:2
```

- `rights=` accepts comma-separated guild permission names. Use `rights=none` to clear the configurable guild rights. The rank list includes names and numeric masks for automation.
- `gold=` is the daily withdrawal allowance in whole gold. Grant `withdraw_gold` to allow a member to take it out.
- `tab=N:RIGHTS:SLOTS` configures one purchased tab. Its permission names are `view`, `deposit`, and `edit_text`. Use commas to combine them or `none` to clear them. The last number is the daily item withdrawal allowance. Repeat the option to edit multiple tabs.
- Omitted settings preserve their existing values. Rank listing, edits, and disbanding emit `guild_admin_result` with the observed result.

This realm rewrites rank definitions when moving or deleting a rank and drops stored gold allowances during that rewrite. WoWCli reports `quota_persistence_unavailable` when a non-leader rank that will remain has a configured gold allowance, protecting those settings. Rank and permission edits remain available.

## Live check

On an isolated 5.4.8 realm, an ordinary guild leader added, moved, renamed
and deleted ranks. A member assigned to an edited rank withdrew one gold
and one item, then saw the remaining allowances and the rejection of a
withdrawal over the gold limit. Removing permission blocked officer notes
and gold withdrawals. The saved rank settings matched the realm's database.
Moving or deleting ranks that would erase a retained allowance was blocked.
The leader disbanded the test guild, both players lost membership, and the
member stayed unguilded after logout and login.

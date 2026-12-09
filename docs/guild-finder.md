# Guild Finder

Enter the world on a 5.4.8 realm and run these commands interactively or in a WoWCli command file.

## Find a guild

    guild-find roles=dps availability=weekends interests=raids
    guild-find name="Frostwick Wardens"

Use a comma-separated list for each criterion. Omit a criterion or use `all` to include every choice. `name` matches any part of the guild name.

| Criterion | Values |
| --- | --- |
| Roles | `tank`, `healer`, `dps` |
| Availability | `weekdays`, `weekends` |
| Interests | `questing`, `dungeons`, `raids`, `pvp`, `roleplay` |

Search results show guild preferences, recruitment comments, member counts, and guild levels. The result preserves the game's reported `pending` flag. See the server limitations below before using that flag to make decisions.

## Manage a recruitment post

    guild-recruit-post
    guild-recruit-post-set listed=yes roles=tank,dps availability=weekends interests=dungeons,raids level=any comment="Weekend groups"
    guild-recruit-post-set comment="Now recruiting for raids"
    guild-recruit-post-set listed=no

The guild leader can read and edit the post. An update preserves saved criteria and comments unless you supply replacements. Set `level=any` or `level=max`. The client confirms updates by reading the saved settings from the realm.

## Read applicants

    guild-recruits

The guild leader and members with invite permission can read applications. Results show each player's name, class, level, preferred roles and activities, availability, comment, and time until expiry. Scripts can listen for `guild_recruits_changed` and refresh the list when the realm sends it.

## Server limitations

- The current LoA-Pandaria core can still return a post with `listed=no` in browse results. Its any-level search also excludes max-level-only posts, including for level 90 characters. Use `level=any` to make an active post discoverable.
- Application records can be visible to recruiters while the realm reports no pending application for the applicant. The application management commands are pending a fix to the realm's player GUID comparisons.

## Session output

`guild_finder_result` includes the command, status, and data observed from the realm. For a post edit, `updated` means the readback matches the requested settings. If the client returns `unconfirmed`, read the current post before retrying.

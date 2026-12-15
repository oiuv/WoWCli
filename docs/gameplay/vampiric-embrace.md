# Vampiric Embrace

Shadow Priests can activate Vampiric Embrace, deal damage, and inspect
the healing the realm reports for themselves and their party or raid.

1. Run `vampiric-embrace preview=1` to check the spell and its cooldown.
2. Run `vampiric-embrace` and save the returned `combat_log_checkpoint`.
3. Deal damage with your usual combat commands.
4. Run `vampiric-embrace status since=SEQUENCE wait=3` using that checkpoint.
   The result shows the current aura, individual healing packets, and totals
   by recipient. Use `last_sequence` as the next checkpoint for incremental reports.

Without `since`, status summarizes the retained combat log in this session.
`history_complete=false` means some events after the requested checkpoint
have aged out of the log. The realm can combine damage from several hits
into one healing tick.

## Live check

On a local 5.4.8 realm, a Shadow Priest used Mind Blast and Shadow Word:
Pain after activation. The combat log reported healing for the Priest
and a party member. A nearby player outside the party received no heal.
The next report used the previous sequence to collect later ticks, and
the aura had expired by the end of that window.

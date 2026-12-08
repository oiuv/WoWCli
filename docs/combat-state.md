# Combat observations

Use `state` for health, current and maximum power slots, and known spells. Run
`combat-state [GUID]` for a player or currently visible unit. Omitting the GUID selects
the player. GUIDs are decimal strings.

- `power_by_type` reports the latest server values by power type.
- `aura_baseline_received` indicates whether a full snapshot arrived. `auras` reports
  applied effects and tracks additions and removals by slot. Remaining duration is measured
  from the latest packet.
- `observed_cooldowns` shows timers explicitly supplied by the realm and reflects its
  clear messages. General cast-triggered cooldown and global cooldown reconciliation
  are pending.
- `last_cast_failure` includes the last server reason and cast sequence for the player.
  Matching arbitrary success packets to requests is pending. An observed aura change
  can confirm a successful buff.

## Live check

A level 3 paladin applied *Seal of Command* (105361). The realm added the aura and sent
a mana update. Attempting *Crusader Strike* (35395) immediately after the seal returned code 70 (not ready). A targetless attempt after the cooldown returned code 13 (bad targets).
The tests also cover aura and explicit cooldown additions and removals.

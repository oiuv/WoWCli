# Void Ray

In Metamorphosis, Void Ray replaces the Demonology Warlock's Fel Flame
button. It spends a base 40 Demonic Fury and damages enemies ahead.

```text
metamorphosis status
void-ray preview=1
void-ray @target preview=1
void-ray @target
```

With a target, WoWCli aims toward the visible enemy before casting.
With no target, it uses your current facing. Preview shows the proposed
heading, estimated Fury cost, cooldown, and visible candidates without turning or
casting.

The build 18414 realm tested here uses a base range of 20 yards and a
60-degree frontal arc for target selection, with a wider allowance close
to the caster. The ability tooltip describes a line. Read the realm's
hit and damage receipts for the actual outcome. Each damage receipt
includes the enemy GUID, damage and critical status. `fury_after_cast`
comes from the cast packet and `fury_net` is the observed balance change
during the command, including other effects such as Metamorphosis drain.

## Live check

An ordinary Demonology Warlock entered Metamorphosis on a local build
18414 realm. Previewing a target preserved the character's existing
facing. The aimed cast turned toward that enemy and hit four enemies.
A subsequent cast used the current facing and hit three enemies.

The realm's active cost modifier increased the base 40 Fury cost to
80. The client estimate and both cast receipts agreed.

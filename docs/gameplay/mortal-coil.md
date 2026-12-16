# Mortal Coil

Learn Mortal Coil in the Warlock talent tree. Use it on a visible PvE
enemy to make it flee in horror and heal yourself. The base horror
duration is three seconds and the base heal is 15% of maximum health.

```text
mortal-coil @target preview=1
mortal-coil @target
combat-state @target
```

Preview checks range and cooldown and shows your current health.
Read `control` for the selected enemy and any additional targets hit
by the cast. The `horrified` status means the server applied the
horror effect. An aura can arrive with only a different effect active,
reported as `aura_without_horror`.

Read `healing_status` and `healing` for your own heal receipt and its
effective, overheal and absorbed amounts. `health_after` is the observed
balance and can also reflect damage or other healing while you cast.

## Live check

An ordinary Demonology Warlock on a local build 18414 realm horrified
an enemy and received an effective self-heal. A horror-immune enemy
received only the secondary aura effect. The same cast still produced
a self-heal with overhealing. With Havoc active, an ordinary Destruction
Warlock horrified both enemies and received one self-heal.
